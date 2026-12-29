import unittest

from pipeline.reduce.balance.tables import SCIENCE, epsilon_bounds, validate_source, values


class PresentationTest(unittest.TestCase):
    def test_corrected_table_preserves_uncertainty_status(self):
        from pipeline.plot.balance_views import corrected_value
        for center, se, text in [(None, None, 'undefined'), (1., None, '1.0000 (no SE)'),
                                 (1., 0., '1.0000 (zero spread)'), (1.1623, .0109, '1.162 ± 0.011')]:
            self.assertEqual(corrected_value(dict(K_corrected=center, K_corrected_se=se)), text)

    def test_science_identity_admits_rebuilt_archives(self):
        data = {'schema': 'hadronization_epjc_balance_v1', 'mode': 'full_flavour',
                'source': dict(SCIENCE, root_sha256='rebuilt', result_manifest_sha256='new')}
        validate_source(data)
        data['source']['science_content_sha256'] = 'different'
        with self.assertRaisesRegex(ValueError, 'science_content_sha256'):
            validate_source(data)

    def test_distinct_execution_requires_scientific_and_merge_identity(self):
        from pipeline.reduce.balance.published import SCIENTIFIC_REQUEST, PUBLISHED_MERGE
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
        from pipeline.reduce.balance.tables import ALIASES, TRIGGERS, activity_ratios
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
        from pipeline.plot.balance_views import plot_categories, panel
        ax = Figure().subplots()
        rows = [dict(x=1., x_se=None), dict(x=0., x_se=0.), dict(x=None, x_se=None)]
        plot_categories(ax, 'SJ', rows, 'x')
        self.assertEqual([line.get_markerfacecolor() for line in ax.lines], ['none', 'none'])
        plot_categories(ax, 'CP', [dict(x=1., x_se=.3)], 'x')
        _, caps, bars = ax.containers[0].lines
        self.assertEqual(len(caps), 2)
        self.assertEqual(list(bars[0].get_segments()[0][:, 1]), [.7, 1.3])
        with self.assertRaisesRegex(ValueError, 'clips'):
            panel(ax, (-1, 1.2, .2), ylabel='x', labels=['a', 'b', 'c'])

    def assert_stacked(self, column):
        for upper, lower in zip(column, column[1:]):
            self.assertTrue(upper.get_shared_x_axes().joined(upper, lower))
            self.assertAlmostEqual(upper.get_position().y0, lower.get_position().y1)
            self.assertFalse(upper.get_xticklabels(minor=True))
        self.assertTrue(column[-1].get_xticklabels(minor=True))

    def test_integrated_views_keep_units_errors_and_bin_edges(self):
        try:
            import matplotlib.pyplot as plt
        except ImportError:
            self.skipTest('Matplotlib unavailable')
        from pipeline.plot.balance_views import PLOTS, TUNE_STYLES, TRIGGERS

        estimates = dict(S=.855, epsilon=.145, shown=.4, coverage=.49, baryon=.2, meson=.8)
        estimates.update({key+'_se': .001 for key in estimates})
        tables = {'closure': [dict(estimates, trigger_pdg=p, tune=tune, class_id=0)
                              for p in TRIGGERS for tune in TUNE_STYLES]}
        for stem, expected in [('integrated', (85.5, 14.5)), ('displayed', (.4,)),
                               ('coverage', (49,)), ('composition', (20, 80))]:
            with self.subTest(stem=stem):
                fig = PLOTS[stem](tables)
                self.addCleanup(plt.close, fig)
                self.assertEqual(len(fig.axes), len(expected))
                self.assert_stacked(fig.axes)
                for ax, value in zip(fig.axes, expected):
                    self.assertEqual(len(ax.containers), 12)
                    self.assertEqual(list(ax.get_xticks()), [-.5, .5, 1.5, 2.5, 3.5])
                    self.assertEqual(list(ax.get_xticks(minor=True)), [0, 1, 2, 3])
                    self.assertTrue(ax.get_ylabel())
                    self.assertEqual('(%)' in ax.get_ylabel(), stem != 'displayed')
                    self.assertNotIn('=', ax.get_ylabel())
                    self.assertEqual(ax.xaxis.get_minor_ticks()[0].tick1line.get_markersize(), 0)
                    for bar in ax.containers:
                        self.assertAlmostEqual(bar.lines[0].get_ydata()[0], value)
                        endpoints = bar.lines[2][0].get_segments()[0][:, 1]
                        self.assertAlmostEqual(endpoints[1]-value, .1 if value > 1 else .001)

    def test_activity_axes_share_ticks_across_trigger_and_ratio_rows(self):
        try:
            import matplotlib.pyplot as plt
        except ImportError:
            self.skipTest('Matplotlib unavailable')
        from pipeline.plot.balance_views import CLASSES_ASC, PLOTS, TRIGGERS, TUNE_STYLES

        rows = [dict(trigger_pdg=p, tune=t, class_id=c, baryon=.2, baryon_se=.01)
                for p in TRIGGERS for t in TUNE_STYLES for c in CLASSES_ASC]
        fig = PLOTS['baryon-evolution'](dict(closure=rows, activity_ratios=rows))
        self.addCleanup(plt.close, fig)
        grid = sorted(fig.axes, key=lambda ax: (-ax.get_position().y1, ax.get_position().x0))
        self.assertEqual(len(grid), 8)
        self.assert_stacked(grid[::2])
        self.assert_stacked(grid[1::2])
        for left, right in zip(grid[::2], grid[1::2]):
            self.assertTrue(left.get_shared_y_axes().joined(left, right))
            self.assertAlmostEqual(left.get_position().x1, right.get_position().x0)
            self.assertTrue(left.yaxis.label.get_visible())
            self.assertFalse(right.yaxis.label.get_visible())

    def test_trigger_views_keep_class_order_and_paired_scales(self):
        try:
            import matplotlib.pyplot as plt
        except ImportError:
            self.skipTest('Matplotlib unavailable')
        from pipeline.plot.balance_views import CHANNELS, PLOTS, PUBLICATION_STYLE, RATIO_TITLES, TUNE_STYLES

        ratios = [dict(os_meson_pdg=p, class_id=c, tune=t, displayed=True,
                       K_raw=1+c/100, K_raw_se=.002, K_corrected=1+c/200, K_corrected_se=.001)
                  for t in TUNE_STYLES for c in range(12)
                  for sector in CHANNELS.values() for p in sector]
        for name, classes in [('trigger-ratio-charm', [0] * len(CHANNELS['charm'])),
                              ('trigger-ratio-beauty', [0] * len(CHANNELS['beauty'])),
                              ('trigger-selected-charm', [0, 1, 6, 10]),
                              ('trigger-selected-beauty', [0, 1, 6, 10]),
                              ('channels-beauty-mesons', [0, *range(11, 0, -1)])]:
            with self.subTest(name=name), plt.rc_context(PUBLICATION_STYLE):
                fig = PLOTS[name]({'ratios': ratios})
                self.addCleanup(plt.close, fig)
                fig.canvas.draw()
                renderer = fig.canvas.get_renderer()
                left, right = fig.axes[:2]
                title, info = fig.texts[:2]
                sector = 'charm' if 'charm' in name else 'beauty'
                self.assertEqual(title.get_text(), RATIO_TITLES[sector])
                header = title.get_window_extent(renderer)
                self.assertLess(left.get_tightbbox(renderer).ymax, header.ymin)
                self.assertAlmostEqual((header.x0+header.x1)/2, left.bbox.x1)
                for ax, key in ((left, info), (right, fig.legends[0])):
                    bounds = key.get_window_extent(renderer)
                    self.assertFalse(bounds.overlaps(ax.texts[0].get_window_extent(renderer)))
                    for corner in bounds.get_points():
                        self.assertTrue(ax.bbox.fully_contains(*corner))
                if name.startswith('trigger-'):
                    self.assertEqual([ax.texts[0].get_text() for ax in fig.axes], ['a)', 'b)'])
                self.assert_stacked(fig.axes[::2])
                self.assert_stacked(fig.axes[1::2])
                for left, right in zip(fig.axes[::2], fig.axes[1::2]):
                    self.assertAlmostEqual(left.get_position().x1, right.get_position().x0)
                    self.assertEqual(left.get_ylim(), right.get_ylim())
                for ax in fig.axes:
                    label = ax.yaxis.label.get_window_extent(renderer)
                    self.assertAlmostEqual(label.y0+label.y1, ax.bbox.y0+ax.bbox.y1)
                    spine = left.bbox.x0 if ax.yaxis.get_label_position() == 'left' else right.bbox.x1
                    self.assertAlmostEqual(abs((label.x0+label.x1)/2 - spine) * 72/fig.dpi, 34)
                    self.assertFalse(ax.patches)  # No shaded percentile bands.
                    self.assertFalse(any(line.get_transform() is ax.get_xaxis_transform()
                                         for line in ax.lines))  # No vertical separators.
                    self.assertFalse(ax.get_title(loc='left'))
                    self.assertTrue(ax.texts)
                    for text in ax.texts:
                        for point in text.get_window_extent(renderer).get_points():
                            self.assertTrue(ax.bbox.fully_contains(*point))
                raw, corrected = fig.axes[:2]
                self.assertEqual(raw.yaxis.get_label_position(), 'left')
                self.assertEqual(corrected.yaxis.get_label_position(), 'right')
                self.assertIn('raw', raw.get_ylabel())
                self.assertIn('corr', corrected.get_ylabel())
                for ax, divisor in [(raw, 100), (corrected, 200)]:
                    self.assertNotIn('=', ax.get_ylabel())
                    self.assertIn('K_a', ax.get_ylabel())
                    self.assertEqual([bar.lines[0].get_ydata()[0] for bar in ax.containers],
                                     [1+c/divisor for c in classes] * 3)
                    self.assertEqual(list(ax.get_xticks()), [i-.5 for i in range(len(classes)+1)])
