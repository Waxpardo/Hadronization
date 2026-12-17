"""Read exact signed fine-yield parents from the pinned published ROOT file."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from pipeline.reduce.archive_v4 import _decode_nodes

PUBLISHED_ROOT_SHA256 = 'f70cb537abce0ba0646320d266ae946b95e33fa4e4dd59e49f7f33b0c78af4f4'
PUBLISHED_SCIENCE_SHA256 = '6d60b120ee9d650ce1e4bf0ddfab973a81e460eef122ba215a5533226167b007'
SCIENTIFIC_REQUEST = '30825f5e41e33a4cd2b027f5e5ba1bdb2c2942162c979ebbe2ef9bdfc25eb83d'
PUBLISHED_MERGE = '2ed126cfeb209207f3b5001b74f958023ee5874dd00600d9dd453ecc785c0844'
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
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    if h.hexdigest() != PUBLISHED_ROOT_SHA256:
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
    if (merged_sha != PUBLISHED_MERGE or
            value['scientific_request_sha256'] != SCIENTIFIC_REQUEST or
            report['scientific_request_sha256'] != SCIENTIFIC_REQUEST or
            value['request_sha256'] != report['request_sha256']):
        raise ValueError('fresh scientific request or collection identity differs')
    return _select(value, report['root']['root_sha256']), value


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
