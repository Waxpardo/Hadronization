"""Verify shipped figures using their pinned historical authority and identity stream."""
import argparse,hashlib,json,os,shlex,shutil,subprocess,sys,tarfile
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from pipeline.dataset import ROOT,artifact_path,sha
from pipeline.locations import location
from pipeline.results import ACCEPTED_SHA256,PUBLISHED_SHA256,open_results
from pipeline.plot.run import reject_symlink_components,runtime_module

COMMIT='33d4e973fd3e0667199bb9a173a438a85efa52b8'
INDEX_SHA='40118eb5ee81350fab03ee5dfecc00e2e258cf28ce76f81de43914421e43fc03'
BUNDLE_SHA='5fe8f59c436b4675dcc04e60f0911ceab520ccf7f2fa1353ca36ecbd84d440f3'
FIGURE_SHA='16bb3b2162e12b50f37b0d02d51c8508945400e3a412f157fe7a572d24ab6108'
ROOT_SHA='f70cb537abce0ba0646320d266ae946b95e33fa4e4dd59e49f7f33b0c78af4f4'
VALUE_SHA='fdc681d5cec7ddc8e4728eafa4b07caaa0b9bd8c9d4c2bf1f38ba0fe87b00271'
FAMILY_SHA='e3794ee1cac79592c2ea339216b8ccd1854196fcc3dc525649c28799430dbb64'
TRIGGER_SHA='f25d964055851bc2c3c28a269975d7bb81e4155a4c7410b29603779110d8483c'
BARYON_SHA='b27349b4b55189f69b0e2d00ef0e5dd226314041c0d8a990d596ea8ba4141468'
COUNTS={'pair_rows_each':14749702,'activity_rows':9667,'trigger_rows':33225,'declared_species':202,'observed_species':135}
RECIPE='saved_figure_identity_stream_v1'

def index():
 p=Path(__file__).with_name('historical-source-index.json')
 if sha(p)!=INDEX_SHA:raise ValueError('historical source index differs')
 x=json.loads(p.read_bytes());paths=x['paths']
 if x.get('commit')!=COMMIT or len(paths)!=71:raise ValueError('historical source domain differs')
 for name,rec in paths.items():
  q=Path(name)
  if q.is_absolute() or '..' in q.parts or not q.parts or not isinstance(rec,dict):raise ValueError('unsafe historical source path')
 return paths

def material(source,bundle,paths):
 values={}
 if bundle:
  if source.is_symlink() or not source.is_file() or sha(source)!=BUNDLE_SHA:raise ValueError('historical bundle missing or wrong immutable pin')
  with tarfile.open(source,'r:gz') as tar:
   members=tar.getmembers();names=[x.name for x in members]
   if len(names)!=len(set(names)) or set(names)!=set(paths) or any(not x.isfile() for x in members):raise ValueError('historical bundle inventory differs')
   for item in members:
    rec=paths[item.name]
    if item.size!=rec['bytes']:raise ValueError('historical bundle member size differs')
    values[item.name]=tar.extractfile(item).read()
 else:
  if source.is_symlink() or not source.is_dir():raise ValueError('local immutable Git repository unavailable; supply --historical-bundle')
  for name in paths:
   p=subprocess.run(['git','--no-optional-locks','-C',str(source),'show',COMMIT+':'+name],capture_output=True,check=False)
   if p.returncode:raise ValueError('approved local Git object unavailable; supply --historical-bundle')
   values[name]=p.stdout
 for name,data in values.items():
  if len(data)!=paths[name]['bytes'] or hashlib.sha256(data).hexdigest()!=paths[name]['sha256']:raise ValueError('historical dependency differs: '+name)
 return values

# The immutable recipe binds both code text and its replacement names.
APPROVED_BINDINGS={
 'derive':{'original_sha256':'fe5ba9964a5956149fd203ebcede8eb57e5cfce91c619d39e727d870d19d493d','executed_sha256':'c60b6402499ba4e4a0d41d35945adf7bcf7809a67da98fe30543a113b6871d8f','bound_names':['admitted']},
 'verify':{'original_sha256':'f95d75eef1175c833de2801d240e21e6d01cd05f9382f56f8135db4c1e5cb8d1','executed_sha256':'f95d75eef1175c833de2801d240e21e6d01cd05f9382f56f8135db4c1e5cb8d1','bound_names':['derive']},
 'companion':{'original_sha256':'0f06e22752877c0d1dd7e328f7ac116e60b755ba8059da79aaed98c2badf0537','executed_sha256':'e1db7c126622a8564e3175a848145bb13db3aa10a753615a36e798dfeb6b4543','bound_names':['verify_companion']},
 'cold':{'original_sha256':'23f4ca912a7f240ee7cfaf8d9e60f8f70019881d697d5985262dc90078726552','executed_sha256':'23f4ca912a7f240ee7cfaf8d9e60f8f70019881d697d5985262dc90078726552','bound_names':['add_baryon_meson_comparison']}}

def completion(work,spec,request_pin,figure,family):
 def require(ok,message):
  if not ok:raise ValueError('historical completion: '+message)
 def owned(path):
  require(path.is_relative_to(work) and path.is_file(),'missing owned evidence')
  for parent in (path,*path.parents):
   if parent==work:break
   require(not parent.is_symlink(),'symlink in owned evidence')
  require(not work.is_symlink() and path.resolve().is_relative_to(work.resolve()),'evidence path escapes work')
  return path
 def one(directory,pattern):
  require(directory.is_dir() and not directory.is_symlink(),'missing owned evidence directory')
  items=list(directory.glob(pattern));require(len(items)==1,'missing or ambiguous owned evidence');return owned(items[0])
 request=owned(work/'request.json');require(sha(request)==request_pin and json.loads(request.read_bytes())==spec,'request differs')
 require(spec.get('schema')=='historical_identity_stream_request_v1' and spec.get('recipe')==RECIPE and spec.get('source_commit')==COMMIT and spec.get('source_index_sha256')==INDEX_SHA and spec.get('family_sha256')==FAMILY_SHA and spec.get('expected_counts')==COUNTS,'request authority differs')
 require(spec.get('source')==str(work/'source') and spec.get('checker')==str(work/'conserve') and spec.get('work')==str(work),'request paths differ')
 paths=index();src=work/'source';require(src.is_dir() and not src.is_symlink(),'source absent');entries=list(src.rglob('*'));require(not any(p.is_symlink() for p in entries),'source alias');require({p.relative_to(src).as_posix() for p in entries if p.is_file()}==set(paths) and {p.relative_to(src).as_posix() for p in entries if p.is_dir()}=={q.as_posix() for name in paths for q in Path(name).parents if q.as_posix()!='.'} and all(p.is_file() or p.is_dir() for p in entries),'source inventory differs')
 for name,record in paths.items():
  p=owned(src/name);require(p.stat().st_size==record['bytes'] and sha(p)==record['sha256'],'source member differs')
 con=owned(work/'conservation.json');att=one(work/'render/verifier-attestations','*.json');build=one(work/'render/bin','*.build.json');binary=owned(build.with_suffix('').with_suffix(''));inner=owned(work/'worker-result.json')
 v=json.loads(inner.read_bytes());c=json.loads(con.read_bytes());a=json.loads(att.read_bytes());b=json.loads(build.read_bytes());fm=json.loads(figure.read_bytes());fam=json.loads(family.read_bytes())
 keys={'schema','figure_manifest_sha256','counts','conservation_sha256','original_renderer_sha256','verifier_binary_sha256','verifier_build_id','inner_attestation_sha256','function_bindings'}
 require(set(v)==keys and v['schema']=='historical_identity_stream_result_v1' and v['figure_manifest_sha256']==FIGURE_SHA and v['counts']==COUNTS and v['function_bindings']==APPROVED_BINDINGS,'worker result or bindings differ')
 require(sha(figure)==FIGURE_SHA and sha(family)==FAMILY_SHA,'manifest pin differs')
 require(c=={'schema':RECIPE,'manifest_pin':FAMILY_SHA,'member_hashes':{k:x['sha256'] for k,x in fam['files'].items()},'observed':COUNTS} and v['conservation_sha256']==sha(con),'conservation differs')
 original=fm['renderer_build'];require(a.get('schema')=='hadronization_plot_verifier_attestation_v1' and a.get('render_manifest_sha256')==FIGURE_SHA and a.get('verified_fileset')==fm['filesystem_set'],'original attestation differs')
 require(b.get('schema')=='hadronization_plot_renderer_build_receipt_v1' and b.get('build_identity')==original['build_identity'] and b.get('build_id')==original['build_id']==a.get('verifier_build_id')==v['verifier_build_id'],'build identity differs')
 require(a.get('render_binary_sha256')==original['binary_sha256']==v['original_renderer_sha256'] and a.get('verifier_binary_sha256')==b.get('binary_sha256')==v['verifier_binary_sha256']==sha(binary) and v['inner_attestation_sha256']==sha(att),'binary or attestation digest differs')
 files={x['name']:x for x in fm['files']};require(len(files)==len(fm['files']),'duplicate manifest file');pairs=fm['image_pairs'];require(len(pairs)==71 and 'canvases.root' in a['verified_fileset'],'image pair count or canvas differs');out=[]
 for pair in pairs:
  pdf,png=pair['pdf'],pair['png'];require(Path(pdf).stem==Path(png).stem and pdf in a['verified_fileset'] and png in a['verified_fileset'],'image fileset differs');require(pdf in files and png in files and sha(figure.parent/pdf)==files[pdf]['sha256']==pair['pdf_sha256'] and sha(figure.parent/png)==files[png]['sha256'] and isinstance(pair['scanline_sha256'],str) and len(pair['scanline_sha256'])==64,'image bytes or scanline identity differs');out.append({'pdf':pdf,'png':png,'canvas':Path(pdf).stem,'pdf_sha256':pair['pdf_sha256'],'png_sha256':files[png]['sha256'],'scanline_sha256':pair['scanline_sha256']})
 require(len({x['canvas'] for x in out})==71,'duplicate canvas')
 return {'request_sha256':request_pin,'source_index_sha256':INDEX_SHA,'conservation_sha256':sha(con),'inner_attestation_sha256':sha(att),'verifier_build_sha256':sha(build),'verifier_binary_sha256':sha(binary),'worker_result_sha256':sha(inner),'page_outcomes':out}

def parser():
 p=argparse.ArgumentParser(prog='hadronization plot verify-historical',description='Verify the original shipped drawings with their pinned historical source and identity-stream conservation recipe.')
 p.add_argument('--results',default=None,help='published or a byte-identical pinned portable package')
 p.add_argument('--result-manifest-sha256')
 group=p.add_mutually_exclusive_group(required=True);group.add_argument('--historical-bundle',type=Path,help='authenticated offline 33d4e97 source bundle');group.add_argument('--historical-git',type=Path,help='local repository containing the approved immutable Git objects')
 p.add_argument('--work-dir',type=Path,required=True,help='new external scratch directory')
 p.add_argument('--receipt',type=Path,required=True,help='new external outer attestation')
 return p

def historical_argv(numerics,family,config,figures,work):
 return ['verify-render-cold','--numerics-root',str(numerics),'--expected-root-sha256',ROOT_SHA,'--expected-value-sha256',VALUE_SHA,'--family-products',str(family),'--family-manifest-sha256',FAMILY_SHA,'--expected-manifest-sha256',FIGURE_SHA,'--plot-config',str(config),'--work-dir',str(work/'render'),'--output',str(figures)]

@contextmanager
def accepted_view(saved, scratch):
    """Reconstruct the original package for the exact-fileset historical verifier."""
    if saved.manifest_sha == ACCEPTED_SHA256:
        yield saved
        return
    if saved.manifest_sha != PUBLISHED_SHA256:
        raise ValueError('historical verification requires the accepted or published package')
    if scratch == ROOT or ROOT in scratch.parents:
        raise ValueError('historical staging requires an external work directory')
    archive = ROOT / 'data/accepted'
    package = artifact_path(archive, 'manifest.json')
    figures = artifact_path(archive, 'figures/manifest.json')
    if sha(package) != ACCEPTED_SHA256 or sha(figures) != FIGURE_SHA:
        raise ValueError('archived historical manifest pin differs')
    saved.verify_bytes()
    with TemporaryDirectory(prefix='.historical-package-', dir=scratch) as temporary:
        directory = Path(temporary)
        shutil.copyfile(package, directory / 'manifest.json')
        original = open_results(directory, ACCEPTED_SHA256)
        for name, fact in original.manifest['files'].items():
            if name == 'figures/manifest.json':
                source = figures
            else:
                if saved.manifest['files'].get(name) != fact:
                    raise ValueError('published member differs from original: ' + name)
                source = artifact_path(saved.directory, name)
            target = artifact_path(directory, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        yield original


def run(args):
 source_name=args.results or "published"
 pin=args.result_manifest_sha256 or (ACCEPTED_SHA256 if source_name != "published" else None)
 saved=open_results(source_name,pin)
 source=args.historical_bundle or args.historical_git;work=args.work_dir;receipt=args.receipt
 for label,path in [('work',work),('receipt',receipt),('historical input',source)]:reject_symlink_components(path,label)
 for dest in (work,receipt):
  saved.guard_write_destinations(dest)
 protected_inputs = [location("results",ROOT), ROOT/"data/accepted"]
 if source.is_dir():protected_inputs.append(source)
 for path in protected_inputs:
  protected=path.resolve()
  for dest in (work,receipt):
   resolved=dest.resolve()
   if any(parent==protected or (parent.is_dir() and protected.is_dir() and parent.samefile(protected)) for parent in (resolved,*resolved.parents)):
    raise ValueError("historical source is a protected input")
 work=work.resolve();receipt=receipt.resolve();source=source.resolve()
 if work==receipt or (work.parent==receipt.parent and work.name.casefold()==receipt.name.casefold()) or work in receipt.parents or receipt in work.parents or work.exists() or receipt.exists() or not work.parent.is_dir() or not receipt.parent.is_dir():raise ValueError('work and receipt must be separate, absent external paths with existing parents')
 with accepted_view(saved, work.parent) as original:
  return verify_original(args,original,source,work,receipt)

def verify_original(args,saved,source,work,receipt):
 if saved.manifest_sha!=ACCEPTED_SHA256 or saved.manifest.get('figure_manifest_sha256')!=FIGURE_SHA:raise ValueError('original package or figure manifest pin differs')
 values=material(source,bool(args.historical_bundle),index())
 if saved.verify_bytes()!=170:raise ValueError('published package member count differs')
 fig=saved.file('figures/manifest.json');numerics=saved.file('numerical/numerics.root');family=saved.file('numerical/family-products/manifest.json');trigger=saved.file('figures/trigger-comparison.root');baryon=saved.file('figures/baryon-meson-comparison.root');csv=saved.file('figures/baryon-meson-comparison.csv');config=saved.file('config/plot.json')
 if (sha(fig),sha(numerics),sha(family),sha(trigger),sha(baryon))!=(FIGURE_SHA,ROOT_SHA,FAMILY_SHA,TRIGGER_SHA,BARYON_SHA):raise ValueError('published figure or companion pin differs')
 runtime=runtime_module().resolve(require_root=True);env=os.environ.copy();env.update(runtime['environment']);env['PYTHONDONTWRITEBYTECODE']='1';env.pop('PYTHONOPTIMIZE',None);env.pop('PYTHONHOME',None)
 rootconfig=env.get('ROOT_CONFIG');compiler=env.get('CXX')
 if not rootconfig or not compiler or not shutil.which(rootconfig) or not shutil.which(compiler):raise ValueError('historical verification needs ROOT and a C++ compiler')
 rootlib=subprocess.check_output([rootconfig,'--libdir'],text=True,timeout=30,env=env).strip();cflags=shlex.split(subprocess.check_output([rootconfig,'--cflags'],text=True,timeout=30,env=env));libs=shlex.split(subprocess.check_output([rootconfig,'--libs'],text=True,timeout=30,env=env))
 runtime_identity = {
  'compiler_invocation':compiler,
  'compiler_sha256':sha(Path(shutil.which(compiler)).resolve()),
  'compiler_version':subprocess.check_output([compiler,'--version'],text=True,timeout=30,env=env).splitlines()[0],
  'root_config_invocation':rootconfig,
  'root_config_sha256':sha(Path(shutil.which(rootconfig)).resolve()),
  'root_version':subprocess.check_output([rootconfig,'--version'],text=True,timeout=30,env=env).strip(),
  'root_libdir':rootlib,
  'root_cflags':cflags,
  'root_libs':libs,
  'python_executable':sys.executable,
  'python_version':sys.version,
 }
 work.mkdir();historical=work/'source';historical.mkdir()
 scratch=work/'tmp';scratch.mkdir();cache=work/'cache';cache.mkdir();clang_cache=cache/'clang';clang_cache.mkdir()
 env['TMPDIR']=str(scratch);env['XDG_CACHE_HOME']=str(cache);env['CLANG_MODULE_CACHE_PATH']=str(clang_cache)
 for filename,data in values.items():
  path=historical/filename;path.parent.mkdir(parents=True,exist_ok=True)
  with path.open('xb') as f:f.write(data)
  path.chmod(0o444)
 for directory in sorted((p for p in historical.rglob('*') if p.is_dir()),key=lambda p:len(p.parts),reverse=True):directory.chmod(0o555)
 historical.chmod(0o555)
 checker=work/'conserve';checker_source=Path(__file__).with_name('historical-conservation.cpp')
 if sha(checker_source)!='d2c483878f3deb51b0021afe41406720a2280ea5b661c6e4342aade952421b05':raise ValueError('identity checker source differs')
 build=[compiler,'-O2','-Wall','-Wextra','-Wpedantic','-Werror','-fno-fast-math',*cflags,str(checker_source),*libs,'-o',str(checker)]
 result=subprocess.run(build,capture_output=True,text=True,timeout=180,env=env)
 if result.returncode or result.stdout.strip() or result.stderr.strip():raise ValueError('identity checker build failed: '+result.stderr[-2000:])
 # Companion pins are checked above; the original verifier discovers those exact
 # paths from the pinned figure manifest, preserving its original CSV check.
 argv=historical_argv(numerics,family.parent,config,fig.parent,work)
 spec={'schema':'historical_identity_stream_request_v1','recipe':RECIPE,'source':str(historical),'checker':str(checker),'work':str(work),'argv':argv,'family_sha256':FAMILY_SHA,'expected_counts':COUNTS,'source_commit':COMMIT,'source_index_sha256':INDEX_SHA,'bundle_sha256':BUNDLE_SHA if args.historical_bundle else None,'trigger_sha256':TRIGGER_SHA,'baryon_sha256':BARYON_SHA,'csv_sha256':sha(csv)}
 specpath=work/'request.json';specpath.write_text(json.dumps(spec,sort_keys=True,indent=2)+'\n');request_pin=sha(specpath)
 env['PYTHONPATH']=str(historical)+os.pathsep+rootlib
 worker=Path(__file__).with_name('historical_worker.py');command=[sys.executable,'-B',str(worker),str(specpath),request_pin]
 proc=subprocess.run(command,env=env,cwd=work,capture_output=True,text=True,timeout=1800)
 (work/'worker.stdout').write_text(proc.stdout);(work/'worker.stderr').write_text(proc.stderr)
 if proc.returncode:raise ValueError('historical verifier failed; see retained work/worker.stderr')
 if sha(specpath)!=request_pin:raise ValueError('historical request changed during execution')
 if sha(saved.directory/'manifest.json')!=ACCEPTED_SHA256 or saved.verify_bytes()!=170:raise ValueError('published package changed during historical verification')
 inner=work/'worker-result.json';value=json.loads(inner.read_bytes())
 evidence=completion(work,spec,request_pin,fig,family)
 outer={'schema':'hadronization_historical_saved_figures_verification_v1','status':'PASS','recipe':RECIPE,'scope':'historical drawing verification with identity-only streamed conservation','source_commit':COMMIT,'source_index_sha256':INDEX_SHA,'package_manifest_sha256':saved.manifest_sha,'figure_manifest_sha256':FIGURE_SHA,'worker_result_sha256':sha(inner),'request_sha256':sha(specpath),'checker_sha256':sha(checker),'worker_sha256':sha(worker),'adapter_sha256':sha(Path(__file__)),'checker_source_sha256':sha(checker_source),'build_argv':build,'runtime_identity':runtime_identity,'worker_argv':command,'historical_argv':argv,'companion_pins':{'trigger':TRIGGER_SHA,'baryon':BARYON_SHA,'csv':sha(csv)},'result':value,'completion_evidence':evidence,'source_authority':{'mode':'bundle' if args.historical_bundle else 'local_git','bundle_sha256':BUNDLE_SHA if args.historical_bundle else None,'commit':COMMIT,'index_sha256':INDEX_SHA}}
 encoded=json.dumps(outer,sort_keys=True,indent=2,allow_nan=False)+'\n'
 with receipt.open('x') as out:out.write(encoded)
 return {'schema':outer['schema'],'receipt':str(receipt),'receipt_sha256':sha(receipt),'recipe':RECIPE}

def main(argv):
 try:print(json.dumps(run(parser().parse_args(argv)),sort_keys=True));return 0
 except (OSError,ValueError,TypeError,KeyError,RuntimeError,subprocess.SubprocessError) as e:print('ERROR: '+str(e),file=sys.stderr);return 2
