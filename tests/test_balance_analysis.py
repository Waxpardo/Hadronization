import json
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline.reduce.balance.analysis import build, _yield_series
from pipeline.reduce.balance.estimator import Series, result
from pipeline.reduce.balance.catalog import TUNES, mixed_species

ROOT = Path(__file__).resolve().parents[1]


def legacy_partners(states, trigger):
    """Independent beauty-first allocation for the original angular domain."""
    flavour = 'nc' if trigger in (421, 4122) else 'nb'

    def charge(state):
        return state[flavour] - state[flavour + 'bar']

    for pdg, state in states.items():
        if flavour == 'nc' and state['nb'] != state['nbbar']:
            continue
        if charge(state) * charge(states[trigger]) < 0:
            yield pdg


def published_point(tune, cls, trigger, pdg):
    count = 2 + abs(pdg) % 3
    center = (count / 100).hex()
    weight = (10_000_000.).hex()
    curve = dict(tune_id=tune, class_id=cls, trigger_pdg=trigger, associate_pdg=pdg)
    blocks = []
    for block in range(1, 11):
        components = [
            dict(id='pair_os', value=float(count).hex()),
            dict(id='pair_ss', value=(0.).hex()),
            dict(id='trigger', value=(100.).hex()),
        ]
        blocks.append(dict(
            block_id=block, tune_id=tune, events=10_000_000, event_weight_terms=10_000_000,
            sumw=weight, sumw2=weight, sumabsw=weight, additive_components=components,
        ))
    return dict(
        semantic_id=str((tune, cls, trigger, pdg)), key={'curve': curve},
        center=center, leaves=[center] * 10, center_status='AVAILABLE',
        uncertainty_status='AVAILABLE', reasons=[], block_values=blocks,
    )


class AnalysisContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = ROOT / 'config/heavy-catalog.json'
        cls.recipe = ROOT / 'config/trigger-comparison.json'
        states = {s['pdg']: s for s in json.loads(cls.catalog.read_text())['states']}
        bounds, deletes, points = [], [], []
        for tune in TUNES:
            for index in range(12):
                bounds.append(dict(
                    tune_id=tune, class_id=index, boundary_status='RESOLVED',
                    actual_integer_low=0, actual_integer_high=1, empty=False,
                ))
                for block in range(11):
                    deletes.append(dict(
                        tune_id=tune, class_id=index, omitted_block=block,
                        status='RESOLVED', low=0, high=1, empty=False,
                    ))
                for trigger in (421, 4122, 521, 5122):
                    for pdg in legacy_partners(states, trigger):
                        points.append(published_point(tune, index, trigger, pdg))
        cls.data = dict(
            points=points, class_boundaries=bounds, class_boundary_deletions=deletes,
            root_sha256='test', science_content_sha256='test', request_sha256='test',
        )

    def test_publication_order_is_independent_of_root_traversal(self):
        data = dict(self.data, points=list(reversed(self.data['points'])))
        rows = build(data, self.catalog, self.recipe)['comparisons']
        self.assertEqual(tuple(dict.fromkeys(row['tune'] for row in rows)), TUNES)

    def test_reject_invalid_primitive_before_aggregation(self):
        for failure, message in [('duplicate', 'count blocks'), ('fractional', 'integer'),
                                 ('nonunit', 'unit weights')]:
            with self.subTest(failure=failure):
                point = published_point(TUNES[0], 0, 421, -421)
                block = point['block_values'][0]
                if failure == 'duplicate':
                    block['block_id'] = 2
                elif failure == 'fractional':
                    block['additive_components'][0]['value'] = (2.5).hex()
                else:
                    block['sumw2'] = (9_999_999.).hex()
                with self.assertRaisesRegex(ValueError, message):
                    build(dict(self.data, points=[point]), self.catalog, self.recipe)

    def test_mixed_uncertainty_uses_own_deletions(self):
        template = Series(0., (0.,) * 10, uncertainty_status='AVAILABLE_ZERO_DISPERSION')
        for variable in (False, True):
            rows = [(b if variable else 0, 0, 100) for b in range(1, 11)]
            estimate = result(_yield_series(rows, template))
            self.assertEqual(estimate['variance'] > 0, variable)
            status = 'AVAILABLE' if variable else 'AVAILABLE_ZERO_DISPERSION'
            self.assertEqual(estimate['uncertainty_status'], status)

    def test_legacy_and_full_domains_and_joint_identity(self):
        legacy = build(self.data, self.catalog, self.recipe)
        self.assertEqual(len(legacy['observables']), 144)
        self.assertEqual(len(legacy['comparisons']), 3636)
        extra = mixed_species(self.catalog)
        mixed = {
            (t, b, c, tr, a): (2, 1, 100)
            for t in TUNES for b in range(1, 11) for c in range(12)
            for tr in (421, 4122) for a in extra
        }
        with patch('pipeline.reduce.balance.analysis.read_mixed', return_value=mixed):
            full = build(self.data, self.catalog, self.recipe, 'fake.csv', 'synthetic')
        self.assertEqual(full['mode'], 'full_flavour')
        self.assertEqual(len(full['comparisons']), (61 + 59) * 36)
        for group in full['observables']:
            charm = group['sector'] == 'charm'
            self.assertEqual(group['state_count'], 61 if charm else 59)
            displayed_bc = sum(abs(p) == 541 for p in group['displayed_associate_pdgs'])
            self.assertEqual(displayed_bc, 0 if charm else 1)
        row = next(r for r in full['comparisons'] if r['K_corrected']['center'] is not None
                   and r['K_raw_over_C']['center'] is not None)
        self.assertAlmostEqual(row['K_corrected']['center'], row['K_raw_over_C']['center'])
        for x, y in zip(row['K_corrected']['delete_one'], row['K_raw_over_C']['delete_one']):
            self.assertAlmostEqual(x, y)


class SparseBalanceTests(unittest.TestCase):
    @staticmethod
    def analyse_blocks(blocks, events=100):
        import io
        from pipeline.reduce.balance.sample import analyse, HEADER

        rows = ['\t'.join(HEADER)]
        for block, pairs in enumerate(blocks, 1):
            for trigger, associate, count in [(0, 0, events), *pairs]:
                rows.append(f'sparse\t{block}\t0\t1\t{trigger}\t{associate}\t{count}')
        return analyse(io.StringIO('\n'.join(rows)), ['sparse'], 10 * events)['tunes']['sparse']

    @classmethod
    def sample(cls, ss_counts, baryon_pairs=3, balanced_pairs=0, baryon_triggers=(10,) * 10):
        return cls.analyse_blocks([
            [(421, 0, 10), (4122, 0, triggers),
             (421, -421, 10), (4122, -421, baryon_pairs), (4122, 411, ss),
             (4122, -431, balanced_pairs), (4122, 431, balanced_pairs),
             (421, -431, balanced_pairs)]
            for ss, triggers in zip(ss_counts, baryon_triggers)
        ], events=20)

    @staticmethod
    def comparison(data, pdg=-421):
        return next(r for r in data['comparisons'] if r['class_id'] == 0
                    and r['baryon_associate_pdg'] == pdg and r['sector'] == 'charm')

    def test_correction_sign_change_screens_both_forms(self):
        data = self.sample([0, 4] + [3]*8)
        row = self.comparison(data)
        self.assertAlmostEqual(row['C']['center'], .02)
        self.assertAlmostEqual(row['C']['delete_one'][0], -1/90)
        self.assertIsNotNone(row['K_raw']['standard_error'])
        for name in ('K_corrected', 'K_raw_over_C'):
            estimate = row[name]
            self.assertAlmostEqual(estimate['center'], 15.)
            self.assertAlmostEqual(estimate['delete_one'][0], -27.)
            self.assertIsNone(estimate['standard_error'])
            self.assertEqual(estimate['uncertainty_status'], 'WITHHELD_DENOMINATOR')
            self.assertIn('LEAVE_DENOMINATOR_SIGN_CHANGE', estimate['reasons'])
            self.assertIn('DENOMINATOR_STATISTICALLY_UNRESOLVED', estimate['reasons'])
        for diff in row['agreement']['delete_one_differences']:
            self.assertAlmostEqual(diff, 0.)

    def test_roundoff_on_constant_ratios_preserves_each_leaf(self):
        # Each direct deletion is 3/2. The fourth reconstruction differs by
        # one ulp because of the order of floating-point divisions.
        row = self.comparison(self.sample([1] * 10, baryon_triggers=range(10, 20)))
        self.assertEqual(row['K_corrected']['delete_one'], [1.5] * 10)
        self.assertNotEqual(row['K_raw_over_C']['delete_one'][3], 1.5)
        for key in ('K_corrected', 'K_raw_over_C'):
            self.assertEqual(row[key]['standard_error'], 0.)
            self.assertEqual(row[key]['uncertainty_status'], 'AVAILABLE_ZERO_DISPERSION')

    def test_roundoff_in_both_division_orders(self):
        blocks = [[(421, 0, 21), (4122, 0, 33), (421, -421, i), (4122, -421, 3*i)]
                  for i in range(1, 11)]
        # With a single partner C equals raw K. Adding a second fixes the
        # signed totals at 50 and 100, making both corrected forms exactly 3/2.
        single = self.comparison(self.analyse_blocks(blocks))
        for i, block in enumerate(blocks, 1):
            block.extend([(421, -411, 50-i), (4122, -411, 100-3*i)])
        row = self.comparison(self.analyse_blocks(blocks))
        leaves = range(54, 44, -1)
        raw = [(3*n/297) / (n/189) for n in leaves]
        direct = [(3*n/900) / (n/450) for n in leaves]
        via = [k / ((900/297) / (450/189)) for k in raw]
        for estimate, expected in ((single['C'], raw), (row['K_raw'], raw),
                                   (row['K_corrected'], direct), (row['K_raw_over_C'], via)):
            self.assertEqual(estimate['delete_one'], expected)
            self.assertEqual(estimate['variance'], 0.)
            self.assertEqual(estimate['standard_error'], 0.)
            self.assertEqual(estimate['uncertainty_status'], 'AVAILABLE_ZERO_DISPERSION')

    def test_one_signed_pair_difference_survives_identical_float_leaves(self):
        # One SS pair is offset by another species, keeping both totals fixed.
        # Exactly one deletion is 1, the others are 1 - 1/(9*n).
        n = 2**54
        row = self.comparison(self.analyse_blocks([
            [(421, 0, 10), (4122, 0, 10), (421, -421, n), (4122, -421, n),
             (4122, 421, extra), (4122, -411, extra)]
            for extra in [1] + [0]*9
        ]))
        for key in ('K_raw', 'K_corrected', 'K_raw_over_C'):
            self.assertEqual(row[key]['delete_one'], [1.] * 10)
            self.assertEqual(row[key]['standard_error'], 1/(10*n))
            self.assertEqual(row[key]['uncertainty_status'], 'AVAILABLE')

    def test_uncertain_trigger_exposure_applies_to_both_forms(self):
        row = self.comparison(self.sample([0] * 10, baryon_triggers=(1000,) + (1,) * 9))
        for key in ('K_corrected', 'K_raw_over_C'):
            self.assertAlmostEqual(row[key]['center'], 1.)
            self.assertIsNone(row[key]['standard_error'])
            self.assertIn('DENOMINATOR_STATISTICALLY_UNRESOLVED', row[key]['reasons'])

    def test_cancellation_is_distinct_from_no_observations(self):
        data = self.sample([0] * 10, balanced_pairs=1)
        row = self.comparison(data, -431)
        self.assertEqual(row['numerator_support_status'], 'POPULATED')
        self.assertEqual(row['denominator_support_status'], 'POPULATED')
        for name in ('K_raw', 'K_corrected', 'K_raw_over_C'):
            self.assertEqual(row[name]['standard_error'], 0)
            self.assertEqual(row[name]['uncertainty_status'], 'AVAILABLE_ZERO_DISPERSION')
        data = self.sample([1] * 10, baryon_pairs=0)
        row = self.comparison(data)
        self.assertEqual(row['numerator_support_status'], 'ZERO_SUPPORT')
        self.assertEqual(row['denominator_support_status'], 'POPULATED')
        for name in ('K_raw', 'K_corrected', 'K_raw_over_C'):
            self.assertEqual(row[name]['center'], 0)
            self.assertEqual(row[name]['delete_one'], [0] * 10)
            self.assertIsNone(row[name]['standard_error'])
            self.assertEqual(row[name]['jackknife_standard_error'], 0.)
            self.assertEqual(row[name]['uncertainty_status'], 'WITHHELD_ZERO_SUPPORT')

    def test_no_partners_cannot_establish_positive_epsilon(self):
        data = self.sample([0]*10, baryon_pairs=0)
        group = next(g for g in data['observables'] if g['class_id'] == 0 and g['trigger_pdg'] == 4122)
        correction = next(c for c in data['corrections'] if c['class_id'] == 0 and c['sector'] == 'charm')
        self.assertEqual(correction['numerator_support_status'], 'ZERO_SUPPORT')
        self.assertEqual(correction['denominator_support_status'], 'POPULATED')
        self.assertIsNone(correction['C']['standard_error'])
        epsilon = group['epsilon']
        self.assertEqual(epsilon['center'], 1.)
        self.assertEqual(epsilon['delete_one'], [1.] * 10)
        self.assertIsNone(epsilon['standard_error'])
        self.assertIsNone(epsilon['t9_statistic'])
        self.assertEqual(epsilon['test_positive_t9_alpha_0_05'], 'WITHHELD')
