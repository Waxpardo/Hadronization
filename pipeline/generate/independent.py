"""Run the ordinary producer and raw validator on a local sample definition."""

import fcntl
import os
from pathlib import Path
import resource
import subprocess
import time
from types import SimpleNamespace

from pipeline import dataset
from pipeline.generate import submit


def frozen_inputs(definition):
    root = dataset.ROOT
    commit = subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    changes = subprocess.check_output(
        ["git", "-C", str(root), "status", "--porcelain", "--untracked-files=normal"],
        text=True)
    if changes or commit != definition["source_commit"]:
        raise ValueError("generation needs the clean source commit recorded at sample init")
    for name, digest in definition["config_sha256"].items():
        if dataset.sha(root / name) != digest:
            raise ValueError(f"sample configuration has changed: {name}")
    for tune in definition["tunes"]:
        if dataset.sha(root / tune["card"]) != tune["card_sha256"]:
            raise ValueError(f"sample tune card has changed: {tune['name']}")
    return commit


def cpu_guard():
    limit = submit.MAX_CPU_SECONDS
    resource.setrlimit(resource.RLIMIT_CPU, (limit, limit))


def generation_build(directory, environment):
    producer = directory / "producer"
    validator = directory / "validate_raw"
    receipt = directory / "build.json"
    if receipt.exists():
        previous = dataset.read_json(receipt)
        if (previous["runtime"] != environment["diagnostics"] or
                previous["runtime_files"] != environment["runtime_files"] or
                previous["producer_sha256"] != dataset.sha(producer) or
                previous["validator_sha256"] != dataset.sha(validator)):
            raise ValueError("generation build receipt no longer matches the runtime or binaries")
        return producer, validator, previous
    if directory.exists():
        raise ValueError(f"generation build is incomplete; inspect {directory}")
    directory.mkdir()
    submit.generated_contract_check(environment["environment"]["PYTHON"])
    commands = [submit.compile_producer(environment, producer),
                submit.compile_validator(environment, validator)]
    record = {"runtime": environment["diagnostics"],
              "runtime_files": environment["runtime_files"], "commands": commands,
              "producer_sha256": dataset.sha(producer),
              "validator_sha256": dataset.sha(validator)}
    submit.atomic_json(receipt, record, exclusive=True)
    return producer, validator, record


def attempt_directory(directory, source, tune):
    return dataset.artifact_path(directory, f"attempts/{tune['id']}/{source['logical_id']:05d}")


def attempt_identity(definition, pin, source, tune, build, build_sha256, effective_sha256):
    return {**source, "campaign": definition["campaign_uuid"],
            "definition_sha256": pin, "packed_campaign_ordinal": definition["packed_campaign_ordinal"],
            "card_sha256": tune["card_sha256"], "effective_card_sha256": effective_sha256,
            "repository_commit": definition["source_commit"],
            "producer_sha256": build["producer_sha256"],
            "validator_sha256": build["validator_sha256"], "build_sha256": build_sha256}


def verify_attempt(directory, source, tune, evidence, identity, verified=None):
    def digest(path):
        name = path.relative_to(directory).as_posix()
        return dataset.sha(path) if verified is None else verified[name]

    raw = dataset.artifact_path(directory, source["raw_path"])
    card = evidence / "scratch" / Path(tune["card"]).name
    receipt = dataset.read_json(evidence / "accepted.json")
    if (set(receipt) != {"identity", "state", "accepted_successes", "bytes", "sha256",
                         "commands", "wall_seconds", "producer_log_sha256", "validator_log_sha256"}
            or receipt["identity"] != identity or receipt["state"] != "accepted"
            or dataset.read_json(evidence / "reservation.json") != identity
            or type(receipt["accepted_successes"]) is not int
            or receipt["accepted_successes"] != source["successful_events"]
            or type(receipt["bytes"]) is not int or receipt["bytes"] != raw.stat().st_size
            or receipt["sha256"] != digest(raw)
            or identity["effective_card_sha256"] != digest(card)
            or receipt["producer_log_sha256"] != digest(evidence / "producer.log")
            or receipt["validator_log_sha256"] != digest(evidence / "validator.log")
            or set(receipt["commands"]) != {"producer", "validator"}
            or set(receipt["wall_seconds"]) != {"producer", "validator"}):
        raise ValueError(f"accepted attempt evidence differs from the frozen source: {evidence}")
    return receipt


def generation_inventory(directory, definition):
    build_name = "generation-build/build.json"
    tunes = {tune["name"]: tune for tune in definition["tunes"]}
    paths = {build_name}
    attempts = []
    for source in definition["sources"]:
        tune = tunes[source["tune"]]
        evidence = attempt_directory(directory, source, tune)
        prefix = evidence.relative_to(directory)
        paths.add(source["raw_path"])
        paths.update((prefix / name).as_posix() for name in (
            "accepted.json", "reservation.json", "producer.log", "validator.log",
            f"scratch/{Path(tune['card']).name}"))
        attempts.append((source, tune, evidence))
    return build_name, tunes, paths, attempts


def validate_generation(directory, definition, pin, receipt):
    build_name, tunes, paths, attempts = generation_inventory(directory, definition)
    artifacts = receipt["artifacts"]
    if set(artifacts) != paths:
        raise ValueError("generation artifact inventory differs from the frozen source domain")
    build = dataset.read_json(dataset.artifact_path(directory, build_name))
    files = build["runtime_files"]
    for name in ("producer_sha256", "validator_sha256"):
        dataset.check_digest(build[name], name)
    for name in ("root_config", "cxx"):
        dataset.check_digest(files[name], name)
    for name in ("pythia_libraries", "pythia_xml"):
        if not files[name]:
            raise ValueError(f"generation build lacks {name} attestations")
        for digest in files[name].values():
            dataset.check_digest(digest, name)
    if receipt["runtime"] != build["runtime"] or len(build["commands"]) != 2:
        raise ValueError("generation build/runtime receipt differs")
    totals = dict.fromkeys(tunes, 0)
    for source, tune, evidence in attempts:
        card = evidence / "scratch" / Path(tune["card"]).name
        identity = attempt_identity(definition, pin, source, tune, build, artifacts[build_name],
                                    artifacts[card.relative_to(directory).as_posix()])
        claim = verify_attempt(directory, source, tune, evidence, identity, artifacts)
        totals[source["tune"]] += claim["accepted_successes"]
    if (receipt["accepted_successes"] != totals or
            totals != {name: tune["events"] for name, tune in tunes.items()}):
        raise ValueError("generation accepted totals differ from the frozen targets")


def raw_attempt(directory, definition, pin, source, tune, producer, validator, build, runtime):
    raw = dataset.artifact_path(directory, source["raw_path"])
    evidence = attempt_directory(directory, source, tune)
    outcome = evidence / "outcome.json"
    campaign_ordinal = definition["packed_campaign_ordinal"]
    card = dataset.ROOT / tune["card"]
    effective = submit.materialized_card(card, source["successful_events"])
    build_sha = dataset.sha(dataset.artifact_path(directory, "generation-build/build.json"))
    identity = attempt_identity(definition, pin, source, tune, build, build_sha,
                                submit.digest_bytes(effective))
    record = evidence / "accepted.json"
    if record.is_file():
        return verify_attempt(directory, source, tune, evidence, identity)
    if evidence.exists() or os.path.lexists(raw):
        raise ValueError(f"previous attempt is failed or interrupted; inspect {evidence}")
    evidence.mkdir(parents=True)
    submit.atomic_json(evidence / "reservation.json", identity, exclusive=True)
    scratch = evidence / "scratch"
    scratch.mkdir()
    partial = scratch / "partial.root"
    dataset.write_new(scratch / card.name, effective)
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith("HADRONIZATION_")}
    environment.update(runtime["environment"])
    environment.update({
        "HADRONIZATION_CONFIG_SHA256": identity["effective_card_sha256"],
        "HADRONIZATION_EXECUTABLE_SHA256": identity["producer_sha256"],
        "HADRONIZATION_REPOSITORY_COMMIT": identity["repository_commit"],
        "HADRONIZATION_REPOSITORY_DIRTY": "false",
    })
    metadata = {
        "campaign": identity["campaign"], "seed": {"campaign_ordinal": campaign_ordinal},
        "successful_events_per_logical_job": source["successful_events"],
        "runtime": definition["runtime_requirements"],
        "physics": dataset.read_json(dataset.ROOT / "data/campaign.json")["physics"],
    }
    metadata["runtime"] = {"pythia_version": metadata["runtime"]["pythia"]}
    args = SimpleNamespace(**identity)
    command = [str(producer), tune["id"], str(partial), str(source["seed"]),
               identity["campaign"], str(campaign_ordinal), str(source["logical_id"]),
               "primary", str(source["attempt"])]
    commands = {"producer": command, "validator": submit.validator_command(
        validator, partial, metadata, args) + ["--sample-contract", "independent-v1"]}
    timings = {}
    try:
        for stage, command in commands.items():
            begin = time.monotonic()
            with (evidence / (stage + ".log")).open("xb") as stream:
                result = subprocess.run(command, cwd=scratch, env=environment,
                                        stdout=stream, stderr=subprocess.STDOUT,
                                        timeout=submit.MAX_WALL_SECONDS,
                                        preexec_fn=cpu_guard)
            timings[stage] = time.monotonic() - begin
            if result.returncode:
                raise RuntimeError(f"{stage} exited {result.returncode}; see {evidence}")
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        submit.atomic_json(outcome, {"identity": identity, "state": "failed",
                                    "accepted_successes": 0, "detail": str(error)},
                           exclusive=True)
        raise RuntimeError(f"generation failed and evidence was preserved at {evidence}: {error}") from error
    receipt = {"identity": identity, "state": "accepted",
               "accepted_successes": source["successful_events"], "bytes": partial.stat().st_size,
               "sha256": dataset.sha(partial), "commands": commands, "wall_seconds": timings,
               "producer_log_sha256": dataset.sha(evidence / "producer.log"),
               "validator_log_sha256": dataset.sha(evidence / "validator.log")}
    submit.promote_no_overwrite(partial, raw, receipt["sha256"])
    submit.atomic_json(record, receipt, exclusive=True)
    partial.unlink()
    return receipt


def generation_runtime(pythia_prefix):
    values = submit.runtime_contract.site_values()
    if pythia_prefix is not None:
        values.pop("PYTHIA8_CONFIG", None)
        values.pop("PYTHIA8DATA", None)
        values["PYTHIA8_PREFIX"] = str(pythia_prefix.resolve(strict=True))
    runtime = submit.runtime_contract.resolve(
        values, require_root=True, require_pythia=True, allow_static_pythia=True)
    environment = runtime["environment"]
    if environment["PYTHIA8_VERSION"] != "8.317":
        raise ValueError("independent sample generation requires PYTHIA 8.317")
    prefix = Path(environment["PYTHIA8_PREFIX"])
    xml = Path(environment["PYTHIA8DATA"])
    libraries = [path for path in (prefix / "lib").glob("libpythia8.*") if path.is_file()]
    runtime["runtime_files"] = {
        "pythia_libraries": {path.name: dataset.sha(path) for path in sorted(libraries)},
        "pythia_xml": {path.relative_to(xml).as_posix(): dataset.sha(path)
                       for path in sorted(xml.rglob("*.xml")) if path.is_file()},
        "root_config": dataset.sha(Path(environment["ROOT_CONFIG"])),
        "cxx": dataset.sha(Path(environment["CXX"])),
    }
    return runtime


def generate(directory, definition, pin, pythia_prefix=None):
    lock = dataset.artifact_path(directory, ".generate.lock")
    with lock.open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("this sample already has a generation worker") from error
        path = dataset.artifact_path(directory, "receipts/generate.json")
        if path.exists():
            status = dataset.stage_status(directory, pin)["generate"]
            if status["state"] == "valid":
                return dataset.read_json(path)
            raise ValueError(f"generation receipt needs inspection: {status['state']}")
        build_name, tunes, expected_paths, attempts = generation_inventory(directory, definition)
        needs_workers = not all((evidence / "accepted.json").is_file() for _, _, evidence in attempts)
        if needs_workers:
            if (directory/"condor/submission").exists():
                raise ValueError("Condor generation is reserved; collect only after all source claims are accepted")
            frozen_inputs(definition)
            try:
                runtime = generation_runtime(pythia_prefix)
            except ValueError as error:
                raise ValueError(f"generation preflight failed: {error}; run hadronization doctor") from error
            producer, validator, build = generation_build(
                dataset.artifact_path(directory, "generation-build"), runtime)
        else:
            build = dataset.read_json(dataset.artifact_path(directory, build_name))
        artifacts = {build_name: dataset.sha(dataset.artifact_path(directory, build_name))}
        try:
            for source, tune, evidence in attempts:
                if needs_workers:
                    raw_attempt(directory, definition, pin, source, tune,
                                producer, validator, build, runtime)
                raw = dataset.artifact_path(directory, source["raw_path"])
                artifacts[source["raw_path"]] = dataset.sha(raw)
                for name in ("accepted.json", "reservation.json", "producer.log", "validator.log",
                             f"scratch/{Path(tune['card']).name}"):
                    artifact_name = (evidence / name).relative_to(directory).as_posix()
                    artifacts[artifact_name] = dataset.sha(dataset.artifact_path(directory, artifact_name))
            expected_raw = {source["raw_path"] for source in definition["sources"]}
            actual_raw = {path.relative_to(directory).as_posix()
                          for path in (directory / "raw").rglob("*.root")}
            if actual_raw != expected_raw or set(artifacts) != expected_paths:
                raise ValueError("raw output inventory differs from the reserved sources")
            result = {"definition_sha256": pin, "stage": "generate", "state": "valid",
                      "parents": {}, "artifacts": artifacts,
                      "accepted_successes": {name: tune["events"] for name, tune in tunes.items()},
                      "runtime": build["runtime"]}
            dataset.validate_stage(directory, definition, pin, "generate", result)
        except (OSError, RuntimeError, ValueError) as error:
            submit.atomic_json(path, {"definition_sha256": pin, "stage": "generate",
                                      "state": "failed", "parents": {},
                                      "artifacts": artifacts, "detail": str(error)}, exclusive=True)
            raise
        submit.atomic_json(path, result, exclusive=True)
        return result
