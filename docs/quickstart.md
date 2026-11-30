# Quickstart for the published 300M sample

[Documentation index](../README.md#documentation)

The Git checkout includes the numerical results and all 71 shipped PDF/PNG
pairs for 300 million accepted events. Start with the [PDFs](../data/results/figures/pdfs)
or [PNGs](../data/results/figures/pngs) in any viewer. Use the commands below
from the repository root. See [installation](installation.md) for the runtime
each task needs.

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

A Git checkout with Python 3.9 or later is enough for these commands.

```sh
./hadronization results verify --results published
./hadronization plot list --results published
./hadronization results list --results published
```

Verification checks the exact file set and 170 file digests against the
repository's independent manifest pin, including all 71 PDF/PNG pairs.
It does a byte check. Figure listing reads the saved drawing index, and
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

Repeat `--role` to select more views. Examples include `correlations.charm`
and `correlations.beauty`, `balancing.integrated.charm` and
`balancing.integrated.beauty`, `balancing.activity.charm`, and the saved
companions `balancing.trigger_comparison` and `balancing.baryon_meson.all_triggers`.
A role can produce several pages.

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
cp data/results/config/plot.json "$WORK/custom-plot.json"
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

See [plot settings](configuration.md#presentation-settings) for supported
fonts, geometry and display options.

## Use a relocated package

Keep the complete directory and an independently recorded SHA-256 for its
manifest. Use the checkout's software and the same dependencies as for the
published package. A copy of the published package uses the pin below.

```sh
PACKAGE_SHA=7e60805899d645740cb339052685473a21af2c636676ad4bbc9cb373f045d08e
cp -R data/results "$WORK/portable-results"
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
