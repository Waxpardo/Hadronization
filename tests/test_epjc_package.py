import gzip
import json
import tempfile
import unittest
from pathlib import Path

from pipeline.epjc.workflow import REQUIRED, SCHEMA, digest, inventory, verify


class TestPackage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'package'
        self.root.mkdir()
        for name in REQUIRED:
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b'fixture')
        with gzip.open(self.root/'balance.json.gz','wt') as f:
            json.dump({'mode':'full_flavour','source':{}},f)
        path = self.root/'manifest.json'
        path.write_text(json.dumps(dict(schema=SCHEMA,source={},files=inventory(self.root))))
        self.pin = digest(path)

    def test_relocated_package(self):
        moved = self.root.rename(self.root.parent/'another location')
        verify(moved,self.pin)
        with self.assertRaises(ValueError):
            verify(moved,'0'*64)

    def test_changed_table(self):
        (self.root/'tables/closure.csv').write_text('modified')
        with self.assertRaises(ValueError):
            verify(self.root,self.pin)

    def test_missing_plot(self):
        (self.root/'plots/integrated.pdf').unlink()
        with self.assertRaises(ValueError):
            verify(self.root,self.pin)

    def test_extra_symlink(self):
        (self.root/'alias').symlink_to('manifest.json')
        with self.assertRaises(ValueError):
            verify(self.root,self.pin)
