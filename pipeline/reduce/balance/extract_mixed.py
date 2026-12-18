"""Rebuild the pinned mixed-flavour supplement from the retained merged sample.

This is a heavy read-only analysis of the three merged ROOT inputs. Run only on
an admitted host with sufficient external scratch; no event generation occurs.
"""
import argparse
import gzip
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]

def _marginals(index_path=None, index_sha=None):
    """Independent finite-acceptance reduction of the three HF_RUN3_V1 sparse partitions.
    Run from the canonical repository, writing the compact Nch marginals to stdout.
    """
    import hashlib
    import json
    from pathlib import Path
    import sys
    import ROOT
    from pipeline.locations import location

    def require(test, why):
        if not test:
            raise ValueError(why)

    def verify(p, expected):
        h = hashlib.sha256()
        with Path(p).open('rb') as f:
            for buf in iter(lambda: f.read(4 << 20), b''):
                h.update(buf)
        require(h.hexdigest() == expected, str(p))

    def read(p, pin):
        verify(p, pin)
        return json.loads(Path(p).read_text())

    if index_path is not None:
        from pipeline.plot.run import reject_symlink_components
        reject_symlink_components(index_path, 'merged index')
        require(index_path.is_file(), 'merged index must be a regular file')
    idx = read(index_path, index_sha) if index_path is not None else read('data/merged/index.json', '2ed126cfeb209207f3b5001b74f958023ee5874dd00600d9dd453ecc785c0844')
    from pipeline.reduce.balance.catalog import TUNES
    require(idx['layout'] == 'MERGED' and idx['block_count'] == 10
            and idx['tune_ordinals'] == dict(zip(TUNES, range(3)))
            and sorted(p['tune'] for p in idx['partitions']) == sorted(TUNES),
            'merged extraction domain differs')
    dictionary = read('data/merged/dictionary.json','9a7bafe8051191dac250073fc31ff4516b1b4b99447c11274a8df5d8474038dc')
    require(dictionary['body_sha256'] == idx['dictionary_body_sha256'], 'dictionary identity differs')
    pdgs = dictionary['body']['pdgs']
    cat = read('config/heavy-catalog.json','2d358f9e0a724602cf467c7d67df5e33d083f3d18196d60202fc450e5aba9433')['states']
    valence = {p['pdg']: (p['nc']-p['ncbar'], p['nb']-p['nbbar']) for p in cat}
    require(sorted(valence) == pdgs and len(pdgs)==219, 'PDG dictionary')
    src = r"""
    #include <TFile.h>
    #include <THnSparse.h>
    #include <iostream>
    #include <stdexcept>
    #include <string>
    #include <vector>
    namespace MixedFlavourAudit {
    using namespace std;
    void check(bool b, const char* s) { if (!b) throw runtime_error(s); }
    class Marginal {
        vector<int> pdg, qc, qb;
        int tune;
        vector<long long> y;
        const int triggers[4]={421,4122,521,5122};
        long long& cell(int t,int a,int n) {return y.at((t*220+a)*4096+n);}
     public:
        Marginal(int u, vector<int> d, vector<int> c, vector<int> b):
            pdg(d),qc(c),qb(b),tune(u),y(5*220*4096) {}
        void add(TFile *file, string name, int order,int block, long long entries) {
            auto h=dynamic_cast<THnSparseD*>(file->Get(name.c_str()));
            check(h && h->GetEntries()==entries, "entries");
            check(h->GetNdimensions()==(order==0?4:order==1?10:19), "dimensions");
            auto axis=[&](int i,string wanted,double low,double high){
                auto a=h->GetAxis(i);
                check(a->GetName()==wanted && a->GetXmin()==low && a->GetXmax()==high
                      && a->GetNbins()==high-low,"axis");
            };
            axis(0,"tune",-.5,2.5); axis(1,"block",.5,10.5);
            axis(2,"a15_eta4",-.5,4095.5);
            if(order>0)axis(4,"trigger_pdg",-.5,218.5);
            if(order==2){
                axis(8,"associate_pdg",-.5,218.5);
                axis(9,"associate_status",-200.5,200.5);
                axis(10,"sign",-1.5,1.5);
            }
            // The all-origin query fills all final |eta|<=4 triggers and all distinct
            // final |eta|<=4 pairs. Include both trigger_selection bins and all pT.
            int x[19]; long long sum=0;
            for(Long64_t i=0, n=h->GetNbins();i<n;++i) {
                double w=h->GetBinContent(i,x);
                check(w>=0 && w<=entries && w==floor(w) && h->GetBinError2(i)==w,"unit weights");
                sum+=w;
                check(x[0]==tune+1 && x[1]==block && x[2]>=1 && x[2]<=4096,"source axes");
                int nch=x[2]-1;
                if(order==0){cell(4,0,nch)+=w;continue;}
                int t=pdg.at(x[4]-1), k=0;
                while(k<4 && triggers[k]!=t) ++k;
                if(k==4)continue;
                if(order==1){cell(k,0,nch)+=w;continue;}
                int status=x[9]-201;
                if(status<81 || status>89) continue;
                const auto &q=k<2?qc:qb;
                int product=q.at(x[4]-1)*q.at(x[8]-1);
                check(x[10]-2 == (product>0)-(product<0),"pair sign");
                if(product) cell(k,x[8],nch)+=w;
            }
            check(sum==entries,"sparse weight sum");
            delete h;
        }
        void emit(int block){
            long long events=0;
            for(int k=0;k<=4;k++)for(int a=0;a<220;a++)for(int n=0;n<4096;n++){
                long long &v=cell(k,a,n); if(!v) continue;
                if(k==4) events+=v;
                cout<<tune<<','<<block<<','<<n<<','<<(k==4?0:triggers[k])<<','
                    <<(a==0?0:pdg.at(a-1))<<','<<v<<'\n';
                v=0;
            }
            cout.flush(); check(events==10000000,"block exposure");
        }
    };
    }
    """
    require(ROOT.gInterpreter.Declare(src),'C++ compilation')
    for part in idx['partitions']:
        rec=part['root']
        base = index_path.parent if index_path is not None else location('merged')
        path = base / Path(rec['path']).name
        require(Path(path).stat().st_size==rec['bytes'],'size')
        verify(path,rec['sha256'])
        u=idx['tune_ordinals'][part['tune']]
        print('Opening',part['tune'],file=sys.stderr,flush=True)
        data=ROOT.MixedFlavourAudit.Marginal(u,pdgs,*[[valence[p][k] for p in pdgs] for k in (0,1)])
        with ROOT.TFile.Open(str(path),'READ') as f:
            require(not f.IsZombie() and not f.TestBit(ROOT.TFile.kRecovered),'ROOT file')
            for block in range(1,11):
                for order,kind in enumerate(('activity','triggers','pairs')):
                    objects=[v for v in part['sparse_objects'][kind] if v['block']==block]
                    require(objects and len({o['name'] for o in objects})==len(objects),'parts')
                    for obj in objects:
                        data.add(f,obj['name'],order,block,obj['entries'])
                data.emit(block)
        del data
        print('Complete',part['tune'],file=sys.stderr,flush=True)



def _prepare(work, value=None):
    """Make signed open-flavour block counts, using exact whole-multiplicity bins.
    Stability is checked before reusing pooled membership for any deletion.
    """
    import csv, gzip, hashlib, json, os, sys
    from pathlib import Path
    from collections import Counter
    D=work
    def require(ok,why):
        if not ok: raise ValueError(why)
    def pinned(path,sha):
        path=Path(path)
        require(hashlib.sha256(path.read_bytes()).hexdigest()==sha,path)
        return path
    def jsonfile(path,sha):
        return json.loads(pinned(path,sha).read_text())
    raw=jsonfile(ROOT / "config/heavy-catalog.json","2d358f9e0a724602cf467c7d67df5e33d083f3d18196d60202fc450e5aba9433")["states"]
    val={s["pdg"]:(s["nc"]-s["ncbar"],s["nb"]-s["nbbar"]) for s in raw}
    tunes=["MONASH","JUNCTIONS","CLOSEPACKING"]
    triggers=[421,4122,521,5122]
    partners={}
    for t in triggers:
        f=int(t>5000 or t==521)
        partners[t]=sorted(p for p,q in val.items() if q[f]*val[t][f]<0)
        require(len(partners[t])==(59 if f else 61),"fine PDGs")
    mixed=sorted(p for p in partners[421] if val[p][1]!=0)
    require(len(mixed)==19,"mixed states")
    if value is None:
        import ROOT as pyroot
        from pipeline.results import open_results
        root = pinned(open_results('published').file('numerical/numerics.root'),
                      'f70cb537abce0ba0646320d266ae946b95e33fa4e4dd59e49f7f33b0c78af4f4')
        with pyroot.TFile.Open(str(root)) as source:
            boundaries = [{key: getattr(row, key) for key in
                           ('tune', 'omitted_block', 'class_id', 'status', 'low_present',
                            'high_present', 'empty', 'low', 'high')}
                          | {'tune': str(row.tune), 'status': str(row.status)}
                          for row in source.Get('class_boundary_deletions')]
            activity = {(tunes.index(str(row.tune)), row.block, row.activity_bin): row.events
                        for row in source.Get('diagnostic_activity')}
    else:
        from pipeline.reduce.archive_v4 import _rows

        boundaries = _rows(value, 'class_boundary_deletions')
        activity = {(tunes.index(row['tune']), row['block'], row['activity_bin']): row['events']
                    for row in _rows(value, 'diagnostic_activity')}
    ranges={}
    for row in boundaries:
        require(row['status'] == 'RESOLVED' and row['low_present'] and
                row['high_present'] and not row['empty'], 'class status')
        ranges[tunes.index(row['tune']), row['omitted_block'], row['class_id']] = (
            row['low'], row['high'])
    require(len(ranges)==396,"class domain")
    hist=Counter()
    pairs=Counter()
    last={}
    with gzip.open(D/'marginals.csv.gz','rt') as g:
        for row in csv.reader(g):
            u,k,n,t,p,w=map(int,row)
            require(0<=u<3 and 1<=k<=10 and 0<=n<=4095 and w>0,'integer marginal')
            if t==0:
                require(p==0 and (u,k,n) not in hist,'event marginal')
                hist[u,k,n]=w
                continue
            require(p==0 or p in partners[t] or -p in partners[t],"associate")
            if (u,n) not in last:
                ids=[j for j in range(1,12) if ranges[u,0,j][0]<=n<=ranges[u,0,j][1]]
                require(len(ids)==1,'partition overlap')
                last[u,n]=ids[0]
            pairs[u,k,last[u,n],t,p]+=w
            pairs[u,k,0,t,p]+=w
    require(activity == dict(hist), 'all event bins')
    for u in range(3):
        for drop in range(11):
            N=90000000 if drop else 100000000
            cum=0
            edges={0:4095,100:-1}
            for n in range(4096):
                cum+=sum(hist[u,k,n] for k in range(1,11) if k!=drop)
                for p in (1,10,20,30,40,50,60,70,80,90):
                    if p not in edges and 100*cum>=(100-p)*N: edges[p]=n
            require(cum==N,'exposure')
            e=[edges[j] for j in sorted(edges)]
            for j,bounds in enumerate([(0,4095)]+[(lo+1,hi) for hi,lo in zip(e,e[1:])]):
                require(bounds==ranges[u,drop,j]==ranges[u,0,j],("recompute moving boundaries",u,drop,j))
    header='tune,block,class_id,trigger_pdg,associate_pdg,pair_os,pair_ss,trigger'.split(',')
    for fname in ['mixed']:
        file=D/(fname+'.csv')
        with file.open('x',encoding='utf-8',newline='') as out:
            wr=csv.writer(out,lineterminator='\n');wr.writerow(header)
            for u,tune in enumerate(tunes):
                for k in range(1,11):
                    for j in range(12):
                        for t in (triggers if fname=='all' else triggers[:2]):
                            for a in (partners[t] if fname=='all' else mixed):
                                wr.writerow([tune,k,j,t,a]+[pairs[u,k,j,t,p] for p in (a,-a,0)])
        if hashlib.sha256(file.read_bytes()).hexdigest() != '6ab8fa981509fb304ffc4e8a657db976dc9d549db38da787307a6c7e2d9c2080': raise ValueError('reconstructed supplement digest differs')
        print(fname, file.stat().st_size, hashlib.sha256(file.read_bytes()).hexdigest())
    print("Checked all event/multiplicity bins and 396 class boundaries incl. deletions")



def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work-dir',type=Path)
    parser.add_argument('--internal-marginals',action='store_true',help=argparse.SUPPRESS)
    parser.add_argument('--merged-index', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--merged-sha', help=argparse.SUPPRESS)
    args=parser.parse_args()
    if (args.merged_index is None) != (args.merged_sha is None):
        parser.error('merged index and digest must be supplied together')
    if args.merged_index is not None and not args.internal_marginals:
        parser.error('merged options are internal')
    if args.merged_index is not None:
        args.merged_index = args.merged_index.absolute()
    if args.work_dir is not None:args.work_dir=args.work_dir.absolute()
    os.chdir(ROOT)
    if args.internal_marginals:
        _marginals(args.merged_index, args.merged_sha);return 0
    if args.work_dir is None:parser.error('--work-dir is required')
    from pipeline.locations import location
    from pipeline.results import open_results
    from pipeline.plot.run import reject_symlink_components
    work=args.work_dir
    reject_symlink_components(work,'mixed extraction work')
    open_results('published').guard_write_destinations(work)
    resolved=work.resolve()
    if resolved==ROOT or ROOT in resolved.parents:raise ValueError('work directory is inside source checkout')
    for key in ('raw','analyzed','query_bulk','merged'):
        parent=location(key).resolve()
        if resolved==parent or parent in resolved.parents:
            raise ValueError('work directory is inside retained '+key)
    if work.exists() or not work.parent.is_dir():raise ValueError('work directory must be fresh with an existing parent')
    work.mkdir(mode=0o700)
    extract(work)
    return 0


def extract(work, index_path=None, index_sha=None, value=None):
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1')
    env['PYTHONPATH']=str(ROOT)+os.pathsep+env.get('PYTHONPATH','')
    cmd=[sys.executable,'-B',str(Path(__file__).resolve()),'--internal-marginals']
    if index_path is not None:
        cmd.extend(['--merged-index', str(index_path.absolute()), '--merged-sha', index_sha])
    with gzip.open(work/'marginals.csv.gz','xb') as compressed:
        proc=subprocess.Popen(cmd,cwd=ROOT,env=env,stdout=subprocess.PIPE)
        try:shutil.copyfileobj(proc.stdout,compressed,1024*1024)
        finally:proc.stdout.close()
        if proc.wait()!=0:raise ValueError('merged marginal extraction failed')
    _prepare(work, value)
    return work / 'mixed.csv'

if __name__=='__main__':
    sys.exit(main())
