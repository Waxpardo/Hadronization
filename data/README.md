# Current data

`HF_RUN3_V1` has 300 million accepted events, 3,000 raw sources and 323 analyzed shards. The result package has 170 pinned payload files, including 71 PDF/PNG pairs.

Use `../hadronization data inspect` to see configured locations and `../hadronization data verify --scope inputs` for presence/size checks. Add `--hash-inputs` only when a full large-file SHA-256 pass is appropriate. `../hadronization data verify --scope results` checks the current result bytes. Scientific identities and inventory pins are in [provenance/current.json](../provenance/current.json), `bulk-storage.json`, `raw_manifest.jsonl`, `analyzed-inventory.json` and `merged/index.json`.

Exact reduction needs the query workspaces and their source-bound collection/merge metadata, not just the three merged ROOT files. The existing query index records original absolute locations; location changes require a verified mapping or preserved paths. See [usage](../docs/usage.md) and [science](../docs/science.md). No raw or analyzed input is bundled into a replot.
