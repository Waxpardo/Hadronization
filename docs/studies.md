# Compare equal-size heavy-flavour samples

Use `./hadronization run` for existing simulations with unit weights and the same
positive number of successful events per tune. Check beam energy, selection,
decays, particle content and stream independence before combining tunes.
For the 71 original pages and the current A–D figure pairs, use [paper reproduction](reproducibility.md#reproduce-from-retained-merged-data).

Run from the checkout with Python 3.9+, CERN ROOT, `root-config` and a
compatible C++17 compiler. Set `WORK` to an existing writable directory
outside the checkout and inputs. Use fresh destinations for each run.
Add Matplotlib to render a PDF, plus Ghostscript and Poppler for PDF/PNG pairs.

## Start from the accepted 300M events

Set `ANALYZED` to the directory containing the 323 accepted ROOT shards.
This example includes all heavy-hadron η values and classifies events by
charged activity within |η| ≤ 4. It checks the shard hashes against the
bundled inventory and uses 100 million events per tune.

```sh
OUT="$WORK/all-heavy"
./hadronization run --analyzed "$ANALYZED" --published \
  --trigger-eta all --associate-eta all --activity-eta 4 \
  --reference MONASH --output "$OUT" \
  --figures "$WORK/overview" --page profile-0-overlay-overview
```

The run verifies the numerical study before rendering. Omit both
`--figures` and `--page` for numbers alone. With `--figures`, repeat
`--page STEM` to choose views or omit `--page` for the full catalogue.
Use a separate new directory for paired images or a new `.pdf` path
for one document. The parent directory must exist.

**HF_RUN3_V1 supports charged activity only within |η| ≤ 1 or 4.** All
3,000 accepted raw files report `multiplicity_audit_events=0` and lack
`multiplicity_primary_charged_all_v1`. Heavy-hadron records cannot supply the
missing light charged particles. Both `--published` input routes reject other
activity windows, including `--activity-eta all`.

For a smaller technical check, set `RAW` to the accepted raw directory.
This example uses the default heavy windows and compares three balance profiles.

```sh
./hadronization run --raw "$RAW" --published \
  --events-per-tune 1000000 --profiles 0 1 2 --reference MONASH \
  --output "$WORK/prefix"
```

The event limit applies only to raw inputs. It selects each tune's first
successful events in manifest order and preserves the original source blocks.
Prefixes may be unrepresentative or lack enough blocks for errors. Omit the
limit for the full ledger. Allow scratch space under `WORK` for the selected
events' projected ROOT shards. Jackknife errors require ten equal nonempty
blocks per tune. For ordinal assignment, choose a multiple of ten events.

## Bring another sample

Set `INPUTS` to the [raw-v7 manifest](intake.md) or [analyzed manifest](acceptance.md#equal-size-tune-samples)
and `INPUT_SHA` to its independently recorded SHA-256. Set `BASELINE` to a tune name in that manifest. Choose the matching
command. Both examples request unrestricted heavy and charged η coverage
and require complete input data for all three selections.

```sh
./hadronization run --raw "$RAW" --manifest "$INPUTS" --sha256 "$INPUT_SHA" \
  --trigger-eta all --associate-eta all --activity-eta all \
  --reference "$BASELINE" --output "$WORK/raw-study"

./hadronization run --analyzed "$ANALYZED" --manifest "$INPUTS" --sha256 "$INPUT_SHA" \
  --trigger-eta all --associate-eta all --activity-eta all \
  --reference "$BASELINE" --output "$WORK/analyzed-study"
```

Omit `--reference` for absolute results or a single tune. A reference requires
at least two independent tunes. Names match the manifest exactly. Use
`--reference=-shift` for a name beginning with a dash.

For example, to compare a fourth tune with MONASH, use an analyzed manifest
with `"tunes": ["MONASH", "JUNCTIONS", "CLOSEPACKING", "candidate"]`.
Include the new shards and their hashes in `files`. Their `sources.tune`
must be 3, with disjoint event IDs and the same exposure as each other tune.
Use `--reference MONASH` and the windows supported by all four samples.
Select `--tune MONASH --tune candidate` when rendering just that comparison.

For a completed independent sample, use `--raw "$SAMPLE" --definition-sha "$PIN"`
in place of a raw manifest. This verifies the generation receipt and preserves
the original raw tune ordinals even for a subset of the registered tunes.
See [future activity support](independent-samples.md#retain-charged-pseudorapidities).

## Choose windows and activity classes

Each η option defaults to `4`. Supply a positive symmetric bound, a closed
signed interval with increasing finite endpoints, or `all`. For example,
`--trigger-eta=3.9:4 --associate-eta=-4:-3 --activity-eta=1` selects opposite
η regions and uses central charged counts. Use `=` before a negative bound.

| Balance profile | Trigger η | Associate η |
|---|---|---|
| 0 (default) | Requested | Requested |
| 1 | Requested | All |
| 2 | All | All |

All profiles share the chosen activity estimator. The run checks the exact requested bounds in the count stream. Study verification also compares each saved profile and any projections with the manifest, including both endpoints of custom activity windows. [Projections](projections.md)
always use the requested windows, even with `--profiles 2`. Set both heavy
options to `all` to extend projections too. Use `--balance-only` to omit them.

By default each tune has its own percentile boundaries. For common integer
classes, add `--fixed-nch 0 10 20 30 40 50 60 80 100 150`. The ten cuts
give eleven intervals, from 151 or more down to zero, plus the pooled class.
Ties go to the lower-activity interval. Changing windows requires a new scan.
To reuse counts for other class boundaries or profiles, run the
[stages separately](acceptance.md#reduce-saved-counts).

## Verify and reuse results

Set `OUT` to the study directory. Save the digest printed after
`Verified study manifest SHA256` as `STUDY_SHA`. A paired export prints a
second digest for `figures/manifest.json`. Save it separately as `FIGURE_SHA`.

```sh
./hadronization study verify "$OUT" --sha256 "$STUDY_SHA"
./hadronization study inspect "$OUT" --sha256 "$STUDY_SHA"
./hadronization plot list --results "$OUT" --sha256 "$STUDY_SHA" \
  --tune MONASH --tune JUNCTIONS --reference MONASH --profile 0
./hadronization plot render --results "$OUT" --sha256 "$STUDY_SHA" \
  --tune MONASH --tune JUNCTIONS --reference MONASH --profile 0 \
  --page profile-0-overlay-a-full-balance \
  --page profile-0-overlay-d-corrected-ratios-beauty-mesons \
  --output "$WORK/comparison"
```

For this verification, set `FIGURE_SHA` to the digest from the comparison
render above. Each export has its own manifest.

```sh
./hadronization plot verify "$WORK/comparison" --results "$OUT" \
  --sha256 "$STUDY_SHA" --figure-sha "$FIGURE_SHA"
```

`study verify` checks every numerical profile. For faster iteration,
`plot list` and `plot render` check the file hashes for the entire study
and validate the numerical tables for the selected profiles.

Use the same selectors for `plot list` and `plot render`. Repeat `--tune`
to compare selected tunes and `--profile` to restrict output to balance
profiles, which excludes the separate projections. Name a selected
`--reference` to change the comparison without a scan. By default overlays
use the stored reference when selected. Tune numbers follow manifest order.

`plot render` accepts repeated `--page` stems or filenames. It renders every
selected page by default for both directories and single PDFs. Only the
legacy `study plot` command defaults to a compact summary for a `.pdf`
output. Use `study plot "$OUT" --sha256 "$STUDY_SHA" --output "$WORK/summary.pdf"`
for that summary. Add `--all-pages` or repeat `--page STEM` to override it.

Directory exports contain `figures/pdfs`, `figures/pngs` and a manifest with
the study digest, renderer and style hashes, tune and profile selections,
and both image digests per pair. `plot verify` checks that manifest and
the exact image inventory. Single PDFs have no paired-image manifest.

Balance pages cover closure, displayed yields, fractions, the correction
and raw and corrected trigger ratios, including displayed channels by
activity. Angular sums use 42 charm partners and full balance uses 61.
Both use 59 beauty partners. Reference panels show differences and, for
projections with saved numerator deletions, ratios. They propagate the
independent tune errors. Filled points show one SE, open points mark
withheld errors or zero spread, diamonds flag unstable centers, crosses
mark absent support and foot ticks mark undefined centers.

The `hadronization_tune_study_v2` manifest records the selection, requested
and actual exposure, source and recipe hashes, Python and ROOT versions,
count digests and file inventory. The product retains
`input.json` and, for raw runs, `analyzed.json`. Keep the original data,
checkout and command for replay. The command removes temporary shards
and count tables. Verification checks product integrity against the supplied pin.

For exploratory runs, add `--no-csv` to `run` to defer the CSV exports.
The same JSON inputs, estimates, uncertainties and deletions remain available
for plotting and verification. The manifest records `include_csv: false`.
Older manifests and default runs require the complete CSV inventory.
Use the commands below to export later without rescanning events.

Each `balance-N.json` stores signed counts, estimates and deletions. Its CSV
includes absolute A–D results and optional tune-minus-reference differences.
`projections.json` stores the five projection tables. With a reference,
`projection-comparisons.csv` includes both differences and ratios. Use
`study contrasts` only when projections are present.

To export with a different reference for the first example, set
`BALANCE_SHA` from the verified manifest's `files` entry for `balance-0.json`.

```sh
./hadronization study contrasts "$OUT" --sha256 "$STUDY_SHA" \
  --reference JUNCTIONS --output "$WORK/new-projections.csv"
./hadronization compare --balance "$OUT/balance-0.json" --sha256 "$BALANCE_SHA" \
  --reference JUNCTIONS --output "$WORK/new-balance.csv"
```

Use the original reference to reproduce the default exports. Omit
`--reference` from `compare` for absolute values alone. Write new files
outside the verified study directory.
