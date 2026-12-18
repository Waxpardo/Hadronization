import io
import json
import tempfile
from pathlib import Path
from contextlib import redirect_stdout
import unittest

from pipeline.reduce.balance.sample import analyse, boundaries, classify, HEADER, digest, main


def sample(exposures, names=('alpha',)):
    rows = ['\t'.join(HEADER)]
    for tune in names:
        for b, n in enumerate(exposures, 1):
            for t, a, count in [(0,0,n), (421,0,3*n), (421,-421,4*n),
                                (421,421,2*n), (421,-4122,n), (4122,0,n),
                                (4122,-421,n), (521,0,n), (521,-511,n),
                                (5122,0,n), (5122,511,n)]:
                rows.append(f'{tune}\t{b}\t0\t{b}\t{t}\t{a}\t{count}')
    return io.StringIO('\n'.join(rows))


class SampleTests(unittest.TestCase):
    def test_repeatable_tune_names(self):
        names = ['-shift', 'variant B']
        with tempfile.TemporaryDirectory() as tmp:
            counts = Path(tmp) / 'counts.tsv'
            output = Path(tmp) / 'balance.json'
            counts.write_text(sample([1] * 10, names).read())
            with redirect_stdout(io.StringIO()):
                status = main(['--counts', str(counts), '--sha256', digest(counts),
                               '--tune=-shift', '--tune', 'variant B',
                               '--events-per-tune', '10', '--output', str(output)])
            self.assertEqual(status, 0)
            self.assertEqual(list(json.loads(output.read_text())['tunes']), names)

    def test_billion_per_tune_and_conjugation(self):
        names = ['x', 'y', 'z', 'other']
        result = analyse(sample([10**8]*10, names), names[::-1], 10**9)
        for data in result['tunes'].values():
            group = data['observables'][0]
            self.assertEqual(group['total']['center'], 1)
            self.assertAlmostEqual(group['baryon_fraction']['center'], 1/3)
            self.assertEqual(group['total']['standard_error'], 0)
            self.assertEqual(sum(data['class_events'][1:]), 10**9)
            row = next(r for r in data['comparisons'] if r['class_id'] == 0
                       and r['baryon_associate_pdg'] == 511)
            self.assertEqual(row['meson_associate_pdg'], -511)
            self.assertEqual(row['K_corrected']['center'], 1)

    def test_small_and_uneven(self):
        for bins in ([1], [2]+[1]*9):
            data = analyse(sample(bins), ['alpha'], sum(bins))['tunes']['alpha']
            total = data['observables'][0]['total']
            self.assertEqual(total['center'], 1)
            self.assertIsNone(total['standard_error'])
            self.assertIn('UNEQUAL_OR_EMPTY_BLOCKS', total['reasons'])

    def test_exact_signed_aggregation(self):
        from pipeline.reduce.balance.estimator import _sum
        self.assertEqual(_sum([2**53 + 1, -2**53]), 1)

    def test_stable_median_with_zero_margin(self):
        from pipeline.reduce.balance.sample import boundary_reasons
        events = {(b, n): 50 for b in range(1, 11) for n in (0, 1)}
        edges = [boundaries(events, omit) for omit in range(11)]
        self.assertEqual(len(set(edges)), 1)
        flags = boundary_reasons(events, edges, None)
        self.assertEqual([c for c, reasons in enumerate(flags) if reasons], [6, 7])
        self.assertEqual(flags[6], ('CLASS_BOUNDARY_UNRESOLVED',))
        self.assertFalse(any(boundary_reasons(events, edges, list(range(10)))))

    def test_moving_edges(self):
        hist = {(i,i):1 for i in range(1,11)}
        self.assertEqual(classify(10, boundaries(hist,0)), 2)
        self.assertEqual(classify(9, boundaries(hist,10)), 3)
        data = analyse(sample([1]*10), ['alpha'], 10)['tunes']['alpha']
        group = next(g for g in data['observables'] if g['class_id']==3 and g['trigger_pdg']==421)
        self.assertEqual(group['total']['delete_one'][-1], 1)
        self.assertIsNone(group['total']['standard_error'])
        self.assertIn('MOVING_CLASS_BOUNDARY', group['total']['reasons'])

    def test_fixed_common_activity(self):
        from pipeline.reduce.balance.compare import comparison_rows
        cuts = list(range(10))
        data = analyse(sample([1]*10), ['alpha'], 10, cuts=cuts)
        self.assertEqual(data['tunes']['alpha']['class_events'], [10]+[1]*10+[0])
        row = next(r for r in comparison_rows(data) if r['class_id'] == 2)
        self.assertEqual((row['nch_min'],row['nch_max'],row['percentile']), (9,9,''))
        for invalid in (cuts[::-1], cuts[:-1], [1]*10):
            with self.assertRaises(ValueError):
                analyse(sample([1]*10), ['alpha'], 10, cuts=invalid)

    def test_incomplete_or_wrong_exposure(self):
        for names, n in [(['alpha'],11), (['alpha','beta'],10), (['alpha','alpha'],10)]:
            with self.assertRaises(ValueError):
                analyse(sample([1]*10), names, n)
        with self.assertRaises(ValueError):
            analyse(sample([1]*10), ['alpha'], 10, profile=2)
