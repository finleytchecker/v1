# HFTS-2 fibre: where is fluid flowing along the well? (v2 notes)

Code: `modules/leak/hfts2_flow_v2.py` (run `python -m modules.leak.hfts2_flow_v2`).
Results: `modules/leak/results_hfts2_flow_v2.json`. v1 (`hfts2_flow.py`, `results_hfts2_flow.json`) is unchanged.

## The question and how it is scored (unchanged from v1)
- Each frac stage pumps fluid out through 5 to 10 perforation clusters. Their depths (ft below the kelly bushing,
  "ftKB") come from the completion design, in `Summary-stageN.csv`. These are the "flowing spots".
- For each stage the method picks as many fibre channels as there are clusters (k). A cluster is "found" if a pick
  is within 10 ft of it.
- **Recall** = share of clusters found, averaged over stages. This is v1's 0.70.
- **Precision** = share of picks that land within 10 ft of a cluster. Because the method always makes exactly k picks,
  it can't raise recall by guessing more spots. Pooled (count-weighted) versions are in the JSON too.
- All 50 stages pass v1's filter (at least 3 flow blocks and 5 channels). The **honest split** is the same as the
  flow-detection test. I picked the v2 settings on the 39 earlier "dev" stages. The 11 last stages (B3H 20-25,
  B4H 21-26, 101 clusters) were then scored once.

## What was wrong with v1, and what changed
1. **Depth datum bug (the main gain).** v1 took each channel's depth from the `Depth (ft)` column of
   `TimeDepthAmpitude*.csv`. The cluster depths are in ftKB. The vendor's channel table
   (`AllChannelsCalculationsOverDepth.csv`, column `Depth (ftKB)`, same channel numbers) puts every channel exactly
   **26.0 ft deeper**, in all 50 stages. That is a kelly-bushing vs ground-level offset. The vendor's own cluster-to-
   channel file (`CalculationsOverDepth.csv`) agrees: for example, B3H-12 cluster 6 is at 16149.8 ftKB = channel
   5148, and the table gives 16149.9 ftKB for that channel. With a 10 ft tolerance, a 26 ft error ruins most hits.
   v2 reads each channel's ftKB depth from that table by channel number. I read only the depth column and never
   use the DAS-derived fluid shares in that file. I made this fix from the file headers and channel numbers,
   before looking at any score.
2. **Non-max suppression at the tolerance scale.** Picks must be at least 20 ft apart (2 x 10 ft), so one loud
   cluster can't take two picks. v1 used 3 channels, about 9.8 ft.
3. **Second model (for comparison):** a gradient-boosting score per channel, trained on dev stages. It uses 16 DAS
   energy features: the energy rise, a per-block normalised map and a flow-only map, each as level, local
   contrast vs neighbouring channels, and rank, plus how often the channel is a local peak over time. It is
   deliberately given **no position in the channel window** (see the shortcut below). The same 20 ft
   non-max suppression is applied.

The energy map itself is the same as v1's: mean 50-200 Hz energy during flow blocks minus during no-flow blocks.
Flow on/off comes from the pump record, which is known in real operation.

## Results (recall / precision; mean over stages)

| Method | Hidden 11 stages (honest) | Dev 39 | All 50 |
|---|---|---|---|
| random k channels | 0.47 / 0.58 | 0.49 / 0.59 | 0.49 / 0.59 |
| **probe: k evenly spaced channels, no DAS** | 0.78 / 0.78 | 0.71 / 0.71 | 0.73 / 0.73 |
| v1 as published (wrong datum) | 0.76 / 0.80 | 0.68 / 0.72 | **0.70** / 0.73 |
| v1 map + ftKB datum only | 0.88 / 0.92 | 0.91 / 0.94 | 0.91 / 0.94 |
| **v2: ftKB datum + 20 ft NMS (unsupervised)** | **0.98 / 0.98** (99 of 101 clusters) | 0.95 / 0.96 | 0.96 / 0.96 |
| v2 using only the first 10 min of flow | 0.85 / 0.85 | 0.88 / 0.88 | 0.87 / 0.88 |
| v2b: trained per-channel model + NMS | 0.98 / 0.98 | 0.96 / 0.97 (5-fold grouped CV) | n/a |
| v2b cross-well (train B3H, test B4H / reverse) | 0.96 / 0.96 and 0.96 / 0.97 | | |

Mean distance from a cluster to its nearest pick on hidden stages is 3.1 ft for v2 and 10.3 ft for v1. The
"current-stage clusters only" truth variant gives the same picture (hidden v2 0.98 / 0.98; all-50 0.97 / 0.94).

**Old vs new headline: 0.70 becomes 0.98 on the hidden stages (0.96 on all 50), with precision 0.98.** The baseline
to beat is no longer random (0.39 in v1, 0.47 in ftKB). It is the no-DAS spacing probe at 0.73 to 0.78.

## Honest caveats
- **Most of the gain is a bug fix, not a smarter model.** The 26 ft datum fix alone takes the map from 0.70 to 0.91
  (all 50). NMS adds about 0.05. The trained model adds nothing over the unsupervised version on hidden stages.
  I report the unsupervised one as the headline because it is simpler and nothing in it is trained.
- **The geometry shortcut is strong.** The vendor cut each stage's channel window around its clusters, and
  clusters are about 30 ft apart. So k evenly spaced picks already find 73 to 78% of the clusters with no fibre data.
  The fibre's real contribution is roughly 0.78 to 0.98 on hidden stages, not 0.39 to 0.98. In a real well the window
  would come from the completion design, so this shortcut is available there too. But it is not "the fibre
  finding the flow".
- **k is given.** The method is told how many clusters there are (design data, known before pumping, as in v1).
  A version that must also decide how many spots are flowing has not been tested.
- **Using the known cluster depths as candidate locations was not used.** For this metric the cluster depths *are*
  the answer, so it would score 1.00 trivially. It would make sense for a different question: which designed
  clusters actually took fluid. That needs a per-cluster truth independent of the DAS, and this dataset has none:
  OptaSense's per-cluster fluid shares are computed from this same DAS.
- **The truth assumes every cluster flowed.** Some clusters may have taken little or no fluid (OptaSense gives
  some near 0%). Three stage files also list the previous stage's clusters (B3H-11, B4H-08, B4H-11). The main
  metric keeps v1's definition. The current-stage-only variant is reported and tells the same story.
- **Small hidden set.** 11 stages and 101 clusters, two of them missed. Clusters in a stage are not independent,
  so treat 0.98 as roughly "0.93 to 1.00", not as exact.
- **It is an end-of-stage answer.** It uses all of a stage's flow blocks. With only the first 10 minutes of flow,
  hidden recall is 0.85. Time resolution is limited by the vendor's 20 and 60 s blocks.
- **Settings and peeking.** I chose the NMS distance (2 x tolerance), the trained-model settings and the
  10-minute early variant on dev stages only, and fixed them in code before the single hidden run. I looked at a
  few NMS distances (5 to 8 channels) and map variants on dev. All of them scored 0.94 to 0.96 on dev, so the
  choice among them hardly matters. Nothing was changed after the hidden scores were seen.
- **Scorecard not edited.** `dashboard/scorecard.py` still shows v1's 0.70 / 0.39 by instruction. The new
  comparable numbers are 0.98 hidden (0.96 all-50), with the no-DAS spacing probe at 0.78 (0.73 all-50).
- Utah FORGE DAS was not used. It has no perforation-cluster truth comparable to this test.
