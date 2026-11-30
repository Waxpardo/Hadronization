"""Contract checks for independent generation policies and held Condor dispatch."""

import copy
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from pipeline import dataset
from pipeline.generate import independent, independent_condor as condor, submit


class GenerationPolicy(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.sample = self.root / "sample"
        self.runtime = {
            "schema": "hadronization_generation_runtime_v1",
            "platform": {"system": "Linux", "machine": platform.machine()},
            "python": {"path": str(Path(sys.executable).resolve())},
            "diagnostics": ["TEST_ONLY"],
            "runtime_files": {
                "root_config": "a" * 64, "cxx": "b" * 64,
                "pythia_xml": {"Index.xml": "c" * 64},
                "pythia_libraries": {"libpythia8.so": "d" * 64},
            },
        }
        self.policy = {"cpu_seconds": 19, "wall_seconds": 47, "condor": {
            "request_memory_mib": 1024, "request_disk_kib": 262144,
            "max_runtime_seconds": 200, "os_family": "el9", "dispatch": "held_serial",
            "generation_runtime_sha256": submit.digest_bytes(dataset.canonical(self.runtime)),
        }}
        state = patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root / "state")})
        state.start()
        self.addCleanup(state.stop)
        submit_host = patch.object(condor.platform, "system", return_value="Linux")
        submit_host.start()
        self.addCleanup(submit_host.stop)

    def definition(self, policy=None, targets=None):
        value, pin = dataset.make_definition(self.sample, targets or {"MONASH": 2}, 1, "test", None, policy)
        if policy is not None and "condor" in policy:
            path = self.sample / independent.RUNTIME_RECORD
            path.parent.mkdir()
            path.write_bytes(dataset.canonical(self.runtime))
        return value, pin

    def fake(self, name, body):
        path = self.root / name
        path.write_text("#!/bin/sh\nset -eu\n" + body + "\n")
        path.chmod(0o700)
        return path

    def test_v1_definition_and_descriptor_bytes(self):
        definition, pin = self.definition()
        checkout = dataset.ROOT
        sample = self.sample
        expected = (
            "universe = vanilla\nexecutable = /usr/bin/python3\n"
            f"arguments = {checkout}/hadronization sample run --sample {sample} --stage generate"
            f" --definition-sha256 {pin} --backend condor --worker-source $(Process)\n"
            f"initialdir = {sample}\nshould_transfer_files = NO\nrequest_cpus = 1\n"
            "+MaxRuntime = 14400\nmax_retries = 0\n"
            f"log = {sample}/condor/logs/scheduler.log\n"
            f"output = {sample}/condor/logs/$(Cluster).$(Process).out\n"
            f"error = {sample}/condor/logs/$(Cluster).$(Process).err\nqueue 2\n"
        )
        self.assertEqual(condor._description(sample, definition, pin, "/usr/bin/python3", None), expected)
        self.assertEqual(definition["schema"], "hadronization_independent_sample_v1")
        self.assertEqual(dataset.generation_policy_binding(definition), {})
        self.assertEqual(dataset.generation_policy(definition), {"cpu_seconds": 3600, "wall_seconds": 14400})
        self.assertEqual(dataset.read_definition(sample, pin), (definition, pin))

    def test_policy_rejects_malformed_and_resealed_definition(self):
        for name, value in (("cpu_seconds", True), ("wall_seconds", 0), ("cpu_seconds", 1 << 31),
                            ("wall_seconds", "19"), ("other", 0), ("condor", None)):
            with self.subTest(field=name), self.assertRaises(ValueError):
                dataset.checked_generation_policy(dict(self.policy, **{name: value}))
        for name, value in (("request_memory_mib", False), ("request_disk_kib", 1e2),
                            ("os_family", "unqualified"), ("dispatch", "parallel"),
                            ("max_runtime_seconds", 94), ("max_runtime_seconds", 345601),
                            ("generation_runtime_sha256", "z" * 64)):
            with self.subTest(field=name), self.assertRaises(ValueError):
                policy = dict(self.policy, condor=dict(self.policy["condor"], **{name: value}))
                dataset.checked_generation_policy(policy)
        definition, pin = self.definition(self.policy)
        self.assertEqual(dataset.read_definition(self.sample, pin), (definition, pin))
        self.assertEqual(dataset.resource_requirements(definition)["wall_guard_seconds"], 47)
        self.assertEqual([dataset.condor_job_category(n) for n in (600, 601, 14401, 86401)],
                         ["express", "short", "medium", "long"])
        definition["generation_policy"]["cpu_seconds"] = 20
        path = self.sample / "definition.json"
        path.write_bytes(dataset.canonical(definition))
        (self.sample / "definition.sha256").write_text(dataset.sha(path) + "\n")
        with self.assertRaisesRegex(ValueError, "init pin"):
            dataset.read_definition(self.sample, pin)

    def test_cli_v2_pin_required_and_invalid_policy_allocates_nothing(self):
        policy = self.root / "generation.json"
        policy.write_text("null")
        argv = [sys.executable, str(dataset.ROOT / "hadronization"), "sample"]
        text = subprocess.run(argv + ["init", "--output", str(self.sample), "--events-per-tune", "1",
                                      "--generation-policy", str(policy)], capture_output=True, text=True)
        self.assertNotEqual(text.returncode, 0)
        self.assertFalse(self.sample.exists())
        self.assertFalse(dataset.registry_path().exists())
        self.definition({"cpu_seconds": 12, "wall_seconds": 24})
        text = subprocess.run(argv + ["run", "--stage", "generate", "--sample", str(self.sample)],
                              capture_output=True, text=True)
        self.assertNotEqual(text.returncode, 0)
        self.assertIn("definition pin", text.stderr)
        self.assertFalse((self.sample / ".generate.lock").exists())

    def test_runtime_mutation_before_prepare_submit_and_generation(self):
        definition, pin = self.definition(self.policy)
        runtime_path = self.sample / independent.RUNTIME_RECORD
        argv = (self.sample, definition, pin)
        with patch.object(independent, "frozen_inputs"), \
                patch.object(independent, "generation_runtime", return_value={}), \
                patch.object(independent, "runtime_record", return_value=self.runtime) as actual, \
                patch.object(independent, "generation_build") as build:
            plan = condor.prepare(*argv)
            actual.return_value = dict(self.runtime, diagnostics=["changed runtime"])
            fake = self.fake("condor_submit", "exit 99")
            with self.assertRaisesRegex(ValueError, "actual generation runtime"):
                independent.generate(*argv)
            build.assert_not_called()
            runtime_path.write_bytes(b"{}\n")
            with self.assertRaisesRegex(ValueError, "frozen policy"):
                condor.submit_once(*argv, plan["plan_sha256"], fake)
            self.assertFalse((self.sample / condor.SUBMISSION).exists())
            runtime_path.write_bytes(dataset.canonical(self.runtime))
            descriptor = self.sample / condor.PLAN / "generate.sub"
            descriptor.write_bytes(descriptor.read_bytes().replace(b"hold = True", b"hold = False"))
            with self.assertRaisesRegex(ValueError, "descriptor"):
                condor.checked_plan(*argv, plan["plan_sha256"])
            manifest = descriptor.with_name("manifest.json")
            resealed = dict(dataset.read_json(manifest), submit_sha256=dataset.sha(descriptor))
            manifest.write_bytes(dataset.canonical(resealed))
            with self.assertRaisesRegex(ValueError, "independently supplied pin"):
                condor.checked_plan(*argv, plan["plan_sha256"])
            with self.assertRaisesRegex(ValueError, "descriptor"):
                condor.checked_plan(*argv, dataset.sha(manifest))

    def make_build(self, admitted):
        build_dir = self.sample / "generation-build"
        build_dir.mkdir()
        producer = self.fake("producer", 'ulimit -t; printf "ROOT test data" > "$2"')
        validator = self.fake("validator", "ulimit -t")
        build = {"runtime": self.runtime["diagnostics"], "runtime_files": self.runtime["runtime_files"],
                 "commands": [[], []], "producer_sha256": dataset.sha(producer),
                 "validator_sha256": dataset.sha(validator)}
        if admitted:
            build["admitted_runtime"] = self.runtime
        (build_dir / "build.json").write_bytes(dataset.canonical(build))
        return producer, validator, build

    def test_local_policy_guards_both_children(self):
        definition, pin = self.definition({"cpu_seconds": 19, "wall_seconds": 47}, {"MONASH": 1})
        build = self.make_build(False)
        with patch.object(independent, "frozen_inputs"), \
                patch.object(independent, "generation_runtime", return_value={"environment": {}}), \
                patch.object(independent, "generation_build", return_value=build):
            receipt = independent.generate(self.sample, definition, pin)
        source, tune = definition["sources"][0], definition["tunes"][0]
        attempt = independent.attempt_directory(self.sample, source, tune)
        for log in ("producer.log", "validator.log"):
            self.assertEqual((attempt / log).read_text().strip(), "19")
        self.assertEqual(receipt["generation_policy_sha256"],
                         dataset.generation_policy_binding(definition)["generation_policy_sha256"])

    def test_failure_retains_guards_and_refuses_a_second_producer(self):
        policy = {"cpu_seconds": 19, "wall_seconds": 47}
        definition, pin = self.definition(policy)
        definition["sources"] = definition["sources"][:1]
        source, tune = definition["sources"][0], definition["tunes"][0]
        producer, validator, build = self.make_build(False)
        evidence = independent.attempt_directory(self.sample, source, tune)
        runtime = {"environment": {}}
        exit_signal = subprocess.CompletedProcess([], -9)
        for result in (exit_signal, subprocess.TimeoutExpired(["producer"], 47)):
            if result is not exit_signal:
                good_source = dict(source, logical_id=1, raw_path="raw/monash/00001.root")
                source = good_source
                evidence = independent.attempt_directory(self.sample, source, tune)

            def run(command, **kwargs):
                self.assertEqual(kwargs["timeout"], 47)
                with patch.object(independent.resource, "setrlimit") as guard:
                    kwargs["preexec_fn"]()
                    guard.assert_called_once_with(independent.resource.RLIMIT_CPU, (19, 19))
                (kwargs["cwd"] / "partial.root").write_bytes(b"retained partial")
                if isinstance(result, Exception):
                    raise result
                return result

            with patch.object(independent.subprocess, "run", side_effect=run) as launch:
                args = (self.sample, definition, pin, source, tune, producer, validator, build, runtime)
                with self.assertRaisesRegex(RuntimeError, "evidence was preserved"):
                    independent.raw_attempt(*args)
                with self.assertRaisesRegex(ValueError, "failed or interrupted"):
                    independent.raw_attempt(*args)
                launch.assert_called_once()
            outcome = dataset.read_json(evidence / "outcome.json")
            self.assertEqual(outcome["process"]["returncode"], -9 if result is exit_signal else None)
            self.assertEqual(outcome["process"]["timeout"], result is not exit_signal)
            self.assertEqual(outcome["identity"], dataset.read_json(evidence / "reservation.json"))
            self.assertEqual(outcome["identity"]["generation_policy_sha256"],
                             dataset.generation_policy_binding(definition)["generation_policy_sha256"])
            self.assertEqual((evidence / "scratch/partial.root").read_bytes(), b"retained partial")

    def test_held_serial_condor_and_native_success(self):
        definition, pin = self.definition(self.policy, {"MONASH": 1, "JUNCTIONS": 1, "CLOSEPACKING": 1})
        site = {"environment": {}, "admitted_runtime": self.runtime}
        calls = self.root / "release-calls"
        queue = self.root / "queue.json"
        self.fake("condor_q", f'cat "{queue}"')
        self.fake("condor_release", f'printf "%s\\n" "$1" >> "{calls}"')
        fake_submit = self.fake("submit", 'printf "826.0 - 826.2\\n"')
        build = self.make_build(True)
        env = {"PATH": str(self.root) + os.pathsep + os.environ["PATH"]}
        with patch.dict(os.environ, env), patch.object(independent, "frozen_inputs"), \
                patch.object(independent, "checked_runtime", return_value=site) as preflight, \
                patch.object(independent, "generation_build", return_value=build) as compile:
            plan = condor.prepare(self.sample, definition, pin)
            argv = (self.sample, definition, pin, plan["plan_sha256"])
            manifest, descriptor = condor.checked_plan(*argv)
            for line in ("request_memory = 1024", "request_disk = 262144", "+MaxRuntime = 200", "+MaxWallTime = 200", '+JobCategory = "express"',
                         "hold = True", "max_retries = 0", "on_exit_hold =", "--worker-cluster $(Cluster)"):
                self.assertIn(line, descriptor.read_text())
            self.assertEqual(manifest["generation_runtime_sha256"],
                             self.policy["condor"]["generation_runtime_sha256"])
            submit_result = condor.submit_once(*argv, fake_submit)
            self.assertEqual(submit_result["cluster_id"], 826)
            log = self.sample / "condor/logs/scheduler.log"
            def event(code, process=0, subproc=0, detail=""):
                return f"{code:03d} (826.{process:03d}.{subproc:03d}) fixture\n{detail}...\n"

            initial = "".join(event(0, proc) + (
                event(12, proc, detail="    Code 15 Subcode 0\n") if proc != 1 else "")
                for proc in range(3))
            log.write_text(initial)
            rows = [
                {"ClusterId": 826, "ProcId": proc, "JobStatus": 5, "NumJobStarts": 0,
                 "HoldReasonCode": 15, "HoldReasonSubCode": 0,
                 "HoldReason": "submitted on hold at user's request",
                 "RequestCpus": 1, "RequestMemory": 1024, "RequestDisk": 262144,
                 "UseOS": "el9", "JobCategory": "express", "MaxRuntime": 200, "MaxWallTime": 200,
                 "Iwd": str(self.sample), "Cmd": manifest["python"], "JobUniverse": 5,
                 "ShouldTransferFiles": "NO", "UserLog": str(log), "JobMaxRetries": 0,
                 "Args": condor._worker_arguments(self.sample, pin, None, True).replace(
                     "$(Process)", str(proc)).replace("$(Cluster)", "826")}
                for proc in range(3)
            ]
            del rows[1]["HoldReasonSubCode"]  # SubmittedOnHold need not have a subcode.
            for field, value in (("RequestDisk", 256), ("JobMaxRetries", 1), ("Args", "changed"),
                                 ("HoldReasonCode", 1), ("HoldReasonCode", 3), ("HoldReasonCode", 16),
                                 ("HoldReasonCode", None), ("HoldReasonSubCode", 1), ("HoldReason", None)):
                with self.subTest(field=field, value=value):
                    edited = [rows[0], dict(rows[1], **{field: value}), rows[2]]
                    if value is None:
                        del edited[1][field]
                    queue.write_bytes(dataset.canonical(edited))
                    with self.assertRaises(ValueError):
                        condor.release_next(*argv)
                    self.assertFalse(calls.exists())
                    self.assertFalse(condor.release_path(self.sample, 0).exists())
            queue.write_bytes(dataset.canonical(rows))
            for invalid in ("", initial + event(13, 2), initial + event(
                    12, 1, detail="    Code 3 Subcode 0\n"), initial + "001 (826.002.000) partial"):
                with self.subTest(pre_release=invalid[-55:]):
                    log.write_text(invalid)
                    with self.assertRaises(ValueError):
                        condor.release_next(*argv)
                    self.assertFalse(calls.exists())
                    self.assertFalse(condor.release_path(self.sample, 0).exists())
            log.write_text(initial)
            with self.assertRaises(FileNotFoundError):
                condor.worker(self.sample, definition, pin, 0, None, 826)
            compile.assert_not_called()

            for process in range(3):
                outcome = condor.release_next(*argv)
                self.assertEqual(outcome["identity"]["process_id"], process)
                if process == 0:
                    prefix = log.read_text()
                    with log.open("a") as stream:
                        stream.write(event(13) + event(12))
                    with self.assertRaisesRegex(ValueError, "lifecycle"):
                        condor.worker(self.sample, definition, pin, process, None, 826)
                    compile.assert_not_called()
                    log.write_text(prefix)
                claim = condor.worker(self.sample, definition, pin, process, None, 826)
                self.assertEqual(claim["identity"]["seed"], definition["sources"][process]["seed"])
                with self.assertRaisesRegex(ValueError, "already started"):
                    condor.worker(self.sample, definition, pin, process, None, 826)
                source = definition["sources"][process]
                tune = definition["tunes"][process]
                attempt = independent.attempt_directory(self.sample, source, tune)
                self.assertEqual((attempt / "producer.log").read_text().strip(), "19")
                self.assertEqual((attempt / "validator.log").read_text().strip(), "19")
                prefix = log.read_text()
                normal = event(5, process, detail="    (1) Normal termination (return value 0)\n")
                release = event(13, process)
                execute = event(1, process)
                if process == 0:
                    failure_histories = {
                        "hold after release before start": prefix + release + event(12, process)
                        + release + execute + normal,
                        "bare execute/terminate": execute + normal,
                        "wrong subprocess": prefix + release + event(1, process, 1)
                        + event(5, process, 1, detail="    (1) Normal termination (return value 0)\n"),
                        "rewritten prefix": prefix.replace("fixture", "changed", 1) + release + execute + normal,
                        "truncated prefix": prefix[:-6],
                        "incomplete target": prefix + release + execute + normal + f"012 (826.{process:03d}.000) partial",
                        "eviction": prefix + release + execute + event(4, process) + normal,
                        "nonzero": prefix + release + execute + normal.replace("value 0", "value 1"),
                        "signal": prefix + release + execute + event(5, process, detail="    (0) Abnormal termination (signal 9)\n"),
                        "duplicate start": prefix + release + execute + execute + normal,
                        "duplicate release": prefix + release + release + execute + normal,
                        "duplicate exit": prefix + release + execute + normal + normal,
                        "execute error": prefix + release + event(2, process),
                        "removed": prefix + release + event(9, process),
                        "shadow failure": prefix + release + event(7, process),
                    }
                    for label, rejected in failure_histories.items():
                        with self.subTest(history=label):
                            log.write_text(rejected)
                            with self.assertRaises(ValueError):
                                condor.collect(*argv)
                            with self.assertRaises(ValueError):
                                condor.release_next(*argv)
                            self.assertEqual(calls.read_text().splitlines(), ["826.0"])
                            self.assertFalse(condor.release_path(self.sample, 1).exists())
                            self.assertFalse((self.sample / "receipts/generate.json").exists())
                log.write_text(prefix + (release if process != 1 else "") + execute + event(3, process)
                               + event(6, process, 1) + normal)
                rows.pop(0)
                queue.write_bytes(dataset.canonical(rows))
            with self.assertRaisesRegex(ValueError, "pinned plan"):
                independent.generate(self.sample, definition, pin)
            self.assertEqual(compile.call_count, 3)
            self.assertEqual(preflight.call_count, 3)
            self.assertEqual(calls.read_text().splitlines(), ["826.0", "826.1", "826.2"])
            receipt = condor.collect(*argv)
            self.assertEqual(receipt["accepted_successes"], dict.fromkeys(
                ("MONASH", "JUNCTIONS", "CLOSEPACKING"), 1))
            self.assertEqual(receipt["artifacts"][independent.RUNTIME_RECORD],
                             self.policy["condor"]["generation_runtime_sha256"])
            self.assertEqual(dataset.stage_status(self.sample, pin)["generate"]["state"], "valid")
            drift = copy.deepcopy(receipt)
            drift["generation_policy_sha256"] = "b" * 64
            with self.assertRaisesRegex(ValueError, "frozen policy"):
                independent.validate_generation(self.sample, definition, pin, drift)
