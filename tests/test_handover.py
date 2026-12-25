"""Independent sample planning, immutable pins and saved figure selection."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from pipeline import dataset, results
from test_release import minimal_package
from pipeline.analyze import run as analyze
from pipeline.generate import independent
from pipeline.generate import independent_condor
from pipeline.plot import run as plot


class IndependentSample(unittest.TestCase):
    def test_exact_sizes_and_group_totals(self):
        cap = dataset.DEFAULT_JOB_EVENTS
        expected_jobs = {1: 1, 9: 1, 10: 1, 999: 1, 250000: 1, 250001: 2,
                         1000000: 4, 100000000: 400, 1000000000: 4000}
        for events, expected in expected_jobs.items():
            tunes = [{"name": "JUNCTIONS", "id": "junctions", "events": events}]
            rows = dataset.source_inventory(tunes, cap, 1)
            with self.subTest(events=events):
                self.assertEqual(len(rows), expected)
                self.assertEqual(sum(row["successful_events"] for row in rows), events)
                self.assertEqual(rows[-1]["successful_events"], (events - 1) % cap + 1)
                grouped = [sum(row["block_counts"][i] for row in rows) for i in range(10)]
                self.assertEqual(grouped, [events // 10 + (i < events % 10) for i in range(10)])

    def test_repacking_retained_ordinals_does_not_change_assignment(self):
        events = 49
        tune = {"name": "MONASH", "id": "monash", "events": events}
        payload = [index % 7 - 3 for index in range(events)]
        oracle = [sum(payload[i] for i in range(block, events, 10)) for block in range(10)]
        for cap in (3, 10, 17, 49):
            counts = [0] * 10
            contributions = [0] * 10
            for row in dataset.source_inventory([tune], cap, 4):
                start = row["ordinal_start"]
                stop = start + row["successful_events"]
                for ordinal, value in enumerate(payload[start:stop], start):
                    block = ordinal % 10
                    contributions[block] += value
                    counts[block] += 1
            self.assertEqual(contributions, oracle)
            self.assertEqual(counts, dataset.block_counts(0, events))
        self.assertEqual(dataset.block_counts(26, 3), [0, 0, 0, 0, 0, 0, 1, 1, 1, 0])

    def test_concurrent_init_historical_reservations_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary).resolve()
            with patch.dict(os.environ, {"XDG_STATE_HOME": str(base / "state")}):
                targets = {"MONASH": 13, "CLOSEPACKING": 9}
                locations = [base / "first", base / "second"]
                with ThreadPoolExecutor(max_workers=2) as executor:
                    definitions = list(executor.map(
                        lambda path: dataset.make_definition(path, targets, 4, path.name, None),
                        locations))
                source_seeds = [{row["seed"] for row in value["sources"]} for value, _ in definitions]
                self.assertFalse(source_seeds[0] & source_seeds[1])
                self.assertEqual(len(source_seeds[0]), 7)
                source, pin = dataset.read_definition(locations[0])
                self.assertEqual(len(source["tunes"]), 2)
                shutil.move(locations[0], base / "relocated")
                self.assertEqual(dataset.read_definition(base / "relocated", pin), (source, pin))
                for initial in (130000001, 250000001, 812563393, 900000000):
                    with self.assertRaises(ValueError):
                        dataset.make_definition(base / str(initial), targets, 4, "bad", initial)
                    self.assertFalse((base / str(initial)).exists())
                with self.assertRaisesRegex(ValueError, "logical jobs"):
                    dataset.make_definition(base / "overflow", {"MONASH": 16385}, 1, "bad", None)
                path = base / "relocated/definition.json"
                source["sources"][0]["block_counts"][0] = 0
                path.write_bytes(dataset.canonical(source))
                with self.assertRaisesRegex(ValueError, "init pin"):
                    dataset.read_definition(path.parent, pin)

    def test_changed_inputs_cannot_reserve_sample_seeds(self):
        tune = dataset.publication_tunes()[0]
        original = dataset.sha
        with tempfile.TemporaryDirectory() as directory:
            sample = Path(directory) / "sample"
            for changed in (tune["card"], "config/study.json"):
                def working_hash(path):
                    return "0" * 64 if path == dataset.ROOT / changed else original(path)

                with self.subTest(changed=changed), patch.object(dataset, "sha", working_hash), \
                        patch.object(dataset, "reserve_seeds") as reserve:
                    with self.assertRaisesRegex(ValueError, "commit changes"):
                        dataset.make_definition(sample, {tune["name"]: 10}, 10, "test", None)
                    reserve.assert_not_called()
                    self.assertFalse(sample.exists())

    def test_fourth_registered_tune_fails_before_seed_reservation(self):
        tunes = dataset.publication_tunes()
        extra = dict(tunes[0], name="FOURTH")
        with tempfile.TemporaryDirectory() as directory:
            sample = Path(directory) / "sample"
            with patch.object(dataset, "publication_tunes", return_value=[*tunes, extra]), \
                    patch.object(dataset, "reserve_seeds") as reserve:
                with self.assertRaisesRegex(ValueError, "tune ordinals"):
                    dataset.make_definition(sample, {"FOURTH": 10}, 10, "fixture", None)
                reserve.assert_not_called()
            self.assertFalse(sample.exists())

    def test_definition_aliases_and_unequal_targets(self):
        self.assertEqual(len(dataset.targets_for(None, 42, None)), 3)
        self.assertEqual(dataset.targets_for(["Close Packing"], 42, None), {"CLOSEPACKING": 42})
        with tempfile.TemporaryDirectory() as temporary:
            spec = Path(temporary) / "targets.json"
            spec.write_text(json.dumps({"events_per_tune": {"junctions": 9, "MONASH": 11}}))
            self.assertEqual(dataset.targets_for(None, None, spec), {"MONASH": 11, "JUNCTIONS": 9})
            with self.assertRaisesRegex(ValueError, "select"):
                dataset.targets_for(["MONASH", "monash"], 42, None)

    def test_status_detects_stale_artifact_and_parent(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary).resolve()
            directory = base / "sample"
            with patch.dict(os.environ, {"XDG_STATE_HOME": str(base / "state")}):
                definition, pin = dataset.make_definition(directory, {"JUNCTIONS": 3}, 2, "fixture", None)
            receipts = directory / "receipts"
            receipts.mkdir()
            build_name, _, paths, attempts = independent.generation_inventory(directory, definition)
            build_path = directory / build_name
            build_path.parent.mkdir()
            fingerprint = "a" * 64
            build = {"producer_sha256": fingerprint, "validator_sha256": fingerprint,
                     "runtime": ["TEST_ONLY"], "commands": [[], []],
                     "runtime_files": {"root_config": fingerprint, "cxx": fingerprint,
                                       "pythia_xml": {"test.xml": fingerprint},
                                       "pythia_libraries": {"test.a": fingerprint}}}
            build_path.write_bytes(dataset.canonical(build))
            for source, tune, evidence in attempts:
                raw = directory / source["raw_path"]
                raw.parent.mkdir(parents=True, exist_ok=True)
                raw.write_bytes(b"TEST_ONLY")
                card = evidence / "scratch" / Path(tune["card"]).name
                card.parent.mkdir(parents=True)
                card.write_bytes(b"card")
                identity = independent.attempt_identity(
                    definition, pin, source, tune, build, dataset.sha(build_path), dataset.sha(card))
                (evidence / "reservation.json").write_bytes(dataset.canonical(identity))
                for name in ("producer.log", "validator.log"):
                    (evidence / name).write_bytes(name.encode())
                claim = {"identity": identity, "state": "accepted",
                         "accepted_successes": source["successful_events"], "bytes": raw.stat().st_size,
                         "sha256": dataset.sha(raw), "commands": {"producer": [], "validator": ["--sample-contract", "independent-v1"]},
                         "wall_seconds": {"producer": 0, "validator": 0},
                         "producer_log_sha256": dataset.sha(evidence / "producer.log"),
                         "validator_log_sha256": dataset.sha(evidence / "validator.log")}
                (evidence / "accepted.json").write_bytes(dataset.canonical(claim))
            generate = receipts / "generate.json"
            artifacts = {name: dataset.sha(directory / name) for name in paths}
            complete = {
                "definition_sha256": pin, "stage": "generate", "state": "valid",
                "parents": {}, "artifacts": artifacts, "runtime": build["runtime"],
                "accepted_successes": {"JUNCTIONS": 3}}
            generate.write_bytes(dataset.canonical(complete))
            (receipts / "analyze.json").write_bytes(dataset.canonical({
                "definition_sha256": pin, "stage": "analyze", "state": "failed",
                "parents": {"generate": dataset.sha(generate)}, "detail": "TEST_ONLY"}))
            state = dataset.stage_status(directory, pin)
            self.assertEqual(state["generate"]["state"], "valid")
            self.assertEqual(state["analyze"]["state"], "failed")
            for omitted in paths:
                with self.subTest(omitted=omitted):
                    shortened = dict(complete, artifacts={name: digest for name, digest in artifacts.items()
                                                         if name != omitted})
                    generate.write_bytes(dataset.canonical(shortened))
                    self.assertEqual(dataset.stage_status(directory, pin)["generate"]["state"], "stale")
            generate.write_bytes(dataset.canonical(complete))
            source, tune, evidence = attempts[0]
            claim_path = evidence / "accepted.json"
            claim = dataset.read_json(claim_path)
            wrong_count = dict(claim, accepted_successes=1)
            claim_path.write_bytes(dataset.canonical(wrong_count))
            with self.assertRaisesRegex(ValueError, "attempt evidence"):
                independent.verify_attempt(directory, source, tune, evidence, claim["identity"])
            claim_path.write_bytes(dataset.canonical(claim))
            (evidence / "producer.log").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "attempt evidence"):
                independent.verify_attempt(directory, source, tune, evidence, claim["identity"])
            state = dataset.stage_status(directory, pin)
            self.assertEqual(state["generate"]["state"], "stale")
            self.assertEqual(state["analyze"]["state"], "stale")
            (evidence / "producer.log").write_bytes(b"producer.log")
            build["runtime_files"]["pythia_xml"]["test.xml"] = "b" * 64
            build_path.write_bytes(dataset.canonical(build))
            self.assertEqual(dataset.stage_status(directory, pin)["generate"]["state"], "stale")

    def test_intermediate_work_reports_incomplete(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for name in ("query", "merge-work"):
                (directory / name).mkdir()
            state = dataset.stage_status(directory, "a" * 64)
            self.assertEqual(state["query"]["state"], "incomplete")
            self.assertEqual(state["merge"]["state"], "incomplete")

    def test_numeric_shard_order_uses_pinned_metadata(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for stage in ("analyze", "query"):
                artifacts = {}
                for ordinal in (10000, 9999, 9998):
                    name = (f"analyzed/shard-{ordinal:04d}.json" if stage == "analyze"
                            else f"query/shard-{ordinal:04d}/metadata.json")
                    path = directory / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    row = {"binding": {"shard_ordinal": ordinal}}
                    if stage == "query":
                        row = {"input_receipt": row}
                    path.write_bytes(dataset.canonical(row))
                    artifacts[name] = dataset.sha(path)
                rows = dataset.ordered_shards(directory, artifacts, stage, range(9998, 10001))
                self.assertEqual([ordinal for ordinal, _, _ in rows], [9998, 9999, 10000])
                with self.assertRaisesRegex(ValueError, "ordinal domain"):
                    dataset.ordered_shards(directory, artifacts, stage)

    def test_independent_manifest_has_exact_ordered_domain(self):
        manifest = [{"logical_id": logical} for logical in range(2)]
        independent_campaign = {"blocks": {"partition": analyze.ORDINAL_ASSIGNMENT}}
        analyze.require_manifest_sources(independent_campaign, manifest, manifest[:])
        for planned in (manifest[:1], manifest[::-1]):
            with self.assertRaisesRegex(ValueError, "exact ordered manifest"):
                analyze.require_manifest_sources(independent_campaign, manifest, planned)
        analyze.require_manifest_sources({"blocks": {}}, manifest, manifest[:1])

    def test_query_layout_pin_requires_explicit_revision(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary).resolve()
            with patch.dict(os.environ, {"XDG_STATE_HOME": str(base / "state")}):
                definition, pin = dataset.make_definition(base/"sample",{"JUNCTIONS":9},10,"fixture",None)
            expected = dataset.stage_revision(definition,pin,"query",{"analyze":"b"*64},None)
            checkout = base/"checkout"
            for name in dataset.STAGE_CONFIGS["query"]:
                path = checkout/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes((dataset.ROOT/name).read_bytes())
            with patch.object(dataset,"ROOT",checkout), patch.object(dataset.subprocess,
                    "check_output",side_effect=[definition["source_commit"],"",definition["source_commit"],""]):
                dataset.check_stage_checkout(expected)
                with (checkout/"config/query-all-origin.json").open("ab") as stream:
                    stream.write(b"\n")
                with self.assertRaisesRegex(ValueError,"query-all-origin.json"):
                    dataset.check_stage_checkout(expected)

    def test_condor_preparation_and_ambiguous_submission_are_immutable(self):
        with tempfile.TemporaryDirectory() as temporary:
            base=Path(temporary).resolve()
            with patch.dict(os.environ,{"XDG_STATE_HOME":str(base/"state")}):
                sample=base/"sample"
                definition,pin=dataset.make_definition(sample,{"JUNCTIONS":2},1,"fixture",None)
            fake=base/"fake-condor-submit"
            calls=base/"invocations"
            fake.write_text(f'#!/bin/sh\nprintf "invoked\\n" >> "{calls}"\nprintf "ambiguous\\n"\n')
            fake.chmod(0o700)
            with patch.object(independent,"frozen_inputs"):
                plan=independent_condor.prepare(sample,definition,pin)
                self.assertFalse(calls.exists())
                self.assertEqual(plan["state"],"PREPARED_INERT")
                with self.assertRaisesRegex(ValueError,"pin"):
                    independent_condor.submit_once(sample,definition,pin,"e"*64,fake)
                self.assertFalse(calls.exists())
                with self.assertRaisesRegex(ValueError,"outcome is unknown"):
                    independent_condor.submit_once(sample,definition,pin,plan["plan_sha256"],fake)
                with self.assertRaisesRegex(ValueError,"already reserved"):
                    independent_condor.submit_once(sample,definition,pin,plan["plan_sha256"],fake)
            self.assertEqual(calls.read_text(),"invoked\n")
            outcome=dataset.read_json(sample/"condor/submission/outcome.json")
            self.assertEqual(outcome["state"],"UNKNOWN_SUBMISSION")


class SavedResultSelection(unittest.TestCase):
    def test_plot_work_path_escapes_package_without_creating_missing_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            for command in ("render-cold", "verify-render-cold"):
                with self.subTest(command=command):
                    area = Path(tmp).resolve() / command
                    package = area / "package"
                    pin = minimal_package(package)
                    before = set(package.rglob("*"))
                    saved = results.SavedResults(package, pin)
                    args = plot.parser().parse_args([
                        command, "--results", str(package), "--result-manifest-sha256", pin,
                        "--output", str(area / "figures"),
                        "--work-dir", str(package / "new/../../work")])
                    with patch.object(plot, "saved_results", return_value=saved), \
                            patch.object(saved, "plot_inputs", return_value={
                                "numerics_root": package / "numerics.root",
                                "expected_root_sha256": "0" * 64, "expected_value_sha256": "1" * 64}), \
                            patch("pipeline.reduce.archive.read"):
                        plot.resolve_cold_inputs(args, verify=command == "verify-render-cold")
                        plot.cold_numerics(args)
                    self.assertEqual(set(package.rglob("*")), before)
                    self.assertEqual(args.work_dir, area / "work")
                    self.assertTrue(args.work_dir.is_dir())

    def test_plot_and_results_guard_canonical_package_destinations(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            work = base / "work"
            package = work / "bin"
            pin = minimal_package(package)
            alias = base / "alias"
            alias.symlink_to(package, target_is_directory=True)
            saved = results.SavedResults(package, pin)
            for destination in (package, package / "../bin/nested/output", alias / "new"):
                with self.subTest(destination=destination):
                    with self.assertRaisesRegex(ValueError, "inside protected results package"):
                        saved.guard_write_destinations(destination)
            saved.guard_write_destinations(base / "work/bin-preview/figure")

            cli = [str(dataset.ROOT / "hadronization")]
            source = ["--results", str(package), "--result-manifest-sha256", pin]
            for arguments in [
                ["plot", "render-cold", *source, "--output", str(base / "preview"),
                 "--work-dir", str(work)],
                ["plot", "render-cold", "--results", ".", "--result-manifest-sha256", pin,
                 "--output", "preview", "--work-dir", str(base / "external")],
                ["results", "export", *source, "--output", str(alias / "export.json")],
            ]:
                with self.subTest(arguments=arguments):
                    result = subprocess.run([*cli, *arguments], cwd=package, capture_output=True, text=True)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn("inside protected results package", result.stderr)
                    self.assertEqual(saved.verify_bytes(), 2)
                    self.assertEqual(set(base.iterdir()), {work, alias})

    def test_independent_plot_roles_exclude_an_absent_reference(self):
        rows = [{"tune": "JUNCTIONS", "reference_tune": ""}]
        self.assertFalse(plot.checked_tune_ratio_layout(
            ["JUNCTIONS"],None,rows,"multiplicity.composite",independent=True))
        rows.append({"tune":"JUNCTIONS","reference_tune":"MONASH"})
        with self.assertRaisesRegex(ValueError,"reference identity"):
            plot.checked_tune_ratio_layout(
                ["JUNCTIONS"],None,rows,"multiplicity.composite",independent=True)

    def test_subset_validates_roles_and_gates_companions(self):
        pages = [{"role": "multiplicity.composite", "filename": name}
                 for name in ("first.pdf", "second.pdf")]
        args = SimpleNamespace(role=["multiplicity.composite"])
        with patch.object(plot, "drawing_plan", side_effect=lambda *a: {"pages": pages[:]}), \
                patch.object(plot, "add_trigger_comparison") as trigger, \
                patch.object(plot, "add_baryon_meson_comparison") as baryon:
            self.assertEqual(plot.selected_drawing_plan(args, None, None, None, None)["pages"], pages)
            trigger.assert_not_called()
            baryon.assert_not_called()
            args.role *= 2
            with self.assertRaisesRegex(ValueError, "duplicate"):
                plot.selected_drawing_plan(args, None, None, None, None)
            args.role = ["unknown"]
            with self.assertRaisesRegex(ValueError, "unknown"):
                plot.selected_drawing_plan(args, None, None, None, None)
            args.role = [results.TRIGGER_COMPARISON]
            with self.assertRaisesRegex(ValueError, "requires its saved comparison"):
                plot.selected_drawing_plan(args, None, None, None, None)
            trigger.assert_called_once()

    def test_published_catalog_roles_and_no_manual_pins(self):
        saved = results.SavedResults()
        roles = saved.figure_roles(live=True, legacy=True)
        from pipeline.plot.balance import ROLE, PAGES
        self.assertEqual(roles.pop(ROLE), list(PAGES))
        self.assertEqual(sum(map(len, roles.values())), 71)
        self.assertIn("balance", saved.plot_inputs([ROLE]))
        self.assertIn(results.TRIGGER_COMPARISON, roles)
        self.assertIn(results.BARYON_MESON_COMPARISON, roles)
        resolved = saved.plot_inputs(["multiplicity.composite"])
        self.assertNotIn("trigger_comparison_root", resolved)
        self.assertNotIn("baryon_meson_comparison_root", resolved)
        self.assertTrue(resolved["numerics_root"].is_file())


class FigureRevisionSources(unittest.TestCase):
    def test_source_and_recipe_pins_follow_git_revision_after_checkout_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def git(*arguments):
                return subprocess.check_output([
                    "git", "-C", str(root), "-c", "user.name=Figure fixture",
                    "-c", "user.email=fixture@example.invalid", *arguments],
                    text=True, stderr=subprocess.PIPE).strip()

            git("init", "-q")
            roles = [results.TRIGGER_COMPARISON, results.BARYON_MESON_COMPARISON]
            legacy = {"pipeline/plot/run.py", "pipeline/plot/render.cpp", "pipeline/reduce/archive.py",
                      "pipeline/reduce/typed_nodes.py", "pipeline/reduce/projection.py",
                      "pipeline/reduce/archive_v4.py"}
            modules = "captions comparisons drawing files images inputs layout records renderer spectra views"
            current = legacy | {"pipeline/generate/runtime.py"} | {
                f"pipeline/plot/{name}.py" for name in modules.split()}
            companions = {"pipeline/reduce/trigger_comparison.py", "pipeline/reduce/statistics.hpp",
                          "pipeline/reduce/baryon_meson_comparison.py", "pipeline/reduce/family_products.py",
                          "pipeline/reduce/family_product_stream.hpp", "config/heavy-hadron-classification.json"}
            recipes = {"config/trigger-comparison.json", "config/baryon-meson-comparison.json"}
            names = current | companions | recipes
            for name in names:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{}\n", encoding="ascii")
            git("add", *sorted(legacy | companions | recipes | {"pipeline/generate/runtime.py"}))
            git("commit", "-qm", "Monolithic plotter")
            original = git("rev-parse", "HEAD")
            git("add", *sorted(names - {"pipeline/plot/images.py"}))
            git("commit", "-qm", "Incomplete split")
            incomplete = git("rev-parse", "HEAD")
            git("add", ".")
            git("commit", "-qm", "Split drawing helpers")
            first = git("rev-parse", "HEAD")
            pins = {name: dataset.sha(root / name) for name in names}
            identity = dict(schema="hadronization_plot_renderer_build_v1", source_sha256=pins[plot.RENDERER_SOURCE],
                            compiler="fixture", root="fixture", flags=["-O2"])
            receipt = dict(schema="hadronization_plot_renderer_build_receipt_v1",
                           build_id=hashlib.sha256(plot.canonical(identity).encode("ascii")).hexdigest(),
                           build_identity=identity, binary_sha256="1" * 64)
            configs = {name: pins[name] for name in recipes}

            def verify(commit, sources, selected=roles, *, config=configs, build=receipt):
                manifest = dict(source_sha256={n: pins[n] for n in sources}, renderer_build=build)
                revision = dict(source_commit=commit, config_sha256=config)
                return dataset.verify_figure_sources(manifest, plot.INDEPENDENT_NUMERICS, selected, revision)

            (root / "README.md").write_text("Documentation only\n", encoding="ascii")
            git("add", "README.md")
            git("commit", "-qm", "Documentation only")
            docs_only = git("rev-parse", "HEAD")
            for name in (plot.RENDERER_SOURCE, *sorted(recipes)):
                (root / name).write_text('{"different": true}\n', encoding="ascii")
            git("commit", "-qam", "Change renderer and companion recipes")
            changed = git("rev-parse", "HEAD")

            with patch.object(dataset, "ROOT", root), patch.object(plot, "build_renderer") as build:
                for commit, base in ((original, legacy), (first, current), (docs_only, current)):
                    with self.subTest(commit=commit):
                        self.assertEqual(verify(commit, base, ["multiplicity.composite"]), {})
                        self.assertEqual(verify(commit, base | companions), {name: {} for name in recipes})
                for commit, base in ((original, current), (first, legacy), (incomplete, legacy),
                                     (first, current - {"pipeline/plot/images.py"})):
                    with self.assertRaisesRegex(ValueError, "source inventory"):
                        verify(commit, base | companions)
                with self.assertRaisesRegex(ValueError, "source inventory"):
                    verify(original, (legacy | companions) - {"pipeline/reduce/family_product_stream.hpp"})
                with patch.dict(pins, {"pipeline/reduce/trigger_comparison.py": "0" * 64}):
                    with self.assertRaisesRegex(ValueError, "trigger_comparison.py"):
                        verify(original, legacy | companions)
                recipe = "config/trigger-comparison.json"
                for bad in ({}, {**configs, recipe: "0" * 64}):
                    with self.assertRaisesRegex(ValueError, "companion recipe"):
                        verify(original, legacy | companions, config=bad)
                for commit, error in ((incomplete, "images.py"), (changed, "render.cpp"),
                                      ("0" * 40, "unavailable locally")):
                    with self.assertRaisesRegex(ValueError, error):
                        verify(commit, current | companions)
                with self.assertRaisesRegex(ValueError, "canonical build identity"):
                    verify(first, current | companions, build=dict(receipt, build_id="0" * 64))
                build.assert_not_called()


class ExposureKernel(unittest.TestCase):
    @unittest.skipUnless(shutil.which("c++"), "C++ compiler needed for estimator oracle")
    def test_unequal_signed_totals_and_pooled_center(self):
        source = r"""
#include "statistics.hpp"
#include <cassert>
namespace R = Hadronization::Reduction;
int main() {
  std::vector<double> exposure(10, 1.0);
  exposure[0] = 2.0;
  auto constant = exposure;
  for (auto& value : constant) value *= -2.0;
  assert(R::ExposureAwareTotalVariance(constant, exposure) == 0.0);
  std::vector<std::vector<double>> primitives(10, {0.0, 1.0});
  primitives[0] = {-2.0, 2.0};
  const auto ratio = [](const auto& x){ return R::Ratio(0, 1, x); };
  auto result = R::PooledDeleteOne(primitives, ratio, {}, {}, {}, true, exposure);
  assert(result.center[0] == -2.0 / 11.0);
  const auto factors = result.exposureAwareFactors[0];
  // For iid sample means, the pseudovalue is the removed group's mean.
  const double delta = -1.0 - result.center[0];
  const double expected = delta * delta / 45.0 +
      9.0 * result.center[0] * result.center[0] / 100.0;
  assert(std::abs(result.diagonalVariance[0] - expected) < 1e-14);
  assert(factors[0] > 0.0 && factors[1] < 0.0);
  exposure[8] = 0.0;
  primitives[8] = {0.0, 0.0};
  result = R::PooledDeleteOne(primitives, ratio, {}, {}, {}, true, exposure);
  assert(result.center[0] == -0.2);
  assert(result.uncertaintyStatus == "INCOMPLETE_BLOCK_SET");
  assert(result.standardError.empty());
  exposure.assign(10, 1.0);
  exposure.back() = 0.0;
  primitives.assign(10, {1.0, 1.0});
  primitives[0] = {-1.0, 1.0};
  primitives.back() = {0.0, 0.0};
  result = R::PooledDeleteOne(primitives, ratio, {}, {}, {}, true, exposure);
  assert(result.center[0] == 7.0 / 9.0);
  assert(result.uncertaintyStatus == "INCOMPLETE_BLOCK_SET");
  assert(result.standardError.empty());
}
"""
        with tempfile.TemporaryDirectory() as temporary:
            binary = Path(temporary) / "oracle"
            subprocess.run(["c++", "-std=c++17", "-x", "c++",
                            "-I", str(dataset.ROOT / "pipeline/reduce"), "-o", str(binary), "-"],
                           input=source, text=True, check=True)
            subprocess.run([str(binary)], check=True)
