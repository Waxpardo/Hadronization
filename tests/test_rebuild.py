"""Checks for the raw reference plan and the locally rebuilt query path."""
from collections import Counter
import importlib.util
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from pipeline import rebuild
from pipeline.analyze import run as analyze
from pipeline.query import collection, support


class RawRebuild(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name).resolve()
        self.raw, self.out = self.base / 'raw', self.base / 'out'
        self.raw.mkdir()

    def test_inventory_and_real_plan(self):
        # Only the raw storage stat is substituted. The actual descriptor, ledger,
        # attempts, packing algorithm, reference digest and plan reader all run.
        def size_only(directory, row):
            self.assertEqual(directory, self.raw)
            return SimpleNamespace(stat=lambda: SimpleNamespace(st_size=row['bytes']))

        with patch.object(analyze, 'source_path', size_only):
            self.assertEqual(rebuild.check_raw(self.raw), dict(
                sources=3000, events=300_000_000, bytes=284_750_292_184,
                raw_manifest_sha256=rebuild.RAW_SHA, bulk_root_hashes_verified=False))
            pin = rebuild.prepare(self.raw, self.out)
        path = self.out / 'analysis-work/plan.json'
        self.assertEqual(support.sha_file(path), pin)
        plan = analyze.checked_plan(path)
        self.assertEqual(plan['plan_digest'], analyze.REFERENCE_PLAN)
        self.assertEqual(plan['map_digest'], rebuild.MAP_SHA)
        self.assertEqual(plan['raw_root'], str(self.raw))
        self.assertEqual(plan['work_root'], str(self.out / 'analysis-work'))
        self.assertEqual(plan['output_root'], str(self.out / 'analyzed'))
        self.assertEqual(plan['campaign_descriptor'], str(rebuild.CAMPAIGN))
        self.assertEqual(len(plan['shards']), 323)
        sources = support.json_file(self.out / 'expected-sources.json')
        blocks = Counter((s['tune'], s['block']) for s in sources)
        self.assertEqual(len(blocks), 30)
        self.assertEqual(set(blocks.values()), {100})
        self.assertFalse((self.out / 'execution-attestation.json').exists())

        with self.assertRaisesRegex(ValueError, 'receipt pin'):
            rebuild.assemble_analysis(self.out, pin, [])
        with self.assertRaisesRegex(ValueError, 'ordinal'):
            rebuild.analyze_shard(self.out, pin, -1)
        changed = support.json_file(path)
        changed['execution_paths']['output_root'] = str(self.raw)
        support.atomic_json(path, changed, exclusive=False)
        with self.assertRaisesRegex(ValueError, 'input differs'):
            rebuild.analyze_shard(self.out, pin, 0)
        with self.assertRaisesRegex(ValueError, 'execution paths'):
            rebuild.analyze_shard(self.out, support.sha_file(path), 0)

    def test_preflight_rejects_changed_input_and_untrusted_descriptor(self):
        with self.assertRaises(FileNotFoundError):
            rebuild.prepare(self.raw, self.out)
        self.assertFalse(self.out.exists())
        (self.raw / 'MONASH').mkdir()
        (self.raw / 'MONASH/hf_MONASH_job000.root').write_bytes(b'wrong size')
        with self.assertRaisesRegex(ValueError, 'byte count'):
            rebuild.check_raw(self.raw)
        with patch.object(rebuild, 'CAMPAIGN', rebuild.DATA / 'campaign.json'):
            with self.assertRaisesRegex(ValueError, 'input differs'):
                rebuild.check_raw(self.raw)

    def test_reordered_analyzed_content_is_rejected(self):
        reference = rebuild._published_sources()
        self.assertEqual(len(reference), 3000)
        shard = dict(ordinal=0, source_ids=[0, 1])
        values = [reference[0], reference[1]]
        receipt = dict(scientific_identity=dict(source_scientific_digests=values))
        rebuild._check_sources(shard, receipt)
        values.reverse()
        with self.assertRaisesRegex(ValueError, 'event content'):
            rebuild._check_sources(shard, receipt)

    def test_destinations_and_limits(self):
        self.out.mkdir()
        with self.assertRaises(FileExistsError):
            rebuild.prepare(self.raw, self.out)
        link = self.base / 'link'
        link.symlink_to(self.base, target_is_directory=True)
        for destination in (link / 'new', self.raw / 'new', rebuild.ROOT / 'new'):
            with self.assertRaises(ValueError):
                rebuild.prepare(self.raw, destination)
        for jobs in (0, 33, True):
            with self.assertRaises(ValueError):
                rebuild.rebuild(self.raw, self.base / 'invalid', jobs=jobs)

    @unittest.skipUnless(shutil.which('root-config') and importlib.util.find_spec('ROOT'),
                         'requires ROOT and PyROOT')
    def test_six_event_fixture_through_exhaustive_merge(self):
        from test_analysis import AnalysisShardContract as fixture
        fixture.setUpClass()
        self.addCleanup(fixture.tearDownClass)

        # This synthetic campaign has two sources and two blocks. Substitute
        # only the reference identities. All native workers and verifiers run.
        def toy_plan(path):
            plan = analyze.checked_plan(path)
            analyze.REFERENCE_PLAN = plan['plan_digest']
            return plan

        with patch.multiple(rebuild, DATA=fixture.campaign_path.parent,
                            _check_sources=lambda shard, receipt: None,
                            CAMPAIGN=fixture.campaign_path,
                            CAMPAIGN_SHA=support.sha_file(fixture.campaign_path),
                            METADATA_ANCHORS={'data/attempts.csv': support.sha_file(fixture.attempts_path)},
                            RAW_SHA=support.sha_file(fixture.manifest_path),
                            MAP_SHA='5d13fd4d83bc5e7879da48efb257f8fc9a095b313c8b0ad8c3adf855d517ea17'), \
                patch.multiple(analyze, reference_plan=toy_plan, REFERENCE_PLAN=None):
            result = rebuild.rebuild(fixture.raw_root, self.out)
            self.assertEqual(len(result), 6)
            for item in result:
                self.assertEqual(support.sha_file(Path(item['locator'])), item['sha256'])
            work = support.json_file(self.out / 'rebuild.json')
            closure = support.json_file(self.out / 'closure.json')
            index = support.json_file(self.out / 'merged/index.json')
            self.assertEqual(index['layout'], 'MERGED')
            self.assertEqual(sum(s['events'] for s in index['sources']), 6)
            self.assertNotIn('external_pins_sha256', closure)
            self.assertNotIn('site_admission_sha256', work)
            self.assertEqual(work['schema'], 'hadronization_raw_rebuild_v1')
            self.assertEqual(rebuild.analyze_shard(self.out, work['plan_sha256'], 0),
                             support.json_file(self.out / 'acquisition.json')[0]['receipt_sha256'])
            with self.assertRaisesRegex(ValueError, 'collector closure'):
                rebuild.verify_rebuild(work, dict(closure, query_content_sha256=['0' * 64]),
                                       index, closure['parent_index_sha256'], work['expected_sources_sha256'])
            with self.assertRaisesRegex(ValueError, 'sharded.json'):
                rebuild.merge_queries(self.out, support.sha_file(self.out / 'rebuild.json'), '0' * 64)
            facts = {item['role']: (Path(item['locator']), item['sha256']) for item in result}
            collection.verify_merge_verification(*facts['collection_index'], *facts['merge_receipt'],
                                                 *facts['merge_verification'])

            # A merge retry must reuse the authenticated collection in place.
            preserved = self.base / 'previous-merge'
            preserved.mkdir()
            for name in ('merged', 'closure.json', 'execution-attestation.json'):
                (self.out / name).rename(preserved / name)
            pins = rebuild.merge_queries(self.out, facts['site_work'][1], closure['parent_index_sha256'])
            self.assertEqual(pins, support.json_file(self.out / 'execution-attestation.json'))
            self.assertEqual(closure, support.json_file(self.out / 'closure.json'))
            retry = support.json_file(self.out / 'merged/index.json')
            self.assertEqual(index['scientific_identity_sha256'], retry['scientific_identity_sha256'])
        # A fixture must never be admissible under the real reference controls.
        with self.assertRaises(ValueError):
            rebuild.verify_rebuild(work, closure, index, closure['parent_index_sha256'],
                                   work['expected_sources_sha256'])
