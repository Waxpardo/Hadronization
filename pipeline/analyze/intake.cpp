// Stream the raw-v7 projection used by the acceptance scan.
#include "../generate/physics.hpp"
#include <TFile.h>
#include <TTree.h>
#include <TTreeReader.h>
#include <TTreeReaderValue.h>
#include <iostream>
#include <limits>

namespace {
void require(bool ok, const char* message) {
  if (!ok) throw std::runtime_error(message);
}

template<class T> const T& read(TTreeReaderValue<T>& value) {
  auto* pointer = value.Get();
  require(pointer && value.GetReadStatus() == ROOT::Internal::TTreeReaderValueBase::kReadSuccess,
          "missing or incompatible raw branch");
  return *pointer;
}

void convert(char** arg) {
  TFile raw(arg[1], "READ");
  TTree *meta{}, *tree{};
  raw.GetObject("job_metadata", meta);
  raw.GetObject("tree", tree);
  require(!raw.IsZombie() && meta && meta->GetEntries() == 1 && tree, "invalid raw trees");
  TTreeReader m(meta);
  TTreeReaderValue<std::string> schema(m,"raw_schema"), tune(m,"tune"), campaign(m,"campaign");
  TTreeReaderValue<Int_t> complete(m,"complete"), logical(m,"logical_id"), attempt(m,"attempt");
  TTreeReaderValue<Int_t> campaignOrdinal(m,"campaign_ordinal");
  TTreeReaderValue<ULong64_t> total(m,"successful_events"), entries(m,"tree_entries");
  ULong64_t count = std::stoull(arg[5]);
  const auto expected = std::stoull(arg[4]);
  require(m.Next() && read(schema) == Hadronization::kRawSchema && read(tune) == arg[3]
          && !read(campaign).empty() && read(complete) == 1 && read(total) == expected
          && read(entries) == expected && tree->GetEntries() == Long64_t(expected)
          && count && count <= expected && expected <= (1ULL << 20), "raw metadata differs");
  for (const char* name : {"event_id", "event_weight", "multiplicity_primary_charged_eta10_v1",
       "multiplicity_primary_charged_eta40_v1", "heavyIndex", "heavyPdg", "heavyStatus",
       "heavyIsMeson", "heavyIsBaryon", "heavyIsFinal", "heavyOpen", "heavyCharge3", "heavyCentral", "heavyEta", "heavyPhi", "heavyPt"}) {
    auto* branch = tree->GetBranch(name);
    require(branch && branch->GetEntries() == tree->GetEntries(), "incomplete raw branch");
  }
  TTreeReader r(tree);
  TTreeReaderValue<ULong64_t> id(r,"event_id");
  TTreeReaderValue<Double_t> weight(r,"event_weight");
  TTreeReaderValue<Int_t> nch(r,Hadronization::kRawMultiplicityEta40Branch.data()),
      central(r,Hadronization::kRawMultiplicityEta10Branch.data());
  TTreeReaderValue<std::vector<int>> index(r,"heavyIndex"), pdg(r,"heavyPdg"),
      status(r,"heavyStatus"), final(r,"heavyIsFinal"), open(r,"heavyOpen"), charge(r,"heavyCharge3"), selected(r,"heavyCentral");
  TTreeReaderValue<std::vector<int>> meson(r,"heavyIsMeson"), baryon(r,"heavyIsBaryon");
  TTreeReaderValue<std::vector<double>> eta(r,"heavyEta"), phi(r,"heavyPhi"), pt(r,"heavyPt");
  TFile out(arg[2],"CREATE");
  require(!out.IsZombie(), "cannot create shard");
  TTree events("events",""), heavy("heavy",""), sources("sources",""),
        ranges("event_ranges",""), blocks("source_blocks","");
  ULong64_t eventId{};
  ULong64_t first=Hadronization::EventId(read(campaignOrdinal), std::stoi(arg[9]),
                                         read(logical), read(attempt), 0);
  UInt_t sid=0, tuneIndex=std::stoul(arg[6]), assignment=std::stoul(arg[7]), block=std::stoul(arg[8]);
  Double_t w{}, hEta{}, hPhi{}, hPt{};
  Int_t mult{}, centralMult{}, hIndex{}, hPdg{}, hStatus{}, hCharge{};
  UChar_t hFinal{}, hOpen{}, hSelected{};
  events.Branch("event_id",&eventId); events.Branch("weight",&w); events.Branch("a15_eta4",&mult);
  events.Branch("a15_eta1",&centralMult); heavy.Branch("pt",&hPt); heavy.Branch("selected",&hSelected);
  heavy.Branch("event_id",&eventId); heavy.Branch("heavy_index",&hIndex); heavy.Branch("pdg",&hPdg);
  heavy.Branch("status",&hStatus); heavy.Branch("charge3",&hCharge); heavy.Branch("eta",&hEta);
  heavy.Branch("phi",&hPhi); heavy.Branch("final",&hFinal); heavy.Branch("open",&hOpen);
  sources.Branch("source_id",&sid); sources.Branch("tune",&tuneIndex); sources.Branch("events",&count);
  blocks.Branch("source_id",&sid); blocks.Branch("assignment_id",&assignment); blocks.Branch("block",&block);
  ranges.Branch("source_id",&sid); ranges.Branch("first_id",&first); ranges.Branch("count",&count);
  for (ULong64_t i=0; i<count; ++i) {
    require(r.Next(),"incomplete raw tree");
    eventId=read(id);
    require(eventId==first+i,"noncanonical raw event ID");
    w=read(weight); mult=read(nch); centralMult=read(central);
    require(w==1 && centralMult>=0 && centralMult<=mult,"invalid event weight or multiplicity");
    require(events.Fill()>=0,"cannot write event");
    const auto& sel=read(selected); const auto& pts=read(pt);
    const auto& isMeson=read(meson); const auto& isBaryon=read(baryon);
    const auto& indices=read(index);
    const auto n=indices.size();
    const auto& p=read(pdg); const auto& s=read(status); const auto& f=read(final);
    const auto& o=read(open); const auto& q=read(charge); const auto& e=read(eta); const auto& a=read(phi);
    require(isMeson.size()==n && isBaryon.size()==n && pts.size()==n && sel.size()==n && p.size()==n && s.size()==n && f.size()==n && o.size()==n && q.size()==n
            && e.size()==n && a.size()==n,"heavy vector lengths differ");
    for (size_t j=0; j<n; ++j) {
      require(indices[j]>=0 && (!j || indices[j]>indices[j-1]) && p[j] && (f[j]==0 || f[j]==1)
              && (o[j]==0 || o[j]==1) && std::isfinite(e[j]) && std::isfinite(a[j]),"invalid heavy row");
      require(p[j]!=std::numeric_limits<int>::min()
              && (isMeson[j]==0 || isMeson[j]==1) && isBaryon[j]==1-isMeson[j],
              "invalid heavy hadron type");
      const auto* state=Hadronization::FindSelectedState(p[j]);
      const auto content=Hadronization::DecodeHeavyContent(p[j], isMeson[j], isBaryon[j]);
      require(sel[j]==(state!=nullptr) && o[j]==(content.qc()!=0 || content.qb()!=0)
              && (!state || (q[j]==state->charge3 && isMeson[j]==(state->kind=="meson"))),
              "heavy registry or flavour content differs");
      hIndex=indices[j]; hPdg=p[j]; hStatus=s[j]; hFinal=f[j]; hOpen=o[j]; hCharge=q[j];
      require(std::isfinite(pts[j]) && pts[j]>=0, "invalid heavy pt");
      hSelected=sel[j]; hPt=pts[j]; hEta=e[j]; hPhi=a[j];
      require(heavy.Fill()>=0,"cannot write heavy row");
    }
  }
  require(sources.Fill()>=0 && blocks.Fill()>=0 && ranges.Fill()>=0 && out.Write()>0
          && !out.TestBit(TFile::kWriteError),"cannot write shard");
  std::cout << first << '\n' << read(logical) << '\n' << read(campaign) << '\n';
}
}
int main(int argc,char** argv) {
  try {
    require(argc==10,"invalid converter arguments");
    convert(argv);
    return 0;
  } catch (const std::exception& ex) {
    std::cerr << ex.what() << '\n';
    return 1;
  }
}
