import gzip
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from pipeline.replay import (KEYS, check_balance, check_comparisons, check_figures, check_numerical,
                                  digest, render_verified)
from pipeline.plot.balance import INPUT, TABLES


class PaperParity(unittest.TestCase):
    def test_reject_unplotted_covariance_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / 'manifest.json').write_text(json.dumps({'trigger_comparison': {'sha256': 'pin'}}))
            results = [dict(points=[], covariance=[[value]]) for value in (1, 2)]
            with patch('pipeline.reduce.trigger_comparison.read', side_effect=results):
                with self.assertRaisesRegex(ValueError, 'trigger comparison differs in covariance'):
                    check_comparisons(folder, folder)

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

    def test_balance_replay_checks_leaves_and_tables_against_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp)/'old', Path(tmp)/'new'
            for folder in (old, new):
                (folder/'tables').mkdir(parents=True)
                for table in TABLES:
                    (folder/'tables'/(table+'.csv')).write_text('center')
                record = dict(source=folder.name, comparisons=[dict(center=1, delete_one=[1]*10)])
                (folder/INPUT).write_bytes(gzip.compress(json.dumps(record).encode()))
            check_balance(old, new)
            (new/'tables/partners.csv').write_text('different')
            with self.assertRaisesRegex(ValueError, 'partners'):
                check_balance(old, new)
            record['comparisons'][0]['delete_one'][1] = 0
            (new/INPUT).write_bytes(gzip.compress(json.dumps(record).encode()))
            with self.assertRaisesRegex(ValueError, 'comparisons'):
                check_balance(old, new)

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

    def test_both_companions_are_fresh_and_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = dict(root=dict(root_sha256='root',value_sha256='value'),
                          family_products=dict(manifest_sha256='family'))
            pins = dict(trigger_comparison=dict(recipe_sha256='6c3cb401d5873d9dd3077f233d78a0e1941cde8db4d7be42b26f292dba77a1b1'),
                        baryon_meson_comparison=dict(recipe_sha256='ffdc15927b06959c73566f592cf7a0f99a7b12f24cd0687df9ebba6e67c46040'))
            manifest = root/'manifest.json'
            manifest.write_text(json.dumps(pins))
            def generate(*args):
                if args[0]=='reduce':
                    args[-1].write_text(args[1])
            with patch('pipeline.replay.stage',side_effect=generate) as stage:
                render_verified(root, report, root, root/'plot.json', root, root/'output')
                self.assertEqual([call.args[1] for call in stage.call_args_list],
                    ['compare-triggers','compare-baryon-meson','render-cold'])
                args = stage.call_args.args
                for name in ('trigger','baryon-meson'):
                    path = args[args.index('--'+name+'-comparison-root')+1]
                    self.assertEqual(digest(path),args[args.index('--expected-'+name+'-comparison-sha256')+1])
                self.assertEqual(args[args.index('--family-manifest-sha256')+1],'family')
                pins['trigger_comparison']['recipe_sha256']='changed'
                manifest.write_text(json.dumps(pins))
                with self.assertRaisesRegex(ValueError,'recipe differs'):
                    render_verified(root, report, root, root/'plot.json', root, root/'output')

    def test_required_balance_is_separate_from_historical_parity(self):
        from pipeline.plot.balance import PAGES
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'pdfs').mkdir()
            (root/'pngs').mkdir()
            with gzip.open(root/'drawing-record.tsv.gz','wb') as f:
                f.write(b'header\nPAGE\n')
            pairs = []
            for name in [f'{i}.pdf' for i in range(71)] + list(PAGES):
                pair = dict(pdf='pdfs/'+name, png='pngs/'+Path(name).stem+'.png')
                for path in pair.values():
                    (root/path).write_bytes(b'page')
                pairs.append(pair)
            manifest = dict(state='COMPLETE', balance=dict(pages=list(PAGES)), image_pairs=pairs)
            def write():
                (root/'manifest.json').write_text(json.dumps(manifest))
            write()
            self.assertEqual(check_figures(root, root, require_balance=True),dict(pdf=71,png=71))
            original = pairs.pop(0)
            write()
            with self.assertRaisesRegex(ValueError, 'historical'):
                check_figures(root, root, require_balance=True)
            pairs.append(original)
            pairs.pop(-2)
            write()
            with self.assertRaisesRegex(ValueError, 'balance'):
                check_figures(root, root, require_balance=True)
