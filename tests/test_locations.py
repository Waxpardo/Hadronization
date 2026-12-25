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
  with patch.dict(os.environ,{},clear=True),patch.object(locations,'METADATA_ANCHORS',self.anchors),patch('pipeline.results.SavedResults'),patch.object(locations,'_verify_execution_attestations',return_value={'attestations':6}):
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

 def test_published_shards_authenticate_parent_and_inventory(self):
  from pipeline.analyze import scan
  parent='data/bulk-storage.json'
  inventory='data/analyzed-inventory.json'
  for name in (parent,inventory):
   (self.root/name).write_bytes((locations.ROOT/name).read_bytes())
  with patch.object(scan,'ROOT',self.root):
   records=scan.published_shards()
   self.assertEqual([s['ordinal'] for s in records],list(range(323)))
   records.pop(1)
   self.write(self.root/inventory,dict(files=records))
   with self.assertRaisesRegex(ValueError,'analyzed-inventory'):
    scan.published_shards()
   contract=locations.read_json(self.root/parent)
   contract['inventory_pins'][inventory]=locations._sha(self.root/inventory)
   self.write(self.root/parent,contract)
   with self.assertRaisesRegex(ValueError,'bulk-storage'):
    scan.published_shards()
   with patch.dict(locations.METADATA_ANCHORS,{parent:locations._sha(self.root/parent)}):
    with self.assertRaisesRegex(ValueError,'Shard coverage'):
     scan.published_shards()

 def test_configured_results_pin_and_write_guard(self):
  from pipeline import results
  from test_release import minimal_package
  package=self.root/'results';pin=minimal_package(package)
  with patch.dict(os.environ,{},clear=True),patch.object(results,'ROOT',self.root),patch.object(results,'PUBLISHED_SHA256',pin):
   saved=results.SavedResults('published');self.assertEqual(saved.directory,package);self.assertEqual(saved.verify_bytes(),2)
   with self.assertRaisesRegex(ValueError,'inside protected'):saved.guard_write_destinations(package/'nested/output')
   self.assertFalse((package/'nested').exists())

 def test_explicit_missing_and_dangling_registry_refused(self):
  with patch.dict(os.environ,{'HADRONIZATION_LOCATIONS':str(self.root/'missing.json')},clear=True):
   with self.assertRaisesRegex(ValueError,'explicit locations registry is missing'):locations.registry(self.root)
  link=self.root/'dangling';link.symlink_to(self.root/'missing.json')
  with patch.dict(os.environ,{'HADRONIZATION_LOCATIONS':str(link)},clear=True):
   with self.assertRaisesRegex(ValueError,'regular file'):locations.registry(self.root)
 def test_attestation_and_parent_loss_or_change_refused(self):
  roles=('collection_index','expected_sources','site_work','collector_closure','merge_receipt','merge_verification')
  records=[]
  for role in roles:
   path=self.root/(role+'.json');path.write_text('{}\n');records.append({'role':role,'locator':str(path),'sha256':locations._sha(path)})
  parent=self.root/'parent.json';parent.write_text('{"parent":true}\n')
  receipt=self.root/'merge_receipt.json';receipt.write_text(json.dumps({'parent_index_path':str(parent),'parent_index_sha256':locations._sha(parent),'merged_index_sha256':records[0]['sha256']}));records[4]['sha256']=locations._sha(receipt)
  manifest=self.root/'package.json';manifest.write_text(json.dumps({'execution_attestation':records}))
  class Saved:
   def file(self,name):return manifest
  self.assertEqual(locations._verify_execution_attestations(Saved())['attestations'],6)
  for path in [*(Path(x['locator']) for x in records),parent]:
   old=path.read_bytes();path.write_bytes(old+b'x')
   with self.assertRaisesRegex(ValueError,'missing or changed'):locations._verify_execution_attestations(Saved())
   path.unlink()
   with self.assertRaisesRegex(ValueError,'missing or changed'):locations._verify_execution_attestations(Saved())
   path.write_bytes(old)
  self.assertEqual(locations._verify_execution_attestations(Saved())['attestations'],6)
