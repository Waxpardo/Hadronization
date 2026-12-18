"""Independent block closure check using PDG valence digits."""
if not __debug__: raise RuntimeError("Assertions required")
import gzip, json, math, argparse
from collections import defaultdict

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("controls", nargs="?", default="controls.json.gz")
path = parser.parse_args().controls
opener = gzip.open if path.endswith('.gz') else open
with opener(path, 'rt', encoding='utf-8') as stream:
    data = json.load(stream)
for mode in ('1','2'):
    rows=data['profiles'][mode]
    sums=defaultdict(list)
    for p in rows['partners']:
        t=p['trigger_pdg']
        q=4 if t in (421,4122) else 5
        a=abs(p['associate_pdg'])
        digits=[(a//i)%10 for i in (10,100,1000)]
        magnitude=digits.count(q)
        assert magnitude>=1
        for i,(os,ss,nt) in enumerate(p['blocks_os_ss_trigger']):
            sums[p['tune'],t,p['class_id'],i].append((os-ss,nt,magnitude))
    assert len(sums)==1440
    for key,values in sums.items():
        n=values[0][1]
        assert len(values)==(61 if key[1] in (421,4122) else 59)
        assert all(t==n for _,t,_ in values)
        assert sum(v*m for v,_,m in values)==n
        assert n-sum(v for v,_,_ in values)==sum((m-1)*v for v,_,m in values)
    for item in rows['observables']:
        k=item['tune'],item['trigger_pdg'],item['class_id']
        for i,estimate in enumerate([item['epsilon']['center']]+item['epsilon']['delete_one']):
            blocks=[sums[k+(j,)] for j in range(10) if j!=i-1]
            residual=sum((m-1)*v for b in blocks for v,_,m in b)/sum(b[0][1] for b in blocks)
            assert math.isclose(estimate,residual,abs_tol=1e-14,rel_tol=1e-12)
    print(mode,'1440 block sums exact, all 1584 deficits explained by multiply-heavy species')
