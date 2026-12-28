"""Check heavy-hadron windows and activity choices through the study CLI."""
import contextlib
import csv
import io
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from pipeline.analyze import selection
from pipeline import study
from pipeline.plot import balance as workflow
from test_projections import ROOT, fixture, row


class SelectionValidation(unittest.TestCase):
    def test_reject_invalid_windows_before_scan(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(study, 'stage') as stage:
            dest = Path(tmp)/'result'
            for option in ('--trigger-eta=0', '--trigger-eta=nan', '--trigger-eta=-1',
                           '--associate-eta=-inf:2', '--associate-eta=4:4',
                           '--associate-eta=1:-1', '--associate-eta=1:2:3',
                           '--activity-eta=0', '--activity-eta=inf'):
                with self.subTest(option=option), contextlib.redirect_stderr(io.StringIO()) as err:
                    with self.assertRaises(SystemExit) as exc:
                        study.main(['run', '--analyzed', tmp, '--output', str(dest), option])
                    self.assertEqual(exc.exception.code, 2)
                    self.assertIn('argument '+option.split('=')[0], err.getvalue())
                    self.assertFalse(dest.exists())
            stage.assert_not_called()

    def test_reject_changed_axis_recipe(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            config = base/'config'
            config.mkdir()
            for name in selection.RECIPES:
                shutil.copyfile(workflow.ROOT/'config'/name, config/name)
            with patch('pipeline.files.ROOT', base):
                selection.check_recipes()
                path = config/'analysis.json'
                data = json.loads(path.read_bytes())
                data['axes']['eta'].update(low=-3., high=3.)
                path.write_text(json.dumps(data))
                with patch.object(study, 'stage') as stage, contextlib.redirect_stderr(io.StringIO()) as err:
                    with self.assertRaises(SystemExit) as exc:
                        study.main(['run', '--analyzed', str(config), '--output', str(base/'out')])
                    self.assertEqual(exc.exception.code, 2)
                    self.assertIn('analysis.json', err.getvalue())
                    stage.assert_not_called()


@unittest.skipUnless(ROOT and shutil.which('root-config'), 'needs ROOT and root-config')
class StudySelections(unittest.TestCase):
    def build(self, expected, *options):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        source, out = base/'analyzed', base/'study'
        source.mkdir()
        shard, manifest = source/'sample.root', base/'input.json'
        fixture(shard, extra_activity=True)
        manifest.write_text(json.dumps(dict(
            tunes=['base', 'other tune'], expected_events_per_tune=20, block_rule='event_ordinal',
            files=[dict(path=shard.name, sha256=workflow.digest(shard))])))
        cmd = [sys.executable, '-B', workflow.ROOT/'hadronization', 'study', 'run',
               '--analyzed', source, '--manifest', manifest, '--sha256', workflow.digest(manifest),
               '--reference', 'base', '--output', out, *options]
        proc = subprocess.run(cmd, cwd=base, capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        record = study.verify(out, proc.stdout.split()[-1])
        balance = json.loads((out/'balance-0.json').read_bytes())
        projections = json.loads((out/'projections.json').read_bytes())
        for doc in (record, balance, projections):
            self.assertEqual(doc['selection'], expected)
        self.assertEqual(balance['activity'], selection.selection(record).field)
        self.assertEqual(record['counts_sha256'], balance['counts_sha256'])
        self.assertEqual(record['projection_counts_sha256'], projections['projections_sha256'])
        for tune, data in balance['tunes'].items():
            self.assertEqual(data['thresholds'], projections['tunes'][tune]['thresholds'])
        return out, balance['tunes'], projections['tunes']

    def check_pairs(self, data, trigger, associate, triple, cls=0):
        partner = row(data['partners'], trigger_pdg=trigger, associate_pdg=associate, class_id=cls)
        self.assertEqual(partner['blocks_os_ss_trigger'], [triple]*10)

    def test_unrestricted_with_central_activity(self):
        out, balances, projections = self.build(
            dict(trigger_eta='all', associate_eta='all', activity_eta=1),
            '--trigger-eta', 'all', '--associate-eta', 'all', '--activity-eta', '1')
        # Each block has a dense event and a lone D0. Both have zero central activity.
        base = balances['base']
        self.assertEqual(base['thresholds'], [[0]*10]*11)
        self.assertEqual(base['class_events'], [20]+[0]*10+[20])
        self.check_pairs(base, 421, -421, [1, 0, 2])
        self.check_pairs(base, 421, -4122, [2, 0, 2], cls=11)
        self.check_pairs(base, 521, -521, [2, 2, 2])
        self.check_pairs(balances['other tune'], 421, -4122, [2, 1, 2])
        self.check_pairs(balances['other tune'], 521, -521, [6, 2, 2])
        data = projections['base']
        # The two anti-Lambdas at η=0 and 4.1 share one spectrum denominator.
        eta = [p for p in data['spectra'] if p['pdg'] == -4122 and p['axis'] == 'eta']
        self.assertEqual([p['bin'] for p in eta], list(range(102)))
        self.assertEqual({p['denominator'] for p in eta}, {20})
        self.assertEqual({p['bin']: p['center'] for p in eta if p['numerator']}, {50: .5, 101: .5})
        for axis in ('eta', 'pt', 'phi'):
            self.assertAlmostEqual(sum(p['center'] for p in data['spectra']
                                       if p['pdg'] == -4122 and p['axis'] == axis), 1.)
        net = row(data['correlations'], trigger=421, os_associate=-421,
                  component='OS_MINUS_SS', bin=0)
        self.assertEqual((net['numerator'], net['denominator']), (10, 20))
        self.assertAlmostEqual(net['center']*(2*math.pi/100), .5)
        ratio = row(data['baryon_meson'], trigger=421, os_baryon=-4122, class_id=11)
        self.assertEqual((ratio['numerator'], ratio['denominator'], ratio['center']), (20, 10, 2.))
        with (out/'projection-comparisons.csv').open() as stream:
            contrast = row(csv.DictReader(stream), table='baryon_meson', trigger='421',
                           os_baryon='-4122', class_id='11')
        self.assertEqual((contrast['acceptance'], contrast['activity_estimator']),
                         ('both_unlimited', 'a15_eta1'))
        self.assertEqual((contrast['tune'], contrast['reference']), ('other tune', 'base'))
        self.assertEqual([contrast[field] for field in ('nch_min', 'nch_max', 'reference_nch_min',
                                                        'reference_nch_max')], ['0']*4)
        self.assertEqual(contrast['projection_counts_sha256'],
                         json.loads((out/'manifest.json').read_bytes())['projection_counts_sha256'])
        # The other tune adds one SS Lambda and one OS D0bar per dense event.
        self.assertEqual((float(contrast['difference']), float(contrast['ratio'])), (-1.5, .25))

    def test_inclusive_activity_reorders_events_and_rebuilds_pairs(self):
        out, balances, projections = self.build(
            dict(trigger_eta='all', associate_eta='all', activity_eta='all'),
            '--trigger-eta=all', '--associate-eta=all', '--activity-eta=all', '--no-csv',
            '--fixed-nch', *map(str, range(10)))
        self.assertFalse(list(out.glob('*.csv')))
        manifest = out/'manifest.json'
        self.assertFalse(json.loads(manifest.read_bytes())['include_csv'])
        contrast = out.parent/'deferred.csv'
        study.main(['contrasts', str(out), '--sha256', study.digest(manifest),
                    '--reference', 'base', '--output', str(contrast)])
        with contrast.open() as stream:
            self.assertEqual(next(csv.DictReader(stream))['reference'], 'base')
        # The formerly low-activity, lone D0 events move above the dense ones.
        self.check_pairs(balances['base'], 421, -4122, [2, 0, 1], cls=4)
        self.check_pairs(balances['base'], 421, -4122, [0, 0, 1], cls=2)
        data = projections['base']
        self.assertEqual(row(data['multiplicity'], activity='a15_all', bin=9)['center'], .5)
        self.assertEqual(row(data['baryon_meson'], trigger=421, os_baryon=-4122,
                             class_id=4)['center'], 2.)

    def test_activity_specific_to_audited_interval(self):
        out, balances, projections = self.build(
            dict(trigger_eta='-4.0:4.0', associate_eta='-4.0:4.0', activity_eta='-3.0:1.2'),
            '--activity-eta=-3:1.2', '--fixed-nch', *map(str, range(10)))
        self.check_pairs(balances['base'], 421, -4122, [1, 0, 1], cls=9)
        self.assertEqual(row(projections['base']['multiplicity'],
                             activity='a15_custom', bin=2)['center'], .5)
        with (out/'balance-0.csv').open() as stream:
            self.assertEqual(next(csv.DictReader(stream))['activity'], 'a15_custom[-3.0:1.2]')

    def test_asymmetric_closed_intervals_and_profile_releases(self):
        out, balances, projections = self.build(
            dict(trigger_eta='3.9:4.0', associate_eta='-4.0:-3.0', activity_eta=4),
            '--trigger-eta=3.9:4', '--associate-eta=-4:-3', '--profiles', '0', '1', '2',
            '--fixed-nch', *map(str, range(10)))
        # The D0 at +4 and D0bar at -4 both lie exactly on the requested endpoints.
        base = balances['base']
        self.assertEqual(base['thresholds'], [list(reversed(range(10)))]*11)
        self.assertEqual(base['class_events'], [20]+[0]*5+[10, 0, 0, 0, 10, 0])
        self.check_pairs(base, 421, -421, [1, 0, 1], cls=6)
        self.check_pairs(base, 421, -421, [0, 0, 1], cls=10)
        self.check_pairs(base, 421, -4122, [0, 0, 2])
        self.check_pairs(base, 521, -521, [0, 0, 0])
        data = projections['base']
        self.assertFalse(any(p['axis'] == 'eta' and p['bin'] >= 100 for p in data['spectra']))
        ratio = row(data['baryon_meson'], trigger=421, os_baryon=-4122, class_id=6)
        self.assertEqual((ratio['numerator'], ratio['denominator']), (0, 10))
        for profile, trigger, beauty in [(1, '3.9:4.0', [0, 0, 0]), (2, 'all', [2, 2, 2])]:
            doc = json.loads((out/f'balance-{profile}.json').read_bytes())
            self.assertEqual(doc['selection'], dict(trigger_eta=trigger, associate_eta='all',
                                                    activity_eta=4))
            self.check_pairs(doc['tunes']['base'], 421, -4122, [2, 0, 2])
            self.check_pairs(doc['tunes']['base'], 521, -521, beauty)
