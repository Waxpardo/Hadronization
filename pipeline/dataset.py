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


def resource_requirements(definition):
    reference = read_json(ROOT / "data/bulk-storage.json")
    baseline_events = read_json(ROOT / "data/analyzed-inventory.json")["events"]
    planned_events = sum(tune["events"] for tune in definition["tunes"])
    historical = {name: row["root_bytes"] for name, row in reference["planes"].items()}
    projected = {name: (size * planned_events + baseline_events - 1) // baseline_events
                 for name, size in historical.items()}
    return {
        "cpu_guard_seconds": 3600, "wall_guard_seconds": 14400,
        "local_workers": 1, "measured_250k_runtime": None,
        "historical_storage_basis": {"campaign": reference["campaign"],
                                     "events": baseline_events, "root_bytes": historical},
        "linear_storage_extrapolation": {
            "events": planned_events, "root_bytes": projected,
            "subtotal_root_bytes": sum(projected.values()),
            "excludes": ["numerics", "figures", "packages", "temporary copies",
                         "failed attempts", "retention replicas"],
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


def make_definition(directory, targets, cap, label, seed_start):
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
    config_sha = {name: sha(ROOT / name) for name in (
        "config/study.json", "config/analysis-individual-species.json",
        "config/query-all-origin.json", "config/heavy-catalog.json",
        "config/grouping-individual-species.json")}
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
    if definition.get("schema") != SCHEMA:
        raise ValueError("unsupported sample definition schema")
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


def stage_status(directory, pin):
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
                if state == "valid" and not receipt.get("artifacts"):
                    raise ValueError("valid receipt lacks artifacts")
                for name, expected in receipt.get("artifacts", {}).items():
                    target = artifact_path(directory, name)
                    if not target.is_file() or sha(target) != expected:
                        raise ValueError(f"missing or changed artifact: {name}")
                receipts[stage] = sha(path)
                detail = receipt.get("detail")
            except (OSError, TypeError, KeyError, ValueError) as error:
                state, detail = "stale", str(error)
        elif stage == "generate" and (directory / "attempts").is_dir():
            state, detail = "incomplete", "generation attempts exist without a complete receipt"
        status[stage] = {"state": state, "detail": detail}
    return status


def run_local_stage(directory, definition, pin, stage, work_function):
    from pipeline.analyze import run

    lock = artifact_path(directory, f".{stage}.lock")
    with lock.open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError(f"this sample already has a {stage} worker") from error
        states = stage_status(directory, pin)
        for parent in PARENTS[stage]:
            if states[parent]["state"] != "valid":
                raise ValueError(f"{stage} needs the verified {parent} stage; inspect sample status")
        receipt_path = artifact_path(directory, f"receipts/{stage}.json")
        if states[stage]["state"] == "valid":
            return read_json(receipt_path)
        if receipt_path.exists():
            raise ValueError(f"{stage} receipt needs inspection: {receipt_path}")
        parents = {name: sha(artifact_path(directory, f"receipts/{name}.json"))
                   for name in PARENTS[stage]}
        try:
            artifacts = work_function(directory, definition)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            run.atomic_json(receipt_path, {"definition_sha256": pin, "stage": stage,
                                         "state": "failed", "parents": parents,
                                         "detail": str(error)}, exclusive=True)
            raise
        value = {"definition_sha256": pin, "stage": stage, "state": "valid",
                 "parents": parents, "artifacts": artifacts}
        run.atomic_json(receipt_path, value, exclusive=True)
        return value


def run_analysis(directory, definition):
    from pipeline.analyze import run

    raw_receipt = artifact_path(directory, "receipts/generate.json")
    work = artifact_path(directory, "analysis-work")
    output = artifact_path(directory, "analyzed")
    plan = work / "plan.json"
    if not plan.is_file():
        run.make_plan(SimpleNamespace(
            campaign=directory / "definition.json", manifest=raw_receipt, attempts=raw_receipt,
            target_bytes=512 * (1 << 20), raw_root=directory / "raw", work_root=work,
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
    return artifacts


def run_query(directory, definition):
    from pipeline.query import run

    work = artifact_path(directory, "query-work")
    output = artifact_path(directory, "query")
    output.mkdir(exist_ok=True)
    parent = read_json(artifact_path(directory, "receipts/analyze.json"))
    roots = sorted(name for name in parent["artifacts"] if name.endswith(".root"))
    inputs = [artifact_path(directory, name) for name in roots]
    receipt_names = [Path(name).with_suffix(".json").as_posix() for name in roots]
    receipts = [artifact_path(directory, name) for name in receipt_names]
    pins = [parent["artifacts"][name] for name in receipt_names]
    analysis = ROOT / "config/analysis-individual-species.json"
    if sha(analysis) != definition["config_sha256"][str(analysis.relative_to(ROOT))]:
        raise ValueError("sample query configuration differs from the init pin")
    dictionary = output / "dictionary.json"
    run.census(SimpleNamespace(input=inputs, receipt=receipts,
                               accepted_receipt_sha256=pins,
                               expected_source_count=len(definition["sources"]),
                               work_root=work, prepared_pack=None,
                               analysis=analysis, output=dictionary))
    artifacts = {dictionary.relative_to(directory).as_posix(): sha(dictionary)}
    for source, receipt, pin in zip(inputs, receipts, pins):
        shard = output / source.stem
        run.build(SimpleNamespace(input=source, receipt=receipt, output=shard,
                                  work_root=work, analysis=analysis, layout=None,
                                  dictionary=dictionary, accepted_receipt_sha256=pin,
                                  prepared_pack=None))
        for path in sorted(shard.iterdir()):
            artifacts[path.relative_to(directory).as_posix()] = sha(path)
    return artifacts


def run_merge(directory, definition):
    from pipeline.query import collection
    from pipeline.query.merge import merge

    query_receipt = read_json(artifact_path(directory, "receipts/query.json"))
    manifests = [artifact_path(directory, name) for name in sorted(query_receipt["artifacts"])
                 if name.endswith("/manifest.json")]
    workspaces = [path.parent for path in manifests]
    content_pins = [read_json(path)["scientific_content_sha256"] for path in manifests]
    ordinals = {row["name"]: row["ordinal"] for row in definition["tunes"]}
    expected = [{
        "source_id": index, "tune": row["tune"], "tune_ordinal": ordinals[row["tune"]],
        "logical_id": row["logical_id"], "block": 0, "events": row["successful_events"],
        "ordinal_start": row["ordinal_start"], "block_counts": row["block_counts"],
    } for index, row in enumerate(definition["sources"])]
    work = artifact_path(directory, "merge-work")
    work.mkdir(exist_ok=True)
    index = work / "collection.json"
    collection.create(workspaces, content_pins, expected, index, work)
    output = artifact_path(directory, "merged")
    merge(index, sha(index), output)
    return {path.relative_to(directory).as_posix(): sha(path)
            for path in [index, *sorted(output.iterdir())]}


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
    for name in ("plan", "status"):
        command = commands.add_parser(name)
        command.add_argument("--sample", type=Path, required=True)
        command.add_argument("--definition-sha256", help="independent sample definition pin")
    run = commands.add_parser("run", help="run a local stage on the independent sample")
    run.add_argument("--sample", type=Path, required=True)
    run.add_argument("--definition-sha256", help="independent sample definition pin")
    run.add_argument("--stage", choices=("generate", "analyze", "query", "merge"), required=True)
    run.add_argument("--backend", choices=("local",), default="local")
    run.add_argument("--pythia-prefix", type=Path,
                     help="existing PYTHIA 8.317 installation for this local run")


def command(args):
    try:
        if args.sample_command == "init":
            targets = targets_for(args.tunes, args.events_per_tune, args.from_definition)
            definition, pin = make_definition(args.output, targets, args.events_per_job,
                                              args.label or args.output.name, args.seed_start)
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
            elif args.sample_command == "run":
                if args.stage == "generate":
                    from pipeline.generate.independent import generate
                    value = generate(directory, definition, pin, args.pythia_prefix)
                else:
                    if args.pythia_prefix is not None:
                        raise ValueError("--pythia-prefix is only used by the generation stage")
                    work = {"analyze": run_analysis, "query": run_query, "merge": run_merge}[args.stage]
                    value = run_local_stage(directory, definition, pin, args.stage, work)
            else:
                value = dict(definition, definition_sha256=pin, stage_dependencies=PARENTS)
                value["resource_requirements"] = resource_requirements(definition)
        print(canonical(value).decode(), end="")
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, sqlite3.Error,
            subprocess.CalledProcessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
