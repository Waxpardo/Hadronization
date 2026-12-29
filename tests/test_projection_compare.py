"""Independent-ensemble deletion statistics and support alignment."""
import copy
import csv
import math
from pathlib import Path
import statistics
import tempfile
import unittest

from pipeline.reduce.balance import projection_compare as comparison
from pipeline.reduce.balance import projections
from pipeline.reduce.balance.estimator import Series, difference, independent_comparison, ratio


class ProjectionCompareTests(unittest.TestCase):
    def test_historical_channel_spread_is_separate_from_reported_precision(self):
        from balance_channels import _archive_row, _screen
        from balance_projection_parity import Audit
        from pipeline.reduce.balance.estimator import result, with_support

        key = ('balancing.integrated.charm', 'CLOSEPACKING', 0, 4122, -10411, None)
        zero = result(Series(0., (0.,) * 10))
        absent = {'blocks_os_ss_trigger': [[0, 0, 100]] * 10, 'support_status': 'ZERO_SUPPORT',
                  'yield': with_support(zero, 'ZERO_SUPPORT')}
        archived = _archive_row(key, absent)
        self.assertEqual(archived['yield']['uncertainty_status'], 'AVAILABLE_ZERO_DISPERSION')
        self.assertIsNone(absent['yield']['standard_error'])
        audit = Audit()
        audit.direct(key, archived['yield'], zero, zero['delete_one'])
        reference = {'blocks_os_ss_trigger': [[10, 0, 100]] * 10,
                     'yield': result(Series(.1, (.1,) * 10))}
        _screen((*key[:-1], 'MONASH'), archived, reference, zero, audit)
        self.assertFalse(audit.errors)

        cancelled = {'blocks_os_ss_trigger': [[1, 1, 100]] + [[0, 0, 100]] * 9,
                     'support_status': 'POPULATED', 'yield': zero}
        self.assertIs(_archive_row(key, cancelled), cancelled)
        for change in (dict(standard_error=0), dict(variance=0), dict(jackknife_variance=1e-20),
                       dict(jackknife_standard_error=None), dict(center=1e-20),
                       dict(delete_one=[0] * 9 + [None]), dict(reasons=['MOVING_CLASS_BOUNDARY'])):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'zero-support'):
                _archive_row(key, {**absent, 'yield': dict(absent['yield'], **change)})
        with self.assertRaisesRegex(ValueError, 'channel support'):
            _archive_row(key, dict(cancelled, support_status='ZERO_SUPPORT'))
        with self.assertRaisesRegex(ValueError, 'zero-support'):
            _archive_row(key, {**absent, 'yield': zero})
        with self.assertRaisesRegex(ValueError, 'zero-support'):
            _archive_row(key, {**cancelled, 'yield': absent['yield']})

    def test_independent_ratio_and_difference(self):
        a = Series(4.,tuple(4.+(i-4.5)*.08 for i in range(10)))
        b = Series(2.,tuple(2.+(i-4.5)*.04 for i in range(10)))

        def jk(values):
            return .9*sum((x-statistics.mean(values))**2 for x in values)
        val,se,status,_ = independent_comparison(a, b, ratio)
        self.assertEqual((val,status),(2.,'AVAILABLE'))
        self.assertAlmostEqual(se,math.sqrt(jk([x/2. for x in a.leaves]) +
                                           jk([4./y for y in b.leaves])))
        # Pairing these leaves would give the constant ratio 2.
        val,se,status,_ = independent_comparison(a, b, difference)
        self.assertEqual((val,status),(2.,'AVAILABLE'))
        self.assertAlmostEqual(se,math.sqrt(jk(a.leaves) + jk(b.leaves)))
        held = Series(2.,b.leaves,uncertainty_status='WITHHELD_INPUT',reasons=('MOVING_CLASS_BOUNDARY',))
        v,se,status,reasons = independent_comparison(a, held, ratio)
        self.assertEqual((v,se,status),(2.,None,'WITHHELD_UNCERTAINTY'))
        self.assertIn('MOVING_CLASS_BOUNDARY',reasons)
        flip = Series(2.,(-1.,)+(2.,)*9)
        _,se,_,reasons = independent_comparison(a, flip, ratio)
        self.assertIsNone(se)
        self.assertIn('LEAVE_DENOMINATOR_SIGN_CHANGE',reasons)
        zero = Series(0.,(0.,)*10)
        self.assertEqual(independent_comparison(a, zero, ratio)[:3],(None,None,'POOLED_DENOMINATOR_ZERO'))

    def test_reference_net_controls_ratio_precision(self):
        # One block dominates the net reference signal. The normalized
        # estimate alone cannot substitute for the additive screen.
        a = Series(4., (4.,)*10)
        b = Series(2., (2.,)*10)
        ref = comparison._screen(dict(numerator=10, numerator_delete_one=[1]+[10]*8+[9]))
        value,se,status,why = independent_comparison(a, b, ratio, screen=ref)
        self.assertEqual((value,se,status),(2.,None,'WITHHELD_UNCERTAINTY'))
        self.assertIn('DENOMINATOR_STATISTICALLY_UNRESOLVED',why)
        unstable = Series(2., (2.,)*10, 'UNSTABLE_DENOMINATOR', 'WITHHELD_DENOMINATOR',
                          ('DENOMINATOR_STATISTICALLY_UNRESOLVED',))
        self.assertEqual(comparison._reference_ratio(unstable), b)
        held = Series(2., (2.,)*10, uncertainty_status='WITHHELD_INPUT',
                      reasons=('MOVING_CLASS_BOUNDARY',))
        self.assertEqual(comparison._reference_ratio(held), held)
        with self.assertRaisesRegex(ValueError,'rebuild projections'):
            comparison._screen(dict(numerator=10))

    def test_saved_absent_support_in_csv_and_plot_contrasts(self):
        from pipeline.plot import study

        den = projections.complements([100]*10)
        observed = projections.estimate(projections.complements(range(1, 11)), den, 55, [])
        cancelled = projections.estimate(projections.complements([0]*10), den, 20, [])
        # A saved projection from before the reporting change.
        absent = dict(cancelled, support_count=0, support_status='ABSENT')
        for a, b, op, center in ((absent, observed, difference, -.055),
                                 (observed, absent, difference, .055),
                                 (absent, absent, difference, 0),
                                 (absent, observed, ratio, 0),
                                 (observed, absent, ratio, None),
                                 (absent, absent, ratio, None)):
            with self.subTest(a=a['support_status'], b=b['support_status'], op=op.__name__):
                value, se, status, why = comparison.contrast('multiplicity', a, b, op)
                self.assertEqual((value, se), (center, None))
                expected = 'POOLED_DENOMINATOR_ZERO' if center is None else 'WITHHELD_UNCERTAINTY'
                self.assertEqual((status, why), (expected, 'ZERO_SUPPORT'))
                point = study.contrast(a, b, projection=True, ratio=op is ratio)
                self.assertEqual((point['center'], point['standard_error'], point['uncertainty_status']),
                                 (value, se, status))
                self.assertEqual(study.point_style(point), 'missing' if center is None else 'absent')
        self.assertEqual(absent['standard_error'], 0)
        self.assertEqual(comparison.contrast('correlations', cancelled, observed, ratio)[:3],
                         (0, 0, 'AVAILABLE_ZERO_DISPERSION'))
        compact = dict(center=0, standard_error=0, center_status='AVAILABLE', support_status='ABSENT')
        self.assertIsNone(study.contrast(observed, compact, projection=True)['standard_error'])

    def test_full_projection_readers_reject_the_same_bad_rows(self):
        from pipeline.plot.study_views import projection_views

        sample = {('eta1',0,0,0): [1]*10, ('eta4',0,0,0): [1]*10}
        data = projections.reduce_tune(sample)
        doc = dict(schema='hadronization_sample_projections_v1', events_per_tune=10,
                   axes={a:list(edges) for a,edges in projections.AXES.items()}, tunes={'A': data})
        two = dict(doc, tunes={'A': data, 'B': data})
        comparison.export(doc, None, None)
        rows = data['multiplicity']
        point = rows[0]
        for change in (dict(standard_error=1, variance=1), dict(variance=1),
                       dict(support_status='ABSENT'), dict(delete_one=[0]*9),
                       dict(delete_one=[1]*9+[None]), dict(numerator_delete_one=[9]*9),
                       dict(delete_one=[1]*9+[float('nan')])):
            rows[0] = dict(point, **change)
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    list(projection_views(doc, data))
                with self.assertRaises(ValueError):
                    comparison.export(doc, None, None)
                with self.assertRaises(ValueError):
                    comparison.export(two, 'A', None)
        rows[0] = point
        rows.append(point)
        with self.assertRaisesRegex(ValueError, 'duplicate projection'):
            list(projection_views(doc, data))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'bad.csv'
            with self.assertRaisesRegex(ValueError, 'duplicate projection'):
                comparison.export(two, 'A', path)
            self.assertFalse(path.exists())

    def test_precision_and_additive_screen_match_the_same_deletions(self):
        sample = {(axis, 0, 0, i): v for axis in ('eta1', 'eta4')
                  for i, v in enumerate(([9, 1] + [0]*8, [1, 9] + [10]*8))}
        data = projections.reduce_tune(sample)
        doc = dict(schema='hadronization_sample_projections_v1', events_per_tune=100,
                   axes={a:list(edges) for a,edges in projections.AXES.items()}, tunes={'A': data})
        first = data['multiplicity'][0]
        self.assertEqual(first['uncertainty_status'], 'AVAILABLE')
        for change in (dict(standard_error=2., variance=4.), dict(numerator_delete_one=[9]*10)):
            data['multiplicity'][0] = dict(first, **change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                comparison.validated_tables(doc, data)
        data['multiplicity'][0] = first
        # Preserve both marginals, changing only the alignment with delete_one.
        for row in data['multiplicity']:
            row['numerator_delete_one'].reverse()
        with self.assertRaisesRegex(ValueError, 'differs from counts'):
            comparison.validated_tables(doc, data)
        for table in comparison.IDENTITIES:
            for row in data[table]:
                del row['numerator_delete_one']
        comparison.validated_tables(doc, data)
        with self.assertRaisesRegex(ValueError, 'rebuild projections'):
            comparison.validated_tables(doc, data, require_counts=True)

    def test_moving_class_deletions_still_partition_the_pooled_counts(self):
        cells = {(axis, 0, 0, i): [int(b == i) for b in range(10)]
                 for axis in ('eta1', 'eta4') for i in range(10)}
        cells['trigger', 421, 0, 0] = [1]*10
        for p in (-4122, -421):
            cells['fine_pair', 421, p, 0] = [1]*10
            for i in range(10):
                cells['ratio_pair', 421, p, i] = cells['eta4', 0, 0, i]
        cells['os', 421, -421, 0] = [1]*10
        cells['os', 421, 0, 0] = [2]*10
        data = projections.reduce_tune(cells)
        doc = dict(schema='hadronization_sample_projections_v1', events_per_tune=10,
                   axes={a:list(edges) for a,edges in projections.AXES.items()}, tunes={'A': data})
        comparison.validated_tables(doc, data)
        row = next(r for r in data['baryon_meson'] if sum(r['numerator_delete_one']) != 9*r['numerator'])
        row['numerator_delete_one'][0] += 1
        with self.assertRaises(ValueError):
            comparison.validated_tables(doc, data)

    def test_complete_csv_and_sparse_tails(self):
        from balance_projection_parity import Audit, MULT, check_export

        def data(nch):
            cells = {('eta1',0,0,nch):[1]*10, ('eta4',0,0,nch):[1]*10}
            return projections.reduce_tune(cells)
        doc = dict(schema='hadronization_sample_projections_v1', events_per_tune=10,
                   axes={a:list(edges) for a,edges in projections.AXES.items()},
                   tunes={'reference':data(0),'test':data(3)})
        for row in doc['tunes']['test']['multiplicity']:
            if row['bin'] == 0:
                row.update(standard_error=row.pop('jackknife_standard_error'),
                           variance=row.pop('jackknife_variance'),
                           uncertainty_status='AVAILABLE_ZERO_DISPERSION', reasons=[])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'comparisons.csv'
            one = dict(doc, tunes={'reference': doc['tunes']['reference']})
            with self.assertRaisesRegex(ValueError, 'at least two tunes'):
                comparison.export(one, 'reference', path)
            self.assertFalse(path.exists())
            comparison.export(doc,'reference',path)
            with path.open() as f:
                rows = list(csv.DictReader(f))
            self.assertEqual({r['table'] for r in rows},comparison.IDENTITIES.keys())
            self.assertTrue(all(r['tune']=='test' and r['reference']=='reference' for r in rows))
            t = {int(r['bin']):r for r in rows if r['activity']=='a15_eta4'}
            self.assertEqual(list(t),list(range(4)))
            self.assertEqual(float(t[3]['difference']), 1.)
            for r in t.values():
                self.assertEqual((r['difference_se'], r['difference_status'], r['difference_reasons']),
                                 ('', 'WITHHELD_UNCERTAINTY', 'ZERO_SUPPORT'))
                self.assertEqual(r['ratio_se'], '')
            self.assertEqual(t[3]['reference_uncertainty_status'], 'WITHHELD_ZERO_SUPPORT')
            self.assertEqual(t[0]['tune_uncertainty_status'], 'WITHHELD_ZERO_SUPPORT')
            self.assertEqual(t[0]['ratio_status'], 'WITHHELD_UNCERTAINTY')
            self.assertEqual((t[3]['reference_support'],t[3]['ratio_status']),
                             ('ABSENT','POOLED_DENOMINATOR_ZERO'))
            self.assertEqual(float(t[0]['ratio']),0.)
            reverse = Path(tmp)/'reverse.csv'
            comparison.export(doc,'test',reverse)
            with reverse.open() as f:
                tail = next(r for r in csv.DictReader(f) if r['activity']=='a15_eta4' and r['bin']=='3')
            self.assertEqual((tail['tune_support'],float(tail['ratio']),float(tail['difference'])),
                             ('ABSENT',0.,-1.))
            self.assertEqual((tail['ratio_status'], tail['ratio_se']), ('WITHHELD_UNCERTAINTY', ''))
            key = (MULT, 'reference', 'a15_eta4', 3)
            reference = next(r for r in doc['tunes']['test']['multiplicity']
                             if r['activity'] == 'a15_eta4' and r['bin'] == 3)
            absent = projections.estimate(projections.complements([0]*10),
                                          projections.complements([1]*10), 0, [])
            archived = dict(center=0, standard_error=0, variance=0, center_status='AVAILABLE',
                            uncertainty_status='AVAILABLE_ZERO_DISPERSION', reasons=[])
            audit = Audit()
            audit.direct(key, absent, archived, [0]*10)
            check_export(key, tail, archived, audit, absent, reference)
            self.assertFalse(audit.errors)
            with self.assertRaisesRegex(ValueError, 'invalid absent projection'):
                audit.direct(key, dict(absent, jackknife_variance=1e-20), archived, [0]*10)
            with self.assertRaisesRegex(ValueError, 'CSV quotes absent precision'):
                check_export(key, dict(tail, ratio_se='0'), archived, audit, absent, reference)
            for table in comparison.IDENTITIES:
                changed = copy.copy(doc)
                changed['tunes'] = dict(doc['tunes'],test=dict(doc['tunes']['test']))
                changed['tunes']['test'][table] = changed['tunes']['test'][table][1:]
                missing = Path(tmp)/'missing.csv'
                with self.assertRaises(ValueError):
                    comparison.export(changed,'reference',missing)
                self.assertFalse(missing.exists())
