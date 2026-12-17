import contextlib
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import tempfile
import unittest

from pipeline.epjc.compare import comparison_rows, main
from pipeline.epjc.sample import analyse
from test_epjc_sample import sample


NAMES = ('variant-42', 'new-default')


def balance(exposures=(10,) * 10, names=NAMES):
    # Give each tune identically varying block values so that indexed pairing
    # would cancel the entire error. Independent samples must keep both errors.
    stream = sample(exposures, names)
    lines = stream.read().splitlines()
    for index, line in enumerate(lines[1:], 1):
        tune, block, profile, nch, trigger, associate, count = line.split('\t')
        if (trigger, associate) == ('421', '-421'):
            count = int(count) + int(block) * exposures[int(block) - 1]
            if tune == 'variant-42':
                count += 3 * exposures[int(block) - 1]
            lines[index] = '\t'.join((tune, block, profile, nch, trigger, associate, str(count)))
    return analyse(io.StringIO('\n'.join(lines)), list(reversed(names)), sum(exposures))


def total(rows, tune, kind, cls=0):
    return next(row for row in rows if row['kind'] == kind and row['tune'] == tune
                and row['class_id'] == cls and row['trigger_pdg'] == 421
                and row['observable'] == 'total')


class CompareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.balance = balance()

    def test_independent_errors_and_stable_order(self):
        rows = list(comparison_rows(self.balance, reference='new-default'))
        left = total(rows, 'variant-42', 'absolute')
        right = total(rows, 'new-default', 'absolute')
        delta = total(rows, 'variant-42', 'difference')
        self.assertAlmostEqual(delta['center'], 1)
        self.assertGreater(left['standard_error'], 0)
        self.assertAlmostEqual(delta['standard_error'],
                               math.sqrt(left['standard_error'] ** 2 + right['standard_error'] ** 2))
        self.assertEqual(delta['reference'], 'new-default')
        self.assertEqual({r['table'] for r in rows}, {'A', 'B', 'C', 'D', 'common'})
        correction = [r for r in rows if r['tune'] == 'new-default'
                      and r['class_id'] == 0 and r['sector'] == 'beauty'
                      and r['observable'] == 'C']
        self.assertEqual(len(correction), 1)
        conjugate = next(r for r in rows if r['observable'] == 'K_corrected'
                         and r['class_id'] == 0 and r['associate_pdg'] == 511)
        self.assertEqual(conjugate['meson_associate_pdg'], -511)
        reordered = dict(self.balance, tunes=dict(reversed(list(self.balance['tunes'].items()))))
        self.assertEqual(rows, list(comparison_rows(reordered, reference='new-default')))

    def test_unavailable_and_withheld_estimates_are_retained(self):
        uneven = balance((11,) + (10,) * 9)
        rows = list(comparison_rows(uneven, reference='new-default'))
        delta = total(rows, 'variant-42', 'difference')
        self.assertIsNotNone(delta['center'])
        self.assertIsNone(delta['standard_error'])
        self.assertEqual(delta['uncertainty_status'], 'WITHHELD_INPUT')
        for field in ('reasons', 'reference_reasons'):
            self.assertIn('UNEQUAL_OR_EMPTY_BLOCKS', delta[field])
        bad = next(r for r in rows if r['kind'] == 'difference' and r['center'] is None
                   and r['observable'] == 'K_raw')
        self.assertEqual(bad['center_status'], 'UNAVAILABLE_INPUT')
        self.assertEqual(bad['reference_center_status'], 'POOLED_DENOMINATOR_ZERO')

    def test_reference_free_and_invalid_domains(self):
        single = dict(self.balance, tunes={'variant-42': self.balance['tunes']['variant-42']})
        self.assertEqual({r['kind'] for r in comparison_rows(single)}, {'absolute'})
        with self.assertRaisesRegex(ValueError, 'reference tune'):
            list(comparison_rows(single, reference='missing'))
        tune = single['tunes']['variant-42']
        different_exposure = dict(tune, block_events=[11] + [10] * 9)
        with self.assertRaisesRegex(ValueError, 'event exposure differs'):
            list(comparison_rows(dict(single, tunes={'variant-42': different_exposure})))
        missing_species = dict(tune, partners=tune['partners'][1:])
        with self.assertRaisesRegex(ValueError, 'domain'):
            list(comparison_rows(dict(single, tunes={'variant-42': missing_species})))

    def test_cli_csv_and_pin(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'balance.json'
            dest = Path(temp) / 'comparison.csv'
            raw = json.dumps(self.balance, allow_nan=False).encode('utf-8')
            source.write_bytes(raw)
            pin = hashlib.sha256(raw).hexdigest()
            args = ['--balance', str(source), '--reference', 'variant-42', '--output', str(dest)]
            with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
                main([*args, '--sha256', '0' * 64])
            self.assertIn('balance digest mismatch', err.getvalue())
            self.assertFalse(dest.exists())
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main([*args, '--sha256', pin]), 0)
            with dest.open(newline='', encoding='utf-8') as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual({row['balance_sha256'] for row in rows}, {pin})
            difference = next(row for row in rows if row['kind'] == 'difference')
            self.assertEqual(difference['reference'], 'variant-42')
            self.assertEqual(difference['tune'], 'new-default')
            self.assertTrue(any(row['standard_error'] == '' for row in rows))
