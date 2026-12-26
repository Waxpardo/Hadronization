# Acceptance checks for HF_RUN3_V1

Use [study run](studies.md) for configurable tune comparisons. For the
matched paper controls below, set `ANALYZED` to the directory holding the
323 accepted ROOT shards and receipts, `BASELINE` to `balance.json.gz` from
a verified [full-flavour supplement](reproducibility.md), and `WORK` to fresh external
scratch. Run on a compute node with ROOT and a compatible C++17 compiler.

```sh
./hadronization balance-scan "$ANALYZED" "$WORK/pilot.tsv" --pilot
./hadronization balance-scan "$ANALYZED" "$WORK/counts.tsv"
python3 -B -m pipeline.reduce.balance.controls "$WORK/counts.tsv" "$BASELINE" "$WORK/controls.json"
python3 -B tests/balance_charge_check.py "$WORK/controls.json"
python3 -B -m pipeline.reduce.balance.contrast "$BASELINE" "$WORK/controls.json" "$WORK/changes.csv"
```

The pilot checks only the first shard. The full scan verifies all shard
and receipt hashes against the pinned inventory. Leave the windows at their
defaults for these controls. Profile 0 uses |η| ≤ 4 for both particles.
Profile 1 removes the associate restriction. Profile 2 removes both.
All three preserve the original source blocks and `a15_eta4`.

Require equal exposure, fixed boundaries under every deletion and exact
profile 0 agreement with the baseline OS, SS and trigger counts. The
charge-weighted sum weights each associate by absolute net flavour in
the trigger sector. The paper counts each hadron once. Even unrestricted
η retains the particle and status selections.

The `i_minus_j` columns subtract corresponding deletion estimates. Only
`1_minus_0` isolates the associate window at fixed triggers. Keep the input
hashes, executable revision and scan log.

## Equal-size tune samples

For a custom scan, set `INPUTS` to an analyzed manifest like this one and
`INPUT_SHA` to its independently recorded SHA-256. Replace the placeholders
with the file hashes. Each path resolves beneath `ANALYZED`. Tune names are
unique and map to zero-based indices in list order.

```json
{
  "tunes": ["run-a", "run-b"],
  "expected_events_per_tune": 1000000,
  "files": [
    {"path": "a.root", "sha256": "<sha256 of a.root>"},
    {"path": "b.root", "sha256": "<sha256 of b.root>"}
  ]
}
```

Each tune needs the declared positive number of unit-weight successful
events. Keep globally disjoint event IDs and all heavy rows needed for
the widest selection. Verify compatible physics settings and independent
streams before comparing tunes.

`--trigger-eta`, `--associate-eta` and `--activity-eta` default to `4`.
Each accepts a positive symmetric bound, a closed `LOW:HIGH` interval or
`all`. Removing heavy cuts leaves the charged counter unchanged.
HF_RUN3_V1 stores charged activity only for |η| ≤ 1 and |η| ≤ 4.
Other samples need a matching analyzed counter for a new window
or [raw charged information](intake.md#charged-activity).

## Analyzed ROOT trees

Use [raw intake](intake.md) or provide compatible ROOT shards. The scanner
reads scalar branches with the following types.

| Tree | Required fields for the default balance scan |
|---|---|
| `sources` | `source_id`, `tune` as UInt_t and `events` as ULong64_t |
| `event_ranges` | `source_id` as UInt_t and `first_id`, `count` as ULong64_t |
| `source_blocks` | `source_id`, `assignment_id`, `block` as UInt_t |
| `events` | `event_id` as ULong64_t, `weight` as Double_t and `a15_eta4` as Int_t |
| `heavy` | `event_id` as ULong64_t, `heavy_index`, `pdg`, `status` as Int_t, `final`, `open` as UChar_t and `eta` as Double_t |

Order events by ID within each shard and group heavy rows in the same order.
Heavy indices must be unique and nonnegative within an event. This schema
uses signed PYTHIA status codes. Raw-v7 intake and the scanner require
`heavyIsFinal == (heavyStatus > 0)` and `final == (status > 0)`, respectively,
on every heavy row before selection. A status-91 D⁰ counts as a trigger
inside its window even without partners. When exporting compatible shards
from another format, map its status codes to the PYTHIA convention.
The scanner also checks open flavour against PDG content and `selected`
against the registry when present. [Projections](projections.md) require
`heavy.selected` as UChar_t, `heavy.pt` and `heavy.phi` as Double_t, and
`events.a15_eta1` as Int_t.

Any activity choice other than η4 also requires `a15_eta1`. Unrestricted
charged activity adds `events.a15_all`. Other custom windows require
`events.a15_custom` and file-level `TParameter<double>` objects
`a15_custom_eta_low` and `a15_custom_eta_high` exactly matching the requested
bounds. Both additional counters use Int_t. Counts must be nonnegative and
consistent across nested windows. A window wholly inside [−4, 4] and
disjoint from [−1, 1] can contain at most `a15_eta4 - a15_eta1` particles.
With ten in each stored window, [2, 3] must therefore be empty. Closed
windows touching ±1 can share particles at the endpoint. Projections require
all charged counts used by the scan to lie in 0–4095.

With the default `block_rule` of `fixed`, each source has `assignment_id=0`
and `block` in 1–10. For `"block_rule":"event_ordinal"`, each source covers
one range with `block=0` and `assignment_id` equal to one plus its first
zero-based tune-local ordinal. Each event takes block 1 + (ordinal modulo 10).
Ordinals must cover each tune exactly and support up to one billion events
per tune. Fixed assignments use 64-bit exposure. Large-count arithmetic
tests do not establish throughput.

Check `block_events` for each tune. Study standard errors require ten equal,
nonempty blocks. For ordinal assignment, 1,000,000 events meet this condition
and 1,000,001 do not. A prefix of a fixed assignment may omit entire blocks.

## Reduce saved counts

Use fresh paths outside the checkout and input directory. This example
uses a signed associate window. For the pinned inventory omit both manifest
options and supply the three accepted tune names and 100000000 events each
to `balance`. Save `COUNTS_SHA` from the scan receipt's `sha256` and
`BALANCE_SHA` from the reducer output before the next step.

```sh
./hadronization balance-scan "$ANALYZED" "$WORK/custom.tsv" \
  --manifest "$INPUTS" --manifest-sha "$INPUT_SHA" \
  --trigger-eta 2 --associate-eta=-4:-1 --activity-eta 1
./hadronization balance --counts "$WORK/custom.tsv" --sha256 "$COUNTS_SHA" \
  --tunes run-a run-b --events-per-tune 1000000 --profile 0 \
  --output "$WORK/balance.json"
./hadronization compare --balance "$WORK/balance.json" --sha256 "$BALANCE_SHA" \
  --reference run-a --output "$WORK/differences.csv"
```

For labels beginning with a dash, replace `--tunes run-a run-b` with repeated options such as `--tune=-shift --tune="variant B"`. Use the same names and order as in the counts.

Keep the sparse TSV intact, including the `#windows` line for nondefault
selections. One scan supplies all three [balance profiles](studies.md#choose-windows-and-activity-classes).
Repeat `balance` with another profile or new `--fixed-nch` cuts and a fresh
output. Counts are grouped by tune, block, profile, integer activity, trigger
and associate. Two zero particle IDs denote event exposure. A zero associate
alone denotes trigger exposure. Omitted cells count as zero.

Positive-PDG triggers include all final origins and triggers without partners.
Distinct final open associates require status 81–89. OS and SS refer to
opposite and same net flavour signs. Mixed charm–beauty states enter each
applicable balance sector, giving 61 charm and 59 beauty OS partners.
The [angular sums](projections.md#bins-and-normalization) use 42 and 59.

Inspect `uncertainty_status` and `reasons`. Moving or unresolved boundaries,
unstable denominators and empty channels can withhold errors. Undefined
centers stay missing. For paired changes use the stored deletion estimates.
Raw OS/SS/trigger triples follow the pooled class boundaries. See
[zero support and zero dispersion](science.md#jackknife-and-covariance).
