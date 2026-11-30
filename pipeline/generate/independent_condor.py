"""Prepare, submit once, release held sources serially, and collect generation."""

import fcntl
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

from pipeline import dataset
from pipeline.generate import independent, submit
from pipeline.query.publication import publish_directory


SCHEMA = "hadronization_independent_condor_plan_v1"
SCHEMA_V2 = "hadronization_independent_condor_plan_v2"
PLAN = "condor/plan"
SUBMISSION = "condor/submission"


def condor_policy(definition):
    policy = dataset.generation_policy(definition).get("condor")
    if definition["schema"] == dataset.SCHEMA_V2 and policy is None:
        raise ValueError("v2 Condor generation requires explicit Condor policy")
    return policy


def _description(directory, definition, pin, python, pythia_prefix):
    paths = {key:submit.condor_path(value,key) for key,value in {
        "python":python, "entry":dataset.ROOT/"hadronization", "sample":directory,
        "logs":directory/"condor/logs",
    }.items()}
    extra = (f" --pythia-prefix {submit.condor_path(pythia_prefix,'PYTHIA prefix')}"
             if pythia_prefix is not None else "")
    policy = condor_policy(definition)
    limits = f"+MaxRuntime = {dataset.generation_policy(definition)['wall_seconds']}\n"
    if policy is not None:
        extra = " --worker-cluster $(Cluster)" + extra
        category = dataset.condor_job_category(policy["max_runtime_seconds"])
        limits = (
            f"request_memory = {policy['request_memory_mib']}\n"
            f"request_disk = {policy['request_disk_kib']}\n"
            f"+UseOS = \"{policy['os_family']}\"\n"
            f'+JobCategory = "{category}"\n'
            "getenv = False\n"
            f"+MaxRuntime = {policy['max_runtime_seconds']}\n"
            f"+MaxWallTime = {policy['max_runtime_seconds']}\n"
            "hold = True\n"
            "on_exit_hold = (ExitBySignal == True) || (ExitCode != 0)\n"
            "periodic_hold = "
            "((JobStatus == 1) && (NumJobStarts > 0)) || "
            "((JobStatus == 2) && (JobCurrentStartDate > 0) && "
            "((time() - JobCurrentStartDate) >= MaxRuntime))\n"
            'periodic_hold_reason = "Independent generation evicted or over whole-job wall limit"\n'
        )
    return (
        "universe = vanilla\n"
        f"executable = {paths['python']}\n"
        f"arguments = {paths['entry']} sample run --sample {paths['sample']} --stage generate"
        f" --definition-sha256 {pin} --backend condor --worker-source $(Process){extra}\n"
        f"initialdir = {paths['sample']}\n"
        "should_transfer_files = NO\n"
        "request_cpus = 1\n"
        + limits
        + "max_retries = 0\n"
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
    python = Path(sys.executable).resolve()
    prefix = pythia_prefix.resolve(strict=True) if pythia_prefix else None
    policy = condor_policy(definition)
    if policy is not None:
        admitted = independent.admitted_record(directory, definition)
        if (platform.system() != "Linux" or
                admitted["platform"] != {"system": "Linux", "machine": platform.machine()}):
            raise ValueError("prepare the v2 Condor plan on the target Linux submit host")
        python = Path(admitted["python"]["path"])
        if not python.is_absolute() or not python.is_file() or (
                prefix is not None and str(prefix) != admitted["paths"]["PYTHIA8_PREFIX"]):
            raise ValueError("Condor plan paths differ from the admitted execute runtime")
    description = _description(directory,definition,pin,python,prefix)
    output.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".condor-plan-",dir=output.parent) as temporary:
        stage = Path(temporary)/"plan"
        stage.mkdir()
        dataset.write_new(stage/"generate.sub",description.encode("ascii"))
        value = dict(schema=SCHEMA_V2 if policy else SCHEMA,campaign_uuid=definition["campaign_uuid"],definition_sha256=pin,
            source_commit=definition["source_commit"],sources_sha256=dataset.sha(directory/"definition.json"),
            source_count=len(definition["sources"]),python=str(python),pythia_prefix=str(prefix) if prefix else None,
            submit_sha256=dataset.sha(stage/"generate.sub"))
        if policy is not None:
            value.update(dataset.generation_policy_binding(definition))
        dataset.write_new(stage/"manifest.json",dataset.canonical(value))
        publish_directory(stage,output)
    return {"state":"PREPARED_INERT","plan_sha256":dataset.sha(output/"manifest.json"),"jobs":value["source_count"]}


def checked_plan(directory, definition, pin, expected_sha):
    path = dataset.artifact_path(directory,f"{PLAN}/manifest.json")
    dataset.check_digest(expected_sha,"Condor plan")
    if dataset.sha(path) != expected_sha:
        raise ValueError("Condor plan differs from its independently supplied pin")
    plan = dataset.read_json(path)
    policy = condor_policy(definition)
    binding = dataset.generation_policy_binding(definition)
    expected_keys = {"schema", "campaign_uuid", "definition_sha256", "source_commit",
                     "sources_sha256", "source_count", "python", "pythia_prefix", "submit_sha256"}
    if policy and set(plan) != expected_keys | binding.keys():
        raise ValueError("unexpected v2 Condor plan fields")
    if (plan["schema"] != (SCHEMA_V2 if policy else SCHEMA)
            or any(plan.get(key) != value for key, value in binding.items())
            or plan["definition_sha256"] != pin or plan["sources_sha256"] != pin
            or plan["source_commit"] != definition["source_commit"]
            or plan["campaign_uuid"] != definition["campaign_uuid"]
            or plan["source_count"] != len(definition["sources"])):
        raise ValueError("Condor plan differs from the frozen independent sample")
    if policy is not None:
        admitted = independent.admitted_record(directory, definition)
        if (plan["python"] != admitted["python"]["path"]
                or (plan["pythia_prefix"] is not None
                    and plan["pythia_prefix"] != admitted["paths"]["PYTHIA8_PREFIX"])):
            raise ValueError("v2 Condor plan paths differ from the admitted execute runtime")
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
        reservation = {"plan_sha256":plan_sha,"definition_sha256":pin,"argv":argv,
                       **dataset.generation_policy_binding(definition)}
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


def worker(directory, definition, pin, source_id, pythia_prefix, cluster=None):
    independent.frozen_inputs(definition)
    reservation = dataset.read_json(dataset.artifact_path(directory,f"{SUBMISSION}/reservation.json"))
    plan,_ = checked_plan(directory,definition,pin,reservation["plan_sha256"])
    policy = condor_policy(definition)
    if policy is not None:
        if str(Path(sys.executable).resolve()) != plan["python"]:
            raise ValueError("Condor worker interpreter differs from the submit plan")
        submitted = verified_submission(directory, definition, pin, reservation["plan_sha256"])
        if cluster != submitted["cluster_id"]:
            raise ValueError("Condor worker cluster differs from the acknowledged submission")
        identity = release_identity(definition, pin, reservation["plan_sha256"], cluster, source_id)
        released = verified_release(directory, identity)
        try:
            submit.atomic_json(released / "started.json", identity, exclusive=True)
        except FileExistsError as error:
            raise ValueError("Condor worker was already started; inspect preserved evidence") from error
    elif cluster is not None:
        raise ValueError("legacy Condor worker has no v2 cluster argument")
    if str(pythia_prefix) != (plan["pythia_prefix"] or "None"):
        raise ValueError("Condor worker runtime prefix differs from its submit plan")
    source = definition["sources"][dataset.checked_int(
        source_id,0,len(definition["sources"])-1,"Condor worker source")]
    tune = next(row for row in definition["tunes"] if row["name"]==source["tune"])
    runtime = independent.checked_runtime(directory, definition, pythia_prefix)
    with dataset.artifact_path(directory,".generation-build.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        producer,validator,build = independent.generation_build(
            dataset.artifact_path(directory,"generation-build"),runtime)
    return independent.raw_attempt(directory,definition,pin,source,tune,producer,validator,build,runtime)



def verified_submission(directory, definition, pin, plan_sha):
    path = dataset.artifact_path(directory, SUBMISSION)
    reserved = dataset.read_json(path / "reservation.json")
    outcome = dataset.read_json(path / "outcome.json")
    expected = {"definition_sha256": pin, "plan_sha256": plan_sha,
                **dataset.generation_policy_binding(definition)}
    cluster = dataset.checked_int(outcome["cluster_id"], 1, (1 << 31) - 1, "Condor cluster")
    if (outcome["state"] != "SUBMITTED"
            or any(reserved.get(key) != value for key, value in expected.items())
            or any(outcome.get(key) != value for key, value in reserved.items())
            or set(outcome["logs"]) != {"stdout.log", "stderr.log"}
            or any(digest != dataset.sha(dataset.artifact_path(directory, f"{SUBMISSION}/{name}"))
                   for name, digest in outcome["logs"].items())):
        raise ValueError("Condor submission lacks matching acknowledged evidence")
    transcript = (path / "stdout.log").read_text(encoding="ascii").strip()
    match = re.fullmatch(rf"{cluster}\.0(?:\s*-\s*{cluster}\.([0-9]+))?", transcript)
    if not match or int(match[1] or "0") + 1 != len(definition["sources"]):
        raise ValueError("Condor acknowledgement does not cover the planned source interval")
    return outcome


def release_identity(definition, pin, plan_sha, cluster, process):
    dataset.checked_int(process, 0, len(definition["sources"]) - 1, "Condor worker source")
    return {"definition_sha256": pin, "plan_sha256": plan_sha, "cluster_id": cluster,
            "process_id": process, "source": definition["sources"][process],
            **dataset.generation_policy_binding(definition)}


def release_path(directory, process):
    return dataset.artifact_path(directory, f"condor/releases/{process:05d}")


def verified_release(directory, identity, *, completed=False):
    path = release_path(directory, identity["process_id"])
    reserved = dataset.read_json(path / "reservation.json")
    if reserved["identity"] != identity:
        raise ValueError("Condor release reservation differs from the frozen source")
    if completed:
        outcome = dataset.read_json(path / "outcome.json")
        if (outcome["identity"] != identity or outcome["state"] != "RELEASED"
                or dataset.read_json(path / "started.json") != identity
                or set(outcome["logs"]) != {"stdout.log", "stderr.log"}
                or any(digest != dataset.sha(path / name) for name, digest in outcome["logs"].items())):
            raise ValueError("Condor release lacks successful native command and worker evidence")
    return path


def native_success(directory, identity):
    path = dataset.artifact_path(directory, "condor/logs/scheduler.log")
    native_id = (identity["cluster_id"], identity["process_id"], 0)
    events = []
    for block in re.split(r"^\.\.\.\s*\n", path.read_text(), flags=re.MULTILINE)[:-1]:
        event = re.match(r"(\d{3}) \((\d+)\.(\d+)\.(\d+)\)", block)
        if event and tuple(map(int, event.groups()[1:])) == native_id:
            events.append((int(event[1]), block))
    starts = [index for index, (code, _) in enumerate(events) if code == 1]
    ends = [index for index, (code, _) in enumerate(events) if code == 5]
    if (len(starts) != 1 or len(ends) != 1 or starts[0] >= ends[0]
            or any(code in (2, 4, 7, 9) for code, _ in events)
            or any(code == 12 for code, _ in events[starts[0]:])
            or not re.search(r"^\s*\(1\) Normal termination \(return value 0\)\s*$",
                             events[ends[0]][1], flags=re.MULTILINE)):
        raise ValueError(f"no unambiguous single-start native success for {native_id[0]}.{native_id[1]}")
    return events[ends[0]][1]


def verify_completed_source(directory, definition, identity):
    verified_release(directory, identity, completed=True)
    terminal_event = native_success(directory, identity)
    source = identity["source"]
    tune = next(tune for tune in definition["tunes"] if tune["name"] == source["tune"])
    claim = independent.verify_source_claim(directory, definition, identity["definition_sha256"], source, tune)
    return {"process_id": identity["process_id"], "claim_sha256": claim, "native_event": terminal_event}


def scheduler_command(name):
    command = shutil.which(name)
    if not command:
        raise ValueError(f"{name} executable is unavailable")
    return str(Path(command).resolve(strict=True))


def held_jobs(directory, plan, policy, cluster, process):
    fields = ("ClusterId", "ProcId", "JobStatus", "NumJobStarts", "RequestCpus",
              "RequestMemory", "RequestDisk", "UseOS", "JobCategory", "MaxRuntime", "MaxWallTime", "Iwd", "Cmd")
    argv = [scheduler_command("condor_q"), "-constraint", f"ClusterId == {cluster}",
            "-json", "-attributes", ",".join(fields)]
    output = subprocess.run(argv, cwd=directory, capture_output=True, text=True, timeout=30, check=True)
    ads = {}
    for ad in json.loads(output.stdout, object_pairs_hook=dataset.unique_mapping):
        proc = dataset.checked_int(ad["ProcId"], 0, plan["source_count"] - 1, "Condor ProcId")
        if type(ad["ClusterId"]) is not int or ad["ClusterId"] != cluster or proc in ads:
            raise ValueError("scheduler snapshot includes an unexpected or duplicate job")
        ads[proc] = ad
    expected = {"JobStatus": 5, "NumJobStarts": 0, "RequestCpus": 1,
                "RequestMemory": policy["request_memory_mib"], "RequestDisk": policy["request_disk_kib"],
                "UseOS": policy["os_family"], "MaxRuntime": policy["max_runtime_seconds"],
                "JobCategory": dataset.condor_job_category(policy["max_runtime_seconds"]),
                "MaxWallTime": policy["max_runtime_seconds"],
                "Iwd": str(directory), "Cmd": plan["python"]}
    for index in range(plan["source_count"]):
        ad = ads.get(index)
        if index < process:
            if ad is not None and ad["JobStatus"] != 4:
                raise ValueError("an earlier Condor process is still active")
        elif ad is None or any(type(ad.get(key)) is not type(value) or ad[key] != value
                               for key, value in expected.items()):
            raise ValueError("remaining Condor processes must be held, unstarted, and match the admitted ads")
    return [ads[index] for index in sorted(ads)]


def release_next(directory, definition, pin, plan_sha):
    independent.frozen_inputs(definition)
    policy = condor_policy(definition)
    if policy is None:
        raise ValueError("held serial release requires a v2 Condor policy")
    plan, _ = checked_plan(directory, definition, pin, plan_sha)
    with dataset.artifact_path(directory, ".generate.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cluster = verified_submission(directory, definition, pin, plan_sha)["cluster_id"]
        process = next((index for index in range(plan["source_count"])
                        if not release_path(directory, index).exists()), plan["source_count"])
        if process == plan["source_count"]:
            raise ValueError("all processes have a release reservation; inspect or collect")
        predecessor = None
        if process:
            previous = release_identity(definition, pin, plan_sha, cluster, process - 1)
            predecessor = verify_completed_source(directory, definition, previous)
        ads = held_jobs(directory, plan, policy, cluster, process)
        identity = release_identity(definition, pin, plan_sha, cluster, process)
        path = release_path(directory, process)
        argv = [scheduler_command("condor_release"), f"{cluster}.{process}"]
        path.mkdir(parents=True)
        submit.atomic_json(path / "reservation.json",
                           {"identity": identity, "argv": argv, "held_ads": ads, "predecessor": predecessor},
                           exclusive=True)
        state, detail = "UNKNOWN_RELEASE", None
        try:
            with (path / "stdout.log").open("xb") as stdout, (path / "stderr.log").open("xb") as stderr:
                result = subprocess.run(argv, cwd=directory, stdout=stdout, stderr=stderr, timeout=30)
            if result.returncode == 0:
                state = "RELEASED"
            else:
                detail = f"condor_release exit {result.returncode}"
        except (OSError, subprocess.SubprocessError) as error:
            detail = str(error)
        outcome = {"identity": identity, "state": state, "detail": detail,
                   "logs": {name: dataset.sha(path / name) for name in ("stdout.log", "stderr.log")
                            if (path / name).is_file()}}
        submit.atomic_json(path / "outcome.json", outcome, exclusive=True)
        if state != "RELEASED":
            raise ValueError(f"Condor release is ambiguous; inspect {path}")
        return outcome


def collect(directory, definition, pin, plan_sha):
    if condor_policy(definition) is None:
        if not (directory / SUBMISSION / "reservation.json").is_file():
            raise ValueError("Condor collect requires the existing submission reservation")
        return independent.generate(directory, definition, pin)
    independent.frozen_inputs(definition)
    plan, _ = checked_plan(directory, definition, pin, plan_sha)
    cluster = verified_submission(directory, definition, pin, plan_sha)["cluster_id"]
    for process in range(plan["source_count"]):
        identity = release_identity(definition, pin, plan_sha, cluster, process)
        verify_completed_source(directory, definition, identity)
    return independent.generate(directory, definition, pin, condor_verified=True)
