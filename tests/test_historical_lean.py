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
