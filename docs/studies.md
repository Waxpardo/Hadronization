# Compare equal-size heavy-flavour samples

Use `study run` for existing simulations with unit weights and the same
positive number of successful events per tune. Check beam energy, selection,
decays, particle content and stream independence before combining tunes.
For the 71 original and 12 A–D figure pairs, use [paper reproduction](paper.md#reproduce-from-retained-merged-data).

Run from the checkout with Python 3.9+, CERN ROOT, `root-config` and a
compatible C++17 compiler. Set `WORK` to an existing writable directory
outside the checkout and inputs. Use fresh destinations for each run.

## Start from the accepted 300M events

Set `ANALYZED` to the directory containing the 323 accepted ROOT shards.
This example includes all heavy-hadron η values and classifies events by
charged activity within |η| ≤ 4. It checks the shard hashes against the
bundled inventory and uses 100 million events per tune.

```sh
OUT="$WORK/all-heavy"
./hadronization study run --analyzed "$ANALYZED" --published \
  --trigger-eta all --associate-eta all --activity-eta 4 \
  --reference MONASH --output "$OUT"
```

**HF_RUN3_V1 supports charged activity only within |η| ≤ 1 or 4.** All
3,000 accepted raw files report `multiplicity_audit_events=0` and lack
`multiplicity_primary_charged_all_v1`. Heavy-hadron records cannot supply the
missing light charged particles. Both `--published` input routes reject other
activity windows, including `--activity-eta all`.

For a smaller technical check, set `RAW` to the accepted raw directory.
This example uses the default heavy windows and compares three balance profiles.

```sh
./hadronization study run --raw "$RAW" --published \
  --events-per-tune 1000000 --profiles 0 1 2 --reference MONASH \
  --output "$WORK/prefix"
```

The event limit applies only to raw inputs. It selects each tune's first
successful events in manifest order and preserves the original source blocks.
Prefixes may be unrepresentative or lack enough blocks for errors. Omit the
limit for the full ledger. Allow scratch space under `WORK` for the selected
events' projected ROOT shards.

## Bring another sample

Set `INPUTS` to the [raw-v7 manifest](intake.md) or [analyzed manifest](acceptance.md#equal-size-tune-samples)
and `INPUT_SHA` to its independently recorded SHA-256. Choose the matching
command. Both examples request unrestricted heavy and charged η coverage
and require complete input data for all three selections.

```sh
./hadronization study run --raw "$RAW" --manifest "$INPUTS" --sha256 "$INPUT_SHA" \
  --trigger-eta all --associate-eta all --activity-eta all \
  --reference run-a --output "$WORK/raw-study"

./hadronization study run --analyzed "$ANALYZED" --manifest "$INPUTS" --sha256 "$INPUT_SHA" \
  --trigger-eta all --associate-eta all --activity-eta all \
  --reference run-a --output "$WORK/analyzed-study"
```

Omit `--reference` for absolute results or a single tune. A reference requires
at least two independent tunes. Names match the manifest exactly. Use
`--reference=-shift` for a name beginning with a dash.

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

All profiles share the chosen activity estimator. [Projections](projections.md)
always use the requested windows, even with `--profiles 2`. Set both heavy
options to `all` to extend projections too. Use `--balance-only` to omit them.

By default each tune has its own percentile boundaries. For common integer
classes, add `--fixed-nch 0 10 20 30 40 50 60 80 100 150`. The ten cuts
give eleven intervals, from 151 or more down to zero, plus the pooled class.
Ties go to the lower-activity interval. Changing windows requires a new scan.
To reuse counts for other class boundaries or profiles, run the
[stages separately](acceptance.md#reduce-saved-counts).

## Verify and reuse results

Save the final printed manifest digest separately as `STUDY_SHA`. Set `OUT`
to the study directory. Use Matplotlib, Ghostscript and Poppler for paired figures.

```sh
./hadronization study verify "$OUT" --sha256 "$STUDY_SHA"
./hadronization study inspect "$OUT" --sha256 "$STUDY_SHA"
./hadronization study plot "$OUT" --sha256 "$STUDY_SHA" --output "$WORK/study-figures"
```

The output directory must be new, with an existing parent. It contains paired
images in `figures/pdfs` and `figures/pngs`. The `figures/manifest.json` file
records the input study SHA-256, the tune for each pair, and both image SHA-256
digests. Balance pairs also record the profile. Tune numbers in filenames follow
the manifest's tune order.

The balance figures show the full integrated balance and closure deficit,
displayed coverage, baryon and meson fractions, and closure correction across
activity classes. The displayed channel fractions and raw and corrected
trigger ratios use the pooled class. Points use the stored centers and
jackknife standard errors. Foot marks identify missing estimates and absent
support. The projection summaries are included when available. A new
`.pdf` output path still writes the legacy single-PDF summary.

The `hadronization_tune_study_v2` manifest records the selection, requested
and actual exposure, source and recipe hashes, Python and ROOT versions,
count digests and file inventory. The product retains
`input.json` and, for raw runs, `analyzed.json`. Keep the original data,
checkout and command for replay. The command removes temporary shards
and count tables. Verification checks product integrity against the supplied pin.

Each `balance-N.json` stores signed counts, estimates and deletions. Its CSV
includes absolute A–D results and optional tune-minus-reference differences.
`projections.json` stores the five projection tables. With a reference,
`projection-comparisons.csv` includes both differences and ratios. Use
`study contrasts` only when projections are present.

To change the reference for the first example without rescanning, set
`BALANCE_SHA` from the verified manifest's `files` entry for `balance-0.json`.

```sh
./hadronization study contrasts "$OUT" --sha256 "$STUDY_SHA" \
  --reference JUNCTIONS --output "$WORK/new-projections.csv"
./hadronization compare --balance "$OUT/balance-0.json" --sha256 "$BALANCE_SHA" \
  --reference JUNCTIONS --output "$WORK/new-balance.csv"
```
