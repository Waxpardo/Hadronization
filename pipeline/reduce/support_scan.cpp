// Exact-support accounting for the native ROOT collection reader.
// This is an additive input scanner; observable formulas remain in native_engine.cpp.
#include <TFile.h>
#include <TTree.h>
#include <TLeaf.h>
#include <RtypesCore.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <set>
#include <stdexcept>
#include <string>
#include <tuple>
#include <vector>

namespace {
using Key = std::pair<std::string, unsigned>;
using HeavyKey = std::tuple<std::string, unsigned, int>;
using OriginKey = std::tuple<std::string, unsigned, int, int, int>;
using ClosureKey = std::tuple<std::string, unsigned, int, int, int>;
struct Member {
  std::string tune;
  unsigned block;
  std::uint64_t events;
  std::int64_t ordinalStart = -1;
};
struct Shard {std::string path; std::map<unsigned, Member> members;
  std::map<int,std::set<int>> associates;};
struct Profile {std::string id; double trigger_min,associate_min;};
struct InputsResult {std::vector<Shard> shards; std::vector<Profile> profiles;};
struct Range {std::uint64_t first, end; unsigned local; std::uint64_t observed=0;};
struct Event {ULong64_t event_id; Double_t weight,pthat,hard_scale; Int_t a15_eta1,a15_eta4,process_code,n_mpi;};
struct Heavy {ULong64_t event_id; Int_t pdg,status,nc,ncbar,nb,nbbar,index,qc,qb,category; UChar_t final,selected,pair_eligible; Double_t pt,eta,phi;};
struct Origin {ULong64_t event_id; Int_t index,sector,origin,resolution,matched,rejected,depth;};
struct Pair {ULong64_t event_id; Int_t associate_origin,associate_category,sign,trigger,associate;
  Double_t pt_trigger,pt_associate,dphi,deta,weight; Int_t a15_eta1,a15_eta4;};
struct Trigger {ULong64_t event_id; Int_t index,sector; UInt_t rejection;};
struct PairProof {std::uint64_t events=0,triggers=0,zero=0,candidates=0,stored=0;};
struct PairCell {std::uint64_t count=0;double sumw=0,sumw2=0,sumabsw=0;
  void add(double weight){++count;sumw+=weight;sumw2+=weight*weight;sumabsw+=std::abs(weight);}}
;
struct Closure {ULong64_t event_id; Int_t coefficient,dense_category; UChar_t visible;};
struct RangeRow {ULong64_t first_id,count; UInt_t source_id;};
struct T1 {std::uint64_t hadrons=0,charm=0,beauty=0; double weighted[3]={},correction[3]={};
  void add(int nc,int nb,double weight) {
    if(nc<0||nb<0||nc+nb==0) throw std::runtime_error("natural final heavy constituent differs");
    ++hadrons; charm+=static_cast<unsigned>(nc); beauty+=static_cast<unsigned>(nb);
    const double delta[3]={weight,weight*nc,weight*nb};
    for(int i=0;i<3;++i){double adjusted=delta[i]-correction[i];double next=weighted[i]+adjusted;
      correction[i]=(next-weighted[i])-adjusted;weighted[i]=next;}
  }
};
struct Moments {std::uint64_t events=0; double sumw=0,sumw2=0,sumabsw=0,pthat=0,hard_scale=0;
  std::map<int,std::uint64_t> activity,nmpi,process;
  void add(const Event& row,bool eta1) {
    int a=eta1?row.a15_eta1:row.a15_eta4;
    if(a<0||row.n_mpi<0||!std::isfinite(row.weight)||!std::isfinite(row.pthat)||
       !std::isfinite(row.hard_scale)) throw std::runtime_error("exact event accounting field differs");
    ++events;sumw+=row.weight;sumw2+=row.weight*row.weight;sumabsw+=std::abs(row.weight);
    ++activity[a];++nmpi[row.n_mpi];++process[row.process_code];
    pthat+=row.pthat;hard_scale+=row.hard_scale;
  }
};
struct Diag {std::uint64_t natural=0,charm=0,beauty=0,strict=0;
  double natural_w=0,charm_w=0,beauty_w=0,strict_w=0;};
struct Group {std::uint64_t rows=0;double weighted=0;};
struct Boundary {std::string tune;unsigned block;int pdg;double pt,eta,phi,weight;};

template<class T> void Bind(TTree* tree,const char* name,const char* type,T* destination){
  TLeaf* leaf=tree->GetLeaf(name);
  if(!leaf||std::string(leaf->GetTypeName())!=type||tree->SetBranchAddress(name,destination)<0)
    throw std::runtime_error(std::string("required exact support field/type differs: ")+tree->GetName()+"."+name);
}
TTree* Tree(TFile& file,const char* name){auto* tree=file.Get<TTree>(name);
  if(!tree)throw std::runtime_error(std::string("required exact support tree absent: ")+name);
  return tree;}
InputsResult Inputs(const std::string& path){
  std::ifstream in(path);if(!in)throw std::runtime_error("support map absent");
  InputsResult result; auto& shards=result.shards;std::string tag;
  while(in>>tag){
    if(tag=="SHARD"){
      std::string name;in>>name;
      if(!in||name.find('\t')!=std::string::npos)
        throw std::runtime_error("support shard locator differs");
      shards.push_back({name,{}, {}});
    }
    else if(tag=="PROFILE"){
      std::string id;double trigger,associate;in>>id>>trigger>>associate;
      if(!in||!shards.empty()||id.empty()||!std::isfinite(trigger)||
         !std::isfinite(associate)||trigger < -1.||associate < -1.||
         (trigger < 0.) != (associate < 0.)||
         (trigger >= 0. && trigger < associate)||
         std::any_of(result.profiles.begin(),result.profiles.end(),
           [&](const Profile& p){return p.id==id;}))
        throw std::runtime_error("support profile differs");
      result.profiles.push_back({id,trigger,associate});
    }
    else if(tag=="MEMBER" || tag=="ORDINAL_MEMBER"){
      if(shards.empty())throw std::runtime_error("support member precedes shard");
      unsigned local,block;std::string tune;std::uint64_t events;in>>local>>tune>>block>>events;
      std::int64_t start = -1;
      const bool ordinal = tag == "ORDINAL_MEMBER";
      if (ordinal) in >> start;
      if(!in || tune.empty() || (block == 0) != ordinal || events == 0 ||
         (ordinal && (start < 0 || start >= 1000000000 || events > 1000000000ULL - start)) ||
         !shards.back().members.emplace(local,Member{tune,block,events,start}).second)
        throw std::runtime_error("repeated/invalid support source");
    } else if(tag=="ASSOCIATE"){
      int sector,pdg;in>>sector>>pdg;
      if(shards.empty()||!in||(sector!=4&&sector!=5)||pdg==0||
         !shards.back().associates[sector].insert(pdg).second)
        throw std::runtime_error("support associate registry differs");
    } else throw std::runtime_error("support map record differs");
  }
  if(shards.empty())throw std::runtime_error("support map has no shards");
  return result;
}
void Scan(const std::vector<Shard>& shards,bool eta1,const std::string& output,
          bool verifyPairs,bool familyReconstructed,const std::string& triggerMode,
          const std::vector<Profile>& profiles){
  std::map<Key,Moments> moments;std::map<HeavyKey,T1> t1;std::map<Key,Diag> diagnostics;
  std::map<OriginKey,Group> origins;std::map<ClosureKey,Group> closures;
  std::vector<Boundary> boundaries;
  std::map<std::string,std::uint64_t> upper;
  std::map<Key,PairProof> pairProofs;
  std::map<std::tuple<std::string,unsigned,int,int>,std::uint64_t> pairCounts;
  std::map<std::tuple<std::string,unsigned,int,int,int,int,int>,PairCell> pairCells;
  std::map<std::tuple<std::string,std::string,unsigned,int,int>,PairCell> profileTriggers;
  std::map<std::tuple<std::string,std::string,unsigned,int,int,int,int,int>,PairCell> profilePairs;
  std::ofstream out(output);if(!out)throw std::runtime_error("support output cannot create");
  out<<std::hexfloat<<"hadronization_support_scan_v2\n";
  std::uint64_t opened=0;
  for(const auto& shard:shards){
    if(verifyPairs&&(shard.associates.size()!=2||shard.associates.at(4).empty()||
                    shard.associates.at(5).empty()))
      throw std::runtime_error("all-selected pair registry is absent");
    TFile file(shard.path.c_str(),"READ");if(file.IsZombie())throw std::runtime_error("support ROOT cannot open");
    ++opened;
    TTree *events=Tree(file,"events"),*heavy=Tree(file,"heavy"),*pairs=Tree(file,"pairs"),
          *closure=Tree(file,"closure"),*ranges=Tree(file,"event_ranges");
    upper["activity"]+=static_cast<std::uint64_t>(events->GetEntries());
    upper["triggers"]+=static_cast<std::uint64_t>(Tree(file,"triggers")->GetEntries());
    upper["pairs"]+=static_cast<std::uint64_t>(pairs->GetEntries());
    upper["kinematics"]+=static_cast<std::uint64_t>(heavy->GetEntries());
    RangeRow rr{};Bind(ranges,"first_id","ULong64_t",&rr.first_id);
    Bind(ranges,"count","ULong64_t",&rr.count);Bind(ranges,"source_id","UInt_t",&rr.source_id);
    std::vector<Range> intervals;std::map<unsigned,bool> seen;
    for(Long64_t i=0;i<ranges->GetEntries();++i){ranges->GetEntry(i);
      auto found=shard.members.find(rr.source_id);
      if(found==shard.members.end()||seen[rr.source_id]||rr.count!=found->second.events||
         rr.first_id+rr.count<rr.first_id)throw std::runtime_error("support source range differs/repeats");
      seen[rr.source_id]=true;intervals.push_back({rr.first_id,rr.first_id+rr.count,rr.source_id,0});
    }
    if(seen.size()!=shard.members.size())throw std::runtime_error("support source range missing");
    if (std::any_of(shard.members.begin(), shard.members.end(),
                    [](const auto& item){ return item.second.ordinalStart >= 0; })) {
      TTree* assignments = Tree(file, "source_blocks");
      UInt_t sourceId{}, assignmentId{}, block{};
      Bind(assignments, "source_id", "UInt_t", &sourceId);
      Bind(assignments, "assignment_id", "UInt_t", &assignmentId);
      Bind(assignments, "block", "UInt_t", &block);
      if (assignments->GetEntries() != static_cast<Long64_t>(shard.members.size()))
        throw std::runtime_error("support event-assignment cardinality differs");
      for (Long64_t i = 0; i < assignments->GetEntries(); ++i) {
        if (assignments->GetEntry(i) <= 0 || sourceId != static_cast<UInt_t>(i))
          throw std::runtime_error("support event-assignment order differs");
        const auto& member = shard.members.at(sourceId);
        if (member.ordinalStart < 0 || block != 0 ||
            assignmentId != static_cast<UInt_t>(member.ordinalStart + 1))
          throw std::runtime_error("support event assignment differs from pinned member");
        for (unsigned group = 1; group <= 10; ++group) {
          const Key key{member.tune, group};
          moments.try_emplace(key);
          diagnostics.try_emplace(key);
          if (verifyPairs) pairProofs.try_emplace(key);
        }
      }
      assignments->ResetBranchAddresses();
    }
    std::sort(intervals.begin(),intervals.end(),[](auto& a,auto& b){return a.first<b.first;});
    for(std::size_t i=1;i<intervals.size();++i)if(intervals[i-1].end>intervals[i].first)
      throw std::runtime_error("support source ranges overlap");
    Event ev{};Bind(events,"event_id","ULong64_t",&ev.event_id);
    Bind(events,"weight","Double_t",&ev.weight);Bind(events,"a15_eta1","Int_t",&ev.a15_eta1);
    Bind(events,"a15_eta4","Int_t",&ev.a15_eta4);Bind(events,"process_code","Int_t",&ev.process_code);
    Bind(events,"n_mpi","Int_t",&ev.n_mpi);Bind(events,"pthat","Double_t",&ev.pthat);
    Bind(events,"hard_scale","Double_t",&ev.hard_scale);
    Heavy h{};Bind(heavy,"event_id","ULong64_t",&h.event_id);Bind(heavy,"pdg","Int_t",&h.pdg);
    Bind(heavy,"status","Int_t",&h.status);Bind(heavy,"nc","Int_t",&h.nc);
    Bind(heavy,"ncbar","Int_t",&h.ncbar);Bind(heavy,"nb","Int_t",&h.nb);
    Bind(heavy,"nbbar","Int_t",&h.nbbar);Bind(heavy,"final","UChar_t",&h.final);
    Bind(heavy,"selected","UChar_t",&h.selected);Bind(heavy,"pt","Double_t",&h.pt);
    Bind(heavy,"eta","Double_t",&h.eta);Bind(heavy,"phi","Double_t",&h.phi);
    if(verifyPairs){
      Bind(heavy,"heavy_index","Int_t",&h.index);
      Bind(heavy,"qc","Int_t",&h.qc);Bind(heavy,"qb","Int_t",&h.qb);
      if(familyReconstructed){
        Bind(heavy,"category","Int_t",&h.category);
        Bind(heavy,"pair_eligible","UChar_t",&h.pair_eligible);
      }
    }
    Pair pair{};Bind(pairs,"event_id","ULong64_t",&pair.event_id);
    Bind(pairs,"associate_origin","Int_t",&pair.associate_origin);
    Bind(pairs,"associate_category","Int_t",&pair.associate_category);
    Bind(pairs,"sign","Int_t",&pair.sign);
    TTree* triggers=verifyPairs?Tree(file,"triggers"):nullptr;
    TTree* originTree=familyReconstructed?Tree(file,"origins"):nullptr;Trigger trigger{};Origin origin{};
    if(verifyPairs){
      Bind(triggers,"event_id","ULong64_t",&trigger.event_id);
      Bind(triggers,"heavy_index","Int_t",&trigger.index);
      Bind(triggers,"sector","Int_t",&trigger.sector);
      Bind(triggers,"rejection_mask","UInt_t",&trigger.rejection);
      Bind(pairs,"trigger_heavy_index","Int_t",&pair.trigger);
      Bind(pairs,"associate_heavy_index","Int_t",&pair.associate);
      Bind(pairs,"trigger_pt","Double_t",&pair.pt_trigger);
      Bind(pairs,"associate_pt","Double_t",&pair.pt_associate);
      Bind(pairs,"dphi","Double_t",&pair.dphi);Bind(pairs,"deta","Double_t",&pair.deta);
      Bind(pairs,"weight","Double_t",&pair.weight);
      Bind(pairs,"a15_eta1","Int_t",&pair.a15_eta1);
      Bind(pairs,"a15_eta4","Int_t",&pair.a15_eta4);
      if(familyReconstructed){
        Bind(originTree,"event_id","ULong64_t",&origin.event_id);
        Bind(originTree,"heavy_index","Int_t",&origin.index);
        Bind(originTree,"sector","Int_t",&origin.sector);
        Bind(originTree,"origin","Int_t",&origin.origin);
        Bind(originTree,"resolution","Int_t",&origin.resolution);
        Bind(originTree,"matched_hard","Int_t",&origin.matched);
        Bind(originTree,"rejected_hard","Int_t",&origin.rejected);
        Bind(originTree,"depth","Int_t",&origin.depth);
      }
    }
    Closure cl{};Bind(closure,"event_id","ULong64_t",&cl.event_id);
    Bind(closure,"coefficient","Int_t",&cl.coefficient);
    Bind(closure,"dense_category","Int_t",&cl.dense_category);
    Bind(closure,"visible","UChar_t",&cl.visible);
    Long64_t hi=0,pi=0,ci=0,ti=0,oi=0;
    auto next_h=[&](){if(hi<heavy->GetEntries()){heavy->GetEntry(hi++);return true;}return false;};
    auto next_p=[&](){if(pi<pairs->GetEntries()){pairs->GetEntry(pi++);return true;}return false;};
    auto next_c=[&](){if(ci<closure->GetEntries()){closure->GetEntry(ci++);return true;}return false;};
    auto next_t=[&](){if(triggers&&ti<triggers->GetEntries()){triggers->GetEntry(ti++);return true;}return false;};
    auto next_o=[&](){if(originTree&&oi<originTree->GetEntries()){originTree->GetEntry(oi++);return true;}return false;};
    bool has_h=next_h(),has_p=next_p(),has_c=next_c();
    bool has_t=next_t(),has_o=next_o();
    std::size_t range_at=0;ULong64_t previous=0;bool first=true;
    for(Long64_t i=0;i<events->GetEntries();++i){events->GetEntry(i);
      if((!first&&ev.event_id<=previous)||!std::isfinite(ev.weight))
        throw std::runtime_error("support event order/weight differs");
      first=false;previous=ev.event_id;
      while(range_at<intervals.size()&&ev.event_id>=intervals[range_at].end)++range_at;
      if(range_at==intervals.size()||ev.event_id<intervals[range_at].first)
        throw std::runtime_error("support event lacks source range");
      auto& range=intervals[range_at];
      const auto& source=shard.members.at(range.local);
      const bool ordinal = source.ordinalStart >= 0;
      if (ordinal && (ev.weight != 1.0 || ev.event_id != range.first + range.observed))
        throw std::runtime_error("support event weight or exact ordinal differs");
      const struct { const std::string& tune; unsigned block; } member{
        source.tune, ordinal ? 1U + static_cast<unsigned>(
            (source.ordinalStart + range.observed) % 10) : source.block};
      ++range.observed;
      Key key{member.tune,member.block};
      moments[key].add(ev,eta1);
      if((has_p&&pair.event_id<ev.event_id)||(has_c&&cl.event_id<ev.event_id)||
         (has_h&&h.event_id<ev.event_id)||(has_t&&trigger.event_id<ev.event_id)||
         (has_o&&origin.event_id<ev.event_id))
        throw std::runtime_error("orphan/out-of-order support row");
      while(has_c&&cl.event_id==ev.event_id){
        auto& group=closures[{member.tune,member.block,cl.dense_category,
                              static_cast<int>(cl.visible!=0),cl.coefficient}];
        ++group.rows;group.weighted+=ev.weight*cl.coefficient;has_c=next_c();}
      std::map<int,Heavy> particles;
      while(has_h&&h.event_id==ev.event_id){
        if(verifyPairs&&!particles.emplace(h.index,h).second)
          throw std::runtime_error("duplicate exact heavy index");
        if(h.final){
          int nc=h.nc+h.ncbar,nb=h.nb+h.nbbar;
          if(nc<0||nb<0)throw std::runtime_error("T1 negative heavy constituent count");
          auto& d=diagnostics[key];++d.natural;d.natural_w+=ev.weight;
          d.charm+=static_cast<unsigned>(nc);d.charm_w+=ev.weight*nc;
          d.beauty+=static_cast<unsigned>(nb);d.beauty_w+=ev.weight*nb;
          if(h.selected&&h.status>=81&&h.status<=89&&h.pt>.15&&std::abs(h.eta)<=4.){
            ++d.strict;d.strict_w+=ev.weight;}
          t1[{member.tune,member.block,h.pdg}].add(nc,nb,ev.weight);
          if(h.selected&&h.status>=81&&h.status<=89&&h.pt==.15&&std::abs(h.eta)<=4.)
            boundaries.push_back({member.tune,member.block,h.pdg,h.pt,h.eta,h.phi,ev.weight});
        }
        has_h=next_h();
      }
      std::map<std::pair<int,int>,int> expectedPairs;
      std::set<int> acceptedTriggers;
      std::map<int,int> triggerSectors;
      std::map<std::pair<int,int>,Origin> originMap;
      if(verifyPairs){
        while(familyReconstructed&&has_o&&origin.event_id==ev.event_id){
          const bool selected=origin.origin==1&&origin.resolution==1&&origin.matched>=0&&
            origin.rejected==-1&&origin.depth>=1;
          const bool resolved=origin.origin>=2&&origin.origin<=4&&origin.resolution==1&&
            origin.matched==-1&&origin.rejected==-1&&origin.depth>=1;
          const bool unresolved=origin.origin==0&&origin.resolution>=2&&origin.resolution<=6&&
            origin.matched==-1&&origin.depth>=-1&&
            ((origin.resolution==5&&origin.rejected>=0)||
             (origin.resolution>=2&&origin.resolution<=4&&origin.rejected==-1)||
             origin.resolution==6);
          const bool inactive=origin.origin==0&&origin.resolution==0&&
            origin.matched==-1&&origin.rejected==-1&&origin.depth==-1;
          if((origin.sector!=4&&origin.sector!=5)||
             (!selected&&!resolved&&!unresolved&&!inactive)||
             !originMap.emplace(std::make_pair(origin.index,origin.sector),origin).second)
            throw std::runtime_error("family support origin decision differs");
          has_o=next_o();
        }
        auto& proof=pairProofs[key];++proof.events;
        if(!triggerMode.empty()){
          std::map<int,Trigger> cached;
          while(has_t&&trigger.event_id==ev.event_id){
            if(!cached.emplace(trigger.index,trigger).second)
              throw std::runtime_error("duplicate exact trigger candidate");
            has_t=next_t();
          }
          std::size_t candidates=0;
          for(const auto& [index,t]:particles){
            const int absolute=std::abs(t.pdg);
            const int sector=(absolute==411||absolute==421||absolute==4122)?4:
                (absolute==511||absolute==521||absolute==5122)?5:0;
            if(!sector)continue;
            ++candidates;
            const auto found=originMap.find({index,sector});
            if(found==originMap.end())throw std::runtime_error("trigger origin absent from exact support");
            const auto& to=found->second;
            const int charge=sector==4?t.qc:t.qb;
            unsigned mask=(!t.final?1U:0U)|
              (!t.selected||t.status<81||t.status>89?2U:0U)|
              (to.origin!=1||to.resolution!=1||to.matched<0||to.rejected!=-1?4U:0U)|
              (std::abs(charge)!=1?8U:0U);
            const auto cachedRow=cached.find(index);
            if(cachedRow==cached.end()||cachedRow->second.sector!=sector||
               cachedRow->second.rejection!=mask)
              throw std::runtime_error("historical trigger cache differs from exact support");
            if(!t.final||std::abs(t.eta)>4.||t.pt<0||
               (triggerMode=="historical_hard_root"&&mask!=0))continue;
            ++pairProofs[key].triggers;
            for(const auto& profile:profiles)
              if(t.pt>=profile.trigger_min)
                profileTriggers[{profile.id,member.tune,member.block,
                  eta1?ev.a15_eta1:ev.a15_eta4,t.pdg}].add(ev.weight);
            std::uint64_t partners=0;
            for(const auto& [associateIndex,a]:particles){
              const int aq=sector==4?a.qc:a.qb;
              if(associateIndex==index||!a.final||a.status<81||a.status>89||
                 std::abs(a.eta)>4.||aq==0||
                 !shard.associates.at(sector).count(a.pdg))continue;
              const auto ao=originMap.find({associateIndex,sector});
              if(ao==originMap.end()||ao->second.resolution==0)
                throw std::runtime_error("associate origin absent from exact support");
              const int sign=charge*aq<0?-1:1;
              if(!expectedPairs.emplace(std::make_pair(index,associateIndex),sign).second)
                throw std::runtime_error("duplicate all-origin exact pair");
              ++pairProofs[key].candidates;++partners;
              constexpr double piValue=3.14159265358979323846;
              const double dphi=std::fmod(t.phi-a.phi+2.5*piValue,2.*piValue)-.5*piValue;
              const int dphiBin=std::min(99,std::max(0,static_cast<int>(
                std::floor(100.*(dphi+.5*piValue)/(2.*piValue)))));
              pairCells[{member.tune,member.block,eta1?ev.a15_eta1:ev.a15_eta4,
                t.pdg,a.pdg,sign,dphiBin}].add(ev.weight);
              for(const auto& profile:profiles)
                if(profile.id!="inclusive"&&t.pt>=profile.trigger_min&&
                   a.pt>=profile.associate_min)
                  profilePairs[{profile.id,member.tune,member.block,
                    eta1?ev.a15_eta1:ev.a15_eta4,t.pdg,a.pdg,sign,dphiBin}].add(ev.weight);
              ++pairCounts[{member.tune,member.block,t.pdg,a.pdg}];
              auto& group=origins[{member.tune,member.block,
                ao->second.origin==0?5:ao->second.origin,a.category,sign}];
              ++group.rows;group.weighted+=ev.weight;
            }
            if(!partners)++pairProofs[key].zero;
          }
          if(candidates!=cached.size())
            throw std::runtime_error("exact trigger candidate coverage differs");
        }
        while(triggerMode.empty()&&has_t&&trigger.event_id==ev.event_id){
          if(!trigger.rejection){
            const auto& t=particles.at(trigger.index);
            const int charge=trigger.sector==4?t.qc:t.qb;
            if((trigger.sector!=4&&trigger.sector!=5)||!t.final||!t.selected||
               t.status<81||t.status>89||std::abs(charge)!=1||
               !acceptedTriggers.insert(trigger.index).second)
              throw std::runtime_error("all-selected trigger identity differs");
            triggerSectors.emplace(trigger.index,trigger.sector);
            const auto triggerOrigin=originMap.find({trigger.index,trigger.sector});
            if(familyReconstructed&&(triggerOrigin==originMap.end()||
                                     triggerOrigin->second.origin!=1))
              throw std::runtime_error("family support trigger provenance differs");
            if(std::abs(t.eta)<=4.){
              ++proof.triggers;std::uint64_t partners=0;
              for(const auto& profile:profiles)
                if(t.pt>=profile.trigger_min)
                  profileTriggers[{profile.id,member.tune,member.block,
                    eta1?ev.a15_eta1:ev.a15_eta4,t.pdg}].add(ev.weight);
              for(const auto& [index,a]:particles){
                const int aq=trigger.sector==4?a.qc:a.qb;
                if(index==trigger.index||!a.final||
                   (!familyReconstructed&&!a.selected)||a.status<81||
                   a.status>89||std::abs(a.eta)>4.||aq==0||
                   !shard.associates.at(trigger.sector).count(a.pdg))continue;
                const auto associateOrigin=originMap.find({index,trigger.sector});
                const bool mandatoryOrigin=associateOrigin!=originMap.end()&&
                  !((associateOrigin->second.origin==0&&
                     associateOrigin->second.resolution==0));
                if(familyReconstructed&&!mandatoryOrigin)
                  throw std::runtime_error("family support associate provenance differs");
                if(!expectedPairs.emplace(std::make_pair(trigger.index,index),
                    charge*aq<0?-1:1).second)
                  throw std::runtime_error("duplicate all-selected candidate");
                ++proof.candidates;++partners;
                constexpr double piValue=3.14159265358979323846;
                const double dphi=std::fmod(t.phi-a.phi+2.5*piValue,2.*piValue)-.5*piValue;
                const int dphiBin=std::min(99,std::max(0,static_cast<int>(
                  std::floor(100.*(dphi+.5*piValue)/(2.*piValue)))));
                pairCells[{member.tune,member.block,eta1?ev.a15_eta1:ev.a15_eta4,
                  t.pdg,a.pdg,charge*aq<0?-1:1,dphiBin}].add(ev.weight);
                for(const auto& profile:profiles)
                  if(profile.id!="inclusive"&&t.pt>=profile.trigger_min&&
                     a.pt>=profile.associate_min)
                    profilePairs[{profile.id,member.tune,member.block,
                      eta1?ev.a15_eta1:ev.a15_eta4,t.pdg,a.pdg,
                      charge*aq<0?-1:1,dphiBin}].add(ev.weight);
                ++pairCounts[{member.tune,member.block,t.pdg,a.pdg}];
              }
              if(!partners)++proof.zero;
            }
          }
          has_t=next_t();
        }
      }
      std::set<std::pair<int,int>> observedPairs;
      while(has_p&&pair.event_id==ev.event_id){
        if(verifyPairs){
          const auto identity=std::make_pair(pair.trigger,pair.associate);
          const auto expected=expectedPairs.find(identity);
          if(expected!=expectedPairs.end()){
            const auto& t=particles.at(pair.trigger);const auto& a=particles.at(pair.associate);
            constexpr double piValue=3.14159265358979323846;
            const double dphi=std::fmod(t.phi-a.phi+2.5*piValue,2.*piValue)-.5*piValue;
            if(!observedPairs.insert(identity).second||pair.sign!=expected->second||
               pair.pt_trigger!=t.pt||pair.pt_associate!=a.pt||pair.dphi!=dphi||
               pair.deta!=t.eta-a.eta||pair.weight!=ev.weight||
               pair.a15_eta1!=ev.a15_eta1||pair.a15_eta4!=ev.a15_eta4||
               (familyReconstructed&&pair.associate_category!=a.category))
              throw std::runtime_error("all-selected pair duplicate/cache/sign mismatch: event="+
                std::to_string(ev.event_id)+" associate="+std::to_string(a.pdg));
            if(!familyReconstructed)++pairProofs[key].stored;
          }
        }
        if(triggerMode.empty()){
          auto& group=origins[{member.tune,member.block,pair.associate_origin,
                               pair.associate_category,pair.sign}];
          ++group.rows;group.weighted+=ev.weight;
        }
        has_p=next_p();
      }
      if(verifyPairs&&!familyReconstructed&&observedPairs.size()!=expectedPairs.size())
        for(const auto& [identity,sign]:expectedPairs){
          (void)sign;
          if(!observedPairs.count(identity))
            throw std::runtime_error("missing all-selected pair: event="+std::to_string(ev.event_id)+
              " trigger="+std::to_string(particles.at(identity.first).pdg)+
              " associate="+std::to_string(particles.at(identity.second).pdg));
        }
      if(verifyPairs&&familyReconstructed)pairProofs[key].stored+=expectedPairs.size();
    }
    if(has_h||has_p||has_c||has_t||has_o)throw std::runtime_error("support rows remain after final event");
    for(const auto& range:intervals)if(range.observed!=range.end-range.first)
      throw std::runtime_error("support source exposure differs");
    // Natural keys may recur in later shards. Bound the exact-row accumulator
    // to one source shard and retain each sorted run for a streaming merge.
    out<<"PART_BEGIN\t"<<(opened-1)<<'\n';
    for(const auto& [key,cell]:pairCells)out<<"PAIR_CELL\t"<<std::get<0>(key)<<'\t'
      <<std::get<1>(key)<<'\t'<<std::get<2>(key)<<'\t'<<std::get<3>(key)<<'\t'
      <<std::get<4>(key)<<'\t'<<std::get<5>(key)<<'\t'<<std::get<6>(key)<<'\t'
      <<cell.count<<'\t'<<cell.sumw<<'\t'<<cell.sumw2<<'\t'<<cell.sumabsw<<'\n';
    for(const auto& [key,cell]:profileTriggers)
      out<<"PROFILE_TRIGGER_CELL\t"<<std::get<0>(key)<<'\t'<<std::get<1>(key)<<'\t'
        <<std::get<2>(key)<<'\t'<<std::get<3>(key)<<'\t'<<std::get<4>(key)<<'\t'
        <<cell.count<<'\t'<<cell.sumw<<'\t'<<cell.sumw2<<'\t'<<cell.sumabsw<<'\n';
    for(const auto& [key,cell]:profilePairs)
      out<<"PROFILE_PAIR_CELL\t"<<std::get<0>(key)<<'\t'<<std::get<1>(key)<<'\t'
        <<std::get<2>(key)<<'\t'<<std::get<3>(key)<<'\t'<<std::get<4>(key)<<'\t'
        <<std::get<5>(key)<<'\t'<<std::get<6>(key)<<'\t'<<std::get<7>(key)<<'\t'
        <<cell.count<<'\t'<<cell.sumw<<'\t'<<cell.sumw2<<'\t'<<cell.sumabsw<<'\n';
    out<<"PART_END\t"<<(opened-1)<<'\n';
    if(!out)throw std::runtime_error("support partition write failed");
    pairCells.clear();profileTriggers.clear();profilePairs.clear();
  }
  if(familyReconstructed){upper["pairs"]=0;for(const auto& [key,p]:pairProofs){
    (void)key;upper["pairs"]+=p.candidates;}}
  out<<"OPEN\t"<<opened<<'\n';
  for(const auto& profile:profiles)
    out<<"PROFILE_SPEC\t"<<profile.id<<'\t'<<profile.trigger_min<<'\t'
      <<profile.associate_min<<'\n';
  for(const auto& [name,count]:upper)out<<"UPPER\t"<<name<<'\t'<<count<<'\n';
  for(const auto& [key,p]:pairProofs)out<<"PAIR_PROOF\t"<<key.first<<'\t'<<key.second<<'\t'
    <<p.events<<'\t'<<p.triggers<<'\t'<<p.zero<<'\t'<<p.candidates<<'\t'<<p.stored<<'\n';
  for(const auto& [key,count]:pairCounts)out<<"PAIR_COUNT\t"<<std::get<0>(key)<<'\t'
    <<std::get<1>(key)<<'\t'<<std::get<2>(key)<<'\t'<<std::get<3>(key)<<'\t'<<count<<'\n';
  for(const auto& [key,m]:moments){
    out<<"MOMENT\t"<<key.first<<'\t'<<key.second<<'\t'<<m.events<<'\t'
       <<m.sumw<<'\t'<<m.sumw2<<'\t'<<m.sumabsw<<'\t'<<m.pthat<<'\t'<<m.hard_scale<<'\n';
    for(const auto& [a,n]:m.activity)out<<"ACTIVITY\t"<<key.first<<'\t'<<key.second<<'\t'<<a<<'\t'<<n<<'\n';
    for(const auto& [a,n]:m.nmpi)out<<"NMPI\t"<<key.first<<'\t'<<key.second<<'\t'<<a<<'\t'<<n<<'\n';
    for(const auto& [a,n]:m.process)out<<"PROCESS\t"<<key.first<<'\t'<<key.second<<'\t'<<a<<'\t'<<n<<'\n';
  }
  for(const auto& [key,x]:t1)out<<"T1\t"<<std::get<0>(key)<<'\t'<<std::get<1>(key)<<'\t'
    <<std::get<2>(key)<<'\t'<<x.hadrons<<'\t'<<x.charm<<'\t'<<x.beauty<<'\t'
    <<x.weighted[0]<<'\t'<<x.weighted[1]<<'\t'<<x.weighted[2]<<'\n';
  for(const auto& [key,x]:diagnostics)out<<"DIAG\t"<<key.first<<'\t'<<key.second<<'\t'
    <<x.natural<<'\t'<<x.natural_w<<'\t'<<x.charm<<'\t'<<x.charm_w<<'\t'
    <<x.beauty<<'\t'<<x.beauty_w<<'\t'<<x.strict<<'\t'<<x.strict_w<<'\n';
  for(const auto& [key,x]:origins)out<<"ORIGIN\t"<<std::get<0>(key)<<'\t'<<std::get<1>(key)<<'\t'
    <<std::get<2>(key)<<'\t'<<std::get<3>(key)<<'\t'<<std::get<4>(key)<<'\t'
    <<x.rows<<'\t'<<x.weighted<<'\n';
  for(const auto& [key,x]:closures)out<<"CLOSURE\t"<<std::get<0>(key)<<'\t'<<std::get<1>(key)<<'\t'
    <<std::get<2>(key)<<'\t'<<std::get<3>(key)<<'\t'<<std::get<4>(key)<<'\t'
    <<x.rows<<'\t'<<x.weighted<<'\n';
  for(const auto& x:boundaries)out<<"BOUNDARY\t"<<x.tune<<'\t'<<x.block<<'\t'
    <<x.pdg<<'\t'<<x.pt<<'\t'<<x.eta<<'\t'<<x.phi<<'\t'<<x.weight<<'\n';
  out<<"END\n";if(!out)throw std::runtime_error("support output write failed");
}
} // namespace

int main(int argc,char** argv){
  try{if(argc!=4&&argc!=5)throw std::runtime_error("usage: support-scan map eta1|eta4 output [all-selected|family-reconstructed|family-all-origins|family-historical-hard-root]");
    const std::string field=argv[2];if(field!="eta1"&&field!="eta4")
      throw std::runtime_error("support activity field differs");
    const std::string policy=argc==5?argv[4]:"";
    if(!policy.empty()&&policy!="all-selected"&&policy!="family-reconstructed"&&
       policy!="family-all-origins"&&policy!="family-historical-hard-root")
      throw std::runtime_error("support pair policy differs");
    const std::string triggerMode=policy=="family-all-origins"?"all_origins":
        policy=="family-historical-hard-root"?"historical_hard_root":"";
    const auto input=Inputs(argv[1]);
    Scan(input.shards,field=="eta1",argv[3],!policy.empty(),
         policy=="family-reconstructed"||!triggerMode.empty(),triggerMode,
         input.profiles);return 0;
  }catch(const std::exception& error){std::cerr<<"ERROR: "<<error.what()<<'\n';return 2;}
}
