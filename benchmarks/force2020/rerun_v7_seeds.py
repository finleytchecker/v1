"""Re-run check for v7: rebuild the exact v7 recipe from scratch with NEW random seeds (2, 3) and score the
hidden wells. If the score stays near -0.4655, the 1st-place result is not a lucky draw.

    python -m benchmarks.force2020.rerun_v7_seeds
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

from benchmarks.force2020 import run_v2 as v2
from benchmarks.force2020.ladder import FIXES
from benchmarks.force2020.push_v6 import per_class
from benchmarks.force2020.push_v7 import SETS, add
from benchmarks.force2020.run import penalty_matrix
from benchmarks.force2020.run_v3 import build
from engine.records import record

HERE = Path(__file__).resolve().parent
SEEDS = (2, 3)


def main(log=lambda *a, **k: print(*a, **k)):
    t0 = time.time()
    A = penalty_matrix()
    tr, op, hd = v2.load()
    cats = {c: {v: i for i, v in enumerate(sorted(tr[c].dropna().unique()))} for c in ("GROUP", "FORMATION")}
    fills = v2.fill_models(v2.base_features(tr, cats))
    parts = SETS["+ both"]
    Xall = pd.concat([add(tr, build(tr, FIXES, cats, fills), parts), add(op, build(op, FIXES, cats, fills), parts)])
    Xhd = add(hd, build(hd, FIXES, cats, fills), parts)
    yall = np.concatenate([d[v2.TARGET].astype(int).to_numpy() for d in (tr, op)])
    yhd = hd[v2.TARGET].astype(int).to_numpy()
    cat = np.array([c in ("GROUP", "FORMATION") for c in Xall.columns])
    top = [t["params"] for t in json.loads((HERE / "result_push_level1.json").read_text())["best_open"]]
    probs = []
    for kw in top:
        for seed in SEEDS:
            t = time.time()
            m = HistGradientBoostingClassifier(categorical_features=cat, random_state=seed, **kw).fit(Xall, yall)
            probs.append(m.predict_proba(Xhd)); classes = m.classes_
            log(f"  model {len(probs)}/6 (seed {seed}) trained ({time.time() - t:.0f}s)", flush=True)
    pred = v2.min_penalty_decision(np.mean(probs, axis=0), classes, A)
    res = dict(score=v2.score(yhd, pred, A), accuracy=float(np.mean(pred == yhd)), seeds=SEEDS,
               per_class=per_class(yhd, pred), minutes=round((time.time() - t0) / 60, 1))
    (HERE / "result_v7_rerun.json").write_text(json.dumps(res, indent=2))
    pd.DataFrame(dict(WELL=hd.WELL, DEPTH_MD=hd.DEPTH_MD, true=yhd, pred=pred)).to_csv(HERE / "hidden_predictions_v7rerun.csv", index=False)
    record("FORCE 2020 (rock type)", "v7 re-run with new seeds", tried="exact v7 recipe rebuilt from scratch, random seeds 2 and 3 instead of 0 and 1",
           why="check the 1st-place result is repeatable, not luck", data="train + open test wells; hidden scored once",
           hidden_score=res["score"], hidden_accuracy=res["accuracy"], per_class=res["per_class"], minutes=res["minutes"],
           outcome="same" if abs(res["score"] + 0.4655) <= 0.005 else ("better" if res["score"] > -0.4655 else "worse"),
           lesson=f"Re-run hidden score {res['score']:.4f} vs original v7 -0.4655 (winner -0.4690).")
    log(f"RE-RUN HIDDEN SCORE: {res['score']:.4f}, accuracy {res['accuracy']:.1%}", flush=True)


if __name__ == "__main__":
    main()
