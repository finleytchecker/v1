"""Fibre (DAS / phi-OTDR) models on sites and days they never saw - version 2: diagnose, re-cut, adapt, calibrate.

Version 1 (das_vehicle_xsite.py) asked "is a vehicle passing?" with a leave-one-site-out test over four sites and got
AUC campus 0.43, Granada 0.39, Tel Aviv CFOS 0.60, Xihua 0.07 (mean 0.37). das_events.py asked "what made that
vibration?" and got 0.75 accuracy on BJTU days it never saw and 0.29 on campus recordings it never saw.

This file does four things, with every setting fixed in PREREG below BEFORE any held-out score was computed:

  0. DIAGNOSIS of the below-chance (inverted) scores: what each site's numbers physically are (units, rate, window cut,
     what 'not vehicle' means there) and which v1 features flip direction from site to site.
  1. TRACK A - a physically matched re-cut for the three sites that can show a vehicle pass: Granada, CFOS and Brno
     campus (campus rebuilt from the raw HDF5 by das_campus_lf.py as 250 Hz x 5.1 m arrays). Every example becomes the
     same object: a 10-s x 9-channel patch at 30 Hz, recentred (label-blind) on its own 1-15 Hz energy peak, with
     ~10 m channels where the spacing is known (Granada 10 m, campus 2 x 5.1 m; CFOS spacing is not published).
     CFOS was low-passed at ~1 Hz by its publishers, so the PRIMARY band is the only shared one, 0.1-1.2 Hz (the
     quasi-static load of a vehicle); 1-13.5 Hz is a secondary campus<->Granada pair.
     Features are unit-free and polarity-free: band-power shares, spectral slope, envelope peak/median, onset
     sharpness, kurtosis, and moving-source cues across the 9 channels (moveout R^2 of envelope
     peaks, slant-stack gain, lag-sign consistency, adjacent-channel coherence, f-k off-zero share, spatial extent).
     Xihua cannot enter: its examples are single-channel 0.5-s rows (see diagnosis).
  2. ADAPTATION arms that only use UNLABELLED windows of the held-out site: per-site robust z (label-blind pool),
     CORAL (re-colour each source site's feature covariance to the target's), self-training with a confidence
     threshold. Plus a nested choice: for each held-out site, the (model, arm) pair is picked by leave-one-site-out
     among the TRAINING sites only, and that one pick is scored on the held-out site ('selected').
  3. FEW-SHOT arm (reported separately): k = 5/10/20 labelled windows per class from the new site, 20 random draws.
     The new site's groups are split in two halves each draw; shots come from one half, scoring from the other, so
     no recording/day/block that gave a shot is scored.
  4. Same ideas for event types: BJTU (unseen recording days) and campus (unseen recordings, + long-window features).

Also re-run: the v1 four-site generic features with the adaptation and few-shot arms, and the high-rate snippet pair
(campus 0.2-s cells <-> Xihua 0.5-s rows).

Untrusted downloads are only parsed (h5py / numpy allow_pickle=False / PIL / pandas / scipy.io); run with python -I.

    python -I modules/leak/das_xsite_v2.py            # everything (needs das_campus_lf.py output for track A)
    python -I modules/leak/das_xsite_v2.py --post-hoc # exploratory extra (NOT pre-registered), appended to JSON
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "2")

import argparse
import json
import re
import time
from collections import Counter

import numpy as np
from scipy.signal import butter, resample_poly, sosfiltfilt, welch
from scipy.stats import kurtosis, spearmanr
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

REAL = ROOT / "data" / "real"
FEAT = ROOT / "data" / "features"
CACHE = FEAT / "das-xsite-v2"
V1_CACHE = FEAT / "das-vehicle-xsite"
CAMPUS_LF = FEAT / "das-campus-lf"
CAMPUS_CELLS = FEAT / "das-events" / "cells"
GRANADA_DIR = REAL / "das-granada-urban-mobility-zenodo"
CFOS_DIR = REAL / "das-cfos-telaviv-traffic-zenodo" / "x" / "cfos-data"
XIHUA_DIR = REAL / "das-xihua-buried-cable-mendeley" / "x" / "DAS"
BJTU_DIR = REAL / "das-phi-otdr-6class-bjtu" / "raw"
RESULTS = Path(__file__).resolve().parent / "results_das_xsite_v2.json"

# ============================================================================ pre-registered settings
# Fixed before any held-out score was computed. Nothing here was changed after looking at a held-out number.
PREREG = {
    "written": "2026-12-09, before the first evaluation run",
    "seed": 0,
    "track_a": {"fs_hz": 30, "window_s": 10.0, "channels": 9, "target_dx_m": {"granada": 10.0, "campus": 10.2,
                                                                             "cfos": "unknown (as published)"},
                "recentre": "label-blind: window centre moved to the 1-s 1-15 Hz energy peak of the centre channel "
                            "within +-2 s of the candidate centre (Granada: of the most energetic channel, whole file)",
                "cfos_labels": "vehicle if the video mask is on the centre channel within +-3 s of the centre; "
                               "empty if the mask is off on all 9 channels over the window +-0.5 s; else left out",
                "campus_candidates": "the labelled cells das_events.py sampled (<= 1200 per recording), "
                                     "<= 150 per recording, label-blind random pick; vehicle = class car",
                "cap_per_class_per_site": 600,
                "band": "primary 0.1-1.2 Hz (CFOS is low-passed at ~1 Hz by its publishers: found from a label-blind "
                        "median spectrum BEFORE any score; the first draft used 1-13.5 Hz and was changed for that "
                        "reason only); secondary 1-13.5 Hz for campus<->Granada only"},
    "models": {"logreg": "StandardScaler + LogisticRegression(C=0.3, class_weight=balanced)",
               "hgb": dict(learning_rate=0.06, max_iter=200, max_leaf_nodes=15, min_samples_leaf=30,
                           l2_regularization=1.0, class_weight="balanced", random_state=0)},
    "arms": {"raw": "window-normalised unit-free features, no use of the target site at all (zero-shot)",
             "sitez": "each site robust-z-scored (median, IQR) on a label-blind random pool of its own windows",
             "coral": "sitez, then each source site's covariance re-coloured to the target's (eps = 1.0 * I)",
             "selftrain": "sitez + 3 rounds of self-training: target windows with p >= 0.9 or <= 0.1 (at most 25% "
                          "of the target per side per round) added as pseudo-labels, source re-fit"},
    "selection": "per held-out site: (model, arm) with the best mean AUC in leave-one-site-out over the TRAINING "
                 "sites only; that single pick is the 'selected' score. All arms are also shown, but reading the "
                 "best of them would be peeking",
    "few_shot": {"k": [5, 10, 20], "draws": 20, "model": "logreg on sitez features, source + shots, the shots "
                 "re-weighted to carry half the total weight; also 'target only' = logreg on the shots alone",
                 "split": "target groups split in two halves per draw (both halves must hold both classes); shots "
                          "from half A, AUC on half B; zero-shot sitez model scored on the same half B for reference"},
    "self_train": {"rounds": 3, "thr": 0.9, "max_frac_per_side": 0.25},
    "events": {"bjtu": "date-grouped 3-fold (same folds as das_events.py, seed 0); features v2 (das_events, no "
                       "level) and v3 (richer, this file); v2-vs-v3 chosen by inner date-grouped CV on the training "
                       "days only; arms raw / self-train / per-day z (expected to HURT: each day holds 1-4 classes, "
                       "so per-day z removes class information) / few-shot (shots from half of the held-out fold's "
                       "recordings, scored on the other half)",
               "campus": "leave-one-recording-out over the 4 classes with >= 2 recordings (car, fence, longboard, "
                         "walk), 9-class prediction as in das_events.py; features: cell (v1 no-level), long-window "
                         "(this file: 10 s x 21 channels of 5.1 m at 250 Hz incl. apparent speed in m/s), and both "
                         "(pre-registered primary = both)"},
}
SEED = 0
FS_A, WIN_A, NCH_A = 30, 300, 9
CAP = 600
HGB = PREREG["models"]["hgb"]


# ============================================================================ helpers
def _sos(lo, hi, fs, order=4):
    nyq = fs / 2
    if hi >= nyq * 0.95:
        return butter(order, lo, btype="highpass", fs=fs, output="sos")
    return butter(order, [lo, hi], btype="bandpass", fs=fs, output="sos")


def _movavg(x, n, axis=-1):
    k = np.ones(n) / n
    return np.apply_along_axis(lambda v: np.convolve(v, k, mode="same"), axis, x)


def _recentre(x_ch, fs, c0, search_s=2.0, half=None):
    """Move the window centre to the 1-s 1-15 Hz energy peak of x_ch within +-search_s of c0 (label-blind)."""
    bp = sosfiltfilt(_sos(1.0, 15.0, fs), x_ch)
    e = np.convolve(bp ** 2, np.ones(int(fs)) / fs, mode="same")
    lo, hi = int(max(0, c0 - search_s * fs)), int(min(len(x_ch), c0 + search_s * fs + 1))
    c = lo + int(np.argmax(e[lo:hi]))
    if half is not None:
        c = int(np.clip(c, half, len(x_ch) - half))
    return c


def _detrend_rows(P):
    t = np.arange(P.shape[-1]) - (P.shape[-1] - 1) / 2
    P = P - P.mean(-1, keepdims=True)
    return P - np.outer(P @ t / (t @ t), t) if P.ndim == 2 else P - t * (P @ t) / (t @ t)


# ============================================================================ TRACK A patch builders
def granada_patches():
    import h5py
    P, y, grp, sub = [], [], [], []
    files = sorted(GRANADA_DIR.glob("*.minidas"))
    for k, f in enumerate(files):
        with h5py.File(f, "r") as h:
            fs = int(h.attrs["sampling_rate"])
            tr = np.asarray(h["traces"][()], np.float64)
            label = h["meta/label"][()]
            label = label.decode() if isinstance(label, bytes) else str(label)
        tr = tr - tr.mean(1, keepdims=True)
        bp = sosfiltfilt(_sos(1.0, 15.0, fs), tr, axis=1)
        ch = int(np.argmax(bp.var(1)))
        lo = int(np.clip(ch - NCH_A // 2, 0, max(0, tr.shape[0] - NCH_A)))
        sel = np.clip(np.arange(lo, lo + NCH_A), 0, tr.shape[0] - 1)
        n = int(10 * fs)
        e = np.convolve(bp[ch] ** 2, np.ones(fs) / fs, mode="same")
        c = int(np.clip(np.argmax(e), n // 2, tr.shape[1] - n // 2))
        w = tr[sel, c - n // 2:c - n // 2 + n]
        if w.shape[1] < n:
            w = np.pad(w, ((0, 0), (0, n - w.shape[1])), mode="edge")
        P.append(resample_poly(w, 3, 25, axis=1)[:, :WIN_A].astype(np.float32))
        y.append(int(f.name[0] in "CB")); grp.append(f.name[1:11]); sub.append(label)
        if k % 1000 == 0:
            print(f"  granada {k}/{len(files)}", flush=True)
    return dict(P=np.array(P), y=np.array(y), group=np.array(grp), sub=np.array(sub), dx=10.0)


def cfos_patches():
    from PIL import Image
    rng = np.random.default_rng(SEED)
    P, y, grp, sub = [], [], [], []
    files = sorted(CFOS_DIR.glob("*/das/das_*_.npy"))
    assert files and all(p.name.endswith("_.npy") for p in files)
    half = WIN_A // 2
    for f in files:
        a = np.load(f, allow_pickle=False)
        lab = np.array(Image.open(f.parent.parent / "labels" / f.name.replace("das_", "label_").replace(".npy", ".png")))
        mask = (lab.max(-1) if lab.ndim == 3 else lab) > 0
        assert a.shape == (40, 900) and mask.shape == (40, 900)
        hhmm = f.name.split("_")[1][:4]
        block = f"{hhmm[:2]}:{int(hhmm[2:]) // 10}0"
        for _ in range(12):
            c = int(rng.integers(4, 26))                     # patch c-4..c+4 inside channels 0-29
            t0 = int(rng.integers(half, 900 - half + 1))
            t = _recentre(a[c], FS_A, t0, half=half)
            if mask[c, max(0, t - 90):t + 90].any():
                lab_ = 1
            elif not mask[c - 4:c + 5, max(0, t - half - 15):t + half + 15].any():
                lab_ = 0
            else:
                lab_ = -1
            P.append(a[c - 4:c + 5, t - half:t + half].astype(np.float32))
            y.append(lab_); grp.append(block); sub.append({1: "vehicle", 0: "empty", -1: "ambiguous"}[lab_])
    print(f"  cfos: {len(files)} files, {dict(Counter(sub))}", flush=True)
    return dict(P=np.array(P), y=np.array(y), group=np.array(grp), sub=np.array(sub), dx=np.nan)


def _campus_lf(name):
    p = CAMPUS_LF / f"{name}.npz"
    if not p.exists():
        return None
    d = np.load(p, allow_pickle=False)
    return d["X"].astype(np.float64), float(d["fs"]), float(d["dx"])


def campus_patches(per_rec=150):
    """Track-A patches (9 x 10.2 m, 30 Hz) and event patches (21 x 5.1 m, 250 Hz) centred on das_events cells."""
    rng = np.random.default_rng(SEED)
    PA, PE, y, grp, sub, missing = [], [], [], [], [], []
    for f in sorted(CAMPUS_CELLS.glob("campus_*.npz")):
        d = np.load(f, allow_pickle=False)
        name, cls = str(d["name"]), str(d["cls"])
        lf = _campus_lf(name)
        if lf is None:
            missing.append(name)
            continue
        X, fs, dx = lf                                       # (T, vch) 250 Hz, 5.1 m
        X = X - np.median(X, 0)
        T, V = X.shape
        X10 = X[:, :V // 2 * 2].reshape(T, V // 2, 2).mean(2)     # 10.2 m
        tc = (d["rows"].astype(np.float64) * 2048 + 2048) / 20000 * fs
        vc = d["chans"] // 5
        half = int(5 * fs)
        ok = (tc - half - 2 * fs >= 0) & (tc + half + 2 * fs < T) & (vc >= 10) & (vc < V - 11)
        idx = np.flatnonzero(ok)
        idx = rng.choice(idx, size=min(per_rec, len(idx)), replace=False) if len(idx) else idx
        for i in sorted(idx):
            v = int(vc[i])
            t = _recentre(X[:, v], fs, int(tc[i]), half=half)
            v10 = int(np.clip(v // 2, 4, X10.shape[1] - 5))
            wa = X10[t - half:t + half, v10 - 4:v10 + 5].T
            PA.append(resample_poly(wa, 3, 25, axis=1)[:, :WIN_A].astype(np.float32))
            PE.append(X[t - half:t + half, v - 10:v + 11].T.astype(np.float32))
            y.append(int(cls == "car")); grp.append(name); sub.append(cls)
        print(f"  campus {cls:12s} {name}: {len(idx)} patches ({ok.sum()} cells inside the streamed part)", flush=True)
    return dict(P=np.array(PA), PE=np.array(PE), y=np.array(y), group=np.array(grp), sub=np.array(sub), dx=10.2,
                missing=np.array(missing))


# ============================================================================ TRACK A features (unit-free)
BANDS = {
    # PRIMARY (the only band all three sites share): CFOS was low-passed by its publishers at ~1 Hz (median PSD falls
    # 1e-2 -> 1e-6 between 0.9 and 1.9 Hz; checked label-blind before any score). In it a vehicle shows as the
    # quasi-static strain of its weight moving along the fibre - the classic DAS traffic signature.
    "common": dict(lo=0.1, hi=1.2, rel=((0.1, 0.3), (0.3, 0.6), (0.6, 1.2)), env_n=30, rise_n=60),
    # SECONDARY (campus + Granada only, CFOS has nothing there): 1-13.5 Hz surface waves / tyre-road noise.
    "hf": dict(lo=1.0, hi=13.5, rel=((1, 3), (3, 7), (7, 13.5)), env_n=15, rise_n=30),
}


def a_names(band):
    lo_hi = [f"relpow_{a:g}-{b:g}Hz" for a, b in BANDS[band]["rel"]]
    return lo_hi + ["spec_slope", "env_peak_over_median", "env_active_frac", "env_kurtosis", "onset_rise",
                    "wave_kurtosis", "spatial_extent", "spatial_contrast", "moveout_r2", "moveout_spearman",
                    "slant_stack_gain", "lag_sign_consistency", "adjacent_env_xcorr", "adjacent_wave_corr0",
                    "fk_offzero_share", "centre_vs_patch_energy"]


A_NAMES = a_names("common")
_SOS = {b: butter(4, [v["lo"], v["hi"]], btype="bandpass", fs=FS_A, output="sos") for b, v in BANDS.items()}


def feats_a(P: np.ndarray, band: str = "common") -> np.ndarray:
    """P: (9 channels, 300 samples) at 30 Hz, any units. Unit-free and polarity-free features of one band."""
    B = BANDS[band]
    P = _detrend_rows(np.asarray(P, np.float64))
    c = NCH_A // 2
    bp = sosfiltfilt(_SOS[band], P, axis=1)
    f, S = welch(P[c], fs=FS_A, nperseg=300, noverlap=150, detrend=False)
    keep = (f >= B["lo"]) & (f < B["hi"])
    f, S = f[keep], S[keep] + 1e-30
    tot = S.sum()
    rel = [np.log10(S[(f >= lo) & (f < hi)].sum() / tot + 1e-6) for lo, hi in B["rel"]]
    slope = float(np.polyfit(np.log10(f), np.log10(S), 1)[0])
    E = _movavg(bp ** 2, B["env_n"], axis=1) + 1e-30
    ec = E[c]
    med = np.median(ec)
    peak_med = np.log10(ec.max() / med)
    active = float(np.mean(ec > 0.5 * ec.max()))
    ekurt = float(kurtosis(ec))
    le = np.log10(ec)
    rn = B["rise_n"]
    rise = float(np.max(le[rn:] - le[:-rn]))
    wkurt = float(kurtosis(bp[c]))
    ch_e = E.mean(1)
    extent = float(np.mean(ch_e > 0.5 * ch_e.max()))
    contrast = float(np.log10(ch_e.max() / np.median(ch_e)))
    act = np.flatnonzero(ch_e > 0.25 * ch_e.max())
    tp = np.argmax(E, axis=1).astype(float)
    if len(act) >= 4 and np.ptp(tp[act]) > 0:
        r2 = float(np.corrcoef(act, tp[act])[0, 1] ** 2)
        sp = float(abs(spearmanr(act, tp[act])[0]))
    else:
        r2, sp = 0.0, 0.0
    L = np.log10(E)
    Ln = (L - L.mean(1, keepdims=True)) / (L.std(1, keepdims=True) + 1e-9)
    offs = np.arange(NCH_A) - c
    best0, best = None, -np.inf
    for s in range(-40, 41, 2):
        acc = np.zeros(WIN_A)
        cnt = np.zeros(WIN_A)
        for j, o in enumerate(offs):
            sh = s * o
            if abs(sh) >= WIN_A:
                continue
            if sh >= 0:
                acc[:WIN_A - sh] += Ln[j, sh:]; cnt[:WIN_A - sh] += 1
            else:
                acc[-sh:] += Ln[j, :WIN_A + sh]; cnt[-sh:] += 1
        ok = cnt >= NCH_A - 2
        v = np.max(acc[ok] / cnt[ok]) if ok.any() else -np.inf
        if s == 0:
            best0 = v
        elif v > best:
            best = v
    gain = float(best - best0)
    lags, xc = [], []
    for j in range(NCH_A - 1):
        a_, b_ = Ln[j], Ln[j + 1]
        cc = np.correlate(a_ - a_.mean(), b_ - b_.mean(), "full") / (len(a_) * a_.std() * b_.std() + 1e-12)
        mid = len(a_) - 1
        w = cc[mid - 90:mid + 91]
        lags.append(int(np.argmax(w)) - 90); xc.append(float(w.max()))
    lags = np.array(lags)
    nz = lags[lags != 0]
    lag_cons = float(max((nz > 0).sum(), (nz < 0).sum()) / len(lags)) if len(nz) else 0.0
    wcorr = float(np.mean([abs(np.corrcoef(bp[j], bp[j + 1])[0, 1]) for j in range(NCH_A - 1)]))
    F = np.abs(np.fft.fft2(bp * np.hanning(WIN_A)[None, :])) ** 2
    fk_off = float(1 - F[0].sum() / (F.sum() + 1e-30))
    cvp = float(np.log10(ch_e[c] / ch_e.mean()))
    out = rel + [slope, peak_med, active, ekurt, rise, wkurt, extent, contrast, r2, sp, gain, lag_cons,
                 float(np.mean(xc)), wcorr, fk_off, cvp]
    return np.nan_to_num(np.array(out, np.float32), nan=0.0, posinf=0.0, neginf=0.0)


def build_track_a(rebuild=False):
    CACHE.mkdir(parents=True, exist_ok=True)
    out = {}
    for s, fn in (("granada", granada_patches), ("cfos", cfos_patches), ("campus", campus_patches)):
        p = CACHE / f"trackA_{s}.npz"
        if p.exists() and not rebuild:
            d = np.load(p, allow_pickle=False)
            out[s] = {k: d[k] for k in d.files}
            continue
        t = time.time()
        print(f"[track A] {s}: building patches", flush=True)
        d = fn()
        d["F"] = np.array([feats_a(x, "common") for x in d["P"]], np.float32)
        d["F_hf"] = np.array([feats_a(x, "hf") for x in d["P"]], np.float32)
        np.savez_compressed(p, **d)
        out[s] = d
        print(f"[track A] {s}: {len(d['y'])} patches in {time.time() - t:.0f}s", flush=True)
    return out


# ============================================================================ normalisation, models, metrics
def robust_stats(X, pool):
    med = np.median(X[pool], 0)
    iqr = np.subtract(*np.percentile(X[pool], [75, 25], axis=0))
    iqr[iqr <= 1e-9] = 1.0
    return med, iqr / 1.349


def zscore(X, st):
    return np.clip((X - st[0]) / st[1], -8, 8)


def make_model(kind):
    if kind == "hgb":
        return HistGradientBoostingClassifier(**HGB)
    return make_pipeline(StandardScaler(), LogisticRegression(C=0.3, class_weight="balanced", max_iter=3000))


def fit(kind, X, y, w=None):
    m = make_model(kind)
    if w is None:
        return m.fit(X, y)
    if kind == "hgb":
        return m.fit(X, y, sample_weight=w)
    return m.fit(X, y, logisticregression__sample_weight=w)


def auc(y, p):
    y = np.asarray(y)
    return float(roc_auc_score(y, p)) if len(set(y.tolist())) == 2 else None


def bin_metrics(y, p, thr=0.5):
    y = np.asarray(y).astype(int)
    yh = (np.asarray(p) >= thr).astype(int)
    return {"n": int(len(y)), "roc_auc": auc(y, p),
            "balanced_accuracy": float(np.mean([(yh[y == c] == c).mean() for c in (0, 1) if (y == c).any()])),
            "catch_rate": float(yh[y == 1].mean()) if (y == 1).any() else None,
            "false_alarm_rate": float(yh[y == 0].mean()) if (y == 0).any() else None}


def _sqrtm(C, inv=False):
    w, V = np.linalg.eigh(C)
    w = np.clip(w, 1e-9, None)
    return (V * (w ** (-0.5 if inv else 0.5))) @ V.T


def coral(Xs, Xt, eps=1.0):
    Cs = np.cov(Xs, rowvar=False) + eps * np.eye(Xs.shape[1])
    Ct = np.cov(Xt, rowvar=False) + eps * np.eye(Xs.shape[1])
    return (Xs - Xs.mean(0)) @ _sqrtm(Cs, inv=True) @ _sqrtm(Ct) + Xt.mean(0)


def self_train(kind, Xs, ys, Xt, rounds=3, thr=0.9, max_frac_per_side=0.25):
    m = fit(kind, Xs, ys)
    for _ in range(rounds):
        p = m.predict_proba(Xt)[:, 1]
        cap = int(max_frac_per_side * len(Xt))
        pos = np.argsort(-p)[:cap]; pos = pos[p[pos] >= thr]
        neg = np.argsort(p)[:cap]; neg = neg[p[neg] <= 1 - thr]
        if not len(pos) and not len(neg):
            break
        Xa = np.vstack([Xs, Xt[pos], Xt[neg]])
        ya = np.concatenate([ys, np.ones(len(pos), int), np.zeros(len(neg), int)])
        m = fit(kind, Xa, ya)
    return m


# ============================================================================ binary cross-site engine
class Sites:
    """Per-site feature matrices for one binary task. raw = window-normalised features; z = per-site robust z on a
    label-blind pool (all candidate windows of that site, including unlabelled/ambiguous ones)."""

    def __init__(self, D: dict, key="F", cap=CAP, pool_n=3000):
        rng = np.random.default_rng(SEED)
        self.S = {}
        for s, d in D.items():
            X = np.nan_to_num(np.asarray(d[key], np.float64))
            n = len(X)
            pool = rng.choice(n, size=min(n, pool_n), replace=False)
            st = robust_stats(X, pool)
            keep = []
            for c in (0, 1):
                idx = np.flatnonzero(d["y"] == c)
                keep += list(rng.choice(idx, size=min(len(idx), cap), replace=False))
            keep = np.sort(np.array(keep, int))
            self.S[s] = dict(raw=X[keep], z=zscore(X[keep], st), y=np.asarray(d["y"])[keep].astype(int),
                             group=np.asarray(d["group"])[keep], sub=np.asarray(d["sub"])[keep],
                             counts={"vehicle": int((d["y"][keep] == 1).sum()), "not": int((d["y"][keep] == 0).sum()),
                                     "groups": int(len(set(np.asarray(d["group"])[keep].tolist())))})
        self.names = list(self.S)

    def predict(self, train, test, kind, arm):
        S = self.S
        if arm == "raw":
            Xs = np.vstack([S[s]["raw"] for s in train]); Xt = S[test]["raw"]
        else:
            Xs = np.vstack([S[s]["z"] for s in train]); Xt = S[test]["z"]
        ys = np.concatenate([S[s]["y"] for s in train])
        if arm == "coral":
            Xs = np.vstack([coral(S[s]["z"], Xt) for s in train])
        if arm == "selftrain":
            m = self_train(kind, Xs, ys, Xt, **PREREG["self_train"])
        else:
            m = fit(kind, Xs, ys)
        return m.predict_proba(Xt)[:, 1]

    def loso(self, kinds=("logreg", "hgb"), arms=("raw", "sitez", "coral", "selftrain")):
        out, P = {}, {}
        for kind in kinds:
            for arm in arms:
                for t in self.names:
                    p = self.predict([s for s in self.names if s != t], t, kind, arm)
                    P[(kind, arm, t)] = p
                    m = bin_metrics(self.S[t]["y"], p)
                    m["called_vehicle_by_class"] = {c: round(float((p[self.S[t]["sub"] == c] >= 0.5).mean()), 3)
                                                    for c in sorted(set(self.S[t]["sub"].tolist()))}
                    out.setdefault(f"{kind}/{arm}", {})[t] = m
        for k, v in out.items():
            v["mean_auc"] = float(np.mean([v[t]["roc_auc"] for t in self.names]))
        return out

    def selected(self, kinds=("logreg", "hgb"), arms=("raw", "sitez", "coral", "selftrain")):
        """Nested: pick (model, arm) by LOSO among the training sites only, score the pick once on the held-out."""
        out = {}
        for t in self.names:
            train = [s for s in self.names if s != t]
            if len(train) < 2:
                continue
            inner = {}
            for kind in kinds:
                for arm in arms:
                    a = []
                    for v in train:
                        tr = [s for s in train if s != v]
                        a.append(auc(self.S[v]["y"], self.predict(tr, v, kind, arm)))
                    inner[f"{kind}/{arm}"] = float(np.mean(a))
            pick = max(inner, key=inner.get)
            kind, arm = pick.split("/")
            p = self.predict(train, t, kind, arm)
            out[t] = {"pick": pick, "inner_auc": inner, "held_out": bin_metrics(self.S[t]["y"], p)}
        out["mean_auc"] = float(np.mean([out[t]["held_out"]["roc_auc"] for t in self.names if t in out]))
        return out

    def few_shot(self, ks=(5, 10, 20), draws=20):
        rng = np.random.default_rng(SEED + 1)
        out = {}
        for t in self.names:
            train = [s for s in self.names if s != t]
            Xs = np.vstack([self.S[s]["z"] for s in train]); ys = np.concatenate([self.S[s]["y"] for s in train])
            base = fit("logreg", Xs, ys)
            T = self.S[t]
            groups = np.array(sorted(set(T["group"].tolist())))
            res = {k: {"source_plus_shots": [], "target_only": [], "zero_shot_same_half": []} for k in ks}
            for _ in range(draws):
                for _try in range(200):
                    perm = rng.permutation(groups)
                    A, B = set(perm[:len(perm) // 2]), set(perm[len(perm) // 2:])
                    ia = np.flatnonzero(np.isin(T["group"], list(A))); ib = np.flatnonzero(np.isin(T["group"], list(B)))
                    if len(set(T["y"][ia])) == 2 and len(set(T["y"][ib])) == 2:
                        break
                else:
                    continue
                for k in ks:
                    shots = np.concatenate([rng.choice(ia[T["y"][ia] == c], size=min(k, (T["y"][ia] == c).sum()),
                                                       replace=False) for c in (0, 1)])
                    Xa = np.vstack([Xs, T["z"][shots]]); ya = np.concatenate([ys, T["y"][shots]])
                    w = np.concatenate([np.ones(len(ys)), np.full(len(shots), len(ys) / len(shots))])
                    m = fit("logreg", Xa, ya, w)
                    res[k]["source_plus_shots"].append(auc(T["y"][ib], m.predict_proba(T["z"][ib])[:, 1]))
                    mt = fit("logreg", T["z"][shots], T["y"][shots])
                    res[k]["target_only"].append(auc(T["y"][ib], mt.predict_proba(T["z"][ib])[:, 1]))
                    res[k]["zero_shot_same_half"].append(auc(T["y"][ib], base.predict_proba(T["z"][ib])[:, 1]))
            out[t] = {f"k={k}": {a: {"mean": float(np.mean(v)), "sd": float(np.std(v)), "draws": len(v)}
                                 for a, v in r.items() if v} for k, r in res.items()}
        for k in ks:
            out[f"mean_k={k}"] = {a: float(np.mean([out[t][f"k={k}"][a]["mean"] for t in self.names
                                                     if a in out[t][f"k={k}"]]))
                                  for a in ("source_plus_shots", "target_only", "zero_shot_same_half")}
        return out

    def univariate(self, names, which="z"):
        return {nm: {s: round(float(roc_auc_score(self.S[s]["y"], self.S[s][which][:, j])), 3) for s in self.names}
                for j, nm in enumerate(names)}

    def within(self, kind="logreg", which="z"):
        out = {}
        for s in self.names:
            X, y, g = self.S[s][which], self.S[s]["y"], self.S[s]["group"]
            k = min(5, len(set(g[y == 1])), len(set(g[y == 0])))
            if k < 2:
                out[s] = None
                continue
            p = np.zeros(len(y))
            for tr, te in StratifiedGroupKFold(n_splits=k, shuffle=True, random_state=SEED).split(X, y, g):
                p[te] = fit(kind, X[tr], y[tr]).predict_proba(X[te])[:, 1]
            out[s] = auc(y, p)
        return out


# ============================================================================ DIAGNOSIS
def diagnose_v1():
    """Why v1 inverted: what the 'generic' features physically mean per site, which flip, and Xihua's session."""
    out = {}
    rates = {"campus": 20000, "granada": 250, "cfos": 30, "xihua": 5000}
    win = {"campus": 0.2048, "granada": 10.0, "cfos": 10.0, "xihua": 0.5}
    edges = [1 / 32, 1 / 16, 1 / 8, 1 / 4, 1 / 2, 1.0]
    out["same_feature_different_physics"] = {
        s: {"relpow_octaves_in_Hz": [f"{lo * rates[s] / 2:.3g}-{hi * rates[s] / 2:.3g}" for lo, hi in
                                     zip(edges[:-1], edges[1:])], "window_s": win[s],
            "lowest_resolvable_Hz": round(1 / win[s], 2)} for s in rates}
    out["units_and_preprocessing"] = {
        "campus": "OptaSense 'Single Pulse' RawData int16 (phase-like, per-channel offsets ~-24,000 counts, no wraps "
                  "seen), 20 kHz, 1.02 m channels; labels are bitmap cells; v1 used 0.2-s snippets of ONE channel",
        "granada": "miniDAS float64 nanostrain (scale_factor 10), 250 Hz, gauge 10 m, 10 m channels; every file is one "
                   "DETECTED event cut by the publisher's detector; negatives are pedestrian events",
        "cfos": "float64 already processed by the authors (per channel ~zero mean, std ~0.2, |x| < 2): units unknown, "
                "30 Hz, 40 channels of unknown spacing; negatives are EMPTY road (no event at all)",
        "xihua": "raw phi-OTDR INTENSITY counts (Rayleigh backscatter level ~29,400 with fading), 5 kHz, one channel, "
                 "0.5-s rows; negatives are noise / hammering / rain / fan / '0samples'"}
    # v1 univariate directions
    v1 = json.loads((ROOT / "modules/leak/results_das_vehicle_xsite.json").read_text())
    uni = v1["univariate_auc_generic"]
    flips = {}
    for f, d in uni.items():
        hi = [s for s, a in d.items() if a >= 0.6]
        lo = [s for s, a in d.items() if a <= 0.4]
        if hi and lo:
            flips[f] = {"vehicle_HIGHER_at": hi, "vehicle_LOWER_at": lo, "auc": d}
    out["v1_features_that_flip_direction"] = flips
    out["v1_flip_count"] = f"{len(flips)} of {len(uni)} generic features point opposite ways at different sites"
    # Xihua session / acquisition statistics per class
    import pandas as pd
    files = sorted(XIHUA_DIR.glob("*.csv")) + sorted(XIHUA_DIR.glob("20231221*/*.csv"))
    names = {"#U6c7d#U8f66": "car", "#U566a#U58f00": "noise", "#U9524#U51fb": "hammer", "#U4e0b#U96e8": "rain",
             "#U98ce#U6247": "fan", "0samples": "label0"}
    per = {}
    for f in files:
        cls = next((v for k, v in names.items() if k in f.name), None) or ("hammer" if "U9524#U51fb" in f.parent.name
                                                                             else None)
        if cls is None:
            continue
        a = pd.read_csv(f, header=None, dtype=np.float64).values[:, :2500]
        jump = np.median(np.abs(a[1:, 0] - a[:-1, -1])) / np.abs(np.diff(a, axis=1)).mean()
        per.setdefault(cls, []).append([a.mean(), np.median(a.std(1)), jump, float((a >= 29990).mean()),
                                        float((a.min(1) < 20000).mean())])
    out["xihua_by_class"] = {c: {"files": len(v), "mean_level_counts": round(float(np.mean([r[0] for r in v]))),
                                 "median_row_std_counts": round(float(np.mean([r[1] for r in v])), 1),
                                 "row_boundary_jump_over_within_step": round(float(np.mean([r[2] for r in v])), 2),
                                 "share_samples_at_ceiling_29990": round(float(np.mean([r[3] for r in v])), 4),
                                 "share_rows_dipping_below_20000": round(float(np.mean([r[4] for r in v])), 3)}
                             for c, v in per.items()}
    out["xihua_reading"] = (
        "Car rows sit 4,500-6,000 counts BELOW every other class's backscatter level, swing 13-23x more (40% of car rows dip below 20,000 counts; no other class except label0 does), and are "
        "NOT consecutive cuts of one record (jump between rows ~10x a normal sample step, vs ~0.8 for the "
        "continuous noise/hammer files). They come from a separate acquisition (other date, other operating point) "
        "and an intensity (not phase) phi-OTDR, whose response to strain is non-linear (fading). Inside Xihua the "
        "label is therefore 'which recording session', and the level alone separates it (v1 level-only AUC 0.97). "
        "Nothing learnt from strain/phase DAS at Brno, Granada or Tel Aviv can be expected to map onto it.")
    out["why_the_scores_inverted"] = [
        "1. The v1 'generic' frequency axis is a fraction of Nyquist, so one feature is a different physical band at "
        "each site: the lowest octave is 312-625 Hz at campus, 78-156 Hz at Xihua, 3.9-7.8 Hz at Granada and "
        "0.47-0.94 Hz at CFOS. 'Vehicle = more low-band share' is a statement about different physics at each site.",
        "2. 'Not vehicle' means different things: other ACTIVE events at campus (walking, fence, longboard...), "
        "pedestrian EVENTS at Granada, an EMPTY road at CFOS, and noise/hammer/rain/fan at Xihua. Against hammering "
        "(impulsive, broadband) a car is the smoother, lower-frequency class; against an empty road it is the "
        "peakier, higher-energy class; against pedestrians it is the less impulsive one. Shape features therefore "
        "flip sign with the negative class.",
        "3. Window cuts: 0.2 s (campus) and 0.5 s (Xihua) cannot contain a vehicle pass in the 1-20 Hz band (lowest "
        "resolvable frequency 5 Hz and 2 Hz); Granada windows are detector-triggered and centred on the event peak; "
        "CFOS windows were random. Envelope features (peak, active fraction) mean different things per cut.",
        "4. Units / sensing: strain (Granada), phase-like raw counts (campus), author-normalised (CFOS), intensity "
        "with fading (Xihua). Strain vs strain-rate alone tilts every spectrum by f^2; intensity phi-OTDR is not even "
        "linear in strain. Per-site z-scoring removes offsets but not these shape changes.",
        "5. Xihua's vehicle label is a session fingerprint (see xihua_by_class): leaving Xihua out, the model trained "
        "on the other three learns 'vehicle = relatively higher-frequency/flatter' (true-ish vs pedestrians and "
        "empty road), while Xihua's car session is the low-level, large-swing, low-frequency one -> AUC 0.07 (a consistent flip)."]
    return out


# ============================================================================ v1 4-site generic + HF snippet pair
def v1_generic_sites():
    D = {}
    for s in ("campus", "granada", "cfos", "xihua"):
        d = np.load(V1_CACHE / f"{s}.npz", allow_pickle=False)
        D[s] = {k: d[k] for k in ("G", "M", "y", "group", "sub")}
    return D


# ============================================================================ EVENT TYPES
def _mc_scores(y, yhat, classes):
    present = [c for c in classes if (y == c).any()]
    rec = {c: float((yhat[y == c] == c).mean()) for c in present}
    return {"n": int(len(y)), "accuracy": float((y == yhat).mean()), "macro_recall": float(np.mean(list(rec.values()))),
            "per_class_recall": rec}


def _hgb_mc():
    return HistGradientBoostingClassifier(learning_rate=0.06, max_iter=300, max_leaf_nodes=31, min_samples_leaf=20,
                                          l2_regularization=1.0, class_weight="balanced", random_state=0)


def bjtu_v3_features(a: np.ndarray) -> np.ndarray:
    """Richer unit-free BJTU features from the raw 10000 x 12 sample (no absolute level, no DC)."""
    x = a.astype(np.float64)
    x = x - x.mean(0)
    n = len(x)
    spec = np.abs(np.fft.rfft(x * np.hanning(n)[:, None], axis=0)) ** 2
    edges = np.unique(np.geomspace(2, spec.shape[0], 25).astype(int))
    bands = np.stack([spec[lo:hi].sum(0) for lo, hi in zip(edges[:-1], edges[1:])]) + 1e-12
    tot = bands.sum(0)
    j = int(np.argmax(tot))
    rel_j = np.log10(bands[:, j] / tot[j])
    rel_all = np.log10(bands.sum(1) / tot.sum())                       # whole-patch spectral shape
    lt = np.log10(tot)
    sp_profile = np.sort(lt - lt.max())[::-1][:6]                     # spatial decay (sorted, unit-free)
    s = x[:, j]
    env = np.log10(np.square(s).reshape(100, -1).mean(1) + 1e-12)
    env = env - np.median(env)
    q = np.percentile(env, [10, 50, 90, 99])
    ac = np.correlate(env - env.mean(), env - env.mean(), "full")[99:]
    ac = ac / (ac[0] + 1e-12)
    ms = np.abs(np.fft.rfft(env - env.mean())) ** 2                   # envelope modulation spectrum
    me = np.unique(np.geomspace(1, len(ms) - 1, 7).astype(int))
    mod = np.log10(np.array([ms[lo:hi].sum() for lo, hi in zip(me[:-1], me[1:])]) / (ms[1:].sum() + 1e-12) + 1e-9)
    # spatial coherence of envelopes across positions
    E = np.log10(np.square(x).reshape(100, -1, x.shape[1]).mean(1) + 1e-12)
    E = (E - E.mean(0)) / (E.std(0) + 1e-9)
    cc = np.corrcoef(E.T)
    adj = np.nanmean([cc[i, i + 1] for i in range(x.shape[1] - 1)])
    nb = [k for k in (j - 1, j + 1) if 0 <= k < x.shape[1]]
    ccj = np.nanmean([cc[j, k] for k in nb])
    d = np.diff(s)
    return np.nan_to_num(np.concatenate([
        rel_j, rel_all, sp_profile, q, [q[3] - q[1], np.mean(env > q[1] + 0.5 * (env.max() - q[1]))],
        [float(np.max(ac[2:50])), float(np.argmax(ac[2:50]) + 2), float(np.min(ac[1:50]))], mod,
        [adj, ccj, float(kurtosis(s)), float(kurtosis(d)), np.log10(np.abs(d).max() / (d.std() + 1e-12)),
         np.mean(np.abs(np.diff(np.sign(s))) > 0), np.std(lt), np.mean(lt > lt.max() - 0.5)]]).astype(np.float32))


def build_bjtu_v3(rebuild=False):
    import scipy.io as sio
    p = CACHE / "bjtu_v3.npz"
    if p.exists() and not rebuild:
        d = np.load(p, allow_pickle=False)
        return {k: d[k] for k in d.files}
    X, paths = [], []
    for f in sorted(BJTU_DIR.glob("*/*/*.mat")):
        if f.stat().st_size == 0:
            continue
        try:
            a = sio.loadmat(f)["data"]
        except Exception:
            continue
        if a.shape != (10000, 12):
            continue
        X.append(bjtu_v3_features(a)); paths.append(str(f.relative_to(BJTU_DIR)))
    d = dict(X=np.array(X), path=np.array(paths))
    CACHE.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(p, **d)
    return d


def bjtu_eval():
    from modules.leak import das_events as ev
    B = ev.build_bjtu()
    V3 = build_bjtu_v3()
    assert list(V3["path"]) == list(B["path"]), "BJTU v3 rows must align with das_events rows"
    y, rid = B["y"], B["rid"]
    date = np.array([r[:6] for r in rid])
    classes = sorted(set(y.tolist()))
    sets = {"v2": np.nan_to_num(B["X"][:, [i for i in range(B["X"].shape[1]) if i not in ev.BJTU_LEVEL]]),
            "v3": np.nan_to_num(V3["X"])}
    sets["v2+v3"] = np.hstack([sets["v2"], sets["v3"]])
    cv = StratifiedGroupKFold(n_splits=3, shuffle=True, random_state=0)      # same folds as das_events.py
    folds = list(cv.split(sets["v2"], y, date))
    res = {"classes_per_day": {d: sorted(set(y[date == d].tolist())) for d in sorted(set(date.tolist()))},
           "folds": [{"test_days": sorted(set(date[b].tolist())), "n_test": int(len(b))} for _, b in folds]}
    # ---- nested choice of feature set by inner date-grouped CV on the training days
    yhat = {k: np.empty(len(y), object) for k in ("v2", "v3", "v2+v3", "selected", "selftrain_selected",
                                                  "per_day_z_selected")}
    picks = []
    for a, b in folds:
        inner = {}
        icv = StratifiedGroupKFold(n_splits=3, shuffle=True, random_state=1)
        for name in ("v2", "v3", "v2+v3"):
            X = sets[name]
            acc = []
            for ia, ib in icv.split(X[a], y[a], date[a]):
                m = _hgb_mc().fit(X[a][ia], y[a][ia])
                acc.append(float((m.predict(X[a][ib]) == y[a][ib]).mean()))
            inner[name] = float(np.mean(acc))
        pick = max(inner, key=inner.get)
        picks.append({"inner_accuracy": inner, "pick": pick})
        for name in ("v2", "v3", "v2+v3"):
            yhat[name][b] = _hgb_mc().fit(sets[name][a], y[a]).predict(sets[name][b])
        X = sets[pick]
        yhat["selected"][b] = yhat[pick][b]
        # self-training on the unseen days (unlabelled), multi-class: add confident target predictions
        m = _hgb_mc().fit(X[a], y[a])
        Xa, ya = X[a], y[a]
        for _ in range(PREREG["self_train"]["rounds"]):
            pr = m.predict_proba(X[b])
            conf = pr.max(1)
            sel = np.flatnonzero(conf >= PREREG["self_train"]["thr"])
            sel = sel[np.argsort(-conf[sel])][:int(PREREG["self_train"]["max_frac_per_side"] * 2 * len(b))]
            Xa = np.vstack([X[a], X[b][sel]]); ya = np.concatenate([y[a], m.classes_[pr[sel].argmax(1)]])
            m = _hgb_mc().fit(Xa, ya)
        yhat["selftrain_selected"][b] = m.predict(X[b])
        # per-day z (negative control): every day z-scored on its own windows, label-blind
        Xz = X.copy()
        for d_ in set(date.tolist()):
            r = date == d_
            Xz[r] = zscore(X[r], robust_stats(X[r], np.arange(r.sum())))
        yhat["per_day_z_selected"][b] = _hgb_mc().fit(Xz[a], y[a]).predict(Xz[b])
    res["feature_choice_per_fold"] = picks
    res["held_out_days"] = {k: _mc_scores(y, v.astype(str), classes) for k, v in yhat.items()}
    res["chance_majority"] = float(max(Counter(y.tolist()).values()) / len(y))
    # ---- few-shot: k per class from half of the held-out fold's recordings, scored on the other half
    rng = np.random.default_rng(SEED + 2)
    fs_res = {}
    for k in (5, 10, 20):
        accs, base_accs = [], []
        for fi, (a, b) in enumerate(folds):
            X = sets[picks[fi]["pick"]]
            recs = np.array(sorted(set(rid[b].tolist())))
            for _ in range(10):
                perm = rng.permutation(recs)
                A = np.isin(rid[b], perm[:len(perm) // 2]); Bm = ~A
                ia, ib = b[A], b[Bm]
                shots = np.concatenate([rng.choice(ia[y[ia] == c], size=min(k, (y[ia] == c).sum()), replace=False)
                                        for c in classes if (y[ia] == c).any()])
                w = np.concatenate([np.ones(len(a)), np.full(len(shots), max(1.0, len(a) / (4 * len(shots))))])
                m = _hgb_mc().fit(np.vstack([X[a], X[shots]]), np.concatenate([y[a], y[shots]]), sample_weight=w)
                accs.append(float((m.predict(X[ib]) == y[ib]).mean()))
                base_accs.append(float((yhat[picks[fi]["pick"]][ib] == y[ib]).mean()))
        fs_res[f"k={k}"] = {"accuracy_mean": float(np.mean(accs)), "sd": float(np.std(accs)),
                            "zero_shot_same_half": float(np.mean(base_accs)), "draws": len(accs)}
    res["few_shot"] = fs_res
    res["few_shot_note"] = ("shots weighted so they carry ~20% of the training weight; shots and scored windows come "
                            "from different recordings of the held-out days")
    return res


# ---- campus event types: long-window features
E_NAMES = ["e_relpow_1-3", "e_relpow_3-8", "e_relpow_8-20", "e_relpow_20-50", "e_relpow_50-100", "e_spec_slope",
           "e_env_peak_med", "e_env_active", "e_env_kurt", "e_cadence_strength", "e_cadence_period_s",
           "e_speed_mps", "e_moveout_r2", "e_extent_m", "e_spatial_contrast", "e_adj_corr", "e_wave_kurt",
           "e_quasistatic_ratio"]


def feats_event(P: np.ndarray, fs=250.0, dx=5.1) -> np.ndarray:
    """P: (21 channels of 5.1 m, 2500 samples at 250 Hz). Unit-free + physical (speed m/s, extent m) features."""
    P = _detrend_rows(np.asarray(P, np.float64))
    c = P.shape[0] // 2
    f, S = welch(P[c], fs=fs, nperseg=512, noverlap=256, detrend=False)
    keep = (f >= 1) & (f < 100)
    f, S = f[keep], S[keep] + 1e-30
    tot = S.sum()
    rel = [np.log10(S[(f >= lo) & (f < hi)].sum() / tot + 1e-6) for lo, hi in
           ((1, 3), (3, 8), (8, 20), (20, 50), (50, 100))]
    slope = float(np.polyfit(np.log10(f), np.log10(S), 1)[0])
    bp = sosfiltfilt(_sos(2.0, 100.0, fs), P, axis=1)
    E = _movavg(bp ** 2, int(0.1 * fs), axis=1) + 1e-30
    ec = E[c]
    med = np.median(ec)
    # cadence: envelope autocorrelation peak at 0.25-1.5 s
    le = np.log10(ec[::5])                                           # 50 Hz
    le = le - le.mean()
    ac = np.correlate(le, le, "full")[len(le) - 1:]
    ac = ac / (ac[0] + 1e-12)
    lo_, hi_ = int(0.25 * 50), int(1.5 * 50)
    k = int(np.argmax(ac[lo_:hi_])) + lo_
    # apparent speed from 1-s smoothed envelope peak times across active channels
    Es = _movavg(bp ** 2, int(1.0 * fs), axis=1)
    ch_e = Es.mean(1)
    act = np.flatnonzero(ch_e > 0.25 * ch_e.max())
    tp = np.argmax(Es, axis=1) / fs
    if len(act) >= 4 and np.ptp(tp[act]) > 0:
        A = np.vstack([act * dx, np.ones(len(act))]).T
        sl, _ = np.linalg.lstsq(A, tp[act], rcond=None)[0]
        r2 = float(np.corrcoef(act, tp[act])[0, 1] ** 2)
        speed = float(np.clip(1 / (abs(sl) + 1e-6), 0, 60))
    else:
        r2, speed = 0.0, 0.0
    extent = float((ch_e > 0.5 * ch_e.max()).sum() * dx)
    lfp = sosfiltfilt(butter(4, [0.2, 1.0], btype="bandpass", fs=fs, output="sos"), P[c])
    out = rel + [slope, np.log10(ec.max() / med), float(np.mean(ec > 0.5 * ec.max())), float(kurtosis(ec)),
                 float(ac[k]), k / 50, speed, r2, extent, float(np.log10(ch_e.max() / np.median(ch_e))),
                 float(np.mean([np.corrcoef(bp[j], bp[j + 1])[0, 1] for j in range(P.shape[0] - 1)])),
                 float(kurtosis(bp[c])), float(np.log10(lfp.std() / (bp[c].std() + 1e-30) + 1e-12))]
    return np.nan_to_num(np.array(out, np.float32), nan=0.0, posinf=0.0, neginf=0.0)


def campus_event_eval(A_campus):
    """LORO, 9-class, over the campus patches (centred on the same das_events cells); cell vs long vs both."""
    from modules.leak import das_events as ev
    # cell features for the same cells: recompute from the cached raw windows by matching (row, chan)
    cellF = {}
    for f in sorted(CAMPUS_CELLS.glob("campus_*.npz")):
        d = np.load(f, allow_pickle=False)
        fc = FEAT / "das-events" / f"feats_{ev.FEAT_VERSION}" / f.name
        F = np.load(fc)["X"] if fc.exists() else np.array([ev.cell_features(w, int(c)) for w, c in
                                                            zip(d["W"], d["col"])], np.float32)
        cellF[str(d["name"])] = (d["rows"], d["chans"], F)
    # rebuild the cell index for each patch: campus_patches drew sorted indices with the same rng; redo the draw
    rng = np.random.default_rng(SEED)
    Fc, keep_names = [], []
    for f in sorted(CAMPUS_CELLS.glob("campus_*.npz")):
        d = np.load(f, allow_pickle=False)
        name = str(d["name"])
        lf = _campus_lf(name)
        if lf is None:
            continue
        X, fs, dx = lf
        T, V = X.shape
        tc = (d["rows"].astype(np.float64) * 2048 + 2048) / 20000 * fs
        vc = d["chans"] // 5
        half = int(5 * fs)
        ok = (tc - half - 2 * fs >= 0) & (tc + half + 2 * fs < T) & (vc >= 10) & (vc < V - 11)
        idx = np.flatnonzero(ok)
        idx = rng.choice(idx, size=min(150, len(idx)), replace=False) if len(idx) else idx
        for i in sorted(idx):
            Fc.append(cellF[name][2][i]); keep_names.append(name)
    Fc = np.nan_to_num(np.array(Fc))
    assert list(keep_names) == list(A_campus["group"]), "cell/patch alignment broken"
    Fc = Fc[:, [i for i in range(Fc.shape[1]) if i not in ev.LEVEL_COLS]]
    Fe = np.array([feats_event(p) for p in A_campus["PE"]], np.float32)
    y, rec = A_campus["sub"].astype(str), A_campus["group"]
    classes = sorted(set(y.tolist()))
    n_rec = {c: len(set(rec[y == c])) for c in classes}
    multi = [c for c in classes if n_rec[c] >= 2]
    sets = {"cell_v1_no_level": Fc, "long_window": Fe, "both (pre-registered primary)": np.hstack([Fc, Fe])}
    res = {"patches": int(len(y)), "per_class": dict(Counter(y.tolist())), "tested_classes": multi,
           "recordings_missing_long_data": A_campus["missing"].tolist(), "feature_names_long": E_NAMES}
    for name, X in sets.items():
        yhat = np.empty(len(y), object); mask = np.zeros(len(y), bool); base = np.empty(len(y), object)
        for r in sorted(set(rec[np.isin(y, multi)].tolist())):
            te = rec == r
            yhat[te] = _hgb_mc().fit(X[~te], y[~te]).predict(X[te]); mask |= te
            base[te] = Counter(y[~te].tolist()).most_common(1)[0][0]
        res[name] = _mc_scores(y[mask], yhat[mask].astype(str), classes)
        res.setdefault("majority_class", _mc_scores(y[mask], base[mask].astype(str), classes))
    # speed sanity (label-aware description only, not a score): median apparent speed per class
    j = E_NAMES.index("e_speed_mps")
    res["median_apparent_speed_mps_by_class"] = {c: round(float(np.median(Fe[y == c, j])), 2) for c in classes}
    return res


# ============================================================================ run
def _summ_loso(L):
    return {k: {**{s: round(v[s]["roc_auc"], 3) for s in v if s != "mean_auc"}, "mean": round(v["mean_auc"], 3)}
            for k, v in L.items()}


def run():
    t0 = time.time()
    res = {"question": "fibre event models on sites/days never seen: diagnosis, physically matched re-cut, "
                       "unsupervised adaptation, few-shot calibration",
           "prereg": PREREG}
    print("[diagnosis]", flush=True)
    res["diagnosis"] = diagnose_v1()

    # ---- v1 four-site generic features with the new arms
    print("[v1 generic 4 sites + arms]", flush=True)
    G = Sites({s: dict(d, F=d["G"]) for s, d in v1_generic_sites().items()})
    L = G.loso()
    res["four_site_generic"] = {"loso": L, "loso_auc": _summ_loso(L), "selected": G.selected(),
                                "few_shot": G.few_shot(), "counts": {s: G.S[s]["counts"] for s in G.names}}
    # ---- high-rate snippet pair (campus 0.2 s <-> xihua 0.5 s, common 5 kHz, 20-2500 Hz)
    V = v1_generic_sites()
    H = Sites({s: dict(V[s], F=V[s]["M"]) for s in ("campus", "xihua")})
    res["hf_snippet_pair"] = {"loso_auc": _summ_loso(H.loso()), "few_shot": H.few_shot()}

    # ---- track A
    print("[track A]", flush=True)
    A = build_track_a()
    S = Sites({s: A[s] for s in ("campus", "granada", "cfos")})
    LA = S.loso()
    res["track_a"] = {"features": A_NAMES, "counts": {s: S.S[s]["counts"] for s in S.names},
                      "campus_recordings_missing": A["campus"]["missing"].tolist(),
                      "loso": LA, "loso_auc": _summ_loso(LA), "selected": S.selected(), "few_shot": S.few_shot(),
                      "within_site_grouped_cv_auc_logreg": S.within(),
                      "univariate_auc_sitez": S.univariate(A_NAMES)}
    uni = res["track_a"]["univariate_auc_sitez"]
    res["track_a"]["features_consistent_direction"] = [
        f for f, d in uni.items() if all(a >= 0.55 for a in d.values()) or all(a <= 0.45 for a in d.values())]
    res["track_a"]["features_flipping"] = [
        f for f, d in uni.items() if any(a >= 0.6 for a in d.values()) and any(a <= 0.4 for a in d.values())]
    print(json.dumps(res["track_a"]["loso_auc"], indent=1), flush=True)
    # secondary: campus <-> Granada in 1-13.5 Hz (CFOS has no energy there)
    H2 = Sites({s: dict(A[s], F=A[s]["F_hf"]) for s in ("campus", "granada")})
    res["track_a_hf_pair"] = {"features": a_names("hf"), "loso_auc": _summ_loso(H2.loso()),
                              "few_shot": H2.few_shot(), "univariate_auc_sitez": H2.univariate(a_names("hf"))}
    print(json.dumps(res["track_a_hf_pair"]["loso_auc"], indent=1), flush=True)

    # ---- event types
    print("[events: campus]", flush=True)
    res["events_campus"] = campus_event_eval(A["campus"])
    print("[events: bjtu]", flush=True)
    res["events_bjtu"] = bjtu_eval()
    res["minutes_total"] = round((time.time() - t0) / 60, 2)
    RESULTS.write_text(json.dumps(res, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    print(f"results -> {RESULTS}")
    return res


def post_hoc():
    """NOT pre-registered (added after the pre-registered results were seen): per held-out site keep only the track-A
    features whose single-feature AUC points the same way at BOTH training sites; logreg on sitez features.
    Uses no held-out labels, but is a second look - reported as exploratory and appended to the results JSON."""
    A = build_track_a()
    S = Sites({s: A[s] for s in ("campus", "granada", "cfos")})
    out = {}
    for t in S.names:
        tr = [s for s in S.names if s != t]
        u = {s: np.array([roc_auc_score(S.S[s]["y"], S.S[s]["z"][:, j]) for j in range(S.S[s]["z"].shape[1])])
             for s in tr}
        keep = np.flatnonzero(np.all([u[s] >= 0.55 for s in tr], 0) | np.all([u[s] <= 0.45 for s in tr], 0))
        Xs = np.vstack([S.S[s]["z"][:, keep] for s in tr]); ys = np.concatenate([S.S[s]["y"] for s in tr])
        p = fit("logreg", Xs, ys).predict_proba(S.S[t]["z"][:, keep])[:, 1]
        out[t] = {"kept": [A_NAMES[j] for j in keep], "auc": round(auc(S.S[t]["y"], p), 3)}
    r = json.loads(RESULTS.read_text())
    r["post_hoc_exploratory"] = {"note": post_hoc.__doc__.split("\n")[0] + " ... exploratory only",
                                 "track_a_sign_agreement_filter": out,
                                 "mean_auc": float(np.mean([v["auc"] for v in out.values()]))}
    RESULTS.write_text(json.dumps(r, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    print(json.dumps(r["post_hoc_exploratory"], indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--build-only", action="store_true")
    ap.add_argument("--post-hoc", action="store_true")
    a = ap.parse_args()
    if a.post_hoc:
        post_hoc()
        return
    if a.build_only:
        build_track_a(a.rebuild)
        build_bjtu_v3(a.rebuild)
        return
    run()


if __name__ == "__main__":
    main()
