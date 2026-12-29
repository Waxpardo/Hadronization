# Architecture and data boundaries

The [launcher](../hadronization) dispatches commands to the modules below. Follow the first five rows to trace a [production run](workflow.md).

| Stage | Source | What it produces |
| --- | --- | --- |
| Generate | [generate](../pipeline/generate) | Raw events with tune and source identities |
| Analyze | [analyze](../pipeline/analyze) | Selected ROOT rows with original block identities |
| Query and merge | [query](../pipeline/query) | Per-source support rows and merged sparse histograms |
| Calculate | [reduce](../pipeline/reduce) | Numerical ROOT, exports and correlated uncertainties |
| Plot | [plot](../pipeline/plot) | Selected pages, paired PDFs and PNGs, tables and a figure manifest |

The production reducer reads both the merged histograms and the query support rows. Merging raw events first would discard the provenance needed to reconstruct the original jackknife blocks unless those identities were carried through explicitly.

* [study.py](../pipeline/study.py) runs a tune comparison from raw or analyzed samples. It scans block counts directly and passes them to [balance](../pipeline/reduce/balance) for estimation and comparison.
* [rebuild.py](../pipeline/rebuild.py) orchestrates the existing analysis, query census, collection and physical merge for the frozen raw campaign. [replay.py](../pipeline/replay.py) takes execution records from a rebuild or the original production and checks the same numerical exports, balance estimates and drawing commands. See [reproduction](reproducibility.md).
* [plot/cli.py](../pipeline/plot/cli.py) selects figures for a verified study or the [saved results](../data/results). Redrawing saved values needs no event scan.

## Trace a run from events to one page

For this example use an [analyzed manifest](acceptance.md#equal-size-tune-samples) with two to four independent, equal-size tunes including `run-a`. Set `ANALYZED` to the shard directory, `INPUTS` to the manifest and `INPUT_SHA` to its trusted digest. Use a writable `WORK` outside the checkout and the inputs. Each output path must be new.

```sh
OUT="$WORK/study"
./hadronization run --analyzed "$ANALYZED" --manifest "$INPUTS" \
  --sha256 "$INPUT_SHA" --profiles 0 --reference run-a --output "$OUT"
```

Save the printed study digest as `STUDY_SHA`. Inspection verifies the directory against this digest before printing the manifest.

```sh
./hadronization study inspect "$OUT" --sha256 "$STUDY_SHA"
./hadronization plot list --results "$OUT" --sha256 "$STUDY_SHA" --profile 0
./hadronization plot render --results "$OUT" --sha256 "$STUDY_SHA" \
  --profile 0 --page profile-0-overlay-c-baryon-fraction --output "$WORK/share"
```

Save the rendered manifest digest as `FIGURE_SHA` and check the pair against the study.

```sh
./hadronization plot verify "$WORK/share" --results "$OUT" \
  --sha256 "$STUDY_SHA" --figure-sha "$FIGURE_SHA"
```

To investigate a point on this page, work backwards.

1. In `share/figures/manifest.json` find the `image_pairs` entry by `stem`. Check the tunes, reference, profile, acceptance and activity estimator. The manifest links the image digests and renderer sources to `study_sha256`.
2. In [study_views.py](../pipeline/plot/study_views.py), `METRICS` maps `c-baryon-fraction` to `baryon_fraction`. `balance_views` looks up the checked estimates for each trigger and activity class. Open `study/balance-0.json` and match `tunes[<name>].observables` by `trigger_pdg` and `class_id`. Class 0 pools events. Classes 1–11 use the recorded boundaries. The companion `balance-0.csv` includes absolute estimates and tune-minus-reference differences with their statuses.
3. In `study/manifest.json` check `selection`, `events_per_tune`, `profiles`, `reference` and `files`. `software.sources` and `software.recipes` identify the numerical code and recipes. `input.json` identifies the original shards. A raw run also saves `analyzed.json` for the rows produced by [intake](intake.md).
4. `counts_sha256` and `projection_counts_sha256` identify intermediate streams. The combined run removes temporary shards and scan files. To reclassify the same counts later, [save the scan separately](acceptance.md#reduce-saved-counts). Changing the η windows requires a new scan.

For larger comparisons `plot.study.catalogue` splits overlays into numbered groups around the reference or first tune. Single-tune stems use manifest ordinals. List with the same filters you intend to render. Omit `--profile` to include [projections](projections.md) when available.

The study records the numerical sources and configuration, including `query/model.py` and `config/study.json`, before scanning. `study.provenance` rechecks them before publishing. Add a new numerical dependency there and run `test_tune_study.py`. Presentation changes have their own figure provenance.

## Extending a tune study

To add a tune, supply its manifest entry and compatible events. The [study interface](studies.md) takes tune names and order from that manifest. The nominal generator and paper comparison have their own registered inputs.

### Change a style

For a ROOT page, copy the package's `config/plot.json` outside the package and change `layout.text_pixel_size` from 18 to 21 as in the [style example](quickstart.md#try-a-presentation-variant). Pass the same file to rendering and verification. Set `PT_SHA` to the digest printed by the first command.

```sh
./hadronization plot render --results published --page G9_421_pt \
  --plot-config "$WORK/custom-plot.json" --output "$WORK/pt"
./hadronization plot verify "$WORK/pt" --results published \
  --plot-config "$WORK/custom-plot.json" --figure-sha "$PT_SHA"
```

[inputs.py](../pipeline/plot/inputs.py) validates the ROOT settings in `checked_plot_config`. Study and A–D pages use Matplotlib. Edit `PUBLICATION_STYLE` for typography and `MARKERS` for marker shapes in [style.py](../pipeline/plot/style.py). `paper_styles` reads the repository's `config/plot.json` for paper tune identities and offsets. `plot.study._styles` handles study names. Use `--plot-config` only for renders that include ROOT pages.

### Add a plot of saved values

* **Tune study.** For a trigger-by-class scalar, append a `METRICS` tuple in `study_views.py` with a unique lowercase, hyphenated slug, title, saved field, axis label and optional guide value. Follow `c-baryon-fraction`. For other axes, have `balance_views` or `projection_views` yield `(slug, title, panels)` with matching `Panel` identities across tunes. [plot/study.py](../pipeline/plot/study.py) builds single-tune and overlay pages, draws status-aware points and records the selection. Test listing and rendering a single page in `tests/test_study_plot.py`.
* **Balance figures.** In [balance_views.py](../pipeline/plot/balance_views.py), follow `trigger_plot`. Return the figure from a function of the verified tables. Map its short name to the function in `PLOTS`. Use `panel` to check the error bars, set a short y label and mark bin edges. The common writer exports each page once. The six numerical tables are produced independently of page selection. The registry makes `balancing.<name>.pdf` selectable by name. Add it to `RENDER_PAGES` in [results.py](../pipeline/results.py) only when it belongs in the default release. Keep `PAPER_PAGES` fixed for the archived images. Check the table dependencies and geometry in `tests/test_balance_presentation.py`.
* **ROOT.** Start at [drawing.py](../pipeline/plot/drawing.py) in `drawing_plan`. Follow `_view_page` to the relevant panel recipe, or `spectra.py` for G9 pages. Keep the role and filename mapping, point identities and drawing record consistent. [render.cpp](../pipeline/plot/render.cpp) checks the reopened canvases. Exercise exact-page selection and full-role rendering in `tests/test_plot_cold.py`. A new page needs a new render and manifest. The saved package catalogue describes its recorded pages.

### Add an observable

Start with the statistics required for the central value and every delete-one estimate.

1. **Check the retained counts.** [selection.py](../pipeline/analyze/selection.py) defines the windows. Profile 0 uses the requested heavy windows, profile 1 removes the associate bound and profile 2 removes both heavy bounds. Activity is shared and projections always use the requested windows. If counts are missing, update `scan.py` and `acceptance.cpp` together with the stream reader in `sample.py` or `projections.py`. Preserve signed identities, block exposure and eligible triggers even when they have no partner. Version any changed data contract and test its reader.
2. **Reduce within each tune.** Trace `sample.analyse` through `reduce_tune` and `controls._evaluate` to [analysis.py](../pipeline/reduce/balance/analysis.py). Follow `_trigger_group` for a fraction or `_trigger_comparisons` for paired triggers. Use [estimator.py](../pipeline/reduce/balance/estimator.py) to combine numerator and denominator with the same ordered deletions before computing a ratio. Keep missing support, signed cancellation, invalid denominators and zero spread distinguishable. Rounded CSV values lack the joint deletion information.
3. **Expose and cross-check.** For a study-only species fraction, add `GROUPS[name] = GroupMetric(table, role, select, column)` in [observables.py](../pipeline/reduce/balance/observables.py). Give it a unique field name. Define `select(trigger, associate)` there to return true for the signed partner PDGs in the numerator. Select at least one catalogue partner for each trigger. Keep `V1_GROUPS` fixed.

   `sample.analyse` declares the extra names in each new balance JSON under `additional_group_metrics`. The paper and earlier studies keep their original fields. `group_channels` resolves the same subset for `_trigger_group` and `compare._estimates`. The former divides its net counts by the full net count using `share`. The latter checks support from OS and SS pair counts. Follow [test_balance_compare.py](../tests/test_balance_compare.py) to test the central fraction, all ten deletions, exact cancellation and a class with pairs only outside the subset.

   The CSV writer and study views use `compare.validated_estimates`. For independent tunes, `compare._difference` combines the standard errors in quadrature. Use `observables.class_bounds` for integer activity limits in studies. For a projection, use the table identity on `Panel` so CSVs and plots use the same `projection_compare.contrast` policy even if labels change.

   The study checks signed counts and trigger exposures by original block before reduction. It also compares event counts and the signed pairs used in activity ratios in each charged-multiplicity bin. For matching acceptances it compares identified OS, SS and net angular integrals with the signed counts at the central value and every deletion. Summed angular channels and the full associate list cover different species. For paper outputs review `tables.table_rows` and `observables.records` before adding a view.
4. **Record dependencies.** Include new numerical sources in `study.provenance` and update affected recipe checks and tests. Renderer dependencies belong in `plot.study.renderer`, `balance.source_pins` or `drawing_source_files` in `plot/run.py`. Preserve the historical manifests and digests.

Run focused tests from the checkout. The synthetic event path requires PyROOT and a compatible compiler.

```sh
./hadronization verify test_balance_estimator test_balance_compare test_tune_study test_study_plot
```

### When a new observable needs new information

For a trigger and two distinct associates, a product of two pair histograms loses their event-by-event dependence. Start from events retaining all three identities. Specify trigger and associate acceptance, ordering, self-pair vetoes, charge conjugation and the normalization per trigger. Include triggers with no qualifying triplet in the denominator. Accumulate the joint numerator and denominator by original event block before pooling events or forming deletion estimates. Test against a hand-counted event with two eligible associates, one with none and one repeated identifier.

The current analysis measures pairs. A triplet study would add a new count producer and a versioned observable. Reuse the tune manifest, event selection, block assignment, ratio estimator and figure selection where their contracts apply. Keep the paper catalogue and the archived two-particle definitions unchanged.

## Storage and replay

[locations.py](../pipeline/locations.py) resolves machine paths from `config/locations.local.json` or the file selected by `HADRONIZATION_LOCATIONS`. [provenance/current.json](../provenance/current.json) and source inventories bind content independently. Relocation leaves the recorded receipts unchanged. Keep work areas that still hold required data, receipts or verification evidence until the storage owner checks custody.

A fresh replot checks the current renderer against saved quantities. [Historical verification](reproducibility.md) also depends on the original source and runtime, including ROOT 6.40.04 for the original renderer. For a paper run, `replay.json` reports drawing-plan equality and exact image matches separately.
