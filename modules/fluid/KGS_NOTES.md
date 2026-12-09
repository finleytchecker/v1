# Kansas (KGS) wells: can logs tell carbonate, shale and sandstone apart in wells they never saw?

> **Update (Dec 9 follow-up, see the last section):** when whole **areas** are held out instead of single wells, the plain model drops from 0.66 to **0.62** per well, against 0.51 for the gamma cutoff. Inside 500-ft depth bands it barely beats gamma (0.55 vs 0.53). Adding log-context features lifts it to **0.68** (0.64 inside depth bands). The pre-registered "everything" model (context + FORCE North Sea pretraining + well×class weights) scores **0.66**. FORCE pretraining hurt. No model reached 0.80. Models trained on the Kansas tops proxy **do not transfer to core-described wells**.

Short answer: **partly, and better than in Fox Creek, but the labels are a proxy.** On 263 Kansas wells, a boosted-tree model on the log curves gets a mean per-well balanced accuracy of **0.66** for three classes (carbonate / sandstone / shale; pooled 0.72). A single gamma-ray cutoff (two thresholds) gets **0.51** (pooled 0.57), and chance is 0.33. For shale vs non-shale, the model barely beats a gamma cutoff: **0.79 vs 0.78** per well (pooled 0.81 vs 0.79). On a small set with real **core** labels (11 KGS wells), the ranking holds: 3-class 0.67 vs 0.53 for the gamma cutoff.

The big caveat: **depth alone predicts the proxy label almost as well (0.67 pooled 3-class)**. Kansas formations sit at fairly regular depths, so some of what the model "knows" may be stratigraphic position (through compaction trends in the curves) rather than rock physics. That probe was run after I had seen the results, so it is diagnostic only, not an honest score.

Code: `modules/fluid/kgs.py` · numbers: `modules/fluid/results_kgs.json` · data: `data/real/kgs-logs-core/` (gitignored)
Run (about 5 min, plus about 70 min for the first download):
```
python3 -I modules/fluid/kgs.py select     # choose wells from the bulk tables -> manifest.csv
python3 -I modules/fluid/kgs.py download   # sequential, ~1 s between requests, resumable
python3 -I modules/fluid/kgs.py run        # table + tests -> results_kgs.json + record DB
```

## How to get KGS data in bulk (the machine-readable route)
- **https://www.kgs.ku.edu/PRS/Ora_Archive/** is a plain directory listing of monthly dumps from the KGS Oracle databases. No login is needed. The useful files are:
  - `ks_las_files.zip` (1.3 MB): an index of **29,317 LAS files for 24,468 wells**, with KID, location, depth range and URL.
  - `ks_tops.zip` (26 MB zipped, 335 MB unzipped): **2.1 million formation tops for 196,872 wells**, with KID, formation name, top, sometimes base, and pick source.
  - `coreLib.zip`: KGS Core Library holdings, **7,393 cored wells** (boxes, cored depth range). 462 of them have LAS.
  - Also present but not used here: `interpreted_logs.zip`, which holds driller lithology logs for 178k **water** wells (WWC5). None of them overlap with LAS wells. Also `ks_wells.zip`, `all_cuttings` (sample-library holdings, not descriptions), `ks_elog_scans.zip`, and DST data.
- **LAS file URLs:** the URLs in the index (`www.kgs.ku.edu/b_1/WebDocs/...`) now return **404**, and some have lost their folder. The files have moved to `https://kgsimages.blob.core.windows.net/web/web_1/WebDocs/...`. The loader reads the LAS links from each well's own page (`https://chasm.kgs.ku.edu/ords/qualified.well_page.DisplayWell?f_kid=<KID>`), which costs one extra request per well, and falls back to rewriting the index URL.
- **Core descriptions** (the route KGS suggested by email) are links to scanned PDFs on those same well pages, under "Core Analysis" and "ACO-1 and Driller's Logs". They are not machine-readable, so I did not use them at scale. The mapper filter that KGS suggested (LAS + core, about 102 wells) roughly matches the bulk join: 462 LAS-and-core wells, 277 of which have at least 5 tops.
- **Core-labelled check set:** the Council Grove (Hugoton/Panoma) core lithofacies of Dubois, Bohling and Chakrabarti (2007, KGS), as published in the SEG 2016 ML contest (`github.com/seg/2016-ml-contest`). This gives 9 training wells and 2 blind wells (STUART, CRAWFORD; labels from `blind_stuart_crawford_core_facies.csv`), with facies described from **core** every 0.5 ft. The pseudo-well "Recruit F9" is dropped because it is not a real well.

Download used: 300 wells, 309 MB of LAS (up to 3 files per well), 4 MB of well pages, and about 40 MB of zipped bulk tables. No request failed. Requests went out one at a time, about 1 s apart, with user agent `curl/8.5.0`.

## How the wells were labelled (the formation-tops proxy)
- **One tops source per well.** For each well I kept the source with the most mappable picks. In practice **97% of labelled samples come from the "KGS - HUG Project" tops** (the KGS Hugoton project). The data set is therefore concentrated in **southwest Kansas** (Hugoton embayment).
- **Formation name to lithology.** I fixed the mapping *before downloading any log* (see `formation_lithology` in the code). A name is used only if it names exactly one rock word ("Heebner Shale Member", "St. Louis Limestone Formation", "Morrowan A Sandstone Bed") or is a known single-lithology unit (Arbuckle, Viola, Mississippian, Toronto, Fort Scott ...). Mixed or ambiguous units are dropped: Lansing-Kansas City, Cherokee Group, Chase, Council Grove, Dakota, and anything containing chert, conglomerate, salt, anhydrite, coal, "sandy", "shaly" and so on.
- **Label window.** Each pick labels a short depth window just below it, starting 0.5 ft under the pick:
  - 5 ft for members, beds and informal picks
  - 8 ft for carbonate formations (Kansas "Limestone Formations" are cyclothems with shale members inside)
  - 10 ft for shale or sandstone formations
  - 20 ft for the thick carbonates (Arbuckle, Viola, Mississippian, St. Louis ...)

  The window always stops at the next pick. Where two windows overlap with different classes, both are dropped.
- **Well choice** used the tables only, with no logs. A well needed at least 2 classes in its windows. Wells were ranked first by having a sandstone window (sandstone is rare), then by having core in the KGS library, then by number of windows. I took the top 300. 263 of them gave usable GR plus labels, and 89 of those 263 have core in the KGS library (their core was *not* used as a label).
- **Sanity check (report only, nothing filtered).** In 98% of the 171 wells that have both, the median GR of the shale windows is above that of the carbonate windows, by a median of +37 API. The tops and logs are therefore mostly aligned in depth.

| class | 0.5-ft samples | wells | main units |
|---|---|---|---|
| carbonate | 71,829 | 237 | St. Louis, Ste. Genevieve, Mississippian, Winfield, Fort Scott, Swope, Iola ... (66 units) |
| shale | 42,819 | 172 | Permian Chase/Council Grove shales (Root, Odell, Eskridge, Matfield, Roca ...), Heebner, Stark ... (50) |
| sandstone | 4,515 | 227 | Cedar Hills (36%), Morrowan A/B/C, Lower/Middle Morrowan, Chesteran, Keyes ... (34) |

Samples sit every 0.5 ft and are strongly autocorrelated. Each window is only 5-20 ft, so there are about 7,700 label windows (well × unit), not 119k independent points.

## Curves and cleaning
- **Curves:** GR, deep resistivity (RDEP: ILD/LLD/RT ...), RHOB, NPHI, PE, DT. Vendor names go through the NLOG alias table (`modules/fluid/nlog_curves.py`).
- **Depth:** depth in metres is converted to feet. All files for a well are merged on a 0.5-ft grid.
- **Missing and junk values:** nulls, `****` and out-of-range values are set to missing.
- **Porosity units:** NPHI and density porosity are judged by **magnitude**, not by their unit label. If the 90th percentile of |value| is above 1.5, the curve is in percent. Many Kansas files label decimal values as "PU".
- **Density from density porosity:** if a file has no RHOB but has density porosity, RHOB is rebuilt as 2.71 − 1.71·DPHI (limestone matrix). This applies to 26% of labelled samples.
- **File-level QC (label-blind):** a curve is dropped if its median is impossible (for example RHOB outside 2.0-2.95, PE outside 1-8).
- **Coverage in the labelled set:** GR 100%, RDEP 85%, RHOB 65%, NPHI 67%, PE 47%, DT 40%.
- **Per-well normalised GR:** (GR − p5) / (p95 − p5), taken over the whole logged interval of that well. It never looks at labels.

## The honest test
GroupKFold(5) by well (about 53 test wells per fold; wells are disjoint, which the code asserts). The core set uses leave-one-well-out over its 11 wells. Features are log curves only: no depth, well ID or location. Model settings were copied unchanged from the Fox Creek test and never tuned. "Per well" is the mean balanced accuracy over wells that contain at least 2 classes. "Pooled" is the balanced accuracy over all held-out samples.

**Formation-tops proxy, 263 wells**

| method | 3-class per well | 3-class pooled | shale vs non per well | shale vs non pooled | clastic vs carbonate pooled |
|---|---|---|---|---|---|
| majority class | 0.39 | 0.33 | 0.50 | 0.50 | 0.50 |
| gamma cutoff(s), fitted on training wells | 0.51 | 0.57 | 0.78 | 0.79 | 0.77 |
| gamma cutoff, per-well normalised GR | 0.52 | 0.57 | 0.79 | 0.80 | 0.78 |
| textbook rule: GR cutoff + PE < 2.5 or N-D crossover → sand | 0.55 | 0.57 | 0.78 | 0.79 | 0.77 |
| HGB, gamma only | 0.51 | 0.56 | 0.78 | 0.79 | 0.77 |
| **HGB, all curves** | **0.66** | **0.72** | 0.79 | 0.81 | 0.80 |
| HGB, all curves, per-well normalised GR | 0.67 | 0.72 | 0.80 | 0.82 | 0.80 |

- 3-class recall, HGB all curves: carbonate 0.73, sandstone 0.66, shale 0.76. For the gamma cutoff: carbonate 0.38, sandstone 0.51, shale 0.81.
- Fold-to-fold spread, 3-class HGB pooled: 0.68-0.77.
- The textbook rule misses sandstone (recall 0.12). Kansas sandstones here have a median PE of 2.7, not below 2.5, and many are shaly or tight. I did not re-tune it after seeing this.

**Core-labelled check, 11 KGS Council Grove wells**

Core facies were merged to three classes: nonmarine sandstone/siltstone (facies 1-3), marine siltstone/shale (4) and carbonate (5-9). There are 2,242 / 358 / 2,269 samples. DT is absent; RHOB and NPHI were rebuilt from PHIND and DeltaPHI.

| method | 3-class per well | 3-class pooled | shale vs non pooled | clastic vs carbonate pooled |
|---|---|---|---|---|
| gamma cutoff | 0.53 | 0.54 | 0.61 | 0.81 |
| textbook rule | 0.50 | 0.50 | 0.61 | 0.78 |
| **HGB, all curves** | **0.67** | **0.67** | 0.73 | 0.85 |
| HGB, per-well normalised GR | 0.68 | 0.69 | 0.74 | 0.86 |

On this set, "sandstone" is mostly siltstone and "shale" is marine siltstone-shale, a hard class (HGB recall 0.34).

**Per-well normalisation of GR** helps only a little, by +0.00 to +0.02. The clearest gain is the gamma cutoff for shale-vs-rest on the core wells (0.61 → 0.68). It does not hurt, unlike Fox Creek, where normalising every curve made things worse.

## Not honest (looked at after the results)
- **Shortcut probes** (`diagnostics_not_honest` in the JSON), 3-class, the same CV:
  - HGB given only **which curves exist** at each depth: pooled 0.43.
  - HGB given **depth alone**: pooled **0.67**.

  The depth-only score is close to the 0.72 from all curves. Formations occur at predictable depths in this mostly-Hugoton set, so a 3-class model on the proxy can lean on stratigraphic position. Resistivity, sonic and porosity all trend with depth, so part of the HGB gain over the gamma cutoff may be "which formation is this", not "which rock is this". The next test should either hold out by area (for example east vs west Kansas), or compare carbonate vs shale *within* the same depth band.

## Caveats
1. **The labels are a proxy, not core.** A formation name stands for the dominant rock, and a 5-20 ft window under a pick can contain other rock. Thin cyclothem members are where this is least safe. Tops were often picked on these same logs, which can flatter the GR rules.
2. **Geography is narrow:** 97% of labels come from the KGS Hugoton-project tops in southwest Kansas.
3. **Sandstone is rare** (3.8% of samples) and is dominated by the silty Permian Cedar Hills Sandstone plus Morrowan and Chesteran beds.
4. **The core check is small** (11 wells, one interval, Council Grove) and comes from pre-processed contest curves.
5. This test reaches the opposite verdict to Fox Creek, where ML lost to gamma. The differences here: many more wells, more consistent curve suites, and carbonate as a class, which gamma alone cannot separate from sandstone.

## Follow-up (Dec 9): area hold-out, depth bands, context features, FORCE pretraining
Every setting below was fixed in code (the `FOLLOW-UP` block in `kgs.py`) before anything was scored. The run takes about 64 min (`python3 -I modules/fluid/kgs.py followup`); results are under `followup` in `results_kgs.json`.

**Test design**
- **Area hold-out:** wells are grouped into 0.5° × 0.5° lat-long blocks (30 blocks; the largest holds 61 wells), and GroupKFold(5) runs on the blocks. A test well never has a training well in the same block.
- **Within-depth-band score:** predictions are cut into 500-ft depth bins, and balanced accuracy is computed inside each bin where every class has at least 100 samples, then averaged over bins. This removes "deeper = carbonate" as a shortcut. Because sandstone is rare, only 4 bins qualify for 3-class (9 for shale vs non-shale).

**Model variants**
- **v3 (context):** v2 (all curves, per-well normalised gamma) plus 28 context features computed from each well's own logs. For each of GR, normalised GR, log RDEP, RHOB, NPHI, PE and DT: the mean over ±2.5 ft and ±5 ft, the standard deviation over ±2.5 ft, and the gradient (mean of the 5 ft below minus the 5 ft above). Absolute depth is still not a feature.
- **v4:** v3 plus the 98 FORCE 2020 North Sea training wells in every training fold. Lithology is mapped as limestone, chalk or dolomite → carbonate, 65000 → shale and 30000 → sandstone; marl and the rest are dropped. That adds 159k samples (every 6th 0.5-ft sample), which together weigh as much as the Kansas samples.
- **v5:** v3 trained with every well weighted equally and the classes balanced on top (aimed at the rare sandstone). v1-v4 were already class-balanced.
- **v6 (pre-registered headline):** v3 + FORCE + well×class weights.
- **probe_depth_only:** HGB on depth alone. This is a diagnostic, not a candidate.

**Kansas, 263 wells, 3-class.** Each cell is mean per-well / pooled / within-depth-band balanced accuracy.

| method | area hold-out | well hold-out |
|---|---|---|
| gamma cutoff | 0.51 / 0.57 / 0.53 | 0.51 / 0.57 / 0.53 |
| gamma cutoff, normalised GR | 0.52 / 0.56 / 0.54 | 0.52 / 0.57 / 0.54 |
| textbook rule | 0.55 / 0.57 / 0.57 | 0.55 / 0.57 / 0.56 |
| v1 HGB, all curves | 0.62 / 0.67 / 0.55 | 0.66 / 0.72 / 0.63 |
| v2 + normalised GR | 0.63 / 0.68 / 0.62 | 0.67 / 0.72 / 0.65 |
| **v3 + context** | **0.68 / 0.72 / 0.64** | 0.72 / 0.76 / 0.69 |
| v4 v3 + FORCE | 0.65 / 0.67 / 0.58 | 0.68 / 0.69 / 0.61 |
| v5 v3 + well×class weights | 0.66 / 0.69 / 0.62 | 0.69 / 0.72 / 0.66 |
| **v6 full (headline)** | **0.66 / 0.68 / 0.60** | 0.69 / 0.71 / 0.64 |
| depth only (diagnostic) | 0.48 / 0.60 / 0.32 | 0.58 / 0.67 / 0.40 |

**Kansas, shale vs non-shale**

| method | area hold-out | well hold-out |
|---|---|---|
| gamma cutoff | 0.78 / 0.79 / 0.76 | 0.78 / 0.79 / 0.76 |
| v1 HGB, all curves | 0.79 / 0.81 / 0.76 | 0.79 / 0.81 / 0.76 |
| **v3 + context** | **0.82 / 0.83 / 0.79** | 0.84 / 0.84 / 0.80 |
| v6 full | 0.80 / 0.81 / 0.78 | 0.82 / 0.83 / 0.80 |
| depth only (diagnostic) | 0.61 / 0.68 / 0.50 | 0.63 / 0.71 / 0.52 |

**Core check, 11 Council Grove wells.** Each cell is per-well / pooled balanced accuracy.

| method | core, leave-one-well-out, 3-class | core, LOWO, shale vs non | **train on Kansas proxy → test on core**, 3-class | proxy → core, shale vs non |
|---|---|---|---|---|
| gamma cutoff | 0.53 / 0.54 | 0.62 / 0.61 | 0.39 / 0.39 | 0.64 / 0.64 |
| textbook rule | 0.50 / 0.50 | 0.62 / 0.61 | 0.52 / 0.52 | 0.64 / 0.64 |
| v1 HGB | 0.67 / 0.68 | 0.72 / 0.73 | 0.52 / 0.52 | 0.62 / 0.61 |
| v3 context | **0.72 / 0.73** | 0.68 / 0.67 | 0.49 / 0.51 | 0.59 / 0.62 |
| v4 + FORCE | 0.70 / 0.70 | 0.64 / 0.64 | – | – |
| v5 well×class | 0.71 / 0.72 | 0.67 / 0.67 | – | – |
| v6 full | 0.61 / 0.61 | 0.51 / 0.51 | 0.47 / 0.50 | 0.56 / 0.59 |

**What this says (plainly)**
1. **Holding out areas costs about 0.04-0.05.** v1 drops from 0.66 to 0.62 per well (pooled 0.72 → 0.67). Part of the earlier gain was nearby wells sharing the same stratigraphy and tools.
2. **Most of v1's edge over gamma was depth context.** Inside 500-ft bins, plain v1 is only 0.55 vs 0.53 for gamma under area hold-out. A depth-only model falls to chance (0.32) inside bins, so the band score does remove the depth shortcut.
3. **Context features are the one change that clearly helped,** and they still help inside depth bands. Area hold-out 3-class: 0.62 → 0.68 per well, 0.55 → 0.64 in bands. Shale vs non-shale: 0.79 → 0.82 per well (gamma cutoff 0.78). They also help on the core wells for 3-class (0.67 → 0.72), but hurt there for shale vs non-shale (0.72 → 0.68).
4. **FORCE pretraining hurt everywhere** (v4 < v3). North Sea rocks are shale-dominated, mostly clastic, and on different tool scales. Its carbonate is largely chalk. v6 (FORCE + well weights) almost never predicts shale on the core wells (shale recall 0.05).
5. **Well×class weighting did not help the rare sandstone.** Sandstone recall fell from 0.61 (v3) to 0.47 (v5) under area hold-out.
6. **The tops proxy does not transfer to core labels.** A model trained on all 263 proxy wells scores ≤0.52 on the 11 core wells for 3-class (chance 0.33). Core "sandstone" (nonmarine siltstone in the Council Grove) is almost never recognised (recall ≤0.04). For shale vs non-shale it scores 0.56-0.64, no better than a gamma cutoff. The proxy classes and the core facies classes are not the same thing.
7. **0.80 was not reached honestly.** The pre-registered headline (v6, area hold-out, 3-class) is **0.66 per well** (pooled 0.68, in bands 0.60) vs 0.51 for the gamma cutoff. The best variant, v3 at 0.68, is reported but was not pre-chosen; calling it "the" score would be choosing after seeing.

**Not honest / caveats for the follow-up**
- **Only 4 depth bins qualify for the 3-class band score**, because sandstone is rare, so that score rests on few bins.
- **The core check is small** (11 wells), and its curves come pre-processed from the contest.
- **Next honest steps:** more sandstone wells from outside southwest Kansas (eastern Kansas Cherokee and Pennsylvanian sands); actual core-described intervals from the 89 cored wells (this would need the scanned PDFs read by hand or by OCR); and testing context features on Fox Creek.
