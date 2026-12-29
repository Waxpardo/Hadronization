"""Export absolute estimates and independent tune-minus-reference contrasts."""
import argparse
import csv
import hashlib
from functools import lru_cache
from itertools import product
import json
import math
import os
from pathlib import Path
import tempfile
from typing import NamedTuple, Optional

from .controls import PROFILES, _catalog, _evaluate
from .estimator import K, check_estimate, corrected_precision, pair_support, ratio_support, with_support
from .observables import (
    PARTNERS, TRIGGER_METRICS, check_partner_counts, class_bounds, displayed_channels,
    group_channels, study_groups,
)
from .sample import fixed_edges
from pipeline.analyze.selection import CLASSES, selection
from pipeline.files import ROOT, sha as digest, unique_mapping


class Identity(NamedTuple):
    table: str
    observable: str
    class_id: int
    sector: str
    trigger_pdg: int
    associate_pdg: Optional[int] = None
    meson_trigger_pdg: Optional[int] = None
    meson_associate_pdg: Optional[int] = None


FIELDS = ('kind', 'tune', 'reference', *Identity._fields, 'percentile', 'nch_min', 'nch_max', 'activity', 'acceptance',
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


def _estimate(row, support_status='', *, replay=None, **channel_support):
    check_estimate(row, support_status, replay=replay)
    # Archived v1 balances retain the original zero spread on empty channels.
    row = with_support(row, support_status)
    estimate = dict(center=row['center'], standard_error=row['standard_error'], center_status=row['center_status'],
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


def _estimates(tune, data, states, partners, recipe, metrics):
    classes = range(len(CLASSES))
    sectors = {row['id']: row for row in recipe['sectors']}
    triggers = {trigger: name for name, row in sectors.items()
                for trigger in (row['numerator_trigger'], row['denominator_trigger'])}
    displayed = {t: set(ids) for t, ids in displayed_channels(recipe).items()}
    observables = _index(data['observables'], tune, ('class_id', 'trigger_pdg'),
                         set(product(classes, triggers)))
    weighted = _index(data['charge_weighted_sum'], tune, ('class_id', 'trigger_pdg'),
                      set(observables))
    associate_keys = {(cls, trigger, pdg) for cls, trigger in observables
                      for pdg in partners[trigger]}
    species = _index(data['partners'], tune, ('class_id', 'trigger_pdg', 'associate_pdg'),
                     associate_keys)
    check_partner_counts(species)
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
    channels = group_channels(metrics, partners, displayed)
    for (cls, trigger), row in observables.items():
        sector = triggers[trigger]
        ids = row['displayed_associate_pdgs']
        if (row['sector'] != sector or row['state_count'] != len(partners[trigger])
                or len(ids) != len(displayed[trigger]) or set(ids) != displayed[trigger]):
            raise ValueError(f'invalid group metadata for {tune}, class {cls}, trigger {trigger}')
        # Pair presence, including OS−SS cancellations, determines support.
        populated = {a for a in partners[trigger]
                     if species[cls, trigger, a]['support_status'] == 'POPULATED'}
        total_support[cls, trigger] = 'POPULATED' if populated else 'ZERO_SUPPORT'
        for name, metric in metrics.items():
            if name not in row:
                raise ValueError(f'missing group metric {name} for {tune}, class {cls}, trigger {trigger}')
            key = Identity(metric.table, name, cls, sector, trigger)
            present = not populated.isdisjoint(channels[trigger][name])
            yield key, _estimate(row[name], 'POPULATED' if present else 'ZERO_SUPPORT')
        yield Identity('A', 'charge_weighted_sum', cls, sector, trigger), _estimate(
            weighted[cls, trigger]['total'], total_support[cls, trigger])
    for (cls, trigger, pdg), row in species.items():
        support = row['support_status']
        for name, (table, _) in PARTNERS.items():
            yield Identity(table, name, cls, triggers[trigger], trigger, pdg), _estimate(row[name], support)

    @lru_cache(maxsize=None)
    def replay_ratios(cls):
        # Available classes have unchanged membership under every deletion.
        # Reuse the producer only when a stored variance differs from float leaves.
        counts, groups = {}, {}
        for t, ids in partners.items():
            groups[tune, cls, t] = observables[cls, t]
            for p in ids:
                blocks = species[cls, t, p]['blocks_os_ss_trigger']
                for i, (os, ss, den) in enumerate(blocks, 1):
                    counts[tune, i, cls, t, p] = os
                    counts[tune, i, cls, t, -p] = ss
                    counts[tune, i, cls, t, 0] = den
        result = _evaluate(counts, groups, partners, states)
        rows = {(r['sector'], r['baryon_associate_pdg']): r for r in result['comparisons']}
        rows.update({(r['sector'], None): r for r in result['corrections']})
        return rows

    for (cls, sector), row in corrections.items():
        bt, mt = sectors[sector]['numerator_trigger'], sectors[sector]['denominator_trigger']
        support = ratio_support(total_support[cls, bt], total_support[cls, mt])
        if any(row.get(key, status) != status for key, status in support.items()):
            raise ValueError(f'inconsistent correction support for {tune}, class {cls}, sector {sector}')
        yield Identity('D', 'C', cls, sector, bt, None, mt), _estimate(
            row['C'], replay=lambda: replay_ratios(cls)[sector, None]['C'], **support)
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
        for name, estimate in zip(TRIGGER_METRICS, (row['K_raw'], *corrected)):
            yield Identity('D', name, cls, sector, bt, baryon, mt, meson), _estimate(
                estimate, replay=lambda: replay_ratios(cls)[sector, baryon][name], **support)


def validated_estimates(balance, reference=None):
    """Iterate checked, support-aware absolute estimates before CSV formatting."""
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
    metrics = study_groups(balance)
    states, partners = _catalog()
    recipe = json.loads((ROOT / 'config/trigger-comparison.json').read_text(encoding='utf-8'))
    cuts = balance.get('fixed_nch')
    edges = fixed_edges(cuts) if cuts is not None else None
    for tune, data in sorted(tunes.items()):
        blocks, classes = data['block_events'], data['class_events']
        if edges and list(map(tuple, data['thresholds'])) != [edges] * (K + 1):
            raise ValueError('inconsistent common charged-count thresholds')
        if (not _counts(blocks, K, size) or not isinstance(classes, list)
                or not classes or type(classes[0]) is not int or classes[0] != size
                or not _counts(classes[1:], len(CLASSES) - 1, size)):
            raise ValueError(f'event exposure differs for {tune}')
        unequal = len(set(blocks)) != 1
        for key, estimate in _estimates(tune, data, states, partners, recipe, metrics):
            if unequal and estimate['standard_error'] is not None:
                raise ValueError(f'estimated errors require equal nonempty deletion groups for {tune}')
            yield tune, key, estimate


def comparison_rows(balance, reference=None):
    estimates = {}
    for tune, key, estimate in validated_estimates(balance, reference):
        estimates.setdefault(tune, {})[key] = estimate
    tunes = balance['tunes']
    activity = selection(balance).estimator
    fixed = balance.get('fixed_nch') is not None
    for tune, rows in estimates.items():
        for key, estimate in sorted(rows.items()):
            cls = key.class_id
            lo, hi = class_bounds(tunes[tune]['thresholds'][0], cls)
            row = key._asdict()
            row.update(tune=tune, percentile='' if fixed else CLASSES[cls],
                       nch_min=lo, nch_max=hi, activity=activity,
                       acceptance=balance['acceptance'], events_per_tune=balance['events_per_tune'],
                       class_events=tunes[tune]['class_events'][cls])
            yield dict(row, kind='absolute', **estimate)
            if reference is not None and tune != reference:
                contrast = _difference(estimate, estimates[reference][key])
                lo, hi = class_bounds(tunes[reference]['thresholds'][0], cls)
                yield dict(row, kind='difference', reference=reference,
                           reference_nch_min=lo, reference_nch_max=hi,
                           reference_class_events=tunes[reference]['class_events'][cls], **contrast)


def write_csv(balance, balance_sha256, path, reference=None):
    """Publish a complete comparison of an already authenticated or just-written balance."""
    path = Path(path)
    if path.exists() or path.is_symlink() or ROOT in path.resolve().parents:
        raise ValueError('choose a new output outside the checkout')
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        staged = Path(directory) / 'comparison.csv'
        with staged.open('x', encoding='utf-8', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            for row in comparison_rows(balance, reference):
                writer.writerow(dict(row, balance_sha256=balance_sha256))
        os.link(staged, path)
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(prog='hadronization compare', description=__doc__)
    parser.add_argument('--balance', type=Path, required=True)
    parser.add_argument('--sha256', required=True)
    parser.add_argument('--reference', help='tune ID to subtract from each other tune')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        raw = args.balance.read_bytes()
        if hashlib.sha256(raw).hexdigest() != args.sha256:
            raise ValueError('balance digest mismatch')
        balance = json.loads(raw, object_pairs_hook=unique_mapping)
        write_csv(balance, args.sha256, args.output, args.reference)
        print(digest(args.output), args.output)
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
