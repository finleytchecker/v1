"""Pipe leaks on a water network the model has never heard: sensor-invariant features, unsupervised site
adaptation, and a separately-labelled few-shot calibration arm.

Builds on modules/leak/pipe_acoustic.py (same loaders, same 5 sources, same 1-s windows at 4096 Hz) but swaps
the feature set for one meant to "listen for the leak, not the sensor":

  * band 20-1000 Hz only (well under every source's Nyquist / anti-alias edge, incl. the 4096-Hz HK recorders)
  * no absolute level in the default set; spectra are used only as shapes (ratios / slopes / flatness)
  * stationarity / tonality / transient features (leaks are steady broadband hiss; traffic, pumps, taps are not)
  * per-window whitening: each frame's log-spectrum minus the window's median log-spectrum (sensor colouring
    cancels in that difference)

Evaluation protocol (ALL settings below are fixed in PROTOCOL before any held-out score was computed):

  A  zero-shot        leave-one-SOURCE-out; nothing from the held-out source is used, not even its unlabelled audio
  B  unsupervised     leave-one-source-out; the held-out source's UNLABELLED windows are used to standardise its
                      own features (per domain = source x device type), as a deployment could do after recording
                      a new site without knowing where leaks are. Labels of the held-out source are never touched.
  C  few-shot         SEPARATE arm: k labelled recordings per class from the held-out source (k = 5, 10, 20),
                      20 random draws, scored on the rest of that source (group-disjoint from the shots where the
                      source has enough groups). This models "install, then a short calibration".
  D  transfer matrix  train on ONE source, test on another, for A and B.
  E  same sensor type hydrophone-only and noise-logger-only leave-one-source-out.

    python -I -c "import sys; sys.path.insert(0, '.'); from modules.leak.pipe_transfer import main; main()"
    (add --rebuild via sys.argv to re-read the raw audio; data are read as data only, never executed)
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "2")

import argparse
import json
import time
from contextlib import contextmanager

import numpy as np
import pandas as pd
from scipy import signal as sps
from scipy.linalg import sqrtm
from scipy.stats import kurtosis
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedGroupKFold

from engine.config import PROJECT_ROOT
from modules.leak import pipe_acoustic as pa

FEAT_DIR = PROJECT_ROOT / "data" / "features" / "leak-pipe-transfer"
RESULTS = pa.Path(__file__).resolve().parent / "results_pipe_transfer.json"
PROJECT = "Pipe leaks (acoustic transfer)"
SOURCES = pa.SOURCES
SR = pa.SR

# --------------------------------------------------------------------------------------------- the protocol
# Written before any held-out score was computed. Anything added after looking is labelled "post-hoc".
PROTOCOL = {
    "band_hz": [20.0, 1000.0],
    "stft": {"nperseg": 256, "hop": 128, "window": "hann"},
    "n_bands": 6,
    "default_features": "invariant set (no absolute level); 'lvl_' columns only in arm B2",
    "model_primary": "LogisticRegression(C=0.1, L2, max_iter=3000) on standardised features, clipped to +-6",
    "model_secondary": "HistGradientBoosting, same params as pipe_acoustic.HGB",
    "sample_weights": "every training source has equal total weight; inside a source the two classes have equal weight",
    "zero_shot_scaling": "robust z-score (median / 1.4826*MAD) fitted on the pooled training windows",
    "unsupervised_scaling": "robust z-score per domain (source x device type) using that domain's own windows, "
                            "labels never used; held-out domain uses only its own unlabelled windows",
    "coral": "after per-domain scaling, source covariance whitened and re-coloured to the target's (ridge 1.0)",
    "few_shot": {"k": [5, 10, 20], "draws": 20, "unit": "recording", "methods": {
        "combined": "arm B1 training data + the k-shot target recordings, target total weight = all sources' "
                    "total weight (50/50), LR primary",
        "target_only": "LR trained on the k-shot recordings only (same per-domain scaling)"},
        "test": "rest of the source, excluding every group (site) that a shot came from; if that leaves < 5 "
                "recordings of a class, fall back to recording-disjoint and flag it"},
    "headline": "window-level ROC AUC per held-out source, LR primary; mean over the 4 sources with >= 100 "
                "windows (vietnam has 24 windows and is reported but not averaged into the headline)",
    "ci": "95% cluster bootstrap over recordings, 300 resamples",
    "seed": 0,
}
HEADLINE_SOURCES = ("hongkong", "dongguan", "testbed", "sheffield")
F_LO, F_HI = PROTOCOL["band_hz"]
NPS, HOP = PROTOCOL["stft"]["nperseg"], PROTOCOL["stft"]["hop"]
N_BANDS = PROTOCOL["n_bands"]
LR_C, CLIP = 0.1, 6.0
DEVICE_KIND = {"hydrophones": "hydrophone", "hydrophone": "hydrophone", "noise_loggers": "noise_logger",
               "noise_logger": "noise_logger", "accelerometer": "accelerometer", "ground_sensor": "ground_sensor"}

# ------------------------------------------------------------------------------------------------- features
_F = np.fft.rfftfreq(NPS, 1 / SR)
_IN = (_F >= F_LO) & (_F <= F_HI)
_FI = _F[_IN]
_EDGES = np.geomspace(F_LO, F_HI, N_BANDS + 1)
_BMASK = [(_FI >= _EDGES[i]) & (_FI < _EDGES[i + 1]) for i in range(N_BANDS)]
_BROAD = {"lo": (20, 100), "mid": (100, 400), "hi": (400, 1000)}
_BP = sps.butter(4, [F_LO, F_HI], btype="band", fs=SR, output="sos")
_EPS = 1e-20


def _flat(q):
    q = q + _EPS
    return float(np.exp(np.mean(np.log(q))) / np.mean(q))


def invariant_features(x: np.ndarray) -> dict:
    """One 1-s clip at 4096 Hz -> level-free shape / stationarity / tonality features (+ 'lvl_log_rms')."""
    x = x - x.mean()
    y = sps.sosfiltfilt(_BP, x)
    rms = float(np.sqrt(np.mean(y ** 2))) + 1e-12
    yn = y / rms
    _, _, Z = sps.stft(yn, fs=SR, nperseg=NPS, noverlap=NPS - HOP, boundary=None, padded=False)
    S = (np.abs(Z) ** 2)[_IN]                                   # (bins, frames), level-free (yn has unit rms)
    psd = S.mean(axis=1) + _EPS
    lpsd = np.log(psd)
    tot = psd.sum()
    d = {"lvl_log_rms": np.log10(rms)}
    for i, m in enumerate(_BMASK):
        d[f"rel_band{i}"] = float(np.log(psd[m].sum() / tot))
    lf = np.log(_FI)
    c2, c1, _ = np.polyfit(lf - lf.mean(), lpsd, 2)
    d["tilt"], d["curvature"] = float(c1), float(c2)
    d["flatness"] = _flat(psd)
    for k, (lo, hi) in _BROAD.items():
        d[f"flatness_{k}"] = _flat(psd[(_FI >= lo) & (_FI < hi)])
    lo_e = psd[_FI < 200].sum()
    d["log_lo_hi_ratio"] = float(np.log(lo_e / (tot - lo_e + _EPS)))
    # tonality: prominence of spectral lines above a smoothed spectrum (hum, pumps, resonances)
    smooth = sps.medfilt(lpsd, 9)
    prom = lpsd - smooth
    d["tonal_max_db"] = float(prom.max() * 10 / np.log(10))
    d["tonal_frac_6db"] = float(np.mean(prom * 10 / np.log(10) > 6))
    # stationarity across ~31 frames of 62.5 ms
    LS = np.log(S + _EPS)
    be = np.stack([np.log(S[m].sum(axis=0) + _EPS) for m in _BMASK])        # (bands, frames)
    bstd = be.std(axis=1)
    for i in range(N_BANDS):
        d[f"stat_band{i}_std"] = float(bstd[i])
    d["stat_mean_std"] = float(bstd.mean())
    fe = S.sum(axis=0)
    lfe = np.log(fe + _EPS)
    d["frame_logE_std"] = float(lfe.std())
    d["frame_E_kurt"] = float(kurtosis(fe))
    d["frame_transient_frac"] = float(np.mean(fe > 2 * np.median(fe)))
    d["frame_peak_over_median"] = float(np.log(fe.max() / (np.median(fe) + _EPS)))
    # per-window whitening: frame log-spectra minus the window's median log-spectrum (sensor colour cancels)
    W = LS - np.median(LS, axis=1, keepdims=True)
    d["whitened_dev_mean"] = float(np.mean(np.abs(W)))
    d["whitened_dev_p90"] = float(np.percentile(np.abs(W), 90))
    dW = np.diff(W, axis=1)
    d["flux"] = float(np.mean(np.sqrt(np.mean(dW ** 2, axis=0))))
    cc = [np.corrcoef(LS[:, t], LS[:, t + 1])[0, 1] for t in range(LS.shape[1] - 1)]
    d["frame_spec_corr"] = float(np.nanmean(cc))
    d["frame_flat_mean"] = float(np.mean([_flat(S[:, t]) for t in range(S.shape[1])]))
    d["frame_flat_std"] = float(np.std([_flat(S[:, t]) for t in range(S.shape[1])]))
    # waveform + envelope
    d["kurtosis"] = float(kurtosis(yn))
    d["crest"] = float(np.max(np.abs(yn)))
    env = np.abs(sps.hilbert(yn))
    d["env_cv"] = float(env.std() / (env.mean() + 1e-12))
    es = np.abs(np.fft.rfft(env - env.mean())) ** 2
    ef = np.fft.rfftfreq(len(env), 1 / SR)
    d["env_mod_1_20hz"] = float(np.log(es[(ef >= 1) & (ef < 20)].sum() / (es[(ef >= 1) & (ef < 500)].sum() + _EPS)
                                       + 1e-12))
    return d


@contextmanager
def _features_as(fn):
    old = pa.clip_features
    pa.clip_features = fn                                  # pa._rows_from_signal looks the name up at call time
    try:
        yield
    finally:
        pa.clip_features = old


def build_table(rebuild: bool = False) -> pd.DataFrame:
    FEAT_DIR.mkdir(parents=True, exist_ok=True)
    loaders = {"hongkong": pa.load_hongkong, "dongguan": pa.load_dongguan, "testbed": pa.load_testbed,
               "sheffield": pa.load_sheffield, "vietnam": pa.load_vietnam}
    out = []
    with _features_as(invariant_features):
        for name, fn in loaders.items():
            f = FEAT_DIR / f"{name}.csv.gz"
            if f.exists() and not rebuild:
                out.append(pd.read_csv(f))
                continue
            t = time.time()
            df = pd.DataFrame(fn())
            df.to_csv(f, index=False)
            print(f"  {name}: {len(df)} windows / {df.recording.nunique()} recordings in {time.time() - t:.0f}s",
                  flush=True)
            out.append(df)
    df = pd.concat(out, ignore_index=True)
    df["kind"] = df.device.map(DEVICE_KIND)
    df["domain"] = df.source + ":" + df.kind
    df["group"] = df.source + "|" + df.site
    return df


META = set(pa.META) | {"kind", "domain", "group"}


def feat_cols(df, level=False):
    cols = [c for c in df.columns if c not in META]
    return cols if level else [c for c in cols if not c.startswith("lvl_")]


# ------------------------------------------------------------------------------------------------- scaling
def _robust_fit(X):
    med = np.nanmedian(X, axis=0)
    mad = 1.4826 * np.nanmedian(np.abs(X - med), axis=0)
    sd = np.nanstd(X, axis=0)
    scale = np.where(mad > 1e-9, mad, np.where(sd > 1e-9, sd, 1.0))
    return med, scale


def _apply(X, med, scale):
    return np.clip(np.nan_to_num((X - med) / scale), -CLIP, CLIP)


def scale_pooled(Xtr, Xte):
    med, sc = _robust_fit(Xtr)
    return _apply(Xtr, med, sc), _apply(Xte, med, sc)


def scale_per_domain(X, domains):
    """Unsupervised: every domain standardised with its own windows only (labels unused)."""
    Z = np.empty_like(X)
    for dmn in np.unique(domains):
        m = domains == dmn
        Z[m] = _apply(X[m], *_robust_fit(X[m]))
    return Z


def coral(Xs, Xt, ridge=1.0):
    Cs = np.cov(Xs, rowvar=False) + ridge * np.eye(Xs.shape[1])
    Ct = np.cov(Xt, rowvar=False) + ridge * np.eye(Xs.shape[1])
    A = np.real(np.linalg.inv(sqrtm(Cs)) @ sqrtm(Ct))
    return Xs @ A


# -------------------------------------------------------------------------------------------------- models
def weights(src, y):
    """Equal total weight per source; equal weight per class inside a source."""
    w = np.zeros(len(y), float)
    for s in np.unique(src):
        for c in (0, 1):
            m = (src == s) & (y == c)
            if m.any():
                w[m] = 1.0 / m.sum()
        ms = src == s
        w[ms] /= w[ms].sum()
    return w * len(y) / w.sum()


def fit_proba(model, Xtr, ytr, wtr, Xte):
    if model == "lr":
        m = LogisticRegression(C=LR_C, max_iter=3000)
    else:
        m = HistGradientBoostingClassifier(**{k: v for k, v in pa.HGB.items() if k != "class_weight"})
    m.fit(Xtr, ytr, sample_weight=wtr)
    return m.predict_proba(Xte)[:, 1]


def auc(y, p):
    y = np.asarray(y)
    return float(roc_auc_score(y, p)) if 0 < y.sum() < len(y) else None


def score(df_te, p, boot=True, seed=0):
    """Window AUC, recording AUC (mean prob), and a 95% cluster-bootstrap CI over recordings."""
    y = df_te.label.to_numpy()
    rec = pd.DataFrame({"r": df_te.recording.values, "y": y, "p": p}).groupby("r").mean()
    out = {"n_windows": int(len(y)), "n_leak_windows": int(y.sum()), "n_recordings": int(len(rec)),
           "window_auc": auc(y, p), "recording_auc": auc(rec.y.values.astype(int), rec.p.values)}
    if boot and out["window_auc"] is not None:
        rng = np.random.default_rng(seed)
        recs = df_te.recording.to_numpy()
        ur, inv = np.unique(recs, return_inverse=True)
        idx_by = [np.flatnonzero(inv == i) for i in range(len(ur))]
        bs = []
        for _ in range(300):
            pick = np.concatenate([idx_by[i] for i in rng.integers(0, len(ur), len(ur))])
            a = auc(y[pick], p[pick])
            if a is not None:
                bs.append(a)
        out["window_auc_ci95"] = [float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))]
    return out


# ---------------------------------------------------------------------------------------------------- arms
def _xy(df, cols):
    return df[cols].to_numpy(float), df.label.to_numpy(), df.source.to_numpy(), df.domain.to_numpy()


def predict_arm(tr, te, cols, arm, model="lr"):
    Xtr, ytr, str_, dtr = _xy(tr, cols)
    Xte, _, _, dte = _xy(te, cols)
    if arm == "A":
        Xtr, Xte = scale_pooled(Xtr, Xte)
    else:
        Xtr, Xte = scale_per_domain(Xtr, dtr), scale_per_domain(Xte, dte)
        if arm == "B3":
            Xtr = coral(Xtr, Xte)
    return fit_proba(model, Xtr, ytr, weights(str_, ytr), Xte)


def loso(df, cols, arm, model="lr", sources=SOURCES):
    out = {}
    for held in sources:
        tr, te = df[df.source != held], df[df.source == held]
        if len(te) == 0 or te.label.nunique() < 2:
            continue
        out[held] = score(te, predict_arm(tr, te, cols, arm, model))
    return out


def within_cv(d, cols, model="lr", n_splits=5):
    """Grouped CV inside one source (scaling fitted on the training folds only)."""
    d = d.reset_index(drop=True)
    y, g = d.label.to_numpy(), d.group.to_numpy()
    k = min(n_splits, len(np.unique(g[y == 1])), len(np.unique(g[y == 0])))
    if k < 2:
        return None
    oof = np.zeros(len(d))
    for tr, te in StratifiedGroupKFold(n_splits=k, shuffle=True, random_state=0).split(d, y, g):
        assert not set(g[tr]) & set(g[te])
        Xtr, Xte = scale_pooled(d.iloc[tr][cols].to_numpy(float), d.iloc[te][cols].to_numpy(float))
        oof[te] = fit_proba(model, Xtr, y[tr], weights(d.source.values[tr], y[tr]), Xte)
    return {"folds": k, **score(d, oof)}


def pair_matrix(df, cols, arm):
    m = {}
    for a in SOURCES:
        for b in SOURCES:
            if a == b:
                continue
            tr, te = df[df.source == a], df[df.source == b]
            m[f"{a}->{b}"] = auc(te.label.values, predict_arm(tr, te, cols, arm))
    return m


def few_shot(df, cols, held, k, draws, seed=0):
    """k labelled recordings per class from `held`; scored on the rest (group-disjoint where possible)."""
    rng = np.random.default_rng(seed)
    tr_src = df[df.source != held]
    te_all = df[df.source == held].reset_index(drop=True)
    Xs, ys, ss, ds = _xy(tr_src, cols)
    Xs = scale_per_domain(Xs, ds)
    ws = weights(ss, ys)
    Xt = scale_per_domain(te_all[cols].to_numpy(float), te_all.domain.to_numpy())   # unlabelled stats only
    rec_lab = te_all.groupby("recording").agg(y=("label", "first"), g=("group", "first"))
    res = {"combined": [], "target_only": [], "zero_shot_same_test_set": [], "group_disjoint": []}
    for _ in range(draws):
        shots = []
        for c in (0, 1):
            pool = rec_lab.index[rec_lab.y == c].to_numpy()
            if len(pool) < k + 3:
                return None
            shots += list(rng.choice(pool, k, replace=False))
        shot_groups = set(rec_lab.loc[shots, "g"])
        rest = rec_lab[~rec_lab.index.isin(shots)]
        disj = rest[~rest.g.isin(shot_groups)]
        gd = bool((disj.y == 1).sum() >= 5 and (disj.y == 0).sum() >= 5)
        test_recs = disj.index if gd else rest.index
        mtr = te_all.recording.isin(shots).to_numpy()
        mte = te_all.recording.isin(test_recs).to_numpy()
        yk = te_all.label.to_numpy()[mtr]
        wk = weights(np.zeros(mtr.sum()), yk) * (ws.sum() / mtr.sum())          # target total = sources total
        p_comb = fit_proba("lr", np.vstack([Xs, Xt[mtr]]), np.concatenate([ys, yk]),
                           np.concatenate([ws, wk]), Xt[mte])
        p_tgt = fit_proba("lr", Xt[mtr], yk, weights(np.zeros(mtr.sum()), yk), Xt[mte])
        p_zs = fit_proba("lr", Xs, ys, ws, Xt[mte])
        yt = te_all.label.to_numpy()[mte]
        res["combined"].append(auc(yt, p_comb))
        res["target_only"].append(auc(yt, p_tgt))
        res["zero_shot_same_test_set"].append(auc(yt, p_zs))
        res["group_disjoint"].append(gd)
    summ = {m: {"mean": float(np.mean(v)), "sd": float(np.std(v)), "p10": float(np.percentile(v, 10)),
                "p90": float(np.percentile(v, 90))} for m, v in res.items() if m != "group_disjoint"}
    summ["group_disjoint_fraction"] = float(np.mean(res["group_disjoint"]))
    return summ


# ------------------------------------------------------------------------------------------- shortcut probes
def probes(df, cols):
    """How much do the features know about things that are not leaks?"""
    out = {}
    hk = df[(df.source == "hongkong") & (df.kind == "hydrophone")]
    probe = hk.assign(label=(hk.orig_sr > 5000).astype(int))
    out["hk_hydrophone_original_sample_rate_auc"] = within_cv(probe, cols)["window_auc"]
    out["hk_hydrophone_leak_8192Hz_only"] = within_cv(hk[hk.orig_sr > 5000], cols)
    # source identification: one-vs-rest AUC per source, before and after per-domain scaling
    X = df[cols].to_numpy(float)
    g = df.group.to_numpy()
    for name, Z in (("pooled_scaling", _apply(X, *_robust_fit(X))),
                    ("per_domain_scaling", scale_per_domain(X, df.domain.to_numpy()))):
        r = {}
        for s in SOURCES:
            y = (df.source == s).to_numpy().astype(int)
            oof = np.zeros(len(df))
            for tr, te in StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=0).split(Z, y, g):
                oof[te] = fit_proba("lr", Z[tr], y[tr], None, Z[te])
            r[s] = auc(y, oof)
        out[f"which_source_auc_{name}"] = r
    out["metadata_checked"] = {
        "sample_rate": "differs by label only in Hong Kong (leak 4096/8092, no-leak 8092 hydrophones); features "
                       "use 20-1000 Hz only; probe above",
        "duration": "windows capped at 20 per recording and every feature is per 1-s window; Dongguan no-leak "
                    "recordings have more 1-s pieces than leak ones, which only affects recording-level averaging",
        "channels": "multi-channel WAVs are averaged to mono; Sheffield accelerometer columns are separate recordings",
        "file_names": "never used as features (only for grouping)",
        "level": "absolute level ('lvl_log_rms') excluded from every arm except B2, where it is z-scored within "
                 "the site using unlabelled audio"}
    return out


# ------------------------------------------------------------------------- post-hoc (designed after looking)
def posthoc(df):
    """NOT HONEST: everything here was designed after the protocol results were seen. Diagnostics only."""
    cols_lvl = feat_cols(df, level=True)
    sign = {s: {c: auc(df[df.source == s].label, df[df.source == s][c]) for c in cols_lvl} for s in HEADLINE_SOURCES}
    out = {"label": "POST-HOC, NOT HONEST: chosen after seeing held-out scores",
           "univariate_auc_per_source": sign,
           "features_same_direction_in_all_4_sources(>0.6 or <0.4)":
               [c for c in cols_lvl if all(sign[s][c] > 0.6 for s in sign) or all(sign[s][c] < 0.4 for s in sign)]}
    # nested sign-consistent selection: features chosen on the 3 training headline sources only, then B1 + LR
    nested = {}
    for held in HEADLINE_SOURCES:
        trs = [s for s in HEADLINE_SOURCES if s != held]
        keep = [c for c in cols_lvl if all(sign[s][c] > 0.6 for s in trs) or all(sign[s][c] < 0.4 for s in trs)]
        tr, te = df[(df.source != held)], df[df.source == held]
        nested[held] = {"features": keep, **(score(te, predict_arm(tr, te, keep, "B1")) if keep else {})}
    out["nested_sign_consistent_selection_B1_lr"] = nested
    out["single_feature_site_relative_level_auc"] = {s: sign[s]["lvl_log_rms"] for s in sign}
    return out


# --------------------------------------------------------------------------------------------------- driver
def _mean(xs):
    xs = [x for x in xs if x is not None]
    return float(np.mean(xs)) if xs else None


def _headline(d):
    return _mean([d[s]["window_auc"] for s in HEADLINE_SOURCES if s in d])


def run(rebuild=False, log_records=True):
    t0 = time.time()
    df = build_table(rebuild)
    cols, cols_lvl = feat_cols(df), feat_cols(df, level=True)
    res = {"protocol": PROTOCOL, "n_features": len(cols), "features": cols,
           "datasets": {s: {"windows": int((df.source == s).sum()), "recordings": int(df[df.source == s].recording.nunique()),
                            "leak_windows": int(((df.source == s) & (df.label == 1)).sum()),
                            "domains": sorted(df[df.source == s].domain.unique())} for s in SOURCES}}
    print(json.dumps(res["datasets"], indent=1), flush=True)

    arms = {"A_zero_shot_lr": (cols, "A", "lr"), "A_zero_shot_hgb": (cols, "A", "hgb"),
            "B1_site_standardised_lr": (cols, "B1", "lr"), "B1_site_standardised_hgb": (cols, "B1", "hgb"),
            "B2_site_standardised_plus_site_relative_level_lr": (cols_lvl, "B1", "lr"),
            "B3_site_standardised_coral_lr": (cols, "B3", "lr")}
    res["leave_one_source_out"] = {}
    for name, (c, arm, model) in arms.items():
        r = loso(df, c, arm, model)
        res["leave_one_source_out"][name] = {"per_source": r, "headline_mean_auc_4_sources": _headline(r)}
        print(f"{name:52s} " + " ".join(f"{s[:5]} {v['window_auc']:.2f}" for s, v in r.items())
              + f"  | mean4 {_headline(r):.2f}", flush=True)

    res["within_source_grouped_cv"] = {m: {s: within_cv(df[df.source == s], cols, m) for s in SOURCES}
                                       for m in ("lr", "hgb")}
    print("within:", {m: {s: (round(v["window_auc"], 2) if v else None) for s, v in r.items()}
                      for m, r in res["within_source_grouped_cv"].items()}, flush=True)

    res["transfer_matrix_window_auc"] = {"A_zero_shot_lr": pair_matrix(df, cols, "A"),
                                         "B1_site_standardised_lr": pair_matrix(df, cols, "B1")}

    same = {}
    for kind in ("hydrophone", "noise_logger"):
        sub = df[df.kind == kind]
        srcs = [s for s in SOURCES if (sub.source == s).any()]
        same[kind] = {"sources": srcs, "A_zero_shot_lr": loso(sub, cols, "A", sources=srcs),
                      "B1_site_standardised_lr": loso(sub, cols, "B1", sources=srcs)}
    res["same_sensor_type_loso"] = same

    fs = {}
    for held in SOURCES:
        fs[held] = {}
        for k in PROTOCOL["few_shot"]["k"]:
            fs[held][f"k{k}"] = few_shot(df, cols, held, k, PROTOCOL["few_shot"]["draws"], seed=k)
        print("few-shot", held, {k: (round(v["combined"]["mean"], 2), round(v["target_only"]["mean"], 2))
                                 if v else None for k, v in fs[held].items()}, flush=True)
    res["few_shot_SEPARATE_ARM_uses_target_labels"] = fs

    res["shortcut_probes"] = probes(df, cols)
    res["POSTHOC_NOT_HONEST"] = posthoc(df)
    res["previous_pipe_acoustic_loso_window_auc"] = {
        "v1": {"hongkong": 0.40, "dongguan": 0.66, "testbed": 0.48, "sheffield": 0.61, "vietnam": 0.56},
        "v2": {"hongkong": 0.61, "dongguan": 0.56, "testbed": 0.50, "sheffield": 0.37, "vietnam": 0.31}}
    res["minutes_total"] = round((time.time() - t0) / 60, 2)
    RESULTS.write_text(json.dumps(res, indent=1))
    print(f"results -> {RESULTS}  ({res['minutes_total']} min)")
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rebuild", action="store_true")
    a = ap.parse_args()
    run(rebuild=a.rebuild)


if __name__ == "__main__":
    main()
