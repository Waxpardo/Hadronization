# Heavy-flavour hadronisation

Compare PYTHIA hadronisation tunes using signed heavy-flavour yields, correlations, spectra, activity classes and trigger comparisons. The reference campaign has 100 million accepted events each for Monash, SJ and CP. The [saved results](docs/reproducibility.md#reading-the-results) include 71 original figures and 20 views of closure, displayed coverage, species fractions and trigger ratios.

Open the [PDFs](data/results/figures/pdfs/), [PNGs](data/results/figures/pngs/), [balance tables](data/results/figures/tables/) or [numerical exports](data/results/numerical/exports/) directly. A full [render](docs/reproducibility.md#open-or-render-saved-results) produces 93 figures from the saved results, including two new [tables of corrected trigger ratios](docs/quickstart.md#read-or-visualize-saved-numbers).

## Choose a workflow

**Generate → analyze → query and merge → calculate observables → plot.** The merge combines histograms from analyzed shards. Keep the original statistical blocks for the uncertainty calculation. For a new tune comparison, `run` reads raw or analyzed samples and computes the observables directly.

| Starting point | Command | Guide |
| --- | --- | --- |
| Saved figures or numbers | `./hadronization results list` | [Inspect and render](docs/quickstart.md) |
| Accepted raw files, complete paper | `./hadronization run --replay --raw "$RAW" --check` | [Rebuild the reference campaign](docs/reproducibility.md#rebuild-from-accepted-raw-files) |
| Original query workspaces, support shards and merged files | `./hadronization run --replay --check` | [Check retained inputs](docs/reproducibility.md#reproduce-from-retained-merged-data) |
| Other raw or analyzed samples | `./hadronization run --help` | [Compare tunes and η selections](docs/studies.md) |
| Campaign stages | `./hadronization analyze --help` | [Analysis, query, merge, reduction and plotting](docs/workflow.md) |
| New PYTHIA sample | `./hadronization sample run --help` | [Experimental generation and downstream stages](docs/independent-samples.md) |

Both replay checks inventory the selected inputs. A sparse download or a metadata check alone leaves the bulk inputs outstanding. After a full replay, check `replay.json` in the output directory for numerical and figure comparisons.

For a configured site, run `source ./setup.sh` before analysis. Use [installation](docs/installation.md) for runtime checks and [input locations](docs/usage.md) for external files.

## Start with the saved results

With Python 3.9 or newer and the shipped results, verify the archive and list available numbers and pages.

```sh
./hadronization results verify
./hadronization results list
./hadronization plot list
```

Choose a fresh destination outside the checkout. The following example needs the [rendering dependencies](docs/installation.md).

```sh
WORK=$(mktemp -d)
./hadronization doctor --task figures
./hadronization plot render --page balancing.trigger-ratio-charm --output "$WORK/figures"
```

Copy the printed manifest digest into the verification command.

```sh
./hadronization plot verify "$WORK/figures" --figure-sha "<printed SHA-256>"
```

To include a ROOT page, allow time for the full numerical archive to load and validate. Use the new digest when verifying this destination.

```sh
./hadronization doctor --task render
./hadronization plot render --page G9_421_pt --page balancing.trigger-ratio-charm --output "$WORK/mixed"
```

Omit `--page` for the full set. Use `./hadronization results inspect --tree points --rows 1` to inspect ROOT values.

## Analyse another sample

Use equal accepted event counts per tune. Set `RAW`, `INPUTS`, its trusted digest `INPUT_SHA` and the reference tune `BASELINE` as in the [study guide](docs/studies.md). For jackknife errors supply ten equal, independent blocks per tune.

```sh
WORK=$(mktemp -d)
./hadronization doctor --task study
./hadronization doctor --task figures
./hadronization run --raw "$RAW" --manifest "$INPUTS" --sha256 "$INPUT_SHA" \
  --reference "$BASELINE" --trigger-eta all --associate-eta all --activity-eta 4 \
  --output "$WORK/study" --figures "$WORK/study-figures"
```

This removes both heavy-particle η cuts and retains the finite charged estimator. Other charged intervals require the [corresponding charged data](docs/acceptance.md). Add `--no-csv` for exploratory studies to keep the full numerical results and [export tables later](docs/studies.md#verify-and-reuse-results). To replay the reference analysis from retained inputs, use [`run --replay`](docs/reproducibility.md#reproduce-from-retained-merged-data).

## Documentation

- [Saved results and figure selection](docs/quickstart.md) · [Tune studies](docs/studies.md) · [Data access](data/README.md)
- [Scientific definitions](docs/science.md) · [Reproduction](docs/reproducibility.md)
- [Trace a run from events to one page](docs/architecture.md#trace-a-run-from-events-to-one-page) · [Configuration](docs/configuration.md) · [Command reference](docs/cli-reference.md)
- [Site setup and retained inputs](docs/usage.md) · [Provenance](provenance/current.json)

The repository has no license file; access alone does not grant a redistribution license. See [CITATION.cff](CITATION.cff).
