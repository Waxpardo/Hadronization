import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline.plot import balance as workflow
from pipeline.plot.balance import INPUT, PAPER_PAGES, ROLE, TABLES, digest
from pipeline.plot import run as plot
from pipeline.reduce.balance import observables
from pipeline.reduce.balance.estimator import Series, result
from pipeline.results import SavedResults


class BalanceFigures(unittest.TestCase):
    def test_archived_page_list_needs_no_live_renderer(self):
        with patch.dict(sys.modules, {"pipeline.plot.balance": None}):
            self.assertEqual(SavedResults().roles()[ROLE], list(PAPER_PAGES))

    def test_bound_companion_and_table_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('pdfs', 'pngs', 'tables'):
                (root/name).mkdir()
            for page in PAPER_PAGES:
                (root/'pdfs'/page).write_bytes(b'pdf')
                (root/'pngs'/Path(page).with_suffix('.png')).write_bytes(b'png')
            source = dict(root_sha256='physical', numerical_package_manifest_sha256='numerical',
                          science_content_sha256='science')
            (root/INPUT).write_bytes(gzip.compress(json.dumps(dict(source=source)).encode()))
            tables = {name:[dict(value=2)] for name in TABLES}
            for name in TABLES:
                (root/'tables'/(name+'.csv')).write_bytes(workflow.encode(tables[name], name))
            record = workflow.binding(root, source)
            with patch.object(workflow, 'table_rows', return_value=tables), \
                    patch.object(workflow, 'standardized', return_value=tables['standardized']):
                workflow.verify_members(root, record, 'physical', 'numerical')
                for pages in (record['pages'][1:], record['pages'][1:]+[record['pages'][1]],
                              record['pages'][1:]+['balancing.new.pdf']):
                    with self.assertRaisesRegex(ValueError, 'binding differs'):
                        workflow.verify_members(root, dict(record, pages=pages), 'physical', archived=True)
                with self.assertRaisesRegex(ValueError, 'collection pins differ'):
                    workflow.verify_members(root, record, 'physical', collection_sha='new-merge')
                with patch.object(workflow, 'source_pins', return_value={'presentation': 'changed'}):
                    with self.assertRaisesRegex(ValueError, 'binding differs'):
                        workflow.verify_members(root, record, 'physical', 'numerical')
                for parent, pin in [('other', 'numerical'), ('physical', 'other')]:
                    with self.assertRaises(ValueError):
                        workflow.verify_members(root, record, parent, pin)
                with self.assertRaisesRegex(ValueError, 'digest'):
                    workflow.read(root/INPUT, '0'*64)
                (root/'tables/ratios.csv').write_bytes(b'value\n3\n')
                with self.assertRaisesRegex(ValueError, 'table differs'):
                    workflow.verify_members(root, workflow.binding(root, source), 'physical')

    def test_published_figures_are_complete_and_relocatable(self):
        if not (workflow.ROOT/'data/results/manifest.json').is_file():
            self.skipTest('no shipped figures in this source-only checkout')
        saved = SavedResults()
        info = json.loads(saved.file('figures/manifest.json').read_bytes())
        archived = saved.roles()[ROLE]
        self.assertEqual(archived, list(PAPER_PAGES))
        self.assertEqual(len(info['image_pairs']), 91)
        self.assertEqual(archived, info['balance']['pages'])
        self.assertNotIn('balance', saved.plot_inputs(['multiplicity.composite']))
        self.assertEqual(digest(saved.plot_inputs([ROLE])['balance']), info['balance']['sha256'])
        future = 'balancing.new.pdf'
        metric = observables.GroupMetric('A', 'balancing.new', 'all', 'new')
        with patch.object(workflow, 'PAGES', (*workflow.PAGES, future)), \
                patch.dict(observables.GROUPS, new=metric):
            self.assertEqual(workflow.select_pages(), PAPER_PAGES)
            self.assertEqual(workflow.select_pages([future]), (future,))
            self.assertIn('balancing.new', saved.figure_roles(live=True))
            self.assertNotIn('balancing.new', saved.figure_roles())
            self.assertEqual(sum(map(len, saved.roles().values())), 91)
            self.assertNotIn('new', {r[2] for r in observables.records(saved)})
            # Rebuild and compare all six tables with the shipped CSV bytes.
            workflow.verify_members(saved.directory/'figures', info['balance'],
                                    info['numerics_root']['sha256'], saved.manifest['numerical_manifest_sha256'],
                                    archived=True)
        with self.assertRaisesRegex(ValueError, 'binding differs'):
            workflow.verify_members(saved.directory/'figures', info['balance'],
                                    info['numerics_root']['sha256'])
        self.assertEqual({p.relative_to(saved.directory/'figures').as_posix()
                          for p in plot.render_artifacts(saved.directory/'figures')},
                         set(info['filesystem_set']) - {'manifest.json'})
        accepted = json.loads((workflow.ROOT/'data/accepted/manifest.json').read_bytes())
        additions = saved.manifest['files'].keys() - accepted['files'].keys()
        self.assertEqual(additions, {'figures/'+INPUT,
            *('figures/tables/'+n+'.csv' for n in TABLES),
            *('figures/'+sub+'/'+Path(page).stem+'.'+ext
              for page in archived for ext, sub in plot.IMAGE_LAYOUT.items())})
        for name, fact in accepted['files'].items():
            if name != 'figures/manifest.json':
                self.assertEqual(saved.manifest['files'][name], fact)

    @unittest.skipUnless((workflow.ROOT/'data/results/manifest.json').is_file(), 'no shipped data')
    def test_same_size_substitutions_do_not_satisfy_the_paper_domain(self):
        with gzip.open(SavedResults().file('figures/'+INPUT)) as stream:
            data = json.load(stream)
        group, *others = data['observables']
        different = dict(group, future=group['total'])
        del different['total']
        species = group['species']
        duplicate = dict(group, species=[species[1], *species[1:]])
        comparisons = data['comparisons']
        for altered in (dict(data, observables=[different, *others]),
                        dict(data, observables=[duplicate, *others]),
                        dict(data, observables=[others[0], *others]),
                        dict(data, comparisons=[comparisons[1], *comparisons[1:]])):
            with self.assertRaises(ValueError):
                workflow.table_rows(altered)

    @unittest.skipUnless((workflow.ROOT/'data/results/manifest.json').is_file(), 'no shipped figures')
    def test_table_identities_require_matched_deletions(self):
        with gzip.open(SavedResults().file('figures/'+INPUT)) as stream:
            data = json.load(stream)
        group = data['observables'][0]
        row = next(r for r in data['comparisons'] if r['K_corrected']['center'] is not None)
        for metric, message in [('epsilon', 'epsilon'), ('displayed_fraction', 'displayed'),
                                ('meson_fraction', 'shares')]:
            with self.subTest(metric=metric), patch.dict(group[metric], center=0.999):
                with self.assertRaisesRegex(ValueError, message):
                    workflow.table_rows(data)
        with patch.dict(group['epsilon'], standard_error=0):
            with self.assertRaisesRegex(ValueError, 'epsilon standard_error'):
                workflow.table_rows(data)
        via = row['K_raw_over_C']
        with patch.dict(via, delete_one=via['delete_one'][:-1]):
            with self.assertRaisesRegex(ValueError, 'ten matched deletions'):
                workflow.table_rows(data)
        # Two agreeing columns can still disagree with the original raw ratio and C.
        with patch.dict(via, center=2.5), patch.dict(row['K_corrected'], center=2.5):
            with self.assertRaisesRegex(ValueError, 'corrected K'):
                workflow.table_rows(data)

    @unittest.skipUnless((workflow.ROOT/'data/results/manifest.json').is_file(), 'no shipped figures')
    def test_table_errors_must_follow_the_matched_counts(self):
        with gzip.open(SavedResults().file('figures/'+INPUT)) as stream:
            data = json.load(stream)
        group = data['observables'][0]
        partner = next(s for s in group['species'] if s['yield']['standard_error'])
        records = data['comparisons']
        row = next(r for r in records if r['K_corrected']['standard_error'])
        for owner, name in [(group, 'total'), (group, 'baryon_fraction'), (partner, 'yield'),
                            (partner, 'fraction'), (row, 'K_raw')]:
            with self.subTest(name=name), patch.dict(owner[name], standard_error=123):
                with self.assertRaisesRegex(ValueError, name+' standard_error'):
                    workflow.table_rows(data)

        # Agreement between two forms or every copy of C is insufficient.
        wrong = dict(standard_error=123, variance=123**2)
        with patch.dict(row['K_corrected'], wrong), patch.dict(row['K_raw_over_C'], wrong):
            with self.assertRaisesRegex(ValueError, 'K_corrected standard_error'):
                workflow.table_rows(data)
        changed = [dict(r, C=dict(r['C'], **wrong)) for r in records]
        with self.assertRaisesRegex(ValueError, 'C standard_error'):
            workflow.table_rows(dict(data, comparisons=changed))

        # A finite spread cannot override a failed denominator screen.
        unstable = next(r['K_raw'] for r in records
                        if r['K_raw']['center_status'] == 'UNSTABLE_DENOMINATOR'
                        and None not in r['K_raw']['delete_one'])
        with patch.dict(unstable, result(Series(unstable['center'], tuple(unstable['delete_one'])))):
            with self.assertRaisesRegex(ValueError, 'K_raw standard_error'):
                workflow.table_rows(data)
