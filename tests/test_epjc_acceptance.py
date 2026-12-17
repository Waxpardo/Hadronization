import csv
import os
import shlex
import shutil
import subprocess
import tempfile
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


if __name__ == "__main__":
    unittest.main()
