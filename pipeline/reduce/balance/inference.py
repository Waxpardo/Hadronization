"""Matched ten-block inference for the three accepted acceptance profiles."""
import argparse
import csv
import gzip
import json
import math
from collections import defaultdict
from itertools import product
from pathlib import Path

from .analysis import TRIGGERS, _stable_boundaries
from .controls import PROFILES, _catalog
from .estimator import K, Series, variance
from .catalog import TUNES

# Student-t(9) inverse survival probability 0.025 / family_size.
CRITICAL = {6: 3.36420343243999, 12: 3.8078784447247123,
            18: 4.075232646483263, 144: 5.570356805264679}
GROUP = ('tune', 'class_id', 'trigger_pdg')


def indexed(rows, fields):
    found = {}
    for row in rows:
        key = tuple(row[f] for f in fields)
        if key in found:
            raise ValueError(f'duplicate {fields}: {key}')
        found[key] = row
    return found


def pooled(blocks):
    total = sum(blocks)
    return (total, *(total - b for b in blocks))


def paired(left, right):
    if len(left) != K + 1 or len(right) != K + 1:
        raise ValueError('expected one center and ten matched deletions')
    return zip(left, right)


def quotient(numerator, denominator):
    if any(x <= 0 for x in denominator):
        raise ValueError('nonpositive denominator in resolved inference family')
    return tuple(x/y for x, y in paired(numerator, denominator))


def subtract(left, right):
    return tuple(a-b for a, b in paired(left, right))


def check_saved(values, saved):
    if (saved['center_status'] != 'AVAILABLE' or
            not saved['uncertainty_status'].startswith('AVAILABLE')):
        raise ValueError('input estimate withheld')
    for a, b in paired(values, (saved['center'], *saved['delete_one'])):
        if not math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-14):
            raise ValueError('reconstructed estimate differs from accepted series')


def summarize(values, family_size, *, supported=True, **labels):
    center, *leaves = values
    spread = math.sqrt(variance(Series(center, tuple(leaves))))
    width = CRITICAL[family_size] * spread
    changes = [abs(v-center) for v in leaves]
    status = ('WITHHELD_ZERO_SUPPORT' if not supported else
              'AVAILABLE' if spread else 'AVAILABLE_ZERO_DISPERSION')
    return dict(**labels, family_size=family_size, center=center, uncertainty_status=status,
                se=spread if supported else None, lower=center-width if supported else None,
                upper=center+width if supported else None, leave_min=min(leaves),
                leave_max=max(leaves), max_abs_deletion=max(changes),
                most_influential_block=changes.index(max(changes))+1 if any(changes) else None,
                **{f'delete_{i}': v for i, v in enumerate(leaves, 1)})


def reconstruct(obs, partners, charges, profile):
    """Recover signed balance, display share and multiplicity excess from raw triples."""
    members = indexed(partners, ('associate_pdg',))
    if set(charges) != {a for a, in members}:
        raise ValueError('partner domain differs')
    trigger = None
    extra_support = False
    net, extra, shown = ([0]*K for _ in range(3))
    display = set(obs['displayed_associate_pdgs'])
    if not display <= charges.keys():
        raise ValueError('unexpected display partner')
    target = 4122 if obs['sector'] == 'charm' else 5122
    for (pdg,), row in members.items():
        blocks = row['blocks_os_ss_trigger']
        if (len(blocks) != K or any(len(b) != 3 or any(type(x) is not int or x < 0
                                                       for x in b) for b in blocks)):
            raise ValueError('invalid OS/SS/trigger block counts')
        exposures = tuple(b[2] for b in blocks)
        if trigger is not None and trigger != exposures:
            raise ValueError('species trigger exposures differ')
        trigger = exposures
        differences = [os-ss for os, ss, _ in blocks]
        # Equal OS and SS counts are observed support, even at zero net yield.
        if charges[pdg] > 1 and any(os or ss for os, ss, _ in blocks):
            extra_support = True
        for i, difference in enumerate(differences):
            net[i] += difference
            extra[i] += (charges[pdg]-1)*difference
            if pdg in display:
                shown[i] += difference
        if abs(pdg) == target:
            lambda_net = pooled(differences)
    if profile and any(n+x != t for n, x, t in zip(net, extra, trigger)):
        raise ValueError('expanded weighted block closure failed')
    totals, triggers = pooled(net), pooled(trigger)
    s = quotient(totals, triggers)
    coverage = quotient(pooled(shown), totals)
    check_saved(s, obs['total'])
    check_saved(coverage, obs['displayed_fraction'])
    return dict(exposure=trigger, total=s, coverage=coverage, excess=quotient(pooled(extra), triggers),
                extra_support=extra_support, lambda_share=quotient(lambda_net, totals))


def infer(baseline, controls):
    if (baseline['mode'] != 'full_flavour' or controls['activity'] != 'a15_eta4' or
            set(controls['profiles']) != {'1', '2'}):
        raise ValueError('unexpected inference inputs')
    _stable_boundaries(baseline)
    for field in ('class_boundaries', 'class_boundary_deletions'):
        if baseline[field] != controls[field]:
            raise ValueError('profile selections or deletion identities differ')
    _, charges = _catalog()
    groups = {}
    comparisons = {}
    domain = set(product(TUNES, range(12), TRIGGERS))
    for profile in range(3):
        table = baseline if profile == 0 else controls['profiles'][str(profile)]
        observations = indexed(table['observables'], GROUP)
        if set(observations) != domain:
            raise ValueError('incomplete observation domain')
        partners = defaultdict(list)
        if profile:
            if table['acceptance'] != PROFILES[profile]:
                raise ValueError('profile acceptance differs')
            for row in table['partners']:
                partners[tuple(row[f] for f in GROUP)].append(row)
            if set(partners) != domain:
                raise ValueError('expanded partner group domain differs')
        for key, obs in observations.items():
            data = reconstruct(obs, partners[key] if profile else obs['species'],
                               charges[key[2]], profile)
            if profile == 1 and data['exposure'] != groups[0, key]['exposure']:
                raise ValueError('unmatched finite trigger block exposures')
            groups[profile, key] = data
        comparisons[profile] = indexed(
            table['comparisons'], ('tune', 'class_id', 'sector', 'meson_associate_pdg'))

    for tune in TUNES:
        for sector, meson, baryon, partner in (
                ('charm', 421, 4122, -4122), ('beauty', 521, 5122, 5122)):
            ratios = []
            for profile in range(3):
                b = groups[profile, (tune, 0, baryon)]['lambda_share']
                m = groups[profile, (tune, 0, meson)]['lambda_share']
                values = quotient(b, m)
                row = comparisons[profile][tune, 0, sector, partner]
                if row['baryon_associate_pdg'] != -baryon:
                    raise ValueError('incorrect baryon-side partner conjugation')
                check_saved(values, row['K_corrected'])
                ratios.append(values)
                yield summarize(values, 6 if profile == 0 else 12, metric='normalized_lambda',
                                profile=str(profile), tune=tune, sector=sector, class_id=0, trigger_pdg='')
            for a, b in ((1, 0), (2, 1), (2, 0)):
                yield summarize(subtract(ratios[a], ratios[b]), 18, metric='normalized_lambda_shift',
                                profile=f'{a}-{b}', tune=tune, sector=sector, class_id=0, trigger_pdg='')

    for key in sorted(domain):
        tune, cls, trigger = key
        finite, assoc, both = (groups[p, key] for p in range(3))
        labels = dict(tune=tune, sector='charm' if trigger in (421, 4122) else 'beauty',
                      class_id=cls, trigger_pdg=trigger)
        deficit = subtract((1,)*(K+1), finite['total'])
        recovered = subtract(assoc['total'], finite['total'])
        # With unrestricted associates, S = 1 - excess in every block.
        # Without multiply-heavy pairs this identity alone fixes these ratios.
        supported = assoc['extra_support']
        for metric, label, values, support in (
                ('finite_deficit', '0', deficit, True),
                ('associate_recovery', '1-0', recovered, True),
                ('residual_excess', '1', assoc['excess'], supported),
                ('recovered_fraction', '1-0', quotient(recovered, deficit), supported),
                ('trigger_expansion_shift_S', '2-1', subtract(both['total'], assoc['total']),
                 supported and both['extra_support'])):
            yield summarize(values, 144, supported=support, metric=metric, profile=label, **labels)
        for p, group in enumerate((finite, assoc, both)):
            yield summarize(group['coverage'], 144, metric='displayed_fraction',
                            profile=str(p), **labels)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="hadronization inference", description=__doc__)
    for name in ('baseline', 'controls', 'output'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--study-sha', help='interpret controls as a verified three-profile study')
    args = parser.parse_args(argv)

    def read(path):
        with (gzip.open if path.suffix == '.gz' else open)(path, 'rt', encoding='utf-8') as stream:
            return json.load(stream)
    try:
        baseline = read(args.baseline)
        if args.study_sha:
            from .controls import from_study
            controls = from_study(baseline, args.controls, args.study_sha)
        else:
            controls = read(args.controls)
        rows = list(infer(baseline, controls))
        with args.output.open('x', encoding='utf-8', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f'ERROR: {exc}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
