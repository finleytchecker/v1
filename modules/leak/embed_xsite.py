"""Pretrained audio / time-series / image embeddings as the feature extractor for NEW-SITE pipe-leak and fibre (DAS)
detection. Question: do general-purpose pretrained embeddings transfer between sites where our hand-made spectral
features flip meaning?

Models (all free, open weights, CPU only; downloaded once into data/features/pretrained/, which git ignores):
  * PANNs CNN14 (16 kHz, AudioSet-trained, Kong et al. 2020), ONNX export from Hugging Face
    (pranjal-pravesh/PANNs_CNN14_ONNX), run with onnxruntime -> 2048-d clip embedding.
    The original Zenodo .pth is an old-format pickle and was NOT loaded (unsafe to unpickle).
  * AST (Audio Spectrogram Transformer, MIT/ast-finetuned-audioset-10-10-0.4593, safetensors) with its position
    embeddings cut to the first 9 time patches so that 1-s clips do not have to be padded to 10 s -> 768-d.
  * Chronos-Bolt-small (amazon/chronos-bolt-small, safetensors): time-series foundation model encoder -> 512-d per
    series, mean over its patch tokens.
  * ResNet-18 ImageNet (torchvision weights, loaded with weights_only=True) on the 9-channel x 10-s DAS
    space-time patch drawn as an image -> 512-d.

Everything that decides a held-out score is in PROTOCOL below, written before any held-out score was computed.
Splits and draws are the SAME as the hand-feature studies (pipe_transfer.py, das_xsite_v2.py): we reuse their data
tables, their random seeds and their sampling code paths, and re-run the hand features through the same functions
on the same splits as a check.

    python -I modules/leak/embed_xsite.py            # all parts (embeddings cached after the first run)
    python -I modules/leak/embed_xsite.py --part pipe|das|bjtu
Downloaded data and weights are parsed as data only (wav/npz/mat/onnx/safetensors); run with python -I.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "3")       # leave one core free: torch slows sharply when cores are oversubscribed

import argparse
import json
import time

import numpy as np
import pandas as pd
from scipy.signal import butter, resample_poly, sosfiltfilt
from sklearn.decomposition import PCA
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.preprocessing import StandardScaler

FEAT = ROOT / "data" / "features"
CACHE = FEAT / "embed-xsite"
WEIGHTS = FEAT / "pretrained"
RESULTS = Path(__file__).resolve().parent / "results_embed_xsite.json"

# ============================================================================ PROTOCOL (fixed before any score)
PROTOCOL = {
    "written": "2026-12-24, before the first held-out score with any embedding",
    "seed": 0,
    "models": {
        "panns_cnn14": "PANNs CNN14 16 kHz (AudioSet), ONNX, 2048-d 'embedding' output",
        "ast": "AST AudioSet-finetuned, position embeddings truncated to 12 x 9 patches (1-s input, 100 frames), "
               "pooler output 768-d",
        "chronos_bolt": "Chronos-Bolt-small encoder, mean over patch tokens, 512-d per series",
        "resnet18": "torchvision ResNet-18 ImageNet, global-average-pool 512-d",
    },
    "pipe": {
        "data": "same 1-s windows at 4096 Hz as pipe_transfer.py (same loaders, <= 20 per recording)",
        "audio_prep": "band-pass 20-1000 Hz (same band as the hand features), window scaled to RMS 0.05 "
                      "(no absolute level), resampled 4096 -> 16000 Hz",
        "embeddings": ["panns_cnn14 (primary)", "ast (secondary)"],
        "zero_shot_arms": {"A": "pooled robust z on the training sources, PCA-256 fit on training windows, "
                                "LogisticRegression(C=0.1) with pipe_transfer's equal-source weights",
                           "B1": "robust z per domain (source x device) on each domain's own unlabelled windows, "
                                 "PCA-256 fit on training + held-out UNLABELLED windows, same LR"},
        "few_shot": "same draws as pipe_transfer.few_shot (rng seed = k, k recordings per class, test group-"
                    "disjoint where possible); heads: combined (sources + shots 50/50, LR), target-only LR, "
                    "prototype (nearest class mean, cosine, in the per-domain-z embedding space, shots only)",
        "headline": "window ROC AUC per held-out source; mean over hongkong, dongguan, testbed, sheffield; "
                    "primary zero-shot = panns B1; primary few-shot = panns target-only and prototype at k=20",
    },
    "das_track_a": {
        "data": "das_xsite_v2 track-A patches (10 s x 9 ch at 30 Hz), same Sites() sub-sampling (seed 0, <= 600 "
                "per class per site, label-blind pool of 3000 for site z)",
        "prep": "each channel band-passed 0.1-1.2 Hz (the shared band), patch divided by its own robust std",
        "embeddings": {
            "resnet18_img": "patch as image: R = signed (clip +-3), G = |x|, B = 1-s moving RMS; bilinear to "
                            "224 x 224; ImageNet normalisation",
            "chronos_ch": "Chronos-Bolt per channel (300 samples), then mean and std over the 9 channels (1024-d)",
            "panns_audio": "the 9 band-limited channels concatenated (2700 samples) and PLAYED AS 16-kHz AUDIO "
                           "(0.1-1.2 Hz -> 53-640 Hz), tiled to 1 s, CNN14 embedding",
        },
        "arms": "Sites.loso with logreg (StandardScaler + LR C=0.3 balanced): raw (zero-shot) and sitez (per-site "
                "unsupervised robust z, primary)",
        "few_shot": "same draws as Sites.few_shot (rng seed 1, group halves); heads: source+shots LR, target-only "
                    "LR, prototype (cosine nearest class mean of the shots, sitez space)",
    },
    "bjtu_events": {
        "data": "BJTU phi-OTDR 6 classes, 15,418 files (10000 x 12); samples assumed 10 kHz (not stated with the "
                "files), resampled to 16 kHz; channels j-1, j, j+1 around the label-blind max-energy position j; "
                "RMS-normalised; mean CNN14 embedding over the 3 channels",
        "folds": "same date-grouped StratifiedGroupKFold(3, shuffle, seed 0) as das_xsite_v2",
        "head": "StandardScaler + PCA-256 fit on training days + multinomial LogisticRegression(C=0.1)",
        "arms": "zero-shot (training-day scaling); unseen-day scaling (held-out days standardised with their own "
                "pooled unlabelled stats; NOT per day)",
        "few_shot": "same draws as das_xsite_v2 (rng seed 2, 10 draws per fold, shots from half the held-out "
                    "recordings, scored on the other half): LR on training days + shots (same weights), prototype "
                    "from shots only, target-only LR",
        "metric": "accuracy (as the hand-feature study)",
    },
    "rules": "nothing chosen after seeing held-out scores; anything added later is labelled post-hoc",
}
SEED = 0
PCA_N = 256


# ============================================================================ embedders
class Panns:
    def __init__(self):
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = 3
        so.log_severity_level = 3
        self.s = ort.InferenceSession(str(WEIGHTS / "panns_onnx" / "Cnn14_16k.onnx"), so,
                                      providers=["CPUExecutionProvider"])

    def __call__(self, W16: np.ndarray, bs=64) -> np.ndarray:
        out = []
        for i in range(0, len(W16), bs):
            _, e = self.s.run(None, {"input_audio": W16[i:i + bs].astype(np.float32)})
            out.append(e)
        return np.vstack(out).astype(np.float32)


class Ast:
    def __init__(self, t_patches=9):
        import torch
        from transformers import ASTFeatureExtractor, ASTForAudioClassification
        p = WEIGHTS / "MIT__ast-finetuned-audioset-10-10-0.4593"
        self.torch = torch
        self.m = ASTForAudioClassification.from_pretrained(p).eval()
        emb = self.m.audio_spectrogram_transformer.embeddings
        pe = emb.position_embeddings.data
        grid = pe[:, 2:].reshape(1, 12, 101, -1)[:, :, :t_patches].reshape(1, 12 * t_patches, -1)
        emb.position_embeddings = torch.nn.Parameter(torch.cat([pe[:, :2], grid], 1))
        self.fe = ASTFeatureExtractor.from_pretrained(p)
        self.fe.max_length = 100

    def __call__(self, W16: np.ndarray, bs=32) -> np.ndarray:
        out = []
        for i in range(0, len(W16), bs):
            inp = self.fe(list(W16[i:i + bs]), sampling_rate=16000, return_tensors="pt")
            with self.torch.no_grad():
                h = self.m.audio_spectrogram_transformer(**inp).pooler_output
            out.append(h.numpy())
        return np.vstack(out).astype(np.float32)


class Chronos:
    def __init__(self):
        import torch
        from chronos import BaseChronosPipeline
        self.torch = torch
        self.p = BaseChronosPipeline.from_pretrained(str(WEIGHTS / "amazon__chronos-bolt-small"), device_map="cpu")

    def __call__(self, X: np.ndarray, bs=512) -> np.ndarray:
        out = []
        for i in range(0, len(X), bs):
            e, _ = self.p.embed(self.torch.tensor(X[i:i + bs], dtype=self.torch.float32))
            out.append(e.float().mean(1).numpy())
        return np.vstack(out).astype(np.float32)


class Resnet:
    def __init__(self):
        import torch
        import torchvision
        self.torch = torch
        m = torchvision.models.resnet18()
        m.load_state_dict(torch.load(WEIGHTS / "resnet18-f37072fd.pth", weights_only=True))
        m.fc = torch.nn.Identity()
        self.m = m.eval()
        self.mean = torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1)
        self.std = torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1)

    def __call__(self, IMG: np.ndarray, bs=64) -> np.ndarray:
        F = self.torch.nn.functional
        out = []
        for i in range(0, len(IMG), bs):
            x = self.torch.tensor(IMG[i:i + bs], dtype=self.torch.float32)
            x = F.interpolate(x, size=(224, 224), mode="bilinear", align_corners=False)
            with self.torch.no_grad():
                out.append(self.m((x - self.mean) / self.std).numpy())
        return np.vstack(out).astype(np.float32)


def _rms_norm(W, target=0.05):
    r = np.sqrt(np.mean(W ** 2, axis=-1, keepdims=True)) + 1e-12
    return W / r * target


def _cached(name, fn):
    CACHE.mkdir(parents=True, exist_ok=True)
    p = CACHE / f"{name}.npy"
    if p.exists():
        return np.load(p, allow_pickle=False)
    t = time.time()
    E = fn()
    np.save(p, E)
    print(f"  [embed] {name}: {E.shape} in {time.time() - t:.0f}s", flush=True)
    return E


# ============================================================================ helpers shared by heads
def prototype_scores(Xshot, yshot, Xtest):
    """Nearest class mean with cosine similarity; returns P(class 1)-like score = cos(mu1) - cos(mu0)."""
    def _n(a):
        return a / (np.linalg.norm(a, axis=-1, keepdims=True) + 1e-12)
    mu = {c: _n(Xshot[yshot == c].mean(0)) for c in np.unique(yshot)}
    T = _n(Xtest)
    return T @ mu[1] - T @ mu[0]


def prototype_predict(Xshot, yshot, Xtest):
    def _n(a):
        return a / (np.linalg.norm(a, axis=-1, keepdims=True) + 1e-12)
    cls = np.unique(yshot)
    M = np.stack([_n(Xshot[yshot == c].mean(0)) for c in cls])
    return cls[np.argmax(_n(Xtest) @ M.T, axis=1)]


def _mean(v):
    v = [x for x in v if x is not None]
    return float(np.mean(v)) if v else None


def _r(x, n=3):
    return None if x is None else round(float(x), n)


# ============================================================================ PIPE
PIPE_SR_IN = 4096
_PIPE_BP = butter(4, [20.0, 1000.0], btype="bandpass", fs=PIPE_SR_IN, output="sos")


def pipe_waves():
    """Raw 1-s windows from pipe_acoustic's loaders (same windows as pipe_transfer), cached."""
    from modules.leak import pipe_acoustic as pa
    p = CACHE / "pipe_waves.npz"
    if p.exists():
        d = np.load(p, allow_pickle=False)
        return d["W"], pd.DataFrame({"recording": d["recording"], "window": d["window"]})
    old = pa.clip_features
    pa.clip_features = lambda w: {"_w": np.asarray(w, np.float32)}
    try:
        rows = []
        for fn in (pa.load_hongkong, pa.load_dongguan, pa.load_testbed, pa.load_sheffield, pa.load_vietnam):
            t = time.time()
            r = fn()
            rows += r
            print(f"  [pipe waves] {fn.__name__}: {len(r)} windows in {time.time() - t:.0f}s", flush=True)
    finally:
        pa.clip_features = old
    W = np.stack([r["_w"] for r in rows]).astype(np.float32)
    meta = pd.DataFrame({"recording": [r["recording"] for r in rows], "window": [r["window"] for r in rows]})
    CACHE.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(p, W=W, recording=meta.recording.to_numpy().astype(str), window=meta.window.to_numpy())
    return W, meta


def pipe_audio16k(W):
    X = sosfiltfilt(_PIPE_BP, W.astype(np.float64), axis=1)
    X = _rms_norm(X)
    return resample_poly(X, 125, 32, axis=1).astype(np.float32)       # 4096 * 125/32 = 16000


def pipe_table():
    from modules.leak import pipe_transfer as pt
    df = pt.build_table()
    W, meta = pipe_waves()
    A16 = None
    embs = {}
    for name, cls in (("panns", Panns), ("ast", Ast)):
        def _do(cls=cls):
            nonlocal A16
            if A16 is None:
                A16 = pipe_audio16k(W)
            return cls()(A16)
        embs[name] = _cached(f"pipe_{name}", _do)
    # same loaders in the same order -> rows align one-to-one (recording#window is not unique in Dongguan, so the
    # alignment is checked position by position instead of joined on a key)
    key = (meta.recording.astype(str) + "#" + meta.window.astype(str)).to_numpy()
    dkey = (df.recording.astype(str) + "#" + df.window.astype(str)).to_numpy()
    assert len(key) == len(dkey) and (key == dkey).all(), "raw windows must align with the hand-feature table"
    idx = np.arange(len(key))
    cols = {}
    for name, E in embs.items():
        c = [f"{name}_{i}" for i in range(E.shape[1])]
        df = pd.concat([df.reset_index(drop=True), pd.DataFrame(E[idx], columns=c)], axis=1)
        cols[name] = c
    cols["hand"] = pt.feat_cols(df.drop(columns=[c for v in cols.values() for c in v]))
    return df, cols


def _pca(Xfit, *Xs, n=PCA_N):
    if Xfit.shape[1] <= n:
        return Xs
    p = PCA(n_components=n, random_state=SEED).fit(Xfit)
    return tuple(p.transform(X) for X in Xs)


def pipe_predict(tr, te, cols, arm, use_pca):
    from modules.leak import pipe_transfer as pt
    Xtr, ytr, s_tr, d_tr = pt._xy(tr, cols)
    Xte, _, _, d_te = pt._xy(te, cols)
    if arm == "A":
        Xtr, Xte = pt.scale_pooled(Xtr, Xte)
        if use_pca:
            Xtr, Xte = _pca(Xtr, Xtr, Xte)
    else:
        Xtr, Xte = pt.scale_per_domain(Xtr, d_tr), pt.scale_per_domain(Xte, d_te)
        if use_pca:
            Xtr, Xte = _pca(np.vstack([Xtr, Xte]), Xtr, Xte)
    return pt.fit_proba("lr", Xtr, ytr, pt.weights(s_tr, ytr), Xte)


def pipe_few_shot(df, cols, held, k, draws, use_pca, seed):
    """Mirror of pipe_transfer.few_shot (identical rng use -> identical draws) with a prototype head added."""
    from modules.leak import pipe_transfer as pt
    rng = np.random.default_rng(seed)
    tr_src = df[df.source != held]
    te_all = df[df.source == held].reset_index(drop=True)
    Xs, ys, ss, ds = pt._xy(tr_src, cols)
    Xs = pt.scale_per_domain(Xs, ds)
    ws = pt.weights(ss, ys)
    Xt = pt.scale_per_domain(te_all[cols].to_numpy(float), te_all.domain.to_numpy())
    Xs_l, Xt_l = (_pca(np.vstack([Xs, Xt]), Xs, Xt) if use_pca else (Xs, Xt))
    p_zs_all = pt.fit_proba("lr", Xs_l, ys, ws, Xt_l)
    rec_lab = te_all.groupby("recording").agg(y=("label", "first"), g=("group", "first"))
    res = {"combined": [], "target_only": [], "prototype": [], "zero_shot_same_test_set": [], "group_disjoint": [],
           "n_test_windows": []}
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
        yt = te_all.label.to_numpy()[mte]
        wk = pt.weights(np.zeros(mtr.sum()), yk) * (ws.sum() / mtr.sum())
        p_comb = pt.fit_proba("lr", np.vstack([Xs_l, Xt_l[mtr]]), np.concatenate([ys, yk]),
                              np.concatenate([ws, wk]), Xt_l[mte])
        p_tgt = pt.fit_proba("lr", Xt_l[mtr], yk, pt.weights(np.zeros(mtr.sum()), yk), Xt_l[mte])
        res["combined"].append(pt.auc(yt, p_comb))
        res["target_only"].append(pt.auc(yt, p_tgt))
        res["prototype"].append(pt.auc(yt, prototype_scores(Xt[mtr], yk, Xt[mte])))
        res["zero_shot_same_test_set"].append(pt.auc(yt, p_zs_all[mte]))
        res["group_disjoint"].append(gd)
        res["n_test_windows"].append(int(mte.sum()))
    out = {m: {"mean": _r(np.mean(v), 4), "sd": _r(np.std(v), 4)} for m, v in res.items()
           if m not in ("group_disjoint", "n_test_windows")}
    out["group_disjoint_fraction"] = float(np.mean(res["group_disjoint"]))
    out["mean_n_test_windows"] = float(np.mean(res["n_test_windows"]))
    out["draws"] = draws
    return out


def run_pipe():
    from modules.leak import pipe_transfer as pt
    t0 = time.time()
    df, cols = pipe_table()
    heads = ("hongkong", "dongguan", "testbed", "sheffield")
    res = {"n_windows": {s: int((df.source == s).sum()) for s in pt.SOURCES},
           "n_recordings": {s: int(df[df.source == s].recording.nunique()) for s in pt.SOURCES},
           "dims": {k: len(v) for k, v in cols.items()}, "zero_shot": {}, "few_shot": {}}
    for feat in ("hand", "panns", "ast"):
        for arm in ("A", "B1"):
            r = {}
            for held in pt.SOURCES:
                tr, te = df[df.source != held], df[df.source == held]
                p = pipe_predict(tr, te, cols[feat], arm, use_pca=(feat != "hand"))
                r[held] = pt.score(te, p)
            r["mean4"] = _mean([r[s]["window_auc"] for s in heads])
            res["zero_shot"][f"{feat}/{arm}"] = r
            print(f"[pipe zero-shot] {feat}/{arm}: " + ", ".join(f"{s} {r[s]['window_auc']:.3f}" for s in heads)
                  + f" | mean {r['mean4']:.3f}", flush=True)
    for feat in ("hand", "panns", "ast"):
        fs = {}
        for held in pt.SOURCES:
            fs[held] = {}
            for k in (5, 10, 20):
                fs[held][f"k{k}"] = pipe_few_shot(df, cols[feat], held, k, 20, use_pca=(feat != "hand"), seed=k)
        for k in (5, 10, 20):
            fs[f"mean4_k{k}"] = {h: _mean([fs[s][f"k{k}"][h]["mean"] for s in heads if fs[s][f"k{k}"]])
                                 for h in ("combined", "target_only", "prototype", "zero_shot_same_test_set")}
        res["few_shot"][feat] = fs
        print(f"[pipe few-shot] {feat}: " + "; ".join(
            f"{s} k20 comb/tgt/proto " + "/".join(f"{fs[s]['k20'][h]['mean']:.2f}" for h in
                                                  ("combined", "target_only", "prototype"))
            for s in heads if fs[s]["k20"]), flush=True)
    res["minutes"] = round((time.time() - t0) / 60, 1)
    return res


# ============================================================================ DAS track A
FS_A = 30
_SOS_A = butter(4, [0.1, 1.2], btype="bandpass", fs=FS_A, output="sos")
DAS_SITES = ("campus", "granada", "cfos")


def _needed_rows(A):
    """Replicate das_xsite_v2.Sites' rng (seed 0, pool 3000, cap 600/class) to find the rows it can ever touch."""
    rng = np.random.default_rng(SEED)
    need = {}
    for s in DAS_SITES:
        y = A[s]["y"]
        n = len(y)
        pool = rng.choice(n, size=min(n, 3000), replace=False)
        keep = []
        for c in (0, 1):
            idx = np.flatnonzero(y == c)
            keep += list(rng.choice(idx, size=min(len(idx), 600), replace=False))
        need[s] = np.union1d(pool, np.array(keep, int))
    return need


def _prep_patch(P):
    P = np.asarray(P, np.float64)
    t = np.arange(P.shape[-1]) - (P.shape[-1] - 1) / 2
    P = P - P.mean(-1, keepdims=True)
    P = P - (P @ t)[..., None] * t / (t @ t)                  # remove mean and linear trend per channel
    X = sosfiltfilt(_SOS_A, P, axis=-1)
    med = np.median(X, axis=(-2, -1), keepdims=True)
    sc = 1.4826 * np.median(np.abs(X - med), axis=(-2, -1), keepdims=True) + 1e-12
    return (X - med) / sc


def das_images(P):
    X = _prep_patch(P)                                        # (n, 9, 300)
    R = np.clip(X, -3, 3) / 6 + 0.5
    G = np.clip(np.abs(X), 0, 3) / 3
    k = np.ones(FS_A) / FS_A
    E = np.sqrt(np.apply_along_axis(lambda v: np.convolve(v, k, mode="same"), -1, X ** 2))
    B = np.clip(E, 0, 3) / 3
    return np.stack([R, G, B], axis=1).astype(np.float32)     # (n, 3, 9, 300)


def das_embeddings(A, need):
    out = {s: {} for s in DAS_SITES}
    for s in DAS_SITES:
        P = A[s]["P"][need[s]]
        n_all = len(A[s]["y"])

        def full(E, rows=need[s], n=n_all):
            F = np.full((n, E.shape[1]), np.nan, np.float32)
            F[rows] = E
            return F

        def _img(P=P):
            return Resnet()(das_images(P))

        def _chr(P=P):
            X = _prep_patch(P).astype(np.float32)
            E = Chronos()(X.reshape(-1, X.shape[-1])).reshape(len(X), X.shape[1], -1)
            return np.concatenate([E.mean(1), E.std(1)], axis=1)

        def _aud(P=P):
            X = _prep_patch(P).reshape(len(P), -1)
            X = np.clip(X, -8, 8)
            reps = int(np.ceil(16000 / X.shape[1]))
            W = np.tile(X, (1, reps))[:, :16000]
            return Panns()(_rms_norm(W).astype(np.float32))

        out[s]["resnet18_img"] = full(_cached(f"das_{s}_resnet18_img", _img))
        out[s]["chronos_ch"] = full(_cached(f"das_{s}_chronos_ch", _chr))
        out[s]["panns_audio"] = full(_cached(f"das_{s}_panns_audio", _aud))
    return out


def das_few_shot(S, ks=(5, 10, 20), draws=20):
    """Mirror of das_xsite_v2.Sites.few_shot (same rng seed and calls -> same draws) with a prototype head."""
    from modules.leak.das_xsite_v2 import auc, fit
    rng = np.random.default_rng(SEED + 1)
    out = {}
    for t in S.names:
        train = [s for s in S.names if s != t]
        Xs = np.vstack([S.S[s]["z"] for s in train]); ys = np.concatenate([S.S[s]["y"] for s in train])
        base = fit("logreg", Xs, ys)
        T = S.S[t]
        groups = np.array(sorted(set(T["group"].tolist())))
        res = {k: {"source_plus_shots": [], "target_only": [], "prototype": [], "zero_shot_same_half": [],
                   "n_test": []} for k in ks}
        for _ in range(draws):
            for _try in range(200):
                perm = rng.permutation(groups)
                A_, B_ = set(perm[:len(perm) // 2]), set(perm[len(perm) // 2:])
                ia = np.flatnonzero(np.isin(T["group"], list(A_))); ib = np.flatnonzero(np.isin(T["group"], list(B_)))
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
                res[k]["prototype"].append(auc(T["y"][ib], prototype_scores(T["z"][shots], T["y"][shots],
                                                                            T["z"][ib])))
                res[k]["zero_shot_same_half"].append(auc(T["y"][ib], base.predict_proba(T["z"][ib])[:, 1]))
                res[k]["n_test"].append(len(ib))
        out[t] = {f"k={k}": {a: _r(np.mean(v), 4) for a, v in r.items()} for k, r in res.items()}
        for k in ks:
            out[t][f"k={k}"]["draws"] = len(res[k]["target_only"])
    for k in ks:
        out[f"mean_k={k}"] = {a: _mean([out[t][f"k={k}"][a] for t in S.names])
                              for a in ("source_plus_shots", "target_only", "prototype", "zero_shot_same_half")}
    return out


def run_das():
    from modules.leak import das_xsite_v2 as dx
    t0 = time.time()
    A = dx.build_track_a()
    need = _needed_rows(A)
    E = das_embeddings(A, need)
    res = {"rows_embedded": {s: int(len(need[s])) for s in DAS_SITES}}
    for feat in ("hand", "resnet18_img", "chronos_ch", "panns_audio"):
        D = {s: (A[s] if feat == "hand" else dict(A[s], F=E[s][feat])) for s in DAS_SITES}
        S = dx.Sites(D)
        if feat != "hand":   # sanity: the rows Sites kept are all embedded (no NaN placeholders reached a model)
            for s in DAS_SITES:
                assert np.isfinite(S.S[s]["raw"]).all() and np.abs(S.S[s]["raw"]).sum(1).min() > 0
        L = S.loso(kinds=("logreg",), arms=("raw", "sitez"))
        r = {"loso_auc": {arm: {t: _r(L[f"logreg/{arm}"][t]["roc_auc"]) for t in S.names} for arm in ("raw", "sitez")},
             "counts": {s: S.S[s]["counts"] for s in S.names}}
        for arm in ("raw", "sitez"):
            r["loso_auc"][arm]["mean"] = _mean(list(r["loso_auc"][arm].values()))
        r["few_shot"] = das_few_shot(S)
        r["within_site_cv_auc_logreg_sitez"] = S.within()
        res[feat] = r
        print(f"[das] {feat}: zero-shot raw {r['loso_auc']['raw']} sitez {r['loso_auc']['sitez']}", flush=True)
        print(f"[das] {feat}: k20 " + json.dumps({t: r["few_shot"][t]["k=20"] for t in S.names}), flush=True)
    res["minutes"] = round((time.time() - t0) / 60, 1)
    return res


# ============================================================================ BJTU event type
def bjtu_embeddings(paths):
    import scipy.io as sio
    from modules.leak.das_events import BJTU_DIR

    def _do():
        P = Panns()
        out = []
        t = time.time()
        for i in range(0, len(paths), 128):
            W = []
            for rel in paths[i:i + 128]:
                a = sio.loadmat(BJTU_DIR / rel)["data"].astype(np.float64)
                a = a - a.mean(0)
                j = int(np.argmax((a ** 2).sum(0)))
                for c in (max(j - 1, 0), j, min(j + 1, a.shape[1] - 1)):
                    W.append(a[:, c])
            W = resample_poly(np.array(W), 8, 5, axis=1)            # 10 kHz (assumed) -> 16 kHz
            e = P(_rms_norm(W).astype(np.float32))
            out.append(e.reshape(-1, 3, e.shape[1]).mean(1))
            if (i // 128) % 20 == 0:
                print(f"    bjtu {i + 128}/{len(paths)} {time.time() - t:.0f}s", flush=True)
        return np.vstack(out)
    return _cached("bjtu_panns", _do)


def _bjtu_lr(Xtr, ytr, Xte_list, w=None, scale_te_own=False):
    sc = StandardScaler().fit(Xtr)
    Ztr = sc.transform(Xtr)
    pca = PCA(n_components=PCA_N, random_state=SEED).fit(Ztr)
    m = LogisticRegression(C=0.1, max_iter=2000).fit(pca.transform(Ztr), ytr, sample_weight=w)
    outs = []
    for Xte in Xte_list:
        Zte = StandardScaler().fit_transform(Xte) if scale_te_own else sc.transform(Xte)
        outs.append(m.predict(pca.transform(Zte)))
    return outs


def run_bjtu():
    from collections import Counter
    from modules.leak import das_events as ev
    t0 = time.time()
    B = ev.build_bjtu()
    X = bjtu_embeddings(list(B["path"]))
    y, rid = B["y"], B["rid"]
    date = np.array([r[:6] for r in rid])
    classes = sorted(set(y.tolist()))
    cv = StratifiedGroupKFold(n_splits=3, shuffle=True, random_state=0)
    folds = list(cv.split(X, y, date))
    yhat = {"zero_shot": np.empty(len(y), object), "unseen_day_scaling": np.empty(len(y), object)}
    for a, b in folds:
        p1, = _bjtu_lr(X[a], y[a], [X[b]])
        p2, = _bjtu_lr(X[a], y[a], [X[b]], scale_te_own=True)
        yhat["zero_shot"][b], yhat["unseen_day_scaling"][b] = p1, p2
    res = {"n_files": int(len(y)), "folds": [{"test_days": sorted(set(date[b].tolist())), "n_test": int(len(b))}
                                             for _, b in folds],
           "held_out_days": {}}
    for k_, v in yhat.items():
        rec = {c: float((v[y == c] == c).mean()) for c in classes}
        res["held_out_days"][k_] = {"accuracy": _r((v == y).mean(), 4), "macro_recall": _r(np.mean(list(rec.values())), 4),
                                    "per_class_recall": {c: _r(r) for c, r in rec.items()}}
        print(f"[bjtu] {k_}: acc {res['held_out_days'][k_]['accuracy']}", flush=True)
    res["chance_majority"] = _r(max(Counter(y.tolist()).values()) / len(y), 4)
    # few-shot: identical draw procedure / seed to das_xsite_v2.bjtu_eval
    rng = np.random.default_rng(SEED + 2)
    fs = {}
    for k in (5, 10, 20):
        acc = {"train_plus_shots": [], "prototype": [], "target_only": [], "zero_shot_same_half": []}
        for fi, (a, b) in enumerate(folds):
            recs = np.array(sorted(set(rid[b].tolist())))
            for _ in range(10):
                perm = rng.permutation(recs)
                Am = np.isin(rid[b], perm[:len(perm) // 2])
                ia, ib = b[Am], b[~Am]
                shots = np.concatenate([rng.choice(ia[y[ia] == c], size=min(k, (y[ia] == c).sum()), replace=False)
                                        for c in classes if (y[ia] == c).any()])
                w = np.concatenate([np.ones(len(a)), np.full(len(shots), max(1.0, len(a) / (4 * len(shots))))])
                p, = _bjtu_lr(np.vstack([X[a], X[shots]]), np.concatenate([y[a], y[shots]]), [X[ib]], w=w)
                acc["train_plus_shots"].append(float((p == y[ib]).mean()))
                # prototype + target-only live in the held-out days' own (unlabelled) standardised space
                sc = StandardScaler().fit(X[b])
                Zs, Zi = sc.transform(X[shots]), sc.transform(X[ib])
                acc["prototype"].append(float((prototype_predict(Zs, y[shots], Zi) == y[ib]).mean()))
                mt = LogisticRegression(C=0.1, max_iter=2000).fit(Zs, y[shots])
                acc["target_only"].append(float((mt.predict(Zi) == y[ib]).mean()))
                acc["zero_shot_same_half"].append(float((yhat["zero_shot"][ib] == y[ib]).mean()))
        fs[f"k={k}"] = {h: {"mean": _r(np.mean(v), 4), "sd": _r(np.std(v), 4)} for h, v in acc.items()}
        fs[f"k={k}"]["draws"] = len(acc["prototype"])
        print(f"[bjtu few-shot] k={k}: " + json.dumps({h: v["mean"] for h, v in fs[f'k={k}'].items()
                                                       if isinstance(v, dict)}), flush=True)
    res["few_shot"] = fs
    res["minutes"] = round((time.time() - t0) / 60, 1)
    return res


# ============================================================================ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", choices=("pipe", "das", "bjtu", "all"), default="all")
    args = ap.parse_args()
    res = json.loads(RESULTS.read_text()) if RESULTS.exists() else {}
    res["protocol"] = PROTOCOL
    for part, fn in (("pipe", run_pipe), ("das", run_das), ("bjtu", run_bjtu)):
        if args.part in (part, "all"):
            print(f"=== {part}", flush=True)
            out = fn()
            res = json.loads(RESULTS.read_text()) if RESULTS.exists() else {}    # re-read: parts may run in parallel
            res["protocol"] = PROTOCOL
            res[part] = out
            RESULTS.write_text(json.dumps(res, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    print(f"results -> {RESULTS}")


if __name__ == "__main__":
    main()
