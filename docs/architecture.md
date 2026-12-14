# Architecture and data boundaries

The current source implements raw events → analyzed rows → query workspaces and merged sparse data → numerical reduction → saved results and figures. The current published package contains numerical values, covariance information and figures; the raw, analyzed, query-support and merged inputs are retained separately for reanalysis.

`config/locations.local.json` contains machine-specific locators only. `provenance/current.json` and the checked-in source inventories hold independent content identities. The registry does not rewrite historical receipts or change their hashes. The 323 query workspaces and three merged ROOT files required by exact reduction are separate from the 170-member result package.

Scratch/build directories are disposable only when they contain no required receipts, data or witnesses. Do not clear existing historical work areas by name alone. Storage retirement belongs to the storage owner after current-use and custody checks.

The original published figure package was produced with its own historical renderer/runtime. A fresh selected replot and an exact replay of all original figures are different checks. Original-byte verification may need the historical source identity and ROOT 6.40.04; no full public historical replay is claimed here. The b2544ed development checkout and its unique unfinished code remain paused.
