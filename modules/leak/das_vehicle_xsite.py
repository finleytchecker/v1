"""Is a vehicle passing, yes or no? A cross-site fibre-optic (DAS) test: train on 3 sites, test on the 4th.

Four real labelled DAS sites, each with its own interrogator, sample rate, channel count, units and preprocessing:

  * campus  - Brno university campus (Tomasov et al. 2025, figshare 27004732). OptaSense, 20 kHz, int16 phase.
              We reuse the raw 4096-sample (0.2 s) x 7-channel windows that modules/leak/das_events.py already
              cached for 16 recordings (data/features/das-events/cells). Vehicle = class 'car' (4 recordings);
              not-vehicle = every other class (fence x3, longboard x2, walk x2, running, construction,
              manipulation, openclose, regular background). Signal = the annotated channel of each cell.
  * granada - Granada, Spain urban fibre (Zenodo 8060471; Remote Sensing 15:3282, 2023). 4,816 '*.minidas'
              event files. Vehicle = 'C' car or 'B' bus; not-vehicle = 'P' pedestrian.
  * cfos    - Tel Aviv CFOS (Zenodo 15869300). 1,072 plain '_' files (the _lr/_ud/_both flips are skipped):
              40 channels x 900 samples = 30 s at 30 Hz after the authors' preprocessing, plus 40x900x3 video
              masks. Each (channel, 10-s window) is one example: vehicle if the mask is non-zero on that channel
              in the central 8 s; not-vehicle if the mask is empty on that channel and 2 channels either side over
              the window +-1 s; anything in between is left out. Only channels 0-29 (the video labels thin out
              beyond channel 30, so 'empty' there may mean 'not seen', not 'no vehicle').
  * xihua   - Xihua, China buried cable (Mendeley fp77d4223z). CSV rows of 2500 samples (0.5 s at 5 kHz) plus
              a label column, single channel. Vehicle = the two car files (汽车1121, 汽车1122); not-vehicle =
              noise (噪声, 16 files), hammering (锤击, 16 + 6 files), rain (下雨), fan (风扇), '0samples' (label 0).

WHAT THE .minidas FORMAT IS (worked out here, not documented in the download):
  It is plain HDF5 (magic '\\x89HDF'), the 'miniDAS' format v0.1.0. Root attributes: format='miniDAS',
  sampling_rate=250 (Hz, every file), gauge_length=10 (m), data_units='mk', scale_factor=10,
  units_after_scaling='nstrain', start_time (uint64 ns since epoch), latitude/longitude/elevation.
  Datasets: 'traces' float64 (channels x samples), and group 'meta' with label ('Car'/'Bus'/'Pedestrian',
  always matching the file-name prefix), event_start, event_long (= duration in s), detection_value,
  energy_data (channels x seconds), fiber_meters/meter_start, meter_end (fibre span cut out, 4900-5200 m).
  Each file is one detected event cut to its own length and its own fibre span.
  SHORTCUTS IN THAT FORMAT: duration (cars 13-18 s, pedestrians mostly 65 s), channel count (pedestrians mostly
  9, cars 13-18, buses ~20), detection_value (car files >= 0.40, pedestrian/bus >= 0.30) and recording dates
  (cars only on 4 of 14 days) all give the label away. We therefore use ONE channel (the most energetic) and a
  FIXED 10-s window centred on its energy peak, and never use duration, channel count or detection_value.
  The shortcut probe below measures how strong those give-aways are.

THE HARD PART - the sites are not physically comparable:
    site     rate     example length   band we can see      units
    campus   20 kHz   0.2 s            5 Hz - 10 kHz       int16 phase counts
    xihua    5 kHz    0.5 s            2 Hz - 2.5 kHz      ADC counts (~29,000 offset)
    granada  250 Hz   10 s window      0.1 - 125 Hz        nanostrain (scaled)
    cfos     30 Hz    10 s window      0.1 - 15 Hz         unknown (already preprocessed by the authors)
  No single physical frequency band is seen by all four (campus starts at ~5 Hz, CFOS stops at 15 Hz, and a
  0.2-s snapshot cannot show a whole vehicle pass the way a 10-s window does). So we run two tests:

  1. ALL FOUR SITES, scale-free features ("generic", 16 numbers). Each example is reduced to one channel, linearly
     detrended, and described only by quantities that do not depend on units or on the absolute sample rate:
       - 5 relative band powers (log10 share of power) in octaves of the Nyquist frequency (1/32..1 of Nyquist),
         spectral centroid, flatness, slope (log-log) and 85% roll-off, all in fractions of Nyquist;
       - waveform kurtosis, log crest factor, zero-crossing rate;
       - envelope statistics over 16 equal frames: std and peak-minus-median of log frame energy,
         fraction of 'active' frames (duration of activity), envelope kurtosis.
     No absolute level (units differ). Every feature is then robust-z-scored WITHIN its own site (median / IQR)
     on a label-blind pool of that site's examples - unsupervised, no labels, allowed by the rules.
     Leave-one-site-out: train on 3 sites, test on the 4th, for each site.
  2. PHYSICALLY MATCHED PAIRS ("matched"): the two low-rate multi-second sites (granada resampled 250 -> 30 Hz,
     both 10-s windows, bands 0.25-15 Hz in Hz) and the two high-rate short-snapshot sites (campus resampled
     20 kHz -> 5 kHz, both 1024 samples = 0.2 s, bands 20-2500 Hz). Train on one, test on the other, both ways.

Honest splits: within-site grouped CV (campus: recording; granada: calendar day; cfos: 10-minute block of the
day; xihua: file); across sites, leave-one-site-out, so no recording, file, day or site is on both sides.
Examples are capped at CAP_PER_CLASS per class per site so no site dominates training.
Untrusted downloads are only parsed (h5py, numpy allow_pickle=False, PIL, pandas.read_csv); nothing executed.

    python3 -m modules.leak.das_vehicle_xsite             # build features (cached), evaluate, log records, save JSON
    python3 -m modules.leak.das_vehicle_xsite --rebuild   # recompute the feature cache
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "2")

import argparse
import json
import re
import time
from collections import Counter
from pathlib import Path

import numpy as np
from scipy.signal import hilbert, resample_poly, welch
from scipy.stats import kurtosis
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from engine.config import PROJECT_ROOT

REAL = PROJECT_ROOT / "data" / "real"
CAMPUS_CELLS = PROJECT_ROOT / "data" / "features" / "das-events" / "cells"
GRANADA_DIR = REAL / "das-granada-urban-mobility-zenodo"
CFOS_DIR = REAL / "das-cfos-telaviv-traffic-zenodo" / "x" / "cfos-data"
XIHUA_DIR = REAL / "das-xihua-buried-cable-mendeley" / "x" / "DAS"
CACHE = PROJECT_ROOT / "data" / "features" / "das-vehicle-xsite"
RESULTS = Path(__file__).resolve().parent / "results_das_vehicle_xsite.json"
PROJECT = "Fiber: vehicle cross-site"

SITES = ["campus", "granada", "cfos", "xihua"]
CAP_PER_CLASS = 600                     # per site and class (vehicle / not) in the evaluated set
NORM_POOL = 3000                        # label-blind examples per site used for the per-site z-scoring
SEED = 0
GRANADA_WIN_S = 10.0
CFOS_FS, CFOS_WIN = 30, 300             # 10-s windows
CFOS_MAX_CH = 30
XIHUA_FS, XIHUA_ROWS_PER_FILE = 5000, 400
HF_FS, HF_N = 5000, 1024                # matched high-rate pair: 0.2 s at 5 kHz
LF_FS, LF_N = 30, 300                   # matched low-rate pair: 10 s at 30 Hz

GEN_EDGES = [1 / 32, 1 / 16, 1 / 8, 1 / 4, 1 / 2, 1.0001]           # fractions of Nyquist
LF_EDGES = [0.25, 0.5, 1, 2, 4, 8, 15.01]                             # Hz
HF_EDGES = [20, 40, 100, 250, 600, 1250, 2500.01]                     # Hz
HGB = dict(learning_rate=0.06, max_iter=200, max_leaf_nodes=15, min_samples_leaf=30, l2_regularization=1.0,
           class_weight="balanced", random_state=0)
XIHUA_CLASSES = {"#U6c7d#U8f66": "car", "#U566a#U58f0": "noise", "#U9524#U51fb": "hammer",
                 "#U4e0b#U96e8": "rain", "#U98ce#U6247": "fan", "0samples": "label0"}


# ============================================================================ features
def _feat_names(edges, unit):
    bands = [f"relpow_{lo:g}-{hi:.4g}{unit}" for lo, hi in zip(edges[:-1], edges[1:])]
    return bands + ["centroid", "flatness", "slope", "rolloff85", "kurtosis", "log_crest", "zcr",
                    "env_std", "env_peak_minus_median", "env_active_frac", "env_kurtosis"]


GEN_NAMES = _feat_names(GEN_EDGES, "nyq")
LF_NAMES = _feat_names(LF_EDGES, "Hz")
HF_NAMES = _feat_names(HF_EDGES, "Hz")


def feats(x: np.ndarray, fs: float, edges, nperseg: int) -> tuple[np.ndarray, float]:
    """Unit-free description of one single-channel window. Returns (features, log10 RMS level).

    With fs=2 the frequency axis is in fractions of Nyquist (the 'generic', rate-free version)."""
    x = np.asarray(x, np.float64)
    t = np.arange(len(x)) - (len(x) - 1) / 2
    x = x - x.mean()
    x = x - t * (x @ t) / (t @ t)                               # remove mean and linear drift
    rms = np.sqrt(np.mean(x ** 2)) + 1e-30
    f, P = welch(x, fs=fs, nperseg=min(nperseg, len(x)), noverlap=min(nperseg, len(x)) // 2, detrend=False)
    keep = (f >= edges[0]) & (f < edges[-1])
    f, P = f[keep], P[keep] + 1e-30
    tot = P.sum()
    rel = [np.log10(P[(f >= lo) & (f < hi)].sum() / tot + 1e-6) for lo, hi in zip(edges[:-1], edges[1:])]
    pn = P / tot
    span = edges[-1]
    cent = float((pn * f).sum() / span)
    flat = float(np.exp(np.mean(np.log(P))) / np.mean(P))
    slope = float(np.polyfit(np.log10(f), np.log10(P), 1)[0])
    roll = float(f[min(len(f) - 1, np.searchsorted(np.cumsum(pn), 0.85))] / span)
    kurt = float(kurtosis(x))
    crest = float(np.log10(np.abs(x).max() / rms))
    zcr = float(np.mean(np.diff(np.sign(x)) != 0))
    env = np.abs(hilbert(x))
    m = len(env) // 16
    e = np.log10(np.mean(env[:16 * m].reshape(16, m) ** 2, axis=1) / rms ** 2 + 1e-12)
    med = np.median(e)
    active = float(np.mean(e > med + 0.5 * (e.max() - med))) if e.max() > med else 0.0
    out = rel + [cent, flat, slope, roll, kurt, crest, zcr, float(e.std()), float(e.max() - med), active,
                 float(kurtosis(env))]
    return np.nan_to_num(np.array(out, np.float32), nan=0.0, posinf=0.0, neginf=0.0), float(np.log10(rms))


def gen_feats(x):
    return feats(x, 2.0, GEN_EDGES, 64)


def _center_crop(x, n):
    s = max(0, (len(x) - n) // 2)
    return x[s:s + n]


# ============================================================================ site loaders
# Each returns dict: G (generic feats), lvl (log RMS), y (1 vehicle / 0 not / -1 unlabelled pool-only), group,
# sub (original class), and optionally M (matched-pair feats) - all aligned row-wise.
def load_campus() -> dict:
    rng = np.random.default_rng(SEED)
    G, L, M, y, grp, sub = [], [], [], [], [], []
    files = sorted(CAMPUS_CELLS.glob("campus_*.npz"))
    if not files:
        raise FileNotFoundError(f"{CAMPUS_CELLS}: run `python -m modules.leak.das_events fetch` first")
    for f in files:
        d = np.load(f, allow_pickle=False)
        W, col, cls, name = d["W"], d["col"], str(d["cls"]), str(d["name"])
        idx = rng.choice(len(W), size=min(len(W), 700), replace=False)   # label-blind per-recording cap
        for i in sorted(idx):
            x = W[i, :, int(col[i])].astype(np.float64)                   # the annotated channel, 4096 @ 20 kHz
            g, lv = gen_feats(x)
            hf, _ = feats(resample_poly(x, 1, 4)[:HF_N], HF_FS, HF_EDGES, 256)
            G.append(g); L.append(lv); M.append(hf)
            y.append(int(cls == "car")); grp.append(name); sub.append(cls)
        print(f"  campus {cls:12s} {name}: {len(idx)} cells", flush=True)
    return dict(G=np.array(G), lvl=np.array(L), M=np.array(M), y=np.array(y), group=np.array(grp),
                sub=np.array(sub), fs=20000, win_s=4096 / 20000)


def load_granada() -> dict:
    import h5py
    G, L, M, y, grp, sub, dur, nch, det = [], [], [], [], [], [], [], [], []
    files = sorted(GRANADA_DIR.glob("*.minidas"))
    for k, f in enumerate(files):
        with h5py.File(f, "r") as h:
            fs = int(h.attrs["sampling_rate"])
            tr = np.asarray(h["traces"][()], np.float64)
            label = h["meta/label"][()]
            label = label.decode() if isinstance(label, bytes) else str(label)
            dv = float(h["meta/detection_value"][()])
        assert label[0] == f.name[0], f"{f.name}: meta label {label} != file prefix"
        tr = tr - tr.mean(1, keepdims=True)
        ch = int(np.argmax(tr.var(1)))                                   # most energetic channel
        x = tr[ch]
        n = int(GRANADA_WIN_S * fs)
        e = np.convolve(x ** 2, np.ones(fs) / fs, mode="same")          # 1-s energy
        c = int(np.clip(np.argmax(e), n // 2, len(x) - n + n // 2))
        w = x[c - n // 2: c - n // 2 + n]                                # fixed 10-s window at the energy peak
        g, lv = gen_feats(w)
        lf, _ = feats(resample_poly(w, 3, 25)[:LF_N], LF_FS, LF_EDGES, 128)
        G.append(g); L.append(lv); M.append(lf)
        y.append(int(f.name[0] in "CB")); grp.append(f.name[1:11]); sub.append(label)
        dur.append(tr.shape[1] / fs); nch.append(tr.shape[0]); det.append(dv)
        if k % 1000 == 0:
            print(f"  granada {k}/{len(files)}", flush=True)
    return dict(G=np.array(G), lvl=np.array(L), M=np.array(M), y=np.array(y), group=np.array(grp),
                sub=np.array(sub), duration_s=np.array(dur), n_channels=np.array(nch), detection_value=np.array(det),
                fs=250, win_s=GRANADA_WIN_S)


def load_cfos() -> dict:
    from PIL import Image
    rng = np.random.default_rng(SEED)
    G, L, M, y, grp, sub = [], [], [], [], [], []
    files = sorted(CFOS_DIR.glob("*/das/das_*_.npy"))                  # plain files only (no _lr/_ud/_both)
    assert files and all(p.name.endswith("_.npy") for p in files)
    for f in files:
        a = np.load(f, allow_pickle=False)
        lab = np.array(Image.open(f.parent.parent / "labels" / f.name.replace("das_", "label_").replace(".npy", ".png")))
        mask = (lab.max(-1) if lab.ndim == 3 else lab) > 0
        assert a.shape == (40, 900) and mask.shape == (40, 900)
        hhmm = f.name.split("_")[1][:4]
        block = f"{hhmm[:2]}:{int(hhmm[2:]) // 10}0"                     # 10-minute block of the day
        cells = []
        for w in range(900 // CFOS_WIN):
            t0, t1 = w * CFOS_WIN, (w + 1) * CFOS_WIN
            for c in range(CFOS_MAX_CH):
                if mask[c, t0 + CFOS_FS:t1 - CFOS_FS].any():
                    lab_ = 1
                elif not mask[max(0, c - 2):c + 3, max(0, t0 - CFOS_FS):t1 + CFOS_FS].any():
                    lab_ = 0
                else:
                    lab_ = -1                                            # edge-only / neighbour: left out
                cells.append((w, c, lab_))
        # label-blind subsample of cells per file keeps runtime down (every cell has the same chance)
        for i in rng.choice(len(cells), size=12, replace=False):
            w, c, lab_ = cells[i]
            x = a[c, w * CFOS_WIN:(w + 1) * CFOS_WIN]
            g, lv = gen_feats(x)
            lf, _ = feats(x, LF_FS, LF_EDGES, 128)
            G.append(g); L.append(lv); M.append(lf)
            y.append(lab_); grp.append(block); sub.append({1: "vehicle", 0: "empty", -1: "ambiguous"}[lab_])
    print(f"  cfos: {len(files)} files, {len(y)} cells {dict(Counter(sub))}", flush=True)
    return dict(G=np.array(G), lvl=np.array(L), M=np.array(M), y=np.array(y), group=np.array(grp),
                sub=np.array(sub), fs=CFOS_FS, win_s=CFOS_WIN / CFOS_FS)


def _xihua_class(name: str):
    for k, v in XIHUA_CLASSES.items():
        if k in name:
            return v
    return None


def load_xihua() -> dict:
    import pandas as pd
    rng = np.random.default_rng(SEED)
    G, L, M, y, grp, sub = [], [], [], [], [], []
    files = sorted(XIHUA_DIR.glob("*.csv")) + sorted(XIHUA_DIR.glob("20231221*/*.csv"))   # not the duplicate subfolder
    for f in files:
        cls = _xihua_class(f.name) or ("hammer" if "U9524#U51fb" in str(f.parent.name) else None)
        if cls is None:
            print(f"  xihua: skip {f.name} (unknown class)")
            continue
        a = pd.read_csv(f, header=None, dtype=np.float64).values
        assert a.shape[1] == 2501, f"{f.name}: {a.shape}"
        rows = rng.choice(len(a), size=min(len(a), XIHUA_ROWS_PER_FILE), replace=False)
        for r in sorted(rows):
            x = a[r, :2500]
            g, lv = gen_feats(x)
            hf, _ = feats(_center_crop(x, HF_N), HF_FS, HF_EDGES, 256)
            G.append(g); L.append(lv); M.append(hf)
            y.append(int(cls == "car")); grp.append(f.parent.name[:8] + "/" + f.name if f.parent != XIHUA_DIR
                                                     else f.name)
            sub.append(cls)
    print(f"  xihua: {len(set(grp))} files, {len(y)} rows {dict(Counter(sub))}", flush=True)
    return dict(G=np.array(G), lvl=np.array(L), M=np.array(M), y=np.array(y), group=np.array(grp),
                sub=np.array(sub), fs=XIHUA_FS, win_s=2500 / XIHUA_FS)


LOADERS = {"campus": load_campus, "granada": load_granada, "cfos": load_cfos, "xihua": load_xihua}


def build(rebuild=False) -> dict:
    CACHE.mkdir(parents=True, exist_ok=True)
    out = {}
    for s in SITES:
        p = CACHE / f"{s}.npz"
        if p.exists() and not rebuild:
            d = np.load(p, allow_pickle=False)
            out[s] = {k: d[k] for k in d.files}
        else:
            t = time.time()
            print(f"[{s}] building features", flush=True)
            out[s] = LOADERS[s]()
            np.savez_compressed(p, **out[s])
            print(f"[{s}] {len(out[s]['y'])} examples in {time.time() - t:.0f}s", flush=True)
    return out


# ============================================================================ normalisation + capping
def robust_z(X, pool):
    med = np.median(X[pool], axis=0)
    iqr = np.subtract(*np.percentile(X[pool], [75, 25], axis=0))
    iqr[iqr <= 1e-9] = 1.0
    return np.clip((X - med) / (iqr / 1.349), -8, 8)


def prepare(D: dict) -> dict:
    """Per site: z-score on a label-blind pool (no labels used), then cap the evaluated set per class."""
    rng = np.random.default_rng(SEED)
    P = {}
    for s, d in D.items():
        n = len(d["y"])
        pool = rng.choice(n, size=min(n, NORM_POOL), replace=False)     # label-blind: includes unlabelled cells
        Gz, Mz = robust_z(d["G"], pool), robust_z(d["M"], pool)
        Lz = robust_z(d["lvl"][:, None], pool)[:, 0]
        keep = []
        for c in (0, 1):
            idx = np.flatnonzero(d["y"] == c)
            keep += list(rng.choice(idx, size=min(len(idx), CAP_PER_CLASS), replace=False))
        keep = np.sort(np.array(keep))
        P[s] = dict(G=Gz[keep], M=Mz[keep], lvl=Lz[keep], y=d["y"][keep].astype(int), group=d["group"][keep],
                    sub=d["sub"][keep])
        for k in ("duration_s", "n_channels", "detection_value"):
            if k in d:
                P[s][k] = d[k][keep]
        P[s]["counts"] = {"vehicle": int(P[s]["y"].sum()), "not_vehicle": int((P[s]["y"] == 0).sum()),
                          "groups": int(len(set(P[s]["group"]))),
                          "vehicle_groups": int(len(set(P[s]["group"][P[s]["y"] == 1]))),
                          "available_before_cap": {"vehicle": int((d["y"] == 1).sum()),
                                                   "not_vehicle": int((d["y"] == 0).sum()),
                                                   "unlabelled_pool_only": int((d["y"] == -1).sum())},
                          "sub_classes": dict(Counter(P[s]["sub"].tolist()))}
    return P


# ============================================================================ models + metrics
def model(kind):
    if kind == "hgb":
        return HistGradientBoostingClassifier(**HGB)
    return make_pipeline(StandardScaler(), LogisticRegression(C=0.3, class_weight="balanced", max_iter=2000))


def metrics(y, p, thr=0.5) -> dict:
    y = np.asarray(y).astype(int)
    yhat = (np.asarray(p) >= thr).astype(int)
    auc = float(roc_auc_score(y, p)) if len(set(y)) == 2 and len(set(np.round(p, 12))) > 1 else None
    return {"n": int(len(y)), "n_vehicle": int(y.sum()), "n_not": int((y == 0).sum()),
            "roc_auc": auc, "accuracy": float((yhat == y).mean()),
            "catch_rate": float(yhat[y == 1].mean()) if (y == 1).any() else None,
            "false_alarm_rate": float(yhat[y == 0].mean()) if (y == 0).any() else None,
            "balanced_accuracy": float(np.mean([(yhat[y == c] == c).mean() for c in (0, 1) if (y == c).any()]))}


def majority(ytr, yte) -> dict:
    c = Counter(ytr.tolist()).most_common(1)[0][0]
    m = metrics(yte, np.full(len(yte), float(c)))
    m["predicts"] = "vehicle" if c == 1 else "not_vehicle"
    return m


def within_cv(d, key, kind="hgb") -> dict:
    X, y, g = d[key] if key != "lvl" else d["lvl"][:, None], d["y"], d["group"]
    k = min(5, len(set(g[y == 1])), len(set(g[y == 0])))
    cv = StratifiedGroupKFold(n_splits=k, shuffle=True, random_state=SEED)
    p, base = np.zeros(len(y)), np.zeros(len(y))
    for tr, te in cv.split(X, y, g):
        assert not set(g[tr]) & set(g[te])
        if len(set(y[tr])) < 2:
            p[te] = y[tr].mean(); base[te] = y[tr].mean()
            continue
        p[te] = model(kind).fit(X[tr], y[tr]).predict_proba(X[te])[:, 1]
        base[te] = float(Counter(y[tr].tolist()).most_common(1)[0][0])
    return {"folds": k, "model": metrics(y, p), "majority_class": metrics(y, base)}


def transfer(P, train_sites, test_site, key, kind="hgb") -> dict:
    Xtr = np.vstack([P[s][key] if key != "lvl" else P[s]["lvl"][:, None] for s in train_sites])
    ytr = np.concatenate([P[s]["y"] for s in train_sites])
    d = P[test_site]
    Xte = d[key] if key != "lvl" else d["lvl"][:, None]
    p = model(kind).fit(Xtr, ytr).predict_proba(Xte)[:, 1]
    out = {"train": list(train_sites), "test": test_site, "model": metrics(d["y"], p),
           "majority_class": majority(ytr, d["y"])}
    # within-test-site breakdown by original class: share called 'vehicle'
    out["called_vehicle_by_class"] = {c: round(float((p[d["sub"] == c] >= 0.5).mean()), 3)
                                      for c in sorted(set(d["sub"].tolist()))}
    return out


def univariate(P, key, names) -> dict:
    """AUC of each z-scored feature alone, per site: shows whether a feature points the same way everywhere."""
    out = {}
    for j, nm in enumerate(names):
        out[nm] = {s: round(float(roc_auc_score(P[s]["y"], P[s][key][:, j])), 3) for s in P}
    return out


# ============================================================================ run
def run(rebuild=False, log_records=True) -> dict:
    t0 = time.time()
    D = build(rebuild)
    P = prepare(D)
    counts = {s: P[s]["counts"] for s in SITES}
    print(json.dumps(counts, indent=1))

    res = {"question": "is a vehicle passing, yes or no? train on 3 DAS sites, test on the unseen 4th",
           "setup": {"cap_per_class_per_site": CAP_PER_CLASS, "norm_pool_per_site": NORM_POOL,
                     "normalisation": "robust z-score (median, IQR/1.349) of every feature within its own site, "
                                      "on a label-blind random pool of that site's examples; clipped to +-8",
                     "models": {"hgb": HGB, "logreg": "StandardScaler + LogisticRegression(C=0.3, balanced)"},
                     "threshold": 0.5, "seed": SEED,
                     "grouping": {"campus": "recording (16)", "granada": "calendar day (14)",
                                  "cfos": "10-minute block of the day", "xihua": "file"},
                     "sites": {s: {"native_fs_hz": float(D[s]["fs"]), "example_s": float(D[s]["win_s"])} for s in SITES},
                     "generic_features": GEN_NAMES, "lf_matched_features": LF_NAMES, "hf_matched_features": HF_NAMES,
                     "counts": counts,
                     "minidas_format": {
                         "container": "HDF5 ('miniDAS' v0.1.0), readable with h5py",
                         "root_attrs": "format, version, sampling_rate=250 Hz, gauge_length=10 m, data_units='mk', "
                                       "scale_factor=10, units_after_scaling='nstrain', start_time (uint64 ns), "
                                       "latitudes/longitudes/elevations",
                         "datasets": "traces float64 (channels x samples); meta/label (Car|Bus|Pedestrian), "
                                     "meta/event_start, meta/event_long (s), meta/detection_value, "
                                     "meta/energy_data (channels x seconds), meta/fiber_meters/{meter_start,meter_end}",
                         "per_file": "one detected event, cut to its own duration and fibre span (9-31 channels)"}},
           "within_site": {}, "leave_one_site_out": {}, "matched_pairs": {}, "shortcut_probes": {}}

    for kind in ("hgb", "logreg"):
        res["within_site"][kind] = {s: within_cv(P[s], "G", kind) for s in SITES}
        res["leave_one_site_out"][kind] = {s: transfer(P, [o for o in SITES if o != s], s, "G", kind) for s in SITES}
    # sensitivity: xihua's car files look like a different acquisition (see shortcut probes), so repeat the
    # leave-one-site-out with the other three sites only
    three = [o for o in SITES if o != "xihua"]
    res["leave_one_site_out_without_xihua"] = {
        kind: {s: transfer(P, [o for o in three if o != s], s, "G", kind) for s in three} for kind in ("hgb", "logreg")}
    pairs = {"lf": ("granada", "cfos"), "hf": ("campus", "xihua")}
    for band, (a, b) in pairs.items():
        res["matched_pairs"][band] = {
            "within": {s: within_cv(P[s], "M") for s in (a, b)},
            f"{a}->{b}": transfer(P, [a], b, "M"), f"{b}->{a}": transfer(P, [b], a, "M"),
            f"{a}->{b}_logreg": transfer(P, [a], b, "M", "logreg"), f"{b}->{a}_logreg": transfer(P, [b], a, "M", "logreg")}
    res["univariate_auc_generic"] = univariate(P, "G", GEN_NAMES)

    # ---- shortcut probes
    sp = {"level_only_within": {s: within_cv(P[s], "lvl", "logreg")["model"] for s in SITES},
          "level_only_loso": {s: transfer(P, [o for o in SITES if o != s], s, "lvl", "logreg")["model"] for s in SITES},
          "generic_plus_level_loso_hgb": {}}
    for s in SITES:
        tr = [o for o in SITES if o != s]
        Q = {o: dict(P[o], GL=np.column_stack([P[o]["G"], P[o]["lvl"]])) for o in SITES}
        sp["generic_plus_level_loso_hgb"][s] = transfer(Q, tr, s, "GL")["model"]
        sp.setdefault("generic_plus_level_within_hgb", {})[s] = within_cv(Q[s], "GL")["model"]
    g = P["granada"]
    sp["granada_metadata_give_aways"] = {
        k: {"auc_alone": round(float(roc_auc_score(g["y"], g[k])), 3),
            "vehicle_median": float(np.median(g[k][g["y"] == 1])), "pedestrian_median": float(np.median(g[k][g["y"] == 0]))}
        for k in ("duration_s", "n_channels", "detection_value")}
    sp["granada_metadata_give_aways"]["note"] = ("NOT used as features; shown to document why we cut a fixed 10-s "
                                                 "window from one channel. AUC far from 0.5 means it gives the label away")
    # same-day subset in granada: days that have both vehicle and pedestrian files
    days_both = sorted(set(g["group"][g["y"] == 1]) & set(g["group"][g["y"] == 0]))
    sp["granada_days_with_both_classes"] = days_both
    res["shortcut_probes"] = sp
    res["minutes_total"] = round((time.time() - t0) / 60, 2)
    RESULTS.write_text(json.dumps(res, indent=1))
    print_summary(res)
    print(f"\nresults -> {RESULTS}")
    if log_records:
        _log(res)
    return res


def _row(m):
    f = lambda v: "  -  " if v is None else f"{v:.2f}"
    return f"AUC {f(m['roc_auc'])} acc {f(m['accuracy'])} catch {f(m['catch_rate'])} FA {f(m['false_alarm_rate'])}"


def print_summary(res):
    for kind in ("hgb", "logreg"):
        print(f"\n[{kind}] generic scale-free features")
        for s in SITES:
            w, t = res["within_site"][kind][s], res["leave_one_site_out"][kind][s]
            print(f"  {s:8s} within: {_row(w['model'])} | LOSO: {_row(t['model'])} "
                  f"(majority acc {t['majority_class']['accuracy']:.2f})")
    print("\n[leave-one-site-out without xihua]")
    for kind, r in res["leave_one_site_out_without_xihua"].items():
        for s, t in r.items():
            print(f"  {kind:6s} {s:8s}: {_row(t['model'])}")
    print("\n[matched pairs, hgb]")
    for band, r in res["matched_pairs"].items():
        for k, v in r.items():
            if k == "within":
                for s, w in v.items():
                    print(f"  {band} within {s:8s}: {_row(w['model'])}")
            else:
                print(f"  {band} {k:24s}: {_row(v['model'])}")
    sp = res["shortcut_probes"]
    print("\n[shortcut probes]")
    for s in SITES:
        print(f"  level-only {s:8s} within AUC {sp['level_only_within'][s]['roc_auc']:.2f}  "
              f"LOSO AUC {sp['level_only_loso'][s]['roc_auc']:.2f}")
    print("  granada metadata:", {k: v["auc_alone"] for k, v in sp["granada_metadata_give_aways"].items()
                                  if isinstance(v, dict)})


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return float(np.mean(xs)) if xs else None


def _log(res):
    from engine.records import record
    c = res["setup"]["counts"]
    data = "; ".join(f"{s}: {v['vehicle']} vehicle / {v['not_vehicle']} not ({v['groups']} groups, "
                     f"{v['vehicle_groups']} with vehicles)" for s, v in c.items())
    hgb_w, hgb_t = res["within_site"]["hgb"], res["leave_one_site_out"]["hgb"]
    record(PROJECT, "baseline: majority class",
           tried="no model: predict the training majority class (classes capped per site, so ~balanced)",
           why="the floor any vehicle detector must beat", data=data,
           open_accuracy=_mean([r["majority_class"]["accuracy"] for r in hgb_w.values()]), open_score=0.5,
           hidden_accuracy=_mean([r["majority_class"]["accuracy"] for r in hgb_t.values()]), hidden_score=0.5,
           per_class={s: r["majority_class"] for s, r in hgb_t.items()}, outcome="baseline",
           lesson="sets are capped at <=600 per class per site, so majority accuracy sits near 0.5 except xihua "
                  "(few car rows); use AUC, catch rate and false alarms", minutes=0.0)
    for kind, label in (("hgb", "v1: HGB scale-free features, per-site z"), ("logreg", "v1b: logistic, same features")):
        w, t = res["within_site"][kind], res["leave_one_site_out"][kind]
        within = {s: round(r["model"]["roc_auc"], 2) for s, r in w.items()}
        loso = {s: round(r["model"]["roc_auc"], 2) for s, r in t.items()}
        hid = _mean(list(loso.values()))
        lesson = (f"within-site grouped-CV AUC {within}; leave-one-site-out AUC {loso} (mean {hid:.2f}). "
                  + ("Vehicle cues learnt at three sites do NOT carry to an unseen fourth site with these features: "
                     "the sites differ too much in sample rate, window length and preprocessing for one scale-free "
                     "description to mean the same thing everywhere." if hid < 0.65 else
                     "Some transfer to unseen sites.") )
        record(PROJECT, label,
               tried="one channel per example, 16 unit-free features (5 relative band powers in octaves of Nyquist, "
                     "centroid/flatness/slope/roll-off, kurtosis, crest, ZCR, 4 envelope/activity stats), robust "
                     "z-scored within each site on a label-blind pool; no absolute level",
               why="the 4 sites differ in rate (30 Hz - 20 kHz), units and preprocessing; only rate- and unit-free "
                   "shape descriptors can even be computed for all four",
               data=data, open_accuracy=_mean([r["model"]["accuracy"] for r in w.values()]),
               open_score=_mean([r["model"]["roc_auc"] for r in w.values()]),
               hidden_accuracy=_mean([r["model"]["accuracy"] for r in t.values()]), hidden_score=hid,
               per_class={"within": {s: r["model"] for s, r in w.items()}, "loso": {s: r["model"] for s, r in t.items()}},
               outcome="failed" if hid < 0.55 else ("better" if kind == "hgb" else "same"),
               verified="grouped splits asserted disjoint; open = mean within-site grouped CV, hidden = mean of the "
                        "4 leave-one-site-out tests, each held-out site scored once",
               lesson=lesson, minutes=res["minutes_total"])
    r3 = res["leave_one_site_out_without_xihua"]["hgb"]
    a3 = {s: round(t["model"]["roc_auc"], 2) for s, t in r3.items()}
    record(PROJECT, "v1c: HGB scale-free, 3 sites (xihua left out)",
           tried="same as v1, leave-one-site-out over campus, granada and cfos only",
           why="xihua's two car files separate perfectly within the site (AUC 1.00) by level and spectrum, which looks "
               "like a different recording session rather than vehicle physics; check transfer without it",
           data=data, hidden_score=_mean(list(a3.values())),
           hidden_accuracy=_mean([t["model"]["accuracy"] for t in r3.values()]),
           per_class={s: t["model"] for s, t in r3.items()}, outcome="same",
           verified="each held-out site scored once; groups disjoint",
           lesson=f"3-site leave-one-site-out AUC {a3}", minutes=0.0)
    mp = res["matched_pairs"]
    pc = {band: {k: (v["model"] if k != "within" else {s: w["model"] for s, w in v.items()})
                 for k, v in r.items()} for band, r in mp.items()}
    aucs = {f"{band} {k}": round(v["model"]["roc_auc"], 2) for band, r in mp.items() for k, v in r.items()
            if k != "within" and not k.endswith("logreg")}
    record(PROJECT, "v2: physically matched site pairs",
           tried="granada<->cfos at a common 30 Hz, 10-s window, bands 0.25-15 Hz; campus<->xihua at a common 5 kHz, "
                 "0.2-s window, bands 20-2500 Hz; same envelope stats; per-site z; train on one, test on the other",
           why="no frequency band is seen by all four sites; pairing sites that share rate and window length gives "
               "transfer its fairest chance",
           data=data, hidden_score=_mean(list(aucs.values())),
           open_score=_mean([w["model"]["roc_auc"] for r in mp.values() for w in r["within"].values()]),
           per_class=pc, outcome="same",
           verified="each pair: train on all of one site, score once on the other",
           lesson=f"pair transfer AUC {aucs}", minutes=0.0)
    sp = res["shortcut_probes"]
    record(PROJECT, "shortcut probe: level and Granada metadata",
           tried="logistic on per-site-z log RMS alone (within and leave-one-site-out); generic+level HGB; "
                 "AUC of Granada file duration / channel count / detection value alone",
           why="units differ, but within one site loudness or file metadata might give the label away",
           data=data,
           open_score=_mean([v["roc_auc"] for v in sp["level_only_within"].values()]),
           hidden_score=_mean([v["roc_auc"] for v in sp["level_only_loso"].values()]),
           per_class={"level_only_within": sp["level_only_within"], "level_only_loso": sp["level_only_loso"],
                      "generic_plus_level_loso": sp["generic_plus_level_loso_hgb"],
                      "granada_metadata": sp["granada_metadata_give_aways"]},
           outcome="baseline",
           lesson=("level-only within-site AUC " + str({s: round(v["roc_auc"], 2) for s, v in sp["level_only_within"].items()})
                   + "; granada metadata AUC alone " + str({k: v["auc_alone"] for k, v in sp["granada_metadata_give_aways"].items()
                                                           if isinstance(v, dict)})
                   + ". Any 'vehicle detector' scored on these files must rule these out."),
           minutes=0.0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--no-log", action="store_true")
    a = ap.parse_args()
    run(rebuild=a.rebuild, log_records=not a.no_log)


if __name__ == "__main__":
    main()
