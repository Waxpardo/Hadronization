# Heavy-flavour balancing in PYTHIA 8

This repository compares heavy-flavour correlations and balancing yields in
pp collisions at 13.6 TeV across MONASH, JUNCTIONS and CLOSEPACKING. The
supported handover starts with the published 300 million accepted events,
with 100 million per tune. It includes saved values and covariance, tables,
ROOT canvases and 71 PDF/PNG figure pairs. Use the
[handover guide](docs/quickstart.md) to start from those products.

The generator-level selection of hard charm and beauty production biases
the sample toward heavy flavour.
Uncertainties describe finite Monte Carlo statistics and use a
delete-one-original-source-block jackknife. The comparison covers whole
tunes. Minimum-bias inference, detector effects, comparisons with data,
systematic errors and isolation of individual tune parameters are outside
its scope. [Science and sample accounting](docs/science.md)

## First checks

Open the [published PDFs](data/results/figures/pdfs) or [PNGs](data/results/figures/pngs)
in a viewer. The following commands run from the Git checkout and leave
the package untouched.

```sh
./hadronization doctor
./hadronization results verify --results published
./hadronization plot list --results published
./hadronization results list --results published
```

Verification and listing use Python's standard library. Exporting saved
ROOT values and rendering selected figures need the software listed in
[installation](docs/installation.md).

## Architecture

```mermaid
flowchart LR
  R[Raw events] --> A[Analyzed ROOT rows]
  A --> Q[Query shards]
  Q --> M[Merged sparse histograms]
  Q --> S[Exact support rows]
  M --> N[Numerical reduction]
  S --> N
  N --> F[Canvases, PDF and PNG]
  N --> P[Published results package]
  F --> P
```

Start at the saved numerical products for new figures or data exports.
Public merged ROOT supports projections within its retained axes.
Exact reduction also uses the query support retained by the custodian.
[Data map and access](data/README.md)

| Location | Purpose |
| --- | --- |
| [`config/`](config) | Holds tune cards, supported selections, plot settings and runtime examples. |
| [`pipeline/`](pipeline) | Contains the generation, analysis, query, reduction, drawing and packaging tools called by `hadronization`. |
| [`data/`](data/README.md) | Contains the published `results/` package and the manifests that identify external data. |
| [`docs/`](docs) and [`docs/examples/`](docs/examples) | Explain the workflow and include a small plot from saved errors. |
| [`tests/`](tests) | Holds development checks and synthetic fixtures. |

## Documentation

- [Researcher handover](docs/quickstart.md) covers saved results, selected plots and where to start for a new analysis.
- [File reference](docs/file-reference.md) and [command reference](docs/cli-reference.md) describe each tracked file and command.
- [Data access](data/README.md), [installation](docs/installation.md) and [workflow](docs/workflow.md) explain inputs, dependencies and stage order.
- [Science](docs/science.md), [configuration](docs/configuration.md), [data model](docs/data-model.md) and [reproducibility](docs/reproducibility.md) give the supporting definitions and checks.
- [Independent samples](docs/independent-samples.md) documents the experimental interface. New production through that interface remains unqualified.

## Citation and licensing

[CITATION.cff](CITATION.cff) contains the supplied software citation record.
The record has no DOI, release version or repository URL. The repository
contains no license file. Do not infer a redistribution license from access
to the source.
