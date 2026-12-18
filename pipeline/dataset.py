"""Local sample definitions and deterministic successful-event planning."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import uuid
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "hadronization_independent_sample_v1"
SCHEMA_V2 = "hadronization_independent_sample_v2"
DEFAULT_JOB_EVENTS = 250_000
MAX_JOB_EVENTS = (1 << 20) - 1
MAX_JOBS_PER_TUNE = 1 << 14
MAX_TUNE_EVENTS = 1_000_000_000
MAX_SEED = 900_000_000
DEFAULT_SEED_START = 400_000_001
BLOCKS = 10
STAGES = ("generate", "analyze", "query", "merge", "reduce", "plot", "package")
PARENTS = {
    "generate": (), "analyze": ("generate",), "query": ("analyze",),
    "merge": ("query",), "reduce": ("query", "merge"),
    "plot": ("reduce",), "package": ("reduce", "plot"),
}
STAGE_CONFIGS = {
    "analyze": ("config/study.json",),
    "query": ("config/analysis-individual-species.json", "config/query-all-origin.json",
              "config/heavy-catalog.json"),
    "merge": (),
    "reduce": ("config/study.json", "config/analysis-individual-species.json",
               "config/grouping-individual-species.json"),
    "plot": ("config/study.json", "config/plot.json", "config/plot-all-tune.json",
             "config/plot-dplus.json", "config/trigger-comparison.json",
             "config/baryon-meson-comparison.json"),
    "package": (),
}
QUERY_FILES = {"manifest.json", "query.root", "query.tsv", "analysis.json",
               "layout.json", "dictionary.json", "metadata.json"}
WORK_AREAS = {
    "generate": ("attempts", "generation-build", "raw"),
    "analyze": ("analysis-work", "analyzed"),
    "query": ("query-work", "query"),
    "merge": ("merge-work", "merged"),
    "reduce": ("numerical",),
    "plot": ("figures", "plot-style.json"),
    "package": ("package",),
}
# Reserve entire known allocation domains, including failed streams.
HISTORICAL_SEEDS = (
    (250_000_001, 253_840_000), (810_000_000, 819_999_999),
)


def canonical(value):
    return (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def sha(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def unique_mapping(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key: " + key)
        result[key] = value
    return result


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_mapping)


def checked_int(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} must be an integer in [{low}, {high}]")
    return value


def check_digest(value, label, length=64):
    if (not isinstance(value, str) or len(value) != length or
            any(character not in "0123456789abcdef" for character in value)):
        raise ValueError(f"{label} must be a full lowercase hexadecimal digest")


def publication_tunes():
    return read_json(ROOT / "config/study.json")["tunes"]


def tune_alias(value):
    return "".join(character for character in value.casefold() if character.isalnum())


def targets_for(tunes, scalar, definition):
    tune_rows = publication_tunes()
    aliases = {}
    for row in tune_rows:
        for name in (row["name"], row["id"]):
            aliases.setdefault(tune_alias(name), set()).add(row["name"])

    def resolve(name):
        matches = aliases.get(tune_alias(name), set())
        if len(matches) != 1:
            raise ValueError(f"unknown or ambiguous tune {name!r}; choose "
                             + ", ".join(row["name"] for row in tune_rows))
        return next(iter(matches))

    selected = {}
    if definition is None:
        entries = ((name, scalar) for name in (tunes or [r["name"] for r in tune_rows]))
    else:
        if tunes:
            raise ValueError("--from-definition supplies its own tunes")
        requested = read_json(definition)
        if (not isinstance(requested, dict) or set(requested) != {"events_per_tune"}
                or not isinstance(requested["events_per_tune"], dict)):
            raise ValueError('--from-definition expects {"events_per_tune": {"TUNE": N}}')
        entries = requested["events_per_tune"].items()
    for raw_name, count in entries:
        name = resolve(raw_name)
        if name in selected:
            raise ValueError(f"tune selected more than once: {name}")
        selected[name] = checked_int(count, 1, MAX_TUNE_EVENTS, f"{name} event target")
    if not selected:
        raise ValueError("select at least one tune")
    return {r["name"]: selected[r["name"]] for r in tune_rows if r["name"] in selected}


def job_count(events, cap):
    return (events + cap - 1) // cap


def block_counts(start, count):
    """Populations of ordered groups 1 to 10 in [start, start + count)."""
    return [(start + count + BLOCKS - 1 - offset) // BLOCKS
            - (start + BLOCKS - 1 - offset) // BLOCKS
            for offset in range(BLOCKS)]


def source_inventory(tunes, cap, seed_start):
    sources = []
    for tune in tunes:
        for logical_id in range(job_count(tune["events"], cap)):
            start = logical_id * cap
            count = min(cap, tune["events"] - start)
            sources.append({
                "tune": tune["name"], "logical_id": logical_id, "attempt": 0,
                "seed": seed_start + len(sources),
                "ordinal_start": start, "successful_events": count,
                "block_counts": block_counts(start, count),
                "raw_path": f"raw/{tune['id']}/{logical_id:05d}.root",
            })
    return sources


CONDOR_CATEGORIES = (("express", 600), ("short", 14400), ("medium", 86400), ("long", 345600))


def condor_job_category(seconds):
    for category, maximum in CONDOR_CATEGORIES:
        if seconds <= maximum:
            return category
    raise ValueError("whole-job runtime exceeds the Stoomboot long category")


def checked_generation_policy(value):
    required = {"cpu_seconds", "wall_seconds"}
    if (not isinstance(value, dict) or not required <= value.keys() or
            set(value) - required - {"condor", "store_activity_eta"}):
        raise ValueError("expected CPU and wall limits, optional condor and store_activity_eta")
    if type(value.get("store_activity_eta", False)) is not bool:
        raise ValueError("store_activity_eta must be boolean")
    limit = (1 << 31) - 1
    for name in sorted(required):
        checked_int(value[name], 1, limit, name)
    if "condor" in value:
        condor = value["condor"]
        if not isinstance(condor, dict) or set(condor) != {
                "request_memory_mib", "request_disk_kib", "max_runtime_seconds",
                "os_family", "dispatch", "generation_runtime_sha256"}:
            raise ValueError("Condor generation policy fields differ from the v2 contract")
        for name in ("request_memory_mib", "request_disk_kib", "max_runtime_seconds"):
            checked_int(condor[name], 1, limit, name)
        if condor["os_family"] != "el9" or condor["dispatch"] != "held_serial":
            raise ValueError("Condor generation requires el9 and held_serial")
        if condor["max_runtime_seconds"] <= 2 * value["wall_seconds"]:
            raise ValueError("whole-job runtime must exceed both child wall limits combined")
        condor_job_category(condor["max_runtime_seconds"])
        check_digest(condor["generation_runtime_sha256"], "admitted generation runtime")
    return value


def generation_policy(definition):
    if definition["schema"] == SCHEMA_V2:
        return checked_generation_policy(definition.get("generation_policy"))
    if definition["schema"] != SCHEMA or "generation_policy" in definition:
        raise ValueError("unsupported sample definition schema or policy")
    from pipeline.generate import submit

    return {"cpu_seconds": submit.MAX_CPU_SECONDS, "wall_seconds": submit.MAX_WALL_SECONDS}


def generation_policy_binding(definition):
    if definition["schema"] == SCHEMA:
        return {}
    policy = generation_policy(definition)
    binding = {"generation_policy_sha256": hashlib.sha256(canonical(policy)).hexdigest()}
    if "condor" in policy:
        binding["generation_runtime_sha256"] = policy["condor"]["generation_runtime_sha256"]
    return binding


def resource_requirements(definition):
    reference = read_json(ROOT / "data/bulk-storage.json")
    baseline_events = read_json(ROOT / "data/analyzed-inventory.json")["events"]
    planned_events = sum(tune["events"] for tune in definition["tunes"])
    historical = {name: row["root_bytes"] for name, row in reference["planes"].items()}
    projected = {name: (size * planned_events + baseline_events - 1) // baseline_events
                 for name, size in historical.items()}
    policy = generation_policy(definition)
    return {
        "cpu_guard_seconds": policy["cpu_seconds"], "wall_guard_seconds": policy["wall_seconds"],
        **({"condor": policy["condor"]} if "condor" in policy else {}),
        "local_workers": 1, "measured_250k_runtime": None,
        "historical_storage_basis": {"campaign": reference["campaign"],
                                     "events": baseline_events, "root_bytes": historical},
        "linear_storage_extrapolation": {
            "events": planned_events, "root_bytes": projected,
            "subtotal_root_bytes": sum(projected.values()),
            "excludes": ["numerics", "figures", "packages", "temporary copies",
                         "failed attempts", "retention replicas"] +
                        (["additional charged eta vectors and counts"]
                         if policy.get("store_activity_eta") else []),
        },
        "qualification": "pending",
        "measure": ["wall time", "user/system CPU", "peak RSS", "query occupancy",
                    "numerical and figure products", "simultaneous stage files", "peak scratch"],
    }


def historical_intervals():
    recorded = read_json(ROOT / "data/campaign.json")
    seed = recorded["seed"]
    base = 100_000_001 + seed["campaign_ordinal"] * 10_000_000
    intervals = list(HISTORICAL_SEEDS)
    for ordinal in seed["tune_ordinals"].values():
        for attempt in range(seed["attempt_domain"][0], seed["attempt_domain"][1] + 1):
            start = base + ordinal * 1_000_000 + attempt * 100_000
            intervals.append((start, start + recorded["logical_jobs_per_tune"] - 1))
    return intervals


def registry_path():
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return state / "hadronization/local-samples.sqlite3"


def reserve_seeds(campaign_id, count, requested_start):
    if requested_start is not None:
        checked_int(requested_start, 1, MAX_SEED, "seed start")
    registry = registry_path()
    registry.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    connection = sqlite3.connect(str(registry), timeout=30)
    try:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS samples ("
                "uuid TEXT PRIMARY KEY, first INTEGER, last INTEGER, ordinal INTEGER UNIQUE)")
            existing = list(connection.execute("SELECT first, last, ordinal FROM samples"))
            start = requested_start if requested_start is not None else DEFAULT_SEED_START
            for low, high in sorted(historical_intervals() +
                                    [(low, high) for low, high, _ in existing]):
                if start + count - 1 < low:
                    break
                if start <= high:
                    if requested_start is not None:
                        raise ValueError(f"seed reservation overlaps recorded interval [{low}, {high}]")
                    start = high + 1
            end = checked_int(start + count - 1, 1, MAX_SEED, "seed interval end")
            ordinal = checked_int(max([1023] + [row[2] for row in existing]) + 1,
                                  1024, 32767, "local packed campaign namespace")
            connection.execute("INSERT INTO samples VALUES (?, ?, ?, ?)",
                               (campaign_id, start, end, ordinal))
        return start, end, ordinal
    finally:
        connection.close()


def sample_path(path):
    path = path.absolute()
    if any(item.is_symlink() for item in (path, *path.parents)):
        raise ValueError(f"sample path contains a symbolic link: {path}")
    return path.resolve()


def artifact_path(directory, name):
    relative = Path(name)
    if relative.is_absolute() or ".." in relative.parts or relative.as_posix() != name:
        raise ValueError(f"unsafe sample artifact path: {name}")
    return sample_path(directory / relative)


def write_new(path, content):
    with path.open("xb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def make_definition(directory, targets, cap, label, seed_start, generation_policy=None):
    if generation_policy is not None:
        checked_generation_policy(generation_policy)
    directory = sample_path(directory)
    if directory == ROOT or ROOT in directory.parents:
        raise ValueError("put an independent sample outside the repository checkout")
    cap = checked_int(cap, 1, MAX_JOB_EVENTS, "events per job")
    if not label.strip() or len(label) > 128 or not label.isprintable():
        raise ValueError("sample label must contain 1–128 printable characters")
    tunes = []
    for ordinal, row in enumerate(publication_tunes()):
        if row["name"] not in targets:
            continue
        count = targets[row["name"]]
        checked_int(job_count(count, cap), 1, MAX_JOBS_PER_TUNE,
                    f"{row['name']} logical jobs (increase --events-per-job)")
        tunes.append({**row, "ordinal": ordinal, "events": count,
                      "card_sha256": sha(ROOT / row["card"]),
                      "block_counts": block_counts(0, count)})
    campaign_id = str(uuid.uuid4())
    source_commit = subprocess.check_output(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    config_sha = {name: sha(ROOT / name)
                  for name in sorted({item for names in STAGE_CONFIGS.values() for item in names})}
    if os.path.lexists(directory):
        raise ValueError(f"sample destination already exists: {directory}")
    if not directory.parent.is_dir():
        raise ValueError(f"create the sample's parent directory first: {directory.parent}")
    start, end, ordinal = reserve_seeds(
        campaign_id, sum(job_count(row["events"], cap) for row in tunes), seed_start)
    directory.mkdir(mode=0o700)
    definition = {
        "schema": SCHEMA, "campaign_uuid": campaign_id, "label": label,
        "source_commit": source_commit, "config_sha256": config_sha,
        "runtime_requirements": {"pythia": "8.317", "execution_status": "unknown"},
        "packed_campaign_ordinal": ordinal, "events_per_job": cap, "tunes": tunes,
        "statistics": {"partition": "tune-local-success-ordinal-modulo-10", "groups": BLOCKS},
        "seeds": {"first": start, "last": end, "scope": "local-registry",
                  "cross_institution_reuse_checked": False},
        "sources": source_inventory(tunes, cap, start),
    }
    if generation_policy is not None:
        definition.update(schema=SCHEMA_V2, generation_policy=generation_policy)
    contents = canonical(definition)
    digest = hashlib.sha256(contents).hexdigest()
    write_new(directory / "definition.json", contents)
    write_new(directory / "definition.sha256", (digest + "\n").encode("ascii"))
    return definition, digest


def read_definition(directory, expected_sha=None):
    directory = sample_path(directory)
    pin = artifact_path(directory, "definition.sha256").read_text(encoding="ascii").strip()
    path = artifact_path(directory, "definition.json")
    if sha(path) != pin or (expected_sha is not None and pin != expected_sha):
        raise ValueError("sample definition differs from its init pin")
    definition = read_json(path)
    if definition.get("schema") not in (SCHEMA, SCHEMA_V2):
        raise ValueError("unsupported sample definition schema")
    generation_policy(definition)
    identity = uuid.UUID(definition["campaign_uuid"])
    if str(identity) != definition["campaign_uuid"] or identity.version != 4:
        raise ValueError("invalid sample campaign UUID")
    checked_int(definition["packed_campaign_ordinal"], 1024, 32767, "packed campaign ordinal")
    cap = checked_int(definition["events_per_job"], 1, MAX_JOB_EVENTS, "events per job")
    start = checked_int(definition["seeds"]["first"], 1, MAX_SEED, "seed start")
    rows = definition["tunes"]
    original = {row["name"]: (index, row) for index, row in enumerate(publication_tunes())}
    names = [row["name"] for row in rows]
    if not rows or names != [name for name in original if name in names]:
        raise ValueError("sample tune identity/order differs")
    for row in rows:
        ordinal, tune = original[row["name"]]
        if row["ordinal"] != ordinal or any(row[key] != value for key, value in tune.items()):
            raise ValueError("sample tune registration differs")
        n = checked_int(row["events"], 1, MAX_TUNE_EVENTS, "event target")
        checked_int(job_count(n, cap), 1, MAX_JOBS_PER_TUNE, "logical jobs")
        if row["block_counts"] != block_counts(0, n):
            raise ValueError("sample tune block counts differ from planned ordinals")
    sources = source_inventory(rows, cap, start)
    end = checked_int(start + len(sources) - 1, 1, MAX_SEED, "seed interval end")
    if (end != definition["seeds"]["last"] or sources != definition["sources"] or
            any(start <= high and low <= end for low, high in historical_intervals())):
        raise ValueError("source inventory or seed interval differs from definition")
    if definition["statistics"] != {
            "partition": "tune-local-success-ordinal-modulo-10", "groups": BLOCKS}:
        raise ValueError("sample statistical partition differs")
    return definition, pin


def ordered_shards(directory, artifacts, stage, ordinals=None):
    """Order already pinned receipts by their recorded ordinal and verify the domain."""
    if stage == "analyze":
        names = [name for name in artifacts if name.startswith("analyzed/") and name.endswith(".json")]
    else:
        names = [name for name in artifacts if name.endswith("/metadata.json")]
    rows = []
    for name in names:
        path = artifact_path(directory, name)
        if sha(path) != artifacts[name]:
            raise ValueError(f"changed {stage} shard metadata: {name}")
        value = read_json(path)
        binding = (value if stage == "analyze" else value["input_receipt"])["binding"]
        ordinal = checked_int(binding["shard_ordinal"], 0, (1 << 31) - 1, "shard ordinal")
        rows.append((ordinal, name, value))
    rows.sort(key=lambda row: row[0])
    expected = range(len(rows)) if ordinals is None else ordinals
    if not rows or [ordinal for ordinal, _, _ in rows] != list(expected):
        raise ValueError(f"{stage} shard ordinal domain differs")
    return rows


def require_inventory(receipt, expected):
    if set(receipt["artifacts"]) != expected:
        raise ValueError(f"{receipt['stage']} artifact inventory differs from the required domain")


def query_dictionary(path, analysis_sha, campaign, shards, sources, parent_artifacts):
    from pipeline.query import run

    value = run.read_dictionary(path)
    parents = [{"shard_ordinal": ordinal, "source_ids": row["binding"]["source_ids"],
                "input_root_sha256": parent_artifacts[Path(name).with_suffix(".root").as_posix()],
                "input_receipt_sha256": parent_artifacts[name],
                "heavy_rows": row["rows"]["heavy"], "closure_rows": row["rows"]["closure"]}
               for ordinal, name, row in shards]
    if len(value["census"]) != 1:
        raise ValueError("independent dictionary must contain one census")
    census = value["census"][0]
    if (census["campaign"] != campaign or census["analysis_sha256"] != analysis_sha
            or census["expected_source_count"] != len(sources)
            or census["manifest_sha256"] != shards[0][2]["binding"]["manifest_sha256"]
            or len(census["inputs"]) != len(parents)
            or any(any(row[key] != expected for key, expected in binding.items())
                   for row, binding in zip(census["inputs"], parents))):
        raise ValueError("dictionary census differs from the accepted analysis domain")
    return value


def query_shard(directory, prefix, metadata, artifacts, config, dictionary_sha, parent_sha,
                parent_root_sha, parent_receipt):
    manifest = read_json(artifact_path(directory, f"{prefix}/manifest.json"))
    members = manifest["artifacts"]
    if (set(row["path"] for row in members) != QUERY_FILES - {"manifest.json"}
            or len(members) != len(QUERY_FILES) - 1
            or manifest["scientific_content_sha256"] != metadata["query_content_sha256"]
            or manifest["source_rows"] != parent_receipt["rows"]
            or manifest["input_root_sha256"] != parent_root_sha
            or any(artifacts[f"{prefix}/{row['path']}"] != row["sha256"] or
                   artifact_path(directory, f"{prefix}/{row['path']}").stat().st_size != row["bytes"]
                   for row in members)
            or metadata["analysis_sha256"] != config["config/analysis-individual-species.json"]
            or metadata["layout_sha256"] != config["config/query-all-origin.json"]
            or metadata["dictionary_sha256"] != dictionary_sha
            or artifacts[f"{prefix}/dictionary.json"] != dictionary_sha
            or artifacts[f"{prefix}/analysis.json"] != metadata["analysis_sha256"]
            or artifacts[f"{prefix}/layout.json"] != metadata["layout_sha256"]
            or metadata["input_receipt_sha256"] != parent_sha
            or metadata["input_receipt"] != parent_receipt
            or metadata["input_root_sha256"] != parent_root_sha):
        raise ValueError("query shard evidence differs from the accepted parents or configuration")
    return manifest["scientific_content_sha256"]


def source_members(definition):
    ordinals = {row["name"]: row["ordinal"] for row in definition["tunes"]}
    return [{
        "source_id": index, "tune": row["tune"], "tune_ordinal": ordinals[row["tune"]],
        "logical_id": row["logical_id"], "block": 0, "events": row["successful_events"],
        "ordinal_start": row["ordinal_start"], "block_counts": row["block_counts"],
    } for index, row in enumerate(definition["sources"])]


def accepted_receipt(directory, pin, stage, digest):
    check_digest(digest, f"{stage} receipt")
    path = artifact_path(directory, f"receipts/{stage}.json")
    if sha(path) != digest:
        raise ValueError(f"{stage} receipt SHA-256 differs from its pin")
    receipt = read_json(path)
    if (receipt["stage"] != stage or receipt["state"] != "valid"
            or receipt["definition_sha256"] != pin
            or set(receipt["parents"]) != set(PARENTS[stage])):
        raise ValueError(f"{stage} receipt differs from the accepted stage or sample")
    for parent, parent_digest in receipt["parents"].items():
        check_digest(parent_digest, f"{parent} parent receipt")
    return receipt


def accepted_revision(directory, pin, stage, receipt):
    artifacts = receipt["artifacts"]
    identity_name = receipt.get("revision_artifact", f"stage-attempts/{stage}/revision.json")
    if not identity_name.startswith(f"stage-attempts/{stage}/") or not identity_name.endswith("/revision.json"):
        raise ValueError("stage revision artifact is outside its attempt area")
    path = artifact_path(directory, identity_name)
    digest = artifacts.get(identity_name)
    check_digest(digest, f"{stage} revision")
    if receipt.get("revision_sha256") != digest or sha(path) != digest:
        raise ValueError(f"{stage} stage revision differs from its receipt pin")
    identity = read_json(path)
    if (identity["schema"] != "hadronization_sample_stage_revision_v1"
            or identity["stage"] != stage
            or identity["definition_sha256"] != pin or identity["parents"] != receipt["parents"]
            or set(identity["config_sha256"]) != set(STAGE_CONFIGS[stage])):
        raise ValueError(f"{stage} stage revision differs from its recorded parents")
    check_digest(identity["source_commit"], "stage source commit", 40)
    for name, digest in identity["config_sha256"].items():
        check_digest(digest, name)
    return identity_name, identity


def validate_stage(directory, definition, pin, stage, receipt):
    artifacts = receipt["artifacts"]
    for name, expected in artifacts.items():
        check_digest(expected, name)
        target = artifact_path(directory, name)
        if not target.is_file() or sha(target) != expected:
            raise ValueError(f"missing or changed artifact: {name}")
    if stage == "generate":
        from pipeline.generate.independent import validate_generation

        validate_generation(directory, definition, pin, receipt)
        return
    identity_name, identity = accepted_revision(directory, pin, stage, receipt)
    expected = {identity_name}
    if stage == "analyze":
        from pipeline.analyze import run

        plan_name = "analysis-work/plan.json"
        plan = run.checked_plan(artifact_path(directory, plan_name))
        if plan["target_bytes"] != identity.get("analysis_target_bytes",512*(1<<20)):
            raise ValueError("analysis plan packing differs from the authorized stage revision")
        expected.add(plan_name)
        prefix = f"analyzed/{definition['campaign_uuid']}"
        rows = ordered_shards(directory, artifacts, "analyze", range(len(plan["shards"])))
        for (ordinal, name, row), shard in zip(rows, plan["shards"]):
            stem = f"{prefix}/shard-{ordinal:04d}"
            if (name != stem + ".json" or row["binding"]["source_ids"] != shard["source_ids"]
                    or row["binding"]["campaign"] != definition["campaign_uuid"]
                    or row["binding"]["manifest_sha256"] != receipt["parents"]["generate"]
                    or row["binding"] != run.shard_binding(
                        plan, shard, row["scientific_identity"]["lossless_dependency_identity_sha256"])
                    or row["storage_identity"]["root_sha256"] != artifacts[stem + ".root"]
                    or [item["manifest_row"] for item in row["sources"]] !=
                    [plan["sources"][source_id]["manifest_row"] for source_id in shard["source_ids"]]):
                raise ValueError("analyzed shard differs from its generation receipt or plan")
            expected.update((name, stem + ".root"))
    elif stage == "query":
        dictionary_name = "query/dictionary.json"
        expected.add(dictionary_name)
        parent = read_json(artifact_path(directory, "receipts/analyze.json"))["artifacts"]
        analyzed = ordered_shards(directory, parent, "analyze")
        shards = ordered_shards(directory, artifacts, "query", range(len(analyzed)))
        config = identity["config_sha256"]
        query_dictionary(artifact_path(directory, dictionary_name),
                         config["config/analysis-individual-species.json"],
                         definition["campaign_uuid"], analyzed, definition["sources"], parent)
        for (ordinal, name, row), (_, parent_name, parent_row) in zip(shards, analyzed):
            prefix = f"query/shard-{ordinal:04d}"
            if name != f"{prefix}/metadata.json":
                raise ValueError("query shard path differs from its bound ordinal")
            query_shard(directory, prefix, row, artifacts, config, artifacts[dictionary_name],
                        parent[parent_name], parent[Path(parent_name).with_suffix(".root").as_posix()],
                        parent_row)
            expected.update(f"{prefix}/{item}" for item in QUERY_FILES)
    elif stage == "merge":
        from pipeline.query import collection

        index = "merge-work/collection.json"
        merged, lineage = "merged/index.json", "merged/merge-receipt.json"
        expected.update((index, merged, lineage, "merged/merge-verification.json"))
        expected.update(f"merged/tune-{row['ordinal']:02d}.root" for row in definition["tunes"])
        parent = read_json(artifact_path(directory, "receipts/query.json"))["artifacts"]
        shards = ordered_shards(directory, parent, "query")
        value = collection.read(artifact_path(directory, index), artifacts[index], verify_roots=False)
        if (value["sources"] != source_members(definition) or value["campaign"] != definition["campaign_uuid"]
                or [(row["ordinal"], row["metadata"]["sha256"]) for row in value["shards"]]
                != [(ordinal, parent[name]) for ordinal, name, _ in shards]):
            raise ValueError("merge collection differs from the accepted query domain")
        if read_json(artifact_path(directory, lineage))["parent_index_sha256"] != artifacts[index]:
            raise ValueError("merge lineage does not bind the accepted collection")
        collection.verify_merge_verification(
            artifact_path(directory, merged), artifacts[merged], artifact_path(directory, lineage),
            artifacts[lineage], verification_path=artifact_path(directory, "merged/merge-verification.json"),
            expected_verification_sha256=artifacts["merged/merge-verification.json"])
    elif stage == "reduce":
        root = "numerical/numerics.root"
        report_name = "numerical/numerical-report.json"
        manifest_name = "numerical/family-products/manifest.json"
        expected.update((root, report_name, manifest_name))
        report = read_json(artifact_path(directory, report_name))
        manifest = read_json(artifact_path(directory, manifest_name))
        closure = report["admission_closure"]
        if (report["schema"] != "hadronization_independent_numerical_report_v1"
                or report["definition_sha256"] != pin or report["campaign_uuid"] != definition["campaign_uuid"]
                or report["numerics_root_sha256"] != artifacts[root]
                or report["family_products_sha256"] != artifacts[manifest_name]
                or closure["revision_sha256"] != artifacts[identity_name]
                or closure["source_commit"] != identity["source_commit"]
                or any(closure["receipts"][parent] != sha(directory / f"receipts/{parent}.json")
                       for parent in ("generate", "analyze", "query", "merge"))
                or closure["grouping_recipe_sha256"] != manifest["runtime_map_sha256"]):
            raise ValueError("numerical report differs from the frozen sample or its accepted parents")
        check_digest(report["value_sha256"], "numerical payload digest")
        for name, fact in manifest["files"].items():
            path = f"numerical/family-products/{name}"
            if artifacts[path] != fact["sha256"] or artifact_path(directory, path).stat().st_size != fact["bytes"]:
                raise ValueError("numerical family product differs from its manifest")
            expected.add(path)
    elif stage == "plot":
        drawing = identity.get("drawing", {"roles":None,
            "style_sha256":identity["config_sha256"]["config/plot.json"]})
        style_name = "plot-style.json"
        if artifacts[style_name] != drawing["style_sha256"]:
            raise ValueError("accepted plot style bytes differ from the drawing revision")
        expected.add(style_name)
        expected.update(figure_artifacts(directory, "figures", identity,
                                        drawing["roles"], drawing["style_sha256"]))
    elif stage == "package":
        manifest = package_expectation(directory, definition, identity)
        expected.update(verify_sample_package(directory / "package", manifest,
                                              artifacts["package/manifest.json"]))
    else:
        raise ValueError(f"{stage} has no complete-stage validator")
    require_inventory(receipt, expected)


def stage_status(directory, pin, through=None):
    status = {}
    receipts = {}
    for stage in STAGES:
        path = artifact_path(directory, f"receipts/{stage}.json")
        state, detail = "absent", None
        if path.exists():
            try:
                receipt = read_json(path)
                if receipt.get("definition_sha256") != pin or receipt.get("stage") != stage:
                    raise ValueError("receipt definition or stage differs")
                parents = PARENTS[stage]
                if (any(status[parent]["state"] != "valid" for parent in parents) or
                        receipt.get("parents") != {name: receipts[name] for name in parents}):
                    raise ValueError("parent receipt missing, stale or changed")
                state = receipt["state"]
                if state not in ("valid", "failed", "incomplete", "unknown_runtime"):
                    raise ValueError("unknown receipt state")
                if state == "valid":
                    definition, _ = read_definition(directory, pin)
                    validate_stage(directory, definition, pin, stage, receipt)
                receipts[stage] = sha(path)
                detail = receipt.get("detail")
            except (OSError, TypeError, KeyError, ValueError) as error:
                state, detail = "stale", str(error)
        elif any((directory / name).exists() for name in (
                *WORK_AREAS.get(stage, ()), f"stage-attempts/{stage}")):
            state, detail = "incomplete", f"{stage} work exists without a complete receipt"
        status[stage] = {"state": state, "detail": detail}
        if stage == through:
            break
    return status


def stage_revision(definition, pin, stage, parents, revision_path):
    configs = STAGE_CONFIGS[stage]
    if revision_path is None:
        source = definition["source_commit"]
        pins = {name: definition["config_sha256"][name] for name in configs}
    else:
        revision = read_json(revision_path)
        if set(revision) != {"source_commit", "config_sha256"} or set(revision["config_sha256"]) != set(configs):
            raise ValueError("stage revision requires a full source commit and exactly the stage config pins")
        source, pins = revision["source_commit"], revision["config_sha256"]
    check_digest(source, "stage source commit", 40)
    return {"schema": "hadronization_sample_stage_revision_v1", "definition_sha256": pin,
            "stage": stage, "parents": parents, "source_commit": source, "config_sha256": pins}


def check_stage_checkout(revision):
    source = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    changes = subprocess.check_output(["git", "-C", str(ROOT), "status", "--porcelain",
                                       "--untracked-files=normal"], text=True)
    if changes or source != revision["source_commit"]:
        raise ValueError("stage execution needs a clean checkout at the authorized source commit")
    for name, digest in revision["config_sha256"].items():
        check_digest(digest, name)
        if sha(ROOT / name) != digest:
            raise ValueError(f"stage configuration differs from the authorized pin: {name}")


def run_local_stage(directory, definition, pin, stage, work_function, *, resume=False,
                    revision_path=None, drawing=None, analysis_target_bytes=None):
    from pipeline.analyze import run

    lock = artifact_path(directory, f".{stage}.lock")
    with lock.open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError(f"this sample already has a {stage} worker") from error
        states = stage_status(directory, pin, through=stage)
        for parent in PARENTS[stage]:
            if states[parent]["state"] != "valid":
                raise ValueError(f"{stage} needs the verified {parent} stage; inspect sample status")
        receipt_path = artifact_path(directory, f"receipts/{stage}.json")
        if (states[stage]["state"] == "valid" and revision_path is None and
                drawing is None and analysis_target_bytes is None):
            return read_json(receipt_path)
        parents = {name: sha(artifact_path(directory, f"receipts/{name}.json"))
                   for name in PARENTS[stage]}
        revision = stage_revision(definition, pin, stage, parents, revision_path)
        if drawing is not None:
            revision["drawing"] = drawing
        if analysis_target_bytes is not None:
            revision["analysis_target_bytes"] = analysis_target_bytes
        attempt_area = artifact_path(directory, f"stage-attempts/{stage}")
        revision_sha = hashlib.sha256(canonical(revision)).hexdigest()
        revision_receipt = attempt_area / revision_sha / "revision.json"
        older_receipt = attempt_area / "revision.json"
        if older_receipt.is_file() and read_json(older_receipt) == revision:
            revision_receipt = older_receipt
        if receipt_path.exists():
            if states[stage]["state"] == "valid":
                existing = read_json(receipt_path)
                pinned = existing.get("revision_artifact", f"stage-attempts/{stage}/revision.json")
                if read_json(artifact_path(directory, pinned)) == revision:
                    return existing
            raise ValueError(f"{stage} receipt needs inspection: {receipt_path}")
        check_stage_checkout(revision)
        if revision_receipt.is_file():
            if not resume:
                raise ValueError(f"{stage} has incomplete work; use --resume after inspection")
            if read_json(revision_receipt) != revision:
                raise ValueError(f"{stage} resume parent or authorized revision has changed")
        else:
            if states[stage]["state"] == "incomplete":
                if not resume or revision_path is None or any(
                        (directory / name).exists() for name in WORK_AREAS.get(stage, ())):
                    raise ValueError(f"{stage} work differs from the requested parent or revision")
                previous = [read_json(path) for path in attempt_area.glob("*/revision.json")]
                if older_receipt.is_file():
                    previous.append(read_json(older_receipt))
                if not previous or any(item["parents"] != parents for item in previous):
                    raise ValueError(f"{stage} resume cannot adopt changed parents")
            revision_receipt.parent.mkdir(parents=True, exist_ok=True)
            run.atomic_json(revision_receipt, revision, exclusive=True)
        attempt = revision_receipt.parent / uuid.uuid4().hex
        attempt.mkdir()
        revision_sha = sha(revision_receipt)
        run.atomic_json(attempt / "start.json", {"revision_sha256": revision_sha, "parents": parents},
                        exclusive=True)
        try:
            revision_name = revision_receipt.relative_to(directory).as_posix()
            artifacts = work_function(directory, definition, dict(revision, revision_sha256=revision_sha))
            artifacts[revision_name] = revision_sha
            value = {"definition_sha256": pin, "stage": stage, "state": "valid",
                     "parents": parents, "artifacts": artifacts, "revision_sha256": revision_sha,
                     "revision_artifact": revision_name}
            check_stage_checkout(revision)
            if any(sha(directory / f"receipts/{parent}.json") != digest for parent, digest in parents.items()):
                raise ValueError("accepted parent receipts changed during stage execution")
            validate_stage(directory, definition, pin, stage, value)
            run.atomic_json(receipt_path, value, exclusive=True)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            run.atomic_json(attempt / "failed.json", {"revision_sha256": revision_sha,
                                                    "parents": parents, "detail": str(error)},
                            exclusive=True)
            raise
        return value


def run_analysis(directory, definition, revision):
    from pipeline.analyze import run

    raw_receipt = artifact_path(directory, "receipts/generate.json")
    work = artifact_path(directory, "analysis-work")
    output = artifact_path(directory, "analyzed")
    plan = work / "plan.json"
    if not plan.is_file():
        run.make_plan(SimpleNamespace(
            campaign=directory / "definition.json", manifest=raw_receipt, attempts=raw_receipt,
            target_bytes=revision.get("analysis_target_bytes",512*(1<<20)),
            raw_root=directory / "raw", work_root=work,
            output_root=output, rates=None, tune=None, logical_id=None, source=None,
            plan=plan, replace_plan=False))
    run.run_plan(SimpleNamespace(plan=plan, raw_root=directory / "raw",
                                 work_root=work, output_root=output,
                                 jobs=1, shard=None, resume=True))
    shard_directory = output / definition["campaign_uuid"]
    artifacts = {path.relative_to(directory).as_posix(): sha(path)
                 for path in shard_directory.iterdir() if path.is_file()}
    expected = {f"shard-{shard['ordinal']:04d}.{extension}"
                for shard in run.json_file(plan)["shards"] for extension in ("root", "json")}
    if {Path(name).name for name in artifacts} != expected:
        raise ValueError("analyzed artifact inventory differs from the plan")
    artifacts[plan.relative_to(directory).as_posix()] = sha(plan)
    return artifacts


def run_query(directory, definition, revision):
    from pipeline.query import run

    work = artifact_path(directory, "query-work")
    output = artifact_path(directory, "query")
    output.mkdir(exist_ok=True)
    parent = read_json(artifact_path(directory, "receipts/analyze.json"))
    shards = ordered_shards(directory, parent["artifacts"], "analyze")
    receipt_names = [name for _, name, _ in shards]
    roots = [Path(name).with_suffix(".root").as_posix() for name in receipt_names]
    inputs = [artifact_path(directory, name) for name in roots]
    receipts = [artifact_path(directory, name) for name in receipt_names]
    pins = [parent["artifacts"][name] for name in receipt_names]
    analysis = ROOT / "config/analysis-individual-species.json"
    layout = ROOT / "config/query-all-origin.json"
    config = revision["config_sha256"]
    dictionary = output / "dictionary.json"
    if not dictionary.exists():
        run.census(SimpleNamespace(input=inputs, receipt=receipts,
                                   accepted_receipt_sha256=pins,
                                   expected_source_count=len(definition["sources"]),
                                   work_root=work, prepared_pack=None,
                                   analysis=analysis, output=dictionary))
    query_dictionary(dictionary, config[analysis.relative_to(ROOT).as_posix()],
                     definition["campaign_uuid"], shards, definition["sources"], parent["artifacts"])
    dictionary_sha = sha(dictionary)
    artifacts = {dictionary.relative_to(directory).as_posix(): dictionary_sha}
    for source, receipt, pin in zip(inputs, receipts, pins):
        shard = output / source.stem
        reused = shard.exists()
        if not reused:
            run.build(SimpleNamespace(input=source, receipt=receipt, output=shard,
                                      work_root=work, analysis=analysis, layout=layout,
                                      dictionary=dictionary, accepted_receipt_sha256=pin,
                                      prepared_pack=None))
        prefix = shard.relative_to(directory).as_posix()
        if {path.name for path in shard.iterdir()} != QUERY_FILES:
            raise ValueError("query workspace has an incomplete output set")
        for name in QUERY_FILES:
            path = artifact_path(directory, f"{prefix}/{name}")
            artifacts[f"{prefix}/{name}"] = sha(path)
        metadata = read_json(artifact_path(directory, f"{prefix}/metadata.json"))
        content = query_shard(directory, prefix, metadata, artifacts, config, dictionary_sha,
                              pin, parent["artifacts"][source.relative_to(directory).as_posix()],
                              read_json(receipt))
        if reused:
            run.verify(shard, work, content)
    return artifacts


def run_merge(directory, definition, revision):
    from pipeline.query import collection
    from pipeline.query.merge import merge

    query_receipt = read_json(artifact_path(directory, "receipts/query.json"))
    shards = ordered_shards(directory, query_receipt["artifacts"], "query")
    manifests = [artifact_path(directory, Path(name).with_name("manifest.json").as_posix())
                 for _, name, _ in shards]
    workspaces = [path.parent for path in manifests]
    content_pins = [read_json(path)["scientific_content_sha256"] for path in manifests]
    expected = source_members(definition)
    work = artifact_path(directory, "merge-work")
    work.mkdir(exist_ok=True)
    index = work / "collection.json"
    if not index.exists():
        collection.create(workspaces, content_pins, expected, index, work)
    index_sha = sha(index)
    value = collection.read(index, index_sha, verify_roots=False)
    if (value["sources"] != expected or value["campaign"] != definition["campaign_uuid"]
            or [row["workspace_manifest"]["sha256"] for row in value["shards"]] !=
            [query_receipt["artifacts"][path.relative_to(directory).as_posix()] for path in manifests]):
        raise ValueError("collection index differs from the accepted query workspaces")
    output = artifact_path(directory, "merged")
    if not output.exists():
        merge(index, index_sha, output)
    elif not (output / "merge-verification.json").exists():
        child, lineage = output / "index.json", output / "merge-receipt.json"
        if read_json(lineage)["parent_index_sha256"] != index_sha:
            raise ValueError("existing merge differs from the accepted collection index")
        collection.verify_merge_lineage(child, sha(child), lineage, sha(lineage),
                                        verification_output=output / "merge-verification.json")
    return {path.relative_to(directory).as_posix(): sha(path)
            for path in [index, *sorted(output.iterdir())]}


def run_reduce(directory, definition, revision):
    from pipeline.reduce.public_v4 import run_independent

    return run_independent(directory, definition, revision)


def _plot_git(*args):
    """Read only local, unreplaced objects from the authorized plot revision."""
    return subprocess.run(["git", "--no-replace-objects", "-C", str(ROOT), *args],
                          capture_output=True, env=dict(os.environ, GIT_NO_LAZY_FETCH="1"))


def plot_revision_blobs(commit, names):
    check_digest(commit, "plot revision source commit", 40)
    kind = _plot_git("cat-file", "-t", commit)
    if kind.returncode or kind.stdout != b"commit\n":
        raise ValueError(f"plot revision source commit is unavailable locally: {commit}")
    blobs = {}
    for name in names:
        result = _plot_git("cat-file", "blob", f"{commit}:{name}")
        if result.returncode:
            raise ValueError(f"plot revision source blob is unavailable locally: {commit}:{name}")
        blobs[name] = result.stdout
    return blobs


def verify_figure_sources(manifest, payload_schema, roles, revision):
    from pipeline.plot import run

    commit = revision["source_commit"]
    check_digest(commit, "plot revision source commit", 40)
    tree = _plot_git("ls-tree", "-z", "--name-only", commit, "pipeline/plot/")
    if tree.returncode:
        raise ValueError(f"plot revision source tree is unavailable locally: {commit}")
    companions = {run.COMPANION_ROLES[role] for role in roles if role in run.COMPANION_ROLES}
    names = run.drawing_source_files(payload_schema, companions, plot_tree=os.fsdecode(tree.stdout).split("\0"))
    pins = manifest.get("source_sha256")
    if not isinstance(pins, dict) or set(pins) != set(names):
        raise ValueError("figure drawing source inventory differs from the accepted scope")
    recipes = {f"config/{field.replace('_', '-')}.json" for field in companions}
    blobs = plot_revision_blobs(commit, [*names, *sorted(recipes)])
    for name in names:
        if hashlib.sha256(blobs[name]).hexdigest() != pins[name]:
            raise ValueError(f"figure drawing source SHA-256 differs from the authorized plot revision: {name}")
    run.verify_renderer_build(manifest.get("renderer_build"), pins[run.RENDERER_SOURCE])
    for name in sorted(recipes):
        if hashlib.sha256(blobs[name]).hexdigest() != revision["config_sha256"].get(name):
            raise ValueError(f"figure companion recipe differs from the authorized plot revision: {name}")
    return {name: json.loads(blobs[name], object_pairs_hook=unique_mapping) for name in recipes}


def figure_artifacts(directory, prefix, revision, roles, style_sha, *, payload=None):
    import gzip
    from pipeline.plot import run
    from pipeline.reduce.projection import digest
    from pipeline.results import FAMILY_MANIFEST, SampleResults

    numerical = SampleResults(directory, revision["parents"]["reduce"])
    style = artifact_path(directory, "plot-style.json")
    config, config_sha = run.checked_plot_config(style)
    if config_sha != style_sha:
        raise ValueError("accepted plot style bytes differ from the drawing revision")
    if payload is None:
        payload = numerical.read()
    context, adapter = run.cold_drawing_inputs(payload, config)
    plan, pages = run.independent_drawing_scope(
        payload, context, adapter, config, roles, has_family=numerical.has_family())
    names = [name for name, _ in pages]
    expected_roles = roles or list(dict.fromkeys(role for _, role in pages))
    if "balancing.baryon_meson.all_triggers" in expected_roles:
        numerical.family_inputs()
    manifest_path = artifact_path(directory, f"{prefix}/manifest.json")
    manifest = read_json(manifest_path)
    expected_schema = run.SUBSET_FIGURE_SCHEMA if roles else run.FIGURE_SCHEMA
    expected_state = "VERIFIED_SELECTED_FIGURES" if roles else "COMPLETE"
    if (manifest["schema"] != expected_schema or manifest["state"] != expected_state
            or manifest["version"] != ("1.0.0" if roles else "2.0.0") or
            manifest["campaign_state"] != "INDEPENDENT_SAMPLE_COMPLETE"
            or manifest["presentation_state"] != "INDEPENDENT_SAMPLE_COMPLETE"
            or manifest["plot_config_sha256"] != style_sha
            or manifest["image_layout"] != run.IMAGE_LAYOUT
            or manifest["numerics_root"] != {
                "logical_name": "numerics.root", "payload_schema": payload["schema"],
                "sha256": numerical.artifacts["numerical/numerics.root"],
                "bytes": artifact_path(directory, "numerical/numerics.root").stat().st_size,
                "value_sha256": numerical.numerical_report()["value_sha256"],
                "science_content_sha256": payload["science_content_sha256"]}
            or manifest.get("result_source_sha256", numerical.manifest_sha) != numerical.manifest_sha
            or manifest["roles"] != expected_roles or manifest["resolved_pages"] != names
            or manifest["unavailable_views"] != plan["unavailable_views"]
            or manifest["comparison_exclusions"] != payload["comparison_exclusions"]
            or manifest["presentation_scope"] != run.drawing_presentation_scope(config, plan)):
        raise ValueError("figure manifest differs from the accepted numerical parent or drawing scope")
    if (not names or len(set(names)) != len(names) or
            any(Path(name).name != name or not name.endswith(".pdf") for name in names)):
        raise ValueError("figure page inventory differs")
    recipes = verify_figure_sources(manifest, payload["schema"], expected_roles, revision)
    expected = {run.CANVAS_NAME, run.RECORD_NAME}
    for name in names:
        expected.update((f"pdfs/{name}",f"pngs/{Path(name).stem}.png"))
    facts = {row["name"]: row for row in manifest["files"]}
    for role, field in run.COMPANION_ROLES.items():
        stem = field.replace("_", "-")
        name = stem + ".root"
        if role in expected_roles:
            binding = manifest[field]
            recipe = f"config/{stem}.json"
            if (binding["path"] != name or binding["sha256"] != facts[name]["sha256"]
                    or binding["recipe_sha256"] != digest(recipes[recipe])):
                raise ValueError("figure companion output differs")
            expected.add(name)
            if field == "baryon_meson_comparison":
                csv = "baryon-meson-comparison.csv"
                if (binding["csv_path"] != csv or binding["csv_sha256"] != facts[csv]["sha256"]
                        or binding["family_manifest_sha256"] != numerical.artifacts[FAMILY_MANIFEST]):
                    raise ValueError("figure baryon/meson companion inputs or export differ")
                expected.add(csv)
        elif field in manifest:
            raise ValueError("unexpected figure companion binding")
    if (set(facts) != expected or len(facts) != len(manifest["files"])
            or set(manifest["filesystem_set"]) != expected | {"manifest.json"}):
        raise ValueError("figure package does not have the exact drawing inventory")
    run.verify_nested_fileset(manifest_path.parent,manifest["filesystem_set"],"sample figures")
    for name, fact in facts.items():
        path = artifact_path(directory,f"{prefix}/{name}")
        if sha(path) != fact['sha256'] or path.stat().st_size != fact['bytes']:
            raise ValueError(f"sample figure bytes differ: {name}")
    image_pairs = [(item["pdf"], item["png"], item["pdf_sha256"]) for item in manifest["image_pairs"]]
    if image_pairs != [(f"pdfs/{name}", f"pngs/{Path(name).stem}.png",
                        facts[f"pdfs/{name}"]["sha256"]) for name in sorted(names)]:
        raise ValueError("figure PDF and PNG pairs differ from the expected pages")
    record = gzip.decompress(artifact_path(directory, f"{prefix}/{run.RECORD_NAME}").read_bytes())
    records = [line.split("\t") for line in record.decode("ascii").splitlines()
               if line.startswith("PAGE\t")]
    identities = [(row[1], row[2], int(row[3]), int(row[4])) for row in records]
    counts = {(page["filename"], page["role"]): (page["page_index"], page["page_count"])
              for page in plan["pages"]}
    if (run.sha_bytes(record) != manifest["drawing_record_sha256"]
            or identities != [(name, role, *counts.get((name, role), (1, 1))) for name, role in pages]):
        raise ValueError("drawing-record pages differ from the resolved page domain")
    run.verify_canvas_page_inventory(artifact_path(directory, f"{prefix}/{run.CANVAS_NAME}"),
                                     pages, record)
    return {f"{prefix}/{name}" for name in expected | {"manifest.json"}}


def render_sample(directory, revision, prefix, config, roles=None):
    from pipeline.plot import run

    output = artifact_path(directory,prefix)
    work = artifact_path(directory,"plot-work")
    drawing = revision.get("drawing", {"roles": None,
        "style_sha256": revision["config_sha256"]["config/plot.json"]})
    if roles != drawing["roles"] or sha(config) != drawing["style_sha256"]:
        raise ValueError("render arguments differ from the accepted drawing revision")
    payload = None
    if not output.exists():
        args = SimpleNamespace(results=str(directory),
            result_manifest_sha256=revision["parents"]["reduce"],
            output=output,work_dir=work,role=roles,plot_config=config,
            expected_manifest_sha256=None)
        payload = run.render_cold(args)
    names = figure_artifacts(directory, prefix, revision, roles, drawing["style_sha256"], payload=payload)
    return {name:sha(artifact_path(directory,name)) for name in names}


def run_plot(directory, definition, revision):
    return run_plot_with_style(directory,revision,ROOT/"config/plot.json")


def run_plot_with_style(directory, revision, config):
    style = artifact_path(directory,"plot-style.json")
    drawing = revision.get("drawing",{"roles":None,
        "style_sha256":revision["config_sha256"]["config/plot.json"]})
    if not style.exists():
        write_new(style,config.read_bytes())
    if sha(style) != drawing["style_sha256"]:
        raise ValueError("archived plot style differs from the authorized drawing revision")
    artifacts = render_sample(directory,revision,"figures",style,drawing["roles"])
    artifacts["plot-style.json"] = drawing["style_sha256"]
    return artifacts


def package_expectation(directory, definition, revision):
    from pipeline.results import INDEPENDENT_PACKAGE_SCHEMA

    pin = revision["definition_sha256"]
    parents = revision["parents"]
    if set(parents) != set(PARENTS["package"]):
        raise ValueError("package revision needs the exact reduce and plot parents")
    files = {}
    for parent in PARENTS["package"]:
        receipt = accepted_receipt(directory, pin, parent, parents[parent])
        if parent == "plot" and receipt["parents"] != {"reduce": parents["reduce"]}:
            raise ValueError("package plot does not bind the accepted reduction")
        for name, digest in receipt["artifacts"].items():
            source = artifact_path(directory, name)
            check_digest(digest, name)
            if not source.is_file() or sha(source) != digest:
                raise ValueError(f"package source differs from accepted {parent} bytes: {name}")
            fact = {"sha256": digest, "bytes": source.stat().st_size}
            if name in files and files[name] != fact:
                raise ValueError(f"conflicting package parent artifact: {name}")
            files[name] = fact
    style = files["plot-style.json"]
    figure = read_json(artifact_path(directory, "figures/manifest.json"))
    config_name = "presentation/plot.json"
    if (config_name in files or "manifest.json" in files
            or style["sha256"] != figure["plot_config_sha256"]):
        raise ValueError("accepted figure style or package locator differs")
    files[config_name] = style
    return dict(schema=INDEPENDENT_PACKAGE_SCHEMA, state="EXACT_PORTABLE_FILESET",
                campaign_uuid=definition["campaign_uuid"], definition_sha256=pin,
                upstream_receipts=parents, files=files, plot_config={"path": config_name})


def verify_sample_package(output, expected, manifest_sha=None):
    from pipeline.results import IndependentPackageResults

    digest = manifest_sha or sha(artifact_path(output, "manifest.json"))
    packaged = IndependentPackageResults(output, digest)
    if packaged.manifest != expected:
        raise ValueError("portable package differs from the accepted parent inventory or identity")
    packaged.verify_bytes()
    return {"package/manifest.json": digest, **{
        "package/" + name: fact["sha256"] for name, fact in expected["files"].items()}}


def run_package(directory, definition, revision):
    import shutil
    import tempfile
    from pipeline.query.publication import publish_directory
    manifest = package_expectation(directory, definition, revision)
    output = artifact_path(directory,"package")
    if not output.exists():
        with tempfile.TemporaryDirectory(prefix=".package-",dir=directory) as temporary:
            stage = Path(temporary)/"package"
            stage.mkdir()
            config_name = manifest["plot_config"]["path"]
            for name in manifest["files"]:
                source = artifact_path(directory, "plot-style.json" if name == config_name else name)
                destination = artifact_path(stage, name)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
            write_new(stage/"manifest.json",canonical(manifest))
            artifacts = verify_sample_package(stage, manifest)
            publish_directory(stage,output)
            return artifacts
    return verify_sample_package(output, manifest)


def retain_ancestors(directory, destination, definition, pin, stage, resume):
    """Branch a downstream correction with the exact accepted ancestor files."""
    import errno
    import shutil
    import tempfile
    from pipeline.query.publication import publish_directory

    destination = sample_path(destination)
    if (destination == directory or directory in destination.parents or destination in directory.parents
            or destination == ROOT or ROOT in destination.parents):
        raise ValueError("revision destination must be a separate sample directory outside the checkout")
    ancestors = set(PARENTS[stage])
    for name in reversed(STAGES[:STAGES.index(stage)]):
        if name in ancestors:
            ancestors.update(PARENTS[name])
    states = stage_status(directory,pin,through=stage)
    if any(states[name]["state"] != "valid" for name in ancestors):
        raise ValueError("downstream revision requires all accepted ancestor stages")
    receipts = {name:sha(artifact_path(directory,f"receipts/{name}.json")) for name in ancestors}
    if destination.exists():
        if not resume or read_definition(destination,pin)[0] != definition or any(
                sha(artifact_path(destination,f"receipts/{name}.json")) != digest
                for name,digest in receipts.items()):
            raise ValueError("existing revision sample differs from the accepted ancestor receipts")
        return destination
    closure = {"definition.json":pin, "definition.sha256":sha(directory/"definition.sha256")}
    for parent,digest in receipts.items():
        name=f"receipts/{parent}.json"
        closure[name]=digest
        closure.update(read_json(directory/name)["artifacts"])
    with tempfile.TemporaryDirectory(prefix=".sample-revision-",dir=destination.parent) as temporary:
        stage_root=Path(temporary)/"sample"
        stage_root.mkdir()
        for name,digest in closure.items():
            old=artifact_path(directory,name)
            new=stage_root/name
            new.parent.mkdir(parents=True,exist_ok=True)
            try:
                os.link(old,new)
            except OSError as error:
                if error.errno != errno.EXDEV:
                    raise
                shutil.copy2(old,new)
            if sha(new) != digest:
                raise ValueError(f"revision ancestor bytes changed: {name}")
        publish_directory(stage_root,destination)
    return destination


def add_parser(sub):
    sample = sub.add_parser("sample", help="define and inspect an independent sample")
    commands = sample.add_subparsers(dest="sample_command", required=True)
    init = commands.add_parser("init", help="reserve identities and write a local definition")
    init.add_argument("--output", type=Path, required=True)
    targets = init.add_mutually_exclusive_group(required=True)
    targets.add_argument("--events-per-tune", type=int)
    targets.add_argument("--from-definition", type=Path, help="JSON with per-tune targets")
    init.add_argument("--events-per-job", type=int, default=DEFAULT_JOB_EVENTS)
    init.add_argument("--tunes", nargs="+")
    init.add_argument("--seed-start", type=int)
    init.add_argument("--label")
    init.add_argument("--generation-policy", type=Path, help="typed JSON resource limits for a v2 sample")
    runtime = commands.add_parser("runtime", help="print the actual generation runtime for admission")
    runtime.add_argument("--pythia-prefix", type=Path)
    for name in ("plan", "status"):
        command = commands.add_parser(name)
        command.add_argument("--sample", type=Path, required=True)
        command.add_argument("--definition-sha256", help="independent sample definition pin")
    run = commands.add_parser("run", help="run a local stage on the independent sample")
    run.add_argument("--sample", type=Path, required=True)
    run.add_argument("--definition-sha256", help="independent sample definition pin")
    run.add_argument("--stage", choices=STAGES, required=True)
    run.add_argument("--backend", choices=("local","condor"), default="local")
    run.add_argument("--resume", action="store_true", help="verify and reuse exact local intermediates")
    run.add_argument("--stage-revision", type=Path,
                     help="JSON with a full source commit and the relevant configuration SHA-256 pins")
    run.add_argument("--revision-output",type=Path,help="preserve accepted ancestors in a separate downstream sample")
    run.add_argument("--plot-config",type=Path,help="explicit plot-stage style file")
    run.add_argument("--role",action="append",help="select plot-stage roles")
    run.add_argument("--analysis-target-bytes",type=int,help="target byte estimate for analysis shard packing")
    scheduler = run.add_mutually_exclusive_group()
    scheduler.add_argument("--prepare",action="store_true",help="write an inert Condor generation plan")
    scheduler.add_argument("--submit",action="store_true",help="submit a pinned generation plan exactly once")
    scheduler.add_argument("--collect",action="store_true",help="publish completed Condor generation claims")
    scheduler.add_argument("--release-next",action="store_true",help="release one verified held v2 source")
    scheduler.add_argument("--worker-source",type=int,help=argparse.SUPPRESS)
    run.add_argument("--worker-cluster",type=int,help=argparse.SUPPRESS)
    run.add_argument("--plan-sha256",help="independently retained Condor plan manifest pin")
    run.add_argument("--effective-ad-approval-sha256",
                     help="independently retained effective ad approval pin for --release-next")
    run.add_argument("--condor-submit-executable",type=Path)
    run.add_argument("--pythia-prefix", type=Path,
                     help="existing PYTHIA 8.317 installation for this local run")


def command(args):
    try:
        if args.sample_command == "runtime":
            from pipeline.generate import independent

            value = independent.runtime_record(independent.generation_runtime(args.pythia_prefix))
            print(canonical(value).decode(), end="")
            return 0
        if args.sample_command == "init":
            targets = targets_for(args.tunes, args.events_per_tune, args.from_definition)
            policy = (checked_generation_policy(read_json(args.generation_policy))
                      if args.generation_policy is not None else None)
            definition, pin = make_definition(args.output, targets, args.events_per_job,
                                              args.label or args.output.name, args.seed_start, policy)
            value = {"sample": str(args.output.resolve()), "definition_sha256": pin,
                     "campaign_uuid": definition["campaign_uuid"],
                     "sources": len(definition["sources"]), "seeds": definition["seeds"]}
        else:
            directory = sample_path(args.sample)
            definition, pin = read_definition(directory, args.definition_sha256)
            if args.sample_command == "status":
                stages = stage_status(directory, pin)
                runtime = (read_json(directory / "receipts/generate.json").get("runtime")
                           if stages["generate"]["state"] == "valid" else "unknown")
                value = {"definition_sha256": pin, "generation_runtime": runtime, "stages": stages}
                reservation = directory/"condor/submission"
                if reservation.is_dir():
                    outcome = reservation/"outcome.json"
                    value["condor_submission"] = (read_json(outcome)["state"] if outcome.is_file()
                                                  else "UNKNOWN_SUBMISSION")
            elif args.sample_command == "run":
                if definition["schema"] == SCHEMA_V2 and args.definition_sha256 is None:
                    raise ValueError("v2 sample run requires an independently retained definition pin")
                if args.worker_cluster is not None and (args.backend != "condor" or args.worker_source is None):
                    raise ValueError("a worker cluster is only valid for a Condor worker")
                if args.effective_ad_approval_sha256 is not None and (
                        args.backend != "condor" or args.stage != "generate" or not args.release_next
                        or definition["schema"] != SCHEMA_V2):
                    raise ValueError("--effective-ad-approval-sha256 requires v2 Condor --release-next")
                drawing = None
                if args.analysis_target_bytes is not None:
                    if args.stage != "analyze":
                        raise ValueError("analysis packing applies to the analyze stage")
                    checked_int(args.analysis_target_bytes,1,(1<<63)-1,"analysis target bytes")
                if args.plot_config is not None or args.role:
                    if args.stage != "plot":
                        raise ValueError("style and role selection require the plot stage")
                    style = (args.plot_config or ROOT/"config/plot.json").resolve(strict=True)
                    drawing = {"style_sha256":sha(style),"roles":args.role}
                if args.revision_output is not None:
                    if args.stage == "generate" or args.backend != "local" or (
                            args.stage_revision is None and drawing is None and args.analysis_target_bytes is None):
                        raise ValueError("revision output requires an explicit local downstream or drawing revision")
                    directory = retain_ancestors(directory,args.revision_output,definition,pin,args.stage,args.resume)
                scheduler_options = (args.prepare, args.submit, args.collect, args.release_next,
                                     args.worker_source is not None)
                if args.backend == "condor":
                    from pipeline.generate import independent_condor

                    if args.stage != "generate" or not any(scheduler_options) or args.resume or args.stage_revision:
                        raise ValueError("Condor generate requires exactly one scheduler action on the frozen sample")
                    if args.prepare:
                        value = independent_condor.prepare(directory,definition,pin,args.pythia_prefix)
                    elif args.submit:
                        if args.pythia_prefix:
                            raise ValueError("Condor submit uses the runtime prefix recorded in its prepared plan")
                        value = independent_condor.submit_once(directory,definition,pin,args.plan_sha256,
                                                                args.condor_submit_executable)
                    elif args.worker_source is not None:
                        value = independent_condor.worker(directory, definition, pin, args.worker_source,
                                                          args.pythia_prefix, args.worker_cluster)
                    elif args.release_next:
                        value = independent_condor.release_next(directory, definition, pin, args.plan_sha256,
                                                               args.effective_ad_approval_sha256)
                    else:
                        value = independent_condor.collect(directory, definition, pin, args.plan_sha256)
                    print(json.dumps(value,indent=2,sort_keys=True,allow_nan=False))
                    return 0
                if any(scheduler_options) or args.plan_sha256 or args.condor_submit_executable:
                    raise ValueError("scheduler options require --backend condor")
                if args.stage == "generate":
                    if args.stage_revision is not None or args.resume:
                        raise ValueError("generation uses its frozen definition and reserved attempts")
                    from pipeline.generate.independent import generate
                    value = generate(directory, definition, pin, args.pythia_prefix)
                else:
                    if args.pythia_prefix is not None:
                        raise ValueError("--pythia-prefix is only used by the generation stage")
                    work = {"analyze": run_analysis, "query": run_query, "merge": run_merge,
                            "reduce": run_reduce, "plot": run_plot, "package": run_package}[args.stage]
                    if drawing is not None:
                        def work(directory, definition, revision):
                            return run_plot_with_style(directory,revision,style)
                    value = run_local_stage(directory, definition, pin, args.stage, work,
                                            resume=args.resume, revision_path=args.stage_revision,
                                            drawing=drawing,analysis_target_bytes=args.analysis_target_bytes)
            else:
                value = dict(definition, definition_sha256=pin, stage_dependencies=PARENTS)
                value["resource_requirements"] = resource_requirements(definition)
        print(canonical(value).decode(), end="")
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, sqlite3.Error,
            subprocess.CalledProcessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
