"""Public commands must agree on page identities and sparse estimates."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from pipeline.epjc import workflow
from pipeline.results import SavedResults

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless((ROOT/'data/results/manifest.json').exists(), 'requires published data')
class PaperWorkflow(unittest.TestCase):
    def cli(self, *args):
        return json.loads(subprocess.check_output([ROOT/'hadronization', *args], cwd=ROOT))

    def test_archive_is_independent_of_live_recipes(self):
        with patch.object(workflow, 'PAGES', ('future.pdf',)):
            roles = SavedResults().figure_roles()
        self.assertEqual(roles, self.cli('plot', 'list'))
        self.assertEqual(sum(map(len, roles.values())), 83)
        archived = self.cli('plot', 'list', '--legacy-roles')
        self.assertEqual(len(archived['balancing.full_flavour']), 12)
        self.assertEqual(sorted(sum(archived.values(), [])), sorted(sum(roles.values(), [])))
        self.assertIn('G9_421_pt.pdf', sum(roles.values(), []))
        self.assertEqual(roles['balancing.trigger-ratio'], ['balancing.trigger-ratio.pdf'])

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
