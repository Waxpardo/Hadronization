"""Export tune-minus-reference and tune/reference projection estimates."""
import csv
import math
import os
from itertools import product
from pathlib import Path
import tempfile

from .estimator import K, Series, ratio, variance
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


def _series(row):
    series = Series(row['center'], tuple(row['delete_one']), row['center_status'],
                    row['uncertainty_status'], tuple(row['reasons']))
    if series.uncertainty_status.startswith('AVAILABLE') and (
            series.center is None or any(x is None for x in series.leaves)):
        raise ValueError('available estimate has missing center or deletion')
    return series


def _difference(a, b):
    def subtract(x, y):
        return None if x is None or y is None else x-y
    available = all(x.uncertainty_status.startswith('AVAILABLE') for x in (a,b))
    return Series(subtract(a.center,b.center), tuple(map(subtract,a.leaves,b.leaves)),
                  uncertainty_status='AVAILABLE' if available else 'WITHHELD_INPUT',
                  reasons=a.reasons+b.reasons)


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


def _comparison(a, b, operation, screen=None):
    def frozen(s):
        return Series(s.center, (s.center,)*K, s.center_status, s.uncertainty_status, s.reasons)
    if operation is ratio and screen is not None:
        # The source deletion keeps the reference fixed. The independent
        # reference deletion tests its numerator as an additive count.
        left = ratio(a, frozen(b), frozen(screen))
        right = ratio(frozen(a), b, screen)
    else:
        left = operation(a, frozen(b))
        right = operation(frozen(a), b)
    reasons = sorted(set(a.reasons+b.reasons+left.reasons+right.reasons))
    variances = (variance(left), variance(right))
    value = left.center
    if value is None:
        status = 'POOLED_DENOMINATOR_ZERO' if right.center_status == 'POOLED_DENOMINATOR_ZERO' else 'UNAVAILABLE_INPUT'
        return value, None, status, '|'.join(reasons)
    if None in variances:
        return value, None, 'WITHHELD_UNCERTAINTY', '|'.join(reasons)
    se = math.sqrt(sum(variances))
    return value, se, 'AVAILABLE' if se else 'AVAILABLE_ZERO_DISPERSION', '|'.join(reasons)


def contrast(table, a, b, operation):
    """Apply the saved table's denominator policy in both figures and CSVs."""
    left, right = _series(a), _series(b)
    if table == 'baryon_meson' and operation is ratio:
        right = _reference_ratio(right)
    return _comparison(left, right, operation, _screen(b) if operation is ratio else None)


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



def _index(data, size, windows):
    blocks = data['block_events']
    if len(blocks) != K or any(type(n) is not int or n < 0 for n in blocks) or sum(blocks) != size:
        raise ValueError('invalid projection block exposures')
    by_table = {table: index_table(table, data[table], windows) for table in IDENTITIES}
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
    # Implicit zeros use the same pooled and deleted event denominators and
    # availability rules as explicitly emitted empty bins.
    reasons = ['UNEQUAL_OR_EMPTY_BLOCKS'] if len(set(blocks)) != 1 else []
    return by_table, estimate(complements(ZERO), complements(blocks), 0, reasons)


def export(document, reference, path):
    path = Path(path)
    if (path.exists() or path.is_symlink() or ROOT in path.resolve().parents):
        raise ValueError('choose a new comparison CSV outside the checkout')
    if document['schema'] != 'hadronization_sample_projections_v1':
        raise ValueError('invalid projections schema')
    if document['axes'] != {a:list(edges) for a,edges in AXES.items()}:
        raise ValueError('projection axes differ')
    tunes, size = document['tunes'], document['events_per_tune']
    if reference not in tunes or type(size) is not int or size < 1:
        raise ValueError('invalid reference or exposure')
    windows = selection(document)
    ref, ref_zero = _index(tunes[reference], size, windows)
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
                current, zero = _index(data, size, windows)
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
                        for label, operation in [('difference', _difference), ('ratio', ratio)]:
                            values = contrast(table, a, b, operation)
                            row.update(zip((label, label+'_se', label+'_status', label+'_reasons'), values))
                        if 'class_id' in row:
                            for prefix, label in (('', name), ('reference_', reference)):
                                edges = tunes[label]['thresholds'][0]
                                row[prefix+'nch_min'], row[prefix+'nch_max'] = class_bounds(edges, row['class_id'])
                        writer.writerow({**row, **extra})
        os.link(staged,path)
    return path
