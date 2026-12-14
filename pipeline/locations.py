"""Location registry for retained current data; paths never define identity."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
SCHEMA='hadronization_locations_v1'
METADATA_ANCHORS={'data/bulk-storage.json':'b423130aa716a0226b75b64c3d6365d21458f60d2de4e89bc9dbec0c529d3195',
                  'data/campaign.json':'abb02e9317ed18360e518fb02a7aa2976c3e4179665c7f3357e91290a6652cb8',
                  'data/attempts.csv':'c550fffb652d0ff71945ee128cfc8fe475d9b1d64433454e9073fd2076c5d8d9'}
DEFAULTS={'results':'data/results','raw':'data/raw','analyzed':'data/analyzed/HF_RUN3_V1',
          'query_bulk':'data/query','merged':'data/merged-root','scratch':'scratch'}
EXTRA={'historical_bundle'}


def registry(root=ROOT):
    explicit='HADRONIZATION_LOCATIONS' in os.environ
    path=Path(os.environ.get('HADRONIZATION_LOCATIONS',str(root/'config/locations.local.json')))
    if not path.is_absolute():path=root/path
    if path.is_symlink():raise ValueError('locations registry must be a regular file')
    if not path.exists():
        if explicit:raise ValueError('explicit locations registry is missing: '+str(path))
        return {'schema':SCHEMA,'locations':{}}
    if not path.is_file():raise ValueError('locations registry must be a regular file')
    def unique(pairs):
        value={}
        for k,v in pairs:
            if k in value:raise ValueError('duplicate locations registry key: '+k)
            value[k]=v
        return value
    value=json.loads(path.read_text(encoding='utf-8'),object_pairs_hook=unique)
    if not isinstance(value,dict) or set(value)!={'schema','locations'} or value['schema']!=SCHEMA or not isinstance(value['locations'],dict) or set(value['locations'])-(set(DEFAULTS)|EXTRA):raise ValueError('locations registry schema differs')
    for key,item in value['locations'].items():
        if not isinstance(item,str) or not item.strip() or '\0' in item or '://' in item:raise ValueError('invalid location: '+key)
    return value


def location(name,root=ROOT):
    if name not in DEFAULTS and name not in EXTRA:raise ValueError('unknown location: '+name)
    value=registry(root)['locations'].get(name,DEFAULTS.get(name))
    if value is None:return None
    path=Path(value).expanduser()
    return path if path.is_absolute() else root/path


def _sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def _safe_relative(name):
    p=Path(name)
    if p.is_absolute() or '..' in p.parts or p.as_posix()!=name or name in ('','.'):raise ValueError('unsafe retained member path')
    return p


def _metadata(root):
    for name,pin in METADATA_ANCHORS.items():
        if _sha(root/_safe_relative(name))!=pin:raise ValueError('retained metadata differs: '+name)
    contract=json.loads((root/'data/bulk-storage.json').read_text());pins=contract['inventory_pins']
    for name,pin in pins.items():
        path=root/_safe_relative(name)
        if _sha(path)!=pin:raise ValueError('retained metadata differs: '+name)
    return contract


def _verify_execution_attestations(saved):
    """Check the exact external reducer inputs recorded by the pinned package."""
    package=json.loads(saved.file('numerical/package-manifest.json').read_text())
    records=package['execution_attestation']
    required={'collection_index','expected_sources','site_work','collector_closure','merge_receipt','merge_verification'}
    if not isinstance(records,list) or len(records)!=len(required):raise ValueError('execution attestation domain differs')
    by_role={}
    for item in records:
        if not isinstance(item,dict) or item.get('role') not in required or item['role'] in by_role:raise ValueError('execution attestation role differs')
        path=Path(item['locator']);pin=item['sha256']
        if not path.is_absolute() or not isinstance(pin,str) or not re.fullmatch(r'[0-9a-f]{64}',pin):raise ValueError('invalid execution attestation')
        if not path.is_file() or _sha(path)!=pin:raise ValueError('missing or changed execution attestation: '+str(path))
        by_role[item['role']]=item
    if set(by_role)!=required:raise ValueError('execution attestation domain differs')
    receipt=json.loads(Path(by_role['merge_receipt']['locator']).read_text())
    parent=Path(receipt['parent_index_path']);pin=receipt['parent_index_sha256']
    if (not parent.is_absolute() or not isinstance(pin,str) or not re.fullmatch(r'[0-9a-f]{64}',pin)
            or receipt['merged_index_sha256']!=by_role['collection_index']['sha256']):raise ValueError('merge parent binding differs')
    if not parent.is_file() or _sha(parent)!=pin:raise ValueError('missing or changed merge parent index: '+str(parent))
    return {'attestations':len(by_role),'parent_index':str(parent),'parent_index_sha256':pin}


def _verify_inputs(root,full_hash):
    contract=_metadata(root);raw=location('raw',root);analyzed=location('analyzed',root);query=location('query_bulk',root);merged=location('merged',root)
    from pipeline.results import SavedResults
    admission=_verify_execution_attestations(SavedResults('published'))
    ai=json.loads((root/'data/analyzed-inventory.json').read_text());index=json.loads((root/'data/merged/index.json').read_text())
    counts={'raw':0,'analyzed':0,'analyzed_receipts':0,'query_workspaces':0,'query_members':0,'merged':0};total=0
    def check(path,record,label):
        nonlocal total
        if not path.is_file() or path.stat().st_size!=record['bytes']:raise ValueError('missing or wrong-size '+label+': '+str(path))
        if full_hash and _sha(path)!=record['sha256']:raise ValueError('checksum differs '+label+': '+str(path))
        total+=record['bytes']
    with (root/'data/raw_manifest.jsonl').open() as stream:
        for line in stream:
            item=json.loads(line);check(raw/_safe_relative(item['raw_storage_key']),{'bytes':item['bytes'],'sha256':item['raw_sha256']},'raw');counts['raw']+=1
    for item in ai['files']:
        for key,counter in (('root','analyzed'),('receipt','analyzed_receipts')):
            rec=item[key];check(analyzed/_safe_relative(rec['name']),rec,'analyzed '+key);counts[counter]+=1
    for shard in index['shards']:
        original=Path(shard['workspace_manifest']['path'])
        parts=original.parts
        if (not original.is_absolute() or '..' in parts or len(parts)<4 or type(shard.get('ordinal')) is not int
                or parts[-4]!=f"shard-{shard['ordinal']:04d}" or not re.fullmatch(r'attempt-[0-9]+',parts[-3])
                or parts[-2:]!=('workspace','manifest.json')):raise ValueError('query source index locator differs')
        rel=Path(*parts[-4:])
        manifest=query/rel;record=shard['workspace_manifest'];check(manifest,record,'query workspace manifest')
        # The small workspace manifest is always hashed before using its members.
        if _sha(manifest)!=record['sha256']:raise ValueError('query workspace manifest digest differs')
        doc=json.loads(manifest.read_text());seen=set()
        for item in doc['artifacts']:
            name=item['path'];relative=_safe_relative(name)
            if name in seen:raise ValueError('duplicate query workspace member')
            seen.add(name);check(manifest.parent/relative,item,'query member');counts['query_members']+=1
        counts['query_workspaces']+=1
    for part in index['partitions']:
        rec=part['root'];check(merged/Path(rec['path']).name,rec,'merged');counts['merged']+=1
    expected=contract['planes']
    if counts['raw']!=expected['raw']['root_files'] or counts['analyzed']!=expected['analyzed']['root_files'] or counts['query_workspaces']!=expected['query']['root_files'] or counts['merged']!=expected['merged']['root_files']:
        raise ValueError('retained input counts differ')
    return {'scope':'sha256_all_members' if full_hash else 'presence_size_and_query_manifest_hashes', 'counts':counts,'declared_member_bytes':total,'bulk_root_hashes_verified':bool(full_hash),'execution_admission':admission}


def main(argv=None):
    parser=argparse.ArgumentParser(prog='hadronization data',description='Inspect retained current-sample locations and identities.')
    commands=parser.add_subparsers(dest='command',required=True)
    commands.add_parser('inspect',help='show current locations and independent identity pins')
    verify=commands.add_parser('verify',help='verify retained results, metadata or input presence')
    verify.add_argument('--scope',choices=('results','metadata','inputs'),default='results')
    verify.add_argument('--hash-inputs',action='store_true',help='also read and SHA-256 every large input; potentially very slow')
    args=parser.parse_args(argv)
    try:
        if args.command=='inspect':
            contract=_metadata(ROOT)
            result={'schema':'hadronization_retained_locations_report_v1','locations':{k:str(location(k)) if location(k) else None for k in sorted(set(DEFAULTS)|EXTRA)},'campaign':contract['campaign'],'inventory_pins':contract['inventory_pins'],'identity_policy':'locations do not change pinned scientific content'}
        elif args.scope=='results':
            if args.hash_inputs:raise ValueError('--hash-inputs applies only to inputs')
            from pipeline.results import SavedResults,PUBLISHED_SHA256
            saved=SavedResults('published');result={'scope':'exact_results_member_sha256','manifest_sha256':PUBLISHED_SHA256,'verified_files':saved.verify_bytes()}
        elif args.scope=='metadata':
            if args.hash_inputs:raise ValueError('--hash-inputs applies only to inputs')
            result={'scope':'pinned_retained_metadata_sha256','pins':_metadata(ROOT)['inventory_pins']}
        else:result=_verify_inputs(ROOT,args.hash_inputs)
        print(json.dumps(result,indent=2,sort_keys=True));return 0
    except (OSError,ValueError,TypeError,KeyError,json.JSONDecodeError) as error:
        print('ERROR: '+str(error),file=sys.stderr);return 2
