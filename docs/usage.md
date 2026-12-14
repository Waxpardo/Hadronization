# Using the current sample

Run these commands from this checkout, on a machine with access to the retained data. Copy `config/locations.example.json` to `config/locations.local.json` and set the real locations. The local file is ignored by Git. Paths can be absolute or relative to this checkout. `HADRONIZATION_LOCATIONS` can point to another explicit registry. The `results` location must contain the independently pinned published package. For existing generation and analysis commands, also set `RAW_ROOT` and `WORK_ROOT` in the ignored `config/site.conf` to the same raw and scratch locations; the legacy runtime reads that file separately.

```sh
./hadronization data inspect
./hadronization data verify --scope metadata
./hadronization data verify --scope results
./hadronization data verify --scope inputs
./hadronization results list --results published
./hadronization plot list --results published
```

The default input check verifies file presence and sizes and checks each small query workspace manifest against its pin. It does **not** hash the large input ROOT files. `--scope inputs --hash-inputs` reads and hashes every listed input and can take substantial time and I/O. Results verification checks all 170 package member hashes. Neither check generates events.

For saved numbers and selected PDF/PNG figures, use the commands in [quickstart](quickstart.md#read-or-visualize-saved-numbers). They require PyROOT, a compatible C++/ROOT runtime and, for plots, Ghostscript and Poppler. Put outputs and work directories outside all retained inputs; the registry's `scratch` is a suggested location, not a deletion target.

For a changed scientific selection, use the retained raw/analyzed/query/merged identities and the [workflow](workflow.md). The query collection index contains historical absolute locators; retaining or deliberately rebinding those locators remains necessary for exact reduction. Merely changing the registry is not a rewrite of that index. New independent production and full-eta qualification remain paused and unqualified.

To verify the *original* 71 figures with the separately pinned historical source, use `./hadronization plot verify-historical --historical-git /path/to/local/repository --work-dir /path/to/new/work --receipt /path/to/new/receipt.json`. The repository must contain source commit `33d4e973fd3e0667199bb9a173a438a85efa52b8`; alternatively provide `--historical-bundle` with the independently pinned small source bundle. This is a separate, runtime-specific and potentially long replay, not required for ordinary saved-result replotting. It has not yet been qualified on this target.
