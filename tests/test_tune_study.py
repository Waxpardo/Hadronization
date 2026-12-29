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

from pipeline.study import check_windows, main, verify, digest
from pipeline.analyze.selection import Selection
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
                cmd += ['--figures', str(figures), '--page', requested[0]+'.png', '--page', requested[1]+'.pdf']
            self.assertEqual(main(cmd+['--reference=-shift']), 0)
            pin = digest(out/'manifest.json')
            moved = out.rename(d/'moved')
            record = verify(moved, pin)
            self.assertEqual(record['events_per_tune'], 2)
            self.assertEqual(record['tunes'], names)
            sources = record['software']['sources']
            self.assertIn('pipeline/reduce/balance/estimator.py', sources)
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
    def test_activity_bounds_checked_in_scan_and_saved_study(self):
        from pipeline import study
        from test_balance_sample import sample

        requested = Selection(activity=(1.5, 2.))
        wrong = Selection(activity=(2., 3.))
        header = '#windows\t-4\t4\t-4\t4\t2:3\n'
        for profile in (0, 1, 2):
            with self.subTest(profile=profile):
                with self.assertRaisesRegex(ValueError, 'count windows'):
                    stream = io.StringIO(header + sample([100]*10).read())
                    study.analyse(stream, ['alpha'], 1000, profile, requested=requested)
                # The original default profiles legitimately omitted explicit bounds.
                default = dict(acceptance=Selection().profile(profile).name(), activity='a15_eta4')
                check_windows(default, Selection(), profile)
                with self.assertRaisesRegex(ValueError, 'balance windows'):
                    check_windows(default, requested, profile)

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d/'input.json').write_text('{}')
            (d/'balance-0.csv').write_text('center')
            document = dict(acceptance=wrong.name(), activity=wrong.field, selection=wrong.metadata())
            (d/'balance-0.json').write_text(json.dumps(document))
            manifest = d/'manifest.json'
            for projections in (False, True):
                if projections:
                    (d/'projections.json').write_text(json.dumps(dict(selection=requested.metadata())))
                files = study.inventory(d)
                manifest.write_text(json.dumps(dict(
                    schema=study.SCHEMA, profiles=[0], reference=None, input_kind='analyzed',
                    files=files, selection=requested.metadata(), input_sha256=files['input.json'],
                    analyzed_sha256=files['input.json'], projection_counts_sha256='a'*64 if projections else None)))
                with self.assertRaisesRegex(ValueError, 'balance windows'):
                    verify(d, digest(manifest))

    def test_page_requires_figures_before_intake(self):
        from unittest.mock import patch
        with patch('pipeline.study.run') as run, contextlib.redirect_stderr(io.StringIO()) as err:
            with self.assertRaises(SystemExit):
                main(['run', '--raw', 'missing', '--output', 'no-op', '--page', 'example'])
            self.assertIn('--page needs --figures', err.getvalue())
            self.assertIn('usage: hadronization study run ', err.getvalue())
            run.assert_not_called()

    @unittest.skipUnless(importlib.util.find_spec('matplotlib'), 'needs Matplotlib')
    def test_run_pdf_includes_all_pages_and_study_plot_keeps_summary(self):
        from unittest.mock import patch
        from test_balance_sample import sample
        from pipeline.plot.study import catalogue

        def stage(command, *args):
            self.assertEqual(command, 'balance-scan')
            args[1].write_text(sample([1]*10, ['A']).read())

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source, out = base/'input', base/'results'
            source.mkdir()
            manifest = source/'manifest.json'
            manifest.write_text(json.dumps(dict(tunes=['A'], expected_events_per_tune=10)))
            full, summary = base/'full.pdf', base/'summary.pdf'
            with patch('pipeline.study.stage', stage), patch('pipeline.study.provenance', return_value={}):
                self.assertEqual(main(['run', '--analyzed', str(source), '--manifest', str(manifest),
                                       '--sha256', digest(manifest), '--balance-only', '--output', str(out),
                                       '--figures', str(full)]), 0)
            pin = digest(out/'manifest.json')
            public = base/'public.pdf'
            launcher = Path(__file__).resolve().parents[1]/'hadronization'
            subprocess.run([launcher, 'plot', 'render', '--results', out, '--sha256', pin,
                            '--output', public], check=True, timeout=30)
            self.assertEqual(main(['plot', str(out), '--sha256', pin, '--output', str(summary)]), 0)
            pages = len(list(catalogue(out, verify(out, pin))))
            self.assertGreater(pages, 1)
            self.assertEqual(public.read_bytes().count(b'/Type /Page '), pages)
            self.assertEqual(full.read_bytes().count(b'/Type /Page '), pages)
            self.assertEqual(summary.read_bytes().count(b'/Type /Page '), 1)


class StudyConsistencyTest(unittest.TestCase):
    def test_resealed_members_match_requested_study(self):
        from pipeline import study
        from pipeline.plot.study_views import balance_views
        from pipeline.reduce.balance.compare import comparison_rows
        from pipeline.reduce.balance.projections import AXES, reduce_tune
        from pipeline.reduce.balance.sample import HEADER

        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)/'study'
            directory.mkdir()
            (directory/'input.json').write_text(json.dumps(dict(tunes=['A'], expected_events_per_tune=10)))
            (directory/'balance-1.csv').write_text('center')
            cuts = list(range(10))
            sample = dict(block_events=[1]*10, thresholds=[cuts[::-1]]*11)
            common = dict(tunes={'A': sample}, events_per_tune=10, fixed_nch=cuts)
            balance = dict(common, schema='hadronization_sample_balance_v1', counts_sha256='a'*64,
                           acceptance='associate_unlimited', activity='a15_eta4')
            projection = dict(common, schema='hadronization_sample_projections_v1',
                              projections_sha256='b'*64, axes=AXES)
            manifest = directory/'manifest.json'

            def seal(bal, proj):
                (directory/'balance-1.json').write_text(json.dumps(bal))
                if proj:
                    (directory/'projections.json').write_text(json.dumps(proj))
                files = study.inventory(directory)
                manifest.write_text(json.dumps(dict(
                    schema=study.SCHEMA, profiles=[1], reference=None, input_kind='analyzed',
                    files=files, input_sha256=files['input.json'], analyzed_sha256=files['input.json'],
                    tunes=['A'], events_per_tune=10, fixed_nch=cuts, counts_sha256='a'*64,
                    projection_counts_sha256='b'*64 if proj else None)))
                return digest(manifest)

            # Full members are required for successful verification, even when
            # the inventory and all of the reduction headers already agree.
            counts = ['\t'.join(HEADER)] + [f'A\t{i}\t1\t0\t0\t0\t1' for i in range(1, 11)]
            actual = study.analyse(io.StringIO('\n'.join(counts)), ['A'], 10, 1, cuts)
            actual['counts_sha256'] = 'a'*64
            valid = dict(projection, tunes={'A': reduce_tune({
                ('eta1',0,0,0): [1]*10, ('eta4',0,0,0): [1]*10}, cuts)})
            for member in ('balance', 'projection'):
                changes = [('schema', dict(schema='wrong')), ('tune domain', dict(tunes={'B': sample})),
                           ('events_per_tune', dict(events_per_tune=20)), ('fixed_nch', dict(fixed_nch=None)),
                           ('block exposure', dict(tunes={'A': dict(sample, block_events=[2]*10)})),
                           ('fixed thresholds', dict(tunes={'A': dict(sample, thresholds=[cuts]*11)}))]
                if member == 'balance':
                    changes.extend([('counts_sha256', dict(counts_sha256='b'*64)),
                                    ('profile', dict(acceptance='both_eta4')),
                                    ('profile', dict(profile=0))])
                else:
                    changes.append(('projections_sha256', dict(projections_sha256='a'*64)))
                for error, change in changes:
                    with self.subTest(member=member, error=error):
                        pin = (seal(dict(balance, **change), projection) if member == 'balance'
                               else seal(actual, dict(projection, **change)))
                        with self.assertRaisesRegex(ValueError, error):
                            verify(directory, pin)

            output = Path(tmp)/'contrasts.csv'
            balance = actual
            for proj, error in ((valid, 'at least two tunes'), (None, 'without --balance-only')):
                if proj is None:
                    (directory/'projections.json').unlink()
                pin = seal(balance, proj)
                verify(directory, pin)
                with contextlib.redirect_stderr(io.StringIO()) as stderr, self.assertRaises(SystemExit):
                    main(['contrasts', str(directory), '--sha256', pin, '--output', str(output), '--reference', 'A'])
                self.assertIn(error, stderr.getvalue())
                self.assertFalse(output.exists())

            # An older manifest without a CSV policy still requires its CSVs.
            (directory/'balance-1.csv').unlink()
            with self.assertRaisesRegex(ValueError, 'study members'):
                verify(directory, seal(balance, None))
            record = json.loads(manifest.read_bytes())
            for policy in (0, 'false', None):
                manifest.write_text(json.dumps(dict(record, include_csv=policy)))
                with self.assertRaisesRegex(ValueError, 'CSV policy'):
                    verify(directory, digest(manifest))
            manifest.write_text(json.dumps(dict(record, include_csv=False)))
            verify(directory, digest(manifest))

            # Construct new pins so inventory matching cannot mask bad tables.
            hist = valid['tunes']['A']['multiplicity']
            hist.append(hist[0])
            seal(balance, valid)
            record = json.loads(manifest.read_bytes())
            manifest.write_text(json.dumps(dict(record, include_csv=False)))
            with self.assertRaisesRegex(ValueError, 'duplicate projection'):
                verify(directory, digest(manifest))
            (directory/'projections.json').unlink()

            # Deferred export, CSV and figures must apply the same checks.
            invalid = balance['tunes']['A']['observables'][0]['total']
            invalid.update(center=1, center_status='AVAILABLE', standard_error=1, variance=1,
                           uncertainty_status='AVAILABLE_ZERO_DISPERSION', delete_one=[None]*10)
            for rows in (balance_views(balance, 'A'), comparison_rows(balance)):
                with self.assertRaisesRegex(ValueError, 'estimate precision'):
                    list(rows)
            seal(balance, None)
            record = json.loads(manifest.read_bytes())
            manifest.write_text(json.dumps(dict(record, include_csv=False)))
            with self.assertRaisesRegex(ValueError, 'estimate precision'):
                verify(directory, digest(manifest))

    def test_signed_blocks_trigger_exposure_and_deletions(self):
        from pipeline import study
        from pipeline.reduce.balance import projections, sample

        # Ten triggers include those without partners. The mixed Bc counts for
        # full charm balance only. The Lambda_b OS meson has positive PDG.
        counts = ['\t'.join(sample.HEADER)]
        sidecar = ['\t'.join(projections.HEADER)]
        for b in range(1, 11):
            for t, a, n in [(0, 0, 10), (421, 0, 10), (421, -421, 4), (421, 421, 1),
                            (421, -541, 1), (521, 0, 7), (5122, 0, 1), (5122, 521, 1)]:
                counts.append(f'A\t{b}\t0\t2\t{t}\t{a}\t{n}')
            for kind in ('eta1', 'eta4'):
                sidecar.append(f'A\t{b}\t{kind}\t0\t0\t2\t10')
            for t, n in [(421, 10), (521, 7), (5122, 1)]:
                sidecar.append(f'A\t{b}\ttrigger\t{t}\t0\t0\t{n}')
            for t, a, sign, n in [(421, -421, 'os', 4), (421, 421, 'ss', 1), (5122, 521, 'os', 1)]:
                sidecar.extend([f'A\t{b}\tfine_pair\t{t}\t{a}\t0\t{n}',
                                f'A\t{b}\tratio_pair\t{t}\t{a}\t2\t{n}',
                                f'A\t{b}\t{sign}\t{t}\t0\t0\t{n}',
                                f'A\t{b}\t{sign}\t{t}\t{-421 if t == 421 else 521}\t0\t{n}'])
        with tempfile.TemporaryDirectory() as tmp:
            raw, extra = Path(tmp)/'counts', Path(tmp)/'sidecar'
            raw.write_text('\n'.join(counts))
            extra.write_text('\n'.join(sidecar))
            scan = study.check_scan(raw, extra, Selection())
            # Moving a lone trigger preserves both the pooled exposure and all yields.
            extra.write_text(extra.read_text().replace('A\t1\ttrigger\t521\t0\t0\t7', 'A\t1\ttrigger\t521\t0\t0\t8')
                             .replace('A\t2\ttrigger\t521\t0\t0\t7', 'A\t2\ttrigger\t521\t0\t0\t6'))
            with self.assertRaisesRegex(ValueError, 'trigger blocks'):
                study.check_scan(raw, extra, Selection())

        balance = sample.analyse(io.StringIO('\n'.join(counts)), ['A'], 100)
        output = io.StringIO()
        projections.write_document(io.StringIO('\n'.join(sidecar)), output, 'fixture')
        document = json.loads(output.getvalue())
        study.cross_check(balance, document, scan)
        partners = balance['tunes']['A']['partners']
        partner = next(p for p in partners if p['class_id'] == 0 and
                       (p['trigger_pdg'], p['associate_pdg']) == (421, -421))
        blocks = partner['blocks_os_ss_trigger']
        for change in ([[7, 1, 10], [1, 1, 10]], [[5, 2, 10], [4, 1, 10]],
                       [[4, 1, 11], [4, 1, 9]]):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'blocks differ'):
                blocks[:2] = change
                study.cross_check(balance, document, scan)
        study.cross_check(dict(balance, acceptance='associate_unlimited'), document, scan)
        blocks[:2] = [[4, 1, 10], [4, 1, 10]]
        rows = document['tunes']['A']['correlations']
        for component in ('OS', 'SS', 'OS_MINUS_SS'):
            row = next(r for r in rows if (r['trigger'], r['os_associate'], r['component']) ==
                       (421, -421, component))
            row['numerator_delete_one'][-1] += 1
            with self.assertRaisesRegex(ValueError, 'angular ' + component):
                study.cross_check(balance, document, scan)
            row['numerator_delete_one'][-1] -= 1
        partners.remove(partner)
        with self.assertRaisesRegex(ValueError, 'missing signed balance'):
            study.cross_check(balance, document, scan)
        partners.append(partner)
        rows[:] = [r for r in rows if (r['trigger'], r['os_associate']) != (421, -421)]
        with self.assertRaisesRegex(ValueError, 'correlations domain'):
            study.cross_check(balance, document, scan)

    def test_scan_preserves_signed_pairs_and_events_by_activity(self):
        from pipeline import study
        from pipeline.reduce.balance import projections, sample

        windows = Selection(activity=1)
        header = '#windows\t-4\t4\t-4\t4\t1'
        counts = [header, '\t'.join(sample.HEADER)]
        for nch, events, os, ss in [(2, 4, 1, 2), (3, 5, 2, 1)]:
            for t, a, n in [(0, 0, events), (421, 0, 4), (421, -421, os), (421, 421, ss)]:
                counts.append(f'A\t1\t0\t{nch}\t{t}\t{a}\t{n}')
        channels = {('eta1', 0, 0): (4, 5), ('ratio_pair', 421, -421): (1, 2),
                    ('ratio_pair', 421, 421): (2, 1)}
        with tempfile.TemporaryDirectory() as tmp:
            raw, extra = Path(tmp)/'counts', Path(tmp)/'sidecar'
            raw.write_text('\n'.join(counts))
            for moved in (None, *channels):
                sidecar = [header, '\t'.join(projections.HEADER), 'A\t1\teta4\t0\t0\t3\t9',
                           'A\t1\ttrigger\t421\t0\t0\t8', 'A\t1\tfine_pair\t421\t-421\t0\t3',
                           'A\t1\tfine_pair\t421\t421\t0\t3']
                # Exchange populated bins while preserving each signed block total.
                for key, values in channels.items():
                    kind, t, a = key
                    for nch, n in enumerate(values[::-1] if key == moved else values, 2):
                        sidecar.append(f'A\t1\t{kind}\t{t}\t{a}\t{nch}\t{n}')
                extra.write_text('\n'.join(sidecar))
                if moved is None:
                    study.check_scan(raw, extra, windows)
                else:
                    with self.subTest(moved=moved), self.assertRaisesRegex(ValueError, 'activity'):
                        study.check_scan(raw, extra, windows)

    def test_numerical_identity_and_publication_guard(self):
        from unittest.mock import patch
        from pipeline import study
        from test_balance_sample import sample

        with tempfile.TemporaryDirectory() as tmp, patch('subprocess.check_output', return_value='ROOT'):
            base = Path(tmp)
            root = base/'checkout'
            for name in ('pipeline', 'config'):
                shutil.copytree(study.ROOT/name, root/name)
            source = base/'source'
            source.mkdir()
            manifest = source/'manifest.json'
            manifest.write_text(json.dumps(dict(tunes=['alpha'], expected_events_per_tune=10)))
            cmd = ['run', '--analyzed', str(source), '--manifest', str(manifest),
                   '--sha256', digest(manifest), '--balance-only', '--output']
            model = root/'pipeline/query/model.py'

            def stage(command, *args):
                self.assertEqual(command, 'balance-scan')
                args[1].write_text(sample([1]*10).read())
                if change:
                    model.write_text(model.read_text() + '\n')

            with patch.object(study, 'ROOT', root), patch.object(study, 'stage', stage):
                original = study.provenance()
                for name in ('pipeline/query/model.py', 'pipeline/locations.py', 'config/study.json',
                             'pipeline/plot/study_views.py'):
                    path = root/name
                    before = path.read_bytes()
                    path.write_bytes(before + b'\n')
                    current = study.provenance()
                    if 'plot' in name:
                        self.assertEqual(current, original)
                    else:
                        self.assertEqual(current['sources'][name], digest(path))
                        self.assertNotEqual(current, original)
                    path.write_bytes(before)
                change = False
                previous = base/'previous'
                main([*cmd, str(previous)])
                pin = digest(previous/'manifest.json')
                change = True
                with contextlib.redirect_stderr(io.StringIO()) as error, self.assertRaises(SystemExit):
                    main([*cmd, str(base/'next')])
                self.assertIn('dependencies changed', error.getvalue())
                self.assertFalse((base/'next').exists())
                self.assertEqual(verify(previous, pin)['software'], original)
