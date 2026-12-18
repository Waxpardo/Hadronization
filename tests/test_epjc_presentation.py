import unittest
from pathlib import Path
from unittest.mock import patch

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
        with self.assertRaisesRegex(ValueError, 'zero dispersion'):
            values('Y', dict(estimate, standard_error=.01))
        estimate['uncertainty_status'] = 'WITHHELD_DENOMINATOR'
        epsilon = values('epsilon', estimate)
        self.assertEqual(epsilon, dict(epsilon=0.2, epsilon_se=None, epsilon_status='unstable'))
        self.assertTrue(all(value is None for value in epsilon_bounds(epsilon).values()))
        estimate['center'] = None
        self.assertEqual(values('x', estimate), dict(x=None, x_se=None, x_status='undefined'))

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
        _, caps, bars = ax.containers[0].lines
        self.assertEqual(len(caps), 2)
        self.assertEqual(list(bars[0].get_segments()[0][:, 1]), [.7, 1.3])
        with self.assertRaisesRegex(ValueError, 'clips'):
            panel(ax, (-1, 1.2, .2))

    def test_integrated_panels_plot_each_fraction_and_correction(self):
        try:
            import matplotlib.pyplot as plt
        except ImportError:
            self.skipTest('Matplotlib unavailable')
        from pipeline.epjc.presentation import TUNE_STYLES, TRIGGERS, integrated_plot

        estimates = {'S': .855, 'epsilon': .145, 'coverage': .49, 'baryon': .2, 'meson': .8}
        estimates.update({field+'_se': .001 for field in estimates})
        tables = {
            'closure': [dict(estimates, trigger_pdg=p, tune=tune, class_id=0)
                        for p in TRIGGERS for tune in TUNE_STYLES],
            'corrections': [dict(sector=sector, tune=tune, class_id=0, C=1.003, C_se=.0005)
                            for sector in ('charm', 'beauty') for tune in TUNE_STYLES],
        }
        with patch('pipeline.epjc.presentation.save_plot') as save:
            integrated_plot(tables, Path('.'))
        fig, output, stem = save.call_args.args
        self.addCleanup(plt.close, fig)
        self.assertEqual((output, stem), (Path('.'), 'integrated'))
        for ax, count, value in zip(fig.axes, (12, 12, 12, 6, 12, 12),
                                    (85.5, 14.5, 49, 1.003, 20, 80)):
            self.assertEqual(len(ax.containers), count)
            for errorbar in ax.containers:
                self.assertAlmostEqual(errorbar.lines[0].get_ydata()[0], value)
