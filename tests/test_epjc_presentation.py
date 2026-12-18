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

    def test_activity_panels_vary_one_tune_at_a_time(self):
        from pipeline.epjc.presentation import ALIASES, TRIGGERS, activity_ratios
        # Identical deletions in two independent samples cannot cancel.
        sample = dict(center=.5, delete_one=[.49, .51]*5, center_status='AVAILABLE',
                      uncertainty_status='AVAILABLE', reasons=[])
        item = dict(epsilon=sample, displayed_fraction=sample, baryon_fraction=sample)
        groups = {(c, p, t): item for c in range(1, 12) for p in TRIGGERS for t in ALIASES}
        rows = activity_ratios(groups)
        self.assertEqual(len(rows), 88)
        expected = 3 * (.02**2 + ((.5/.49 - .5/.51)/2)**2)**.5
        for row in rows:
            for field in ('epsilon', 'coverage', 'baryon'):
                self.assertEqual(row[field], 1)
                self.assertAlmostEqual(row[field+'_se'], expected)
        sample['delete_one'][0] = 0
        with self.assertRaisesRegex(ValueError, 'Unresolved'):
            activity_ratios(groups)

    def test_pooled_intervals_exclude_other_classes_and_unreported_species(self):
        from pipeline.epjc.paper import pooled_intervals
        rows = [dict(tune='SJ', sector='charm', os_meson_pdg=str(p), class_id='0',
                     displayed='True', K_corrected_status='valid',
                     K_corrected_se='0.01', K_corrected=str(1 + .01*(p-22)))
                for p in range(45)]
        self.assertEqual(pooled_intervals(rows + [dict(rows[0], class_id='1'),
                                                  dict(rows[0], displayed='False')]), (18, 18))
        with self.assertRaisesRegex(ValueError, 'Incomplete'):
            pooled_intervals(rows[:-1] + [rows[0]])
        rows[0]['K_corrected_se'] = '0'
        with self.assertRaisesRegex(ValueError, 'Unresolved'):
            pooled_intervals(rows)

    def test_no_precision_markers_and_plot_bounds(self):
        try:
            from matplotlib.figure import Figure
        except ImportError:
            self.skipTest('Matplotlib unavailable')
        from pipeline.epjc.presentation import plot_categories, panel
        ax = Figure().subplots()
        rows = [dict(x=1., x_se=None), dict(x=0., x_se=0.), dict(x=None, x_se=None)]
        plot_categories(ax, 'SJ', rows, 'x')
        self.assertEqual([line.get_markerfacecolor() for line in ax.lines], ['none', 'none'])
        plot_categories(ax, 'CP', [dict(x=1., x_se=.3)], 'x')
        with self.assertRaisesRegex(ValueError, 'clips'):
            panel(ax, (-1, 1.2, .2))
