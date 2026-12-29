# Reproduction and verification

[Documentation index](../README.md#documentation)

## Check the published analysis

Run `./hadronization results verify` for exact membership and digests of the 217 shipped artifacts. The independent pin is in [the quickstart](quickstart.md). The earlier 170-member package is identified separately by `data/accepted/manifest.json`. Its numerical files and 71 image pairs remain unchanged.

```sh
./hadronization package verify --package "$PWD/data/results" \
  --manifest-sha256 "$PACKAGE_SHA" --work-dir "$WORK/check"
python3 tests/balance_oracle.py data/results/figures/balance.json.gz data/results/figures/tables
```

Only the two pinned releases qualify for the archive check. This verifies the numerical ROOT, historical source identities, canvas key inventory, image pairs and applicable signed-count tables. Its renderer status is `HISTORICAL_PIN_ONLY`. A package built with current code must pass live renderer verification. Compare the original drawing records and numerical exports separately from runtime-dependent PDF bytes.

The signed archive preserves the pre-refinement balance digest, original rendering source digests and reporting code digests. Updated support decisions retain all centers, count blocks and delete-one estimates. For channels without observed pairs the raw dispersion is retained in JSON when available. A blank quoted error prevents interpreting a zero spread as rare-channel precision. The full campaign replay checks all six CSVs against the archive byte for byte and compares every saved scientific field in the balance document. Require `balance_matches_archive` in `replay.json` to be true. A compute-only run leaves this check pending.

## Open or render saved results

The shipped package contains 91 PDF/PNG pairs. The default render produces 93 pairs, adding two tables of corrected trigger ratios. Use `results list` to inspect saved files and `plot list` to select pages for a new render. Both use `pdfs/` and `pngs/` within the figure directory. Each PNG is a 300 dpi raster of its final PDF. A new render uses the signed counts and joint block estimates in the archive and leaves the original images intact.

For a full replay, check for 71 identical drawing plans and 22 balance image pairs in `replay.json`. Verification reads back the two corrected trigger PDFs and checks the sector, tune order, values and uncertainties against the numerical tables.

Set WORK to an existing writable directory outside the checkout. Choose new destinations and save the printed render digest as PIN.

    ./hadronization results verify
    ./hadronization plot list
    ./hadronization plot render --page balancing.integrated --page balancing.trigger-ratio-charm \
      --output "$WORK/figures"
    ./hadronization plot verify "$WORK/figures" --figure-sha "$PIN"

For all A–D figures, replace the two page selectors with `--role balancing.full_flavour`. This selection includes the six numerical tables and requires no ROOT read. To draw the first ten views below, pass their names as repeated `--page` arguments with the `balancing.` prefix. Omit the page selectors for the full set. The [installation guide](installation.md) lists the ROOT and Matplotlib dependencies.

The original manifest pair under `data/accepted` preserves the 71-page selection for `plot verify-historical` without duplicating the payload.

## Rebuild from accepted raw files

Use this route to recalculate all paper observables from the fixed 300M-event sample. For a different tune, event limit or η selection use a [tune study](studies.md). To change a figure without rescanning events, [render saved results](#open-or-render-saved-results).

Start from a clean committed checkout with the [reference runtime](installation.md). Set `RAW` to the directory containing the three tune directories and `NEW_RUN` to a new path outside the checkout and input data. The published package in the checkout supplies comparison targets. The original production directory is unnecessary on this route.

```sh
source ./setup.sh
./hadronization doctor --task reference
./hadronization run --replay --raw "$RAW" --check
```

The check reads the campaign metadata and checks all file sizes. Analysis verifies each raw file against its accepted SHA-256. The complete run requires substantial compute time and storage. The historical analysis, query and merge ROOT files together occupy about 240 GB before temporary files, verification and output. Use a compute allocation. Set `JOBS` to the number of workers available to this process, from 1 to 32.

```sh
./hadronization run --replay --raw "$RAW" --jobs "$JOBS" --output "$NEW_RUN"
```

`--jobs` limits parallel shard analysis, query construction and independent query verification. Collection preserves shard order. The physical merge runs separately on one CPU and verifies each block against its source shards.

### Resume a batch merge

Keep the checkout, rebuild directory and inputs at their original absolute paths. When splitting [rebuild.py](../pipeline/rebuild.py) over allocations, retain the plan digest, ordered shard receipts, acquisition digest, work digest from `prepare_queries` and ordered query digests. Save the digest returned by `collect_queries(output, work_sha, query_pins, jobs=jobs)` separately. It authenticates `sharded.json`.

After collection succeeds, a failed merge can reuse the verified collection. Wait for the original workers to stop. Preserve any incomplete `merged/`, `.merged.stage-*`, `closure.json` and `execution-attestation.json` together outside the rebuild directory. Leave all other inputs in place. If a completed attestation and its trusted digest already exist, skip directly to `--rebuilt` below.

Run from the same committed checkout with `REBUILD` set to the absolute rebuild directory (normally `$NEW_RUN/rebuild`). Set `WORK_SHA` and `PARENT_SHA` to the recorded work and collection digests. If either is missing, re-establish the inputs from a trusted earlier stage.

```sh
python3 -B - "$REBUILD" "$WORK_SHA" "$PARENT_SHA" <<'PYTHON'
from pathlib import Path
import sys
from pipeline import rebuild
from pipeline.files import sha

output = Path(sys.argv[1])
rebuild.merge_queries(output, sys.argv[2], sys.argv[3])
print(sha(output / "execution-attestation.json"))
PYTHON
```

Save the printed execution digest independently. The fixed merge destination is `$REBUILD/merged`.

The rebuild uses the analysis-time campaign descriptor in `data/accepted/campaign.json`. It reconstructs the pinned 323-shard plan and verifies its digest before binding local paths. The serialized historical paths contribute to the scientific request identity. No file is opened through those paths. Rebuilt inputs have their own physical hashes and the qualification `RAW_REBUILD_VERIFIED`. Only the original site records can establish historical site admission.

Keep the intermediate directory in place and preserve the printed execution digest independently. To repeat the reduction and plotting from a completed rebuild, set `PIN` to that digest and choose a fresh `NEXT_RUN`.

```sh
./hadronization run --replay --rebuilt "$NEW_RUN/rebuild/execution-attestation.json" \
  --rebuilt-sha "$PIN" --output "$NEXT_RUN"
```

## Reproduce from retained merged data

Run on a compute node with the attested merge, support shards and original
execution inputs. Set up the [site runtime](usage.md) and use a fresh path.

    ./hadronization run --replay --check
    ./hadronization run --replay --output "$NEW_RUN"

This verifies the reduction, nine exports and physical parents, extracts
the 19 additional mixed charm candidates, calculates the signed counts
and renders the combined figure set. The exact portable package is in
`$NEW_RUN/paper`. Its figures directory includes `balance.json.gz` and
`tables/`. The final `replay.json` separates the original drawing-plan
comparison, exact image matches and the number of new pairs. Replay checks
both comparison ROOT files for identical points, deletions and covariance.
It also checks baryon and meson membership, block counts and the comparison CSV.
A full run
requires `balance_matches_archive` to be true. The check covers the ordered
observables, comparisons, signed blocks, class edges, deletion estimates,
support and precision flags, and the bytes of all six CSVs. Source identities
are verified separately. A missing receipt means the run is incomplete.
For `--compute-only` the field is null because the joint package check is pending.

To reuse a verified reduction, pass `--numerical-dir "$N" --numerical-sha "$NSHA"`.
For a compute host without Matplotlib use `--compute-only` to retain
the original rendering and a separate balance.json. Supply that file and
its recorded pin to `reference build --balance "$JSON" --sha256 "$SHA"` with
a new output directory on the plotting host. For an explicit complete
`plot render-cold` with numerical inputs, include `--balance "$JSON"`
and `--expected-balance-sha256 "$SHA"` alongside both comparison inputs.

For A–D alone from a verified reduction N and its merged index I, use the
independent SHA-256 pins of package-manifest.json and index.json.

    ./hadronization reference run --numerical-dir "$N" --numerical-sha "$NSHA" \
      --merged-index "$I" --merged-sha "$ISHA" --output "$OUT"

## Reading the results

The eight **bold** names cover the closure, displayed fraction, baryonic evolution and trigger comparisons. Each name takes the prefix `balancing.`. For example, use `--page balancing.displayed` for the displayed yield or `--page balancing.coverage` for its share of the full balance.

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
| D · `trigger-table-charm`, `trigger-table-beauty` | Integrated $\widetilde K_a$ and one statistical standard error by associate and tune | [Render both tables](quickstart.md#read-or-visualize-saved-numbers) | [ratios.csv](../data/results/figures/tables/ratios.csv) |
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
For unrestricted associates, number closure can depart from unity through
multiply-heavy partners. Without such pairs, `residual_excess` and
`recovered_fraction` retain their centers and deletions but report
`WITHHELD_ZERO_SUPPORT` with blank error and interval. The trigger-window
shift in closure requires this support in both profiles. The paired contrast
CSV also leaves the corresponding unrestricted total and shift errors blank.

## Compare the portable study against the accepted numerical archive

Use profile 0 and the projection contrasts from the [matched study](#matched-study-controls).
Run these checks from the checkout on a compute node with PyROOT.

    ./hadronization study verify "$STUDY" --sha256 "$STUDY_SHA"
    N=data/results/numerical/numerics.root
    python3 -B tests/balance_projection_parity.py data/results/figures "$N" \
      "$STUDY/projections.json" --balance "$STUDY/balance-0.json" \
      --contrasts "$STUDY/projection-comparisons.csv"
    python3 -B tests/balance_accounting.py "$ANALYZED" "$N"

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

## Preserve identities

Record the source commit and tree before execution:

```sh
git rev-parse HEAD HEAD^{tree}
git status --short
```

Keep the campaign, configuration and external input hashes with the run. A file's SHA-256 identifies bytes. A scientific-content digest identifies normalized scientific content. An execution receipt identifies the program and environment. These identities are not interchangeable.

Supply expected hashes from a separate reviewed record. A new hash beside a changed output only identifies its current bytes. It does not restore lost authority.

This Python command computes a file hash without loading the complete file into memory:

```sh
python3 - "$INPUT_FILE" <<'PYCODE'
import hashlib
import sys
from pathlib import Path
h = hashlib.sha256()
with Path(sys.argv[1]).open('rb') as stream:
    for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b''):
        h.update(chunk)
print(h.hexdigest())
PYCODE
```

Set `INPUT_FILE` to a regular file first. Compare the result with the independent expected digest.

## Fresh execution

Use a clean Git checkout with the documented runtime. Set a fresh scratch root and workspace-backed `TMPDIR`. Run `doctor`, the required runtime checks and `study_contract.py check`. Run `./hadronization verify` and inspect skipped cases.

Follow the [workflow](workflow.md) with external inputs from their checksum-bound inventory. Keep original source blocks unchanged. Do not equate new query shards with independent statistical blocks.

For full reduction, preserve accepted site-work and collector-closure records. A collection index alone cannot establish full production closure. A synthetic or partial result must retain its qualification in reports and figures.

A source-only download can support inspection. It cannot supply Git provenance or bulk data. The [merged-data downloader](../data/fetch-merged.py) retrieves the completed sparse ROOT files. It does not download raw, analyzed or query support rows.

## Synthetic example

This example needs ROOT, PyROOT, a C++17 compiler and Git history. It creates synthetic raw inputs and runs analysis, query construction and physical merging. It does not generate a research sample with PYTHIA.

`NONZERO_CHAIN_BASE` must be an absolute new directory. Its parent must already exist and have no symlink components. Do not select a directory containing other data.

```sh
export TMPDIR="$(mktemp -d)"
export NONZERO_CHAIN_BASE="$TMPDIR/nonzero-example"
python3 tests/fixtures/nonzero_chain_v22/build.py
export NONZERO_CHAIN_REPORT="$NONZERO_CHAIN_BASE/oracle.json"
python3 tests/fixtures/nonzero_chain_v22/oracle.py
```

The builder creates three tune domains with ten original blocks. `NONZERO_CHAIN_SOURCES_PER_BLOCK` accepts 1 or 2 and defaults to 1. The standalone oracle reads the declared block-object inventory. It independently sums the complete sparse domain and Sumw2, then compares them with the source-query domain.

The resulting collection has `TEST_ONLY` state. Its `merged/index.json` and `expected-sources.json` can exercise `reduce run` without production site records. Supply independently recorded hashes for these files and `config/analysis-all-origin.json`. Do not use `--representative` to claim complete figure coverage.

The prebuilt [query fixture](../tests/fixtures/query_multitune/TEST_ONLY.md) exercises collection and merge contracts. Its version differs from the current numerical input model. The builder above uses the shipped version 2.5 construction defaults, including the all-origin trigger population and complete catalog.

## Verification boundaries

| Command | What it checks | What it does not establish |
| --- | --- | --- |
| `analyze verify` | Shard contract, receipts, rows and provenance bindings | Availability of every unselected source |
| `query verify` | Exact workspace, hashes, support rows and sparse reconstruction | Independent custody of a caller-supplied content pin |
| `collection verify` | Member files, dictionaries, axes and source closure | Full site admission without its separate records |
| `merge verify` | Complete sparse cell domain, contents, Sumw2 and parent lineage | Permission to delete original support rows |
| `collection admit` | Independent expected-source and execution closure | A new campaign from incomplete data |
| `reduce verify --mode producer` | Numerical data plus source and external execution bindings | Future availability of external storage |
| `reduce verify --mode portable` | Self-contained numerical content and exact exports | External execution inputs |
| `plot verify-render-cold` | Reopened canvas semantics, file hashes and source/runtime bindings | Human readability or scientific model adequacy |
| `package verify` | Exact files, numerical verification and either historical inventory or current renderer verification | External execution revalidation |

## Copy outputs

Copy the final collaboration package as one directory, including its manifest and selected plot configuration. Preserve the package-manifest SHA-256 separately. Run `package verify` at the destination with the matching source and a fresh verifier scratch directory.

The numerical package uses relative file locators for its required contents. External execution locators remain recorded but are not opened in portable mode. The final package verifier still checks renderer source hashes and build identity. “Portable” therefore does not mean independent of ROOT, compiler or repository source.

For bulk collection relocation, preserve all file bytes. Update only physical locators in a new collection index and record its new hash. Its scientific identity can remain unchanged. Re-run collection verification and obtain the required independent acceptance records for the new locations.

## Retention and Git

Keep bulk raw, analyzed and query ROOT outside ordinary Git. Keep all files required by active collection indexes. Merged sparse ROOT cannot replace query support rows or full analyzed ancestry.

Keep the source commit, configuration, numerical ROOT, exports, canvases, paired PDFs and PNGs, and compact manifests with a research result. Keep credentials, build packs, scratch, controller state and logs outside tracked collaboration products. See the [retention table](data-model.md#lifetimes-and-retention).

The cleanup command removes reproducible local residue. It does not determine the retention needs of scientific information. Review `clean --dry-run` before any `clean --apply` operation.
