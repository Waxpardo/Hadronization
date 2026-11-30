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


def raw_attempt(directory, definition, pin, source, tune, producer, validator, build, runtime):
    raw = dataset.artifact_path(directory, source["raw_path"])
    evidence = dataset.artifact_path(directory, f"attempts/{tune['id']}/{source['logical_id']:05d}")
    outcome = evidence / "outcome.json"
    campaign_ordinal = definition["packed_campaign_ordinal"]
    card = dataset.ROOT / tune["card"]
    effective = submit.materialized_card(card, source["successful_events"])
    identity = {**source, "campaign": definition["campaign_uuid"],
                "definition_sha256": pin, "packed_campaign_ordinal": campaign_ordinal,
                "card_sha256": tune["card_sha256"],
                "effective_card_sha256": submit.digest_bytes(effective),
                "repository_commit": definition["source_commit"],
                "producer_sha256": build["producer_sha256"],
                "validator_sha256": build["validator_sha256"]}
    record = evidence / "accepted.json"
    if record.is_file():
        receipt = dataset.read_json(record)
        if (receipt["identity"] != identity or receipt["state"] != "accepted" or
                receipt["sha256"] != dataset.sha(raw) or receipt["bytes"] != raw.stat().st_size):
            raise ValueError(f"accepted attempt no longer matches the frozen source: {evidence}")
        return receipt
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
    frozen_inputs(definition)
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
        try:
            runtime = generation_runtime(pythia_prefix)
        except ValueError as error:
            raise ValueError(f"generation preflight failed: {error}; run hadronization doctor") from error
        producer, validator, build = generation_build(
            dataset.artifact_path(directory, "generation-build"), runtime)
        tunes = {tune["name"]: tune for tune in definition["tunes"]}
        artifacts = {}
        try:
            for source in definition["sources"]:
                tune = tunes[source["tune"]]
                receipt = raw_attempt(directory, definition, pin, source, tune,
                                      producer, validator, build, runtime)
                artifacts[source["raw_path"]] = receipt["sha256"]
                record = f"attempts/{tune['id']}/{source['logical_id']:05d}/accepted.json"
                artifacts[record] = dataset.sha(directory / record)
                evidence = Path(record).parent
                artifacts[(evidence / "producer.log").as_posix()] = receipt["producer_log_sha256"]
                artifacts[(evidence / "validator.log").as_posix()] = receipt["validator_log_sha256"]
            expected_raw = {source["raw_path"] for source in definition["sources"]}
            actual_raw = {path.relative_to(directory).as_posix()
                          for path in (directory / "raw").rglob("*.root")}
            if actual_raw != expected_raw:
                raise ValueError("raw output inventory differs from the reserved sources")
        except (OSError, RuntimeError, ValueError) as error:
            submit.atomic_json(path, {"definition_sha256": pin, "stage": "generate",
                                      "state": "failed", "parents": {},
                                      "artifacts": artifacts, "detail": str(error)}, exclusive=True)
            raise
        result = {"definition_sha256": pin, "stage": "generate", "state": "valid",
                  "parents": {}, "artifacts": artifacts,
                  "accepted_successes": {name: tune["events"] for name, tune in tunes.items()},
                  "runtime": runtime["diagnostics"]}
        submit.atomic_json(path, result, exclusive=True)
        return result
