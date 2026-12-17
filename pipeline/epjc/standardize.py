"""Exploratory trigger comparison at a common distribution of event activity.

Within one tune and sector, each trigger's class weights are the shares of
its net pair count W = N_t S_t. Average the two weight vectors, then apply
that common vector to both sets of class shares. This controls only the
mixture of the eleven recorded classes.
"""
from collections import defaultdict
from itertools import product
from math import fsum, sqrt

from .analysis import TRIGGERS, _stable_boundaries
from .controls import _catalog
from .estimator import K, Series, T9_TWO_SIDED_95, variance
from .inference import GROUP, check_saved, indexed, pooled, quotient, reconstruct, subtract
from .supplement import TUNES

CLASSES = range(1, 12)
SECTORS = (('charm', 4122, 421, -4122), ('beauty', 5122, 521, 5122))


def _groups(document):
    """Unify the nested paper and flat portable partner tables."""
    if document['schema'] == 'hadronization_epjc_balance_v1':
        if document['mode'] != 'full_flavour':
            raise ValueError('full flavour coverage required')
        bounds = _stable_boundaries(document)
        if (set(bounds) != set(product(TUNES, range(12))) or
                any(b['empty'] for b in bounds.values())):
            raise ValueError('incomplete paper classes')
        observations = indexed(document['observables'], GROUP)
        if set(observations) != set(product(TUNES, range(12), TRIGGERS)):
            raise ValueError('incomplete paper observations')
        for tune in TUNES:
            yield tune, {(c, h): (o, o['species']) for (t, c, h), o in observations.items()
                         if t == tune}
    elif document['schema'] == 'hadronization_sample_balance_v1' and document['tunes']:
        for tune, table in document['tunes'].items():
            edges, exposures = table['thresholds'], table['block_events']
            if (len(exposures) != K or len(set(exposures)) != 1 or exposures[0] <= 0
                    or sum(exposures) != document['events_per_tune']):
                raise ValueError('invalid block exposures')
            if (len(edges) != K+1 or not edges[0] or len(edges[0]) != 10
                    or list(edges[0]) != sorted(set(edges[0]), reverse=True)
                    or any(e != edges[0] for e in edges)
                    or len(table['boundary_reasons']) != 12 or any(table['boundary_reasons'])):
                raise ValueError('unresolved activity boundaries')
            observations = indexed(table['observables'], GROUP)
            partners = defaultdict(list)
            for row in table['partners']:
                partners[row['tune'], row['class_id'], row['trigger_pdg']].append(row)
            if (set(observations) != set(product([tune], range(12), TRIGGERS)) or
                    partners.keys() != observations.keys()):
                raise ValueError('incomplete sample observations')
            yield tune, {(c, h): (o, partners[tune, c, h])
                         for (_, c, h), o in observations.items()}
    else:
        raise ValueError('expected a paper or portable sample balance')


def _se(values):
    return sqrt(variance(Series(values[0], values[1:])))


def _resolved(values, additive=True):
    # The additive count screen uses 10/9 in the variance, versus 9/10 for
    # ordinary jackknife estimates. Every accepted weight must be positive.
    scale = K/(K-1) if additive else 1
    if min(values) <= 0 or values[0] <= T9_TWO_SIDED_95 * scale * _se(values):
        raise ValueError('insufficient support for activity standardization')


def _counts(obs, partners, charges, sector, target):
    if obs['sector'] != sector:
        raise ValueError('trigger sector differs')
    # Use the generic triple checks, without imposing charge-weighted closure.
    checked = reconstruct(obs, partners, charges, 0)
    net, baryons = [0]*K, [0]*K
    lam = None
    for row in partners:
        pdg = row['associate_pdg']
        blocks = row['blocks_os_ss_trigger']
        if pdg == target:
            lam = pooled([os-ss for os, ss, _ in blocks])
            check_saved(checked['lambda_share'], row['fraction'])
            if not any(os or ss for os, ss, _ in blocks):
                raise ValueError('no Lambda partner support')
        for i, (os, ss, _) in enumerate(blocks):
            net[i] += os-ss
            if abs(pdg)//1000 % 10:
                baryons[i] += os-ss
    if lam is None:
        raise ValueError('missing signed Lambda partner')
    n, w, b = pooled(checked['exposure']), pooled(net), pooled(baryons)
    _resolved(n)
    _resolved(w)
    check_saved(quotient(b, w), obs['baryon_fraction'])
    return n, w, b, lam


def _trigger(groups, charges, sector, trigger, target):
    counts = [_counts(*groups[c, trigger], charges, sector, target) for c in range(12)]
    for total, *bins in zip(*counts):
        if total != tuple(map(sum, zip(*bins))):
            raise ValueError('class counts do not reproduce pooled counts')
    _, w, b, lam = counts[0]
    _resolved(b)
    _resolved(lam)
    weights = [quotient(counts[c][1], w) for c in CLASSES]
    fractions = [quotient(bc, wc) for _, wc, bc, _ in counts]
    shares = [quotient(lc, wc) for _, wc, _, lc in counts]
    return weights, fractions, shares, quotient(lam, b)


def _compare(tune, sector, left, right):
    wl, fl, ll, within_l = left
    wm, fm, lm, within_m = right

    def common(shares):
        return tuple(fsum((a[i]+b[i])*s[i]/2 for a, b, s in zip(wl, wm, shares[1:]))
                     for i in range(K+1))

    gap = subtract(fl[0], fm[0])
    adjusted = subtract(common(fl), common(fm))
    reference = common(lm)
    _resolved(reference, additive=False)
    metrics = dict(gap_pooled=gap, gap_common=adjusted,
                   gap_composition=subtract(gap, adjusted),
                   k_pooled=quotient(ll[0], lm[0]),
                   k_common=quotient(common(ll), reference),
                   k_within_baryons=quotient(within_l, within_m))
    result = dict(tune=tune, sector=sector)
    for name, values in metrics.items():
        result[name] = values[0]
        result[name+'_se'] = _se(values)
    return result


def rows(document):
    """Return one flat dict per tune and sector from a validated A–D balance.

    Gaps subtract the meson trigger from the Lambda trigger. K divides their
    Lambda shares in the same order. The within-baryons ratio is pooled.
    Recompute every weight and ratio on each matched deletion. Fail on an
    unsupported input instead of dropping a class or imputing a missing SE.
    """
    _, charges = _catalog()
    output = []
    for tune, groups in _groups(document):
        for sector, baryon, meson, partner in SECTORS:
            left = _trigger(groups, charges[baryon], sector, baryon, -baryon)
            right = _trigger(groups, charges[meson], sector, meson, partner)
            output.append(_compare(tune, sector, left, right))
    return output
