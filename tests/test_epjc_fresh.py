import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline.epjc.cli import main
from pipeline.epjc.published import PUBLISHED_MERGE, SCIENTIFIC_REQUEST, PUBLISHED_SCIENCE_SHA256, read_fresh
from pipeline.epjc.supplement import PIN


class FreshParentTests(unittest.TestCase):
    def test_identity_and_collection_binding(self):
        report = {'collection_index_sha256': PUBLISHED_MERGE, 'root': {'root_sha256': 'root'}}
        value = {'science_content_sha256': PUBLISHED_SCIENCE_SHA256}
        for item in (report, value):
            item.update(scientific_request_sha256=SCIENTIFIC_REQUEST, request_sha256='rebuilt')
        with patch('pipeline.reduce.public_v4._verify', return_value=(report, value, None)) as verify:
            with patch('pipeline.epjc.published._select', return_value={'points': []}) as select:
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

            def make_mixed(scratch, index, digest, parent):
                self.assertEqual((index, digest, parent), (merged, 'merged-sha', value))
                path = scratch / 'mixed.csv'
                path.touch()
                return path

            with patch('pipeline.epjc.cli.open_results') as legacy, \
                    patch('pipeline.epjc.cli.read_fresh', return_value=(data, value)) as read, \
                    patch('pipeline.epjc.cli.extract', side_effect=make_mixed), \
                    patch('pipeline.epjc.cli.build', return_value={
                        'schema': 'test', 'mode': 'full_flavour', 'source': {},
                        'observables': [], 'comparisons': []}) as build:
                self.assertEqual(main([
                    '--numerical-dir', str(numerical), '--numerical-sha', 'numerical-sha',
                    '--merged-index', str(merged), '--merged-sha', 'merged-sha',
                    '--output', str(output)]), 0)
                read.assert_called_once_with(numerical, 'numerical-sha', 'merged-sha')
                legacy.assert_not_called()
                supplied_data, _, _, mixed, mixed_sha = build.call_args.args
                self.assertIs(supplied_data, data)
                self.assertEqual(mixed_sha, PIN)
                self.assertFalse(mixed.parent.exists())
                source = json.loads(output.read_text())['source']
                self.assertEqual(source['merged_index_sha256'], 'merged-sha')
                self.assertEqual(source['numerical_package_manifest_sha256'], 'numerical-sha')

    def test_partial_and_conflicting_options_fail_before_io(self):
        options = ['--numerical-dir', 'numerical', '--numerical-sha', 'sha',
                   '--merged-index', 'index', '--merged-sha', 'sha']
        with patch('pipeline.epjc.cli.open_results') as legacy, \
                patch('pipeline.epjc.cli.read_fresh') as fresh, \
                patch('sys.stderr'):
            for args in (options[:2], options + ['--mixed-input', 'mixed.csv'],
                         options + ['--results', 'published']):
                with self.subTest(args=args), self.assertRaises(SystemExit) as error:
                    main(args + ['--output', 'out.json'])
                self.assertEqual(error.exception.code, 2)
            legacy.assert_not_called()
            fresh.assert_not_called()

class PreparationTest(unittest.TestCase):
    def test_catalog_and_fresh_boundary_reader(self):
        from pipeline.epjc.extract_mixed import _prepare
        with patch('pipeline.reduce.archive_v4._rows', return_value=[]) as rows:
            with self.assertRaisesRegex(ValueError, 'class domain'):
                _prepare(Path('.'), {})
            self.assertEqual(rows.call_count, 2)
