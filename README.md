# Heavy-flavour balancing

For equal-size samples with configurable tune identities, see [the signed-pair analysis](docs/acceptance.md#equal-size-tune-samples).

See the [full-flavour paper workflow](docs/paper.md) for closure, displayed coverage, balancing fractions and trigger comparisons.

This project analyzes the accepted 300 million PYTHIA 8 events in `HF_RUN3_V1` (100 million each for MONASH, JUNCTIONS and CLOSEPACKING). The current numerical and figure package remains the default. The separate extensible-production work is paused and is not qualified for new production.

Start with [usage](docs/usage.md) and [architecture](docs/architecture.md). The full [command reference](docs/cli-reference.md) and [scientific definitions](docs/science.md) remain available.

```sh
./hadronization data inspect
./hadronization data verify --scope results
./hadronization results list --results published
./hadronization plot list --results published
```

The location registry separates file locations from their independent identities. It never changes scientific values or automatically selects another dataset. See [retained provenance](provenance/current.json) and [data access](data/README.md).

The repository has no license file; access alone does not grant a redistribution license. See [CITATION.cff](CITATION.cff).
