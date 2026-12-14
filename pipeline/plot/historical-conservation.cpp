#include "TFile.h"
#include "TTree.h"
#include "TBranch.h"
#include "TLeaf.h"
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <limits>
#include <set>
#include <stdexcept>
#include <string>
#include <tuple>
#include <vector>

using Key = std::tuple<std::string,std::string,int,int,int,int,int,int>;
using std::string;
void require(bool ok,const string& why) { if (!ok) throw std::runtime_error(why); }
struct Reader {
    TTree* tree=nullptr;
    string profile,tune;
    string* p=&profile;
    string* t=&tune;
    int block=0, activity=0, trigger=0, associate=0, sign=0, phi=0;
    double count=0,sumw2=0;
    std::vector<TBranch*> branches;
    Key previous;
    string name;
    template<class T> void bind(const char* field,const char* cls,const char* type,T* address) {
        TBranch* b=tree->GetBranch(field);
        const string label=name+"."+field;
        require(b && string(b->GetClassName())==cls && b->GetEntries()==tree->GetEntries(),label+" shape/cardinality");
        TLeaf* l=b->GetLeaf(field);
        string title=string(cls)=="string" ? string(field) : string(field)+(string(type)=="Int_t"?"/I":"/D");
        require(l && string(b->GetTitle())==title && b->GetListOfLeaves()->GetEntries()==1 && !l->GetLeafCount()
                && l->GetLenStatic()==1 && string(l->GetTypeName())==type,label+" leaf shape/type");
        require(tree->SetBranchAddress(field,address)==TTree::kMatch,label+" binding");
        branches.push_back(b);
    }
    Reader(TFile& f,const string& id,Long64_t expected):name(string(f.GetName())+":"+id){
        require(!f.IsZombie() && !f.TestBit(TFile::kRecovered),name+" invalid ROOT");
        f.GetObject(id.c_str(),tree);require(tree && tree->GetEntries()==expected,name+" tree count");
        bool pairs=id=="pair_primitives", triggers=id=="trigger_primitives";
        if(pairs || triggers) bind("profile_id","string","string",&p);
        bind("tune_id","string","string",&t);bind("block","","Int_t",&block);bind("activity_bin","","Int_t",&activity);
        if (pairs || triggers) bind("trigger_pdg","","Int_t",&trigger);
        if(pairs){bind("associate_pdg","","Int_t",&associate);bind("sign","","Int_t",&sign);bind("dphi_bin","","Int_t",&phi);}
        bind("count","","Double_t",&count);bind("sumw2","","Double_t",&sumw2);
        require(int(branches.size())==tree->GetListOfBranches()->GetEntries(),name+" branch set");
    }
    Reader(const Reader&)=delete;
    ~Reader(){if(tree)tree->ResetBranchAddresses();}
    void read(Long64_t i){
        for (auto* b:branches) if(b->GetEntry(i)<=0) throw std::runtime_error(string(b->GetName())+" unreadable entry "+std::to_string(i));
        Key k{*p,*t,block,activity,trigger,associate,sign,phi};
        if(i && !(previous<k))throw std::runtime_error(name+" duplicate/disordered row "+std::to_string(i));
        previous=std::move(k);
        if(!std::isfinite(count)||!std::isfinite(sumw2))throw std::runtime_error(name+" nonfinite additive value");
    }
};
int main(int argc,char** argv){
    try{
        require(argc==7,"domain and row counts required");
        std::filesystem::path dir=argv[1];std::set<int> allowed,seen;
        std::ifstream domain(argv[2]);int pdg;
        while(domain>>pdg)require(allowed.insert(pdg).second,"duplicate signed domain");
        require(domain.eof()&&!allowed.empty(),"invalid signed domain");
        const auto n=std::stoll(argv[3]),m=std::stoll(argv[4]),a=std::stoll(argv[5]),t=std::stoll(argv[6]);
        require(n>=0 && n==m && a>=0 && t>=0,"pair cardinality or shared count");
        TFile fine((dir/"paper-fine.root").c_str(),"READ"),family((dir/"families.root").c_str(),"READ");
        Reader f(fine,"pair_primitives",n),g(family,"pair_primitives",m);
        for(Long64_t i=0;i<n;++i){
            f.read(i);g.read(i);
            if(!allowed.count(f.associate))throw std::runtime_error("undeclared fine species");
            if(f.previous!=g.previous)throw std::runtime_error("pair key differs at "+std::to_string(i));
            if(0.0+f.count!=g.count || 0.0+f.sumw2!=g.sumw2)throw std::runtime_error("additive conservation differs at "+std::to_string(i));
            seen.insert(f.associate);
        }
        TFile shared((dir/"shared.root").c_str(),"READ");
        Reader activity(shared,"activity_primitives",a),triggers(shared,"trigger_primitives",t);
        for(Long64_t i=0;i<a;++i)activity.read(i);
        for(Long64_t i=0;i<t;++i)triggers.read(i);
        std::cout<<"{\"pair_rows_each\":"<<n<<",\"activity_rows\":"<<a<<",\"trigger_rows\":"<<t
                 <<",\"declared_species\":"<<allowed.size()<<",\"observed_species\":"<<seen.size()<<"}\n";
    }catch(const std::exception& e){std::cerr<<e.what()<<"\n";return 2;}
}
