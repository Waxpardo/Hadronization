"""Location identities and small synthetic input inventory controls."""
import hashlib,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from pipeline import locations

class Locations(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name).resolve();self.addCleanup(self.tmp.cleanup)
  for n in ('config','data/merged','raw/TUNE','analyzed','query/shard-0000/attempt-00/workspace','merged','results'):(self.root/n).mkdir(parents=True,exist_ok=True)
  self.local=self.root/'config/locations.local.json';self.reg={'schema':locations.SCHEMA,'locations':{'raw':'raw','analyzed':'analyzed','query_bulk':'query','merged':'merged','results':'results'}};self.write(self.local,self.reg)
 def write(self,path,value):path.write_text(json.dumps(value,sort_keys=True)+'\n')
 def fact(self,path,data):
  path.write_bytes(data);return {'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
 def fixture(self):
  r=self.root;raw=self.fact(r/'raw/TUNE/a.root',b'raw');ar=self.fact(r/'analyzed/a.root',b'analysis');aj=self.fact(r/'analyzed/a.json',b'{}');q=r/'query/shard-0000/attempt-00/workspace';qr=self.fact(q/'query.root',b'query');self.write(q/'manifest.json',{'artifacts':[dict(qr,path='query.root')]});qm={'bytes':(q/'manifest.json').stat().st_size,'sha256':locations._sha(q/'manifest.json'),'path':'/data/alice/ipardoza/hf/project/phasea-all-origin-production-20261003/bulk/shard-0000/attempt-00/workspace/manifest.json'};mr=self.fact(r/'merged/a.root',b'merged')
  (r/'data/raw_manifest.jsonl').write_text(json.dumps({'raw_storage_key':'TUNE/a.root','bytes':raw['bytes'],'raw_sha256':raw['sha256']})+'\n');self.write(r/'data/analyzed-inventory.json',{'files':[{'root':dict(ar,name='a.root'),'receipt':dict(aj,name='a.json')}]});self.write(r/'data/merged/index.json',{'shards':[{'ordinal':0,'workspace_manifest':qm}],'partitions':[{'root':dict(mr,path='/irrelevant/a.root')}]});pins={n:locations._sha(r/n) for n in ('data/raw_manifest.jsonl','data/analyzed-inventory.json','data/merged/index.json')};self.write(r/'data/bulk-storage.json',{'inventory_pins':pins,'planes':{'raw':{'root_files':1},'analyzed':{'root_files':1},'query':{'root_files':1},'merged':{'root_files':1}}});self.anchors={'data/bulk-storage.json':locations._sha(r/'data/bulk-storage.json')}
 def test_default_and_explicit_locations(self):
  with patch.dict(os.environ,{},clear=True):
   self.assertEqual(locations.location('raw',self.root),self.root/'raw');self.local.rename(self.root/'saved-config.json');self.assertEqual(locations.location('results',self.root),self.root/'data/results')
 def test_registry_rejects_bad_schema_and_duplicate_keys(self):
  with patch.dict(os.environ,{},clear=True):
   self.local.write_text('{"schema":"hadronization_locations_v1","locations":{"raw":"a","raw":"b"}}');
   with self.assertRaisesRegex(ValueError,'duplicate'):locations.registry(self.root)
   self.write(self.local,{'schema':'wrong','locations':{}})
   with self.assertRaisesRegex(ValueError,'schema'):locations.registry(self.root)
 def test_input_scope_and_hash_refusals(self):
  self.fixture()
  with patch.dict(os.environ,{},clear=True),patch.object(locations,'METADATA_ANCHORS',self.anchors):
   x=locations._verify_inputs(self.root,False);self.assertEqual(x['scope'],'presence_size_and_query_manifest_hashes');self.assertEqual(x['counts']['raw'],1);self.assertFalse(x['bulk_root_hashes_verified']);self.assertTrue(locations._verify_inputs(self.root,True)['bulk_root_hashes_verified'])
   (self.root/'raw/TUNE/a.root').write_bytes(b'bad')
   self.assertFalse(locations._verify_inputs(self.root,False)['bulk_root_hashes_verified'])
   with self.assertRaisesRegex(ValueError,'checksum differs'):locations._verify_inputs(self.root,True)
   (self.root/'raw/TUNE/a.root').rename(self.root/'raw/TUNE/preserved.root')
   with self.assertRaisesRegex(ValueError,'missing or wrong-size'):locations._verify_inputs(self.root,False)
 def test_metadata_pin_and_path_refusals(self):
  self.fixture()
  with patch.dict(os.environ,{},clear=True),patch.object(locations,'METADATA_ANCHORS',self.anchors):
   (self.root/'data/merged/index.json').write_text('{}\n')
   with self.assertRaisesRegex(ValueError,'retained metadata differs'):locations._metadata(self.root)
   for name in ('../escape','/absolute','x/../y'):
    with self.assertRaises(ValueError):locations._safe_relative(name)

 def test_configured_results_pin_and_write_guard(self):
  from pipeline import results
  package=self.root/'results';self.write(package/'manifest.json',{'schema':results.PACKAGE_SCHEMA,'state':'EXACT_PORTABLE_FILESET','files':{}});pin=locations._sha(package/'manifest.json')
  with patch.dict(os.environ,{},clear=True),patch.object(results,'ROOT',self.root),patch.object(results,'PUBLISHED_SHA256',pin):
   saved=results.SavedResults('published');self.assertEqual(saved.directory,package);self.assertEqual(saved.verify_bytes(),0)
   with self.assertRaisesRegex(ValueError,'inside protected'):saved.guard_write_destinations(package/'nested/output')
   self.assertEqual(list(package.iterdir()),[package/'manifest.json'])
