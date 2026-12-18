"""Recount natural final heavy states. Run with ANALYZED NUMERICS_ROOT."""
import argparse
import json
import math
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

from balance_projection_parity import num, published, read_root, require
from balance_original import TUNES
from pipeline.analyze.scan import ROOT, digest, inputs

# Reuse typed ROOT readers and range checks only. No projection or pair cuts.
COUNTER = r"""
#define main unused_acceptance_main
#include "pipeline/analyze/acceptance.cpp"
#undef main
#include <array>

void check(bool ok) {
  if (!ok) throw std::runtime_error("invalid T1 source, event or heavy row");
}

int main(int argc, char** argv) try {
  Coverage coverage;
  std::map<std::tuple<unsigned,unsigned,int>,std::array<Id,3>> counts;
  for (int i=1; i<argc; ++i) {
    TFile file(argv[i],"READ");
    check(!file.IsZombie() && !file.TestBit(TFile::kRecovered));
    UInt_t sid, tune, assignment, block;
    Id size, first, event, parent;
    std::map<unsigned,Source> sources;
    Rows s(file,"sources");
    s.bind("source_id",sid); s.bind("tune",tune); s.bind("events",size);
    while (s.next())
      check(tune<3 && size && sources.emplace(sid,Source{tune,0,size}).second);
    Rows b(file,"source_blocks");
    b.bind("source_id",sid); b.bind("block",block); b.bind("assignment_id",assignment);
    while (b.next()) {
      check(!assignment && block>=1 && block<=10 && !sources.at(sid).block);
      sources.at(sid).block=block;
    }
    std::map<Id,Range> ranges;
    Rows r(file,"event_ranges");
    r.bind("first_id",first); r.bind("count",size); r.bind("source_id",sid);
    while (r.next()) {
      check(size && first+size-1>=first);
      add_interval(coverage,first,first+size-1,"overlapping T1 event ranges");
      ranges.emplace(first,Range{first,size,sid});
    }
    Double_t weight;
    Int_t pdg,nc,ncbar,nb,nbbar;
    UChar_t final;
    Rows e(file,"events"), h(file,"heavy");
    e.bind("event_id",event); e.bind("weight",weight);
    h.bind("event_id",parent); h.bind("pdg",pdg); h.bind("final",final);
    h.bind("nc",nc); h.bind("ncbar",ncbar); h.bind("nb",nb); h.bind("nbbar",nbbar);
    bool more=h.next();
    for (const auto& [start,range]:ranges) {
      auto& src=sources.at(range.source);
      check(src.block && range.count<=src.events-src.seen);
      src.seen+=range.count;
      counts[{src.tune,src.block,0}][0]+=range.count;
      for (Id j=0; j<range.count; ++j) {
        check(e.next() && event==start+j && weight==1. && (!more || parent>=event));
        while (more && parent==event) {
          if (final) {
            check(pdg && nc>=0 && ncbar>=0 && nb>=0 && nbbar>=0);
            auto& row=counts[{src.tune,src.block,pdg}];
            ++row[0]; row[1]+=Id(nc)+ncbar; row[2]+=Id(nb)+nbbar;
          }
          more=h.next();
        }
      }
    }
    check(!more && !e.next());
    for (const auto& [id,src]:sources) check(src.events==src.seen);
  }
  for (const auto& [key,row]:counts) {
    auto [t,b,p]=key;
    std::cout<<t<<' '<<b<<' '<<p<<' '<<row[0]<<' '<<row[1]<<' '<<row[2]<<'\n';
  }
  return 0;
} catch (const std::exception& err) { std::cerr<<err.what()<<'\n'; return 1; }
"""


def scan(directory, target):
    paths = inputs(directory, False)
    binary = target.parent/'counter'
    flags = shlex.split(subprocess.check_output(['root-config','--cflags','--libs'], text=True))
    subprocess.run([os.environ.get('CXX','c++'), '-O2', '-I', str(ROOT), '-x', 'c++', '-',
                    '-x', 'none', *flags, '-o', str(binary)], input=COUNTER, text=True, check=True)
    with target.open('xb') as out:
        subprocess.run([str(binary), *paths], stdout=out, check=True)


def compare(target, archive):
    counts = {}
    blocks = list(range(1,11))
    for line in target.read_text().splitlines():
        t,b,p,h,c,a = map(int,line.split())
        require(0 <= t < 3 and b in blocks and (TUNES[t],b,p) not in counts, 'invalid count key')
        counts[TUNES[t],b,p] = (h,c,a)
    exposure = 10_000_000
    require(all(counts[t,b,0] == (exposure,0,0) for t in TUNES for b in blocks), 'exposure')
    species = {p for t,b,p in counts if p}
    require(len(species)==150, 'unexpected signed species domain')
    components = ('hadron_count','charm_plus_anticharm_constituent_count',
                  'beauty_plus_antibeauty_constituent_count')
    expected = {(t,p,c,q) for t in TUNES for p in species for c in components
                for q in ('raw_count','raw_weighted_sum','normalized_yield')
                if q!='normalized_yield' or c=='hadron_count'}
    g, = (x for x in archive['covariance'] if x['id']=='joint_requested_domain')
    slots = {published._key(k):i for i,k in enumerate(g['ordered_point_keys'])}
    families = {f['tune_id']:f for f in g['independent_families']}
    require(len(slots)==len(g['ordered_point_keys']) and set(families)==set(TUNES)
            and len(g['independent_families'])==3 and g['K']==10 and g['dof']==9, 'joint domain')
    for f in families.values():
        require(f['block_ids']==blocks and num(f['covariance_prefactor'])==0.9
                and len(f['complements'])==len(f['finite_mask'])==10, 'deletion domain')
    for point in archive['points']:
        curve = point['key']['curve']
        if curve['role_id']!='accounting.natural_final_heavy':
            continue
        t,p,c,q = (curve[k] for k in ('tune_id','associate_pdg','component','quantity'))
        label = str((t,p,c,q))
        expected.remove((t,p,c,q))
        slot = slots[published._key(point['key'])]
        values = [counts.get((t,b,p),(0,0,0))[components.index(c)] for b in blocks]
        require(len(point['block_values'])==10, label)
        for b,x,r in zip(blocks,values,point['block_values']):
            parts = {z['id']:num(z['value']) for z in r['additive_components']}
            require((r['tune_id'],r['block_id'],r['events'])==(t,b,exposure) and
                    parts==dict(natural_count=x,natural_weighted_sum=x,event_exposure=exposure),
                    f'{label} block {b}')
        normalized = q=='normalized_yield'
        total = sum(values)
        center = total/(10*exposure) if normalized else total
        leaves = [(total-x)/(9*exposure) if normalized else total-x for x in values]
        mean = math.fsum(leaves)/10
        require(num(point['center'])==center and point['center_status']=='AVAILABLE'
                and g['valid_mask'][slot]==normalized, label+' center/mask')
        for name,f in families.items():
            require([num(row[slot]) for row in f['complements']]==(leaves if name==t else [None]*10)
                    and [row[slot] for row in f['finite_mask']]==[name==t]*10
                    and f['usable_mask'][slot]==(name==t and normalized)
                    and num(f['leave_mean'][slot])==(mean if name==t else None), label+' deletions')
        if normalized:
            var = .9*math.fsum((x-mean)**2 for x in leaves)
            status = 'AVAILABLE' if var else 'AVAILABLE_ZERO_DISPERSION'
            require(math.isclose(num(point['variance']),var,rel_tol=1e-12) and
                    math.isclose(num(point['standard_error']),math.sqrt(var),rel_tol=1e-12),
                    label+' uncertainty')
        else:
            status = 'WITHHELD_UNCERTAINTY'
            require(point['variance'] is point['standard_error'] is None, label+' raw uncertainty')
        require(point['uncertainty_status']==status and point['reasons']==(
            [] if normalized else ['DETERMINISTIC_ACCOUNTING']), label+' status')
    require(not expected, f'missing {len(expected)} points')
    return dict(status='PASS', signed_pdgs=len(species), events=30*exposure, points=3150,
                normalized=450, raw=2700, block_values=31500, deletions=31500,
                counts_sha256=digest(target))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('analyzed',type=Path)
    parser.add_argument('numerics_root',type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        target = Path(work)/'t1.txt'
        scan(args.analyzed,target)
        print(json.dumps(compare(target,read_root(args.numerics_root)),sort_keys=True))
