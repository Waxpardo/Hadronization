import gzip
import json
from pathlib import Path
import tempfile
import unittest

from pipeline.epjc.replay import KEYS, check_figures, check_numerical, digest


class PaperParity(unittest.TestCase):
    def test_numerical_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p/'numerics.root').write_bytes(b'data')
            expected = {key: 1 for key in KEYS}
            actual = dict(expected, root={'root_sha256': digest(p/'numerics.root')})
            (p/'report.json').write_text(json.dumps(actual))
            check_numerical(expected, p)
            with self.assertRaisesRegex(ValueError, 'points'):
                check_numerical(dict(expected, points=2), p)
            (p/'numerics.root').write_bytes(b'edit')
            with self.assertRaisesRegex(ValueError, 'digest'):
                check_numerical(expected, p)

    def test_drawing_and_byte_equality_are_distinct(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp)/'old', Path(tmp)/'new'
            for path in (old, new):
                path.mkdir()
                pairs = [dict(pdf=f'{i}.pdf', png=f'{i}.png') for i in range(71)]
                for pair in pairs:
                    for name in pair.values():
                        (path/name).write_text(name)
                (path/'manifest.json').write_text(json.dumps(dict(state='COMPLETE',image_pairs=pairs)))
                with gzip.open(path/'drawing-record.tsv.gz', 'wt') as f:
                    f.write('drawing\t' + path.name + '\nPAGE\tdata')
            (new/'1.pdf').write_text('new metadata')
            self.assertEqual(check_figures(old,new),dict(pdf=70,png=71))
            with gzip.open(new/'drawing-record.tsv.gz', 'wt') as f:
                f.write('drawing\tnew\nPAGE\tdifferent')
            with self.assertRaisesRegex(ValueError, 'drawing'):
                check_figures(old,new)
