"""NLOG (Netherlands) composite-LAS curve names -> standard names used in V1.

Vendor mnemonics in NLOG composites are not standardised (DT / DTC / AC / SON / ACTC ..., ILD / LLD / RD ...).
`ALIASES` lists, per standard curve, the vendor mnemonics in priority order (first = preferred).
When a LAS has several aliases for the same standard curve they are coalesced in that order
(the preferred one wins, gaps are filled from the next).

Units are converted to: GR gAPI, RHOB g/cm3, NPHI v/v (fraction), DTC/DTS us/ft, resistivities ohm.m,
PEF b/e, CALI inch, SP mV.  A curve whose unit says nothing useful is checked by its median value.
The same table is written as CSV in data/real/nlog-nl-wells/nlog_curve_map.csv (tools/dig/nlog_build_table.py).
"""
from __future__ import annotations

import re

import numpy as np

STANDARD = ["GR", "RHOB", "NPHI", "DTC", "DTS", "RDEP", "RMED", "RSHA", "PEF", "CALI", "SP"]

ALIASES: dict[str, list[str]] = {
    "GR": ["GR", "GRC", "GR_EDTC", "ECGR", "HGR", "HSGR", "SGR", "GRTO", "GRD", "GRS", "GR1", "GRN", "IDGR",
           "GRMA", "GRMA_FILT", "GRCFM", "GRAFM", "MWD_GR_BHC", "DGRC", "DGRCC", "ICGRC", "GRAM", "GRCO", "GRR", "GRAPI",
           "GAMMA", "GAM", "GRKT", "CGR", "GR_CH", "GRTO_CH"],
    "RHOB": ["RHOB", "RHOZ", "ZDEN", "ZDNC", "DEN", "DENS", "RHO", "RHOB_FINAL", "BDCX", "BDEL", "RHOM",
             "ROBB", "ROBU", "ROBL", "ROBR", "DENB", "RHOB1", "DEN1", "DENSITY", "DNDN"],
    "NPHI": ["NPHI", "TNPH", "NPHI_LS", "NPOR", "CNC", "CNCF", "CN", "NEU", "PHIN", "NPHS", "NPLS", "NPSS",
             "TNPHI", "BPHI", "SNP", "CNL", "NCNPL", "NEUTRON", "NPHI1", "NPHI_CH", "NEUT"],
    "DTC": ["DTC", "DTCO", "DTCO_FINAL", "DT", "AC", "SON", "DT4P", "DTL", "DTLN", "DTLF", "DT24", "DTCM",
            "ACTC", "ACC", "DTP", "DT1", "DTCL", "SONIC"],
    "DTS": ["DTS", "DTSM", "DTSH", "DTRS", "DT4S", "DTS1", "DTSX", "DTSY", "ACS", "DTSM_FINAL"],
    "RDEP": ["RDEP", "RT", "LLD", "ILD", "RD", "IDID", "RILD", "HDRS", "AT90", "AF90", "AHT90", "RLA5", "ATRT",
             "IDPH", "ILDC", "LLDC", "R39PC", "R42PC", "ARH48PC", "P40H", "P34H", "R39AC", "R42AC", "ARH48AC",
             "A34H", "A40H", "RACLM", "RACHM", "RLLD", "CILD", "RES", "LL7", "LN", "LAT", "RDEEP"],
    "RMED": ["RMED", "ILM", "RM", "LLS", "IDIM", "RILM", "HMRS", "AT60", "AT30", "AHT60", "RLA3", "IMPH", "ILMC",
             "R27PC", "R30PC", "R24PC", "ARH32PC", "P28H", "P22H", "R27AC", "R30AC", "ARH32AC", "A28H", "A22H",
             "RPCLM", "RLLS", "SN", "SNO", "LLG"],
    "RSHA": ["RSHA", "RXO", "RXOZ", "RXO8", "MSFL", "MCFL", "MLL", "SFLU", "SFL", "SFLA", "RS", "AT10", "AT20",
             "AHT10", "AHT20", "RLA1", "R15PC", "R18PC", "R09PC", "ARH16PC", "P16H", "A16H", "RPCHM", "RMSF", "RMLL", "RFOC", "LL8", "MNOR", "MINV"],
    "PEF": ["PEF", "PEFZ", "PE", "PDPE", "PEF8", "PEB", "PEU", "PEL", "PER", "PEFL"],
    "CALI": ["CALI", "CAL", "HCAL", "CALS", "CALA", "CAL1", "C1", "CALX", "CALY", "LCAL", "CLDC", "CAL2", "C2",
             "UCAV", "MCAL"],
    "SP": ["SP", "SPBR", "SSP", "SPC", "SPR"],
}

# vendor mnemonic -> standard (first standard wins if a name were listed twice)
CURVE_MAP: dict[str, str] = {}
for _std, _names in ALIASES.items():
    for _n in _names:
        CURVE_MAP.setdefault(_n, _std)

# plausible range after unit conversion; values outside become NaN (bad readings, nulls such as -9999)
VALID = {"GR": (0, 1500), "RHOB": (1.0, 3.3), "NPHI": (-0.15, 1.0), "DTC": (35, 250), "DTS": (60, 700),
         "RDEP": (0.01, 1e5), "RMED": (0.01, 1e5), "RSHA": (0.01, 1e5), "PEF": (0, 20), "CALI": (2, 40),
         "SP": (-1000, 1000)}

UNIT_NOTES = {
    "NPHI": "PU, %, PERCENT, PERCNT, P.U. -> /100; API/count units rejected; unitless or V/V, M3/M3, DEC, FRAC kept; unitless with median > 1.5 -> /100",
    "DTC": "US/M, USM, US/MTR -> *0.3048; US/F, US/FT, USPF kept; unitless with median > 250 -> *0.3048",
    "DTS": "as DTC; a velocity curve (M/S, or name ending M-S) -> 304800 / V",
    "RHOB": "G/C3, G/CM3, GM/CC kept; KG/M3 or median > 100 -> /1000",
    "CALI": "IN kept; MM -> /25.4; CM -> /2.54; unitless with median > 60 -> /25.4",
    "RDEP": "OHMM/OHM.M/OHMS kept; conductivity units (MMHO, MM/M, MS/M) -> 1000/C",
    "GR": "GAPI / API kept; count-rate units (1/S, HZ, CPS) rejected",
    "PEF": "B/E kept",
    "SP": "MV kept",
}

_SUFFIX = re.compile(r"(:\d+|\[\d+\])$")


def base_name(mnemonic: str) -> str:
    """'DT:1' -> 'DT' (lasio adds :n to duplicate names)."""
    return _SUFFIX.sub("", mnemonic.strip().upper())


_BAD_PARTS = ("FLAG", "QC", "TIME", "TENS", "ERR", "UNC", "STD", "VAR", "RAW", "COND", "FAKE")
# units that show the curve is NOT in a usable form (count rates, API-neutron counts)
BAD_UNITS = {"GR": {"1/S", "HZ", "CPS", "UG", "C/S"},
             "NPHI": {"API", "NAPI", "1/S", "HZ", "CPS", "C/S", "GAPI"}}
COND_UNITS = {"MMHO", "MM/M", "MMHO/M", "MS/M", "MMHOS/M"}   # conductivity -> resistivity = 1000 / C


def standard_name(mnemonic: str) -> str | None:
    """Exact alias match; otherwise the first token of an edited name ('DTC_ed_cal' -> DTC, 'GR_NORM' -> GR)."""
    b = base_name(mnemonic)
    if b in CURVE_MAP:
        return CURVE_MAP[b]
    head = re.split(r"[_\-\s]", b)[0]
    if head != b and head in CURVE_MAP and not any(x in b for x in _BAD_PARTS):
        return CURVE_MAP[head]
    return None


def to_standard_units(std: str, values: np.ndarray, unit: str, mnemonic: str = "") -> np.ndarray:
    """Convert one curve to the standard unit and blank implausible values."""
    v = np.asarray(values, dtype=float).copy()
    u = (unit or "").strip().upper().replace(" ", "")
    if std in ("DTC", "DTS") and (u in ("M/S", "M/SEC") or base_name(mnemonic).endswith(("M-S", "_MS", "_VEL"))):
        with np.errstate(divide="ignore", invalid="ignore"):   # velocity m/s -> slowness us/ft
            v = np.where(v > 0, 304800.0 / v, np.nan)
        u = "US/FT"
    fin = v[np.isfinite(v)]
    med = float(np.median(fin)) if fin.size else np.nan
    if u in BAD_UNITS.get(std, ()):
        return np.full_like(v, np.nan)
    if std in ("RDEP", "RMED", "RSHA") and u in COND_UNITS:
        with np.errstate(divide="ignore", invalid="ignore"):
            v = np.where(v > 0, 1000.0 / v, np.nan)
    if std == "NPHI":
        if u in ("PU", "%", "PERCENT", "P.U.", "PERCNT", "PCT", "PU(LS)", "PU(SS)", "PORU", "LIMESTONEPOROSITY") or (np.isfinite(med) and med > 1.5):
            v = v / 100.0
    elif std in ("DTC", "DTS"):
        if u in ("US/M", "USM", "US/MTR", "USEC/M", "MS/M") or (np.isfinite(med) and med > (250 if std == "DTC" else 700)):
            v = v * 0.3048
    elif std == "RHOB":
        if u in ("KG/M3", "K/M3") or (np.isfinite(med) and med > 100):
            v = v / 1000.0
    elif std == "CALI":
        if u == "MM" or (u in ("", "UNITLESS") and np.isfinite(med) and med > 60):
            v = v / 25.4
        elif u == "CM":
            v = v / 2.54
        elif u == "M":
            v = v / 0.0254
    lo, hi = VALID[std]
    v[(v < lo) | (v > hi)] = np.nan
    return v


def rows_for_csv():
    """(vendor, standard, priority, unit_rule) rows for the CSV version of the table."""
    out = []
    for std, names in ALIASES.items():
        for i, n in enumerate(names, 1):
            out.append((n, std, i, UNIT_NOTES.get(std, UNIT_NOTES.get("RDEP") if std.startswith("R") else "")))
    return out
