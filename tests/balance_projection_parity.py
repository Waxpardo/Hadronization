"""Check published absolute projections, derived cross-tune ratios and summed yields.

python tests/balance_projection_parity.py FIGURES_DIR NUMERICS_ROOT PROJECTIONS_JSON
Outputs a JSON coverage/error report. Exit 1 denotes a comparison failure.
"""
import argparse
import csv
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.reduce.balance import published
from pipeline.plot.balance import digest
from pipeline.reduce.archive_v4 import _decode_nodes
from balance_original import payload, require

MULT = 'multiplicity.composite'
SPEC = 'spectra.signed_heavy'
P8 = 'balancing.baryon_meson.activity'
SUM = 'baryon-meson-comparison'
ABS = {MULT: 'normalized_distribution', SPEC: 'normalized_spectrum',
       P8: 'baryon_meson_reference_ratio', 'correlations.charm': 'dphi_density_per_trigger',
       'correlations.beauty': 'dphi_density_per_trigger'}
REL = {MULT: 'ratio_to_reference_tune', SPEC: 'spectrum_ratio_to_reference_tune',
       P8: 'baryon_meson_ratio_to_reference_tune', 'correlations.charm': 'ratio_to_reference_tune',
       'correlations.beauty': 'ratio_to_reference_tune'}
SUM_NAMES = {'Y_B': 'baryon_yield', 'Y_M': 'meson_yield', 'D': 'meson_minus_baryon',
             'R_BM': 'baryon_to_meson'}
TUNES = {'MONASH', 'JUNCTIONS', 'CLOSEPACKING'}
AVAILABLE = {'AVAILABLE', 'AVAILABLE_ZERO_DISPERSION'}
RTOL, ATOL = 1e-12, 2e-15


def read_root(path):
    import ROOT
    require(path.is_file() and digest(path) == published.PUBLISHED_ROOT_SHA256,
            'numerical ROOT differs from published physical pin')
    root = ROOT.TFile.Open(str(path), 'READ')
    require(root and not root.IsZombie() and not root.TestBit(ROOT.TFile.kRecovered),
            'invalid numerical ROOT')
    try:
        meta = json.loads(str(root.Get('v4_metadata').GetString()))
        require(meta['schema'] == 'hadronization_self_contained_typed_root_v4',
                'unexpected archive schema')
        data = _decode_nodes(root.Get('nodes'), meta['root_node'])
    finally:
        root.Close()
    require(meta['science_content_sha256'] == data['science_content_sha256'] ==
            published.PUBLISHED_SCIENCE_SHA256 and meta['request_sha256'] == data['request_sha256'],
            'numerical archive science or request binding differs')
    return data


def num(x):
    if x is None:
        return None
    value = float.fromhex(x) if isinstance(x, str) else x
    require(type(value) in (float, int) and math.isfinite(value), 'nonfinite scientific value')
    return value


def sector_role(trigger):
    require(trigger in (421, 4122, 521, 5122), 'unexpected trigger')
    return 'correlations.charm' if trigger in (421, 4122) else 'correlations.beauty'


def candidate_rows(doc):
    rows = {}
    def add(key, row):
        require(key not in rows and len(row['delete_one']) == 10, f'duplicate/incomplete {key}')
        require((row['center_status'] in ('AVAILABLE', 'UNSTABLE_DENOMINATOR')) ==
                (row['center'] is not None), f'inconsistent center availability {key}')
        valid = row['uncertainty_status'] in AVAILABLE
        require(valid == (row['variance'] is not None) == (row['standard_error'] is not None),
                f'inconsistent uncertainty availability {key}')
        rows[key] = row
    for tune, data in doc['tunes'].items():
        for r in data['multiplicity']:
            add((MULT,tune,r['activity'],r['bin']),r)
        for r in data['spectra']:
            add((SPEC,tune,r['pdg'],r['axis'],r['bin']),r)
        for r in data['correlations']:
            t = r['trigger']
            add((sector_role(t),tune,t,r['os_associate'],r['component'],r['bin']),r)
        for r in data['baryon_meson']:
            add((P8,tune,r['class_id'],r['trigger'],r['os_baryon'],r['os_meson']),r)
        for r in data['summed_baryon_meson']:
            add((SUM,tune,r['trigger'],r['quantity']),r)
    return rows


def archive_key(point, activity):
    c = point['key']['curve']
    role, tune = c['role_id'], c['tune_id']
    t, a = c['trigger_pdg'], c['associate_pdg']
    bins = point['key']['bins']
    if role == P8:
        require(not bins and c['profile_id'] == 'inclusive', 'unexpected P8 selection')
        return role,tune,c['class_id'],t,a,c['reference_pdg']
    require(len(bins) == 1 and bins[0]['axis_id'] == c['axis_id'], 'invalid binned key')
    i = bins[0]['index']
    if role == SPEC:
        return role,tune,a,c['axis_id'],i
    if role == MULT:
        require(c['axis_id'] == 'nch', 'unexpected activity axis')
        return role,tune,activity,i
    require(c['profile_id'] == 'inclusive' and c['class_id'] == 0 and
            c['axis_id'] == 'dphi' and role == sector_role(t), 'unexpected angular selection')
    return role,tune,t,a or 0,c['component'],i


class Audit:
    def __init__(self):
        self.coverage = defaultdict(Counter)
        self.errors = Counter()
        self.examples = defaultdict(list)
        self.largest_difference = defaultdict(dict)
        self.status_pairs = defaultdict(Counter)
        self.reason_pairs = defaultdict(Counter)

    def fail(self, key, field, candidate, original):
        code = f'{key[0]}/{field}'
        self.errors[code] += 1
        if len(self.examples[code]) < 3:
            self.examples[code].append(dict(key=key, candidate=candidate, original=original))

    def number(self, key, field, candidate, original):
        x, y = num(candidate), num(original)
        if x is None or y is None:
            if x is not y:
                self.fail(key, field+'_availability', x, y)
            return
        differences = self.largest_difference[key[0]]
        differences[field] = max(differences.get(field, 0), abs(x-y))
        if not math.isclose(x, y, rel_tol=RTOL, abs_tol=ATOL):
            self.fail(key, field, x, y)

    def leaves(self, key, candidate, original):
        require(len(candidate) == len(original) == 10, 'missing or extra deletion')
        for block, (x,y) in enumerate(zip(candidate,original),1):
            self.number((*key,block), 'delete_one', x, y)

    def direct(self, key, row, p, leaves):
        # The archive quotes zero spread for empty bins. Only undo that exact
        # reporting change, after checking the raw support and retained spread.
        if row['uncertainty_status'] == 'WITHHELD_ZERO_SUPPORT':
            require(row['support_status'] == 'ABSENT' and row['support_count'] == row['numerator'] == 0
                    and row['center_status'] == 'AVAILABLE' and row['center'] == 0
                    and row['delete_one'] == [0]*10 and row['reasons'] == ['ZERO_SUPPORT']
                    and row['standard_error'] is None and row['variance'] is None
                    and row.get('jackknife_standard_error') == row.get('jackknife_variance') == 0,
                    f'invalid absent projection {key}')
            row = dict(row, standard_error=row['jackknife_standard_error'], variance=row['jackknife_variance'],
                       uncertainty_status='AVAILABLE_ZERO_DISPERSION', reasons=[])
            self.coverage[key[0]]['absent_projection_spread_checked'] += 1
        for name in ('center','variance','standard_error'):
            self.number(key,name,row[name],p[name])
        self.leaves(key,row['delete_one'],leaves)
        for name in ('center_status','uncertainty_status'):
            a, b = row[name], p[name]
            self.status_pairs[key[0]][f'{name} {a} / {b}'] += 1
            # Original native output has one null-center status and one withheld-SE status.
            aliases = {'POOLED_DENOMINATOR_ZERO':'UNDEFINED', 'UNAVAILABLE_INPUT':'UNDEFINED',
                       'WITHHELD_DENOMINATOR':'WITHHELD_UNCERTAINTY',
                       'WITHHELD_INPUT':'WITHHELD_UNCERTAINTY'}
            if aliases.get(a,a) != b:
                self.fail(key,name,a,b)
        # Native records the first diagnostic, often with a parent ID and a block;
        # projections records a set of estimator-level causes. Retain both verbatim.
        a = sorted(set(row['reasons']))
        b = sorted(set(p['reasons']))
        if a or b:
            self.reason_pairs[key[0]][json.dumps([a,b],separators=(',',':'))] += 1
            reasons = {s.split(':',1)[0] for s in b}
            mapping = {'CLASS_BOUNDARY_UNSTABLE':'MOVING_CLASS_BOUNDARY',
                       'LEAVE_DENOMINATOR_ZERO':'LEAVE_DENOMINATOR_ZERO_OR_UNAVAILABLE',
                       'UNDEFINED_LEAF':'LEAVE_DENOMINATOR_OR_INPUT_UNAVAILABLE'}
            explanations = set(a) | {row['center_status']}
            if row['center'] is None:
                explanations.update(('UNDEFINED_CENTER','G9_NONPOSITIVE_TOTAL'))
            if not reasons or not any(mapping.get(s,s) in explanations for s in reasons):
                self.fail(key,'reason',a,b)

    def report(self):
        return dict(coverage=dict(self.coverage), errors=dict(self.errors),
                    examples=dict(self.examples), maximum_absolute_difference=dict(self.largest_difference),
                    status_pairs=dict(self.status_pairs), reason_pairs=dict(self.reason_pairs),
                    tolerance=dict(relative=RTOL,absolute=ATOL))


def checked_axes_and_classes(original, doc):
    require(doc['schema'] == 'hadronization_sample_projections_v1' and
            doc['events_per_tune'] == 100000000 and set(doc['tunes']) == TUNES and
            all(t['block_events'] == [10000000]*10 for t in doc['tunes'].values()),
            'requires the published three-tune K10 event exposure')
    require(doc['fixed_nch'] is None, 'expected published tune-local activity percentiles')
    axes = {a['id']:a for a in original['resolved']['axes']}
    for name in ('pt','eta','phi','dphi'):
        require(doc['axes'][name] == list(map(num, axes[name]['edges'])), f'{name} edges differ')
    require(list(map(num,axes['nch']['edges'])) == list(range(4097)), 'activity axis differs')
    bound = original['class_boundary_deletions']
    seen = set()
    for d in bound:
        key = t,c,i = d['tune_id'],d['class_id'],d['omitted_block']
        require(key not in seen, 'duplicate deletion boundary')
        seen.add(key)
        cuts = doc['tunes'][t]['thresholds'][i]
        low = cuts[c-1]+1 if 0 < c <= 10 else 0
        high = cuts[c-2] if c >= 2 else 4095
        require(d['status'] == 'RESOLVED' and (low,high) == (d['low'],d['high']),
                f'deletion activity bounds differ {key}')
    require(len(seen) == 396, 'missing activity boundaries')


def extend_multiplicity(rows, doc, stored, audit):
    # The JSON omits the zero-count upper tail by contract. Check every
    # materialized bin and total exposure before using that convention.
    for t in TUNES:
        bins = sorted(k[-1] for k in rows if k[:3] == (MULT,t,stored))
        require(bins and 0 <= bins[-1] < 4096 and bins == list(range(bins[-1]+1)),
                f'incomplete activity histogram {t}')
        size = doc['events_per_tune']
        require(sum(rows[MULT,t,stored,i]['numerator'] for i in bins) == size and
                all(rows[MULT,t,stored,i]['denominator'] == size for i in bins),
                f'activity exposure mismatch {t}')
        zero = dict(center=0, variance=0, standard_error=0, delete_one=[0]*10,
                    center_status='AVAILABLE', uncertainty_status='AVAILABLE_ZERO_DISPERSION',
                    reasons=[], numerator=0, denominator=size, support_count=0, support_status='ABSENT')
        for i in range(bins[-1]+1,4096):
            rows[MULT,t,stored,i] = zero
        audit.coverage[MULT]['implicit_zero_bins'] += 4095-bins[-1]


def count_check(key, candidate, point, audit):
    """Compare pooled additive counts and distinguish absent from cancelled support."""
    blocks = point['block_values']
    require(len(blocks) == 10 and {b['block_id'] for b in blocks} == set(range(1,11)),
            f'invalid block primitives {key}')
    totals = Counter()
    for block in blocks:
        require(block['tune_id'] == key[1], f'block tune differs {key}')
        for component in block['additive_components']:
            value = num(component['value'])
            require(value is not None and value == int(value), f'noninteger primitive {key}')
            totals[component['id']] += int(value)
    role = key[0]
    if role == MULT or role == SPEC:
        bin_key, den_key = ('activity_bin','activity_total') if role == MULT else ('g9_bin','g9_total')
        require({bin_key,den_key} <= set(totals), f'missing additive histogram primitive {key}')
        n, den = totals[bin_key], totals[den_key]
        support = n
    else:
        require({'pair_os','pair_ss','trigger'} <= set(totals), f'missing pair primitive {key}')
        os_count, ss_count = totals['pair_os'], totals['pair_ss']
        n, support = os_count-ss_count, os_count+ss_count
        den = totals['trigger']
        if role == P8:
            require({'reference_pair_os','reference_pair_ss'} <= set(totals), f'missing reference pair {key}')
            den = totals['reference_pair_os']-totals['reference_pair_ss']
        elif key[-2] == 'OS':
            n = support = os_count
        elif key[-2] == 'SS':
            n = support = ss_count
    status = 'ABSENT' if support == 0 else 'CANCELLED' if n == 0 else 'OBSERVED'
    for field, expected in (('numerator',n),('denominator',den),('support_count',support),
                            ('support_status',status)):
        if candidate[field] != expected:
            audit.fail(key,field,candidate[field],expected)


def divided(x, y):
    return None if x is None or y in (None, 0) else x/y


def read_contrasts(path):
    index = {}
    with path.open() as stream:
        for r in csv.DictReader(stream):
            table, t, ref = r['table'], r['tune'], r['reference']
            require(ref == 'MONASH' and t in TUNES - {ref}, 'unexpected contrast domain')
            if table == 'spectra':
                key = SPEC,t,int(r['pdg']),r['axis'],int(r['bin']),ref
            elif table == 'multiplicity':
                key = MULT,t,r['activity'],int(r['bin']),ref
            elif table == 'baryon_meson':
                key = P8,t,int(r['class_id']),int(r['trigger']),int(r['os_baryon']),int(r['os_meson']),ref
            elif table == 'correlations':
                trigger = int(r['trigger'])
                key = sector_role(trigger),t,trigger,int(r['os_associate']),r['component'],int(r['bin']),ref
            else:
                require(table == 'summed_baryon_meson', 'unknown table')
                continue
            require(key not in index, 'duplicate contrast')
            index[key] = r
    return index


def check_export(key, row, p, audit, source, reference):
    def number(field):
        return None if not row[field] else float(row[field])
    for side, estimate in (('tune', source), ('reference', reference)):
        require(row[side+'_support'] == estimate['support_status'], f'CSV support differs {key}')
        if estimate['uncertainty_status'] == 'WITHHELD_ZERO_SUPPORT':
            require(row[side+'_uncertainty_status'] == 'WITHHELD_ZERO_SUPPORT'
                    and not row['difference_se'] and not row['ratio_se'],
                    f'CSV quotes absent precision {key}')
    # ratio_check independently verifies both deletion families and the original
    # variance. A newly exported CSV withholds the SE of an absent numerator.
    if (source['support_status'] == 'ABSENT' and
            row['tune_uncertainty_status'] == 'WITHHELD_ZERO_SUPPORT' and
            p['uncertainty_status'] == 'AVAILABLE_ZERO_DISPERSION'):
        require(num(p['center']) == num(p['variance']) == num(p['standard_error']) == 0
                and row['ratio_reasons'] == 'ZERO_SUPPORT', f'invalid absent ratio {key}')
        p = dict(p, standard_error=None, uncertainty_status='WITHHELD_UNCERTAINTY')
        audit.coverage[key[0]]['absent_projection_ratio_checked'] += 1
    audit.number(key,'csv_ratio',number('ratio'),p['center'])
    audit.number(key,'csv_ratio_se',number('ratio_se'),p['standard_error'])
    status = row['ratio_status']
    center = ('UNDEFINED' if not row['ratio'] else
              'UNSTABLE_DENOMINATOR' if 'DENOMINATOR_STATISTICALLY_UNRESOLVED' in
              row['ratio_reasons'].split('|') else 'AVAILABLE')
    error = 'WITHHELD_UNCERTAINTY' if center == 'UNDEFINED' else status
    for field, actual in [('center_status',center), ('uncertainty_status',error)]:
        audit.status_pairs[key[0]][f'ratio {field} {actual} / {p[field]}'] += 1
        if actual != p[field]:
            audit.fail(key,'ratio_'+field,actual,p[field])


def ratio_check(key, a, b, p, source_leaves, ref_leaves, audit):
    # Each tune is an independent family. Vary it while holding the other pooled.
    audit.number(key,'ratio_center',divided(a['center'],b['center']),p['center'])
    families = ([divided(x,b['center']) for x in a['delete_one']],
                [divided(a['center'],y) for y in b['delete_one']])
    for tune, candidate, saved in zip((key[1],key[-1]),families,(source_leaves,ref_leaves)):
        audit.leaves((*key,tune),candidate,saved)
    # Reconstruct released errors independently of the CSV or channel screen.
    if p['variance'] is not None or p['standard_error'] is not None:
        if any(x is None for f in families for x in f):
            audit.fail(key,'ratio_variance_missing_leaves',None,p['variance'])
            return
        variance = 0.
        for f in families:
            mean = math.fsum(f)/10
            variance += .9*math.fsum((x-mean)**2 for x in f)
        audit.number(key,'ratio_variance',variance,p['variance'])
        audit.number(key,'ratio_standard_error',math.sqrt(variance),p['standard_error'])


def check_companion(figures, rows, audit, used):
    manifest = json.loads((figures/'manifest.json').read_text())
    companion = payload(figures,'baryon-meson-comparison',manifest)
    require(companion['parent_root_sha256'] == published.PUBLISHED_ROOT_SHA256,
            'companion numerical parent differs')
    wanted = {(SUM,t,d,q) for t in TUNES for d in (421,4122,521,5122) for q in SUM_NAMES.values()}
    seen = set()
    for p in companion['points']:
        key = SUM,p['tune'],p['trigger_pdg'],SUM_NAMES[p['observable']]
        require(key in wanted and key not in seen, 'unexpected or duplicate companion point')
        seen.add(key)
        if key not in rows:
            audit.fail(key,'missing_candidate',None,'required')
            audit.coverage[SUM]['original_unmatched'] += 1
            continue
        used.add(key)
        audit.coverage[SUM]['direct'] += 1
        saved = dict(center=p['center'], variance=p['variance'], standard_error=p['error'],
                     center_status=p['value_status'], uncertainty_status=p['uncertainty_status'],
                     reasons=p['reasons'])
        audit.direct(key,rows[key],saved,p['leaves'])
    require(seen == wanted, 'missing original companion point')


def check(original, doc, figures, contrasts=None, balance=None):
    checked_axes_and_classes(original,doc)
    activity = original['request_echo']['activity']['stored_field']
    require(activity in ('a15_eta1','a15_eta4'), 'unknown activity definition')
    rows = candidate_rows(doc)
    audit = Audit()
    extend_multiplicity(rows,doc,activity,audit)
    lengths = {t:sum(r['activity']==activity for r in doc['tunes'][t]['multiplicity']) for t in TUNES}
    groups = [g for g in original['covariance'] if g['id']=='joint_requested_domain']
    require(len(groups) == 1, 'expected a single joint covariance group')
    group = groups[0]
    slots = {published._key(k):i for i,k in enumerate(group['ordered_point_keys'])}
    require(len(slots) == len(group['ordered_point_keys']), 'duplicate covariance key')
    families = {f['tune_id']:f for f in group['independent_families']}
    require(set(families) == TUNES and all(f['block_ids'] == list(range(1,11)) and
            len(f['complements']) == 10 and all(len(row) == len(slots) for row in f['complements'])
            for f in families.values()), 'incomplete joint deletion domain')
    used, seen = set(), set()
    for p in original['points']:
        c = p['key']['curve']
        role, q, ref = c['role_id'],c['quantity'],c['reference_tune_id']
        coverage = audit.coverage[role]
        if balance is not None and role in published.ROLES:
            continue
        if role not in ABS:
            coverage['original_outside_requested_roles'] += 1
            continue
        require(q == (ABS[role] if ref is None else REL[role]), f'unexpected published quantity {q}')
        key = archive_key(p,activity)
        reference_key = (role,ref,*key[2:])
        identifier = (*key,ref)
        require(identifier not in seen, f'duplicate mapped key {identifier}')
        seen.add(identifier)
        if key not in rows or (ref is not None and reference_key not in rows):
            coverage['original_unmatched'] += 1
            audit.fail(identifier,'missing_candidate',None,'required')
            continue
        used.add(key)
        slot = slots[published._key(p['key'])]
        def leaves(t):
            return [r[slot] for r in families[t]['complements']]
        if ref is None:
            coverage['direct'] += 1
            count_check(key,rows[key],p,audit)
            audit.direct(key,rows[key],p,leaves(c['tune_id']))
        else:
            used.add(reference_key)
            coverage['derived_ratio'] += 1
            if contrasts is None:
                coverage['derived_ratio_status_unavailable'] += 1
            elif identifier in contrasts:
                check_export(identifier, contrasts[identifier], p, audit, rows[key], rows[reference_key])
                coverage['csv_ratio_checked'] += 1
            elif role == MULT and key[-1] >= max(lengths[key[1]],lengths[ref]):
                # Both tails lie outside the sparse export. The ratio is 0/0.
                require(p['center'] is None and p['center_status']=='UNDEFINED' and
                        p['uncertainty_status']=='WITHHELD_UNCERTAINTY' and
                        p['standard_error'] is None and p['variance'] is None, 'defined empty tail')
                coverage['implicit_undefined_ratio'] += 1
            else:
                audit.fail(identifier,'missing_csv_ratio',None,'required')
            ratio_check(identifier,rows[key],rows[reference_key],p,leaves(key[1]),leaves(ref),audit)
    check_companion(figures,rows,audit,used)
    if balance is not None:
        from balance_channels import check_channels
        check_channels(original, balance, audit, slots, families)
    for key in rows.keys()-used:
        role, tune = key[:2]
        if role == MULT and key[2] != activity:
            reason = 'additional_activity_window'
        elif role == P8 and key[2] == 0:
            reason = 'additional_integrated_class'
        elif (role.startswith('correlations.') and tune != 'MONASH' and
              (key[3] == 0 or (key[2] in (4122,5122) and key[3] == -key[2]))):
            reason = 'additional_angular_channel'
        else:
            audit.fail(key, 'unexpected_projection', 'present', 'absent')
            continue
        audit.coverage[role][reason] += 1
    for role in (*ABS,SUM):
        if not audit.coverage[role]['direct']:
            audit.fail((role,),'empty_comparison',0,'one or more direct comparisons')
    return audit.report()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('figures',type=Path)
    parser.add_argument('numerics',type=Path)
    parser.add_argument('projections',type=Path)
    parser.add_argument('--contrasts', type=Path, help='MONASH reference projection CSV')
    parser.add_argument('--balance', type=Path, help='full profile 0 signed-yield JSON')
    args = parser.parse_args()
    try:
        doc = json.loads(args.projections.read_bytes())
        contrasts = read_contrasts(args.contrasts) if args.contrasts else None
        balance = json.loads(args.balance.read_bytes()) if args.balance else None
        report = check(read_root(args.numerics),doc,args.figures,contrasts,balance)
        if args.balance:
            report['balance_sha256'] = digest(args.balance)
        if args.contrasts:
            report['contrasts_sha256'] = digest(args.contrasts)
    except (ValueError, KeyError, IndexError, TypeError, OSError) as exc:
        parser.exit(2,f'ERROR: {exc}\n')
    report.update(projections_sha256=digest(args.projections),
                  original_numerics_sha256=published.PUBLISHED_ROOT_SHA256)
    print(json.dumps(report,sort_keys=True,indent=2))
    return int(bool(report['errors']))


if __name__ == '__main__':
    raise SystemExit(main())
