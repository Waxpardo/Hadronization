"""Rebuild the pinned mixed-flavour supplement from a verified merged sample.

This is a heavy read-only analysis of the three merged ROOT inputs. Run only on
an admitted host with sufficient external scratch; no event generation occurs.
"""
import argparse
import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PUBLISHED_MERGE = '2ed126cfeb209207f3b5001b74f958023ee5874dd00600d9dd453ecc785c0844'
DICTIONARY_BODY = '1854b4cb79080efb436ee5ac82d773f928589e7656da00c8db6e390423ef361d'
RAW_REBUILD = 'RAW_REBUILD_VERIFIED'


def _dictionary(index, *, rebuilt):
    """Recover the axis order from the pinned catalog and verify the census body."""
    from pipeline.query.run import payload_sha
    from pipeline.reduce.balance.catalog import catalog

    states, _ = catalog(ROOT / 'config/heavy-catalog.json')
    pdgs = sorted(states)
    body = dict(schema='hadronization_campaign_pdg_dictionary_body_v1', pdgs=pdgs)
    if (len(pdgs) != 219 or payload_sha(body) != DICTIONARY_BODY or
            index['dictionary_body_sha256'] != DICTIONARY_BODY):
        raise ValueError('PDG dictionary identity differs')
    if not rebuilt:
        # The archived census wrapper also binds the historical physical shards.
        blob = (ROOT / 'data/merged/dictionary.json').read_bytes()
        if hashlib.sha256(blob).hexdigest() != '9a7bafe8051191dac250073fc31ff4516b1b4b99447c11274a8df5d8474038dc':
            raise ValueError('published dictionary digest differs')
        dictionary = json.loads(blob)
        if dictionary['body_sha256'] != DICTIONARY_BODY or dictionary['body'] != body:
            raise ValueError('published dictionary body differs')
    valence = {p: (s['nc'] - s['ncbar'], s['nb'] - s['nbbar']) for p, s in states.items()}
    return pdgs, valence


def _marginals(index_path=None, index_sha=None):
    """Independent finite-acceptance reduction of the three HF_RUN3_V1 sparse partitions.
    Run from the canonical repository, writing the compact Nch marginals to stdout.
    """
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

    if index_path is not None:
        from pipeline.plot.run import reject_symlink_components
        reject_symlink_components(index_path, 'merged index')
        require(index_path.is_file(), 'merged index must be a regular file')
    blob = (index_path or Path('data/merged/index.json')).read_bytes()
    expected = index_sha if index_path is not None else PUBLISHED_MERGE
    require(hashlib.sha256(blob).hexdigest() == expected, 'merged index digest differs')
    idx = json.loads(blob)
    rebuilt = expected != PUBLISHED_MERGE
    from pipeline.reduce.balance.catalog import TUNES
    require(idx['schema'] == 'hadronization_query_collection_v1'
            and idx['campaign'] == 'HF_RUN3_V1' and idx['state'] == 'EXTERNAL_ACCEPTANCE_REQUIRED'
            and idx['analysis_sha256'] == '810703840cabc768f37eac244ef87d15091ca695321049237b59623daebceb3b'
            and idx['layout_sha256'] == '085572dc03b89b50d51d2b27bcc11e6a78a9045f53f30fefb66527f284e536f9'
            and idx['layout'] == 'MERGED' and idx['block_count'] == 10
            and idx['tune_ordinals'] == dict(zip(TUNES, range(3)))
            and sorted(p['tune'] for p in idx['partitions']) == sorted(TUNES),
            'merged extraction domain differs')
    pdgs, valence = _dictionary(idx, rebuilt=rebuilt)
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
            auto dictionary=[&](int i,string name){
                axis(i,name,-.5,218.5);
                for(int b=1;b<=219;++b)
                    check(h->GetAxis(i)->GetBinLabel(b)==to_string(pdg.at(b-1)),"PDG label");
            };
            if(order>0){
                dictionary(4,"trigger_pdg");
                axis(5,"trigger_selection",-.5,1.5);
            }
            if(order==2){
                dictionary(8,"associate_pdg");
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
                check(x[5]==1 || x[5]==2,"trigger selection bin");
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
        if rebuilt:
            reject_symlink_components(path, 'rebuilt merged partition')
            require(path.is_file() and path == Path(rec['path']), 'rebuilt merged partition path')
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
    import csv
    from collections import Counter
    from pipeline.dataset import sha
    from pipeline.reduce.balance.catalog import HEADER, PIN, TUNES, catalog, mixed_species

    def require(ok, why):
        if not ok:
            raise ValueError(why)

    path = ROOT / "config/heavy-catalog.json"
    _, partners = catalog(path)
    mixed = mixed_species(path)
    tunes = TUNES
    for trigger, states in partners.items():
        require(len(states) == (61 if trigger in (421, 4122) else 59), "fine PDGs")
    if value is None:
        import ROOT as pyroot
        from pipeline.results import open_results
        root = open_results('published').file('numerical/numerics.root')
        require(sha(root) == 'f70cb537abce0ba0646320d266ae946b95e33fa4e4dd59e49f7f33b0c78af4f4', root)
        with pyroot.TFile.Open(str(root)) as source:
            boundaries = [{key: getattr(row, key) for key in
                           ('tune', 'omitted_block', 'class_id', 'status', 'low_present',
                            'high_present', 'empty', 'low', 'high', 'weight_present', 'weighted_measure')}
                          | {'tune': str(row.tune), 'status': str(row.status)}
                          for row in source.Get('class_boundary_deletions')]
            activity = {(tunes.index(str(row.tune)), row.block, row.activity_bin): row.events
                        for row in source.Get('diagnostic_activity')}
    else:
        from pipeline.reduce.archive_v4 import _rows

        boundaries = _rows(value, 'class_boundary_deletions')
        activity = {(tunes.index(row['tune']), row['block'], row['activity_bin']): row['events']
                    for row in _rows(value, 'diagnostic_activity')}
    ranges, measures = {}, {}
    for row in boundaries:
        require(row['status'] == 'RESOLVED' and row['low_present'] and
                row['high_present'] and row['weight_present'] and not row['empty'], 'class status')
        key = tunes.index(row['tune']), row['omitted_block'], row['class_id']
        require(key not in ranges, 'duplicate class boundary')
        ranges[key] = row['low'], row['high']
        measures[key] = row['weighted_measure']
    require(len(ranges)==396,"class domain")
    hist=Counter()
    pairs=Counter()
    trigger_bins = set()
    last={}
    with gzip.open(work/'marginals.csv.gz','rt') as g:
        for row in csv.reader(g):
            u,k,n,t,p,w=map(int,row)
            require(0<=u<3 and 1<=k<=10 and 0<=n<=4095 and w>0,'integer marginal')
            if t==0:
                require(p==0 and (u,k,n) not in hist,'event marginal')
                hist[u,k,n]=w
                continue
            require(t in partners and (p==0 or p in partners[t] or -p in partners[t]),"associate")
            if p == 0:
                trigger_bins.add((u, k, n, t))
            else:
                # emit() writes each trigger bin before its nonzero pair bins.
                require((u, k, n, t) in trigger_bins, 'pair without trigger support')
            if (u,n) not in last:
                ids=[j for j in range(1,12) if ranges[u,0,j][0]<=n<=ranges[u,0,j][1]]
                require(len(ids)==1,'partition overlap')
                last[u,n]=ids[0]
            pairs[u,k,last[u,n],t,p]+=w
            pairs[u,k,0,t,p]+=w
    require(activity == dict(hist), 'all event bins')
    require(all((u, k, n) in hist for u, k, n, _ in trigger_bins), 'trigger without event support')
    for u in range(3):
        for drop in range(11):
            N=90000000 if drop else 100000000
            cum=0
            prefix = [0]
            edges={0:4095,100:-1}
            for n in range(4096):
                cum+=sum(hist[u,k,n] for k in range(1,11) if k!=drop)
                prefix.append(cum)
                for p in (1,10,20,30,40,50,60,70,80,90):
                    if p not in edges and 100*cum>=(100-p)*N: edges[p]=n
            require(cum==N,'exposure')
            e=[edges[j] for j in sorted(edges)]
            for j,bounds in enumerate([(0,4095)]+[(lo+1,hi) for hi,lo in zip(e,e[1:])]):
                require(bounds==ranges[u,drop,j]==ranges[u,0,j],("recompute moving boundaries",u,drop,j))
                low, high = bounds
                require(prefix[high+1] - prefix[low] == measures[u, drop, j],
                        ('class exposure differs', u, drop, j))
    file = work / 'mixed.csv'
    with file.open('x', encoding='utf-8', newline='') as out:
        writer = csv.writer(out, lineterminator='\n')
        writer.writerow(HEADER)
        for u, tune in enumerate(tunes):
            for block in range(1, 11):
                for cls in range(12):
                    for trigger in (421, 4122):
                        for a in mixed:
                            counts = [pairs[u, block, cls, trigger, p] for p in (a, -a, 0)]
                            writer.writerow([tune, block, cls, trigger, a, *counts])
    digest = sha(file)
    require(digest == PIN, 'reconstructed supplement digest differs')
    print('mixed', file.stat().st_size, digest)
    print("Checked all event/multiplicity bins and 396 class boundaries incl. deletions")
    return file, pairs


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
    if index_path is not None and index_sha != PUBLISHED_MERGE:
        closure = (value or {}).get('admission_closure', {})
        if (closure.get('qualification') != RAW_REBUILD or
                closure.get('collection_index_sha256') != index_sha or not index_sha):
            raise ValueError('mixed extraction requires a verified raw rebuild')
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
    return _prepare(work, value)

if __name__=='__main__':
    sys.exit(main())
