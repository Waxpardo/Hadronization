# Acceptance checks for HF_RUN3_V1

Use the analyzed ROOT shards and receipts identified by the checked-in inventory.
The scan reads all 323 shards and checks their digests before analysis. Run on
a compute node with ROOT, a compatible C++ compiler and a fresh external work
directory. Use the full-flavour balance.json.gz from a verified paper package.

    python3 -B -m pipeline.epjc.scan "$ANALYZED" "$WORK/pilot.tsv" --pilot
    python3 -B -m pipeline.epjc.scan "$ANALYZED" "$WORK/counts.tsv"
    python3 -B -m pipeline.epjc.controls "$WORK/counts.tsv" "$BASELINE" "$WORK/controls.json"
    python3 -B -m pipeline.epjc.contrast "$BASELINE" "$WORK/controls.json" "$WORK/changes.csv"

The first shard is a technical check only. The full scan keeps a15_eta4 fixed.
Profile 0 selects both heavy hadrons within absolute eta 4. Profile 1 relaxes
the associate restriction. Profile 2 also relaxes the trigger restriction,
changing the population of triggers. All profiles preserve the original
source blocks, final all-origin positive-PDG trigger convention, direct
associate statuses 81–89 and self-pair exclusion. The scan keeps all signed
open-heavy channels. The reducer selects the relevant sector for each trigger.

Require equal exposure, fixed boundaries after every deletion and exact profile
0 agreement with the baseline OS, SS and trigger counts. A failed check
invalidates the comparison. The charge-weighted sum uses the absolute net
flavour of each associate in the selected sector; the paper counts each
hadron once. Both use the same direct-associate selection. Even with no eta
cut these selections can differ from an unrestricted event-level charge sum.

Columns marked i_minus_j use the difference of corresponding delete-one
estimates. Only 1_minus_0 isolates the associate window at fixed triggers.
Keep the input hashes, executable revision and scan log with each run.

## Equal-size tune samples

Use the following workflow for unit-weight samples with the analyzed ROOT
trees described in the data model. Each file must preserve event ranges,
sources, source_blocks, events and heavy particles outside the paper
acceptance. Supply the same study, cuts, particle catalogue and decay
convention for every tune. The manifest authenticates the selected bytes.
Check physical compatibility and independence of streams when preparing it.

Default fixed blocks use the source_blocks assignment directly (1 through 10).
For existing v2 analyzed inputs, set "block_rule" to "event_ordinal".
The scanner then requires assignment_id = 1 + the first tune-local ordinal
and block = 0, checks coverage and assigns event block 1 + ordinal modulo 10.
This v2 schema supports up to one billion events per tune. Fixed source
blocks use 64-bit event exposure. Both modes require globally disjoint
event IDs.

A custom input manifest has the following shape. Names map to zero-based
tune indices in the sources tree. File paths are relative to the input
directory. Set the expected number of successful events **per tune**.
Replace the two example hashes with the actual SHA-256 digests.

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

Run from the checkout. Set ANALYZED to the input directory, MANIFEST to
the JSON path, PIN to its independently recorded digest, and OUT to an
empty directory outside the checkout and inputs. Each stage reports the
digest needed by the next. Record COUNTS_SHA and BALANCE_SHA from those
receipts.

    ./hadronization balance-scan "$ANALYZED" "$OUT/counts.tsv" \
      --manifest "$MANIFEST" --manifest-sha "$PIN"
    ./hadronization balance --counts "$OUT/counts.tsv" --sha256 "$COUNTS_SHA" \
      --tunes run-a run-b --events-per-tune 1000000 --profile 0 \
      --output "$OUT/finite.json"
    ./hadronization compare --balance "$OUT/finite.json" --sha256 "$BALANCE_SHA" \
      --reference run-a --output "$OUT/differences.csv"

Omit both manifest options for the pinned paper inventory. For its second
step specify MONASH JUNCTIONS CLOSEPACKING and 100000000 events each.
For a single tune, omit the comparison reference. A comparison assumes
independent simulated samples. Never use independent errors for changes
of acceptance within the same events.

The scan accumulates all three profiles in one pass after file verification.
Repeat just the balance command with profile 1 or 2 and a new output to
study acceptance. The counts file is sparse, grouped by tune, with one
row per block, profile, integer multiplicity, signed trigger and signed
associate. Zero in both particle columns denotes exposure. A zero associate
with a nonzero trigger denotes trigger counts. Keep this file intact.
An omitted sparse channel is interpreted as zero by construction.

The reducer uses the fixed paper trigger and display definitions, full
open-flavour catalogue and a15_eta4. It computes integer percentile cuts
per tune, including all ten deletions. It returns signed centers even if
uncertainty is withheld for an unequal block size, an empty block or a
moving class boundary. Undefined ratios stay missing. For balanced samples
use ten equal independent blocks. Inputs with fewer than ten events can
support point estimates only. Inspect block_events, class_events, thresholds
and each estimate's reasons before interpreting differences. The first
threshold vector is pooled, followed by omissions 1 through 10.
The raw block triples refer to the pooled class definition. Use the saved
deletion values when class boundaries move.

Memory depends on occupied channels, activity bins, source ranges and
the output domain. A large-count fixture tests 64-bit arithmetic. It does
not establish throughput for a billion-event ROOT sample. For the exact
published figure and supplement paths use the separate paper instructions.
