"""Rebuild the reference merge locally or run its pinned stages separately."""
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from pipeline.analyze import run as analyze
from pipeline.dataset import query_dictionary
from pipeline.locations import METADATA_ANCHORS, ROOT
from pipeline.query import collection, merge, run as query, support

DATA = ROOT / 'data'
CAMPAIGN = DATA / 'accepted/campaign.json'
CAMPAIGN_SHA = 'cc2c0593d8b48103560bed7ba46fa7f81a8137bae24994c6ef2316dd9265005d'
ANALYSIS = ROOT / 'config/analysis-all-origin.json'
LAYOUT = ROOT / 'config/query-all-origin.json'
RAW_SHA = '5f354cbc9e0bdfb7ead07adb341d74e4c98f14709d873f8f247585912e2df247'
MAP_SHA = '0d3d57d7a671d9114205846735a7c850e86faa02ee42042b6f7cffa4201d8ac0'
# Preserve the decimal precision of the rate file included in the reference plan.
RATE = b'{"bytes_per_raw_byte":0.566167484510,"schema":"hadronization_analysis_size_rate_v1"}\n'
WORK_SCHEMA = 'hadronization_raw_rebuild_v1'


def _require(path, pin):
    support.reject_symlink_components(path, 'rebuild input')
    support.regular_file(path, 'rebuild input')
    if support.sha_file(path) != pin:
        raise ValueError(f'rebuild input differs: {path}')


def _pin(value):
    """Digest the exact bytes written by support.atomic_json."""
    return support.sha_bytes((support.canonical(value) + '\n').encode('ascii'))


def _sources():
    """Establish the expected member list independently of all produced shards."""
    _require(CAMPAIGN, CAMPAIGN_SHA)
    _require(DATA / 'attempts.csv', METADATA_ANCHORS['data/attempts.csv'])
    _require(DATA / 'raw_manifest.jsonl', RAW_SHA)
    _require(ANALYSIS, '810703840cabc768f37eac244ef87d15091ca695321049237b59623daebceb3b')
    _require(LAYOUT, '085572dc03b89b50d51d2b27bcc11e6a78a9045f53f30fefb66527f284e536f9')
    campaign = support.json_file(CAMPAIGN)
    adapter = analyze.campaign_adapter(campaign)
    rows = analyze.load_manifest(DATA / 'raw_manifest.jsonl', campaign, adapter)
    members = [dict(source_id=i, tune=row['tune'], tune_ordinal=adapter['tune_ordinals'][row['tune']],
                    logical_id=row['logical_id'], block=row['block'], events=row['successful_events'])
               for i, row in enumerate(rows)]
    return campaign, adapter, rows, members


def check_raw(raw):
    """Check metadata pins and raw inventory. Analysis verifies ROOT hashes before and after use."""
    raw = Path(raw).absolute()
    support.reject_symlink_components(raw, 'raw directory')
    if not raw.is_dir():
        raise ValueError('raw directory is missing')
    _, _, rows, _ = _sources()
    for row in rows:
        if analyze.source_path(raw, row).stat().st_size != row['bytes']:
            raise ValueError('raw source byte count differs: ' + row['raw_storage_key'])
    return dict(sources=len(rows), events=sum(r['successful_events'] for r in rows),
                bytes=sum(r['bytes'] for r in rows), raw_manifest_sha256=RAW_SHA,
                bulk_root_hashes_verified=False)


def _output(output):
    output = Path(output).absolute()
    support.reject_symlink_components(output, 'rebuild directory')
    output = output.resolve()
    if output.is_relative_to(ROOT):
        raise ValueError('choose a fresh directory outside the checkout')
    return output


def _plan(output, plan_sha):
    path = output / 'analysis-work/plan.json'
    _require(path, plan_sha)
    plan = analyze.checked_plan(path)
    campaign, adapter, rows, expected = _sources()
    raw = Path(plan['raw_root'])
    paths = dict(campaign_descriptor=CAMPAIGN, manifest=DATA / 'raw_manifest.jsonl',
                 attempts=DATA / 'attempts.csv', work_root=output / 'analysis-work',
                 output_root=output / 'analyzed')
    if (plan['plan_digest'] != analyze.REFERENCE_PLAN or plan['map_digest'] != MAP_SHA
            or not raw.is_absolute() or output.is_relative_to(raw)
            or any(plan[key] != str(target) for key, target in paths.items())
            or [entry['manifest_row'] for entry in plan['sources']] != rows):
        raise ValueError('fresh plan differs from the reference map, execution paths or raw sources')
    _require(output / 'expected-sources.json', _pin(expected))
    return plan, campaign, adapter, expected


def prepare(raw, output):
    """Claim a fresh destination and return the execution plan's file SHA-256."""
    raw, output = Path(raw).absolute(), _output(output)
    if output.exists():
        raise FileExistsError(output)
    if output.is_relative_to(raw.resolve()):
        raise ValueError('rebuild directory must be outside the raw data')
    check_raw(raw)
    raw = raw.resolve(strict=True)
    output.mkdir(mode=0o700)
    support.atomic_json(output / 'expected-sources.json', _sources()[3])
    work = output / 'analysis-work'
    path, rates = work / 'plan.json', output / 'measured-rate.json'
    with rates.open('xb') as stream:
        stream.write(RATE)
    analyze.make_plan(SimpleNamespace(
        campaign=CAMPAIGN, manifest=DATA / 'raw_manifest.jsonl',
        attempts=DATA / 'attempts.csv', raw_root=raw, work_root=work,
        output_root=output / 'analyzed', plan=path, rates=rates, target_bytes=512 << 20,
        tune=None, logical_id=None, source=None, replace_plan=False))
    plan = analyze.reference_plan(path)
    if plan['map_digest'] != MAP_SHA or plan['raw_root'] != str(raw):
        raise ValueError('reference shard map or raw location differs')
    return support.sha_file(path)


def _root(output, plan, ordinal):
    return output / 'analyzed' / plan['campaign'] / f'shard-{ordinal:04d}.root'


@lru_cache(maxsize=1)
def _published_sources():
    """Reference digests for comparison only, never inputs to the estimators."""
    record = support.json_file(DATA / 'results/numerical/native-run-receipt.json')
    rows = record['analyzed_source_scientific_content_digests']
    if query.payload_sha(rows) != '6a257b41ee636f5666e971dea597223314d21a5cc2397df5538f600f5f5948dd':
        raise ValueError('published analyzed source identities differ')
    return {row['source_id']: row['analyzed_source_scientific_digest'] for row in rows}


def _check_sources(shard, receipt):
    reference = _published_sources()
    expected = [reference[i] for i in shard['source_ids']]
    if receipt['scientific_identity']['source_scientific_digests'] != expected:
        raise ValueError(f"analyzed event content differs for shard {shard['ordinal']}")


def _analyze(output, plan, jobs, ordinal=None):
    work = output / 'analysis-work'
    # Populate the build cache once even when distinct workers start together.
    with support.build_lock(work / 'build.lock'):
        _, env, binary, _, _, _ = analyze.build_tools(work)
    analyze.run_plan(SimpleNamespace(
        plan=work / 'plan.json', raw_root=Path(plan['raw_root']), work_root=work,
        output_root=output / 'analyzed', jobs=jobs,
        shard=None if ordinal is None else [ordinal], resume=ordinal is not None))

    def check(shard):
        path = _root(output, plan, shard['ordinal'])
        receipt = analyze.verify_receipt(path.with_suffix('.json'), path, plan, shard, binary, env)
        _check_sources(shard, receipt)
        return support.sha_bytes((analyze.canonical(receipt) + '\n').encode())

    if ordinal is not None:
        return check(plan['shards'][ordinal])
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        return list(pool.map(check, plan['shards']))


def analyze_shard(output, plan_sha, ordinal):
    """Produce or semantically reverify one shard and return its receipt pin."""
    output = _output(output)
    plan, _, _, _ = _plan(output, plan_sha)
    analyze.bounded_int(ordinal, 0, len(plan['shards']) - 1, 'analysis ordinal')
    return _analyze(output, plan, 1, ordinal)


def _parent(plan, campaign, adapter, shard, receipt):
    query.validate_parent(receipt)
    _check_sources(shard, receipt)
    entries = [plan['sources'][i] for i in shard['source_ids']]
    subset = [entry['manifest_row'] for entry in entries]
    dependency = analyze.lossless_dependency_identity(campaign, adapter, subset)
    if (receipt['sources'] != entries
            or receipt['binding'] != analyze.shard_binding(plan, shard, query.payload_sha(dependency))
            or receipt['scientific_identity']['lossless_dependency_identity'] != dependency
            or receipt['producer_provenance']['producer_identity']['raw_pre_sha256'] !=
                {row['raw_storage_key']: row['raw_sha256'] for row in subset}):
        raise ValueError('analyzed shard differs from its accepted raw sources')
    storage = receipt['storage_identity']
    return dict(schema='hadronization_pinned_analyzed_admission_v1',
                receipt_sha256=support.sha_bytes((analyze.canonical(receipt) + '\n').encode()),
                root_sha256=storage['root_sha256'], root_bytes=storage['root_bytes'])


def assemble_analysis(output, plan_sha, receipt_pins):
    """Join all verified receipt pins in ordinal order and seal the analyzed inventory."""
    output = _output(output)
    plan, campaign, adapter, _ = _plan(output, plan_sha)
    if len(receipt_pins) != len(plan['shards']):
        raise ValueError('one verified receipt pin per planned shard is required')
    parents = []
    for shard, pin in zip(plan['shards'], receipt_pins):
        path = _root(output, plan, shard['ordinal'])
        _require(path.with_suffix('.json'), pin)
        receipt = support.json_file(path.with_suffix('.json'))
        parent = _parent(plan, campaign, adapter, shard, receipt)
        if parent['receipt_sha256'] != pin:
            raise ValueError('analyzed receipt pin differs')
        _require(path, parent['root_sha256'])
        parents.append(parent)
    support.atomic_json(output / 'acquisition.json', parents)
    return _pin(parents)


def prepare_queries(output, plan_sha, acquisition_sha):
    """Build one verified query executable and a shared census, returning the work pin."""
    output = _output(output)
    plan, _, _, expected = _plan(output, plan_sha)
    _require(output / 'acquisition.json', acquisition_sha)
    parents = support.json_file(output / 'acquisition.json')
    roots = [_root(output, plan, s['ordinal']) for s in plan['shards']]
    work, pack = output / 'query-work', output / 'query-pack'
    query.prepare_pack(SimpleNamespace(work_root=work, output=pack))
    dictionary = output / 'dictionary.json'
    query.census(SimpleNamespace(input=roots, receipt=[p.with_suffix('.json') for p in roots],
                                 accepted_receipt_sha256=[r['receipt_sha256'] for r in parents],
                                 analysis=ANALYSIS, expected_source_count=len(expected),
                                 work_root=work, prepared_pack=pack, output=dictionary))
    record = dict(schema=WORK_SCHEMA, raw_root=plan['raw_root'], output=str(output),
                  campaign_sha256=CAMPAIGN_SHA, plan_sha256=plan_sha,
                  expected_sources_sha256=_pin(expected), acquisition_manifest_sha256=acquisition_sha,
                  pack_sha256=support.sha_file(pack / 'manifest.json'),
                  dictionary_sha256=support.sha_file(dictionary))
    support.atomic_json(output / 'rebuild.json', record)
    return _pin(record)


def checked_work(output, work_sha):
    _require(output / 'rebuild.json', work_sha)
    work = support.json_file(output / 'rebuild.json')
    support.exact_keys(work, {'schema', 'output', 'raw_root', 'campaign_sha256', 'plan_sha256',
                              'expected_sources_sha256', 'dictionary_sha256', 'pack_sha256',
                              'acquisition_manifest_sha256'}, 'raw rebuild')
    plan, campaign, adapter, expected = _plan(output, work['plan_sha256'])
    if (work['schema'] != WORK_SCHEMA or work['output'] != str(output)
            or work['raw_root'] != plan['raw_root'] or work['campaign_sha256'] != CAMPAIGN_SHA
            or work['expected_sources_sha256'] != _pin(expected)):
        raise ValueError('rebuild work differs from the verified plan')
    _require(output / 'dictionary.json', work['dictionary_sha256'])
    _require(output / 'query-pack/manifest.json', work['pack_sha256'])
    _require(output / 'acquisition.json', work['acquisition_manifest_sha256'])
    parents = support.json_file(output / 'acquisition.json')
    if len(parents) != len(plan['shards']):
        raise ValueError('incomplete rebuild acquisition')
    return work, plan, campaign, adapter, expected, parents


def _query(output, plan, parents, ordinal):
    path = _root(output, plan, ordinal)
    # Pin the native producer's readback before collection independently verifies the workspace.
    command = [sys.executable, '-B', query.__file__, 'build', '--input', path,
               '--receipt', path.with_suffix('.json'), '--accepted-receipt-sha256',
               parents[ordinal]['receipt_sha256'], '--analysis', ANALYSIS, '--layout', LAYOUT,
               '--dictionary', output / 'dictionary.json', '--work-root', output / 'query-work',
               '--prepared-pack', output / 'query-pack', '--output', output / 'query' / path.stem]
    result = subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True)
    pin, = [line.split('\t', 1)[1] for line in result.stdout.splitlines()
            if line.startswith('SCIENTIFIC_CONTENT_SHA256\t')]
    support.lower_sha(pin, 'fresh query content')
    print(f'QUERY_VERIFIED shard={ordinal} sha256={pin}', flush=True)
    return pin


def query_shard(output, work_sha, ordinal):
    """Build one new workspace and return the native verified content pin."""
    output = _output(output)
    _, plan, _, _, _, parents = checked_work(output, work_sha)
    analyze.bounded_int(ordinal, 0, len(parents) - 1, 'query ordinal')
    return _query(output, plan, parents, ordinal)


def _closure(work_sha, parent_sha, identity, pins):
    return dict(schema='hadronization_raw_rebuild_closure_v1', work_sha256=work_sha,
                parent_index_sha256=parent_sha, scientific_identity_sha256=identity,
                query_content_sha256=list(pins))


def verify_rebuild(work, closure, index, parent_index_sha, expected_sources_sha256):
    """Check the raw branch after collection.read and the physical merge proof."""
    output = _output(work['output'])
    _, plan, campaign, adapter, expected, parents = checked_work(output, _pin(work))
    if (work['expected_sources_sha256'] != expected_sources_sha256
            or index['sources'] != expected or index['campaign'] != campaign['campaign']
            or index['tune_ordinals'] != adapter['tune_ordinals'] or index['block_count'] != adapter['block_count']
            or index['manifest_sha256'] != RAW_SHA or index['analysis_sha256'] != support.sha_file(ANALYSIS)
            or index['layout_sha256'] != support.sha_file(LAYOUT)
            or index['layout'] != 'MERGED' or index['state'] != 'EXTERNAL_ACCEPTANCE_REQUIRED'
            or len(index['shards']) != len(plan['shards'])):
        raise ValueError('rebuild differs from the complete reference source domain or layout')
    receipts, artifacts = [], {}
    for shard, item, parent in zip(plan['shards'], index['shards'], parents):
        stem = f"shard-{shard['ordinal']:04d}"
        folder = output / 'query' / stem
        for key, name in [('metadata', 'metadata.json'), ('workspace_manifest', 'manifest.json'),
                          ('query_root', 'query.root')]:
            if item[key]['path'] != str(folder / name):
                raise ValueError('query workspace outside the fresh rebuild')
        metadata = support.json_file(folder / 'metadata.json')
        receipt = metadata['input_receipt']
        if (item['ordinal'] != shard['ordinal']
                or _parent(plan, campaign, adapter, shard, receipt) != parent
                or metadata['admission_build'] != parent
                or metadata['input_root_sha256'] != parent['root_sha256']
                or metadata['input_receipt_sha256'] != parent['receipt_sha256']
                or metadata['dictionary_sha256'] != work['dictionary_sha256']):
            raise ValueError('rebuild query parent differs from the accepted raw analysis')
        receipts.append((item['ordinal'], stem + '.json', receipt))
        artifacts[stem + '.json'] = parent['receipt_sha256']
        artifacts[stem + '.root'] = parent['root_sha256']
    dictionary = query_dictionary(output / 'dictionary.json', index['analysis_sha256'],
                                  index['campaign'], receipts, expected, artifacts)
    if dictionary['body_sha256'] != index['dictionary_body_sha256']:
        raise ValueError('rebuild census dictionary differs from collection')
    pins = [item['scientific_content_sha256'] for item in index['shards']]
    if closure != _closure(_pin(work), parent_index_sha, index['scientific_identity_sha256'], pins):
        raise ValueError('rebuild collector closure differs')


def collect_queries(output, work_sha, query_pins, *, jobs=1):
    """Reverify pinned queries and return the digest of the ordered collection."""
    analyze.bounded_int(jobs, 1, 32, 'collection jobs')
    output = _output(output)
    _, plan, _, _, expected, _ = checked_work(output, work_sha)
    workspaces = [output / 'query' / f"shard-{s['ordinal']:04d}" for s in plan['shards']]
    sharded = output / 'sharded.json'
    parent = collection.create(workspaces, query_pins, expected, sharded, output / 'query-work',
                               prepared_pack=output / 'query-pack', jobs=jobs)
    parent_sha = _pin(collection.portable_index(parent, sharded))
    _require(sharded, parent_sha)
    return parent_sha


def merge_queries(output, work_sha, parent_sha):
    """Merge a verified collection and bind the result to its original parents."""
    output = _output(output)
    work, _, _, _, _, _ = checked_work(output, work_sha)
    sharded, merged = output / 'sharded.json', output / 'merged'
    _require(sharded, parent_sha)
    parent = support.json_file(sharded)
    query_pins = [item['scientific_content_sha256'] for item in parent['shards']]
    closure = _closure(work_sha, parent_sha, parent['scientific_identity_sha256'], query_pins)
    index = merge.merge(sharded, parent_sha, merged)
    verify_rebuild(work, closure, support.json_file(index), parent_sha, work['expected_sources_sha256'])
    support.atomic_json(output / 'closure.json', closure)
    paths = dict(collection_index=index, expected_sources=output / 'expected-sources.json',
                 site_work=output / 'rebuild.json', collector_closure=output / 'closure.json',
                 merge_receipt=merged / 'merge-receipt.json', merge_verification=merged / 'merge-verification.json')
    result = [dict(role=role, locator=str(path), sha256=support.sha_file(path))
              for role, path in paths.items()]
    support.atomic_json(output / 'execution-attestation.json', result)
    return result


def rebuild(raw, output, *, jobs=1):
    """Create a fresh, retained local merge and return reduction execution pins."""
    analyze.bounded_int(jobs, 1, 32, 'rebuild jobs')
    output = _output(output)
    plan_sha = prepare(raw, output)
    plan, _, _, _ = _plan(output, plan_sha)
    receipts = _analyze(output, plan, jobs)
    acquisition_sha = assemble_analysis(output, plan_sha, receipts)
    work_sha = prepare_queries(output, plan_sha, acquisition_sha)
    _, plan, _, _, _, parents = checked_work(output, work_sha)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        pins = list(pool.map(lambda i: _query(output, plan, parents, i), range(len(parents))))
    parent_sha = collect_queries(output, work_sha, pins, jobs=jobs)
    return merge_queries(output, work_sha, parent_sha)
