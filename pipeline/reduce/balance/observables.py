"""Saved balance fields and their study, signed-point and paper identities."""
import gzip
import hashlib
import json
from types import MappingProxyType
from typing import Callable, NamedTuple, Union

from pipeline.files import ROOT, unique_mapping
from .estimator import K, ratio_support, with_support


class GroupMetric(NamedTuple):
    table: str
    role: str
    domain: Union[str, Callable[[int, int], bool]]
    column: str


# A zero OS−SS sum can still have support. The domain specifies which
# populated partners count for each trigger-level estimate.
V1_GROUPS = MappingProxyType({
    'total': GroupMetric('A', 'balancing.closure', 'all', 'S'),
    'epsilon': GroupMetric('A', 'balancing.closure', 'all', 'epsilon'),
    'displayed_sum': GroupMetric('B', 'balancing.coverage', 'displayed', 'shown'),
    'displayed_fraction': GroupMetric('B', 'balancing.coverage', 'displayed', 'coverage'),
    'baryon_fraction': GroupMetric('C', 'balancing.fractions', 'baryon', 'baryon'),
    'meson_fraction': GroupMetric('C', 'balancing.fractions', 'meson', 'meson'),
})
# Add study fractions here with a domain predicate (trigger, signed associate).
# The paper and existing studies keep v1.
GROUPS = dict(V1_GROUPS)
# Partner field -> study table and signed-point / paper alias.
PARTNERS = MappingProxyType({'yield': ('common', 'Y'), 'fraction': ('C', 'b')})
TRIGGER_METRICS = ('K_raw', 'K_corrected', 'K_raw_over_C')
SECTORS = {'charm': (4122, 421), 'beauty': (5122, 521)}
TRIGGERS = tuple(pdg for baryon, meson in SECTORS.values() for pdg in (meson, baryon))


def hadron_kind(pdg):
    """In the heavy catalogue, a nonzero thousands digit identifies a baryon."""
    return 'baryon' if abs(pdg) // 1000 % 10 else 'meson'


def study_groups(document):
    """Select additional trigger metrics only when the producer declares them."""
    extra = document.get('additional_group_metrics', [])
    available = GROUPS.keys() - V1_GROUPS.keys()
    if (not isinstance(extra, list) or any(not isinstance(k, str) for k in extra)
            or len(set(extra)) != len(extra) or not set(extra) <= available):
        raise ValueError('unknown, duplicate or invalid additional group metric')
    return {**V1_GROUPS, **{k: GROUPS[k] for k in extra}}


def group_channels(metrics, partners, displayed):
    """Resolve the same signed species for reduction and support checks."""
    reserved = {'C', 'charge_weighted_sum', *PARTNERS, *TRIGGER_METRICS}
    for name in metrics:
        if not isinstance(name, str) or not name.strip() or name in reserved:
            raise ValueError(f'invalid or reserved group metric {name!r}')
    channels = {}
    for trigger, partners_for_trigger in partners.items():
        ids = sorted(partners_for_trigger)
        domains = {'all': ids, 'displayed': sorted(displayed[trigger]), 'baryon': [], 'meson': []}
        for pdg in ids:
            domains[hadron_kind(pdg)].append(pdg)
        channels[trigger] = {}
        for name, metric in metrics.items():
            select = metric.domain
            subset = ([p for p in ids if select(trigger, p)] if callable(select)
                      else domains.get(select))
            if not subset:
                raise ValueError(f'empty or unknown domain for {name}, trigger {trigger}')
            channels[trigger][name] = subset
    return channels


def check_partner_counts(partners):
    """Keys start with class and end with signed PDG, in both archive and study."""
    exposure = {}
    for key, row in partners.items():
        blocks = row['blocks_os_ss_trigger']
        if len(blocks) != K or any(len(b) != 3 or any(type(x) is not int or x < 0 for x in b)
                                   for b in blocks):
            raise ValueError(f'invalid OS, SS or trigger counts for {key}')
        triggers = [b[2] for b in blocks]
        if exposure.setdefault(key[:-1], triggers) != triggers:
            raise ValueError(f'inconsistent partner trigger exposures for {key}')
        if key[0] == 0:
            # Net yields alone miss compensating changes to OS and SS.
            bins = [partners[(c,) + key[1:]]['blocks_os_ss_trigger'] for c in range(1, 12)]
            pooled = [tuple(map(sum, zip(*block))) for block in zip(*bins)]
            if pooled != list(map(tuple, blocks)):
                raise ValueError(f'pooled OS, SS or trigger counts differ for {key}')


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
ROLES = (*dict.fromkeys(metric.role for metric in V1_GROUPS.values()), CHANNELS, RATIOS)
QUANTITIES = {*V1_GROUPS, *(alias for _, alias in PARTNERS.values()), 'C', *TRIGGER_METRICS}
INPUT = 'figures/balance.json.gz'


def paper_groups(data):
    """Check the v1 signed identities before indexing or filtering any estimates."""
    from .catalog import TUNES, catalog
    if (data.get('schema'), data.get('mode')) != ('hadronization_epjc_balance_v1', 'full_flavour'):
        raise ValueError('expected a full-flavour balance')
    states, partners = catalog(ROOT/'config/heavy-catalog.json')
    expected = {(c, t, u) for c in range(12) for t in TRIGGERS for u in TUNES}
    groups = {}
    for group in data['observables']:
        key = group['class_id'], group['trigger_pdg'], group['tune']
        c, t, _ = key
        if type(c) is not int or type(t) is not int or key not in expected or key in groups:
            raise ValueError(f'invalid or duplicate paper group for {key}')
        missing = V1_GROUPS.keys() - group.keys()
        if missing:
            raise ValueError(f'missing paper metrics {sorted(missing)} for {key}')
        species = group['species']
        ids = [row['associate_pdg'] for row in species]
        if (any(type(p) is not int for p in ids) or len(ids) != len(set(ids))
                or set(ids) != partners[t].keys() or any(not PARTNERS.keys() <= r.keys() for r in species)):
            raise ValueError(f'paper partner domain or metrics differ for {key}')
        groups[key] = group
    if groups.keys() != expected:
        raise ValueError('missing paper groups')
    remaining = {(c, u, sector, p, -p if sector == 'beauty' else p)
                 for c in range(12) for u in TUNES for sector, (b, _) in SECTORS.items()
                 for p in partners[b]}
    for row in data['comparisons']:
        cls, bp, mp = row['class_id'], row['baryon_associate_pdg'], row['meson_associate_pdg']
        key = cls, row['tune'], row['sector'], bp, mp
        if (any(type(i) is not int for i in (cls, bp, mp)) or key not in remaining
                or not {'C', *TRIGGER_METRICS} <= row.keys()):
            raise ValueError(f'invalid or duplicate paper comparison or missing metric for {key}')
        remaining.remove(key)
    if remaining:
        raise ValueError('missing paper comparisons')
    return states, groups


def records(saved):
    """Yield each quantity once, including both signs of the beauty comparison."""
    with gzip.open(saved.file(INPUT), 'rt') as stream:
        data = json.load(stream, object_pairs_hook=unique_mapping)
    if data['source']['root_sha256'] != saved.manifest['files']['numerical/numerics.root']['sha256']:
        raise ValueError('balance and numerical parents differ')
    _, groups = paper_groups(data)
    support = {}
    for group in groups.values():
        key = group['tune'], group['class_id'], group['trigger_pdg']
        for field, metric in V1_GROUPS.items():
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
