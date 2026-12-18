"""Saved balance fields and their study, signed-point and paper identities."""
from typing import NamedTuple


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
