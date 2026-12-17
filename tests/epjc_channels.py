"""Audit signed fine yields and their independent-tune ratios against profile 0."""
import math

from epjc_projection_parity import TUNES, num, published, ratio_check, require
from pipeline.epjc.controls import _catalog
from pipeline.epjc.estimator import T9_TWO_SIDED_95


def _blocks(key, point, rows):
    expected = {(t,i):triple for t,row in rows.items()
                for i,triple in enumerate(row['blocks_os_ss_trigger'],1)}
    seen = set()
    for b in point['block_values']:
        index = b['tune_id'],b['block_id']
        components = b['additive_components']
        values = {c['id']:num(c['value']) for c in components}
        require(index in expected and index not in seen and len(components) == 3
                and [values[k] for k in ('pair_os','pair_ss','trigger')] == expected[index],
                f'OS/SS/trigger block differs {key} {index}')
        seen.add(index)
    require(seen == expected.keys(), f'missing channel blocks {key}')


def _screen(key, a, b, point, audit):
    # Native DenominatorReasons screens both trigger totals (already tested
    # by the direct yields) and the signed reference numerator, additively.
    x, y = a['yield'], b['yield']
    net = [os-ss for os,ss,_ in b['blocks_os_ss_trigger']]
    total = sum(net)
    variance = (10/9)*math.fsum((v-total/10)**2 for v in net)
    unstable = (total*total <= T9_TWO_SIDED_95**2 * variance or
                any(s['center_status']=='UNSTABLE_DENOMINATOR' for s in (x,y)))
    defined = x['center'] is not None and y['center'] not in (None,0)
    center = 'UNDEFINED' if not defined else 'UNSTABLE_DENOMINATOR' if unstable else 'AVAILABLE'
    release = (center == 'AVAILABLE' and all(total*(total-v) > 0 for v in net)
               and all(s['uncertainty_status'].startswith('AVAILABLE') for s in (x,y)))
    uncertainty = 'WITHHELD_UNCERTAINTY'
    if release:
        families = ([v/y['center'] for v in x['delete_one']],
                    [x['center']/v for v in y['delete_one']])
        zero = all(all(v == math.fsum(f)/10 for v in f) for f in families)
        uncertainty = 'AVAILABLE_ZERO_DISPERSION' if zero else 'AVAILABLE'
    for field, actual in [('center_status',center), ('uncertainty_status',uncertainty)]:
        saved = point[field]
        audit.status_pairs[key[0]][f'ratio {field} {actual} / {saved}'] += 1
        if actual != saved:
            audit.fail(key,'ratio_'+field,actual,saved)
    for field in ('variance','standard_error'):
        if release != (point[field] is not None):
            audit.fail(key,'ratio_'+field+'_availability',release,point[field] is not None)


def check_channels(original, balance, audit, slots, families):
    require(balance['schema']=='hadronization_sample_balance_v1' and
            balance['acceptance']=='both_eta4' and balance['fixed_nch'] is None and
            balance['activity']==original['request_echo']['activity']['stored_field']=='a15_eta4'
            and set(balance['tunes'])==TUNES and balance['events_per_tune']==100000000,
            'balance profile or tune domain differs')
    for d in original['class_boundary_deletions']:
        cuts = balance['tunes'][d['tune_id']]['thresholds'][d['omitted_block']]
        c = d['class_id']
        low = cuts[c-1]+1 if 0 < c <= 10 else 0
        high = cuts[c-2] if c >= 2 else 4095
        require((low,high)==(d['low'],d['high']), 'balance deletion boundaries differ')
    states, partners = _catalog()
    rows, wanted = {}, set()
    for t,data in balance['tunes'].items():
        require(data['block_events']==[10000000]*10, 'balance exposure differs')
        for row in data['partners']:
            c,d,a = row['class_id'],row['trigger_pdg'],row['associate_pdg']
            k = t,c,d,a
            blocks = row['blocks_os_ss_trigger']
            require(row['tune']==t and c in range(12) and a in partners[d] and k not in rows
                    and len(blocks)==10 and all(len(b)==3 and all(type(v) is int and v>=0
                    for v in b) for b in blocks), f'invalid balance row {k}')
            rows[k] = row
            sector = 'charm' if d in (421,4122) else 'beauty'
            role = 'balancing.' + ('activity.' if c else 'integrated.') + sector
            # The original catalogue assigned mixed open flavour to beauty.
            if sector=='charm' and states[a]['nb'] != states[a]['nbbar']:
                audit.coverage[role]['additional_mixed_charm'] += 1
                continue
            wanted.add((role,*k,None))
            if t != 'MONASH':
                wanted.add((role,*k,'MONASH'))
    require(len(rows)==8640 and len(wanted)==12120, 'unexpected fine-yield domain')
    for p in original['points']:
        curve = p['key']['curve']
        role = curve['role_id']
        if role not in published.ROLES:
            continue
        t,ref = curve['tune_id'],curve['reference_tune_id']
        channel = curve['class_id'],curve['trigger_pdg'],curve['associate_pdg']
        key = role,t,*channel,ref
        quantity = 'ratio_to_reference_tune' if ref else 'os_minus_ss_per_trigger'
        require(key in wanted and not p['key']['bins'] and curve['axis_id'] is None
                and curve['profile_id']=='inclusive' and curve['component']=='NONE'
                and curve['quantity']==quantity, f'unexpected or duplicate channel {key}')
        wanted.remove(key)
        slot = slots[published._key(p['key'])]
        def leaves(tune):
            return [r[slot] for r in families[tune]['complements']]
        matched = {u:rows[(u,*channel)] for u in (t,ref) if u is not None}
        _blocks(key,p,matched)
        coverage = audit.coverage[role]
        if ref is None:
            audit.direct(key,matched[t]['yield'],p,leaves(t))
            coverage['direct'] += 1
        else:
            ratio_check(key,matched[t]['yield'],matched[ref]['yield'],p,leaves(t),leaves(ref),audit)
            _screen(key,matched[t],matched[ref],p,audit)
            coverage['derived_ratio'] += 1
            coverage['derived_ratio_screened'] += 1
    require(not wanted, f'missing {len(wanted)} archived channels')
