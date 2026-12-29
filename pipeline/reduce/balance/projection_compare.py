"""Export tune-minus-reference and tune/reference projection estimates."""
import csv
import math
import os
from itertools import product
from pathlib import Path
import tempfile

from .estimator import K, Series, check_estimate, difference, independent_comparison, ratio, with_support
from .observables import class_bounds
from .projections import AXES, RATIOS, REFERENCES, SPECTRA, ZERO, complements, estimate
from pipeline.analyze.selection import selection
from pipeline.files import ROOT

IDENTITIES = {
    'multiplicity': ('activity', 'bin'),
    'spectra': ('pdg', 'axis', 'bin'),
    'correlations': ('trigger', 'os_associate', 'component', 'bin'),
    'baryon_meson': ('class_id', 'trigger', 'os_baryon', 'os_meson'),
    'summed_baryon_meson': ('trigger', 'quantity'),
}
DOMAIN = {
    'spectra': {(p, a, i) for p in SPECTRA for a in ('pt', 'eta', 'phi')
                for i in range(len(AXES[a])-1 + (a == 'pt'))},
    'correlations': {(t, a, c, i) for t, ref in REFERENCES.items()
                     for a in {0, ref, -t} for c in ('OS', 'SS', 'OS_MINUS_SS')
                     for i in range(len(AXES['dphi'])-1)},
    'baryon_meson': {(c, *channel) for c in range(12) for channel in RATIOS},
    'summed_baryon_meson': set(product(REFERENCES, ('baryon_yield', 'meson_yield',
                                                     'baryon_to_meson', 'meson_minus_baryon'))),
}
FIELDS = ['tune', 'reference', 'table', *dict.fromkeys(x for v in IDENTITIES.values() for x in v),
          'tune_center', 'reference_center', 'tune_support', 'reference_support',
          'tune_center_status', 'reference_center_status', 'tune_uncertainty_status',
          'reference_uncertainty_status',
          'difference', 'difference_se', 'difference_status', 'difference_reasons',
          'ratio', 'ratio_se', 'ratio_status', 'ratio_reasons']


def _screen(row):
    """Reference numerator of (A/M)/(B/N), kept on the additive count scale."""
    leaves = row.get('numerator_delete_one', ())
    if len(leaves) != K or any(type(x) is not int for x in leaves):
        raise ValueError('missing reference counts, rebuild projections from the scan')
    return Series(row['numerator'], tuple(leaves))


def _reference_ratio(b):
    # In (A/M)/(B/N) the reference meson yield N moves upstairs.
    # The original ratio must still exist at the center and in each deletion.
    removable = {'DENOMINATOR_STATISTICALLY_UNRESOLVED', 'LEAVE_DENOMINATOR_SIGN_CHANGE'}
    if (b.center is not None and None not in b.leaves and b.reasons
            and set(b.reasons) <= removable):
        return Series(b.center, b.leaves)
    return b


def contrast(table, a, b, operation):
    """Apply the saved table's denominator policy in both figures and CSVs."""
    # Older projections can report zero spread as available on empty bins.
    left, right = Series.from_result(with_support(a)), Series.from_result(with_support(b))
    if table == 'baryon_meson' and operation is ratio:
        right = _reference_ratio(right)
    screen = _screen(b) if operation is ratio else None
    value, se, status, reasons = independent_comparison(left, right, operation, screen=screen)
    return value, se, status, '|'.join(reasons)


def index_table(table, rows, windows):
    """Require one row per declared projection identity, including empty bins."""
    fields = IDENTITIES[table]
    indexed = {}
    for row in rows:
        key = tuple(row[f] for f in fields)
        types = (str if f in ('activity', 'axis', 'component', 'quantity') else int for f in fields)
        if any(type(value) is not typ for value,typ in zip(key,types)):
            raise ValueError('invalid projection identity type')
        if key in indexed:
            raise ValueError('duplicate projection identity')
        indexed[key] = row
    expected = DOMAIN.get(table)
    if table == 'spectra' and windows.eta_flow:
        expected = expected | {(p,'eta',i) for p in SPECTRA for i in (100,101)}
    if expected is not None and indexed.keys() != expected:
        raise ValueError('inconsistent '+table+' domain')
    return indexed


def _check_counts(tables, blocks, thresholds):
    """Cross-check the ordered count vectors used to screen reference ratios."""
    def counts(row):
        return (row['numerator'], *row['numerator_delete_one'])

    def total(rows):
        return tuple(map(sum, zip(*(counts(r) for r in rows))))

    def check(row, den, *, width=1., additive=True):
        values = counts(row)
        if additive and sum(values[1:]) != (K-1)*values[0]:
            raise ValueError('inconsistent additive projection deletions')
        if den[0] != row['denominator']:
            raise ValueError('inconsistent projection denominator')
        for i, (n, x) in enumerate(zip(values, (row['center'], *row['delete_one']))):
            # Trigger and class denominators were not saved for deletions.
            # Each nonzero bin determines the shared integer normalization.
            if den[i] is None:
                if x == 0 and n == 0:
                    continue
                den[i] = 0 if x is None or x == 0 else round(n / x / width)
            d = den[i]
            expected = n / d / width if d else None
            if x != expected and (x is None or expected is None
                                  or not math.isclose(x, expected, rel_tol=1e-15)):
                raise ValueError('projection estimate differs from counts')

    exposure = complements(blocks)
    hist = tables['multiplicity']
    for activity in {a for a, _ in hist}:
        rows = [r for (a, _), r in hist.items() if a == activity]
        if total(rows) != exposure:
            raise ValueError('inconsistent multiplicity deletions')
        for row in rows:
            check(row, exposure)
    for pdg in SPECTRA:
        den = None
        for axis in ('pt', 'eta', 'phi'):
            rows = [r for (p, a, _), r in tables['spectra'].items() if p == pdg and a == axis]
            marginal = total(rows)
            if den is not None and marginal != den:
                raise ValueError('inconsistent spectrum count marginals')
            den = marginal
            for row in rows:
                check(row, den)

    sums = tables['summed_baryon_meson']
    triggers = {t: [sums[t, 'meson_yield']['denominator']] + [None]*K for t in REFERENCES}
    for (t, name), row in sums.items():
        if name == 'baryon_to_meson':
            check(row, counts(sums[t, 'meson_yield']))
        else:
            check(row, triggers[t])
    edges = AXES['dphi']
    for (t, _, _, i), row in tables['correlations'].items():
        check(row, triggers[t], width=edges[i+1]-edges[i])

    for den in triggers.values():
        # Very large denominators can lose integer precision on inversion.
        if (any(d is not None and not 0 <= d <= den[0] and not math.isclose(d, den[0], rel_tol=1e-15)
                for d in den[1:])
                or (None not in den and not math.isclose(sum(den[1:]), (K-1)*den[0], rel_tol=1e-15))):
            raise ValueError('inconsistent trigger deletions')

    # Moving cuts redistribute pairs across classes. Only the pooled vector
    # remains additive, and each deletion still partitions its own population.
    ratios = tables['baryon_meson']
    denominators = {
        (0, t, m): total(tables['correlations'][t, m, 'OS_MINUS_SS', i] for i in range(len(edges)-1))
        for t, m in REFERENCES.items()
    }
    for (c, t, _, m), row in ratios.items():
        den = denominators.setdefault((c, t, m), [row['denominator']] + [None]*K)
        fixed = not c or all(e and class_bounds(e, c) == class_bounds(thresholds[0], c)
                             for e in thresholds[1:])
        check(row, den, additive=fixed)
    for channel in map(tuple, RATIOS):
        parts = (ratios[(c, *channel)] for c in range(1, 12))
        if total(parts) != counts(ratios[(0, *channel)]):
            raise ValueError('inconsistent projection class deletions')


def validated_tables(document, data, *, require_counts=False):
    """Check one complete tune for export, verification or drawing."""
    if document['schema'] != 'hadronization_sample_projections_v1':
        raise ValueError('invalid projections schema')
    if document['axes'] != {a:list(edges) for a,edges in AXES.items()}:
        raise ValueError('projection axes differ')
    windows, size = selection(document), document['events_per_tune']
    blocks = data['block_events']
    if (type(size) is not int or size < 1 or len(blocks) != K
            or any(type(n) is not int or n < 0 for n in blocks) or sum(blocks) != size):
        raise ValueError('invalid projection block exposures')
    unequal = len(set(blocks)) != 1
    by_table = {table: index_table(table, data[table], windows) for table in IDENTITIES}
    # Older projections can support differences only. A partially saved vector
    # would otherwise silently downgrade every ratio on the same page.
    counts_saved = require_counts or 'numerator_delete_one' in data['spectra'][0]
    for table in by_table.values():
        for key, row in table.items():
            n, den, support = row['numerator'], row['denominator'], row['support_count']
            label = 'ABSENT' if not support else 'CANCELLED' if n == 0 else 'OBSERVED'
            if (type(n) is not int or type(den) is not int or type(support) is not int
                    or support < abs(n) or row['support_status'] != label
                    or (den == 0) != (row['center'] is None)
                    or (den and (n == 0) != (row['center'] == 0))):
                raise ValueError('inconsistent projection support')
            counts = row.get('numerator_delete_one')
            if counts_saved != ('numerator_delete_one' in row) or (counts_saved and (
                    not isinstance(counts, list) or len(counts) != K or any(type(x) is not int for x in counts))):
                raise ValueError('invalid numerator deletions, rebuild projections from the scan')
            check_estimate(row, label)
            table[key] = with_support(row)
            if unequal and table[key]['standard_error'] is not None:
                raise ValueError('estimated projection errors require equal nonempty deletion groups')
    hist = by_table['multiplicity']
    expected_activity = {'a15_'+k for k in windows.marginals}
    if {k[0] for k in hist} != expected_activity:
        raise ValueError('inconsistent activity domain')
    for activity in expected_activity:
        bins = sorted(i for a,i in hist if a == activity)
        if (any(type(i) is not int for i in bins) or bins[-1] >= 4096
                or bins != list(range(bins[-1]+1))):
            raise ValueError('invalid multiplicity bin coverage')
        rows = [hist[activity,i] for i in bins]
        if (sum(r['numerator'] for r in rows) != size or rows[-1]['numerator'] <= 0 or
                any(type(r['numerator']) is not int or r['numerator'] < 0 or r['denominator'] != size
                    for r in rows)):
            raise ValueError('invalid multiplicity support')
    if counts_saved:
        _check_counts(by_table, blocks, data['thresholds'])
    return by_table


def _index(document, data):
    # Implicit zeros share the pooled and deleted event denominators.
    tables = validated_tables(document, data, require_counts=True)
    blocks = data['block_events']
    reasons = ['UNEQUAL_OR_EMPTY_BLOCKS'] if len(set(blocks)) != 1 else []
    return tables, estimate(complements(ZERO), complements(blocks), 0, reasons)


def export(document, reference, path):
    """Validate the input tables and optionally write independent tune contrasts."""
    tunes = document['tunes']
    if reference is not None:
        if reference not in tunes:
            raise ValueError('invalid reference or exposure')
        if len(tunes) < 2:
            raise ValueError('projection comparison requires at least two tunes')
    if path is None:
        for data in tunes.values():
            validated_tables(document, data, require_counts=reference is not None)
        return
    if reference is None:
        raise ValueError('projection comparison requires a reference')
    windows = selection(document)
    path = Path(path)
    if path.exists() or path.is_symlink() or ROOT in path.resolve().parents:
        raise ValueError('choose a new comparison CSV outside the checkout')
    ref, ref_zero = _index(document, tunes[reference])
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        staged = Path(directory)/'comparison.csv'
        with staged.open('w', newline='', encoding='utf8') as stream:
            extra = dict(acceptance=windows.name(), activity_estimator=windows.estimator,
                         projection_counts_sha256=document.get('projections_sha256'))
            writer = csv.DictWriter(stream, fieldnames=[*FIELDS, *extra, 'nch_min', 'nch_max',
                                                       'reference_nch_min', 'reference_nch_max'])
            writer.writeheader()
            for name, data in tunes.items():
                if name == reference:
                    continue
                current, zero = _index(document, data)
                for table, fields in IDENTITIES.items():
                    for key in sorted(ref[table].keys() | current[table].keys()):
                        a = current[table].get(key, zero)
                        b = ref[table].get(key, ref_zero)
                        row = dict(zip(fields,key), tune=name, reference=reference, table=table,
                                   tune_center=a['center'], reference_center=b['center'],
                                   tune_support=a['support_status'], reference_support=b['support_status'],
                                   tune_center_status=a['center_status'], reference_center_status=b['center_status'],
                                   tune_uncertainty_status=a['uncertainty_status'],
                                   reference_uncertainty_status=b['uncertainty_status'])
                        for label, operation in [('difference', difference), ('ratio', ratio)]:
                            values = contrast(table, a, b, operation)
                            row.update(zip((label, label+'_se', label+'_status', label+'_reasons'), values))
                        if 'class_id' in row:
                            for prefix, label in (('', name), ('reference_', reference)):
                                edges = tunes[label]['thresholds'][0]
                                row[prefix+'nch_min'], row[prefix+'nch_max'] = class_bounds(edges, row['class_id'])
                        writer.writerow({**row, **extra})
        os.link(staged,path)
    return path
