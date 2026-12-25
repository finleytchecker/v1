# Pretrained "listening" models as the feature extractor for new sites: notes

Code: `modules/leak/embed_xsite.py`. Numbers: `modules/leak/results_embed_xsite.json`. Run with `python -I`.

## Short answer

**No honest zero-shot row on a new SITE reaches 0.80** (BJTU event type on unseen days of the same fibre touches 0.80; section 4). Pretrained embeddings are the first thing that moves pipe-leak
zero-shot off the coin flip: the AudioSet sound model PANNs CNN14 gives a mean AUC of **0.61** on a new water
network with the pre-registered arm (0.64 with the simpler pooled-scaling arm), against **0.46-0.49** for our hand
features on the same windows. Hong Kong and Dongguan reach 0.70-0.78 zero-shot. The two lab rigs (testbed,
Sheffield) stay near 0.5. For fibre (DAS) vehicle detection, nothing helps zero-shot (best 0.55, the same as hand
features).

With a short labelled calibration at the new site (k = 20 recordings per class), the AST sound model gives a mean
pipe AUC of **0.86** (hand features 0.85); it is better in Hong Kong (0.81 with the prototype head, 0.77 with a
logistic head, against 0.72-0.78) and on the testbed (0.86 against 0.84), and slightly worse in Dongguan
(0.89 against 0.94). DAS few-shot does not improve (Chronos 0.72 against hand 0.72; Granada still about 0.55).
BJTU event type on unseen days improves the most: 0.79 with no labels (0.80 with unlabelled scaling of the new
days; old 0.77) and **0.92** with 20 labelled examples per class (old 0.86).

## Models used (free, open weights, CPU only)

| name | what it is | trained on | input we gave it | size |
|---|---|---|---|---|
| PANNs CNN14 (16 kHz) | convolutional sound tagger | AudioSet (2 M YouTube clips, 527 sound classes) | 1-s clip at 16 kHz | 2048 numbers |
| AST | Audio Spectrogram Transformer | AudioSet | 1-s clip at 16 kHz; position embeddings cut to 9 time patches (no 10-s padding) | 768 |
| Chronos-Bolt-small | time-series forecasting transformer (Amazon) | many public time series + synthetic | each DAS channel, 300 samples | 512 per channel, mean + spread over 9 channels = 1024 |
| ResNet-18 | ImageNet image classifier | ImageNet photos | DAS 9-channel x 10-s patch drawn as an image | 512 |

Weights came from Hugging Face (PANNs as an ONNX export, AST and Chronos as safetensors) and download.pytorch.org
(ResNet, loaded with `weights_only=True`). The original PANNs file on Zenodo is an old-style Python pickle that can
run code when opened, so it was downloaded but **not** opened and was deleted. Weights live in
`data/features/pretrained/` (git-ignored).

Sanity checks before any score: PANNs and AST label white noise as "White noise / Static / Pink noise" and AST
labels a 1 kHz tone "Sine wave", so the models and our resampling work as intended.

## How the test was kept honest

* Every setting is in the `PROTOCOL` block of the code, committed (commit ed86f6b) **before** any held-out score
  with an embedding was computed.
* Same windows, same splits, same random draws as the hand-feature studies: the code reuses
  `pipe_transfer.py`'s table and few-shot draw code (seed = k) and `das_xsite_v2.py`'s `Sites` sub-sampling
  (seed 0) and few-shot draw code (seed 1), and BJTU's date folds and draws (seed 2). As a check the hand features
  were re-run through the same code and reproduced the published numbers exactly (pipe zero-shot 0.664 / 0.477 /
  0.448 / 0.375; pipe k=20 target-only 0.72 / 0.94 / 0.84 / 0.90; DAS zero-shot 0.51 / 0.46 / 0.35 and
  site-z 0.64 / 0.49 / 0.51; DAS k=20 0.89 / 0.54 / 0.68).
* Zero-shot = leave-one-site-out, logistic regression on the embeddings, nothing from the held-out site
  (arm A, "raw"); plus the per-site unsupervised standardisation arm (B1, "sitez"), which uses the new site's
  unlabelled windows only. For pipes, the embeddings were reduced to 256 numbers by PCA fitted on the data that
  arm is allowed to see.
* Few-shot = k labelled examples per class from the new site (pipes: k recordings; DAS: k windows), 20 random draws
  (BJTU: 30), scored on the rest of that site. Three heads: "combined" (other sites + the shots), "target only"
  (logistic regression on the shots alone) and "prototype" (average the shots of each class and call a new window
  by whichever average it is closer to, cosine similarity; this is how an installer would calibrate).
* Bugs fixed during the run, none after seeing a held-out score of the affected part: a row-alignment key that was
  not unique in Dongguan (now aligned row by row with an assertion), a detrend helper that only handled 2-D arrays,
  and a thread count (speed only).

## 1. Pipe leak on a new network (window ROC AUC; 0.5 = coin flip)

Sizes (windows / recordings): Hong Kong 1,614 / 140, Dongguan 1,000 / 658, testbed 2,440 / 122,
Sheffield 4,900 / 245, Vietnam 24 / 12 (shown in the JSON, not averaged).

### Zero-shot (no labels from the new site)

| features, arm | Hong Kong | Dongguan | testbed | Sheffield | mean of 4 |
|---|---|---|---|---|---|
| hand features, A (old headline) | 0.66 | 0.48 | 0.45 | 0.38 | 0.49 |
| hand features, B1 site standardisation | 0.73 | 0.43 | 0.41 | 0.28 | 0.46 |
| **PANNs, A** | 0.76 [0.69-0.82] | 0.78 [0.74-0.81] | 0.50 | 0.51 | **0.64** |
| **PANNs, B1 (pre-registered primary)** | 0.70 [0.63-0.77] | 0.71 [0.68-0.75] | 0.57 | 0.45 | **0.61** |
| AST, A | 0.55 | 0.48 | 0.50 | 0.56 | 0.52 |
| AST, B1 | 0.46 | 0.49 | 0.47 | 0.48 | 0.47 |

(95% bootstrap intervals over recordings in brackets.)

What it means: a general sound model trained on millions of everyday sounds does carry a "leak-like" direction that
partly survives between the two **field** networks (Hong Kong and Dongguan, both noise loggers / hydrophones on
real mains): 0.70-0.78 there, against 0.43-0.73 for hand features, and it no longer points **backwards** anywhere.
The lab rigs (testbed hydrophones in a PVC loop, Sheffield accelerometers on an MDPE loop) remain at chance:
their "no leak" class is quiet lab background, which no outside knowledge can map onto "no leak on a busy street".
AST, the stronger tagger on paper, does not transfer zero-shot at all. Still far from 0.80.

### Few-shot calibration at the new site (mean over 20 draws)

k = 20 recordings per class; testbed and Sheffield cannot keep the test away from the shots' test runs at k = 20
(flagged "optimistic" in the old notes too), so the honest testbed number is k = 10.

| features / head | Hong Kong | Dongguan | testbed k=20 (k=10) | Sheffield (optimistic) | mean of 4, k=20 |
|---|---|---|---|---|---|
| hand, target only (old headline) | 0.72 | 0.94 | 0.84 (0.76) | 0.90 | 0.85 |
| hand, prototype | 0.78 | 0.90 | 0.66 (0.60) | 0.84 | 0.80 |
| hand, combined | 0.73 | 0.91 | 0.77 (0.71) | 0.84 | 0.81 |
| PANNs, target only | 0.72 | 0.90 | 0.71 (0.63) | 0.91 | 0.81 |
| PANNs, prototype | 0.76 | 0.89 | 0.66 (0.59) | 0.87 | 0.80 |
| PANNs, combined | 0.77 | 0.88 | 0.70 (0.61) | 0.88 | 0.81 |
| **AST, target only** | 0.77 | 0.89 | **0.86 (0.78)** | 0.91 | **0.86** |
| **AST, prototype** | **0.81** | 0.85 | 0.68 (0.63) | 0.86 | 0.80 |
| AST, combined | 0.70 | 0.85 | 0.80 (0.72) | 0.89 | 0.81 |

k = 5 / 10 / 20 means of 4 (target only): hand 0.78 / 0.82 / 0.85; PANNs 0.78 / 0.79 / 0.81; AST 0.79 / 0.83 / 0.86.

What it means: with labels, the embeddings are about as good as the hand features, not clearly better. AST is the
best few-shot extractor by a hair (0.86 vs 0.85), and it is the first thing that lifts **Hong Kong** above 0.80
(0.81 with the prototype head; the Hong Kong recorder-rate confound from the old notes still applies, so treat this
as an upper bound). PANNs, the best zero-shot extractor, is worse than hand features once labels are available
(the AudioSet categories it compresses toward are not the ones that separate leaks inside one network).

## 2. DAS vehicle on a new city (window ROC AUC)

Track-A patches (10 s x 9 channels at 30 Hz, 0.1-1.2 Hz band). 600 vehicle + 600 not-vehicle windows per site;
groups: campus 16 recordings, Granada 14 days, CFOS 56 ten-minute blocks. Few-shot scored on about 530-620 windows
per draw.

| features | zero-shot raw (campus / Granada / CFOS / mean) | zero-shot site-z (primary) | k=20 target only (campus / Granada / CFOS / mean) | k=20 prototype mean | within-site CV ceiling |
|---|---|---|---|---|---|
| hand (old) | 0.51 / 0.46 / 0.35 / 0.44 | 0.64 / 0.49 / 0.51 / **0.55** | 0.87 / 0.57 / 0.72 / 0.72 (source+shots 0.89 / 0.54 / 0.68 / 0.71) | 0.70 | 0.90 / 0.65 / 0.77 |
| Chronos-Bolt per channel | 0.48 / 0.55 / 0.57 / 0.53 | 0.46 / 0.56 / 0.64 / **0.55** | 0.89 / 0.55 / 0.73 / **0.72** | 0.72 (campus 0.87, CFOS 0.77) | 0.86 / 0.58 / 0.76 |
| ResNet-18 on the space-time image | 0.41 / 0.51 / 0.38 / 0.43 | 0.43 / 0.51 / 0.49 / 0.48 | 0.68 / 0.54 / 0.72 / 0.65 | 0.64 | 0.76 / 0.57 / 0.72 |
| PANNs, channels played as audio | 0.46 / 0.48 / 0.46 / 0.47 | 0.41 / 0.52 / 0.42 / 0.45 | 0.51 / 0.53 / 0.65 / 0.56 | 0.56 | 0.49 / 0.53 / 0.67 |

What it means: none of the pretrained extractors finds a cross-city vehicle signature. Chronos matches the hand
features (it lifts CFOS zero-shot to 0.64 but drops campus to 0.46); the image and "play it as audio" tricks are
worse, even inside one site. This fits the old diagnosis: the three sites' "not vehicle" classes are different
things (pedestrians, an empty road, other campus activities) and the publishers' low-pass leaves only 0.1-1.2 Hz.
No feature extractor can fix mismatched labels. Granada stays at about 0.55 whatever is used, because inside
Granada itself the best possible score is only 0.57-0.65.

## 3. Few-shot head choice (the "installer" question)

The prototype head (average 20 examples of each class, compare) is within about 0.01-0.06 of logistic regression
on average, and it is the best or within 0.01 of the best head in Hong Kong (pipes) and CFOS (DAS) for every extractor. It is clearly worse on the
testbed (0.66-0.68 vs 0.84-0.86), where leak and no-leak each contain several distinct sub-types (leak types, flow
conditions, background noise) that a single average cannot represent. A practical installer recipe would use
logistic regression on the shots, with the prototype as a fallback when fewer than about 5 examples per class exist.

## 4. BJTU event type on unseen days (accuracy; chance 0.19)

15,418 one-second files (12 positions each), 6 classes, date-grouped 3-fold (the same folds as before: 7 test days
per fold, 4,760-5,561 files). PANNs CNN14 on the three positions around the loudest one (chosen without labels),
samples taken as 10 kHz (the rate is not stated with the files) and resampled to 16 kHz. Head: standardise, PCA to
256, multinomial logistic regression.

| features | unseen days, no labels | unseen days, unlabelled day-pool scaling | few-shot k=5 / 10 / 20 (training days + shots) | k=20 target only | k=20 prototype |
|---|---|---|---|---|---|
| hand v2/v3, gradient boosting (old) | 0.76 (self-training 0.77) | per-day z 0.32 (different arm) | 0.83 / 0.84 / 0.86 | - | - |
| **PANNs CNN14** | **0.79** | **0.80** | 0.84 / 0.86 / 0.88 | **0.92** (k=5: 0.84, k=10: 0.89) | 0.85 |

Macro recall: 0.79 / 0.80 (old 0.75). Hardest class: shake (recall 0.57-0.58); background, knock and water are
0.79-0.96. Few-shot shots and scored windows come from different recordings of the held-out days (30 draws).

Two caveats. (1) Both zero-shot arms were pre-registered but **no primary was named between them**, so the 0.80
is the better of two; the stricter "no use of the new days at all" score is 0.79. (2) BJTU is one fibre in one
place; "unseen days" is not "unseen site". Still, this is the clearest gain in the study: a general sound model,
never trained on fibre data, beats our hand-built event features on new days (0.79 vs 0.76) and, with 20 labelled
examples per class from those days, reaches 0.92 (old best 0.86).

The campus event-type row (0.29 macro recall) was **not** re-tested here: its long-window data are 250 Hz
21-channel arrays only for campus, and there is no second site to transfer from or to.

## Honest verdict

* **No new-SITE zero-shot row reaches 0.80.** The only label-free row at 0.80 is BJTU event type on unseen
  **days** of the same fibre: 0.80 with unlabelled day-pool scaling, 0.79 without (better of two pre-registered
  arms; old 0.77).
* Few-shot rows at or above 0.80: pipe mean 0.86 (AST, 20 labelled recordings per class; Dongguan, testbed k=20
  and Sheffield individually, the last two optimistic); Hong Kong 0.81 (AST prototype, an upper bound because of
  the recorder confound); campus DAS 0.89; BJTU unseen days 0.92 (PANNs, target only, k=20).
* Best zero-shot improvement: pipe leak, new network, 0.49 -> **0.61** (pre-registered PANNs B1; 0.64 with arm A).
  Real, but a 0.61 detector is not usable without calibration.
* DAS vehicle zero-shot stays at 0.55; DAS vehicle few-shot stays at 0.72.

## Single most useful next step

Fine-tune (or train a small head on top of) the PANNs/AST embeddings with **paired field data**: the same logger
at the same spot before and after a repair, from several utilities. The zero-shot lift is concentrated in the two
field networks, which says the pretrained models know what a real street sounds like; what is missing is
labelled field examples whose only difference is the leak. Lab rigs should be dropped from the training pool for
field deployment. For DAS, the bottleneck remains the labels (same positive and negative definition at every
site), not the feature extractor.
