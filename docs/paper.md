# Paper analysis and full-flavour figures

The [campaign workflow](workflow.md) covers raw events, the signed-species
census, the all-origin query and reduction. Use the inclusive transverse
momentum profile with the individual-species request. For arbitrary
equal-size samples or other pseudorapidity windows use [study](studies.md).
The paper recipe is restricted to the authenticated HF_RUN3_V1 campaign.

## Open or render saved results

The 83 pages share one catalogue and the `figures/pdfs` and `figures/pngs` directories. Each PNG is a 300 dpi raster of its final PDF. The original 71 pages also have ROOT canvases. The other 12 read signed counts and joint block estimates.

Set WORK to an existing writable directory outside the checkout. Choose new destinations and save the printed render digest as PIN.

    ./hadronization results verify
    ./hadronization plot list
    ./hadronization plot render --page balancing.integrated --page balancing.trigger-ratio \
      --output "$WORK/figures"
    ./hadronization plot verify "$WORK/figures" --figure-sha "$PIN"

Omit the page selectors for the full set. The [installation guide](installation.md) lists the ROOT and Matplotlib dependencies. No manuscript files are needed. To check the saved tables against the independent counter implementation run

    python3 tests/epjc_oracle.py data/results/figures/balance.json.gz data/results/figures/tables

The original manifest pair under `data/accepted` preserves the 71-page selection for `plot verify-historical` without duplicating the payload.

## Reproduce from retained merged data

Run on a compute node with the attested merge, support shards and original
execution inputs. Set up the [site runtime](usage.md) and use a fresh path.

    ./hadronization run --paper --output "$NEW_RUN"

This verifies the reduction, nine exports and physical parents, extracts
the 19 additional mixed charm candidates, calculates the signed counts
and renders the combined figure set. The exact portable package is in
`$NEW_RUN/paper`. Its figures directory includes `balance.json.gz` and
`tables/`. The final `replay.json` separates the original drawing-plan
comparison, exact image matches and the number of new pairs. A full run
requires `balance_matches_archive` to be true. The check covers the ordered
observables, comparisons, signed blocks, class edges, deletion estimates,
support and precision flags, and the bytes of all six CSVs. Source identities
are verified separately. A missing receipt means the run is incomplete.
For `--compute-only` the field is null because the joint package check is pending.

To reuse a verified reduction, pass `--numerical-dir "$N" --numerical-sha "$NSHA"`.
For a compute host without Matplotlib use `--compute-only` to retain
the original rendering and a separate balance.json. Supply that file and
its recorded pin to `paper build --balance "$JSON" --sha256 "$SHA"` with
a new output directory on the plotting host. For an explicit complete
`plot render-cold` with numerical inputs, include `--balance "$JSON"`
and `--expected-balance-sha256 "$SHA"` alongside both comparison inputs.

For A–D alone from a verified reduction N and its merged index I, use the
independent SHA-256 pins of package-manifest.json and index.json.

    ./hadronization paper run --numerical-dir "$N" --numerical-sha "$NSHA" \
      --merged-index "$I" --merged-sha "$ISHA" --output "$OUT"

## Reading the results

| Observable | Principal figures after the balancing. prefix | Numerical tables |
| --- | --- | --- |
| A. Full sum and deficit | integrated, deficit-evolution, closure-meson-evolution | closure.csv |
| B. Displayed sum divided by full sum | integrated, coverage-evolution | closure.csv |
| C. Channel fractions and composition | partner-fractions, integrated, baryon-evolution, closure-meson-evolution | partners.csv, closure.csv |
| D. Raw and corrected trigger ratios and C | integrated, trigger-ratio, trigger-activity, channels-* | ratios.csv, corrections.csv |

The integrated sample pools counts. Eleven disjoint classes follow the
nominal tune-specific percentiles. Each trigger contributes to the
denominator even without a partner. Count every eligible final status
81–89 open-heavy associate once per relevant sector. The full catalogue
has 61 charm and 59 beauty candidates including excited states, mixed
flavours and states with no observed pairs. The original seven charm and
eight beauty channels define the displayed subset. The CSVs retain all
species. A blank denotes an undefined estimate or withheld uncertainty.

For each tune and class write the full sum as 1 − ε. A common signed
composition predicts raw K equal to C, the ratio of full sums, and
corrected K equal to unity wherever defined. For beauty the two trigger
samples have conjugate partners. The normalisation alone cannot impose
equality of individual shares. Counting multiply heavy states once also
affects ε. A geometric interpretation needs acceptance checks.

Ten paired block deletions recompute the sums, shares, ratios and
class boundaries. After the support and denominator checks, integer
cross-products identify constant deletion ratios for raw K, C and both
corrected forms. If floating-point rounding hides a real spread, the
variance is recalculated with exact fractions before conversion to a float.
Each form retains its own numerical leaves. The deficit diagnostics use a one-sided Student
reference and Bonferroni adjustment for 144 comparisons. Open symbols
flag unresolved precision. A channel with no OS or SS entries can have a zero estimate. It has no reportable error from those deletions. Check `no_pairs`, `unstable` and `undefined` separately. A populated channel can also have zero dispersion. No t test is reported for zero spread. In activity_ratios.csv, independent tunes
vary separately and the variances add. The standardized.csv comparison
uses common net-pair weights to check sensitivity to activity mixtures.

## Matched study controls

Run the [published study](studies.md) with `--profiles 0 1 2`. To recompute
1,188 paired acceptance estimates from that verified study, use

    ./hadronization inference "$FIGURES/balance.json.gz" "$STUDY" "$NEW_CSV" \
      --study-sha "$STUDY_SHA"

A saved controls JSON can replace the study directory when omitting
`--study-sha`. The charged activity definition remains finite even when
both heavy-particle η cuts are removed. The intervals are exploratory.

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
