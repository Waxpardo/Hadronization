import contextlib
import io
import json
import os
import shlex
import subprocess
from argparse import Namespace
from array import array
from pathlib import Path
import shutil
import tempfile
import unittest

from pipeline.analyze import intake
from pipeline.analyze import scan
from pipeline.plot.balance import digest

try:
    import ROOT
except ImportError:
    ROOT = None


def fixture(path, tune, tune_id, *, campaign=1, encoded_campaign=None, logical=0, seed=None,
            central_mult=3, selected=1, is_open=1, index=6, status=81, final=1,
            audit_events=None, audit=None, all_counts=None, charged=None):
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

    for name, value in [('complete', 1), ('logical_id', logical), ('attempt', 0), ('campaign_ordinal', campaign)]:
        scalar(meta, name, 'i', 'I', value)
    if seed is not None:
        scalar(meta, 'seed', 'i', 'I', seed)
    for name in ('successful_events', 'tree_entries'):
        scalar(meta, name, 'Q', 'l', 3)
    if audit_events is not None:
        scalar(meta, 'multiplicity_audit_events', 'Q', 'l', audit_events)
    meta.Fill()
    tree = ROOT.TTree('tree', '')
    event = scalar(tree, 'event_id', 'Q', 'l', 0)
    scalar(tree, 'event_weight', 'd', 'D', 1.)
    for suffix in ('eta10', 'eta40'):
        scalar(tree, 'multiplicity_primary_charged_' + suffix + '_v1', 'i', 'I',
               central_mult if suffix == 'eta10' else 3)
    for name, val in [('Index', index), ('Pdg', 411), ('Status', status), ('IsFinal', final), ('Open', is_open),
                      ('IsMeson', 1), ('IsBaryon', 0),
                      ('Charge3', 3), ('Central', selected), ('Eta', -1.25), ('Phi', 2.25), ('Pt', 3.)]:
        obj = ROOT.std.vector('int' if isinstance(val, int) else 'double')()
        obj.push_back(val)
        keep.append(obj)
        tree.Branch('heavy' + name, obj)
    if charged is not None:
        activity = ROOT.std.vector('double')()
        for x in charged:
            activity.push_back(x)
        tree.Branch('activityChargedEtaV1', activity)
    vectors = []
    for name, values in (audit or {}).items():
        obj = ROOT.std.vector('double' if name in ('Pt', 'Eta') else 'int')()
        for value in values:
            obj.push_back(value)
        vectors.append(obj)
        tree.Branch('multAudit' + name, obj)
    for i in range(3):
        if i == audit_events:
            for obj in vectors:
                obj.clear()
        event[0] = (encoded_campaign << 48) + (tune_id << 46) + (logical << 32) + i
        tree.Fill()
    if all_counts is not None:
        name = 'multiplicity_primary_charged_all_v1'
        fmt, leaf = ('d', 'D') if isinstance(all_counts[0], float) else ('i', 'I')
        count = scalar(tree, name, fmt, leaf, 0)
        for value in all_counts:
            count[0] = value
            tree.GetBranch(name).Fill()
    output.Write()
    output.Close()


def audit_rows():
    # Five light particles qualify. Exclude the heavy hadron and the light
    # particle exactly on the pT threshold.
    return dict(ParticleIndex=list(range(1, 8)), Pdg=[211, -211, 321, -321, 11, 411, -11],
                Status=[81]*7, IsHeavy=[0, 0, 0, 0, 0, 1, 0],
                Pt=[.2, .2, 1., 1., .16, 3., .15], Eta=[1., -2.25, 4., -5.125, 9.5, -1.25, -4.])


@unittest.skipUnless(ROOT and shutil.which('root-config'), 'needs ROOT and root-config')
class IntakeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build = tempfile.TemporaryDirectory()
        cls.addClassCleanup(build.cleanup)
        cls.binary = Path(build.name)/'convert'
        flags = shlex.split(subprocess.check_output(['root-config', '--cflags', '--libs'], text=True))
        subprocess.run([os.environ.get('CXX', 'c++'), str(Path(intake.__file__).with_suffix('.cpp')),
                        *flags, '-o', str(cls.binary)], check=True)

    def test_subset_through_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            raw, out = base/'raw', base/'out'
            raw.mkdir()
            tunes = ['arbitrary A', 'arbitrary B']
            files = []
            for i, tune in enumerate(tunes):
                path = raw/f'{i}.root'
                fixture(path, tune, 2-i, status=91 if i else -81, final=i, seed=1+i)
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

    def test_repeated_seed_with_distinct_event_ids(self):
        for tunes in (['A'], ['A', 'B']):
            with self.subTest(tunes=tunes), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                raw = base/'raw'
                raw.mkdir()
                files = []
                for i, tune in enumerate(['A', tunes[-1]]):
                    path = raw/f'{i}.root'
                    fixture(path, tune, tunes.index(tune), logical=i, seed=42)
                    files.append(dict(tune=tune, events=3, path=path.name, sha256=digest(path)))
                manifest = base/'manifest.json'
                manifest.write_text(json.dumps(dict(tunes=tunes, files=files)))
                args = Namespace(raw=raw, output=base/'out', manifest=manifest,
                                 manifest_sha=digest(manifest), events_per_tune=None)
                with self.assertRaisesRegex(ValueError, 'Repeated raw seed 42'):
                    intake.convert(args)
                self.assertFalse(args.output.exists())

    def test_invalid_raw_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cases = [(dict(encoded_campaign=2), 'event ID'), (dict(tune_id=1), 'event ID'),
                     (dict(seed=0), 'invalid raw seed'), (dict(seed=900000001), 'invalid raw seed'),
                     (dict(central_mult=5), 'multiplicity'), (dict(selected=0), 'registry'),
                     (dict(is_open=0), 'registry'), (dict(index=-1), 'invalid heavy row'),
                     (dict(status=-81), 'final flag'), (dict(status=0), 'final flag'),
                     (dict(final=0), 'final flag'), (dict(final=2), 'final flag')]
            for i, (params, message) in enumerate(cases):
                with self.subTest(params=params):
                    path = base/f'raw-{i}.root'
                    fixture(path, 'a', **dict({'tune_id': 0}, **params))
                    proc = subprocess.run([self.binary, path, base/f'out-{i}.root', 'a', '3', '2',
                                           '0', '1', '0', '0'], capture_output=True, text=True)
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertIn(message, proc.stderr)

    def test_charged_eta_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            path = base/'charged.root'
            fixture(path, 'a', 0, central_mult=1, charged=[-5., -4., 1., 4., 6.],
                    all_counts=[5]*3)
            for name, options, value in [('a15_eta4', [], 3), ('a15_all', ['all'], 5),
                                         ('a15_custom', ['-5', '-4'], 2)]:
                out = base/(name+'.root')
                subprocess.run([self.binary, path, out, 'a', '3', '3', '0', '1', '0', '0',
                                *options], capture_output=True, check=True)
                with ROOT.TFile.Open(str(out)) as f:
                    self.assertEqual([(e.a15_eta1, e.a15_eta4, getattr(e, name))
                                      for e in f.Get('events')], [(1, 3, value)]*3)

    def test_optional_activity_sources_and_signed_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            raw = base/'raw'
            raw.mkdir()
            files = []
            for i, params in enumerate([dict(audit_events=2, audit=audit_rows(), central_mult=1),
                                        dict(all_counts=[4, 8, 9])]):
                path = raw/f'{i}.root'
                fixture(path, str(i), i, **params)
                files.append(dict(tune=str(i), events=3, path=path.name, sha256=digest(path)))
            manifest = base/'raw.json'

            def run(mode, n):
                out = base/f'study-{n}'
                manifest.write_text(json.dumps(dict(tunes=[str(i) for i in range(n)], files=files[:n])))
                with contextlib.redirect_stdout(io.StringIO()):
                    intake.main(['--raw', str(raw), '--manifest', str(manifest),
                                 '--manifest-sha', digest(manifest), '--events-per-tune', '2',
                                 '--activity-eta='+mode, '--output', str(out)])
                doc = json.loads((out/'manifest.json').read_bytes())
                self.assertEqual(doc['activity_eta'], mode)
                return out, doc['files']

            out, shards = run('all', 2)
            self.assertEqual([s['activity_source'] for s in shards],
                             ['multAudit', 'multiplicity_primary_charged_all_v1'])
            for shard, expected in zip(shards, ([5, 5], [4, 8])):
                with ROOT.TFile.Open(str(out/shard['path'])) as f:
                    events = f.Get('events')
                    self.assertEqual(events.GetLeaf('a15_all').GetTypeName(), 'Int_t')
                    self.assertEqual([e.a15_all for e in events], expected)
                    self.assertFalse(events.GetBranch('a15_custom'))
            out, shards = run('-5.125:-2.25', 1)
            with ROOT.TFile.Open(str(out/shards[0]['path'])) as f:
                self.assertEqual(f.Get('a15_custom_eta_low').GetVal(), -5.125)
                self.assertEqual(f.Get('a15_custom_eta_high').GetVal(), -2.25)
                self.assertEqual([(e.a15_custom, e.a15_eta1, e.a15_eta4)
                                  for e in f.Get('events')], [(2, 1, 3)] * 2)

    def test_audit_heavy_flags_beyond_eta4(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for pdg, flag in [(411, 0), (-5132, 0), (211, 1)]:
                audit = audit_rows()
                audit['Pdg'][4], audit['IsHeavy'][4], audit['Eta'][4] = pdg, flag, 5.
                path = base/f'{pdg}.root'
                fixture(path, 'a', 0, central_mult=1, audit_events=2, audit=audit)
                for bounds in (['all'], ['4', '6']):
                    with self.subTest(pdg=pdg, bounds=bounds):
                        out = base/f'out-{pdg}-{bounds[0]}.root'
                        proc = subprocess.run([self.binary, path, out, 'a', '3', '2', '0',
                                               '1', '0', '0', *bounds], text=True, capture_output=True)
                        self.assertNotEqual(proc.returncode, 0)
                        self.assertIn('heavy flag disagrees with PDG', proc.stderr)

    def test_incomplete_or_inconsistent_activity(self):
        audit = audit_rows()
        valid = dict(audit_events=2, audit=audit, central_mult=1)
        cases = [
            ({}, 'multiplicity_audit_events'),
            (dict(audit_events=2), 'audit branch'),
            (dict(valid, audit_events=1), 'audit does not cover'),
            (dict(valid, audit_events=4), 'audit does not cover'),
            (dict(valid, central_mult=2), 'disagrees'),
            (dict(valid, audit=dict(audit, Eta=[1., -2.25, 4.01, -5.125, 9.5, -1.25, -4.])), 'disagrees'),
            (dict(valid, audit=dict(audit, Pt=audit['Pt'][:-1])), 'lengths differ'),
            (dict(charged=[1, 2, 3]), 'incomplete all-eta'),
            (dict(charged=[1, 2, 3], all_counts=[4]*3), 'charged eta length'),
            (dict(charged=[1, 2, 3], all_counts=[3]*3), 'disagrees with finite counts'),
            (dict(charged=[1, 2, float('nan')], all_counts=[3]*3), 'invalid charged eta'),
            (dict(all_counts=[6, 7]), 'incomplete or incompatible'),
            (dict(all_counts=[6., 7., 8.]), 'incomplete or incompatible'),
            (dict(valid, all_counts=[5, 2, 5]), 'below eta4'),
        ]
        for key, value in [('ParticleIndex', 1), ('Pdg', 0), ('Status', 0), ('IsHeavy', 2),
                           ('Pt', -1.), ('Pt', float('nan')), ('Eta', float('inf'))]:
            damaged = audit_rows()
            damaged[key][1] = value
            cases.append((dict(valid, audit=damaged), 'invalid multiplicity audit particle'))
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for i, (params, message) in enumerate(cases):
                with self.subTest(params=params):
                    path = base/f'{i}.root'
                    fixture(path, 'a', 0, **params)
                    cmd = [self.binary, path, base/f'out-{i}.root', 'a', '3', '2', '0', '1', '0', '0']
                    proc = subprocess.run([*cmd, 'all'], text=True, capture_output=True)
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertIn(message, proc.stderr)
            # Stored all-eta totals alone cannot recover signed intervals.
            raw = base/'stored.root'
            fixture(raw, 'a', 0, all_counts=[7, 7, 7])
            proc = subprocess.run([self.binary, raw, base/'custom.root', 'a', '3', '2', '0',
                                   '1', '0', '0', '-2', '3'], text=True, capture_output=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn('multiplicity_audit_events', proc.stderr)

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
