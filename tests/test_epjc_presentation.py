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

    def test_distinct_execution_requires_scientific_and_merge_identity(self):
        from pipeline.epjc.published import SCIENTIFIC_REQUEST, PUBLISHED_MERGE
        data = dict(schema='hadronization_epjc_balance_v1', mode='full_flavour',
                    source=dict(SCIENCE, request_sha256='a'*64, root_sha256='b'*64,
                                numerical_package_manifest_sha256='c'*64))
        with self.assertRaises(ValueError):
            validate_source(data)
        data['source'].update(scientific_request_sha256=SCIENTIFIC_REQUEST,
                              merged_index_sha256=PUBLISHED_MERGE)
        validate_source(data)
        for key in ('scientific_request_sha256','merged_index_sha256','root_sha256'):
            with self.assertRaises(ValueError):
                validate_source(dict(data,source=dict(data['source'],**{key:'wrong'})))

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

    def test_empty_numerator_has_no_precision_claim(self):
        from pipeline.epjc.paper import ratio_cell
        key = ('CP', '10', '5122', '541')
        row = dict(zip(('tune','class_id','lambda_pdg','os_lambda_pdg'), key),
                   K='0', K_se='0', K_status='valid')
        self.assertEqual(ratio_cell(row, 'K', {key:'no_pairs'}), r'$0^{\ddagger}$')
        row['K_status'] = 'unstable'
        self.assertEqual(ratio_cell(row, 'K', {key:'no_pairs'}), r'$0^{\dagger\ddagger}$')
        row['K_status'] = 'undefined'
        self.assertEqual(ratio_cell(row, 'K', {key:'no_pairs'}), '---')
        row.update(K='1', K_status='valid')
        with self.assertRaises(ValueError):
            ratio_cell(row, 'K', {key:'no_pairs'})
