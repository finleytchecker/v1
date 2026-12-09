"""Kansas Geological Survey (KGS) wells: LAS logs + lithology labels -> honest leave-wells-out rock-type test.

Access route (all public, no login; see KGS_NOTES.md):
  * https://www.kgs.ku.edu/PRS/Ora_Archive/  -- bulk "Oracle archive" of the KGS databases, refreshed monthly:
      ks_las_files.zip  index of every LAS file (KID, location, depth range, direct URL)       -> LAS download list
      ks_tops.zip       every formation top in the KGS database (KID, formation, depth, source) -> labels (proxy)
      coreLib.zip       KGS core library holdings (KID, boxes, cored depth range)               -> 'has core' flag
      interpreted_logs.zip  driller lithology logs of WATER wells (WWC5) - no overlap with LAS wells, unused
  * Core descriptions themselves are scanned PDFs on each well page (chasm.kgs.ku.edu ... DisplayWell?f_kid=),
    not machine-readable, so they are not used at scale here.
  * Core-labelled check set: the Hugoton/Panoma Council Grove core facies of Dubois, Bohling & Chakrabarti (2007,
    KGS), as published in the SEG 2016 ML contest (github.com/seg/2016-ml-contest): 9 + 2 blind KGS wells,
    lithofacies described from core every 0.5 ft.

Labels for the big set are a FORMATION-TOPS PROXY: a top whose formation name states one lithology (e.g.
"Heebner Shale Member", "Fort Scott Limestone", "Simpson Sand", "Arbuckle Group" = dolomite) labels a short
window just below the pick. Mixed units (Lansing-Kansas City, Cherokee Group, Chase, Dakota ...) are not used.
The rules (FORMATION RULES below) were fixed before any log was downloaded or any test run.

Honest test: GroupKFold(5) by well (wells never shared between train and test, asserted); features = log
curves only (no depth, well id or location); model settings fixed in advance (copied from the Fox Creek test).

    python3 -I modules/fluid/kgs.py select     # choose wells from the bulk tables (writes manifest.csv)
    python3 -I modules/fluid/kgs.py download   # sequential LAS download, ~1 s apart, resumable
    python3 -I modules/fluid/kgs.py run        # build table, run tests, write results_kgs.json (+ record DB)
"""
from __future__ import annotations

import os
import sys

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "2")

if __name__ == "__main__" and __package__ in (None, ""):
    # run as a script with python -I: put the repo root (not the data folder or cwd) on the path
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import argparse
import json
import re
import subprocess
import time
from pathlib import Path

import numpy as np
import pandas as pd

from engine.config import PROJECT_ROOT

DATA = PROJECT_ROOT / "data/real/kgs-logs-core"
BULK = DATA / "bulk"
LAS_DIR = DATA / "las"
SEG = DATA / "seg2016"
MANIFEST = DATA / "manifest.csv"
TABLE_CACHE = DATA / "kgs_table.parquet"
TABLE_CACHE_CTX = DATA / "kgs_table_ctx.parquet"
HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results_kgs.json"
PROJECT = "KGS Kansas wells (rock type)"
UA = "curl/8.5.0"
STEP_FT = 0.5
CLASSES3 = ["carbonate", "sandstone", "shale"]

# ------------------------------------------------------------------------------------- FORMATION RULES
# Fixed before downloading any LAS. A formation name maps to one lithology only if it names exactly one rock
# word, or is a well-known single-lithology Kansas unit listed in INFORMAL. Window = how far below the top the
# label is trusted: 5 ft for members / beds / informal picks (thin cyclothem limestones and black shales, pay
# sands); for formations / groups 8 ft if carbonate (Kansas "Limestone Formations" are cyclothems with shale
# members inside) and 10 ft if shale or sandstone; 20 ft for the thick Lower Paleozoic / Mississippian
# carbonates. The window always stops at the next pick below.
EXCLUDE = re.compile(r"chert|\bchat\b|conglom|salt|anhydrite|gyp|coal|granite|basement|precambrian|porosity|"
                     r"\bpay\b|zone|\bbase\b|dakota|\band\b|sandy|shaly|cherty|limy|/|\?|\bwash\b|\bbreak\b|"
                     r"\bcap\b|\bmarker\b|\bkick\b|\bstray\b|\bdetrital\b|\bweathered\b")
WORDS = {"shale": re.compile(r"\bshale\b|\bsh\b"),
         "sandstone": re.compile(r"\bsand\b|\bsandstone\b|\bsd\b|\bss\b"),
         "carbonate": re.compile(r"\blime\b|\blimestone\b|\bls\b|\bdolomite\b|\bdolo\b")}
RANK = re.compile(r"\b(member|bed|formation|group|system|subgroup|series|stage)\b")
INFORMAL = {  # name with the rank words removed -> (class, window ft)
    "heebner": ("shale", 5), "stark": ("shale", 5), "hushpuckney": ("shale", 5), "excello": ("shale", 5),
    "muncie creek": ("shale", 5), "chattanooga": ("shale", 15), "maquoketa": ("shale", 15),
    "graneros": ("shale", 15), "kiowa": ("shale", 15), "carlile": ("shale", 15),
    "toronto": ("carbonate", 5), "fort scott": ("carbonate", 5), "ft. scott": ("carbonate", 5),
    "pawnee": ("carbonate", 5), "winfield": ("carbonate", 5), "krider": ("carbonate", 5),
    "towanda": ("carbonate", 5), "fort riley": ("carbonate", 5), "herington": ("carbonate", 5),
    "neva": ("carbonate", 5), "wreford": ("carbonate", 5), "plattsmouth": ("carbonate", 5),
    "arbuckle": ("carbonate", 20), "viola": ("carbonate", 20), "hunton": ("carbonate", 20),
    "mississippian": ("carbonate", 20), "mississippi": ("carbonate", 20), "st. louis": ("carbonate", 20),
    "ste. genevieve": ("carbonate", 20), "spergen": ("carbonate", 20), "warsaw": ("carbonate", 20),
}
BIG_CARB = ("arbuckle", "viola", "hunton", "mississippi", "st. louis", "ste. genevieve", "spergen", "warsaw")


def formation_lithology(name: str):
    """Formation name -> (lithology class, window ft) or None if mixed / unknown / excluded."""
    n = re.sub(r"\s+", " ", str(name).lower()).strip()
    if not n or EXCLUDE.search(n):
        return None
    hits = [c for c, rx in WORDS.items() if rx.search(n)]
    bare = RANK.sub("", n).strip(" -,")
    bare = re.sub(r"\s+", " ", bare)
    if len(hits) > 1:
        return None
    if len(hits) == 1:
        cls = hits[0]
        if cls == "carbonate" and any(k in n for k in BIG_CARB):
            return cls, 20
        if re.search(r"\b(member|bed)\b", n):
            return cls, 5
        if re.search(r"\b(formation|group|system|subgroup)\b", n):
            return cls, 8 if cls == "carbonate" else 10
        return cls, 5
    for key, val in INFORMAL.items():
        if bare == key:
            return val
    return None


# ------------------------------------------------------------------------------------------ bulk tables
def read_las_index() -> pd.DataFrame:
    return pd.read_csv(BULK / "ks_las_files.txt", dtype=str)


def read_core() -> pd.DataFrame:
    # a few rows have an unquoted comma in a free-text field; they are skipped (counted in the notes)
    return pd.read_csv(BULK / "coreLib.txt", dtype=str, on_bad_lines="skip", engine="python")


def read_tops(kids=None) -> pd.DataFrame:
    t = pd.read_csv(BULK / "ks_tops.txt", dtype=str,
                    usecols=["KID", "FORMATION", "TOP", "BASE", "SOURCE", "ELEV_REF"])
    if kids is not None:
        t = t[t.KID.isin(set(kids))]
    t = t.assign(TOP=pd.to_numeric(t.TOP, errors="coerce"), BASE=pd.to_numeric(t.BASE, errors="coerce"))
    return t[t.TOP.notna() & (t.TOP > 0)].reset_index(drop=True)


def label_windows(tops: pd.DataFrame) -> pd.DataFrame:
    """Per well: keep ONE tops source (the one with most mappable picks; ties -> most picks), then turn each
    mappable pick into a depth window [top + 0.5, min(top + W, next pick below, BASE if given)]."""
    lab = tops.FORMATION.map(formation_lithology)
    tops = tops.assign(cls=lab.map(lambda v: v[0] if v else None), win=lab.map(lambda v: v[1] if v else np.nan))
    out = []
    for kid, g in tops.groupby("KID", sort=False):
        score = g.groupby("SOURCE").agg(n_map=("cls", lambda s: s.notna().sum()), n=("cls", "size"))
        src = score.sort_values(["n_map", "n"], ascending=False).index[0]
        g = g[g.SOURCE == src].sort_values("TOP")
        depths = np.unique(g.TOP.to_numpy(float))
        for r in g[g.cls.notna()].itertuples():
            below = depths[depths > r.TOP]
            end = r.TOP + r.win
            if len(below):
                end = min(end, below[0])
            if np.isfinite(r.BASE) and r.BASE > r.TOP:
                end = min(end, r.BASE)
            start = r.TOP + 0.5
            if end - start >= 1.0:
                out.append(dict(kid=kid, source=src, formation=r.FORMATION, cls=r.cls, top=float(r.TOP),
                                start=start, end=float(end)))
    return pd.DataFrame(out)


# ----------------------------------------------------------------------------------------- well choice
def select(n_max=300):
    """Choose wells from the bulk tables only (no logs looked at). Needs >= 2 lithology classes in the label
    windows. Priority: has a sandstone window, then has core in the KGS core library, then number of windows."""
    las = read_las_index()
    core = read_core()
    tops = read_tops(las.KGS_ID.unique())
    win = label_windows(tops)
    per = win.groupby(["kid", "cls"]).size().unstack(fill_value=0)
    for c in CLASSES3:
        if c not in per:
            per[c] = 0
    per["n_classes"] = (per[CLASSES3] > 0).sum(axis=1)
    per["n_windows"] = per[CLASSES3].sum(axis=1)
    per["has_core"] = per.index.isin(set(core.WELL_KID))
    per = per[per.n_classes >= 2]
    per = per.assign(has_sand=per.sandstone > 0).sort_values(["has_sand", "has_core", "n_windows"],
                                                             ascending=False)
    chosen = per.head(n_max).copy()
    files = las[las.KGS_ID.isin(chosen.index)].groupby("KGS_ID").URL.apply(lambda s: " ".join(s.iloc[:3]))
    chosen["urls"] = files.reindex(chosen.index)
    chosen["n_las_files"] = las.groupby("KGS_ID").size().reindex(chosen.index)
    chosen.index.name = "kid"
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    chosen.to_csv(MANIFEST)
    print(f"eligible wells (LAS + >=2 classes): {len(per)}; chosen {len(chosen)}")
    print(chosen[CLASSES3 + ["has_core"]].astype(bool).sum().to_string())
    return chosen


WELL_PAGE = "https://chasm.kgs.ku.edu/ords/qualified.well_page.DisplayWell?f_kid="
BLOB = "https://kgsimages.blob.core.windows.net/web/web_1/"   # where the LAS files live now (Dec 2026)


def _curl(url, out, retries=4, gap_s=1.0):
    p = None
    for k in range(retries):
        p = subprocess.run(["curl", "-sS", "-f", "-L", "-A", UA, "--max-time", "300", "-o", str(out), url],
                           capture_output=True, text=True)
        time.sleep(gap_s)
        if p.returncode == 0:
            return True, ""
        if Path(out).exists():
            Path(out).unlink()
        if "404" in p.stderr:
            break
        time.sleep(5 * (k + 1))
    return False, p.stderr.strip()[:200]


def las_urls(kid: str, index_urls: str, gap_s=1.0) -> list[str]:
    """LAS links from the well's own KGS page (the index URLs under www.kgs.ku.edu/b_1/ now 404 and some lack
    their folder); fall back to the index URLs rewritten to the blob store."""
    page = DATA / "pages" / f"well_{kid}.html"
    page.parent.mkdir(parents=True, exist_ok=True)
    if not page.exists():
        _curl(WELL_PAGE + kid, page, gap_s=gap_s)
    urls = []
    if page.exists():
        urls = sorted(set(re.findall(r'href="(https://[^"]+\.las)"', page.read_text(errors="replace"), re.I)))
    if not urls:
        urls = [u.replace("https://www.kgs.ku.edu/b_1/", BLOB) for u in str(index_urls).split()]
    return urls[:3]


def download(gap_s=1.0, retries=4):
    """Sequential polite download (curl, UA curl/8.5.0, ~1 s apart). Files are data only, never executed."""
    man = pd.read_csv(MANIFEST, dtype={"kid": str})
    total = 0
    for i, r in enumerate(man.itertuples()):
        d = LAS_DIR / r.kid
        d.mkdir(parents=True, exist_ok=True)
        for url in las_urls(r.kid, r.urls, gap_s):
            name = re.sub(r"[^A-Za-z0-9_.-]", "_", url.rsplit("/", 1)[-1])
            f = d / name
            if not (f.exists() and f.stat().st_size > 0):
                ok, err = _curl(url, f, retries, gap_s)
                if not ok:
                    print(f"FAILED {r.kid} {url}: {err}", flush=True)
            if f.exists():
                total += f.stat().st_size
        if i % 20 == 0:
            print(f"{i + 1}/{len(man)} wells, {total / 1e6:.0f} MB", flush=True)
        if total > 2.8e9:
            print("stopping: 2.8 GB budget reached")
            break
    print(f"done, {total / 1e6:.0f} MB")


# ----------------------------------------------------------------------------------------------- LAS
CURVES = ["GR", "RDEP", "RHOB", "NPHI", "PE", "DT"]
LOG_CURVES = {"RDEP"}
# density-porosity aliases (Kansas LAS often carry DPHI on a limestone matrix instead of bulk density)
DPHI_ALIASES = ["DPHI", "DPOR", "DPHZ", "DPHI_LS", "DPL", "DPRL", "DPHS", "DPLS", "DPU", "DPO", "PORD", "DPHIL"]


def _std_curves(las) -> pd.DataFrame:
    from modules.fluid.nlog_curves import base_name, standard_name, to_standard_units
    depth = pd.to_numeric(pd.Series(np.asarray(las.index).ravel()), errors="coerce").to_numpy(float)
    unit = (las.curves[0].unit or "").strip().upper()
    if unit in ("M", "METER", "METERS", "METRES"):
        depth = depth / 0.3048
    out = pd.DataFrame(index=depth)
    have = {}
    for c in las.curves[1:]:
        data = pd.to_numeric(pd.Series(np.asarray(c.data).ravel()), errors="coerce").to_numpy(float)  # '****' -> NaN
        if len(data) != len(depth):
            continue
        b = base_name(c.mnemonic)
        std = standard_name(c.mnemonic)
        key = {"DTC": "DT", "PEF": "PE"}.get(std, std)
        if key in CURVES:
            prio = _priority(std, b)
            if key == "NPHI":   # unit labels are unreliable in Kansas LAS (decimal values tagged PU and v.v.)
                v = _porosity(data, -0.15, 1.0)
            else:
                v = to_standard_units(std, data, c.unit, c.mnemonic)
            if np.isfinite(v).sum() and (key not in have or prio < have[key][0]):
                have[key] = (prio, v)
        elif b in DPHI_ALIASES and "DPHI" not in have:
            have["DPHI"] = (0, _porosity(data, -0.15, 1.0))
    for k in CURVES:
        out[k] = have[k][1] if k in have else np.nan
    out["RHOB_FROM_DPHI"] = False
    if "RHOB" not in have and "DPHI" in have:  # limestone matrix 2.71 g/cc, fresh fluid 1.0 g/cc
        out["RHOB"] = 2.71 - 1.71 * have["DPHI"][1]
        out["RHOB_FROM_DPHI"] = True
        out.loc[(out.RHOB < 1.0) | (out.RHOB > 3.3), "RHOB"] = np.nan
    # label-blind file-level QC: a curve whose median is impossible for sedimentary rock is mislabelled or in
    # unknown units -> dropped for this file
    for k, (lo, hi) in QC_MEDIAN.items():
        v = out[k].to_numpy(float)
        if np.isfinite(v).sum() and not lo <= np.nanmedian(v) <= hi:
            out[k] = np.nan
    return out


QC_MEDIAN = {"GR": (5, 250), "RHOB": (2.0, 2.95), "NPHI": (-0.05, 0.6), "PE": (1.0, 8.0), "DT": (40, 140),
             "RDEP": (0.1, 5000)}


def _porosity(raw, lo, hi):
    """Porosity curve to v/v judged by magnitude, not the unit label: if the 90th percentile of |value| is
    above 1.5 the curve is in percent."""
    v = np.asarray(raw, float).copy()
    v[v <= -100] = np.nan                        # -999.25 style nulls
    fin = np.abs(v[np.isfinite(v)])
    if fin.size and np.percentile(fin, 90) > 1.5:
        v = v / 100.0
    v[(v < lo) | (v > hi)] = np.nan
    return v


def _priority(std, b):
    from modules.fluid.nlog_curves import ALIASES
    names = ALIASES.get(std, [])
    return names.index(b) if b in names else len(names)


def load_well(kid: str):
    """All LAS files of one well, standardised and merged on a 0.5-ft grid (first file wins, gaps filled)."""
    import logging

    import lasio
    logging.getLogger("lasio").setLevel(logging.ERROR)
    parts, notes = [], []
    for f in sorted((LAS_DIR / kid).glob("*.las")):
        try:
            las = lasio.read(str(f), ignore_header_errors=True, null_policy="common")
        except Exception as e:                                          # noqa: BLE001 - bad files are data
            notes.append(f"{f.name}: unreadable ({type(e).__name__})")
            continue
        if len(las.curves) < 2:
            continue
        s = _std_curves(las)
        s = s[np.isfinite(s.index)]
        s.index = np.round(s.index / STEP_FT) * STEP_FT
        s = s.groupby(level=0).mean(numeric_only=True)
        parts.append(s)
    if not parts:
        return None, notes
    m = parts[0]
    for p in parts[1:]:
        m = m.combine_first(p)
    m.index.name = "depth_ft"
    return m.sort_index(), notes


# --------------------------------------------------------------------------------------------- table
def build_table(use_cache=True, ctx=False) -> pd.DataFrame:
    cache = TABLE_CACHE_CTX if ctx else TABLE_CACHE
    if use_cache and cache.exists():
        return pd.read_parquet(cache)
    man = pd.read_csv(MANIFEST, dtype={"kid": str})
    tops = read_tops(man.kid)
    win = label_windows(tops)
    rows = []
    for kid in man.kid:
        logs, _ = load_well(kid)
        if logs is None or logs.GR.notna().sum() < 50:
            continue
        # label-blind per-well GR scaling from the whole logged interval of that well
        gr = logs.GR.dropna()
        p5, p95 = np.percentile(gr, 5), np.percentile(gr, 95)
        logs["GR_WELLNORM"] = (logs.GR - p5) / max(p95 - p5, 1.0)
        if ctx:
            logs = add_context(logs)
        w = win[win.kid == kid]
        d = logs.index.to_numpy()
        cls = np.full(len(d), None, dtype=object)
        form = np.full(len(d), None, dtype=object)
        conflict = np.zeros(len(d), bool)
        for r in w.itertuples():
            m = (d >= r.start) & (d <= r.end)
            conflict |= m & (cls != None) & (cls != r.cls)  # noqa: E711
            cls[m], form[m] = r.cls, r.formation
        cls[conflict] = None
        keep = cls != None  # noqa: E711
        t = logs[keep].reset_index()
        t.insert(0, "well", kid)
        t["label"] = cls[keep]
        t["formation"] = form[keep]
        t["label_source"] = "formation-tops proxy (" + (w.source.iloc[0] if len(w) else "") + ")"
        rows.append(t)
    tab = pd.concat(rows, ignore_index=True)
    tab = tab[tab.GR.notna()].reset_index(drop=True)
    tab.to_parquet(cache)
    return tab


def seg_core_table() -> pd.DataFrame:
    """Dubois et al. (KGS) Council Grove core facies: 9 training + 2 blind wells; pseudo-well 'Recruit F9'
    (made from facies averages, not a real well) is dropped. NPHI / RHOB rebuilt from PHIND and DeltaPHI
    (limestone-scale porosity in %)."""
    a = pd.read_csv(SEG / "facies_vectors.csv")
    a = a[a["Well Name"] != "Recruit F9"]
    v = pd.read_csv(SEG / "validation_data_nofacies.csv")
    b = pd.read_csv(SEG / "blind_stuart_crawford_core_facies.csv").rename(
        columns={"WellName": "Well Name", "Depth.ft": "Depth", "LithCode": "Facies"})
    v = v.merge(b[["Well Name", "Depth", "Facies"]], on=["Well Name", "Depth"], how="inner")
    d = pd.concat([a, v], ignore_index=True)
    nphi = (d.PHIND + d.DeltaPHI / 2) / 100
    dphi = (d.PHIND - d.DeltaPHI / 2) / 100
    fac = {1: "sandstone", 2: "sandstone", 3: "sandstone", 4: "shale", 5: "carbonate", 6: "carbonate",
           7: "carbonate", 8: "carbonate", 9: "carbonate"}
    t = pd.DataFrame(dict(well=d["Well Name"], depth_ft=d.Depth, GR=d.GR, RDEP=10 ** d.ILD_log10,
                          RHOB=2.71 - 1.71 * dphi, NPHI=nphi, PE=d.PE, DT=np.nan, facies=d.Facies,
                          label=d.Facies.map(fac), label_source="core description (Dubois et al. 2007, KGS)"))
    for w, g in t.groupby("well"):
        gr = g.GR.dropna()
        p5, p95 = np.percentile(gr, 5), np.percentile(gr, 95)
        t.loc[g.index, "GR_WELLNORM"] = (g.GR - p5) / max(p95 - p5, 1.0)
    return t[t.label.notna() & t.GR.notna()].reset_index(drop=True)


# ---------------------------------------------------------------------------------------------- test
FEATS = ["GR", "RDEP", "RHOB", "NPHI", "PE", "DT"]
SEED = 0


def _X(df, feats):
    X = df[feats].to_numpy(float).copy()
    for i, c in enumerate(feats):
        if c in LOG_CURVES:
            X[:, i] = np.log10(np.clip(X[:, i], 0.01, None))
    return X


def _recalls(y, p, classes):
    return {c: float(np.mean(p[y == c] == c)) for c in classes if (y == c).any()}


def _bal(y, p, classes):
    r = _recalls(y, p, classes)
    return float(np.mean(list(r.values()))) if len(r) > 1 else None


def _fit_cuts(g, y, classes):
    """1-D cutoff rule on gamma. Class order along gamma = order of the training medians. 2 classes: one
    cutoff, 3: two cutoffs; chosen on the training wells to maximise balanced accuracy."""
    order = sorted(classes, key=lambda c: np.median(g[y == c]))
    qs = np.unique(np.nanpercentile(g, np.arange(2, 99, 2)))
    best = (-1.0, None)
    for i, t1 in enumerate(qs):
        if len(classes) == 2:
            best = max(best, (_bal(y, np.where(g > t1, order[1], order[0]), classes), (t1,)), key=lambda b: b[0])
        else:
            for t2 in qs[i + 1:]:
                p = np.where(g <= t1, order[0], np.where(g <= t2, order[1], order[2]))
                best = max(best, (_bal(y, p, classes), (t1, t2)), key=lambda b: b[0])
    return order, best[1]


def _apply_cuts(g, order, cuts):
    if len(cuts) == 1:
        return np.where(g > cuts[0], order[1], order[0])
    return np.where(g <= cuts[0], order[0], np.where(g <= cuts[1], order[1], order[2]))


def physics_rule(df, gr_cut, setup):
    """Textbook rule, thresholds fixed a priori (not fitted, except the gamma cutoff from the training wells):
    shale if GR > cutoff; otherwise sandstone if PE < 2.5 b/e, or (no PE) if neutron reads > 0.03 below
    limestone-scale density porosity (quartz); otherwise carbonate."""
    gr = df.GR.to_numpy(float)
    pe = df.PE.to_numpy(float)
    dphi = (2.71 - df.RHOB.to_numpy(float)) / 1.71
    nd = df.NPHI.to_numpy(float) - dphi
    sand = np.where(np.isfinite(pe), pe < 2.5, np.where(np.isfinite(nd), nd < -0.03, False))
    p = np.where(gr > gr_cut, "shale", np.where(sand, "sandstone", "carbonate"))
    if setup == "shale_vs_non":
        p = np.where(p == "shale", "shale", "non_shale")
    elif setup == "clastic_vs_carbonate":
        p = np.where(p == "carbonate", "carbonate", "clastic")
    return p


def setup_labels(y, setup):
    if setup == "3class":
        return y
    if setup == "shale_vs_non":
        return np.where(y == "shale", "shale", "non_shale")
    if setup == "clastic_vs_carbonate":
        return np.where(y == "carbonate", "carbonate", "clastic")
    raise ValueError(setup)


SETUP_CLASSES = {"3class": CLASSES3, "shale_vs_non": ["non_shale", "shale"],
                 "clastic_vs_carbonate": ["carbonate", "clastic"]}


def evaluate(df: pd.DataFrame, setup: str, folds="group5"):
    """Grouped CV by well. Returns pooled + mean-per-well balanced accuracy for every method."""
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.model_selection import GroupKFold, LeaveOneGroupOut
    classes = SETUP_CLASSES[setup]
    y = setup_labels(df.label.to_numpy().astype(str), setup)
    wells = df.well.to_numpy()
    splitter = GroupKFold(n_splits=5) if folds == "group5" else LeaveOneGroupOut()
    methods = ["majority", "gr_cutoff", "gr_cutoff_wellnorm", "physics_rule", "hgb_all_curves",
               "hgb_all_curves_wellnorm_gr", "hgb_gr_only"]
    P = {m: np.empty(len(y), dtype=object) for m in methods}
    Xall = _X(df, FEATS)
    Xwn = _X(df, ["GR_WELLNORM"] + FEATS[1:])
    Xgr = _X(df, ["GR"])
    gr, grn = df.GR.to_numpy(float), df.GR_WELLNORM.to_numpy(float)
    fold_info = []
    for k, (tr, te) in enumerate(splitter.split(Xall, y, wells)):
        assert not set(wells[tr]) & set(wells[te])
        vals, cnt = np.unique(y[tr], return_counts=True)
        P["majority"][te] = vals[cnt.argmax()]
        order, cuts = _fit_cuts(gr[tr], y[tr], classes)
        P["gr_cutoff"][te] = _apply_cuts(gr[te], order, cuts)
        o2, c2 = _fit_cuts(grn[tr], y[tr], classes)
        P["gr_cutoff_wellnorm"][te] = _apply_cuts(grn[te], o2, c2)
        # physics rule: shale cutoff = the binary shale-vs-rest gamma cutoff from the training wells
        ytr_sh = np.where(y[tr] == "shale", "shale", "x") if setup != "clastic_vs_carbonate" else \
            np.where(df.label.to_numpy()[tr] == "shale", "shale", "x")
        _, csh = _fit_cuts(gr[tr], ytr_sh, ["x", "shale"])
        P["physics_rule"][te] = physics_rule(df.iloc[te], csh[0], setup)
        for m, X in (("hgb_all_curves", Xall), ("hgb_all_curves_wellnorm_gr", Xwn), ("hgb_gr_only", Xgr)):
            clf = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15,
                                                 min_samples_leaf=40, class_weight="balanced", random_state=SEED)
            cols = np.isfinite(X[tr]).any(axis=0)       # drop curves absent from every training well
            clf.fit(X[tr][:, cols], y[tr])
            P[m][te] = clf.predict(X[te][:, cols])
        fold_info.append(dict(fold=k, n_test_wells=int(len(set(wells[te]))), n_test=int(len(te)),
                              gr_cutoffs=[round(float(c), 1) for c in cuts], gr_order=order))
    out = {}
    for m in methods:
        p = P[m].astype(str)
        per = {w: _bal(y[wells == w], p[wells == w], classes) for w in pd.unique(wells)}
        ok = [v for v in per.values() if v is not None]
        fold_bal = []
        for tr, te in splitter.split(Xall, y, wells):
            fold_bal.append(_bal(y[te], p[te], classes))
        out[m] = dict(pooled_bal_acc=_bal(y, p, classes), pooled_recall=_recalls(y, p, classes),
                      mean_well_bal_acc=float(np.mean(ok)) if ok else None, wells_scored=len(ok),
                      fold_bal_acc=fold_bal, accuracy=float(np.mean(p == y)))
    out["_folds"] = fold_info
    out["_n"] = {c: int((y == c).sum()) for c in classes}
    out["_wells_per_class"] = {c: int(len(set(wells[y == c]))) for c in classes}
    out["_chance"] = 1.0 / len(classes)
    return out


def shortcut_probes(tab):
    """Added AFTER the main results were seen, so NOT an honest score: how much of the 3-class label can be
    guessed without lithology physics? (a) which curves exist at that depth (tool vintage / depth proxy),
    (b) depth alone. If these are high, the tops proxy is partly learnable from context, not rock."""
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.model_selection import GroupKFold
    y = tab.label.to_numpy().astype(str)
    wells = tab.well.to_numpy()
    out = {}
    for name, X in (("curve_presence_only", tab[FEATS].notna().to_numpy(float)),
                    ("depth_only", tab[["depth_ft"]].to_numpy(float))):
        p = np.empty(len(y), dtype=object)
        for tr, te in GroupKFold(n_splits=5).split(X, y, wells):
            clf = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15,
                                                 min_samples_leaf=40, class_weight="balanced", random_state=SEED)
            p[te] = clf.fit(X[tr], y[tr]).predict(X[te])
        out[name] = dict(pooled_bal_acc=_bal(y, p.astype(str), CLASSES3),
                         pooled_recall=_recalls(y, p.astype(str), CLASSES3))
    return out



# ============================================================================================================
# FOLLOW-UP (Dec 9): area hold-out, within-depth-band scores, log-context features, FORCE 2020 pretraining,
# well x class weighting. EVERY setting below was written down before any of it was scored.
# ============================================================================================================
AREA_DEG = 0.5            # wells grouped into 0.5 deg lat x 0.5 deg lon blocks (30 blocks); GroupKFold(5) on blocks
BAND_FT = 500             # within-depth-band score: 500-ft bins; a bin counts if every class has >= BAND_MIN samples
BAND_MIN = 100
CTX_CURVES = ["GR", "GR_WELLNORM", "RDEP", "RHOB", "NPHI", "PE", "DT"]
CTX_FEATS = [f"{c}_{k}" for c in CTX_CURVES for k in ("m5", "m10", "s5", "grad")]
FEATS_V2 = ["GR_WELLNORM"] + FEATS[1:]
FEATS_V3 = FEATS_V2 + CTX_FEATS
FORCE_CSV = PROJECT_ROOT / "data/real/force-2020/competition/train.csv"   # the 98 FORCE training wells
FORCE_CACHE = DATA / "force_ctx.parquet"
FORCE_STEP = 6            # keep every 6th labelled FORCE sample (~3 ft) to keep training size sane
FORCE_MAP = {30000: "sandstone", 65000: "shale", 70000: "carbonate", 70032: "carbonate", 74000: "carbonate"}
# hgb variants: (features, weighting, add FORCE wells to training)
VARIANTS = {"v1_hgb_all": (FEATS, "balanced", False),
            "v2_hgb_wellnorm_gr": (FEATS_V2, "balanced", False),
            "v3_context": (FEATS_V3, "balanced", False),
            "v4_context_force": (FEATS_V3, "force_half", True),
            "v5_context_wellclass": (FEATS_V3, "wellclass", False),
            "v6_full": (FEATS_V3, "wellclass", True),
            "probe_depth_only": (["depth_ft"], "balanced", False)}   # diagnostic, never a candidate
HEADLINE = ("area", "3class", "v6_full", "mean_well_bal_acc")      # pre-registered scorecard number
LOG_CTX = {"RDEP"}


def add_context(logs: pd.DataFrame) -> pd.DataFrame:
    """Rolling context from the well's own logs (no absolute depth): per curve, mean over +-2.5 ft and +-5 ft,
    std over +-2.5 ft, and gradient = mean of the 5 ft below minus mean of the 5 ft above."""
    idx = logs.index
    grid = np.round(np.arange(idx.min(), idx.max() + STEP_FT / 2, STEP_FT) / STEP_FT) * STEP_FT
    L = logs.reindex(grid)
    new = {}
    for c in CTX_CURVES:
        v = L[c].astype(float)
        if c in LOG_CTX:
            v = np.log10(v.clip(lower=0.01))
        new[f"{c}_m5"] = v.rolling(11, center=True, min_periods=6).mean()
        new[f"{c}_m10"] = v.rolling(21, center=True, min_periods=11).mean()
        new[f"{c}_s5"] = v.rolling(11, center=True, min_periods=6).std()
        above = v.rolling(10, min_periods=5).mean()
        below = v[::-1].rolling(10, min_periods=5).mean()[::-1]
        new[f"{c}_grad"] = below - above
    L = pd.concat([L, pd.DataFrame(new, index=L.index)], axis=1)
    return L.loc[idx]


def force_table() -> pd.DataFrame:
    """FORCE 2020 training wells (North Sea) on the same 0.5-ft grid, curves and context features; lithology
    mapped to carbonate (limestone, chalk, dolomite) / shale / sandstone; marl, sandstone-shale and the rest
    dropped."""
    if FORCE_CACHE.exists():
        return pd.read_parquet(FORCE_CACHE)
    d = pd.read_csv(FORCE_CSV, sep=";", usecols=["WELL", "DEPTH_MD", "GR", "RDEP", "RHOB", "NPHI", "PEF", "DTC",
                                                 "FORCE_2020_LITHOFACIES_LITHOLOGY"])
    d = d.rename(columns={"PEF": "PE", "DTC": "DT"})
    d["label"] = d.FORCE_2020_LITHOFACIES_LITHOLOGY.map(FORCE_MAP)
    for k, (lo, hi) in {"GR": (0, 1500), "RDEP": (0.01, 1e5), "RHOB": (1.0, 3.3), "NPHI": (-0.15, 1.0),
                        "PE": (0, 20), "DT": (35, 250)}.items():
        d.loc[(d[k] < lo) | (d[k] > hi), k] = np.nan
    parts = []
    for w, g in d.groupby("WELL"):
        g = g.assign(depth_ft=np.round(g.DEPTH_MD / 0.3048 / STEP_FT) * STEP_FT)
        lab = g.groupby("depth_ft").label.first()
        logs = g.groupby("depth_ft")[FEATS].mean()
        gr = logs.GR.dropna()
        if len(gr) < 50:
            continue
        p5, p95 = np.percentile(gr, [5, 95])
        logs["GR_WELLNORM"] = (logs.GR - p5) / max(p95 - p5, 1.0)
        logs = add_context(logs)
        logs["label"] = lab.reindex(logs.index)
        t = logs[logs.label.notna() & logs.GR.notna()].iloc[::FORCE_STEP].reset_index()
        t.insert(0, "well", "FORCE_" + str(w))
        parts.append(t)
    out = pd.concat(parts, ignore_index=True)
    out.to_parquet(FORCE_CACHE)
    return out


def seg_core_table_ctx() -> pd.DataFrame:
    """Same 11 core wells as seg_core_table, with context features computed on each well's full log (blind
    wells: on all their feature rows, before the core labels are attached)."""
    a = pd.read_csv(SEG / "facies_vectors.csv")
    a = a[a["Well Name"] != "Recruit F9"]
    v = pd.read_csv(SEG / "validation_data_nofacies.csv")
    b = pd.read_csv(SEG / "blind_stuart_crawford_core_facies.csv").rename(
        columns={"WellName": "Well Name", "Depth.ft": "Depth", "LithCode": "Facies"})
    v = v.merge(b[["Well Name", "Depth", "Facies"]], on=["Well Name", "Depth"], how="left")
    d = pd.concat([a, v], ignore_index=True)
    fac = {1: "sandstone", 2: "sandstone", 3: "sandstone", 4: "shale", 5: "carbonate", 6: "carbonate",
           7: "carbonate", 8: "carbonate", 9: "carbonate"}
    parts = []
    for w, g in d.groupby("Well Name"):
        nphi = (g.PHIND + g.DeltaPHI / 2) / 100
        dphi = (g.PHIND - g.DeltaPHI / 2) / 100
        logs = pd.DataFrame(dict(GR=g.GR.values, RDEP=10 ** g.ILD_log10.values, RHOB=(2.71 - 1.71 * dphi).values,
                                 NPHI=nphi.values, PE=g.PE.values, DT=np.nan, facies=g.Facies.values),
                            index=pd.Index(np.round(g.Depth.values / STEP_FT) * STEP_FT, name="depth_ft"))
        logs = logs[~logs.index.duplicated()].sort_index()
        p5, p95 = np.percentile(logs.GR.dropna(), [5, 95])
        logs["GR_WELLNORM"] = (logs.GR - p5) / max(p95 - p5, 1.0)
        logs = add_context(logs)
        logs["label"] = logs.facies.map(fac)
        t = logs[logs.label.notna() & logs.GR.notna()].reset_index()
        t.insert(0, "well", w)
        parts.append(t)
    return pd.concat(parts, ignore_index=True)


def area_groups(wells) -> np.ndarray:
    l = read_las_index().drop_duplicates("KGS_ID").set_index("KGS_ID")
    ll = l.loc[list(wells), ["Latitude", "Longitude"]].astype(float)
    return (np.floor(ll.Latitude / AREA_DEG).astype(int).astype(str) + "_" +
            np.floor(ll.Longitude / AREA_DEG).astype(int).astype(str)).to_numpy()


def _weights(y, wells, mode, is_force):
    w = np.ones(len(y))
    if mode == "force_half" and is_force.any():      # FORCE rows together weigh as much as the Kansas rows
        w[is_force] = (~is_force).sum() / is_force.sum()
    elif mode == "wellclass":                         # every well weighs the same (FORCE wells included)
        ws = pd.Series(wells)
        w = 1.0 / ws.map(ws.value_counts()).to_numpy()
    tot = pd.Series(w).groupby(y).sum()               # then balance the classes on the weighted totals
    return w * (tot.mean() / pd.Series(y).map(tot).to_numpy())


def _hgb_predict(train: pd.DataFrame, ytr, test: pd.DataFrame, feats, mode):
    from sklearn.ensemble import HistGradientBoostingClassifier
    Xtr, Xte = _X(train, feats), _X(test, feats)
    cols = np.isfinite(Xtr).any(axis=0)
    w = _weights(ytr, train.well.to_numpy(), mode, train.well.str.startswith("FORCE_").to_numpy())
    clf = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=40,
                                         random_state=SEED)
    clf.fit(Xtr[:, cols], ytr, sample_weight=w)
    return clf.predict(Xte[:, cols])


def band_score(y, p, depth, classes):
    """Balanced accuracy inside 500-ft depth bins where every class has >= BAND_MIN samples (removes the
    'which depth = which formation' shortcut between bins)."""
    b = np.floor(depth / BAND_FT).astype(int)
    per = {}
    for k in np.unique(b):
        m = b == k
        if all((y[m] == c).sum() >= BAND_MIN for c in classes):
            per[int(k * BAND_FT)] = (_bal(y[m], p[m], classes), int(m.sum()))
    if not per:
        return dict(n_bins=0)
    v = np.array([a for a, _ in per.values()])
    n = np.array([c for _, c in per.values()])
    return dict(n_bins=len(per), mean_bin_bal_acc=float(v.mean()), weighted_bin_bal_acc=float((v * n).sum() / n.sum()),
                samples_in_bins=int(n.sum()), per_bin={k: round(a, 3) for k, (a, _) in per.items()})


def _score(y, p, wells, depth, classes):
    per = {w: _bal(y[wells == w], p[wells == w], classes) for w in pd.unique(wells)}
    ok = [v for v in per.values() if v is not None]
    return dict(pooled_bal_acc=_bal(y, p, classes), pooled_recall=_recalls(y, p, classes),
                mean_well_bal_acc=float(np.mean(ok)) if ok else None, wells_scored=len(ok),
                depth_bands=band_score(y, p, depth, classes))


def evaluate2(df, setup, split="area", force=None, methods=None):
    """split: 'area' (GroupKFold(5) on 0.5-deg blocks), 'well' (GroupKFold(5) on wells), 'lowo' (core set)."""
    from sklearn.model_selection import GroupKFold, LeaveOneGroupOut
    classes = SETUP_CLASSES[setup]
    methods = methods or (["majority", "gr_cutoff", "gr_cutoff_wellnorm", "physics_rule"] + list(VARIANTS))
    y = setup_labels(df.label.to_numpy().astype(str), setup)
    wells = df.well.to_numpy()
    if split == "area":
        g = dict(zip(pd.unique(wells), area_groups(pd.unique(wells))))
        groups = np.array([g[w] for w in wells])
        splits = list(GroupKFold(n_splits=5).split(df, y, groups))
    elif split == "well":
        groups = wells
        splits = list(GroupKFold(n_splits=5).split(df, y, groups))
    else:
        groups = wells
        splits = list(LeaveOneGroupOut().split(df, y, groups))
    yF = setup_labels(force.label.to_numpy().astype(str), setup) if force is not None else None
    P = {m: np.empty(len(y), dtype=object) for m in methods}
    gr, grn = df.GR.to_numpy(float), df.GR_WELLNORM.to_numpy(float)
    lab_raw = df.label.to_numpy().astype(str)
    for tr, te in splits:
        assert not set(groups[tr]) & set(groups[te]) and not set(wells[tr]) & set(wells[te])
        vals, cnt = np.unique(y[tr], return_counts=True)
        for m in methods:
            if m == "majority":
                P[m][te] = vals[cnt.argmax()]
            elif m == "gr_cutoff":
                o, c = _fit_cuts(gr[tr], y[tr], classes)
                P[m][te] = _apply_cuts(gr[te], o, c)
            elif m == "gr_cutoff_wellnorm":
                o, c = _fit_cuts(grn[tr], y[tr], classes)
                P[m][te] = _apply_cuts(grn[te], o, c)
            elif m == "physics_rule":
                _, csh = _fit_cuts(gr[tr], np.where(lab_raw[tr] == "shale", "shale", "x"), ["x", "shale"])
                P[m][te] = physics_rule(df.iloc[te], csh[0], setup)
            else:
                feats, mode, use_force = VARIANTS[m]
                train, ytr = df.iloc[tr], y[tr]
                if use_force and force is not None:
                    train = pd.concat([train, force], ignore_index=True)
                    ytr = np.r_[ytr, yF]
                P[m][te] = _hgb_predict(train, ytr, df.iloc[te], feats, mode)
    depth = df.depth_ft.to_numpy(float)
    out = {m: _score(y, P[m].astype(str), wells, depth, classes) for m in methods}
    out["_n"] = {c: int((y == c).sum()) for c in classes}
    out["_split"] = dict(kind=split, n_groups=int(len(set(groups))), n_folds=len(splits))
    out["_chance"] = 1.0 / len(classes)
    return out


def transfer_to_core(tab, core, force, setup, methods=("gr_cutoff", "physics_rule", "v1_hgb_all", "v3_context",
                                                       "v6_full")):
    """Train on ALL Kansas tops-proxy wells (+ FORCE for v4/v6), test on the 11 core-described wells."""
    classes = SETUP_CLASSES[setup]
    y = setup_labels(tab.label.to_numpy().astype(str), setup)
    yc = setup_labels(core.label.to_numpy().astype(str), setup)
    out = {}
    for m in methods:
        if m == "gr_cutoff":
            o, c = _fit_cuts(tab.GR.to_numpy(float), y, classes)
            p = _apply_cuts(core.GR.to_numpy(float), o, c)
        elif m == "physics_rule":
            _, csh = _fit_cuts(tab.GR.to_numpy(float), np.where(tab.label == "shale", "shale", "x"), ["x", "shale"])
            p = physics_rule(core, csh[0], setup)
        else:
            feats, mode, use_force = VARIANTS[m]
            train, ytr = tab, y
            if use_force:
                train = pd.concat([tab, force], ignore_index=True)
                ytr = np.r_[y, setup_labels(force.label.to_numpy().astype(str), setup)]
            p = _hgb_predict(train, ytr, core, feats, mode)
        out[m] = _score(yc, np.asarray(p).astype(str), core.well.to_numpy(), core.depth_ft.to_numpy(float), classes)
    return out


def run_followup(log_records=True):
    t0 = time.time()
    tab = build_table(ctx=True)
    core = seg_core_table_ctx()
    force = force_table()
    res = json.loads(RESULTS.read_text()) if RESULTS.exists() else {}
    fu = dict(settings=dict(area_deg=AREA_DEG, band_ft=BAND_FT, band_min=BAND_MIN, ctx_feats=CTX_FEATS,
                            force_step=FORCE_STEP, force_map={str(k): v for k, v in FORCE_MAP.items()},
                            variants={k: [v[0] if len(v[0]) < 8 else f"{len(v[0])} features", v[1], v[2]]
                                      for k, v in VARIANTS.items()}, headline=HEADLINE),
              data=dict(kansas_wells=int(tab.well.nunique()), kansas_samples=int(len(tab)),
                        area_blocks=int(len(set(area_groups(tab.well.unique())))),
                        force_wells=int(force.well.nunique()), force_samples=force.label.value_counts().to_dict(),
                        core_samples=core.label.value_counts().to_dict()))
    for split in ("area", "well"):
        fu[split] = {s: evaluate2(tab, s, split, force) for s in ("3class", "shale_vs_non")}
        print(split, {s: {m: (v[m]["mean_well_bal_acc"], v[m]["pooled_bal_acc"],
                              v[m]["depth_bands"].get("mean_bin_bal_acc")) for m in v if not m.startswith("_")}
                      for s, v in fu[split].items()}, flush=True)
    fu["core_lowo"] = {s: evaluate2(core, s, "lowo", force) for s in ("3class", "shale_vs_non")}
    fu["proxy_to_core"] = {s: transfer_to_core(tab, core, force, s) for s in ("3class", "shale_vs_non")}
    for k in ("core_lowo", "proxy_to_core"):
        print(k, {s: {m: (v[m]["mean_well_bal_acc"], v[m]["pooled_bal_acc"]) for m in v if not m.startswith("_")}
                  for s, v in fu[k].items()}, flush=True)
    fu["minutes"] = (time.time() - t0) / 60
    res["followup"] = _r(fu)
    RESULTS.write_text(json.dumps(res, indent=1))
    if log_records:
        _record_followup(res["followup"])
    return res


def _record_followup(fu):
    from engine.records import record
    d = fu["data"]
    for split, lab in (("area", "area hold-out"), ("well", "well hold-out")):
        for s in ("3class", "shale_vs_non"):
            v = fu[split][s]
            base = v["gr_cutoff"]
            for m, r in v.items():
                if m.startswith("_") or m in ("majority",):
                    continue
                if split == "well" and m in ("gr_cutoff_wellnorm", "physics_rule", "v1_hgb_all", "v2_hgb_wellnorm_gr"):
                    continue          # already in the book from the first run
                nm = f"{m} [{s}, {lab}]" + (" (diagnostic)" if m.startswith("probe") else "")
                record(PROJECT, nm, tried=f"{m}; {lab} ({v['_split']['n_groups']} groups, 5 folds); log curves only",
                       why="follow-up: close the depth shortcut, push 3-class honestly",
                       data=f"{d['kansas_wells']} Kansas wells, tops proxy; FORCE {d['force_wells']} wells in v4/v6",
                       hidden_score=r["mean_well_bal_acc"], hidden_accuracy=r["pooled_bal_acc"],
                       per_class=r["pooled_recall"],
                       outcome="baseline" if m.startswith(("gr_", "physics")) else (
                           "better" if r["mean_well_bal_acc"] > base["mean_well_bal_acc"] + 0.02 else
                           "worse" if r["mean_well_bal_acc"] < base["mean_well_bal_acc"] - 0.02 else "same"),
                       verified=f"{lab}, groups disjoint (asserted); settings fixed before scoring",
                       lesson=(f"per-well {r['mean_well_bal_acc']}, pooled {r['pooled_bal_acc']}, within 500-ft depth "
                               f"bands {r['depth_bands'].get('mean_bin_bal_acc')} "
                               f"(gamma cutoff: {base['mean_well_bal_acc']}, {base['pooled_bal_acc']}, "
                               f"{base['depth_bands'].get('mean_bin_bal_acc')})"), minutes=0.0)
    for k, lab in (("core_lowo", "core wells, leave-one-well-out"), ("proxy_to_core", "train on Kansas proxy, test on core wells")):
        v = fu[k]["3class"]
        for m, r in v.items():
            if m.startswith("_") or m == "majority":
                continue
            record(PROJECT, f"{m} [3-class, {lab}]", tried=f"{m}; {lab}",
                   why="follow-up: same question with real core labels", data="11 KGS Council Grove core wells",
                   hidden_score=r["mean_well_bal_acc"], hidden_accuracy=r["pooled_bal_acc"],
                   per_class=r["pooled_recall"],
                   outcome="baseline" if m.startswith(("gr_", "physics")) else (
                       "better" if r["mean_well_bal_acc"] > v["gr_cutoff"]["mean_well_bal_acc"] + 0.02 else
                       "worse" if r["mean_well_bal_acc"] < v["gr_cutoff"]["mean_well_bal_acc"] - 0.02 else "same"),
                   verified=lab, lesson=f"per-well {r['mean_well_bal_acc']}, pooled {r['pooled_bal_acc']}",
                   minutes=0.0)


# ------------------------------------------------------------------------------------------------ run
def _r(x, n=3):
    if isinstance(x, dict):
        return {str(k): _r(v, n) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_r(v, n) for v in x]
    if isinstance(x, (float, np.floating)):
        return None if np.isnan(x) else round(float(x), n)
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, np.bool_):
        return bool(x)
    return x


def describe(tab):
    return dict(
        wells=int(tab.well.nunique()), samples=int(len(tab)),
        samples_per_class=tab.label.value_counts().to_dict(),
        wells_per_class=tab.groupby("label").well.nunique().to_dict(),
        curve_coverage={c: round(float(tab[c].notna().mean()), 3) for c in FEATS},
        rhob_from_dphi_share=round(float(tab.get("RHOB_FROM_DPHI", pd.Series(False)).fillna(False).mean()), 3),
        median_by_class={c: g[FEATS].median().round(3).to_dict() for c, g in tab.groupby("label")},
        label_sanity_report_only=_sanity(tab),
        top_formations_per_class={c: g.formation.value_counts().head(12).to_dict()
                                  for c, g in tab.groupby("label")} if "formation" in tab else None,
    )


def _sanity(tab):
    """Report only (nothing is filtered on it): in how many wells is the median GR of the shale windows above
    that of the carbonate windows? A low share would mean tops and logs are misaligned in depth."""
    d = tab.groupby(["well", "label"]).GR.median().unstack()
    ok = d.dropna(subset=["shale", "carbonate"]) if {"shale", "carbonate"} <= set(d) else d.iloc[:0]
    return dict(wells_with_both=int(len(ok)), share_shale_gr_above_carbonate=float((ok.shale > ok.carbonate).mean())
                if len(ok) else None, median_gap_api=float((ok.shale - ok.carbonate).median()) if len(ok) else None)


def run(log_records=True):
    t0 = time.time()
    tab = build_table()
    core = seg_core_table()
    res = dict(data=dict(tops_proxy=describe(tab), core=describe(core)))
    res["tops_proxy"] = {s: evaluate(tab, s) for s in ("3class", "shale_vs_non", "clastic_vs_carbonate")}
    res["core_check"] = {s: evaluate(core, s, folds="lowo")
                         for s in ("3class", "shale_vs_non", "clastic_vs_carbonate")}
    res["diagnostics_not_honest"] = shortcut_probes(tab)
    res["minutes"] = (time.time() - t0) / 60
    res = _r(res)
    RESULTS.write_text(json.dumps(res, indent=1))
    for part in ("tops_proxy", "core_check"):
        for s, v in res[part].items():
            print(part, s, {m: (v[m]["pooled_bal_acc"], v[m]["mean_well_bal_acc"]) for m in v if not m.startswith("_")})
    print("diagnostics (not honest)", res["diagnostics_not_honest"])
    if log_records:
        _record(res)
    return res


def _record(res):
    from engine.records import record
    d = res["data"]["tops_proxy"]
    data = (f"{d['wells']} KGS wells, {d['samples']} 0.5-ft samples, labels = formation-tops proxy; "
            f"classes {d['samples_per_class']}")
    names = {"majority": "baseline: majority class", "gr_cutoff": "baseline: gamma cutoff",
             "gr_cutoff_wellnorm": "gamma cutoff, per-well normalised GR",
             "physics_rule": "baseline: textbook rule (GR + PE / neutron-density)",
             "hgb_all_curves": "v1: HGB all curves", "hgb_all_curves_wellnorm_gr": "v2: HGB, per-well normalised GR",
             "hgb_gr_only": "v1b: HGB gamma only"}
    for s, label in (("3class", "3-class"), ("shale_vs_non", "shale vs non-shale")):
        v = res["tops_proxy"][s]
        for m, nm in names.items():
            r = v[m]
            record(PROJECT, f"{nm} [{label}]",
                   tried=f"{nm}; GroupKFold(5) by well; features log curves only",
                   why="does rock type from logs carry over to Kansas wells never trained on?", data=data,
                   hidden_score=r["mean_well_bal_acc"], hidden_accuracy=r["pooled_bal_acc"],
                   per_class=r["pooled_recall"],
                   outcome="baseline" if m in ("majority", "gr_cutoff", "physics_rule") else (
                       "better" if r["pooled_bal_acc"] > v["gr_cutoff"]["pooled_bal_acc"] + 0.02 else
                       "worse" if r["pooled_bal_acc"] < v["gr_cutoff"]["pooled_bal_acc"] - 0.02 else "same"),
                   verified="GroupKFold by well, wells disjoint (asserted); labels are a formation-tops proxy",
                   lesson=(f"pooled balanced acc {r['pooled_bal_acc']} (gamma cutoff "
                           f"{v['gr_cutoff']['pooled_bal_acc']}, majority {v['majority']['pooled_bal_acc']}); "
                           f"mean per-well {r['mean_well_bal_acc']}; chance {v['_chance']:.2f}"), minutes=0.0)
    for k, v in res["diagnostics_not_honest"].items():
        record(PROJECT, f"shortcut probe: {k} [3-class] (not honest)",
               tried=f"HGB on {k.replace('_', ' ')} (no log values); GroupKFold(5) by well",
               why="added after the results: can the tops-proxy label be guessed from context rather than rock?",
               data=data, hidden_accuracy=v["pooled_bal_acc"], per_class=v["pooled_recall"], outcome="same",
               verified="diagnostic only, chosen after seeing results",
               lesson=f"pooled balanced acc {v['pooled_bal_acc']} vs HGB all curves "
                      f"{res['tops_proxy']['3class']['hgb_all_curves']['pooled_bal_acc']} (chance 0.33): how much of the "
                      "3-class proxy label is guessable without rock physics", minutes=0.0)
    c = res["core_check"]["3class"]
    for m in ("gr_cutoff", "physics_rule", "hgb_all_curves"):
        record(PROJECT, f"core check: {names[m]} [3-class, 11 core wells]",
               tried=f"{names[m]} on Dubois et al. core facies (Council Grove), leave-one-well-out",
               why="same question with real core labels instead of the tops proxy",
               data="11 KGS Hugoton/Panoma wells, core lithofacies merged to sandstone-siltstone / shale / carbonate",
               hidden_score=c[m]["mean_well_bal_acc"], hidden_accuracy=c[m]["pooled_bal_acc"],
               per_class=c[m]["pooled_recall"], outcome="baseline" if m != "hgb_all_curves" else (
                   "better" if c[m]["pooled_bal_acc"] > c["gr_cutoff"]["pooled_bal_acc"] + 0.02 else "same"
                   if c[m]["pooled_bal_acc"] >= c["gr_cutoff"]["pooled_bal_acc"] - 0.02 else "worse"),
               verified="leave-one-well-out, wells disjoint (asserted)",
               lesson=f"pooled {c[m]['pooled_bal_acc']}, mean per-well {c[m]['mean_well_bal_acc']}", minutes=0.0)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["select", "download", "run", "followup"])
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--no-records", action="store_true")
    ap.add_argument("--rebuild", action="store_true")
    a = ap.parse_args()
    if a.cmd == "select":
        select(a.n)
    elif a.cmd == "download":
        download()
    elif a.cmd == "followup":
        run_followup(log_records=not a.no_records)
    else:
        if a.rebuild and TABLE_CACHE.exists():
            TABLE_CACHE.unlink()
        run(log_records=not a.no_records)


if __name__ == "__main__":
    main()
