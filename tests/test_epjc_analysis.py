import json
import unittest
from pathlib import Path
from unittest.mock import patch
from pipeline.epjc.analysis import build
from pipeline.epjc.supplement import TUNES, mixed_species

ROOT=Path(__file__).resolve().parents[1]

class AnalysisContract(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.catalog=ROOT/'config/heavy-catalog.json'; cls.recipe=ROOT/'config/trigger-comparison.json'
  states=json.loads(cls.catalog.read_text())['states']; by={x['pdg']:x for x in states}
  def charge(x):return x['nc']-x['ncbar'],x['nb']-x['nbbar']
  bounds=[];deletes=[];points=[]
  for tune in TUNES:
   for cl in range(12):
    bounds.append({'tune_id':tune,'class_id':cl,'boundary_status':'RESOLVED','actual_integer_low':0,'actual_integer_high':1,'empty':False})
    for block in range(11):deletes.append({'tune_id':tune,'class_id':cl,'omitted_block':block,'status':'RESOLVED','low':0,'high':1,'empty':False})
    for trigger in (421,4122,521,5122):
     sector='charm' if trigger in (421,4122) else 'beauty';f=0 if sector=='charm' else 1
     def is_sector(v):
      c,b=charge(v);return ('beauty' if b else 'charm' if c else None)==sector
     species=[v['pdg'] for v in states if is_sector(v) and charge(v)[f]*charge(by[trigger])[f]<0]
     for pdg in species:
      counts=2+abs(pdg)%3; leaves=[float.hex(counts/100.)]*10
      blocks=[{'block_id':i,'tune_id':tune,'events':10000000,'event_weight_terms':10000000,'sumw':float.hex(10000000.),'sumw2':float.hex(10000000.),'sumabsw':float.hex(10000000.),'additive_components':[{'id':'pair_os','value':float.hex(float(counts))},{'id':'pair_ss','value':float.hex(0.)},{'id':'trigger','value':float.hex(100.)}]} for i in range(1,11)]
      points.append({'semantic_id':str((tune,cl,trigger,pdg)),'key':{'curve':{'tune_id':tune,'class_id':cl,'trigger_pdg':trigger,'associate_pdg':pdg}},'center':float.hex(counts/100.),'leaves':leaves,'center_status':'AVAILABLE','uncertainty_status':'AVAILABLE','reasons':[],'block_values':blocks})
  cls.data={'points':points,'class_boundaries':bounds,'class_boundary_deletions':deletes,'root_sha256':'test','science_content_sha256':'test','request_sha256':'test'}
 def test_publication_order_is_independent_of_root_traversal(self):
  data = dict(self.data, points=list(reversed(self.data['points'])))
  rows = build(data, self.catalog, self.recipe)['comparisons']
  self.assertEqual(tuple(dict.fromkeys(row['tune'] for row in rows)), TUNES)

 def test_mixed_uncertainty_uses_own_deletions(self):
  from pipeline.epjc.analysis import _supplement_series
  from pipeline.epjc.estimator import Series, result
  template = Series(0., (0.,)*10, uncertainty_status='AVAILABLE_ZERO_DISPERSION')
  for variable in (False, True):
   rows = {('x',b,0,421,-541): (b if variable else 0,0,100) for b in range(1,11)}
   estimate = result(_supplement_series(rows, 'x', 0, 421, -541, template))
   self.assertEqual(estimate['variance'] > 0, variable)
   self.assertEqual(estimate['uncertainty_status'],
                    'AVAILABLE' if variable else 'AVAILABLE_ZERO_DISPERSION')

 def test_legacy_and_full_domains_and_joint_identity(self):
  legacy=build(self.data,self.catalog,self.recipe);self.assertEqual(len(legacy['observables']),144);self.assertEqual(len(legacy['comparisons']),3636)
  mixed={(t,b,c,tr,a):(2,1,100) for t in TUNES for b in range(1,11) for c in range(12) for tr in (421,4122) for a in mixed_species(self.catalog)}
  with patch('pipeline.epjc.analysis.read_mixed',return_value=mixed):
   full=build(self.data,self.catalog,self.recipe,'fake.csv','synthetic')
  self.assertEqual(full['mode'],'full_flavour');self.assertEqual(len(full['comparisons']),(61+59)*36)
  charm=next(x for x in full['observables'] if x['sector']=='charm');self.assertEqual(charm['state_count'],61)
  for group in full['observables']:
   if group['sector']=='charm':self.assertFalse(any(abs(p)==541 for p in group['displayed_associate_pdgs']))
   else:self.assertEqual(sum(abs(p)==541 for p in group['displayed_associate_pdgs']),1)
  row=next(x for x in full['comparisons'] if x['K_corrected']['center'] is not None and x['K_raw_over_C']['center'] is not None)
  self.assertAlmostEqual(row['K_corrected']['center'],row['K_raw_over_C']['center'])
  for x,y in zip(row['K_corrected']['delete_one'],row['K_raw_over_C']['delete_one']):self.assertAlmostEqual(x,y)


class SparseBalanceTests(unittest.TestCase):
    @staticmethod
    def sample(ss_counts, baryon_pairs=3, balanced_pairs=0, baryon_triggers=(10,) * 10):
        import io
        from pipeline.epjc.sample import analyse, HEADER

        rows = ['\t'.join(HEADER)]
        for block, (ss, triggers) in enumerate(zip(ss_counts, baryon_triggers), 1):
            for trigger, associate, count in [
                (0, 0, 20), (421, 0, 10), (4122, 0, triggers),
                (421, -421, 10), (4122, -421, baryon_pairs), (4122, 411, ss),
                (4122, -431, balanced_pairs), (4122, 431, balanced_pairs),
                (421, -431, balanced_pairs),
            ]:
                rows.append(f'sparse\t{block}\t0\t1\t{trigger}\t{associate}\t{count}')
        return analyse(io.StringIO('\n'.join(rows)), ['sparse'], 200)['tunes']['sparse']

    @staticmethod
    def comparison(data, pdg=-421):
        return next(r for r in data['comparisons'] if r['class_id'] == 0
                    and r['baryon_associate_pdg'] == pdg and r['sector'] == 'charm')

    def test_correction_sign_change_screens_both_forms(self):
        data = self.sample([0, 4] + [3]*8)
        row = self.comparison(data)
        self.assertAlmostEqual(row['C']['center'], .02)
        self.assertAlmostEqual(row['C']['delete_one'][0], -1/90)
        self.assertIsNotNone(row['K_raw']['standard_error'])
        for name in ('K_corrected', 'K_raw_over_C'):
            estimate = row[name]
            self.assertAlmostEqual(estimate['center'], 15.)
            self.assertAlmostEqual(estimate['delete_one'][0], -27.)
            self.assertIsNone(estimate['standard_error'])
            self.assertEqual(estimate['uncertainty_status'], 'WITHHELD_DENOMINATOR')
            self.assertIn('LEAVE_DENOMINATOR_SIGN_CHANGE', estimate['reasons'])
            self.assertIn('DENOMINATOR_STATISTICALLY_UNRESOLVED', estimate['reasons'])
        for diff in row['agreement']['delete_one_differences']:
            self.assertAlmostEqual(diff, 0.)

    def test_roundoff_on_constant_ratios_preserves_each_leaf(self):
        # Each direct deletion is 3/2. The fourth reconstruction differs by
        # one ulp because of the order of floating-point divisions.
        row = self.comparison(self.sample([1] * 10, baryon_triggers=range(10, 20)))
        self.assertEqual(row['K_corrected']['delete_one'], [1.5] * 10)
        self.assertNotEqual(row['K_raw_over_C']['delete_one'][3], 1.5)
        for key in ('K_corrected', 'K_raw_over_C'):
            self.assertEqual(row[key]['standard_error'], 0.)
            self.assertEqual(row[key]['uncertainty_status'], 'AVAILABLE_ZERO_DISPERSION')

    def test_uncertain_trigger_exposure_applies_to_both_forms(self):
        row = self.comparison(self.sample([0] * 10, baryon_triggers=(1000,) + (1,) * 9))
        for key in ('K_corrected', 'K_raw_over_C'):
            self.assertAlmostEqual(row[key]['center'], 1.)
            self.assertIsNone(row[key]['standard_error'])
            self.assertIn('DENOMINATOR_STATISTICALLY_UNRESOLVED', row[key]['reasons'])

    def test_cancellation_is_distinct_from_no_observations(self):
        data = self.sample([0] * 10, balanced_pairs=1)
        row = self.comparison(data, -431)
        self.assertEqual(row['numerator_support_status'], 'POPULATED')
        self.assertEqual(row['denominator_support_status'], 'POPULATED')
        for name in ('K_raw', 'K_corrected', 'K_raw_over_C'):
            self.assertEqual(row[name]['standard_error'], 0)
            self.assertEqual(row[name]['uncertainty_status'], 'AVAILABLE_ZERO_DISPERSION')
        data = self.sample([1] * 10, baryon_pairs=0)
        row = self.comparison(data)
        self.assertEqual(row['numerator_support_status'], 'ZERO_SUPPORT')
        self.assertEqual(row['denominator_support_status'], 'POPULATED')
        for name in ('K_raw', 'K_corrected', 'K_raw_over_C'):
            self.assertEqual(row[name]['center'], 0)
            self.assertEqual(row[name]['delete_one'], [0] * 10)
            self.assertIsNone(row[name]['standard_error'])
            self.assertEqual(row[name]['jackknife_standard_error'], 0.)
            self.assertEqual(row[name]['uncertainty_status'], 'WITHHELD_ZERO_SUPPORT')

    def test_no_partners_cannot_establish_positive_epsilon(self):
        data = self.sample([0]*10, baryon_pairs=0)
        group = next(g for g in data['observables'] if g['class_id'] == 0 and g['trigger_pdg'] == 4122)
        correction = next(c for c in data['corrections'] if c['class_id'] == 0 and c['sector'] == 'charm')
        self.assertEqual(correction['numerator_support_status'], 'ZERO_SUPPORT')
        self.assertEqual(correction['denominator_support_status'], 'POPULATED')
        self.assertIsNone(correction['C']['standard_error'])
        epsilon = group['epsilon']
        self.assertEqual(epsilon['center'], 1.)
        self.assertEqual(epsilon['delete_one'], [1.] * 10)
        self.assertIsNone(epsilon['standard_error'])
        self.assertIsNone(epsilon['t9_statistic'])
        self.assertEqual(epsilon['test_positive_t9_alpha_0_05'], 'WITHHELD')
