"""End-to-end raw intake and relocation using a tiny genuine ROOT data set."""
from pathlib import Path
import json
import shutil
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
            names = ['custom-A', 'variant B']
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
            self.assertEqual(main(cmd+['--reference', 'custom-A']), 0)
            pin = digest(out/'manifest.json')
            moved = out.rename(d/'moved')
            record = verify(moved, pin)
            self.assertEqual(record['events_per_tune'], 2)
            self.assertEqual(record['tunes'], names)
            for name in ('projections.json', 'balance-0.json'):
                payload = json.loads((moved/name).read_bytes())
                self.assertEqual(set(payload['tunes']), set(names))
                for tune in names:
                    self.assertEqual(sum(payload['tunes'][tune]['block_events']), 2)
            with self.assertRaises(ValueError):
                verify(moved, '0'*64)
            contrasts = d/'contrasts.csv'
            self.assertEqual(main(['contrasts', str(moved), '--sha256', pin,
                                   '--reference', names[0], '--output', str(contrasts)]), 0)
            self.assertEqual(digest(contrasts), record['files']['projection-comparisons.csv'])
            csv = moved/'balance-0.csv'
            csv.write_bytes(b'!' + csv.read_bytes()[1:])
            with self.assertRaises(ValueError):
                verify(moved, pin)
