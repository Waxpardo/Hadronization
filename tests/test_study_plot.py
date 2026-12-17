import importlib.util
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
