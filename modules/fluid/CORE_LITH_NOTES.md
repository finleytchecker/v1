# Rock type from logs, scored on real CORE descriptions (Kansas + Oklahoma Panhandle wells)

Short answer: **0.80 is not reached for 3 classes.** On 6 wells that were never in any earlier test, the best
pre-registered setup gets a mean per-well balanced accuracy of **0.59** (gamma cutoff 0.48, chance 0.33). Over all
17 core wells it gets **0.65**. Carbonate and sandstone/siltstone are recognised well (recall about 0.88 and 0.70-0.85).
**Marine siltstone/shale is almost never recognised (recall 0.12-0.30)**, and that is what holds the score down.
Splitting only clastic vs carbonate gives **0.82** on the 6 new wells (gamma 0.77). That split was chosen after
seeing the results, so it is **post-hoc, not honest**.

Code: `modules/fluid/core_lith.py` · numbers: `modules/fluid/results_core_lith.json` · data: `data/real/kgs-core-desc/` (gitignored)
```
python3 -I modules/fluid/core_lith.py qc     # labels + data checks, no scores
python3 -I modules/fluid/core_lith.py run    # round 1 (~15 min)
python3 -I modules/fluid/core_lith.py run2   # round 2 (~3 min)
```

## Data found
| source | wells | labels | used |
|---|---|---|---|
| KGS Digital Petroleum Atlas core pages, listed in https://www.kgs.ku.edu/Magellan/CoreLibrary/core_analysis_wells.xlsx (one page per well: `chasm.kgs.ku.edu/ords/gemini.dpa_core_data_pkg.build_core_data_web_page?sKID=<KID>`) | 146 wells have core data; **24 have text core lithofacies** at each plug/whole-core depth (Hugoton project, Dubois et al.; Chase and Council Grove groups) | core-described lithofacies ("Nm Silt", "Packstone", "Marine Silt Or Sh" ...) + a core-to-log shift "Corr (ft)" | **12 wells** that also have log LAS on their KGS well page. 6 are the same holes as SEG contest wells; **6 are new** (Beaty May E, Montgomery, Honour A, Nix in KS; Keenan A, Haar C in the Oklahoma Panhandle) |
| same pages, numeric LITHO codes | 26 wells (mostly Mississippian) | numbers with **no published key** (checked the DPA mnemonics page) | not used: never guess a label |
| SEG 2016 contest (on disk) | 11 | core facies every 0.5 ft | yes (arm B) |
| AGS SPE 006 McMurray/Wabiskaw (2,193 wells, LAS + `INTELLOG.TXT` lithology) | 2,193 | **log-analysis lithology** (VSH from logs), not core | rejected: circular. Downloaded to `data/real/ags-spe006-mcmurray/` |
| KGS "Core Description" PDFs on well pages | ~10 of the 300 proxy wells | handwritten/scanned sheets | pdftotext returns nothing; OCR of handwriting not attempted |
| KGS `CORE-LITH` LAS (Hugoton project) | 7 + a re-entry duplicate | numeric code that does **not** match the SEG facies numbers | not used (no key); excluded from curve loading (label leak) |

The DPA text labels and the SEG labels are the same labels: at the same listed depth they agree **97%** (1,083 shared depths).

## Test protocol (fixed in code before scoring)
- Classes: carbonate (any Dunham name or dolomite) / sandstone (nonmarine sand, silt, shaly silt, marine sandstone = SEG facies 1-3) / shale (marine siltstone or shale = SEG facies 4).
- Curves: GR, deep resistivity, neutron and density porosity (limestone units), PE, plus per-well-normalised GR and context features (rolling mean/std/gradient of the well's own logs). No depth, well id or location.
- Models: HGB with the kgs.py settings (never tuned), vs majority, gamma cutoff (2 thresholds fitted on the training wells), textbook rule.
- Split: leave-one-well-out (and 0.5° area blocks for arm A). Score = mean per-well balanced accuracy.

## Results (3-class, mean per-well balanced accuracy; pooled in brackets)
| arm | majority | gamma cutoff | textbook rule | M1 HGB point curves | M2 HGB + context |
|---|---|---|---|---|---|
| **Round 1 headline:** A, 12 DPA wells, raw LAS, depths as listed, LOWO | 0.33 | 0.48 | 0.43 | 0.43 | **0.50** (0.46) |
| A, area hold-out | 0.33 | 0.48 | 0.44 | 0.44 | 0.48 |
| A_corr (round-1 sensitivity arm: Corr applied) | 0.33 | 0.49 | 0.51 | 0.57 | 0.62 (0.60) |
| A + 263 Kansas tops-proxy wells in training (arm C, M1) | | | | 0.52 | |
| **Round 2 headline:** B2, SEG 11 + 6 new (Corr applied), LOWO, **6 new wells** | 0.33 | 0.48 | 0.50 | 0.54 | **0.59** (0.57) |
| B2, all 17 wells | 0.33 | 0.51 | 0.50 | 0.63 | 0.65 (0.68) |
| B2, the 11 SEG wells | 0.33 | 0.53 | 0.50 | 0.68 | 0.69 (0.71) |

Shale vs non-shale, B2: gamma 0.61 (new 6: 0.61), M2 0.65 (new 6: 0.52). Here the model does not beat gamma on the new wells.

## What went wrong in round 1 (plainly)
Round 1 used the DPA depths without the "Corr" shift. That choice came from a check that compared DPA labels with SEG labels. It was decided before scoring, but the check was the wrong one: both label sets are at **core** depth. After scoring, a label-blind check compared the SEG contest curves with the raw KGS LAS of the same wells. It showed that the contest curves had been moved onto core depth by about −Corr (best GR-match offset: Alexander +2.0 ft vs Corr −1.5..−3; Kimzey −3.0 vs +3; Stuart −1.0). With raw LAS, then, the label belongs at core depth + Corr. Round 1's 0.50 stays on record as the pre-registered number, but it comes from a depth-misaligned test. Round 2 was written down before it was run.

## What limits the score
1. **Marine siltstone/shale is rare and looks like the nonmarine siltstone.** There are 466 shale samples against about 3,000 of each other class. Median GR is 67 for shale vs 66 for "sandstone", which is really siltstone. Recall is 0.12 on the new wells.
2. **Few wells.** 17 in total, and only 6 are new. The per-well range on the new wells is 0.47-0.77.
3. **Depth matching** between plug depths and logs (Corr) is only approximate: the residual shift is 0-6 ft in some wells (Shrimplin, Shankle).
4. **Sparse labels in the new wells** (plug depths, about one per foot), with no curve QC beyond median checks. Two Oklahoma wells have no resistivity.

## Most useful next step
Get core descriptions for **more wells with a marine-shale class**. The 11 DPA wells with text lithofacies but no LAS (for example Flower A, 485 labelled depths) only have raster logs on file. Asking KGS for their digital logs, or for the key to the numeric LITHO codes (26 more wells), would roughly double the set.
