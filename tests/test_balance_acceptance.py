import csv
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import sys
import unittest
from array import array
from pathlib import Path

try:
    import ROOT
except ImportError:
    ROOT = None


ROOT_CONFIG = shutil.which(os.environ.get("ROOT_CONFIG", "root-config"))
COUNTER = Path(__file__).resolve().parents[1] / "pipeline/analyze/acceptance.cpp"


def make_fixture(path, first, tune, block, assignment=0, weight=1, *, particles=None, custom=None):
    with ROOT.TFile.Open(str(path), "RECREATE"):
        def tree(name, schema, rows):
            result = ROOT.TTree(name, name)
            buffers = []
            for field, array_type, leaf in schema:
                value = array(array_type, [0])
                buffers.append(value)
                result.Branch(field, value, f"{field}/{leaf}")
            for row in rows:
                for buffer, value in zip(buffers, row):
                    buffer[0] = value
                result.Fill()
            result.Write()

        sid = ("source_id", "I", "i")
        event = ("event_id", "Q", "l")
        tree("sources", [sid, ("tune", "I", "i"), ("events", "Q", "l")],
             [(7, tune, 2)])
        tree("source_blocks", [sid, ("assignment_id", "I", "i"), ("block", "I", "i")],
             [(7, assignment, block)])
        tree("event_ranges", [("first_id", "Q", "l"), ("count", "Q", "l"), sid],
             [(first, 2, 7)])
        events = [event, ("weight", "d", "D"), ("a15_eta4", "i", "I")]
        heavy = [event, ("heavy_index", "i", "I"), ("pdg", "i", "I"),
                 ("status", "i", "I"), ("final", "B", "b"),
                 ("open", "B", "b"), ("eta", "d", "D")]
        if custom is not None:
            lo, hi, central, wide, extra = custom
            ROOT.TParameter("double")("a15_custom_eta_low", lo).Write()
            ROOT.TParameter("double")("a15_custom_eta_high", hi).Write()
            tree("events", [*events, ("a15_eta1", "i", "I"), ("a15_custom", "i", "I")],
                 [(first, weight, wide, central, extra), (first + 1, 1, 0, 0, 0)])
            tree("heavy", heavy, [])
            return
        if particles is not None:
            tree("events", [*events, ("a15_eta1", "i", "I")],
                 [(first, weight, 8, 2), (first + 1, 1, 0, 0)])
            tree("heavy", [*heavy, ("pt", "d", "D"), ("phi", "d", "D"),
                           ("selected", "B", "b")], [(first, *p) for p in particles])
            return
        tree("events", events, [(first, weight, 8), (first + 1, 1, 0)])
        tree("heavy", heavy,
             [(first, 1, 421, 91, 1, 1, 4),
              (first, 2, -421, 81, 1, 1, 4),
              (first, 3, 521, 89, 1, 1, -4.1),
              (first, 4, -541, 89, 1, 1, -4),
              (first, 5, 443, 81, 1, 0, 0),
              (first, 6, 4122, -81, 0, 1, 0),
              (first, 7, -5122, 81, 1, 1, -5),
              (first, 8, 5122, 90, 1, 1, -5),
              (first, 9, -411, 89, 1, 1, 5),
              (first, 10, 421, 81, 1, 1, 0),
              (first, 11, 411, 80, 1, 1, 0)])


@unittest.skipUnless(ROOT and ROOT_CONFIG, "requires ROOT and PyROOT")
class AcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build = tempfile.TemporaryDirectory()
        cls.addClassCleanup(build.cleanup)
        cls.executable = Path(build.name) / "acceptance"
        flags = subprocess.check_output([ROOT_CONFIG, "--cflags", "--libs"], text=True)
        subprocess.run([os.environ.get("CXX", "c++"), "-Wall", "-Wextra", str(COUNTER),
                        *shlex.split(flags), "-o", str(cls.executable)], check=True)

    def test_exact_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            scratch = Path(directory)
            executable = self.executable
            fixed = scratch / "fixed.root"
            ordinal = scratch / "ordinal.root"
            second = scratch / "second.root"
            weighted = scratch / "weighted.root"
            tsv = scratch / "counts.tsv"
            # Exercise IDs beyond the integer precision of a double.
            first = 2**53 + 1
            make_fixture(fixed, first, 0, 3)
            make_fixture(second, first + 2, 2, 10)
            make_fixture(ordinal, first + 6, 2, 0, assignment=10)
            make_fixture(weighted, first + 4, 1, 2, weight=2)
            subprocess.run([executable, tsv, fixed, second], check=True)
            with tsv.open() as stream:
                reader = csv.reader(stream, delimiter="\t")
                self.assertEqual(next(reader),
                                 ["tune", "block", "profile", "nch", "trigger", "associate", "count"])
                rows = [(tune, *map(int, columns)) for tune, *columns in reader]

            expected = []
            for tune, block in [("MONASH", 3), ("CLOSEPACKING", 10)]:
                for profile in range(3):
                    expected.append((tune, block, profile, 0, 0, 0, 1))
                    for trig, assoc, count in [(0, 0, 1), (421, 0, 2),
                                                (421, -421, 2), (421, -541, 2),
                                                (421, 421, 1)]:
                        expected.append((tune, block, profile, 8, trig, assoc, count))
                expected.extend((tune, block, profile, 8, 421, assoc, 2)
                                for profile in (1, 2) for assoc in (-411, 521, -5122))
                for trig in (521, 5122):
                    for assoc in (0, -421, -541, -5122, -411, 421, 521):
                        if assoc != trig:
                            expected.append((tune, block, 2, 8, trig, assoc, 1))
            self.assertCountEqual(rows, expected)

            for inputs, error in [([fixed, fixed], "overlapping event ranges"),
                                  ([ordinal], "invalid or duplicate fixed source block"),
                                  ([weighted], "expected unit weights")]:
                result = subprocess.run([executable, tsv, *inputs], capture_output=True,
                                        text=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn(error, result.stderr)


    def test_custom_charged_window_checks_disjoint_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            shard = Path(directory) / "analyzed.root"
            for index, (lo, hi, central, wide, extra, valid) in enumerate([
                (2., 3., 10, 10, 5, False),
                (-4., -2., 8, 10, 3, False),
                (2., 4., 8, 10, 2, True),
                (1., 3., 10, 10, 5, True),    # inclusive endpoint can be shared
                (-3., -1., 10, 10, 5, True),
                (2., 5., 10, 10, 20, True),   # can include particles outside |eta| <= 4
            ]):
                with self.subTest(lo=lo, hi=hi, extra=extra):
                    output = Path(directory) / f"counts-{index}.tsv"
                    make_fixture(shard, 10, 0, 1, custom=(lo, hi, central, wide, extra))
                    cmd = [self.executable, output, "--windows", "-4", "4", "-4", "4",
                           f"{lo}:{hi}", shard]
                    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
                    self.assertEqual(proc.returncode, 0 if valid else 2, proc.stderr)
                    self.assertEqual(output.exists(), valid)
                    if not valid:
                        self.assertIn("inconsistent disjoint charged", proc.stderr)

    def test_heavy_validation_before_selection(self):
        def particle(index=1, pdg=-421, status=81, final=1, open_flag=1,
                     eta=4., pt=1., phi=0., selected=1):
            return index, pdg, status, final, open_flag, eta, pt, phi, selected

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            shard, listing = base/"test.root", base/"inputs"
            listing.write_text(f"2\n1\nfixed\ncustom\n{shard}\n")
            common = [particle(0, 421), particle(2, 443, open_flag=0, selected=0),
                      particle(3, 553, open_flag=0, selected=0), particle(4, -541),
                      particle(5, -413, status=-81, final=0, selected=0)]
            for project in (False, True):
                counts, sidecar = base/"counts.tsv", base/"sidecar.tsv"
                options = ["--projections", sidecar] if project else []
                cmd = [self.executable, counts, *options, "--input-list", listing]
                make_fixture(shard, 10, 0, 1, particles=[*common, particle()])
                subprocess.run(cmd, check=True)
                self.assertIn("custom\t1\t0\t8\t421\t-421\t1\n", counts.read_text())
                counts.unlink()
                if project:
                    sidecar.unlink()
                cases = [
                    (dict(open_flag=0), "open flag"), (dict(open_flag=2), "open flag"),
                    (dict(pdg=443, selected=0), "open flag"),
                    (dict(pdg=211, open_flag=0, selected=0), "flavour content"),
                    (dict(selected=0), "selected flag"), (dict(selected=2), "selected flag"),
                    (dict(pdg=421, status=-81), "final flag"),
                    (dict(status=0), "final flag"), (dict(final=0), "final flag"),
                    (dict(final=2), "final flag"), (dict(index=-1), "heavy index"),
                    (dict(index=0), "duplicate heavy index"),
                    (dict(pdg=-(2**31)), "PDG"), (dict(status=-(2**31)), "status"),
                    (dict(eta=float("inf")), "coordinates"),
                    (dict(status=-81, final=0, eta=float("nan")), "coordinates"),
                    (dict(status=-81, final=0, open_flag=0, eta=8.), "open flag"),
                ]
                if project:
                    cases.extend([(dict(pt=-1.), "coordinates"),
                                  (dict(pt=float("inf")), "coordinates"),
                                  (dict(status=-81, final=0, phi=float("nan")), "coordinates"),
                                  (dict(phi=4.), "coordinates")])
                for changes, error in cases:
                    with self.subTest(projections=project, changes=changes):
                        make_fixture(shard, 10, 0, 1, particles=[*common, particle(**changes)])
                        result = subprocess.run(cmd, capture_output=True, text=True)
                        self.assertEqual(result.returncode, 2, result.stderr)
                        self.assertIn(error, result.stderr)
                        self.assertFalse(counts.exists() or sidecar.exists())

    def test_non_direct_final_trigger_without_partners(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            shard, counts, sidecar = base/"test.root", base/"counts.tsv", base/"sidecar.tsv"
            make_fixture(shard, 10, 0, 1, particles=[(1, 421, 91, 1, 1, 0., 1., 0., 1)])
            subprocess.run([self.executable, counts, "--projections", sidecar, shard], check=True)
            rows = [row for row in counts.read_text().splitlines() if "\t421\t" in row]
            self.assertEqual(rows, [f"MONASH\t1\t{p}\t8\t421\t0\t1" for p in range(3)])
            self.assertIn("MONASH\t1\ttrigger\t421\t0\t0\t1\n", sidecar.read_text())

    def test_custom_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            scratch = Path(directory)
            analyzed = scratch / "analyzed"
            analyzed.mkdir()
            manifest = scratch / "manifest.json"
            output = scratch / "counts.tsv"
            tunes = ["New tune", "Copper", "Control", "Fourth"]
            files = []
            for index in range(len(tunes)):
                path = analyzed / f"test shard {index}.root"
                make_fixture(path, 20 + 2 * index, index, 1 + index)
                files.append({"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
            data = {"tunes": tunes, "expected_events_per_tune": 2, "files": files[::-1]}

            def run(document, *, pin_override=None):
                payload = json.dumps(document).encode()
                manifest.write_bytes(payload)
                pin = pin_override or hashlib.sha256(payload).hexdigest()
                return subprocess.run(
                    [sys.executable, "-B", "-m", "pipeline.analyze.scan", str(analyzed), str(output),
                     "--manifest", str(manifest), "--manifest-sha", pin],
                    cwd=COUNTER.parents[2], capture_output=True, text=True, timeout=45,
                )

            result = run(data)
            self.assertEqual(result.returncode, 0, result.stderr)
            with output.open() as stream:
                rows = list(csv.DictReader(stream, delimiter="\t"))
            self.assertEqual(list(dict.fromkeys(row["tune"] for row in rows)), tunes)
            self.assertEqual([(row["tune"], row["block"], row["count"]) for row in rows
                              if row["profile"] == row["nch"] == "0"],
                             [(name, str(1 + index), "1") for index, name in enumerate(tunes)])
            output.unlink()

            overlap = analyzed / "overlap.root"
            make_fixture(overlap, 22, 0, 1)
            repeated_range = {"path": overlap.name, "sha256": hashlib.sha256(overlap.read_bytes()).hexdigest()}
            for changed, error in [
                (dict(data, files=files[:3]), "incomplete tune exposure"),
                (dict(data, tunes=tunes[:3]), "invalid or duplicate source"),
                (dict(data, files=[*files, repeated_range]), "overlapping event ranges"),
                (dict(data, files=[*files, files[0]]), "duplicate analyzed path"),
                (dict(data, expected_events_per_tune=1), "tune exposure exceeds expected events"),
                (dict(data, expected_events_per_tune=0), "positive unsigned"),
                (dict(data, tunes=tunes[:3] + tunes[:1]), "unique"),
                (dict(data, files=[dict(files[0], sha256="0" * 64)]), "Input digest differs"),
            ]:
                with self.subTest(error=error):
                    result = run(changed)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn(error, result.stderr)
                    self.assertFalse(output.exists())
            result = run(data, pin_override="0" * 64)
            self.assertEqual(result.returncode, 2)
            self.assertIn("manifest digest differs", result.stderr)
            self.assertFalse(output.exists())


            def ordinal_record(name, first, tune, assignment):
                path = analyzed / name
                make_fixture(path, first, tune, 0, assignment=assignment)
                return {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

            ordinal_files = [
                ordinal_record(f"ordinal-{tune}-{start}.root", 100 + 20 * tune + start, tune, start)
                for tune in range(2) for start in range(1, 12, 2)
            ]
            ordinal = dict(data, tunes=tunes[:2], files=ordinal_files[::-1],
                           expected_events_per_tune=12, block_rule="event_ordinal")
            result = run(ordinal)
            self.assertEqual(result.returncode, 0, result.stderr)
            with output.open() as stream:
                rows = csv.DictReader(stream, delimiter="\t")
                event_counts = {(row["tune"], int(row["block"]), int(row["nch"])): int(row["count"])
                                for row in rows if row["profile"] == row["trigger"] ==
                                row["associate"] == "0"}
            self.assertEqual(event_counts, {
                (tune, block, 8 if block % 2 else 0): 2 if block <= 2 else 1
                for tune in tunes[:2] for block in range(1, 11)
            })
            output.unlink()
            overlap_ordinal = ordinal_record("overlap-ordinal.root", 200, 0, 2)
            for changed, error in [
                (dict(ordinal, files=ordinal_files[1:]), "incomplete tune exposure"),
                (dict(ordinal, files=[*ordinal_files, overlap_ordinal]), "overlapping event ordinal"),
                (dict(ordinal, files=[*ordinal_files[1:], files[0]]), "invalid or duplicate event ordinal"),
                (dict(ordinal, expected_events_per_tune=11), "ordinal interval exceeds"),
                (dict(ordinal, block_rule="fixed"), "invalid or duplicate fixed source block"),
                (dict(ordinal, block_rule="unsupported"), "Unknown block_rule"),
            ]:
                with self.subTest(error=error):
                    result = run(changed)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn(error, result.stderr)
                    self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
