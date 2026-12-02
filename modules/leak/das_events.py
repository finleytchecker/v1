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
CAP_BYTES = 1_000_000_000                # at most ~1 GB compressed streamed per remote recording
N_CELLS = 1500                           # labelled cells sampled per recording
FS = 20000
HOP, WIN = 2048, 4096                    # bitmap row r covers samples [r*HOP, r*HOP+WIN)
NB = 3                                   # neighbour channels on each side for spatial features
BAND_EDGES = [5, 10, 20, 40, 80, 160, 320, 640, 1280, 2500, 5000, 10000]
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
def _bands(freqs, p):
    return np.array([p[(freqs >= lo) & (freqs < hi)].sum() for lo, hi in zip(BAND_EDGES[:-1], BAND_EDGES[1:])])


def cell_features(win: np.ndarray, j: int) -> np.ndarray:
    """win: (WIN samples, channels) int16 around the cell; j = column of the labelled channel."""
    x = np.diff(win.astype(np.float64), axis=0)                    # phase -> phase rate (removes drift)
    x -= x.mean(axis=0)
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x))[:, None], axis=0)) ** 2
    freqs = np.fft.rfftfreq(len(x), 1 / FS)
    e_all = np.log10(spec[(freqs >= 5)].sum(axis=0) + 1e-6)        # per channel total energy
    s = x[:, j]
    p = spec[:, j]
    b = _bands(freqs, p) + 1e-6
    lb = np.log10(b)
    tot = np.log10(b.sum())
    pn = p[freqs >= 5] / (p[freqs >= 5].sum() + 1e-12)
    f5 = freqs[freqs >= 5]
    centroid = float((pn * f5).sum())
    flat = float(np.exp(np.mean(np.log(pn + 1e-15))) / (np.mean(pn) + 1e-15))
    roll = float(f5[np.searchsorted(np.cumsum(pn), 0.85).clip(0, len(f5) - 1)])
    env = np.log10(np.square(s[:len(s) // 16 * 16]).reshape(16, -1).mean(axis=1) + 1e-6)
    zcr = float(np.mean(np.abs(np.diff(np.sign(s))) > 0))
    others = np.delete(e_all, j)
    nbr = np.corrcoef(x[:, j], x[:, j + 1 if j + 1 < x.shape[1] else j - 1])[0, 1] if x.shape[1] > 1 else 0.0
    spat = [e_all[j] - (np.median(others) if len(others) else e_all[j]),
            float(np.mean(e_all > e_all.max() - 0.3)), float(np.std(e_all)), float(np.nan_to_num(nbr))]
    feats = np.concatenate([lb - tot,                                      # relative band shape (11)
                            [tot, np.log10(np.abs(s).max() + 1e-6)],        # level (2): flagged 'lvl'
                            [centroid / 1000, flat, roll / 1000, zcr, kurtosis(s), skew(s),
                             np.log10(np.abs(s).max() / (s.std() + 1e-9) + 1e-9)],
                            [env.std(), env.max() - env.min(), env.argmax() / 16],
                            spat])
    return feats.astype(np.float32)


FEAT_NAMES = ([f"band_{lo}_{hi}" for lo, hi in zip(BAND_EDGES[:-1], BAND_EDGES[1:])] +
              ["lvl_total", "lvl_peak", "centroid_khz", "flatness", "rolloff_khz", "zcr", "kurt", "skew", "crest",
               "env_std", "env_range", "env_peak_pos", "spat_contrast", "spat_spread", "spat_std", "spat_corr"])
LEVEL_COLS = [i for i, n in enumerate(FEAT_NAMES) if n.startswith("lvl_")]


# ============================================================================ campus: build features
def build_campus_recording(rec: dict, cap: int = CAP_BYTES, seed: int = 0) -> Path:
    out = FEAT_DIR / f"campus_{rec['name']}.npz"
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
                for ci in range(max(0, ch - NB) // cc, min(nch - 1, ch + NB) // cc + 1):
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
                lo, hi = max(0, ch - NB), min(nch, ch + NB + 1)
                w = _assemble(chunks, rr * HOP, rr * HOP + WIN, lo, hi, ct, cc)
                feats.append(cell_features(w, ch - lo))
                kept.append((rr, ch))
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
    X = np.array(feats, np.float32)
    rc = np.array(kept, np.int32).reshape(-1, 2)
    FEAT_DIR.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, X=X, rows=rc[:, 0], chans=rc[:, 1], cls=rec["cls"], name=rec["name"],
                        nrow=nrow, nch=nch, bytes_streamed=nbytes, planned=len(cells),
                        source="local" if rec["local"] else "figshare-stream")
    print(f"  {rec['name']}: {len(X)}/{len(cells)} cells, {nbytes / 1e9:.2f} GB inflated, "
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
