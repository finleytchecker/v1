# Fibre (DAS) models on sites and days they never saw: version 2 notes

Code: `modules/leak/das_xsite_v2.py` (evaluation) and `modules/leak/das_campus_lf.py` (rebuilds the Brno campus
recordings as long arrays). Results: `modules/leak/results_das_xsite_v2.json`. Run with `python -I`; the data are
only parsed, never executed.

**Short answer: no honest model reaches 0.80 on a site it has never seen.** The best result chosen fairly (the
choice made only on the training sites) averages **AUC 0.49** for "is a vehicle passing?" on an unseen site. The
best single setting reaches 0.55, but picking it after seeing the scores would be peeking. With **20 labelled
windows per class from the new site**, the Brno campus reaches **AUC 0.89**. Event type on unseen BJTU days goes
from 0.75 to **0.77** with no labels from those days, and to **0.86** with 20 labelled windows per class.

## How the test was kept honest

* All settings are in the `PREREG` block of the code. They were written before any held-out score was computed.
* One change was made before any score: the main frequency band moved from 1-13.5 Hz to 0.1-1.2 Hz. The reason was
  a spectrum check that used no labels: the Tel Aviv (CFOS) data were low-pass filtered at about 1 Hz by the people
  who published them, so 0.1-1.2 Hz is the only band all three sites share.
* There was one crash (a misnamed argument), which was fixed. The full run was then done once.
* Leave-one-site-out: the held-out site's labels are never used for training or for choosing settings. The
  "selected" score picks a model and adaptation arm using only the training sites (each training site is held out in
  turn), then scores that single pick on the held-out site.
* The few-shot arm is reported separately. In each of 20 draws the new site's groups (recordings, days or 10-minute
  blocks) are split into two halves. The labelled examples ("shots") come from one half and the score from the
  other, so no group that supplied a shot is scored.
* One extra test was added after the results were seen. It is marked **exploratory** below.

## 1. Why version 1 scored below chance (Xihua 0.07 means the predictions were reversed, not random)

Version 1 described each window by 16 numbers that do not depend on units or sample rate. Of those 16 features,
**6 favour vehicles at some sites and the opposite class at others** (centroid, slope, roll-off, two band shares,
envelope std). There are five reasons:

1. **The same feature measures different physics at each site.** Frequencies were expressed as fractions of the
   Nyquist frequency (half the sample rate). So the "lowest octave" band is 312-625 Hz at campus, 78-156 Hz at
   Xihua, 3.9-7.8 Hz at Granada and 0.47-0.94 Hz at CFOS.
2. **"Not vehicle" means something different at each site.** At campus it is other activities (walking, fence,
   longboard and so on). At Granada it is pedestrians the publisher's detector picked up. At CFOS it is an empty
   road. At Xihua it is noise, hammering, rain or a fan. Compared with hammering, a car is the smoother,
   lower-frequency class. Compared with an empty road, it is the peakier class. So shape features change direction
   with the comparison class.
3. **The windows were cut differently.** Campus windows last 0.2 s and Xihua windows 0.5 s, so neither can show a
   vehicle passing in the 1-20 Hz band (the lowest frequency they can resolve is 5 Hz and 2 Hz). Granada windows
   are centred on detector-triggered peaks; CFOS windows were random.
4. **Units and sensing differ.** Granada records strain (nanostrain). Campus records raw OptaSense
   phase-like counts. CFOS was normalised by its authors and its units are unknown. Xihua records backscatter
   **intensity**, which does not respond linearly to strain.
5. **At Xihua, the vehicle label marks a recording session, not vehicles.** Compared with every other class there:

| Xihua class | files | mean level (counts) | typical row std | row-to-row jump / normal sample step | rows below 20,000 counts |
|---|---|---|---|---|---|
| car | 2 | 24,115 | 859 | 9.9 (rows are separate cuts) | 40% |
| noise | 16 | 29,416 | 38 | 0.79 (one continuous record) | 0% |
| hammer | 22 | 29,362 | 64 | 0.75 (continuous) | 0% |
| rain / fan | 1 / 1 | 29,272 / 28,181 | 221 / 529 | 6.1 / 8.9 | 0% |

   The car rows come from a separate acquisition, with a different operating point and separate snippets. Within
   Xihua, loudness alone separates them (version 1: AUC 0.97). The other three sites learn roughly "vehicle =
   relatively higher-frequency than pedestrians or an empty road". Xihua's car session is the low-level,
   large-swing, low-frequency one, so the rule flips there and the AUC is 0.07.

## 2. Vehicle detection: leave-one-site-out AUC

Track A is a new, physically matched cut. Campus was rebuilt from the raw HDF5 files: all 16 recordings were
streamed (about 30 GB) and stored as 250 Hz arrays with 5.1 m channels. Every example at every site is now a
**10 s x 9-channel patch at 30 Hz** with channels of about 10 m (CFOS spacing is not published). Each patch is
re-centred on its own energy peak without using labels. Features do not depend on units or signal polarity: band
shares and slope in 0.1-1.2 Hz, envelope peak-to-median, onset rise, kurtosis, and moving-source cues. The
moving-source cues are the R² of envelope-peak time against channel, slant-stack gain, whether the lag sign agrees
between neighbouring channels, coherence between neighbouring channels, the share of f-k energy away from zero
wavenumber, and spatial extent and contrast. Xihua cannot enter Track A because it has one channel and 0.5-s rows.

| site | v1 (old) | Track A zero-shot (raw) | Track A per-site z | CORAL | self-train | **selected (honest)** | few-shot k=5 / 10 / 20 (source + shots) | target-only k=20 | within-site CV (ceiling) |
|---|---|---|---|---|---|---|---|---|---|
| campus (Brno) | 0.43 | 0.51 | 0.64 | 0.56 | 0.64 | **0.51** | 0.88 / 0.88 / **0.89** | 0.87 | 0.90 |
| Granada | 0.39 | 0.46 | 0.49 | 0.49 | 0.49 | **0.46** | 0.52 / 0.53 / 0.54 | 0.57 | 0.65 |
| CFOS Tel Aviv | 0.60 | 0.35 | 0.51 | 0.50 | 0.51 | **0.50** | 0.59 / 0.63 / 0.68 | 0.72 | 0.77 |
| **mean** | 0.37 (4 sites) | 0.44 | 0.55 | 0.52 | 0.55 | **0.49** | 0.66 / 0.68 / **0.71** | 0.72 | 0.77 |

The table uses logistic regression. Gradient boosting with CORAL averaged 0.53 and was picked for CFOS. The
"selected" column picked logistic/raw for campus and Granada because it led on the training sites, but it did not
carry over to the held-out site. The adaptation columns are shown for transparency; reading off the best one is
not an honest score.

**Exploratory (added after the results were seen):** for each held-out site, keep only the features whose single
AUC points the same way at both training sites. This gives AUC campus 0.65, Granada 0.51, CFOS 0.47 (mean 0.54).
It is not better.

**The original four-site set with the new adaptation arms** (v1 generic features): zero-shot 0.34-0.38. Gradient
boosting with CORAL is the one arm that removes the reversal (campus 0.56, Granada 0.50, CFOS 0.53, Xihua 0.56;
mean 0.54). The honest "selected" score is still 0.37, because CORAL did not lead on the training sites. Few-shot
k=20 gives mean 0.68: Xihua 0.99 (its session fingerprint, learned from shots), CFOS 0.64, Granada 0.63, campus
0.44 (0.2-s snippets cannot show a car). The high-rate snippet pair (campus 0.2 s and Xihua 0.5 s at 5 kHz) is
reversed zero-shot (mean AUC 0.28) and reaches 0.69-0.73 only with shots.

**Secondary pair, campus and Granada in 1-13.5 Hz:** about 0.50 both ways. Few-shot k=20 reaches 0.61.

### What the numbers say

* **The new features do capture vehicles within a site.** Campus rises from 0.47 (v1) to 0.90 under within-site
  grouped CV, and CFOS from 0.71 to 0.77. The cues that point the same way at all three sites are the
  moving-source ones: moveout R² is 0.61, 0.54 and 0.58; slant-stack gain is 0.88, 0.53 and 0.58; spatial contrast
  points the same way at all three.
* **The cues are too weak and too site-specific to transfer.** Granada's comparison is vehicle against pedestrian,
  both triggered by the publisher's detector. At 0.1-1.2 Hz they look almost the same (every feature's AUC is
  0.43-0.64), and within Granada the best result is only 0.65 (0.79 in 1-13.5 Hz). Six of 19 Track A features
  still change direction between sites, for the reason given in section 1, point 2 (different comparison classes).
* **Per-site standardisation helps more than anything else** (mean 0.44 to 0.55, campus 0.51 to 0.64). CORAL and
  self-training add nothing on top.
* **A few labelled windows from the new site help a lot where the signal exists** (campus 0.89). Where the site's
  own within-site ceiling is low (Granada 0.65), they cannot help much.

## 3. Event type

| test | v1 | v2 zero-shot (honest pick) | v2 + self-training (unlabelled) | per-day z (control expected to hurt) | few-shot k=5 / 10 / 20 | chance |
|---|---|---|---|---|---|---|
| BJTU, unseen days (accuracy) | 0.75 | 0.76 | **0.77** | 0.32 | 0.83 / 0.84 / **0.86** (0.76 zero-shot on the same windows) | 0.19 |

* BJTU now uses 74 richer features (v3): finer bands, the spatial profile, the envelope modulation spectrum and
  coherence across positions. In each fold the feature set was picked on the training days only: v2+v3, v2+v3, v3.
* **Per-day standardisation is the wrong tool for BJTU.** Each recording day holds only 1-4 of the 6 classes, so
  standardising per day strips out class information. It scored 0.32, as predicted before the run.
* The few-shot shots and the scored windows come from different recordings of the held-out days.

| test | macro recall | accuracy | majority-class baseline |
|---|---|---|---|
| Campus, unseen recordings, v1 (0.2-s cells, all cells) | 0.19 (no level) / 0.23 | 0.22 / 0.29 | 0.03 / 0.05 |
| Campus, v2 subset (2,390 cells inside the streamed part): cell features | 0.16 | 0.19 | 0.25 / 0.37 |
| Campus, v2 subset: long-window (10 s x 21 ch, 250 Hz, speed in m/s) | 0.28 | 0.35 | 0.25 / 0.37 |
| Campus, v2 subset: both (pre-registered main setting) | **0.29** | 0.36 | 0.25 / 0.37 |

Long windows help: car recall goes from 0.29 to 0.48 and fence from 0.22 to 0.64. Longboard and walk are still
not recognised in unseen recordings. Accuracy (0.36) does **not** beat always answering "car" (0.37), because car is
the commonest test class. Macro recall, the fair measure here, is 0.29 against 0.25.

## 4. What it would take to reach 0.80 honestly

1. **The same thing labelled at every site.** Use one positive (a vehicle on the road near the fibre) and one
   negative (same fibre and same hours, nobody near), labelled the same way, for example from video or
   traffic-counter timestamps as at CFOS. Today each site's negative class is a different object. That alone
   reverses features.
2. **Raw, documented data with a known channel spacing and gauge length**, in strain or strain-rate units, and no
   publisher low-pass. CFOS's 1 Hz low-pass and unknown spacing remove both the 1-20 Hz band and real speeds
   (m/s). With known spacing, apparent speed (5-40 m/s) becomes an invariant across sites. At campus it already
   comes out at about 18 m/s for cars.
3. **At least 5-8 sites, several recording days each, both classes on every day.** With 3 sites,
   leave-one-site-out trains on 2 and one odd site dominates. Granada has cars on only 4 of 14 days; campus has
   one car "session" per recording. Xihua must be re-cut as continuous multi-second records with cars and no-car
   from the **same** session.
4. **Self-supervised pre-training** on unlabelled DAS from many deployments (NTNU Svalbard, FORGE, GFZ, the fin-whale
   sets). It was not attempted here; this repo has no deep-learning stack. It may help with domain shift but cannot
   fix point 1.
5. **In practice, calibrate each new site.** 20 labelled windows per class took campus from 0.51-0.64 to 0.89.
   That is a 10-minute labelling job when installing a new fibre, and the honest way to get 0.8+ today wherever the
   site's own data support it.
