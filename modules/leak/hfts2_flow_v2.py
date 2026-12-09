"""Where along the well is fluid flowing? HFTS-2 fibre (DAS), v2 of the localisation test in hfts2_flow.py.

Same data, same truth, same metric as v1 ("where: energy rise vs perforation depths", 0.70 vs random 0.39):
  * truth  = every perforation-cluster depth listed in the stage's Summary-stageN.csv (ftKB). In 3 stages that
             file also lists the previous stage's clusters (B3H-11, B4H-08, B4H-11); v1 counted them, so the main
             metric does too. A "current-stage clusters only" variant is reported next to it.
  * picks  = k channels per stage, k = number of clusters in that file (design data, known before pumping).
  * recall = share of clusters with a pick within HIT_FT (10 ft); averaged over stages (v1's number).
  * precision = share of picks within 10 ft of a cluster (k picks for k clusters, so recall can't be bought
               by picking more spots). Pooled (count-weighted) versions are reported too.
  * stages used: those with >= 3 flow blocks and >= 5 channels (all 50).

What changed from v1 (all fixed before any hidden-stage score was computed; see HFTS2_FLOW_NOTES.md):
  1. Depth datum. v1 placed each channel at the "Depth (ft)" column of TimeDepthAmpitude*.csv, but the
     perforation depths are ftKB. The vendor's channel table (AllChannelsCalculationsOverDepth.csv, column
     "Depth (ftKB)", same channel numbers) puts every channel exactly 26.0 ft deeper in all 50 stages: a
     kelly-bushing vs ground datum offset. v2 reads each channel's ftKB depth from that table by channel number.
     Only the depth column is read; the DAS-derived fluid shares in that file are never used.
  2. Peak picking with non-max suppression at the tolerance scale: picks >= 2 x HIT_FT apart (7 channels at
     3.28 ft), so one cluster can't absorb two picks (v1 used 3 channels = 9.8 ft).
  3. (second model) a per-channel HistGradientBoosting score trained on the 39 dev stages (label: channel within
     10 ft of a cluster), using only DAS energy features (no position in the window: the vendor's channel window
     is centred on the clusters, which would be a shortcut). Same NMS peak picking.

Honest splits: v1's localisation was unsupervised and scored on all 50 stages. v2 settings were chosen on the
39 dev stages only; the 11 hidden stages (B3H 20-25, B4H 21-26) are the honest number, scored once. Cross-well
(train one well, test the other) for the trained model.

Shortcut probe: k evenly spaced picks across the vendor's channel window, no DAS at all.

    python -m modules.leak.hfts2_flow_v2
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "2")

import argparse
import json
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.ndimage import maximum_filter1d, median_filter, uniform_filter1d
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.model_selection import GroupKFold

from modules.leak import hfts2_flow as v1

RESULTS = Path(__file__).resolve().parent / "results_hfts2_flow_v2.json"
PROJECT = v1.PROJECT
HIT_FT = v1.HIT_FT                       # 10 ft tolerance, unchanged
NMS_FT = 2 * HIT_FT                      # picks at least 20 ft apart
EARLY_FLOW_S = 600                       # "early answer": only the first 10 min of flow blocks
HGB_LOC = dict(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=40, l2_regularization=1.0,
               random_state=0)
N_RANDOM = 500


# ================================================================================================ data
def channel_ftkb(stages: dict) -> None:
    """Add s['depth_kb']: each channel's ftKB depth from the vendor's channel table, matched by channel number."""
    for well, st, d in v1._stage_dirs():
        s = stages[f"{well}-{st:02d}"]
        ch = pd.read_csv(next(d.glob("TimeDepthAmpitude*.csv")), skiprows=2, header=None, usecols=[0, 1]).to_numpy(float)
        tab = pd.read_csv(d / "AllChannelsCalculationsOverDepth.csv", usecols=[0, 1]).to_numpy(float)
        kb = dict(zip(tab[:, 1].astype(int), tab[:, 0]))
        off = np.array([kb[int(c)] - z for z, c in ch if int(c) in kb])
        # channels missing from the table: use the stage's median offset (it is 26.0 ft everywhere)
        s["depth_kb"] = np.array([kb.get(int(c), z + np.median(off)) for z, c in ch])
        s["kb_offset_ft"] = float(np.median(off))
        summ = pd.read_csv(next(d.glob("Summary-stage*.csv")))
        s["perf_stage"] = summ.iloc[:, 0].to_numpy(int)
        assert len(s["depth_kb"]) == len(s["depth"])


def block_flow(s):
    on = s["on"]
    return np.array([on[a:b].mean() for a, b in zip(s["starts"], s["ends"])])


def usable(s, frac) -> bool:              # identical to v1's filter
    return (frac >= 0.5).sum() >= 3 and len(s["depth"]) >= 5


# ================================================================================================ channel scores
def elev(s, frac, flow_mask=None):
    """v1's map: mean energy over flow blocks minus mean over no-flow blocks (10th pct if < 3 no-flow blocks)."""
    V = s["V"]
    fl = (frac >= 0.5) if flow_mask is None else flow_mask
    nf = frac < 0.5
    base = np.nanmean(V[:, nf], 1) if nf.sum() >= 3 else np.nanpercentile(V, 10, axis=1)
    e = np.nanmean(V[:, fl], 1) - base
    return np.nan_to_num(e, nan=np.nanmin(e) if np.isfinite(e).any() else 0.0)


def channel_features(s, frac) -> np.ndarray:
    """Per-channel DAS features (no channel position): three energy maps x (level, local contrast, rank) + persistence."""
    V = s["V"]
    fl = frac >= 0.5
    W = V[:, fl]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        Z = (W - np.nanmedian(W, 0)) / (np.nanstd(W, 0) + 1e-6)          # per-block normalisation across channels
        rank_map = np.nan_to_num(np.nanmean(Z, 1))
        flow_map = np.nan_to_num(np.nanmean(W, 1))
        Zf = np.nan_to_num(Z, nan=-9.0)
        persist = (Zf == maximum_filter1d(Zf, 7, axis=0)).mean(1)          # share of flow blocks it is a local max
    cols = []
    for x in (elev(s, frac), rank_map, flow_map):
        x = x - np.median(x)
        sd = np.std(x) + 1e-6
        cols += [x / sd, (x - median_filter(x, 15, mode="nearest")) / sd, (x - uniform_filter1d(x, 7, mode="nearest")) / sd,
                 (x - maximum_filter1d(x, 7)) / sd, np.argsort(np.argsort(-x)) / len(x)]
    cols.append(persist)
    return np.column_stack(cols)


def near_label(s) -> np.ndarray:
    z = s["depth_kb"]
    return np.array([np.min(np.abs(s["perf_depth"] - q)) <= HIT_FT for q in z]).astype(int)


def nms_peaks(x, k, depth, min_ft):
    """Greedy non-max suppression: highest score first, keep picks >= min_ft apart in depth."""
    picks = []
    for i in np.argsort(-x):
        if all(abs(depth[i] - depth[j]) >= min_ft for j in picks):
            picks.append(i)
        if len(picks) == k:
            break
    return np.array(picks, int)


# ================================================================================================ scoring
def score_stage(z_picks, perfs):
    d_perf = np.array([np.min(np.abs(z_picks - p)) for p in perfs])
    d_pick = np.array([np.min(np.abs(perfs - q)) for q in z_picks])
    return {"recall": float(np.mean(d_perf <= HIT_FT)), "precision": float(np.mean(d_pick <= HIT_FT)),
            "n_perfs": int(len(perfs)), "n_found": int((d_perf <= HIT_FT).sum()),
            "n_picks": int(len(z_picks)), "n_true_picks": int((d_pick <= HIT_FT).sum()),
            "mean_ft_perf_to_pick": float(d_perf.mean())}


def summarise(per: list[dict]) -> dict:
    if not per:
        return {}
    a = lambda k: float(np.mean([p[k] for p in per]))
    s = lambda k: int(sum(p[k] for p in per))
    return {"n_stages": len(per), "recall_mean_over_stages": a("recall"), "precision_mean_over_stages": a("precision"),
            "recall_pooled": s("n_found") / s("n_perfs"), "precision_pooled": s("n_true_picks") / s("n_picks"),
            "n_perfs": s("n_perfs"), "n_picks": s("n_picks"), "mean_ft_perf_to_pick": a("mean_ft_perf_to_pick")}


def evaluate(stages, keys, picker, depth_key="depth_kb", cur_only=False) -> dict:
    """picker(s, frac, k) -> channel indices. Truth = all Summary rows (v1) or current-stage clusters only."""
    per = []
    for key in keys:
        s = stages[key]
        frac = block_flow(s)
        if not usable(s, frac):
            continue
        perfs = s["perf_depth"]
        if cur_only:
            perfs = perfs[s["perf_stage"] == s["stage"]]
        picks = picker(s, frac, len(s["perf_depth"]))
        per.append({"stage": key, **score_stage(s[depth_key][picks], perfs)})
    return {**summarise(per), "per_stage": per}


def random_baseline(stages, keys, depth_key="depth_kb", cur_only=False) -> dict:
    rng = np.random.default_rng(0)
    R, P = [], []
    for key in keys:
        s = stages[key]
        frac = block_flow(s)
        if not usable(s, frac):
            continue
        perfs = s["perf_depth"] if not cur_only else s["perf_depth"][s["perf_stage"] == s["stage"]]
        k = len(s["perf_depth"])
        r = [score_stage(s[depth_key][rng.choice(len(s["depth"]), size=k, replace=False)], perfs) for _ in range(N_RANDOM)]
        R.append(np.mean([x["recall"] for x in r]))
        P.append(np.mean([x["precision"] for x in r]))
    return {"n_stages": len(R), "recall_mean_over_stages": float(np.mean(R)), "precision_mean_over_stages": float(np.mean(P)),
            "draws_per_stage": N_RANDOM}


# ================================================================================================ pickers
def pick_v1(s, frac, k):                              # v1 exactly: elevation, top-k with >= 3 channels apart
    return v1._peaks(elev(s, frac), k, min_sep=3)


def pick_even(s, frac, k):                            # shortcut probe: no DAS, k evenly spaced channels
    n = len(s["depth"])
    return np.round(np.linspace(0, n - 1, k + 2)[1:-1]).astype(int)


def pick_v2(s, frac, k):                              # v1 map + NMS at 2 x tolerance (ftKB depths)
    return nms_peaks(elev(s, frac), k, s["depth_kb"], NMS_FT)


def pick_v2_early(s, frac, k):                        # same, but only the first EARLY_FLOW_S seconds of flow blocks
    fl = frac >= 0.5
    t_on = np.cumsum(np.where(fl, s["ends"] - s["starts"], 0))
    m = fl & (t_on - (s["ends"] - s["starts"]) < EARLY_FLOW_S)
    if m.sum() < 1:
        m = fl
    return nms_peaks(elev(s, frac, flow_mask=m), k, s["depth_kb"], NMS_FT)


def hgb_picker(score_by_stage):
    def f(s, frac, k):
        return nms_peaks(score_by_stage[f"{s['well']}-{s['stage']:02d}"], k, s["depth_kb"], NMS_FT)
    return f


def train_hgb(stages, keys):
    X, y = [], []
    for key in keys:
        s = stages[key]
        frac = block_flow(s)
        if usable(s, frac):
            X.append(channel_features(s, frac))
            y.append(near_label(s))
    return HistGradientBoostingClassifier(**HGB_LOC).fit(np.vstack(X), np.concatenate(y))


def predict_hgb(model, stages, keys):
    out = {}
    for key in keys:
        s = stages[key]
        frac = block_flow(s)
        if usable(s, frac):
            out[key] = model.predict_proba(channel_features(s, frac))[:, 1]
    return out


def hgb_grouped_cv(stages, keys, k=5):
    keys = [x for x in keys if usable(stages[x], block_flow(stages[x]))]
    out = {}
    for tr, te in GroupKFold(n_splits=k).split(keys, groups=keys):
        m = train_hgb(stages, [keys[i] for i in tr])
        out.update(predict_hgb(m, stages, [keys[i] for i in te]))
    return out


# ================================================================================================ driver
def _strip(d):
    return {k: v for k, v in d.items() if k != "per_stage"}


def run(log_records=True) -> dict:
    t0 = time.time()
    _, stages = v1.build_blocks()
    channel_ftkb(stages)
    keys = sorted(stages)
    dev = [k for k in keys if stages[k]["stage"] not in v1.HIDDEN[stages[k]["well"]]]
    hid = [k for k in keys if stages[k]["stage"] in v1.HIDDEN[stages[k]["well"]]]
    wells = {w: [k for k in keys if stages[k]["well"] == w] for w in ("B3H", "B4H")}

    cv_scores = hgb_grouped_cv(stages, dev)
    hid_scores = predict_hgb(train_hgb(stages, dev), stages, hid)
    xw = {}
    for a, b in (("B3H", "B4H"), ("B4H", "B3H")):
        xw[f"train_{a}_test_{b}"] = predict_hgb(train_hgb(stages, wells[a]), stages, wells[b])

    methods = {
        "v1_as_published (ft datum, NMS 3 ch)": (pick_v1, "depth"),
        "v1_map_ftKB_datum (NMS 3 ch)": (pick_v1, "depth_kb"),
        "probe_even_spacing_no_DAS (ftKB)": (pick_even, "depth_kb"),
        "v2_unsupervised (ftKB, NMS 20 ft)": (pick_v2, "depth_kb"),
        "v2_unsupervised_first_10min_of_flow": (pick_v2_early, "depth_kb"),
    }
    res = {"metric": {"truth": "perforation-cluster depths (ftKB) in Summary-stageN.csv (all rows, as v1)",
                      "tolerance_ft": HIT_FT, "picks_per_stage": "k = number of clusters in that file",
                      "recall": "share of clusters with a pick within 10 ft (v1's 'perfs_found_within_10ft')",
                      "precision": "share of picks within 10 ft of a cluster",
                      "headline": "recall_mean_over_stages on the 11 hidden stages (v2 settings chosen on dev only)"},
           "settings_locked_before_hidden": {"nms_ft": NMS_FT, "hgb": HGB_LOC, "early_flow_s": EARLY_FLOW_S,
                                             "kb_offset_ft_by_stage_unique": sorted({round(s["kb_offset_ft"], 2)
                                                                                     for s in stages.values()})},
           "splits": {"dev_stages": dev, "hidden_stages": hid}}
    for split, ks in (("hidden_11_stages", hid), ("dev_39_stages", dev), ("all_50_stages", keys)):
        r = {}
        for name, (fn, dk) in methods.items():
            r[name] = evaluate(stages, ks, fn, depth_key=dk)
            r[name]["current_stage_clusters_only"] = _strip(evaluate(stages, ks, fn, depth_key=dk, cur_only=True))
        r["random_picks (ftKB)"] = random_baseline(stages, ks)
        r["random_picks (ftKB)"]["current_stage_clusters_only"] = random_baseline(stages, ks, cur_only=True)
        res[split] = r
    # trained model: dev = grouped CV, hidden = trained on all dev, cross-well both ways
    for split, sc, ks in (("dev_39_stages", cv_scores, dev), ("hidden_11_stages", hid_scores, hid)):
        name = "v2_hgb_channel_model (NMS 20 ft)" + (" [5-fold grouped CV]" if split.startswith("dev") else "")
        res[split][name] = evaluate(stages, ks, hgb_picker(sc))
        res[split][name]["current_stage_clusters_only"] = _strip(evaluate(stages, ks, hgb_picker(sc), cur_only=True))
    res["cross_well_hgb"] = {k: _strip(evaluate(stages, list(sc), hgb_picker(sc))) for k, sc in xw.items()}
    res["cross_well_v2_unsupervised_same_stages"] = {
        k: _strip(evaluate(stages, list(sc), pick_v2)) for k, sc in xw.items()}
    res["minutes"] = round((time.time() - t0) / 60, 2)
    _print(res)
    RESULTS.write_text(json.dumps(res, indent=1, default=float))
    print(f"results -> {RESULTS}")
    if log_records:
        _log(res)
    return res


def _print(res):
    for split in ("dev_39_stages", "hidden_11_stages", "all_50_stages"):
        print(f"\n{split}: recall (mean/pooled)  precision (mean/pooled)  | current-stage-only recall/precision")
        for n, m in res[split].items():
            c = m.get("current_stage_clusters_only", {})
            print(f"  {n:52s} {m['recall_mean_over_stages']:.3f}/{m.get('recall_pooled', float('nan')):.3f}  "
                  f"{m['precision_mean_over_stages']:.3f}/{m.get('precision_pooled', float('nan')):.3f}  | "
                  f"{c.get('recall_mean_over_stages', float('nan')):.3f} {c.get('precision_mean_over_stages', float('nan')):.3f}")
    for k, m in res["cross_well_hgb"].items():
        u = res["cross_well_v2_unsupervised_same_stages"][k]
        print(f"  cross-well {k}: hgb recall {m['recall_mean_over_stages']:.3f} precision {m['precision_mean_over_stages']:.3f}"
              f" | unsupervised v2 recall {u['recall_mean_over_stages']:.3f}")


def _log(res):
    from engine.records import record
    h, d, a = res["hidden_11_stages"], res["dev_39_stages"], res["all_50_stages"]
    data = ("HFTS-2 OptaSense HFP 50-200 Hz energy, B3H+B4H, 50 stages; truth = perforation-cluster depths (ftKB); "
            "k picks per stage; hit = within 10 ft; hidden = 11 last stages")
    u, m = "v2_unsupervised (ftKB, NMS 20 ft)", "v2_hgb_channel_model (NMS 20 ft)"
    pr = lambda x: (f"recall {x['recall_mean_over_stages']:.2f}, precision {x['precision_mean_over_stages']:.2f}")
    record(PROJECT, "where v2: ftKB datum fix + NMS 20 ft (unsupervised)",
           tried="v1 energy-rise map; channels placed at the vendor's ftKB channel depths (v1 was 26 ft shallow); "
                 "k peaks with non-max suppression at 2 x tolerance",
           why="perforation depths are ftKB, v1's channel depths were not; one cluster should not absorb two picks",
           data=data, open_score=d[u]["recall_mean_over_stages"], hidden_score=h[u]["recall_mean_over_stages"],
           per_class={"hidden": _strip(h[u]), "all_50": _strip(a[u])},
           outcome="better", verified="settings fixed on dev stages; 11 hidden stages scored once",
           lesson=(f"hidden {pr(h[u])} vs v1-as-published {pr(h['v1_as_published (ft datum, NMS 3 ch)'])}, "
                   f"even-spacing no-DAS probe {pr(h['probe_even_spacing_no_DAS (ftKB)'])}; all 50: {pr(a[u])}"),
           minutes=res["minutes"])
    record(PROJECT, "where v2b: HGB per-channel model + NMS 20 ft",
           tried="HistGradientBoosting per channel on 16 DAS energy features (3 maps x level/contrast/rank + "
                 "persistence), trained on dev stages; no position features; NMS top-k",
           why="learn which energy patterns sit at clusters rather than one hand-made map",
           data=data, open_score=d[m + " [5-fold grouped CV]"]["recall_mean_over_stages"],
           hidden_score=h[m]["recall_mean_over_stages"], per_class={"hidden": _strip(h[m]), "cross_well": res["cross_well_hgb"]},
           outcome="same", verified="grouped CV on dev; hidden scored once; cross-well both ways",
           lesson=f"hidden {pr(h[m])}; cross-well " + "; ".join(f"{k} {pr(v)}" for k, v in res["cross_well_hgb"].items()),
           minutes=0.0)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--no-records", action="store_true")
    a = ap.parse_args()
    run(log_records=not a.no_records)


if __name__ == "__main__":
    main()
