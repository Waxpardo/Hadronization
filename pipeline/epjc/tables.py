"""Derive numeric publication tables from a verified EPJC balance JSON."""
import hashlib
import json
import math
import re
from .selection import CLASSES
from .published import SCIENTIFIC_REQUEST, PUBLISHED_MERGE
from pathlib import Path

from pipeline.epjc.analysis import TRIGGERS, _count_series
from pipeline.epjc.estimator import ratio_support, with_support, Series, T9_ONE_SIDED_95, T9_TWO_SIDED_95, ratio, result
from pipeline.epjc.supplement import CATALOG_PIN

CATALOG = Path(__file__).resolve().parents[2] / 'config/heavy-catalog.json'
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
def validate_source(data):
    if (data['schema'], data['mode']) != ('hadronization_epjc_balance_v1', 'full_flavour'):
        raise ValueError('expected a full-flavour EPJC balance')
    expected_source = SCIENCE.copy()
    source = data['source']
    if 'scientific_request_sha256' in source:
        # Execution and presentation bindings can change on a verified replay.
        del expected_source['request_sha256']
        expected_source.update(scientific_request_sha256=SCIENTIFIC_REQUEST,
                               merged_index_sha256=PUBLISHED_MERGE)
        for key in ('request_sha256','root_sha256','numerical_package_manifest_sha256'):
            if not re.fullmatch('[0-9a-f]{64}', source.get(key,'')):
                raise ValueError('Missing fresh provenance for '+key)
    for key, expected in expected_source.items():
        if data['source'].get(key) != expected:
            raise ValueError(f'EPJC provenance differs for {key}')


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


def table_rows(data):
    validate_source(data)
    catalog = CATALOG.read_bytes()
    if hashlib.sha256(catalog).hexdigest() != CATALOG_PIN:
        raise ValueError('heavy catalog digest differs')
    states = {s['pdg']: s for s in json.loads(catalog)['states']}
    mixed = {p for p, s in states.items() if s['nb'] != s['nbbar'] and s['nc'] != s['ncbar']}
    groups = {(g['class_id'], g['trigger_pdg'], g['tune']): g for g in data['observables']}
    support_by_pdg = {(c, t, u, s['associate_pdg']): s['support_status']
                      for (c, t, u), group in groups.items() for s in group['species']}
    shown = {key: set(g['displayed_associate_pdgs']) for key, g in groups.items()}
    closure, partners, corrections, ratios = [], [], [], []
    for cls in range(12):
        for trigger in TRIGGERS:
            for tune in ALIASES:
                key = cls, trigger, tune
                group = groups[key]
                species = group['species']
                display = shown[key]
                label = dict(**labels(tune, cls), trigger=TRIGGER_NAMES[trigger], trigger_pdg=trigger)
                row = dict(**label, species=len(species), displayed_species=len(display))
                for column, field in (('S', 'total'), ('epsilon', 'epsilon'), ('shown', 'displayed_sum'),
                                      ('coverage', 'displayed_fraction'), ('baryon', 'baryon_fraction'),
                                      ('meson', 'meson_fraction')):
                    row.update(values(column, group[field]))
                total = group['total']
                template = Series(total['center'], tuple(total['delete_one']), total['center_status'],
                                  total['uncertainty_status'], tuple(total['reasons']))
                den = [b[2] for b in species[0]['blocks_os_ss_trigger']]
                mixed_species = [s for s in species if s['associate_pdg'] in mixed]
                legacy = group['total'] if trigger in (521, 5122) else count_yield(
                    [s for s in species if s['associate_pdg'] not in mixed], den, template)
                row.update(values('mixed', count_yield(mixed_species, den, template)))
                row.update(values('published_sector_sum', legacy))
                row.update(epsilon_bounds(row))
                closure.append(row)
                for s in sorted(species, key=lambda s: (s['associate_pdg'] not in display,
                                                         abs(s['associate_pdg']))):
                    p = s['associate_pdg']
                    support = ('no_pairs' if s['support_status'] == 'ZERO_SUPPORT' else
                               'balance_zero' if s['yield']['center'] == 0 else 'present')
                    partners.append(dict(**label, os_pdg=p, ss_pdg=-p, os_name=s['name'],
                                         type=s['kind'], displayed=p in display, has_c_and_b=p in mixed,
                                         support=support, **values('Y', with_support(s['yield'], s['support_status'])),
                                         **values('b', with_support(s['fraction'], s['support_status']))))
    class_order = {cls: i for i, cls in enumerate(COMPARISON_CLASSES)}

    def comparison_key(record):
        cls, tune = record['class_id'], record['tune']
        trigger = 421 if record['sector'] == 'charm' else 521
        p = record['meson_associate_pdg']
        return class_order[cls], trigger, list(ALIASES).index(tune), p not in shown[cls, trigger, tune], abs(p)

    seen = {}
    for record in sorted(data['comparisons'], key=comparison_key):
        cls, tune, sector = (record[field] for field in ('class_id', 'tune', 'sector'))
        m, b = (421, 4122) if sector == 'charm' else (521, 5122)
        p, a = record['meson_associate_pdg'], record['baryon_associate_pdg']
        label = dict(**labels(tune, cls), sector=sector, lambda_pdg=b, meson_pdg=m)
        key = cls, tune, sector
        factor = record['C']
        if key not in seen:
            corrections.append(dict(**label, **values('C', factor)))
            seen[key] = factor
        elif seen[key] != factor:
            raise ValueError(f'inconsistent correction for {key}')
        support = ratio_support(support_by_pdg[cls, b, tune, a], support_by_pdg[cls, m, tune, p])
        if any(record.get(k, v) != v for k, v in support.items()):
            raise ValueError(f'Inconsistent support for {key}, PDG {p}')
        raw, direct, reconstructed = (with_support(record[k], support['support_status'])
                                      for k in ('K_raw', 'K_corrected', 'K_raw_over_C'))
        if direct['center'] is not None:
            se, via_se = direct['standard_error'], reconstructed['standard_error']
            if ((se is None) != (via_se is None) or
                    (se is not None and not math.isclose(se, via_se, rel_tol=1e-10, abs_tol=1e-14))):
                raise ValueError(f'Inconsistent trigger ratio precision for {key}, PDG {p}')
        for x, y in zip((direct['center'], *direct['delete_one']),
                        (reconstructed['center'], *reconstructed['delete_one'])):
            if x != y and (x is None or y is None or not math.isclose(x, y, rel_tol=1e-12)):
                raise ValueError(f'inconsistent trigger ratio for {key}, PDG {p}')
        ratios.append(dict(**label, os_lambda_pdg=a, os_meson_pdg=p,
                           os_lambda_name=states[a]['name'], os_meson_name=states[p]['name'],
                           displayed=p in shown[cls, m, tune],
                           numerator_support=support['numerator_support_status'],
                           denominator_support=support['denominator_support_status'],
                           K_dispersion=direct['uncertainty_status'],
                           **values('K_raw', raw), **values('C', factor),
                           **values('K_corrected', direct), **values('K_raw_over_C', reconstructed),
                           identity='undefined' if direct['center'] is None else 'equal_within_roundoff'))
    if (len(closure), len(partners), len(corrections), len(ratios)) != (144, 8640, 72, 4320):
        raise ValueError('EPJC table domain differs')
    return dict(closure=closure, partners=partners, corrections=corrections, ratios=ratios,
                activity_ratios=activity_ratios(groups))


def activity_ratios(groups):
    """Lower panels use the same independent-tune deletions as projection ratios."""
    from .projection_compare import _comparison, _series
    rows = []
    for cls in range(1, 12):
        for trigger in TRIGGERS:
            ref = groups[cls, trigger, 'MONASH']
            for tune in ('JUNCTIONS', 'CLOSEPACKING'):
                obs = groups[cls, trigger, tune]
                row = dict(**labels(tune, cls), reference='Monash', trigger_pdg=trigger)
                for key, field in [('epsilon', 'epsilon'), ('coverage', 'displayed_fraction'),
                                   ('baryon', 'baryon_fraction')]:
                    a, b = _series(obs[field]), _series(ref[field])
                    v, se, status, _ = _comparison(a, b, ratio)
                    if not status.startswith('AVAILABLE'):
                        raise ValueError(f'Unresolved activity contrast {row} {key}')
                    row[key], row[key+'_se'] = v, se
                rows.append(row)
    return rows
