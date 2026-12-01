"""v7: textbook rock-physics clues aimed at the rocks V1 misses (anhydrite, limestone, chalk, dolomite).

Petrophysicists tell these rocks apart with a few classic combinations of logs:
  - apparent grain density (rho_maa): density corrected for porosity read from the neutron log
  - apparent grain "fingerprint" U_maa = photoelectric factor x density, corrected the same way
    (anhydrite ~ 2.98 g/cc & 14.9, calcite 2.71 & 13.8, dolomite 2.87 & 9.0, quartz 2.65 & 4.8)
  - distance of each depth to those mineral points on the rho_maa / U_maa chart
  - density-neutron separation, sonic ratio Vp/Vs (DTS/DTC)
  - gamma ray scaled within each well (so a "hot" well doesn't look like shale everywhere)

Process (every step goes in the record book):
  1. Same v5 features; add clue sets one at a time, fast setting, judged ONLY on the open test wells.
  2. If the best set beats the baseline by > 0.002, rebuild the v5 blend (top-3 settings x 2 seeds)
     with it, train on train + open test, and score the hidden wells ONCE.

    python -m benchmarks.force2020.push_v7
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
from benchmarks.force2020.push_v6 import FAST, per_class
from benchmarks.force2020.run import penalty_matrix
from benchmarks.force2020.run_v3 import build
from engine.records import record

HERE = Path(__file__).resolve().parent
P = "FORCE 2020 (rock type)"
MINERALS = {"anhydrite": (2.98, 14.9), "calcite": (2.71, 13.8), "dolomite": (2.87, 9.0), "quartz": (2.65, 4.8)}


def rock_clues(df, X):
    """Classic log-combination clues, built from the gap-filled density/neutron/sonic/PEF curves."""
    out = pd.DataFrame(index=X.index)
    rho = X["RHOB_filled"].clip(1.5, 3.2)
    phi = X["NPHI_filled"].clip(-0.05, 0.6)
    pef = X["PEF_filled"].clip(0.5, 10)
    out["rho_maa"] = ((rho - phi * 1.0) / (1 - phi)).clip(2.0, 3.3)
    out["U_maa"] = ((pef * rho - phi * 0.398) / (1 - phi)).clip(0, 25)
    for m, (r0, u0) in MINERALS.items():
        out[f"dist_{m}"] = np.hypot((out["rho_maa"] - r0) / 0.1, (out["U_maa"] - u0) / 2.0)
    out["dn_sep"] = phi - (2.71 - rho) / 1.71                       # neutron minus limestone-scale density porosity
    if "DTS" in df:
        out["vpvs"] = (df["DTS"].astype(float) / X["DTC_filled"].replace(0, np.nan)).clip(1.2, 3.5)
    return out.astype(np.float32)


def well_scaled(df, X):
    out = pd.DataFrame(index=X.index)
    g = X["GR"].groupby(df["WELL"].values)
    lo, hi = g.transform(lambda s: s.quantile(0.05)), g.transform(lambda s: s.quantile(0.95))
    out["GR_index"] = ((X["GR"] - lo) / (hi - lo).replace(0, np.nan)).clip(-0.5, 1.5)
    for c in ("RHOB_filled", "DTC_filled"):
        gc = X[c].groupby(df["WELL"].values)
        out[c + "_wz"] = (X[c] - gc.transform("median")) / gc.transform("std").replace(0, np.nan)
    return out.astype(np.float32)


SETS = {"baseline (v5 features)": [], "+ rock clues": ["clues"], "+ well-scaled logs": ["scaled"],
        "+ both": ["clues", "scaled"]}


def add(df, X, parts):
    extra = [X]
    if "clues" in parts:
        extra.append(rock_clues(df, X))
    if "scaled" in parts:
        extra.append(well_scaled(df, X))
    return pd.concat(extra, axis=1)


def main(log=print):
    t0 = time.time()
    A = penalty_matrix()
    tr, op, hd = v2.load()
    cats = {c: {v: i for i, v in enumerate(sorted(tr[c].dropna().unique()))} for c in ("GROUP", "FORMATION")}
    fills = v2.fill_models(v2.base_features(tr, cats))
    base = {k: build(d, FIXES, cats, fills) for k, d in (("tr", tr), ("op", op), ("hd", hd))}
    ytr, yop, yhd = (d[v2.TARGET].astype(int).to_numpy() for d in (tr, op, hd))

    results = {}
    for name, parts in SETS.items():
        t = time.time()
        Xtr, Xop = add(tr, base["tr"], parts), add(op, base["op"], parts)
        cat = np.array([c in ("GROUP", "FORMATION") for c in Xtr.columns])
        m = HistGradientBoostingClassifier(categorical_features=cat, random_state=0, **FAST).fit(Xtr, ytr)
        p = v2.min_penalty_decision(m.predict_proba(Xop), m.classes_, A)
        sc, acc, pc = v2.score(yop, p, A), float(np.mean(p == yop)), per_class(yop, p)
        results[name] = sc
        base_sc = results["baseline (v5 features)"]
        outcome = "baseline" if not parts else ("better" if sc > base_sc + 0.002 else "worse" if sc < base_sc - 0.002 else "same")
        log(f"  {name}: open-test {sc:.4f}, accuracy {acc:.1%}, anhydrite {pc.get('anhydrite', 0):.0%}, "
            f"limestone {pc.get('limestone', 0):.0%}, chalk {pc.get('chalk', 0):.0%}, dolomite {pc.get('dolomite', 0):.0%} "
            f"({time.time() - t:.0f}s)")
        record(P, f"v7 test: {name}", tried=name, why="give V1 the textbook log combinations used to tell anhydrite, "
               "limestone, dolomite and sand apart", data="training wells; judged on open test only",
               open_score=sc, open_accuracy=acc, per_class=pc, outcome=outcome,
               minutes=round((time.time() - t) / 60, 1))

    best = max((n for n in SETS if SETS[n]), key=lambda n: results[n])
    gain = results[best] - results["baseline (v5 features)"]
    log(f"  best clue set on open test: {best} ({gain:+.4f} vs baseline)")
    if gain <= 0.002:
        log("  no clue set helped enough on the open test; hidden wells NOT scored (saved for a better idea).")
        json.dump(dict(open=results, best=best, hidden=None), open(HERE / "result_v7.json", "w"), indent=2)
        return

    parts = SETS[best]
    Xall = pd.concat([add(tr, base["tr"], parts), add(op, base["op"], parts)])
    Xhd = add(hd, base["hd"], parts)
    yall = np.concatenate([ytr, yop])
    cat = np.array([c in ("GROUP", "FORMATION") for c in Xall.columns])
    top = [t["params"] for t in json.loads((HERE / "result_push_level1.json").read_text())["best_open"]]
    probs = []
    for kw in top:
        for seed in (0, 1):
            t = time.time()
            m = HistGradientBoostingClassifier(categorical_features=cat, random_state=seed, **kw).fit(Xall, yall)
            probs.append(m.predict_proba(Xhd)); classes = m.classes_
            log(f"  blend model {len(probs)}/6 trained ({time.time() - t:.0f}s)")
    pred = v2.min_penalty_decision(np.mean(probs, axis=0), classes, A)
    res = dict(score=v2.score(yhd, pred, A), accuracy=float(np.mean(pred == yhd)), clue_set=best,
               per_class=per_class(yhd, pred), open=results, minutes=round((time.time() - t0) / 60, 1))
    (HERE / "result_v7.json").write_text(json.dumps(res, indent=2))
    pd.DataFrame(dict(WELL=hd.WELL, DEPTH_MD=hd.DEPTH_MD, true=yhd, pred=pred)).to_csv(HERE / "hidden_predictions_v7.csv", index=False)
    prev = -0.4896
    record(P, "v7 rock-physics clues", tried=f"v5 blend + {best}", why="close the anhydrite / limestone gap",
           data="train + open test wells; hidden scored once", hidden_score=res["score"], hidden_accuracy=res["accuracy"],
           per_class=res["per_class"], minutes=res["minutes"],
           outcome="better" if res["score"] > prev + 0.002 else ("worse" if res["score"] < prev - 0.002 else "same"),
           lesson=f"Hidden score {res['score']:.4f} vs best so far (v5) {prev:.4f}; winner -0.4690.")
    log(f"HIDDEN WELLS (scored once): official score {res['score']:.4f}, accuracy {res['accuracy']:.1%} ({res['minutes']} min)")


if __name__ == "__main__":
    main()
