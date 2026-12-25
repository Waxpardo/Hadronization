import contextlib
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pipeline.reduce.balance.compare import comparison_rows, main, write_csv
from pipeline.reduce.balance.observables import class_bounds
from pipeline.reduce.balance.sample import HEADER, analyse
from test_balance_sample import sample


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

    def test_study_metrics_are_explicit_and_complete(self):
        from pipeline.reduce.balance import observables
        from pipeline.plot import study_views
        extra = observables.GroupMetric('A', 'balancing.future', 'all', 'future')
        tune = NAMES[0]
        source = self.balance['tunes'][tune]
        def views(document):
            return {slug: panels for slug, title, panels in study_views.balance_views(document, tune)}
        recipe = ('future', 'Future', 'future', 'Future metric', None)
        with patch.dict(observables.GROUPS, future=extra), \
                patch.object(study_views, 'METRICS', (*study_views.METRICS, recipe)):
            self.assertNotIn('future', views(self.balance))
            rows = [dict(row, future=row['total']) for row in source['observables']]
            study = dict(self.balance, tunes={tune: dict(source, observables=rows)})
            self.assertNotIn('future', views(study))
            extended = dict(study, additional_group_metrics=['future'])
            selected = views(extended)
            self.assertEqual(selected['future'][0].points, selected['a-full-balance'][0].points)
            for names in (['future', 'future'], ['unknown'], ['total']):
                with self.assertRaisesRegex(ValueError, 'additional group metric'):
                    views(dict(study, additional_group_metrics=names))
            del rows[-1]['future']
            with self.assertRaisesRegex(ValueError, 'missing group metric future'):
                views(extended)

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

    def test_excited_and_conjugate_channels(self):
        from pipeline.plot.study_views import channel_groups
        from pipeline.reduce.balance.observables import hadron_kind

        for sign in (1, -1):
            mesons = [sign * 421, sign * 10421]
            baryons = [sign * 4122]
            channels = mesons + baryons
            self.assertEqual([hadron_kind(p) for p in channels], ['meson', 'meson', 'baryon'])
            self.assertEqual(dict(channel_groups(channels)), dict(mesons=mesons, baryons=baryons))

    def test_empty_subsets_and_cancelling_pairs(self):
        # Only non-displayed mesons occur. The -415 channel has OS == SS.
        counts = ['\t'.join(HEADER)]
        for block in range(1, 11):
            for t, p, n in ((0, 0, 10), (421, 0, 10), (421, -10421, 10),
                            (421, -415, 3), (421, 415, 3)):
                counts.append(f'only\t{block}\t0\t1\t{t}\t{p}\t{n}')
        data = analyse(io.StringIO('\n'.join(counts)), ['only'], 100)
        rows = {(r['observable'], r['associate_pdg']): r for r in comparison_rows(data)
                if r['class_id'] == 0 and r['trigger_pdg'] == 421}
        self.assertEqual(rows['meson_fraction', None]['center'], 1)
        for field in ('total', 'epsilon', 'meson_fraction', 'charge_weighted_sum'):
            self.assertEqual(rows[field, None]['support_status'], 'POPULATED')
        for field in ('baryon_fraction', 'displayed_sum', 'displayed_fraction'):
            point = rows[field, None]
            self.assertEqual(point['support_status'], 'ZERO_SUPPORT')
            self.assertEqual(point['uncertainty_status'], 'WITHHELD_ZERO_SUPPORT')
            self.assertIsNone(point['standard_error'])
        for field in ('yield', 'fraction'):
            point = rows[field, -415]
            self.assertEqual(point['support_status'], 'POPULATED')
            self.assertEqual((point['center'], point['standard_error']), (0, 0))

    def test_pooled_tied_and_tune_local_class_bounds(self):
        edges = (15, 12, 12, 11, 8, 7, 5, 4, 3, 1)
        self.assertEqual(class_bounds(edges, 0), (0, None))
        self.assertEqual(class_bounds(edges, 1), (16, None))
        self.assertEqual(class_bounds(edges, 3), (13, 12))  # empty
        self.assertEqual(class_bounds(edges, 4), (12, 12))
        self.assertEqual(class_bounds(edges, 11), (0, 1))
        tunes = dict(self.balance['tunes'])
        left, ref = NAMES
        shifted = [tuple(n + 5 for n in cuts) for cuts in tunes[left]['thresholds']]
        tunes[left] = dict(tunes[left], thresholds=shifted)
        rows = comparison_rows(dict(self.balance, tunes=tunes), reference=ref)
        delta = total(rows, left, 'difference', cls=2)
        self.assertEqual(delta['nch_min'], delta['reference_nch_min'] + 5)
        self.assertEqual(delta['nch_max'], delta['reference_nch_max'] + 5)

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

    def test_legacy_ratio_support_and_reference_are_recovered_from_pairs(self):
        # The Lambda_c channel for -4122 is empty in this sample. Simulate
        # an archived comparison that stored no support metadata and SE zero.
        old = self.balance['tunes']['new-default']
        index, row = next((i, r) for i, r in enumerate(old['comparisons'])
                          if r['class_id'] == 0 and r['baryon_associate_pdg'] == -4122)
        archived = {key: value for key, value in row.items() if not key.endswith('support_status')}
        for field in ('K_raw', 'K_corrected', 'K_raw_over_C'):
            archived[field] = dict(archived[field], standard_error=0., variance=0., reasons=[],
                                   uncertainty_status='AVAILABLE_ZERO_DISPERSION')
        comparisons = list(old['comparisons'])
        comparisons[index] = archived
        tunes = dict(self.balance['tunes'])
        tunes['new-default'] = dict(old, comparisons=comparisons)
        rows = [r for r in comparison_rows(dict(self.balance, tunes=tunes), reference='new-default')
                if r['class_id'] == 0 and r['associate_pdg'] == -4122 and r['table'] == 'D']
        self.assertEqual(len(rows), 9)
        for estimate in rows:
            self.assertEqual(estimate['numerator_support_status'], 'ZERO_SUPPORT')
            self.assertEqual(estimate['denominator_support_status'], 'POPULATED')
            self.assertIsNone(estimate['standard_error'])
            if estimate['kind'] == 'absolute':
                self.assertEqual(estimate['uncertainty_status'], 'WITHHELD_ZERO_SUPPORT')
                self.assertEqual(estimate['jackknife_standard_error'], 0.)
            else:
                self.assertEqual(estimate['reference_numerator_support_status'], 'ZERO_SUPPORT')
                self.assertEqual(estimate['reference_denominator_support_status'], 'POPULATED')
                self.assertEqual(estimate['reference_uncertainty_status'], 'WITHHELD_ZERO_SUPPORT')
        comparisons[index] = dict(archived, numerator_support_status='POPULATED')
        with self.assertRaisesRegex(ValueError, 'inconsistent ratio support'):
            list(comparison_rows(dict(self.balance, tunes=tunes)))

    def test_archived_inconsistent_precision_withholds_both_errors(self):
        tune = self.balance['tunes']['variant-42']
        comparisons = list(tune['comparisons'])
        index, row = next((i, r) for i, r in enumerate(comparisons)
                          if r['class_id'] == 0 and r['baryon_associate_pdg'] == -421)
        self.assertIsNotNone(row['K_raw_over_C']['standard_error'])
        direct = dict(row['K_corrected'], standard_error=None, variance=None,
                      uncertainty_status='WITHHELD_DENOMINATOR', reasons=['LEAVE_DENOMINATOR_SIGN_CHANGE'])
        comparisons[index] = dict(row, K_corrected=direct)
        saved = dict(self.balance, tunes={'variant-42': dict(tune, comparisons=comparisons)})
        estimates = [r for r in comparison_rows(saved)
                     if r['class_id'] == 0 and r['associate_pdg'] == -421
                     and r['observable'] in ('K_corrected', 'K_raw_over_C')]
        self.assertEqual(len(estimates), 2)
        for estimate in estimates:
            self.assertIsNone(estimate['standard_error'])
            self.assertEqual(estimate['uncertainty_status'], 'WITHHELD_DENOMINATOR')
            self.assertIn('LEAVE_DENOMINATOR_SIGN_CHANGE', estimate['reasons'])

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
            direct = Path(temp) / 'direct.csv'
            write_csv(self.balance, pin, direct, 'variant-42')
            self.assertEqual(dest.read_bytes(), direct.read_bytes())
            with self.assertRaisesRegex(ValueError, 'new output'):
                write_csv(self.balance, pin, direct)
            self.assertEqual(dest.read_bytes(), direct.read_bytes())
            failed = Path(temp) / 'failed.csv'
            with self.assertRaisesRegex(ValueError, 'reference tune'):
                write_csv(self.balance, pin, failed, 'missing')
            self.assertFalse(failed.exists())
            with dest.open(newline='', encoding='utf-8') as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual({row['balance_sha256'] for row in rows}, {pin})
            difference = next(row for row in rows if row['kind'] == 'difference')
            self.assertEqual(difference['reference'], 'variant-42')
            self.assertEqual(difference['tune'], 'new-default')
            self.assertTrue(any(row['standard_error'] == '' for row in rows))
            absent = next(row for row in rows if row['observable'] == 'K_corrected'
                          and row['class_id'] == '0' and row['associate_pdg'] == '-4122'
                          and row['kind'] == 'absolute')
            self.assertEqual(absent['numerator_support_status'], 'ZERO_SUPPORT')
            self.assertEqual(absent['denominator_support_status'], 'POPULATED')
            self.assertEqual(absent['standard_error'], '')
            self.assertEqual(float(absent['jackknife_standard_error']), 0.)
