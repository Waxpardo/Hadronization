"""Export EPJC absolute estimates and independent tune-minus-reference contrasts."""
import argparse
import csv
import hashlib
from itertools import product
import json
import math
from pathlib import Path


from .controls import PROFILES, _catalog
from .estimator import K, corrected_precision, pair_support, ratio_support, with_support
from .sample import fixed_edges
from .selection import CLASSES, selection
from pipeline.dataset import ROOT, sha as digest, unique_mapping


GROUP_ESTIMATES = {
    'A': ('total', 'epsilon'),
    'B': ('displayed_sum', 'displayed_fraction'),
    'C': ('baryon_fraction', 'meson_fraction'),
}
RATIO_ESTIMATES = ('K_raw', 'K_corrected', 'K_raw_over_C')
IDENTITY = ('table', 'observable', 'class_id', 'sector', 'trigger_pdg',
            'associate_pdg', 'meson_trigger_pdg', 'meson_associate_pdg')
FIELDS = ('kind', 'tune', 'reference', *IDENTITY, 'percentile', 'nch_min', 'nch_max', 'activity', 'acceptance',
          'events_per_tune', 'class_events', 'reference_class_events', 'reference_nch_min', 'reference_nch_max', 'center', 'standard_error',
          'center_status', 'uncertainty_status', 'reasons', 'support_status', 'jackknife_standard_error',
          'test_positive_t9_alpha_0_05', 'reference_center_status', 'reference_uncertainty_status', 'reference_reasons',
          'reference_support_status', 'numerator_support_status', 'denominator_support_status',
          'reference_numerator_support_status', 'reference_denominator_support_status', 'balance_sha256')


def _index(rows, tune, fields, expected):
    keyed = {}
    types = tuple(map(type, next(iter(expected))))
    for row in rows:
        key = tuple(row[field] for field in fields)
        if tuple(map(type, key)) != types:
            raise ValueError(f'invalid {fields} identity for {tune}')
        if row['tune'] != tune or key in keyed:
            raise ValueError(f'duplicate or foreign {fields} row for {tune}')
        keyed[key] = row
    if keyed.keys() != expected:
        raise ValueError(f'incomplete or unexpected {fields} domain for {tune}')
    return keyed


def _counts(values, n, total):
    return (isinstance(values, list) and len(values) == n
            and all(type(count) is int and count >= 0 for count in values)
            and sum(values) == total)


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _estimate(row, support_status='', **channel_support):
    center, error = row['center'], row['standard_error']
    center_status, error_status = row['center_status'], row['uncertainty_status']
    reasons = row['reasons']
    if (not isinstance(center_status, str) or not center_status
            or not isinstance(error_status, str) or not error_status
            or (center is not None and not _number(center))
            or (center_status == 'AVAILABLE' and center is None)
            or (error is not None and (not _number(error) or error < 0 or center is None))
            or error_status.startswith('AVAILABLE') != (error is not None)
            or not isinstance(reasons, list)
            or any(not isinstance(reason, str) or not reason for reason in reasons)):
        raise ValueError('invalid estimate value or status')
    # Archived v1 balances retain the original zero spread on empty channels.
    row = with_support(row, support_status)
    estimate = dict(center=center, standard_error=row['standard_error'], center_status=center_status,
                    uncertainty_status=row['uncertainty_status'], reasons='; '.join(row['reasons']),
                    jackknife_standard_error=row.get('jackknife_standard_error', row['standard_error']),
                    support_status=support_status, **channel_support)
    if 'test_positive_t9_alpha_0_05' in row:
        estimate['test_positive_t9_alpha_0_05'] = (
            row['test_positive_t9_alpha_0_05'] if row['standard_error'] else 'WITHHELD')
    return estimate


def _difference(left, right):
    a, b = left['center'], right['center']
    ea, eb = left['standard_error'], right['standard_error']
    center = None if a is None or b is None else a - b
    # The tunes are independent, so their variances add without matching deletions.
    error = None if center is None or ea is None or eb is None else math.hypot(ea, eb)
    if any(value is not None and not _number(value) for value in (center, error)):
        raise ValueError('tune difference overflows the finite numerical domain')
    center_status = (
        'UNAVAILABLE_INPUT' if center is None else left['center_status']
        if left['center_status'] != 'AVAILABLE' else right['center_status']
    )
    error_status = ('WITHHELD_INPUT' if error is None else
                    'AVAILABLE_ZERO_DISPERSION' if error == 0 else 'AVAILABLE')
    return dict(left, center=center, standard_error=error, center_status=center_status,
                jackknife_standard_error=None,
                uncertainty_status=error_status, test_positive_t9_alpha_0_05=None,
                reference_center_status=right['center_status'],
                reference_uncertainty_status=right['uncertainty_status'],
                reference_reasons=right['reasons'], reference_support_status=right['support_status'],
                reference_numerator_support_status=right.get('numerator_support_status', ''),
                reference_denominator_support_status=right.get('denominator_support_status', ''))


def _estimates(tune, data, partners, recipe):
    classes = range(len(CLASSES))
    sectors = {row['id']: row for row in recipe['sectors']}
    triggers = {trigger: name for name, row in sectors.items()
                for trigger in (row['numerator_trigger'], row['denominator_trigger'])}
    displayed = {row[role]: {pair[i] for pair in row['associate_pairs']}
                 for row in sectors.values()
                 for i, role in enumerate(('numerator_trigger', 'denominator_trigger'))}
    observables = _index(data['observables'], tune, ('class_id', 'trigger_pdg'),
                         set(product(classes, triggers)))
    weighted = _index(data['charge_weighted_sum'], tune, ('class_id', 'trigger_pdg'),
                      set(observables))
    associate_keys = {(cls, trigger, pdg) for cls, trigger in observables
                      for pdg in partners[trigger]}
    species = _index(data['partners'], tune, ('class_id', 'trigger_pdg', 'associate_pdg'),
                     associate_keys)
    for (cls, trigger, pdg), row in species.items():
        if row['support_status'] != pair_support(row['blocks_os_ss_trigger']):
            raise ValueError(f'invalid support status for {tune}, class {cls}, PDG {pdg}')
    ratios = set()
    for cls, sector in product(classes, sectors):
        trigger = sectors[sector]['numerator_trigger']
        for pdg in partners[trigger]:
            ratios.add((cls, sector, pdg, -pdg if sector == 'beauty' else pdg))
    comparisons = _index(data['comparisons'], tune,
                         ('class_id', 'sector', 'baryon_associate_pdg', 'meson_associate_pdg'),
                         ratios)
    corrections = _index(data['corrections'], tune, ('class_id', 'sector'),
                         set(product(classes, sectors)))
    total_support = {}
    for (cls, trigger), row in observables.items():
        sector = triggers[trigger]
        ids = row['displayed_associate_pdgs']
        if (row['sector'] != sector or row['state_count'] != len(partners[trigger])
                or len(ids) != len(displayed[trigger]) or set(ids) != displayed[trigger]):
            raise ValueError(f'invalid group metadata for {tune}, class {cls}, trigger {trigger}')
        populated = {a for a in partners[trigger]
                     if species[cls, trigger, a]['support_status'] == 'POPULATED'}
        total_support[cls, trigger] = 'POPULATED' if populated else 'ZERO_SUPPORT'
        for table, names in GROUP_ESTIMATES.items():
            for name in names:
                subset = populated
                if name.startswith('displayed_'):
                    subset = populated.intersection(ids)
                elif name in ('baryon_fraction', 'meson_fraction'):
                    subset = {a for a in populated
                              if species[cls, trigger, a]['kind'] == name.split('_')[0]}
                support = 'POPULATED' if subset else 'ZERO_SUPPORT'
                yield (table, name, cls, sector, trigger, None, None, None), _estimate(row[name], support)
        yield ('A', 'charge_weighted_sum', cls, sector, trigger, None, None, None), _estimate(
            weighted[cls, trigger]['total'], total_support[cls, trigger])
    for (cls, trigger, pdg), row in species.items():
        support = row['support_status']
        for table, name in (('common', 'yield'), ('C', 'fraction')):
            yield (table, name, cls, triggers[trigger], trigger, pdg, None, None), _estimate(row[name], support)
    for (cls, sector), row in corrections.items():
        bt, mt = sectors[sector]['numerator_trigger'], sectors[sector]['denominator_trigger']
        support = ratio_support(total_support[cls, bt], total_support[cls, mt])
        if any(row.get(key, status) != status for key, status in support.items()):
            raise ValueError(f'inconsistent correction support for {tune}, class {cls}, sector {sector}')
        yield ('D', 'C', cls, sector, bt, None, mt, None), _estimate(row['C'], **support)
    for (cls, sector, baryon, meson), row in comparisons.items():
        if row['C'] != corrections[cls, sector]['C']:
            raise ValueError(f'inconsistent correction for {tune}, class {cls}, sector {sector}')
        bt, mt = sectors[sector]['numerator_trigger'], sectors[sector]['denominator_trigger']
        support = ratio_support(species[cls, bt, baryon]['support_status'],
                                species[cls, mt, meson]['support_status'])
        if any(row.get(key, status) != status for key, status in support.items()):
            raise ValueError(f'inconsistent ratio support for {tune}, class {cls}, sector {sector}')
        # Older records lack the channel labels and may screen the two forms differently.
        corrected = corrected_precision(row['K_corrected'], row['K_raw_over_C'])
        for name, estimate in zip(RATIO_ESTIMATES, (row['K_raw'], *corrected)):
            yield ('D', name, cls, sector, bt, baryon, mt, meson), _estimate(estimate, **support)


def comparison_rows(balance, reference=None):
    if (not isinstance(balance, dict) or balance['schema'] != 'hadronization_sample_balance_v1'
            or balance['activity'] != selection(balance).field
            or ('selection' in balance and balance['acceptance'] != selection(balance).name())
            or ('selection' not in balance and balance['acceptance'] not in PROFILES.values())):
        raise ValueError('expected a sample balance with a supported activity and acceptance')
    size, tunes = balance['events_per_tune'], balance['tunes']
    if (type(size) is not int or size < 1 or not isinstance(tunes, dict) or not tunes
            or any(not isinstance(tune, str) or not tune.strip() for tune in tunes)):
        raise ValueError('expected nonempty tune IDs and a positive common event exposure')
    if reference is not None and reference not in tunes:
        raise ValueError(f'reference tune {reference!r} is absent from the sample')
    _, partners = _catalog()
    recipe = json.loads((ROOT / 'config/trigger-comparison.json').read_text(encoding='utf-8'))
    cuts = balance.get('fixed_nch')
    edges = fixed_edges(cuts) if cuts is not None else None
    estimates = {}
    for tune, data in sorted(tunes.items()):
        blocks, classes = data['block_events'], data['class_events']
        if edges and list(map(tuple, data['thresholds'])) != [edges] * (K + 1):
            raise ValueError('inconsistent common charged-count thresholds')
        if (not _counts(blocks, K, size) or not isinstance(classes, list)
                or not classes or type(classes[0]) is not int or classes[0] != size
                or not _counts(classes[1:], len(CLASSES) - 1, size)):
            raise ValueError(f'event exposure differs for {tune}')
        estimates[tune] = dict(_estimates(tune, data, partners, recipe))
        if len(set(blocks)) != 1 and any(row['standard_error'] is not None
                                        for row in estimates[tune].values()):
            raise ValueError(f'estimated errors require equal nonempty deletion groups for {tune}')

    for tune, rows in estimates.items():
        for key, estimate in sorted(rows.items()):
            row = dict(zip(IDENTITY, key))
            cls = row['class_id']
            limits = tunes[tune]['thresholds'][0]
            row.update(tune=tune, percentile=CLASSES[cls] if not edges else '',
                       nch_min=limits[cls-1]+1 if 1 <= cls <= len(limits) else 0,
                       nch_max=limits[cls-2] if cls >= 2 else None,
                       activity=selection(balance).estimator,
                       acceptance=balance['acceptance'], events_per_tune=size,
                       class_events=tunes[tune]['class_events'][cls])
            yield dict(row, kind='absolute', **estimate)
            if reference is not None and tune != reference:
                contrast = _difference(estimate, estimates[reference][key])
                limits = tunes[reference]['thresholds'][0]
                yield dict(row, kind='difference', reference=reference,
                           reference_nch_min=limits[cls-1]+1 if 1 <= cls <= len(limits) else 0,
                           reference_nch_max=limits[cls-2] if cls >= 2 else None,
                           reference_class_events=tunes[reference]['class_events'][cls], **contrast)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='hadronization compare', description=__doc__)
    parser.add_argument('--balance', type=Path, required=True)
    parser.add_argument('--sha256', required=True)
    parser.add_argument('--reference', help='tune ID to subtract from each other tune')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.output.is_symlink() or ROOT in args.output.resolve().parents:
            raise ValueError('choose an output outside the checkout')
        raw = args.balance.read_bytes()
        if hashlib.sha256(raw).hexdigest() != args.sha256:
            raise ValueError('balance digest mismatch')
        balance = json.loads(raw, object_pairs_hook=unique_mapping)
        rows = [dict(row, balance_sha256=args.sha256) for row in comparison_rows(balance, args.reference)]
        with args.output.open('x', encoding='utf-8', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        print(digest(args.output), args.output)
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
