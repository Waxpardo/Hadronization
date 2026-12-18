"""Reduce acceptance controls against a full-flavour EPJC balance."""
import argparse
from collections import Counter, defaultdict
import csv
import gzip
import hashlib
from itertools import product
import json
from pathlib import Path

from pipeline.epjc.analysis import TRIGGERS, _count_series, _observables, _stable_boundaries
from pipeline.epjc.estimator import K, Series, pair_support, ratio, ratio_support, result, with_support
from pipeline.epjc.supplement import CATALOG_PIN, TUNES

HEADER = 'tune block profile nch trigger associate count'.split()
BLOCKS = range(1, K + 1)
PROFILES = {0: 'both_eta4', 1: 'associate_unlimited', 2: 'both_unlimited'}
MAX_NCH = 4095
BLOCK_EVENTS = 10_000_000
CATALOG = Path(__file__).resolve().parents[2] / 'config/heavy-catalog.json'


def read_counts(stream, associates):
    """Read sparse signed marginals keyed by original block and multiplicity."""
    reader = csv.reader(stream, delimiter='\t')
    if next(reader, None) != HEADER:
        raise ValueError('counts TSV header differs')
    events, counts = Counter(), Counter()
    for line, row in enumerate(reader, 2):
        if len(row) != len(HEADER):
            raise ValueError(f'counts TSV row {line} has wrong width')
        tune = row[0]
        block, profile, nch, trigger, associate, count = map(int, row[1:])
        if (tune not in TUNES or block not in BLOCKS or profile not in PROFILES
                or not 0 <= nch <= MAX_NCH or count < 0):
            raise ValueError(f'counts TSV row {line} is outside the marginal domain')
        key = (tune, block, profile, nch)
        if trigger == associate == 0:
            target = events
        else:
            if trigger not in TRIGGERS or (associate and associate not in associates):
                raise ValueError(f'counts TSV row {line} has an invalid signed channel')
            target, key = counts, (*key, trigger, associate)
        if key in target:
            raise ValueError(f'counts TSV row {line} duplicates a marginal')
        target[key] = count
    return +events, +counts


def classify(events, baseline):
    """Validate the fixed activity partition, including every original deletion."""
    boundaries = _stable_boundaries(baseline)
    classes = {}
    for tune in TUNES:
        histograms = []
        for block in BLOCKS:
            hist = [events[tune, block, 0, n] for n in range(MAX_NCH + 1)]
            if sum(hist) != BLOCK_EVENTS:
                raise ValueError(f'event exposure differs for {tune}, block {block}')
            for profile in (1, 2):
                if any(events[tune, block, profile, n] != count
                       for n, count in enumerate(hist)):
                    raise ValueError(f'event histogram differs for {tune}, block {block}, profile {profile}')
            histograms.append(hist)
        for omitted in range(K + 1):
            thresholds = iter((90, 80, 70, 60, 50, 40, 30, 20, 10, 1))
            percentile = next(thresholds)
            exposure = BLOCK_EVENTS * (K - bool(omitted))
            cumulative = 0
            edges = {0: MAX_NCH, 100: -1}
            selected = [h for i, h in enumerate(histograms, 1) if i != omitted]
            for nch, counts in enumerate(zip(*selected)):
                cumulative += sum(counts)
                while percentile is not None and 100 * cumulative >= (100 - percentile) * exposure:
                    edges[percentile] = nch
                    percentile = next(thresholds, None)
            ordered = [edges[p] for p in sorted(edges)]
            ranges = [(0, MAX_NCH)] + [(low + 1, high) for high, low in zip(ordered, ordered[1:])]
            for cls, (low, high) in enumerate(ranges):
                saved = boundaries[tune, cls]
                if (low, high, low > high) != (saved['actual_integer_low'],
                                               saved['actual_integer_high'], saved['empty']):
                    raise ValueError(f'event boundary differs for {tune}, class {cls}, deletion {omitted}')
                if omitted == 0 and cls:
                    classes.update({(tune, nch): cls for nch in range(low, high + 1)})
    return classes


def _catalog():
    raw = CATALOG.read_bytes()
    if hashlib.sha256(raw).hexdigest() != CATALOG_PIN:
        raise ValueError('heavy catalog digest differs')
    states = {s['pdg']: s for s in json.loads(raw)['states']}
    partners = {}
    for trigger in TRIGGERS:
        flavour = 'c' if trigger in (421, 4122) else 'b'
        quark, antiquark = 'n' + flavour, 'n' + flavour + 'bar'
        trigger_charge = states[trigger][quark] - states[trigger][antiquark]
        partners[trigger] = {
            pdg: abs(s[quark] - s[antiquark]) for pdg, s in states.items()
            if (s[quark] - s[antiquark]) * trigger_charge < 0
        }
    return states, partners


def _reclassify(counts, events, classes):
    classified = {profile: Counter() for profile in PROFILES}
    for (tune, block, profile, nch, trigger, associate), count in counts.items():
        if not events[tune, block, profile, nch]:
            raise ValueError('heavy count has no corresponding event exposure')
        for cls in (0, classes[tune, nch]):
            classified[profile][tune, block, cls, trigger, associate] += count
    return classified


def _triples(counts, key, associate):
    tune, cls, trigger = key
    return [[counts[tune, b, cls, trigger, p] for p in (associate, -associate, 0)]
            for b in BLOCKS]


def _validate_reference(baseline, reference, partners):
    groups = {}
    for group in baseline['observables']:
        key = group['tune'], group['class_id'], group['trigger_pdg']
        ids = [s['associate_pdg'] for s in group['species']]
        if key in groups or len(ids) != len(set(ids)) or set(ids) != set(partners[key[2]]):
            raise ValueError(f'baseline group or associate domain differs for {key}')
        groups[key] = group
        for species in group['species']:
            pdg = species['associate_pdg']
            if _triples(reference, key, pdg) != species['blocks_os_ss_trigger']:
                raise ValueError(f'profile 0 OS/SS/trigger counts differ for {key}, associate {pdg}')
    if set(groups) != set(product(TUNES, range(12), TRIGGERS)):
        raise ValueError('baseline group domain is incomplete')
    return groups


def _evaluate(counts, reference, partners, states, *, series_for=None):
    groups, net, raw, semantic = (defaultdict(dict) for _ in range(4))
    display, total_support, weighted = {}, {}, []
    denominators = {}
    template = Series(0, (0,) * K)
    for key, saved in sorted(reference.items()):
        tune, cls, trigger = key
        shown = set(saved['displayed_associate_pdgs'])
        if display.setdefault(trigger, shown) != shown:
            raise ValueError(f'baseline displayed domain changes for trigger {trigger}')
        denominator = [counts[tune, block, cls, trigger, 0] for block in BLOCKS]

        def additive(values, coefficients):
            if series_for is None:
                return _count_series(values, template)
            return series_for(key, sum(values), coefficients)

        den = denominators[key] = additive(denominator, {0: 1})
        weighted_blocks = [0] * K
        for associate, charge in sorted(partners[trigger].items()):
            rows = _triples(counts, key, associate)
            raw[key][associate] = rows
            differences = [os - ss for os, ss, _ in rows]
            for index, difference in enumerate(differences):
                weighted_blocks[index] += charge * difference
            net[key][associate] = additive(differences, {associate: 1, -associate: -1})
            groups[key][associate] = ratio(net[key][associate], den, den)
        coefficients = {sign * a: sign * q for a, q in partners[trigger].items()
                        for sign in (1, -1)}
        charge_sum = additive(weighted_blocks, coefficients)
        support = total_support[key] = pair_support(block for rows in raw[key].values() for block in rows)
        weighted.append(dict(tune=tune, class_id=cls, trigger_pdg=trigger,
                             total=with_support(result(ratio(charge_sum, den, den)), support)))
    observables, comparisons = _observables(groups, net, raw, semantic, None, display, states,
                                            denominators=denominators)
    partners_rows = []
    for row in observables:
        for species in row.pop('species'):
            species['source_kind'] = 'control_counts'
            partners_rows.append(dict(tune=row['tune'], class_id=row['class_id'],
                                      trigger_pdg=row['trigger_pdg'], **species))
    corrections = {}
    for row in comparisons:
        key = tune, cls, sector = row['tune'], row['class_id'], row['sector']
        if key not in corrections:
            bt, mt = (4122, 421) if sector == 'charm' else (5122, 521)
            support = ratio_support(total_support[tune, cls, bt], total_support[tune, cls, mt])
            corrections[key] = dict(tune=tune, class_id=cls, sector=sector, C=row['C'], **support)
    return {
        'observables': observables,
        'partners': partners_rows,
        'corrections': list(corrections.values()),
        'comparisons': comparisons,
        'charge_weighted_sum': weighted,
    }


def build(stream, baseline):
    if (baseline['schema'], baseline['mode']) != ('hadronization_epjc_balance_v1', 'full_flavour'):
        raise ValueError('expected a full_flavour EPJC baseline')
    states, partners = _catalog()
    associates = {pdg for pdg, state in states.items()
                  if state['nc'] != state['ncbar'] or state['nb'] != state['nbbar']}
    events, counts = read_counts(stream, associates)
    classes = classify(events, baseline)
    classified = _reclassify(counts, events, classes)
    reference = _validate_reference(baseline, classified[0], partners)
    return {
        'schema': 'hadronization_epjc_controls_v1',
        'activity': 'a15_eta4',
        'class_boundaries': baseline['class_boundaries'],
        'class_boundary_deletions': baseline['class_boundary_deletions'],
        'profiles': {profile: dict(acceptance=PROFILES[profile],
                                  **_evaluate(classified[profile], reference, partners, states))
                     for profile in (1, 2)},
    }


def from_study(baseline, directory, pin):
    """Match a published three-profile study to the paper before pooling controls."""
    from .selection import Selection, selection
    from .study import verify, read
    directory = Path(directory)
    record = verify(directory, pin)
    _stable_boundaries(baseline)
    # The original v1 release identified the published raw ledger only by digest.
    legacy = (record['schema'] == 'hadronization_study_v1' and record['input_sha256'] ==
              '9329d211496bb4f1641d71b2410269b38289b130c2e7a72d6f2e819d81ffd3b4')
    if (not (legacy or record.get('published')) or record['counts_sha256'] !=
            'be1581fe8a405fdb18b85c8233cb74d7564eb261ae2b56dcbb01bb15db4e4d24'
            or selection(record) != Selection() or record['fixed_nch'] is not None
            or set(record['profiles']) != set(PROFILES)):
        raise ValueError('expected all three accepted profiles from the published sample')
    reference = {(o['tune'], o['class_id'], o['trigger_pdg'], a['associate_pdg']):
                 a['blocks_os_ss_trigger'] for o in baseline['observables'] for a in o['species']}
    bounds = {(c['tune_id'], c['class_id']): c for c in baseline['class_boundaries']}
    profiles = {}
    for index, name in PROFILES.items():
        member = f'balance-{index}.json'
        data = read(directory/member, record['files'][member])
        if (data['acceptance'] != name or data['activity'] != 'a15_eta4'
                or data['counts_sha256'] != record['counts_sha256']
                or set(data['tunes']) != set(TUNES)):
            raise ValueError('unexpected paper study domain')
        merged = dict(acceptance=name, observables=[], partners=[], comparisons=[])
        for tune in TUNES:
            item = data['tunes'][tune]
            edges = [bounds[tune, c]['actual_integer_low']-1 for c in range(1, 11)]
            if (item['block_events'] != [BLOCK_EVENTS]*K or item['thresholds'] != [edges]*(K+1)
                    or any(item['boundary_reasons']) or
                    item['class_events'] != [bounds[tune, c]['events'] for c in range(12)]):
                raise ValueError('study activity classes or blocks differ from the paper')
            for field in ('observables', 'partners', 'comparisons'):
                merged[field].extend(item[field])
        if index:
            profiles[str(index)] = merged
        else:
            actual = {(r['tune'], r['class_id'], r['trigger_pdg'], r['associate_pdg']):
                      r['blocks_os_ss_trigger'] for r in merged['partners']}
            if len(actual) != len(merged['partners']) or actual != reference:
                raise ValueError('study signed block counts differ from the paper')
    return dict(schema='hadronization_epjc_controls_v1', activity='a15_eta4',
                study_sha256=pin, profiles=profiles, class_boundaries=baseline['class_boundaries'],
                class_boundary_deletions=baseline['class_boundary_deletions'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('counts', type=Path)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args(argv)
    try:
        with gzip.open(args.baseline, 'rt', encoding='utf-8') as baseline:
            reference = json.load(baseline)
        with args.counts.open(encoding='utf-8', newline='') as counts:
            output = build(counts, reference)
        encoded = json.dumps(output, allow_nan=False, sort_keys=True, separators=(',', ':'))
        with args.output.open('x', encoding='utf-8') as target:
            target.write(encoded + '\n')
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.exit(2, f'ERROR: {exc}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
