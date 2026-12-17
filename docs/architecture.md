# Architecture and data boundaries

The current source implements raw events → analyzed rows → query workspaces and merged sparse data → numerical reduction → saved results and figures. The current published package contains numerical values, covariance information and figures; the raw, analyzed, query-support and merged inputs are retained separately for reanalysis.

`config/locations.local.json` contains machine-specific locators only. `provenance/current.json` and the checked-in source inventories hold independent content identities. The registry does not rewrite historical receipts or change their hashes. The 323 query workspaces and three merged ROOT files required by exact reduction are separate from the 170-member result package.

Scratch/build directories are disposable only when they contain no required receipts, data or witnesses. Do not clear existing historical work areas by name alone. Storage retirement belongs to the storage owner after current-use and custody checks.

The original published figure package was produced with its own historical renderer/runtime. A fresh selected replot and an exact replay of all original figures are different checks. Original-byte verification may need the historical source identity and ROOT 6.40.04; no full public historical replay is claimed here. The b2544ed development checkout and its unique unfinished code remain paused.

## Extending a tune study

The [study command](studies.md) is the entry point for equal-size samples.
Tune keys come from the input manifest. Adding a tune to the comparison needs
an input record and compatible events. The nominal producer and the paper
report keep their own registered configurations.

1. `pipeline/analyze/intake` streams raw events into ordered ROOT rows. It
   validates identity, event ranges, block assignment and particle metadata.
   A compatible analyzed input can enter directly at the scanner.
2. `pipeline/epjc/selection.py` defines the three windows. `scan.py` checks
   inputs and compiles `acceptance.cpp`. Keep event predicates and the
   recording of integer block counts together. A new pair observable needs
   sufficient statistics for every intended class and deletion.
3. `sample.py` and `projections.py` reduce these counts. Use the shared
   `estimator.py` for correlated ratios and report support and uncertainty
   status. The historical axes, species and signed definitions have fixed
   recipes. Change the corresponding test and pin together with any new
   compiled recipe. `study.py` checks projections against signed counts.
4. `compare.py` and `projection_compare.py` compare independent ensembles.
   `study_plot.py` renders a verified numerical study. The separate paper
   workflow joins the historical reduction and matched study at the integer
   block counts. See [publication checks](paper.md).

With PyROOT and the matching compiler, exercise synthetic ROOT events and
the portable result contract from the repository root.

```sh
python3 -B -m unittest discover -s tests -p test_selection.py
python3 -B -m unittest discover -s tests -p test_tune_study.py
```
