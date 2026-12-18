import csv
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from pipeline.reduce.balance import catalog as s

ROOT=Path(__file__).resolve().parents[1]

class MixedInput(unittest.TestCase):
 def make(self,p):
  species=s.mixed_species(ROOT/'config/heavy-catalog.json'); counts={}
  with p.open('w',newline='') as f:
   w=csv.writer(f,lineterminator='\n');w.writerow(s.HEADER)
   for tune in s.TUNES:
    for block in range(1,11):
     for cls in range(12):
      for trigger in (421,4122):
       counts[tune,block,cls,trigger]=123
       for pdg in species:w.writerow([tune,block,cls,trigger,pdg,1,2,123])
  return counts
 def test_domain_and_fail_closed(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'mixed.csv';counts=self.make(p);raw=p.read_bytes();pin=hashlib.sha256(raw).hexdigest()
   with patch.object(s,'PIN',pin):
    self.assertEqual(len(s.read_mixed(p,pin,ROOT/'config/heavy-catalog.json',counts)),13680)
    changed=dict(counts);changed['MONASH',1,0,421]=124
    with self.assertRaisesRegex(ValueError,'trigger count'):s.read_mixed(p,pin,ROOT/'config/heavy-catalog.json',changed)
    with self.assertRaisesRegex(ValueError,'pin'):s.read_mixed(p,'0'*64,ROOT/'config/heavy-catalog.json',counts)
    p.write_bytes(raw+b'x')
    with self.assertRaisesRegex(ValueError,'pin'):s.read_mixed(p,pin,ROOT/'config/heavy-catalog.json',counts)

 def test_missing_and_duplicate_rows_after_independent_repin(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'mixed.csv';counts=self.make(p);lines=p.read_bytes().splitlines(keepends=True)
   for payload in (b''.join(lines[:-1]),b''.join(lines+[lines[-1]])):
    p.write_bytes(payload);pin=hashlib.sha256(payload).hexdigest()
    with patch.object(s,'PIN',pin),self.assertRaises(ValueError):
     s.read_mixed(p,pin,ROOT/'config/heavy-catalog.json',counts)

 def test_wrong_sign_or_trigger_refused_after_repin(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'mixed.csv';counts=self.make(p);lines=p.read_text().splitlines();fields=lines[1].split(',')
   for index,value in ((3,'521'),(4,str(-int(fields[4])))):
    changed=fields.copy();changed[index]=value;payload=('\n'.join([lines[0],','.join(changed),*lines[2:]])+'\n').encode();p.write_bytes(payload);pin=hashlib.sha256(payload).hexdigest()
    with patch.object(s,'PIN',pin),self.assertRaisesRegex(ValueError,'domain'):
     s.read_mixed(p,pin,ROOT/'config/heavy-catalog.json',counts)
