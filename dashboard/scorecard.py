"""One picture with every honest held-out result V1 has, next to the simple guess it has to beat.

Numbers come from the result files / record book (see each row's source). Colour = verdict:
green = proven on unseen data, amber = works but limited, red = not working on new places yet.
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]


def _v7():
    p = ROOT / "benchmarks/force2020/result_v7.json"
    return json.loads(p.read_text())["accuracy"] if p.exists() else 0.806


ROWS = [  # (label, V1 score, simple-guess score, metric, verdict, source)
    ("Rock type, 10 hidden North Sea wells\n(2020 winner 80.5%; re-run with new seeds 81.4%)", _v7(), 0.62, "accuracy", "green", "result_v7.json"),
    ("Fibre: is fluid flowing? unseen stages", 1.00, 0.84, "AUC", "green", "results_hfts2_flow.json (v1 hidden)"),
    ("Fibre: is fluid flowing? other well", 0.97, 0.50, "AUC", "green", "results_hfts2_flow.json (cross-well)"),
    ("Fibre: where is it flowing (±10 ft), 11 hidden stages\n(Dec 9: fixed a 26 ft depth mix-up; guess = evenly spaced picks, no fibre)", 0.98, 0.78, "share of spots found", "green", "results_hfts2_flow_v2.json (hidden recall; precision 0.98)"),
    ("Pipe leak, same city, new recordings", 0.98, 0.50, "AUC", "amber", "results_pipe_acoustic.json (Dongguan CV)"),
    ("Pipe leak, a city it never heard, no setup\n(Dec 25: pretrained sound model, was 0.49; field cities HK 0.70, DG 0.71, lab rigs ~0.5)", 0.61, 0.50, "AUC", "red", "modules/leak/results_embed_xsite.json (PANNs, pre-registered, leave-one-site-out mean)"),
    ("Pipe leak, new city after a 10-minute setup\n(20 labelled clips per class; Dec 25 pretrained model: HK 0.77, DG 0.89, testbed 0.86*, Sheffield 0.91*; *optimistic)", 0.86, 0.50, "AUC", "amber", "modules/leak/results_embed_xsite.json (AST, k=20 shots-only, mean of 4)"),
    ("Fibre event type, unseen days (research-only data)\n(Dec 25 pretrained model, was 0.77; 0.92 after labelling 20 examples per type)", 0.79, 0.19, "accuracy", "amber", "modules/leak/results_embed_xsite.json (BJTU, PANNs, pre-registered)"),
    ("Fibre event type, unseen campus recordings", 0.29, 0.05, "accuracy", "red", "results_das_events.json (campus)"),
    ("Fibre: vehicle passing? a city it never saw, no setup\n(Dec 25: pretrained models no better, best 0.55; sites label 'not a vehicle' differently)", 0.49, 0.50, "AUC", "red", "results_das_xsite_v2.json (pre-registered, leave-one-site-out mean)"),
    ("Fibre: vehicle passing, new city after a short setup\n(20 labelled windows per class; Dec 25 best: Brno 0.89, Tel Aviv 0.73, Granada 0.55)", 0.72, 0.50, "AUC", "amber", "results_das_xsite_v2.json (few-shot k=20 mean)"),
    ("Groundwater: sandstone or shale? a well it never saw\n(Fox Creek AB, 6 wells; simple gamma cutoff = best, ML adds nothing yet)", 0.71, 0.50, "bal. acc", "amber", "modules/water/results_foxcreek.json (leave-one-well-out mean)"),
    ("Kansas wells: carbonate / shale / sandstone? an AREA it never saw\n(263 KGS wells, tops-proxy labels; guess = gamma cutoff; no transfer to core yet)", 0.66, 0.51, "bal. acc", "amber", "modules/fluid/results_kgs.json followup (v6 pre-registered, 0.5-deg area hold-out, mean per-well)"),
    ("Rock type vs REAL core descriptions, 6 new wells\n(Dec 25; 17 core-described wells KS+AB; guess = gamma cutoff 0.48; chance 0.33)", 0.59, 0.48, "bal. acc", "amber", "modules/fluid/results_core_lith.json (pre-registered, unseen wells)"),
]
COL = {"green": "#3ee07f", "amber": "#ffb74d", "red": "#ff6b6b"}


def pic_scorecard(save):
    plt.rcParams.update({"figure.facecolor": "#000", "axes.facecolor": "#0b0b0b", "text.color": "#fff",
                         "axes.labelcolor": "#fff", "xtick.color": "#ddd", "ytick.color": "#ddd", "font.size": 13})
    fig, ax = plt.subplots(figsize=(12, 0.62 * len(ROWS) + 1.2))
    n = len(ROWS)
    for i, (lab, v, g, metric, verdict, _) in enumerate(ROWS):
        y = n - 1 - i
        ax.barh(y + 0.18, v, height=0.34, color=COL[verdict])
        ax.barh(y - 0.18, g, height=0.34, color="#555")
        ax.text(v + 0.01, y + 0.18, f"V1 {v:.1%}" if metric != "AUC" else f"V1 {v:.2f} AUC", va="center", fontsize=11)
        ax.text(g + 0.01, y - 0.18, f"simple guess {g:.1%}" if metric != "AUC" else f"guess {g:.2f}", va="center",
                fontsize=10, color="#bbb")
    ax.set_yticks(range(n)); ax.set_yticklabels([r[0] for r in ROWS][::-1])
    ax.set_xlim(0, 1.25); ax.set_xticks([0, .25, .5, .75, 1])
    ax.set_title("Every honest test, on data V1 never trained on   (green = proven · amber = limited · red = not yet)",
                 fontsize=13)
    return save(fig, "scorecard.png")


if __name__ == "__main__":   # python3 -m dashboard.scorecard -> re-render dashboard/site/img/scorecard.png only
    from dashboard.site_build import save as _save
    print(pic_scorecard(_save))
