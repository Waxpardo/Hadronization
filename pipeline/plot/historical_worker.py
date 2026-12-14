"""Isolated original-source verifier, with the reviewed identity-only row scan."""
import ast,hashlib,inspect,json,subprocess,sys,tempfile
from pathlib import Path

HERE=Path(__file__).resolve().parent
INDEX_SHA='40118eb5ee81350fab03ee5dfecc00e2e258cf28ce76f81de43914421e43fc03'
FIGURE_SHA='16bb3b2162e12b50f37b0d02d51c8508945400e3a412f157fe7a572d24ab6108'

def sha(path):
 h=hashlib.sha256()
 with Path(path).open('rb') as f:
  for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
 return h.hexdigest()

def require(ok,message):
 if not ok:raise ValueError(message)

def source_pins(source):
 idx=HERE/'historical-source-index.json';require(sha(idx)==INDEX_SHA,'source index differs');data=json.loads(idx.read_bytes());paths=data['paths'];require(len(paths)==71 and data['commit']=='33d4e973fd3e0667199bb9a173a438a85efa52b8','source domain differs')
 entries=list(source.rglob('*'));require(not any(p.is_symlink() for p in entries),'historical source contains a symlink')
 actual={p.relative_to(source).as_posix() for p in entries if p.is_file()}
 expected_dirs={parent.as_posix() for name in paths for parent in Path(name).parents if parent.as_posix()!='.'}
 actual_dirs={p.relative_to(source).as_posix() for p in entries if p.is_dir()}
 require(actual==set(paths) and actual_dirs==expected_dirs and all(p.is_file() or p.is_dir() for p in entries),'historical source inventory differs')
 for name,record in paths.items():
  p=source/name;require(not p.is_symlink() and p.is_file() and p.stat().st_size==record['bytes'] and sha(p)==record['sha256'],'historical dependency differs: '+name)

def identity_domain(m,all_heavy_schema):
 require(m['schema']==all_heavy_schema,'unsupported family format')
 species=m['signed_fine_species'];groups=m['groups'];dest=[g['destination_pdg'] for g in groups]
 require(bool(species) and all(type(i)==int and -2**31<=i<2**31 for i in species+dest) and len(set(species))==len(species) and len(set(dest))==len(dest) and set(species)==set(dest) and all(g['members']==[g['destination_pdg']] for g in groups) and len(species)==m['fine_species_count'] and len(dest)==m['family_destination_count'],'not an exact singleton identity domain')
 return species

def wired(source,checker,work,binding):
 source_pins(source);sys.path.insert(0,str(source))
 from pipeline.reduce import baryon_meson_comparison as bm, family_products as hist
 from pipeline.plot import run as plot
 import ROOT
 ROOT.gROOT.SetBatch(True)
 require(Path(hist.__file__).resolve()==source/'pipeline/reduce/family_products.py' and Path(bm.__file__).resolve()==source/'pipeline/reduce/baryon_meson_comparison.py' and Path(plot.__file__).resolve()==source/'pipeline/plot/run.py','historical module origins differ')
 text=Path(hist.__file__).read_text();header=text[text.index('def verify_products('):text.index('    if all_heavy:\n        return _verify_all_heavy_stream')];meta=text[text.index('def _verify_all_heavy_stream('):text.index('def verify_products(')]
 tree=ast.parse(meta);rows=[n for n in ast.walk(tree) if isinstance(n,ast.For) and isinstance(n.iter,ast.Name) and n.iter.id=='tree'];require(len(rows)==3,'historical metadata seam differs')
 lines=meta.splitlines(keepends=True)
 for node in sorted(rows,key=lambda x:-x.lineno):lines[node.lineno-1:node.end_lineno]=[' '*node.col_offset+'pass  # exact rows checked by native identity scan\n']
 meta=''.join(lines).replace('if not file or file.IsZombie():','if not file or file.IsZombie() or file.TestBit(ROOT.TFile.kRecovered):')
 pre=header.replace('def verify_products(','def admitted_manifest(')+'    return manifest\n'+meta.replace('def _verify_all_heavy_stream(','def admitted_metadata(')
 env=dict(vars(hist));exec(compile(pre,'<historical metadata gates>','exec'),env)
 def checked(path,pin):
  m=env['admitted_manifest'](path,pin);species=identity_domain(m,hist.ALL_HEAVY_SCHEMA)
  env['admitted_metadata'](path,m);facts=m['files'];sizes=[facts['paper-fine.root']['rows'],facts['families.root']['rows'],facts['shared.root']['activity_rows'],facts['shared.root']['trigger_rows']]
  require(all(type(n)==int and 0<=n<2**63 for n in sizes),'invalid row count')
  with tempfile.NamedTemporaryFile(mode='w',dir=work) as domain:
   domain.write('\n'.join(str(i) for i in species)+'\n');domain.flush();p=subprocess.run([str(checker),str(path),domain.name,*map(str,sizes)],capture_output=True,text=True,timeout=900)
  require(p.returncode==0 and not p.stderr.strip(),'native identity checker refused: '+p.stderr[-1500:]);return json.loads(p.stdout)
 def admitted(path,manifest_pin):
  source_pins(source);require(binding['manifest_pin']==manifest_pin==sha(path/'manifest.json'),'family manifest differs from bound input');counts=checked(path,manifest_pin);require(counts==binding['expected_counts'],'streamed counts differ from external receipt');raw=(path/'manifest.json').read_bytes();require(hashlib.sha256(raw).hexdigest()==manifest_pin,'family manifest changed after conservation');value=json.loads(raw)
  evidence={'schema':'saved_figure_identity_stream_v1','manifest_pin':manifest_pin,'member_hashes':{k:v['sha256'] for k,v in value['files'].items()},'observed':counts}
  with (work/'conservation.json').open('x') as out:json.dump(evidence,out,sort_keys=True,allow_nan=False);out.write('\n')
  return value
 def refunc(fn,bindings,old=None,new=None):
  original=inspect.getsource(fn);code=original
  if old is not None:require(original.count(old)==1,'historical source seam differs');code=original.replace(old,new)
  namespace=dict(fn.__globals__,**bindings);exec(compile(code,'<saved_figure_identity_stream_v1/'+fn.__name__+'>','exec'),namespace)
  return namespace[fn.__name__],{'original_sha256':hashlib.sha256(original.encode()).hexdigest(),'executed_sha256':hashlib.sha256(code.encode()).hexdigest(),'bound_names':sorted(bindings)}
 derive,a=refunc(bm.derive,{'admitted':admitted},'family_products.verify_products(products, manifest_sha)','admitted(products, manifest_sha)')
 verify,b=refunc(bm.verify,{'derive':derive})
 add,c=refunc(plot.add_baryon_meson_comparison,{'verify_companion':verify},'comparison_api.verify(value, payload','verify_companion(value, payload')
 cold,d=refunc(plot.verify_render_cold,{'add_baryon_meson_comparison':add})
 changes={'derive':a,'verify':b,'companion':c,'cold':d}
 expected={'derive':('fe5ba9964a5956149fd203ebcede8eb57e5cfce91c619d39e727d870d19d493d','c60b6402499ba4e4a0d41d35945adf7bcf7809a67da98fe30543a113b6871d8f'),'verify':('f95d75eef1175c833de2801d240e21e6d01cd05f9382f56f8135db4c1e5cb8d1','f95d75eef1175c833de2801d240e21e6d01cd05f9382f56f8135db4c1e5cb8d1'),'companion':('0f06e22752877c0d1dd7e328f7ac116e60b755ba8059da79aaed98c2badf0537','e1db7c126622a8564e3175a848145bb13db3aa10a753615a36e798dfeb6b4543'),'cold':('23f4ca912a7f240ee7cfaf8d9e60f8f70019881d697d5985262dc90078726552','23f4ca912a7f240ee7cfaf8d9e60f8f70019881d697d5985262dc90078726552')}
 require(all((changes[k]['original_sha256'],changes[k]['executed_sha256'])==value for k,value in expected.items()),'reviewed historical function bindings differ')
 return bm,plot,derive,cold,changes

def main(spec):
 require(spec.get('schema')=='historical_identity_stream_request_v1' and spec.get('recipe')=='saved_figure_identity_stream_v1' and spec.get('source_index_sha256')==INDEX_SHA and spec.get('source_commit')=='33d4e973fd3e0667199bb9a173a438a85efa52b8','historical request differs')
 source=Path(spec['source']);checker=Path(spec['checker']);work=Path(spec['work']);binding={'manifest_pin':spec['family_sha256'],'expected_counts':spec['expected_counts']}
 bm,plot,derive,cold,changes=wired(source,checker,work,binding);args=plot.parser().parse_args(spec['argv']);require(args.command=='verify-render-cold' and args.expected_manifest_sha256==FIGURE_SHA and args.work_dir==work/'render','historical command differs')
 cold(args);source_pins(source)
 attest=list((work/'render/verifier-attestations').glob('*.json'));require(len(attest)==1,'historical inner attestation differs');inner=json.loads(attest[0].read_bytes());require(inner['render_manifest_sha256']==FIGURE_SHA,'original render receipt differs')
 result={'schema':'historical_identity_stream_result_v1','figure_manifest_sha256':FIGURE_SHA,'counts':json.loads((work/'conservation.json').read_bytes())['observed'],'conservation_sha256':sha(work/'conservation.json'),'original_renderer_sha256':inner['render_binary_sha256'],'verifier_binary_sha256':inner['verifier_binary_sha256'],'verifier_build_id':inner['verifier_build_id'],'inner_attestation_sha256':sha(attest[0]),'function_bindings':changes}
 with (work/'worker-result.json').open('x') as out:json.dump(result,out,sort_keys=True,indent=2,allow_nan=False);out.write('\n')
if __name__=='__main__':
 require(len(sys.argv)==3 and sha(sys.argv[1])==sys.argv[2],'historical request pin differs')
 main(json.loads(Path(sys.argv[1]).read_bytes()))
 require(sha(sys.argv[1])==sys.argv[2],'historical request changed')
