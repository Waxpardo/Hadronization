# Heavy-flavour hadronisation

Compare PYTHIA hadronisation tunes using signed heavy-flavour yields, correlations, spectra, activity classes and trigger comparisons. The included paper sample has 100 million accepted events each for Monash, SJ and CP. The [paper results](docs/paper.md#reading-the-results) include 71 original figures and 20 views of closure, displayed coverage, species fractions and trigger ratios.

Open the [PDFs](data/results/figures/pdfs/), [PNGs](data/results/figures/pngs/), [balance tables](data/results/figures/tables/) or [numerical exports](data/results/numerical/exports/) directly. The full [render command](docs/paper.md#open-or-render-saved-results) draws all 91 figures from the saved results.

## Choose a workflow

| Starting point | Command | Guide |
| --- | --- | --- |
| Saved figures or numbers | `./hadronization results list` | [Inspect and render](docs/quickstart.md) |
| Retained paper inputs | `./hadronization run --paper --help` | [Reproduce the paper and A–D](docs/paper.md) |
| Other raw or analyzed samples | `./hadronization run --help` | [Compare tunes and η selections](docs/studies.md) |
| Campaign stages | `./hadronization analyze --help` | [Analysis, query, merge, reduction and plotting](docs/workflow.md) |
| New PYTHIA sample | `./hadronization sample run --help` | [Experimental generation and downstream stages](docs/independent-samples.md) |

For a configured site, run `source ./setup.sh` before analysis. Use [installation](docs/installation.md) for runtime checks and [input locations](docs/usage.md) for external files.

## Start with the saved results

From a Git checkout with Python 3.9 or newer, verify the archive and list available numbers and pages.

```sh
./hadronization results verify
./hadronization results list
./hadronization plot list
```

Choose a fresh destination outside the checkout. The following example needs the [rendering dependencies](docs/installation.md).

```sh
WORK=$(mktemp -d)
./hadronization doctor --task render
./hadronization plot render --page G9_421_pt --page balancing.trigger-ratio-charm --output "$WORK/figures"
```

Copy the printed manifest digest into the verification command.

```sh
./hadronization plot verify "$WORK/figures" --figure-sha "<printed SHA-256>"
```

Omit `--page` for the full set. Use `./hadronization results inspect --tree points --rows 1` to inspect ROOT values.

## Analyse another sample

Use equal accepted event counts per tune. Set `RAW`, `MANIFEST`, its trusted digest `SHA` and the reference tune `BASELINE` as in the [study guide](docs/studies.md). For jackknife errors supply ten equal, independent blocks per tune.

```sh
WORK=$(mktemp -d)
./hadronization doctor --task study
./hadronization doctor --task figures
./hadronization run --raw "$RAW" --manifest "$MANIFEST" --sha256 "$SHA" \
  --reference "$BASELINE" --trigger-eta all --associate-eta all --activity-eta 4 \
  --output "$WORK/study" --figures "$WORK/study-figures"
```

This removes both heavy-particle η cuts and retains the finite charged estimator. Other charged intervals require the [corresponding charged data](docs/acceptance.md). To replay the fixed paper analysis from retained inputs, use [`run --paper`](docs/paper.md#reproduce-from-retained-merged-data).

## Documentation

- [Saved results and figure selection](docs/quickstart.md) · [Tune studies](docs/studies.md) · [Data access](data/README.md)
- [Scientific definitions](docs/science.md) · [Paper workflow](docs/paper.md) · [Reproduction](docs/reproducibility.md)
- [Architecture](docs/architecture.md) · [Configuration](docs/configuration.md) · [Command reference](docs/cli-reference.md)
- [Site setup and retained inputs](docs/usage.md) · [Provenance](provenance/current.json)

The repository has no license file; access alone does not grant a redistribution license. See [CITATION.cff](CITATION.cff).
