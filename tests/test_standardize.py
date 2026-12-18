import io
import math
import unittest

from pipeline.reduce.balance.sample import HEADER, analyse
from pipeline.reduce.balance.standardize import rows
from pipeline.reduce.balance.catalog import TUNES


def sample(lambda_blocks=10):
    # Fixed cuts isolate one high class and ten identical low classes.
    # Trigger exposure stays fixed as net pair counts vary across blocks.
    lines = ['\t'.join(HEADER)]
    for b in range(1, 11):
        for nch in range(11):
            def count(t, a, n):
                lines.append(f'X\t{b}\t0\t{nch}\t{t}\t{a}\t{n}')

            high = nch == 10
            count(0, 0, 3000)
            for l, m, sign in ((4122, 421, -1), (5122, 521, 1)):
                for trigger, s, w, baryons, lam in (
                    (l, -1, b+1 if high else 1, 80 if high else 20, 50 if high else 10),
                    (m, sign, 11-b if high else 2, 50 if high else 10, 30 if high else 5),
                ):
                    count(trigger, 0, 3000)
                    subtracted = 3 if b <= lambda_blocks else 0
                    if b > lambda_blocks:
                        lam = 0
                    count(trigger, s*l, w*lam+subtracted)
                    count(trigger, -s*l, subtracted)
                    count(trigger, s*(l-10), w*(baryons-lam))
                    count(trigger, s*sign*(-m), w*(100-baryons))
    return analyse(io.StringIO('\n'.join(lines)), ['X'], 330000, cuts=list(range(10)))


def expected(omit):
    blocks = [i for i in range(1, 11) if i != omit]
    top_l = sum(i+1 for i in blocks)
    top_m = sum(11-i for i in blocks)
    l = top_l/(top_l+10*len(blocks))
    m = top_m/(top_m+20*len(blocks))
    common = (l+m)/2
    fl, fm = .2+.6*l, .1+.4*m
    ll, lm = .1+.4*l, .05+.25*m
    return dict(gap_pooled=fl-fm, gap_common=.1+.2*common,
                gap_composition=.5*(l-m), k_pooled=ll/lm,
                k_common=(.1+.4*common)/(.05+.25*common),
                k_within_baryons=(ll/fl)/(lm/fm))


class StandardizeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = sample()

    def test_joint_weights_and_pooled_identities(self):
        result = rows(self.document)
        self.assertEqual([(r['tune'], r['sector']) for r in result],
                         [('X', 'charm'), ('X', 'beauty')])
        for row in result:
            for name, center in expected(0).items():
                leaves = [expected(i)[name] for i in range(1, 11)]
                mean = sum(leaves)/10
                se = math.sqrt(.9*sum((x-mean)**2 for x in leaves))
                self.assertAlmostEqual(row[name], center)
                self.assertAlmostEqual(row[name+'_se'], se)
            self.assertGreater(row['gap_common_se'], 0)
            self.assertAlmostEqual(row['gap_common']+row['gap_composition'], row['gap_pooled'])

    def test_paper_layout_and_boundary_check(self):
        table = self.document['tunes']['X']
        groups = {}
        for p in table['partners']:
            groups.setdefault((p['class_id'], p['trigger_pdg']), []).append(p)
        paper = dict(schema='hadronization_epjc_balance_v1', mode='full_flavour',
                     class_boundaries=[], class_boundary_deletions=[], observables=[])
        for tune in TUNES:
            for c in range(12):
                paper['class_boundaries'].append(dict(
                    tune_id=tune, class_id=c, actual_integer_low=11-c if c else 0,
                    actual_integer_high=11-c if c else 10, empty=False, boundary_status='RESOLVED'))
                for omit in range(11):
                    paper['class_boundary_deletions'].append(dict(
                        tune_id=tune, class_id=c, low=11-c if c else 0, high=11-c if c else 10,
                        empty=False, omitted_block=omit, status='RESOLVED'))
            for o in table['observables']:
                paper['observables'].append(dict(o, tune=tune,
                    species=groups[o['class_id'], o['trigger_pdg']]))
        baseline = rows(self.document)
        self.assertEqual(rows(paper), [dict(r, tune=t) for t in TUNES for r in baseline])
        paper['class_boundary_deletions'][-1]['low'] += 1
        with self.assertRaisesRegex(ValueError, 'boundary'):
            rows(paper)

    def test_reject_incomplete_and_unstable_inputs(self):
        table = self.document['tunes']['X']
        for changes in (dict(boundary_reasons=[()]*11+[('CLASS_BOUNDARY_UNRESOLVED',)]),
                        dict(thresholds=table['thresholds'][:-1]+[(9,)*10]),
                        dict(block_events=[0]+[33000]*9),
                        dict(partners=table['partners'][:-1]),
                        dict(observables=table['observables'][:-1])):
            with self.assertRaises(ValueError):
                rows(dict(self.document, tunes={'X': dict(table, **changes)}))

    def test_inconsistent_pooled_exposure(self):
        # Scaling every integrated count preserves all saved ratios.
        table = self.document['tunes']['X']
        changed = [dict(p, blocks_os_ss_trigger=[[2*x for x in block]
                        for block in p['blocks_os_ss_trigger']]) if p['class_id'] == 0 else p
                   for p in table['partners']]
        with self.assertRaisesRegex(ValueError, 'pooled counts'):
            rows(dict(self.document, tunes={'X': dict(table, partners=changed)}))

    def test_missing_lambda_support(self):
        with self.assertRaisesRegex(ValueError, 'no Lambda partner support'):
            rows(sample(lambda_blocks=0))
        # Two blocks survive every single deletion but fail the additive screen.
        with self.assertRaisesRegex(ValueError, 'insufficient support'):
            rows(sample(lambda_blocks=2))
