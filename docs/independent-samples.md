# Independent samples (experimental)

[Project overview](../README.md) · [Study runs](studies.md)

This experimental interface is unqualified for new production. The
examples describe planning and execution controls. Validation for arbitrary
event counts and the 250,000-event job envelope is still pending. For the
supported published 300M sample, start with the [quickstart](quickstart.md).

Independent production and its query reader support registered tune ordinals 0, 1 and 2. Selecting a subset preserves those ordinals. A fourth raw slot alone cannot extend the query format. For other compatible samples, [run a tune study](studies.md) using the manifest’s own tune names.

## Plan an independent sample

Choose a new directory outside the checkout. The default plan uses all three
tunes and up to 250,000 successful events per job. For 250,001 events per tune
the two job targets are 250,000 and 1. The definition accepts up to one
billion events per tune. This limit describes the input format. Validate
runtime and disk space separately.

```sh
./hadronization sample init --output /path/to/sample \
  --events-per-tune 250001 --tunes junctions
./hadronization sample plan --sample /path/to/sample
./hadronization sample status --sample /path/to/sample
```

`--from-definition targets.json` accepts per-tune targets, for example
`{"events_per_tune":{"MONASH":1000000,"JUNCTIONS":750001}}`.
Commit the selected tune cards and stage configurations before `sample init`.
It checks these files against the recorded commit before reserving seeds.
The immutable definition and its SHA-256 pin describe the reserved sample.
The sample can move as a directory. Keep the init pin in your lab record.
Pass it as `--definition-sha256` when reopening a copied sample.
The local seed registry lives under
`${XDG_STATE_HOME:-$HOME/.local/state}/hadronization/`. Automatic and
explicit reservations check this registry and the bundled historical
allocations. Coordinate seeds separately with collaborators at other sites.

Generation uses the producer and validator in the recorded clean checkout,
a configured PYTHIA 8.317 and ROOT. `sample run --sample /path/to/sample
--stage generate` runs one local worker. The generation receipt is written
after all planned source files have passed raw validation. If a worker stops,
inspect the attempt logs and use `sample status` before deciding how to
recover. A failed or interrupted source retains its reserved identity.
Supply `--pythia-prefix` to point a local run at an existing PYTHIA installation.

Use `sample run --sample /path/to/sample --stage analyze`, then the same
command with `--stage query` and `--stage merge`. Analysis groups inputs by
estimated bytes. Query and merge retain the ten tune-local event groups
independently of file layout. Keep the exact query shards and receipts with
the merged files. Merged sparse histograms support inspection and projections
inside the retained axes.

After merging, reduce the sample to an independently verified numerical ROOT.
The analysis and merge stages have already retained the exact query support
rows used by reduction. Results can be listed, exported and plotted immediately
after the reduce receipt is published.

```sh
./hadronization sample run --sample /path/to/sample --stage reduce
./hadronization results list --results /path/to/sample
./hadronization results export --results /path/to/sample \
  --role multiplicity.composite --quantity normalized_distribution \
  --output /path/to/points.json
./hadronization plot render-cold --results /path/to/sample \
  --role multiplicity.composite --work-dir /path/to/drawing-work \
  --output /path/to/drawing
./hadronization sample run --sample /path/to/sample --stage plot
./hadronization sample run --sample /path/to/sample --stage package
```

The full plot stage writes `figures/` and the optional package stage writes
`package/`. Each selected render has separate figure membership. The numerical
archive records the ten actual group populations per tune and signed covariance
factors where defined. Samples with fewer than ten successful events in a tune
retain defined centers and explicitly withhold affected standard errors.
The native ROOT reduction uses exposure-aware factors for unequal, nonempty
groups. The separate `study run` path requires equal block populations for
errors, as described [below](#retain-charged-pseudorapidities).
Samples without MONASH retain absolute figures and omit MONASH-reference panels.
See the [sample command reference](cli-reference.md#hadronization-sample).

After a downstream interruption, inspect `sample status` and run the same
stage with `--resume`. It verifies the accepted parent receipts, stage
revision and any published dictionary, shard, or collection before reuse.
Failed attempt records stay in `stage-attempts/`. A failed generation
attempt keeps its reserved source and logs.

The default stage source and configuration identities come from initialization.
A downstream revision file contains a full Git `source_commit` and a
`config_sha256` object keyed by the checked configuration paths for that stage.
Use `--stage-revision revision.json --revision-output /path/to/revised-sample`
to retain the accepted ancestors in a separate output. For a presentation
variant, use the plot stage with `--plot-config` and repeatable `--role` or
use the [saved-result rendering workflow](quickstart.md#reproduce-a-figure).

Saved independent results can be opened from the sample directory or a
portable package. The [results reference](cli-reference.md#hadronization-results)
describes their different trust pins. The independent `plot list` output
distinguishes `available_figure_roles` from `shipped_figure_roles`. A render
can select an available role, including one absent from the shipped pages.
Use `--plot-config` to discover or draw roles with another supported style.

## Retain charged pseudorapidities

New independent samples can retain the charged particles needed for
arbitrary activity windows. The accepted HF_RUN3_V1 campaign stores only
the counts within |η| ≤ 1 and |η| ≤ 4.
Add `"store_activity_eta": true` to the JSON passed to
`sample init --generation-policy` before freezing the definition. Keep the
measured CPU and wall limits. The policy digest binds the choice and the
worker selects the matching `independent-eta-v1` validator. The default
leaves the original 110-branch interface intact. With storage enabled,
budget for two additional branches and measure the disk and CPU costs on
a pilot before scaling up. The historical storage extrapolation excludes them.

The historical campaign pins the bytes of `producer.cpp`. The independent
builder uses Git to apply `activity-eta.patch` in temporary build space.
It verifies the base, patch and resulting source digests and records them
in the build receipt. This step uses the files in the checkout and requires
no old commit objects. Only the opt-in build compiles the extended source.

Each event retains its original central and wide counts. The new vector
`activityChargedEtaV1` holds double-precision signed η for all final charged
particles without heavy constituents, with finite η and pT > 0.15 GeV/c.
Its length must equal `multiplicity_primary_charged_all_v1`. The validator
and intake check both finite counts. This supports changing η after generation
while keeping the pT threshold and particle selection fixed.

The native `sample run --stage analyze` accepts the extended raw files
when the frozen policy enables them. Its shards and downstream queries
still use the two validated counts within |η| ≤ 1 and |η| ≤ 4. Keep the raw
files for studies with other charged activity windows.

After verified generation, point `study run --raw` at the **sample root** and
provide the independent definition pin. For unequal tune targets, add
`--events-per-tune N` with a common prefix available in every tune.
Intake cycles events through ten blocks per tune. Choose a positive multiple
of ten for equal, nonempty blocks. With 250,001 events the study retains
defined centers and withholds errors.

Choose `4` for the original activity window, `1` for central activity,
`all` for full η or a closed interval such as `--activity-eta=-3:1.2`.
Each selection starts from the same raw files. The examples keep both heavy
windows at |η| ≤ 4. Add `--trigger-eta all --associate-eta all` to remove
both heavy cuts. [Projections](projections.md) require counts below 4096
for the selected and stored activity windows.

```sh
./hadronization study run --raw "$SAMPLE" --definition-sha "$DEFINITION_SHA" \
  --activity-eta all --output "$WORK/full-activity"
./hadronization study run --raw "$SAMPLE" --definition-sha "$DEFINITION_SHA" \
  --activity-eta 4 --output "$WORK/paper-activity"
```

## Prepare HTCondor generation

For v2 generation, qualify the runtime in the target Linux environment.
Use shared checkout and sample paths. Save canonical
`./hadronization sample runtime` output from the execute container to a new
file, review that record,
and use its SHA-256 in the measured resource policy. Initialize with
`sample init --generation-policy POLICY.json` and place that exact runtime
record at `condor/generation-runtime.json` inside the sample. Retain the
definition and prepare-plan SHA-256 pins independently of the sample.
The [CLI reference](cli-reference.md#hadronization-sample) lists policy fields.

```sh
./hadronization sample run --sample /path/to/sample --stage generate --backend condor \
  --definition-sha256 DEFINITION_SHA256 --prepare
./hadronization sample run --sample /path/to/sample --stage generate --backend condor \
  --definition-sha256 DEFINITION_SHA256 --submit --plan-sha256 PLAN_SHA256
./hadronization sample run --sample /path/to/sample --stage generate --backend condor \
  --definition-sha256 DEFINITION_SHA256 --release-next --plan-sha256 PLAN_SHA256 \
  --effective-ad-approval-sha256 APPROVAL_SHA256
./hadronization sample run --sample /path/to/sample --stage generate --backend condor \
  --definition-sha256 DEFINITION_SHA256 --collect --plan-sha256 PLAN_SHA256
```

Preparation is inert. Submission places every v2 process on hold.
Before the first release, review the effective scheduler ads for all
planned processes. Save the [approval record](cli-reference.md#effective-condor-ad-approval)
as `condor/effective-ad-approval.json` in the sample and retain its SHA-256
independently. Pass the same pin to every release. Each invocation checks
the final scheduler snapshot against that approval and binds the matching
`SubmittedOnHold` ads and complete native log prefix before dispatch. Observe the specific job after release. Advancing or collecting
requires a continuous log with one successful execution, the matching
release and start records, and a validated output claim. A new hold
after release blocks progression, including before execution begins. Inspect the retained records after a failure, unexpected hold
or ambiguous scheduler acknowledgement. A started worker reserves its
identity durably, so eviction or rematch cannot start a second producer.

Existing v1 definitions use their original `--prepare`, `--submit` and
`--collect` behavior and default limits. Native target runtime,
the 250,000-event CPU and wall envelope, and simultaneous storage occupancy
require measurement before submitting qualification jobs.
