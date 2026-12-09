"""Brno campus DAS (Tomasov et al. 2025, figshare 27004732): rebuild every recording as a LONG, low-rate, multi-channel
array so it can be compared with the multi-second traffic sites (Granada 250 Hz, Tel Aviv CFOS 30 Hz).

modules/leak/das_events.py only kept 0.2-s x 7-channel snippets (4096 samples at 20 kHz) around labelled cells: far too
short to see a vehicle pass (a car at 10 m/s needs seconds to cross a few tens of metres; the 1-20 Hz band needs
>= 1 s just to resolve). Here we stream each recording's HDF5 (deflated inside the 47 GB figshare zip, so it must be
read from the start) and keep, for ALL channels:

    20 kHz int16  ->  mean over 5 adjacent channels (5 x 1.02 m = 5.1 m)  ->  mean over 80-sample blocks = 250 Hz

The block mean is a crude anti-alias (nulls at multiples of 250 Hz); everything downstream re-filters to <= 15 Hz or
<= 100 Hz, far below the aliasing zone. Output: data/features/das-campus-lf/{name}.npz with X (T x vch) float32 at
250 Hz, the bitmap, and how many seconds were streamed. Nothing from the download is executed: zlib + numpy only.

    python -I modules/leak/das_campus_lf.py [--only NAME] [--cap-gb 2.2] [--jobs 3]
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse
import time

import numpy as np

from modules.leak import das_events as ev

OUT = ROOT / "data" / "features" / "das-campus-lf"
CH_GROUP = 5          # channels averaged -> 5.1 m virtual channels
T_BLOCK = 80          # 20 kHz / 80 = 250 Hz
FS_OUT = ev.FS / T_BLOCK


def _cap_bytes(rec: dict, cap_gb: float) -> int:
    # regular background: labels only start 27 s in; allow a larger prefix
    extra = 1.4 if "regular" in rec["name"] else 1.0
    return int(cap_gb * extra * 1e9)


def build(rec: dict, cap_gb: float) -> Path:
    out = OUT / f"{rec['name']}.npz"
    if out.exists():
        return out
    bmp = np.load(rec["npy"], allow_pickle=False)
    nrow, nch = bmp.shape
    cap = _cap_bytes(rec, cap_gb)
    src = ev._local_bytes(rec["local"], 10 ** 12) if rec["local"] else ev._remote_bytes(rec["member"], cap)
    walker = ev.ChunkWalker()
    ncg = nch // CH_GROUP
    rows: dict[int, dict[int, np.ndarray]] = {}
    next_ti, carry, pieces = 0, None, []
    ct = cc = ncol = None
    t0, nb = time.time(), 0

    def flush_row(ti):
        nonlocal carry
        parts = rows.pop(ti)
        A = np.concatenate([parts[ci] for ci in range(ncol)], axis=1)[:, :nch].astype(np.float32)
        A = A[:, :ncg * CH_GROUP].reshape(len(A), ncg, CH_GROUP).mean(2)
        if carry is not None:
            A = np.vstack([carry, A])
        m = len(A) // T_BLOCK * T_BLOCK
        pieces.append(A[:m].reshape(-1, T_BLOCK, ncg).mean(1))
        carry = A[m:]

    for data in src:
        nb += len(data)
        for k, raw in walker.feed(data):
            if ct is None:
                ct, cc = walker.chunk_shape(nch)
                ncol = -(-nch // cc)
                print(f"  {rec['name']}: chunk {ct}x{cc}, {ncol} chunk columns", flush=True)
            ti, ci = divmod(k, ncol)
            rows.setdefault(ti, {})[ci] = ev._unshuffle(raw, (ct, cc))
            while next_ti in rows and len(rows[next_ti]) == ncol:
                flush_row(next_ti)
                next_ti += 1
    if not pieces:
        raise RuntimeError(f"{rec['name']}: no complete chunk rows")
    X = np.vstack(pieces).astype(np.float32)
    OUT.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, X=X, fs=FS_OUT, dx=1.0209523 * CH_GROUP, bitmap=bmp, nrow=nrow, nch=nch,
                        seconds=len(X) / FS_OUT, cls=rec["cls"], name=rec["name"], bytes_inflated=nb,
                        source="local" if rec["local"] else "figshare-stream")
    print(f"  {rec['name']}: {len(X) / FS_OUT:.1f} s x {ncg} vch kept ({nb / 1e9:.2f} GB inflated, "
          f"{(time.time() - t0) / 60:.1f} min)", flush=True)
    return out


def _one(args):
    rec, cap = args
    try:
        build(rec, cap)
        return rec["name"], "ok"
    except Exception as e:  # keep going
        return rec["name"], f"FAILED {type(e).__name__}: {e}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--cap-gb", type=float, default=2.2)
    ap.add_argument("--jobs", type=int, default=3)
    a = ap.parse_args()
    recs = [r for r in ev.campus_recordings() if not a.only or a.only in r["name"]]
    recs.sort(key=lambda r: (r["local"] is None, r["name"]))
    from multiprocessing import Pool
    with Pool(a.jobs) as p:
        for name, st in p.imap_unordered(_one, [(r, a.cap_gb) for r in recs]):
            print(f"[campus-lf] {name}: {st}", flush=True)


if __name__ == "__main__":
    main()
