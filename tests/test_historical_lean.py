"""Small source-identity controls; no full historical replay."""
import tempfile,unittest
from pathlib import Path
from pipeline.plot import historical

class HistoricalSource(unittest.TestCase):
 def test_index_and_refuse_wrong_bundle(self):
  paths=historical.index();self.assertEqual(len(paths),71)
  with tempfile.TemporaryDirectory() as name:
   p=Path(name).resolve()/'wrong.tar.gz';p.write_bytes(b'wrong')
   with self.assertRaisesRegex(ValueError,'bundle missing or wrong'):historical.material(p,True,paths)
 def test_requires_explicit_historical_source(self):
  with self.assertRaises(SystemExit):historical.parser().parse_args(['--work-dir','/tmp/work','--receipt','/tmp/receipt'])


class HistoricalPublishedView(unittest.TestCase):
    def test_original_manifest_selects_exact_verified_members(self):
        from unittest.mock import patch
        from pipeline.results import SavedResults
        from test_release import minimal_package

        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary).resolve()
            checkout = base / 'repo'
            accepted = checkout / 'data/accepted'
            published = checkout / 'data/results'
            names = ['figures/manifest.json', 'figures/pdfs/a.pdf']
            for directory in (accepted, published):
                (directory / 'figures/pdfs').mkdir(parents=True)
                (directory / names[1]).write_bytes(b'original')
            old_pin = minimal_package(accepted, [names[1]], "original")
            figure_pin = historical.sha(accepted / names[0])
            (accepted / names[1]).unlink()
            (published / 'new.pdf').write_bytes(b'new')
            new_pin = minimal_package(published, [names[1], "new.pdf"], "expanded")
            saved = SavedResults(published, new_pin)
            with patch.multiple(historical, ROOT=checkout, FIGURE_SHA=figure_pin,
                                ACCEPTED_SHA256=old_pin, PUBLISHED_SHA256=new_pin):
                with historical.accepted_view(saved, base) as original:
                    self.assertEqual(original.manifest_sha, old_pin)
                    self.assertEqual(original.verify_bytes(), 3)
                    self.assertTrue(original.directory.is_relative_to(base))
                    self.assertFalse(original.directory.is_relative_to(checkout))
                    self.assertFalse(original.file(names[1]).samefile(published / names[1]))
                    with historical.accepted_view(original, base) as legacy:
                        self.assertIs(legacy, original)
                self.assertFalse(original.directory.exists())
                self.assertEqual(saved.verify_bytes(), 4)
                (published / names[1]).write_bytes(b'tampered')
                with self.assertRaisesRegex(ValueError, 'differs from its pin'):
                    with historical.accepted_view(saved, base):
                        self.fail('modified published member was admitted')
