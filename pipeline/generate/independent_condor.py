"""Prepare, submit once, release held sources serially, and collect generation."""

import fcntl
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from time import monotonic, sleep

from pipeline import dataset
from pipeline.generate import independent, submit
from pipeline.query.publication import publish_directory


SCHEMA = "hadronization_independent_condor_plan_v1"
SCHEMA_V2 = "hadronization_independent_condor_plan_v2"
PLAN = "condor/plan"
SUBMISSION = "condor/submission"
NATIVE_LOG = "condor/logs/scheduler.log"
AD_APPROVAL = "condor/effective-ad-approval.json"
AD_APPROVAL_SCHEMA = "hadronization_condor_effective_ad_approval_v1"
EFFECTIVE_AD_FIELDS = frozenset({
    "ClusterId", "ProcId", "JobStatus", "NumJobStarts", "HoldReasonCode", "HoldReasonSubCode",
    "HoldReason", "Cmd", "Args", "Arguments", "Iwd", "Out", "Err", "UserLog",
    "RequestCpus", "RequestMemory", "RequestDisk", "UseOS", "SingularityImage", "SetSingularityImageFromOS",
    "Requirements",
    "JobCategory", "MaxRuntime", "MaxWallTime", "JobUniverse", "ShouldTransferFiles",
    "TransferExecutable", "Env", "Environment", "JobMaxRetries", "OnExitHold", "OnExitRemove",
    "PeriodicHold", "PeriodicHoldReason", "PeriodicHoldSubCode", "PeriodicRelease", "PeriodicRemove",
})
START_LOG_WAIT_SECONDS = 5
ON_EXIT_HOLD = "(ExitBySignal == True) || (ExitCode != 0)"
PERIODIC_HOLD = (
    "((JobStatus == 1) && (NumJobStarts > 0)) || "
    "((JobStatus == 2) && (JobCurrentStartDate > 0) && "
    "((time() - JobCurrentStartDate) >= MaxRuntime))"
)
EVENT_HEADER = re.compile(rb"^(\d{3}) \((\d+)\.(\d+)\.(\d+)\)", re.MULTILINE)
EVENT_END = re.compile(rb"^\.\.\.\r?\n", re.MULTILINE)
INFO_EVENTS = {8, 28}
POST_RELEASE_INFO = INFO_EVENTS | {3, 6, 10, 11, 22, 23}
LIFECYCLES = {(), (13,), (1,), (13, 1), (1, 5), (13, 1, 5)}



def condor_policy(definition):
    policy = dataset.generation_policy(definition).get("condor")
    if definition["schema"] == dataset.SCHEMA_V2 and policy is None:
        raise ValueError("v2 Condor generation requires explicit Condor policy")
    return policy


def _worker_arguments(directory, pin, pythia_prefix, v2):
    entry = submit.condor_path(dataset.ROOT / "hadronization", "entry")
    sample = submit.condor_path(directory, "sample")
    arguments = (f"{entry} sample run --sample {sample} --stage generate"
                 f" --definition-sha256 {pin} --backend condor --worker-source $(Process)")
    if v2:
        arguments += " --worker-cluster $(Cluster)"
    if pythia_prefix is not None:
        arguments += f" --pythia-prefix {submit.condor_path(pythia_prefix, 'PYTHIA prefix')}"
    return arguments


def v2_submit_policy(policy):
    category = dataset.condor_job_category(policy["max_runtime_seconds"])
    return (
        "should_transfer_files = NO\n"
        "request_cpus = 1\n"
        f"request_memory = {policy['request_memory_mib']}\n"
        f"request_disk = {policy['request_disk_kib']}\n"
        f'+UseOS = "{policy["os_family"]}"\n'
        f'+JobCategory = "{category}"\n'
        "getenv = False\n"
        f"+MaxRuntime = {policy['max_runtime_seconds']}\n"
        f"+MaxWallTime = {policy['max_runtime_seconds']}\n"
        "hold = True\n"
        f"on_exit_hold = {ON_EXIT_HOLD}\n"
        f"periodic_hold = {PERIODIC_HOLD}\n"
        'periodic_hold_reason = "Independent generation evicted or over whole-job wall limit"\n'
        "max_retries = 0\n"
    )


def _description(directory, definition, pin, python, pythia_prefix):
    paths = {key: submit.condor_path(value, key) for key, value in {
        "python": python, "sample": directory, "logs": directory / "condor/logs",
    }.items()}
    policy = condor_policy(definition)
    limits = v2_submit_policy(policy) if policy is not None else (
        "should_transfer_files = NO\n"
        "request_cpus = 1\n"
        f"+MaxRuntime = {dataset.generation_policy(definition)['wall_seconds']}\n"
        "max_retries = 0\n"
    )
    arguments = _worker_arguments(directory, pin, pythia_prefix, policy is not None)
    return (
        "universe = vanilla\n"
        f"executable = {paths['python']}\n"
        f"arguments = {arguments}\n"
        f"initialdir = {paths['sample']}\n"
        + limits
        + f"log = {paths['logs']}/scheduler.log\n"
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
    command = scheduler_command("condor_submit", executable)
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
        argv = [command,"-terse",str(description)]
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
        reservation = verified_release(directory, identity, plan["source_count"])
        wait_for_worker_start(directory, reservation)
        try:
            submit.atomic_json(release_path(directory, source_id) / "started.json", identity, exclusive=True)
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
            dataset.artifact_path(directory,"generation-build"), runtime,
            activity_eta=dataset.generation_policy(definition).get("store_activity_eta", False))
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


def compare_effective_ad(expected, ad):
    if not isinstance(expected, dict) or set(expected) != EFFECTIVE_AD_FIELDS:
        raise ValueError("effective native ad projection has missing or extra fields")
    changed = sorted(name for name in EFFECTIVE_AD_FIELDS
                     if dataset.canonical(ad.get(name)) != dataset.canonical(expected[name]))
    if changed:
        raise ValueError(f"unapproved effective native ad fields: {changed}")


def checked_ad_approval(directory, pin, plan_sha, cluster, source_count, expected_sha):
    dataset.check_digest(expected_sha, "effective ad approval pin")
    path = dataset.artifact_path(directory, AD_APPROVAL)
    content = path.read_bytes()
    if submit.digest_bytes(content) != expected_sha:
        raise ValueError("effective ad approval bytes differ from the supplied pin")
    value = json.loads(content, object_pairs_hook=dataset.unique_mapping)
    if (not isinstance(value, dict) or set(value) != {
            "schema", "definition_sha256", "plan_sha256", "cluster_id", "site_review", "processes"}
            or value["schema"] != AD_APPROVAL_SCHEMA or value["definition_sha256"] != pin
            or value["plan_sha256"] != plan_sha or type(value["cluster_id"]) is not int
            or value["cluster_id"] != cluster or not isinstance(value["site_review"], str)
            or not value["site_review"].strip() or not isinstance(value["processes"], list)):
        raise ValueError("effective ad approval does not bind this submitted sample and plan")
    approved = {}
    for row in value["processes"]:
        if not isinstance(row, dict) or set(row) != {"process_id", "effective"}:
            raise ValueError("malformed effective ad approval process row")
        process = dataset.checked_int(row["process_id"], 0, source_count - 1, "approved ProcId")
        ad = row["effective"]
        if (not isinstance(ad, dict) or set(ad) != EFFECTIVE_AD_FIELDS or process in approved
                or type(ad["ClusterId"]) is not int or ad["ClusterId"] != cluster
                or type(ad["ProcId"]) is not int or ad["ProcId"] != process):
            raise ValueError("effective ad approval process identity or projection differs")
        approved[process] = ad
    if len(approved) != source_count:
        raise ValueError("effective ad approval must cover every planned process exactly once")
    return approved


def compare_unreleased_ads(approved, ads, process):
    unreleased = [ad for ad in ads if ad["ProcId"] >= process]
    if [ad["ProcId"] for ad in unreleased] != list(range(process, len(approved))):
        raise ValueError("effective native ads do not cover the exact unreleased processes")
    for ad in unreleased:
        compare_effective_ad(approved[ad["ProcId"]], ad)


def verified_release(directory, identity, source_count, *, approval_sha=None, completed=False):
    process = identity["process_id"]
    path = release_path(directory, process)
    content = dataset.artifact_path(directory, f"condor/releases/{process:05d}/reservation.json").read_bytes()
    reserved = json.loads(content, object_pairs_hook=dataset.unique_mapping)
    if reserved["identity"] != identity:
        raise ValueError("Condor release reservation differs from the frozen source")
    digest = reserved.get("effective_ad_approval_sha256")
    if approval_sha is not None and digest != approval_sha:
        raise ValueError("Condor releases must use the same effective ad approval")
    if process:
        first = dataset.read_json(dataset.artifact_path(directory, "condor/releases/00000/reservation.json"))
        if digest != first.get("effective_ad_approval_sha256"):
            raise ValueError("Condor releases must use the first effective ad approval")
    approved = checked_ad_approval(directory, identity["definition_sha256"], identity["plan_sha256"],
                                   identity["cluster_id"], source_count, digest)
    compare_unreleased_ads(approved, reserved["held_ads"], process)
    if reserved["native_boundary"]["log"] != NATIVE_LOG:
        raise ValueError("release boundary has the wrong native log locator")
    if completed:
        outcome = dataset.read_json(path / "outcome.json")
        if (outcome["identity"] != identity or outcome["state"] != "RELEASED"
                or outcome.get("reservation_sha256") != submit.digest_bytes(content)
                or dataset.read_json(path / "started.json") != identity
                or set(outcome["logs"]) != {"stdout.log", "stderr.log"}
                or any(digest != dataset.sha(path / name) for name, digest in outcome["logs"].items())):
            raise ValueError("Condor release lacks successful native command and worker evidence")
    return reserved


def native_records(data):
    events = {}
    start = 0
    for end in EVENT_END.finditer(data):
        record = data[start:end.start()]
        header = EVENT_HEADER.match(record)
        if header is None or EVENT_HEADER.search(record, header.end()):
            raise ValueError("malformed complete native Condor log record")
        code, cluster, process, subproc = (int(value) for value in header.groups())
        events.setdefault((cluster, process, subproc), []).append((code, record))
        start = end.end()
    return events, data[start:]


def submitted_on_hold(ad):
    subcode = ad.get("HoldReasonSubCode", 0)
    reason = ad.get("HoldReason")
    return (type(ad.get("HoldReasonCode")) is int and ad["HoldReasonCode"] == 15
            and type(subcode) is int and subcode == 0
            and isinstance(reason, str) and bool(reason.strip()))


def initial_history(events, ad):
    history = [(code, record) for code, record in events if code not in INFO_EVENTS]
    codes = [code for code, _ in history]
    if not submitted_on_hold(ad) or codes not in ([0], [0, 12]):
        raise ValueError("native log does not show the original deliberate submit hold")
    if len(codes) == 2:
        reason = re.findall(rb"^[ \t]*Code (\d+) Subcode (\d+)[ \t]*\r?$",
                            history[1][1], flags=re.MULTILINE)
        if reason != [(b"15", b"0")]:
            raise ValueError("native log hold conflicts with SubmittedOnHold")


def capture_boundary(directory, log_name, cluster, process, unreleased_ads):
    data = dataset.artifact_path(directory, log_name).read_bytes()
    events, pending = native_records(data)
    if pending:
        raise ValueError("native log ends with an incomplete record before release")
    for ad in unreleased_ads:
        job = (cluster, ad["ProcId"], 0)
        initial_history(events.get(job, []), ad)
    return {"log": log_name, "bytes": len(data), "sha256": submit.digest_bytes(data),
            "job": [cluster, process, 0]}


def native_state(directory, reservation):
    boundary = reservation["native_boundary"]
    identity = reservation["identity"]
    job = (identity["cluster_id"], identity["process_id"], 0)
    if boundary.get("job") != list(job):
        raise ValueError("native release boundary has a different job identity")
    size = dataset.checked_int(boundary.get("bytes"), 1, (1 << 63) - 1, "native prefix size")
    data = dataset.artifact_path(directory, boundary["log"]).read_bytes()
    prefix = data[:size]
    if len(prefix) != size or submit.digest_bytes(prefix) != boundary.get("sha256"):
        raise ValueError("native release prefix was truncated or changed")
    initial, incomplete_prefix = native_records(prefix)
    if incomplete_prefix:
        raise ValueError("native release prefix does not end at a complete record")
    ads = [ad for ad in reservation["held_ads"] if
           (ad.get("ClusterId"), ad.get("ProcId")) == job[:2]]
    if len(ads) != 1 or ads[0].get("JobStatus") != 5 or ads[0].get("NumJobStarts") != 0:
        raise ValueError("release boundary lacks an exact held and unstarted ad")
    initial_history(initial.get(job, []), ads[0])
    following, pending = native_records(data[size:])
    events = [(code, record) for code, record in following.get(job, []) if code not in POST_RELEASE_INFO]
    codes = tuple(code for code, _ in events)
    if codes not in LIFECYCLES:
        raise ValueError(f"unacceptable native lifecycle after release: {list(codes)}")
    terminal = None
    if codes and codes[-1] == 5:
        terminal = events[-1][1]
        exits = re.findall(rb"^[ \t]*\(1\) Normal termination \(return value (-?\d+)\)[ \t]*\r?$",
                           terminal, flags=re.MULTILINE)
        if exits != [b"0"] or re.search(rb"Abnormal termination|[Ss]ignal \d+", terminal):
            raise ValueError("native job failed or has ambiguous termination")
    if pending:
        header = EVENT_HEADER.match(pending)
        if header is None:
            return "pending", None
        if EVENT_HEADER.search(pending, header.end()):
            raise ValueError("malformed partial native Condor log record")
        code, *event_job = (int(value) for value in header.groups())
        if tuple(event_job) == job:
            if code not in POST_RELEASE_INFO and codes + (code,) not in LIFECYCLES:
                raise ValueError(f"unacceptable partial native lifecycle header: {code:03d}")
            return "pending", None
    if terminal is not None:
        return "terminal", terminal.decode("utf-8")
    return "safe_start", None


def wait_for_worker_start(directory, reservation):
    deadline = monotonic() + START_LOG_WAIT_SECONDS
    while True:
        state, _ = native_state(directory, reservation)
        if state == "safe_start":
            return
        if state == "terminal":
            raise ValueError("the scheduler already recorded a terminal event for this worker")
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise ValueError("incomplete native log timed out before worker startup")
        sleep(min(0.1, remaining))


def native_progress(directory, reservation, *, waiting=False):
    state, event = native_state(directory, reservation)
    if state == "terminal" or waiting:
        return event
    if state == "pending":
        raise ValueError("native log ends with an incomplete target record")
    raise ValueError("no unambiguous single-start native success")


def verify_completed_source(directory, definition, identity, approval_sha=None):
    reservation = verified_release(directory, identity, len(definition["sources"]),
                                   approval_sha=approval_sha, completed=True)
    terminal_event = native_progress(directory, reservation)
    source = identity["source"]
    tune = next(tune for tune in definition["tunes"] if tune["name"] == source["tune"])
    claim = independent.verify_source_claim(directory, definition, identity["definition_sha256"], source, tune)
    return {"process_id": identity["process_id"], "claim_sha256": claim, "native_event": terminal_event}


def scheduler_command(name, executable=None):
    """Check the target without changing the name a multicall utility sees."""
    selected = shutil.which(name) if executable is None else executable
    if not selected:
        raise ValueError(f"{name} executable is unavailable")
    invocation = os.path.abspath(selected)
    if not os.path.isfile(invocation) or not os.access(invocation, os.X_OK):
        raise ValueError(f"{name} executable is not an executable file: {invocation}")
    return invocation


def held_jobs(directory, plan, policy, cluster, process, pin, query_command):
    argv = [query_command, "-constraint", f"ClusterId == {cluster}",
            "-json", "-attributes", ",".join(sorted(EFFECTIVE_AD_FIELDS))]
    output = subprocess.run(argv, cwd=directory, capture_output=True, text=True, timeout=30, check=True)
    ads = {}
    for ad in json.loads(output.stdout, object_pairs_hook=dataset.unique_mapping):
        proc = dataset.checked_int(ad["ProcId"], 0, plan["source_count"] - 1, "Condor ProcId")
        if type(ad["ClusterId"]) is not int or ad["ClusterId"] != cluster or proc in ads:
            raise ValueError("scheduler snapshot includes an unexpected or duplicate job")
        ads[proc] = ad
    expected = {"JobStatus": 5, "NumJobStarts": 0, "RequestCpus": 1,
                "RequestMemory": policy["request_memory_mib"], "RequestDisk": policy["request_disk_kib"],
                "MaxRuntime": policy["max_runtime_seconds"],
                "JobCategory": dataset.condor_job_category(policy["max_runtime_seconds"]),
                "MaxWallTime": policy["max_runtime_seconds"],
                "Iwd": str(directory), "Cmd": plan["python"], "JobUniverse": 5,
                "ShouldTransferFiles": "NO", "UserLog": str(directory / NATIVE_LOG),
                "JobMaxRetries": 0}
    arguments = _worker_arguments(directory, pin, plan["pythia_prefix"], True)

    for index in range(plan["source_count"]):
        ad = ads.get(index)
        if index < process:
            if ad is not None and ad["JobStatus"] != 4:
                raise ValueError("an earlier Condor process is still active")
        else:
            if ad is None or any(type(ad.get(key)) is not type(value) or ad[key] != value
                                 for key, value in expected.items()):
                raise ValueError("remaining Condor processes must match the admitted ads")
            family = ad.get("UseOS")
            image = ad.get("SingularityImage")
            if (not isinstance(image, str) or not image.strip()
                    or (family is None and ad.get("SetSingularityImageFromOS") is not True)
                    or (family is not None and family != policy["os_family"])):
                raise ValueError("remaining Condor processes require the approved execution image route")
            tokens = arguments.replace("$(Cluster)", str(cluster)).replace("$(Process)", str(index)).split()
            observed = [ad[key] for key in ("Args", "Arguments") if key in ad]
            if not observed or any(not isinstance(value, str) or value.split() != tokens
                                   for value in observed):
                raise ValueError("remaining Condor process arguments differ from the pinned plan")
            if not submitted_on_hold(ad):
                raise ValueError("remaining Condor processes require original SubmittedOnHold evidence")
    return [ads[index] for index in sorted(ads)]


def release_next(directory, definition, pin, plan_sha, approval_sha=None):
    independent.frozen_inputs(definition)
    policy = condor_policy(definition)
    if policy is None:
        raise ValueError("held serial release requires a v2 Condor policy")
    dataset.check_digest(approval_sha, "effective ad approval pin")
    plan, _ = checked_plan(directory, definition, pin, plan_sha)
    query_command = scheduler_command("condor_q")
    release_command = scheduler_command("condor_release")
    with dataset.artifact_path(directory, ".generate.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cluster = verified_submission(directory, definition, pin, plan_sha)["cluster_id"]
        process = next((index for index in range(plan["source_count"])
                        if not release_path(directory, index).exists()), plan["source_count"])
        if process == plan["source_count"]:
            raise ValueError("all processes have a release reservation; inspect or collect")
        approved = checked_ad_approval(directory, pin, plan_sha, cluster, plan["source_count"], approval_sha)
        predecessor = None
        if process:
            previous = release_identity(definition, pin, plan_sha, cluster, process - 1)
            predecessor = verify_completed_source(directory, definition, previous, approval_sha)
        ads = held_jobs(directory, plan, policy, cluster, process, pin, query_command)
        compare_unreleased_ads(approved, ads, process)
        boundary = capture_boundary(directory, NATIVE_LOG, cluster, process,
                                    [ad for ad in ads if ad["ProcId"] >= process])
        identity = release_identity(definition, pin, plan_sha, cluster, process)
        path = release_path(directory, process)
        argv = [release_command, f"{cluster}.{process}"]
        path.mkdir(parents=True)
        submit.atomic_json(path / "reservation.json",
                           {"identity": identity, "argv": argv, "held_ads": ads, "predecessor": predecessor,
                            "native_boundary": boundary, "effective_ad_approval_sha256": approval_sha},
                           exclusive=True)
        reservation_sha = dataset.sha(path / "reservation.json")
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
                   "reservation_sha256": reservation_sha,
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
