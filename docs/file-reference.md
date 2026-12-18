# File reference

Use [architecture](architecture.md) to trace one plotted point or extend a study. This map groups source files by the stage that calls them. From the checkout, `git ls-files -- pipeline config tests` lists tracked sources and fixtures. For deployed results use the [package catalogue](#distributed-scientific-results-and-data-access).

## Entry points and metadata

| Start here | Responsibility |
| --- | --- |
| [hadronization](../hadronization) | Command dispatch, aliases, environment checks, tests and cleanup. Follow `run` to `study run` and `run --paper` to `paper reproduce`. |
| [setup.sh](../setup.sh) and [generate/runtime.py](../pipeline/generate/runtime.py) | Shell setup and runtime resolution for builders and workers. |
| [pipeline/locations.py](../pipeline/locations.py) and [provenance/current.json](../provenance/current.json) | Resolve local data paths and check independent inventory identities. `./hadronization data inspect` prints the active locations. |
| [pipeline/dataset.py](../pipeline/dataset.py) | Plan independent samples and validate receipts through generation, analysis, query, merge, reduction, plotting and packaging. |
| [pipeline/results.py](../pipeline/results.py) and [pipeline/release.py](../pipeline/release.py) | Open saved results, list roles, export points and covariance keys, build packages and check their exact membership. |

[README.md](../README.md) introduces the project. [CITATION.cff](../CITATION.cff) provides citation metadata. [.gitattributes](../.gitattributes) protects checksum-bound bytes and [.gitignore](../.gitignore) excludes local settings, caches and build outputs.

## Public documentation

* [Installation](installation.md), [site setup](usage.md), [quickstart](quickstart.md) and [command reference](cli-reference.md) cover dependencies, commands and side effects.
* [Studies](studies.md), [intake](intake.md), [acceptance](acceptance.md) and [projections](projections.md) describe sample inputs, selections, saved counts and comparisons.
* [Paper](paper.md), [workflow](workflow.md) and [independent samples](independent-samples.md) cover reproduction, production stages and separate campaigns.
* [Configuration](configuration.md), [data model](data-model.md), [science](science.md) and [reproducibility](reproducibility.md) cover contracts, estimators and verification.
* [plot_uncertainty.py](examples/plot_uncertainty.py) plots a filtered point export. [test-only-uncertainty.json](examples/test-only-uncertainty.json) supplies synthetic input.

## Configuration

Paths below are relative to [config/](../config). See [configuration](configuration.md) before changing a recipe.

| Files | Consumers and scope |
| --- | --- |
| `site.example.conf`, `locations.example.json` | Templates for runtime and submission settings in `site.conf` and data locators in `locations.local.json`. |
| `study.json`, `tunes/*.cmnd` | Generator and raw validators. The study defines the signed-state registry and raw compatibility rules. Command cards define MONASH, JUNCTIONS and CLOSEPACKING. |
| `analysis.json`, `query.json`, `analysis-family.json`, `associate-family-runtime.json` | Base selection and retained support definitions, plus the version 2.3 family request and its 74-member contract. |
| `analysis-all-heavy.json`, `query-all-heavy.json`, `analysis-all-origin.json`, `query-all-origin.json` | Version 2.4 broad fine-species retention and version 2.5 trigger origins and generic pairs. |
| `analysis-individual-species.json`, `grouping-individual-species.json` | Inclusive paper reduction preserving 202 signed singleton states. `associate-family-runtime-all-heavy.json` implements the 82-to-42 grouping. `grouping-xi-star-only.example.json` demonstrates a subset. |
| `heavy-catalog.json`, `heavy-hadron-classification.json` | Signed species, charge and valence identities, plus the independent PYTHIA classification for baryon and meson sums. |
| `analysis-hard-root-control.json`, `analysis-pt-1-0p15.json` | Selected-hard control and endpoint-inclusive trigger and associate minima of 1.0 and 0.15 GeV/c. |
| `plot.json`, `plot-all-tune.json`, `plot-dplus.json` | Default ROOT presentation, all-tune correlations and the D+ preset for compatible numerical inputs. See [changing a style](architecture.md#change-a-style). |

## Public data

The [data guide](../data/README.md) explains acquisition and retention. `data/campaign.json` defines the accepted campaign, `data/attempts.csv` records ordered job outcomes and `data/raw_manifest.jsonl` binds the accepted raw files, sizes, hashes and original blocks. See [distributed results](#distributed-scientific-results-and-data-access) for the downstream records.

## Generation

In [pipeline/generate/](../pipeline/generate), `submit.py` plans, builds and reserves attempts. `producer.cpp` runs PYTHIA and `validate_raw.cpp` checks raw physics and metadata. Both use `physics.hpp` for particle, event, seed and activity rules and `sha256.hpp` for hashing. `study_contract.py` checks or generates `study_contract.hpp` from the study definition. `activity-eta.patch` records the generator change for charged activity.

`independent.py` uses the ordinary producer and validator for independent samples. `independent_condor.py` binds scheduler plans and approvals, releases held jobs and collects verified outputs.

## Analysis

In [pipeline/analyze/](../pipeline/analyze), `run.py` plans campaign shards and manages receipts. `analyze.cpp` writes and verifies typed rows. For study inputs `intake.py` builds and calls `intake.cpp` to validate raw events and preserve ordered event and block identities. Compatible analyzed inputs enter the scan directly.

## Tune studies

Paths below are relative to [pipeline/epjc/](../pipeline/epjc). See [trace a run](architecture.md#trace-a-run-from-events-to-one-page) for commands and the resulting files.

| Follow the calculation | Responsibility |
| --- | --- |
| [study.py](../pipeline/epjc/study.py), `selection.py` | Verify inputs, resolve windows, run the stages, compare overlapping results and publish the study manifest. |
| `scan.py`, `acceptance.cpp` | Compile and run the event scan for signed block counts and optional projection cells. |
| `sample.py`, [analysis.py](../pipeline/epjc/analysis.py), `estimator.py` | Assign activity classes and reduce trigger and partner counts to correlated estimates with support and uncertainty statuses. |
| [observables.py](../pipeline/epjc/observables.py) | Share signed partner identities, support domains, field names and integer activity bounds between exports and figures. |
| `compare.py`, `projections.py`, `projection_compare.py` | Export balance estimates and independent tune differences, reduce projection cells and compare projection estimates. |
| `study_figures.py`, `study_plot.py` | Map saved estimates to panels, select pages and tune groups, draw them and verify paired exports. |
| `cli.py`, `published.py`, `extract_mixed.py`, `supplement.py` | Authenticate the paper's signed fine-yield parents and recover the additional mixed charm–beauty channels. |
| `controls.py`, `contrast.py`, `inference.py`, `standardize.py` | Check acceptance controls, compare matched block deletions across profiles, conduct inference and standardize activity comparisons. |
| `tables.py`, `points.py`, `presentation.py` | Convert the full-flavour result into tables, saved-point exports and A–D pages. |
| [workflow.py](../pipeline/epjc/workflow.py), `replay.py` | Bind A–D pages to their numerical parent and coordinate paper reduction, rendering, comparison and package verification. |

## Query and storage

In [pipeline/query/](../pipeline/query), `model.py` normalizes the request. `run.py` builds the dictionary and calls `query.cpp` to construct and check support trees and sparse histograms. The native definitions live in `row_schema.hpp`, `selection.hpp` and `sparse.hpp`.

`collection.py` admits sources and exposes sparse cells and exact support rows. `merge.py` uses `merge_sparse.hpp` to add cells by original block into one file per tune. `fine.py` independently checks all-heavy content against retained rows. `support.py` handles paths, JSON and hashes. `publication.py` publishes outputs without replacing existing destinations. `condor.py` manages distributed attempts and `site_probe.py` checks execute-node capabilities.

## Numerical reduction

In [pipeline/reduce/](../pipeline/reduce), follow these calls for the historical numerical archive.

1. `public_v4.py` admits inputs and verifies producer or portable products. `projection.py` defines requests, point keys and result schemas. `accounting.py` joins campaign, raw and attempt records.
2. `native_runner.py` builds the native tools. `native.py` reads sparse primitives and support. `support_scan.cpp` checks retained rows and accumulates moments. `native_engine.cpp` uses `statistics.hpp` for pooled ratios, class boundaries, deletions and covariance.
3. `native_v4.py` binds sources and admissions. `native_v4_result.py` assembles values and factors. `family.py` validates grouping and `family_products.py` writes [signed products](#additional-scientific-contracts). `family_product_stream.hpp` checks ordered primitive rows.
4. `archive.py` exposes the reader. `archive_v4.py` and `typed_nodes.py` handle ROOT tables, the typed value graph and checked CSV and TeX exports.

## Figures and package

Start in [pipeline/plot/cli.py](../pipeline/plot/cli.py). The saved-package route uses the following modules in [pipeline/plot/](../pipeline/plot).

| Files | Responsibility |
| --- | --- |
| [run.py](../pipeline/plot/run.py), `inputs.py`, `records.py` | Resolve pages and roles, validate configuration and read point identities, statuses and provenance. |
| [drawing.py](../pipeline/plot/drawing.py), `views.py`, `comparisons.py`, `spectra.py` | Build the drawing plan, expand views and supply comparison and G9 pages. |
| `captions.py`, `layout.py`, `style.py` | ROOT labels and geometry, plus the shared Matplotlib style for studies and A–D. |
| `renderer.py`, `render.cpp` | Serialize the drawing plan, build the renderer, draw ROOT canvases and check reopened graphs, pads, axes and text. |
| `files.py`, `images.py` | Guard paths and file identities, check PDF fonts and export full-page 300 dpi PNGs. |
| `historical.py`, `historical_worker.py`, `historical-source-index.json`, `historical-conservation.cpp` | Resolve the pinned original source and check historical figure identities and conservation. `review.py` handles review packets. |

## Tests

Run `python3 -B -m unittest discover -s tests -p 'test_study_plot.py'` for a focused module. Use `git ls-files -- 'tests/test_*.py'` for the full set and see [installation](installation.md) for runtime requirements.

* [Study tests](../tests/test_tune_study.py) cover the portable study contract. `test_intake.py`, `test_selection.py`, `test_projections.py`, `test_projection_compare.py` and `test_study_plot.py` isolate its stages.
* `test_epjc_*.py` covers the signed estimator, analysis, controls, comparisons, presentation and replay. `tests/epjc_*.py` contains separate accounting, oracle and parity checks.
* `test_query*.py`, `test_all_origin_repair.py`, `test_nonzero_chain_fixture.py` and `test_statistics_*.py` exercise pair completeness, origins, sparse storage and numerical reduction.
* [Cold plot tests](../tests/test_plot_cold.py), `test_release.py`, `test_locations.py` and `test_hygiene.py` cover figure plans, saved products, paths and repository boundaries.

## Fixtures

Run `git ls-files -- tests/fixtures` to enumerate every path. These are synthetic [test inputs](configuration.md#fixture-json).

* `nonzero_chain_v22/` and `nonzero_chain_v23/` each contain `build.py`, `oracle.py` and `mutate_merge.cpp` for constructing, independently checking and corrupting a small merge.
* `query_multitune/` contains `TEST_ONLY.md` and `expected-sources.json`. Each of `queries/shard-0000/` through `shard-0002/` contains `analysis.json`, `dictionary.json`, `layout.json`, `manifest.json`, `metadata.json`, `query.root` and `query.tsv`.
* `query_pair_population/` contains `positive-source.root` and its JSON receipt, `dictionary.json` and `expected.json`. The C++ mutations exercise missing pairs, origins, same-sign handling, family selection and companion assignment.

## Distributed scientific results and data access

These are logical paths under the default data location. Use the configured package to enumerate pages and numerical roles and to verify membership.

```sh
./hadronization data inspect
./hadronization plot list --results published
./hadronization results list --results published
./hadronization results verify --results published
```

### `data`

`analyzed-inventory.json` identifies the accepted analyzed shards and receipts. `bulk-storage.json` describes access and retention. `fetch-merged.py` uses `merged-download.json` to check and reassemble download parts without repeating the merge.

### `data/merged`

`dictionary.json` binds signed PDG ordinals to the census. `index.json` identifies the collection, support paths and sparse objects. `merge-receipt.json` and `merge-verification.json` record parent identities and domain checks.

### `data/results`

`manifest.json` binds the exact member set, file digests and numerical identity. The current package has 217 members including 71 original and 20 A–D PDF/PNG pairs. `data/accepted/manifest.json` and `data/accepted/figures/manifest.json` preserve the original selection.

### `data/results/config`

`plot.json` records the package's presentation. Copy it outside the package to try a [variant](quickstart.md#try-a-presentation-variant).

### `data/results/figures`

`manifest.json` indexes `pdfs/` and `pngs/`. The original ROOT pages also have `canvases.root` and `drawing-record.tsv.gz`. The A–D parent is `balance.json.gz`. The `tables/` directory contains `closure.csv`, `partners.csv`, `corrections.csv`, `ratios.csv`, `activity_ratios.csv` and `standardized.csv`. See the [trigger](#trigger-comparison-files) and [summed-yield](#summed-baryon-to-meson-comparison-files) companions below.

### `data/results/numerical`

`numerics.root` holds the typed results. `package-manifest.json` and `report.json` bind the archive and its scientific identities. `admission-closure.json`, `native-run-receipt.json` and `source-build-ledger.json` record admitted inputs, execution and builds.

### `data/results/numerical/exports`

`receipt.json` identifies the CSV and TeX exports. `points.csv` and `missing.csv` carry point and availability information. Accounting and T1 each have CSV and TeX forms. `overleaf-*.tex` provides the preamble, tables and compilation check.

### `tests`

[test_data_release.py](../tests/test_data_release.py) checks byte restoration, restart, read-only verification and rejection of conflicting or corrupt files.

## Additional scientific contracts

In `numerical/family-products/`, `paper-fine.root` holds signed primitives before grouping. `families.root` holds the mapped primitives and `shared.root` carries common activity and eligible-trigger counts once. `grouping-recipe.json` records the singleton mapping and `manifest.json` binds the sources, selected states and destinations.

## Trigger comparison files

`reduce compare-triggers` uses [trigger-comparison.json](../config/trigger-comparison.json) and [trigger_comparison.py](../pipeline/reduce/trigger_comparison.py) to compare signed baryon-trigger and meson-trigger yields. `figures/trigger-comparison.root` stores parents, counts, ratios and covariance for `balancing.trigger_comparison`. [Tests](../tests/test_trigger_comparison.py) cover paired cancellation, denominator validity, block identities and corruption.

## Summed baryon-to-meson comparison files

`reduce compare-baryon-meson` uses [baryon-meson-comparison.json](../config/baryon-meson-comparison.json), the heavy-hadron classification and [baryon_meson_comparison.py](../pipeline/reduce/baryon_meson_comparison.py). `figures/baryon-meson-comparison.root` stores membership, primitives, deletions, statuses and covariance. The matching CSV summarizes the four observables for each trigger and tune. [Tests](../tests/test_baryon_meson_comparison.py) check the estimator, compact export and `balancing.baryon_meson.all_triggers` geometry.
