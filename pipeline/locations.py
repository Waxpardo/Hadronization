"""Location registry for retained current data; paths never define identity."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import sys

from pipeline.files import ROOT, read_json, sha as _sha, unique_mapping

SCHEMA = 'hadronization_locations_v1'
METADATA_ANCHORS = {
    'data/bulk-storage.json': 'b423130aa716a0226b75b64c3d6365d21458f60d2de4e89bc9dbec0c529d3195',
    'data/campaign.json': 'abb02e9317ed18360e518fb02a7aa2976c3e4179665c7f3357e91290a6652cb8',
    'data/attempts.csv': 'c550fffb652d0ff71945ee128cfc8fe475d9b1d64433454e9073fd2076c5d8d9',
}
DEFAULTS = {
    'results': 'data/results',
    'raw': 'data/raw',
    'analyzed': 'data/analyzed/HF_RUN3_V1',
    'query_bulk': 'data/query',
    'merged': 'data/merged-root',
    'scratch': 'scratch',
}
EXTRA = {'historical_bundle'}


def registry(root=ROOT):
    override = os.environ.get('HADRONIZATION_LOCATIONS')
    path = root / (override if override is not None else 'config/locations.local.json')
    if not path.is_symlink() and not path.exists():
        if override is not None:
            raise ValueError(f'explicit locations registry is missing: {path}')
        return {'schema': SCHEMA, 'locations': {}}
    if path.is_symlink() or not path.is_file():
        raise ValueError('locations registry must be a regular file')
    value = read_json(path)
    if (not isinstance(value, dict) or set(value) != {'schema', 'locations'}
            or value['schema'] != SCHEMA or not isinstance(value['locations'], dict)
            or set(value['locations']) - (set(DEFAULTS) | EXTRA)):
        raise ValueError('locations registry schema differs')
    for key, name in value['locations'].items():
        if not isinstance(name, str) or not name.strip() or '\0' in name or '://' in name:
            raise ValueError('invalid location: ' + key)
    return value


def _resolve(name, base, overrides):
    if name not in DEFAULTS and name not in EXTRA:
        raise ValueError('unknown location: ' + name)
    value = overrides.get(name, DEFAULTS.get(name))
    return None if value is None else base / Path(value).expanduser()


def location(name, root=ROOT):
    return _resolve(name, root, registry(root)['locations'])


def _safe_relative(name):
    path = Path(name)
    if path.is_absolute() or '..' in path.parts or path.as_posix() != name or name in ('', '.'):
        raise ValueError('unsafe retained member path')
    return path


def read_inventory(root, name):
    """Authenticate one JSON inventory without requiring other retained inputs."""
    def load(member, pins):
        data = (root / _safe_relative(member)).read_bytes()
        if hashlib.sha256(data).hexdigest() != pins[member]:
            raise ValueError('retained metadata differs: ' + member)
        return json.loads(data, object_pairs_hook=unique_mapping)

    contract = load('data/bulk-storage.json', METADATA_ANCHORS)
    return load(name, contract['inventory_pins'])


def _metadata(root):
    def verify(pins):
        for name, pin in pins.items():
            if _sha(root / _safe_relative(name)) != pin:
                raise ValueError('retained metadata differs: ' + name)

    verify(METADATA_ANCHORS)
    contract = read_json(root / 'data/bulk-storage.json')
    verify(contract['inventory_pins'])
    return contract


def _verify_execution_attestations(saved):
    package = read_json(saved.file('numerical/package-manifest.json'))
    return verify_records(package['execution_attestation'])


def _verified_input(path, pin, label):
    if not path.is_absolute() or not isinstance(pin, str) or not re.fullmatch('[0-9a-f]{64}', pin):
        raise ValueError('invalid ' + label)
    if not path.is_file() or _sha(path) != pin:
        raise ValueError(f'missing or changed {label}: {path}')


def verify_records(records):
    """Bind every input and the sharded parent before invoking the reducer."""
    roles = {'collection_index', 'expected_sources', 'site_work', 'collector_closure',
             'merge_receipt', 'merge_verification'}
    if not isinstance(records, list) or len(records) != len(roles):
        raise ValueError('execution attestation domain differs')
    by_role = {}
    for item in records:
        if not isinstance(item, dict) or item.get('role') not in roles or item['role'] in by_role:
            raise ValueError('execution attestation role differs')
        _verified_input(Path(item['locator']), item['sha256'], 'execution attestation')
        by_role[item['role']] = item
    receipt = read_json(Path(by_role['merge_receipt']['locator']))
    if receipt['merged_index_sha256'] != by_role['collection_index']['sha256']:
        raise ValueError('merge parent binding differs')
    parent = Path(receipt['parent_index_path'])
    pin = receipt['parent_index_sha256']
    _verified_input(parent, pin, 'merge parent index')
    return dict(attestations=len(by_role), parent_index=str(parent), parent_index_sha256=pin)


def _workspace_path(shard):
    original = Path(shard['workspace_manifest']['path'])
    parts = original.parts
    if (not original.is_absolute() or '..' in parts or len(parts) < 4
            or type(shard.get('ordinal')) is not int or parts[-4] != f"shard-{shard['ordinal']:04d}"
            or not re.fullmatch(r'attempt-[0-9]+', parts[-3])
            or parts[-2:] != ('workspace', 'manifest.json')):
        raise ValueError('query source index locator differs')
    return Path(*parts[-4:])


def _verify_inputs(root, full_hash):
    from pipeline.results import SavedResults

    contract = _metadata(root)
    overrides = registry(root)['locations']
    paths = {key: _resolve(key, root, overrides) for key in DEFAULTS}
    admission = _verify_execution_attestations(SavedResults('published'))
    analysis = read_json(root / 'data/analyzed-inventory.json')
    index = read_json(root / 'data/merged/index.json')
    counts = dict(raw=0, analyzed=0, analyzed_receipts=0, query_workspaces=0, query_members=0, merged=0)
    total = 0

    def check(path, record, kind, *, manifest=False):
        nonlocal total
        if not path.is_file() or path.stat().st_size != record['bytes']:
            raise ValueError(f'missing or wrong-size {kind}: {path}')
        if (full_hash or manifest) and _sha(path) != record['sha256']:
            raise ValueError(f'checksum differs {kind}: {path}')
        total += record['bytes']
        counts[kind] += 1

    with (root / 'data/raw_manifest.jsonl').open() as stream:
        for line in stream:
            item = json.loads(line)
            check(paths['raw'] / _safe_relative(item['raw_storage_key']),
                  dict(bytes=item['bytes'], sha256=item['raw_sha256']), 'raw')
    for item in analysis['files']:
        for field, kind in (('root', 'analyzed'), ('receipt', 'analyzed_receipts')):
            record = item[field]
            check(paths['analyzed'] / _safe_relative(record['name']), record, kind)
    for shard in index['shards']:
        manifest = paths['query_bulk'] / _workspace_path(shard)
        check(manifest, shard['workspace_manifest'], 'query_workspaces', manifest=True)
        seen = set()
        for item in read_json(manifest)['artifacts']:
            relative = _safe_relative(item['path'])
            if relative in seen:
                raise ValueError('duplicate query workspace member')
            seen.add(relative)
            check(manifest.parent / relative, item, 'query_members')
    for part in index['partitions']:
        record = part['root']
        check(paths['merged'] / Path(record['path']).name, record, 'merged')

    for plane in ('raw', 'analyzed', 'query', 'merged'):
        key = 'query_workspaces' if plane == 'query' else plane
        if counts[key] != contract['planes'][plane]['root_files']:
            raise ValueError('retained input counts differ')
    scope = 'sha256_all_members' if full_hash else 'presence_size_and_query_manifest_hashes'
    return dict(scope=scope, counts=counts, declared_member_bytes=total,
                bulk_root_hashes_verified=bool(full_hash), execution_admission=admission)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='hadronization data', description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('inspect', help='show current locations and independent identity pins')
    verify = commands.add_parser('verify', help='verify retained results, metadata or input presence')
    verify.add_argument('--scope', choices=('results', 'metadata', 'inputs'), default='results')
    verify.add_argument('--hash-inputs', action='store_true', help='also hash large inputs (slow)')
    args = parser.parse_args(argv)
    try:
        if args.command == 'inspect':
            contract = _metadata(ROOT)
            paths = registry()['locations']
            resolved = {k: _resolve(k, ROOT, paths) for k in sorted(set(DEFAULTS) | EXTRA)}
            result = dict(schema='hadronization_retained_locations_report_v1', locations=resolved,
                          campaign=contract['campaign'], inventory_pins=contract['inventory_pins'],
                          identity_policy='locations do not change pinned scientific content')
        elif args.scope == 'inputs':
            result = _verify_inputs(ROOT, args.hash_inputs)
        elif args.hash_inputs:
            raise ValueError('--hash-inputs applies only to inputs')
        elif args.scope == 'metadata':
            result = dict(scope='pinned_retained_metadata_sha256', pins=_metadata(ROOT)['inventory_pins'])
        else:
            from pipeline.results import SavedResults, PUBLISHED_SHA256
            result = dict(scope='exact_results_member_sha256', manifest_sha256=PUBLISHED_SHA256,
                          verified_files=SavedResults('published').verify_bytes())
        print(json.dumps(result, indent=2, sort_keys=True, default=str))
        return 0
    except (OSError, ValueError, TypeError, KeyError) as error:
        print('ERROR: ' + str(error), file=sys.stderr)
        return 2
