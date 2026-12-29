# Researcher handover guide for the published 300M sample

[Documentation index](../README.md#documentation)

The configured published package contains numerical results and 91 PDF/PNG pairs for
300 million accepted events. The package may live outside the Git checkout; run `./hadronization data inspect` to see its location. Pick the earliest stage that has the
information you need.

| What you want to do | Minimum inputs | Where to start |
| --- | --- | --- |
| Open an existing figure | The configured results directory, its `figures/pdfs` or `figures/pngs` folder, and a viewer | Open the file directly. This runs no computation. |
| List roles or verify the current package bytes | Configured package and standard-library Python | [Verify and browse](#verify-and-browse-the-package) |
| Export existing values, errors and statuses | Python for signed counts, PyROOT for the original saved numbers | [Export saved numbers](#read-or-visualize-saved-numbers). Reads the reduced archive without accessing events. |
| Select figures, edit presentation or draw a new view of saved quantities | Saved numerical ROOT and relevant companions for the renderer, or a JSON export for the example | [Render](#reproduce-a-figure), [change the style](#try-a-presentation-variant) or [draw saved errors](#read-or-visualize-saved-numbers). The numerical inputs stay unchanged. |
| Recalculate the entire paper | Clean committed checkout, original 3,000 raw files and reference software | [Rebuild from raw files](reproducibility.md#rebuild-from-accepted-raw-files). For the original closed production inputs, [replay the retained merge](reproducibility.md#reproduce-from-retained-merged-data). |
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

Verification checks the exact file set and 217 file digests against the
repository's independent manifest pin, including all 91 PDF/PNG pairs.
It refuses undeclared files, including OS metadata such as `.DS_Store`.
Use a pristine package directory or preserve the extra files elsewhere.
Keep the original manifest and its pin.

Figure listing reads the saved drawing index, and
results listing also reads the saved point index by role, tune and
quantity. Opening saved ROOT values requires PyROOT. Use the deeper
[package verifier](cli-reference.md#hadronization-package-verify) to verify
numerical content and the original canvases with a compatible renderer.

## Reproduce a figure

Set `FIGURE_SHA` to the digest printed after rendering. Use the same input package when verifying. ROOT pages need a compiler, ROOT and PyROOT. The signed-count pages use Matplotlib. Ghostscript and Poppler check the final PDFs and their matched 300 dpi PNGs.

```sh
./hadronization doctor --task figures
./hadronization plot render --page balancing.trigger-ratio-charm --output "$WORK/ratio"
./hadronization plot verify "$WORK/ratio" --figure-sha "$FIGURE_SHA"
```

To combine both kinds of pages, allow time for ROOT validation. Update `FIGURE_SHA` with the digest of the new render before verifying.

```sh
./hadronization doctor --task render
./hadronization plot render --page multiplicity.composite --page balancing.trigger-ratio-charm \
  --output "$WORK/selected"
./hadronization plot verify "$WORK/selected" --figure-sha "$FIGURE_SHA"
```

Open `$WORK/selected/pdfs/multiplicity.composite.pdf` or its PNG under `pngs/`. The manifest names both selected pages. Use `--page` with the exact filename or stem from `plot list`. To select whole groups use `--role` instead. Repeat the chosen flag to combine views. Omit both flags to render every page.

| View | Role |
| --- | --- |
| Charged-primary multiplicity | `multiplicity.composite` |
| Charm and beauty pair correlations | `correlations.charm`, `correlations.beauty` |
| Integrated balancing yields | `balancing.integrated.charm`, `balancing.integrated.beauty` |
| Balancing by activity class | `balancing.activity.charm`, `balancing.activity.beauty` |
| Baryon-trigger divided by meson-trigger balancing yields | `balancing.trigger_comparison` |
| Summed baryon yield divided by summed meson yield | `balancing.baryon_meson.all_triggers` |
| Full-flavour figures from saved counts | `balancing.full_flavour` |
| Displayed yield | `balancing.displayed` |
| Displayed share of full balance | `balancing.coverage` |
| Integrated trigger ratios | `balancing.trigger-ratio-charm`, `balancing.trigger-ratio-beauty` |
| Integrated corrected ratios with jackknife errors | `balancing.trigger-table-charm`, `balancing.trigger-table-beauty` |
| Trigger ratios for selected classes | `balancing.trigger-selected-charm`, `balancing.trigger-selected-beauty` |

Use `plot list` for current recipes and `results list` for archived files. See [the paper figure guide](reproducibility.md#reading-the-results) for all A–D pages.

## Read or visualize saved numbers

Render the two tables of $\widetilde K_a$ for the displayed associates, or omit both page options to render all 93 figures.

```sh
./hadronization plot render --page balancing.trigger-table-charm \
  --page balancing.trigger-table-beauty --output "$WORK/ratios"
```

The PDF and PNG tables in `pdfs/` and `pngs/` use the pooled counts. For every associate, open [ratios.csv](../data/results/figures/tables/ratios.csv) or the regenerated `$WORK/ratios/tables/ratios.csv`. Filter on `class_id=0` for the integrated sample and optionally `displayed=True` for the paper channels. Read `K_corrected` with `K_corrected_se` and `K_corrected_status`. Quote a value with its error only for `valid` rows. A blank error is unavailable. The two signed partner IDs are `os_lambda_pdg` and `os_meson_pdg`. For beauty the partners are charge conjugates.

Inspect ROOT keys and small tree excerpts with PyROOT. Supply a local file via `--root-file` to inspect an unbundled ROOT file. Export a signed observable without ROOT using its quantity or role.

```sh
./hadronization results inspect --file figures/canvases.root
./hadronization results inspect --tree points --rows 1
./hadronization results export --quantity K_corrected --trigger 5122 --associate 541 \
  --tune JUNCTIONS --output "$WORK/ratio.json"
```

Here the Λb numerator uses PDG +541 and the B⁺ denominator uses −541. Read the signed IDs, support flags and uncertainty status together. The ten ordered `delete_one` entries carry the common block variations. Decode finite numerical strings with `float.fromhex`. The original ROOT roles carry covariance factors. For example,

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
For the archived paper's fine balancing yields, `support_status=ZERO_SUPPORT`
keeps the center and deletion spread but sets the reported error and variance
to null. The covariance slot is invalid and its factors are null.
Equal nonzero OS and SS counts count as observed support.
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
PACKAGE_SHA=fac37c10ce4261c193d95c428cf1eaf0947ed7cac0140b01785f4ce23ae06410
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

The paper recipe fixes the charged estimator at |η| ≤ 4. A [new analysis](studies.md) can use either stored charged window, |η| ≤ 1 or 4, independently of the two heavy-particle cuts. Custom or inclusive charged windows require complete charged information. The accepted files lack this information. The historical inclusive transverse-momentum profile still has finite η cuts.

Keep the [independent generation workflow](independent-samples.md) separate from tests of analysis capacity. Count-level tests at one billion events per tune do not establish production I/O capacity. Exact reconstruction from the merge requires [query support and receipts](../data/README.md#external-data-and-retention).
