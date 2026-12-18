# Data access and results

The active machine may keep these files outside the checkout. Run `../hadronization data inspect` for configured locations and see [usage](../docs/usage.md). Relative `results/` links below apply when the package is in `data/results`; otherwise use the configured results path. `data verify --scope inputs` checks presence and sizes; add `--hash-inputs` for a full large-file hash pass.

[Documentation index](../README.md#documentation)

The `HF_RUN3_V1` result contains 300 million successful events from 3,000 accepted sources. MONASH, JUNCTIONS and CLOSEPACKING each contribute 100 million events in ten original blocks.

Start with the [researcher handover guide](../docs/quickstart.md) for tasks
that use the files included in the Git checkout.

## Data locations

| Layer | Where to get it | What it supports |
| --- | --- | --- |
| Included results | [Numerical ROOT](results/numerical/numerics.root), [family products](results/numerical/family-products/), [exports](results/numerical/exports/), [PDFs](results/figures/pdfs/), [PNGs](results/figures/pngs/) and the [trigger](results/figures/trigger-comparison.root) and [baryon/meson](results/figures/baryon-meson-comparison.root) ROOT companions | Saved values, covariance and figures. The family products retain primitives for recalculating the supported comparisons. |
| Public merged ROOT | [GitHub release](https://github.com/Waxpardo/Hadronization/releases/tag/hf-run3-all-origin-20261007), [downloader](fetch-merged.py) and [download manifest](merged-download.json). Three files, 11,024,344,504 bytes in total. Allow 24 GB of local working space. | New sparse projections within the stored axes and original blocks. |
| Raw events | Nikhef `/data/alice/ipardoza/hf/project/deploys/hadronization-clean-20260822/data/raw`. The [bulk storage record](bulk-storage.json) and [raw manifest](raw_manifest.jsonl) cover 3,000 accepted files and 284,750,292,184 bytes. | Repeating event analysis when the raw records contain the needed information. |
| Analyzed records | Nikhef `/data/alice/ipardoza/hf/project/deploys/hadronization-clean-20260822/data/analyzed/HF_RUN3_V1`. The [analyzed inventory](analyzed-inventory.json) covers 323 files and 158,720,142,481 bytes. | Rebuilding the supported query inputs. |
| Query support | Nikhef `/data/alice/ipardoza/hf/project/phasea-all-origin-production-20261003/bulk/shard-*/attempt-00/workspace/`. The [collection index](merged/index.json) identifies the exact 323 ROOT files and attempts, totaling 69,805,257,918 bytes. | Exact retained rows for numerical reduction and source closure. Use the index for membership. |
| Site merged ROOT | Nikhef `/data/alice/ipardoza/hf/project/phasea-all-origin-production-20261003/bulk/merged-v1/`. The [partition locators](merged/index.json) and [merge verification](merged/merge-verification.json) record the same file hashes as the public copies. | The merged sparse inputs used with query support for exact reduction. |

The Nikhef paths are recorded locators. Current availability requires a
separate check. Use your own Nikhef account and arrange authorized access
with the [data custodian](#external-data-and-retention). Keep provenance
records, checksums and closure receipts alongside their inputs. Exact
production reduction needs the query support and its closure as well as
the merged ROOT files.

## Included results

The [collaboration package](results/manifest.json) contains numerical ROOT, 91 figure PDFs, 91 PNGs, 71 original ROOT canvases, [signed counts and estimates](results/figures/balance.json.gz), tables and exact manifests. The [numerical report](results/numerical/report.json) records 60,860 points with separate value and uncertainty statuses. The tables retain explicit missing values.

The result uses inclusive pair pT and final triggers from all origins. Its identity recipe keeps 202 signed open-heavy associates separate. The fine query retains all 219 catalog identities, including hidden-heavy states.

The paired overview shows seven charm and eight beauty ground-state meson, Lambda and Sigma identities per trigger. Separate single-trigger figures show 28 charm and 43 beauty ground, star and prime identities. The numerical archive keeps all 202 signed open-heavy identities.

The [trigger comparison](results/figures/pdfs/supplemental.balancing.trigger_comparison.pdf) shows the ratio of baryon-trigger to meson-trigger balancing yields within each tune. Its [ROOT companion](results/figures/trigger-comparison.root) stores 45 ratios and their joint block covariance. Charm compares the same signed associates. Beauty compares charge-conjugate associates: the upper species label denotes the numerator and the lower label denotes the denominator. See the [scientific definition](../docs/science.md#comparison-between-trigger-species).

The [summed baryon-to-meson comparison](results/figures/pdfs/supplemental.balancing.baryon-meson.all-triggers.pdf) shows the baryon sum divided by the meson sum for D0, Lambda_c+, B+ and Lambda_b0 triggers. Its [ROOT companion](results/figures/baryon-meson-comparison.root) preserves fine-species membership, original-block primitives, four observables, deletion factors and covariance. The [CSV](results/figures/baryon-meson-comparison.csv) is a compact view of the same payload.

Upper baryon-to-meson activity panels use linear vertical axes. Tune-comparison panels for balancing yields and baryon-to-meson ratios use logarithmic axes. ROOT and status records retain unavailable and nonpositive ratios that the logarithmic panels cannot draw.

| Product | Location | Use |
| --- | --- | --- |
| Numerical authority | [numerics.root](results/numerical/numerics.root) | Values, covariance factors, statuses and provenance |
| Vector figures | [PDFs](results/figures/pdfs) | Paper figures, supporting views and signed heavy-hadron spectra |
| Raster figures | [PNGs](results/figures/pngs) | Matching full-page RGB images at 300 dpi |
| Tables | [exports](results/numerical/exports) | Accounting, exact CSV values, TeX tables and missing states |
| Selected presentation | [plot.json](results/config/plot.json) | Exact configuration for the distributed figures |
| Source inventory | [raw_manifest.jsonl](raw_manifest.jsonl) | Accepted raw identities, original blocks, bytes and SHA-256 values |
| Sample definition | [campaign.json](campaign.json) | Collision setup, tunes, source rules and provenance |
| Attempt inventory | [attempts.csv](attempts.csv) | 3,127 attempts, including 127 discarded attempts |

The raw inventory records 284,750,292,184 ROOT bytes. The attempt ledger does not provide event-trial counts for every attempt. The accounting table preserves this missing state.

## Verify or change figures

Use the [researcher handover guide](../docs/quickstart.md) for a byte check,
figure and numerical role lists, a selected PDF/PNG render, a filtered
numerical export, a visualization example and an editable style example.

`./hadronization results verify --results published` checks the 217
declared package files against the independent publication pin, including the
91 pairs. The [full package verifier](../docs/cli-reference.md#hadronization-package-verify)
also reads numerical ROOT and verifies the figure products. Reopening original
canvases needs a compatible renderer and external work space. A local
render with the [renderer dependencies](../docs/installation.md) uses the
same saved numerical inputs and writes its own PDF/PNG pairs, ROOT canvas
archive, drawing records and manifest.

The [all-tune correlation example](../docs/quickstart.md#try-a-presentation-variant)
renders a different view of saved values into a fresh output directory. To change the
signed recipe for the trigger comparison, use
[the comparison workflow](../docs/workflow.md#compare-trigger-samples).
The paper set contains 69 base pairs, two original comparison pages and
20 pages from the signed counts. All appear in `plot list`.

## Download merged ROOT

The [GitHub release](https://github.com/Waxpardo/Hadronization/releases/tag/hf-run3-all-origin-20261007) distributes the three completed ROOT files. The files occupy 11,024,344,504 bytes together. Each file contains five sparse families with ten original blocks. The [download manifest](merged-download.json) binds every transfer part and complete ROOT file to its size and SHA-256.

| File | Tune | Bytes |
| --- | --- | --- |
| `tune-00.root` | MONASH | 3,743,012,318 |
| `tune-01.root` | JUNCTIONS | 3,668,024,927 |
| `tune-02.root` | CLOSEPACKING | 3,613,307,259 |

Each file exceeds GitHub's release-asset limit. The downloader concatenates transfer parts to restore the original bytes. This operation does not run ROOT or repeat the scientific merge.

Allow 24 GB of free local storage for ROOT files, cached parts and temporary output. This command needs network access to GitHub. It needs neither site credentials nor ROOT.

```sh
python3 data/fetch-merged.py --output data/work/merged
python3 data/fetch-merged.py --output data/work/merged --verify-only
```

The downloader retains complete parts in `.parts` under the output directory. A restart reuses parts only after checksum verification. It refuses different existing files and symbolic output paths. A failed transfer cannot replace a completed ROOT file. Interrupted partial transfers restart from the affected part.

For parts downloaded through a browser or another transfer tool, use `--local-parts DIRECTORY`. The command checks the same hashes before restoring ROOT files. `--verify-only` reads the complete files without network access or filesystem changes.

## Explore sparse projections

The files retain activity, trigger, pair, kinematic and closure histograms. Object names include the sparse family, original block and physical component. Read the exact names from the index. The [collection index](merged/index.json) lists every object and its block. The [dictionary](merged/dictionary.json) defines signed-PDG ordinals. See the [axis reference](../docs/data-model.md#sparse-axes) before selecting bins.

With PyROOT installed, this example projects the full MONASH activity count from all ten blocks:

```sh
python3 - <<'PYCODE'
import ROOT
import json
from pathlib import Path
ROOT.gROOT.SetBatch(True)
f = ROOT.TFile.Open("data/work/merged/tune-00.root", "READ")
assert f and not f.IsZombie()
total = None
index = json.loads(Path("data/merged/index.json").read_text())
partition = next(p for p in index["partitions"] if p["tune"] == "MONASH")
for item in partition["sparse_objects"]["activity"]:
    h = f.Get(item["name"])
    assert h and h.GetAxis(2).GetName() == "a15_eta4"
    ROOT.SetOwnership(h, True)
    projection = h.Projection(2)
    projection.SetDirectory(0)
    if total is None:
        total = projection
    else:
        total.Add(projection)
    del h
count = total.Integral(0, total.GetNbinsX() + 1)
assert count == 100000000
print("MONASH events:", int(count))
f.Close()
PYCODE
```

Keep block contributions separate when constructing a new estimator. THnSparse Sumw2 errors are not the jackknife covariance. Use the [statistical method](../docs/science.md#jackknife-and-covariance) for nonlinear estimates and tune comparisons.

Merged files support new projections within their stored axes. They do not contain the query support TTrees. The production reducer still needs those exact rows for its complete estimators and provenance checks. A new scientific selection can require reduction from retained query files, but it does not require generation or merging.

The numerical package also includes [selected-state primitives](results/numerical/family-products/paper-fine.root), [identity-mapped primitives](results/numerical/family-products/families.root) and [shared counts](results/numerical/family-products/shared.root). Their [manifest](results/numerical/family-products/manifest.json) binds the exact 202-state recipe. The merged query retains the complete 219-state catalog.

The alternative 82-to-42 family recipe remains supported for a separate reduction. It does not describe the published result.

## External data and retention

[bulk-storage.json](bulk-storage.json) identifies the custodian, access method, checksum inventories and retention rules. The original query collection contains 323 ROOT files and 69,805,257,918 ROOT bytes. The collection index binds their identities and locations. Its `EXTERNAL_ACCEPTANCE_REQUIRED` state describes that index alone; the numerical package separately retains its admission closure.

Raw, analyzed and query inputs require custodian-approved Nikhef access. GitHub downloads of merged ROOT need no Nikhef account. The small files under [tests/fixtures](../tests/fixtures) contain synthetic data and cannot replace the research sample.

Retain accepted raw and analyzed data because sparse histograms do not preserve their full information. Retain query support rows for exact reduction and diagnostics. Preserve active merged files and release assets while their result remains in use. Do not replace a published asset with different bytes under the same name. Move storage only with a new locator record and verified copies.
