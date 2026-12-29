import importlib.util
import hashlib
import json
from pathlib import Path
import tempfile
import unittest


@unittest.skipUnless(importlib.util.find_spec('matplotlib'), 'rendering requires Matplotlib')
class StudyPlotTest(unittest.TestCase):
    def test_summary_with_fixed_classes_and_projections(self):
        from pipeline.plot.study import render
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            directory = base/'study'
            directory.mkdir()
            tunes = ['zeta', 'test $A$']
            available = dict(center=1.11, standard_error=.03, center_status='AVAILABLE')
            missing = dict(center=None, standard_error=None, center_status='POOLED_DENOMINATOR_ZERO')
            flagged = dict(center=0.1, standard_error=None, center_status='UNSTABLE_DENOMINATOR')
            points = [dict(class_id=i, trigger_pdg=421, total=v, baryon_fraction=v)
                      for i,v in enumerate([available, missing, flagged])]
            tune_data = dict(observables=points, comparisons=[], thresholds=[list(reversed(range(10)))])
            balance = dict(tunes=dict.fromkeys(tunes, tune_data), acceptance='both_eta4',
                           events_per_tune=60, fixed_nch=list(range(10)))
            projection = dict(multiplicity=[dict(activity='a15_eta4', bin=0, **available)],
                              correlations=[], spectra=[], baryon_meson=[])
            (directory/'balance-0.json').write_text(json.dumps(balance))
            (directory/'projections.json').write_text(json.dumps(dict(
                tunes=dict.fromkeys(tunes, projection), events_per_tune=60)))
            record = dict(tunes=tunes, profiles=[0], files=['projections.json'])
            output = base/'summary.pdf'
            render(directory, record, output)
            contents = output.read_bytes()
            self.assertTrue(contents.startswith(b'%PDF'))
            self.assertEqual(contents.count(b'/Type /Page '), 5)
            with self.assertRaisesRegex(ValueError, 'new PDF'):
                render(directory, record, output)

    def test_verified_named_figure_pairs(self):
        from pipeline import study

        def digest(path):
            return hashlib.sha256(path.read_bytes()).hexdigest()

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            directory = base/'study'
            directory.mkdir()
            tune = 'custom / test $A$'
            available = dict(center=.78, standard_error=.03, center_status='AVAILABLE')
            flagged = dict(center=-.1, standard_error=None, center_status='UNSTABLE_DENOMINATOR')
            missing = dict(center=None, standard_error=None, center_status='POOLED_DENOMINATOR_ZERO')
            fields = ('total', 'epsilon', 'displayed_fraction', 'baryon_fraction', 'meson_fraction')
            observables = [dict(class_id=c, trigger_pdg=t, displayed_associate_pdgs=[-411],
                                **dict.fromkeys(fields, point))
                           for t in (421, 4122) for c, point in enumerate((available, missing, flagged))]
            partner = dict(class_id=0, trigger_pdg=421, associate_pdg=-411,
                           support_status='ZERO_SUPPORT', fraction=missing)
            correction = dict(class_id=0, sector='charm', C=available)
            comparison = dict(class_id=0, sector='charm', baryon_associate_pdg=-411,
                              meson_associate_pdg=-411, K_raw=flagged, K_corrected=missing)
            tune_data = dict(observables=observables, partners=[partner], corrections=[correction],
                             comparisons=[comparison], thresholds=[[11, 9, 7, 7, 3, 2, 2, 0, 0, 0]])
            cuts = dict(trigger_eta='-3:-1', associate_eta='all', activity_eta='0.2:1.7')
            balance = dict(tunes={tune: tune_data}, selection=cuts, events_per_tune=60, fixed_nch=None,
                           acceptance='trigger=-3.0:-1.0;associate=all', activity='a15_custom')
            projections = dict(multiplicity=[dict(activity='a15_custom', bin=0, **available)],
                               correlations=[], spectra=[], baryon_meson=[])
            (directory/'balance-1.json').write_text(json.dumps(balance))
            (directory/'balance-1.csv').write_text('center\n0.78\n')
            (directory/'input.json').write_text('{}')
            (directory/'projections.json').write_text(json.dumps(dict(
                tunes={tune: projections}, selection=cuts, events_per_tune=60)))
            files = study.inventory(directory)
            # This compact legacy summary omits the full numerical tables and count identities.
            manifest = dict(schema='hadronization_study_v1', selection=cuts, input_kind='analyzed',
                            profiles=[1], tunes=[tune], files=files, reference=None,
                            input_sha256=files['input.json'], analyzed_sha256=files['input.json'],
                            projection_counts_sha256='1'*64)
            (directory/'manifest.json').write_text(json.dumps(manifest))
            pin = digest(directory/'manifest.json')

            output = base/'rendered'
            command = ['plot', str(directory), '--sha256', pin, '--output', str(output)]
            self.assertEqual(study.main(command), 0)
            figures = output/'figures'
            manifest_path = figures/'manifest.json'
            rendered = json.loads(manifest_path.read_bytes())
            self.assertEqual((rendered['state'], rendered['study_sha256']), ('COMPLETE', pin))
            names = {'profile-1-tune-001-' + metric for metric in (
                'a-full-balance', 'a-closure-deficit', 'b-displayed-fraction', 'c-baryon-fraction',
                'c-meson-fraction', 'c-channel-fractions', 'd-closure-correction',
                'd-raw-ratios', 'd-corrected-ratios')}
            names.add('tune-001-projections-01')
            self.assertEqual(len(rendered['image_pairs']), len(names))
            self.assertEqual({Path(pair['pdf']).stem for pair in rendered['image_pairs']}, names)
            expected_files = {manifest_path}
            for pair in rendered['image_pairs']:
                self.assertEqual(pair['tune'], tune)
                for ext, signature in [('pdf', b'%PDF'), ('png', b'\x89PNG')]:
                    path = figures/pair[ext]
                    self.assertEqual(path.parent, figures/f'{ext}s')
                    self.assertEqual(path.stem, Path(pair['pdf']).stem)
                    self.assertTrue(path.read_bytes().startswith(signature))
                    self.assertEqual(digest(path), pair[f'{ext}_sha256'])
                    expected_files.add(path)
            self.assertEqual({p for p in output.rglob('*') if p.is_file()}, expected_files)

            from pipeline.plot.study import render
            saved = digest(manifest_path)
            with self.assertRaisesRegex(ValueError, 'new figure directory'):
                render(directory, manifest, output, study_sha256=pin)
            with self.assertRaisesRegex(ValueError, 'outside'):
                render(directory, manifest, directory/'nested', study_sha256=pin)
            self.assertEqual(digest(manifest_path), saved)

            from pipeline.plot.study import verify_figures
            from pipeline.dataset import ROOT
            renderer = rendered['renderer']
            for file in ('pipeline/plot/study.py', 'pipeline/plot/study_views.py',
                         'pipeline/plot/style.py', 'config/plot.json', 'pipeline/plot/images.py'):
                self.assertEqual(renderer['sources'][file], digest(ROOT/file))
            self.assertEqual(verify_figures(output, saved, pin), rendered)
            with self.assertRaisesRegex(ValueError, 'digest mismatch'):
                verify_figures(output, '0'*64)
            with self.assertRaisesRegex(ValueError, 'different study'):
                verify_figures(output, saved, '0'*64)
            extra = figures/'pngs'/'extra.png'
            extra.touch()
            with self.assertRaisesRegex(ValueError, 'unexpected'):
                verify_figures(output, saved)
            extra.unlink()
            (figures/rendered['image_pairs'][0]['png']).write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'changed figure'):
                verify_figures(output, saved)

    def test_overlay_contains_independent_contrast_and_exact_pdf_selection(self):
        from test_balance_compare import balance, NAMES
        from pipeline.plot import study as plots
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            directory = base/'study'
            directory.mkdir()
            doc = balance()
            for i in (0, 2):
                doc['acceptance'] = 'both_eta4' if not i else 'both_unlimited'
                (directory/f'balance-{i}.json').write_text(json.dumps(doc))
            record = dict(tunes=NAMES, profiles=[0, 2], files={}, reference=NAMES[1])
            requested = ['profile-0-overlay-a-full-balance', 'profile-2-overlay-c-channels-421-mesons']
            options = dict(pages=requested, profiles=[2, 0], tunes=list(reversed(NAMES)))
            first, second = plots.catalogue(directory, record, **options)
            self.assertEqual([first.stem, second.stem], requested)
            self.assertIn('All trigger', second.metadata()['acceptance'])
            self.assertEqual(first.tunes, NAMES)
            fig = plots.figure(first)
            ax = fig.axes[1]
            self.assertEqual(ax.get_ylabel(), 'Tune − ref.')
            self.assertAlmostEqual(ax.containers[0].lines[0].get_ydata()[0], 1.)
            segment = ax.containers[0].lines[2][0].get_segments()[0]
            a, b = (panels[0].points[0] for panels in first.panels)
            self.assertAlmostEqual((segment[1][1]-segment[0][1])/2,
                                   (a['standard_error']**2 + b['standard_error']**2)**.5)
            self.assertGreater(a['standard_error'], 0)
            fig.clear()
            output = base/'target.pdf'
            plots.render(directory, record, output, **options)
            self.assertEqual(output.read_bytes().count(b'/Type /Page '), 2)
            single = list(plots.catalogue(directory, record, profiles=[0], tunes=[NAMES[1]]))
            self.assertTrue(all(page.stem.startswith('profile-0-tune-002-') for page in single))
            for invalid in (dict(tunes=['unknown']), dict(profiles=[1]), dict(pages=[requested[0]+'.pdf']),
                            dict(pages=requested, profiles=[2]), dict(tunes=[NAMES[0]], reference=NAMES[1]),
                            dict(pages=requested*2), dict(tunes=NAMES*2), dict(profiles=[0, 0])):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    list(plots.catalogue(directory, record, **invalid))


class StudyCatalogueTest(unittest.TestCase):
    def test_unresolved_projection_ratio_is_flagged(self):
        from pipeline.plot import study
        from pipeline.reduce.balance.projections import complements, estimate

        den = complements([10]*10)
        observed = estimate(complements([1]*10), den, 10, [])
        reference = estimate(complements([9, 1] + [0]*8), den, 10, [])
        self.assertEqual(reference['center_status'], 'AVAILABLE')
        point = study.contrast(observed, reference, projection=True, ratio=True)
        self.assertEqual(point['center'], 1.)
        self.assertIsNone(point['standard_error'])
        self.assertEqual(study.point_style(point), 'flagged')

    def test_projection_reference_policy_ignores_the_axis_title(self):
        from unittest.mock import Mock, patch
        from pipeline.plot import study as plots
        from pipeline.plot.study_views import projection_views

        point = dict(center=2., standard_error=0., delete_one=[2.]*10,
                     numerator=100, numerator_delete_one=[90]*10, reasons=[],
                     center_status='AVAILABLE', uncertainty_status='AVAILABLE', support_status='POPULATED')
        ref = dict(point, center_status='UNSTABLE_DENOMINATOR', uncertainty_status='WITHHELD_DENOMINATOR',
                   reasons=['DENOMINATOR_STATISTICALLY_UNRESOLVED'], standard_error=None)
        def panels(row):
            data = dict(multiplicity=[], spectra=[], correlations=[],
                        baryon_meson=[dict(row, class_id=0, trigger=421, os_baryon=-4122, os_meson=-421)],
                        summed_baryon_meson=[dict(row, trigger=421, quantity='baryon_to_meson')])
            return [panel for _, _, group in projection_views({}, data) for panel in group]

        page = plots.Page('overlay', 'Test', None, ('test', 'ref'), 'ref', {}, [panels(point), panels(ref)])
        for index, expected in enumerate((0., None)):
            for row in page.panels:
                row[index].axis = 'renamed' if index == 0 else 'activity'
            with patch.object(plots, '_classes', return_value=(['All'], 'Count')), \
                    patch.object(plots, 'draw', side_effect=lambda ax, pts, *a, **kw: drawn.append(dict(pts))):
                drawn = []
                plots._plot_panel(page, index, [Mock() for _ in range(3)], dict.fromkeys(page.tunes))
                self.assertEqual(drawn[-1][0]['standard_error'], expected)

    def test_duplicate_page_is_rejected_before_selection(self):
        from unittest.mock import patch
        from pipeline.plot.study import catalogue
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'balance-0.json').write_text('{}')
            record = dict(tunes=['sample'], profiles=[0], files={})
            views = [('share', 'First', []), ('share', 'Second', [])]
            with patch('pipeline.plot.study.balance_views', return_value=views):
                with self.assertRaisesRegex(ValueError, 'duplicate study figure'):
                    list(catalogue(root, record))

    def test_support_and_arbitrary_tune_pagination(self):
        from pipeline.plot.study import Page, point_style, _groups
        estimate = dict(center=0, standard_error=0, center_status='AVAILABLE')
        self.assertEqual(point_style(dict(estimate, support_status='ZERO_SUPPORT')), 'absent')
        self.assertEqual(point_style(dict(estimate, support_status='POPULATED')), 'open')
        self.assertEqual(point_style(dict(estimate, support_status='CANCELLED', standard_error=.3)), 'resolved')
        self.assertEqual(point_style(dict(estimate, reference_support_status='ABSENT')), 'absent')
        names = [f'{n} / variant' for n in range(8)]
        overlays = [group for key, group in _groups(names, dict(tunes=names), names[-1])
                    if key.startswith('overlay')]
        self.assertEqual(len(overlays), 3)
        self.assertTrue(all(names[-1] in group and len(group) <= 4 for group in overlays))
        self.assertEqual(set().union(*overlays), set(names))
        styles = {}
        for _, group in _groups(names, dict(tunes=names), names[-1]):
            page = Page('test', '', 0, group, None, dict(tunes=names), [])
            for name, style in page.styles().items():
                self.assertEqual(styles.setdefault(name, style), style)
        self.assertEqual(len(set(styles.values())), len(names))

    def test_legacy_zero_support_ratio_and_signed_beauty_channels(self):
        from test_balance_compare import balance, NAMES
        from pipeline.plot.study import catalogue, point_style
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            data = balance()
            for tune in data['tunes'].values():
                for row in tune['comparisons']:
                    for field in ('support_status', 'numerator_support_status', 'denominator_support_status'):
                        row.pop(field, None)
            (source/'balance-0.json').write_text(json.dumps(data))
            pages = {p.stem:p for p in catalogue(source, dict(tunes=NAMES, profiles=[0], files={}))}
            page = pages['profile-0-overlay-d-corrected-ratios-charm-baryons']
            channel = next(p for p in page.panels[0] if p.title == 'Associates -4122 / -4122')
            self.assertEqual(channel.points[0]['center'], 0)
            self.assertEqual(point_style(channel.points[0]), 'absent')
            page = pages['profile-0-overlay-d-raw-ratios-beauty-mesons']
            self.assertIn('Associates 541 / -541', page.metadata()['panels'])
            self.assertIn('profile-0-overlay-overview', pages)
            self.assertIn('profile-0-overlay-a-charge-weighted', pages)

    def test_projection_coverage_tail_alignment_and_saved_reference_statistics(self):
        from pipeline.reduce.balance import projections
        from pipeline.plot import study as plots
        from pipeline.analyze.selection import Selection
        import math

        def sample(bin_id):
            return projections.reduce_tune({('eta1', 0, 0, bin_id): [5]*10,
                                            ('eta4', 0, 0, bin_id): [5]*10},
                                           windows=Selection(trigger=None))
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            doc = dict(tunes={'a': sample(0), 'b': sample(3)}, events_per_tune=50,
                       selection=Selection(trigger=None).metadata(), axes=projections.AXES)
            (source/'projections.json').write_text(json.dumps(doc))
            record = dict(tunes=['a', 'b'], profiles=[], files=['projections.json'], reference='a')
            pages = {p.stem:p for p in plots.catalogue(source, record)}
            for suffix in ('spectra-pt-03', 'spectra-phi-03', 'spectra-flow-01', 'correlations-os-01',
                           'correlations-ss-01', 'correlations-os-minus-ss-01', 'summed-baryon-meson-01'):
                self.assertIn('overlay-'+suffix, pages)
            self.assertIn('η > 4', pages['overlay-spectra-flow-01'].metadata()['panels'])
            self.assertTrue(any('42 charm' in p.title for page in pages.values() for p in page.panels[0]))
            for panels in pages['overlay-projections-01'].panels:
                panels[1].axis = 'renamed multiplicity axis'
            a, b = plots._aligned(pages['overlay-projections-01'], 1)
            self.assertEqual(a[3]['support_status'], 'ABSENT')
            self.assertEqual(plots.contrast(b[3], a[3], projection=True)['center'], 1.)
            self.assertIsNone(plots.contrast(b[3], a[3], projection=True, ratio=True)['center'])
            varying = projections.complements(range(1, 11))
            row = projections.estimate(varying, projections.complements([10]*10), 55, [])
            diff = plots.contrast(row, row, projection=True)
            self.assertAlmostEqual(diff['standard_error'], math.sqrt(2)*row['standard_error'])
            ratio = plots.contrast(row, row, projection=True, ratio=True)
            self.assertEqual(ratio['center'], 1)
            self.assertGreater(ratio['standard_error'], 0)
