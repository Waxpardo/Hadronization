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


class ExportSupport(unittest.TestCase):
    def test_empty_and_cancelling_channels_have_distinct_precision(self):
        from pipeline.results import export_selection
        from pipeline.reduce.balance.published import PUBLISHED_SCIENCE_SHA256

        zero = float(0).hex()
        exposure = float(10_000_000).hex()
        curve = dict(role_id='balancing.integrated.charm', tune_id='MONASH',
                     class_id=0, trigger_pdg=421, quantity='os_minus_ss_per_trigger')
        key = dict(curve=curve)
        blocks = [dict(tune_id='MONASH', block_id=i, events=10_000_000,
                       event_weight_terms=10_000_000, sumw=exposure, sumw2=exposure,
                       sumabsw=exposure) for i in range(1, 11)]
        point = dict(semantic_id='channel', key=key, units='', center=zero,
                     center_status='AVAILABLE', standard_error=zero, variance=zero,
                     uncertainty_status='AVAILABLE_ZERO_DISPERSION', reasons=[], block_values=blocks)
        family = dict(tune_id='MONASH', source_family_digest='test', usable_mask=[True],
                      block_ids=list(range(1, 11)), complements=[[zero]]*10,
                      signed_factors=[[zero]]*10, total_events=100_000_000, group_events=10_000_000)
        group = dict(id='group', ordered_point_keys=[key], valid_mask=[True],
                     independent_families=[family])
        for pairs in (0, 1):
            for block in blocks:
                block['additive_components'] = [
                    dict(id=name, value=float(n).hex())
                    for name, n in [('pair_os', pairs), ('pair_ss', pairs), ('trigger', 10)]]
            result = export_selection(dict(science_content_sha256=PUBLISHED_SCIENCE_SHA256,
                                           points=[point], covariance=[group]))
            saved = result['points'][0]
            self.assertEqual(saved['standard_error'], zero if pairs else None)
            self.assertEqual(saved['support_status'], 'POPULATED' if pairs else 'ZERO_SUPPORT')
            cov = result['covariance'][0]
            self.assertEqual(cov['valid'], bool(pairs))
            self.assertEqual(cov['families'][0]['usable'], bool(pairs))
            self.assertEqual(cov['families'][0]['factors'], [zero if pairs else None]*10)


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
        self.assertEqual(live.keys() - shipped.keys(),
                         {'balancing.trigger-table-charm', 'balancing.trigger-table-beauty'})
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
