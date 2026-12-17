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
COUNTER = Path(__file__).resolve().parents[1] / "pipeline/epjc/acceptance.cpp"


def make_fixture(path, first, tune, block, assignment=0, weight=1):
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
        tree("events", [event, ("weight", "d", "D"), ("a15_eta4", "i", "I")],
             [(first, weight, 8), (first + 1, 1, 0)])
        tree("heavy", [event, ("heavy_index", "i", "I"), ("pdg", "i", "I"),
                       ("status", "i", "I"), ("final", "B", "b"),
                       ("open", "B", "b"), ("eta", "d", "D")],
             [(first, 1, 421, 91, 1, 1, 4),
              (first, 2, -421, 81, 1, 1, 4),
              (first, 3, 521, 89, 1, 1, -4.1),
              (first, 4, -541, 89, 1, 1, -4),
              (first, 5, 443, 81, 1, 0, 0),
              (first, 6, 4122, 81, 0, 1, 0),
              (first, 7, -5122, 81, 1, 1, -5),
              (first, 8, 5122, 90, 1, 1, -5),
              (first, 9, -411, 89, 1, 1, 5),
              (first, 10, 421, 81, 1, 1, 0),
              (first, 11, 411, 80, 1, 1, 0)])


@unittest.skipUnless(ROOT and ROOT_CONFIG, "requires ROOT and PyROOT")
class AcceptanceTests(unittest.TestCase):
    def test_exact_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            scratch = Path(directory)
            executable = scratch / "acceptance"
            cflags = subprocess.check_output([ROOT_CONFIG, "--cflags"], text=True)
            libs = subprocess.check_output([ROOT_CONFIG, "--libs"], text=True)
            subprocess.run([os.environ.get("CXX", "c++"), *shlex.split(cflags),
                            "-Wall", "-Wextra", str(COUNTER), *shlex.split(libs),
                            "-o", str(executable)], check=True)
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
                    [sys.executable, "-m", "pipeline.epjc.scan", str(analyzed), str(output),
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
