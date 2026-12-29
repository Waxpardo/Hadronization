# Command reference

[Documentation index](../README.md#documentation)

Run commands from a Git checkout. `./hadronization` dispatches to the stage parsers below. `--help` and `-h` print usage and exit without starting scientific work. Parser defaults are relative to the repository unless stated otherwise.

When calling the launcher from elsewhere, use absolute paths to move between stages. `run`, `study`, `results` and `plot` resolve explicit paths from your current directory. The batch stages `analyze`, `query`, `collection`, `fine`, `merge`, `condor`, `reduce` and `package` run from the repository root.

Use `./hadronization run --help` for tune studies and `./hadronization run --replay --help` for the reference analysis. `--check` reports checkout state along with the inventory. A source export can check inputs. A fresh or resumed raw replay requires a clean committed checkout.

Options marked **required** need an explicit value. A boolean flag takes no value. Repeatable options append one value per occurrence. Lists consume one or more values. Every SHA option requires the independent expected digest of the named object.

A read-only command can still import Python modules. Python can create bytecode caches unless `PYTHONDONTWRITEBYTECODE=1`. A cache-mutating verifier preserves its scientific inputs. The [workflow](workflow.md) supplies ordered operational examples and prerequisites.

The `condor` subcommands prepare and inspect cluster bundles. Native
`condor_submit` and `condor_submit_dag` contact the scheduler. The
historical `generate` command requires `--submit` and a nonempty
eligible plan for scheduler contact. The experimental `sample run`
interface documents its separate Condor actions below.

## Tune comparisons and reference results

Use `run` for a new comparison, `results` for archived numbers and `plot` for figures. Commands below the table also support individual production stages and existing scripts.

| Command | Guide |
|---|---|
| `./hadronization run` with optional `--no-csv`, `--figures DIR` and repeated `--page STEM` | [Tune selection, η windows and deferred CSV exports](studies.md) |
| `./hadronization run --replay --raw RAW --output DIR` | [Rebuild the reference campaign](reproducibility.md#rebuild-from-accepted-raw-files). Use `--check` in place of `--output DIR` for an inventory. |
| `./hadronization run --replay --output DIR` | [Full replay from the attested reduction or merge](reproducibility.md) |
| `./hadronization plot list`, `render`, `verify` | [Saved results and verified studies](#hadronization-plot-list) |
| `./hadronization study run`, `verify`, `inspect`, `contrasts`, `plot` | [Study configuration and examples](studies.md) |
| `./hadronization intake` | [Raw projection and activity fields](intake.md) |
| `./hadronization balance-scan`, `balance`, `compare` | [Signed counts, class boundaries and contrasts](acceptance.md) |
| `./hadronization projections` | [Kinematic and species projections](projections.md) |
| `./hadronization balance-root` | [Recompute signed yields from numerical ROOT](usage.md) |
| `./hadronization reference reproduce`, `run`, `build`, `verify` | [Accepted campaign and A–D figures](reproducibility.md) |
| `./hadronization inference BASELINE CONTROLS OUTPUT [--study-sha SHA]` | [Paired acceptance comparisons](reproducibility.md#matched-study-controls) |

## Command index

Prefix each indexed command with `./hadronization`. Follow its link for
options and input requirements. For the common published-sample tasks,
start with the [researcher handover guide](quickstart.md).

### Saved results

| Commands | Inputs, outputs and side effects |
| --- | --- |
| [results list](#hadronization-results), [results verify](#hadronization-results), [plot list](#hadronization-plot-list) | Read the saved package or sample and print roles or verification status. |
| [results export](#hadronization-results) | Reads saved numerical ROOT and writes selected values, uncertainties and statuses as JSON. |
| [plot render-cold](#hadronization-plot-render-cold) | Reads numerical inputs and presentation settings and writes a new PDF/PNG figure package. |
| [plot verify-render-cold](#hadronization-plot-verify-render-cold), [plot verify-review-packet](#hadronization-plot-verify-review-packet) | Check saved or synthetic figure products against the numerical inputs and write verification scratch or cache. |
| [package build](#hadronization-package-build), [package verify](#hadronization-package-verify) | Build copies bound inputs into a new package. Verify reads a package and writes verification scratch or cache. |

### Deeper analysis

| Commands | Inputs, outputs and side effects |
| --- | --- |
| [analyze plan](#hadronization-analyze-plan), [analyze run](#hadronization-analyze-run) | Plan reads source records and writes the packing plan. Run reads raw ROOT and writes analyzed shards and receipts. |
| [analyze verify](#hadronization-analyze-verify), [analyze explain](#hadronization-analyze-explain) | Check or explain plans and analyzed products. Native receipt checks may write a compiler cache. |
| [query prepare-pack](#hadronization-query-prepare-pack), [query census](#hadronization-query-census), [query build](#hadronization-query-build) | Prepare the binary pack, make a dictionary from analyzed inputs, or write a query workspace. |
| [query verify](#hadronization-query-verify), [query scan](#hadronization-query-scan) | Check or scan retained query data while writing verifier cache or scratch. |
| [collection create](#hadronization-collection-create), [collection verify](#hadronization-collection-verify), [collection admit](#hadronization-collection-admit) | Create writes an index from accepted workspaces. Verify and admit read indexes and the required closure records. |
| [merge build](#hadronization-merge-build), [merge verify](#hadronization-merge-verify) | Build writes merged ROOT and receipts. Verify compares them against their parents and can write an optional verification receipt. |
| [fine](#hadronization-fine) | Reads a merged collection with exact support and writes a signed-species inventory with optional occupied cells. |
| [reduce run](#hadronization-reduce-run) | Reads admitted merged and exact query inputs and writes the numerical package. |
| [reduce verify](#hadronization-reduce-verify), [reduce explain](#hadronization-reduce-explain) | Verify numerical results and optionally print provenance. Both write temporary export-check files. |
| [reduce compare-triggers](#hadronization-reduce-compare-triggers), [reduce compare-baryon-meson](#hadronization-reduce-compare-baryon-meson) | Read saved numerical inputs and family primitives as required, then write new comparison products. |

### Environment and maintenance

| Commands | Inputs, outputs and side effects |
| --- | --- |
| [doctor](#hadronization-doctor) | Reads the configured runtime and prints diagnostics. |
| [verify](#hadronization-verify) | Runs the development suite and writes temporary build and test outputs. |
| [clean](#hadronization-clean) | Lists cache and build residue by default. `--apply` deletes eligible files. |

### Experimental production and advanced scheduler tools

| Commands | Inputs, outputs and side effects |
| --- | --- |
| [sample init](#hadronization-sample) | Reads a definition and writes the independent sample and source reservations. |
| [sample runtime](#hadronization-sample), [sample plan](#hadronization-sample), [sample status](#hadronization-sample) | Read runtime or sample records and print runtime identity, a stage plan or current status. |
| [sample run](#hadronization-sample) | Reads a sample and writes stage outputs or prepares an inert plan. Explicit Condor actions can submit jobs, release the next approved held v2 job or collect receipts. Worker flags are internal. |
| [generate](#hadronization-generate) | Reads campaign/source records and lists generation work by default. Explicit `--submit` can submit eligible sources. |
| [condor prepare](#hadronization-condor-prepare), [condor bind-site](#hadronization-condor-bind-site), [condor preflight](#hadronization-condor-preflight), [condor screen-plan](#hadronization-condor-screen-plan) | Read source, runtime or site bindings and write bundles, check scratch or a screening plan. |
| [condor worker](#hadronization-condor-worker), [condor collect](#hadronization-condor-collect), [condor collect-screen](#hadronization-condor-collect-screen) | The internal worker writes one attempt. Collectors read accepted attempts and write production or test-only closure. |
| [condor render-collector](#hadronization-condor-render-collector), [condor stage-dag](#hadronization-condor-stage-dag), [condor stage-screen-dag](#hadronization-condor-stage-screen-dag) | Read sealed bundles and write local launch directories. The native Condor submit commands are separate. |

## Scripts and ROOT macros

| Helper | Use and dependencies |
| --- | --- |
| `source ./setup.sh` | Loads the configured environment in Bash or zsh using Python and the installed runtime. Follow the [installation setup](installation.md#configure-one-machine). |
| [`python3 data/fetch-merged.py --output DIRECTORY`](#python3-datafetch-mergedpy) | Fetches and restores merged ROOT files using Python, GitHub access and local storage. Add `--verify-only` for a local, read-only checksum check. |
| `python3 docs/examples/plot_uncertainty.py POINTS.json NEW.pdf --tune MONASH` | Reads an exported JSON point selection and writes a new PDF with PyROOT. Follow the [uncertainty example](quickstart.md#read-or-visualize-saved-numbers). |
| [`python3 pipeline/generate/runtime.py`](#python3-pipelinegenerateruntimepy) with `shell`, `json` or `check` | Resolves installed dependencies and prints shell exports, a runtime description or status. |
| `python3 pipeline/generate/submit.py` with [`plan`](#python3-pipelinegeneratesubmitpy-plan) or [`build`](#python3-pipelinegeneratesubmitpy-build) | Planning reports inventory and can write a plan, build or submit with explicit flags. Build compiles the producer or raw validator using the configured runtime. |
| `python3 pipeline/generate/submit.py` with [`worker`](#python3-pipelinegeneratesubmitpy-worker) or [`record-outcome`](#python3-pipelinegeneratesubmitpy-record-outcome) | Internal worker and outcome-recording entry points. They can write attempt, validation or outcome records. |
| [`python3 pipeline/generate/study_contract.py`](#python3-pipelinegeneratestudy_contractpy) with `check` or `generate` | Validates the study and compares or writes the generated C++ header. |
| [`python3 pipeline/query/site_probe.py`](#python3-pipelinequerysite_probepy) | Tests the approved execution, compiler and storage environment. Requires allocated endpoints and writes probe records. |

The checkout ships no standalone interactive ROOT `.C` macros. The stage
wrappers build and invoke the C++ producer, raw validator, analyzer, query
tool, support scanner, numerical engine and renderer. The [file inventory](file-reference.md)
identifies each program and its caller. The fixture programs are development
tools for synthetic tests.

## Main command

### `./hadronization doctor`

Report Git, Python and the resolved runtime. Add `--task study`, `inspect`, `figures`, `render` or `paper` to require the corresponding [runtime dependencies](installation.md). These probes do not read scientific inputs.

Inspect its syntax before use:

```sh
./hadronization doctor --help
```

### `./hadronization sample`

This interface is experimental and unqualified for new production. For the
supported published 300M sample, use the [quickstart](quickstart.md).

Use `init` to reserve identities and write an immutable definition. `plan`
shows successful-event targets and group populations. `status` audits the
full receipt chain and its artifacts, including raw files. Pass `--sample`
and, for independent authentication, `--definition-sha256` to `plan`,
`status` and `run`.

```sh
./hadronization sample init --output /path/to/sample --events-per-tune 250001 --tunes junctions
./hadronization sample plan --sample /path/to/sample
```

The default `--events-per-job 250000` splits 250,001 into 250,000 and 1.
Use `--from-definition targets.json` in place of `--events-per-tune` and
`--tunes` for unequal totals, for example
`{"events_per_tune":{"MONASH":1000000,"JUNCTIONS":750001}}`.

Pass `run --stage` with one stage at a time.

| Stage | Accepted output |
| --- | --- |
| `generate` | Validated raw ROOT files for the exact sample plan. |
| `analyze` | Analyzed shards with source receipts. |
| `query` | Query shards and exact support rows. |
| `merge` | Verified merged sparse ROOT files and lineage. |
| `reduce` | Pinned numerical ROOT, report and saved family products. |
| `plot` | Verified canvases and PDF/PNG pairs, with optional repeatable `--role` and `--plot-config`. |
| `package` | Optional portable copy of the accepted reduction and figures. |

`--resume` checks an interrupted stage against its parents and revision
before reuse. For a downstream correction, supply `--stage-revision` with
the full Git commit and stage configuration pins, and `--revision-output`
to retain accepted ancestors in a separate destination. Set a changed
drawing scope or style in a distinct output. Plot recovery verifies the
recorded drawing sources against the authorized revision's local Git objects.
Keep those objects available when auditing an earlier plot receipt. See the
[experimental sample guide](independent-samples.md#plan-an-independent-sample).

Pass `init --generation-policy FILE` to create a v2 definition with explicit
generation limits. Save the definition digest outside the sample directory
and supply `--definition-sha256` for every v2 `sample run`. Without the policy
option, initialization still writes v1 with the original 3,600 CPU-second
and 14,400 wall-second guards.

| Policy field | Type and meaning |
| --- | --- |
| `store_activity_eta` | Optional boolean, default false. [Retain η](independent-samples.md#retain-charged-pseudorapidities) for later multiplicity definitions. |
| `cpu_seconds` | Positive signed-32-bit integer. Each producer and validator separately gets this hard CPU-time limit. |
| `wall_seconds` | Positive signed-32-bit integer. Each producer and validator separately gets this elapsed-time limit. |
| `condor` | Optional object for local work, required for v2 Condor generation. |

The `condor` object accepts exactly these fields.

| Condor field | Type and meaning |
| --- | --- |
| `request_memory_mib` | Positive signed-32-bit integer, mapped to ClassAd `RequestMemory` in MiB. |
| `request_disk_kib` | Positive signed-32-bit integer, mapped to ClassAd `RequestDisk` in KiB. This requests execute-slot disk. Allocate shared storage separately. |
| `os_family` | `"el9"`, the site-selected EL9 execution container. |
| `max_runtime_seconds` | Positive signed-32-bit integer. It must exceed twice `wall_seconds` to leave time for startup, build and publication. Use measured headroom. The scheduler descriptor selects the smallest Stoomboot category that covers this limit (10 minutes, 4 hours, 24 hours or 96 hours). |
| `dispatch` | `"held_serial"`. |
| `generation_runtime_sha256` | Full lowercase SHA-256 of the admitted canonical `sample runtime` output. |

Use `sample runtime [--pythia-prefix PATH]` in the qualified execute container to print the
canonical generation runtime record. Place the exact reviewed record
at `condor/generation-runtime.json` inside the v2 sample after initialization.
Preparation and submission authenticate the admitted record and interpreter
path. The worker compares the actual execute runtime to the record before
building or generating. Local generation performs the same actual-runtime
check when the definition contains a `condor` policy.

With `--stage generate --backend condor`, choose one scheduler action.
`--prepare` writes an inert plan. `--submit --plan-sha256 SHA256` contacts
the configured scheduler for that pinned plan. V2 submits all sources held.
Use `--release-next --plan-sha256 PLAN_SHA256 --effective-ad-approval-sha256 APPROVAL_SHA256`
once for each source and observe its scheduler outcome. The next release requires a successful native exit
and an accepted claim from the previous source. `--collect` checks complete
claims and writes the generation receipt. For v2 collection also pass
`--plan-sha256 SHA256`. Target runtime, effective scheduler ads and the
250,000-event job envelope require native qualification. See
[scheduler preparation](independent-samples.md#prepare-htcondor-generation).

#### Effective Condor ad approval

For v2 serial release, put the reviewed JSON record at
`condor/effective-ad-approval.json` in the sample. Retain its SHA-256
independently and supply it with every `--release-next` invocation.
Use schema `hadronization_condor_effective_ad_approval_v1` with
`definition_sha256`, `plan_sha256`, integer `cluster_id`, a nonempty
`site_review` explanation and a `processes` array. The array contains one
row per planned process with integer `process_id` and an `effective`
object. In the object, retain the native JSON values of all the
[effective ad fields](../pipeline/generate/independent_condor.py),
using explicit null for absent scheduler attributes. Preserve expression
strings exactly as emitted by the scheduler.

The Condor plan pins the requested `UseOS` selector. If the scheduler
consumes the selector, the effective ad must carry the boolean
`SetSingularityImageFromOS = true` marker. Both routes require a nonempty
`SingularityImage` and an exact match to the independently approved image.

Review each effective command, execution image, resource and lifecycle
policy before approving the record. The release action checks its own
final scheduler snapshot, requires the original held and unstarted
processes, and records the approval digest in the release reservation.
Workers and collection verify that same approval. Keep the approved
record available alongside the sample until collection finishes.

### `./hadronization results`

The subcommands default to `--results published`. Published
`list` reads the saved point and drawing indexes. Published `verify`
checks exact membership and bytes against the built-in manifest pin.
These two operations use Python's standard library. `export` reads the
saved numerical ROOT with PyROOT and preserves keys, values, statuses
and covariance factors. Signed-count exports retain their ordered delete-one estimates. For the paper these roles are `balancing.closure`, `balancing.coverage`, `balancing.fractions`, `balancing.channels` and `balancing.trigger_ratios`. Select one of these roles or its quantities alone to avoid the ROOT read. `inspect` lists keys, branches or a small sample of rows using PyROOT.

| Option | Applies to | Meaning |
| --- | --- | --- |
| `--results SOURCE` | All | Published release, saved independent sample directory or portable package directory. |
| `--result-manifest-sha256 SHA256` | All | Independent digest of a copied package's `manifest.json`, or of a saved sample's `receipts/reduce.json`. Omitting the sample pin trusts its local receipt. |
| `--file PATH`, `--root-file PATH` | Inspect | Package member (default numerical ROOT) or standalone ROOT file. |
| `--tree NAME`, `--rows N` | Inspect | Inspect a tree and optionally print rows. |
| `--role ROLE` | Export | Repeatable numerical role filter. |
| `--tune TUNE` | Export | Repeatable tune filter, matched in uppercase. |
| `--quantity QUANTITY` | Export | Repeatable observable filter. |
| `--trigger PDG`, `--associate PDG` | Export | Repeatable signed-integer PDG filters. |
| `--output PATH` | Export | Required new JSON file outside a package input, in an existing output directory. |

A copied publication package has the same byte-verification scope as
`published`. For an independent sample, `list` reads saved numerical
products and `verify` checks those products with PyROOT. For an independent
portable package, `verify` checks both the exact shipped files and the saved
numerical products. To verify the numerical content and canvases of the
published package, use [`package verify`](#hadronization-package-verify).
See the [saved-result quickstart](quickstart.md#read-or-visualize-saved-numbers).

### `./hadronization generate`

Inventory by default. With --submit, default purpose becomes continuation and scheduler contact is explicit.

**Side effects:** Read-only by default.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--submit` | flag, `false` | Explicit scheduler contact after nonempty plan and reservation checks. |
| `--purpose` | string, `none` | Use `inventory`, `continuation` or `recovery`. The frozen campaign rejects `new`. Start a separate sample with `sample init`. |

Inspect its syntax before use:

```sh
./hadronization generate --help
```

### `./hadronization verify`

Run the full development suite with no arguments. Supply one or more module names or dotted `module.Class.method` names to run a subset. Tests compile code and create temporary synthetic products.

```sh
./hadronization verify test_selection test_balance_estimator
./hadronization verify
```

### `./hadronization clean`

List cache and compiler residue. --apply deletes the listed candidates after path checks.

**Side effects:** Read-only by default.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--dry-run` | flag, `false` | List cleanup candidates without deletion. |
| `--apply` | flag, `false` | Delete reviewed cleanup candidates. |

Inspect its syntax before use:

```sh
./hadronization clean --help
```

Source: [hadronization](../hadronization).

### `./hadronization analyze plan`

Write a deterministic whole-source packing plan.

**Side effects:** Local-mutating.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--campaign` | Path, `data/campaign.json` | Campaign descriptor. |
| `--manifest` | Path, `data/raw_manifest.jsonl` | Accepted raw source manifest. |
| `--attempts` | Path, `data/attempts.csv` | Attempt ledger. |
| `--raw-root` | Path, `data/raw` | Root for manifest-relative raw files. |
| `--work-root` | Path, `data/work/analyze` | Writable build and execution scratch. |
| `--output-root` | Path, `data/analyzed` | Published analyzed-file root. |
| `--plan` | Path, `data/work/analyze/plan.json` | Analysis plan file. |
| `--target-bytes` | int, **required** | Positive estimated bytes per analyzed shard. |
| `--rates` | Path, `none` | Measured packing rates JSON. |
| `--tune` | string, repeatable, `none` | Select a tune for analysis planning. |
| `--logical-id` | int, repeatable, `none` | Select a logical source ID. |
| `--source` | string, repeatable, `none` | Select a global source ID. |
| `--replace-plan` | flag, `false` | Permit replacement of the plan file only. |

Inspect its syntax before use:

```sh
./hadronization analyze plan --help
```

### `./hadronization analyze run`

Build and verify analyzed ROOT shards and receipts.

**Side effects:** Local-mutating.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--plan` | Path, **required** | Analysis plan file. |
| `--raw-root` | Path, `none` | Root for manifest-relative raw files. |
| `--work-root` | Path, `none` | Writable build and execution scratch. |
| `--output-root` | Path, `none` | Published analyzed-file root. |
| `--shard` | int, repeatable, `none` | Select shard ordinal. |
| `--jobs` | int, `1` | Concurrent local analysis workers, 1–32. |
| `--resume` | flag, `true` | Verify and reuse existing complete analyzed pairs. |
| `--no-resume` | flag, absent by default | Disable the default resume mode. Refuse existing analyzed output instead of resuming. |

Inspect its syntax before use:

```sh
./hadronization analyze run --help
```

### `./hadronization analyze verify`

Verify planned or explicit ROOT/receipt pairs. May compile a verifier.

**Side effects:** Local-mutating cache.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--plan` | Path, `none` | Analysis plan file. |
| `--root` | Path, `none` | ROOT input. Analysis verify also requires its receipt. |
| `--receipt` | Path, `none` | Matching analyzed JSON receipt. |
| `--raw-root` | Path, `none` | Root for manifest-relative raw files. |
| `--work-root` | Path, `none` | Writable build and execution scratch. |
| `--output-root` | Path, `none` | Published analyzed-file root. |
| `--shard` | int, repeatable, `none` | Select shard ordinal. |

Inspect its syntax before use:

```sh
./hadronization analyze verify --help
```

### `./hadronization analyze explain`

Explain a plan. Receipt inspection can compile and invoke the analyzer.

**Side effects:** Read-only or cache-mutating.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--plan` | Path, `none` | Analysis plan file. |
| `--receipt` | Path, `none` | Matching analyzed JSON receipt. |
| `--shard` | int, repeatable, `none` | Select shard ordinal. |
| `--raw-root` | Path, `none` | Root for manifest-relative raw files. |
| `--work-root` | Path, `none` | Writable build and execution scratch. |

Inspect its syntax before use:

```sh
./hadronization analyze explain --help
```

Source: [pipeline/analyze/run.py](../pipeline/analyze/run.py).

### `./hadronization query prepare-pack`

Build one immutable query binary pack.

**Side effects:** Local-mutating.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--output` | Path, **required** | Destination. Construction normally requires a new path. |
| `--work-root` | Path, **required** | Writable build and execution scratch. |

Inspect its syntax before use:

```sh
./hadronization query prepare-pack --help
```

### `./hadronization query census`

Scan accepted analyzed pairs and write one campaign dictionary.

**Side effects:** Local-mutating.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--input` | Path, repeatable, **required** | Analyzed ROOT input. Match receipt ordering. |
| `--receipt` | Path, repeatable, **required** | Matching analyzed JSON receipt. |
| `--accepted-receipt-sha256` | string, repeatable, `none` | Independent accepted parent-receipt SHA-256. |
| `--expected-source-count` | int, **required** | Exact global source count for the census. |
| `--analysis` | Path, `config/analysis-all-origin.json` | Construction analysis JSON. Specify `config/analysis.json` explicitly for version 2.2 construction. |
| `--output` | Path, **required** | Destination. Construction normally requires a new path. |
| `--prepared-pack` | Path, `none` | Optional fixed query binary pack. A supplied pack must match; there is no build fallback. |
| `--work-root` | Path, **required** | Writable build and execution scratch. |

Inspect its syntax before use:

```sh
./hadronization query census --help
```

### `./hadronization query build`

Construct and publish one verified query workspace.

**Side effects:** Local-mutating.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--input` | Path, **required** | Analyzed ROOT input. Match receipt ordering. |
| `--receipt` | Path, **required** | Matching analyzed JSON receipt. |
| `--output` | Path, **required** | Destination. Construction normally requires a new path. |
| `--analysis` | Path, `config/analysis-all-origin.json` | Construction analysis JSON. |
| `--layout` | Path, selected by analysis by default | Exact repository query layout; version 2.5.0 uses `config/query-all-origin.json`. |
| `--dictionary` | Path, **required** | Campaign-wide signed-PDG dictionary. |
| `--accepted-receipt-sha256` | string, `none` | Independent accepted parent-receipt SHA-256. |
| `--prepared-pack` | Path, `none` | Optional fixed query binary pack. A supplied pack must match; there is no build fallback. |
| `--work-root` | Path, **required** | Writable build and execution scratch. |

Inspect its syntax before use:

```sh
./hadronization query build --help
```

### `./hadronization query verify`

Verify hashes, exact files, support rows and sparse content.

**Side effects:** Local-mutating cache.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--workspace` | Path, **required** | Query workspace directory. |
| `--expected-content-sha256` | string, **required** | Independent scientific-content digest for the workspace. |
| `--prepared-pack` | Path, `none` | Optional fixed query binary pack. A supplied pack must match; there is no build fallback. |
| `--work-root` | Path, **required** | Writable build and execution scratch. |

Inspect its syntax before use:

```sh
./hadronization query verify --help
```

### `./hadronization query scan`

Scan the named archived profile after verification.

**Side effects:** Local-mutating scratch.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--workspace` | Path, **required** | Query workspace directory. |
| `--expected-content-sha256` | string, **required** | Independent scientific-content digest for the workspace. |
| `--profile` | string, **required** | Named archived profile for a query scan. |
| `--prepared-pack` | Path, `none` | Optional fixed query binary pack. A supplied pack must match; there is no build fallback. |
| `--work-root` | Path, **required** | Writable build and execution scratch. |

Inspect its syntax before use:

```sh
./hadronization query scan --help
```

Source: [pipeline/query/run.py](../pipeline/query/run.py).

### `./hadronization collection create`

Verify all workspaces and write one source-complete locator.

**Side effects:** Local-mutating.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--workspace` | Path, repeatable, **required** | Query workspace directory. |
| `--expected-content-sha256` | string, repeatable, **required** | Independent scientific-content digest for the workspace. |
| `--expected-sources` | Path, **required** | Independent ordered expected-source list. |
| `--expected-sources-sha256` | string, **required** | Independent SHA-256 pin for sources. |
| `--output` | Path, **required** | Destination. Construction normally requires a new path. |
| `--work-root` | Path, **required** | Writable build and execution scratch. |
| `--test-only` | flag, `false` | Mark the collection synthetic or partial. |

Inspect its syntax before use:

```sh
./hadronization collection create --help
```

### `./hadronization collection verify`

Verify all indexed files, source membership and sparse layout.

**Side effects:** Read-only.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--index` | Path, **required** | Collection index JSON. |
| `--expected-index-sha256` | string, **required** | Independent SHA-256 pin for index. |

Inspect its syntax before use:

```sh
./hadronization collection verify --help
```

### `./hadronization collection admit`

Check expected-source, site, collector and merge closure.

**Side effects:** Read-only.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--index` | Path, **required** | Collection index JSON. |
| `--expected-index-sha256` | string, **required** | Independent SHA-256 pin for index. |
| `--expected-sources` | Path, **required** | Independent ordered expected-source list. |
| `--expected-sources-sha256` | string, **required** | Independent SHA-256 pin for sources. |
| `--site-work` | Path, `none` | Pinned site-bound execution manifest. |
| `--site-work-sha256` | string, `none` | Independent SHA-256 pin for site work. |
| `--collector-closure` | Path, `none` | Pinned collector closure record. |
| `--collector-closure-sha256` | string, `none` | Independent SHA-256 pin for collector closure. |
| `--merge-receipt` | Path, `none` | Physical merge lineage receipt. |
| `--merge-receipt-sha256` | string, `none` | Independent SHA-256 pin for merge receipt. |
| `--merge-verification` | Path, `none` | Exhaustive sparse comparison receipt. |
| `--merge-verification-sha256` | string, `none` | Independent SHA-256 pin for merge verification. |

Inspect its syntax before use:

```sh
./hadronization collection admit --help
```

Source: [pipeline/query/collection.py](../pipeline/query/collection.py).

### `./hadronization merge build`

Write block-resolved sparse partitions and merge receipts.

**Side effects:** Local-mutating.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--index` | Path, **required** | Collection index JSON. |
| `--expected-index-sha256` | string, **required** | Independent SHA-256 pin for index. |
| `--output` | Path, **required** | Destination. Construction normally requires a new path. |

Inspect its syntax before use:

```sh
./hadronization merge build --help
```

### `./hadronization merge verify`

Compare merged contents with parents. --verification-output writes a new receipt.

**Side effects:** Read-only unless receipt requested.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--index` | Path, **required** | Collection index JSON. |
| `--expected-index-sha256` | string, **required** | Independent SHA-256 pin for index. |
| `--merge-receipt` | Path, **required** | Physical merge lineage receipt. |
| `--merge-receipt-sha256` | string, **required** | Independent SHA-256 pin for merge receipt. |
| `--verification-output` | Path, `none` | New file for the merge verification receipt. |

Inspect its syntax before use:

```sh
./hadronization merge verify --help
```

Source: [pipeline/query/merge.py](../pipeline/query/merge.py).

### `./hadronization fine`

Audit all signed heavy identities in a merged version 2.5 collection and optionally export the occupied cells of one signed species. This command reads the sparse and exact support through the checked collection reader; it does not change the collection.

**Side effects:** Writes one new JSON inventory.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--index` | Path, **required** | Merged version 2.5 collection index. |
| `--index-sha256` | string, **required** | Independent SHA-256 pin for that index. |
| `--pdg` | signed integer, none | Include every occupied fine kinematic cell for this signed species. |
| `--output` | Path, **required** | New inventory JSON path. |

The command compares per-species final and pair weighted totals with exact accepted rows by tune and original block. It reports zero rows for an unobserved catalog entry.

Source: [pipeline/query/fine.py](../pipeline/query/fine.py).

### `./hadronization condor prepare`

Prepare an inert pinned source and scheduler bundle.

**Side effects:** Local-mutating.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--acquisition` | Path, **required** | Accepted analyzed-input acquisition inventory. |
| `--expected-acquisition-sha256` | string, **required** | Independent SHA-256 pin for acquisition. |
| `--dictionary` | Path, **required** | Campaign-wide signed-PDG dictionary. |
| `--expected-dictionary-sha256` | string, **required** | Independent SHA-256 pin for dictionary. |
| `--analysis` | Path, **required** | Construction analysis frozen into the worker bundle; use `config/analysis-all-origin.json` for new construction. |
| `--expected-analysis-sha256` | string, **required** | Independent SHA-256 pin for the selected analysis file. |
| `--output` | Path, **required** | Destination. Construction normally requires a new path. |

Inspect its syntax before use:

```sh
./hadronization condor prepare --help
```

### `./hadronization condor bind-site`

Check measured admission and write a new site-bound bundle.

**Side effects:** Local-mutating.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--bundle` | Path, **required** | Prepared immutable bundle directory. |
| `--pack` | Path, **required** | Qualified Linux binary-pack tar. |
| `--admission` | Path, **required** | Independent measured site admission JSON. |
| `--output` | Path, **required** | Destination. Construction normally requires a new path. |
| `--expected-bundle-sha256` | string, **required** | Independent SHA-256 pin for bundle. |
| `--expected-pack-sha256` | string, **required** | Independent SHA-256 pin for pack. |
| `--expected-admission-sha256` | string, **required** | Independent SHA-256 pin for admission. |

Inspect its syntax before use:

```sh
./hadronization condor bind-site --help
```

### `./hadronization condor preflight`

Check source/runtime/storage bindings. --full-input-hash reads all ROOT bytes.

**Side effects:** Read-only inputs, local scratch.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--work` | Path, **required** | Site-bound work manifest. |
| `--expected-work-sha256` | string, **required** | Independent SHA-256 pin for work. |
| `--source-tar` | Path, **required** | Frozen source archive. |
| `--pack-tar` | Path, `none` | Qualified binary-pack archive. |
| `--full-input-hash` | flag, `false` | Hash all accepted ROOT bytes during preflight. |

Inspect its syntax before use:

```sh
./hadronization condor preflight --help
```

### `./hadronization condor screen-plan`

Write a representative source plan spanning every tune/block.

**Side effects:** Local-mutating.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--work` | Path, **required** | Site-bound work manifest. |
| `--expected-work-sha256` | string, **required** | Independent SHA-256 pin for work. |
| `--expected-sources` | Path, **required** | Independent ordered expected-source list. |
| `--input-root` | Path, `none` | Accepted analyzed-input directory. |

Inspect its syntax before use:

```sh
./hadronization condor screen-plan --help
```

### `./hadronization condor worker`

Run one immutable attempt using a transferred fixed binary.

**Side effects:** Local and persistent mutation.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--work` | Path, **required** | Site-bound work manifest. |
| `--expected-work-sha256` | string, **required** | Independent SHA-256 pin for work. |
| `--ordinal` | int, **required** | Query shard ordinal. |
| `--attempt` | int, **required** | Unique attempt number. Query workers accept 0–2. |
| `--source-tar` | Path, **required** | Frozen source archive. |
| `--source-facts` | Path, `source-files.json` | Source-file hash inventory. |
| `--pack-tar` | Path, **required** | Qualified binary-pack archive. |

Inspect its syntax before use:

```sh
./hadronization condor worker --help
```

### `./hadronization condor collect`

Verify externally accepted attempts and publish exact closure.

**Side effects:** Persistent mutation.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--work` | Path, **required** | Site-bound work manifest. |
| `--expected-work-sha256` | string, **required** | Independent SHA-256 pin for work. |
| `--expected-sources` | Path, **required** | Independent ordered expected-source list. |
| `--source-tar` | Path, **required** | Frozen source archive. |
| `--pack-tar` | Path, **required** | Qualified binary-pack archive. |
| `--pins` | Path, **required** | Externally accepted query-attempt content pins. |
| `--expected-pins-sha256` | string, **required** | Independent SHA-256 pin for pins. |

Inspect its syntax before use:

```sh
./hadronization condor collect --help
```

### `./hadronization condor collect-screen`

Publish an explicitly TEST_ONLY screened collection.

**Side effects:** Persistent mutation.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--work` | Path, **required** | Site-bound work manifest. |
| `--expected-work-sha256` | string, **required** | Independent SHA-256 pin for work. |
| `--expected-sources` | Path, **required** | Independent ordered expected-source list. |
| `--source-tar` | Path, **required** | Frozen source archive. |
| `--pack-tar` | Path, **required** | Qualified binary-pack archive. |
| `--pins` | Path, **required** | Externally accepted query-attempt content pins. |
| `--expected-pins-sha256` | string, **required** | Independent SHA-256 pin for pins. |
| `--screen-plan` | Path, **required** | Pinned representative input plan. |
| `--expected-screen-plan-sha256` | string, **required** | Independent SHA-256 pin for screen plan. |

Inspect its syntax before use:

```sh
./hadronization condor collect-screen --help
```

### `./hadronization condor render-collector`

Write a separate pinned collector submit directory.

**Side effects:** Local-mutating.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--bundle` | Path, **required** | Prepared immutable bundle directory. |
| `--expected-bundle-sha256` | string, **required** | Independent SHA-256 pin for bundle. |
| `--pins` | Path, **required** | Externally accepted query-attempt content pins. |
| `--expected-pins-sha256` | string, **required** | Independent SHA-256 pin for pins. |
| `--output` | Path, **required** | Destination. Construction normally requires a new path. |

Inspect its syntax before use:

```sh
./hadronization condor render-collector --help
```

### `./hadronization condor stage-dag`

Copy a sealed production DAG into fresh writable launch storage.

**Side effects:** Local-mutating.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--bundle` | Path, **required** | Prepared immutable bundle directory. |
| `--expected-bundle-sha256` | string, **required** | Independent SHA-256 pin for bundle. |
| `--output` | Path, **required** | Destination. Construction normally requires a new path. |

Inspect its syntax before use:

```sh
./hadronization condor stage-dag --help
```

### `./hadronization condor stage-screen-dag`

Stage the pinned representative DAG.

**Side effects:** Local-mutating.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--bundle` | Path, **required** | Prepared immutable bundle directory. |
| `--expected-bundle-sha256` | string, **required** | Independent SHA-256 pin for bundle. |
| `--screen-plan` | Path, **required** | Pinned representative input plan. |
| `--expected-screen-plan-sha256` | string, **required** | Independent SHA-256 pin for screen plan. |
| `--output` | Path, **required** | Destination. Construction normally requires a new path. |

Inspect its syntax before use:

```sh
./hadronization condor stage-screen-dag --help
```

Source: [pipeline/query/condor.py](../pipeline/query/condor.py).

### `./hadronization reduce run`

Evaluate native statistics and write typed numerical ROOT and exports.

**Side effects:** Local-mutating.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--collection-index` | Path, **required** | Merged or explicitly synthetic collection locator. |
| `--collection-index-sha` | string, **required** | Independent SHA-256 pin for collection index. |
| `--expected-sources` | Path, **required** | Independent ordered expected-source list. |
| `--expected-sources-sha` | string, **required** | Independent SHA-256 pin for sources. |
| `--analysis` | Path, optional | Downstream analysis JSON. An omitted path requires the hash of a shipped default. |
| `--analysis-sha` | string, **required** | Independent SHA-256 pin for analysis. |
| `--request` | Path, `none` | Optional exact numerical request JSON. Requires its hash. |
| `--request-sha` | string, `none` | Independent SHA-256 pin for request. |
| `--work-root` | Path, **required** | Existing writable build and execution scratch directory. |
| `--output-dir` | Path, **required** | New numerical output directory. |
| `--site-work` | Path, `none` | Pinned site-bound execution manifest. |
| `--site-work-sha` | string, `none` | Independent SHA-256 pin for site work. |
| `--collector-closure` | Path, `none` | Pinned collector closure record. |
| `--collector-closure-sha` | string, `none` | Independent SHA-256 pin for collector closure. |
| `--merge-receipt` | Path, `none` | Physical merge lineage receipt. |
| `--merge-receipt-sha` | string, `none` | Independent SHA-256 pin for merge receipt. |
| `--merge-verification` | Path, `none` | Exhaustive sparse comparison receipt. |
| `--merge-verification-sha` | string, `none` | Independent SHA-256 pin for merge verification. |
| `--tunes` | string list, `none` | Requested tune list. Must match full domain for research results. |
| `--profile-id` | string, `inclusive` | Requested profile ID. |
| `--activity-id` | string, `none` | Requested charged-light activity ID. |
| `--reference-tune` | string, `MONASH` | Reference for tune ratios. |
| `--charm-trigger` | int, `421` | Charm-meson PDG, 421 or 411. Choices: `421`, `411`. |
| `--representative` | flag, `false` | Restrict a synthetic request. Refused for full research results. |

If you omit `--analysis`, its required SHA-256 must match `config/analysis.json` or `config/analysis-all-origin.json`.
The first configuration interprets version 2.2 collections; the second interprets version 2.5 collections.
The command checks the construction configuration separately and rejects incompatible interpretations.
The published result specifies `config/analysis-individual-species.json` and its independent hash.
Specify both `--analysis` and `--analysis-sha` for this recipe, the hard-root control or a modified configuration.

Inspect its syntax before use:

```sh
./hadronization reduce run --help
```

### `./hadronization reduce verify`

Check numerical ROOT and report, or a portable numerical package.

**Side effects:** Preserves scientific inputs; writes temporary export-verification files under `TMPDIR`.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--mode` | string, `producer` | Producer checks execution. Portable checks self-contained results. Choices: `producer`, `portable`. |
| `--root` | Path, `none` | Numerical ROOT input. Producer mode also requires its report and report hash. |
| `--report` | Path, `none` | Numerical report JSON. |
| `--report-sha` | string, `none` | Independent SHA-256 pin for report. |
| `--package-dir` | Path, `none` | Numerical portable package directory. |
| `--package-manifest-sha` | string, `none` | Independent SHA-256 pin for package manifest. |

Inspect its syntax before use:

```sh
./hadronization reduce verify --help
```

### `./hadronization reduce explain`

Perform the same verification and report resolved provenance.

**Side effects:** Preserves scientific inputs; writes temporary export-verification files under `TMPDIR`.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--mode` | string, `producer` | Producer checks execution. Portable checks self-contained results. Choices: `producer`, `portable`. |
| `--root` | Path, `none` | Numerical ROOT input. Producer mode also requires its report and report hash. |
| `--report` | Path, `none` | Numerical report JSON. |
| `--report-sha` | string, `none` | Independent SHA-256 pin for report. |
| `--package-dir` | Path, `none` | Numerical portable package directory. |
| `--package-manifest-sha` | string, `none` | Independent SHA-256 pin for package manifest. |

Inspect its syntax before use:

```sh
./hadronization reduce explain --help
```

Source: [pipeline/reduce/public_v4.py](../pipeline/reduce/public_v4.py).

### `./hadronization reduce compare-triggers`

Derive paired-block ratios of trigger-normalized balancing yields from verified numerical ROOT. This command writes a new ROOT companion and scratch files. It refuses an existing output path.

| Option | Type and default | Meaning |
| --- | --- | --- |
| `--numerics-root` | Path, required | Parent numerical ROOT. |
| `--expected-root-sha256` | String, required | Independent physical parent pin. |
| `--expected-value-sha256` | String, required | Independent parent value digest. |
| `--recipe` | Path, `config/trigger-comparison.json` | Signed comparison recipe. |
| `--recipe-sha256` | String, required | Independent recipe file pin. |
| `--work-root` | Path, required | Writable verification scratch. |
| `--output` | Path, required | New numerical ROOT path. |

See [trigger comparison](workflow.md#compare-trigger-samples) for an executable example and [science](science.md#comparison-between-trigger-species) for its interpretation.

### `./hadronization reduce compare-baryon-meson`

Sum all eligible retained fine species into baryon and meson balancing yields for four trigger species. The command verifies the parent numerical archive and family products, applies the native joint-block estimator, and writes a new typed ROOT companion. It refuses existing output paths.

| Option | Type and default | Meaning |
| --- | --- | --- |
| `--numerics-root` | Path, required | Parent numerical ROOT. |
| `--expected-root-sha256` | String, required | Independent physical parent pin. |
| `--expected-value-sha256` | String, required | Independent parent value digest. |
| `--family-products` | Path, required | Directory containing verified fine and shared primitives. |
| `--family-manifest-sha256` | String, required | Independent pin for `family-products/manifest.json`. |
| `--recipe` | Path, `config/baryon-meson-comparison.json` | Profile and trigger order. |
| `--recipe-sha256` | String, required | Independent recipe file pin. |
| `--work-root` | Path, required | Writable verification scratch. |
| `--output` | Path, required | New typed ROOT companion. |
| `--csv-output` | Path, none | Optional compact table at the named new path. |

See [summed baryon-to-meson comparison](workflow.md#compare-summed-baryon-and-meson-yields) for an executable example.

### `./hadronization plot list`

The same source flags apply to `plot render` and `plot verify`. The default is the paper. For a study or copied package add `--results DIR --sha256 PIN`. To render, add `--output NEW_DIR`. Select one or more `--page STEM` entries from the list. The same selector accepts a filename ending in `.png` or `.pdf`. For saved results, `--role ROLE` selects groups. Use either page or role selection. The legacy `--figure` spelling in the low-level renderer denotes a role.

For paper packages, `plot list` reports what the current recipes render. `results list` reports files in the supplied package. Both accept `--legacy-roles` to group their signed pages under `balancing.full_flavour`. The default lists each page separately. Both layouts count each page once.

For a study, `--tune NAME`, `--profile ID` and `--reference NAME` control the catalogue and rendering. Repeat tune and profile selectors as needed. Profile selection excludes separate projections. A directory produces verified pairs. A study PDF collects the same selected pages for reading. Verify a directory with `plot verify DIR --figure-sha FIGURE_PIN` and the original source flags.

List published figure roles from the saved drawing index using Python's
standard library. Pass `--results` and
`--result-manifest-sha256` to inspect an independent sample or package.
The independent catalog labels renderable roles under
`available_figure_roles` and shipped pages under `shipped_figure_roles`.
Use `--plot-config` to discover roles for another independent style.
Comparison roles require their saved numerical or family inputs.

### `./hadronization plot render-cold`

Render verified numerical ROOT and publish matching PDFs and PNGs at 300 dpi.
Use `--results published`, a saved sample, a pinned portable package, or the
explicit numerical ROOT and both numerical pins. Select repeatable `--role`
values or select exact `--page` names with `--results`. For old scripts the role `balancing.full_flavour` expands to the signed-count pages. Independent packages can render supported roles
for the first time into a fresh `--output` directory.
When reading a portable package, put new output and all work directories
outside the package. Plot commands resolve explicit relative paths from
the invoking directory.

**Side effects:** Local-mutating.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--page` | Repeatable stem | Requires `--results`. Choose pages or roles, never both. |
| `--balance` | Path, optional with explicit ROOT | Full-flavour JSON or gzip. Include the balance role if selecting roles. Saved results supply their own companion. |
| `--expected-balance-sha256` | SHA-256 | Supply together with `--balance`. |
| `--numerics-root` | Path, required without `--results` | Self-contained numerical ROOT input. |
| `--expected-root-sha256` | string, required with `--numerics-root` | Independent physical numerical-ROOT SHA-256. |
| `--expected-value-sha256` | string, required with `--numerics-root` | Independent decoded numerical-value digest. |
| `--trigger-comparison-root` | Path, none | Optional numerical companion from `reduce compare-triggers`. |
| `--expected-trigger-comparison-sha256` | String, none | Required physical pin when the companion is supplied. |
| `--baryon-meson-comparison-root` | Path, none | Optional companion from `reduce compare-baryon-meson`. |
| `--expected-baryon-meson-comparison-sha256` | String, none | Required physical pin when the baryon/meson companion is supplied. |
| `--family-products` | Path, none | Verified fine/shared product directory required with the baryon/meson companion. |
| `--family-manifest-sha256` | String, none | Independent family-product manifest pin. |
| `--expected-manifest-sha256` | string, `none` | Optional independent figure-manifest SHA-256. |
| `--results` | Source, none | Published release, saved sample or pinned portable package. Replaces explicit ROOT and companion paths and pins. |
| `--result-manifest-sha256` | SHA-256, see `results` | Trusted package manifest or sample reduce receipt digest. |
| `--role`, `--figure` | Repeatable role, all by default | Select roles from `plot list`. |
| `--plot-config` | Path, source style by default | Exact presentation JSON used by the renderer. With explicit ROOT, the default is chosen for the numerical payload. |
| `--work-dir` | Path, **required** | Writable archive or renderer scratch. |
| `--output` | Path, **required** | Figure package root with `pdfs/`, `pngs/` and non-image companions. |

Inspect its syntax before use:

```sh
./hadronization plot render-cold --help
```

### `./hadronization plot verify-render-cold`

Reopen every canvas in the selected output and verify the figure payload
against the saved numerical authority and requested style. This includes
PDF/PNG checks and an attestation in scratch.
Use this check for output produced by the current renderer. For the shipped
archive use `package verify`. For original drawing provenance use
[`plot verify-historical`](usage.md). Keep renderer caches and attestations
outside the package.
For a selected output, the verifier uses its manifest roles when no roles
are specified. Supply the same `--plot-config` used for a styled render.

**Side effects:** Local-mutating cache.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--results`, `--result-manifest-sha256` | Source and pin, see `plot render-cold` | Use saved results with the same trust rules as for rendering. |
| `--role`, `--figure` | Repeatable role, optional | Select the stored role scope explicitly. |
| `--page` | Repeatable stem | Requires `--results`. Choose pages or roles, never both. |
| `--balance` | Path, optional with explicit ROOT | Full-flavour JSON or gzip. Include the balance role if selecting roles. Saved results supply their own companion. |
| `--expected-balance-sha256` | SHA-256 | Supply together with `--balance`. |
| `--numerics-root` | Path, required without `--results` | Self-contained numerical ROOT input. |
| `--expected-root-sha256` | string, required with `--numerics-root` | Independent physical numerical-ROOT SHA-256. |
| `--expected-value-sha256` | string, required with `--numerics-root` | Independent decoded numerical-value digest. |
| `--trigger-comparison-root` | Path, none | Optional numerical companion from `reduce compare-triggers`. |
| `--expected-trigger-comparison-sha256` | String, none | Required physical pin when the companion is supplied. |
| `--baryon-meson-comparison-root` | Path, none | Optional companion from `reduce compare-baryon-meson`. |
| `--expected-baryon-meson-comparison-sha256` | String, none | Required physical pin when the baryon/meson companion is supplied. |
| `--family-products` | Path, none | Verified fine/shared product directory required with the baryon/meson companion. |
| `--family-manifest-sha256` | String, none | Independent family-product manifest pin. |
| `--expected-manifest-sha256` | string, `none` | Optional independent figure-manifest SHA-256. |
| `--plot-config` | Path, source style by default | Exact presentation JSON used during rendering. With explicit ROOT, the default is chosen for the numerical payload. |
| `--work-dir` | Path, **required** | Writable archive or renderer scratch. |
| `--output` | Path, **required** | Figure package root with `pdfs/`, `pngs/` and non-image companions. |

Inspect its syntax before use:

```sh
./hadronization plot verify-render-cold --help
```

Without an explicit companion option, verification uses the companion bound by the figure manifest, if present.

### `./hadronization plot verify-review-packet`

Check synthetic figure display coverage. This does not qualify research data.

**Side effects:** Local-mutating cache.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--numerics-root` | Path, **required** | Self-contained numerical ROOT input. |
| `--expected-root-sha256` | string, **required** | Independent physical numerical-ROOT SHA-256. |
| `--expected-value-sha256` | string, **required** | Independent decoded numerical-value digest. |
| `--expected-manifest-sha256` | string, `none` | Optional independent figure-manifest SHA-256. |
| `--plot-config` | Path, `config/plot.json` | Exact presentation JSON used by the renderer. |
| `--work-dir` | Path, **required** | Writable archive or renderer scratch. |
| `--output` | Path, **required** | Figure package root with `pdfs/`, `pngs/` and non-image companions. |

Inspect its syntax before use:

```sh
./hadronization plot verify-review-packet --help
```

Source: [pipeline/plot/run.py](../pipeline/plot/run.py).

### `./hadronization package build`

Copy exact numerical and figure files into a new package.

**Side effects:** Local-mutating.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--numerical` | Path, **required** | Numerical package directory. |
| `--numerical-manifest-sha256` | string, **required** | Independent SHA-256 pin for numerical manifest. |
| `--figures` | Path, **required** | Figure directory. |
| `--figure-manifest-sha256` | string, **required** | Independent SHA-256 pin for figure manifest. |
| `--plot-config` | Path, `none` | Exact presentation JSON used by the renderer. |
| `--output` | Path, **required** | Destination. Construction normally requires a new path. |

Inspect its syntax before use:

```sh
./hadronization package build --help
```

### `./hadronization package verify`

Verify exact package membership, payload hashes and numerical identities.
The pinned releases use archived renderer identities. Fresh packages also
undergo live rendering checks. See [reproduction](reproducibility.md).
This deeper verification needs the ROOT, compiler and PDF/PNG runtime
described in [installation](installation.md). For byte verification of the
shipped 300M package with Python alone, use `results verify --results published`.

**Side effects:** Local-mutating cache.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--package` | Path, **required** | Final collaboration package directory. |
| `--manifest-sha256` | string, **required** | Independent SHA-256 pin for manifest. |
| `--work-dir` | Path, **required** | Writable archive or renderer scratch. |

Inspect its syntax before use:

```sh
./hadronization package verify --help
```

Source: [pipeline/release.py](../pipeline/release.py).

### `python3 pipeline/generate/runtime.py`

Resolve dependencies. shell prints exports, json prints a record and check reports status.

**Side effects:** Read-only.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `command` | string, **required** | Select one of the listed operations. Choices: `shell`, `json`, `check`. |
| `--require-root` | flag, `false` | Fail if ROOT is unavailable. |
| `--require-pythia` | flag, `false` | Fail if PYTHIA is unavailable. |

Inspect its syntax before use:

```sh
python3 pipeline/generate/runtime.py --help
```

Source: [pipeline/generate/runtime.py](../pipeline/generate/runtime.py).

### `python3 pipeline/generate/submit.py plan`

Plan generation. --output writes JSON. --build builds. --submit reserves and submits.

**Side effects:** Read-only by default.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--purpose` | string, `inventory` | Use `inventory`, `continuation` or `recovery`. The frozen campaign rejects `new`. Start a separate sample with `sample init`. |
| `--output` | Path, `none` | Destination. Construction normally requires a new path. |
| `--submit` | flag, `false` | Explicit scheduler contact after nonempty plan and reservation checks. |
| `--build` | flag, `false` | Build executables for a nonempty generation plan. |
| `--producer` | Path, `none` | Producer executable override. |
| `--validator` | Path, `none` | Raw validator executable override. |
| `--raw-root` | Path, `none` | Root for manifest-relative raw files. |
| `--work-root` | Path, `none` | Writable build and execution scratch. |
| `--raw-manifest` | Path, `none` | Raw accepted manifest override. |
| `--attempts` | Path, `none` | Attempt ledger. |
| `--verify-accepted-sha256` | flag, `false` | Hash accepted raw files instead of observing size alone. |

Inspect its syntax before use:

```sh
python3 pipeline/generate/submit.py plan --help
```

### `python3 pipeline/generate/submit.py build`

Compile requested producer or validator binaries.

**Side effects:** Local-mutating.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--component` | string, `all` | Choose validator, producer or both. Choices: `validator`, `producer`, `all`. |
| `--producer` | Path, `none` | Producer executable override. |
| `--validator` | Path, `none` | Raw validator executable override. |

Inspect its syntax before use:

```sh
python3 pipeline/generate/submit.py build --help
```

### `python3 pipeline/generate/submit.py worker`

Execute a reserved generation attempt and publish validated raw output.

**Side effects:** Local and persistent mutation.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--tune` | string, **required** | Tune of the reserved generation attempt. |
| `--logical-id` | int, **required** | Select a logical source ID. |
| `--attempt` | int, **required** | Generation attempt in the campaign domain; the shipped domain is 0–9. |
| `--seed` | int, **required** | Deterministic attempt seed. |
| `--card-sha256` | string, **required** | Independent SHA-256 pin for card. |
| `--effective-card-sha256` | string, **required** | Independent SHA-256 pin for effective card. |
| `--producer-sha256` | string, **required** | Independent SHA-256 pin for producer. |
| `--validator-sha256` | string, **required** | Independent SHA-256 pin for validator. |
| `--repository-commit` | string, **required** | Expected committed generator source. |
| `--raw-root` | string, **required** | Root for manifest-relative raw files. |
| `--work-root` | string, **required** | Writable build and execution scratch. |
| `--producer-path` | string, **required** | Worker producer executable. |
| `--validator-path` | string, **required** | Worker validator executable. |

Inspect its syntax before use:

```sh
python3 pipeline/generate/submit.py worker --help
```

### `python3 pipeline/generate/submit.py record-outcome`

Record a held or failed preworker attempt outcome.

**Side effects:** Persistent mutation.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--tune` | string, **required** | Tune of the reserved generation attempt. |
| `--logical-id` | int, **required** | Select a logical source ID. |
| `--attempt` | int, **required** | Generation attempt in the campaign domain; the shipped domain is 0–9. |
| `--state` | string, **required** | Record a held or failed preworker outcome. Choices: `held`, `failed`. |
| `--reason` | string, **required** | Required outcome explanation. |
| `--work-root` | Path, `none` | Writable build and execution scratch. |

Inspect its syntax before use:

```sh
python3 pipeline/generate/submit.py record-outcome --help
```

Source: [pipeline/generate/submit.py](../pipeline/generate/submit.py).

### `python3 pipeline/generate/study_contract.py`

check compares generated header bytes. generate writes the selected header output.

**Side effects:** Read-only check or source mutation.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `command` | string, **required** | Select one of the listed operations. Choices: `generate`, `check`. |
| `--output` | Path, `pipeline/generate/study_contract.hpp` | Header to compare in `check` mode or write, replacing existing bytes, in `generate` mode. |

Inspect its syntax before use:

```sh
python3 pipeline/generate/study_contract.py --help
```

Source: [pipeline/generate/study_contract.py](../pipeline/generate/study_contract.py).

### `python3 pipeline/query/site_probe.py`

Measure the execute-node environment and bulk/control no-replace publication. Requires allocated endpoints.

**Side effects:** Persistent probe writes.

| Option or argument | Type and default | Meaning |
| --- | --- | --- |
| `--input-root` | Path, **required** | One accepted analyzed ROOT file, not a directory. |
| `--input-sha256` | string, **required** | Independent SHA-256 pin for input. |
| `--bulk-root` | Path, **required** | Allocated persistent bulk endpoint. |
| `--control-root` | Path, **required** | Separate protected control endpoint. |
| `--root-config` | string, **required** | ROOT configuration executable. |
| `--cxx` | string, **required** | Compiler executable. |
| `--pythia-config` | string, **required** | PYTHIA configuration executable. |
| `--cvmfs-path` | Path, **required** | Required CVMFS location. |
| `--site-conf` | Path, **required** | Site file used for the probe. |
| `--expected-almalinux-version` | string, **required** | Exact expected OS minor version. |
| `--expected-image-path` | Path, **required** | Exact execute-node image path. |

Inspect its syntax before use:

```sh
python3 pipeline/query/site_probe.py --help
```

Source: [pipeline/query/site_probe.py](../pipeline/query/site_probe.py).

## Option coupling and return codes

- `analyze verify` accepts a plan or an explicit ROOT/receipt pair. A lone receipt is not a complete shard.

- `query census` and `collection create` require equal-length ordered input and hash lists.

- Collection admission requires path/hash pairs together. A merged collection requires its merge receipt.

- Full reduction requires site-work and collector closure. An optional explicit request requires `--request-sha`.

- `reduce verify` and `reduce explain` accept either ROOT/report/report-hash inputs or package-directory/package-manifest-hash inputs.

- Figure verification uses the same numerical hashes and presentation configuration as rendering.

- Package construction must receive the exact configuration used for its figure directory.

Successful commands return zero. Argument-parser errors normally return 2. Scientific and file-contract failures normally return 2 outside the Condor boundary. Query transient operating-system failures can return 75. Condor uses 42 for deterministic failure and 75 for classified transient failure.

## Merged ROOT downloads

### `python3 data/fetch-merged.py`

This helper reads `data/merged-download.json`. It restores complete ROOT bytes from GitHub release assets without invoking the analysis pipeline.

| Option | Default | Effect |
| --- | --- | --- |
| `--output DIRECTORY` | `data/work/merged` | Destination for ROOT files and a `.parts` cache |
| `--local-parts DIRECTORY` | Unset | Read existing transfer parts instead of contacting GitHub |
| `--verify-only` | False | Check final files without downloading or writing |
| `-h`, `--help` | Unset | Show help and exit |

The default command contacts GitHub and writes local files. It preserves different existing outputs by refusing the operation. See [download instructions](../data/README.md#download-merged-root) for storage needs and restart behavior.
