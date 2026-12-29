"""Build the signed published-flavour observables from authenticated parents."""
import json
import hashlib
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from .estimator import (
    K, Series, _sum, closure, combine, corrected_precision, count_precision, pair_support,
    ratio, ratio_support, result, with_support,
)
from .observables import SECTORS, TRIGGERS, displayed_channels, hadron_kind
from pipeline.analyze.selection import RECIPES
from .catalog import CATALOG_PIN, TUNES, catalog, mixed_species, read_mixed

BLOCKS = range(1, K + 1)
PAPER_EXPOSURE = 10_000_000
DISPLAY_PIN = RECIPES['trigger-comparison.json']


def _num(value):
    return None if value is None else float.fromhex(value)


def _series(p):
    return Series(_num(p['center']), tuple(_num(x) for x in p['leaves']),
                  p['center_status'], p['uncertainty_status'], tuple(p['reasons']))


def _stable_boundaries(data):
    """The paper sample has fixed integer edges under every deletion."""
    boundaries = {(row['tune_id'], row['class_id']): row for row in data['class_boundaries']}
    domain = {(tune, cls) for tune in TUNES for cls in range(12)}
    if (boundaries.keys() != domain or len(data['class_boundaries']) != len(domain)
            or any(row['boundary_status'] != 'RESOLVED' for row in boundaries.values())):
        raise ValueError('published class boundary domain differs')
    remaining = {(tune, cls, block) for tune, cls in domain for block in range(K + 1)}
    for row in data['class_boundary_deletions']:
        key = row['tune_id'], row['class_id']
        identity = (*key, row['omitted_block'])
        if identity not in remaining:
            raise ValueError('published class deletion identity differs')
        remaining.remove(identity)
        fixed = boundaries[key]
        if (row['status'] != 'RESOLVED' or row['low'] != fixed['actual_integer_low']
                or row['high'] != fixed['actual_integer_high'] or row['empty'] != fixed['empty']):
            raise ValueError('class boundary is unresolved or changes under deletion')
    if remaining:
        raise ValueError('published class deletion missing')
    return boundaries


def _published_blocks(point, key, triggers):
    """Admit each block once and check its common denominator across species."""
    tune, cls, trigger = key
    rows = [row for row in point['block_values'] if row['tune_id'] == tune]
    rows.sort(key=lambda row: row['block_id'])
    if [row['block_id'] for row in rows] != list(BLOCKS):
        raise ValueError('published count blocks differ')
    raw = []
    for row in rows:
        weights = (_num(row[field]) for field in ('sumw', 'sumw2', 'sumabsw'))
        if (row['events'] != PAPER_EXPOSURE or row['event_weight_terms'] != PAPER_EXPOSURE
                or any(weight != PAPER_EXPOSURE for weight in weights)):
            raise ValueError('published block exposure or unit weights differ')
        components = {c['id']: _num(c['value']) for c in row['additive_components']}
        values = [components.get(name) for name in ('pair_os', 'pair_ss', 'trigger')]
        if any(v is None or v < 0 or not v.is_integer() for v in values):
            raise ValueError('published count not an exact nonnegative integer')
        counts = [int(v) for v in values]
        identity = tune, row['block_id'], cls, trigger
        if triggers.setdefault(identity, counts[2]) != counts[2]:
            raise ValueError('published trigger denominators differ by associate')
        raw.append(counts)
    return raw


def _count_series(values, template):
    if len(values) != K:
        raise ValueError('count block domain differs')
    leaves = tuple(_sum(v for i, v in enumerate(values) if i != j) for j in range(K))
    return Series(_sum(values), leaves, template.center_status,
                  template.uncertainty_status, template.reasons)


def _yield_series(raw, template):
    """Reconstruct pooled and delete-one yields from integer OS, SS and trigger counts."""
    net = [os - ss for os, ss, _ in raw]
    pairs = sum(net)
    triggers = sum(t for _, _, t in raw)

    def per_trigger(n, d):
        return n / d if d else None

    leaves = tuple(per_trigger(pairs - n, triggers - t) for n, (_, _, t) in zip(net, raw))
    # Only trigger and boundary eligibility are shared between species.
    status = template.uncertainty_status
    if status == 'AVAILABLE_ZERO_DISPERSION':
        status = 'AVAILABLE'
    return Series(per_trigger(pairs, triggers), leaves, template.center_status, status, template.reasons)


def _published_groups(points, signed_counts=None):
    groups, blocks, ids = defaultdict(dict), defaultdict(dict), defaultdict(dict)
    triggers = {}
    for point in points:
        curve = point['key']['curve']
        key = curve['tune_id'], curve['class_id'], curve['trigger_pdg']
        pdg = curve['associate_pdg']
        if pdg in groups[key]:
            raise ValueError('duplicate published fine species')
        raw = _published_blocks(point, key, triggers)
        if signed_counts is not None:
            # Compare OS and SS separately. Equal offsets cancel in their difference.
            tune, cls, trigger = key
            u = TUNES.index(tune)
            counts = [[signed_counts[u, b, cls, trigger, p] for p in (pdg, -pdg, 0)]
                      for b in BLOCKS]
            if raw != counts:
                raise ValueError(f'signed OS, SS or trigger blocks differ for {key}, {pdg}')
        saved = _series(point)
        actual = _yield_series(raw, saved)
        if saved.center != actual.center:
            raise ValueError('published pooled primitive differs from saved center')
        if any(v != w and (signed_counts is not None or v is not None)
               for v, w in zip(saved.leaves, actual.leaves)):
            raise ValueError('published delete-one primitive differs from saved leaf')
        groups[key][pdg] = saved
        blocks[key][pdg] = raw
        ids[key][pdg] = point['semantic_id']
    expected = {(t, c, h) for t in TUNES for c in range(12) for h in TRIGGERS}
    if groups.keys() != expected:
        raise ValueError('published tune/class/trigger domain differs')
    return groups, blocks, ids, triggers


def build(data, catalog_path, recipe_path, mixed_path=None, mixed_sha256=None, *, signed_counts=None):
    _stable_boundaries(data)
    states, partners = catalog(catalog_path)
    recipe = Path(recipe_path).read_bytes()
    if hashlib.sha256(recipe).hexdigest() != DISPLAY_PIN:
        raise ValueError('display recipe pin differs')
    display = {t: set(ids) for t, ids in displayed_channels(json.loads(recipe)).items()}
    groups, blocks, ids, triggers = _published_groups(data['points'], signed_counts)
    if mixed_path is None and mixed_sha256 is not None:
        raise ValueError('mixed digest requires mixed input')
    mixed = None if mixed_path is None else read_mixed(mixed_path, mixed_sha256, catalog_path, triggers)

    # The historic angular domain assigns mixed states to beauty only.
    extra = mixed_species(catalog_path)
    counts = defaultdict(dict)
    for key, group in groups.items():
        tune, cls, trigger = key
        charm = trigger in SECTORS['charm']
        expected = set(partners[trigger])
        if charm:
            expected.difference_update(extra)
        if group.keys() != expected or len(group) != (42 if charm else 59):
            raise ValueError(f'published fine species domain differs: {key}')
        if mixed is not None and charm:
            template = next(iter(group.values()))
            for pdg in extra:
                raw = [list(mixed[tune, b, cls, trigger, pdg]) for b in BLOCKS]
                blocks[key][pdg] = raw
                group[pdg] = _yield_series(raw, template)
        for pdg, raw in blocks[key].items():
            net = [os - ss for os, ss, _ in raw]
            counts[key][pdg] = _count_series(net, group[pdg])

    results, comparisons = _observables(groups, counts, blocks, ids, triggers, display, states,
                                        tune_order=TUNES)
    source = {key: data[key] for key in ('root_sha256', 'science_content_sha256', 'request_sha256')}
    source.update(mixed_sha256=mixed_sha256, catalog_sha256=CATALOG_PIN, display_recipe_sha256=DISPLAY_PIN)
    return {
        'schema': 'hadronization_epjc_balance_v1',
        'mode': 'full_flavour' if mixed is not None else 'published_beauty_first_legacy',
        'source': source,
        'units': {'yield': 'per_trigger', 'normalized_fractions': 'dimensionless',
                  'trigger_ratios': 'dimensionless', 'raw_blocks': 'weighted_counts'},
        'scope_note': ('full open charm and beauty, one hadron per identified associate'
                       if mixed is not None else
                       'legacy beauty-first allocation: charm excludes mixed beauty-bearing species; epsilon is a subset diagnostic'),
        'class_boundaries': data['class_boundaries'],
        'class_boundary_deletions': data['class_boundary_deletions'],
        'observables': results,
        'comparisons': comparisons,
    }


@dataclass
class _TriggerBalance:
    """Joint series reused in the comparison of two trigger species."""
    yields: dict
    counts: dict
    fractions: dict
    support: dict
    total: Series
    total_counts: Series
    triggers: Series


def _trigger_group(key, yields, counts, blocks, semantic_ids, triggers, display, catalog, *, subsets=None):
    tune, cls, trigger = key
    if not display.issubset(yields):
        raise ValueError('display domain not in full group')
    ids = sorted(yields)
    total_counts = combine([counts[a] for a in ids])
    total = ratio(total_counts, triggers, triggers)
    visible = combine([counts[a] for a in sorted(display)])
    fractions = {}
    support = {}
    species = []
    kinds = {'baryon': [], 'meson': []}
    for pdg in ids:
        if pdg not in catalog:
            raise ValueError('associate missing in catalog')
        kind = hadron_kind(pdg)
        kinds[kind].append(pdg)
        support[pdg] = pair_support(blocks[pdg])
        fractions[pdg] = ratio(counts[pdg], total_counts, total_counts)
        species.append({
            'associate_pdg': pdg, 'name': catalog[pdg]['name'], 'kind': kind,
            'source_semantic_id': semantic_ids.get(pdg),
            'source_kind': 'published' if pdg in semantic_ids else 'mixed_supplement',
            'support_status': support[pdg], 'blocks_os_ss_trigger': blocks[pdg],
            'yield': with_support(result(yields[pdg]), support[pdg]),
            'fraction': with_support(result(fractions[pdg]), support[pdg]),
        })

    def subset_support(pdgs):
        return 'POPULATED' if any(support[a] == 'POPULATED' for a in pdgs) else 'ZERO_SUPPORT'

    def share(pdgs):
        numerator = combine([counts[a] for a in pdgs])
        return with_support(result(ratio(numerator, total_counts, total_counts)), subset_support(pdgs))

    full_support = subset_support(ids)
    visible_support = subset_support(display)
    row = {
        'tune': tune, 'class_id': cls, 'trigger_pdg': trigger,
        'sector': 'charm' if trigger in SECTORS['charm'] else 'beauty',
        'state_count': len(ids), 'displayed_associate_pdgs': sorted(display),
        'total': with_support(result(total), full_support),
        'epsilon': with_support(closure(total), full_support),
        'displayed_sum': with_support(result(ratio(visible, triggers, triggers)), visible_support),
        'displayed_fraction': with_support(
            result(ratio(visible, total_counts, total_counts)), visible_support),
        'baryon_fraction': share(kinds['baryon']),
        'meson_fraction': share(kinds['meson']),
        'species': species,
    }
    if subsets:
        for name, pdgs in subsets.items():
            if name in row:
                raise ValueError(f'reserved group metric {name}')
            row[name] = share(pdgs)
    return row, _TriggerBalance(yields, counts, fractions, support, total, total_counts, triggers)


def _agreement(reconstructed, direct):
    def difference(a, b):
        return None if a is None or b is None else a - b

    return {
        'center_difference': difference(reconstructed.center, direct.center),
        'delete_one_differences': [difference(a, b) for a, b in
                                   zip(reconstructed.leaves, direct.leaves)],
    }


def _trigger_comparisons(tune, cls, sector, baryon, meson):
    sign = 1 if sector == 'charm' else -1
    correction = ratio(baryon.total, meson.total, meson.total_counts)
    correction_result, = count_precision(
        result(correction),
        counts=(baryon.total_counts, baryon.triggers, meson.total_counts, meson.triggers))
    if 'POPULATED' not in baryon.support.values():
        correction_result = with_support(correction_result, 'ZERO_SUPPORT')
    for bp in sorted(baryon.yields):
        mp = sign * bp
        if mp not in meson.yields:
            raise ValueError('comparison associate domain differs')
        support = ratio_support(baryon.support[bp], meson.support[mp])
        raw = ratio(baryon.yields[bp], meson.yields[mp], meson.counts[mp])
        raw_result, = count_precision(
            result(raw),
            counts=(baryon.counts[bp], baryon.triggers, meson.counts[mp], meson.triggers))
        direct = ratio(baryon.fractions[bp], meson.fractions[mp], meson.counts[mp])
        # C = S_b/S_m already screens the meson sum. Dividing by C introduces
        # the baryon sum as a denominator, just as in the direct fraction.
        reconstructed = ratio(raw, correction, baryon.total_counts)
        direct_result, via_result = corrected_precision(
            result(direct), result(reconstructed),
            counts=(baryon.counts[bp], baryon.total_counts, meson.counts[mp], meson.total_counts))
        yield {
            'tune': tune, 'class_id': cls, 'sector': sector,
            'baryon_associate_pdg': bp, 'meson_associate_pdg': mp,
            **support,
            'K_raw': with_support(raw_result, support['support_status']),
            'C': correction_result,
            'K_corrected': with_support(direct_result, support['support_status']),
            'K_raw_over_C': with_support(via_result, support['support_status']),
            'agreement': _agreement(reconstructed, direct),
        }


def _observables(groups, count_groups, raw_groups, semantic_ids, trigger_counts,
                 display, bypdg, *, denominators=None, tune_order=None, subsets=None):
    """Evaluate the common balance observables for one acceptance profile."""
    out, balances = [], {}
    for key, group in sorted(groups.items()):
        tune, cls, trigger = key
        if denominators is None:
            blocks = [trigger_counts[tune, b, cls, trigger] for b in range(1, K + 1)]
            triggers = _count_series(blocks, next(iter(group.values())))
        else:
            triggers = denominators[key]
        row, balances[key] = _trigger_group(key, group, count_groups[key], raw_groups[key],
                                            semantic_ids[key], triggers, display[trigger], bypdg,
                                            subsets=subsets[trigger] if subsets else None)
        out.append(row)

    available = dict.fromkeys(k[0] for k in groups)
    if tune_order is not None and available.keys() != set(tune_order):
        raise ValueError('comparison tune domain differs')
    comparisons = []
    for tune in (available if tune_order is None else tune_order):
        for cls in sorted({c for t, c, _ in groups if t == tune}):
            for sector, (bt, mt) in SECTORS.items():
                comparisons.extend(_trigger_comparisons(
                    tune, cls, sector, balances[tune, cls, bt], balances[tune, cls, mt]))
    return out, comparisons
