# Raw-v7 intake for the EPJC scans

Use a Python 3 and C++17 environment with CERN ROOT and root-config on PATH.
Pin the exact raw manifest bytes. Paths in the manifest resolve beneath the raw
directory. For example, a two-tune manifest has this structure (replace the
hash placeholders with the 64 lowercase hexadecimal SHA-256 digits).

```json
{
  "tunes": ["tune A", "tune B"],
  "files": [
    {"tune":"tune A","path":"a/part.root","sha256":"<digest>","events":1000},
    {"tune":"tune B","path":"b/part.root","sha256":"<digest>","events":1000}
  ]
}
```

```sh
./hadronization intake --raw /data/raw --manifest /data/inputs.json \
  --manifest-sha "$raw_manifest_sha" --output /results/analyzed --events-per-tune 100
```

With no event limit, every tune must have the same positive total. With a
limit, each tune contributes its first requested number of successful events in
manifest order, including a prefix of the last needed file. Intake checks the
digest of every consumed file and cross-checks its v7 job metadata against its
declared tune, full successful event count, completion flag and physical tree
entry count. Selected entries retain their canonical contiguous raw event IDs.
Duplicate input digests, overlapping selected ID ranges and multiple selected
attempts for one campaign/tune/logical source fail the run.

By default the scan block cycles from 1 to 10 by tune-local selected event
ordinal. For fixed source assignments, include an integer `block` in 1..10 on
**every** file record. These assignments also apply when selecting prefixes.
The historical replay uses fixed assignments supplied by its inventory.
The scanner's ordinal schema supports up to one billion events per tune.
Larger samples use fixed assignments.

The new output directory contains one ROOT shard per consumed raw file and
`manifest.json`. The CLI prints the analyzed manifest path and SHA-256 for
the scan's `--manifest` and `--manifest-sha`. The JSON records the raw manifest
pin, selected count and parent digest of each shard. Tune IDs index the input
tune list. Source ID 0 is local to each single-source shard.

| Tree | Columns |
|---|---|
| events | event_id, weight, a15_eta1, a15_eta4 |
| heavy | event_id, heavy_index, pdg, status, final, open, selected, charge3, pt, eta, phi |
| sources | source_id, tune, events |
| event_ranges | source_id, first_id, count |
| source_blocks | source_id, assignment_id, block |

The projection retains each raw heavy record with its stored kinematics and
classification. The acceptance and diagnostic scans perform their own cuts.
The historical lossless translator remains the entry point for the complete
16-tree scientific shard.
