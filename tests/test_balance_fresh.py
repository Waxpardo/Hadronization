import gzip
import json
import tempfile
import unittest
from collections import Counter
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from pipeline.dataset import ROOT, sha
from pipeline.reduce.balance.published import (
    PUBLISHED_MERGE, PUBLISHED_SCIENCE_SHA256, SCIENTIFIC_REQUEST, main, read_fresh,
)
from pipeline.reduce.balance.catalog import PIN, TUNES
from pipeline.reduce.balance.extract_mixed import (
    DICTIONARY_BODY, RAW_REBUILD, _dictionary, extract,
)
from pipeline.reduce.balance.analysis import _published_groups
from pipeline.reduce.balance.tables import SCIENCE, validate_source


class FreshParentTests(unittest.TestCase):
    def test_saved_parent_binds_the_numerical_manifest_for_rendering(self):
        result = dict(schema='test', mode='full_flavour', source={}, observables=[], comparisons=[])
        with tempfile.TemporaryDirectory() as tmp, \
                patch('pipeline.reduce.balance.published.read_published'), \
                patch('pipeline.reduce.balance.published.build', return_value=result):
            output = Path(tmp) / 'balance.json'
            self.assertEqual(main(['--results', 'published', '--output', str(output)]), 0)
            source = json.loads(output.read_text())['source']
            self.assertEqual(source['numerical_package_manifest_sha256'],
                             sha(ROOT / 'data/results/numerical/package-manifest.json'))

    def test_identity_and_collection_binding(self):
        report = {'collection_index_sha256': PUBLISHED_MERGE, 'root': {'root_sha256': 'root'}}
        value = {'science_content_sha256': PUBLISHED_SCIENCE_SHA256}
        for item in (report, value):
            item.update(scientific_request_sha256=SCIENTIFIC_REQUEST, request_sha256='rebuilt')
        with patch('pipeline.reduce.public_v4._verify', return_value=(report, value, None)) as verify:
            with patch('pipeline.reduce.balance.published._select', return_value={'points': []}) as select:
                self.assertEqual(read_fresh(Path('package'), 'package-sha', PUBLISHED_MERGE),
                                 ({'points': []}, value))
                args, = verify.call_args.args
                self.assertEqual((args.mode, args.package_dir, args.package_manifest_sha),
                                 ('portable', Path('package'), 'package-sha'))
                select.assert_called_once_with(value, 'root')
                with self.assertRaisesRegex(ValueError, 'verified reduction parent'):
                    read_fresh(Path('package'), 'package-sha', 'other')
                value['science_content_sha256'] = 'other'
                with self.assertRaisesRegex(ValueError, 'science identity'):
                    read_fresh(Path('package'), 'package-sha', PUBLISHED_MERGE)
                select.assert_called_once()

    def test_cli_assembles_fresh_parents_and_cleans_scratch(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            output = base / 'balance.json'
            merged = base / 'merged' / 'index.json'
            numerical = base / 'numerical'
            value = {'scientific_request_sha256': SCIENTIFIC_REQUEST}
            data = {'points': []}

            counts = Counter()

            def make_mixed(scratch, index, digest, parent):
                self.assertEqual((index, digest, parent), (merged, 'merged-sha', value))
                path = scratch / 'mixed.csv'
                path.touch()
                return path, counts

            with patch('pipeline.reduce.balance.published.open_results') as legacy, \
                    patch('pipeline.reduce.balance.published.read_fresh', return_value=(data, value)) as read, \
                    patch('pipeline.reduce.balance.published.extract', side_effect=make_mixed), \
                    patch('pipeline.reduce.balance.published.build', return_value={
                        'schema': 'test', 'mode': 'full_flavour', 'source': {},
                        'observables': [], 'comparisons': []}) as build:
                self.assertEqual(main([
                    '--numerical-dir', str(numerical), '--numerical-sha', 'numerical-sha',
                    '--merged-index', str(merged), '--merged-sha', 'merged-sha',
                    '--output', str(output)]), 0)
                read.assert_called_once_with(numerical, 'numerical-sha', 'merged-sha')
                legacy.assert_not_called()
                supplied_data, _, _, mixed, mixed_sha = build.call_args.args
                self.assertIs(build.call_args.kwargs['signed_counts'], counts)
                self.assertIs(supplied_data, data)
                self.assertEqual(mixed_sha, PIN)
                self.assertFalse(mixed.parent.exists())
                source = json.loads(output.read_text())['source']
                self.assertEqual(source['merged_index_sha256'], 'merged-sha')
                self.assertEqual(source['numerical_package_manifest_sha256'], 'numerical-sha')

    def test_partial_and_conflicting_options_fail_before_io(self):
        options = ['--numerical-dir', 'numerical', '--numerical-sha', 'sha',
                   '--merged-index', 'index', '--merged-sha', 'sha']
        with patch('pipeline.reduce.balance.published.open_results') as legacy, \
                patch('pipeline.reduce.balance.published.read_fresh') as fresh, \
                patch('sys.stderr'):
            for args in (options[:2], options + ['--mixed-input', 'mixed.csv'],
                         options + ['--results', 'published']):
                with self.subTest(args=args), self.assertRaises(SystemExit) as error:
                    main(args + ['--output', 'out.json'])
                self.assertEqual(error.exception.code, 2)
            legacy.assert_not_called()
            fresh.assert_not_called()


class RebuiltParentTests(unittest.TestCase):
    def setUp(self):
        from pipeline.reduce.public_v4 import _write
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.merged = 'a' * 64
        self.closure = dict(collection_index_sha256=self.merged, qualification=RAW_REBUILD)
        closure_sha = _write(self.directory / 'admission-closure.json', self.closure)
        fields = dict(science_content_sha256=PUBLISHED_SCIENCE_SHA256,
                      scientific_request_sha256=SCIENTIFIC_REQUEST,
                      campaign_state='FULL_ACCEPTED_CAMPAIGN', request_sha256='b' * 64)
        self.root_sha = 'c' * 64
        self.report = dict(fields, collection_index_sha256=self.merged,
                           admission_closure_sha256=closure_sha, root=dict(root_sha256=self.root_sha))
        report_sha = _write(self.directory / 'report.json', self.report)
        self.value = dict(fields, admission_closure=self.closure,
                          artifact_binding=dict(collection_index_sha256=self.merged))
        manifest = dict(root_sha256=self.root_sha, science_content_sha256=PUBLISHED_SCIENCE_SHA256,
                        execution_attestation=[dict(role='collection_index', sha256=self.merged)],
                        files={'report.json': dict(sha256=report_sha),
                               'admission-closure.json': dict(sha256=closure_sha),
                               'numerics.root': dict(sha256=self.root_sha)})
        self.pin = _write(self.directory / 'package-manifest.json', manifest)

    def read(self):
        with patch('pipeline.reduce.public_v4._verify', return_value=(self.report, self.value, None)), \
                patch('pipeline.reduce.balance.published._select', return_value={'points': []}):
            return read_fresh(self.directory, self.pin, self.merged)[0]

    def test_verified_merge_and_legacy_modes_are_disjoint(self):
        self.assertIn('raw_rebuild', self.read())
        for target, key, value in (
                (self.closure, 'qualification', 'FULL_ACCEPTED_DOMAIN_CLOSED'),
                (self.closure, 'collection_index_sha256', PUBLISHED_MERGE),
                (self.value['artifact_binding'], 'collection_index_sha256', PUBLISHED_MERGE),
                (self.value, 'campaign_state', 'PARTIAL_SAMPLE'),
                (self.value, 'scientific_request_sha256', 'd' * 64),
                (self.value, 'request_sha256', 'e' * 64),
                (self.report, 'collection_index_sha256', PUBLISHED_MERGE)):
            with self.subTest(key=key), patch.dict(target, {key: value}), self.assertRaises(ValueError):
                self.read()
        with patch('subprocess.Popen') as launch, self.assertRaisesRegex(ValueError, 'verified'):
            extract(self.directory, Path('index.json'), self.merged)
        launch.assert_not_called()
        (self.directory / 'package-manifest.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'manifest changed'):
            self.read()

    def test_binding_survives_portable_rendering(self):
        source = dict(SCIENCE, numerical_package_manifest_sha256=self.pin,
                      root_sha256=self.root_sha, merged_index_sha256=self.merged,
                      scientific_request_sha256=SCIENTIFIC_REQUEST,
                      request_sha256=self.value['request_sha256'], raw_rebuild=self.read()['raw_rebuild'])
        data = dict(schema='hadronization_epjc_balance_v1', mode='full_flavour', source=source)
        validate_source(data)
        for key in source:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_source(dict(data, source=dict(source, **{key: 'f' * 64})))
        for record in ('manifest', 'report', 'admission'):
            changed = deepcopy(data)
            changed['source']['raw_rebuild'][record]['extra'] = 'forged'
            with self.subTest(record=record), self.assertRaises(ValueError):
                validate_source(changed)
        del source['raw_rebuild']
        with self.assertRaisesRegex(ValueError, 'merged_index_sha256'):
            validate_source(data)
        with self.assertRaisesRegex(ValueError, 'merged_index_sha256'):
            validate_source(dict(data, source=dict(SCIENCE, merged_index_sha256=self.merged)))


class PreparationTest(unittest.TestCase):
    def test_raw_dictionary_needs_only_pinned_catalog_and_census_body(self):
        index = dict(dictionary_body_sha256=DICTIONARY_BODY)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / 'config').mkdir()
            (base / 'config/heavy-catalog.json').write_bytes((ROOT / 'config/heavy-catalog.json').read_bytes())
            with patch('pipeline.reduce.balance.extract_mixed.ROOT', base):
                pdgs, valence = _dictionary(index, rebuilt=True)
                self.assertEqual(len(pdgs), 219)
                self.assertEqual((valence[541], valence[-541]), ((1, -1), (-1, 1)))
                with self.assertRaises(FileNotFoundError):
                    _dictionary(index, rebuilt=False)
                with self.assertRaisesRegex(ValueError, 'dictionary identity'):
                    _dictionary(dict(dictionary_body_sha256='0' * 64), rebuilt=True)
                (base / 'config/heavy-catalog.json').write_text('{}')
                with self.assertRaisesRegex(ValueError, 'catalog pin'):
                    _dictionary(index, rebuilt=True)

    def test_signed_blocks_and_all_deletions_including_zero_support(self):
        if __package__:
            from .test_balance_analysis import published_point
        else:
            from test_balance_analysis import published_point
        points, pairs = [], Counter()
        for u, tune in enumerate(TUNES):
            for cls in range(12):
                for trigger, pdg in ((421, -421), (4122, -421), (521, -541), (5122, 541)):
                    point = published_point(tune, cls, trigger, pdg)
                    empty = cls == 11 and trigger == 5122
                    if empty:
                        point.update(center=(0.).hex(), leaves=[(0.).hex()] * 10)
                        for block in point['block_values']:
                            block['additive_components'][0]['value'] = (0.).hex()
                    points.append(point)
                    for b in range(1, 11):
                        pairs[u, b, cls, trigger, 0] = 100
                        if not empty:
                            pairs[u, b, cls, trigger, pdg] = 2 + abs(pdg) % 3
        _published_groups(points, pairs)
        # Equal OS and SS changes preserve the net primitive and every deletion.
        shifted = pairs.copy()
        for pdg in (-541, 541):
            shifted[0, 5, 0, 521, pdg] += 1
        with self.assertRaisesRegex(ValueError, 'signed OS'):
            _published_groups(points, shifted)
        changed_denominator = pairs.copy()
        changed_denominator[2, 10, 11, 5122, 0] += 1
        with self.assertRaisesRegex(ValueError, 'trigger blocks'):
            _published_groups(points, changed_denominator)
        for leaf in (None, (0.).hex()):
            with self.subTest(leaf=leaf), self.assertRaisesRegex(ValueError, 'delete-one'):
                point = dict(points[0], leaves=points[0]['leaves'][:-1] + [leaf])
                _published_groups([point, *points[1:]], pairs)
        with self.assertRaisesRegex(ValueError, 'domain differs'):
            _published_groups(points[:-1], pairs)

    def test_recomputed_exposure_rejects_one_changed_deletion(self):
        from pipeline.reduce.balance.extract_mixed import _prepare
        # Uniform activity, 100 bins per block. Deletions leave the same integer edges.
        bounds = [(0, 4095), (99, 4095), (90, 98)] + [(n, n + 9) for n in range(80, -1, -10)]
        boundaries, activity = [], []
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            with gzip.open(work/'marginals.csv.gz', 'wt') as out:
                for u, tune in enumerate(TUNES):
                    for b in range(1, 11):
                        for n in range(100):
                            out.write(f'{u},{b},{n},0,0,100000\n')
                            activity.append(dict(tune=tune, block=b, activity_bin=n, events=100000))
                    for drop in range(11):
                        for cls, (lo, hi) in enumerate(bounds):
                            bins = min(99, hi) - lo + 1
                            boundaries.append(dict(tune=tune, omitted_block=drop, class_id=cls,
                                status='RESOLVED', low_present=True, high_present=True, empty=False,
                                low=lo, high=hi, weight_present=True,
                                weighted_measure=bins * (900000 if drop else 1000000)))
            boundaries[13]['weighted_measure'] += 1
            with patch('pipeline.reduce.archive_v4._rows', side_effect=[boundaries, activity]), \
                    self.assertRaisesRegex(ValueError, 'class exposure differs'):
                _prepare(work, {})

    def test_catalog_and_fresh_boundary_reader(self):
        from pipeline.reduce.balance.extract_mixed import _prepare
        with patch('pipeline.reduce.archive_v4._rows', return_value=[]) as rows:
            with self.assertRaisesRegex(ValueError, 'class domain'):
                _prepare(Path('.'), {})
            self.assertEqual(rows.call_count, 2)
