"""Saved balance fields and their study, signed-point and paper identities."""
import gzip
import hashlib
import json
from typing import NamedTuple

from .estimator import ratio_support, with_support


class GroupMetric(NamedTuple):
    table: str
    role: str
    domain: str
    column: str


# A zero OS−SS sum can still have support. The domain specifies which
# populated partners count for each trigger-level estimate.
GROUPS = {
    'total': GroupMetric('A', 'balancing.closure', 'all', 'S'),
    'epsilon': GroupMetric('A', 'balancing.closure', 'all', 'epsilon'),
    'displayed_sum': GroupMetric('B', 'balancing.coverage', 'displayed', 'shown'),
    'displayed_fraction': GroupMetric('B', 'balancing.coverage', 'displayed', 'coverage'),
    'baryon_fraction': GroupMetric('C', 'balancing.fractions', 'baryon', 'baryon'),
    'meson_fraction': GroupMetric('C', 'balancing.fractions', 'meson', 'meson'),
}
# Partner field -> study table and signed-point / paper alias.
PARTNERS = {'yield': ('common', 'Y'), 'fraction': ('C', 'b')}
TRIGGER_METRICS = ('K_raw', 'K_corrected', 'K_raw_over_C')
SECTORS = {'charm': (4122, 421), 'beauty': (5122, 521)}
TRIGGERS = tuple(pdg for baryon, meson in SECTORS.values() for pdg in (meson, baryon))


def displayed_channels(recipe):
    """Retain each trigger's signed partner, including the conjugate beauty channels."""
    channels = {}
    for sector in recipe['sectors']:
        for index, role in enumerate(('numerator_trigger', 'denominator_trigger')):
            channels[sector[role]] = [pair[index] for pair in sector['associate_pairs']]
    return channels


def class_bounds(edges, cls):
    """Inclusive Nch interval for descending cuts. Ties can give lo > hi."""
    lo = edges[cls-1] + 1 if 1 <= cls <= len(edges) else 0
    hi = edges[cls-2] if cls >= 2 else None
    return lo, hi


CHANNELS = 'balancing.channels'
RATIOS = 'balancing.trigger_ratios'
ROLES = (*dict.fromkeys(metric.role for metric in GROUPS.values()), CHANNELS, RATIOS)
QUANTITIES = {*GROUPS, *(alias for _, alias in PARTNERS.values()), 'C', *TRIGGER_METRICS}
INPUT = 'figures/balance.json.gz'


def records(saved):
    """Yield each quantity once, including both signs of the beauty comparison."""
    with gzip.open(saved.file(INPUT), 'rt') as stream:
        data = json.load(stream)
    if data['source']['root_sha256'] != saved.manifest['files']['numerical/numerics.root']['sha256']:
        raise ValueError('balance and numerical parents differ')
    support = {}
    for group in data['observables']:
        key = group['tune'], group['class_id'], group['trigger_pdg']
        for field, metric in GROUPS.items():
            yield key, metric.role, field, {}, group[field]
        for row in group['species']:
            pdg, state = row['associate_pdg'], row['support_status']
            support[(*key, pdg)] = state
            for field, (_, metric) in PARTNERS.items():
                yield key, CHANNELS, metric, dict(associate_pdg=pdg, support_status=state), with_support(row[field], state)

    seen = set()
    for row in data['comparisons']:
        tune, cls = row['tune'], row['class_id']
        bt, mt = SECTORS[row['sector']]
        key = tune, cls, bt
        if key not in seen:
            yield key, RATIOS, 'C', dict(denominator_trigger_pdg=mt), row['C']
            seen.add(key)
        bp, mp = row['baryon_associate_pdg'], row['meson_associate_pdg']
        state = ratio_support(support[tune, cls, bt, bp], support[tune, cls, mt, mp])
        channels = dict(associate_pdg=bp, denominator_trigger_pdg=mt, denominator_associate_pdg=mp, **state)
        for field in TRIGGER_METRICS:
            yield key, RATIOS, field, channels, with_support(row[field], state['support_status'])


def selected(saved, args):
    """Use the original ordered deletions, including the shared normalization."""
    for (tune, cls, trigger), role, quantity, extra, value in records(saved):
        if any(options and field not in options for options, field in (
                (args.role, role), (args.tune, tune), (args.quantity, quantity),
                (args.trigger, trigger), (args.associate, extra.get('associate_pdg')))):
            continue
        curve = dict(role_id=role, tune_id=tune, quantity=quantity,
                     trigger_pdg=trigger, class_id=cls, **extra)
        key = dict(curve=curve)
        identity = {k: v for k, v in curve.items() if not k.endswith('support_status')}
        semantic_id = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        value = dict(value)
        for name in ('center', 'variance', 'standard_error', 'jackknife_variance', 'jackknife_standard_error'):
            if value.get(name) is not None:
                value[name] = float(value[name]).hex()
        value['delete_one'] = [None if x is None else float(x).hex() for x in value['delete_one']]
        yield dict(key=key, semantic_id=semantic_id, units='per_trigger' if quantity in ('Y', 'total', 'displayed_sum')
                   else 'dimensionless', **value)
