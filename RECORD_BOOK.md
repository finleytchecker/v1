# V1 Record Book

Every experiment, good or bad. Newest at the bottom of each section. "Hidden" = scored once on data the model never trained or tuned on.

Legend: ✅ better than before · ❌ worse · ➖ no real change · ⏹ stopped · 📍 starting point

## Warm-up course

| | Experiment | What was tried | Open test | Hidden (honest) | Verified |
|---|---|---|---|---|---|
| 📍 | synthetic course run 1 | 14 simulated lessons (waves, DAS leak events, rock physics); fixes unlocked after each fail | — / — | — / — |  |

- **synthetic course run 1** (Nov 25 18:00 UTC): 12/14 passed in the trial; 2 fluid lessons were unpassable (best possible ~68%), pass marks lowered to 62% and noted. Final run: 14/14 passed, 46 attempts, every fail logged.

## FORCE 2020 (rock type)

| | Experiment | What was tried | Open test | Hidden (honest) | Verified |
|---|---|---|---|---|---|
| 📍 | real-loop practice | V1's general self-teaching loop on FORCE well logs (own random split by well) | — / — | — / 72.5% |  |
| 📍 | v1 | official competition split; raw curves + depth + location + short context; one boosted-tree model | -0.6275 / 76.2% | -0.6244 / 76.2% | yes |
| ⏹ | v2 | all five fixes at once: layer names, filled curves, wide context, penalty-aware answers, 3-model blend | -0.6397 / 75.1% | — / — |  |
| 📍 | v3 test: baseline | baseline | -0.6061 / 76.8% | — / — |  |
| ✅ | v3 test: + layer names | + layer names | -0.5906 / 77.7% | — / — |  |
| ✅ | v3 test: + filled curves | + filled curves | -0.5769 / 77.6% | — / — |  |
| ❌ | v3 test: + wide context | + wide context | -0.6109 / 76.3% | — / — |  |
| ✅ | v3 test: + penalty-aware answers | + penalty-aware answers | -0.5975 / 77.0% | — / — |  |
| ✅ | v3 | baseline + layer names + filled curves + penalty-aware answers (only the fixes that helped) | — / — | -0.6098 / 76.7% | yes |
| ✅ | ladder L1 Even playing field | same conditions as the teams: ALL training data | — / — | -0.5559 / 77.3% | yes |
| ➖ | ladder L2 Fewer tools | only the 5 most common curves | — / — | -0.6713 / 75.3% |  |
| ➖ | ladder L3 Less teaching | only 25 training wells (+10 open test) | — / — | -0.8717 / 69.0% |  |
| ➖ | ladder L4 New territory | learn from southern wells, tested on northern hidden wells | — / — | -0.7274 / 72.1% |  |
| ➖ | ladder L5 Messy data | hidden-well logs get 5% noise and missing chunks | — / — | -0.7214 / 73.7% |  |
| ✅ | v5 tuned blend | Level-1 setup (all data, layer names, filled curves, penalty-aware answers) + 12 model settings tried on the open test wells + blend of the best 3 settings x 2 seeds | -0.5631 / — | -0.4896 / 79.3% | yes |
| 📍 | v6 test: rare-rock weight x1 | training weight x1 on anhydrite, limestone, chalk, halite, tuff, marl | -0.5724 / 78.0% | — / — |  |
| ➖ | v6 test: rare-rock weight x2 | training weight x2 on anhydrite, limestone, chalk, halite, tuff, marl | -0.5731 / 77.9% | — / — |  |
| ❌ | v6 test: rare-rock weight x4 | training weight x4 on anhydrite, limestone, chalk, halite, tuff, marl | -0.5853 / 77.4% | — / — |  |
| ❌ | v6 test: rare-rock weight x8 | training weight x8 on anhydrite, limestone, chalk, halite, tuff, marl | -0.5899 / 77.4% | — / — |  |
| ❌ | v6 rare-rock weighting | v5 blend + training weight x1 on rare rocks | — / — | -0.4990 / 79.1% | yes |
| 📍 | v7 test: baseline (v5 features) | baseline (v5 features) | -0.5631 / 78.3% | — / — |  |
| ✅ | v7 test: + rock clues | + rock clues | -0.5545 / 78.4% | — / — |  |
| ✅ | v7 test: + well-scaled logs | + well-scaled logs | -0.5328 / 79.1% | — / — |  |
| ✅ | v7 test: + both | + both | -0.4951 / 80.5% | — / — |  |
| ✅ | v7 rock-physics clues | v5 blend + + both | — / — | -0.4655 / 80.6% | yes |
| ✅ | v7 re-run with new seeds | exact v7 recipe rebuilt from scratch, random seeds 2 and 3 instead of 0 and 1 | — / — | -0.4541 / 81.4% |  |

- **real-loop practice** (Nov 25 18:25 UTC): 72.5% looked fine but always guessing 'shale' gets ~61%; rare rock types mostly missed.
- **v1** (Nov 26 18:35 UTC): 13th of 14 finalists. Winner: -0.4690 / 80.5%.
- **v2** (Nov 26 19:30 UTC): Worse than v1 on open test (-0.6397 vs -0.6275); blend alone -0.6789. Stopped by the 2-hour limit before the hidden wells were scored. Lesson: test fixes one at a time.
- **v3 test: baseline** (Nov 26 20:30 UTC): reference for single-fix tests (1/4 of training data)
- **v3 test: + layer names** (Nov 26 20:30 UTC): kept
- **v3 test: + filled curves** (Nov 26 20:30 UTC): kept, best single fix
- **v3 test: + wide context** (Nov 26 20:30 UTC): dropped: it memorised training-well habits
- **v3 test: + penalty-aware answers** (Nov 26 20:30 UTC): kept
- **v3** (Nov 26 20:36 UTC): Small gain over v1. On hidden well 16/2-7 V1 matched 82% vs the winner's 81%.
- **ladder L1 Even playing field** (Nov 26 21:00 UTC): Best so far (all data). Gap to winner: 3.2 points of accuracy. Diagnosis: 29% of all mistake cost is sandstone/shale (hard for everyone); V1 trails the winner on limestone, chalk, anhydrite, halite, tuff.
- **ladder L2 Fewer tools** (Nov 26 21:00 UTC): Only 2 points lost without density/neutron logs: good for older BC wells.
- **ladder L3 Less teaching** (Nov 26 21:00 UTC): Weakest level: 35 -> 108 training wells is worth +8 points. More labelled wells = biggest lever.
- **ladder L4 New territory** (Nov 26 21:00 UTC): Moving to a new area costs ~5 points.
- **ladder L5 Messy data** (Nov 26 21:00 UTC): Copes fairly well with noise and gaps.
- **v5 tuned blend** (Nov 27 01:27 UTC): Would rank 3rd of 14 finalists (between GIR -0.4792 and Lab.ICA -0.4954). Gap to winner: 0.0206 score, 1.2 points accuracy. Tuning + blending was worth more than all feature fixes combined.
- **v6 test: rare-rock weight x2** (Nov 27 04:51 UTC): Limestone up 57->66%, anhydrite 58->62%, but overall score a hair worse (-0.5731 vs -0.5724).
- **v6 test: rare-rock weight x4** (Nov 27 04:58 UTC): Limestone 69% but anhydrite fell to 37%; too many false limestone calls cost penalty points.
- **v6 test: rare-rock weight x8** (Nov 27 05:04 UTC): Same as x4, slightly worse overall.
- **v6 rare-rock weighting** (Nov 27 06:40 UTC): Open test picked no extra weight (x1), so v6 is a fresh rebuild of v5's blend. Hidden -0.4990 vs v5 -0.4896: the difference is run-to-run randomness, not a real change. Would rank 4th of 14 (3rd is -0.4954). v5 stays the best. Lesson: simple re-weighting doesn't fix anhydrite; the rock looks like other rocks on these logs, so it needs new features (e.g. density/sonic patterns, neighbour-layer context) not more weight.
- **v7 rock-physics clues** (Dec 01 21:42 UTC): FIRST PLACE on the hidden wells: -0.4655 vs winner Olawale -0.4690 (re-scored -0.4698) and 2nd GIR -0.4792. Gain came from scaling logs within each well plus textbook rock-physics clues (grain density, PEF fingerprint). Anhydrite 33% -> 63%. Honest caveat: margin over the winner is small (0.004) and V1 has scored the hidden wells 7 times across versions, so some luck is possible; each version was chosen on open wells only.
- **v7 re-run with new seeds** (Dec 02 23:53 UTC): Re-run hidden score -0.4541 vs original v7 -0.4655 (winner -0.4690).

## FORGE DAS (earthquakes)

| | Experiment | What was tried | Open test | Hidden (honest) | Verified |
|---|---|---|---|---|---|
| 📍 | stream 1 (200 files) | 1-s windows -> energy per cable stretch x frequency band; event/no-event from the FORGE catalogue | — / — | — / 95.4% |  |
| ➖ | stream 2 (1,400 files) | same method, 7x more data | — / — | — / 94.7% |  |

- **stream 1 (200 files)** (Nov 26 03:40 UTC): 95.4% sounds great but 92% of windows are quiet; catch rate on real quakes ~50%.
- **stream 2 (1,400 files)** (Nov 26 05:15 UTC): Caught 55 of 105 real quakes (52%), 13 false alarms in 1,083 quiet windows. More data did NOT help: the limit is how windows are cut and what features see, not the amount of data.

## Pipe leaks (acoustic)

| | Experiment | What was tried | Open test | Hidden (honest) | Verified |
|---|---|---|---|---|---|
| 📍 | baseline: always leak / majority class | no model: say 'leak' for every clip (pooled CV) and the training majority class (transfer) | 0.5000 / 63.4% | 0.5000 / 40.0% |  |
| ✅ | v1: HGB acoustic features | HistGradientBoosting on 46 hand features (log relative band energies 20-1600 Hz, centroid, flatness, rolloff, ZCR, kurtosis, 13 MFCC-like cepstra, frame-to-frame stability, log RMS) | 0.9383 / 87.8% | 0.5164 / 43.8% | yes |
| ➖ | v2: HGB acoustic features | v1 minus absolute level features, and every feature z-scored within its own dataset (per-source standardisation, no test labels used) | 0.8264 / 76.8% | 0.5325 / 50.7% | yes |
| ➖ | HK accelerometer only (leave-sensor-out) | same features (no level) on the 20 Hong Kong MEMS accelerometer xlsx recordings | 0.6524 / 60.1% | — / — |  |
| ➖ | shortcut probe: HK recorder sample rate | predict each HK hydrophone file's ORIGINAL sample rate from the v1 features; and leak/no-leak with the rate held fixed (8192 Hz files only) | 0.8795 / 88.7% | — / — |  |

- **baseline: always leak / majority class** (Dec 01 19:38 UTC): pooled data is ~2/3 leak windows, so 'always leak' already scores ~0.6-0.7 accuracy with a 100% false-alarm rate; accuracy alone flatters any model here, use catch rate + false alarms + AUC
- **v1: HGB acoustic features** (Dec 01 19:38 UTC): within-dataset grouped-CV AUC {'hongkong': 0.82, 'dongguan': 0.98, 'testbed': 0.97}; pooled AUC 0.94; train-on-two/test-on-third AUC {'hongkong': 0.49, 'dongguan': 0.65, 'testbed': 0.41}. Transfer across sites/sensors is the weak point: what separates leak from no-leak inside one dataset does not carry over to a new place and sensor.
- **v2: HGB acoustic features** (Dec 01 19:38 UTC): within-dataset grouped-CV AUC {'hongkong': 0.77, 'dongguan': 0.96, 'testbed': 0.93}; pooled AUC 0.83; train-on-two/test-on-third AUC {'hongkong': 0.56, 'dongguan': 0.52, 'testbed': 0.52}. Transfer across sites/sensors is the weak point: what separates leak from no-leak inside one dataset does not carry over to a new place and sensor.
- **HK accelerometer only (leave-sensor-out)** (Dec 01 19:38 UTC): tiny (20 recordings, 5 sensors); treat as a sanity check only
- **shortcut probe: HK recorder sample rate** (Dec 01 19:38 UTC): see per_class: high sample-rate AUC = the HK hydrophone within-CV number is suspect

## Fiber: flow detection (HFTS-2)

| | Experiment | What was tried | Open test | Hidden (honest) | Verified |
|---|---|---|---|---|---|
| 📍 | baseline: majority class (always flow) | no model: say 'flow' for every block | 0.5000 / 90.0% | 0.5000 / 93.3% |  |
| 📍 | baseline: energy threshold (med) | one threshold on 'med', chosen on training stages (max catch - false alarm) | 0.9377 / 92.6% | 0.9694 / 97.6% | yes |
| 📍 | baseline: energy threshold (d_first) | one threshold on 'd_first', chosen on training stages (max catch - false alarm) | 0.9205 / 90.0% | 0.8913 / 88.5% | yes |
| ✅ | v1: HGB on causal block features | HistGradientBoosting on 14 causal per-block features (channel-energy stats, spatial contrast, change vs previous block / first block / running minimum, share of channels risen) | 0.9757 / 97.1% | 0.9951 / 98.2% | yes |
| ➖ | v2: HGB snapshot-only features (no stage memory) | v1 without any history features: only this block's channel-energy stats and spatial contrast | 0.9738 / 96.7% | 0.9933 / 98.2% | yes |
| ➖ | shortcut probe: time since stage start only | HGB on one feature: seconds since the stage file starts (no DAS at all) | 0.5849 / 74.3% | 0.8365 / 79.3% |  |
| ✅ | where: energy rise vs perforation depths | per stage, channel energy during flow minus no-flow; pick k peaks (k = clusters); compare with perforation depths; random-pick baseline | 0.7315 / — | 0.7315 / — | yes |

- **baseline: majority class (always flow)** (Dec 02 21:50 UTC): accuracy ~0.9 with a 100% false-alarm rate: accuracy alone is meaningless here; use catch rate, false alarms, AUC and onset delay
- **baseline: energy threshold (med)** (Dec 02 21:50 UTC): hidden: catch 0.98, false alarm 0.12, onset delay (block end) median 43.0 s
- **baseline: energy threshold (d_first)** (Dec 02 21:50 UTC): hidden: catch 0.90, false alarm 0.35, onset delay (block end) median 45.0 s
- **v1: HGB on causal block features** (Dec 02 21:50 UTC): hidden: catch 0.98, false alarm 0.05, AUC 1.00, onset delay (block end) median 46.5 s (10/10 onsets). Cross-well AUC {'train_B3H_test_B4H': 0.97, 'train_B4H_test_B3H': 0.98}. Time resolution is capped by the vendor's 20/60-s blocks.
- **v2: HGB snapshot-only features (no stage memory)** (Dec 02 21:50 UTC): hidden AUC 0.99 vs v1 1.00; cross-well AUC {'train_B3H_test_B4H': 0.98, 'train_B4H_test_B3H': 0.98}
- **shortcut probe: time since stage start only** (Dec 02 21:50 UTC): position-only hidden AUC 0.84: the part of the DAS models' score above this is what the fibre adds
- **where: energy rise vs perforation depths** (Dec 02 21:50 UTC): perforations found within 10 ft: 0.70 vs random 0.39; mean distance 13.8 ft vs random 19.5 ft; channel AUC 0.73

## Fiber: event types

| | Experiment | What was tried | Open test | Hidden (honest) | Verified |
|---|---|---|---|---|---|
| 📍 | campus baseline: majority class | no model: predict the training set's most common class | — / 24.2% | — / 4.8% |  |
| ✅ | campus v1: HGB cell features | HistGradientBoosting on 27 features per labelled cell: 11 relative log band energies 5 Hz-10 kHz, level, centroid/flatness/rolloff/ZCR/kurtosis/skew/crest, envelope stats, and contrast/spread/correlation with +-3 neighbour channels | 0.6082 / 60.9% | 0.2343 / 28.8% | yes |
| ❌ | campus v2: no level features | v1 without the absolute level features (total energy, peak) | 0.5728 / 54.3% | 0.1865 / 21.8% | yes |
| ➖ | campus shortcut probe: recording day | predict the recording DAY of car recordings from features (trained on other classes' recordings of the same days) | — / — | 0.5778 / 46.3% |  |
| ✅ | BJTU v1: HGB features [research-only] | HistGradientBoosting on 28 features per sample (relative log bands at the loudest of 12 positions, spatial spread, envelope + periodicity, kurtosis, DC level) | 0.9554 / 95.7% | 0.7032 / 71.2% | yes |
| ✅ | BJTU v2 no-level: HGB features [research-only] | v1 without absolute level / DC features | 0.9531 / 95.5% | 0.7443 / 75.2% | yes |
| 📍 | BJTU baseline: majority class [research-only] | predict the most common class | — / 19.1% | — / 16.4% |  |

- **campus baseline: majority class** (Dec 02 22:05 UTC): hidden = leave-one-recording-out over car/fence/longboard/walk recordings
- **campus v1: HGB cell features** (Dec 02 22:05 UTC): strict LORO macro recall 0.23 over [np.str_('car'), np.str_('fence'), np.str_('longboard'), np.str_('walk')] (majority 0.03); time-block within-recording macro recall 0.61 - the gap is how much is recording memory
- **campus v2: no level features** (Dec 02 22:05 UTC): strict LORO macro recall 0.19 over [np.str_('car'), np.str_('fence'), np.str_('longboard'), np.str_('walk')] (majority 0.03); time-block within-recording macro recall 0.57 - the gap is how much is recording memory
- **campus shortcut probe: recording day** (Dec 02 22:05 UTC): day accuracy 0.46 vs chance 0.58
- **BJTU v1: HGB features [research-only]** (Dec 02 22:05 UTC): official acc 0.96 vs recording-grouped 0.94 vs date-grouped 0.71; water recall grouped 0.93, date-grouped 0.70. RESEARCH-ONLY licence.
- **BJTU v2 no-level: HGB features [research-only]** (Dec 02 22:05 UTC): official acc 0.95 vs recording-grouped 0.94 vs date-grouped 0.75; water recall grouped 0.93, date-grouped 0.74. RESEARCH-ONLY licence. Dropping level/DC features raised the date-grouped score 0.71->0.75 (less setup memory).
- **BJTU baseline: majority class [research-only]** (Dec 02 22:05 UTC): 6 roughly balanced classes: ~0.19

## Fox Creek wells (rock type)

| | Experiment | What was tried | Open test | Hidden (honest) | Verified |
|---|---|---|---|---|---|
| 📍 | baseline: gamma cutoff (sandstone vs shale) | one gamma threshold chosen on the training wells (max balanced accuracy), leave-one-well-out | — / — | 0.7130 / 69.9% | yes |
| ❌ | v1: HGB, all log curves | HistGradientBoosting (fixed settings, class-balanced) on gamma, 1-m gamma mean, log resistivities, densities, Vp, Vs, caliper; missing curves left as NaN | — / — | 0.6180 / 50.5% | yes |
| ➖ | v1b: HGB, gamma only | same model, gamma + 1-m gamma mean only | — / — | 0.7110 / 68.3% | yes |
| ❌ | v2: HGB, well-normalised curves | v1 with each curve robust-z-scored within its own well (label-blind) | — / — | 0.5750 / 47.1% | yes |
| ❌ | v1m: HGB 3-class (sandstone / siltstone / shale) | v1 features, 3 classes | — / — | 0.4560 / 31.9% | yes |

- **baseline: gamma cutoff (sandstone vs shale)** (Dec 08 06:48 UTC): hidden score = mean per-well balanced accuracy; hidden accuracy column = pooled balanced accuracy
- **v1: HGB, all log curves** (Dec 08 06:48 UTC): mean per-well balanced acc 0.62 vs gamma cutoff 0.71; beats baseline in 1/6 wells; pooled 0.51
- **v1b: HGB, gamma only** (Dec 08 06:48 UTC): mean per-well balanced acc 0.71 vs gamma cutoff 0.71; beats baseline in 3/6 wells; pooled 0.68
- **v2: HGB, well-normalised curves** (Dec 08 06:48 UTC): mean per-well balanced acc 0.57 vs gamma cutoff 0.69; beats baseline in 0/6 wells; pooled 0.47
- **v1m: HGB 3-class (sandstone / siltstone / shale)** (Dec 08 06:48 UTC): chance 0.33; gamma two-cutoff baseline 0.51 mean per well; recall per class {'sandstone': 0.619, 'siltstone': 0.0, 'shale_mudstone': 0.338}

## Fiber: where is fluid flowing (HFTS-2) - v2 localisation (Dec 09 2026)

Same metric as v1's "where" row: k picks per stage (k = clusters), cluster found if a pick is within 10 ft; recall = mean share found per stage, precision = share of picks within 10 ft of a cluster. Settings fixed on the 39 dev stages; 11 hidden stages (B3H 20-25, B4H 21-26; 101 clusters) scored once. Code `modules/leak/hfts2_flow_v2.py`, notes `modules/leak/HFTS2_FLOW_NOTES.md`.

| | Experiment | Recall / precision, hidden 11 (honest) | All 50 stages |
|---|---|---|---|
| 📍 | random k channels | 0.47 / 0.58 | 0.49 / 0.59 |
| 📍 | shortcut probe: k evenly spaced channels, no DAS | 0.78 / 0.78 | 0.73 / 0.73 |
| ➖ | v1 as published | 0.76 / 0.80 | 0.70 / 0.73 |
| ✅ | v2: ftKB channel datum + 20 ft non-max suppression (unsupervised) | **0.98 / 0.98** | 0.96 / 0.96 |
| ➖ | v2b: trained per-channel HGB + same NMS (cross-well 0.96 / 0.96-0.97) | 0.98 / 0.98 | dev CV 0.96 / 0.97 |

- **Main lesson:** v1 put channels at the `Depth (ft)` column, but cluster depths are ftKB; the vendor's channel table puts every channel 26.0 ft deeper (all 50 stages). Fixing that datum alone takes v1's map from 0.70 to 0.91 (all 50); NMS at 2 x tolerance adds ~0.05; the trained model adds nothing on hidden stages.
- **Caveats:** the vendor's channel window is centred on the clusters, so DAS-free even spacing already scores 0.73-0.78: the fibre's own gain is ~0.78 -> 0.98, not 0.39 -> 0.98. k (number of clusters) is given. Truth assumes every cluster flowed. End-of-stage answer (first 10 min of flow only: 0.85). 11 hidden stages / 101 clusters (2 missed). Scorecard row left at v1 (0.70 / 0.39) by instruction.

## Pipe leaks: new-network transfer (Dec 09)

Code `modules/leak/pipe_transfer.py`, numbers `modules/leak/results_pipe_transfer.json`, plain notes
`modules/leak/PIPE_TRANSFER_NOTES.md`. Leave-one-SOURCE-out over hongkong / dongguan / testbed / sheffield (+ vietnam,
24 windows, not averaged). All model settings fixed before any held-out score. Window-level AUC.

| | Experiment | What was tried | Hidden (honest), mean AUC over 4 held-out sources | Per source HK / DG / TB / SH |
|---|---|---|---|---|
| ❌ | A zero-shot, invariant features, LR | 37 level-free features 20-1000 Hz: shape, tilt, flatness, tonality, stationarity, per-window whitening, envelope | 0.49 | 0.66 / 0.48 / 0.45 / 0.38 |
| ❌ | A zero-shot, HGB | same features, gradient boosting | 0.46 | 0.56 / 0.52 / 0.49 / 0.28 |
| ❌ | B1 unsupervised site standardisation, LR | robust z-score per source x sensor type using only the new site's unlabelled audio | 0.46 | 0.73 / 0.43 / 0.41 / 0.28 |
| ➖ | B1 site standardisation, HGB | same, gradient boosting | 0.55 | 0.57 / 0.69 / 0.50 / 0.43 |
| ❌ | B2 B1 + site-relative loudness, LR | adds log RMS z-scored within the site | 0.51 | 0.76 / 0.52 / 0.43 / 0.32 |
| ❌ | B3 B1 + CORAL, LR | covariance alignment to the new site | 0.46 | 0.67 / 0.40 / 0.35 / 0.42 |
| 🔧 | C few-shot k=20 per class (SEPARATE ARM, uses new-site labels) | target-only LR on 20 leak + 20 no-leak recordings; combined (pre-declared primary) in brackets | 0.84 (0.81) | 0.72 / 0.94 / 0.84* / 0.90* |

- **Outcome: 0.80 not reached on an unheard network.** Zero-shot and unsupervised adaptation stay at chance (0.46-0.55).
  Cause: feature directions flip between datasets (e.g. frame-to-frame unsteadiness AUC 0.43 HK, 0.71 DG, 0.39 testbed,
  0.68 Sheffield; only 1 of 37 features agrees in all four). Per-site standardisation removes the "which dataset"
  signal (source-ID AUC 0.93-0.99 -> 0.73-0.90) but not the flips.
- Few-shot calibration works where the site is consistent: k=10 target-only HK 0.70 / DG 0.91 / testbed 0.76 / Sheffield 0.89.
  *testbed k=20 and Sheffield could not keep test recordings group-disjoint from the shots (optimistic). Other sources'
  data never helped the few-shot model.
- Same-city grouped CV with the stricter features holds: HK 0.77, DG 0.96, testbed 0.81 (HGB 0.93), Sheffield 0.93.
  HK hydrophone original sample rate is still predictable (AUC 1.00) even in 20-1000 Hz: HK hydrophone numbers are upper bounds.
- Post-hoc (NOT honest): nested sign-consistent feature selection 0.55 mean; site-relative loudness alone 0.72 mean but reversed-ish on testbed.
- Needed for honest zero-shot 0.80: same sensor model at >= 5 field networks, paired leak / after-repair recordings with identical
  recorder settings. Practical route: per-sensor-type model + install-time calibration of ~10-20 known leak and no-leak
  recordings (5-10 labelled minutes) per site.

## KGS Kansas wells (rock type)

Labels: formation-tops proxy (263 wells, GroupKFold(5) by well) unless marked 'core check' (11 KGS core-described wells, leave-one-well-out). Hidden = mean per-well balanced accuracy / pooled balanced accuracy. Details: modules/fluid/KGS_NOTES.md.

| | Experiment | What was tried | Open test | Hidden (honest) | Verified |
|---|---|---|---|---|---|
| 📍 | baseline: majority class [3-class] | baseline: majority class; GroupKFold(5) by well; features log curves only | — / — | 0.3930 / 33.3% | yes |
| 📍 | baseline: gamma cutoff [3-class] | baseline: gamma cutoff; GroupKFold(5) by well; features log curves only | — / — | 0.5130 / 56.6% | yes |
| ➖ | gamma cutoff, per-well normalised GR [3-class] | gamma cutoff, per-well normalised GR; GroupKFold(5) by well; features log curves only | — / — | 0.5240 / 56.5% | yes |
| 📍 | baseline: textbook rule (GR + PE / neutron-density) [3-class] | baseline: textbook rule (GR + PE / neutron-density); GroupKFold(5) by well; features log curves only | — / — | 0.5510 / 56.5% | yes |
| ✅ | v1: HGB all curves [3-class] | v1: HGB all curves; GroupKFold(5) by well; features log curves only | — / — | 0.6640 / 71.8% | yes |
| ✅ | v2: HGB, per-well normalised GR [3-class] | v2: HGB, per-well normalised GR; GroupKFold(5) by well; features log curves only | — / — | 0.6650 / 71.9% | yes |
| ➖ | v1b: HGB gamma only [3-class] | v1b: HGB gamma only; GroupKFold(5) by well; features log curves only | — / — | 0.5110 / 56.1% | yes |
| 📍 | baseline: majority class [shale vs non-shale] | baseline: majority class; GroupKFold(5) by well; features log curves only | — / — | 0.5000 / 50.0% | yes |
| 📍 | baseline: gamma cutoff [shale vs non-shale] | baseline: gamma cutoff; GroupKFold(5) by well; features log curves only | — / — | 0.7840 / 79.4% | yes |
| ➖ | gamma cutoff, per-well normalised GR [shale vs non-shale] | gamma cutoff, per-well normalised GR; GroupKFold(5) by well; features log curves only | — / — | 0.7890 / 79.9% | yes |
| 📍 | baseline: textbook rule (GR + PE / neutron-density) [shale vs non-shale] | baseline: textbook rule (GR + PE / neutron-density); GroupKFold(5) by well; features log curves only | — / — | 0.7840 / 79.4% | yes |
| ➖ | v1: HGB all curves [shale vs non-shale] | v1: HGB all curves; GroupKFold(5) by well; features log curves only | — / — | 0.7940 / 81.4% | yes |
| ✅ | v2: HGB, per-well normalised GR [shale vs non-shale] | v2: HGB, per-well normalised GR; GroupKFold(5) by well; features log curves only | — / — | 0.7970 / 81.7% | yes |
| ➖ | v1b: HGB gamma only [shale vs non-shale] | v1b: HGB gamma only; GroupKFold(5) by well; features log curves only | — / — | 0.7840 / 79.4% | yes |
| ➖ | shortcut probe: curve_presence_only [3-class] (not honest) | HGB on curve presence only (no log values); GroupKFold(5) by well | — / — | — / 42.6% |  |
| ➖ | shortcut probe: depth_only [3-class] (not honest) | HGB on depth only (no log values); GroupKFold(5) by well | — / — | — / 67.0% |  |
| 📍 | core check: baseline: gamma cutoff [3-class, 11 core wells] | baseline: gamma cutoff on Dubois et al. core facies (Council Grove), leave-one-well-out | — / — | 0.5250 / 53.7% | yes |
| 📍 | core check: baseline: textbook rule (GR + PE / neutron-density) [3-class, 11 core wells] | baseline: textbook rule (GR + PE / neutron-density) on Dubois et al. core facies (Council Grove), leave-one-well-out | — / — | 0.5010 / 50.4% | yes |
| ✅ | core check: v1: HGB all curves [3-class, 11 core wells] | v1: HGB all curves on Dubois et al. core facies (Council Grove), leave-one-well-out | — / — | 0.6670 / 66.9% | yes |

- **baseline: majority class [3-class]** (Dec 09 02:11 UTC): pooled balanced acc 0.333 (gamma cutoff 0.566, majority 0.333); mean per-well 0.393; chance 0.33
- **baseline: gamma cutoff [3-class]** (Dec 09 02:11 UTC): pooled balanced acc 0.566 (gamma cutoff 0.566, majority 0.333); mean per-well 0.513; chance 0.33
- **gamma cutoff, per-well normalised GR [3-class]** (Dec 09 02:11 UTC): pooled balanced acc 0.565 (gamma cutoff 0.566, majority 0.333); mean per-well 0.524; chance 0.33
- **baseline: textbook rule (GR + PE / neutron-density) [3-class]** (Dec 09 02:11 UTC): pooled balanced acc 0.565 (gamma cutoff 0.566, majority 0.333); mean per-well 0.551; chance 0.33
- **v1: HGB all curves [3-class]** (Dec 09 02:11 UTC): pooled balanced acc 0.718 (gamma cutoff 0.566, majority 0.333); mean per-well 0.664; chance 0.33
- **v2: HGB, per-well normalised GR [3-class]** (Dec 09 02:11 UTC): pooled balanced acc 0.719 (gamma cutoff 0.566, majority 0.333); mean per-well 0.665; chance 0.33
- **v1b: HGB gamma only [3-class]** (Dec 09 02:11 UTC): pooled balanced acc 0.561 (gamma cutoff 0.566, majority 0.333); mean per-well 0.511; chance 0.33
- **baseline: majority class [shale vs non-shale]** (Dec 09 02:11 UTC): pooled balanced acc 0.5 (gamma cutoff 0.794, majority 0.5); mean per-well 0.5; chance 0.50
- **baseline: gamma cutoff [shale vs non-shale]** (Dec 09 02:11 UTC): pooled balanced acc 0.794 (gamma cutoff 0.794, majority 0.5); mean per-well 0.784; chance 0.50
- **gamma cutoff, per-well normalised GR [shale vs non-shale]** (Dec 09 02:11 UTC): pooled balanced acc 0.799 (gamma cutoff 0.794, majority 0.5); mean per-well 0.789; chance 0.50
- **baseline: textbook rule (GR + PE / neutron-density) [shale vs non-shale]** (Dec 09 02:11 UTC): pooled balanced acc 0.794 (gamma cutoff 0.794, majority 0.5); mean per-well 0.784; chance 0.50
- **v1: HGB all curves [shale vs non-shale]** (Dec 09 02:11 UTC): pooled balanced acc 0.814 (gamma cutoff 0.794, majority 0.5); mean per-well 0.794; chance 0.50
- **v2: HGB, per-well normalised GR [shale vs non-shale]** (Dec 09 02:11 UTC): pooled balanced acc 0.817 (gamma cutoff 0.794, majority 0.5); mean per-well 0.797; chance 0.50
- **v1b: HGB gamma only [shale vs non-shale]** (Dec 09 02:11 UTC): pooled balanced acc 0.794 (gamma cutoff 0.794, majority 0.5); mean per-well 0.784; chance 0.50
- **shortcut probe: curve_presence_only [3-class] (not honest)** (Dec 09 02:11 UTC): pooled balanced acc 0.426 vs HGB all curves 0.718 (chance 0.33): how much of the 3-class proxy label is guessable without rock physics
- **shortcut probe: depth_only [3-class] (not honest)** (Dec 09 02:11 UTC): pooled balanced acc 0.67 vs HGB all curves 0.718 (chance 0.33): how much of the 3-class proxy label is guessable without rock physics
- **core check: baseline: gamma cutoff [3-class, 11 core wells]** (Dec 09 02:11 UTC): pooled 0.537, mean per-well 0.525
- **core check: baseline: textbook rule (GR + PE / neutron-density) [3-class, 11 core wells]** (Dec 09 02:11 UTC): pooled 0.504, mean per-well 0.501
- **core check: v1: HGB all curves [3-class, 11 core wells]** (Dec 09 02:11 UTC): pooled 0.669, mean per-well 0.667

## Fiber: cross-site v2 (vehicle + event type on unseen sites/days)

Settings were fixed in the code (`PREREG`) before any held-out score was computed. Hidden = leave-one-site-out AUC
(vehicle) or held-out recording days (BJTU) / recordings (campus). Code: modules/leak/das_xsite_v2.py and
das_campus_lf.py. Notes: modules/leak/DAS_XSITE_NOTES.md.

| | Experiment | What was tried | Hidden (honest) |
|---|---|---|---|
| 📍 | diagnosis: v1 inversion | 6/16 v1 features change direction between sites; Nyquist-fraction bands = different physics per site; "not vehicle" differs per site; Xihua car rows = a separate session (level 24.1k vs 29.4k counts, 13-23x swing, non-contiguous rows) | — |
| ❌ | vehicle track A, selected (nested choice on training sites) | campus rebuilt from raw HDF5 (16 recordings, 250 Hz, 5.1 m); 10 s x 9 ch, 30 Hz, 0.1-1.2 Hz unit-free + moving-source features; Granada / CFOS / campus | AUC 0.51 / 0.46 / 0.50, mean 0.49 |
| ➖ | vehicle track A, per-site z (not selectable, shown for transparency) | label-blind robust z per site | mean 0.55 (campus 0.64) |
| ➖ | vehicle 4-site v1 features + CORAL (HGB) | removes the reversal (Xihua 0.07 -> 0.56) but was not picked by the nested rule | mean 0.54; selected 0.37 |
| ✅ | vehicle few-shot k=20/class (separate arm) | source + 20 labelled windows per class from half the new site's groups, scored on the other half | track A campus 0.89, CFOS 0.68, Granada 0.54 (mean 0.71) |
| ✅ | BJTU unseen days: v2+v3 features + self-training | 74 richer features, chosen on training days; confident pseudo-labels from the unseen days | acc 0.77 (v1 0.75; chance 0.19) |
| ❌ | BJTU per-day z (negative control) | each day z-scored on its own windows | acc 0.32 (days hold 1-4 classes) |
| ✅ | BJTU few-shot k=20/class | shots and scored windows from different recordings of held-out days | acc 0.86 |
| ➖ | campus event type, long-window + cell features | 10 s x 21 ch at 250 Hz incl. apparent speed (m/s) | macro recall 0.29 vs majority 0.25 (v1 0.23); accuracy 0.36 vs always-car 0.37 |
| ➖ | exploratory (after results): track A sign-agreement filter | keep features pointing the same way at both training sites | mean AUC 0.54 |

- **Verdict (Dec 09):** 0.80 is NOT reached on any unseen site honestly. Within-site the new features work (campus
  0.90, CFOS 0.77, Granada 0.65), but the sites differ in what "not vehicle" is, in units and in preprocessing (CFOS
  is low-passed at ~1 Hz by its publishers). Needed: the same labelling at every site (vehicle vs same-road quiet),
  raw strain data with known spacing, 5-8 sites with both classes every day, or per-site calibration with ~20
  labelled windows per class.

## KGS Kansas wells (rock type) — follow-up: area hold-out, depth bands, context, FORCE

Settings fixed before scoring (modules/fluid/kgs.py FOLLOW-UP block). Area hold-out = GroupKFold(5) on 30 blocks of 0.5° lat × 0.5° lon. Pre-registered headline: v6_full, area hold-out, 3-class, mean per-well balanced accuracy. Hidden = mean per-well / pooled balanced accuracy; the within-500-ft-depth-band score is in the notes below each entry. probe_depth_only is a diagnostic, not a candidate.

| | Experiment | What was tried | Open test | Hidden (honest) | Verified |
|---|---|---|---|---|---|
| 📍 | core check: baseline: gamma cutoff [3-class, 11 core wells] | baseline: gamma cutoff on Dubois et al. core facies (Council Grove), leave-one-well-out | — / — | 0.5250 / 53.7% | yes |
| 📍 | core check: baseline: textbook rule (GR + PE / neutron-density) [3-class, 11 core wells] | baseline: textbook rule (GR + PE / neutron-density) on Dubois et al. core facies (Council Grove), leave-one-well-out | — / — | 0.5010 / 50.4% | yes |
| ✅ | core check: v1: HGB all curves [3-class, 11 core wells] | v1: HGB all curves on Dubois et al. core facies (Council Grove), leave-one-well-out | — / — | 0.6670 / 66.9% | yes |
| 📍 | gr_cutoff [3class, area hold-out] | gr_cutoff; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.5110 / 56.6% | yes |
| 📍 | gr_cutoff_wellnorm [3class, area hold-out] | gr_cutoff_wellnorm; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.5210 / 56.3% | yes |
| 📍 | physics_rule [3class, area hold-out] | physics_rule; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.5520 / 56.5% | yes |
| ✅ | v1_hgb_all [3class, area hold-out] | v1_hgb_all; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.6180 / 66.7% | yes |
| ✅ | v2_hgb_wellnorm_gr [3class, area hold-out] | v2_hgb_wellnorm_gr; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.6350 / 68.4% | yes |
| ✅ | v3_context [3class, area hold-out] | v3_context; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.6770 / 71.8% | yes |
| ✅ | v4_context_force [3class, area hold-out] | v4_context_force; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.6540 / 66.8% | yes |
| ✅ | v5_context_wellclass [3class, area hold-out] | v5_context_wellclass; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.6600 / 69.0% | yes |
| ✅ | v6_full [3class, area hold-out] | v6_full; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.6620 / 68.0% | yes |
| ❌ | probe_depth_only [3class, area hold-out] (diagnostic) | probe_depth_only; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.4850 / 60.3% |  |
| 📍 | gr_cutoff [shale_vs_non, area hold-out] | gr_cutoff; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.7840 / 79.4% | yes |
| 📍 | gr_cutoff_wellnorm [shale_vs_non, area hold-out] | gr_cutoff_wellnorm; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.7880 / 79.8% | yes |
| 📍 | physics_rule [shale_vs_non, area hold-out] | physics_rule; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.7840 / 79.4% | yes |
| ➖ | v1_hgb_all [shale_vs_non, area hold-out] | v1_hgb_all; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.7890 / 80.8% | yes |
| ➖ | v2_hgb_wellnorm_gr [shale_vs_non, area hold-out] | v2_hgb_wellnorm_gr; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.7930 / 81.1% | yes |
| ✅ | v3_context [shale_vs_non, area hold-out] | v3_context; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.8240 / 83.0% | yes |
| ✅ | v4_context_force [shale_vs_non, area hold-out] | v4_context_force; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.8090 / 81.1% | yes |
| ✅ | v5_context_wellclass [shale_vs_non, area hold-out] | v5_context_wellclass; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.8090 / 81.5% | yes |
| ✅ | v6_full [shale_vs_non, area hold-out] | v6_full; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.8050 / 80.9% | yes |
| ❌ | probe_depth_only [shale_vs_non, area hold-out] (diagnostic) | probe_depth_only; area hold-out (30 groups, 5 folds); log curves only | — / — | 0.6090 / 68.2% |  |
| 📍 | gr_cutoff [3class, well hold-out] | gr_cutoff; well hold-out (263 groups, 5 folds); log curves only | — / — | 0.5130 / 56.6% | yes |
| ✅ | v3_context [3class, well hold-out] | v3_context; well hold-out (263 groups, 5 folds); log curves only | — / — | 0.7200 / 76.4% | yes |
| ✅ | v4_context_force [3class, well hold-out] | v4_context_force; well hold-out (263 groups, 5 folds); log curves only | — / — | 0.6770 / 69.4% | yes |
| ✅ | v5_context_wellclass [3class, well hold-out] | v5_context_wellclass; well hold-out (263 groups, 5 folds); log curves only | — / — | 0.6930 / 72.0% | yes |
| ✅ | v6_full [3class, well hold-out] | v6_full; well hold-out (263 groups, 5 folds); log curves only | — / — | 0.6880 / 70.7% | yes |
| ✅ | probe_depth_only [3class, well hold-out] (diagnostic) | probe_depth_only; well hold-out (263 groups, 5 folds); log curves only | — / — | 0.5830 / 67.0% |  |
| 📍 | gr_cutoff [shale_vs_non, well hold-out] | gr_cutoff; well hold-out (263 groups, 5 folds); log curves only | — / — | 0.7840 / 79.4% | yes |
| ✅ | v3_context [shale_vs_non, well hold-out] | v3_context; well hold-out (263 groups, 5 folds); log curves only | — / — | 0.8390 / 84.3% | yes |
| ✅ | v4_context_force [shale_vs_non, well hold-out] | v4_context_force; well hold-out (263 groups, 5 folds); log curves only | — / — | 0.8220 / 82.4% | yes |
| ✅ | v5_context_wellclass [shale_vs_non, well hold-out] | v5_context_wellclass; well hold-out (263 groups, 5 folds); log curves only | — / — | 0.8280 / 83.3% | yes |
| ✅ | v6_full [shale_vs_non, well hold-out] | v6_full; well hold-out (263 groups, 5 folds); log curves only | — / — | 0.8220 / 82.8% | yes |
| ❌ | probe_depth_only [shale_vs_non, well hold-out] (diagnostic) | probe_depth_only; well hold-out (263 groups, 5 folds); log curves only | — / — | 0.6260 / 70.9% |  |
| 📍 | gr_cutoff [3-class, core wells, leave-one-well-out] | gr_cutoff; core wells, leave-one-well-out | — / — | 0.5290 / 54.3% | yes |
| 📍 | gr_cutoff_wellnorm [3-class, core wells, leave-one-well-out] | gr_cutoff_wellnorm; core wells, leave-one-well-out | — / — | 0.5290 / 53.4% | yes |
| 📍 | physics_rule [3-class, core wells, leave-one-well-out] | physics_rule; core wells, leave-one-well-out | — / — | 0.5010 / 50.4% | yes |
| ✅ | v1_hgb_all [3-class, core wells, leave-one-well-out] | v1_hgb_all; core wells, leave-one-well-out | — / — | 0.6720 / 67.6% | yes |
| ✅ | v2_hgb_wellnorm_gr [3-class, core wells, leave-one-well-out] | v2_hgb_wellnorm_gr; core wells, leave-one-well-out | — / — | 0.6820 / 68.4% | yes |
| ✅ | v3_context [3-class, core wells, leave-one-well-out] | v3_context; core wells, leave-one-well-out | — / — | 0.7240 / 73.0% | yes |
| ✅ | v4_context_force [3-class, core wells, leave-one-well-out] | v4_context_force; core wells, leave-one-well-out | — / — | 0.7030 / 69.7% | yes |
| ✅ | v5_context_wellclass [3-class, core wells, leave-one-well-out] | v5_context_wellclass; core wells, leave-one-well-out | — / — | 0.7060 / 71.8% | yes |
| ✅ | v6_full [3-class, core wells, leave-one-well-out] | v6_full; core wells, leave-one-well-out | — / — | 0.6120 / 61.4% | yes |
| ❌ | probe_depth_only [3-class, core wells, leave-one-well-out] | probe_depth_only; core wells, leave-one-well-out | — / — | 0.3050 / 30.8% | yes |
| 📍 | gr_cutoff [3-class, train on Kansas proxy, test on core wells] | gr_cutoff; train on Kansas proxy, test on core wells | — / — | 0.3930 / 39.4% | yes |
| 📍 | physics_rule [3-class, train on Kansas proxy, test on core wells] | physics_rule; train on Kansas proxy, test on core wells | — / — | 0.5160 / 52.3% | yes |
| ✅ | v1_hgb_all [3-class, train on Kansas proxy, test on core wells] | v1_hgb_all; train on Kansas proxy, test on core wells | — / — | 0.5160 / 51.6% | yes |
| ✅ | v3_context [3-class, train on Kansas proxy, test on core wells] | v3_context; train on Kansas proxy, test on core wells | — / — | 0.4860 / 51.0% | yes |
| ✅ | v6_full [3-class, train on Kansas proxy, test on core wells] | v6_full; train on Kansas proxy, test on core wells | — / — | 0.4720 / 49.7% | yes |

- **core check: baseline: gamma cutoff [3-class, 11 core wells]** (Dec 09 02:12 UTC): pooled 0.537, mean per-well 0.525
- **core check: baseline: textbook rule (GR + PE / neutron-density) [3-class, 11 core wells]** (Dec 09 02:12 UTC): pooled 0.504, mean per-well 0.501
- **core check: v1: HGB all curves [3-class, 11 core wells]** (Dec 09 02:12 UTC): pooled 0.669, mean per-well 0.667
- **gr_cutoff [3class, area hold-out]** (Dec 09 03:22 UTC): per-well 0.511, pooled 0.566, within 500-ft depth bands 0.531 (gamma cutoff: 0.511, 0.566, 0.531)
- **gr_cutoff_wellnorm [3class, area hold-out]** (Dec 09 03:22 UTC): per-well 0.521, pooled 0.563, within 500-ft depth bands 0.541 (gamma cutoff: 0.511, 0.566, 0.531)
- **physics_rule [3class, area hold-out]** (Dec 09 03:22 UTC): per-well 0.552, pooled 0.565, within 500-ft depth bands 0.565 (gamma cutoff: 0.511, 0.566, 0.531)
- **v1_hgb_all [3class, area hold-out]** (Dec 09 03:22 UTC): per-well 0.618, pooled 0.667, within 500-ft depth bands 0.554 (gamma cutoff: 0.511, 0.566, 0.531)
- **v2_hgb_wellnorm_gr [3class, area hold-out]** (Dec 09 03:22 UTC): per-well 0.635, pooled 0.684, within 500-ft depth bands 0.617 (gamma cutoff: 0.511, 0.566, 0.531)
- **v3_context [3class, area hold-out]** (Dec 09 03:22 UTC): per-well 0.677, pooled 0.718, within 500-ft depth bands 0.639 (gamma cutoff: 0.511, 0.566, 0.531)
- **v4_context_force [3class, area hold-out]** (Dec 09 03:22 UTC): per-well 0.654, pooled 0.668, within 500-ft depth bands 0.578 (gamma cutoff: 0.511, 0.566, 0.531)
- **v5_context_wellclass [3class, area hold-out]** (Dec 09 03:22 UTC): per-well 0.66, pooled 0.69, within 500-ft depth bands 0.616 (gamma cutoff: 0.511, 0.566, 0.531)
- **v6_full [3class, area hold-out]** (Dec 09 03:22 UTC): per-well 0.662, pooled 0.68, within 500-ft depth bands 0.596 (gamma cutoff: 0.511, 0.566, 0.531)
- **probe_depth_only [3class, area hold-out] (diagnostic)** (Dec 09 03:22 UTC): per-well 0.485, pooled 0.603, within 500-ft depth bands 0.315 (gamma cutoff: 0.511, 0.566, 0.531)
- **gr_cutoff [shale_vs_non, area hold-out]** (Dec 09 03:22 UTC): per-well 0.784, pooled 0.794, within 500-ft depth bands 0.764 (gamma cutoff: 0.784, 0.794, 0.764)
- **gr_cutoff_wellnorm [shale_vs_non, area hold-out]** (Dec 09 03:22 UTC): per-well 0.788, pooled 0.798, within 500-ft depth bands 0.771 (gamma cutoff: 0.784, 0.794, 0.764)
- **physics_rule [shale_vs_non, area hold-out]** (Dec 09 03:22 UTC): per-well 0.784, pooled 0.794, within 500-ft depth bands 0.764 (gamma cutoff: 0.784, 0.794, 0.764)
- **v1_hgb_all [shale_vs_non, area hold-out]** (Dec 09 03:22 UTC): per-well 0.789, pooled 0.808, within 500-ft depth bands 0.756 (gamma cutoff: 0.784, 0.794, 0.764)
- **v2_hgb_wellnorm_gr [shale_vs_non, area hold-out]** (Dec 09 03:22 UTC): per-well 0.793, pooled 0.811, within 500-ft depth bands 0.767 (gamma cutoff: 0.784, 0.794, 0.764)
- **v3_context [shale_vs_non, area hold-out]** (Dec 09 03:22 UTC): per-well 0.824, pooled 0.83, within 500-ft depth bands 0.789 (gamma cutoff: 0.784, 0.794, 0.764)
- **v4_context_force [shale_vs_non, area hold-out]** (Dec 09 03:22 UTC): per-well 0.809, pooled 0.811, within 500-ft depth bands 0.78 (gamma cutoff: 0.784, 0.794, 0.764)
- **v5_context_wellclass [shale_vs_non, area hold-out]** (Dec 09 03:22 UTC): per-well 0.809, pooled 0.815, within 500-ft depth bands 0.782 (gamma cutoff: 0.784, 0.794, 0.764)
- **v6_full [shale_vs_non, area hold-out]** (Dec 09 03:22 UTC): per-well 0.805, pooled 0.809, within 500-ft depth bands 0.778 (gamma cutoff: 0.784, 0.794, 0.764)
- **probe_depth_only [shale_vs_non, area hold-out] (diagnostic)** (Dec 09 03:22 UTC): per-well 0.609, pooled 0.682, within 500-ft depth bands 0.496 (gamma cutoff: 0.784, 0.794, 0.764)
- **gr_cutoff [3class, well hold-out]** (Dec 09 03:22 UTC): per-well 0.513, pooled 0.566, within 500-ft depth bands 0.53 (gamma cutoff: 0.513, 0.566, 0.53)
- **v3_context [3class, well hold-out]** (Dec 09 03:22 UTC): per-well 0.72, pooled 0.764, within 500-ft depth bands 0.693 (gamma cutoff: 0.513, 0.566, 0.53)
- **v4_context_force [3class, well hold-out]** (Dec 09 03:22 UTC): per-well 0.677, pooled 0.694, within 500-ft depth bands 0.606 (gamma cutoff: 0.513, 0.566, 0.53)
- **v5_context_wellclass [3class, well hold-out]** (Dec 09 03:22 UTC): per-well 0.693, pooled 0.72, within 500-ft depth bands 0.659 (gamma cutoff: 0.513, 0.566, 0.53)
- **v6_full [3class, well hold-out]** (Dec 09 03:22 UTC): per-well 0.688, pooled 0.707, within 500-ft depth bands 0.637 (gamma cutoff: 0.513, 0.566, 0.53)
- **probe_depth_only [3class, well hold-out] (diagnostic)** (Dec 09 03:22 UTC): per-well 0.583, pooled 0.67, within 500-ft depth bands 0.403 (gamma cutoff: 0.513, 0.566, 0.53)
- **gr_cutoff [shale_vs_non, well hold-out]** (Dec 09 03:22 UTC): per-well 0.784, pooled 0.794, within 500-ft depth bands 0.764 (gamma cutoff: 0.784, 0.794, 0.764)
- **v3_context [shale_vs_non, well hold-out]** (Dec 09 03:22 UTC): per-well 0.839, pooled 0.843, within 500-ft depth bands 0.797 (gamma cutoff: 0.784, 0.794, 0.764)
- **v4_context_force [shale_vs_non, well hold-out]** (Dec 09 03:22 UTC): per-well 0.822, pooled 0.824, within 500-ft depth bands 0.788 (gamma cutoff: 0.784, 0.794, 0.764)
- **v5_context_wellclass [shale_vs_non, well hold-out]** (Dec 09 03:22 UTC): per-well 0.828, pooled 0.833, within 500-ft depth bands 0.799 (gamma cutoff: 0.784, 0.794, 0.764)
- **v6_full [shale_vs_non, well hold-out]** (Dec 09 03:22 UTC): per-well 0.822, pooled 0.828, within 500-ft depth bands 0.796 (gamma cutoff: 0.784, 0.794, 0.764)
- **probe_depth_only [shale_vs_non, well hold-out] (diagnostic)** (Dec 09 03:22 UTC): per-well 0.626, pooled 0.709, within 500-ft depth bands 0.523 (gamma cutoff: 0.784, 0.794, 0.764)
- **gr_cutoff [3-class, core wells, leave-one-well-out]** (Dec 09 03:22 UTC): per-well 0.529, pooled 0.543
- **gr_cutoff_wellnorm [3-class, core wells, leave-one-well-out]** (Dec 09 03:22 UTC): per-well 0.529, pooled 0.534
- **physics_rule [3-class, core wells, leave-one-well-out]** (Dec 09 03:22 UTC): per-well 0.501, pooled 0.504
- **v1_hgb_all [3-class, core wells, leave-one-well-out]** (Dec 09 03:22 UTC): per-well 0.672, pooled 0.676
- **v2_hgb_wellnorm_gr [3-class, core wells, leave-one-well-out]** (Dec 09 03:22 UTC): per-well 0.682, pooled 0.684
- **v3_context [3-class, core wells, leave-one-well-out]** (Dec 09 03:22 UTC): per-well 0.724, pooled 0.73
- **v4_context_force [3-class, core wells, leave-one-well-out]** (Dec 09 03:22 UTC): per-well 0.703, pooled 0.697
- **v5_context_wellclass [3-class, core wells, leave-one-well-out]** (Dec 09 03:22 UTC): per-well 0.706, pooled 0.718
- **v6_full [3-class, core wells, leave-one-well-out]** (Dec 09 03:22 UTC): per-well 0.612, pooled 0.614
- **probe_depth_only [3-class, core wells, leave-one-well-out]** (Dec 09 03:22 UTC): per-well 0.305, pooled 0.308
- **gr_cutoff [3-class, train on Kansas proxy, test on core wells]** (Dec 09 03:22 UTC): per-well 0.393, pooled 0.394
- **physics_rule [3-class, train on Kansas proxy, test on core wells]** (Dec 09 03:22 UTC): per-well 0.516, pooled 0.523
- **v1_hgb_all [3-class, train on Kansas proxy, test on core wells]** (Dec 09 03:22 UTC): per-well 0.516, pooled 0.516
- **v3_context [3-class, train on Kansas proxy, test on core wells]** (Dec 09 03:22 UTC): per-well 0.486, pooled 0.51
- **v6_full [3-class, train on Kansas proxy, test on core wells]** (Dec 09 03:22 UTC): per-well 0.472, pooled 0.497
- **Summary** : 3-class drops from 0.66 (well hold-out, v1) to 0.62 under area hold-out; log-context features (v3) bring it to 0.68 per well / 0.64 inside depth bands vs gamma cutoff 0.51 / 0.53. Adding FORCE North Sea wells and well×class weighting made things worse (v6 headline 0.66; v6 collapses on core shale). Training on the Kansas proxy and testing on the 11 core wells fails (3-class ≤0.52, sandstone recall ~0). 0.80 not reached.

## 2026-12-24 — Water: hydraulic conductivity from direct-push logs (Paradis/INRS, 8 holes)
- Data: Paradis et al. 2015 WRR auxiliary dataset (sent by D. Paradis, Dec 18). 280 depths, 8 holes, St-Lambert QC. Inputs: log sleeve stress, tip stress, dielectric, resistivity. Target: log10 horizontal K (m/s), range -6.2 to -3.9.
- Test: leave-one-hole-out, settings fixed before scoring (RF 300 trees, min leaf 5; no tuning).
- Results (MAE in log10 units / share within 0.5 log ≈ factor 3 / R2):
  - predict training mean: 0.54 / 45% / -0.22
  - tip stress only, linear: 0.56 / 45% / -0.33
  - 4 logs, linear: 0.48 / 57% / -0.06
  - 4 logs, random forest: 0.40 / 66% / 0.25
- Verdict: real but modest skill in unseen holes; beats the simple baselines. Small dataset (8 holes); not yet product-grade.

## 2026-12-24 — Fluid: rock type from logs scored on CORE-described lithology (KGS DPA + SEG, 17 wells)
- Data: KGS Digital Petroleum Atlas core pages (core_analysis_wells.xlsx, 146 wells). 24 carry text core lithofacies (Hugoton project); 12 of those also have log LAS (6 are SEG-contest holes, 6 are new: 4 Kansas, 2 Oklahoma Panhandle). Plus the 11 SEG 2016 core wells. Rejected: AGS SPE 006 McMurray "INTELLOG" lithology (comes from log analysis, so circular), 26 DPA wells with numeric codes that have no key, and handwritten KGS core-description PDFs.
- Labels: carbonate / sandstone-siltstone / marine siltstone-shale. DPA and SEG labels agree on 97% of shared depths.
- Protocol was fixed in code before scoring (modules/fluid/core_lith.py PROTOCOL block). Leave-one-well-out, HGB with the kgs.py settings (never tuned), compared with a gamma cutoff and chance (0.33).
- Round 1 headline (pre-registered): 12 DPA wells, depths as listed: **0.50** per-well balanced accuracy (gamma 0.48). After scoring, a label-blind GR-match check showed the depths were misaligned: the KGS "Corr" shift must be applied to raw LAS. The sensitivity arm that applies Corr scores 0.62 (gamma 0.49).
- Round 2 (protocol fixed before running): SEG 11 + 6 new wells with Corr applied. On the **6 new wells: 0.59** (gamma 0.48). All 17 wells: 0.65 (gamma 0.51). Adding the Kansas tops proxy to training: 0.52 (round 1 alignment).
- Post-hoc, not honest: clastic vs carbonate on the 6 new wells scores 0.82 (gamma 0.77).
- Verdict: 0.80 not reached for 3 classes. Marine shale recall is about 0.12: the class is rare (466 samples) and has the same GR as the nonmarine siltstone. Next step: digital logs for the 11 DPA core wells that only have raster logs, or the key to the 26 numeric-code wells.
- Notes: modules/fluid/CORE_LITH_NOTES.md · results: modules/fluid/results_core_lith.json

## 2026-12-25 — Leak + fibre: pretrained audio / time-series / image embeddings on new sites
- Idea: replace hand-made spectral features (which flip meaning between sites) with free pretrained embeddings: PANNs CNN14 and AST (AudioSet sound models), Chronos-Bolt (time-series model), ResNet-18 (ImageNet) on the DAS space-time patch. CPU only, open weights.
- Protocol fixed in code before any held-out score (commit ed86f6b). Same windows, splits and random draws as pipe_transfer.py and das_xsite_v2.py; the hand features re-run through the same code reproduce the old numbers exactly.
- Pipe leak, new network, zero-shot (mean AUC of HK / Dongguan / testbed / Sheffield): hand 0.49 → **PANNs 0.61** (pre-registered arm; HK 0.70, Dongguan 0.71, testbed 0.57, Sheffield 0.45); 0.64 with pooled scaling (HK 0.76, Dongguan 0.78). AST 0.47-0.52.
- Pipe few-shot k=20 per class (target only): hand 0.85 → **AST 0.86** (HK 0.77, Dongguan 0.89, testbed 0.86 / honest k=10 0.78, Sheffield 0.91 optimistic). AST prototype head: **HK 0.81** (old 0.72; upper bound, recorder confound).
- DAS vehicle, new city: zero-shot best 0.55 (Chronos = hand); k=20 best 0.72 (Chronos = hand; Granada stays ~0.55). Image and "play as audio" arms worse.
- BJTU event type, unseen days: PANNs **0.79** no labels / **0.80** with unlabelled scaling of the new days (old 0.77; no primary named between the two arms); k=20 target only **0.92** (old 0.86).
- Verdict: no new-site zero-shot row reaches 0.80. Real gains: pipe zero-shot off the coin flip (0.61), HK few-shot 0.81, BJTU 0.79-0.80 / 0.92. Next step: paired before/after-repair field recordings from several utilities to train a head on the PANNs/AST embeddings (the zero-shot lift is only on the two field networks).
- Notes: modules/leak/EMBED_XSITE_NOTES.md · results: modules/leak/results_embed_xsite.json · code: modules/leak/embed_xsite.py
