"""Fox Creek (Alberta) groundwater wells: labelled well-log table + honest leave-one-WELL-out rock-type test.

Two matched sources for the same GSC monitoring wells (shallow Paskapoo Fm. bedrock, 50-90 m deep):
  * GSC Open File 9168 (Crow 2024): LAS logs for 8 wells (0.05 m steps; gamma, guard / normal resistivity,
    short/long density, Vp, Vs, ATV caliper, fluid temp/conductivity), heat-pulse flow-meter (HPFM) stations for
    6 wells and ATV structure picks (bedding / joints, closed / open / flowing).
  * Rivard et al. NRCan stratigraphic logs (PUITS_logStratigraphique_V02.pdf): cuttings descriptions with
    contact depths. Transcribed by hand (pdftotext -layout, then checked against rendered pages) into
    modules/water/foxcreek_lithology.csv. MW-10-A has no page in that PDF, so it has logs but no labels;
    MW-6-C has a page but was never logged.

Depth reference: both sources are metres below ground. LAS headers say "Depth Referece: Ground Surface"; the
PDF draws ground at 0 with the casing top at -0.7 to -0.86 m (stick-up). No shift is applied. Checks (not used
to tune anything): the gamma step where the hole leaves steel casing falls within ~1 m of the PDF casing shoe in
5 of 7 wells, and a gamma-vs-label shift scan puts the best match within +-0.5 m in 4 of 6 wells (MW-3-C: -2 m;
MW-1-C: no gamma signal). Cuttings contacts are themselves only good to ~0.5-1 m.

Open hole only: gamma read through steel casing is damped and resistivity / density / sonic need an open wall,
so the model uses samples >= 0.5 m below the steel-casing shoe printed in the PDF.

Honest test: leave-one-WELL-out. Features are log curves only (no depth, no well id, no fluid logs).
Baseline: one gamma cutoff learned on the training wells.

    python -m modules.water.foxcreek            # build table, run tests, write results + record book entry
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

from engine.config import PROJECT_ROOT

GSC = PROJECT_ROOT / "data/real/water-gsc-of9168/Appendix B"
LAS_DIR = GSC / "LAS files"
HPFM_DIR = GSC / "Heat Pulse Flow Meter"
STRUCT_XLSX = GSC / "True dip-Dip Direction_Fox Creek.xlsx"
HERE = Path(__file__).resolve().parent
LITH_CSV = HERE / "foxcreek_lithology.csv"
RESULTS = HERE / "results_foxcreek.json"
PROJECT = "Fox Creek wells (rock type)"

WELLS = ["MW-1-C", "MW-3-B", "MW-3-C", "MW-3-D", "MW-6-D", "MW-8-C", "MW-9-A", "MW-10-A"]
# steel surface casing length (m below ground) as printed in the stratigraphic-log PDF; MW-10-A not in the PDF
CASING_SHOE = {"MW-1-C": 14.5, "MW-3-B": 18.2, "MW-3-C": 12.2, "MW-3-D": 33.5, "MW-6-D": 20.5,
               "MW-8-C": 20.8, "MW-9-A": 14.5}
SHOE_BUFFER = 0.5

# LAS mnemonic -> canonical name. Where a fluid log was run twice the later (more settled) run is kept.
CURVE_MAP = {"GAMMA": "GAMMA", "GUARD_RES_": "RES_GUARD", 'RES__N8"': "RES_N8", 'RES__N32"': "RES_N32",
             "DENSITY_(SHORT)": "DEN_SHORT", "DENSITY_(LONG)": "DEN_LONG", "VP": "VP", "VS": "VS",
             "CALIPER_-_AVE": "CALIPER",
             "FLUID_CONDUCTIVITY": "FLUID_COND", "FLUID_COND_RUN_2": "FLUID_COND",
             "FLUID_TEMP": "FLUID_TEMP", "FLUID_TEMP_RUN2": "FLUID_TEMP", "FLUID_TEMP_RUN_2": "FLUID_TEMP"}
CURVES = ["GAMMA", "RES_GUARD", "RES_N8", "RES_N32", "DEN_SHORT", "DEN_LONG", "VP", "VS", "CALIPER",
          "FLUID_COND", "FLUID_TEMP"]
# physically possible ranges; anything outside (incl. -99999 / -999.25 sentinels, zero or negative resistivity
# read at the very bottom of some holes, negative conductivity) becomes missing
VALID = {"GAMMA": (0, 1000), "RES_GUARD": (0.5, 1e5), "RES_N8": (0.5, 1e5), "RES_N32": (0.5, 1e5),
         "DEN_SHORT": (1.0, 3.3), "DEN_LONG": (1.0, 3.3), "VP": (300, 8000), "VS": (100, 5000),
         "CALIPER": (50, 500), "FLUID_COND": (0, 1e5), "FLUID_TEMP": (-5, 60)}
LOG_CURVES = {"RES_GUARD", "RES_N8", "RES_N32"}
FEATURES = ["GAMMA", "GAMMA_1M", "RES_GUARD", "RES_N8", "RES_N32", "DEN_SHORT", "DEN_LONG", "VP", "VS", "CALIPER"]
CLASSES = ["unconsolidated", "sandstone", "siltstone", "shale_mudstone", "coal"]
NOFLOW_LPM = 0.03     # HPFM resolution; the GSC report calls < 0.03 L/min "no flow"
HPFM_LIMIT = 3.785    # tool upper limit (1 US gal/min); ">" readings are stored as this with exceeds=True


# ----------------------------------------------------------------------------------------------- loaders
def coarse_class(description: str) -> str:
    """Principal rock = first rock noun in the cuttings description (e.g. 'shale with some sandstone' -> shale)."""
    d = description.lower()
    keys = [("coal", "coal"), ("sandstone", "sandstone"), ("siltstone", "siltstone"), ("shale", "shale_mudstone"),
            ("mudstone", "shale_mudstone"), ("till", "unconsolidated"), ("sand", "unconsolidated")]
    hits = [(m.start(), cls) for k, cls in keys for m in [re.search(rf"\b{k}\b", d)] if m]
    return min(hits)[1] if hits else "unknown"


def load_lithology(path: Path = LITH_CSV) -> pd.DataFrame:
    lith = pd.read_csv(path)
    bad = lith[[coarse_class(s) != c for s, c in zip(lith.description, lith.coarse_class)]]
    assert bad.empty, f"coarse_class disagrees with the description rule:\n{bad}"
    for w, g in lith.groupby("well"):
        assert np.allclose(g.top_m.values[1:], g.base_m.values[:-1]), f"gap/overlap in {w}"
    return lith


def load_las(well: str) -> pd.DataFrame:
    import lasio
    las = lasio.read(str(LAS_DIR / f"{well}_GSC.las"), null_policy="common")
    raw = las.df()
    out = pd.DataFrame(index=pd.Index(np.round(raw.index.to_numpy(float), 3), name="depth"))
    for col in raw.columns:
        name = CURVE_MAP.get(col.strip())
        if name is None:
            continue
        v = raw[col].to_numpy(float)
        lo, hi = VALID[name]
        v = np.where((v > lo) & (v < hi) & (v > -999), v, np.nan)
        out[name] = v                       # later runs overwrite earlier ones (RUN2 after RUN1 in the files)
    for c in CURVES:
        if c not in out:
            out[c] = np.nan
    out = out[CURVES]
    out["GAMMA_1M"] = out["GAMMA"].rolling(21, center=True, min_periods=5).mean()
    return out.reset_index()


def load_hpfm(well: str) -> pd.DataFrame:
    """One row per stationary HPFM test: depth, averaged flow L/min (negative = down), exceeds-limit, comment."""
    f = HPFM_DIR / f"{well}_HPFM_ambient.xlsx"
    if not f.exists():
        return pd.DataFrame(columns=["well", "depth", "flow_lpm", "exceeds_limit", "flowing", "unclear", "comment"])
    x = pd.read_excel(f, header=None).iloc[2:]
    rows = []
    for _, r in x.iterrows():
        if pd.isna(r[0]) or pd.isna(r[5]):
            continue                         # blank separator or a repeat pulse (average is on the first row)
        s = str(r[5]).strip()
        exceeds = s.startswith(">")
        flow = -HPFM_LIMIT if exceeds else float(s)   # every ">" station in these files is down-flow
        comment = "" if pd.isna(r[6]) else str(r[6])
        rows.append(dict(well=well, depth=float(r[0]), flow_lpm=flow, exceeds_limit=exceeds, comment=comment))
    st = pd.DataFrame(rows).sort_values("depth").reset_index(drop=True)
    st["flowing"] = st.exceeds_limit | (st.flow_lpm.abs() >= NOFLOW_LPM)
    st["unclear"] = st.comment.str.contains("unclear|interpretive|electrical|possibl|poor", case=False)
    return st


def load_structures() -> pd.DataFrame:
    x = pd.read_excel(STRUCT_XLSX, header=None).iloc[2:, :7]
    x.columns = ["well", "depth", "az_mn", "az_tn", "dip", "aperture", "ftype"]
    x = x[x.well.notna() & x.depth.notna()].copy()
    x["depth"] = x.depth.astype(float)
    x["ftype"] = x.ftype.astype(str).str.strip()
    x = x[x.ftype.isin(["BC", "BO", "BF", "JC", "JO", "JF"])]
    return x.reset_index(drop=True)


def _label(depth: np.ndarray, g: pd.DataFrame):
    desc = np.full(len(depth), None, dtype=object)
    cls = np.full(len(depth), None, dtype=object)
    dist = np.full(len(depth), np.nan)
    contacts = np.unique(np.r_[g.top_m.values, g.base_m.values])
    contacts = contacts[(contacts > 0) & (contacts < g.base_m.max())]     # internal contacts only
    for _, r in g.iterrows():
        m = (depth >= r.top_m) & (depth < r.base_m)
        desc[m], cls[m] = r.description, r.coarse_class
    if len(contacts):
        dist = np.abs(depth[:, None] - contacts[None, :]).min(1)
    return desc, cls, dist


def build_table() -> pd.DataFrame:
    """Per-depth table for all 8 LAS wells: logs, lithology label, open-hole flag, nearest HPFM station."""
    lith = load_lithology()
    struct = load_structures()
    parts = []
    for w in WELLS:
        t = load_las(w)
        t.insert(0, "well", w)
        d = t.depth.to_numpy()
        g = lith[lith.well == w]
        if g.empty:
            t["lithology"], t["lith_class"], t["dist_to_contact"] = None, None, np.nan
        else:
            t["lithology"], t["lith_class"], t["dist_to_contact"] = _label(d, g)
            t.loc[d >= g.base_m.max(), ["lithology", "lith_class"]] = None
        shoe = CASING_SHOE.get(w)
        t["open_hole"] = (d >= shoe + SHOE_BUFFER) if shoe is not None else False
        st = load_hpfm(w)
        t["hpfm_depth"], t["hpfm_flow_lpm"] = np.nan, np.nan
        t["hpfm_exceeds_limit"], t["hpfm_flowing"], t["hpfm_unclear"] = None, None, None
        if len(st):
            j = np.abs(d[:, None] - st.depth.values[None, :]).argmin(1)
            near = np.abs(d - st.depth.values[j]) <= 0.025 + 1e-9      # the one 0.05-m sample at the station
            for col, src in (("hpfm_depth", "depth"), ("hpfm_flow_lpm", "flow_lpm"),
                             ("hpfm_exceeds_limit", "exceeds_limit"), ("hpfm_flowing", "flowing"),
                             ("hpfm_unclear", "unclear")):
                t.loc[near, col] = st[src].values[j[near]]
        fs = struct[struct.well == w]
        for code in ("BO", "BF", "JO", "JF"):          # ATV picks: each assigned to its nearest 0.05-m sample
            z = fs.depth.values[fs.ftype.values == code]
            cnt = np.zeros(len(d), int)
            if len(z):
                k = np.abs(d[:, None] - z[None, :]).argmin(0)
                np.add.at(cnt, k[np.abs(d[k] - z) <= 0.05], 1)
            t[f"n_{code}"] = cnt
        parts.append(t)
    return pd.concat(parts, ignore_index=True)


# ------------------------------------------------------------------------------------------- the test
def _features(df: pd.DataFrame, well_norm: bool) -> np.ndarray:
    X = df[FEATURES].to_numpy(float).copy()
    for i, c in enumerate(FEATURES):
        if c in LOG_CURVES:
            X[:, i] = np.log10(X[:, i])
    if well_norm:   # robust z within each well, from that well's own open-hole logs (label-blind)
        wells = df.well.to_numpy()
        for w in np.unique(wells):
            m = wells == w
            med = np.nanmedian(X[m], 0)
            iqr = np.nanpercentile(X[m], 75, 0) - np.nanpercentile(X[m], 25, 0)
            X[m] = (X[m] - med) / np.where(iqr > 0, iqr, 1.0)
    return X


def _recalls(y, p, classes):
    return {c: float(np.mean(p[y == c] == c)) for c in classes if (y == c).any()}


def _bal_acc(y, p, classes):
    r = _recalls(y, p, classes)
    return float(np.mean(list(r.values()))) if len(r) > 1 else None   # undefined with one class present


def _fit_cutoffs(g, y, classes):
    """Gamma cutoffs, low gamma -> first class. 2 classes: one cutoff; 3: two. Chosen for balanced acc on train."""
    qs = np.nanpercentile(g, np.arange(2, 99, 1))
    best = (-1, None)
    if len(classes) == 2:
        for t in qs:
            s = _bal_acc(y, np.where(g > t, classes[1], classes[0]), classes)
            best = max(best, (s, (t,)), key=lambda b: b[0])
    else:
        for i, t1 in enumerate(qs):
            for t2 in qs[i + 1:]:
                p = np.where(g <= t1, classes[0], np.where(g <= t2, classes[1], classes[2]))
                best = max(best, (_bal_acc(y, p, classes), (t1, t2)), key=lambda b: b[0])
    return best[1]


def _apply_cutoffs(g, cuts, classes):
    if len(cuts) == 1:
        return np.where(g > cuts[0], classes[1], classes[0])
    return np.where(g <= cuts[0], classes[0], np.where(g <= cuts[1], classes[1], classes[2]))


def lowo(df: pd.DataFrame, classes, well_norm=False, feats_idx=None, seed=0):
    """Leave-one-well-out. Returns per-well numbers + pooled predictions for HGB and the gamma-cutoff baseline."""
    from sklearn.ensemble import HistGradientBoostingClassifier
    X = _features(df, well_norm)
    if feats_idx is not None:
        X = X[:, feats_idx]
    y = df.lith_class.to_numpy().astype(str)
    gam = _features(df, well_norm)[:, FEATURES.index("GAMMA")]
    wells = df.well.to_numpy()
    per, P, B = {}, np.empty(len(y), dtype=object), np.empty(len(y), dtype=object)
    for w in pd.unique(wells):
        te, tr = wells == w, wells != w
        assert not set(wells[te]) & set(wells[tr])
        clf = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15,
                                             min_samples_leaf=40, class_weight="balanced", random_state=seed)
        clf.fit(X[tr], y[tr])
        P[te] = clf.predict(X[te])
        cuts = _fit_cutoffs(gam[tr], y[tr], classes)
        B[te] = _apply_cutoffs(gam[te], cuts, classes)
        yt = y[te]
        per[w] = dict(n={c: int((yt == c).sum()) for c in classes},
                      model_bal_acc=_bal_acc(yt, P[te], classes), baseline_bal_acc=_bal_acc(yt, B[te], classes),
                      model_recall=_recalls(yt, P[te], classes), baseline_recall=_recalls(yt, B[te], classes),
                      model_acc=float(np.mean(P[te] == yt)), baseline_acc=float(np.mean(B[te] == yt)),
                      gamma_cutoffs=[round(float(c), 2) for c in cuts])
    ok = [v for v in per.values() if v["model_bal_acc"] is not None]
    summary = dict(
        mean_well_bal_acc_model=float(np.mean([v["model_bal_acc"] for v in ok])),
        mean_well_bal_acc_baseline=float(np.mean([v["baseline_bal_acc"] for v in ok])),
        wells_model_beats_baseline=int(sum(v["model_bal_acc"] > v["baseline_bal_acc"] for v in ok)),
        wells_scored=len(ok),
        pooled_bal_acc_model=_bal_acc(y, P, classes), pooled_bal_acc_baseline=_bal_acc(y, B, classes),
        pooled_recall_model=_recalls(y, P, classes), pooled_recall_baseline=_recalls(y, B, classes),
        chance_bal_acc=1.0 / len(classes))
    return dict(per_well=per, summary=summary)


def labelled_set(tab: pd.DataFrame, classes, min_contact_dist=0.0) -> pd.DataFrame:
    m = tab.open_hole & tab.lith_class.isin(classes) & tab.GAMMA.notna()
    if min_contact_dist > 0:
        m &= tab.dist_to_contact.fillna(np.inf) >= min_contact_dist
    return tab[m].reset_index(drop=True)


# ------------------------------------------------------------------------------- depth checks (report only)
def depth_checks(tab: pd.DataFrame, lith: pd.DataFrame) -> dict:
    out = {}
    for w, shoe in CASING_SHOE.items():
        t = tab[tab.well == w].set_index("depth")
        g = t.GAMMA.rolling(11, center=True, min_periods=5).median()
        win = g.loc[shoe - 3: shoe + 3]
        step = (win.shift(-10) - win.shift(10)).dropna()
        sc = {}
        lw = lith[lith.well == w]
        d, v = t.index.to_numpy(), t.GAMMA.to_numpy()
        for s in np.arange(-3, 3.01, 0.25):
            lab = np.full(len(d), np.nan)
            for _, r in lw.iterrows():
                lab[(d + s >= r.top_m) & (d + s < r.base_m)] = {"sandstone": 0, "shale_mudstone": 1}.get(
                    r.coarse_class, np.nan)
            ok = ~np.isnan(lab) & ~np.isnan(v) & (d >= shoe + SHOE_BUFFER)
            if ok.sum() > 20 and lab[ok].std() > 0:
                sc[round(float(s), 2)] = float(np.corrcoef(lab[ok], v[ok])[0, 1])
        best = max(sc, key=sc.get) if sc else None
        out[w] = dict(pdf_casing_shoe_m=shoe, steepest_gamma_rise_m=round(float(step.idxmax()), 2),
                      corr_shale_vs_gamma_at_0=round(sc.get(0.0, np.nan), 3),
                      best_shift_m=best, corr_at_best=round(sc[best], 3) if best is not None else None)
    return out


# ------------------------------------------------------------------------------- flow vs rock (descriptive)
def flow_vs_lithology(tab: pd.DataFrame, lith: pd.DataFrame) -> dict:
    stations = pd.concat([load_hpfm(w) for w in WELLS if (HPFM_DIR / f"{w}_HPFM_ambient.xlsx").exists()])
    lab = []
    for _, s in stations.iterrows():
        g = lith[(lith.well == s.well) & (lith.top_m <= s.depth) & (lith.base_m > s.depth)]
        lab.append(g.coarse_class.iloc[0] if len(g) else "no_label")
    stations["lith_class"] = lab
    st_tab = stations.assign(depth=stations.depth.round(2), flow_lpm=stations.flow_lpm.round(3))

    # intervals between consecutive stations: where does the borehole flow change (water leaving/entering)?
    zones = []
    for w, g in stations.groupby("well"):
        g = g.sort_values("depth").reset_index(drop=True)
        lw = lith[lith.well == w]
        for a, b in zip(g.iloc[:-1].itertuples(), g.iloc[1:].itertuples()):
            if a.exceeds_limit and b.exceeds_limit:
                change = None                # both above the tool limit: unknown
            else:
                change = abs(a.flow_lpm) - abs(b.flow_lpm)
            metres = {}
            for _, r in lw.iterrows():
                ov = max(0.0, min(b.depth, r.base_m) - max(a.depth, r.top_m))
                if ov > 0:
                    metres[r.coarse_class] = metres.get(r.coarse_class, 0) + ov
            tot = sum(metres.values()) or np.nan
            ff = tab[(tab.well == w) & (tab.depth >= a.depth) & (tab.depth < b.depth)]
            zones.append(dict(well=w, top=round(a.depth, 2), base=round(b.depth, 2),
                              flow_top=round(a.flow_lpm, 3), flow_base=round(b.flow_lpm, 3),
                              change_lpm=None if change is None else round(change, 3),
                              sandstone_frac=round(metres.get("sandstone", 0) / tot, 2),
                              n_flowing_fractures=int(ff.n_BF.sum() + ff.n_JF.sum()),
                              n_open_fractures=int(ff.n_BO.sum() + ff.n_JO.sum()), unclear=bool(a.unclear or b.unclear)))
    zones = pd.DataFrame(zones)
    known = zones[zones.change_lpm.notna()]
    changing = known[known.change_lpm.abs() >= 0.05]
    steady = known[known.change_lpm.abs() < 0.05]

    def zsum(z):
        L = (z.base - z.top)
        return dict(n=int(len(z)), metres=round(float(L.sum()), 1),
                    sandstone_frac_length_weighted=round(float((z.sandstone_frac * L).sum() / L.sum()), 2) if len(z) else None,
                    flowing_fractures_per_10m=round(float(10 * z.n_flowing_fractures.sum() / L.sum()), 2) if len(z) else None,
                    open_fractures_per_10m=round(float(10 * z.n_open_fractures.sum() / L.sum()), 2) if len(z) else None)

    # fractures by rock type, over the depth range the televiewer covered (ATV caliper present, below casing)
    cov = tab[tab.CALIPER.notna() & tab.open_hole & tab.lith_class.notna()]
    frac = {}
    for c, g in cov.groupby("lith_class"):
        m = len(g) * 0.05
        frac[c] = dict(metres_imaged=round(m, 1),
                       **{f"{k}_per_10m": round(10 * float(g[f"n_{k}"].sum()) / m, 2) for k in ("BO", "BF", "JO", "JF")},
                       n_flowing=int(g.n_BF.sum() + g.n_JF.sum()))
    flowing_st = stations[stations.flowing]
    return dict(
        stations=st_tab[["well", "depth", "flow_lpm", "exceeds_limit", "flowing", "unclear", "lith_class",
                         "comment"]].to_dict("records"),
        station_counts=stations.groupby(["lith_class", "flowing"]).size().rename("n").reset_index().to_dict("records"),
        flowing_station_lith=flowing_st.lith_class.value_counts().to_dict(),
        non_flowing_station_lith=stations[~stations.flowing].lith_class.value_counts().to_dict(),
        zones=zones.to_dict("records"),
        zones_flow_changes=zsum(changing), zones_flow_steady=zsum(steady),
        fractures_by_rock_type=frac)


# ------------------------------------------------------------------------------------------------- run
def _r(x, n=3):
    if isinstance(x, dict):
        return {k: _r(v, n) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_r(v, n) for v in x]
    if isinstance(x, (float, np.floating)):
        return None if np.isnan(x) else round(float(x), n)
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, np.bool_):
        return bool(x)
    return x


def run(log_records=True):
    t0 = time.time()
    lith = load_lithology()
    tab = build_table()
    BIN = ["sandstone", "shale_mudstone"]
    MULTI = ["sandstone", "siltstone", "shale_mudstone"]
    binset = labelled_set(tab, BIN)
    multiset = labelled_set(tab, MULTI)
    lab_open = tab[tab.open_hole & tab.lith_class.notna()]
    lab_all = tab[tab.lith_class.notna()]
    res = dict(
        data=dict(
            wells_with_logs=WELLS, wells_with_labels=sorted(lith.well[lith.well.isin(WELLS)].unique()),
            sample_step_m=0.05,
            labelled_samples_all_depths=lab_all.lith_class.value_counts().to_dict(),
            labelled_samples_open_hole=lab_open.lith_class.value_counts().to_dict(),
            binary_set_per_well={w: g.lith_class.value_counts().to_dict() for w, g in binset.groupby("well")},
            multiclass_set_per_well={w: g.lith_class.value_counts().to_dict() for w, g in multiset.groupby("well")},
            curve_coverage_in_binary_set={c: round(float(binset[c].notna().mean()), 3) for c in FEATURES},
            notes=["0.05-m samples are strongly autocorrelated: ~20 samples per metre, so sample counts overstate "
                   "the independent information; cuttings contacts are good to ~0.5-1 m",
                   "open hole = >= 0.5 m below the steel-casing shoe printed in the stratigraphic PDF",
                   "MW-10-A has logs but no stratigraphic page in the PDF -> unlabelled",
                   "MW-8-C open hole is all sandstone -> balanced accuracy undefined there (only pooled)"]),
        depth_checks=depth_checks(tab, lith),
        medians_by_well_and_class={f"{w} | {c}": g[["GAMMA", "RES_GUARD", "RES_N8", "DEN_LONG", "VP", "CALIPER"]]
                                   .median().to_dict() for (w, c), g in multiset.groupby(["well", "lith_class"])},
    )
    gi = [FEATURES.index("GAMMA"), FEATURES.index("GAMMA_1M")]
    res["binary"] = {
        "hgb_all_curves": lowo(binset, BIN),
        "hgb_gamma_only": lowo(binset, BIN, feats_idx=gi),
        "hgb_all_curves_well_normalised": lowo(binset, BIN, well_norm=True),
        "hgb_all_curves_interior_0.5m": lowo(labelled_set(tab, BIN, 0.5), BIN),
    }
    # Diagnostic only, added AFTER seeing that all-curves HGB lost to gamma alone: which curve group hurts?
    # These were chosen by looking at the held-out wells, so none of them is an honest score.
    res["binary_diagnostic_ablations_not_honest"] = {
        name: lowo(binset, BIN, feats_idx=[FEATURES.index(c) for c in cols])["summary"]
        for name, cols in (("gamma+caliper", ["GAMMA", "GAMMA_1M", "CALIPER"]),
                           ("gamma+density", ["GAMMA", "GAMMA_1M", "DEN_SHORT", "DEN_LONG"]),
                           ("gamma+sonic", ["GAMMA", "GAMMA_1M", "VP", "VS"]),
                           ("gamma+resistivity", ["GAMMA", "GAMMA_1M", "RES_GUARD", "RES_N8", "RES_N32"]),
                           ("all_but_resistivity", ["GAMMA", "GAMMA_1M", "DEN_SHORT", "DEN_LONG", "VP", "VS",
                                                    "CALIPER"]))}
    res["multiclass"] = {"hgb_all_curves": lowo(multiset, MULTI),
                         "hgb_all_curves_well_normalised": lowo(multiset, MULTI, well_norm=True)}
    res["flow_vs_lithology"] = flow_vs_lithology(tab, lith)
    res["minutes"] = (time.time() - t0) / 60
    res = _r(res)
    RESULTS.write_text(json.dumps(res, indent=1))
    print(json.dumps({k: res["binary"][k]["summary"] for k in res["binary"]}, indent=1))
    print(json.dumps({k: res["multiclass"][k]["summary"] for k in res["multiclass"]}, indent=1))
    if log_records:
        _record(res)
    return res


def _record(res):
    from engine.records import record
    d = res["data"]
    data = (f"7 labelled wells (MW-10-A unlabelled), open hole only, 0.05-m samples; binary set "
            f"{sum(sum(v.values()) for v in d['binary_set_per_well'].values())} samples")
    b = res["binary"]
    base = b["hgb_all_curves"]["summary"]
    record(PROJECT, "baseline: gamma cutoff (sandstone vs shale)",
           tried="one gamma threshold chosen on the training wells (max balanced accuracy), leave-one-well-out",
           why="the textbook rule: shale is 'hot' on gamma", data=data,
           hidden_score=base["mean_well_bal_acc_baseline"], hidden_accuracy=base["pooled_bal_acc_baseline"],
           per_class={w: v["baseline_bal_acc"] for w, v in b["hgb_all_curves"]["per_well"].items()},
           outcome="baseline", verified="leave-one-well-out, wells disjoint (asserted)",
           lesson="hidden score = mean per-well balanced accuracy; hidden accuracy column = pooled balanced accuracy",
           minutes=0.0)
    for key, name, tried in (
            ("hgb_all_curves", "v1: HGB, all log curves",
             "HistGradientBoosting (fixed settings, class-balanced) on gamma, 1-m gamma mean, log resistivities, "
             "densities, Vp, Vs, caliper; missing curves left as NaN"),
            ("hgb_gamma_only", "v1b: HGB, gamma only", "same model, gamma + 1-m gamma mean only"),
            ("hgb_all_curves_well_normalised", "v2: HGB, well-normalised curves",
             "v1 with each curve robust-z-scored within its own well (label-blind)")):
        s = b[key]["summary"]
        record(PROJECT, name, tried=tried, why="can logs tell sandstone from shale in a well never trained on?",
               data=data, hidden_score=s["mean_well_bal_acc_model"], hidden_accuracy=s["pooled_bal_acc_model"],
               per_class={w: v["model_bal_acc"] for w, v in b[key]["per_well"].items()},
               outcome=("better" if s["mean_well_bal_acc_model"] > s["mean_well_bal_acc_baseline"] + 0.02 else
                        "worse" if s["mean_well_bal_acc_model"] < s["mean_well_bal_acc_baseline"] - 0.02 else "same"),
               verified="leave-one-well-out, wells disjoint (asserted); no depth / well id features",
               lesson=(f"mean per-well balanced acc {s['mean_well_bal_acc_model']:.2f} vs gamma cutoff "
                       f"{s['mean_well_bal_acc_baseline']:.2f}; beats baseline in {s['wells_model_beats_baseline']}"
                       f"/{s['wells_scored']} wells; pooled {s['pooled_bal_acc_model']:.2f}"), minutes=0.0)
    m = res["multiclass"]["hgb_all_curves"]["summary"]
    record(PROJECT, "v1m: HGB 3-class (sandstone / siltstone / shale)",
           tried="v1 features, 3 classes", why="siltstone is a common third description", data=data,
           hidden_score=m["mean_well_bal_acc_model"], hidden_accuracy=m["pooled_bal_acc_model"],
           per_class=m["pooled_recall_model"],
           outcome="worse" if m["mean_well_bal_acc_model"] < m["mean_well_bal_acc_baseline"] - 0.02 else "same",
           verified="leave-one-well-out, wells disjoint (asserted)",
           lesson=(f"chance 0.33; gamma two-cutoff baseline {m['mean_well_bal_acc_baseline']:.2f} mean per well; "
                   f"recall per class {m['pooled_recall_model']}"), minutes=0.0)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--no-records", action="store_true")
    a = ap.parse_args()
    run(log_records=not a.no_records)


if __name__ == "__main__":
    main()
