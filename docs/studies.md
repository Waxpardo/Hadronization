# Compare equal-size heavy-flavour samples

The study commands consume existing unit-weight simulated events. They never
generate, retry or replace events. Use Python 3.9+, CERN ROOT with its matching
C++17 compiler and root-config. Plotting additionally needs Matplotlib. To
recreate the original 71 figure pairs, use [paper reproduction](paper.md).
A study produces separate numerical data, comparisons and summary plots.

## One command from raw events

Use a new output outside the source and data directories. Run on a compute
node with enough scratch to hold one projected copy of the selected raw
events. The parent directory must exist. With the accepted HF_RUN3_V1 files
under RAW, a useful first check takes ten whole sources per tune.

    ./hadronization study run --raw "$RAW" --published \
      --events-per-tune 1000000 --reference MONASH --profiles 0 1 2 \
      --output "$OUT"

Omit the event limit to select the entire accepted ledger. The limit selects
the first successful events in manifest order within each tune. The original
source blocks are preserved, including in a partial study. Prefixes are
engineering checks and may be unrepresentative. In particular, a single
100,000-event original source cannot supply a ten-block error.

For other raw-v7 inputs supply an [input manifest](intake.md) with the
trusted digest recorded by the producer. To add a tune, add its identifier
to the ordered tune list and its raw file records to the manifest. Supply
the producer's tune ordinal when different from the list index. The raw-v7
format has two bits for the tune ordinal per campaign. Never relabel
event IDs to fit this format. For other formats start with compatible
analyzed records and unique event IDs.

    ./hadronization study run --raw "$RAW" --manifest "$INPUTS" \
      --sha256 "$INPUT_SHA" --reference run-a --output "$OUT"

For previously analyzed ROOT shards, use the [analyzed manifest](acceptance.md#equal-size-tune-samples).

    ./hadronization study run --analyzed "$ANALYZED" --manifest "$INPUTS" \
      --sha256 "$INPUT_SHA" --output "$OUT"

Check beam energy, hard selection, decays, origin and particle content,
weights and stream independence before combining data. Manifest and identity
validation alone cannot establish physical compatibility. A single tune is
supported. Omitting the reference gives absolute results. A named reference
adds tune minus reference contrasts, with independent variances added.
Shared-event selections require matched deletions instead.

## Choose observables and activity

- Profile 0 is the default finite paper selection. Profile 1 releases the
  heavy associate window and profile 2 releases both heavy windows. The
  activity estimator stays fixed in all three. Use --profiles 0 1 2 to
  share the same event scan across them.
- The [kinematic projections](projections.md) always use the finite paper
  selection. Use --balance-only to omit them if the inputs lack the extra
  branches. Inputs must still retain out-of-window particles for expanded
  selections. No postprocessing can recover discarded rows.
- By default each tune uses its own percentile classes. To use identical
  absolute charged counts across tunes, add the following ten integer cuts.

      --fixed-nch 0 10 20 30 40 50 60 80 100 150

  This gives the integrated class and eleven disjoint intervals from
  151 or more down to zero. The cuts are upper bounds for the lower
  activity interval. Tables report the actual integer edges and exposures.
- Estimates use ten shared deletions within a tune, including recomputed
  activity cuts. Check uncertainty_status and reasons. Unequal or missing
  blocks, unresolved percentile margins, moving boundaries, and unstable
  denominators can withhold uncertainties. A missing center is undefined.
  Coverage, baryonic shares and K ratios use signed yields.

## Verify and plot

Save the final manifest digest printed by the command independently. Use
this pin after moving the product to a presentation machine.

    ./hadronization study verify "$OUT" --sha256 "$STUDY_SHA"
    ./hadronization study inspect "$OUT" --sha256 "$STUDY_SHA"
    ./hadronization study plot "$OUT" --sha256 "$STUDY_SHA" --output "$PDF"

With a reference, projection-comparisons.csv contains both differences
and ratios for the five projection tables. Each independent ensemble is
resampled with the other fixed at its pooled estimate. The two jackknife
variances are added. To change the projection reference without a rescan,
write a new CSV outside the product.

    ./hadronization study contrasts "$OUT" --sha256 "$STUDY_SHA" \
      --reference "$OTHER_TUNE" --output "$CSV"

Choose a new PDF path outside the product. Each balance-N.json includes the
pooled estimators, signed counts, and deletion values. The corresponding CSV
contains the full A–D tables and optional contrasts. Projections are stored
in projections.json with axis definitions. Integrity verification compares
every result file with the supplied manifest. Retain the original input
definition, version of the software and run command to reproduce a study.

The one-command workflow publishes the product only after all stages pass.
For expensive runs where you want restart points, run intake, balance-scan,
projections, balance and compare separately. Preserve the receipts and reuse
the last verified stage after interruptions. Start a new output for a changed
selection. One authenticated scan supplies all three heavy profiles and
all activity choices. No raw regeneration is needed.
