# Quickstart

Use a checkout with Python 3.9 or later. Run `./hadronization doctor` to see
which runtimes are configured on the machine. The [installation guide](installation.md)
describes how to configure a local ROOT and PYTHIA installation.

## Reproduce a figure

Open an included [PDF](../data/results/figures/pdfs) to see the published
render. For a new rendering, install ROOT with PyROOT, a C++ compiler,
Ghostscript, `pdffonts`, and `pdfinfo`. Saved results work offline with these dependencies.
PYTHIA is required for event generation.

```sh
./hadronization plot list
./hadronization results verify
./hadronization plot render-cold --results published \
  --role multiplicity.composite --work-dir /path/to/work \
  --output /path/to/multiplicity
```

Choose an unused output directory. The renderer writes one PDF and a
matching 300 dpi PNG per page, a ROOT canvas archive and a manifest.
`results verify` checks the portable package bytes against the checkout's
publication pin. The selected render has its own manifest. To verify that
render, repeat the command with `verify-render-cold`.

Repeat `--role` to select more pages. Useful roles include:

- `correlations.charm` and `correlations.beauty`
- `balancing.integrated.charm` and `balancing.integrated.beauty`
- `balancing.trigger_comparison` and `balancing.baryon_meson.all_triggers`

Copy `data/results/config/plot.json` to your own JSON file and supply
`--plot-config` to try presentation changes. The [configuration guide](configuration.md)
lists validated settings for fonts, sizes, legends, axes and display factors.
Use a fresh output directory for each variant.

## Read or visualize saved numbers

```sh
./hadronization results list
./hadronization results export --results published \
  --role multiplicity.composite --tune MONASH --quantity normalized_distribution \
  --output /path/to/monash-points.json
python3 docs/examples/plot_uncertainty.py /path/to/monash-points.json /path/to/precision.pdf
```

The example draws saved standard errors by charged multiplicity. It selects
one curve and uses regular bin centers. Filled points represent valid
uncertainty values, including valid zeros. Unavailable values appear as
gaps. Run the same example with
`docs/examples/test-only-uncertainty.json` for a synthetic tutorial.

JSON exports preserve full point keys, signed PDG identifiers where relevant,
bin edges, units, centers, standard errors, statuses and joint covariance
factor keys. Numerical fields use exact binary64 hexadecimal strings or
`null`. A new visualization can select different rows or axes. A new ratio,
sum or selection that changes the estimator belongs in the
[reduction workflow](workflow.md). A correlated comparison needs shared
deletion factors or the existing comparison commands.

For a copied portable package, pass `--results /path/to/package` with the
independently recorded `--result-manifest-sha256` for its `manifest.json`.
For a saved sample, pass the digest of `receipts/reduce.json` with the same
option. Omitting that pin trusts the local sample receipt. `results verify`
checks saved numerical products and, for a package, the exact shipped files.
Run `sample status` for a full audit of the original sample and its ancestry.

The independent `plot list` output distinguishes `available_figure_roles`
from `shipped_figure_roles`. Draw an available role into a new directory,
including roles absent from the shipped pages. `--plot-config` selects a
different independent style for listing and drawing. The comparison pages
use existing numerical or family products. Keep render output, plot work
and exports outside the input package. Verification can read shipped
figures in place and writes its attestation to external work. See the
[plot command reference](cli-reference.md#hadronization-plot-list).

## Plan an independent sample

Choose a new directory outside the checkout. The default plan uses all three
tunes and up to 250,000 successful events per job. For 250,001 events per tune
the two job targets are 250,000 and 1.

```sh
./hadronization sample init --output /path/to/sample \
  --events-per-tune 250001 --tunes junctions
./hadronization sample plan --sample /path/to/sample
./hadronization sample status --sample /path/to/sample
```

`--from-definition targets.json` accepts per-tune targets, for example
`{"events_per_tune":{"MONASH":1000000,"JUNCTIONS":750001}}`.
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
retain defined centers and explicitly withhold its affected standard errors.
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
use the saved-result render command above.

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
