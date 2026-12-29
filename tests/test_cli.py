import os
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch
import importlib.util
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import ROOT


class CliContract(unittest.TestCase):
    def run_cli(self, *arguments, cwd="/tmp"):
        return subprocess.run([str(ROOT / "hadronization")] + list(arguments),
                              cwd=cwd, text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)

    def test_root_relative_doctor(self):
        doctor = self.run_cli("doctor")
        self.assertEqual(doctor.returncode, 0, doctor.stderr)
        self.assertIn("REQUIRED repository: OK", doctor.stdout)
        self.assertIn("REQUIRED Python: OK", doctor.stdout)
        self.assertIn("RUNTIME ROOT=", doctor.stdout)

    def test_verify_selects_tests_from_another_directory(self):
        result = self.run_cli("verify", "test_balance_estimator.JointEstimator.test_ordered_signed_deletions")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Ran 1 test", result.stderr)
        self.assertNotEqual(self.run_cli("verify", "test_does_not_exist").returncode, 0)

    def test_help_groups_commands_and_shows_examples(self):
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        sections = result.stdout.split("\n\n")
        for title, commands in [
                ("Everyday tasks", "results plot run data sample"),
                ("Campaign stages", "generate analyze query collection fine merge condor reduce package"),
                ("Studies and reference analysis",
                 "study intake balance-scan projections balance compare inference reference balance-root"),
                ("Maintenance", "doctor verify clean")]:
            with self.subTest(title=title):
                section, = [s for s in sections if s.startswith(title + "\n")]
                self.assertCountEqual([line.split()[0] for line in section.splitlines()[1:]],
                                      commands.split())
        for example in ("results list", "plot list", "plot render --page balancing.trigger-ratio-charm --output",
                        "results inspect --tree points --rows 1", "run --help", "run --replay --help"):
            self.assertIn("./hadronization " + example, result.stdout)
        for command in ("doctor", "generate", "verify", "clean"):
            self.assertIn("usage: hadronization " + command, self.run_cli(command, "--help").stdout)

    def test_run_help_preserves_invoked_command(self):
        for command in (["run"], ["study", "run"]):
            result = self.run_cli(*command, "--help")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("usage: hadronization " + " ".join(command), result.stdout)

    def test_raw_inventory_reports_checkout_and_execution_requires_clean(self):
        from pipeline import replay
        from pipeline.files import checkout_state
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(checkout_state(Path(directory)), "source export")
            args = ["reproduce", "--raw", directory]
            with patch.object(replay, "SavedResults"), patch("pipeline.rebuild.check_raw", return_value={}):
                for state in ("clean", "dirty", "source export", "unavailable"):
                    with patch.object(replay, "checkout_state", return_value=state), redirect_stdout(StringIO()) as out:
                        replay.main(args + ["--check"])
                        self.assertEqual(json.loads(out.getvalue())["checkout"], state)
                        if state != "clean":
                            with self.assertRaisesRegex(ValueError, "clean committed checkout"):
                                replay.main(args + ["--output", str(Path(directory) / "out")])

    def test_task_doctor_in_source_export_without_git(self):
        with tempfile.TemporaryDirectory() as directory:
            export = Path(directory)
            for name in ("hadronization", "config/study.json", "data/campaign.json"):
                path = export / name
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, path)
            tools = export / "bin"
            tools.mkdir()
            for program in ("root-config", "c++", "gs", "pdfinfo", "pdffonts", "pdftotext"):
                (tools / program).symlink_to(sys.executable)
            for module in ("ROOT", "matplotlib"):
                (export / (module + ".py")).touch()
            env = dict(os.environ, PATH=str(tools), CXX="c++", PYTHONPATH=str(export))

            def check(task):
                return subprocess.run([sys.executable, str(export / "hadronization"),
                                       "doctor", "--task", task], cwd=directory, env=env,
                                      capture_output=True, text=True)

            for task in ("inspect", "figures", "render", "study"):
                with self.subTest(task=task):
                    result = check(task)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn(f"{task} dependencies available", result.stdout)
                    self.assertNotIn("REQUIRED repository", result.stdout)

            replay = check("reference")
            self.assertEqual(replay.returncode, 1, replay.stdout + replay.stderr)
            self.assertIn("REQUIRED repository: FAIL (use a Git checkout", replay.stdout)
            self.assertEqual(check("paper").stdout, replay.stdout)

            (tools / "gs").unlink()
            render = check("render")
            self.assertEqual(render.returncode, 1, render.stdout + render.stderr)
            self.assertIn("render missing gs", render.stdout)

    def test_reference_commands_keep_batch_aliases(self):
        for current, previous in [
                (("reference",), ("paper",)),
                (("run", "--replay"), ("run", "--paper")),
                (("balance-root",), ("epjc-balance",)),
                (("doctor", "--task", "reference"), ("doctor", "--task", "paper"))]:
            with self.subTest(command=current):
                help_result = self.run_cli(*current, "--help")
                alias = self.run_cli(*previous, "--help")
                self.assertEqual(help_result.returncode, 0, help_result.stderr)
                self.assertEqual(alias.returncode, 0, alias.stderr)
                self.assertEqual(help_result.stdout, alias.stdout)

    def test_replay_flag_order_and_saved_listing_options(self):
        direct = self.run_cli("run", "--replay", "--check", "--help")
        reordered = self.run_cli("run", "--check", "--replay", "--help")
        self.assertEqual(direct.returncode, 0, direct.stderr)
        self.assertEqual(reordered.stdout, direct.stdout)
        self.assertIn("--rebuilt", reordered.stdout)
        result = self.run_cli("plot", "list", "--plot-config", "unused.json")
        self.assertEqual(result.returncode, 2)
        self.assertIn("plot render", result.stderr)

    def test_study_doctor_checks_selected_compiler(self):
        missing = "/nonexistent/hadronization-test-compiler"
        result = subprocess.run([str(ROOT / "hadronization"), "doctor", "--task", "study"],
                                env=dict(os.environ, CXX=missing), capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(missing, result.stdout)

    def test_merge_stage_is_implemented_without_fallthrough(self):
        result = self.run_cli("merge", "--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("build", result.stdout)
        self.assertIn("verify", result.stdout)
        unknown = self.run_cli("retired-command")
        self.assertEqual(unknown.returncode, 2)

    def test_analyze_stage_has_implemented_subcommands(self):
        result = self.run_cli("analyze", "--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        for command in ("plan", "run", "verify", "explain"):
            self.assertIn(command, result.stdout)

    def test_reduce_stage_has_implemented_subcommands(self):
        result = self.run_cli("reduce", "--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        for command in ("run", "verify", "explain"):
            self.assertIn(command, result.stdout)
        plot = self.run_cli("plot", "--help")
        self.assertEqual(plot.returncode, 0, plot.stderr)
        for command in ("render-cold", "verify-render-cold", "verify-review-packet"):
            self.assertIn(command, plot.stdout)

    def test_plot_cold_cli_loads_statistics_reader_from_external_cwd(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            # Page selection is read before the protected numerical payload.
            (base / "output").mkdir()
            (base / "output/manifest.json").write_text("{}", encoding="utf-8")
            result = self.run_cli(
                "plot", "verify-render-cold", "--numerics-root",
                str(base / "missing.root"),
                "--expected-root-sha256", "a" * 64,
                "--expected-value-sha256", "b" * 64,
                "--work-dir", str(base / "work"),
                "--output", str(base / "output"))
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("v4 ROOT differs from trusted physical hash", result.stderr)

    def test_setup_propagates_failure_and_is_idempotent(self):
        success = r'''
set -e
unset HADRONIZATION_DATASET
source "$1"
first="$PATH"
source "$1"
test "$first" = "$PATH"
test -z "${HADRONIZATION_DATASET+x}"
'''
        for shell in ("bash", "zsh"):
            if not shutil.which(shell):
                continue
            with self.subTest(shell=shell):
                def run(script, **env):
                    return subprocess.run([shell, "-c", script, shell, str(ROOT / "setup.sh")],
                                          env={**os.environ, **env}, text=True, capture_output=True)

                result = run('source "$1" && echo continued', PYTHON="/usr/bin/false")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("runtime resolution failed", result.stderr)
                self.assertNotIn("continued", result.stdout)
                result = run(success)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_clean_defaults_dry_and_protects_raw(self):
        with tempfile.TemporaryDirectory() as directory:
            checkout = Path(directory) / "checkout"
            checkout.mkdir()
            shutil.copy2(str(ROOT / "hadronization"), str(checkout / "hadronization"))
            (checkout / ".DS_Store").write_text("residue", encoding="utf-8")
            cache = checkout / "module/__pycache__"
            cache.mkdir(parents=True)
            (cache / "x.pyc").write_bytes(b"cache")
            raw = checkout / "data/raw"
            raw.mkdir(parents=True)
            protected = raw / "unique.so"
            protected.write_bytes(b"raw")
            keep = [checkout / ".venv/lib/module.so", checkout / "data/results/table.d",
                    checkout / "scratch/analysis.o", checkout / "user-plugin.so"]
            for path in keep:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"keep")
            completed = checkout / "data/work/evidence/MONASH/job000/attempt00"
            scratch = completed / "scratch"
            scratch.mkdir(parents=True)
            (scratch / "partial.root").write_bytes(b"scratch")
            (completed / "outcome.json").write_text(json.dumps({
                "state": "accepted", "finished_unix_seconds": 1,
                "cleanup_after_days": 1}), encoding="utf-8")
            active = checkout / "data/work/evidence/MONASH/job001/attempt00"
            (active / "scratch").mkdir(parents=True)
            (active / "scratch/partial.root").write_bytes(b"active")
            (active / "outcome.json").write_text(json.dumps({
                "state": "submitted", "finished_unix_seconds": 1,
                "cleanup_after_days": 1}), encoding="utf-8")
            analyze_cache = checkout / "data/work/analyze/bin"
            analyze_cache.mkdir(parents=True)
            (analyze_cache / "analyze-fixture").write_bytes(b"cache")
            analyze_staging = checkout / "data/work/analyze/staging/interrupted"
            analyze_staging.mkdir(parents=True)
            (analyze_staging / "shard.root").write_bytes(b"partial")
            (analyze_staging / "worker-active").write_text(
                "plausible live stage", encoding="utf-8")
            reduce_cache = checkout / "data/work/reduce/bin"
            reduce_cache.mkdir(parents=True)
            (reduce_cache / "reduce-fixture").write_bytes(b"cache")
            reduce_staging = checkout / "data/work/reduce/staging/interrupted"
            reduce_staging.mkdir(parents=True)
            (reduce_staging / "plot-source.root").write_bytes(b"partial")
            plot_cache = checkout / "data/work/plot/bin"
            plot_cache.mkdir(parents=True)
            (plot_cache / "plot-fixture").write_bytes(b"cache")
            (plot_cache / "plot-fixture.build.lock").write_bytes(b"lock")
            dry = subprocess.run([str(checkout / "hadronization"), "clean"],
                                 cwd="/tmp", text=True, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE)
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertTrue((checkout / ".DS_Store").exists())
            self.assertIn("REMOVE .DS_Store", dry.stdout)
            self.assertNotIn("data/raw", dry.stdout)
            self.assertIn("data/work/evidence/MONASH/job000/attempt00/scratch", dry.stdout)
            self.assertNotIn("job001/attempt00/scratch", dry.stdout)
            self.assertIn("data/work/plot/bin", dry.stdout)
            self.assertNotIn("data/work/analyze/staging", dry.stdout)
            self.assertNotIn("data/work/reduce/staging", dry.stdout)
            applied = subprocess.run(
                [str(checkout / "hadronization"), "clean", "--apply"],
                cwd="/tmp", text=True, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE)
            self.assertEqual(applied.returncode, 0, applied.stderr)
            self.assertFalse((checkout / ".DS_Store").exists())
            self.assertFalse(cache.exists())
            for path in keep:
                self.assertNotIn(str(path.relative_to(checkout)), dry.stdout)
                self.assertEqual(path.read_bytes(), b"keep")
            self.assertEqual(protected.read_bytes(), b"raw")
            self.assertFalse(scratch.exists())
            self.assertFalse(analyze_cache.exists())
            self.assertEqual(
                (analyze_staging / "worker-active").read_text(encoding="utf-8"),
                "plausible live stage")
            self.assertTrue((analyze_staging / "shard.root").is_file())
            self.assertFalse(reduce_cache.exists())
            self.assertTrue((reduce_staging / "plot-source.root").is_file())
            self.assertFalse(plot_cache.exists())
            self.assertTrue((completed / "outcome.json").is_file())
            self.assertTrue((active / "scratch/partial.root").is_file())

    def test_clean_refuses_build_directory_redirected_into_raw_data(self):
        with tempfile.TemporaryDirectory() as directory:
            checkout = Path(directory)
            shutil.copy2(ROOT / "hadronization", checkout)
            protected = checkout / "data/raw/bin/keep"
            protected.parent.mkdir(parents=True)
            protected.write_bytes(b"raw")
            work = checkout / "data/work"
            work.mkdir()
            (work / "analyze").symlink_to(checkout / "data/raw", target_is_directory=True)
            result = subprocess.run([checkout / "hadronization", "clean", "--apply"],
                                    text=True, capture_output=True)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertEqual(protected.read_bytes(), b"raw")

    def test_clean_refuses_symlink_escape_before_removing_anything(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            checkout = base / "checkout"
            outside = base / "outside"
            checkout.mkdir()
            outside.mkdir()
            sentinel = outside / "sentinel"
            sentinel.write_text("unique", encoding="utf-8")
            shutil.copy2(str(ROOT / "hadronization"), str(checkout / "hadronization"))
            (checkout / ".DS_Store").write_text("residue", encoding="utf-8")
            attempt = checkout / "data/work/evidence/MONASH/job000/attempt00"
            attempt.mkdir(parents=True)
            (attempt / "outcome.json").write_text(json.dumps({
                "state": "accepted", "finished_unix_seconds": 1,
                "cleanup_after_days": 1}), encoding="utf-8")
            (attempt / "scratch").symlink_to(outside, target_is_directory=True)
            result = subprocess.run(
                [str(checkout / "hadronization"), "clean", "--apply"],
                cwd="/tmp", text=True, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE)
            self.assertEqual(result.returncode, 2)
            self.assertIn("resolves outside repository", result.stderr)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "unique")
            self.assertTrue((checkout / ".DS_Store").exists())
            self.assertTrue((attempt / "scratch").is_symlink())

    def test_runtime_resolver_is_shared_verified_and_scrubbed_environment_safe(self):
        path = ROOT / "pipeline/generate/runtime.py"
        spec = importlib.util.spec_from_file_location("runtime_contract", str(path))
        runtime = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runtime)
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            root = base / "root"
            pythia = base / "pythia"
            gcc = base / "gcc"
            for path in (root / "bin", root / "lib", root / "include",
                         pythia / "bin", pythia / "lib",
                         pythia / "include/Pythia8", pythia / "share/Pythia8/xmldoc",
                         gcc / "bin", gcc / "lib64"):
                path.mkdir(parents=True, exist_ok=True)
            root_config = root / "bin/root-config"
            root_config.write_text(
                "#!/bin/sh\ncase \"$1\" in --version) echo 6.30.01;; "
                "--libdir) echo \"$2ROOT/lib\";; --prefix) echo \"$2ROOT\";; "
                "--cflags) echo \"-I$2ROOT/include\";; "
                "--libs) echo \"-L$2ROOT/lib -lROOTDataFrame\";; "
                "--auxlibs) echo -ldl;; esac\n"
                .replace("$2ROOT", str(root)), encoding="utf-8")
            root_command = root / "bin/root"
            root_command.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            pythia_config = pythia / "bin/pythia8-config"

            valid_cxxflags = "-O2 -std=c++11 -I{}".format(pythia / "include")
            valid_libs = "-L{} -Wl,-rpath,{} -lpythia8 -ldl".format(
                pythia / "lib", pythia / "lib")

            def write_pythia_config(version="8.317", prefix=None,
                                     cxxflags=None, libraries=None,
                                     stderr_option=None):
                outputs = {
                    "--version": version,
                    "--prefix": str(pythia if prefix is None else prefix),
                    "--cxxflags": valid_cxxflags if cxxflags is None else cxxflags,
                    "--libs": valid_libs if libraries is None else libraries,
                }
                lines = ["#!/bin/sh", "case \"$1\" in"]
                for option in ("--version", "--prefix", "--cxxflags", "--libs"):
                    line = "{}) printf '%s\\n' {}".format(
                        option, shlex.quote(outputs[option]))
                    if stderr_option == option:
                        line += "; printf '%s\\n' diagnostic >&2"
                    lines.append(line + ";;")
                lines.extend(["*) exit 2;;", "esac", ""])
                pythia_config.write_text("\n".join(lines), encoding="utf-8")
                pythia_config.chmod(0o755)

            write_pythia_config()
            compiler = gcc / "bin/g++"
            compiler.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            for executable in (root_config, root_command, pythia_config, compiler):
                executable.chmod(0o755)
            (pythia / "lib/libpythia8.so").write_bytes(b"fixture")
            (pythia / "share/Pythia8/xmldoc/Index.xml").write_text("<index/>", encoding="utf-8")
            header = pythia / "include/Pythia8/Pythia.h"

            def write_header(version="8.317", integer="8317"):
                header.write_text(
                    "#define PYTHIA_VERSION {}\n"
                    "#define PYTHIA_VERSION_INTEGER {}\n".format(version, integer),
                    encoding="utf-8")

            write_header()
            values = {
                "ROOT_PREFIX": str(root), "ROOT_VERSION": "6.30.01",
                "PYTHIA8_PREFIX": str(pythia), "PYTHIA8_VERSION": "8.317",
                "PYTHIA8_GCC_PREFIX": str(gcc), "CXX": str(compiler),
                "RAW_ROOT": str(base / "raw"), "WORK_ROOT": str(base / "work"),
            }
            resolved = runtime.resolve(values, {"PATH": "/usr/bin:/bin"},
                                       require_root=True, require_pythia=True)
            environment = resolved["environment"]
            self.assertEqual(environment["PYTHIA8DATA"],
                             str((pythia / "share/Pythia8/xmldoc").resolve()))
            self.assertTrue(environment["PATH"].startswith(str((gcc / "bin").resolve())))
            self.assertTrue(environment["LD_LIBRARY_PATH"].startswith(
                str((gcc / "lib64").resolve()) + os.pathsep
                + str((pythia / "lib").resolve())))
            self.assertEqual(environment["PYTHONPATH"],
                             str((root / "lib").resolve()))
            self.assertEqual(resolved["pythia_cxxflags"],
                             shlex.split(valid_cxxflags))
            self.assertEqual(resolved["pythia_libs"], shlex.split(valid_libs))

            # The site uses a newer CXX than the compiler that built ROOT.
            older = base / "root-gcc"
            (older / "bin").mkdir(parents=True)
            (older / "lib64").mkdir()
            library = gcc / "lib64/libstdc++.so.6"
            library.touch()
            compiler.write_text(f"#!/bin/sh\necho '{library}'\n", encoding="utf-8")
            plot = runtime.resolve(dict(values, ROOT_GCC_PREFIX=str(older)),
                                   require_root=True, root_only=True)
            self.assertEqual(plot["environment"]["LD_LIBRARY_PATH"].split(os.pathsep)[0],
                             str(library.parent.resolve()))
            self.assertNotIn("PYTHIA8", plot["environment"])

            portable_values = dict(values)
            portable_values.pop("PYTHIA8_PREFIX")
            portable_values["PYTHIA8_CONFIG"] = str(pythia_config)
            portable = runtime.resolve(
                portable_values, {"PATH": "/usr/bin:/bin"},
                require_root=True, require_pythia=True)
            self.assertEqual(portable["environment"]["PYTHIA8_PREFIX"],
                             str(pythia.resolve()))

            # Flag consumption must use the resolver's validated snapshot. A
            # later broken config query cannot inject diagnostic words into g++.
            write_pythia_config(cxxflags="Error: broken configuration",
                                 libraries="Error: broken configuration")
            submit_path = ROOT / "pipeline/generate/submit.py"
            submit_spec = importlib.util.spec_from_file_location(
                "submit_runtime_contract", str(submit_path))
            submit = importlib.util.module_from_spec(submit_spec)
            submit_spec.loader.exec_module(submit)
            compile_command = submit.compile_producer(resolved, base / "producer")
            self.assertFalse(any("Error:" in token or "configuration" in token
                                 for token in compile_command))
            self.assertIn("-I" + str(pythia / "include"), compile_command)

            def rejected(pattern, **configuration):
                write_pythia_config(**configuration)
                with self.assertRaisesRegex(ValueError, pattern):
                    runtime.resolve(values, {"PATH": "/usr/bin:/bin"},
                                    require_root=True, require_pythia=True)

            rejected("prefix", prefix="Error: cannot find valid configuration")
            rejected("non-flag token", cxxflags="Error: broken configuration")
            rejected("diagnostic to stderr", stderr_option="--cxxflags")
            rejected("prefix mismatch", prefix=base / "wrong-prefix")
            rejected("version mismatch", version="8.316")
            rejected("empty output", cxxflags="")
            rejected("malformed flags", cxxflags="'-Iunterminated")
            rejected("declared directory", cxxflags="-O2 -std=c++11")
            rejected("declared directory", cxxflags="-I" + str(base / "wrong/include"))
            rejected("empty output", libraries="")
            rejected("declared directory", libraries="-lpythia8 -ldl")
            rejected("declared directory", libraries="-L" + str(base / "wrong/lib") +
                     " -lpythia8")
            rejected("-lpythia8", libraries="-L{} -ldl".format(pythia / "lib"))

            write_pythia_config()
            header.unlink()
            with self.assertRaisesRegex(ValueError, "header is absent"):
                runtime.resolve(values, {"PATH": "/usr/bin:/bin"},
                                require_root=True, require_pythia=True)
            write_header(version="8.316", integer="8316")
            with self.assertRaisesRegex(ValueError, "header version mismatch"):
                runtime.resolve(values, {"PATH": "/usr/bin:/bin"},
                                require_root=True, require_pythia=True)
            write_header()

            index = pythia / "share/Pythia8/xmldoc/Index.xml"
            index.unlink()
            with self.assertRaisesRegex(ValueError, "Index.xml"):
                runtime.resolve(values, {"PATH": "/usr/bin:/bin"},
                                require_root=True, require_pythia=True)
            index.write_text("<index/>", encoding="utf-8")
            library = pythia / "lib/libpythia8.so"
            library.unlink()
            with self.assertRaisesRegex(ValueError, "shared library"):
                runtime.resolve(values, {"PATH": "/usr/bin:/bin"},
                                require_root=True, require_pythia=True)

            arrow = ("/cvmfs/alice.cern.ch/el9-x86_64/Packages/arrow/"
                     "v14.0.1-alice1-19/lib")
            site = runtime.site_values(ROOT / "config/site.example.conf")
            self.assertIn(arrow, site["ROOT_RUNTIME_LIB_DIRS"].split(os.pathsep))


if __name__ == "__main__":
    unittest.main()
