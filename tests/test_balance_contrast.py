import unittest
from pipeline.reduce.balance.contrast import difference, supported_totals


class ContrastTests(unittest.TestCase):
    def test_unlimited_total_needs_multiply_heavy_support(self):
        rows = [dict(tune='SJ', class_id=0, trigger_pdg=421, associate_pdg=a,
                     blocks_os_ss_trigger=[[n,n,10]]*10) for a,n in [(-421,2),(-4422,0)]]
        charges = {421: {-421: 1, -4422: 2}}
        self.assertEqual(supported_totals(rows, charges), set())
        rows[1]['blocks_os_ss_trigger'][0] = [1,1,10]
        self.assertEqual(supported_totals(rows, charges), {('SJ',0,421)})

    def test_shared_noise_cancels(self):
        def series(offset):
            return dict(center=offset, delete_one=[offset+i for i in range(10)],
                        uncertainty_status='AVAILABLE')
        delta = difference(series(5), series(3))
        self.assertEqual(delta['center'],2)
        self.assertEqual(delta['standard_error'],0)
        bad = dict(series(5),uncertainty_status='WITHHELD')
        with self.assertRaises(ValueError):
            difference(bad, series(3))
