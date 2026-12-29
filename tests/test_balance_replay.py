import gzip
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from pipeline.replay import (KEYS, check_population, check_support, check_balance, check_comparisons, check_figures, check_numerical,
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

    def test_population_guard_checks_hidden_counts_and_source_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            before, after = Path(tmp)/'before', Path(tmp)/'after'
            before.mkdir()
            after.mkdir()
            record = dict(analyzed_source_scientific_content_digests=['source'],
                          lineage_selected_members_sha256='domain',
                          raw_origin_closure_diagnostics=[11], event_block_moments=[1],
                          all_selected_pair_population_proof=dict(
                              blocks=[dict(zero_partner_triggers=7)], species_counts=[2],
                              scanned_profile_ids=['inclusive'], collection_index_sha256='old'))
            (before/'native-run-receipt.json').write_text(json.dumps(record))
            target = after/'native-run-receipt.json'
            proof = record['all_selected_pair_population_proof']
            proof['collection_index_sha256'] = 'new'
            target.write_text(json.dumps(record))
            check_population(before, after)
            proof['blocks'][0]['zero_partner_triggers'] += 1
            target.write_text(json.dumps(record))
            with self.assertRaisesRegex(ValueError, 'blocks'):
                check_population(before, after)
            record['analyzed_source_scientific_content_digests'] = ['changed']
            target.write_text(json.dumps(record))
            with self.assertRaisesRegex(ValueError, 'analyzed_source'):
                check_population(before, after)

    def test_replay_check_detects_missing_support_and_edited_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            config = directory/'analysis.json'
            config.write_text('{}')
            def member(name):
                file = directory/name
                file.write_bytes(b'fixture')
                return dict(path=str(file), bytes=7)
            shard = {k: member(k) for k in ('metadata', 'query_root', 'workspace_manifest')}
            index = dict(analysis_sha256=digest(config), shards=[shard],
                         partitions=[dict(root=member('merged'))])
            self.assertFalse(check_support(index)['bulk_root_hashes_verified'])
            config.write_text('changed')
            with self.assertRaisesRegex(ValueError, 'analysis differs'):
                check_support(index)
            (directory/'query_root').unlink()
            with self.assertRaisesRegex(ValueError, 'query_root'):
                check_support(index)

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
        from pipeline.plot import balance
        from pipeline.plot.balance import PAPER_PAGES, RENDER_PAGES

        def write(folder, manifest):
            (folder/'manifest.json').write_text(json.dumps(manifest))

        def fixture(folder, pages):
            (folder/'pdfs').mkdir(parents=True)
            (folder/'pngs').mkdir()
            with gzip.open(folder/'drawing-record.tsv.gz', 'wb') as f:
                f.write(b'header\nPAGE\n')
            pairs = []
            for name in [f'{i}.pdf' for i in range(71)] + list(pages):
                pair = dict(pdf='pdfs/'+name, png='pngs/'+Path(name).stem+'.png')
                for path in pair.values():
                    (folder/path).write_bytes(b'page')
                pairs.append(pair)
            manifest = dict(state='COMPLETE', balance=dict(pages=list(pages)), image_pairs=pairs)
            write(folder, manifest)
            return manifest

        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp)/'published', Path(tmp)/'fresh'
            fixture(old, PAPER_PAGES)
            manifest = fixture(new, RENDER_PAGES)
            with patch.object(balance, 'PAGES', (*balance.PAGES, 'balancing.future.pdf')):
                self.assertEqual(check_figures(old, new, require_balance=True), dict(pdf=71, png=71))
            for wrong in (old, new):
                with self.assertRaisesRegex(ValueError, 'balance'):
                    check_figures(wrong, wrong, require_balance=True)
            names = manifest['balance']['pages']
            for replacement in (names[:-1], [*names[:-1], names[-2]], [*names[:-1], 'balancing.future.pdf']):
                manifest['balance']['pages'] = replacement
                write(new, manifest)
                with self.assertRaisesRegex(ValueError, 'balance'):
                    check_figures(old, new, require_balance=True)
            manifest['balance']['pages'] = names
            pairs = manifest['image_pairs']
            original = pairs.pop(0)
            write(new, manifest)
            with self.assertRaisesRegex(ValueError, 'historical'):
                check_figures(old, new, require_balance=True)
            pairs.insert(0, original)
            pairs.pop()
            write(new, manifest)
            with self.assertRaisesRegex(ValueError, 'balance'):
                check_figures(old, new, require_balance=True)
