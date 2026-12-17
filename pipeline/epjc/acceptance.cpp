// Build with: c++ $(root-config --cflags) acceptance.cpp $(root-config --libs) -o acceptance
#include "TFile.h"
#include "TLeaf.h"
#include "TTree.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <fstream>
#include <iostream>
#include <iterator>
#include <limits>
#include <map>
#include <set>
#include <stdexcept>
#include <string>
#include <tuple>
#include <vector>

namespace {
using Id = ULong64_t;
constexpr std::array<const char*, 3> tunes{"MONASH", "JUNCTIONS", "CLOSEPACKING"};
using Counts = std::map<std::tuple<UInt_t, UInt_t, int, int, int, int>, ULong64_t>;

class Rows {
 public:
  Rows(TFile& file, const char* name) : tree_(file.Get<TTree>(name)) {
    if (!tree_) throw std::runtime_error(std::string("missing tree ") + name);
    tree_->SetBranchStatus("*", false);
  }

  template<class T>
  void bind(const char* name, T& value) {
    auto* branch = tree_->GetBranch(name);
    auto* leaf = branch ? branch->GetLeaf(name) : nullptr;
    if (!leaf || leaf->GetLeafCount() || leaf->GetLenStatic() != 1 ||
        branch->GetEntries() != tree_->GetEntries())
      throw std::runtime_error(std::string("invalid branch ") + name);
    tree_->SetBranchStatus(name, true);
    if (tree_->SetBranchAddress(name, &value) != TTree::kMatch)
      throw std::runtime_error(std::string("incompatible branch ") + name);
  }

  bool next() {
    if (index_ == tree_->GetEntries()) return false;
    if (tree_->GetEntry(index_++) <= 0)
      throw std::runtime_error(std::string("cannot read tree ") + tree_->GetName());
    return true;
  }

 private:
  TTree* tree_;
  Long64_t index_ = 0;
};

struct Source {
  UInt_t tune, block = 0;
  Id events, seen = 0;
};

struct Range {
  Id first, count;
  UInt_t source;
};

struct Particle {
  Int_t index, pdg, status;
  UChar_t final, open;
  Double_t eta;
};

bool is_trigger(int pdg) {
  switch (pdg) {
    case 421: case 4122: case 521: case 5122:
      return true;
    default:
      return false;
  }
}

void count_event(Counts& counts, UInt_t tune, UInt_t block, int nch,
                 const std::vector<Particle>& particles) {
  for (int profile = 0; profile < 3; ++profile) {
    ++counts[{tune, block, profile, nch, 0, 0}];
    for (const auto& trigger : particles) {
      if (!is_trigger(trigger.pdg) || (profile < 2 && std::abs(trigger.eta) > 4))
        continue;
      ++counts[{tune, block, profile, nch, trigger.pdg, 0}];
      for (const auto& associate : particles) {
        if (associate.index == trigger.index || !associate.open ||
            associate.status < 81 || associate.status > 89 ||
            (profile == 0 && std::abs(associate.eta) > 4))
          continue;
        ++counts[{tune, block, profile, nch, trigger.pdg, associate.pdg}];
      }
    }
  }
}

using Coverage = std::map<Id, Id>;  // First event ID to inclusive last event ID.

void scan(const char* path, Counts& counts, Coverage& coverage) {
  TFile file(path, "READ");
  if (file.IsZombie()) throw std::runtime_error("cannot open analyzed input");

  UInt_t sid, tune, assignment, block;
  Id source_events;
  Rows sources(file, "sources");
  sources.bind("source_id", sid);
  sources.bind("tune", tune);
  sources.bind("events", source_events);
  std::map<UInt_t, Source> source_map;
  while (sources.next()) {
    if (tune >= tunes.size() ||
        !source_map.emplace(sid, Source{tune, 0, source_events}).second)
      throw std::runtime_error("invalid or duplicate source");
  }

  Rows blocks(file, "source_blocks");
  blocks.bind("source_id", sid);
  blocks.bind("assignment_id", assignment);
  blocks.bind("block", block);
  while (blocks.next()) {
    auto& source = source_map.at(sid);
    if (source.block || assignment != 0 || block < 1 || block > 10)
      throw std::runtime_error("invalid or duplicate fixed source block");
    source.block = block;
  }

  Id first, size;
  Rows ranges(file, "event_ranges");
  ranges.bind("first_id", first);
  ranges.bind("count", size);
  ranges.bind("source_id", sid);
  std::vector<Range> intervals;
  while (ranges.next()) {
    if (!size || first > std::numeric_limits<Id>::max() - (size - 1) ||
        !source_map.count(sid))
      throw std::runtime_error("invalid event range");
    const Id last = first + (size - 1);
    const auto after = coverage.lower_bound(first);
    if ((after != coverage.end() && after->first <= last) ||
        (after != coverage.begin() && std::prev(after)->second >= first))
      throw std::runtime_error("overlapping event ranges");
    coverage.emplace_hint(after, first, last);
    intervals.push_back({first, size, sid});
  }
  std::sort(intervals.begin(), intervals.end(),
            [](const Range& a, const Range& b) { return a.first < b.first; });

  Id event_id, heavy_event;
  Double_t weight;
  Int_t nch;
  Particle particle;
  Rows events(file, "events");
  events.bind("event_id", event_id);
  events.bind("weight", weight);
  events.bind("a15_eta4", nch);
  Rows heavy(file, "heavy");
  heavy.bind("event_id", heavy_event);
  heavy.bind("heavy_index", particle.index);
  heavy.bind("pdg", particle.pdg);
  heavy.bind("status", particle.status);
  heavy.bind("final", particle.final);
  heavy.bind("open", particle.open);
  heavy.bind("eta", particle.eta);

  bool have_heavy = heavy.next();
  std::vector<Particle> particles;
  std::set<Int_t> indices;
  for (const auto& range : intervals) {
    auto& source = source_map.at(range.source);
    for (Id offset = 0; offset < range.count; ++offset) {
      if (!events.next() || event_id != range.first + offset)
        throw std::runtime_error("events do not match event ranges");
      if (weight != 1.0 || nch < 0)
        throw std::runtime_error("expected unit weights and nonnegative a15_eta4");
      if (have_heavy && heavy_event < event_id)
        throw std::runtime_error("heavy row has no matching ordered event");

      particles.clear();
      indices.clear();
      while (have_heavy && heavy_event == event_id) {
        if (!indices.insert(particle.index).second || !particle.pdg ||
            std::isnan(particle.eta))
          throw std::runtime_error("invalid or duplicate heavy row");
        if (particle.final) particles.push_back(particle);
        have_heavy = heavy.next();
      }
      if (!source.block || source.seen >= source.events)
        throw std::runtime_error("event source accounting differs");
      ++source.seen;
      count_event(counts, source.tune, source.block, nch, particles);
    }
  }
  if (events.next() || have_heavy) throw std::runtime_error("trailing exact rows");
  for (const auto& entry : source_map) {
    const auto& source = entry.second;
    if (!source.block || source.seen != source.events)
      throw std::runtime_error("incomplete event source accounting");
  }
}
}  // namespace

int main(int argc, char** argv) {
  try {
    if (argc < 3) throw std::runtime_error("usage: acceptance OUTPUT.tsv INPUT.root ...");
    Counts counts;
    Coverage coverage;
    for (int i = 2; i < argc; ++i) {
      try {
        scan(argv[i], counts, coverage);
      } catch (const std::exception& error) {
        throw std::runtime_error(std::string(argv[i]) + ": " + error.what());
      }
    }

    std::ofstream output(argv[1]);
    output << "tune\tblock\tprofile\tnch\ttrigger\tassociate\tcount\n";
    for (const auto& [key, count] : counts) {
      const auto& [tune, block, profile, nch, trigger, associate] = key;
      output << tunes[tune] << '\t' << block << '\t' << profile << '\t' << nch << '\t'
             << trigger << '\t' << associate << '\t' << count << '\n';
    }
    output.close();
    if (!output) throw std::runtime_error("cannot write TSV output");
    return 0;
  } catch (const std::exception& error) {
    std::cerr << "ERROR: " << error.what() << '\n';
    return 2;
  }
}
