"""Reduce equal-exposure, unit-weight heavy-pair counts with tune-local percentiles."""
import argparse
from collections import Counter
import csv
from itertools import groupby
import json
from pathlib import Path

from .controls import BLOCKS, HEADER, PROFILES, TRIGGERS, _catalog, _evaluate
from .estimator import K, Series, T9_TWO_SIDED_95
from .observables import GROUPS, V1_GROUPS, displayed_channels, group_channels
from pipeline.analyze.selection import check_recipes, Selection, read_header
from pipeline.files import ROOT, sha as digest


def boundaries(events, omit):
    histogram = Counter()
    for (block, nch), n in events.items():
        if block != omit:
            histogram[nch] += n
    total = sum(histogram.values())
    if not total:
        return None
    cuts = []
    cumulative = 0
    for nch, n in sorted(histogram.items()):
        cumulative += n
        while len(cuts) < K and 100 * cumulative >= (10,20,30,40,50,60,70,80,90,99)[len(cuts)] * total:
            cuts.append(nch)
    return tuple(reversed(cuts))


def classify(nch, cuts):
    # Ties on an integer threshold belong to the lower activity bin.
    return 1 + sum(nch <= cut for cut in cuts)


def _read(rows, profile, allowed):
    events, pairs = {}, {}
    for row in rows:
        if len(row) != len(HEADER):
            raise ValueError('wrong count row width')
        b, p, nch, t, a, n = map(int, row[1:])
        if b not in BLOCKS or p not in PROFILES or nch < 0 or n < 0:
            raise ValueError('invalid count, activity, profile or block')
        if p != profile:
            continue
        if t == a == 0:
            target, key = events, (b, nch)
        else:
            if t not in TRIGGERS or (a and a not in allowed):
                raise ValueError('unknown trigger or open associate')
            target, key = pairs, (b, nch, t, a)
        if key in target:
            raise ValueError('duplicate count')
        target[key] = n
    for (b, nch, t, a), n in pairs.items():
        if n and (not events.get((b, nch)) or not pairs.get((b, nch, t, 0))):
            raise ValueError('missing event or trigger exposure')
    return events, pairs


def boundary_reasons(events, edges, cuts):
    """Test both sides of each estimated cut as in AuditActivityThreshold."""
    if cuts is not None:
        return [()] * 12
    bad = [set() for _ in range(12)]
    for i, percentile in enumerate((1, 10, 20, 30, 40, 50, 60, 70, 80, 90)):
        edge = edges[0][i]
        if any(leaf is None or leaf[i] != edge for leaf in edges[1:]):
            for cls in (i+1, i+2):
                bad[cls].add('MOVING_CLASS_BOUNDARY')
        # Scale by 100 so a zero margin stays exactly zero even for large counts.
        below, through = [0]*K, [0]*K
        for (block, nch), n in events.items():
            below[block-1] += n*((100-percentile) - 100*(nch < edge))
            through[block-1] += n*(100*(nch <= edge) - (100-percentile))
        for margins in (below, through):
            total = sum(margins)
            variance = (K*sum(m*m for m in margins) - total*total)/(K-1)
            if total <= 0 or total*total <= T9_TWO_SIDED_95**2 * variance:
                for cls in (i+1, i+2):
                    bad[cls].add('CLASS_BOUNDARY_UNRESOLVED')
    return [tuple(sorted(reasons)) for reasons in bad]


def fixed_edges(cuts):
    if (len(cuts) != 10 or any(type(x) is not int or x < 0 for x in cuts)
            or list(cuts) != sorted(set(cuts))):
        raise ValueError('supply ten strictly increasing nonnegative charged-count thresholds')
    return tuple(reversed(cuts))


def reduce_tune(tune, events, pairs, size, states, partners, display, cuts=None, *, subsets=None):
    exposure = [sum(n for (i, _), n in events.items() if i == b) for b in BLOCKS]
    if sum(exposure) != size:
        raise ValueError(f'{tune} has {sum(exposure)} events, expected {size}')
    edges = ([boundaries(events, b) for b in range(K + 1)] if cuts is None else
             [fixed_edges(cuts)] * (K + 1))
    flags = boundary_reasons(events, edges, cuts)
    raw, deleted = Counter(), [Counter() for _ in BLOCKS]
    populations = Counter({0: size})
    membership = {n: [classify(n, e) if e else None for e in edges] for _, n in events}
    for (_, nch), n in events.items():
        populations[membership[nch][0]] += n
    for (block, nch, trigger, a), n in pairs.items():
        if not n:
            continue
        classes = membership[nch]
        for c in (0, classes[0]):
            raw[tune, block, c, trigger, a] += n
        for omit in BLOCKS:
            if block != omit:
                deleted[omit-1][0, trigger, a] += n
                deleted[omit-1][classes[omit], trigger, a] += n

    def additive(key, center, coefficients):
        _, c, t = key
        leaves = tuple(sum(w * d[c, t, a] for a, w in coefficients.items())
                       if e else None for d, e in zip(deleted, edges[1:]))
        reasons = []
        if len(set(exposure)) != 1:
            reasons.append('UNEQUAL_OR_EMPTY_BLOCKS')
        reasons.extend(flags[c])
        return Series(center, leaves, uncertainty_status='WITHHELD_INPUT' if reasons else 'AVAILABLE',
                      reasons=tuple(reasons))

    domain = {(tune, c, t): {'displayed_associate_pdgs': display[t]}
              for c in range(12) for t in TRIGGERS}
    data = _evaluate(raw, domain, partners, states, series_for=additive, subsets=subsets)
    return dict(block_events=exposure, thresholds=edges, boundary_reasons=flags, class_events=[populations[c] for c in range(12)],
                **data)


def analyse(stream, tunes, size, profile=0, cuts=None, *, requested=None):
    check_recipes()
    if size < 1 or not tunes or len(set(tunes)) != len(tunes) or profile not in PROFILES:
        raise ValueError('require distinct tune IDs, positive event target and a valid profile')
    states, partners = _catalog()
    allowed = {s*a for domain in partners.values() for a in domain for s in (-1, 1)}
    recipe = json.loads((ROOT/'config/trigger-comparison.json').read_text())
    display = displayed_channels(recipe)
    extra = {name: metric for name, metric in GROUPS.items() if name not in V1_GROUPS}
    subsets = group_channels(extra, partners, display) if extra else None
    reader = csv.reader(stream, delimiter='\t', quoting=csv.QUOTE_NONE)
    windows = read_header(reader, HEADER)
    if requested is not None and windows != requested:
        raise ValueError('count windows differ from request')
    results = {}
    for tune, rows in groupby(reader, key=lambda r: r[0] if r else None):
        if not tune or tune not in tunes or tune in results:
            raise ValueError('unexpected or noncontiguous tune')
        events, pairs = _read(rows, profile, allowed)
        results[tune] = reduce_tune(tune, events, pairs, size, states, partners, display, cuts,
                                    subsets=subsets)
        del events, pairs
    if set(results) != set(tunes):
        raise ValueError('missing tune')
    return dict(schema='hadronization_sample_balance_v1', events_per_tune=size, fixed_nch=cuts,
                activity=windows.field, acceptance=windows.profile(profile).name(), tunes=results,
                **(dict(additional_group_metrics=list(extra)) if extra else {}),
                **(dict(selection=windows.profile(profile).metadata()) if windows != Selection() else {}))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="hadronization balance", description=__doc__)
    parser.add_argument('--counts', required=True, type=Path)
    parser.add_argument('--sha256', required=True)
    tune_args = parser.add_mutually_exclusive_group(required=True)
    tune_args.add_argument('--tunes', nargs='+')
    tune_args.add_argument('--tune', dest='tunes', action='append',
                           help='repeat --tune=NAME for labels beginning with a dash')
    parser.add_argument('--events-per-tune', type=int, required=True)
    parser.add_argument('--profile', type=int, choices=PROFILES, default=0)
    parser.add_argument('--fixed-nch', type=int, nargs=10, metavar='N',
                        help='common increasing integer cuts instead of tune percentiles')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.output.exists() or args.output.is_symlink() or ROOT in args.output.resolve().parents:
            raise ValueError('choose a new output outside the checkout')
        if digest(args.counts) != args.sha256:
            raise ValueError('count digest mismatch')
        with args.counts.open(encoding='utf8', newline='') as stream:
            data = analyse(stream, args.tunes, args.events_per_tune, args.profile, args.fixed_nch)
        data['counts_sha256'] = args.sha256
        with args.output.open('x') as output:
            json.dump(data, output, separators=(',', ':'), allow_nan=False)
        print(digest(args.output), args.output)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return 0
