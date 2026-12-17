"""Build the signed published-flavour observables from authenticated parents."""
import json
import hashlib
from collections import defaultdict
from pathlib import Path

from pipeline.epjc.estimator import Series, combine, ratio, closure, result, _sum
from pipeline.epjc.supplement import TUNES, read_mixed, CATALOG_PIN

TRIGGERS = (421, 4122, 521, 5122)


def _num(value):
    return None if value is None else float.fromhex(value)


def _series(p):
    return Series(_num(p['center']), tuple(_num(x) for x in p['leaves']),
                  p['center_status'], p['uncertainty_status'], tuple(p['reasons']))


def _stable_boundaries(data):
    boundaries={(x['tune_id'],x['class_id']): x for x in data['class_boundaries']}
    if (len(boundaries)!=36 or len(data['class_boundary_deletions'])!=396
            or any(x['boundary_status'] != 'RESOLVED' for x in boundaries.values())):
        raise ValueError('published class boundary domain differs')
    seen=set()
    for d in data['class_boundary_deletions']:
        key=(d['tune_id'],d['class_id']); code=(*key,d['omitted_block'])
        if code in seen or key not in boundaries or d['omitted_block'] not in range(11):
            raise ValueError('published class deletion identity differs')
        seen.add(code); b=boundaries[key]
        if (d['status']!='RESOLVED' or d['low']!=b['actual_integer_low'] or
                d['high']!=b['actual_integer_high'] or d['empty']!=b['empty']):
            raise ValueError('class boundary is unresolved or changes under deletion')
    if len(seen)!=396:raise ValueError('published class deletion missing')
    return boundaries


def _trigger_blocks(points):
    values={}
    for p in points:
        c=p['key']['curve']; k=(c['tune_id'],c['class_id'],c['trigger_pdg'])
        blockmap={b['block_id']:b for b in p['block_values'] if b['tune_id']==c['tune_id']}
        if set(blockmap)!=set(range(1,11)):
            raise ValueError('published trigger block domain differs')
        for block, rec in blockmap.items():
            if (rec['events']!=10000000 or rec['event_weight_terms']!=10000000 or
                    any(_num(rec[k])!=10000000 for k in ('sumw','sumw2','sumabsw'))):
                raise ValueError('published block exposure or unit weights differ')
            comp={x['id']:_num(x['value']) for x in rec['additive_components']}
            if 'trigger' not in comp or not comp['trigger'].is_integer():
                raise ValueError('published trigger block is not an exact integer')
            key=(k[0],block,k[1],k[2]); t=int(comp['trigger'])
            if key in values and values[key]!=t:
                raise ValueError('published trigger denominators differ by associate')
            values[key]=t
    if len(values)!=3*12*4*10:raise ValueError('published trigger domain incomplete')
    return values


def _count_series(values, template):
    if len(values)!=10:raise ValueError('count block domain differs')
    return Series(_sum(values),tuple(_sum(v for i,v in enumerate(values) if i!=j) for j in range(10)),template.center_status,template.uncertainty_status,template.reasons)


def _supplement_series(rows, tune, cls, trigger, associate, template):
    values=[rows[tune,b,cls,trigger,associate] for b in range(1,11)]
    def evaluate(indices):
        indices=tuple(indices)
        os_count=sum(values[i][0] for i in indices);ss_count=sum(values[i][1] for i in indices);den=sum(values[i][2] for i in indices)
        return None if den==0 else (os_count-ss_count)/den
    # The template supplies the common trigger and boundary eligibility only.
    # Its dispersion describes an unrelated published species.
    status = template.uncertainty_status
    if status == 'AVAILABLE_ZERO_DISPERSION':
        status = 'AVAILABLE'
    return Series(evaluate(range(10)),
                  tuple(evaluate(i for i in range(10) if i != j) for j in range(10)),
                  template.center_status, status, template.reasons)


def build(data, catalog_path, recipe_path, mixed_path=None, mixed_sha256=None):
    _stable_boundaries(data)
    catalog_bytes=Path(catalog_path).read_bytes(); recipe_bytes=Path(recipe_path).read_bytes()
    if hashlib.sha256(catalog_bytes).hexdigest()!=CATALOG_PIN:raise ValueError('heavy catalog pin differs')
    if hashlib.sha256(recipe_bytes).hexdigest()!='5cab11e2b74038b5c166edae63221389a2d971ecadf74064f254d1a9f0c90bb8':raise ValueError('display recipe pin differs')
    states=json.loads(catalog_bytes)['states']; bypdg={x['pdg']:x for x in states}
    groups=defaultdict(dict); count_groups=defaultdict(dict); raw_groups=defaultdict(dict); semantic_ids=defaultdict(dict)
    for p in data['points']:
        c=p['key']['curve']; k=(c['tune_id'],c['class_id'],c['trigger_pdg']); a=c['associate_pdg']
        if a in groups[k]:raise ValueError('duplicate published fine species')
        groups[k][a]=_series(p);semantic_ids[k][a]=p['semantic_id']
        blocks={b['block_id']:b for b in p['block_values'] if b['tune_id']==c['tune_id']}
        if set(blocks)!=set(range(1,11)):raise ValueError('published count blocks differ')
        net=[]; raw=[]
        for block in range(1,11):
            comps={z['id']:_num(z['value']) for z in blocks[block]['additive_components']}
            if not {'pair_os','pair_ss','trigger'}.issubset(comps):raise ValueError('published pair components differ')
            if any(not comps[v].is_integer() or comps[v]<0 for v in ('pair_os','pair_ss','trigger')):raise ValueError('published count not an exact nonnegative integer')
            raw.append([int(comps['pair_os']),int(comps['pair_ss']),int(comps['trigger'])])
            net.append(comps['pair_os']-comps['pair_ss'])
        count_groups[k][a]=_count_series(net,groups[k][a]);raw_groups[k][a]=raw
        saved=groups[k][a]
        def reconstruct(indices):
            selected=[raw[i] for i in indices]; denominator=sum(x[2] for x in selected)
            return None if denominator==0 else (sum(x[0] for x in selected)-sum(x[1] for x in selected))/denominator
        if saved.center != reconstruct(range(10)):
            raise ValueError('published pooled primitive differs from saved center')
        for omitted,leaf in enumerate(saved.leaves):
            if leaf is not None and leaf != reconstruct(i for i in range(10) if i!=omitted):
                raise ValueError('published delete-one primitive differs from saved leaf')
    if len(groups)!=3*12*4:raise ValueError('published tune/class/trigger domain differs')
    trigger_counts=_trigger_blocks(data['points'])
    mixed=None
    if mixed_path is not None:
        mixed=read_mixed(mixed_path,mixed_sha256,catalog_path,trigger_counts)
    elif mixed_sha256 is not None:raise ValueError('mixed digest requires mixed input')
    recipe=json.loads(recipe_bytes);sector={x['id']:x for x in recipe['sectors']}
    display={421:{x[1] for x in sector['charm']['associate_pairs']},4122:{x[0] for x in sector['charm']['associate_pairs']},521:{x[1] for x in sector['beauty']['associate_pairs']},5122:{x[0] for x in sector['beauty']['associate_pairs']}}
    for key, group in sorted(groups.items()):
        tune,cls,trigger=key; counts=count_groups[key]; sector_name='charm' if trigger in (421,4122) else 'beauty'; expected=42 if sector_name=='charm' else 59
        flavour=0 if sector_name=='charm' else 1
        def charge(state):return (state['nc']-state['ncbar'],state['nb']-state['nbbar'])
        trigger_charge=charge(bypdg[trigger])[flavour]
        def original_sector(state):
            c,b=charge(state)
            return 'beauty' if b else 'charm' if c else None
        expected_ids={state['pdg'] for state in states if original_sector(state)==sector_name and charge(state)[flavour]*trigger_charge<0}
        if len(group)!=expected or set(group)!=expected_ids:raise ValueError('published fine species domain differs: '+str(key))
        if mixed is not None and sector_name=='charm':
            from pipeline.epjc.supplement import mixed_species
            template=next(iter(group.values()))
            for a in mixed_species(catalog_path):
                if a in group:raise ValueError('mixed species duplicates published domain')
                group[a]=_supplement_series(mixed,tune,cls,trigger,a,template)
                counts[a]=_count_series([mixed[tune,b,cls,trigger,a][0]-mixed[tune,b,cls,trigger,a][1] for b in range(1,11)],template)
                raw_groups[key][a]=[list(mixed[tune,b,cls,trigger,a]) for b in range(1,11)]
    out, comparisons = _observables(groups, count_groups, raw_groups, semantic_ids,
                                    trigger_counts, display, bypdg, tune_order=TUNES)
    return {'schema':'hadronization_epjc_balance_v1','mode':'full_flavour' if mixed is not None else 'published_beauty_first_legacy',
            'source':{'root_sha256':data['root_sha256'],'science_content_sha256':data['science_content_sha256'],'request_sha256':data['request_sha256'],'mixed_sha256':mixed_sha256,'catalog_sha256':CATALOG_PIN,'display_recipe_sha256':'5cab11e2b74038b5c166edae63221389a2d971ecadf74064f254d1a9f0c90bb8'},
            'units':{'yield':'per_trigger','normalized_fractions':'dimensionless','trigger_ratios':'dimensionless','raw_blocks':'weighted_counts'},
            'scope_note':('full open charm and beauty, one hadron per identified associate' if mixed is not None else 'legacy beauty-first allocation: charm excludes mixed beauty-bearing species; epsilon is a subset diagnostic'),
            'class_boundaries':data['class_boundaries'],'class_boundary_deletions':data['class_boundary_deletions'],
            'observables':out,'comparisons':comparisons}


def _observables(groups, count_groups, raw_groups, semantic_ids, trigger_counts,
                 display, bypdg, *, denominators=None, tune_order=None):
    """Evaluate the common balance observables for one acceptance profile."""
    out=[]; series={}; sums={}
    for key, group in sorted(groups.items()):
        tune, cls, trigger = key
        counts = count_groups[key]
        sector_name = 'charm' if trigger in (421, 4122) else 'beauty'
        if not display[trigger].issubset(group):raise ValueError('display domain not in full group')
        total_counts=combine([counts[a] for a in sorted(counts)])
        template=next(iter(group.values()))
        trigger_series = (denominators[key] if denominators is not None else
                          _count_series([trigger_counts[tune,b,cls,trigger] for b in range(1,11)],template))
        total=ratio(total_counts,trigger_series,trigger_series)
        visible_counts=combine([counts[a] for a in sorted(display[trigger])])
        visible=ratio(visible_counts,trigger_series,trigger_series)
        sums[key]=(total,total_counts)
        baryons=[];mesons=[];species=[]
        for a,s in sorted(group.items()):
            if a not in bypdg:raise ValueError('associate missing in catalog')
            kind='baryon' if abs(a)//1000%10 else 'meson'
            (baryons if kind=='baryon' else mesons).append(counts[a])
            species.append({'associate_pdg':a,'name':bypdg[a]['name'],'kind':kind,'source_semantic_id':semantic_ids[key].get(a),'source_kind':'published' if a in semantic_ids[key] else 'mixed_supplement','support_status':'ZERO_SUPPORT' if all(b[0]==0 and b[1]==0 for b in raw_groups[key][a]) else 'POPULATED','blocks_os_ss_trigger':raw_groups[key][a],'yield':result(s),'fraction':result(ratio(counts[a],total_counts,total_counts))})
            series[tune,cls,trigger,a]=(s,counts[a])
        out.append({'tune':tune,'class_id':cls,'trigger_pdg':trigger,'sector':sector_name,'state_count':len(group),'displayed_associate_pdgs':sorted(display[trigger]),'total':result(total),'epsilon':closure(total),'displayed_sum':result(visible),'displayed_fraction':result(ratio(visible_counts,total_counts,total_counts)),'baryon_fraction':result(ratio(combine(baryons),total_counts,total_counts)),'meson_fraction':result(ratio(combine(mesons),total_counts,total_counts)),'species':species})
    comparisons=[]
    available = dict.fromkeys(k[0] for k in groups)
    if tune_order is not None and available.keys() != set(tune_order):
        raise ValueError('comparison tune domain differs')
    for tune in (available if tune_order is None else tune_order):
        for cls in sorted({c for t,c,_ in groups if t == tune}):
            for sector_name,bt,mt in [('charm',4122,421),('beauty',5122,521)]:
                factor=1 if sector_name=='charm' else -1
                btotal,bcounts=sums[tune,cls,bt];mtotal,mcounts=sums[tune,cls,mt]
                c=ratio(btotal,mtotal,mcounts)
                for a in sorted(groups[tune,cls,bt]):
                    y,baryon_counts=series[tune,cls,bt,a]
                    match=series.get((tune,cls,mt,factor*a))
                    if match is None:raise ValueError('comparison associate domain differs')
                    meson,meson_counts=match
                    raw=ratio(y,meson,meson_counts);corr=ratio(ratio(baryon_counts,bcounts,bcounts),ratio(meson_counts,mcounts,mcounts),meson_counts)
                    reconstructed=ratio(raw,c,mcounts)
                    differences=[None if a is None or b is None else a-b for a,b in zip(reconstructed.leaves,corr.leaves)]
                    comparisons.append({'agreement':{'center_difference':None if reconstructed.center is None or corr.center is None else reconstructed.center-corr.center,'delete_one_differences':differences},'tune':tune,'class_id':cls,'sector':sector_name,'baryon_associate_pdg':a,'meson_associate_pdg':factor*a,'K_raw':result(raw),'C':result(c),'K_corrected':result(corr),
                                        'K_raw_over_C':result(reconstructed)})
    return out, comparisons
