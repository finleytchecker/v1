"""Leak / no-leak from real water-main acoustic recordings: V1's first honest test.

Three real datasets, read into one table of 1-second clips at a common 4096 Hz:
  * hongkong  - buried mains in Hong Kong (hydrophones + noise loggers, WAV). Leak recorded when reported,
                no-leak at the same area after repair. The MEMS accelerometer xlsx files are read too, but kept
                apart (their sample rate is not stated), and scored only on their own.
  * dongguan  - Dongguan leak-training base, 1-s clips at 8 kHz: leak / no-leak / environmental noise (noise -> no-leak).
  * testbed   - Aghashahi/Sela/Banks lab testbed hydrophones (.raw int32 in a zip, 8 kHz): 4 leak types vs no-leak.

Honesty rules used throughout:
  * Whole recordings (and where known, whole sites / loggers) go to either train or test, never split.
  * Features only use 20-1600 Hz, below every anti-alias edge, so the original sample rate (which differs
    between leak and no-leak files in Hong Kong) is harder to "hear".
  * Downloads are data only: WAV via scipy, CSV via csv, xlsx via openpyxl (read-only, values only),
    the zip is read member by member in memory and never extracted or executed.

    python -m modules.leak.pipe_acoustic            # build features (cached), run every evaluation, log records
    python -m modules.leak.pipe_acoustic --rebuild  # re-read the raw data
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "2")                     # another long benchmark shares this machine

import argparse
import csv
import io
import json
import re
import time
import warnings
import zipfile
from fractions import Fraction
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import signal as sps
from scipy.fft import dct
from scipy.io import wavfile
from scipy.stats import kurtosis, skew
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedGroupKFold

from engine.config import PROJECT_ROOT

REAL = PROJECT_ROOT / "data" / "real"
HK_DIR = REAL / "leak-wdn-hongkong-field-acoustic-mendeley"
DG_DIR = REAL / "leak-wdn-dongguan-acoustic-zenodo"
TB_ZIP = REAL / "other" / "leak-waterpipe-hydrophone-mendeley" / "file_downloaded"
SH_DIR = REAL / "leak-sheffield-cid-mdpe-orda" / "x" / "Acoustic Data (Leakage Experiments)" / "All_Data"
VN_DIR = REAL / "leak-vietnam-vwpl-preview-zenodo" / "x" / "VWPL_AD_Preview_v1.0" / "preview"
FEAT_DIR = PROJECT_ROOT / "data" / "features" / "leak-pipe-acoustic"
RESULTS = Path(__file__).resolve().parent / "results_pipe_acoustic.json"
PROJECT = "Pipe leaks (acoustic)"

SR = 4096                     # common rate: Hong Kong files are 4096 Hz, so nothing can go higher
WIN = SR                      # 1-s windows (Dongguan clips are 1 s)
MAX_WIN = 20                  # at most 20 windows per recording, so long files do not dominate
F_LO, F_HI = 20.0, 1600.0     # features only see this band
N_BANDS, N_MEL, N_CEP, N_FRAMES = 16, 24, 13, 8
SOURCES = ("hongkong", "dongguan", "testbed", "sheffield", "vietnam")
HGB = dict(learning_rate=0.05, max_iter=200, max_leaf_nodes=15, min_samples_leaf=20, l2_regularization=1.0,
           class_weight="balanced", random_state=0)
MAX_MEMBER = 50_000_000       # refuse absurd zip members / files

warnings.filterwarnings("ignore", category=wavfile.WavFileWarning)


# --------------------------------------------------------------------------------------------- audio helpers
def _resample(x: np.ndarray, sr: float) -> np.ndarray:
    """Polyphase resample to SR. "8092 Hz" in the Hong Kong headers is taken as 8192 (README caveat)."""
    sr = 8192 if int(round(sr)) == 8092 else int(round(sr))
    if sr == SR:
        return x
    f = Fraction(SR, sr).limit_denominator(1000)
    return sps.resample_poly(x, f.numerator, f.denominator)


def _windows(x: np.ndarray) -> list[np.ndarray]:
    n = len(x) // WIN
    if n == 0:
        return []
    idx = np.arange(n) if n <= MAX_WIN else np.unique(np.linspace(0, n - 1, MAX_WIN).round().astype(int))
    return [x[i * WIN:(i + 1) * WIN] for i in idx]


def _read_wav(path: Path) -> tuple[np.ndarray, int]:
    if path.stat().st_size > MAX_MEMBER:
        raise ValueError(f"file too large: {path}")
    sr, x = wavfile.read(path)
    x = np.asarray(x, dtype=np.float64)
    if x.ndim > 1:
        x = x.mean(axis=1)
    return x, sr


# ------------------------------------------------------------------------------------------------- features
_FREQS = np.fft.rfftfreq(512, 1 / SR)
_BAND_EDGES = np.geomspace(F_LO, F_HI, N_BANDS + 1)
_IN = (_FREQS >= F_LO) & (_FREQS <= F_HI)


def _mel_bank() -> np.ndarray:
    mel = lambda f: 2595 * np.log10(1 + f / 700)
    imel = lambda m: 700 * (10 ** (m / 2595) - 1)
    pts = imel(np.linspace(mel(F_LO), mel(F_HI), N_MEL + 2))
    fb = np.zeros((N_MEL, len(_FREQS)))
    for i in range(N_MEL):
        lo, c, hi = pts[i:i + 3]
        up = (_FREQS - lo) / (c - lo)
        dn = (hi - _FREQS) / (hi - c)
        fb[i] = np.clip(np.minimum(up, dn), 0, None)
    return fb


_MEL = _mel_bank()
_BP = sps.butter(4, [F_LO, F_HI], btype="band", fs=SR, output="sos")


def _spec_feats(p: np.ndarray, prefix: str = "") -> dict:
    """Shape-only spectral features from a PSD (level removed)."""
    f, q = _FREQS[_IN], p[_IN] + 1e-30
    tot = q.sum()
    w = q / tot
    cen = (f * w).sum()
    cs = np.cumsum(w)
    return {prefix + "centroid": cen,
            prefix + "bandwidth": np.sqrt(((f - cen) ** 2 * w).sum()),
            prefix + "flatness": np.exp(np.mean(np.log(q))) / np.mean(q),
            prefix + "rolloff85": f[np.searchsorted(cs, 0.85)],
            prefix + "rolloff95": f[min(np.searchsorted(cs, 0.95), len(f) - 1)],
            prefix + "peak_freq": f[np.argmax(q)]}


def clip_features(x: np.ndarray) -> dict:
    """One 1-s clip at SR -> dict of numbers. Only level features ('lvl_*') carry absolute amplitude."""
    x = x - x.mean()
    y = sps.sosfiltfilt(_BP, x)
    rms = np.sqrt(np.mean(y ** 2)) + 1e-12
    _, p = sps.welch(y, fs=SR, nperseg=512)
    q = p[_IN]
    tot = q.sum() + 1e-30
    d = {"lvl_log_rms": np.log10(rms), "lvl_log_rms_raw": np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12)}
    fi = _FREQS[_IN]
    for i in range(N_BANDS):
        m = (fi >= _BAND_EDGES[i]) & (fi < _BAND_EDGES[i + 1])
        d[f"band{i:02d}_rel"] = np.log10(q[m].sum() / tot + 1e-12) if m.any() else -12.0
    d.update(_spec_feats(p))
    lm = np.log(_MEL @ p + 1e-30)
    lm -= lm.mean()                               # level-free cepstra: drop c0 / overall gain
    cep = dct(lm, type=2, norm="ortho")[1:N_CEP + 1]
    d.update({f"cep{i:02d}": c for i, c in enumerate(cep, 1)})
    yn = y / rms
    d["zcr"] = np.mean(np.abs(np.diff(np.sign(yn))) > 0)
    d["crest"] = np.max(np.abs(yn))
    d["kurtosis"] = kurtosis(yn)
    d["skew"] = skew(yn)
    # per-clip stats over 8 frames: leaks hiss steadily, traffic / pumps / taps come and go
    fr = yn[: (len(yn) // N_FRAMES) * N_FRAMES].reshape(N_FRAMES, -1)
    fe = np.log10(np.mean(fr ** 2, axis=1) + 1e-12)
    d["frame_logE_std"] = fe.std()
    d["frame_logE_range"] = fe.max() - fe.min()
    cens, flats = [], []
    for row in fr:
        _, pf = sps.welch(row, fs=SR, nperseg=256)
        ff = np.fft.rfftfreq(256, 1 / SR)
        m = (ff >= F_LO) & (ff <= F_HI)
        qf = pf[m] + 1e-30
        cens.append((ff[m] * qf).sum() / qf.sum())
        flats.append(np.exp(np.mean(np.log(qf))) / np.mean(qf))
    d["frame_centroid_std"] = np.std(cens)
    d["frame_flatness_mean"] = np.mean(flats)
    d["frame_flatness_std"] = np.std(flats)
    return d


# -------------------------------------------------------------------------------------------------- loaders
def _rows_from_signal(x, sr, meta) -> list[dict]:
    rows = []
    for k, w in enumerate(_windows(_resample(x, sr))):
        rows.append({**meta, "window": k, "orig_sr": int(sr), **clip_features(w)})
    return rows


def load_hongkong() -> list[dict]:
    """Hydrophones + noise loggers. Groups: hydrophone 'campaign.sensor' (e.g. 1.3), noise logger id."""
    rows = []
    for path in sorted((HK_DIR / "raw").glob("*/*/*.wav")):
        rel = path.relative_to(HK_DIR / "raw")
        device, folder, name = rel.parts
        label = 0 if folder.lower().replace("-", "").startswith("noleak") else 1
        stem = path.stem
        if device == "Hydrophones":
            site = "hyd_" + ".".join(stem.split(".")[:2])
            material = "NA"
        else:
            # leak: '003_05593-20180927' (case_logger-date) or '172496_20201121_0330'; no-leak: '05574_20170703_1145'
            parts = re.split(r"[_-]", stem)
            logger = parts[1] if (label == 1 and len(parts[0]) == 3) else parts[0]
            site = "nl_" + logger
            material = "metal" if folder.endswith("-Metal") else "nonmetal"
        x, sr = _read_wav(path)
        rows += _rows_from_signal(x, sr, dict(source="hongkong", device=device.lower().replace(" ", "_"),
                                              site=site, recording=f"hk/{device}/{folder}/{stem}", label=label,
                                              sub_label=folder, material=material))
    return rows


_DG_RE = re.compile(r"^(.*)[-_](\d+-\d+)(?:_(\d+))?$")


def load_dongguan() -> list[dict]:
    """1-s clips. Group = file-name metadata key (material-region-pressure-flow-device, or noise class), which
    merges the 5 one-second pieces of each recording and every recording sharing that key (conservative)."""
    rows, root = [], DG_DIR.resolve()
    with open(DG_DIR / "labels.csv", newline="") as fh:
        for r in csv.DictReader(fh):
            path = (DG_DIR / r["path"]).resolve()
            if not path.is_relative_to(root) or path.suffix.lower() != ".wav" or not path.is_file():
                continue
            m = _DG_RE.match(path.stem)
            key = m.group(1) if m else path.stem
            rec = key + "#" + (m.group(3) or "0") if m else path.stem
            label = 1 if r["label"] == "leak" else 0
            device = "hydrophone" if "hydrophone" in path.stem else "noise_logger"
            x, sr = _read_wav(path)
            rows += _rows_from_signal(x, sr, dict(source="dongguan", device=device, site="dg_" + key,
                                                  recording="dg/" + r["label"] + "/" + rec, label=label,
                                                  sub_label=r["label"], material=r.get("pipe_material") or "NA"))
    return rows


def load_testbed() -> list[dict]:
    """Lab testbed hydrophones, .raw = little-endian int32 with the 16-bit sample in the top half, 8 kHz.
    Group = one run (topology + leak type + flow condition); its two hydrophones H1/H2 stay together."""
    rows = []
    with zipfile.ZipFile(TB_ZIP) as z:
        for info in z.infolist():
            name = info.filename
            if info.is_dir() or not name.lower().endswith(".raw") or info.file_size > MAX_MEMBER:
                continue
            parts = name.split("/")
            folder, stem = parts[-2], parts[-1][:-4]
            label = 0 if folder in ("No-leak", "Background Noise") else 1
            run = re.sub(r"_H\d$", "", stem)
            b = z.read(info)
            x = (np.frombuffer(b[: len(b) // 4 * 4], dtype="<i4") >> 16).astype(np.float64)
            rows += _rows_from_signal(x, 8000, dict(source="testbed", device="hydrophone",
                                                    site="tb_" + run, recording="tb/" + stem, label=label,
                                                    sub_label=folder, material="pvc_lab"))
    return rows


def load_sheffield() -> list[dict]:
    """Sheffield CID Lab, UK: >60 m MDPE loop, PCB 393B12 accelerometers, 8192 Hz, 30-s CSVs (CC BY 4.0).
    Each Acc column is one recording (Acc0 at the leak, AccN = N m away). NoLeak files are lab background.
    Group = test folder (leak aperture + pressure), so one test's sensors never sit on both sides of a split."""
    rows = []
    for path in sorted(SH_DIR.glob("*/*.csv")):
        if path.stat().st_size > 200_000_000:
            continue
        label = 0 if path.stem.lower().startswith("noleak") else 1
        test = path.parent.name
        d = pd.read_csv(path)
        for col in [c for c in d.columns if c.lower().startswith("acc")]:
            rows += _rows_from_signal(d[col].to_numpy(float), 8192,
                                      dict(source="sheffield", device="accelerometer", site="sh_" + test,
                                           recording=f"sh/{test}/{path.stem}/{col}", label=label,
                                           sub_label="noleak" if label == 0 else "leak", material="mdpe_lab"))
    return rows


def load_vietnam() -> list[dict]:
    """Ho Chi Minh City buried PVC/HDPE pipes, ground-surface sensor, 44.1 kHz WAV, preview only (12 x 2 s).
    Group = each file (too few to group further)."""
    rows = []
    for path in sorted(VN_DIR.glob("*/*.wav")):
        label = 0 if path.parent.name == "no_leak" else 1
        x, sr = _read_wav(path)
        rows += _rows_from_signal(x, sr, dict(source="vietnam", device="ground_sensor",
                                              site=f"vn_{path.parent.name}_{path.stem}",
                                              recording=f"vn/{path.parent.name}/{path.stem}", label=label,
                                              sub_label=path.parent.name, material="pvc_hdpe"))
    return rows


def load_hk_accelerometer(fs_assumed: int = SR) -> list[dict]:
    """MEMS accelerometer xlsx (rows: data point, acceleration). The sample rate is not in the file, so we
    ASSUME fs_assumed and do NOT resample; these clips are only scored among themselves. Group = sensor id
    (A50, AD6, AD8, AD9, ACB), which appears in both leak and no-leak: the cleanest paired design we have."""
    import openpyxl
    rows = []
    for path in sorted((HK_DIR / "raw" / "MEMS Accelerometers").glob("*/*.xlsx")):
        folder = path.parent.name
        label = 0 if folder.lower().startswith("no") else 1
        sensor = path.stem.split(". ", 1)[-1].split("_")[0]
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        vals = [r[1] for r in wb[wb.sheetnames[0]].iter_rows(min_row=2, values_only=True)
                if len(r) > 1 and isinstance(r[1], (int, float))]
        wb.close()
        x = np.asarray(vals, dtype=np.float64)
        # many windows available (~250 s at the assumed rate); keep MAX_WIN evenly spread
        rows += _rows_from_signal(x, fs_assumed, dict(source="hk_accel", device="mems_accelerometer",
                                                      site="acc_" + sensor, recording=f"acc/{folder}/{path.stem}",
                                                      label=label, sub_label=folder, material="NA"))
    return rows


def build_table(rebuild: bool = False, with_accel: bool = True) -> pd.DataFrame:
    FEAT_DIR.mkdir(parents=True, exist_ok=True)
    parts = {"hongkong": load_hongkong, "dongguan": load_dongguan, "testbed": load_testbed,
             "sheffield": load_sheffield, "vietnam": load_vietnam}
    if with_accel:
        parts["hk_accel"] = load_hk_accelerometer
    out = []
    for name, fn in parts.items():
        f = FEAT_DIR / f"{name}.csv.gz"
        if f.exists() and not rebuild:
            out.append(pd.read_csv(f))
            continue
        t = time.time()
        df = pd.DataFrame(fn())
        df.to_csv(f, index=False)
        print(f"  {name}: {len(df)} windows from {df.recording.nunique()} recordings in {time.time() - t:.0f}s")
        out.append(df)
    return pd.concat(out, ignore_index=True)


META = ["source", "device", "site", "recording", "label", "sub_label", "material", "window", "orig_sr"]


def feature_cols(df: pd.DataFrame, level: bool = True) -> list[str]:
    cols = [c for c in df.columns if c not in META]
    return cols if level else [c for c in cols if not c.startswith("lvl_")]


# ----------------------------------------------------------------------------------------------- evaluation
def metrics(y, p, thr: float = 0.5) -> dict:
    y, p = np.asarray(y), np.asarray(p)
    yhat = (p >= thr).astype(int)
    pos, neg = y == 1, y == 0
    return {"n": int(len(y)), "n_leak": int(pos.sum()), "n_noleak": int(neg.sum()),
            "accuracy": float((yhat == y).mean()),
            "catch_rate": float(yhat[pos].mean()) if pos.any() else None,
            "false_alarm_rate": float(yhat[neg].mean()) if neg.any() else None,
            "roc_auc": float(roc_auc_score(y, p)) if pos.any() and neg.any() and len(np.unique(p)) > 1
            else (0.5 if pos.any() and neg.any() else None)}


def both_levels(df_test: pd.DataFrame, p: np.ndarray) -> dict:
    """Window-level metrics, plus recording-level (mean probability over a recording's windows)."""
    rec = pd.DataFrame({"r": df_test.recording.values, "y": df_test.label.values, "p": p}).groupby("r").mean()
    return {"window": metrics(df_test.label.values, p), "recording": metrics(rec.y.values.astype(int), rec.p.values)}


def baselines(y_train, df_test) -> dict:
    maj = int(np.mean(y_train) >= 0.5)
    return {"always_leak": both_levels(df_test, np.ones(len(df_test))),
            "majority_class": {"class": "leak" if maj else "no_leak",
                               **both_levels(df_test, np.full(len(df_test), float(maj)))}}


def _prep(df_tr, df_te, cols, domain_norm):
    Xtr, Xte = df_tr[cols].to_numpy(float), df_te[cols].to_numpy(float)
    if domain_norm:   # z-score every feature within its own source (unsupervised: uses no test labels)
        Xtr, Xte = Xtr.copy(), Xte.copy()
        for X, d in ((Xtr, df_tr), (Xte, df_te)):
            for s in d.source.unique():
                m = (d.source == s).to_numpy()
                mu, sd = np.nanmean(X[m], 0), np.nanstd(X[m], 0) + 1e-9
                X[m] = (X[m] - mu) / sd
    return Xtr, Xte


def fit_predict(df_tr, df_te, cols, domain_norm=False) -> np.ndarray:
    Xtr, Xte = _prep(df_tr, df_te, cols, domain_norm)
    m = HistGradientBoostingClassifier(**HGB).fit(Xtr, df_tr.label.values)
    return m.predict_proba(Xte)[:, 1]


def grouped_cv(df, cols, domain_norm=False, n_splits=5, group_col="site") -> dict:
    groups = (df.source + "|" + df[group_col]).values
    y = df.label.values
    k = min(n_splits, len(np.unique(groups[y == 1])), len(np.unique(groups[y == 0])))
    oof, base_p = np.zeros(len(df)), np.zeros(len(df))
    cv = StratifiedGroupKFold(n_splits=k, shuffle=True, random_state=0)
    for tr, te in cv.split(df, y, groups):
        assert not set(groups[tr]) & set(groups[te])           # no recording / site on both sides
        oof[te] = fit_predict(df.iloc[tr], df.iloc[te], cols, domain_norm)
        base_p[te] = float(y[tr].mean() >= 0.5)
    out = {"folds": k, "n_groups": int(len(np.unique(groups))), "model": both_levels(df, oof),
           "always_leak": both_levels(df, np.ones(len(df))),
           "majority_class": both_levels(df, base_p)}
    return out


def transfer(df, cols, domain_norm=False) -> dict:
    out = {}
    for held in SOURCES:
        tr, te = df[df.source != held], df[df.source == held]
        out[f"train_{'+'.join(s for s in SOURCES if s != held)}__test_{held}"] = {
            "model": both_levels(te, fit_predict(tr, te, cols, domain_norm)), **baselines(tr.label.values, te)}
    return out


def leak_probe(df, cols) -> dict:
    """Could the model just be hearing the recorder? Predict ORIGINAL sample rate (4096 vs 8192) among Hong Kong
    hydrophones, and leak/no-leak among only the 8192-Hz Hong Kong hydrophone files (rate held constant)."""
    hk = df[(df.source == "hongkong") & (df.device == "hydrophones")].copy()
    probe = hk.assign(label=(hk.orig_sr > 5000).astype(int))
    same_sr = hk[hk.orig_sr > 5000]
    return {"predict_original_sample_rate_hk_hydrophones": grouped_cv(probe, cols)["model"]["window"],
            "leak_vs_noleak_hk_hydrophones_8192Hz_only": grouped_cv(same_sr, cols)["model"],
            "note": "HK hydrophone leak files are mostly 4096 Hz, no-leak all 8192 Hz, and leak/no-leak come from "
                    "different campaign numbers (1,3 vs 2): a recorder/campaign shortcut is possible there."}


# --------------------------------------------------------------------------------------------------- driver
def _row(m):
    w = m["window"]
    return f"{w['catch_rate']:.2f} | {w['false_alarm_rate']:.2f} | {w['accuracy']:.2f} | {w['roc_auc']:.2f}"


def run(rebuild: bool = False, log_records: bool = True) -> dict:
    t0 = time.time()
    full = build_table(rebuild)
    accel = full[full.source == "hk_accel"].reset_index(drop=True)
    df = full[full.source.isin(SOURCES)].reset_index(drop=True)
    summary = {s: {"windows": int((df.source == s).sum()), "recordings": int(df[df.source == s].recording.nunique()),
                   "groups": int(df[df.source == s].site.nunique()),
                   "leak_windows": int(((df.source == s) & (df.label == 1)).sum()),
                   "noleak_windows": int(((df.source == s) & (df.label == 0)).sum())} for s in SOURCES}
    print(json.dumps(summary, indent=1))

    variants = {
        "v1": dict(cols=feature_cols(df, level=True), domain_norm=False,
                   tried="HistGradientBoosting on 46 hand features (log relative band energies 20-1600 Hz, centroid, "
                         "flatness, rolloff, ZCR, kurtosis, 13 MFCC-like cepstra, frame-to-frame stability, log RMS)",
                   why="first honest leak/no-leak test on real recordings; simple, fast, explainable features"),
        "v2": dict(cols=feature_cols(df, level=False), domain_norm=True,
                   tried="v1 minus absolute level features, and every feature z-scored within its own dataset "
                         "(per-source standardisation, no test labels used)",
                   why="three datasets use different sensors and gains; loudness and per-device offsets should "
                       "not carry over, so remove them to help cross-site transfer"),
    }
    res = {"setup": {"common_sr": SR, "window_s": WIN / SR, "max_windows_per_recording": MAX_WIN,
                     "feature_band_hz": [F_LO, F_HI], "model": "HistGradientBoostingClassifier", "params": HGB,
                     "threshold": 0.5, "datasets": summary,
                     "grouping": {"hongkong": "hydrophone campaign.sensor id / noise-logger id",
                                  "dongguan": "file-name metadata key (material-region-pressure-flow-device)",
                                  "testbed": "run (topology+leak type+flow), H1/H2 together",
                                  "sheffield": "test folder (leak aperture + pressure); every accelerometer of that test together",
                                  "vietnam": "single file (preview: 12 clips of 2 s)"}},
           "variants": {}}

    for name, v in variants.items():
        t = time.time()
        within = {s: grouped_cv(df[df.source == s].reset_index(drop=True), v["cols"], v["domain_norm"])
                  for s in SOURCES}
        tr = transfer(df, v["cols"], v["domain_norm"])
        pooled = grouped_cv(df, v["cols"], v["domain_norm"])
        res["variants"][name] = {"tried": v["tried"], "why": v["why"], "n_features": len(v["cols"]), "within_dataset_cv": within,
                                 "cross_dataset_transfer": tr, "pooled_cv": pooled,
                                 "minutes": round((time.time() - t) / 60, 2)}
        print(f"\n[{name}] catch | false alarm | acc | AUC   (window level)")
        for s, r in within.items():
            print(f"  within {s:9s}: {_row(r['model'])}   (always-leak acc {r['always_leak']['window']['accuracy']:.2f})")
        for k, r in tr.items():
            print(f"  {k:45s}: {_row(r['model'])}   (majority acc {r['majority_class']['window']['accuracy']:.2f})")
        print(f"  pooled CV       : {_row(pooled['model'])}   (always-leak acc {pooled['always_leak']['window']['accuracy']:.2f})")

    res["shortcut_probe_v1_features"] = leak_probe(df, variants["v1"]["cols"])
    if len(accel):
        res["hk_accelerometer_within_cv"] = {
            "note": "sample rate not stated in the files; assumed 4096 Hz (no resampling); 5 sensor groups, each "
                    "with leak and no-leak recordings", **grouped_cv(accel, feature_cols(accel, level=False))}
    res["minutes_total"] = round((time.time() - t0) / 60, 2)
    RESULTS.write_text(json.dumps(res, indent=1))
    print(f"\nresults -> {RESULTS}")
    if log_records:
        _log(res, df)
    return res


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return float(np.mean(xs)) if xs else None


def _log(res, df):
    from engine.records import record
    data = "; ".join(f"{s}: {v['recordings']} recordings / {v['windows']} 1-s windows "
                     f"({v['leak_windows']} leak, {v['noleak_windows']} no-leak), {v['groups']} groups"
                     for s, v in res["setup"]["datasets"].items())
    v1 = res["variants"]["v1"]
    pooled_b = v1["pooled_cv"]["always_leak"]["window"]
    tr_b = [r["majority_class"]["window"]["accuracy"] for r in v1["cross_dataset_transfer"].values()]
    record(PROJECT, "baseline: always leak / majority class",
           tried="no model: say 'leak' for every clip (pooled CV) and the training majority class (transfer)",
           why="the floor any leak detector must beat", data=data,
           open_accuracy=pooled_b["accuracy"], open_score=0.5, hidden_accuracy=_mean(tr_b), hidden_score=0.5,
           per_class={"pooled_always_leak": pooled_b,
                      "within_always_leak": {s: r["always_leak"]["window"] for s, r in v1["within_dataset_cv"].items()}},
           outcome="baseline",
           lesson="pooled data is ~2/3 leak windows, so 'always leak' already scores ~0.6-0.7 accuracy with a 100% "
                  "false-alarm rate; accuracy alone flatters any model here, use catch rate + false alarms + AUC",
           minutes=0.0)
    best_hidden = None
    for name, v in res["variants"].items():
        tr = v["cross_dataset_transfer"]
        hid_acc = _mean([r["model"]["window"]["accuracy"] for r in tr.values()])
        hid_auc = _mean([r["model"]["window"]["roc_auc"] for r in tr.values()])
        pc = {"within": {s: r["model"]["window"] for s, r in v["within_dataset_cv"].items()},
              "transfer": {k: r["model"]["window"] for k, r in tr.items()},
              "pooled": v["pooled_cv"]["model"]["window"]}
        aucs = {k.split("__test_")[1]: round(r["model"]["window"]["roc_auc"], 2) for k, r in tr.items()}
        within = {s: round(r["model"]["window"]["roc_auc"], 2) for s, r in v["within_dataset_cv"].items()}
        lesson = (f"within-dataset grouped-CV AUC {within}; pooled AUC {v['pooled_cv']['model']['window']['roc_auc']:.2f}; "
                  f"train-on-two/test-on-third AUC {aucs}. ")
        lesson += ("Transfer across sites/sensors is the weak point: what separates leak from no-leak inside one "
                   "dataset does not carry over to a new place and sensor." if hid_auc is not None and hid_auc < 0.7
                   else "Transfer holds up reasonably across sites.")
        if best_hidden is None:
            outcome = "better"
        elif abs((hid_auc or 0) - best_hidden) < 0.05:
            outcome = "same"     # transfer AUC changes under 0.05 are noise at these sizes
        else:
            outcome = "better" if (hid_auc or 0) > best_hidden else "worse"
        if name == "v1":
            outcome = "better"   # first real model, compared with the baseline
        best_hidden = max(best_hidden or 0, hid_auc or 0)
        record(PROJECT, f"{name}: HGB acoustic features", tried=v["tried"], why=v["why"], data=data,
               open_accuracy=v["pooled_cv"]["model"]["window"]["accuracy"],
               open_score=v["pooled_cv"]["model"]["window"]["roc_auc"],
               hidden_accuracy=hid_acc, hidden_score=hid_auc, per_class=pc, outcome=outcome,
               verified="grouped splits asserted disjoint (no recording/site in train and test); "
                        "hidden = mean over the 3 leave-one-dataset-out tests",
               lesson=lesson, minutes=v["minutes"])
    if "hk_accelerometer_within_cv" in res:
        a = res["hk_accelerometer_within_cv"]
        record(PROJECT, "HK accelerometer only (leave-sensor-out)",
               tried="same features (no level) on the 20 Hong Kong MEMS accelerometer xlsx recordings",
               why="same 5 sensors measured during leak and after repair: the cleanest paired test available",
               data="10 leak + 10 no-leak xlsx, 20 x 1-s windows each, 5 sensor groups; sample rate assumed",
               open_accuracy=a["model"]["window"]["accuracy"], open_score=a["model"]["window"]["roc_auc"],
               per_class={"model": a["model"]["window"], "recording": a["model"]["recording"]},
               outcome="same", lesson="tiny (20 recordings, 5 sensors); treat as a sanity check only",
               minutes=0.0)
    p = res["shortcut_probe_v1_features"]
    record(PROJECT, "shortcut probe: HK recorder sample rate",
           tried="predict each HK hydrophone file's ORIGINAL sample rate from the v1 features; and leak/no-leak "
                 "with the rate held fixed (8192 Hz files only)",
           why="HK hydrophone leak files are mostly 4096 Hz, no-leak all 8192 Hz: the model might hear the recorder",
           data="HK hydrophones: 40 leak + 40 no-leak 10-s files",
           open_accuracy=p["leak_vs_noleak_hk_hydrophones_8192Hz_only"]["window"]["accuracy"],
           open_score=p["leak_vs_noleak_hk_hydrophones_8192Hz_only"]["window"]["roc_auc"],
           per_class={"sample_rate_probe": p["predict_original_sample_rate_hk_hydrophones"]},
           outcome="same", lesson="see per_class: high sample-rate AUC = the HK hydrophone within-CV number is suspect",
           minutes=0.0)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rebuild", action="store_true", help="re-read raw data instead of the feature cache")
    ap.add_argument("--no-records", action="store_true", help="do not write to the record book")
    a = ap.parse_args()
    run(rebuild=a.rebuild, log_records=not a.no_records)


if __name__ == "__main__":
    main()
