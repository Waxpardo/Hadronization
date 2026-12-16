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

On the retained Nikhef layout, the tested AlmaLinux 9 image and local runtime can be entered from a fresh login as follows (the image uses a mutable `latest` tag):

```sh
export PROJECT=/data/alice/ipardoza/hf/project/deploys/hadronization-clean-20260822
apptainer exec --cleanenv --no-home /cvmfs/unpacked.cern.ch/gitlab-registry.cern.ch/sft/docker/alma9-core:latest /bin/bash
cd /data/alice/ipardoza/hf/project/deploys/hadronization-clean-20260822
source ./setup.sh
export PATH=/data/alice/ipardoza/hf/project/full-eta-pdfinfo-r4-20261105/bin:/data/alice/ipardoza/hf/project/publication-data-20260923/pdf-tools/bin:$PATH
./hadronization data verify --scope results
./hadronization plot list --results published
```

For the [numerical reduction command](workflow.md#numerical-reduction), the retained site uses these exact inputs and independent pins. The merge receipt also names the parent collection index; `data verify --scope inputs` checks all six execution attestations and that parent before scanning the bulk files. These are existing read-only inputs, not authorization to start a new reduction:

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

## EPJC balancing-yield accounting

`./hadronization epjc-balance --results published --output /outside/input/balance.json` computes the legacy beauty-first 42-charm/59-beauty allocation from the pinned published numerical archive. It reports signed yields and ten paired delete-one values for the integrated sample and all eleven tune-local activity classes. In this legacy mode the charm sum excludes mixed charm–beauty species and is labelled as a subset diagnostic.

For full open-flavour accounting, add `--mixed-input /data/alice/ipardoza/hf/project/results/epjc-balance/mixed.csv --mixed-sha256 6ab8fa981509fb304ffc4e8a657db976dc9d549db38da787307a6c7e2d9c2080`. The independently validated supplement stays with the data on Nikhef. The command checks its exact digest, full tune/block/class/trigger/species domain and trigger counts against the published parent; it writes only a new external JSON file. The result includes channel counts, signed yields, normalized shares, joint trigger ratios, class boundary records, uncertainties, deletion values and status/reason fields. ROOT is required for archive reading; the estimator itself is independent of ROOT.

The optional supplement can be rebuilt on an admitted ROOT-enabled host from the retained merged sample with `python3 -m pipeline.epjc.extract_mixed --work-dir /outside/all/inputs/new-work`. This is a substantial read-only scan of the three merged ROOT files and writes a compressed intermediate and `mixed.csv` under that fresh work directory; it checks source pins, all class boundaries and the final digest. No generator jobs are involved. The rebuilt path has not yet been qualified on this target.
