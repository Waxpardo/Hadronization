"""Read exact signed fine-yield parents from a verified paper reduction."""
import argparse
import hashlib
import json
import os
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
from types import SimpleNamespace

from pipeline.dataset import ROOT, sha
from pipeline.results import open_results
from pipeline.reduce.archive_v4 import _decode_nodes
from .analysis import build
from .extract_mixed import PUBLISHED_MERGE, RAW_REBUILD, extract
from .catalog import PIN

PUBLISHED_ROOT_SHA256 = 'f70cb537abce0ba0646320d266ae946b95e33fa4e4dd59e49f7f33b0c78af4f4'
PUBLISHED_SCIENCE_SHA256 = '6d60b120ee9d650ce1e4bf0ddfab973a81e460eef122ba215a5533226167b007'
SCIENTIFIC_REQUEST = '30825f5e41e33a4cd2b027f5e5ba1bdb2c2942162c979ebbe2ef9bdfc25eb83d'
TRIGGERS = {421, 4122, 521, 5122}
ROLES = {'balancing.integrated.charm', 'balancing.activity.charm',
         'balancing.integrated.beauty', 'balancing.activity.beauty'}


def _key(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True)


def read_published(path):
    """Return authenticated physical values and saved K10 leaves, not graphs."""
    import ROOT
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError('published numerical ROOT is unavailable')
    if sha(path) != PUBLISHED_ROOT_SHA256:
        raise ValueError('published numerical ROOT digest differs')
    source = ROOT.TFile.Open(str(path), 'READ')
    if not source or source.IsZombie() or source.TestBit(ROOT.TFile.kRecovered):
        raise ValueError('published numerical ROOT is incomplete')
    try:
        meta = json.loads(str(source.Get('v4_metadata').GetString()))
        if meta['schema'] != 'hadronization_self_contained_typed_root_v4':
            raise ValueError('published archive schema differs')
        value = _decode_nodes(source.Get('nodes'), meta['root_node'])
    finally:
        source.Close()
    if (value['science_content_sha256'] != meta['science_content_sha256'] or
            value['request_sha256'] != meta['request_sha256']):
        raise ValueError('published archive metadata binding differs')
    return _select(value, PUBLISHED_ROOT_SHA256)


def read_fresh(directory, numerical_sha, merged_sha):
    from pipeline.reduce.public_v4 import _verify

    report, value, _ = _verify(SimpleNamespace(
        mode='portable', package_dir=directory, package_manifest_sha=numerical_sha,
        root=None, report=None, report_sha=None))
    if value['science_content_sha256'] != PUBLISHED_SCIENCE_SHA256:
        raise ValueError('fresh reduction science identity differs from published')
    if report['collection_index_sha256'] != merged_sha:
        raise ValueError('merged index digest differs from the verified reduction parent')
    if (value['scientific_request_sha256'] != SCIENTIFIC_REQUEST or
            report['scientific_request_sha256'] != SCIENTIFIC_REQUEST or
            value['request_sha256'] != report['request_sha256']):
        raise ValueError('fresh scientific request or collection identity differs')
    closure = value.get('admission_closure', {})
    rebuilt = closure.get('qualification') == RAW_REBUILD
    if rebuilt:
        if (merged_sha == PUBLISHED_MERGE or
                closure.get('collection_index_sha256') != merged_sha or
                value['artifact_binding']['collection_index_sha256'] != merged_sha or
                value['campaign_state'] != 'FULL_ACCEPTED_CAMPAIGN'):
            raise ValueError('raw rebuild parent binding differs')
    elif merged_sha != PUBLISHED_MERGE:
        raise ValueError('merged index lacks a matching verified raw rebuild')
    selected = _select(value, report['root']['root_sha256'])
    if rebuilt:
        # Carry the short parent records so a portable balance can prove the
        # new merge binding against the same numerical manifest at packaging.
        manifest = (directory / 'package-manifest.json').read_bytes()
        if hashlib.sha256(manifest).hexdigest() != numerical_sha:
            raise ValueError('raw rebuild numerical manifest changed')
        selected['raw_rebuild'] = dict(manifest=json.loads(manifest), report=report, admission=closure)
    return selected, value


def _select(value, root_sha):
    group, = (g for g in value['covariance'] if g['id'] == 'joint_requested_domain')
    slots = {_key(k): i for i, k in enumerate(group['ordered_point_keys'])}
    if len(slots) != len(group['ordered_point_keys']):
        raise ValueError('duplicate covariance point key')
    families = {f['tune_id']: f for f in group['independent_families']}
    if set(families) != {'MONASH', 'JUNCTIONS', 'CLOSEPACKING'}:
        raise ValueError('published tune family domain differs')
    points = []
    for p in value['points']:
        curve = p['key']['curve']
        if (curve['role_id'] not in ROLES or curve['trigger_pdg'] not in TRIGGERS
                or curve['quantity'] != 'os_minus_ss_per_trigger'
                or curve['reference_tune_id'] is not None):
            continue
        slot = slots[_key(p['key'])]
        family = families[curve['tune_id']]
        if family['block_ids'] != list(range(1, 11)):
            raise ValueError('published deletion groups differ')
        leaves = [family['complements'][i][slot] for i in range(10)]
        points.append({'key': p['key'], 'semantic_id': p['semantic_id'],
                       'center': p['center'], 'center_status': p['center_status'],
                       'uncertainty_status': p['uncertainty_status'],
                       'reasons': p['reasons'], 'block_values': p['block_values'],
                       'denominator_receipts': p['denominator_receipts'],
                       'leaves': leaves})
    return {'root_sha256': root_sha,
            'science_content_sha256': value['science_content_sha256'],
            'request_sha256': value['request_sha256'], 'points': points,
            'class_boundaries': value['resolved']['class_boundaries'],
            'class_boundary_deletions': value['class_boundary_deletions']}


def main(argv=None):
    p = argparse.ArgumentParser(
        prog='hadronization balance-root',
        description='Compute signed balancing yields and joint block-deletion ratios.')
    p.add_argument('--results')
    p.add_argument('--result-manifest-sha256')
    p.add_argument('--mixed-input', type=Path)
    p.add_argument('--mixed-sha256')
    p.add_argument('--numerical-dir', type=Path)
    p.add_argument('--numerical-sha', help='independent SHA-256 of package-manifest.json')
    p.add_argument('--merged-index', type=Path)
    p.add_argument('--merged-sha', help='independent SHA-256 of the merged index')
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args(argv)
    fresh_options = (args.numerical_dir, args.numerical_sha, args.merged_index, args.merged_sha)
    fresh = any(option is not None for option in fresh_options)
    if fresh and any(option is None for option in fresh_options):
        p.error('fresh mode requires --numerical-dir, --numerical-sha, --merged-index and --merged-sha')
    if fresh and any(option is not None for option in
                     (args.results, args.result_manifest_sha256, args.mixed_input, args.mixed_sha256)):
        p.error('fresh mode cannot be combined with results or mixed-input options')
    catalog = ROOT / 'config/heavy-catalog.json'
    recipe = ROOT / 'config/trigger-comparison.json'
    try:
        if args.output.is_symlink() or args.output.exists() or not args.output.parent.is_dir():
            raise ValueError('output must be a fresh file in an existing directory')
        if fresh:
            destination = args.output.resolve()
            for parent in (args.numerical_dir, args.merged_index.parent):
                if parent.resolve() in destination.parents:
                    raise ValueError('output is inside a protected fresh parent directory')
            data, value = read_fresh(args.numerical_dir, args.numerical_sha, args.merged_sha)
            with TemporaryDirectory(prefix='balance-root-') as scratch:
                mixed, counts = extract(Path(scratch), args.merged_index, args.merged_sha, value)
                output = build(data, catalog, recipe, mixed, PIN, signed_counts=counts)
            output['source'].update(numerical_package_manifest_sha256=args.numerical_sha,
                                    merged_index_sha256=args.merged_sha,
                                    scientific_request_sha256=value['scientific_request_sha256'])
            if 'raw_rebuild' in data:
                from .tables import validate_source
                output['source']['raw_rebuild'] = data['raw_rebuild']
                validate_source(output)
        else:
            saved = open_results(args.results if args.results is not None else 'published',
                                 args.result_manifest_sha256)
            saved.guard_write_destinations(args.output)
            data = read_published(saved.file('numerical/numerics.root'))
            output = build(data, catalog, recipe, args.mixed_input, args.mixed_sha256)
            output['source'].update(
                result_manifest_sha256=saved.manifest_sha,
                numerical_package_manifest_sha256=saved.manifest['numerical_manifest_sha256'])
        modules = ['estimator', 'published', 'catalog', 'analysis', 'observables']
        if fresh:
            modules.append('extract_mixed')
        files = ['hadronization', 'pipeline/analyze/selection.py',
                 *(f'pipeline/reduce/balance/{name}.py' for name in modules)]
        output['source']['implementation_sha256'] = {name: sha(ROOT/name) for name in files}
        encoded = json.dumps(output, sort_keys=True, allow_nan=False, separators=(',', ':'))
        with args.output.open('x', encoding='utf-8') as stream:
            stream.write(encoded + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        print(json.dumps({
            'schema': output['schema'], 'mode': output['mode'], 'output': str(args.output),
            'groups': len(output['observables']), 'comparisons': len(output['comparisons']),
        }))
        return 0
    except (OSError, ValueError, TypeError, KeyError, ImportError) as error:
        print('ERROR: ' + str(error), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
