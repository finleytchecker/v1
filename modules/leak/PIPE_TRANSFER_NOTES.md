# Pipe leaks on a network the model has never heard: transfer notes

Code: `modules/leak/pipe_transfer.py`. Numbers: `modules/leak/results_pipe_transfer.json`.
Data: the same 5 sources as `pipe_acoustic.py` (Hong Kong field, Dongguan training base, lab testbed hydrophones,
Sheffield lab accelerometers, Vietnam preview), 1-s windows at 4096 Hz, at most 20 per recording.

## Short answer

**0.80 on a new water network was not reached honestly. Without labels from the new site the detector is
still a coin flip (mean AUC about 0.46-0.55 over the four real-sized sources, whatever we tried).**
With a short labelled calibration at the new site (10-20 known leak and 10-20 known no-leak recordings), it
reaches 0.80-0.94 on three of four sources, but Hong Kong stays around 0.72, and part of the Sheffield and
testbed few-shot numbers are optimistic (see caveats).

The reason is not a missing trick. Inside each dataset leaks are easy to separate (0.77-0.97 grouped CV),
but **the features that separate them point in opposite directions at different sites**. Example
(post-hoc diagnostic, univariate AUC of a feature for leak vs no-leak, 0.5 = useless, below 0.5 = reversed):

| feature | Hong Kong | Dongguan | testbed | Sheffield |
|---|---|---|---|---|
| frame-to-frame unsteadiness (`stat_mean_std`) | 0.43 | 0.71 | 0.39 | 0.68 |
| spectral flux | 0.49 | 0.81 | 0.41 | 0.73 |
| spectral flatness | 0.69 | 0.19 | 0.56 | 0.56 |
| tilt (spectral slope) | 0.82 | 0.56 | 0.44 | 0.16 |
| site-relative loudness | 0.63 | 0.90 | 0.47 | 0.89 |

"Leaks are steady hiss" holds in Hong Kong and the testbed and is **reversed** in Dongguan and Sheffield
(there the no-leak recordings are the steadier ones: quiet lab background / quiet pipes). Out of 37 features,
only one (low-band flatness, 20-100 Hz) points the same way in all four sources, and only weakly (0.61-0.71).
No amount of normalisation can fix a feature whose meaning flips between datasets.

## What was tried (all settings fixed in `PROTOCOL` before any held-out score was computed)

Window-level ROC AUC on the held-out source (95% cluster-bootstrap CI over recordings in the JSON).
Headline = mean of the four sources with >= 100 windows; Vietnam (24 windows, 12 clips) is shown but is noise.

| arm | Hong Kong | Dongguan | testbed | Sheffield | mean 4 | Vietnam |
|---|---|---|---|---|---|---|
| previous v1 (`pipe_acoustic`, for reference) | 0.40 | 0.66 | 0.48 | 0.61 | 0.54 | 0.56 |
| **A zero-shot**, invariant features, logistic regression (primary) | 0.66 | 0.48 | 0.45 | 0.38 | **0.49** | 0.54 |
| A zero-shot, gradient boosting | 0.56 | 0.52 | 0.49 | 0.28 | 0.46 | 0.34 |
| **B1 unsupervised site standardisation**, LR (primary) | 0.73 | 0.43 | 0.41 | 0.28 | **0.46** | 0.38 |
| B1 site standardisation, gradient boosting | 0.57 | 0.69 | 0.50 | 0.43 | 0.55 | 0.70 |
| B2 = B1 + site-relative loudness, LR | 0.76 | 0.52 | 0.43 | 0.32 | 0.51 | 0.64 |
| B3 = B1 + CORAL, LR | 0.67 | 0.40 | 0.35 | 0.42 | 0.46 | 0.43 |

1. **Sensor-invariant features** (step 1): band cut to 20-1000 Hz (below every source's Nyquist), no absolute
   level, spectral shapes only (relative band energies, tilt/curvature, flatness overall and in 3 bands, low/high
   ratio), tonality (line prominence), stationarity (per-band frame-energy spread, transient fraction, peak over
   median, flux, frame-to-frame spectral correlation), per-window spectral whitening (each frame minus the
   window's median log-spectrum), kurtosis/crest, envelope modulation. Training sources equally weighted.
   Result: same coin flip as before.
2. **Unsupervised adaptation** (step 2) using only the new site's unlabelled audio: robust z-score per domain
   (source x sensor type), CORAL. This *does* remove most of the "which dataset is this" signal (source-ID AUC
   drops from 0.93-0.99 to 0.73-0.90) but leak detection does not improve, because of the direction flips above.
3. **Few-shot calibration** (step 3, SEPARATE arm, uses labels from the new site): see next section.
4. **Transfer matrix / sensor type** (step 4): no single train->test pair is reliably above 0.75 except into
   Hong Kong or Vietnam (vietnam->hongkong 0.75, hongkong->vietnam 0.72-0.77; Vietnam has 12 clips, ignore).
   Sheffield (accelerometers on a lab MDPE loop) transfers *backwards* to everything (0.16-0.46).
   Hydrophone-only leave-one-out: Hong Kong 0.79 (zero-shot) / 0.84 (site-standardised), but Dongguan 0.44 / 0.25
   and testbed 0.52 / 0.41. Noise-logger-only (HK <-> Dongguan): 0.51-0.59. So "same sensor type" alone is not
   enough either; the Hong Kong hydrophone number is also suspect (next point).

## Few-shot calibration (uses k labelled recordings per class from the new site; NOT zero-shot)

Mean AUC over 20 random draws, on the rest of that source. "combined" (pre-declared primary) = all other sources
+ the k shots (50/50 weight); "target only" = a model trained on the k shots alone (same unsupervised scaling).

| held-out | k=5 combined / target-only | k=10 | k=20 | test group-disjoint from shots? |
|---|---|---|---|---|
| Hong Kong | 0.71 / 0.72 | 0.70 / 0.70 | 0.73 / 0.72 | yes (all draws) |
| Dongguan | 0.78 / 0.90 | 0.84 / 0.91 | 0.91 / 0.94 | yes (all draws) |
| testbed | 0.62 / 0.66 | 0.71 / 0.76 | 0.77 / 0.84 | yes at k=5,10; **no** at k=20 |
| Sheffield | 0.73 / 0.85 | 0.83 / 0.89 | 0.84 / 0.90 | **no** (only 8 test folders; 15% of k=5 draws) |
| Vietnam | n/a (only 4 no-leak clips) | | | |

* The other sources' data do **not** help: "target only" is equal or better than "combined" everywhere. The
  model learned elsewhere actively pulls the wrong way (zero-shot on the same test sets: 0.26-0.44 except HK).
* Where shots and test are not group-disjoint (Sheffield, testbed k=20), the test contains other sensors /
  runs of the same leak test as the shots, so those numbers are optimistic.
* Honest few-shot headline with k=20 (k=10 for testbed, where k=20 could not be kept group-disjoint):
  Hong Kong 0.72, Dongguan 0.94, testbed 0.76, Sheffield 0.90 (optimistic).

## Same-city robustness

Grouped CV inside each source with the new features (LR / boosting): Hong Kong 0.77 / 0.75, Dongguan 0.96 / 0.97,
testbed 0.81 / 0.93, Sheffield 0.93 / 0.91. So the within-site results survive the stricter, level-free,
20-1000 Hz feature set (they were 0.82 / 0.98 / 0.97 / 0.93 with v1).

Shortcut checks:
* **Hong Kong hydrophones still carry the recorder fingerprint**: the new features predict the file's original
  sample rate (4096 vs 8192 Hz) with AUC 1.00 even though only 20-1000 Hz is used. Leak files there are mostly
  4096 Hz and no-leak files all 8192 Hz, and they come from different campaigns. With the rate held fixed
  (8192-Hz files only) leak vs no-leak drops to 0.65. Treat every Hong Kong hydrophone number as an upper bound.
* Sample rate, duration and channel count: features are per 1-s window, windows capped at 20 per recording, stereo
  averaged to mono, file names only used for grouping. Dongguan no-leak recordings have more 1-s pieces than leak
  ones; this only affects recording-level averaging, not window AUC.

## Post-hoc (NOT honest, designed after seeing the results)

* Nested sign-consistent feature selection (keep features whose direction agrees in the 3 training sources):
  Hong Kong 0.72, Dongguan 0.36, testbed 0.49, Sheffield 0.64, mean 0.55. Still fails.
* Site-relative loudness alone would score 0.63 / 0.90 / 0.47 / 0.89 (mean 0.72), but its direction is not
  stable (testbed: leak is not louder) and the threshold still needs per-site calibration. Not a usable claim.

## What would get to 0.80 on a new network

1. **Per-sensor-type, per-deployment calibration is required.** Budget at install: 10-20 recordings of a known
   leak (or a simulated one: an opened hydrant/service valve on the same main) and 10-20 known no-leak recordings,
   each >= 10 s, at the sensor model actually deployed. That is about 5-10 labelled minutes per sensor type per
   site, and gave 0.84-0.94 on Dongguan/Sheffield/testbed here (Hong Kong excepted).
2. **For true zero-shot**, the training set must contain the same sensor model (and mounting: hydrophone in the
   water vs accelerometer on the pipe wall vs ground microphone) at several different *field* networks, with
   leak and no-leak recorded by the same device at the same location (before/after repair), so that labels are
   not confounded with campaign, recorder or sample rate. A sensible minimum: >= 5 networks x >= 30 paired
   leak/no-leak locations each, same device. The public sets here are one network each, with four different
   sensor types, two of them lab rigs; that cannot teach a sensor-independent rule.
3. Fix the recorder confound: same recorder settings (sample rate, gain, anti-alias filter) for leak and no-leak.

## Caveats

* Class balance is far from deployment (testbed 79% and Sheffield 82% leak windows); per-site standardisation
  would behave differently on a real network where leaks are rare (probably better, since the reference would be
  "normal pipe").
* Vietnam has 24 windows: every Vietnam number has a CI spanning ~0.1-0.95.
* Sheffield has only 8 test folders, so its few-shot test cannot be kept away from the calibration folders.
