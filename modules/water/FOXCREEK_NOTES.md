# Fox Creek wells: can logs tell sandstone from shale in a well they never saw?

Short answer: only gamma carries over between wells. One gamma cutoff (about 86-95 API) gets a mean balanced accuracy of **0.71** across 6 held-out wells. A boosted-tree model given every log curve does worse (**0.62**). Given gamma alone it ties the cutoff (**0.71**). Three classes (sandstone / siltstone / shale) do not work.

Code: `modules/water/foxcreek.py` · labels: `modules/water/foxcreek_lithology.csv` · numbers: `modules/water/results_foxcreek.json`
Run: `python -m modules.water.foxcreek` (about 2 min; `--no-records` skips the record book).

## The data
- **Logs**: GSC Open File 9168 (Crow 2024). There are 8 shallow monitoring wells near Fox Creek, AB, 50-90 m deep, in Paskapoo Fm sandstone, siltstone, shale and mudstone. The LAS files are sampled every 0.05 m. Curves are gamma, guard and 8"/32" normal resistivity, short/long density, Vp, Vs, ATV caliper, and fluid temperature/conductivity. Not every well has every curve: MW-6-D and MW-9-A have no density, and MW-9-A has no sonic. NULL is -99999. Zero or negative resistivity and conductivity readings, mostly at the bottom of holes, are also treated as missing.
- **Rock labels**: the Rivard et al. NRCan stratigraphic logs (PDF) describe drill cuttings. I copied the contacts by hand from `pdftotext -layout` and checked every page against a rendered image. The text order in pdftotext is misleading where beds are thin (for example the MW-8-C coal beds). That gave 83 intervals. MW-10-A has **no page** in this PDF, so it is unlabelled. MW-6-C has a page but was never logged.
- **Coarse class**: the first rock word in the description. For example, "shale with some sandstone" counts as shale. The classes are sandstone, shale_mudstone, siltstone, unconsolidated (till/sand) and coal.
- **Flow**: heat-pulse flow-meter stations for 6 wells (66 stations; negative means down-flow; ">1 gal/min" is stored as 3.785 L/min with a flag) and the GSC televiewer structure picks (bedding/joint × closed/open/flowing).

## Depth alignment
Both sources are in metres below ground. The LAS headers say "Depth Referece: Ground Surface", and the PDF draws ground at 0 with the casing top 0.7-0.86 m above it. **No shift was applied.** I ran two checks only to report them; nothing was tuned on them:
- The gamma step where the tool leaves the steel casing is within about 1 m of the PDF casing shoe in MW-1-C, 3-B, 3-C, 3-D and 9-A. It is about 2 m off in MW-6-D and MW-8-C. In MW-6-D the open-hole logs (resistivity, sonic) start at 16 m, above the 20.5 m shoe in the PDF. The report says that hole was reamed and re-cased, so the casing in the PDF may not be the casing present during logging.
- Sliding the labels up and down against gamma gives a best fit within ±0.5 m in 4 of 6 wells. The exceptions are MW-3-C (-1.75 m) and MW-1-C (no gamma contrast at all).

## Labelled samples (0.05 m each; about 20 per metre, heavily autocorrelated)
| class | all depths | open hole (used) |
|---|---|---|
| sandstone | 3151 | 2691 |
| shale_mudstone | 2273 | 1977 |
| unconsolidated | 2030 | 68 |
| siltstone | 474 | 474 |
| coal | 41 | 5 |

"Open hole" means at least 0.5 m below the steel-casing shoe. Above it, gamma is damped by the steel and the other tools read nothing. The sandstone-vs-shale set has 4,491 samples with gamma, or about 225 m of hole.

## The honest test: leave one well out
Each well is predicted by a model trained on the other six. Features are log curves only, with no depth, well ID or fluid logs. Model settings were fixed in advance and never tuned. The score is balanced accuracy (0.5 = chance).

| held-out well | sand / shale samples | gamma cutoff | HGB all curves | HGB gamma only |
|---|---|---|---|---|
| MW-1-C | 457 / 170 | 0.47 | 0.45 | 0.50 |
| MW-3-B | 357 / 252 | **0.86** | 0.62 | 0.85 |
| MW-3-C | 346 / 314 | 0.73 | **0.76** | 0.69 |
| MW-3-D | 223 / 794 | 0.69 | 0.52 | **0.72** |
| MW-6-D | 336 / 213 | 0.74 | 0.70 | **0.76** |
| MW-9-A | 262 / 182 | **0.79** | 0.67 | 0.74 |
| MW-8-C | 585 / 0 | sand recall 0.42 | 0.15 | 0.34 |
| **mean of 6** | | **0.71** | 0.62 | 0.71 |
| pooled (all 7) | | 0.70 | 0.51 | 0.68 |

Other variants:
- Well-normalised curves: 0.57, worse.
- Dropping samples within 0.5 m of a contact: 0.63 for the model vs 0.74 for the cutoff, so the ranking is unchanged.
- Three classes: HGB 0.46 vs a two-cutoff gamma rule 0.51 (chance 0.33). Siltstone recall is 0.

**Why the extra curves hurt.** Within one well, sandstone reads 1.4-25× more resistive than shale (the median ratio by well). Between wells, the absolute level swings enormously: in MW-9-A sandstone reads about 2,500 ohm-m, while in MW-3-D it reads about 13. Which curves exist also differs by well, so the model learns "which well is this" patterns that do not transfer. Leaving out resistivity helps (0.71), and gamma plus caliper scores 0.76. Those two numbers were found by looking at the held-out wells, so they are **not** honest scores. They only suggest what to try next on new wells.

**Wells where the labels and logs disagree:**
- MW-1-C: "very light grey mudstone" has the same gamma (60 API) and density as its sandstone. Nothing separates them.
- MW-8-C: "greyish-white sandstone with some shale" reads like shale: 92 API and about 10 ohm-m. The GSC report treats parts of the site as shaly or interbedded sandstone.

The cuttings descriptions are the weak link. They come from air-rotary chips, and the GSC says contact depths "are subject to some errors".

## Flow vs rock (descriptive only)
- Flowing stations are not concentrated in sandstone: 22 are in shale, 19 in sandstone and 1 in siltstone. Of the 10 labelled no-flow stations, 8 are in sandstone. Station flow is flow in the borehole column, though, not inflow at that depth.
- I also looked at the 50 station-to-station intervals where the change in flow is known. Intervals where flow changes by at least 0.05 L/min contain slightly more sandstone (39% of length vs 29% in steady intervals). They also have more GSC "flowing" fractures (3.3 vs 0.8 per 10 m). That second figure is partly circular, because the GSC calls a fracture "flowing" when flow changes across it.
- The televiewer shows open and flowing fractures in both main rock types. Shale has more open features (5.9 vs 3.2 per 10 m), and flowing fracture rates are similar (1.8 vs 1.4 per 10 m).
- In MW-3-B and MW-3-C, the down-flow drops out in the basal sandstone (about 42-50 m). This matches the GSC's matrix-flow interpretation.
- Conclusion: there is no obvious "flow = sandstone" pattern, and flow occurs along fractures in shale too. These are too few points for a model.

## Caveats
- There are 7 labelled wells, and only 6 can be scored, because MW-8-C is all sandstone in open hole. A ±0.1 difference between methods is within well-to-well noise.
- The labels are cuttings descriptions, not core. Thin beds (coal, cemented layers) sit below the resolution of both the labels and the logs.
- The PDF transcription is manual. Please spot-check `foxcreek_lithology.csv`, especially the 1 cm MW-9-A coal (47.6-47.61 m, as printed) and the boundary positions in MW-3-D.
