# Paper analysis and full-flavour figures

The [campaign workflow](workflow.md) covers raw events, the signed-species
census, the all-origin query and reduction. Use the inclusive transverse
momentum profile with the individual-species request. For arbitrary
equal-size samples or other pseudorapidity windows use [study](studies.md).
The paper recipe is restricted to the authenticated HF_RUN3_V1 campaign.

## Open or render saved results

The shipped package and the default render both contain 91 PDF/PNG pairs. Use `results list` to inspect saved files and `plot list` to select pages for a new render. Both use `pdfs/` and `pngs/` within the figure directory. Each PNG is a 300 dpi raster of its final PDF. A new render uses the signed counts and joint block estimates in the archive and leaves the original images intact.

Set WORK to an existing writable directory outside the checkout. Choose new destinations and save the printed render digest as PIN.

    ./hadronization results verify
    ./hadronization plot list
    ./hadronization plot render --page balancing.integrated --page balancing.trigger-ratio-charm \
      --output "$WORK/figures"
    ./hadronization plot verify "$WORK/figures" --figure-sha "$PIN"

For all A–D figures, replace the two page selectors with `--role balancing.full_flavour`. This selection includes the six numerical tables and requires no ROOT read. To draw the first ten views below, pass their names as repeated `--page` arguments with the `balancing.` prefix. Omit the page selectors for the full set. The [installation guide](installation.md) lists the ROOT and Matplotlib dependencies. No manuscript files are needed. To check the saved tables against the independent counter implementation run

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

The first ten views form a suggested paper sequence. The eight **bold** names cover the closure, displayed fraction, baryonic evolution and trigger comparisons. Each name takes the prefix `balancing.`. For example, use `--page balancing.displayed` for the displayed yield or `--page balancing.coverage` for its share of the full balance.

| View | Reading | Figures | Table |
| --- | --- | --- | --- |
| A · **`integrated`** | Full sum per trigger and closure deficit ε | [PDF](../data/results/figures/pdfs/balancing.integrated.pdf) · [PNG](../data/results/figures/pngs/balancing.integrated.png) | [closure.csv](../data/results/figures/tables/closure.csv) |
| B · `displayed` | Summed yield in Figs. 4–7 | [PDF](../data/results/figures/pdfs/balancing.displayed.pdf) · [PNG](../data/results/figures/pngs/balancing.displayed.png) | [closure.csv](../data/results/figures/tables/closure.csv) |
| B · **`coverage`** | Displayed share of the full balance | [PDF](../data/results/figures/pdfs/balancing.coverage.pdf) · [PNG](../data/results/figures/pngs/balancing.coverage.png) | [closure.csv](../data/results/figures/tables/closure.csv) |
| C · `composition` | Baryonic and mesonic shares by trigger | [PDF](../data/results/figures/pdfs/balancing.composition.pdf) · [PNG](../data/results/figures/pngs/balancing.composition.png) | [closure.csv](../data/results/figures/tables/closure.csv) |
| C · **`baryon-evolution`** | Baryonic shares by multiplicity, with D⁰ and B⁺ above the Λ triggers | [PDF](../data/results/figures/pdfs/balancing.baryon-evolution.pdf) · [PNG](../data/results/figures/pngs/balancing.baryon-evolution.png) | [closure.csv](../data/results/figures/tables/closure.csv), [activity_ratios.csv](../data/results/figures/tables/activity_ratios.csv) |
| D · **`trigger-activity`** | Ratio C of the two full sums, separately for charm and beauty | [PDF](../data/results/figures/pdfs/balancing.trigger-activity.pdf) · [PNG](../data/results/figures/pngs/balancing.trigger-activity.png) | [corrections.csv](../data/results/figures/tables/corrections.csv) |
| D · **`trigger-ratio-charm`** | Integrated raw and corrected K by displayed charm associate | [PDF](../data/results/figures/pdfs/balancing.trigger-ratio-charm.pdf) · [PNG](../data/results/figures/pngs/balancing.trigger-ratio-charm.png) | [ratios.csv](../data/results/figures/tables/ratios.csv) |
| D · **`trigger-ratio-beauty`** | Integrated raw and corrected K by displayed beauty associate | [PDF](../data/results/figures/pdfs/balancing.trigger-ratio-beauty.pdf) · [PNG](../data/results/figures/pngs/balancing.trigger-ratio-beauty.png) | [ratios.csv](../data/results/figures/tables/ratios.csv) |
| D · **`trigger-selected-charm`** | Λc associates in the pooled and three selected classes | [PDF](../data/results/figures/pdfs/balancing.trigger-selected-charm.pdf) · [PNG](../data/results/figures/pngs/balancing.trigger-selected-charm.png) | [ratios.csv](../data/results/figures/tables/ratios.csv) |
| D · **`trigger-selected-beauty`** | Λb associates in the pooled and three selected classes | [PDF](../data/results/figures/pdfs/balancing.trigger-selected-beauty.pdf) · [PNG](../data/results/figures/pngs/balancing.trigger-selected-beauty.png) | [ratios.csv](../data/results/figures/tables/ratios.csv) |

The [full figure directory](../data/results/figures/pdfs/) includes the remaining ten views.
For all eleven classes, use `closure-evolution`, `deficit-evolution`,
`displayed-evolution`, `coverage-evolution` and `meson-evolution`.
The integrated `partner-fractions` page shows the individual displayed
shares on a log scale. Four `channels-{charm,beauty}-{mesons,baryons}`
pages show each displayed channel. All K plots put raw ratios on the
left and corrected ratios on the right, with matched scales in each row.
The beauty channel labels give the numerator associate first.
On both integrated K pages the x-axis labels give the associate for
the meson trigger. On `partner-fractions`, the two
beauty rows have their own labels because their charges differ.
On the selected pages the charm associate is anti-Λc and the beauty pair
is anti-Λb for the Λb trigger and Λb for the B⁺ trigger.

Bin edges delimit categories of equal graphical width. Horizontal lines
span one category. Vertical bars show one jackknife standard error and
may be smaller than the marker. On the D scans, All denotes the pooled
0–100% sample. The selected pages show All followed by 0–1%, 40–50%
and 80–90%. The dotted unit line
on the corrected ratios is the common-composition prediction. Compare
raw K to C using the separate closure-ratio panel. For the displayed
set, summing the individual fractions gives the displayed sum divided
by the full sum. Plots show full balance and deficit as percentages that sum to 100%.
The displayed yield is per trigger and shares are percentages. Tables
retain the original per-trigger yields and dimensionless fractions.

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

Set `ANALYZED` to the directory containing the 323 accepted ROOT shards and
their receipts. Choose a new external `STUDY` directory. Use the full sample
and leave the η windows and percentile boundaries at their defaults. This
[study](studies.md) also supplies the numerical comparison below.

    ./hadronization run --analyzed "$ANALYZED" --published --profiles 0 1 2 \
      --reference MONASH --output "$STUDY"

Save the printed manifest digest as `STUDY_SHA`. Set `FIGURES` to
`data/results/figures` and `NEW_CSV` to a fresh external path. To recompute
the 1,188 paired acceptance estimates, run

    ./hadronization inference "$FIGURES/balance.json.gz" "$STUDY" "$NEW_CSV" \
      --study-sha "$STUDY_SHA"

A saved controls JSON can replace the study directory when omitting
`--study-sha`. The charged activity definition remains finite even when
both heavy-particle η cuts are removed. The intervals are exploratory.

## Compare the portable study against the accepted numerical archive

Use profile 0 and the projection contrasts from the [matched study](#matched-study-controls).
Run these checks from the checkout on a compute node with PyROOT.

    ./hadronization study verify "$STUDY" --sha256 "$STUDY_SHA"
    N=data/results/numerical/numerics.root
    python3 -B tests/epjc_projection_parity.py data/results/figures "$N" \
      "$STUDY/projections.json" --balance "$STUDY/balance-0.json" \
      --contrasts "$STUDY/projection-comparisons.csv"
    python3 -B tests/epjc_accounting.py "$ANALYZED" "$N"

The first numerical check covers 57,710 archived points and 48 companion
values. These include 7,272 signed yields and 4,848 ratios between tunes. For the
3,374 yields with no pairs, `zero_support_spread_checked` counts comparisons
of the retained zero jackknife spread with the historical archive. The study
withholds their quoted errors. The one populated channel with zero spread
keeps its original precision status. The extra charm channels with beauty
content, second activity window, integrated baryon-to-meson ratios and
additional angular channels extend the archive.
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
