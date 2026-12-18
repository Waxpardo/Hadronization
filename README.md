# Heavy-flavour balancing

Compare PYTHIA hadronisation tunes using signed heavy-flavour yields, correlations, spectra, activity classes and trigger comparisons. The included paper sample has 100 million accepted events each for Monash, SJ and CP. The [paper results](docs/paper.md#reading-the-results) include 71 original figures and 20 views of closure, displayed coverage, species fractions and trigger ratios.

Open the [PDFs](data/results/figures/pdfs/), [PNGs](data/results/figures/pngs/), [balance tables](data/results/figures/tables/) or [numerical exports](data/results/numerical/exports/) directly. The full [render command](docs/paper.md#open-or-render-saved-results) draws all 91 figures from the saved results.

## Start with the saved results

From a Git checkout with Python 3.9 or newer, verify the archive and list available numbers and pages.

```sh
./hadronization results verify
./hadronization results list
./hadronization plot list
```

Choose a fresh destination outside the checkout. The following example needs the [rendering dependencies](docs/installation.md).

```sh
./hadronization doctor --task render
./hadronization plot render --page G9_421_pt --page balancing.trigger-ratio-charm --output "$WORK/figures"
./hadronization plot verify "$WORK/figures" --figure-sha "$FIGURE_SHA"
```

Set `FIGURE_SHA` to the digest printed by the render. Omit `--page` for the full set. Use `./hadronization results inspect --tree points --rows 1` to inspect ROOT values.

## Analyse another sample

Use equal accepted event counts per tune. Tune names come from the input manifest. For jackknife errors supply ten equal, independent blocks per tune.

```sh
./hadronization doctor --task study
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
