import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline.plot import balance as workflow
from pipeline.plot.balance import INPUT, PAGES, ROLE, TABLES, digest
from pipeline.plot import run as plot
from pipeline.results import SavedResults


class BalanceFigures(unittest.TestCase):
    def test_bound_companion_and_table_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('pdfs', 'pngs', 'tables'):
                (root/name).mkdir()
            for page in PAGES:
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
        self.assertEqual(archived, list(PAGES))
        self.assertEqual(len(info['image_pairs']), 71+len(PAGES))
        self.assertEqual(archived, info['balance']['pages'])
        self.assertNotIn('balance', saved.plot_inputs(['multiplicity.composite']))
        self.assertEqual(digest(saved.plot_inputs([ROLE])['balance']), info['balance']['sha256'])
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
