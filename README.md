# Heavy-flavour balancing in PYTHIA 8

## Start here

- **Reproduce a figure.** Choose a role with `./hadronization plot list` and
  render it directly from the published numerical ROOT. See the [quickstart](docs/quickstart.md#reproduce-a-figure).
- **Analyze an existing dataset.** Begin with the [merged ROOT projection example](data/README.md#explore-sparse-projections).
  For exact reduction, use the [query and reduction workflow](docs/workflow.md#build-a-reusable-query)
  with the support shards as well as the merged files.
- **Generate an independent sample.** Reserve an exact event inventory and run
  the stages locally. See [independent sample setup](docs/quickstart.md#plan-an-independent-sample).

This repository measures heavy-flavour correlations and balancing yields in pp events from complete PYTHIA tune configurations. It compares MONASH, JUNCTIONS and CLOSEPACKING at a collision energy of 13.6 TeV.

The sample selects hard charm and beauty production. It is a generator-level, heavy-flavour-biased sample. It is not a minimum-bias sample or a detector-level prediction. Reported uncertainties describe finite Monte Carlo statistics only. The calculation does not evaluate systematic uncertainty, agreement with data or the effect of one isolated tune parameter.

## Repository contents

The repository contains generation, analysis, ROOT query, statistical reduction, plotting and package verification code. It also contains configuration, the accepted source inventory and small synthetic ROOT fixtures. The [result package](data/results/manifest.json) includes numerical ROOT, canvases, 71 PDFs, 71 PNGs, tables and covariance records. Download the complete merged ROOT files from the [data access guide](data/README.md#download-merged-root). Bulk raw, analyzed and query support files remain in external storage.

The source inventory records 3,000 accepted files and 300 million successful events. Each tune contributes 100 million events in ten original source blocks. The [data inventory](data/README.md) binds the distributed results and external inputs to checksums. The [sample accounting guide](docs/science.md#sample-accounting) explains the 127 discarded job attempts.

## Use the results

The [published result](data/results/manifest.json) uses inclusive pair pT and all-origin triggers. It keeps 202 signed open-heavy associate identities separate. The query retains the complete 219-state catalog, including hidden-heavy states.

The paired overview shows ground-state mesons, Lambda and Sigma states. Single-trigger figures show 28 charm and 43 beauty ground, star and prime states. The supported 82-to-42 family grouping remains available as a separate downstream interpretation.

Open the [multiplicity distribution](data/results/figures/pdfs/multiplicity.composite.pdf) or browse the [PDFs](data/results/figures/pdfs) and [PNGs](data/results/figures/pngs). Each PNG shows the full PDF page at 300 dpi. The [data guide](data/README.md) explains how to verify the package, change its presentation and download merged THnSparse files. These operations do not require event generation or merging.

## Start locally

Use a Git checkout with Python 3.9 or later and a C++17 compiler. ROOT stages require ROOT with PyROOT. Event generation requires PYTHIA 8.317. The prepared HTCondor route has stricter [runtime requirements](docs/installation.md#runtime-contract).

Run these commands from the repository root:

```sh
./hadronization --help
./hadronization doctor
python3 pipeline/generate/study_contract.py check
./hadronization generate
./hadronization clean --dry-run
```

`doctor` reports the resolved environment. It does not prove that ROOT or PYTHIA can execute every stage. The default `generate` command inventories the campaign and does not submit jobs. The default `clean` command only lists removable files.

Follow [installation](docs/installation.md) to configure dependencies and run the development suite. A downloaded source archive lacks the Git identity required by provenance checks. Use a Git clone for execution.

## Data flow

```mermaid
flowchart LR
  R[Raw ROOT] --> A[Analyzed ROOT rows]
  A --> Q[Query ROOT shards]
  Q --> C[Collection index]
  C --> M[Merged sparse ROOT]
  Q --> N[Numerical ROOT]
  M --> N
  N --> F[ROOT canvases, PDFs and PNGs]
  N --> P[Collaboration package]
  F --> P
```

Query files retain exact support rows and block-resolved THnSparse histograms. The physical merge stores sparse objects by tune and original block. Reduction still reads support rows from the query shards. Keep those shards with the merged collection.

Version 2.5 retains each catalogued final heavy species in separate signed-PDG bins. A catalog entry does not prove that events contain that species. The fine inventory compares occupied species and generic pair content with exact rows.

The published recipe maps each of 202 open-heavy states to itself after query construction. The result package includes selected-state primitives, identity-mapped primitives and shared trigger denominators. The [workflow](docs/workflow.md#build-a-reusable-query) explains construction and the [fine-species export](docs/workflow.md#collection-and-physical-merge).

The published campaign uses pooled results and delete-one-original-source-block jackknife covariance. Independent samples pool the observed counts and use ten tune-local event groups with their actual exposures. A tune with fewer than ten successful events retains defined centers and withholds the affected standard errors. `numerics.root` stores values, uncertainties, covariance factors, statuses and provenance. The renderer uses saved numerical and family products, so an independent portable package can support figures beyond the pages it ships. See [saved-result access](docs/quickstart.md#read-or-visualize-saved-numbers).

## Main choices

- The default charm-meson trigger is D0, PDG 421. D+, PDG 411, is an explicit alternative.

- Inclusive pair observables have no fixed final-hadron pT floor or event-wise pT ordering.

- Optional rectangular minima require `trigger_min >= associate_min`. Both particle cuts include their endpoints.

- The human-facing activity label is **Charged primaries**. It counts final charged particles without charm or beauty constituents, with pT > 0.15 GeV/c and |eta| <= 4; it is not an ALICE-equivalence claim.

- Multiplicity classes use tune-local percentiles. Reduction recomputes class boundaries for each block deletion.

- Heavy-flavour valence sign defines opposite-sign and same-sign pairs. Electric charge does not define these groups.

The [science guide](docs/science.md) gives exact definitions and limitations. The [configuration guide](docs/configuration.md) distinguishes adjustable analysis choices from fixed input contracts.

## Products

The renderer produces multiplicity, charm and beauty correlation, integrated balancing, activity-dependent balancing and baryon-to-meson ratio pages. A supplementary all-trigger page compares the summed baryon and meson balancing yields over every eligible retained fine species. The release also includes signed heavy-hadron pT, eta and phi spectra, supporting views and ROOT canvases. Numerical packages include accounting tables, CSV and TeX exports, missing-value records and manifests.

Baryon-to-meson activity values use linear vertical axes. Tune-comparison panels for balancing yields and baryon-to-meson ratios use logarithmic vertical axes. Undefined or nonpositive ratios remain in ROOT and status records but appear as disclosed gaps on logarithmic axes.

The default correlation presentation shows MONASH identified OS and SS pairs. Each lower panel shows their difference for the same associate species. Use `config/plot-all-tune.json` to render correlation comparisons across tunes from the same numerical ROOT. The [data guide](data/README.md#verify-or-change-figures) gives the command. The [workflow](docs/workflow.md#figures-and-tables) describes presentation choices and display limits.

## Documentation

| Guide | Contents |
| --- | --- |
| [Installation](docs/installation.md) | Dependencies, environment and first checks |
| [Quickstart](docs/quickstart.md) | Figure roles, numeric exports and independent sample planning |
| [Science](docs/science.md) | Sample, selections, formulas and statistical method |
| [Workflow](docs/workflow.md) | Ordered commands, required inputs and restart behavior |
| [Configuration](docs/configuration.md) | Parameters, constraints and coupled changes |
| [Data model](docs/data-model.md) | ROOT objects, manifests, statuses and retention |
| [CLI reference](docs/cli-reference.md) | Commands, options, defaults and side effects |
| [File reference](docs/file-reference.md) | Every tracked file and its role |
| [Reproducibility](docs/reproducibility.md) | Independent hashes, verification and copying outputs |

## Citation and licensing

[CITATION.cff](CITATION.cff) contains the supplied software citation record. No DOI, release version or repository URL appears in that record. The repository contains no license file. Do not infer a redistribution license from access to the source.
