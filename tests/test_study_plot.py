import importlib.util
import hashlib
import json
from pathlib import Path
import tempfile
import unittest


@unittest.skipUnless(importlib.util.find_spec('matplotlib'), 'rendering requires Matplotlib')
class StudyPlotTest(unittest.TestCase):
    def test_summary_with_fixed_classes_and_projections(self):
        from pipeline.epjc.study_plot import render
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
        from pipeline.epjc import study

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
            balance = dict(tunes={tune: tune_data}, selection=cuts, events_per_tune=60, fixed_nch=None)
            projections = dict(multiplicity=[dict(activity='a15_custom', bin=0, **available)],
                               correlations=[], spectra=[], baryon_meson=[])
            (directory/'balance-1.json').write_text(json.dumps(balance))
            (directory/'balance-1.csv').write_text('center\n0.78\n')
            (directory/'input.json').write_text('{}')
            (directory/'projections.json').write_text(json.dumps(dict(
                tunes={tune: projections}, selection=cuts, events_per_tune=60)))
            files = study.inventory(directory)
            manifest = dict(schema=study.SCHEMA, selection=cuts, input_kind='analyzed',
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

            from pipeline.epjc.study_plot import render
            saved = digest(manifest_path)
            with self.assertRaisesRegex(ValueError, 'new figure directory'):
                render(directory, manifest, output, study_sha256=pin)
            with self.assertRaisesRegex(ValueError, 'outside'):
                render(directory, manifest, directory/'nested', study_sha256=pin)
            self.assertEqual(digest(manifest_path), saved)
