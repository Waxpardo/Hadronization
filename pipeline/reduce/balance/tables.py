"""Derive numeric publication tables from a verified balance JSON."""
import hashlib
import json
import math
import re
from .observables import (V1_GROUPS, PARTNERS, SECTORS, TRIGGERS, TRIGGER_METRICS,
                          check_partner_counts, paper_groups)
from pipeline.analyze.selection import CLASSES
from .published import SCIENTIFIC_REQUEST, PUBLISHED_MERGE, RAW_REBUILD

from .analysis import _count_series, _trigger_comparisons, _trigger_group, _yield_series
from .estimator import (K, Series, T9_ONE_SIDED_95, T9_TWO_SIDED_95, independent_comparison,
                        closure, ratio, ratio_support, result, with_support)
from .catalog import CATALOG_PIN

SCIENCE = {
    'science_content_sha256': '6d60b120ee9d650ce1e4bf0ddfab973a81e460eef122ba215a5533226167b007',
    'request_sha256': 'a04a3c74f99deecb6ba704ff5e748c88af0e3fb42d3902b04daf171ccc4dc3e5',
    'mixed_sha256': '6ab8fa981509fb304ffc4e8a657db976dc9d549db38da787307a6c7e2d9c2080',
    'catalog_sha256': CATALOG_PIN,
    'display_recipe_sha256': '5cab11e2b74038b5c166edae63221389a2d971ecadf74064f254d1a9f0c90bb8',
}
ALIASES = dict(zip(('MONASH', 'JUNCTIONS', 'CLOSEPACKING'), ('Monash', 'SJ', 'CP')))
TRIGGER_NAMES = dict(zip(TRIGGERS, ('D0', 'Lambda_c+', 'B+', 'Lambda_b0')))
COMPARISON_CLASSES = (0, 1, 6, 10, 2, 3, 4, 5, 7, 8, 9, 11)
BONFERRONI_T9 = 5.045639667266529


def _record_digest(record):
    # public_v4._write serializes the three numerical records this way.
    blob = (json.dumps(record, sort_keys=True, indent=2, allow_nan=False) + '\n').encode('ascii')
    return hashlib.sha256(blob).hexdigest()


def _rebuild_merge(source):
    """Bind a nonhistorical merge to the numerical package checked at release."""
    try:
        records = source['raw_rebuild']
        manifest, report, closure = (records[k] for k in ('manifest', 'report', 'admission'))
        files = manifest['files']
        merged = report['collection_index_sha256']
        attestations = [r['sha256'] for r in manifest['execution_attestation']
                        if r['role'] == 'collection_index']
        if (_record_digest(manifest) != source['numerical_package_manifest_sha256'] or
                _record_digest(report) != files['report.json']['sha256'] or
                _record_digest(closure) != files['admission-closure.json']['sha256'] or
                report['admission_closure_sha256'] != files['admission-closure.json']['sha256'] or
                closure['qualification'] != RAW_REBUILD or
                report['campaign_state'] != 'FULL_ACCEPTED_CAMPAIGN' or
                not re.fullmatch('[0-9a-f]{64}', merged) or merged == PUBLISHED_MERGE or
                closure['collection_index_sha256'] != merged or attestations != [merged] or
                manifest['root_sha256'] != source['root_sha256'] or
                files['numerics.root']['sha256'] != source['root_sha256'] or
                report['root']['root_sha256'] != source['root_sha256'] or
                manifest['science_content_sha256'] != source['science_content_sha256'] or
                any(report[k] != source[k] for k in
                    ('request_sha256', 'scientific_request_sha256', 'science_content_sha256'))):
            raise ValueError('raw rebuild numerical provenance differs')
        return merged
    except (KeyError, TypeError) as exc:
        raise ValueError('incomplete raw rebuild numerical provenance') from exc


def validate_source(data):
    if (data['schema'], data['mode']) != ('hadronization_epjc_balance_v1', 'full_flavour'):
        raise ValueError('expected a full-flavour balance')
    expected_source = SCIENCE.copy()
    source = data['source']
    if 'merged_index_sha256' in source:
        expected_source['merged_index_sha256'] = PUBLISHED_MERGE
    if 'scientific_request_sha256' in source:
        # Execution and presentation bindings can change on a verified replay.
        del expected_source['request_sha256']
        expected_source.update(scientific_request_sha256=SCIENTIFIC_REQUEST,
                               merged_index_sha256=(_rebuild_merge(source) if 'raw_rebuild' in source
                                                    else PUBLISHED_MERGE))
        for key in ('request_sha256','root_sha256','numerical_package_manifest_sha256'):
            if not re.fullmatch('[0-9a-f]{64}', source.get(key,'')):
                raise ValueError('Missing fresh provenance for '+key)
    elif 'raw_rebuild' in source:
        raise ValueError('raw rebuild lacks a scientific request identity')
    for key, expected in expected_source.items():
        if data['source'].get(key) != expected:
            raise ValueError(f'Balance provenance differs for {key}')


def values(name, estimate):
    center = estimate['center']
    if (estimate['uncertainty_status'] == 'AVAILABLE_ZERO_DISPERSION'
            and estimate['standard_error'] != 0):
        raise ValueError(f'Nonzero error labelled zero dispersion for {name}')
    available = estimate['uncertainty_status'].startswith('AVAILABLE')
    status = 'undefined' if center is None else 'valid' if available else 'unstable'
    if estimate['uncertainty_status'] == 'WITHHELD_ZERO_SUPPORT':
        status = 'no_pairs'
    return {name: center, name + '_se': estimate['standard_error'] if status == 'valid' else None,
            name + '_status': status}


def labels(tune, cls):
    return dict(tune=ALIASES[tune], percentile=CLASSES[cls], class_id=cls)


def count_yield(species, denominator_blocks, template):
    net = [sum(s['blocks_os_ss_trigger'][i][0] - s['blocks_os_ss_trigger'][i][1]
               for s in species) for i in range(len(denominator_blocks))]
    numerator = _count_series(net, template)
    denominator = _count_series(denominator_blocks, template)
    return result(ratio(numerator, denominator, denominator))


def epsilon_bounds(estimate):
    e, se = estimate['epsilon'], estimate['epsilon_se']
    if e is None or se is None or se == 0:
        return dict.fromkeys(('epsilon_low95', 'epsilon_high95', 'epsilon_one_sided_low95',
                              'epsilon_simultaneous_lower95', 'epsilon_positive_one_sided_95',
                              'epsilon_positive_two_sided_95'))
    return dict(epsilon_low95=e-T9_TWO_SIDED_95*se, epsilon_high95=e+T9_TWO_SIDED_95*se,
                epsilon_one_sided_low95=e-T9_ONE_SIDED_95*se,
                epsilon_simultaneous_lower95=e-BONFERRONI_T9*se,
                epsilon_positive_one_sided_95=e>T9_ONE_SIDED_95*se,
                epsilon_positive_two_sided_95=e>T9_TWO_SIDED_95*se)


def _points(estimate):
    """One pooled value followed by all matched block deletions."""
    if len(estimate['delete_one']) != K:
        raise ValueError('expected ten matched deletions')
    return (estimate['center'], *estimate['delete_one'])


def _check_ratio(name, numerator, denominator, *estimates):
    # Verify the identity independently of the uncertainty screening.
    for n, d, *saved in zip(_points(numerator), _points(denominator), *map(_points, estimates)):
        expected = None if n is None or d in (None, 0) else n / d
        for value in saved:
            if value == expected:
                continue
            if value is None or expected is None or not math.isclose(value, expected, rel_tol=1e-12):
                raise ValueError(f'inconsistent {name} ratio')


def _check_estimate(name, saved, expected, key, support=None):
    # Older empty channels stored their zero spread before support screening.
    if support == 'ZERO_SUPPORT' and saved['standard_error'] == 0:
        saved = with_support(saved, support)
    for field in ('center', 'delete_one', 'standard_error', 'variance', 'center_status', 'uncertainty_status'):
        if saved[field] != expected[field]:
            raise ValueError(f'inconsistent {name} {field} for {key}')


def _checked_group(group, states, display, template, den):
    """Replay the estimator on ordered counts before quoting any uncertainties."""
    key = group['tune'], group['class_id'], group['trigger_pdg']
    partners = {s['associate_pdg']: s for s in group['species']}
    blocks = {p: s['blocks_os_ss_trigger'] for p, s in partners.items()}
    yields = {p: _yield_series(raw, template) for p, raw in blocks.items()}
    counts = {p: _count_series([os - ss for os, ss, _ in raw], template)
              for p, raw in blocks.items()}
    expected, balance = _trigger_group(key, yields, counts, blocks, {}, _count_series(den, template),
                                       display, states)
    for name in V1_GROUPS:
        _check_estimate(name, group[name], expected[name], key)
    for row in expected['species']:
        pdg, support = row['associate_pdg'], row['support_status']
        if partners[pdg]['support_status'] != support:
            raise ValueError(f'inconsistent partner support for {key}, PDG {pdg}')
        for name in PARTNERS:
            _check_estimate(name, partners[pdg][name], row[name], (*key, pdg), support)
    return balance


def table_rows(data):
    validate_source(data)
    states, groups = paper_groups(data)
    mixed = {p for p, s in states.items() if s['nb'] != s['nbbar'] and s['nc'] != s['ncbar']}
    by_pdg = {(c, t, u, s['associate_pdg']): s
              for (c, t, u), group in groups.items() for s in group['species']}
    check_partner_counts(by_pdg)
    shown = {key: set(g['displayed_associate_pdgs']) for key, g in groups.items()}
    balances = {}
    closure_rows, partners, corrections, ratios = [], [], [], []
    for cls in range(12):
        for trigger in TRIGGERS:
            for tune in ALIASES:
                key = cls, trigger, tune
                group = groups[key]
                species = group['species']
                display = shown[key]
                label = dict(**labels(tune, cls), trigger=TRIGGER_NAMES[trigger], trigger_pdg=trigger)
                row = dict(**label, species=len(species), displayed_species=len(display))
                for field, metric in V1_GROUPS.items():
                    row.update(values(metric.column, group[field]))
                template = Series.from_result(group['total'])
                deficit = closure(template)
                for field in ('center', 'delete_one', 'standard_error'):
                    if group['epsilon'][field] != deficit[field]:
                        raise ValueError(f'inconsistent epsilon {field} for {key}')
                _check_ratio('displayed fraction', group['displayed_sum'], group['total'],
                             group['displayed_fraction'])
                baryons = _points(group['baryon_fraction'])
                mesons = _points(group['meson_fraction'])
                if any(b is None or m is None or not math.isclose(b + m, 1., rel_tol=1e-12)
                       for b, m in zip(baryons, mesons)):
                    raise ValueError(f'inconsistent baryon and meson shares for {key}')
                den = [b[2] for b in species[0]['blocks_os_ss_trigger']]
                balances[key] = _checked_group(group, states, display, template, den)
                mixed_species = [s for s in species if s['associate_pdg'] in mixed]
                legacy = group['total'] if trigger in SECTORS['beauty'] else count_yield(
                    [s for s in species if s['associate_pdg'] not in mixed], den, template)
                row.update(values('mixed', count_yield(mixed_species, den, template)))
                row.update(values('published_sector_sum', legacy))
                row.update(epsilon_bounds(row))
                closure_rows.append(row)
                for s in sorted(species, key=lambda s: (s['associate_pdg'] not in display,
                                                         abs(s['associate_pdg']))):
                    p = s['associate_pdg']
                    support = ('no_pairs' if s['support_status'] == 'ZERO_SUPPORT' else
                               'balance_zero' if s['yield']['center'] == 0 else 'present')
                    partner = dict(**label, os_pdg=p, ss_pdg=-p, os_name=s['name'],
                                   type=s['kind'], displayed=p in display, has_c_and_b=p in mixed,
                                   support=support)
                    for field, (_, column) in PARTNERS.items():
                        partner.update(values(column, with_support(s[field], s['support_status'])))
                    partners.append(partner)
    class_order = {cls: i for i, cls in enumerate(COMPARISON_CLASSES)}

    def comparison_key(record):
        cls, tune = record['class_id'], record['tune']
        _, trigger = SECTORS[record['sector']]
        p = record['meson_associate_pdg']
        return class_order[cls], trigger, list(ALIASES).index(tune), p not in shown[cls, trigger, tune], abs(p)

    seen, comparisons = {}, {}
    for record in sorted(data['comparisons'], key=comparison_key):
        cls, tune, sector = (record[field] for field in ('class_id', 'tune', 'sector'))
        b, m = SECTORS[sector]
        p, a = record['meson_associate_pdg'], record['baryon_associate_pdg']
        label = dict(**labels(tune, cls), sector=sector, lambda_pdg=b, meson_pdg=m)
        key = cls, tune, sector
        factor = record['C']
        if key not in seen:
            _check_ratio('C', groups[cls, b, tune]['total'], groups[cls, m, tune]['total'], factor)
            corrections.append(dict(**label, **values('C', factor)))
            seen[key] = factor
        elif seen[key] != factor:
            raise ValueError(f'inconsistent correction for {key}')
        left, right = by_pdg[cls, b, tune, a], by_pdg[cls, m, tune, p]
        support = ratio_support(left['support_status'], right['support_status'])
        if any(record.get(k, v) != v for k, v in support.items()):
            raise ValueError(f'Inconsistent support for {key}, PDG {p}')
        raw, direct, reconstructed = (with_support(record[k], support['support_status'])
                                      for k in TRIGGER_METRICS)
        if direct['center'] is not None:
            se, via_se = direct['standard_error'], reconstructed['standard_error']
            if ((se is None) != (via_se is None) or
                    (se is not None and not math.isclose(se, via_se, rel_tol=1e-10, abs_tol=1e-14))):
                raise ValueError(f'Inconsistent trigger ratio precision for {key}, PDG {p}')
        _check_ratio('raw K', left['yield'], right['yield'], raw)
        _check_ratio('corrected K', left['fraction'], right['fraction'], direct)
        _check_ratio('corrected K', raw, factor, direct, reconstructed)
        comparisons[key, p] = record
        ratios.append(dict(**label, os_lambda_pdg=a, os_meson_pdg=p,
                           os_lambda_name=states[a]['name'], os_meson_name=states[p]['name'],
                           displayed=p in shown[cls, m, tune],
                           numerator_support=support['numerator_support_status'],
                           denominator_support=support['denominator_support_status'],
                           K_dispersion=direct['uncertainty_status'],
                           **values('K_raw', raw), **values('C', factor),
                           **values('K_corrected', direct), **values('K_raw_over_C', reconstructed),
                           identity='undefined' if direct['center'] is None else 'equal_within_roundoff'))
    # Both division orders can have the same spurious spread. Reuse the
    # integer-count precision checks and the joint denominator screens.
    for key in seen:
        cls, tune, sector = key
        b, m = SECTORS[sector]
        for expected in _trigger_comparisons(tune, cls, sector, balances[cls, b, tune],
                                             balances[cls, m, tune]):
            p = expected['meson_associate_pdg']
            record = comparisons[key, p]
            _check_estimate('C', record['C'], expected['C'], key)
            for name in TRIGGER_METRICS:
                _check_estimate(name, record[name], expected[name], (*key, p), expected['support_status'])
    if (len(closure_rows), len(partners), len(corrections), len(ratios)) != (144, 8640, 72, 4320):
        raise ValueError('Balance table domain differs')
    return dict(closure=closure_rows, partners=partners, corrections=corrections, ratios=ratios,
                activity_ratios=activity_ratios(groups))


def activity_ratios(groups):
    """Lower panels use the same independent-tune deletions as projection ratios."""
    rows = []
    for cls in range(1, 12):
        for trigger in TRIGGERS:
            ref = groups[cls, trigger, 'MONASH']
            for tune in ('JUNCTIONS', 'CLOSEPACKING'):
                obs = groups[cls, trigger, tune]
                row = dict(**labels(tune, cls), reference='Monash', trigger_pdg=trigger)
                for field in ('epsilon', 'displayed_fraction', 'baryon_fraction'):
                    key = V1_GROUPS[field].column
                    a, b = Series.from_result(obs[field]), Series.from_result(ref[field])
                    v, se, status, _ = independent_comparison(a, b, ratio)
                    if not status.startswith('AVAILABLE'):
                        raise ValueError(f'Unresolved activity contrast {row} {key}')
                    row[key], row[key+'_se'] = v, se
                rows.append(row)
    return rows
