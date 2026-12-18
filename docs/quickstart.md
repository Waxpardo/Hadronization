# Researcher handover guide for the published 300M sample

[Documentation index](../README.md#documentation)

The configured published package contains numerical results and 83 PDF/PNG pairs for
300 million accepted events. The package may live outside the Git checkout; run `./hadronization data inspect` to see its location. Pick the earliest stage that has the
information you need.

| What you want to do | Minimum inputs | Where to start |
| --- | --- | --- |
| Open an existing figure | The configured results directory, its `figures/pdfs` or `figures/pngs` folder, and a viewer | Open the file directly. This runs no computation. |
| List roles or verify the current package bytes | Git checkout, configured package and standard-library Python | [Verify and browse](#verify-and-browse-the-package) |
| Export existing values, errors and statuses | Saved numerical ROOT and PyROOT | [Export saved numbers](#read-or-visualize-saved-numbers). Reads the reduced archive without accessing events. |
| Select figures, edit presentation or draw a new view of saved quantities | Saved numerical ROOT and relevant companions for the renderer, or a JSON export for the example | [Render](#reproduce-a-figure), [change the style](#try-a-presentation-variant) or [draw saved errors](#read-or-visualize-saved-numbers). The numerical inputs stay unchanged. |
| Recalculate a comparison companion | Saved numerical ROOT with parent yields, plus fine and shared primitives for summed baryon/meson ratios | Use the [trigger comparison](workflow.md#compare-trigger-samples) or [summed baryon/meson reducer](workflow.md#compare-summed-baryon-and-meson-yields). These dedicated reducers use retained covariance inputs and bypass event analysis, query building and full reduction. |
| Change supported profiles, grouping or activity percentile classes | Compatible analysis request, merged collection, exact query support rows and their pinned receipts | [Reduce](workflow.md#numerical-reduction), then render the roles you need. The [grouping example](workflow.md#reduce-grouped-families) starts from the same retained query. |
| Explore a new sparse projection | Public merged ROOT files and PyROOT | [Project within retained axes](../data/README.md#explore-sparse-projections). Histogram Sumw2 and the final block jackknife covariance describe different uncertainties. |
| Expand pair acceptance or redefine a quantity missing from the retained data | Upstream inputs that retain the required information | Check [supported limits](#unfinished-capabilities) and the [data map](../data/README.md). A downstream setting cannot recover discarded information. |

Use the commands below from the repository root. See [installation](installation.md)
for the runtime each task needs.

Set `WORK` to a new absolute directory in your own writable scratch space.
Keep work, exports and new figure directories outside the input package.
The commands use fresh output names.

```sh
export WORK=/absolute/path/to/your/scratch/hadronization-300m
mkdir -p "$WORK/tmp"
export TMPDIR="$WORK/tmp"
./hadronization --help
./hadronization doctor
```

## Verify and browse the package

A Git checkout with Python 3.9 or later and access to the configured results package is enough for these commands.

```sh
./hadronization results verify --results published
./hadronization plot list --results published
./hadronization results list --results published
```

Verification checks the exact file set and 201 file digests against the
repository's independent manifest pin, including all 83 PDF/PNG pairs.
It refuses undeclared files, including OS metadata such as `.DS_Store`.
Use a pristine package directory or preserve the extra files elsewhere.
Keep the original manifest and its pin.

Figure listing reads the saved drawing index, and
results listing also reads the saved point index by role, tune and
quantity. Opening saved ROOT values requires PyROOT. Use the deeper
[package verifier](cli-reference.md#hadronization-package-verify) to verify
numerical content and the original canvases with a compatible renderer.

## Reproduce a figure

Use ROOT with PyROOT, a C++ compiler, Ghostscript and Poppler (`pdffonts`
and `pdfinfo`). The render reads saved results and publishes matched PDF
and full-page 300 dpi PNG files, a ROOT canvas archive, a drawing record
and a manifest.

```sh
./hadronization plot render-cold --results published \
  --role multiplicity.composite --work-dir "$WORK/render-work" \
  --output "$WORK/multiplicity"
./hadronization plot verify-render-cold --results published \
  --work-dir "$WORK/render-work" --output "$WORK/multiplicity"
```

Open `$WORK/multiplicity/pdfs/multiplicity.composite.pdf` or the matching
PNG under `pngs/`. Verification reads the selected roles from the output
manifest, reopens the saved figure products and writes its attestation
in the external work directory.

Repeat `--role` to select more views. A role can produce several pages.

| View | Role |
| --- | --- |
| Charged-primary multiplicity | `multiplicity.composite` |
| Charm and beauty pair correlations | `correlations.charm`, `correlations.beauty` |
| Integrated balancing yields | `balancing.integrated.charm`, `balancing.integrated.beauty` |
| Balancing by activity class | `balancing.activity.charm`, `balancing.activity.beauty` |
| Baryon-trigger divided by meson-trigger balancing yields | `balancing.trigger_comparison` |
| Summed baryon yield divided by summed meson yield | `balancing.baryon_meson.all_triggers` |

## Read or visualize saved numbers

Use Python with PyROOT for both the filtered numerical export and the
example. Export verifies the saved numerical archive before applying its
filters. The example plots the saved standard error of the MONASH
normalized multiplicity distribution in a new PDF.

```sh
./hadronization results export --results published \
  --role multiplicity.composite --tune MONASH --quantity normalized_distribution \
  --output "$WORK/monash-points.json"
python3 docs/examples/plot_uncertainty.py "$WORK/monash-points.json" "$WORK/precision.pdf"
```

The horizontal coordinate is the regular bin center in charged-primary
counts. The vertical coordinate is the standard error of the probability
in that bin, a dimensionless quantity. Available uncertainties, including
available zeros, appear as points. The example skips flow bins and
unavailable uncertainties. Each exported row retains its bin edges,
units, center status and uncertainty status even if no point can be drawn.

For the saved MONASH integrated charm balancing yields with a
Λc⁺ trigger (PDG 4122), export the opposite-sign minus same-sign yield per
trigger. The output keeps the signed associate identities.

```sh
./hadronization results export --results published \
  --role balancing.integrated.charm --tune MONASH --trigger 4122 \
  --quantity os_minus_ss_per_trigger --output "$WORK/monash-lambdac-balancing.json"
```

The JSON preserves exact binary64 hexadecimal numbers or null, full point
keys, signed PDG IDs where applicable and jointly keyed covariance factors.
A visualization can select or rearrange these saved values without generating
events. Changing the estimator, selection or species aggregation can require
[reduction with exact query support](workflow.md#numerical-reduction).
Derived ratios and sums need their shared covariance and valid operands.
See [jackknife and covariance](science.md#jackknife-and-covariance).

## Try a presentation variant

Copy the shipped style and change its `layout.text_pixel_size` from 18 to 21.
The style changes text size while the saved values, errors and statuses
remain the same. Use a fresh output directory and pass the same style to
verification.

```sh
RESULTS_DIR="$(python3 -c 'from pipeline.locations import location; print(location("results"))')"
cp "$RESULTS_DIR/config/plot.json" "$WORK/custom-plot.json"
python3 - "$WORK/custom-plot.json" <<'PYCODE'
import json
from pathlib import Path
import sys

path = Path(sys.argv[1])
style = json.loads(path.read_text())
style["layout"]["text_pixel_size"] = 21
path.write_text(json.dumps(style, indent=2) + "\n")
PYCODE
./hadronization plot render-cold --results published --role multiplicity.composite \
  --plot-config "$WORK/custom-plot.json" --work-dir "$WORK/style-work" \
  --output "$WORK/multiplicity-variant"
./hadronization plot verify-render-cold --results published \
  --plot-config "$WORK/custom-plot.json" --work-dir "$WORK/style-work" \
  --output "$WORK/multiplicity-variant"
```

For all-tune correlations, use the supplied presentation file. Both
correlation roles use the same published numerical archive.

```sh
./hadronization plot render-cold --results published \
  --role correlations.charm --role correlations.beauty \
  --plot-config config/plot-all-tune.json --work-dir "$WORK/all-tune-work" \
  --output "$WORK/all-tune-correlations"
./hadronization plot verify-render-cold --results published \
  --plot-config config/plot-all-tune.json --work-dir "$WORK/all-tune-work" \
  --output "$WORK/all-tune-correlations"
```

The [plot settings reference](configuration.md#presentation-settings)
identifies editable fields such as text size, axis padding and correlation
display factors. Schema and fixed style metadata must satisfy the
renderer contract. Typography or panel behavior outside the supported
settings requires a change to the renderer. The D+ preset
`config/plot-dplus.json` requires the matching numerical recipe from
[`reduce run --charm-trigger 411`](workflow.md#numerical-reduction).

## Use a relocated package

Keep the complete directory and an independently recorded SHA-256 for its
manifest. Use the checkout's software and the same dependencies as for the
published package. A copy of the published package uses the pin below.

```sh
PACKAGE_SHA=18dcb50ef529878bd7d5a3cb79e129c10ddb5d01731f002e78d22d61d5789122
RESULTS_DIR="$(python3 -c 'from pipeline.locations import location; print(location("results"))')"
cp -R "$RESULTS_DIR" "$WORK/portable-results"
./hadronization results verify --results "$WORK/portable-results" \
  --result-manifest-sha256 "$PACKAGE_SHA"
./hadronization results export --results "$WORK/portable-results" \
  --result-manifest-sha256 "$PACKAGE_SHA" --role multiplicity.composite \
  --tune MONASH --quantity normalized_distribution --output "$WORK/portable-points.json"
```

For rendering, replace `--results published` with the same package path
and pin. Put all output and scratch in separate directories. To explore
beyond the saved results, see the [merged ROOT downloads and retained
input guide](../data/README.md#download-merged-root).

## Unfinished capabilities

The supported handover uses the existing 300M package. The
[independent-sample interface](independent-samples.md) is experimental.
Arbitrary event counts and 250,000-event jobs remain unqualified for new
production, and a JUNCTIONS execution issue is unresolved. Full-η analysis
and independently configurable multiplicity windows are outside the
accepted release. Exact recomputation within the supported selections
requires [custodian-access query support and receipts](../data/README.md#external-data-and-retention).
