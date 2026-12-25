import math
import unittest
from pipeline.reduce.balance.estimator import Series, combine, ratio, variance, closure

class JointEstimator(unittest.TestCase):
    def test_ordered_signed_deletions(self):
        from pipeline.reduce.balance.estimator import difference, independent_comparison, result

        leaves = (-5, -4, -3, -2, -1, 1, 2, 3, 4, 5)
        signed = Series.from_result(result(Series(0, leaves)))
        reference = Series(-2, (-2,) * 10)
        self.assertEqual(difference(signed, reference).leaves, tuple(x + 2 for x in leaves))
        self.assertEqual(ratio(signed, reference).leaves, tuple(x / -2 for x in leaves))
        center, se, status, reasons = independent_comparison(signed, reference, ratio)
        self.assertEqual((center, status, reasons), (0, 'AVAILABLE', ()))
        self.assertAlmostEqual(se, math.sqrt(.9 * sum(x*x for x in leaves)) / 2)
        with self.assertRaisesRegex(ValueError, 'missing center or deletion'):
            Series.from_result(dict(result(signed), delete_one=[None, *leaves[1:]]))

    def test_signed_sum_and_joint_ratio(self):
        a=Series(2., tuple(2+i/100 for i in range(10)))
        b=Series(-1., tuple(-1-i/300 for i in range(10)))
        s=combine([a,b]);self.assertEqual(s.center,1.)
        self.assertAlmostEqual(s.leaves[5],2.05-1-5/300)
        q=ratio(b,s);self.assertEqual(q.center,-1.)
        self.assertAlmostEqual(q.leaves[5],b.leaves[5]/s.leaves[5])
        self.assertGreater(variance(q),0.)
    def test_missing_and_unresolved_are_not_zero(self):
        a=Series(None,(None,)*10,'UNDEFINED','UNAVAILABLE')
        b=Series(1.,(1.,)*10)
        self.assertIsNone(combine([a,b]).center)
        self.assertIsNone(ratio(b,Series(0.,(0.,)*10)).center)
        self.assertEqual(ratio(b,Series(0.1,tuple((-1.)**i for i in range(10)))).uncertainty_status,'WITHHELD_DENOMINATOR')
    def test_boundary_uncertainty_propagates_and_significance(self):
        s=Series(.8,(.8,)*10,uncertainty_status='WITHHELD_INPUT',reasons=('CLASS_BOUNDARY_UNRESOLVED',))
        self.assertEqual(closure(s)['test_positive_t9_alpha_0_05'],'WITHHELD')
        for center in (.8, 1.2, .177, 0., 1.):
            # The identical .823 deletions can acquire a tiny spread from averaging.
            epsilon = closure(Series(center, (center,) * 10))
            self.assertEqual(epsilon['uncertainty_status'], 'AVAILABLE_ZERO_DISPERSION')
            self.assertEqual(epsilon['standard_error'], 0.)
            self.assertIsNone(epsilon['t9_statistic'])
            self.assertEqual(epsilon['test_positive_t9_alpha_0_05'], 'WITHHELD')
        leaves = (.799, .801) * 5
        self.assertEqual(closure(Series(.8, leaves))['test_positive_t9_alpha_0_05'], 'REJECT_ZERO')
        self.assertEqual(closure(Series(1., (.99, 1.01)*5))['test_positive_t9_alpha_0_05'],
                         'DO_NOT_REJECT')
    def test_zero_pooled_denominator_retains_defined_leaves(self):
        n=Series(2.,(2.,)*10)
        d=Series(0.,tuple(0. if i==0 else float(i) for i in range(10)))
        q=ratio(n,d)
        self.assertIsNone(q.center);self.assertEqual(q.uncertainty_status,'WITHHELD_DENOMINATOR')
        self.assertIsNone(q.leaves[0]);self.assertEqual(q.leaves[1],2.)
        self.assertEqual(q.leaves[2],1.)
    def test_pooled_zero_joint_identity_keeps_leaves(self):
        a=Series(2.,(2.,)*10)
        meson=Series(0.,tuple(float(i+1) for i in range(10)))
        bsum=Series(4.,(4.,)*10)
        msum=Series(5.,(5.,)*10)
        raw=ratio(a,meson,meson)
        correction=ratio(bsum,msum,msum)
        corrected=ratio(ratio(a,bsum,bsum),ratio(meson,msum,msum),meson)
        via=ratio(raw,correction)
        self.assertIsNone(raw.center);self.assertIsNone(corrected.center)
        for left,right in zip(via.leaves,corrected.leaves):self.assertAlmostEqual(left,right)
        self.assertEqual(raw.uncertainty_status,'WITHHELD_DENOMINATOR')
    def test_additive_count_screen_uses_exposure_variance(self):
        counts=Series(21.,tuple(18. if i%2 else 24. for i in range(10)))
        numerator=Series(1.,(1.,)*10)
        self.assertEqual(ratio(numerator,counts).uncertainty_status,'AVAILABLE')
        screened=ratio(numerator,counts,counts)
        self.assertEqual(screened.uncertainty_status,'WITHHELD_DENOMINATOR')
        self.assertIn('DENOMINATOR_STATISTICALLY_UNRESOLVED',screened.reasons)
    def test_block_domain(self):
        with self.assertRaises(ValueError):Series(1.,(1.,)*9)
        with self.assertRaises(ValueError):Series(1.,(math.nan,)*10)
