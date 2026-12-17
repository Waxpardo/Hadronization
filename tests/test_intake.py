import contextlib
import io
import json
import os
import shlex
import subprocess
from array import array
from pathlib import Path
import shutil
import tempfile
import unittest

from pipeline.analyze import intake
from pipeline.epjc import scan
from pipeline.epjc.workflow import digest

try:
    import ROOT
except ImportError:
    ROOT = None


def fixture(path, tune, tune_id, *, campaign=1, encoded_campaign=None,
            central_mult=3, selected=1, is_open=1, index=6):
    if encoded_campaign is None:
        encoded_campaign = campaign
    output = ROOT.TFile(str(path), 'CREATE')
    meta = ROOT.TTree('job_metadata', '')
    keep = []
    for name, value in [('campaign', 'TEST'), ('tune', tune), ('raw_schema', 'hf_primary_ground_raw_v7')]:
        obj = ROOT.std.string(value)
        keep.append(obj)
        meta.Branch(name, obj)

    def scalar(tree, name, fmt, leaf, value):
        obj = array(fmt, [value])
        keep.append(obj)
        tree.Branch(name, obj, name + '/' + leaf)
        return obj

    for name, value in [('complete', 1), ('logical_id', 0), ('attempt', 0), ('campaign_ordinal', campaign)]:
        scalar(meta, name, 'i', 'I', value)
    for name in ('successful_events', 'tree_entries'):
        scalar(meta, name, 'Q', 'l', 3)
    meta.Fill()
    tree = ROOT.TTree('tree', '')
    event = scalar(tree, 'event_id', 'Q', 'l', 0)
    scalar(tree, 'event_weight', 'd', 'D', 1.)
    for suffix in ('eta10', 'eta40'):
        scalar(tree, 'multiplicity_primary_charged_' + suffix + '_v1', 'i', 'I',
               central_mult if suffix == 'eta10' else 3)
    for name, val in [('Index', index), ('Pdg', 411), ('Status', 81), ('IsFinal', 1), ('Open', is_open),
                      ('IsMeson', 1), ('IsBaryon', 0),
                      ('Charge3', 3), ('Central', selected), ('Eta', -1.25), ('Phi', 2.25), ('Pt', 3.)]:
        obj = ROOT.std.vector('int' if isinstance(val, int) else 'double')()
        obj.push_back(val)
        keep.append(obj)
        tree.Branch('heavy' + name, obj)
    for i in range(3):
        event[0] = (encoded_campaign << 48) + (tune_id << 46) + i
        tree.Fill()
    output.Write()
    output.Close()


@unittest.skipUnless(ROOT and shutil.which('root-config'), 'needs ROOT and root-config')
class IntakeTests(unittest.TestCase):
    def test_subset_through_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            raw, out = base/'raw', base/'out'
            raw.mkdir()
            tunes = ['arbitrary A', 'arbitrary B']
            files = []
            for i, tune in enumerate(tunes):
                path = raw/f'{i}.root'
                fixture(path, tune, 2-i)
                files.append(dict(tune=tune, tune_ordinal=2-i, events=3, path=path.name, sha256=digest(path)))
            manifest = base/'inputs.json'
            manifest.write_text(json.dumps(dict(tunes=tunes, files=files)))
            with contextlib.redirect_stdout(io.StringIO()):
                intake.main(['--raw', str(raw), '--output', str(out), '--manifest', str(manifest),
                             '--manifest-sha', digest(manifest), '--events-per-tune', '2'])
                analyzed = out/'manifest.json'
                scan.main([str(out), str(base/'counts.tsv'), '--manifest', str(analyzed),
                           '--manifest-sha', digest(analyzed), '--projections', str(base/'projections.tsv')])
            doc = json.loads(analyzed.read_text())
            self.assertEqual(doc['expected_events_per_tune'], 2)
            self.assertEqual(doc['block_rule'], 'event_ordinal')
            with ROOT.TFile.Open(str(out/doc['files'][1]['path'])) as shard:
                self.assertEqual(shard.Get('events').GetEntries(), 2)
                rows = [(h.charge3, h.pt, h.phi, h.eta) for h in shard.Get('heavy')]
                self.assertEqual(rows, [(3, 3., 2.25, -1.25)] * 2)

    def test_invalid_raw_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            binary = base/'convert'
            flags = shlex.split(subprocess.check_output(['root-config', '--cflags', '--libs'], text=True))
            subprocess.run([os.environ.get('CXX', 'c++'), str(Path(intake.__file__).with_suffix('.cpp')),
                            *flags, '-o', str(binary)], check=True)
            cases = [(dict(encoded_campaign=2), 'event ID'), (dict(tune_id=1), 'event ID'),
                     (dict(central_mult=5), 'multiplicity'), (dict(selected=0), 'registry'),
                     (dict(is_open=0), 'registry'), (dict(index=-1), 'invalid heavy row')]
            for i, (params, message) in enumerate(cases):
                with self.subTest(params=params):
                    path = base/f'raw-{i}.root'
                    fixture(path, 'a', **dict({'tune_id': 0}, **params))
                    proc = subprocess.run([binary, path, base/f'out-{i}.root', 'a', '3', '2',
                                           '0', '1', '0', '0'], capture_output=True, text=True)
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertIn(message, proc.stderr)

    def test_campaign_metadata_consistency(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            raw = base/'raw'
            raw.mkdir()
            rows = []
            tunes = ['A', 'B']
            for i, tune in enumerate(tunes):
                path = raw/f'{i}.root'
                fixture(path, tune, i, campaign=i+1)
                rows.append(dict(tune=tune, events=3, path=path.name, sha256=digest(path)))
            manifest = base/'manifest.json'
            manifest.write_text(json.dumps(dict(tunes=tunes, files=rows)))
            from argparse import Namespace
            args = Namespace(raw=raw, output=base/'out', manifest=manifest,
                             manifest_sha=digest(manifest), events_per_tune=None)
            with self.assertRaisesRegex(ValueError, 'campaign name and ordinal'):
                intake.convert(args)
            self.assertFalse(args.output.exists())

    def test_fixed_assignments_and_unequal_exposure(self):
        rows = [dict(path=t, sha256=t*64, tune=t, events=n, block=i)
                for i, (t, n) in enumerate([('a', 5), ('b', 7)], start=1)]
        doc = dict(tunes=['a', 'b'], files=rows)
        with self.assertRaisesRegex(ValueError, 'equal'):
            intake.plan(doc, Path('/tmp'), None)
        _, count, fixed, selected = intake.plan(doc, Path('/tmp'), 3)
        self.assertTrue(fixed)
        self.assertEqual(count, 3)
        self.assertEqual([f['block'] for _, f, _ in selected], [1, 2])

    def test_duplicate_pin(self):
        row = dict(path='a', sha256='a'*64, tune='x', events=2)
        with self.assertRaisesRegex(ValueError, 'duplicated'):
            intake.plan(dict(tunes=['x'], files=[row, dict(row, path='b')]), Path('/tmp'), 1)
