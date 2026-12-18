# Heavy-flavour balancing supplement

Use the [campaign workflow](workflow.md) for raw analysis, signed-species
census, all-origin query, collection, physical merge and verified numerical
reduction. Use the individual-species analysis with the inclusive transverse
momentum profile. The supplement targets HF_RUN3_V1 in the paper acceptance.
It does not qualify new samples. Keep the accepted publication package intact.

## From a verified numerical reduction

Use Python 3.9 or newer with PyROOT compatible with the reduction, NumPy,
Matplotlib and pdfLaTeX with amsmath, graphicx and booktabs. Set TMPDIR to
writable scratch with sufficient space. Use a fresh output path outside Git.
N is the reduction directory, I the associated merged index beside its three
ROOT partitions. Set NSHA and ISHA from authenticated upstream receipts for
the numerical package-manifest.json and index.json, respectively.

    ./hadronization paper run --numerical-dir "$N" --numerical-sha "$NSHA" \
      --merged-index "$I" --merged-sha "$ISHA" --output "$OUT"

The portable reducer verifier checks the numerical package. The parent must
match the accepted scientific digest and point to the supplied merge.
A single pass over the merged sparse counts recovers mixed-flavour channels.
The 19 additional charm candidates must reproduce the campaign digest.
No external mixed CSV or plotting scripts are needed. The older epjc-balance
command with no mixed input still gives the historical beauty-first subset.

For separate compute and presentation hosts, run epjc-balance with the same
four input options and --output pointing to a new JSON file. Transfer it
together with its trusted SHA256. The build step below also accepts gzip
with a .gz suffix. It requires the plotting and TeX dependencies only.

    ./hadronization paper build --balance "$JSON" --sha256 "$SHA" --output "$OUT"

Record the printed manifest digest separately. On a relocated package run

    ./hadronization paper verify "$OUT" --manifest-sha "$PIN"
    python3 -B tests/epjc_oracle.py "$OUT/balance.json.gz" "$OUT/tables"

Verification checks package integrity. The independent oracle reconstructs
the statistics from the included integer blocks using rational arithmetic.
To compare with frozen CSVs pass their directory as the second argument.
Neither procedure independently validates event generation.

## Matched study controls

Run the default [tune study](studies.md) on the full published raw ledger
or analyzed inventory with `--profiles 0 1 2`. Save its manifest digest
as `STUDY_SHA`. Provide the study directly to `paper reproduce`, `paper run`
or a separate rendering step.

```sh
./hadronization paper build --balance "$JSON" --sha256 "$SHA" \
  --study "$STUDY" --control-sha "$STUDY_SHA" --output "$OUT"
```

The build matches all signed OS, SS and trigger triples, class populations
and ten block boundaries to the paper. It checks charge-weighted closure
under released acceptance and includes `controls.json.gz`, `tables/inference.csv`
and an additional plot. The 1,188 matched estimates include paired shifts
and the displayed fraction at each acceptance. For a portable rebuild,
replace `--study` with `--controls "$OUT/controls.json.gz"` and pass that
member's verified digest to `--control-sha` with a fresh output path.

Every new build includes `tables/standardized.csv`. The common weights
average the two trigger-specific class fractions of net pair counts.
The baryon-share gap is in fractional units in the CSV and percentage
points in the PDF. The decomposition is descriptive. Joint deletions
recompute all shares, denominators and weights.

## Reading the results

All-origin positive-PDG triggers include triggers without a partner.
Distinct final status 81–89 associates enter once for each applicable
sector. Net valence determines OS and SS. In the beauty trigger comparison
the corresponding associate changes to its conjugate. Mixed states such as
Bc enter both relevant lists. Hidden-heavy states with zero net flavour
do not contribute. The 61 charm and 59 beauty candidates include species
without observed pairs. Do not interpret the deficit as pure geometric loss.

Tables retain signed yields, central estimates without accepted errors,
and undefined ratios. Do not substitute zero for blanks. The ten paired
deletions in balance.json.gz support covariance reconstruction with factor
9/10 around the deletion mean. Tune ensembles are independent. The
Bonferroni lower limits are Student-reference diagnostics over 144 groups.
The trigger-ratio figure labels the meson-trigger associate. In the 80–90%
class the displayed Bc ratios for SJ and Monash have unstable denominators.

## Activity figures and the factorisation test

The builds include integrated results and eleven disjoint percentile classes.
Read the activity axis from low to high multiplicity. The deficit, displayed
share and baryonic share panels cover all four triggers. Their lower panels
use `tables/activity_ratios.csv`. Each tune and the Monash reference vary
separately, then the two jackknife variances are added.

For each associate, let L and M denote baryon and meson triggers.
A common composition predicts a raw ratio equal to C = S_L/S_M, where
each S sums the entire signed catalogue. It predicts a normalised double
ratio of one wherever defined. The two triggers share the same deletions
within each tune. Normalisation alone does not impose this prediction.
In the `channels-*` panels the left column shows raw ratios and the right
column shows normalised ratios. Dotted lines indicate unity in both columns.
Find C in the trigger activity figure and `tables/corrections.csv`.

Open markers flag unstable denominators or zero dispersion without numerator
support. Undefined estimates have no marker. Retain the status and support
fields when analysing sparse channels. Only the 45 displayed integrated
ratios enter the exploratory two-sided 95% Bonferroni comparison, using
a Student reference with nine degrees of freedom. Class plots are descriptive.

## Reproduce from retained merged data

Run from a clean committed checkout with the data location registry, the
six original authenticated reducer inputs, their collection parent, merged
files and exact support accessible at the attested locations. Use the ROOT
and PDF tools in the [site guide](usage.md). This lengthy command belongs
on a compute node. It never generates events.

    ./hadronization paper reproduce --output "$NEW_RUN"

The command verifies the original package and inputs, runs a new reduction,
verifies the numerical archive, compares scientific identities and exports,
renders and verifies the 71 figure pairs, then reconstructs the mixed states
and A–D supplement from the same merge. It compares the drawing commands
and reports exact image matches separately. A final replay.json records the
digests. A run without this receipt is incomplete.

For a split compute/TeX installation, add --compute-only and use paper build
on the resulting balance.json with its recorded digest. To reuse a previous
successful reduction, pass --numerical-dir and --numerical-sha together.
Choose a new destination. The supplied archive must still pass verification.
The replay needs the historical data layout. Portable custom samples are
covered in the [study guide](studies.md).

For an independent numerical comparison, run the following against the
figure companions and supplement from the same physical numerical ROOT file.
For a fresh replay use FIGURES=$NEW_RUN/paper/figures. Mixing the archived
companions with a fresh parent fails the provenance check even when all
numerical values agree.

    python3 -B tests/epjc_original.py "$FIGURES" "$SUPPLEMENT/balance.json.gz"

To reproduce the matched acceptance analysis, follow [the control scan](acceptance.md).
Use the full-flavour baseline and verified control counts from the same
source domain.

    ./hadronization inference "$SUPPLEMENT/balance.json.gz" "$CONTROLS" "$NEW_CSV"

The reported simultaneous Student-reference intervals are exploratory,
conditional on the selected comparison family and the original ten blocks.

## Compare the portable study against the accepted numerical archive

For this regression use the full published ledger, all three tunes, profile
0, the original percentiles and MONASH as reference. Keep the printed study
pin. Run these checks from the checkout on a compute node with PyROOT.

    ./hadronization study verify "$OUT" --sha256 "$STUDY_SHA"
    N=data/results/numerical/numerics.root
    python3 -B tests/epjc_projection_parity.py data/results/figures "$N" \
      "$OUT/projections.json" --balance "$OUT/balance-0.json" \
      --contrasts "$OUT/projection-comparisons.csv"
    python3 -B tests/epjc_accounting.py "$ANALYZED" "$N"

The first numerical check covers 57,710 archived points and 48 companion
values. This includes 12,120 signed-yield points and their ratios. The extra
charm channels with beauty content, second activity window, integrated
baryon-to-meson ratios and additional angular channels extend the archive.
An empty common multiplicity tail has a defined probability of zero in
each tune and an undefined ratio. Count those bins separately from explicit
CSV rows.

The second check reads the 323 retained analyzed shards for 3,150 inclusive
accounting points. It includes every final heavy record, even outside the
pair acceptance. Raw count and unit-weight sum have no assigned error.
Only normalized yields receive a jackknife uncertainty. Together these
checks cover the 60,860 numerical points. The percentile thresholds, block
counts, statuses and deletion values are compared where applicable. Use
the historical replay above for the full package and drawing records.
