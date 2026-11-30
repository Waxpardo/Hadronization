"""Independent sample planning, immutable pins and saved figure selection."""

from concurrent.futures import ThreadPoolExecutor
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
            directory = Path(temporary).resolve()
            receipts = directory / "receipts"
            receipts.mkdir()
            filename = directory / "raw.root"
            filename.write_bytes(b"TEST_ONLY")
            pin = "f" * 64
            generate = receipts / "generate.json"
            generate.write_bytes(dataset.canonical({
                "definition_sha256": pin, "stage": "generate", "state": "valid",
                "parents": {}, "artifacts": {"raw.root": dataset.sha(filename)}}))
            (receipts / "analyze.json").write_bytes(dataset.canonical({
                "definition_sha256": pin, "stage": "analyze", "state": "failed",
                "parents": {"generate": dataset.sha(generate)}, "detail": "TEST_ONLY"}))
            state = dataset.stage_status(directory, pin)
            self.assertEqual(state["generate"]["state"], "valid")
            self.assertEqual(state["analyze"]["state"], "failed")
            filename.write_bytes(b"changed")
            state = dataset.stage_status(directory, pin)
            self.assertEqual(state["generate"]["state"], "stale")
            self.assertEqual(state["analyze"]["state"], "stale")


class SavedResultSelection(unittest.TestCase):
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
        roles = saved.roles()
        self.assertEqual(sum(map(len, roles.values())), 71)
        self.assertIn(results.TRIGGER_COMPARISON, roles)
        self.assertIn(results.BARYON_MESON_COMPARISON, roles)
        resolved = saved.plot_inputs(["multiplicity.composite"])
        self.assertNotIn("trigger_comparison_root", resolved)
        self.assertNotIn("baryon_meson_comparison_root", resolved)
        self.assertTrue(resolved["numerics_root"].is_file())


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
}
"""
        with tempfile.TemporaryDirectory() as temporary:
            binary = Path(temporary) / "oracle"
            subprocess.run(["c++", "-std=c++17", "-x", "c++",
                            "-I", str(dataset.ROOT / "pipeline/reduce"), "-o", str(binary), "-"],
                           input=source, text=True, check=True)
            subprocess.run([str(binary)], check=True)
