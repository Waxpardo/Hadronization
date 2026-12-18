import unittest
from pipeline.reduce.balance.contrast import difference


class ContrastTests(unittest.TestCase):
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
