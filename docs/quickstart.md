# Quickstart

Use a checkout with Python 3.9 or later. Run `./hadronization doctor` to see
which runtimes are configured on the machine. The [installation guide](installation.md)
describes how to configure a local ROOT and PYTHIA installation.

## Reproduce a figure

Open an included [PDF](../data/results/figures/pdfs) to see the published
render. For a new rendering, install ROOT with PyROOT, a C++ compiler,
Ghostscript and `pdffonts`. Saved results work offline with these dependencies.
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
independently recorded `--result-manifest-sha256`.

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

Independent sample reduction and automatic packaging are still under
development. The published numerical commands use the historical source-block
contract. The 250,000-event plan defines job targets. Measured CPU, disk and
runtime budgets for those jobs are a separate qualification.
