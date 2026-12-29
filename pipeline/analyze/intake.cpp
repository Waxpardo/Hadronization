// Stream the raw-v7 projection used by the acceptance scan.
#include "../generate/physics.hpp"
#include <TFile.h>
#include <TLeaf.h>
#include <TParameter.h>
#include <TTree.h>
#include <TTreeReader.h>
#include <TTreeReaderValue.h>
#include <iostream>
#include <limits>
#include <optional>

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

// The v7 producer records every final charged particle in the audited prefix.
// Empty vectors outside that prefix carry no information about activity.
struct MultiplicityAudit {
  TTreeReaderValue<std::vector<int>> index, pdg, status, heavy;
  TTreeReaderValue<std::vector<double>> pt, eta;

  explicit MultiplicityAudit(TTreeReader& r)
      : index(r, "multAuditParticleIndex"), pdg(r, "multAuditPdg"),
        status(r, "multAuditStatus"), heavy(r, "multAuditIsHeavy"),
        pt(r, "multAuditPt"), eta(r, "multAuditEta") {}

  Int_t count(double low, double high, Int_t central, Int_t wide) {
    const auto& ids = read(index);
    const auto& codes = read(pdg);
    const auto& states = read(status);
    const auto& flags = read(heavy);
    const auto& pts = read(pt);
    const auto& etas = read(eta);
    const auto n = ids.size();
    require(n <= std::numeric_limits<Int_t>::max() && codes.size() == n && states.size() == n &&
            flags.size() == n && pts.size() == n && etas.size() == n,
            "multiplicity audit vector lengths differ");
    Int_t eta1 = 0, eta4 = 0, selected = 0;
    for (size_t j = 0; j < n; ++j) {
      require(ids[j] >= 0 && (!j || ids[j] > ids[j-1]) && codes[j] &&
              codes[j] != std::numeric_limits<int>::min() && states[j] > 0 &&
              (flags[j] == 0 || flags[j] == 1) && std::isfinite(pts[j]) &&
              pts[j] >= 0 && std::isfinite(etas[j]), "invalid multiplicity audit particle");
      // Check constituent content even outside both stored eta windows.
      // Nuclear PDG codes encode mass and charge instead of quark digits.
      const int id = std::abs(codes[j]);
      if (id < 1000000000) {
        const bool baryon = (id / 1000) % 10 != 0;
        const auto content = Hadronization::DecodeHeavyContent(codes[j], !baryon, baryon);
        require(flags[j] == (content.hasCharm() || content.hasBeauty()),
                "multiplicity audit heavy flag disagrees with PDG");
      }
      if (!Hadronization::CountsNchPrimaryChargedV1(true, true, flags[j], pts[j], etas[j],
                                                    std::numeric_limits<double>::infinity()))
        continue;
      eta1 += std::abs(etas[j]) <= Hadronization::kMultiplicityEtaCentral;
      eta4 += std::abs(etas[j]) <= Hadronization::kMultiplicityEtaWide;
      selected += low <= etas[j] && etas[j] <= high;
    }
    require(eta1 == central && eta4 == wide, "multiplicity audit disagrees with stored eta1 or eta4");
    return selected;
  }
};

void convert(int argc, char** arg) {
  const bool all = argc == 11;
  const bool custom = argc == 12;
  const double low = custom ? std::stod(arg[10]) : -std::numeric_limits<double>::infinity();
  const double high = custom ? std::stod(arg[11]) : std::numeric_limits<double>::infinity();
  require(!custom || (std::isfinite(low) && std::isfinite(high) && low < high),
          "invalid charged activity eta bounds");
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
  std::optional<TTreeReaderValue<Int_t>> seed;
  if (auto* branch = meta->GetBranch("seed")) {
    const auto* leaf = branch->GetLeaf("seed");
    require(branch->GetEntries() == 1 && leaf && !leaf->GetLeafCount() &&
            leaf->GetLenStatic() == 1 && std::string(leaf->GetTypeName()) == "Int_t",
            "incomplete or incompatible raw seed");
    seed.emplace(m, "seed");
  }
  constexpr const char* allName = "multiplicity_primary_charged_all_v1";
  constexpr const char* etaName = "activityChargedEtaV1";
  auto* packedEta = tree->GetBranch(etaName);
  auto* stored = (all || packedEta) ? tree->GetBranch(allName) : nullptr;
  if (packedEta)
    require(stored && packedEta->GetEntries() == tree->GetEntries(),
            "incomplete all-eta charged record");
  std::optional<TTreeReaderValue<ULong64_t>> audited;
  if (!packedEta && (custom || (all && !stored))) {
    auto* branch = meta->GetBranch("multiplicity_audit_events");
    require(branch && branch->GetEntries() == 1,
            "requested charged activity requires multiplicity_audit_events metadata");
    audited.emplace(m, "multiplicity_audit_events");
  }
  ULong64_t count = std::stoull(arg[5]);
  const auto expected = std::stoull(arg[4]);
  require(m.Next() && read(schema) == Hadronization::kRawSchema && read(tune) == arg[3]
          && !read(campaign).empty() && read(complete) == 1 && read(total) == expected
          && read(entries) == expected && tree->GetEntries() == Long64_t(expected)
          && count && count <= expected && expected <= (1ULL << 20), "raw metadata differs");
  if (seed) require(read(*seed) >= 1 && read(*seed) <= 900000000, "invalid raw seed");
  for (const char* name : {"event_id", "event_weight", "multiplicity_primary_charged_eta10_v1",
       "multiplicity_primary_charged_eta40_v1", "heavyIndex", "heavyPdg", "heavyStatus",
       "heavyIsMeson", "heavyIsBaryon", "heavyIsFinal", "heavyOpen", "heavyCharge3", "heavyCentral", "heavyEta", "heavyPhi", "heavyPt"}) {
    auto* branch = tree->GetBranch(name);
    require(branch && branch->GetEntries() == tree->GetEntries(), "incomplete raw branch");
  }
  TTreeReader r(tree);
  std::optional<TTreeReaderValue<Int_t>> storedAll;
  std::optional<MultiplicityAudit> audit;
  std::optional<TTreeReaderValue<std::vector<double>>> charged;
  if (packedEta) charged.emplace(r, etaName);
  if (stored) {
    const auto* leaf = stored->GetLeaf(allName);
    require(stored->GetEntries() == tree->GetEntries() && leaf &&
            !leaf->GetLeafCount() && leaf->GetLenStatic() == 1 &&
            std::string(leaf->GetTypeName()) == "Int_t",
            "incomplete or incompatible multiplicity_primary_charged_all_v1");
    storedAll.emplace(r, allName);
  } else if (audited) {
    const auto available = read(*audited);
    require(available >= count && available <= expected,
            "multiplicity audit does not cover the selected event prefix");
    for (const char* name : {"multAuditParticleIndex", "multAuditPdg", "multAuditStatus",
                             "multAuditIsHeavy", "multAuditPt", "multAuditEta"}) {
      auto* branch = tree->GetBranch(name);
      require(branch && branch->GetEntries() == tree->GetEntries(),
              "missing or incomplete multiplicity audit branch");
    }
    audit.emplace(r);
  }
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
  Int_t activity{};
  UChar_t hFinal{}, hOpen{}, hSelected{};
  events.Branch("event_id",&eventId); events.Branch("weight",&w); events.Branch("a15_eta4",&mult);
  events.Branch("a15_eta1",&centralMult); heavy.Branch("pt",&hPt); heavy.Branch("selected",&hSelected);
  if (all) events.Branch("a15_all", &activity);
  if (custom) {
    events.Branch("a15_custom", &activity);
    require(TParameter<double>("a15_custom_eta_low", low).Write() > 0 &&
            TParameter<double>("a15_custom_eta_high", high).Write() > 0,
            "cannot write charged activity eta bounds");
  }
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
    if (storedAll) {
      activity = read(*storedAll);
      require(activity >= mult, "stored all-eta multiplicity is below eta4");
      if (charged) {
        const auto& values = read(*charged);
        require(values.size() == static_cast<size_t>(activity), "charged eta length differs");
        Int_t n1 = 0, n4 = 0, selectedCount = 0;
        for (double x : values) {
          require(std::isfinite(x), "invalid charged eta");
          n1 += std::abs(x) <= Hadronization::kMultiplicityEtaCentral;
          n4 += std::abs(x) <= Hadronization::kMultiplicityEtaWide;
          selectedCount += low <= x && x <= high;
        }
        require(n1 == centralMult && n4 == mult, "charged eta disagrees with finite counts");
        if (custom) activity = selectedCount;
      }
    } else if (audit) {
      activity = audit->count(low, high, centralMult, mult);
    }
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
      require(indices[j]>=0 && (!j || indices[j]>indices[j-1]) && p[j]
              && (o[j]==0 || o[j]==1) && std::isfinite(e[j]) && std::isfinite(a[j]),"invalid heavy row");
      require(f[j]==(s[j]>0), "heavy final flag disagrees with PYTHIA status");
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
  std::cout << first << '\n' << read(logical) << '\n'
            << (seed ? std::to_string(read(*seed)) : "-") << '\n' << read(campaign) << '\n';
  if (all || custom) std::cout << (charged ? etaName : stored ? allName : "multAudit") << '\n';
}
}
int main(int argc,char** argv) {
  try {
    require(argc == 10 || (argc == 11 && std::string(argv[10]) == "all") || argc == 12,
            "invalid converter arguments");
    convert(argc, argv);
    return 0;
  } catch (const std::exception& ex) {
    std::cerr << ex.what() << '\n';
    return 1;
  }
}
