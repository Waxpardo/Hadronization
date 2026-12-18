"""End-to-end raw intake and relocation using a tiny genuine ROOT data set."""
from pathlib import Path
import contextlib
import importlib.util
import io
import json
import shutil
import subprocess
import tempfile
import unittest

from pipeline.epjc.study import main, verify, digest
from test_intake import fixture, ROOT


@unittest.skipUnless(ROOT and shutil.which('root-config'), 'needs ROOT and root-config')
class StudyTest(unittest.TestCase):
    def test_two_tunes_portable(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            raw = d/'raw'
            raw.mkdir()
            names = ['-shift', 'variant B']
            files = []
            for i, tune in enumerate(names):
                p = raw/f'{i}.root'
                fixture(p, tune, i)
                files.append(dict(tune=tune, events=3, path=p.name, sha256=digest(p)))
            manifest = d/'raw.json'
            manifest.write_text(json.dumps(dict(tunes=names, files=files)))
            out = d/'study'
            cmd = ['run', '--raw', str(raw), '--manifest', str(manifest),
                   '--sha256', digest(manifest), '--output', str(out), '--events-per-tune', '2']
            with self.assertRaises(SystemExit):
                main(cmd+['--reference', 'missing'])
            self.assertFalse(out.exists())
            figures = d/'plots'
            requested = ['profile-0-overlay-a-full-balance', 'overlay-spectra-pt-01']
            plotting = (importlib.util.find_spec('matplotlib') and
                        all(shutil.which(x) for x in ('gs', 'pdffonts', 'pdfinfo')))
            if plotting:
                cmd += ['--figures', str(figures), '--page', requested[0], '--page', requested[1]]
            self.assertEqual(main(cmd+['--reference=-shift']), 0)
            pin = digest(out/'manifest.json')
            moved = out.rename(d/'moved')
            record = verify(moved, pin)
            self.assertEqual(record['events_per_tune'], 2)
            self.assertEqual(record['tunes'], names)
            sources = record['software']['sources']
            self.assertIn('pipeline/epjc/estimator.py', sources)
            self.assertFalse(any('plot' in k or 'presentation' in k or 'figures' in k for k in sources))
            listing = ['plot', str(moved), '--sha256', pin, '--list', '--tune=-shift',
                       '--tune', names[1], '--reference', names[1], '--profile', '0']
            with contextlib.redirect_stdout(io.StringIO()) as text:
                self.assertEqual(main(listing), 0)
            listed = dict(line.split('\t', 1) for line in text.getvalue().splitlines())
            self.assertIn('profile-0-overlay-d-corrected-ratios-beauty-mesons', listed)
            self.assertEqual(json.loads(listed[requested[0]])['reference'], names[1])
            self.assertNotIn(requested[1], listed)
            if plotting:
                path = figures/'figures'/'manifest.json'
                receipt = json.loads(path.read_bytes())
                self.assertEqual(receipt['study_sha256'], pin)
                self.assertEqual([row['stem'] for row in receipt['image_pairs']], requested)
                for row in receipt['image_pairs']:
                    self.assertEqual(row['tunes'], names)
                    self.assertEqual(row['reference'], names[0])
                self.assertEqual(main(['verify-figures', str(figures), '--sha256', digest(path),
                                       '--study-sha256', pin]), 0)
            for name in ('projections.json', 'balance-0.json'):
                payload = json.loads((moved/name).read_bytes())
                self.assertEqual(set(payload['tunes']), set(names))
                for tune in names:
                    self.assertEqual(sum(payload['tunes'][tune]['block_events']), 2)
            with self.assertRaises(ValueError):
                verify(moved, '0'*64)
            contrasts = d/'contrasts.csv'
            self.assertEqual(main(['contrasts', str(moved), '--sha256', pin,
                                   '--reference='+names[0], '--output', str(contrasts)]), 0)
            self.assertEqual(digest(contrasts), record['files']['projection-comparisons.csv'])
            csv = moved/'balance-0.csv'
            csv.write_bytes(b'!' + csv.read_bytes()[1:])
            with self.assertRaises(ValueError):
                verify(moved, pin)


class StudyPreflightTest(unittest.TestCase):
    def test_page_requires_figures_before_intake(self):
        from unittest.mock import patch
        with patch('pipeline.epjc.study.run') as run, contextlib.redirect_stderr(io.StringIO()) as err:
            with self.assertRaises(SystemExit):
                main(['run', '--raw', 'missing', '--output', 'no-op', '--page', 'example'])
            self.assertIn('--page needs --figures', err.getvalue())
            run.assert_not_called()

    @unittest.skipUnless(importlib.util.find_spec('matplotlib'), 'needs Matplotlib')
    def test_run_pdf_includes_all_pages_and_study_plot_keeps_summary(self):
        from unittest.mock import patch

        # Two stored observables give two catalogue pages and one legacy summary page.
        point = dict(center=.7, standard_error=.1, center_status='AVAILABLE')
        group = dict(class_id=0, trigger_pdg=421, total=point, displayed_fraction=point)
        sample = dict(observables=[group], comparisons=[], block_events=[1]*10, thresholds=[list(reversed(range(10)))])
        balance = dict(acceptance='both_eta4', activity='a15_eta4', events_per_tune=10, tunes={'A': sample})

        def stage(command, *args):
            path = args[1] if command == 'balance-scan' else args[args.index('--output')+1]
            path.write_text('fixture')

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source, out = base/'input', base/'results'
            source.mkdir()
            manifest = source/'manifest.json'
            manifest.write_text(json.dumps(dict(tunes=['A'], expected_events_per_tune=10)))
            full, summary = base/'full.pdf', base/'summary.pdf'
            with patch('pipeline.epjc.study.stage', stage), patch('pipeline.epjc.study.provenance', return_value={}), \
                    patch('pipeline.epjc.study.analyse', return_value=balance):
                self.assertEqual(main(['run', '--analyzed', str(source), '--manifest', str(manifest),
                                       '--sha256', digest(manifest), '--balance-only', '--output', str(out),
                                       '--figures', str(full)]), 0)
            pin = digest(out/'manifest.json')
            public = base/'public.pdf'
            launcher = Path(__file__).resolve().parents[1]/'hadronization'
            subprocess.run([launcher, 'plot', 'render', '--results', out, '--sha256', pin,
                            '--output', public], check=True, timeout=30)
            self.assertEqual(main(['plot', str(out), '--sha256', pin, '--output', str(summary)]), 0)
            self.assertEqual(public.read_bytes().count(b'/Type /Page '), 2)
            self.assertEqual(full.read_bytes().count(b'/Type /Page '), 2)
            self.assertEqual(summary.read_bytes().count(b'/Type /Page '), 1)
