"""Exercise projection selection, endpoint conventions, signed counts and normalization."""
import csv
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from array import array
from collections import Counter

from pipeline.reduce.balance import projections

try:
    import ROOT
except ImportError:
    ROOT = None


def fixture(path, extra_activity=False):
    def tree(name, schema, rows):
        t = ROOT.TTree(name, name)
        buffers = [array(code, [0]) for _, code, _ in schema]
        for (field, _, leaf), buffer in zip(schema, buffers):
            t.Branch(field, buffer, f'{field}/{leaf}')
        for row in rows:
            for buffer, value in zip(buffers, row):
                buffer[0] = value
            t.Fill()
        t.Write()

    sid = ('source_id', 'I', 'i')
    event = ('event_id', 'Q', 'l')
    tunes = range(2)
    # Each block has two events. The second one has a lone D0 trigger.
    with ROOT.TFile.Open(str(path), 'RECREATE'):
        tree('sources', [sid, ('tune','I','i'), ('events','Q','l')],
             [(i,i,20) for i in tunes])
        tree('source_blocks', [sid, ('assignment_id','I','i'), ('block','I','i')],
             [(i,1,0) for i in tunes])
        tree('event_ranges', [('first_id','Q','l'), ('count','Q','l'), sid],
             [(100*i,20,i) for i in tunes])
        fields = [event, ('weight','d','D'), ('a15_eta4','i','I'), ('a15_eta1','i','I')]
        events = [(100*i+j,1,5 if j<10 else 1,0) for i in tunes for j in range(20)]
        if extra_activity:
            fields += [('a15_all','i','I'), ('a15_custom','i','I')]
            events = [(*e, 7, 2) if e[2]==5 else (*e, 9, 0) for e in events]
            ROOT.TParameter('double')('a15_custom_eta_low', -3.).Write()
            ROOT.TParameter('double')('a15_custom_eta_high', 1.2).Write()
        tree('events', fields, events)
        particles = [(421,91,4,0,-math.pi/2), (-421,81,-4,7000,0),
                     (-4122,89,0,7001,0), (-421,90,0,0,0),
                     (-4122,81,4.1,0,0), (-413,81,0,0,0),
                     (-541,81,0,0,0), (5122,81,0,0,math.pi),
                     (521,81,0,.5,0), (521,81,0,1,0), (-521,81,0,1,0)]
        heavy = []
        for i in tunes:
            for j in range(20):
                event_particles = particles if j < 10 else particles[:1]
                if i == 1 and j < 10:
                    # Exercise every published channel with asymmetric, signed
                    # baryon populations, two beauty trigger signs and a nonzero
                    # conjugate reference meson count in each species ratio.
                    extra = [4122, -421, -521, -521, -5122, 5122]
                    for a in (4112, 4212, 4222, 4132, 4232, 4312, 4322,
                              5112, 5212, 5222, 5132, 5232, 5312, 5322):
                        extra.extend([-a, a, a])
                    if j == 0:
                        extra.append(-4132)
                    event_particles = event_particles + [(pdg,81,0,1,0) for pdg in extra]
                for index, (pdg, status, eta, pt, phi) in enumerate(event_particles):
                    heavy.append((100*i+j,index,pdg,status,1,1,eta,pt,phi,int(pdg != -413)))
        tree('heavy', [event, ('heavy_index','i','I'), ('pdg','i','I'), ('status','i','I'),
                       ('final','B','b'), ('open','B','b'), ('eta','d','D'),
                       ('pt','d','D'), ('phi','d','D'), ('selected','B','b')], heavy)


def row(rows, **criteria):
    matches = [r for r in rows if all(r[k] == v for k,v in criteria.items())]
    if len(matches) != 1:
        raise AssertionError(criteria)
    return matches[0]


@unittest.skipUnless(ROOT and shutil.which('root-config'), 'requires ROOT')
class RootProjections(unittest.TestCase):
    def test_scanner_and_reducer(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            analyzed = base/'analyzed'
            analyzed.mkdir()
            shard = analyzed/'toy.root'
            fixture(shard)
            tunes = ['Copper', 'new tune']
            manifest = base/'manifest.json'
            manifest.write_text(json.dumps(dict(block_rule='event_ordinal',
                expected_events_per_tune=20, tunes=tunes, files=[dict(path=shard.name,
                sha256=hashlib.sha256(shard.read_bytes()).hexdigest())])))
            scan = [sys.executable,'-m','pipeline.analyze.scan',str(analyzed)]
            options = ['--manifest', str(manifest),'--manifest-sha',
                       hashlib.sha256(manifest.read_bytes()).hexdigest()]
            counts, old_counts = base/'counts.tsv', base/'legacy.tsv'
            sidecar, output = base/'project.tsv', base/'project.json'
            run = dict(cwd=projections.ROOT, check=True, text=True, capture_output=True)
            receipt = json.loads(subprocess.run([*scan,str(counts),'--projections',str(sidecar),
                                                 *options], **run).stdout)
            subprocess.run([*scan,str(old_counts),*options], **run)
            self.assertEqual(old_counts.read_bytes(), counts.read_bytes())
            subprocess.run([str(projections.ROOT/'hadronization'), 'projections',
                            '--input',str(sidecar),'--sha256',receipt['projections_sha256'],
                            '--output',str(output)], **run)
            doc = json.loads(output.read_text())
            self.assertEqual(doc['events_per_tune'],20)
            self.assertEqual(list(doc['tunes']), tunes)
            r = doc['tunes'][tunes[0]]
            self.assertEqual(r['block_events'], [2]*10)
            self.assertEqual(row(r['multiplicity'],activity='a15_eta4',bin=5)['center'],.5)
            for a, axis, i in [(-421,'pt',109),(-421,'eta',0),(-4122,'pt',110),
                               (5122,'phi',99)]:
                s = row(r['spectra'],pdg=a,axis=axis,bin=i)
                self.assertEqual((s['center'],s['denominator']), (1,10))
            def angular(t,a,component,i):
                return row(r['correlations'],trigger=t,os_associate=a,
                           component=component,bin=i)
            c = angular(421,-421,'OS',0)
            self.assertAlmostEqual(c['center'], .5/(2*math.pi/100))
            self.assertEqual(c['denominator'],20)
            self.assertEqual(c['standard_error'],0)
            self.assertEqual(c['delete_one'],[c['center']]*10)
            # Two B+ triggers pair with each other and the B-, exactly cancelling.
            net = next(c for c in r['correlations'] if c['trigger']==521 and
                       c['os_associate']==-521 and c['component']=='OS_MINUS_SS' and
                       c['support_count'])
            self.assertEqual((net['center'],net['support_status']), (0,'CANCELLED'))
            # Lambda_b has opposite beauty to positive B mesons.
            self.assertEqual(sum(c['numerator'] for c in r['correlations']
                if c['trigger']==5122 and c['os_associate']==521 and c['component']=='OS'),20)
            self.assertEqual(row(r['baryon_meson'],class_id=0,trigger=421,os_baryon=-4122)['center'],1)
            # P8 uses just D0bar, while the original summed meson includes D*.
            # Bc belongs only to the historical beauty sector.
            btm = row(r['summed_baryon_meson'],trigger=421,quantity='baryon_to_meson')
            self.assertEqual((btm['numerator'], btm['denominator'], btm['center']), (10,20,.5))
            self.assertIsNone(row(r['baryon_meson'],class_id=0,trigger=521,os_baryon=5122)['center'])
            diff = row(r['summed_baryon_meson'],trigger=421,quantity='meson_minus_baryon')
            self.assertEqual((diff['numerator'], diff['denominator'], diff['center']), (10,20,.5))
            fixed = base/'fixed.json'
            cuts = list(range(10))
            projections.main(['--input',str(sidecar),'--sha256',receipt['projections_sha256'],
                '--output',str(fixed),'--fixed-nch', *map(str,cuts)])
            common = json.loads(fixed.read_text())
            self.assertEqual(common['fixed_nch'],cuts)
            self.assertTrue(any('CLASS_BOUNDARY_UNRESOLVED' in f for f in r['boundary_reasons']))
            r = common['tunes'][tunes[0]]
            self.assertEqual(r['boundary_reasons'], [[]]*12)
            self.assertEqual(r['thresholds'],[cuts[::-1]]*11)
            self.assertEqual(row(r['baryon_meson'],trigger=421,class_id=6,os_baryon=-4122)['center'],1)
            self.assertIsNone(row(r['baryon_meson'],trigger=421,class_id=1,os_baryon=-4122)['center'])
            with counts.open() as stream:
                rows = [r for r in csv.DictReader(stream, delimiter='\t')
                        if r['tune']==tunes[1] and r['profile']=='0' and int(r['associate'])]
            for document in (common, doc):
                tune = document['tunes'][tunes[1]]
                self.check_channel_parity(tune, rows)

    def check_channel_parity(self, tune, counts):
        # Explicit signed reference registry independent of scanner and reducer.
        channels = set()
        for t, ref in ((421,-421), (4122,-421), (521,-521), (5122,521)):
            species = ([4122,4112,4212,4222,4132,4232,4312,4322] if t in (421,4122)
                       else [5122,5112,5212,5222,5132,5232,5312,5322])
            channels.update((t, a if t==521 else -a, ref) for a in species)
        expected = Counter()
        for d, thresholds in enumerate(tune['thresholds']):
            for r in counts:
                if int(r['block']) == d:
                    continue
                cls = 1 + sum(int(r['nch']) <= edge for edge in thresholds)
                for c in (0,cls):
                    expected[d,c,int(r['trigger']),int(r['associate'])] += int(r['count'])
        rows = tune['baryon_meson']
        self.assertEqual(len(rows),32*12)
        self.assertEqual({(r['class_id'],r['trigger'],r['os_baryon'],r['os_meson']) for r in rows},
                         {(c,*p) for c in range(12) for p in channels})
        for r in rows:
            c,t,a,m = (r[key] for key in ('class_id','trigger','os_baryon','os_meson'))
            values = []
            for d in range(11):
                n = expected[d,c,t,a] - expected[d,c,t,-a]
                den = expected[d,c,t,m] - expected[d,c,t,-m]
                if d == 0:
                    self.assertEqual((r['numerator'],r['denominator']), (n,den))
                values.append(n/den if den else None)
            self.assertEqual([r['center'],*r['delete_one']], values)


class ProjectionAdmission(unittest.TestCase):
    def test_absent_support_and_signed_cancellation(self):
        empty = projections.complements([0]*10)
        den = projections.complements([100]*10)
        absent = projections.estimate(empty, den, 0, [])
        self.assertEqual((absent['support_status'], absent['center'], absent['delete_one']),
                         ('ABSENT', 0, [0]*10))
        self.assertEqual((absent['uncertainty_status'], absent['reasons']),
                         ('WITHHELD_ZERO_SUPPORT', ['ZERO_SUPPORT']))
        self.assertIsNone(absent['standard_error'])
        self.assertIsNone(absent['variance'])
        self.assertEqual((absent['jackknife_standard_error'], absent['jackknife_variance']), (0, 0))

        # Equal nonzero OS and SS totals can cancel in every block or only when pooled.
        cancelled = projections.estimate(empty, den, 20, [])
        self.assertEqual((cancelled['support_status'], cancelled['uncertainty_status']),
                         ('CANCELLED', 'AVAILABLE_ZERO_DISPERSION'))
        signed = projections.estimate(projections.complements([1, -1]*5), den, 10, [])
        self.assertEqual(signed['support_status'], 'CANCELLED')
        self.assertGreater(signed['standard_error'], 0)

        undefined = projections.estimate(empty, empty, 0, [])
        self.assertEqual((undefined['center'], undefined['center_status'], undefined['uncertainty_status']),
                         (None, 'POOLED_DENOMINATOR_ZERO', 'WITHHELD_DENOMINATOR'))
        unequal = projections.estimate(empty, den, 0, ['UNEQUAL_OR_EMPTY_BLOCKS'])
        self.assertIsNone(unequal['standard_error'])
        self.assertEqual(unequal['reasons'], ['UNEQUAL_OR_EMPTY_BLOCKS'])
        self.assertNotIn('jackknife_standard_error', unequal)

    def test_paired_uncertainty(self):
        # The joint ratio has zero fluctuation for proportional block totals.
        v = projections.complements(range(1,11))
        e = projections.estimate([2*n for n in v], v, 110, [])
        self.assertEqual((e['center'],e['standard_error']), (2,0))
        # Unequal numerator contributions with fixed denominator have nonzero SE.
        e = projections.estimate(v, projections.complements([1]*10), 55, [])
        self.assertAlmostEqual(e['standard_error'], math.sqrt(82.5/90))
        e = projections.estimate(v, projections.complements([1]*10), 55, ['UNEQUAL_OR_EMPTY_BLOCKS'])
        self.assertEqual(e['center'],5.5)
        self.assertIsNone(e['standard_error'])

    def test_bad_cell_or_exposure(self):
        r = ['t','1','eta1','0','0','0','1']
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            projections.read_cells([r,r])
        with self.assertRaisesRegex(ValueError, 'invalid projection cell'):
            projections.read_cells([['t','1','ss','521','-421','0','1']])
        with self.assertRaisesRegex(ValueError, 'invalid projection cell'):
            projections.read_cells([r[:-1]+[str(2**64)]])
        with self.assertRaisesRegex(ValueError, 'exposure'):
            projections.reduce_tune(projections.read_cells([r]))
