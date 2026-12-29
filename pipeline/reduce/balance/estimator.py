"""Pure K=10 algebra for signed balancing yields and joint trigger ratios.

Within a tune, estimates share the same ordered delete-one groups. Across
independent tunes, vary one sample at a time. This module performs no file
I/O and makes no ROOT assumptions.
"""
import math
from dataclasses import dataclass
from fractions import Fraction
from typing import Optional, Tuple

K = 10
T9_TWO_SIDED_95 = 2.2621571628540993
T9_ONE_SIDED_95 = 1.8331129326536335


@dataclass(frozen=True)
class Series:
    center: Optional[float]
    leaves: Tuple[Optional[float], ...]
    center_status: str = 'AVAILABLE'
    uncertainty_status: str = 'AVAILABLE'
    reasons: Tuple[str, ...] = ()

    def __post_init__(self):
        if len(self.leaves) != K:
            raise ValueError('the original ten ordered deletion groups are required')
        for x in (self.center, *self.leaves):
            if x is not None and not math.isfinite(x):
                raise ValueError('nonfinite estimate')

    @classmethod
    def from_result(cls, row):
        """Recover a saved estimate in its original deletion order."""
        series = cls(row['center'], tuple(row['delete_one']), row['center_status'],
                     row['uncertainty_status'], tuple(row['reasons']))
        if series.uncertainty_status.startswith('AVAILABLE') and (
                series.center is None or None in series.leaves):
            raise ValueError('available estimate has missing center or deletion')
        return series


def _sum(values):
    # Match the compensated summation used by the published statistics code.
    # Keep signed integer counts exact through cancellation.
    total = correction = 0
    for value in values:
        next_total = total + value
        correction += ((total - next_total) + value if abs(total) >= abs(value)
                       else (value - next_total) + total)
        total = next_total
    return total + correction


def combine(series):
    """Sum components without treating missing species or leaves as zero."""
    if not series:
        raise ValueError('empty component domain')
    center = None if any(s.center is None for s in series) else _sum(s.center for s in series)
    leaves = tuple(None if any(s.leaves[i] is None for s in series)
                   else _sum(s.leaves[i] for s in series) for i in range(K))
    bad = [s for s in series if not s.uncertainty_status.startswith('AVAILABLE')]
    return Series(center, leaves,
                  ('UNAVAILABLE_INPUT' if center is None else 'UNSTABLE_DENOMINATOR'
                   if any(s.center_status != 'AVAILABLE' for s in series) else 'AVAILABLE'),
                  'WITHHELD_INPUT' if bad else 'AVAILABLE',
                  tuple(sorted({r for s in bad for r in s.reasons})))


def ratio(numerator, denominator, screen=None):
    """Compute each common-block ratio with fail-closed denominator statuses."""
    additive_screen = screen is not None
    screen = denominator if screen is None else screen
    leaves = tuple(None if a is None or b is None or b == 0 else a / b
                   for a, b in zip(numerator.leaves, denominator.leaves))
    if numerator.center is None or denominator.center is None or screen.center is None:
        return Series(None, leaves, 'UNAVAILABLE_INPUT', 'WITHHELD_INPUT')
    if denominator.center == 0 or screen.center == 0:
        return Series(None, leaves, 'POOLED_DENOMINATOR_ZERO', 'WITHHELD_DENOMINATOR')
    center = numerator.center / denominator.center
    reasons = list(numerator.reasons + denominator.reasons)
    invalid = (not numerator.uncertainty_status.startswith('AVAILABLE') or
               not denominator.uncertainty_status.startswith('AVAILABLE') or
               not screen.uncertainty_status.startswith('AVAILABLE'))
    if any(v is None for v in leaves):
        invalid = True
        reasons.append('LEAVE_DENOMINATOR_OR_INPUT_UNAVAILABLE')
    if any(x is None or x == 0 for x in screen.leaves):
        invalid = True
        reasons.append('LEAVE_DENOMINATOR_ZERO_OR_UNAVAILABLE')
    if any(x is not None and x != 0 and math.copysign(1, x) != math.copysign(1, screen.center)
           for x in screen.leaves):
        invalid = True
        reasons.append('LEAVE_DENOMINATOR_SIGN_CHANGE')
    # Main screens additive counts with K/(K-1), while ordinary estimator
    # jackknife errors use (K-1)/K. Complements have the same deviations.
    if all(x is not None for x in screen.leaves):
        mean = _sum(screen.leaves) / K
        factor = K/(K-1) if additive_screen else (K-1)/K
        var = _sum((factor * (x-mean)) * (x-mean) for x in screen.leaves)
        if abs(screen.center) <= T9_TWO_SIDED_95 * math.sqrt(var):
            invalid = True
            reasons.append('DENOMINATOR_STATISTICALLY_UNRESOLVED')
    return Series(center, leaves, 'UNSTABLE_DENOMINATOR' if ('DENOMINATOR_STATISTICALLY_UNRESOLVED' in reasons or numerator.center_status != 'AVAILABLE' or denominator.center_status != 'AVAILABLE') else 'AVAILABLE',
                  'WITHHELD_DENOMINATOR' if invalid else 'AVAILABLE', tuple(sorted(set(reasons))))


def variance(s):
    if not s.uncertainty_status.startswith('AVAILABLE') or any(x is None for x in s.leaves):
        return None
    # Averaging ten identical floats can introduce a one-ulp deviation.
    if all(x == s.leaves[0] for x in s.leaves):
        return 0.0
    mean = _sum(s.leaves) / K
    return _sum(((K-1)/K * (x-mean)) * (x-mean) for x in s.leaves)


def difference(a, b):
    """Subtract jointly indexed estimates, preserving unavailable deletions."""
    def subtract(x, y):
        return None if x is None or y is None else x - y

    available = all(x.uncertainty_status.startswith('AVAILABLE') for x in (a, b))
    return Series(subtract(a.center, b.center), tuple(map(subtract, a.leaves, b.leaves)),
                  uncertainty_status='AVAILABLE' if available else 'WITHHELD_INPUT',
                  reasons=a.reasons + b.reasons)


def independent_comparison(a, b, operation, *, screen=None):
    """Vary each tune separately and add its jackknife variance to the other's.

    An optional additive denominator screen varies with the reference tune b.
    """
    def frozen(s):
        return Series(s.center, (s.center,) * K, s.center_status, s.uncertainty_status, s.reasons)

    if operation is ratio and screen is not None:
        left = ratio(a, frozen(b), frozen(screen))
        right = ratio(frozen(a), b, screen)
    else:
        left = operation(a, frozen(b))
        right = operation(frozen(a), b)
    reasons = tuple(sorted(set(a.reasons + b.reasons + left.reasons + right.reasons)))
    if left.center is None:
        status = ('POOLED_DENOMINATOR_ZERO' if right.center_status == 'POOLED_DENOMINATOR_ZERO'
                  else 'UNAVAILABLE_INPUT')
        return None, None, status, reasons
    variances = variance(left), variance(right)
    if None in variances:
        return left.center, None, 'WITHHELD_UNCERTAINTY', reasons
    se = math.sqrt(sum(variances))
    return left.center, se, 'AVAILABLE' if se else 'AVAILABLE_ZERO_DISPERSION', reasons


def result(s):
    var = variance(s)
    return {'center': s.center, 'center_status': s.center_status,
            'variance': var, 'standard_error': None if var is None else math.sqrt(var),
            'uncertainty_status': ('AVAILABLE_ZERO_DISPERSION' if var == 0 and s.uncertainty_status == 'AVAILABLE' else s.uncertainty_status),
            'reasons': list(s.reasons), 'delete_one': list(s.leaves)}


def pair_support(blocks):
    """Presence of OS or SS pairs, including exact cancellations."""
    return 'POPULATED' if any(os or ss for os, ss, _ in blocks) else 'ZERO_SUPPORT'


def ratio_support(numerator, denominator):
    """Keep both channel labels alongside the support of the ratio as a whole."""
    return dict(numerator_support_status=numerator, denominator_support_status=denominator,
                support_status='ZERO_SUPPORT' if 'ZERO_SUPPORT' in (numerator, denominator)
                else 'POPULATED')


def with_support(estimate, support_status=None):
    """Withhold precision on an empty channel without erasing its measured counts.

    Apply this when reporting a result. Empty species contribute exactly zero
    counts to populated sums and should not veto those sums' uncertainties.
    """
    if support_status is None:
        support_status = estimate.get('support_status')
    if support_status in ('ZERO_SUPPORT', 'ABSENT') and estimate['standard_error'] is not None:
        return dict(estimate, standard_error=None, variance=None,
                    jackknife_standard_error=estimate['standard_error'],
                    jackknife_variance=(estimate['variance'] if 'variance' in estimate
                                        else estimate['standard_error'] ** 2),
                    uncertainty_status='WITHHELD_ZERO_SUPPORT',
                    reasons=sorted(set(estimate.get('reasons', ())) | {'ZERO_SUPPORT'}))
    return estimate


def check_estimate(row, support, *, replay=None):
    """Check precision against ordered deletions, allowing verified count-scale corrections."""
    def finite(value):
        return type(value) in (int, float) and math.isfinite(value)

    center, leaves, reasons = row['center'], row['delete_one'], row['reasons']
    state, precision = row['center_status'], row['uncertainty_status']
    if (not isinstance(leaves, list) or len(leaves) != K
            or any(x is not None and not finite(x) for x in leaves)
            or not isinstance(reasons, list) or any(not isinstance(r, str) or not r for r in reasons)
            or (center is not None and not finite(center))
            or state not in (('UNAVAILABLE_INPUT', 'POOLED_DENOMINATOR_ZERO') if center is None
                             else ('AVAILABLE', 'UNSTABLE_DENOMINATOR'))):
        raise ValueError('invalid estimate center, status or deletions')

    error, var = row['standard_error'], row['variance']
    empty = support in ('ZERO_SUPPORT', 'ABSENT')
    if precision in ('AVAILABLE', 'AVAILABLE_ZERO_DISPERSION'):
        # Historical empty channels may retain the original zero spread.
        if (state != 'AVAILABLE' or None in leaves or reasons or not finite(error)
                or not finite(var) or var < 0 or error < 0
                or not math.isclose(error, math.sqrt(var), rel_tol=1e-12)
                or (error == 0) != (precision == 'AVAILABLE_ZERO_DISPERSION')
                or (empty and error != 0)):
            raise ValueError('inconsistent available estimate precision')
        if not math.isclose(var, variance(Series.from_result(row)), rel_tol=1e-12):
            # A double ratio can hide or invent dispersion through rounding.
            # Only the original integer counts can justify such a discrepancy.
            expected = replay() if replay else None
            if expected is None or any(row[k] != expected[k] for k in ('center', 'delete_one', 'variance')):
                raise ValueError('estimate variance differs from ordered deletions')
    elif (precision not in ('WITHHELD_INPUT', 'WITHHELD_DENOMINATOR', 'WITHHELD_ZERO_SUPPORT')
          or error is not None or var is not None):
        raise ValueError('inconsistent withheld estimate precision')
    if precision == 'WITHHELD_ZERO_SUPPORT' and (
            not empty or 'ZERO_SUPPORT' not in reasons or state != 'AVAILABLE' or None in leaves
            or any(x != leaves[0] for x in leaves)
            or row.get('jackknife_standard_error') != 0 or row.get('jackknife_variance') != 0):
        raise ValueError('inconsistent zero-support precision')


def count_precision(*estimates, counts):
    """Check the spread of (b / bt) / (m / mt) without changing stored leaves."""
    if counts is None or any(e['standard_error'] is None for e in estimates):
        return estimates
    leaves = zip(*(series.leaves for series in counts))
    products = [(b * mt, m * bt) for b, bt, m, mt in leaves]
    first_n, first_d = products[0]
    if all(n * first_d == first_n * d for n, d in products):
        # Even two independent division orders can both show spurious spread.
        var = 0.0
    elif any(e['standard_error'] == 0 for e in estimates):
        # A real difference can also round away in one or both forms.
        values = [Fraction(n, d) for n, d in products]
        mean = sum(values) / K
        var = float(Fraction(K - 1, K) * sum((v - mean) ** 2 for v in values))
    else:
        return estimates
    status = 'AVAILABLE' if var else 'AVAILABLE_ZERO_DISPERSION'
    return tuple(dict(e, variance=var, standard_error=math.sqrt(var),
                      uncertainty_status=status) for e in estimates)


def corrected_precision(direct, reconstructed, *, counts=None):
    """Both forms require all denominator checks, including trigger exposures.

    Preserve each calculation's own values and common-block deletions. This
    also screens historical results where only one form checked a denominator.
    """
    ea, eb = direct['standard_error'], reconstructed['standard_error']
    if (ea is None) == (eb is None):
        return count_precision(direct, reconstructed, counts=counts)
    failed = direct if ea is None else reconstructed

    def withhold(estimate):
        return dict(estimate, standard_error=None, variance=None,
                    uncertainty_status=failed['uncertainty_status'],
                    reasons=sorted(set(estimate['reasons']) | set(failed['reasons'])))

    return withhold(direct), withhold(reconstructed)


def closure(total):
    """Return 1-S and the one-sided alpha=.05 t9 positive-excess test."""
    epsilon = Series(None if total.center is None else 1-total.center,
                     tuple(None if x is None else 1-x for x in total.leaves),
                     total.center_status, total.uncertainty_status, total.reasons)
    output = result(epsilon)
    error = output['standard_error']
    statistic = None if epsilon.center is None or error in (None, 0) else epsilon.center / error
    output['test_positive_t9_alpha_0_05'] = (
        'WITHHELD' if statistic is None else
        'REJECT_ZERO' if statistic > T9_ONE_SIDED_95 else 'DO_NOT_REJECT'
    )
    output['t9_statistic'] = statistic
    output['t9_critical_one_sided_0_05'] = T9_ONE_SIDED_95
    return output
