import unittest

from pipeline.reduce.balance.inference import pooled, reconstruct, subtract, summarize


def estimate(values):
    return dict(center_status='AVAILABLE', uncertainty_status='AVAILABLE',
                center=values[0], delete_one=values[1:])


class InferenceTest(unittest.TestCase):
    def test_shared_fluctuation_cancels_in_shift(self):
        left = (2, *[2+i/8 for i in range(10)])
        right = tuple(v-0.25 for v in left)
        self.assertGreater(summarize(left, 6)['se'], 0)
        row = summarize(subtract(left, right), 18)
        self.assertEqual((row['center'], row['lower'], row['upper']), (0.25,)*3)
        self.assertEqual(row['max_abs_deletion'], 0)

    def test_deletion_order_and_simultaneous_width(self):
        row = summarize((0, -1, 1, *([0]*8)), 6)
        self.assertAlmostEqual(row['se'], 1.8**0.5)
        self.assertAlmostEqual(row['upper'], 3.36420343243999 * 1.8**0.5)
        self.assertEqual((row['most_influential_block'], row['delete_2']), (1, 1))
        with self.assertRaises(ValueError):
            summarize((0,)*10, 6)

    def test_signed_excess_and_exposure(self):
        charges = {-4122: 1, -4422: 2}
        # Each expanded block has signed net 3 - 1 = 2 and heavy charge 3 - 2 = 1.
        rows = [dict(associate_pdg=-4122, blocks_os_ss_trigger=[[3, 0, 1]]*10),
                dict(associate_pdg=-4422, blocks_os_ss_trigger=[[0, 1, 1]]*10)]
        obs = dict(sector='charm', displayed_associate_pdgs=[-4122],
                   total=estimate([2]*11), displayed_fraction=estimate([1.5]*11))
        result = reconstruct(obs, rows, charges, 1)
        self.assertEqual(result['excess'], (-1,)*11)
        self.assertTrue(result['extra_support'])
        self.assertEqual(result['coverage'], (1.5,)*11)
        rows[1]['blocks_os_ss_trigger'][2] = [0, 1, 3]
        with self.assertRaisesRegex(ValueError, 'exposures'):
            reconstruct(obs, rows, charges, 1)
        rows[1]['blocks_os_ss_trigger'][2] = [0, 2, 1]
        with self.assertRaisesRegex(ValueError, 'weighted block closure'):
            reconstruct(obs, rows, charges, 1)

    def test_unobserved_excess_has_no_interval_but_cancellation_has_support(self):
        obs = dict(sector='beauty', displayed_associate_pdgs=[5122],
                   total=estimate([1]*11), displayed_fraction=estimate([1]*11))
        for count in (0, 1):
            rows = [dict(associate_pdg=5122, blocks_os_ss_trigger=[[3, 0, 3]]*10),
                    dict(associate_pdg=5512, blocks_os_ss_trigger=[[count, count, 3]]*10)]
            group = reconstruct(obs, rows, {5122: 1, 5512: 2}, 1)
            report = summarize(group['excess'], 144, supported=group['extra_support'])
            self.assertEqual(report['center'], 0)
            self.assertEqual(report['delete_10'], 0)
            self.assertIsNone(report['most_influential_block'])
            self.assertEqual(report['uncertainty_status'],
                             'AVAILABLE_ZERO_DISPERSION' if count else 'WITHHELD_ZERO_SUPPORT')
            for field in ('lower', 'upper', 'se'):
                self.assertEqual(report[field], 0 if count else None)

    def test_missing_or_reordered_deletion(self):
        from pipeline.reduce.balance.inference import check_saved
        values = pooled(range(10))
        saved = estimate(values)
        saved['delete_one'] = list(reversed(saved['delete_one']))
        with self.assertRaisesRegex(ValueError, 'reconstructed'):
            check_saved(values, saved)
        saved['delete_one'] = values[1:-1]
        with self.assertRaises(ValueError):
            check_saved(values, saved)
