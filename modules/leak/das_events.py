"""What made that vibration? Event-type classification on two real labelled fibre (DAS / Phi-OTDR) datasets.

  * campus - Tomasov et al. 2025 (figshare 27004732): OptaSense ODH-F on buried fibre around a campus in Brno,
             20 kHz, 1700 (or 1663) channels at ~1 m. 16 recordings, 9 classes (car, construction, fence,
             longboard, manipulation, openclose, regular = background, running, walk). Each recording has a
             boolean bitmap (rows = 2048-sample hops, 4096-sample windows; columns = channels) marking event cells.
  * bjtu   - Cao et al. 2023 Phi-OTDR open dataset: 6 classes (background, dig, knock, water(ing), shake, walk),
             each sample 10000 time x 12 positions. NON-COMMERCIAL licence (research use only): results are
             marked as research-only and must not ship in a commercial product.

Data volume: the campus set is a single 47 GB zip on figshare, members are deflated (not seekable). We stream a
prefix (at most CAP_BYTES compressed) of each recording, inflate the zip member on the fly, walk the HDF5 file's
gzip+shuffle chunks in storage order (time-major, checked against h5py on a local file) and keep only the
features of a random sample of labelled cells. No raw data is kept for the streamed recordings.

Honest splits:
  * campus, strict: leave-one-RECORDING-out, scored only for classes that have >= 2 recordings
    (car x4, fence x3, longboard x2, walk x2). Single-recording classes can't be tested this way.
  * campus, weaker (flagged optimistic): every recording cut in time - first 60% of its sampled rows train,
    last 30% test, a 10% gap between - so all 9 classes get a number. Same recording on both sides.
  * bjtu: the official train/test file split, PLUS a recording-grouped re-split (file names share a recording
    id, '..._single_data_N' are cuts of one recording), because the official split is a random file split.

Untrusted downloads: parsed only (zlib / numpy / scipy.io.loadmat); nothing from the data dirs is executed.

    python -m modules.leak.das_events fetch          # stream campus features (network, ~14 GB transfer)
    python -m modules.leak.das_events                # evaluate both datasets, log records, save JSON
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "2")                     # another long job shares this machine

import argparse
import json
import re
import struct
import sys
import time
import zlib
from collections import Counter
from pathlib import Path

import numpy as np
from scipy.stats import kurtosis, skew
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import confusion_matrix

from engine.config import PROJECT_ROOT

REAL = PROJECT_ROOT / "data" / "real"
CAMPUS_DIR = REAL / "das-campus-events-tomasov-figshare" / "raw" / "DAS-dataset" / "data"
BJTU_DIR = REAL / "das-phi-otdr-6class-bjtu" / "raw"
FEAT_DIR = PROJECT_ROOT / "data" / "features" / "das-events"
RESULTS = Path(__file__).resolve().parent / "results_das_events.json"
PROJECT = "Fiber: event types"

FIGSHARE_FILE = 52736258                 # DAS-dataset.zip (47,120,418,495 B)
CAP_BYTES = 600_000_000                  # at most 0.6 GB compressed streamed per remote recording ...
CAP_OVERRIDE = {"regularshit": 1_750_000_000}   # ... background labels only start ~23% into its 5.7 GB file
N_CELLS = 1200                           # labelled cells sampled per recording
FS = 20000
HOP, WIN = 2048, 4096                    # bitmap row r covers samples [r*HOP, r*HOP+WIN)
NB = 3                                   # neighbour channels on each side for spatial features
HGB = dict(learning_rate=0.06, max_iter=300, max_leaf_nodes=31, min_samples_leaf=20, l2_regularization=1.0,
           class_weight="balanced", random_state=0)


# ============================================================================ campus: streaming the raw HDF5
def campus_recordings() -> list[dict]:
    out = []
    for npy in sorted(CAMPUS_DIR.glob("*/*.npy")):
        out.append({"cls": npy.parent.name, "name": npy.stem, "npy": npy,
                    "member": f"DAS-dataset/data/{npy.parent.name}/{npy.stem}.h5",
                    "local": npy.with_suffix(".h5") if npy.with_suffix(".h5").exists() else None})
    return out


def _local_bytes(path: Path, cap: int):
    with open(path, "rb") as f:
        n = 0
        while n < cap:
            b = f.read(8 << 20)
            if not b:
                return
            n += len(b)
            yield b


def _remote_bytes(member: str, cap: int):
    """Inflate one deflated zip member from figshare as a stream (resumes on dropped connections)."""
    sys.path.insert(0, str(PROJECT_ROOT / "tools" / "dig"))
    import urllib.request
    import rzip                                      # our own range-request helper (tools/dig)
    url = f"figshare:{FIGSHARE_FILE}"
    _, ents = rzip.central(url)
    name, usz, csz, off, meth = next(e for e in ents if e[0] == member)
    if meth != 8:
        raise ValueError(f"{member}: zip method {meth}, expected deflate")
    h = rzip.rng(url, off, off + 29)
    fl, el = struct.unpack("<HH", h[26:30])
    start, end = off + 30 + fl + el, off + 30 + fl + el + min(csz, cap)
    z, pos = zlib.decompressobj(-15), start
    while pos < end:
        try:
            r = rzip.op.open(urllib.request.Request(rzip.resolve(url), headers={"Range": f"bytes={pos}-{end - 1}"}),
                             timeout=120)
            while pos < end:
                b = r.read(4 << 20)
                if not b:
                    break
                pos += len(b)
                yield z.decompress(b)
        except Exception as e:                       # dropped connection: re-resolve the signed URL, resume
            print(f"   resume at {pos} after {type(e).__name__}", flush=True)
            time.sleep(5)


class ChunkWalker:
    """Walks the gzip+shuffle chunks of an HDF5 dataset in storage order from a byte stream.

    Chunks are complete zlib streams of a fixed decompressed length; metadata blocks between them are skipped by
    scanning for the next zlib stream that inflates to exactly that length."""

    def __init__(self):
        self.buf = bytearray()
        self.chunk_len = None
        self.head = bytearray()                      # first bytes (HDF5 metadata) - used to read chunk dims
        self.k = 0

    def _try(self, p, final):
        z = zlib.decompressobj()
        try:
            out = z.decompress(bytes(self.buf[p:p + 400_000]))
        except zlib.error:
            return None, None
        if not z.eof:
            return ("more", None) if (len(self.buf) - p < 400_000 and not final) else (None, None)
        if self.chunk_len is None:
            if len(out) < 50_000:
                return None, None
            self.chunk_len = len(out)
        if len(out) != self.chunk_len:
            return None, None
        used = min(400_000, len(self.buf) - p) - len(z.unused_data)
        return out, used

    def feed(self, data: bytes, final: bool = False):
        if len(self.head) < 300_000:
            self.head += data[:300_000 - len(self.head)]
        self.buf += data
        p = 0
        while True:
            if len(self.buf) - p < 400_000 and not final:
                break
            if p >= len(self.buf):
                break
            if self.buf[p] != 0x78:
                q = self.buf.find(b"\x78", p + 1)
                p = q if q >= 0 else len(self.buf)
                continue
            out, used = self._try(p, final)
            if out == "more":
                break
            if out is None:
                p += 1
                continue
            yield self.k, out
            self.k += 1
            p += used
        del self.buf[:p]

    def chunk_shape(self, nch: int):
        n = self.chunk_len // 2
        for c in range(1, nch + 1):
            if n % c == 0 and self.head.find(struct.pack("<III", n // c, c, 2)) >= 0:
                return n // c, c
        raise ValueError("chunk dims not found in HDF5 header")


def _unshuffle(raw: bytes, shape) -> np.ndarray:
    return np.frombuffer(raw, np.uint8).reshape(2, -1).T.copy().view("<i2").reshape(shape)


# ============================================================================ features of one cell
LF = (2.0, 100.0)                        # footsteps, cars, digging live here (checked: labelled cells stand out
                                         # clearly in 2-100 Hz, hardly at all in the whitened full band)


def cell_features(win: np.ndarray, j: int) -> np.ndarray:
    """win: (WIN samples, channels) int16 around the cell; j = column of the labelled channel."""
    x = win.astype(np.float64)
    t = np.arange(len(x))[:, None]
    x = x - x.mean(0)
    x = x - (t - t.mean()) * ((x * (t - t.mean())).sum(0) / ((t - t.mean()) ** 2).sum())   # remove linear drift
    X = np.fft.rfft(x * np.hanning(len(x))[:, None], axis=0)
    P = np.abs(X) ** 2
    f = np.fft.rfftfreq(len(x), 1 / FS)
    bands = np.stack([P[(f >= lo) & (f < hi)].sum(0) for lo, hi in zip(BAND_EDGES[:-1], BAND_EDGES[1:])]) + 1e-6
    lb = np.log10(bands[:, j])
    tot = np.log10(bands[:, j].sum())
    lfm = (f >= LF[0]) & (f < LF[1])
    e_lf = np.log10(P[lfm].sum(0) + 1e-6)                       # per channel low-frequency energy
    xl = np.fft.irfft(np.where(lfm[:, None], np.fft.rfft(x, axis=0), 0), n=len(x), axis=0)
    s = xl[:, j]
    env = np.log10(np.square(s[:len(s) // 16 * 16]).reshape(16, -1).mean(1) + 1e-6)
    pn = P[f >= 2, j] / (P[f >= 2, j].sum() + 1e-12)
    f2 = f[f >= 2]
    cent = float((pn * f2).sum())
    flat = float(np.exp(np.mean(np.log(pn + 1e-15))) / (np.mean(pn) + 1e-15))
    d = np.diff(x[:, j])
    others = np.delete(e_lf, j)
    k = j + 1 if j + 1 < x.shape[1] else j - 1
    corr = np.corrcoef(xl[:, j], xl[:, k])[0, 1]
    lag = np.argmax(np.abs(np.correlate(xl[:, j], xl[:, k], "full"))) - (len(s) - 1)   # move-out between channels
    return np.concatenate([
        lb - tot,                                                                   # spectral shape (12)
        [tot, e_lf[j], np.log10(np.abs(s).max() + 1e-6)],                           # levels (3)
        [cent / 1000, flat, np.log10(cent + 1), kurtosis(s), skew(s), kurtosis(d),
         np.log10(np.abs(d).max() / (d.std() + 1e-9) + 1e-9), np.mean(np.abs(np.diff(np.sign(s))) > 0)],
        [env.std(), env.max() - env.min(), env.argmax() / 16],
        [e_lf[j] - np.median(others), np.mean(e_lf > e_lf.max() - 0.5), np.std(e_lf), np.nan_to_num(corr),
         np.clip(lag, -400, 400) / 400]]).astype(np.float32)


BAND_EDGES = [2, 5, 10, 20, 40, 80, 160, 320, 640, 1280, 2500, 5000, 10000]
FEAT_NAMES = ([f"band_{lo}_{hi}" for lo, hi in zip(BAND_EDGES[:-1], BAND_EDGES[1:])] +
              ["lvl_total", "lvl_lf", "lvl_peak_lf", "centroid_khz", "flatness", "log_centroid", "kurt_lf", "skew_lf",
               "kurt_diff", "crest_diff", "zcr_lf", "env_std", "env_range", "env_peak_pos",
               "spat_contrast_lf", "spat_spread_lf", "spat_std_lf", "spat_corr_lf", "spat_lag"])
LEVEL_COLS = [i for i, n in enumerate(FEAT_NAMES) if n.startswith("lvl_")]
FEAT_VERSION = "v2lf"


# ============================================================================ campus: build features
def build_campus_recording(rec: dict, cap: int | None = None, seed: int = 0) -> Path:
    """Stream one recording and keep the raw int16 window (WIN x 7 channels) of each sampled labelled cell."""
    cap = cap or next((v for k, v in CAP_OVERRIDE.items() if k in rec["name"]), CAP_BYTES)
    out = FEAT_DIR / "cells" / f"campus_{rec['name']}.npz"
    if out.exists():
        return out
    bmp = np.load(rec["npy"], allow_pickle=False)
    nrow, nch = bmp.shape
    size = rec["local"].stat().st_size if rec["local"] else None
    src = _local_bytes(rec["local"], cap * 10) if rec["local"] else _remote_bytes(rec["member"], cap)
    walker = ChunkWalker()
    rng = np.random.default_rng(seed)
    need, cells, chunks, feats, kept = None, None, {}, [], []
    t0, nbytes = time.time(), 0
    ncol = None

    def plan(ct, cc):
        nonlocal need, cells, ncol
        ncol = -(-nch // cc)
        if size:
            max_row = nrow
        else:                    # rows reachable within the byte cap (data are ~uniform in time); keep a margin
            from_rows = cap / (_member_size(rec["member"]) or cap) * nrow
            max_row = int(min(nrow, from_rows * 0.92))
        r, c = np.nonzero(bmp[:max_row])
        r, c = r[(r * HOP + WIN) <= nrow * HOP], c[(r * HOP + WIN) <= nrow * HOP]
        pick = rng.choice(len(r), size=min(N_CELLS, len(r)), replace=False) if len(r) else np.array([], int)
        cells = sorted(zip(r[pick].tolist(), c[pick].tolist()))
        need = {}
        for i, (rr, ch) in enumerate(cells):
            for ti in range(rr * HOP // ct, (rr * HOP + WIN - 1) // ct + 1):
                lo = int(np.clip(ch - NB, 0, nch - 2 * NB - 1))
                for ci in range(lo // cc, (lo + 2 * NB) // cc + 1):
                    need.setdefault((ti, ci), set()).add(i)

    remaining, users, keys_of = {}, {}, {}
    for data in src:
        nbytes += len(data)
        for k, raw in walker.feed(data):
            if need is None:
                ct, cc = walker.chunk_shape(nch)
                plan(ct, cc)
                for key, s_ in need.items():
                    for i in s_:
                        remaining[i] = remaining.get(i, 0) + 1
                        keys_of.setdefault(i, []).append(key)
                print(f"  {rec['name']}: chunk {ct}x{cc}, {len(cells)} cells planned", flush=True)
            ti, ci = divmod(k, ncol)
            if (ti, ci) not in need:
                continue
            chunks[(ti, ci)] = _unshuffle(raw, (ct, cc))
            users[(ti, ci)] = set(need.pop((ti, ci)))
            for i in list(users[(ti, ci)]):
                remaining[i] -= 1
                if remaining[i]:
                    continue
                rr, ch = cells[i]
                lo = int(np.clip(ch - NB, 0, nch - 2 * NB - 1))
                w = _assemble(chunks, rr * HOP, rr * HOP + WIN, lo, lo + 2 * NB + 1, ct, cc)
                feats.append(w)
                kept.append((rr, ch, ch - lo))
                for key in keys_of[i]:                # free chunks nobody waits for any more
                    users[key].discard(i)
                    if not users[key] and key != (ti, ci):
                        chunks.pop(key, None)
            if not users[(ti, ci)]:
                chunks.pop((ti, ci), None)
            if not need:
                break
        if need is not None and not need:
            break
    if need is None:
        raise RuntimeError(f"no chunks found in {rec['name']}")
    W = np.array(feats, np.int16).reshape(-1, WIN, 2 * NB + 1)
    rc = np.array(kept, np.int32).reshape(-1, 3)
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, W=W, rows=rc[:, 0], chans=rc[:, 1], col=rc[:, 2], cls=rec["cls"], name=rec["name"],
                        nrow=nrow, nch=nch, bytes_streamed=nbytes, planned=len(cells),
                        source="local" if rec["local"] else "figshare-stream")
    print(f"  {rec['name']}: {len(W)}/{len(cells)} cells, {nbytes / 1e9:.2f} GB inflated, "
          f"{(time.time() - t0) / 60:.1f} min", flush=True)
    return out


def _assemble(chunks, t_lo, t_hi, c_lo, c_hi, ct, cc):
    out = np.empty((t_hi - t_lo, c_hi - c_lo), np.int16)
    for ti in range(t_lo // ct, (t_hi - 1) // ct + 1):
        for ci in range(c_lo // cc, (c_hi - 1) // cc + 1):
            a = chunks[(ti, ci)]
            ta, tb = max(t_lo, ti * ct), min(t_hi, (ti + 1) * ct)
            ca, cb = max(c_lo, ci * cc), min(c_hi, (ci + 1) * cc)
            out[ta - t_lo:tb - t_lo, ca - c_lo:cb - c_lo] = a[ta - ti * ct:tb - ti * ct, ca - ci * cc:cb - ci * cc]
    return out


_SIZES = {}


def _member_size(member):
    if not _SIZES:
        sys.path.insert(0, str(PROJECT_ROOT / "tools" / "dig"))
        import rzip
        for e in rzip.central(f"figshare:{FIGSHARE_FILE}")[1]:
            _SIZES[e[0]] = e[1]
    return _SIZES.get(member)


def fetch_campus(only: str | None = None):
    for rec in campus_recordings():
        if only and only not in rec["name"]:
            continue
        print(f"[campus] {rec['cls']}/{rec['name']} ({'local' if rec['local'] else 'stream'})", flush=True)
        try:
            build_campus_recording(rec)
        except Exception as e:                       # keep going; a missing recording is reported later
            print(f"  FAILED {rec['name']}: {type(e).__name__}: {e}", flush=True)


# ============================================================================ campus: evaluation
def load_campus() -> dict:
    X, y, rec, row, frac = [], [], [], [], []
    meta = {}
    for f in sorted((FEAT_DIR / "cells").glob("campus_*.npz")):
        d = np.load(f)
        n = len(d["W"])
        if not n:
            continue
        fc = FEAT_DIR / f"feats_{FEAT_VERSION}" / f.name
        if fc.exists():
            F = np.load(fc)["X"]
        else:
            F = np.array([cell_features(w, int(c)) for w, c in zip(d["W"], d["col"])], np.float32)
            fc.parent.mkdir(parents=True, exist_ok=True)
            np.savez_compressed(fc, X=F)
        X.append(F); y += [str(d["cls"])] * n; rec += [str(d["name"])] * n
        r = d["rows"]
        row.append(r)
        q = np.argsort(np.argsort(r, kind="stable"), kind="stable") / max(1, n - 1)   # time rank within recording
        frac.append(q)
        meta[str(d["name"])] = {"class": str(d["cls"]), "cells": int(n), "planned": int(d["planned"]),
                                "source": str(d["source"]), "h5_bytes_read": int(d["bytes_streamed"]),
                                "rows_span": [int(r.min()), int(r.max())], "rows_total": int(d["nrow"])}
    return {"X": np.nan_to_num(np.vstack(X)), "y": np.array(y), "rec": np.array(rec),
            "row": np.concatenate(row), "tfrac": np.concatenate(frac), "meta": meta}


def _fit_predict(Xtr, ytr, Xte):
    m = HistGradientBoostingClassifier(**HGB).fit(Xtr, ytr)
    return m.predict(Xte)


def _scores(y, yhat, classes) -> dict:
    present = [c for c in classes if (y == c).any()]
    recall = {c: float((yhat[y == c] == c).mean()) for c in present}
    cm = confusion_matrix(y, yhat, labels=classes)
    top_conf = {}
    for i, c in enumerate(classes):
        if cm[i].sum():
            row = {classes[j]: int(cm[i, j]) for j in np.argsort(-cm[i]) if cm[i, j] and j != i}
            top_conf[c] = dict(list(row.items())[:3])
    return {"n": int(len(y)), "accuracy": float((y == yhat).mean()),
            "macro_recall": float(np.mean(list(recall.values()))) if recall else None,
            "per_class_recall": recall, "most_confused_with": top_conf,
            "confusion": {"labels": classes, "matrix": cm.tolist()}}


def campus_eval(D: dict, cols: list[int]) -> dict:
    X, y, rec = D["X"][:, cols], D["y"], D["rec"]
    classes = sorted(set(y))
    n_rec = {c: len(set(rec[y == c])) for c in classes}
    multi = [c for c in classes if n_rec[c] >= 2]
    # strict: leave one recording out (only recordings whose class has another recording to learn from)
    yhat, ybase, mask = np.empty(len(y), object), np.empty(len(y), object), np.zeros(len(y), bool)
    for r in sorted(set(rec[np.isin(y, multi)])):
        te = rec == r
        tr = ~te
        assert not set(rec[tr]) & set(rec[te])
        yhat[te] = _fit_predict(X[tr], y[tr], X[te])
        ybase[te] = Counter(y[tr]).most_common(1)[0][0]
        mask |= te
    strict = {"model": _scores(y[mask], yhat[mask].astype(str), classes),
              "majority_class": _scores(y[mask], ybase[mask].astype(str), classes),
              "tested_classes": multi, "untestable_single_recording_classes": [c for c in classes if c not in multi]}
    # weaker: time blocks inside every recording (train early 60%, gap, test last 30%)
    tf = D["tfrac"]
    tr, te = tf <= 0.6, tf > 0.7
    yb = Counter(y[tr]).most_common(1)[0][0]
    weak = {"model": _scores(y[te], _fit_predict(X[tr], y[tr], X[te]), classes),
            "majority_class": _scores(y[te], np.full(te.sum(), yb), classes),
            "note": "same recordings on both sides (time-separated): optimistic, shown so every class has a number"}
    return {"strict_leave_one_recording_out": strict, "weaker_time_block_within_recording": weak}


def campus_day_probe(D: dict, cols: list[int]) -> dict:
    """Can the features tell the recording DAY (setup) apart? Train day on non-car recordings, test on car ones."""
    day = np.array([re.search(r"(\d{4}-\d{2}-\d{2})", r).group(1) for r in D["rec"]])
    car = D["y"] == "car"
    tr = ~car & np.isin(day, np.unique(day[car]))
    yhat = _fit_predict(D["X"][tr][:, cols], day[tr], D["X"][car][:, cols])
    return {"accuracy_predicting_day_of_car_recordings": float((yhat == day[car]).mean()),
            "chance": float(max(Counter(day[car]).values()) / car.sum()),
            "days_by_class": {c: sorted(set(day[D["y"] == c])) for c in sorted(set(D["y"]))},
            "note": "high accuracy = the features carry a recording-day/setup fingerprint, so a class recorded on "
                    "one day only (construction: 06-06) can be 'recognised' by its day"}


# ============================================================================ BJTU
def _bjtu_features(a: np.ndarray) -> np.ndarray:
    x = a.astype(np.float64)
    dc = x.mean(0)
    x = x - dc
    n = len(x)
    spec = np.abs(np.fft.rfft(x * np.hanning(n)[:, None], axis=0)) ** 2
    edges = np.unique(np.geomspace(2, spec.shape[0], 13).astype(int))       # log bands in FFT bins (fs differs)
    bands = np.stack([spec[lo:hi].sum(0) for lo, hi in zip(edges[:-1], edges[1:])])  # bands x positions
    tot = bands.sum(0) + 1e-9
    j = int(np.argmax(tot))
    rel = np.log10(bands[:, j] / tot[j] + 1e-12)
    lt = np.log10(tot)
    s = x[:, j]
    env = np.log10(np.square(s).reshape(50, -1).mean(1) + 1e-9)
    ac = np.correlate(env - env.mean(), env - env.mean(), "full")[49:]
    ac = ac / (ac[0] + 1e-12)
    pn = spec[2:, j] / (spec[2:, j].sum() + 1e-12)
    cent = float((pn * np.arange(len(pn))).sum() / len(pn))
    flat = float(np.exp(np.mean(np.log(pn + 1e-15))) / (np.mean(pn) + 1e-15))
    return np.concatenate([
        rel, [lt.max(), lt.mean(), lt.max() - np.median(lt), np.mean(lt > lt.max() - 0.5), j / 11,
              np.std(lt), cent, flat, kurtosis(s), skew(s), env.std(), env.max() - env.min(),
              float(np.max(ac[2:25])), float(np.argmax(ac[2:25]) + 2),
              np.mean(np.abs(np.diff(np.sign(s))) > 0), np.log10(dc.mean())]]).astype(np.float32)


BJTU_LEVEL = [12, 13, 27]           # absolute level (max, mean log energy) and DC (indices into _bjtu_features)


def build_bjtu(rebuild=False) -> dict:
    import scipy.io as sio
    out = FEAT_DIR / "bjtu.npz"
    if out.exists() and not rebuild:
        d = np.load(out)
        return {k: d[k] for k in d.files}
    X, y, split, rid, paths = [], [], [], [], []
    for p in sorted(BJTU_DIR.glob("*/*/*.mat")):
        if p.stat().st_size == 0:
            continue
        try:
            a = sio.loadmat(p)["data"]
        except Exception:
            continue
        if a.shape != (10000, 12):
            continue
        X.append(_bjtu_features(a)); y.append(p.parent.name.split("_", 1)[1]); split.append(p.parent.parent.name)
        rid.append(re.sub(r"_single_data_\d+\.mat$", "", p.name)); paths.append(str(p.relative_to(BJTU_DIR)))
    FEAT_DIR.mkdir(parents=True, exist_ok=True)
    d = dict(X=np.array(X), y=np.array(y), split=np.array(split), rid=np.array(rid), path=np.array(paths))
    np.savez_compressed(out, **d)
    return d


def bjtu_eval(D: dict, cols) -> dict:
    from sklearn.model_selection import StratifiedGroupKFold
    X, y = np.nan_to_num(D["X"][:, cols]), D["y"]
    classes = sorted(set(y))
    tr, te = D["split"] == "train", D["split"] == "test"
    res = {}
    if tr.any():
        yb = Counter(y[tr]).most_common(1)[0][0]
        overlap = len(set(D["rid"][tr]) & set(D["rid"][te]))
        res["official_split"] = {"model": _scores(y[te], _fit_predict(X[tr], y[tr], X[te]), classes),
                                 "majority_class": _scores(y[te], np.full(te.sum(), yb), classes),
                                 "train_files": int(tr.sum()), "test_files": int(te.sum()),
                                 "test_recordings_also_in_train": f"{overlap}/{len(set(D['rid'][te]))}",
                                 "note": "official split is a random FILE split: cuts of one recording sit on both sides"}
    date = np.array([r[:6] for r in D["rid"]])
    for name, groups, k in (("grouped_by_recording_5fold", D["rid"], 5), ("grouped_by_date_3fold", date, 3)):
        yhat, yb = np.empty(len(y), object), np.empty(len(y), object)
        cv = StratifiedGroupKFold(n_splits=k, shuffle=True, random_state=0)
        missing = []
        for a, b in cv.split(X, y, groups):
            assert not set(groups[a]) & set(groups[b])
            missing += [c for c in classes if not (y[a] == c).any()]
            yhat[b] = _fit_predict(X[a], y[a], X[b])
            yb[b] = Counter(y[a]).most_common(1)[0][0]
        res[name] = {"model": _scores(y, yhat.astype(str), classes), "majority_class": _scores(y, yb.astype(str), classes),
                     "n_groups": int(len(set(groups))), "classes_missing_from_a_training_fold": sorted(set(missing))}
    return res


# ============================================================================ driver
def run(log_records=True) -> dict:
    t0 = time.time()
    res = {"licence": {"campus": "CC BY (figshare)", "bjtu": "NON-COMMERCIAL research only - results are research-only"}}
    D = load_campus()
    allc = list(range(len(FEAT_NAMES)))
    nolvl = [i for i in allc if i not in LEVEL_COLS]
    res["campus"] = {"recordings": D["meta"], "features": FEAT_NAMES, "cells": int(len(D["y"])),
                     "cells_per_class": dict(Counter(D["y"].tolist())),
                     "v1_all_features": campus_eval(D, allc), "v2_no_level_features": campus_eval(D, nolvl),
                     "day_probe": campus_day_probe(D, nolvl)}
    res["minutes_campus"] = round((time.time() - t0) / 60, 2)
    t = time.time()
    B = build_bjtu()
    bc = list(range(B["X"].shape[1]))
    res["bjtu"] = {"files": int(len(B["y"])), "files_by_split": dict(Counter(B["split"].tolist())),
                   "recordings": int(len(set(B["rid"]))), "class_counts": dict(Counter(B["y"].tolist())),
                   "v1_all_features": bjtu_eval(B, bc),
                   "v2_no_level_features": bjtu_eval(B, [i for i in bc if i not in BJTU_LEVEL])}
    res["minutes_bjtu"] = round((time.time() - t) / 60, 2)
    _print(res)
    RESULTS.write_text(json.dumps(res, indent=1, default=float))
    print(f"results -> {RESULTS}")
    if log_records:
        _log(res)
    return res


def _fmt(s):
    rec = " ".join(f"{c}:{v:.2f}" for c, v in s["per_class_recall"].items())
    return f"acc {s['accuracy']:.2f}  macro-recall {s['macro_recall']:.2f}  | {rec}"


def _print(res):
    for v in ("v1_all_features", "v2_no_level_features"):
        c = res["campus"][v]
        print(f"\nCAMPUS {v}")
        print("  strict LORO  model   ", _fmt(c["strict_leave_one_recording_out"]["model"]))
        print("  strict LORO  majority", _fmt(c["strict_leave_one_recording_out"]["majority_class"]))
        print("  time-block   model   ", _fmt(c["weaker_time_block_within_recording"]["model"]))
        print("  time-block   majority", _fmt(c["weaker_time_block_within_recording"]["majority_class"]))
        print("  confused:", c["strict_leave_one_recording_out"]["model"]["most_confused_with"])
    print("  day probe:", res["campus"]["day_probe"]["accuracy_predicting_day_of_car_recordings"],
          "chance", res["campus"]["day_probe"]["chance"])
    for v in ("v1_all_features", "v2_no_level_features"):
        print(f"\nBJTU (research-only) {v}")
        for k, r in res["bjtu"][v].items():
            print(f"  {k:28s} model    {_fmt(r['model'])}")
            print(f"  {k:28s} majority {_fmt(r['majority_class'])}")


def _log(res):
    from engine.records import record
    c, b = res["campus"], res["bjtu"]
    cdata = (f"Tomasov campus DAS (figshare, CC BY): {len(c['recordings'])} recordings, 9 classes, {c['cells']} labelled "
             f"cells (4096-sample single-channel windows, <= {N_CELLS}/recording, streamed prefixes <= 1 GB)")
    v1, v2 = c["v1_all_features"], c["v2_no_level_features"]
    s1, s2 = v1["strict_leave_one_recording_out"], v2["strict_leave_one_recording_out"]
    w1, w2 = v1["weaker_time_block_within_recording"], v2["weaker_time_block_within_recording"]
    record(PROJECT, "campus baseline: majority class",
           tried="no model: predict the training set's most common class", why="the floor", data=cdata,
           open_accuracy=w1["majority_class"]["accuracy"], hidden_accuracy=s1["majority_class"]["accuracy"],
           per_class={"strict": s1["majority_class"]["per_class_recall"]}, outcome="baseline",
           lesson="hidden = leave-one-recording-out over car/fence/longboard/walk recordings", minutes=0.0)
    for name, v, s, w, tried in (("campus v1: HGB cell features", v1, s1, w1,
                                  "HistGradientBoosting on 27 features per labelled cell: 11 relative log band "
                                  "energies 5 Hz-10 kHz, level, centroid/flatness/rolloff/ZCR/kurtosis/skew/crest, "
                                  "envelope stats, and contrast/spread/correlation with +-3 neighbour channels"),
                                 ("campus v2: no level features", v2, s2, w2,
                                  "v1 without the absolute level features (total energy, peak)")):
        record(PROJECT, name, tried=tried,
               why="first honest multi-class test on real buried-fibre events" if "v1" in name else
                   "recording days/setups differ in gain; absolute level may identify the recording, not the event",
               data=cdata, open_accuracy=w["model"]["accuracy"], open_score=w["model"]["macro_recall"],
               hidden_accuracy=s["model"]["accuracy"], hidden_score=s["model"]["macro_recall"],
               per_class={"strict_LORO_recall": s["model"]["per_class_recall"],
                          "time_block_recall": w["model"]["per_class_recall"],
                          "strict_confusions": s["model"]["most_confused_with"]},
               outcome="better" if "v1" in name else (
                   "better" if s["model"]["macro_recall"] > s1["model"]["macro_recall"] + 0.03 else
                   "worse" if s["model"]["macro_recall"] < s1["model"]["macro_recall"] - 0.03 else "same"),
               verified="whole recordings held out (asserted); single-recording classes only appear in the "
                        "optimistic time-block test",
               lesson=(f"strict LORO macro recall {s['model']['macro_recall']:.2f} over {s['tested_classes']} "
                       f"(majority {s['majority_class']['macro_recall']:.2f}); time-block within-recording macro "
                       f"recall {w['model']['macro_recall']:.2f} - the gap is how much is recording memory"),
               minutes=res["minutes_campus"] / 2)
    p = c["day_probe"]
    record(PROJECT, "campus shortcut probe: recording day", tried="predict the recording DAY of car recordings from "
           "features (trained on other classes' recordings of the same days)",
           why="construction was recorded only on 06-06 and two fence recordings only on 11-07",
           data=cdata, hidden_accuracy=p["accuracy_predicting_day_of_car_recordings"], hidden_score=p["chance"],
           per_class=p["days_by_class"], outcome="same",
           lesson=f"day accuracy {p['accuracy_predicting_day_of_car_recordings']:.2f} vs chance {p['chance']:.2f}",
           minutes=0.0)
    bdata = (f"BJTU Phi-OTDR 6-class (NON-COMMERCIAL, research-only): {b['files']} files "
             f"({b['files_by_split']}), {b['recordings']} recordings")
    for vn, label in (("v1_all_features", "v1"), ("v2_no_level_features", "v2 no-level")):
        v = b[vn]
        off, grp, dat = v.get("official_split"), v["grouped_by_recording_5fold"], v["grouped_by_date_3fold"]
        record(PROJECT, f"BJTU {label}: HGB features [research-only]",
               tried=("HistGradientBoosting on 28 features per sample (relative log bands at the loudest of 12 "
                      "positions, spatial spread, envelope + periodicity, kurtosis, DC level)" if label == "v1"
                      else "v1 without absolute level / DC features"),
               why="second, independent event set; 'water' (watering) is the only water-related fibre class",
               data=bdata, open_accuracy=off["model"]["accuracy"] if off else None,
               open_score=off["model"]["macro_recall"] if off else None,
               hidden_accuracy=dat["model"]["accuracy"], hidden_score=dat["model"]["macro_recall"],
               per_class={"official_recall": off["model"]["per_class_recall"] if off else None,
                          "grouped_recording_recall": grp["model"]["per_class_recall"],
                          "grouped_date_recall": dat["model"]["per_class_recall"],
                          "grouped_recording_confusions": grp["model"]["most_confused_with"]},
               outcome="better" if label == "v1" else "same",
               verified="open = official (leaky: 423/424 test recordings also in train) file split; hidden = "
                        "recording-DAY-grouped 3-fold (asserted disjoint); recording-grouped 5-fold in per_class",
               lesson=(f"official acc {off['model']['accuracy']:.2f} vs recording-grouped {grp['model']['accuracy']:.2f}"
                       f" vs date-grouped {dat['model']['accuracy']:.2f}; water recall grouped "
                       f"{grp['model']['per_class_recall'].get('water', float('nan')):.2f}, date-grouped "
                       f"{dat['model']['per_class_recall'].get('water', float('nan')):.2f}. RESEARCH-ONLY licence."
                       if off else "no official train split available"),
               minutes=res["minutes_bjtu"] / 2)
    record(PROJECT, "BJTU baseline: majority class [research-only]", tried="predict the most common class",
           why="the floor", data=bdata,
           open_accuracy=b["v1_all_features"].get("official_split", {}).get("majority_class", {}).get("accuracy"),
           hidden_accuracy=b["v1_all_features"]["grouped_by_date_3fold"]["majority_class"]["accuracy"],
           outcome="baseline", lesson="6 roughly balanced classes: ~0.19", minutes=0.0)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", nargs="?", default="eval", choices=["eval", "fetch"])
    ap.add_argument("--only", help="fetch: only recordings whose name contains this")
    ap.add_argument("--no-records", action="store_true")
    a = ap.parse_args()
    if a.cmd == "fetch":
        fetch_campus(a.only)
    else:
        run(log_records=not a.no_records)


if __name__ == "__main__":
    main()
