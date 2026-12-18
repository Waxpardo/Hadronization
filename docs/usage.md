# Site setup and retained inputs

The checkout includes the paper results. Start with the [quickstart](quickstart.md) for plots and numbers or the [study guide](studies.md) for new samples. The following settings apply when using retained external inputs.

Copy `config/locations.example.json` to the ignored `config/locations.local.json` and edit the relevant paths. A path can be absolute or relative to the checkout. Set `HADRONIZATION_LOCATIONS` for another registry. For production stages also set `RAW_ROOT` and `WORK_ROOT` in the ignored `config/site.conf`. Keep scratch and outputs separate from all retained inputs.

```sh
./hadronization data inspect
./hadronization data verify --scope metadata
./hadronization data verify --scope results
./hadronization data verify --scope inputs
```

The results check covers all 217 declared members. The inputs check verifies file presence, sizes and small workspace manifests. Add `--hash-inputs` to hash every listed ROOT file. The original query index has historical absolute paths. Moving its files requires an explicit rebind.

For exact verification of the 71 original figures use `./hadronization plot verify-historical --historical-git "$REPOSITORY" --work-dir "$WORK/original" --receipt "$WORK/receipt.json"`. The repository must contain commit `33d4e973fd3e0667199bb9a173a438a85efa52b8`. An independently pinned source bundle is also accepted via `--historical-bundle`. See [reproducibility](reproducibility.md) for the scope of each check.

For the [numerical reduction command](workflow.md#numerical-reduction), the retained site uses these exact inputs and independent pins. The merge receipt also names the parent collection index; `data verify --scope inputs` checks all six execution attestations and that parent before scanning the bulk files.

```sh
B=/data/alice/ipardoza/hf/project/phasea-all-origin-production-20261003
MERGED_INDEX=$B/bulk/merged-v1/index.json
MERGED_INDEX_SHA256=2ed126cfeb209207f3b5001b74f958023ee5874dd00600d9dd453ecc785c0844
EXPECTED_SOURCES=$B/bundles/site-bound-v1/expected-sources.json
EXPECTED_SOURCES_SHA256=f7c1e9eadad30eeda3e8fddb1e356da7e080135b8fc635fe4e86478cdcbeab22
SITE_WORK=$B/bundles/site-bound-v1/work.json
SITE_WORK_SHA256=42874bfc2504f4de2f177c2fd7fe0bbed797c33845e9750d59bdf62c896a2490
COLLECTOR_CLOSURE=$B/control/collections/collection-42874bfc2504f4de/manifest.json
COLLECTOR_CLOSURE_SHA256=1dac1a582bebe22672d541f1c82cf84bdeb282f4f8f73299aec681e25439a714
MERGE_RECEIPT=$B/bulk/merged-v1/merge-receipt.json
MERGE_RECEIPT_SHA256=6196c979faea96e74dbf1aef6a2f0eaf445c27d0134d05b9486660cdb5f0a3de
```

Keep `bulk/merged-v1/merge-verification.json` (SHA-256 `aa8f84de1ee967a27a59de42ee6bca20a4c34b97de23c3496c6c01e70a1f7e46`) and the receipt's parent `control/collections/collection-42874bfc2504f4de/index.json` (SHA-256 `08e1f4003fa360fe9595923a1d67b4ab3df20cd9578c65e9bba1d8e471b4c46f`). Preserve their original locators unless a separately verified rebind is made.

## Reconstruct the mixed-flavour inputs

Use [the reference workflow](reproducibility.md) for all observables. The low-level commands here isolate the historical allocation check.

`./hadronization balance-root --results published --output /outside/input/balance.json` computes the legacy beauty-first 42-charm/59-beauty allocation from the pinned published numerical archive. It reports signed yields and ten paired delete-one values for the integrated sample and all eleven tune-local activity classes. In this legacy mode the charm sum excludes mixed charm–beauty species and is labelled as a subset diagnostic.

For full open-flavour accounting, set `MIXED` to the absolute path of the verified `mixed.csv` described below. Add `--mixed-input "$MIXED" --mixed-sha256 6ab8fa981509fb304ffc4e8a657db976dc9d549db38da787307a6c7e2d9c2080`. The independently validated supplement stays with the data on Nikhef. The command checks its exact digest, full tune/block/class/trigger/species domain and trigger counts against the published parent; it writes only a new external JSON file. The result includes channel counts, signed yields, normalized shares, joint trigger ratios, class boundary records, uncertainties, deletion values and status/reason fields. ROOT is required for archive reading; the estimator itself is independent of ROOT.

The optional supplement can be rebuilt on an admitted ROOT-enabled host from the retained merged sample with `python3 -m pipeline.reduce.balance.extract_mixed --work-dir /outside/all/inputs/new-work`. This is a substantial read-only scan of the three merged ROOT files and writes a compressed intermediate and `mixed.csv` under that fresh work directory; it checks source pins, all class boundaries and the final digest. No generator jobs are involved.
