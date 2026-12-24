"""Rock type from well logs, scored on CORE-described lithology (not formation-tops proxies).

Data (all public, KGS; downloads in data/real/kgs-core-desc/, gitignored):
  * KGS "Digital Petroleum Atlas" (DPA) measured-core-data pages, one per well, listed in
    https://www.kgs.ku.edu/Magellan/CoreLibrary/core_analysis_wells.xlsx (146 wells). 50 of them carry a text
    LITHO column = core-described lithofacies at each core-plug / whole-core depth (Hugoton project, Dubois et al.),
    plus a core-to-log depth shift "Corr (ft)". 24 wells have text lithofacies; 26 carry only numeric codes with no
    published key (not used: never guess a label).
  * KGS LAS files linked from each well's page (chasm.kgs.ku.edu well_page.DisplayWell). 13 of the 24 text wells
    have usable log LAS (2 more are a re-entry duplicate and a core-only LAS).
  * SEG 2016 ML contest Council Grove core facies (11 wells, already on disk in data/real/kgs-logs-core/seg2016).

Run:
  python3 -I modules/fluid/core_lith.py qc      # label building + data checks (no model scores)
  python3 -I modules/fluid/core_lith.py run     # the pre-registered test -> results_core_lith.json
"""
from __future__ import annotations

import os
import sys

os.environ.setdefault("OMP_NUM_THREADS", "1")   # small data: threads only add overhead here

HERE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT_STR = os.path.dirname(os.path.dirname(HERE_DIR))
if PROJECT_ROOT_STR not in sys.path:
    sys.path.insert(0, PROJECT_ROOT_STR)

import io
import json
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(PROJECT_ROOT_STR)
DATA = PROJECT_ROOT / "data/real/kgs-core-desc"
SEG = PROJECT_ROOT / "data/real/kgs-logs-core/seg2016"
RESULTS = Path(HERE_DIR) / "results_core_lith.json"
STEP_FT = 0.5

# =====================================================================================================
# PROTOCOL (fixed 2026-12-24 before any model was scored on these wells; do not edit after scoring)
# -----------------------------------------------------------------------------------------------------
# Labels (DPA text LITHO -> 3 classes, mapping fixed from the lithofacies names alone):
#   carbonate : any Dunham carbonate or dolomite name (mudstone/mdst, wackestone/wkst, packstone/pkst,
#               grainstone/grnst, bafflestone, dolomite) - e.g. "Silty Wackestone", "Fxln Dolomite"
#   shale     : "Marine Silt Or Sh"                      (= SEG facies 4, marine siltstone & shale)
#   sandstone : "Nm Sand", "Nm Silt", "Nm Shly Silt", "Marine Sandstone"  (= SEG facies 1-3 + marine sand)
#   dropped   : "Evaporite", numeric codes, anything else
#   Log depth = core depth + Corr (ft) (sign checked once against the SEG facies of the 7 shared wells in `qc`,
#   label-vs-label only). A 0.5-ft depth cell with conflicting classes is dropped.
#   AMENDMENT (same day, still before any model score): the `qc` check showed the SEG contest labels sit at the
#   DPA Top/Base depths WITHOUT the Corr shift (agreement 0.93-1.00 per well at offset 0, vs 0.68 with +-Corr).
#   So DPA depths are used as listed (Corr not applied), i.e. the same convention as the published SEG set.
#   Sensitivity arm A_corr (Corr applied) is reported but is not the headline.
# Curves (from KGS LAS, never the CORE-LITH / core-porosity LAS): GR, deep resistivity, NPHI, DPHI (limestone;
#   from RHOB as (2.71-RHOB)/1.71 when DPHI is absent), PE. Derived: PHIND=(NPHI+DPHI)/2, DPHI_DELTA=NPHI-DPHI,
#   GR_WELLNORM (p5-p95 of the well's own GR), log10 resistivity. Context (as kgs.py v3): mean +-2.5 ft and
#   +-5 ft, std +-2.5 ft, gradient, for GR_WELLNORM, NPHI, DPHI, PE, LOGRES. No depth, well id or location.
# Arms:
#   A  "DPA-13": 13 wells with DPA text labels + LAS (7 also in SEG, 6 new). Leave-one-well-out (LOWO) and
#      area hold-out (0.5 deg lat/lon blocks; the 2 Oklahoma wells, no coordinates in the KGS table, form one
#      block). Primary arm.
#   B  "SEG+6": the 11 SEG contest wells (contest curves, SEG labels) + the 6 new DPA wells (curves from LAS turned
#      into the contest variables GR, ILD_log10, PHIND, DeltaPHI, PE). LOWO; also scored on the 6 new wells only.
#   C  arm A with the 263-well Kansas tops-proxy table added to every training fold (proxy rows weigh in total
#      as much as the core rows), point features only (no context on the proxy table).
# Methods: majority; gamma cutoff (2 thresholds fitted on training wells, kgs.py); textbook rule (kgs.py);
#   M1 HGB point curves; M2 HGB point + context (kgs.py HGB settings, class-balanced, never tuned).
# HEADLINE (pre-registered): arm A, LOWO, M2, 3-class, mean per-well balanced accuracy.
# Also reported: pooled balanced accuracy, per-class recall, shale-vs-non-shale. Chance = 0.33 (3-class).
# =====================================================================================================
HEADLINE = ("A", "lowo", "M2", "3class", "mean_well_bal_acc")

# =====================================================================================================
# ROUND 2 (fixed 2026-12-24 AFTER round 1 was scored; written before any round-2 number was computed)
# -----------------------------------------------------------------------------------------------------
# Why: round 1's amendment (DPA depths used without Corr) was wrong. A label-blind check (GR correlation of the
#   SEG contest curves vs the raw KGS LAS of the same wells) shows the SEG curves were moved onto CORE depth:
#   best raw->SEG offset = -Corr in sign for all 6 shared wells with LAS (e.g. Alexander +2.0 vs Corr -1.5..-3,
#   Kimzey -3.0 vs Corr +3). So with raw LAS, label at core depth d belongs to log depth d + Corr (arm A_corr).
#   The round-1 headline (0.50) stays on record as the pre-registered number; it is a depth-misaligned test.
# Round-2 arm B2: the 11 SEG wells (contest curves, contest labels) + the 6 new DPA wells with Corr applied
#   (curves from raw LAS -> contest variables). LOWO, same methods and settings as round 1.
# ROUND-2 HEADLINE: B2, LOWO, M2, 3-class, mean per-well balanced accuracy over the 6 NEW wells (never in any
#   earlier test). Also reported: B2 over all 17 wells, shale vs non-shale.
# A_corr (round-1 sensitivity arm, pre-registered) is reported as such; calling it "the" score would be
#   choosing after seeing.
# =====================================================================================================
HEADLINE2 = ("B2", "lowo", "M2", "3class", "new6", "mean_well_bal_acc")
CARB = re.compile(r"mudstone|mdst|wackestone|wkst|packstone|pkst|grainstone|grnst|bafflestone|dolomite", re.I)
SHALE = {"marine silt or sh"}
SAND = {"nm sand", "nm silt", "nm shly silt", "marine sandstone"}
CLASSES = ["carbonate", "sandstone", "shale"]
SEG_FAC = {1: "sandstone", 2: "sandstone", 3: "sandstone", 4: "shale", 5: "carbonate", 6: "carbonate",
           7: "carbonate", 8: "carbonate", 9: "carbonate"}
# DPA wells that share a hole with an SEG contest well (by KGS name / location)
SEG_TWIN = {"1006053058": "SHRIMPLIN", "1006063885": "ALEXANDER D", "1006079630": "SHANKLE",
            "1006155585": "LUKE G U", "1006156337": "KIMZEY A", "1006159553": "NEWBY", "1006065847": "STUART"}
SKIP_LAS = {"1028647249", "1028647250", "1028647251", "1028647252", "1028647253", "1028647255",  # CORE-LITH
            "1033932559"}                                                                           # core por/perm
ALIAS = {"GR": ["GR", "SGR", "GSGR", "DLGR", "IDGR", "IPGR", "CGR"],
         "RES": ["ILD", "LLD", "IDID", "IPID", "HDRS", "RILD"],
         "RHOB": ["RHOB", "DLDN", "RHOZ"],
         "DPHI": ["DPHI", "DLDP", "DPOR", "DPHZ"],
         "NPHI": ["NPHI", "NCNP", "NPOR", "CNPOR"],
         "PE": ["PE", "PEF", "DLPE", "PE-L", "PEFZ"]}
CTX_CURVES = ["GR_WELLNORM", "NPHI", "DPHI", "PE", "LOGRES"]
POINT = ["GR", "GR_WELLNORM", "LOGRES", "NPHI", "DPHI", "PE", "PHIND", "DPHI_DELTA"]
CTX = [f"{c}_{k}" for c in CTX_CURVES for k in ("m5", "m10", "s5", "grad")]
SEG_POINT = ["GR", "GR_WELLNORM", "LOGRES", "PHIND", "DPHI_DELTA", "PE"]
SEG_CTX = [f"{c}_{k}" for c in ["GR_WELLNORM", "PHIND", "DPHI_DELTA", "PE", "LOGRES"]
           for k in ("m5", "m10", "s5", "grad")]
SEED = 0


def map_litho(s):
    if not isinstance(s, str):
        return None
    t = s.strip().lower()
    if t in SHALE:
        return "shale"
    if t in SAND:
        return "sandstone"
    if CARB.search(t):
        return "carbonate"
    return None


# ------------------------------------------------------------------------------------------- labels
def dpa_table(kid, sign=+1):
    f = DATA / "dpa" / f"{kid}.html"
    df = max(pd.read_html(io.StringIO(f.read_text(errors="replace"))), key=len)
    if "LITHO" not in df:
        return None
    df = df[pd.to_numeric(df.LITHO, errors="coerce").isna() & df.LITHO.notna()].copy()
    df["label"] = df.LITHO.map(map_litho)
    df = df[df.label.notna()]
    if df.empty:
        return None
    mid = (pd.to_numeric(df["Top (ft)"]) + pd.to_numeric(df["Base (ft)"])) / 2
    corr = pd.to_numeric(df["Corr (ft)"], errors="coerce").fillna(0)
    df["depth_ft"] = np.round((mid + sign * corr) / STEP_FT) * STEP_FT
    g = df.groupby("depth_ft").label.agg(lambda s: s.iloc[0] if s.nunique() == 1 else None)
    out = g[g.notna()].rename("label").reset_index()
    out["litho"] = df.groupby("depth_ft").LITHO.first().reindex(out.depth_ft).to_numpy()
    out["stu"] = df.groupby("depth_ft").STU.first().reindex(out.depth_ft).to_numpy()
    out.insert(0, "well", kid)
    return out


def dpa_wells():
    meta = pd.read_excel(DATA / "core_analysis_wells.xlsx")
    meta.columns = [c.strip() for c in meta.columns]
    meta["KID"] = meta.KID.astype(str)
    return meta.set_index("KID")


def seg_table():
    a = pd.read_csv(SEG / "facies_vectors.csv")
    a = a[a["Well Name"] != "Recruit F9"]
    v = pd.read_csv(SEG / "validation_data_nofacies.csv")
    b = pd.read_csv(SEG / "blind_stuart_crawford_core_facies.csv").rename(
        columns={"WellName": "Well Name", "Depth.ft": "Depth", "LithCode": "Facies"})
    v = v.merge(b[["Well Name", "Depth", "Facies"]], on=["Well Name", "Depth"], how="inner")
    d = pd.concat([a, v], ignore_index=True)
    t = pd.DataFrame(dict(well=d["Well Name"].to_numpy(), depth_ft=d.Depth.to_numpy(), GR=d.GR.to_numpy(),
                          LOGRES=d.ILD_log10.to_numpy(), PHIND=d.PHIND.to_numpy() / 100,
                          DPHI_DELTA=d.DeltaPHI.to_numpy() / 100, PE=d.PE.to_numpy(),
                          label=d.Facies.map(SEG_FAC).to_numpy()))
    return t[t.label.notna()].reset_index(drop=True)


# ---------------------------------------------------------------------------------------------- logs
def _porosity(v):
    v = np.asarray(v, float).copy()
    v[v <= -100] = np.nan
    fin = np.abs(v[np.isfinite(v)])
    if fin.size and np.percentile(fin, 90) > 1.5:
        v = v / 100.0
    v[(v < -0.15) | (v > 1.0)] = np.nan
    return v


def load_logs(kid):
    """All usable LAS of one well on a 0.5-ft grid; earlier alias = higher priority; first file fills first."""
    import logging

    import lasio
    logging.getLogger("lasio").setLevel(logging.ERROR)
    best = {}   # key -> (priority, Series)
    for f in sorted((DATA / "las" / kid).glob("*.las")):
        if f.stem in SKIP_LAS:
            continue
        las = lasio.read(str(f), ignore_header_errors=True, null_policy="common")
        depth = np.asarray(las.index, float)
        if (las.curves[0].unit or "").strip().upper() in ("M", "METER", "METERS", "METRES"):
            depth = depth / 0.3048
        grid = np.round(depth / STEP_FT) * STEP_FT
        for c in las.curves[1:]:
            mn = c.mnemonic.split(":")[0].strip().upper()
            for key, names in ALIAS.items():
                if mn in names:
                    v = pd.to_numeric(pd.Series(np.asarray(c.data).ravel()), errors="coerce").to_numpy(float)
                    if key in ("NPHI", "DPHI"):
                        v = _porosity(v)
                    s = pd.Series(v, index=grid).groupby(level=0).mean().dropna()
                    if s.empty:
                        continue
                    pr = names.index(mn)
                    if key not in best or pr < best[key][0]:
                        best[key] = (pr, s if key not in best else s.combine_first(best[key][1]))
                    else:
                        best[key] = (best[key][0], best[key][1].combine_first(s))
    if "GR" not in best:
        return None
    L = pd.concat({k: v for k, (_, v) in best.items()}, axis=1).sort_index()
    for k in ALIAS:
        if k not in L:
            L[k] = np.nan
    # label-blind QC on impossible medians
    for k, (lo, hi) in {"GR": (5, 250), "RHOB": (2.0, 2.95), "PE": (1, 8), "RES": (0.1, 5000)}.items():
        if L[k].notna().any() and not lo <= L[k].median() <= hi:
            L[k] = np.nan
    L.loc[(L.RHOB < 1.5) | (L.RHOB > 3.2), "RHOB"] = np.nan
    L["DPHI"] = L.DPHI.where(L.DPHI.notna(), (2.71 - L.RHOB) / 1.71)
    L["LOGRES"] = np.log10(L.RES.clip(lower=0.01))
    return finish(L)


def finish(L):
    """Derived and context features from a well's own curves (label-blind)."""
    L = L.copy()
    if "PHIND" not in L or L.PHIND.isna().all():
        L["PHIND"] = (L.NPHI + L.DPHI) / 2
        L["DPHI_DELTA"] = L.NPHI - L.DPHI
    gr = L.GR.dropna()
    p5, p95 = np.percentile(gr, 5), np.percentile(gr, 95)
    L["GR_WELLNORM"] = (L.GR - p5) / max(p95 - p5, 1.0)
    idx = L.index
    grid = np.round(np.arange(idx.min(), idx.max() + STEP_FT / 2, STEP_FT) / STEP_FT) * STEP_FT
    G = L.reindex(grid)
    new = {}
    for c in sorted(set(CTX_CURVES + ["PHIND", "DPHI_DELTA"])):
        if c not in G:
            continue
        v = G[c].astype(float)
        new[f"{c}_m5"] = v.rolling(11, center=True, min_periods=6).mean()
        new[f"{c}_m10"] = v.rolling(21, center=True, min_periods=11).mean()
        new[f"{c}_s5"] = v.rolling(11, center=True, min_periods=6).std()
        above = v.rolling(10, min_periods=5).mean()
        below = v[::-1].rolling(10, min_periods=5).mean()[::-1]
        new[f"{c}_grad"] = below - above
    G = pd.concat([G, pd.DataFrame(new, index=G.index)], axis=1)
    return G.loc[idx]


def arm_a_table(sign=+1):
    rows = []
    for kid in sorted(p.name for p in (DATA / "las").iterdir()):
        lab = dpa_table(kid, sign)
        if lab is None:
            continue
        L = load_logs(kid)
        if L is None:
            continue
        L.index.name = "depth_ft"
        t = lab.merge(L.reset_index(), on="depth_ft", how="left")
        t = t[t.GR.notna()]
        if len(t):
            rows.append(t)
    return pd.concat(rows, ignore_index=True)


def arm_b_table(tab_a):  # tab_a decides the DPA depth convention for the 6 new wells
    seg = seg_table()
    parts = []
    for w, g in seg.groupby("well"):
        g = g.set_index("depth_ft").sort_index()
        g = g[~g.index.duplicated()]
        f = finish(g.drop(columns=["well", "label"]))
        f["label"], f["well"] = g.label, w
        parts.append(f.reset_index())
    new = tab_a[~tab_a.well.isin(SEG_TWIN)].copy()
    return pd.concat(parts + [new], ignore_index=True), sorted(new.well.unique())


# ---------------------------------------------------------------------------------------------- QC
def qc():
    """Label/data checks only (no model is scored here)."""
    meta = dpa_wells()
    seg = seg_table()
    out = {}
    for sign in (0, +1, -1):
        agree, n = 0, 0
        for kid, w in SEG_TWIN.items():
            lab = dpa_table(kid, sign)
            s = seg[seg.well == w][["depth_ft", "label"]].rename(columns={"label": "seg"})
            m = lab.merge(s, on="depth_ft")
            agree += (m.label == m.seg).sum()
            n += len(m)
        out[f"sign_{sign:+d}"] = dict(shared_depths=int(n), agreement=round(float(agree / max(n, 1)), 3))
    print("DPA vs SEG label agreement on the 7 shared wells:", out)
    tab = arm_a_table(0)
    print(tab.groupby("well").label.value_counts().unstack().fillna(0).astype(int))
    print("coverage:", {c: round(float(tab[c].notna().mean()), 2) for c in ["GR", "LOGRES", "NPHI", "DPHI", "PE"]})
    print(tab.groupby("label")[["GR", "PE", "NPHI", "DPHI"]].median())
    return out


# ------------------------------------------------------------------------------------------- scoring
def _bal(y, p, classes):
    r = {c: float(np.mean(p[y == c] == c)) for c in classes if (y == c).any()}
    return (float(np.mean(list(r.values()))) if len(r) > 1 else None), r


def score(y, p, wells, classes, subset=None):
    if subset is not None:
        m = np.isin(wells, subset)
        y, p, wells = y[m], p[m], wells[m]
    per = {w: _bal(y[wells == w], p[wells == w], classes)[0] for w in pd.unique(wells)}
    ok = [v for v in per.values() if v is not None]
    pooled, rec = _bal(y, p, classes)
    return dict(mean_well_bal_acc=round(float(np.mean(ok)), 3) if ok else None, wells_scored=len(ok),
                pooled_bal_acc=round(pooled, 3) if pooled is not None else None,
                pooled_recall={k: round(v, 3) for k, v in rec.items()},
                per_well={w: (round(v, 3) if v is not None else None) for w, v in per.items()})


def _fit_cuts(g, y, classes):
    order = sorted(classes, key=lambda c: np.median(g[y == c]))
    qs = np.unique(np.nanpercentile(g, np.arange(2, 99, 2)))
    best = (-1.0, None)
    for i, t1 in enumerate(qs):
        if len(classes) == 2:
            b = _bal(y, np.where(g > t1, order[1], order[0]), classes)[0]
            best = max(best, (b, (t1,)), key=lambda z: z[0])
        else:
            for t2 in qs[i + 1:]:
                p = np.where(g <= t1, order[0], np.where(g <= t2, order[1], order[2]))
                best = max(best, (_bal(y, p, classes)[0], (t1, t2)), key=lambda z: z[0])
    return order, best[1]


def _apply_cuts(g, order, cuts):
    if len(cuts) == 1:
        return np.where(g > cuts[0], order[1], order[0])
    return np.where(g <= cuts[0], order[0], np.where(g <= cuts[1], order[1], order[2]))


def physics_rule(df, gr_cut, setup):
    gr, pe, nd = df.GR.to_numpy(float), df.PE.to_numpy(float), df.DPHI_DELTA.to_numpy(float)
    sand = np.where(np.isfinite(pe), pe < 2.5, np.where(np.isfinite(nd), nd < -0.03, False))
    p = np.where(gr > gr_cut, "shale", np.where(sand, "sandstone", "carbonate"))
    return p if setup == "3class" else np.where(p == "shale", "shale", "non_shale")


def hgb(train, ytr, test, feats, w=None):
    from sklearn.ensemble import HistGradientBoostingClassifier
    Xtr, Xte = train[feats].to_numpy(float), test[feats].to_numpy(float)
    cols = np.isfinite(Xtr).any(axis=0)
    if w is None:
        w = np.ones(len(ytr))
    tot = pd.Series(w).groupby(ytr).sum()
    w = w * (tot.mean() / pd.Series(ytr).map(tot).to_numpy())
    clf = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15,
                                         min_samples_leaf=40, random_state=SEED)
    clf.fit(Xtr[:, cols], ytr, sample_weight=w)
    return clf.predict(Xte[:, cols])


def setup_y(y, setup):
    return y if setup == "3class" else np.where(y == "shale", "shale", "non_shale")


def run_cv(df, groups, setup, point, ctx, proxy=None):
    classes = CLASSES if setup == "3class" else ["non_shale", "shale"]
    y = setup_y(df.label.to_numpy().astype(str), setup)
    wells = df.well.to_numpy()
    preds = {m: np.empty(len(df), dtype=object) for m in ("majority", "gr_cutoff", "physics_rule", "M1", "M2")}
    if proxy is not None:
        preds = {"M1_plus_proxy": np.empty(len(df), dtype=object)}
    for g in pd.unique(groups):
        te = groups == g
        tr = ~te
        assert not set(wells[te]) & set(wells[tr])
        if proxy is not None:
            pt = proxy
            ptr = pd.concat([df[tr], pt], ignore_index=True)
            yptr = np.concatenate([y[tr], setup_y(pt.label.to_numpy().astype(str), setup)])
            w = np.concatenate([np.ones(tr.sum()), np.full(len(pt), tr.sum() / len(pt))])
            preds["M1_plus_proxy"][te] = hgb(ptr, yptr, df[te], point, w)
            continue
        vals, cnt = np.unique(y[tr], return_counts=True)
        preds["majority"][te] = vals[np.argmax(cnt)]
        gtr = df.GR_WELLNORM.to_numpy(float)
        order, cuts = _fit_cuts(df.GR.to_numpy(float)[tr], y[tr], classes)
        preds["gr_cutoff"][te] = _apply_cuts(df.GR.to_numpy(float)[te], order, cuts)
        sh_order, sh_cut = _fit_cuts(df.GR.to_numpy(float)[tr], np.where(y[tr] == "shale", "shale", "x"),
                                     ["x", "shale"])
        preds["physics_rule"][te] = physics_rule(df[te], sh_cut[0], setup)
        preds["M1"][te] = hgb(df[tr], y[tr], df[te], point)
        preds["M2"][te] = hgb(df[tr], y[tr], df[te], point + ctx)
        del gtr
    return {m: p for m, p in preds.items()}, y, wells, classes


def area_groups(df):
    meta = dpa_wells()
    out = []
    for w in df.well:
        lat, lon = meta.loc[w, "LATITUDE"], meta.loc[w, "LONGITUDE"]
        out.append("OK" if not np.isfinite(lat) else f"{int(np.floor(lat / 0.5))}_{int(np.floor(lon / 0.5))}")
    return np.array(out)


def proxy_table():
    t = pd.read_parquet(PROJECT_ROOT / "data/real/kgs-logs-core/kgs_table.parquet")
    p = pd.DataFrame(dict(well="PROXY_" + t.well.astype(str), GR=t.GR, LOGRES=np.log10(t.RDEP.clip(lower=0.01)),
                          NPHI=t.NPHI, DPHI=(2.71 - t.RHOB) / 1.71, PE=t.PE, label=t.label))
    p["PHIND"] = (p.NPHI + p.DPHI) / 2
    p["DPHI_DELTA"] = p.NPHI - p.DPHI
    p["GR_WELLNORM"] = t.GR_WELLNORM if "GR_WELLNORM" in t else np.nan
    return p.reset_index(drop=True)


def run():
    t0 = time.time()
    q = qc()
    sign = 0
    A = arm_a_table(sign)
    B, new6 = arm_b_table(A)
    res = dict(protocol="see PROTOCOL block in core_lith.py (fixed before scoring)", headline=list(HEADLINE),
               label_qc=q, depth_sign=sign,
               data=dict(A=dict(wells=int(A.well.nunique()), samples=int(len(A)),
                                per_class=A.label.value_counts().to_dict(),
                                new_wells=sorted(set(A.well) - set(SEG_TWIN))),
                         B=dict(wells=int(B.well.nunique()), samples=int(len(B)),
                                per_class=B.label.value_counts().to_dict(), new_wells=new6)))
    for setup in ("3class", "shale_vs_non"):
        for split, groups in (("lowo", A.well.to_numpy()), ("area", area_groups(A))):
            preds, y, wells, classes = run_cv(A, groups, setup, POINT, CTX)
            res[f"A/{split}/{setup}"] = {m: score(y, p, wells, classes) for m, p in preds.items()}
            res[f"A/{split}/{setup}"]["_groups"] = int(len(pd.unique(groups)))
        Ac = arm_a_table(+1)
        preds, y, wells, classes = run_cv(Ac, Ac.well.to_numpy(), setup, POINT, CTX)
        res[f"A_corr/lowo/{setup}"] = {m: score(y, p, wells, classes) for m, p in preds.items()}
        preds, y, wells, classes = run_cv(B, B.well.to_numpy(), setup, SEG_POINT, SEG_CTX)
        res[f"B/lowo/{setup}"] = {m: score(y, p, wells, classes) for m, p in preds.items()}
        res[f"B/lowo/{setup}/new6_only"] = {m: score(y, p, wells, classes, new6) for m, p in preds.items()}
        preds, y, wells, classes = run_cv(A, A.well.to_numpy(), setup, POINT, CTX, proxy=proxy_table())
        res[f"C/lowo/{setup}"] = {m: score(y, p, wells, classes) for m, p in preds.items()}
    h = res[f"{HEADLINE[0]}/{HEADLINE[1]}/{HEADLINE[3]}"][HEADLINE[2]][HEADLINE[4]]
    res["headline_value"] = h
    res["minutes"] = round((time.time() - t0) / 60, 1)
    RESULTS.write_text(json.dumps(res, indent=1, default=str))
    for k, v in res.items():
        if "/" in k:
            print(k, {m: (s["mean_well_bal_acc"], s["pooled_bal_acc"]) for m, s in v.items() if isinstance(s, dict)})
    print("HEADLINE", HEADLINE, h)
    return res


def run2():
    """Round 2: B2 = SEG 11 + 6 new DPA wells with Corr applied (see ROUND 2 block)."""
    res = json.loads(RESULTS.read_text())
    Ac = arm_a_table(+1)
    B2, new6 = arm_b_table(Ac)
    r2 = dict(protocol="ROUND 2 block in core_lith.py", headline=list(HEADLINE2),
              data=dict(wells=int(B2.well.nunique()), samples=int(len(B2)),
                        per_class=B2.label.value_counts().to_dict(), new_wells=new6))
    for setup in ("3class", "shale_vs_non"):
        preds, y, wells, classes = run_cv(B2, B2.well.to_numpy(), setup, SEG_POINT, SEG_CTX)
        r2[f"B2/lowo/{setup}"] = {m: score(y, p, wells, classes) for m, p in preds.items()}
        r2[f"B2/lowo/{setup}/new6_only"] = {m: score(y, p, wells, classes, new6) for m, p in preds.items()}
        r2[f"B2/lowo/{setup}/seg11_only"] = {m: score(y, p, wells, classes, sorted(set(wells) - set(new6)))
                                             for m, p in preds.items()}
    r2["headline_value"] = r2["B2/lowo/3class/new6_only"]["M2"]["mean_well_bal_acc"]
    res["round2"] = r2
    RESULTS.write_text(json.dumps(res, indent=1, default=str))
    for k, v in r2.items():
        if "/" in k:
            print(k, {m: (s["mean_well_bal_acc"], s["pooled_bal_acc"]) for m, s in v.items()})
    print("ROUND-2 HEADLINE", HEADLINE2, r2["headline_value"])


if __name__ == "__main__":
    {"qc": qc, "run": run, "run2": run2}[sys.argv[1] if len(sys.argv) > 1 else "qc"]()
