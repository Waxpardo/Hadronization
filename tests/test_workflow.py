"""Public commands must agree on page identities and sparse estimates."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from pipeline.plot import balance as workflow
from pipeline.results import SavedResults

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless((ROOT/'data/results/manifest.json').exists(), 'requires published data')
class PaperWorkflow(unittest.TestCase):
    def cli(self, *args):
        return json.loads(subprocess.check_output([ROOT/'hadronization', *args], cwd=ROOT))

    def test_archive_is_independent_of_live_recipes(self):
        saved = SavedResults()
        shipped = self.cli('results', 'list')['figure_roles']
        live = self.cli('plot', 'list')
        self.assertEqual(sum(map(len, shipped.values())), 91)
        self.assertTrue(shipped.items() <= live.items())
        self.assertEqual(shipped['balancing.trigger-ratio-charm'], ['balancing.trigger-ratio-charm.pdf'])
        with patch.object(workflow, 'PAGES', ('balancing.future.pdf',)):
            self.assertEqual(saved.figure_roles(), shipped)
            live = saved.figure_roles(live=True)
            self.assertEqual(sum(map(len, live.values())), 72)
            self.assertEqual(live['balancing.future'], ['balancing.future.pdf'])
            self.assertNotIn('balancing.trigger-ratio-charm', live)
        with patch.object(workflow, 'PAGES', ('balancing.integrated.charm.pdf',)):
            with self.assertRaisesRegex(ValueError, 'conflicts'):
                saved.figure_roles(live=True)

    def test_plot_lists_all_renderable_pages_once(self):
        roles = self.cli('plot', 'list')
        grouped = self.cli('plot', 'list', '--legacy-roles')
        self.assertEqual(grouped.pop(workflow.ROLE), list(workflow.PAGES))
        for page in workflow.PAGES:
            self.assertEqual(roles.pop(Path(page).stem), [page])
        self.assertEqual(roles, grouped)
        self.assertEqual(sum(map(len, roles.values())), 71)
        self.assertIn('G9_421_pt.pdf', sum(roles.values(), []))

    def test_signed_selection_exports_joint_leaves_and_support(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)/'points.json'
            self.cli('results', 'export', '--quantity', 'K_corrected', '--tune', 'JUNCTIONS',
                     '--trigger', '5122', '--associate', '541', '--output', output)
            points = json.loads(output.read_bytes())['points']
        self.assertEqual(len(points), 12)
        self.assertEqual(len({p['semantic_id'] for p in points}), 12)
        for point in points:
            self.assertEqual(len(point['delete_one']), 10)
            self.assertEqual(point['key']['curve']['denominator_associate_pdg'], -541)
        unsupported = [p for p in points if p['key']['curve']['numerator_support_status'] == 'ZERO_SUPPORT']
        self.assertEqual(len(unsupported), 3)
        # Two also have unstable denominators and retain that stricter decision.
        self.assertEqual(sum(p['uncertainty_status'] == 'WITHHELD_DENOMINATOR' for p in unsupported), 2)
        empty, = [p for p in unsupported if p['uncertainty_status'] == 'WITHHELD_ZERO_SUPPORT']
        self.assertIsNone(empty['standard_error'])
        self.assertEqual(float.fromhex(empty['jackknife_standard_error']), 0)
