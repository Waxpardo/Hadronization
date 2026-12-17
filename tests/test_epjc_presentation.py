import unittest

from pipeline.epjc.presentation import SCIENCE, epsilon_bounds, validate_source, values


class PresentationTest(unittest.TestCase):
    def test_science_identity_admits_rebuilt_archives(self):
        data = {'schema': 'hadronization_epjc_balance_v1', 'mode': 'full_flavour',
                'source': dict(SCIENCE, root_sha256='rebuilt', result_manifest_sha256='new')}
        validate_source(data)
        data['source']['science_content_sha256'] = 'different'
        with self.assertRaisesRegex(ValueError, 'science_content_sha256'):
            validate_source(data)

    def test_status_controls_error_and_bounds(self):
        estimate = {'center': 0.2, 'standard_error': 0.0,
                    'uncertainty_status': 'AVAILABLE_ZERO_DISPERSION'}
        self.assertEqual(values('x', estimate), dict(x=0.2, x_se=0.0, x_status='valid'))
        estimate['uncertainty_status'] = 'WITHHELD_DENOMINATOR'
        epsilon = values('epsilon', estimate)
        self.assertEqual(epsilon, dict(epsilon=0.2, epsilon_se=None, epsilon_status='unstable'))
        self.assertTrue(all(value is None for value in epsilon_bounds(epsilon).values()))
        estimate['center'] = None
        self.assertEqual(values('x', estimate), dict(x=None, x_se=None, x_status='undefined'))
