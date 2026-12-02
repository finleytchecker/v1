"""Is fluid flowing out of the well right now, and where? HFTS-2 fibre (DAS) during hydraulic fracturing.

Data: data/real/hfts2-das-hfp-cwc (DOE NETL EDX, HFTS-2, OptaSense HFP, CC-BY). Per stage of wells B3H (24 stages)
and B4H (26 stages): DAS 50-200 Hz band energy per channel around the stage, written once per second, plus the
treatment pump record per second.

What we found in the files (and what it means for the test):
  * The energy is NOT really 1-s data. It is a block value repeated every second: 20-s blocks in most B3H stages,
    60-s blocks in B4H, 1-s in a few B3H stages. Every model here works on the native blocks (one row per block),
    so the timing metric can't be finer than a block, and we report it both as "block start" (optimistic) and
    "block end" (the value can only be known after its block ends: the honest latency).
  * Flow truth = slurry rate above RATE_THR bbl/min (independent of the DAS). A block is "flow" if most of its
    seconds are. Flow is ON ~90% of the time inside these stage files: accuracy flatters "always flow".
  * Where the fluid leaves: perforation-cluster depths (Summary-stageN.csv). Per-cluster fluid share is computed
    by OptaSense FROM this same DAS, so it is only a soft cross-check, never used for training.

Honest splits (never random seconds/blocks):
  * open  = 5-fold grouped CV over whole stages of the 39 earlier stages (both wells).
  * hidden = the last stages of each well (B3H 20-25, B4H 21-26; 11 stages), locked, scored once.
  * cross-well = train on all of one well, test on the other (different block length too).
Features are causal: each block only sees itself and earlier blocks of the same stage.

    python -m modules.leak.hfts2_flow
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "2")

import argparse
import json
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import GroupKFold

from engine.config import PROJECT_ROOT

DATA = PROJECT_ROOT / "data" / "real" / "hfts2-das-hfp-cwc" / "raw" / "Anadarko_HFTS2_HFP_Stage_Results"
CACHE = PROJECT_ROOT / "data" / "features" / "hfts2-flow" / "blocks.pkl"
RESULTS = Path(__file__).resolve().parent / "results_hfts2_flow.json"
PROJECT = "Fiber: flow detection (HFTS-2)"

RATE_THR = 5.0                     # bbl/min slurry rate: above = fluid is being pushed out through the perforations
HIDDEN = {"B3H": {20, 22, 23, 24, 25}, "B4H": {21, 22, 23, 24, 25, 26}}
ONSET_QUIET_S, ONSET_ON_S = 120, 120   # an onset needs >= 2 min of no flow before and >= 2 min of flow after
MISS_AFTER_S = 1800                # not fired within 30 min of an onset = missed
HIT_FT = 10.0                      # a perforation is "found" if a picked channel is within 10 ft of it
HGB = dict(learning_rate=0.05, max_iter=250, max_leaf_nodes=15, min_samples_leaf=20, l2_regularization=1.0,
           class_weight="balanced", random_state=0)


# ================================================================================================ reading
def _stage_dirs():
    for d in sorted(DATA.glob("Anadarko * HFP Stage Results*/Stage *")):
        yield re.search(r"(B\dH)", str(d)).group(1), int(d.name.split()[-1]), d


def read_stage(d: Path) -> dict:
    tda = next(d.glob("TimeDepthAmpitude*.csv"))
    A = pd.read_csv(tda, skiprows=2, header=None).to_numpy(float)
    depth, E = A[:, 0], A[:, 2:]
    P = pd.read_csv(next(d.glob("ImportedPumpData*.csv")), skiprows=2, header=None)
    rate = P[5].to_numpy(float)                                    # slurry rate, bbl/min
    n = min(E.shape[1], len(rate))
    E, rate = E[:, :n], rate[:n]
    summ = pd.read_csv(next(d.glob("Summary-stage*.csv")))
    perf = summ.iloc[:, 2].to_numpy(float)
    allch = pd.read_csv(d / "AllChannelsCalculationsOverDepth.csv")
    return {"depth": depth, "E": E, "rate": rate, "perf_depth": perf, "perf_fluid": summ.iloc[:, 4].to_numpy(float),
            "optasense_depth": allch.iloc[:, 0].to_numpy(float), "optasense_fluid": allch.iloc[:, 3].to_numpy(float)}


def blocks_of(E: np.ndarray) -> np.ndarray:
    """Start column of each native block (the value changes in at least one channel)."""
    chg = np.any(E[:, 1:] != E[:, :-1], axis=0)
    return np.concatenate([[0], np.flatnonzero(chg) + 1])


# ================================================================================================ features
FEATS = ["med", "mean", "p90", "max", "min", "std", "contrast", "spread",
         "d_prev", "d_first", "d_runmin", "frac_up_runmin", "frac_up_first", "d_prev_max"]
SNAPSHOT = FEATS[:8]               # this block only, no memory of the stage (no 'quiet start' assumption)
MODELS = {"hgb_causal_features": FEATS, "hgb_snapshot_only": SNAPSHOT,
          "probe_time_since_start_only": ["t0"]}   # shortcut probe: flow-off blocks bunch at stage start/end


def block_features(V: np.ndarray) -> np.ndarray:
    """V: channels x blocks (energy, NaN = missing). Causal features per block."""
    nb = V.shape[1]
    med = np.nanmedian(V, 0)
    out = np.zeros((nb, len(FEATS)))
    first = V[:, 0]
    runmin = np.copy(V[:, 0])
    prev = V[:, 0]
    for j in range(nb):
        v = V[:, j]
        runmin = np.fmin(runmin, v)
        p10, p90 = np.nanpercentile(v, [10, 90])
        out[j] = [med[j], np.nanmean(v), p90, np.nanmax(v), np.nanmin(v), np.nanstd(v), np.nanmax(v) - med[j],
                  p90 - p10,
                  med[j] - np.nanmedian(prev), med[j] - np.nanmedian(first), med[j] - np.nanmedian(runmin),
                  np.nanmean(v - runmin > 3), np.nanmean(v - first > 3), np.nanmax(v - prev)]
        prev = v
    return out


def build_blocks(rebuild: bool = False) -> tuple[pd.DataFrame, dict]:
    if CACHE.exists() and not rebuild:
        d = pd.read_pickle(CACHE)
        return d["blocks"], d["stages"]
    rows, stages = [], {}
    for well, st, d in _stage_dirs():
        s = read_stage(d)
        E = np.where(s["E"] <= -999, np.nan, s["E"])               # -1000 = vendor "no value"
        starts = blocks_of(np.nan_to_num(E, nan=-1000))
        ends = np.concatenate([starts[1:], [E.shape[1]]])
        V = E[:, starts]
        F = block_features(V)
        on = s["rate"] > RATE_THR
        frac = np.array([on[a:b].mean() for a, b in zip(starts, ends)])
        L = int(np.median(ends - starts))
        key = f"{well}-{st:02d}"
        stages[key] = {"well": well, "stage": st, "block_s": L, "n_ch": int(E.shape[0]), "seconds": int(E.shape[1]),
                       "flow_frac_s": float(on.mean()), "starts": starts, "ends": ends, "on": on, "V": V,
                       "depth": s["depth"], "perf_depth": s["perf_depth"], "perf_fluid": s["perf_fluid"],
                       "optasense_depth": s["optasense_depth"], "optasense_fluid": s["optasense_fluid"]}
        for j in range(len(starts)):
            rows.append({"stage": key, "well": well, "stage_no": st, "block": j, "t0": int(starts[j]),
                         "t1": int(ends[j]), "label": int(frac[j] >= 0.5),
                         "hidden": st in HIDDEN[well], **dict(zip(FEATS, F[j]))})
    df = pd.DataFrame(rows)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    pd.to_pickle({"blocks": df, "stages": stages}, CACHE)
    return df, stages


# ================================================================================================ scoring
def metrics(y, p, thr=0.5) -> dict:
    y, p = np.asarray(y), np.asarray(p, float)
    yh = (p >= thr).astype(int)
    pos, neg = y == 1, y == 0
    cr = float(yh[pos].mean()) if pos.any() else None
    fa = float(yh[neg].mean()) if neg.any() else None
    return {"n_blocks": int(len(y)), "n_flow": int(pos.sum()), "n_noflow": int(neg.sum()),
            "accuracy": float((yh == y).mean()), "catch_rate": cr, "false_alarm_rate": fa,
            "balanced_accuracy": (cr + 1 - fa) / 2 if cr is not None and fa is not None else None,
            "roc_auc": float(roc_auc_score(y, p)) if pos.any() and neg.any() and len(np.unique(p)) > 1 else 0.5}


def onsets(on: np.ndarray) -> list[int]:
    """Seconds where flow switches on after >= ONSET_QUIET_S off and stays on >= ONSET_ON_S."""
    out = []
    ch = np.flatnonzero(np.diff(on.astype(int)) == 1) + 1
    for t in ch:
        if t >= ONSET_QUIET_S and not on[t - ONSET_QUIET_S:t].any() and on[t:t + ONSET_ON_S].mean() > 0.95:
            out.append(int(t))
    return out


def timing(df_te: pd.DataFrame, fire: np.ndarray, stages: dict) -> dict:
    """Delay from each flow onset (pump record) to the first fired block, and early fires before it."""
    d_end, d_start, missed, early = [], [], 0, 0
    n = 0
    for key, g in df_te.assign(fire=fire).groupby("stage"):
        s = stages[key]
        for t in onsets(s["on"]):
            n += 1
            cand = g[(g.t1 > t) & (g.t0 <= t + MISS_AFTER_S) & g.fire.astype(bool)]
            pre = g[(g.t1 <= t) & (g.t0 >= t - 600)]
            early += int(pre.fire.any())
            if cand.empty:
                missed += 1
                continue
            b = cand.iloc[0]
            d_start.append(max(0, b.t0 - t))
            d_end.append(b.t1 - t)
    q = lambda a, k: float(np.percentile(a, k)) if len(a) else None
    return {"n_onsets": n, "detected": n - missed, "missed_within_30min": missed,
            "fired_in_10min_before_onset": early,
            "delay_s_block_end_median": q(d_end, 50), "delay_s_block_end_p90": q(d_end, 90),
            "delay_s_block_start_median": q(d_start, 50),
            "frac_detected_within_60s_block_end": float(np.mean(np.array(d_end) <= 60)) if d_end else None,
            "frac_detected_within_300s_block_end": float(np.mean(np.array(d_end) <= 300)) if d_end else None,
            "note": "block_end = honest latency (value known only after its block closes); block_start = optimistic"}


# ================================================================================================ models
def fit_hgb(tr, te, cols):
    m = HistGradientBoostingClassifier(**HGB).fit(tr[cols].to_numpy(), tr.label.to_numpy())
    return m.predict_proba(te[cols].to_numpy())[:, 1]


def fit_threshold(tr, te, col="d_first"):
    """One number: the energy feature, threshold picked on training stages to maximise catch - false alarm."""
    x, y = tr[col].to_numpy(), tr.label.to_numpy()
    qs = np.unique(np.nanpercentile(x, np.linspace(1, 99, 197)))
    j = [np.nanmean(x[y == 1] >= q) - np.nanmean(x[y == 0] >= q) for q in qs]
    thr = qs[int(np.argmax(j))]
    xt = te[col].to_numpy()
    return np.nan_to_num(xt - thr, nan=-1e9), float(thr)      # score > 0 = fire


def evaluate(tr, te, stages) -> dict:
    out = {}
    maj = float(tr.label.mean() >= 0.5)
    out["majority_class"] = {"predicts": "flow" if maj else "no flow",
                             **metrics(te.label, np.full(len(te), maj)), "timing": timing(te, np.full(len(te), maj > 0), stages)}
    for col in ("med", "d_first"):
        s, thr = fit_threshold(tr, te, col)
        m = metrics(te.label, s, thr=0.0)
        m["roc_auc"] = float(roc_auc_score(te.label, te[col].fillna(-1e9))) if te.label.nunique() > 1 else 0.5
        out[f"energy_threshold_{col}"] = {"threshold": thr, **m, "timing": timing(te, s > 0, stages)}
    for name, cols in MODELS.items():
        p = fit_hgb(tr, te, cols)
        out[name] = {**metrics(te.label, p), "timing": timing(te, p >= 0.5, stages)}
    return out


def grouped_cv(df, stages, k=5) -> dict:
    gk = GroupKFold(n_splits=k)
    P = {n: np.zeros(len(df)) for n in ("maj", "thr_med", "thr_first", *MODELS)}
    for tr_i, te_i in gk.split(df, df.label, df.stage):
        tr, te = df.iloc[tr_i], df.iloc[te_i]
        assert not set(tr.stage) & set(te.stage)
        P["maj"][te_i] = float(tr.label.mean() >= 0.5)
        for name, cols in MODELS.items():
            P[name][te_i] = fit_hgb(tr, te, cols)
        P["thr_med"][te_i] = fit_threshold(tr, te, "med")[0]
        P["thr_first"][te_i] = fit_threshold(tr, te, "d_first")[0]
    res = {"folds": k, "n_stages": int(df.stage.nunique()),
           "majority_class": {**metrics(df.label, P["maj"]), "timing": timing(df, P["maj"] > 0, stages)}}
    for name in MODELS:
        res[name] = {**metrics(df.label, P[name]), "timing": timing(df, P[name] >= 0.5, stages)}
    for c, key in (("med", "thr_med"), ("d_first", "thr_first")):
        m = metrics(df.label, P[key], thr=0.0)
        m["roc_auc"] = float(roc_auc_score(df.label, df[c].fillna(-1e9)))
        res[f"energy_threshold_{c}"] = {**m, "timing": timing(df, P[key] > 0, stages)}
    return res


# ================================================================================================ where
def localise(stages: dict) -> dict:
    """Unsupervised: per stage, channel energy rise during flow vs no flow; compare peaks with perforation depths."""
    rng = np.random.default_rng(0)
    per, dist, dist_rand, hits, hits_rand, aucs, rhos = [], [], [], [], [], [], []
    for key, s in stages.items():
        V, starts, ends, on = s["V"], s["starts"], s["ends"], s["on"]
        frac = np.array([on[a:b].mean() for a, b in zip(starts, ends)])
        fl, nf = frac >= 0.5, frac < 0.5
        if fl.sum() < 3 or len(s["depth"]) < 5:
            continue
        base = np.nanmean(V[:, nf], 1) if nf.sum() >= 3 else np.nanpercentile(V, 10, axis=1)
        elev = np.nanmean(V[:, fl], 1) - base
        elev = np.nan_to_num(elev, nan=np.nanmin(elev))
        depth = s["depth"]
        perfs = s["perf_depth"]
        k = len(perfs)
        picks = _peaks(elev, k, min_sep=3)
        d_pick = [np.min(np.abs(depth[picks] - p)) for p in perfs]
        rand = []
        rand_hit = []
        for _ in range(500):
            r = rng.choice(len(depth), size=k, replace=False)
            dd = [np.min(np.abs(depth[r] - p)) for p in perfs]
            rand.append(np.mean(dd)); rand_hit.append(np.mean(np.array(dd) <= HIT_FT))
        near = np.array([np.min(np.abs(perfs - z)) <= 5.0 for z in depth])
        auc = float(roc_auc_score(near, elev)) if 0 < near.sum() < len(near) else None
        od, of = s["optasense_depth"], s["optasense_fluid"]
        of_i = np.interp(depth, od, of) if len(od) > 1 else None
        rho = float(spearmanr(elev, of_i).correlation) if of_i is not None and np.std(of_i) > 0 else None
        dist.append(np.mean(d_pick)); dist_rand.append(np.mean(rand))
        hits.append(np.mean(np.array(d_pick) <= HIT_FT)); hits_rand.append(np.mean(rand_hit))
        if auc is not None:
            aucs.append(auc)
        if rho is not None and np.isfinite(rho):
            rhos.append(rho)
        per.append({"stage": key, "n_perfs": int(k), "n_channels": int(len(depth)),
                    "mean_ft_perf_to_nearest_pick": float(np.mean(d_pick)), "random_picks_mean_ft": float(np.mean(rand)),
                    "perfs_found_within_10ft": float(np.mean(np.array(d_pick) <= HIT_FT)),
                    "random_found_within_10ft": float(np.mean(rand_hit)), "channel_auc_near_perf": auc,
                    "spearman_vs_optasense_fluid_share": rho,
                    "baseline": "flow-vs-noflow blocks" if nf.sum() >= 3 else "10th percentile over time"})
    return {"n_stages": len(per),
            "mean_ft_perf_to_nearest_pick": float(np.mean(dist)), "random_mean_ft": float(np.mean(dist_rand)),
            "perfs_found_within_10ft": float(np.mean(hits)), "random_found_within_10ft": float(np.mean(hits_rand)),
            "stages_better_than_random_distance": int(np.sum(np.array(dist) < np.array(dist_rand))),
            "channel_auc_near_perf_mean": float(np.mean(aucs)) if aucs else None,
            "spearman_vs_optasense_fluid_share_mean": float(np.mean(rhos)) if rhos else None,
            "note": "unsupervised (no training, nothing tuned on these stages); k picks = number of clusters, "
                    ">= 3 channels (~10 ft) apart; OptaSense fluid share is itself DAS-derived (soft check only)",
            "per_stage": per}


def _peaks(x, k, min_sep):
    order = np.argsort(-x)
    picks = []
    for i in order:
        if all(abs(i - j) >= min_sep for j in picks):
            picks.append(i)
        if len(picks) == k:
            break
    return np.array(picks)


# ================================================================================================ driver
def _strip(d):
    return {k: (_strip(v) if isinstance(v, dict) else v) for k, v in d.items() if k != "_p"}


def run(rebuild=False, log_records=True) -> dict:
    t0 = time.time()
    df, stages = build_blocks(rebuild)
    df = df.replace([np.inf, -np.inf], np.nan)
    dev, hid = df[~df.hidden], df[df.hidden]
    info = {"stages": int(df.stage.nunique()), "blocks": int(len(df)),
            "flow_share_blocks": float(df.label.mean()),
            "block_seconds_by_well": {w: dict(pd.Series([s["block_s"] for s in stages.values() if s["well"] == w])
                                              .value_counts().sort_index().astype(int)) for w in ("B3H", "B4H")},
            "onsets_total": int(sum(len(onsets(s["on"])) for s in stages.values())),
            "dev_stages": int(dev.stage.nunique()), "hidden_stages": sorted(hid.stage.unique().tolist()),
            "rate_threshold_bbl_min": RATE_THR}
    info["block_seconds_by_well"] = {w: {str(k): int(v) for k, v in d.items()} for w, d in info["block_seconds_by_well"].items()}
    print(json.dumps(info, indent=1))
    res = {"setup": info, "features": FEATS, "model": "HistGradientBoostingClassifier", "params": HGB}
    t = time.time()
    res["open_grouped_cv_dev_stages"] = grouped_cv(dev, stages)
    res["hidden_last_stages"] = _strip(evaluate(dev, hid, stages))
    res["cross_well"] = {f"train_{a}_test_{b}": _strip(evaluate(df[df.well == a], df[df.well == b], stages))
                         for a, b in (("B3H", "B4H"), ("B4H", "B3H"))}
    res["minutes_detection"] = round((time.time() - t) / 60, 2)
    t = time.time()
    res["localisation"] = loc = localise(stages)
    res["minutes_localisation"] = round((time.time() - t) / 60, 2)
    res["minutes_total"] = round((time.time() - t0) / 60, 2)
    _print(res)
    RESULTS.write_text(json.dumps(res, indent=1, default=float))
    print(f"results -> {RESULTS}")
    if log_records:
        _log(res, info)
    return res


def _row(name, m):
    t = m.get("timing", {})
    return (f"  {name:28s} catch {m['catch_rate']:.2f}  false-alarm {m['false_alarm_rate']:.2f}  acc {m['accuracy']:.2f}"
            f"  bal {m['balanced_accuracy']:.2f}  AUC {m['roc_auc']:.2f}  | onsets {t.get('detected')}/{t.get('n_onsets')}"
            f"  delay(end) med {t.get('delay_s_block_end_median')} s  early-fires {t.get('fired_in_10min_before_onset')}")


def _print(res):
    for title, block in (("OPEN grouped CV (dev stages)", res["open_grouped_cv_dev_stages"]),
                         ("HIDDEN last stages", res["hidden_last_stages"]),
                         *[(f"CROSS-WELL {k}", v) for k, v in res["cross_well"].items()]):
        print(f"\n{title}")
        for n in ("majority_class", "energy_threshold_med", "energy_threshold_d_first", *MODELS):
            print(_row(n, block[n]))
    loc = res["localisation"]
    print(f"\nLOCALISATION over {loc['n_stages']} stages: perf->nearest pick {loc['mean_ft_perf_to_nearest_pick']:.1f} ft "
          f"(random {loc['random_mean_ft']:.1f}); found within 10 ft {loc['perfs_found_within_10ft']:.2f} "
          f"(random {loc['random_found_within_10ft']:.2f}); channel AUC {loc['channel_auc_near_perf_mean']:.2f}; "
          f"rho vs OptaSense {loc['spearman_vs_optasense_fluid_share_mean']:.2f}")


def _log(res, info):
    from engine.records import record
    data = (f"HFTS-2 OptaSense HFP 50-200 Hz energy, wells B3H+B4H, {info['stages']} stages, {info['blocks']} native "
            f"blocks (20/60/1 s), flow = slurry rate > {RATE_THR} bbl/min ({info['flow_share_blocks']:.0%} of blocks), "
            f"{info['onsets_total']} flow onsets; hidden = {len(info['hidden_stages'])} last stages")
    o, h = res["open_grouped_cv_dev_stages"], res["hidden_last_stages"]
    cw = res["cross_well"]

    def pc(name):
        return {"open": {k: v for k, v in o[name].items()}, "hidden": h[name],
                "cross_well": {k: v[name] for k, v in cw.items()}}
    record(PROJECT, "baseline: majority class (always flow)", tried="no model: say 'flow' for every block",
           why="flow is on ~90% of the time inside the stage files; the floor any detector must beat",
           data=data, open_accuracy=o["majority_class"]["accuracy"], open_score=0.5,
           hidden_accuracy=h["majority_class"]["accuracy"], hidden_score=0.5, per_class=pc("majority_class"),
           outcome="baseline", lesson="accuracy ~0.9 with a 100% false-alarm rate: accuracy alone is meaningless here; "
                                      "use catch rate, false alarms, AUC and onset delay", minutes=0.0)
    for col, why in (("med", "plain loudness: median channel energy in the block"),
                     ("d_first", "loudness rise since the stage's first block (removes stage-to-stage offsets)")):
        n = f"energy_threshold_{col}"
        record(PROJECT, f"baseline: energy threshold ({col})",
               tried=f"one threshold on '{col}', chosen on training stages (max catch - false alarm)", why=why,
               data=data, open_accuracy=o[n]["accuracy"], open_score=o[n]["roc_auc"],
               hidden_accuracy=h[n]["accuracy"], hidden_score=h[n]["roc_auc"], per_class=pc(n), outcome="baseline",
               verified="whole stages held out (GroupKFold by stage; hidden stages never used for choosing anything)",
               lesson=f"hidden: catch {h[n]['catch_rate']:.2f}, false alarm {h[n]['false_alarm_rate']:.2f}, "
                      f"onset delay (block end) median {h[n]['timing']['delay_s_block_end_median']} s",
               minutes=0.0)
    n = "hgb_causal_features"
    better = h[n]["roc_auc"] > max(h["energy_threshold_med"]["roc_auc"], h["energy_threshold_d_first"]["roc_auc"]) + 0.02
    record(PROJECT, "v1: HGB on causal block features",
           tried="HistGradientBoosting on 14 causal per-block features (channel-energy stats, spatial contrast, "
                 "change vs previous block / first block / running minimum, share of channels risen)",
           why="flow should raise 50-200 Hz energy at the perforations relative to the same stage's quiet level",
           data=data, open_accuracy=o[n]["accuracy"], open_score=o[n]["roc_auc"],
           hidden_accuracy=h[n]["accuracy"], hidden_score=h[n]["roc_auc"], per_class=pc(n),
           outcome="better" if better else "same",
           verified="GroupKFold by stage (asserted disjoint); hidden = last 11 stages scored once; cross-well both ways",
           lesson=(f"hidden: catch {h[n]['catch_rate']:.2f}, false alarm {h[n]['false_alarm_rate']:.2f}, AUC "
                   f"{h[n]['roc_auc']:.2f}, onset delay (block end) median {h[n]['timing']['delay_s_block_end_median']} s "
                   f"({h[n]['timing']['detected']}/{h[n]['timing']['n_onsets']} onsets). Cross-well AUC "
                   f"{ {k: round(v[n]['roc_auc'], 2) for k, v in cw.items()} }. Time resolution is capped by the "
                   f"vendor's 20/60-s blocks."), minutes=res["minutes_detection"])
    n = "hgb_snapshot_only"
    record(PROJECT, "v2: HGB snapshot-only features (no stage memory)",
           tried="v1 without any history features: only this block's channel-energy stats and spatial contrast",
           why="v1's 'rise since the first block' assumes the recording starts before pumping; check it isn't needed",
           data=data, open_accuracy=o[n]["accuracy"], open_score=o[n]["roc_auc"],
           hidden_accuracy=h[n]["accuracy"], hidden_score=h[n]["roc_auc"], per_class=pc(n),
           outcome="worse" if h[n]["roc_auc"] < h["hgb_causal_features"]["roc_auc"] - 0.02 else "same",
           verified="same stage-grouped splits as v1",
           lesson=(f"hidden AUC {h[n]['roc_auc']:.2f} vs v1 {h['hgb_causal_features']['roc_auc']:.2f}; cross-well AUC "
                   f"{ {k: round(v[n]['roc_auc'], 2) for k, v in cw.items()} }"), minutes=0.0)
    n = "probe_time_since_start_only"
    record(PROJECT, "shortcut probe: time since stage start only",
           tried="HGB on one feature: seconds since the stage file starts (no DAS at all)",
           why="no-flow blocks bunch at the start/end of each stage file; a model could score by position alone",
           data=data, open_accuracy=o[n]["accuracy"], open_score=o[n]["roc_auc"],
           hidden_accuracy=h[n]["accuracy"], hidden_score=h[n]["roc_auc"], per_class=pc(n), outcome="same",
           lesson=f"position-only hidden AUC {h[n]['roc_auc']:.2f}: the part of the DAS models' score above this is "
                  f"what the fibre adds", minutes=0.0)
    loc = res["localisation"]
    record(PROJECT, "where: energy rise vs perforation depths",
           tried="per stage, channel energy during flow minus no-flow; pick k peaks (k = clusters); compare with "
                 "perforation depths; random-pick baseline",
           why="if DAS sees fluid leaving, the loudest channels should sit at the perforation clusters",
           data=f"{loc['n_stages']} stages with >= 5 channels", open_score=loc["channel_auc_near_perf_mean"],
           hidden_score=loc["channel_auc_near_perf_mean"],
           per_class={k: v for k, v in loc.items() if k != "per_stage"},
           outcome="better" if loc["perfs_found_within_10ft"] > loc["random_found_within_10ft"] + 0.05 else "same",
           verified="unsupervised, nothing tuned; 500 random-pick draws per stage as the baseline",
           lesson=(f"perforations found within 10 ft: {loc['perfs_found_within_10ft']:.2f} vs random "
                   f"{loc['random_found_within_10ft']:.2f}; mean distance {loc['mean_ft_perf_to_nearest_pick']:.1f} ft "
                   f"vs random {loc['random_mean_ft']:.1f} ft; channel AUC {loc['channel_auc_near_perf_mean']:.2f}"),
           minutes=res["minutes_localisation"])


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--no-records", action="store_true")
    a = ap.parse_args()
    run(rebuild=a.rebuild, log_records=not a.no_records)


if __name__ == "__main__":
    main()
