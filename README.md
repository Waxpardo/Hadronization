# Heavy-flavour balancing

Compare [equal-size samples](docs/studies.md) with any tune identifiers from an authenticated manifest. Choose independent trigger, associate and charged-activity pseudorapidity windows. To extend charged activity beyond the two stored windows, see [future samples](docs/independent-samples.md#retain-charged-pseudorapidities).

```sh
./hadronization study run --raw "$RAW" --manifest "$MANIFEST" --sha256 "$SHA" \
  --reference "$BASELINE" --output "$RESULT"
./hadronization study plot "$RESULT" --sha256 "$RESULT_SHA" --output "$FIGURES"
```

Use a new output directory and save the reported manifest digest as `RESULT_SHA`.

See the [full-flavour paper workflow](docs/paper.md) for closure, displayed coverage, balancing fractions and trigger comparisons.

This project analyzes the accepted 300 million PYTHIA 8 events in `HF_RUN3_V1` (100 million each for MONASH, JUNCTIONS and CLOSEPACKING). The published archive includes the original 71 pages and 12 A–D pages as PDF/PNG pairs. Run `./hadronization paper build --output "$FIGURES"` for A–D alone. Use `paper reproduce` for the complete replay.

Start with [usage](docs/usage.md) and [architecture](docs/architecture.md). The full [command reference](docs/cli-reference.md) and [scientific definitions](docs/science.md) remain available.

```sh
./hadronization data inspect
./hadronization data verify --scope results
./hadronization results list --results published
./hadronization plot list --results published
```

The location registry separates file locations from their independent identities. It never changes scientific values or automatically selects another dataset. See [retained provenance](provenance/current.json) and [data access](data/README.md).

The repository has no license file; access alone does not grant a redistribution license. See [CITATION.cff](CITATION.cff).
