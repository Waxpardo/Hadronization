"""Run the ordinary producer and raw validator on a local sample definition."""

import fcntl
from functools import partial
import json
import os
from pathlib import Path
import platform
import resource
import subprocess
import sys
import time
import tempfile
from types import SimpleNamespace

from pipeline import dataset
from pipeline.generate import submit


RUNTIME_RECORD = "condor/generation-runtime.json"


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


def cpu_guard(limit):
    resource.setrlimit(resource.RLIMIT_CPU, (limit, limit))


ACTIVITY_SOURCE = {
    "base_sha256": "47299dade2413da2f110b39af7a67da7d693ea9a07b0cb04ae401a52b29c269e",
    "patch_sha256": "880881a36053e2be3dd0c6903ad1f665656caf2d9a4adef36bc7a20dc83a1d5a",
    "source_sha256": "a5563714267c879b99c034e1d9fab90045477365d37eaf7eb0cfa328b5cdc537",
}


def activity_source(scratch):
    """Build the optional independent variant without editing the archived producer."""
    base = dataset.ROOT / "pipeline/generate/producer.cpp"
    patch = base.with_name("activity-eta.patch")
    if (dataset.sha(base) != ACTIVITY_SOURCE["base_sha256"] or
            dataset.sha(patch) != ACTIVITY_SOURCE["patch_sha256"]):
        raise ValueError("independent activity source identity differs")
    path = Path(scratch) / base.name
    dataset.write_new(path, base.read_bytes())
    subprocess.run(["git", "apply", str(patch)], cwd=scratch, check=True)
    if dataset.sha(path) != ACTIVITY_SOURCE["source_sha256"]:
        raise ValueError("independent producer differs from reviewed extension")
    return path


def generation_build(directory, environment, activity_eta=False):
    producer = directory / "producer"
    validator = directory / "validate_raw"
    receipt = directory / "build.json"
    if receipt.exists():
        previous = dataset.read_json(receipt)
        if (previous.get("activity_source") != (ACTIVITY_SOURCE if activity_eta else None) or
                previous["runtime"] != environment["diagnostics"] or
                previous["runtime_files"] != environment["runtime_files"] or
                previous.get("admitted_runtime") != environment.get("admitted_runtime") or
                previous["producer_sha256"] != dataset.sha(producer) or
                previous["validator_sha256"] != dataset.sha(validator)):
            raise ValueError("generation build receipt no longer matches the runtime or binaries")
        return producer, validator, previous
    if directory.exists():
        raise ValueError(f"generation build is incomplete; inspect {directory}")
    directory.mkdir()
    submit.generated_contract_check(environment["environment"]["PYTHON"])
    if activity_eta:
        with tempfile.TemporaryDirectory() as scratch:
            compile_command = submit.compile_producer(environment, producer, source=activity_source(scratch))
    else:
        compile_command = submit.compile_producer(environment, producer)
    commands = [compile_command, submit.compile_validator(environment, validator)]
    record = {"runtime": environment["diagnostics"],
              "runtime_files": environment["runtime_files"], "commands": commands,
              "producer_sha256": dataset.sha(producer),
              "validator_sha256": dataset.sha(validator)}
    if activity_eta:
        record["activity_source"] = ACTIVITY_SOURCE
    if "admitted_runtime" in environment:
        record["admitted_runtime"] = environment["admitted_runtime"]
    submit.atomic_json(receipt, record, exclusive=True)
    return producer, validator, record


def attempt_directory(directory, source, tune):
    return dataset.artifact_path(directory, f"attempts/{tune['id']}/{source['logical_id']:05d}")


def attempt_identity(definition, pin, source, tune, build, build_sha256, effective_sha256):
    return {**source, **dataset.generation_policy_binding(definition),
            "campaign": definition["campaign_uuid"],
            "definition_sha256": pin, "packed_campaign_ordinal": definition["packed_campaign_ordinal"],
            "card_sha256": tune["card_sha256"], "effective_card_sha256": effective_sha256,
            "repository_commit": definition["source_commit"],
            "producer_sha256": build["producer_sha256"],
            "validator_sha256": build["validator_sha256"], "build_sha256": build_sha256}


def verify_attempt(directory, source, tune, evidence, identity, verified=None):
    def evidence_file(name):
        return dataset.artifact_path(directory, (evidence / name).relative_to(directory).as_posix())

    def digest(path):
        name = path.relative_to(directory).as_posix()
        return dataset.sha(path) if verified is None else verified[name]

    raw = dataset.artifact_path(directory, source["raw_path"])
    card = evidence_file(f"scratch/{Path(tune['card']).name}")
    receipt = dataset.read_json(evidence_file("accepted.json"))
    if (set(receipt) != {"identity", "state", "accepted_successes", "bytes", "sha256",
                         "commands", "wall_seconds", "producer_log_sha256", "validator_log_sha256"}
            or receipt["identity"] != identity or receipt["state"] != "accepted"
            or dataset.read_json(evidence_file("reservation.json")) != identity
            or type(receipt["accepted_successes"]) is not int
            or receipt["accepted_successes"] != source["successful_events"]
            or type(receipt["bytes"]) is not int or receipt["bytes"] != raw.stat().st_size
            or receipt["sha256"] != digest(raw)
            or identity["effective_card_sha256"] != digest(card)
            or receipt["producer_log_sha256"] != digest(evidence_file("producer.log"))
            or receipt["validator_log_sha256"] != digest(evidence_file("validator.log"))
            or set(receipt["commands"]) != {"producer", "validator"}
            or set(receipt["wall_seconds"]) != {"producer", "validator"}):
        raise ValueError(f"accepted attempt evidence differs from the frozen source: {evidence}")
    return receipt


def generation_inventory(directory, definition):
    build_name = "generation-build/build.json"
    tunes = {tune["name"]: tune for tune in definition["tunes"]}
    paths = {build_name}
    if "condor" in dataset.generation_policy(definition):
        paths.add(RUNTIME_RECORD)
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
    binding = dataset.generation_policy_binding(definition)
    if any(receipt.get(key) != value for key, value in binding.items()):
        raise ValueError("generation receipt differs from the frozen policy")
    if set(artifacts) != paths:
        raise ValueError("generation artifact inventory differs from the frozen source domain")
    build = dataset.read_json(dataset.artifact_path(directory, build_name))
    check_build_admission(directory, definition, build)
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
        expected = ("independent-eta-v1" if dataset.generation_policy(definition).get("store_activity_eta")
                    else "independent-v1")
        if claim["commands"]["validator"][-2:] != ["--sample-contract", expected]:
            raise ValueError("validator command differs from frozen activity storage policy")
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
    policy = dataset.generation_policy(definition)
    record = evidence / "accepted.json"
    if record.is_file():
        return verify_attempt(directory, source, tune, evidence, identity)
    if evidence.exists() or os.path.lexists(raw):
        raise ValueError(f"previous attempt is failed or interrupted; inspect {evidence}")
    try:
        evidence.mkdir(parents=True)
    except FileExistsError as error:
        raise ValueError(f"attempt is already reserved; inspect {evidence}") from error
    submit.atomic_json(evidence / "reservation.json", identity, exclusive=True)
    scratch = evidence / "scratch"
    scratch.mkdir()
    partial_raw = scratch / "partial.root"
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
    contract = "independent-v1"
    if policy.get("store_activity_eta"):
        environment["HADRONIZATION_STORE_ACTIVITY_ETA"] = "1"
        contract = "independent-eta-v1"
    metadata = {
        "campaign": identity["campaign"], "seed": {"campaign_ordinal": campaign_ordinal},
        "successful_events_per_logical_job": source["successful_events"],
        "runtime": definition["runtime_requirements"],
        "physics": dataset.read_json(dataset.ROOT / "data/campaign.json")["physics"],
    }
    metadata["runtime"] = {"pythia_version": metadata["runtime"]["pythia"]}
    args = SimpleNamespace(**identity)
    command = [str(producer), tune["id"], str(partial_raw), str(source["seed"]),
               identity["campaign"], str(campaign_ordinal), str(source["logical_id"]),
               "primary", str(source["attempt"])]
    commands = {"producer": command, "validator": submit.validator_command(
        validator, partial_raw, metadata, args) + ["--sample-contract", contract]}
    timings = {}
    try:
        for stage, command in commands.items():
            begin = time.monotonic()
            result = None
            with (evidence / (stage + ".log")).open("xb") as stream:
                result = subprocess.run(command, cwd=scratch, env=environment,
                                        stdout=stream, stderr=subprocess.STDOUT,
                                        timeout=policy["wall_seconds"],
                                        preexec_fn=partial(cpu_guard, policy["cpu_seconds"]))
            timings[stage] = time.monotonic() - begin
            if result.returncode:
                raise RuntimeError(f"{stage} exited {result.returncode}; see {evidence}")
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        failure = {"identity": identity, "state": "failed",
                   "accepted_successes": 0, "detail": str(error)}
        if definition["schema"] == dataset.SCHEMA_V2:
            failure["process"] = {"stage": stage, "returncode": result.returncode if result else None,
                                  "timeout": isinstance(error, subprocess.TimeoutExpired),
                                  "wall_seconds": time.monotonic() - begin}
        submit.atomic_json(outcome, failure, exclusive=True)
        raise RuntimeError(f"generation failed and evidence was preserved at {evidence}: {error}") from error
    receipt = {"identity": identity, "state": "accepted",
               "accepted_successes": source["successful_events"], "bytes": partial_raw.stat().st_size,
               "sha256": dataset.sha(partial_raw), "commands": commands, "wall_seconds": timings,
               "producer_log_sha256": dataset.sha(evidence / "producer.log"),
               "validator_log_sha256": dataset.sha(evidence / "validator.log")}
    submit.promote_no_overwrite(partial_raw, raw, receipt["sha256"])
    submit.atomic_json(record, receipt, exclusive=True)
    partial_raw.unlink()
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


def runtime_record(runtime):
    environment = runtime["environment"]
    root_config = environment["ROOT_CONFIG"]
    root_flags = {option: submit.command_flags(root_config, [option], environment)
                  for option in ("--libdir", "--cflags", "--libs", "--auxlibs")}
    library_dir, = root_flags["--libdir"]
    root_libraries = {}
    libraries = {"Tree", "Hist", "RIO", "Core"}
    libraries.update(flag[2:] for flag in root_flags["--libs"] if flag.startswith("-l"))
    for name in sorted(libraries):
        for suffix in (".so", ".dylib", ".a"):
            path = Path(library_dir) / ("lib" + name + suffix)
            if path.is_file():
                root_libraries[str(path)] = dataset.sha(path)
                break
        else:
            if name in {"Tree", "Hist", "RIO", "Core"}:
                raise ValueError(f"required ROOT library is unavailable: {name}")
    python = Path(sys.executable).resolve(strict=True)
    prefix = Path(environment["PYTHIA8_PREFIX"])
    paths = {key: environment[key] for key in (
        "ROOT_CONFIG", "ROOTSYS", "PYTHIA8_CONFIG", "PYTHIA8_PREFIX", "PYTHIA8DATA", "CXX", "PYTHON")}
    search = ("LD_LIBRARY_PATH", "LD_PRELOAD", "DYLD_LIBRARY_PATH", "DYLD_INSERT_LIBRARIES",
              "ROOT_DYN_PATH", "CPATH", "CPLUS_INCLUDE_PATH", "LIBRARY_PATH")
    site = submit.runtime_contract.SITE
    return {
        "schema": "hadronization_generation_runtime_v1",
        "platform": {"system": platform.system(), "machine": platform.machine()},
        "python": {"path": str(python), "sha256": dataset.sha(python),
                   "version": platform.python_version(),
                   "build_helper_sha256": dataset.sha(Path(environment["PYTHON"]))},
        "paths": paths, "diagnostics": runtime["diagnostics"], "runtime_files": runtime["runtime_files"],
        "site_config_sha256": dataset.sha(site) if site.is_file() else None,
        "runtime_search": {name: environment.get(name, os.environ.get(name, "")) for name in search},
        "root_flags": root_flags, "root_libraries": root_libraries,
        "pythia_flags": {"cxx": runtime["pythia_cxxflags"], "libs": runtime["pythia_libs"]},
        "pythia_config_sha256": dataset.sha(Path(paths["PYTHIA8_CONFIG"])),
        "pythia_header_sha256": dataset.sha(prefix / "include/Pythia8/Pythia.h"),
    }


def admitted_record(directory, definition):
    policy = dataset.generation_policy(definition).get("condor")
    if policy is None:
        return None
    path = dataset.artifact_path(directory, RUNTIME_RECORD)
    content = path.read_bytes()
    if submit.digest_bytes(content) != policy["generation_runtime_sha256"]:
        raise ValueError("generation runtime record differs from the frozen policy")
    value = json.loads(content, object_pairs_hook=dataset.unique_mapping)
    if (not isinstance(value, dict) or value.get("schema") != "hadronization_generation_runtime_v1"
            or dataset.canonical(value) != content):
        raise ValueError("admitted generation runtime must be a canonical sample runtime record")
    return value


def checked_runtime(directory, definition, pythia_prefix):
    admitted = admitted_record(directory, definition)
    runtime = generation_runtime(pythia_prefix)
    if admitted is not None:
        actual = runtime_record(runtime)
        if actual != admitted:
            raise ValueError("actual generation runtime differs from the admitted runtime")
        runtime["admitted_runtime"] = actual
    return runtime


def check_build_admission(directory, definition, build):
    expected = ACTIVITY_SOURCE if dataset.generation_policy(definition).get("store_activity_eta") else None
    if build.get("activity_source") != expected:
        raise ValueError("generation build differs from charged storage policy")
    admitted = admitted_record(directory, definition)
    if admitted is not None and (build.get("admitted_runtime") != admitted or
            build["runtime_files"] != admitted["runtime_files"] or
            build["runtime"] != admitted["diagnostics"]):
        raise ValueError("generation build differs from the admitted runtime")


def verify_source_claim(directory, definition, pin, source, tune):
    path = dataset.artifact_path(directory, "generation-build/build.json")
    build = dataset.read_json(path)
    check_build_admission(directory, definition, build)
    evidence = attempt_directory(directory, source, tune)
    effective = submit.materialized_card(dataset.ROOT / tune["card"], source["successful_events"])
    identity = attempt_identity(definition, pin, source, tune, build, dataset.sha(path),
                                submit.digest_bytes(effective))
    verify_attempt(directory, source, tune, evidence, identity)
    return dataset.sha(dataset.artifact_path(
        directory, (evidence / "accepted.json").relative_to(directory).as_posix()))


def generate(directory, definition, pin, pythia_prefix=None, *, condor_verified=False):
    lock = dataset.artifact_path(directory, ".generate.lock")
    with lock.open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("this sample already has a generation worker") from error
        path = dataset.artifact_path(directory, "receipts/generate.json")
        binding = dataset.generation_policy_binding(definition)
        has_submission = (directory / "condor/submission").exists()
        if binding and has_submission and not condor_verified:
            raise ValueError("v2 Condor generation must be collected with the pinned plan")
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
                runtime = checked_runtime(directory, definition, pythia_prefix)
            except ValueError as error:
                raise ValueError(f"generation preflight failed: {error}; run hadronization doctor") from error
            producer, validator, build = generation_build(
                dataset.artifact_path(directory, "generation-build"), runtime,
                activity_eta=dataset.generation_policy(definition).get("store_activity_eta", False))
        else:
            build = dataset.read_json(dataset.artifact_path(directory, build_name))
        artifacts = {build_name: dataset.sha(dataset.artifact_path(directory, build_name))}
        if "generation_runtime_sha256" in binding:
            artifacts[RUNTIME_RECORD] = dataset.sha(dataset.artifact_path(directory, RUNTIME_RECORD))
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
            result = {**binding, "definition_sha256": pin, "stage": "generate", "state": "valid",
                      "parents": {}, "artifacts": artifacts,
                      "accepted_successes": {name: tune["events"] for name, tune in tunes.items()},
                      "runtime": build["runtime"]}
            dataset.validate_stage(directory, definition, pin, "generate", result)
        except (OSError, RuntimeError, ValueError) as error:
            submit.atomic_json(path, {**binding, "definition_sha256": pin, "stage": "generate",
                                      "state": "failed", "parents": {},
                                      "artifacts": artifacts, "detail": str(error)}, exclusive=True)
            raise
        submit.atomic_json(path, result, exclusive=True)
        return result
