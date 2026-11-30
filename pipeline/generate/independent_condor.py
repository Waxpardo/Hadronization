"""Prepare, submit once, and collect independent sample generation jobs."""

import fcntl
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from pipeline import dataset
from pipeline.generate import independent, submit
from pipeline.query.publication import publish_directory


SCHEMA = "hadronization_independent_condor_plan_v1"
PLAN = "condor/plan"
SUBMISSION = "condor/submission"


def _description(directory, definition, pin, python, pythia_prefix):
    paths = {key:submit.condor_path(value,key) for key,value in {
        "python":python, "entry":dataset.ROOT/"hadronization", "sample":directory,
        "logs":directory/"condor/logs",
    }.items()}
    extra = (f" --pythia-prefix {submit.condor_path(pythia_prefix,'PYTHIA prefix')}"
             if pythia_prefix is not None else "")
    return (
        "universe = vanilla\n"
        f"executable = {paths['python']}\n"
        f"arguments = {paths['entry']} sample run --sample {paths['sample']} --stage generate"
        f" --definition-sha256 {pin} --backend condor --worker-source $(Process){extra}\n"
        f"initialdir = {paths['sample']}\n"
        "should_transfer_files = NO\n"
        "request_cpus = 1\n"
        f"+MaxRuntime = {submit.MAX_WALL_SECONDS}\n"
        "max_retries = 0\n"
        f"log = {paths['logs']}/scheduler.log\n"
        f"output = {paths['logs']}/$(Cluster).$(Process).out\n"
        f"error = {paths['logs']}/$(Cluster).$(Process).err\n"
        f"queue {len(definition['sources'])}\n"
    )


def prepare(directory, definition, pin, pythia_prefix=None):
    independent.frozen_inputs(definition)
    output = dataset.artifact_path(directory, PLAN)
    if output.exists():
        raise ValueError("Condor plan already exists")
    output.parent.mkdir(exist_ok=True)
    python = Path(sys.executable).resolve()
    prefix = pythia_prefix.resolve(strict=True) if pythia_prefix else None
    description = _description(directory,definition,pin,python,prefix)
    with tempfile.TemporaryDirectory(prefix=".condor-plan-",dir=output.parent) as temporary:
        stage = Path(temporary)/"plan"
        stage.mkdir()
        dataset.write_new(stage/"generate.sub",description.encode("ascii"))
        value = dict(schema=SCHEMA,campaign_uuid=definition["campaign_uuid"],definition_sha256=pin,
            source_commit=definition["source_commit"],sources_sha256=dataset.sha(directory/"definition.json"),
            source_count=len(definition["sources"]),python=str(python),pythia_prefix=str(prefix) if prefix else None,
            submit_sha256=dataset.sha(stage/"generate.sub"))
        dataset.write_new(stage/"manifest.json",dataset.canonical(value))
        publish_directory(stage,output)
    return {"state":"PREPARED_INERT","plan_sha256":dataset.sha(output/"manifest.json"),"jobs":value["source_count"]}


def checked_plan(directory, definition, pin, expected_sha):
    path = dataset.artifact_path(directory,f"{PLAN}/manifest.json")
    dataset.check_digest(expected_sha,"Condor plan")
    if dataset.sha(path) != expected_sha:
        raise ValueError("Condor plan differs from its independently supplied pin")
    plan = dataset.read_json(path)
    if (plan["schema"] != SCHEMA or plan["definition_sha256"] != pin or plan["sources_sha256"] != pin
            or plan["source_commit"] != definition["source_commit"]
            or plan["campaign_uuid"] != definition["campaign_uuid"]
            or plan["source_count"] != len(definition["sources"])):
        raise ValueError("Condor plan differs from the frozen independent sample")
    description = dataset.artifact_path(directory,f"{PLAN}/generate.sub")
    expected = _description(directory,definition,pin,plan["python"],plan["pythia_prefix"])
    if (dataset.sha(description) != plan["submit_sha256"] or
            description.read_text(encoding="ascii") != expected):
        raise ValueError("Condor descriptor differs from the planned source/workspace domain")
    return plan,description


def submit_once(directory, definition, pin, plan_sha, executable=None):
    independent.frozen_inputs(definition)
    plan,description = checked_plan(directory,definition,pin,plan_sha)
    command = executable or shutil.which("condor_submit")
    if not command:
        raise ValueError("condor_submit executable is unavailable")
    target = dataset.artifact_path(directory,SUBMISSION)
    if target.exists():
        raise ValueError("a Condor submission was already reserved; inspect its outcome")
    if (directory/"attempts").exists() or (directory/"receipts/generate.json").exists():
        raise ValueError("generation has already started for this sample")
    (target.parent/"logs").mkdir(exist_ok=True)
    with dataset.artifact_path(directory,".generate.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        try:
            target.mkdir()
        except FileExistsError as error:
            raise ValueError("a Condor submission was already reserved; inspect its outcome") from error
        if (directory/"attempts").exists() or (directory/"receipts/generate.json").exists():
            raise ValueError("generation started before Condor submission")
        argv = [str(Path(command).resolve(strict=True)),"-terse",str(description)]
        reservation = {"plan_sha256":plan_sha,"definition_sha256":pin,"argv":argv}
        submit.atomic_json(target/"reservation.json",reservation,exclusive=True)
        state, detail, cluster = "UNKNOWN_SUBMISSION", None, None
        try:
            with (target/"stdout.log").open("xb") as stdout, (target/"stderr.log").open("xb") as stderr:
                completed = subprocess.run(argv,cwd=directory,stdout=stdout,stderr=stderr,timeout=60)
            transcript = (target/"stdout.log").read_text(encoding="ascii").strip()
            match = re.fullmatch(r"([1-9][0-9]*)\.0(?:\s*-\s*\1\.([0-9]+))?",transcript)
            if completed.returncode == 0 and match and int(match[2] or "0")+1 == plan["source_count"]:
                state, cluster = "SUBMITTED", int(match[1])
            else:
                detail = f"condor_submit exit {completed.returncode}; scheduler acknowledgement is ambiguous"
        except (OSError,UnicodeError,subprocess.SubprocessError) as error:
            detail = str(error)
        value = dict(reservation,state=state,detail=detail,cluster_id=cluster,
            logs={name:dataset.sha(target/name) for name in ("stdout.log","stderr.log") if (target/name).is_file()})
        submit.atomic_json(target/"outcome.json",value,exclusive=True)
        if state != "SUBMITTED":
            raise ValueError(f"Condor submission outcome is unknown; inspect {target}")
    return value


def worker(directory, definition, pin, source_id, pythia_prefix):
    independent.frozen_inputs(definition)
    reservation = dataset.read_json(dataset.artifact_path(directory,f"{SUBMISSION}/reservation.json"))
    plan,_ = checked_plan(directory,definition,pin,reservation["plan_sha256"])
    if str(pythia_prefix) != (plan["pythia_prefix"] or "None"):
        raise ValueError("Condor worker runtime prefix differs from its submit plan")
    source = definition["sources"][dataset.checked_int(
        source_id,0,len(definition["sources"])-1,"Condor worker source")]
    tune = next(row for row in definition["tunes"] if row["name"]==source["tune"])
    runtime = independent.generation_runtime(pythia_prefix)
    with dataset.artifact_path(directory,".generation-build.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        producer,validator,build = independent.generation_build(
            dataset.artifact_path(directory,"generation-build"),runtime)
    return independent.raw_attempt(directory,definition,pin,source,tune,producer,validator,build,runtime)
