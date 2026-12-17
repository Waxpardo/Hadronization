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
