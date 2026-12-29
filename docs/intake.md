# Raw-v7 intake for tune studies

[Study runs](studies.md) handle raw intake automatically. Run `intake`
separately to keep ROOT shards for later scans. Both routes require ROOT,
`root-config` and a matching C++17 compiler.

## Raw input manifest

Set `RAW` to the input directory and `INPUTS` to a JSON file like this one.
Use paths relative to `RAW`, full successful event counts and 64 lowercase
hexadecimal SHA-256 digits per file. Set `INPUT_SHA` to the independently
recorded digest of the exact JSON bytes.

```json
{
  "tunes": ["run-a", "run-b"],
  "files": [
    {"tune":"run-a","path":"a/part.root","sha256":"<digest>","events":1000},
    {"tune":"run-b","path":"b/part.root","sha256":"<digest>","events":1000}
  ]
}
```

To compare these tunes in one run, set `WORK` to a writable directory
outside the checkout and raw inputs. Use new output paths. This example
takes the first 100 successful events per tune and renders one overlay.

```sh
./hadronization run --raw "$RAW" --manifest "$INPUTS" --sha256 "$INPUT_SHA" \
  --events-per-tune 100 --reference run-a --output "$WORK/study" \
  --figures "$WORK/overview.pdf" --page profile-0-overlay-overview
```

Omit `--figures` and `--page` for numbers alone. A PDF requires Matplotlib. See
[plot selection and verification](studies.md#verify-and-reuse-results)
to replot the study. For standalone intake, choose a fresh `ANALYZED`
directory outside the raw directory and checkout. This low-level command
uses `--manifest-sha` for the same input digest.

```sh
./hadronization intake --raw "$RAW" --manifest "$INPUTS" \
  --manifest-sha "$INPUT_SHA" --events-per-tune 100 --output "$ANALYZED"
```

Without a limit, each tune must have the same positive total. A limit takes
events in manifest order and may split the last file. Intake verifies each
consumed file's digest, completion, tune, full successful count and tree size.
It checks canonical event IDs and rejects repeated digests, overlapping IDs
and repeated attempts for a selected logical source.

When present, `job_metadata.seed` must be an `Int_t` from 1 to 900,000,000.
Intake rejects repeated seeds across all consumed files, including different
tunes, because comparisons assume independent samples. Older files without
this branch remain readable and skip the seed check. Distinct seeds alone
do not establish statistical independence.

Raw-v7 IDs encode campaign, tune slot, logical source, attempt and successful
event index. Each file holds at most 2²⁰ events. Each campaign has slots 0–3.
The default slot is the tune's zero-based list index. Set `"tune_ordinal": 2`
on a file from slot 2 if the list order differs. Preserve original IDs and
consistent campaign and slot mappings. The analyzed tune index follows the list.

By default, blocks cycle from 1 to 10 by tune-local event ordinal, up to one
billion events per tune. For fixed assignments, supply an integer `block`
from 1 to 10 on every file. Prefixes preserve fixed assignments. Use these
assignments for larger totals.

## Charged activity

Intake always copies the η1 and η4 counters and checks
0 ≤ `a15_eta1` ≤ `a15_eta4`. Add `--activity-eta all` or, for example,
`--activity-eta=-5.125:-2.25` to prepare an additional counter. Pass the same
window to [the scan](acceptance.md#reduce-saved-counts). With `run --raw`,
supply the activity window once. The independent `--trigger-eta` and
`--associate-eta` cuts apply during the scan.

| Requested window | Raw requirement | Additional event branch |
|---|---|---|
| `1` or `4` | Standard η1 and η4 counters | None |
| `all` | Complete `Int_t` branch `multiplicity_primary_charged_all_v1`, or complete audit coverage if absent | `a15_all` |
| Other finite window | Complete activity vector or complete audit coverage | `a15_custom` |

The [independent sample option](independent-samples.md#retain-charged-pseudorapidities)
adds a signed `vector<double>` named `activityChargedEtaV1` alongside the
all-η count. Intake checks vector length, finite values and exact reproduction
of both stored windows. Each new interval counts vector entries between
its inclusive endpoints. Reuse the original raw files for another definition.

A stored all-η count must be at least the η4 count in every selected event.
An invalid stored branch fails intake. An all-η total alone cannot determine
a signed interval.

Audit coverage requires `job_metadata.multiplicity_audit_events` to cover the
selected prefix of **each** file. The tree must contain `multAuditParticleIndex`,
`multAuditPdg`, `multAuditStatus`, `multAuditIsHeavy`, `multAuditPt` and
`multAuditEta`. Intake checks aligned vectors, particle ordering and
kinematics. It checks heavy flags against conventional PDG constituent
codes even outside η4, then requires exact reproduction of η1 and η4 for
every selected event. The audit lists final charged particles. Count those
without charm or beauty, with pT > 0.15 GeV/c and η inside the closed
window. The accepted 300M sample lacks this audit coverage and the all-η
counter.

## Output

The CLI prints the path and SHA-256 of `manifest.json`. Each consumed file
produces one [analyzed shard](acceptance.md#analyzed-root-trees) with local
source ID 0, all heavy rows and their stored kinematics. The manifest records
the raw manifest pin, parent and shard hashes, selected counts and block rule.
For extra activity it also records `activity_eta` and each file's
`activity_source`. Custom bounds travel with the shard. Use the separate
[lossless campaign workflow](workflow.md) for the complete 16-tree analysis.
