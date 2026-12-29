# Installation

[Documentation index](../README.md#documentation)

## Choose dependencies for your task

| Published-sample task | Prerequisites |
| --- | --- |
| Open the shipped PDF or PNG files | Any PDF or image viewer |
| Check the published package bytes or list published figures and numerical roles | Configured results package and Python 3.9 or later |
| Read and export saved ROOT values or run the uncertainty example | Python with PyROOT from a matching ROOT installation |
| Render or verify selected figures | ROOT with `root-config` and PyROOT, a C++17 compiler, Matplotlib, Ghostscript (`gs`) and Poppler (`pdffonts`, `pdfinfo` and `pdftotext`) |
| Download public merged sparse files | Python, GitHub access and disk space |
| Project merged sparse files | Downloaded ROOT files and Python with PyROOT |

Use the [published-sample quickstart](quickstart.md) for the corresponding
commands. PYTHIA and HTCondor are optional for saved-result work. The
[experimental independent-sample reference](independent-samples.md)
describes their use for generation.

## Runtime contract

| Component | Requirement and consumer |
| --- | --- |
| Git | Required for checkout identity, source-attested production, paper replay and source-based tests. Use a clone with commit history. |
| Python | Version 3.9 or later according to `doctor`. Numerical ROOT access additionally needs PyROOT. |
| C++ compiler | C++17 support. Builds record their compiler and flags. When ROOT brings a GCC runtime, ROOT-only commands give the selected compiler’s `libstdc++.so.6` precedence. Check `CXX` in the site configuration if a worker reports missing `GLIBCXX` versions. Query and native statistical builds disable floating-point contraction. |
| ROOT | Required for analysis, query, merge, numerical archives and rendering. Provide `root-config` and matching PyROOT. |
| Matplotlib | Required for balancing pages and tune-study plots. Install with NumPy and a sans-serif font such as Liberation Sans. |
| PYTHIA | Version 8.317 for generation. Provide headers, library, XML data and `pythia8-config`. |
| Bash or zsh | Required to source `setup.sh`. |
| Ghostscript | Required for both image formats. The `gs` command embeds PDF fonts and exports full-page PNGs at 300 dpi. |
| Poppler | `pdffonts` checks fonts and `pdfinfo` checks page count and dimensions. The two corrected trigger tables also use `pdftotext` to check cell contents. |
| HTCondor | Required only for scheduler execution. Preparation alone does not submit jobs. |
| TeX | Optional for compiled tables. Exports use `booktabs`, `longtable`, `pdflscape` and `siunitx`. |

The historical cluster query route checks ROOT 6.30.01, GCC 14.2.0, PYTHIA 8.317, x86_64 and AlmaLinux 9.6. Its image and CVMFS paths reside in [condor.py](../pipeline/query/condor.py) and the generated bundle. A different operating-system minor version fails its execute-node probe.

Local code has Darwin and Linux publication paths. This does not establish support for every ROOT, compiler or filesystem version. The site resolver checks an exact ROOT version only when `ROOT_VERSION` is set. Always run the commands below on the intended machine.

Run `./hadronization doctor --task inspect` for PyROOT, `--task figures` for Matplotlib figure pairs, `--task render` for the full saved-result renderer, or `--task study` for a raw or analyzed scan. These workflows and checks work from a source export. Bare `doctor` and `--task reference` check Git identity. Reference diagnostics show whether the checkout is clean. Choose [accepted raw files](reproducibility.md#rebuild-from-accepted-raw-files) or [retained campaign inputs](reproducibility.md#reproduce-from-retained-merged-data) for replay.

ROOT and PyROOT must belong to the same installation. A working `root-config` does not prove that Python can import ROOT. The generator additionally checks PYTHIA headers, library, XML data and configuration flags.

## Configure one machine

From the repository root, copy the site template:

```sh
cp config/site.example.conf config/site.conf
```

Edit `config/site.conf` before sourcing it. Replace the example paths with installed software and allocated storage. This file uses `KEY=VALUE` records, not shell syntax. The parser removes optional outer quotes and refuses duplicate keys. The [site table](configuration.md#site-settings) describes each supported key.

For dependencies already on `PATH`, the site file is optional. `setup.sh` resolves software and exports environment variables. It does not install dependencies.

```sh
source ./setup.sh
python3 pipeline/generate/runtime.py json
```

For numerical exports or rendering, confirm that the Python interpreter can import ROOT. For rendering, also check the build runtime.

```sh
python3 -c 'import ROOT; print(ROOT.gROOT.GetVersion())'
python3 pipeline/generate/runtime.py check --require-root
```

Before rendering, check the image tools:

```sh
gs --version
pdffonts -v
pdfinfo -v
pdftotext -v
```

The renderer records the Ghostscript version and raster-export executable hash in its manifest. A missing tool, an unembedded font or a failed PNG export stops publication. Each PDF must contain exactly one page.

Before generation, require PYTHIA as well:

```sh
python3 pipeline/generate/runtime.py check --require-root --require-pythia
```

A version, library, header or XML mismatch stops resolution. Correct the installation or site configuration before building. Do not substitute unverified binaries in an existing prepared build pack.

## Scratch and outputs

Use real, writable directories without symlink components. Keep raw input, build scratch and published output roots disjoint. Analysis publication requires compatible filesystem placement for its hard-link operation. Query publication checks its own path and filesystem constraints.

Set `TMPDIR` to allocated disk space before running tests or reductions. Avoid a small system temporary volume for ROOT construction. This example creates local scratch under an ignored directory:

```sh
mkdir -p data/work/tmp
export TMPDIR="$PWD/data/work/tmp"
```

A published output destination must be new. Most stages refuse an existing output destination, even when its contents look reusable. The reducer scratch directory must already exist. Analysis has a separate verified resume mode. See [restart rules](workflow.md#restart-and-failure-rules).

## Development verification

Use [the quickstart package check](quickstart.md#verify-and-browse-the-package)
for the distributed results. The following development checks need no
external research data or scheduler:

```sh
python3 pipeline/generate/study_contract.py check
./hadronization generate --purpose inventory
./hadronization verify
```

`verify` runs Python unittest discovery under `tests/`. Tests compile C++ and create temporary synthetic ROOT products when their dependencies exist. Some tests skip without ROOT, PYTHIA, Linux facilities or separately configured fixture collections. Read skipped cases and the final exit status. A successful reduced environment run does not certify an unavailable production runtime.

Analysis and plotting check their inputs and outputs without running the development suite. While editing, select modules or individual tests by name. Run the full suite in the target runtime before release.

```sh
./hadronization verify test_tune_study test_study_plot
```

Use `test_selection` for η cuts, `test_query_model` for configuration, `test_projection_interface` for covariance checks or `test_rebuild` for raw reconstruction. Run the [independent numerical checks](reproducibility.md) separately.

The [file reference](file-reference.md#tests) identifies the test modules. The [reproducibility guide](reproducibility.md) describes a fresh-cache check and a small synthetic chain.
