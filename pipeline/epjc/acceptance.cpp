// Build with: c++ $(root-config --cflags) acceptance.cpp $(root-config --libs) -o acceptance
#include "../generate/physics.hpp"
#include "TFile.h"
#include "TLeaf.h"
#include "TTree.h"

#include <algorithm>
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
constexpr Id max_tune_events = 1000000000;
const std::vector<std::string> pinned_tunes{"MONASH", "JUNCTIONS", "CLOSEPACKING"};
using Counts = std::map<std::tuple<UInt_t, UInt_t, int, int, int, int>, ULong64_t>;

void increment(Id& count) {
  if (count == std::numeric_limits<Id>::max())
    throw std::overflow_error("unsigned 64-bit count overflow");
  ++count;
}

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
  UInt_t assignment = 0;
};

struct Range {
  Id first, count;
  UInt_t source;
};

struct Particle {
  Int_t index, pdg, status;
  UChar_t final, open;
  Double_t eta, pt = 0, phi = 0;
  UChar_t selected = 0;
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
    increment(counts[{tune, block, profile, nch, 0, 0}]);
    for (const auto& trigger : particles) {
      if (!is_trigger(trigger.pdg) || (profile < 2 && std::abs(trigger.eta) > 4))
        continue;
      increment(counts[{tune, block, profile, nch, trigger.pdg, 0}]);
      for (const auto& associate : particles) {
        if (associate.index == trigger.index || !associate.open ||
            associate.status < 81 || associate.status > 89 ||
            (profile == 0 && std::abs(associate.eta) > 4))
          continue;
        increment(counts[{tune, block, profile, nch, trigger.pdg, associate.pdg}]);
      }
    }
  }
}

// A compact, integer, block-resolved sidecar. Angular and spectral cells
// are integrated over activity. Only the two P8 ratios need activity here.
enum class Kind { eta1, eta4, pt, eta, phi, trigger, os, ss, ratio_pair, fine_pair };
constexpr const char* kind_names[] = {
    "eta1", "eta4", "pt", "eta", "phi", "trigger", "os", "ss", "ratio_pair", "fine_pair"};
using ProjectionKey = std::tuple<UInt_t, UInt_t, Kind, int, int, int>;
using Projections = std::map<ProjectionKey, Id>;
constexpr double pi = 3.14159265358979323846;

int uniform_bin(double value, double low, double high, bool angular = false) {
  // Match the serialized ROOT marginal edges and the single-rounding
  // UniformEdge convention for the wrapped correlation axis.
  int bin = std::clamp(static_cast<int>((value-low)*100/(high-low)), 0, 99);
  auto edge = [&](int i) {
    return angular ? std::fma(i, (high-low)/100, low) : low + i*(high-low)/100;
  };
  if (bin && value < edge(bin)) --bin;
  else if (bin < 99 && value >= edge(bin+1)) ++bin;
  return bin;
}

int pt_bin(double pt) {
  if (pt < 50) return static_cast<int>(2*pt);
  static const double upper[]{60,75,100,150,250,500,1000,2000,4000,7000};
  if (pt == 7000) return 109;
  return 100 + std::distance(std::begin(upper),
                             std::upper_bound(std::begin(upper), std::end(upper), pt));
}

void project_event(Projections& out, UInt_t tune, UInt_t block, int eta1, int eta4,
                   const std::vector<Particle>& particles) {
  if (eta1 < 0 || eta1 > eta4 || eta4 >= 4096)
    throw std::runtime_error("activity outside paper axis");
  auto add = [&](Kind kind, int trigger, int associate, int bin) {
    increment(out[{tune, block, kind, trigger, associate, bin}]);
  };
  add(Kind::eta1, 0, 0, eta1);
  add(Kind::eta4, 0, 0, eta4);
  for (const auto& t : particles) {
    if (std::abs(t.eta)>4) continue;
    const int id = std::abs(t.pdg);
    if (t.selected && Hadronization::IsDirectPrimaryStatus(t.status) &&
        (id==421 || id==521 || id==4122 || id==5122 || id==5212)) {
      add(Kind::pt, 0, t.pdg, pt_bin(t.pt));
      add(Kind::eta, 0, t.pdg, uniform_bin(t.eta, -4, 4));
      add(Kind::phi, 0, t.pdg, uniform_bin(t.phi, -pi, pi));
    }
    if (!is_trigger(t.pdg)) continue;
    add(Kind::trigger, t.pdg, 0, 0);
    const auto* trigger = Hadronization::FindSelectedState(t.pdg);
    const int ref = (id==421 || id==4122) ? -421 : (id==521 ? -521 : 521);
    for (const auto& a : particles) {
      if (a.index==t.index || !a.open || std::abs(a.eta)>4 ||
          !Hadronization::IsDirectPrimaryStatus(a.status)) continue;
      // The original signed registry assigns mixed states to beauty only.
      const bool baryon = (std::abs(a.pdg)/1000)%10 != 0;
      const auto content = Hadronization::DecodeHeavyContent(a.pdg, !baryon, baryon);
      const bool charm = trigger->sector == "charm";
      if (charm && content.hasBeauty()) continue;
      const int product = charm ? trigger->qc*content.qc() : trigger->qb*content.qb();
      if (!product) continue;
      const bool opposite = product < 0;
      add(Kind::fine_pair, t.pdg, a.pdg, 0);
      const Kind kind = opposite ? Kind::os : Kind::ss;
      const int os_id = opposite ? a.pdg : -a.pdg;
      const double dphi = Hadronization::WrapDeltaPhi(t.phi, a.phi);
      const int bin = uniform_bin(dphi, -pi/2, 3*pi/2, true);
      add(kind, t.pdg, 0, bin);
      if (os_id == ref || os_id == -t.pdg) add(kind, t.pdg, os_id, bin);
      // P8 uses the reference meson and selected Lambda, Sigma and Xi
      // channels. The original registry includes the primed Xi states.
      const int species = std::abs(os_id);
      const auto* state = Hadronization::FindSelectedState(os_id);
      const bool paper_baryon = state && state->kind == "baryon" &&
                                species != 4332 && species != 5332;
      if (os_id == ref || paper_baryon)
        add(Kind::ratio_pair, t.pdg, a.pdg, eta4);
    }
  }
}

using Coverage = std::map<Id, Id>;  // First event ID to inclusive last event ID.

void add_interval(Coverage& coverage, Id first, Id last, const char* error) {
  const auto after = coverage.lower_bound(first);
  if ((after != coverage.end() && after->first <= last) ||
      (after != coverage.begin() && std::prev(after)->second >= first))
    throw std::runtime_error(error);
  coverage.emplace_hint(after, first, last);
}

void scan(const std::string& path, Counts& counts, Coverage& coverage,
          std::vector<Id>& exposure, Id expected, std::vector<Coverage>& ordinals,
          Projections* projection) {
  TFile file(path.c_str(), "READ");
  if (file.IsZombie()) throw std::runtime_error("cannot open analyzed input");

  UInt_t sid, tune, assignment, block;
  Id source_events;
  Rows sources(file, "sources");
  sources.bind("source_id", sid);
  sources.bind("tune", tune);
  sources.bind("events", source_events);
  std::map<UInt_t, Source> source_map;
  while (sources.next()) {
    if (tune >= exposure.size() || (expected && !source_events) ||
        !source_map.emplace(sid, Source{tune, 0, source_events}).second)
      throw std::runtime_error("invalid or duplicate source");
  }
  if (expected && source_map.empty()) throw std::runtime_error("missing analyzed sources");

  Rows blocks(file, "source_blocks");
  blocks.bind("source_id", sid);
  blocks.bind("assignment_id", assignment);
  blocks.bind("block", block);
  while (blocks.next()) {
    auto& source = source_map.at(sid);
    if (ordinals.empty()) {
      if (source.block || assignment || block < 1 || block > 10)
        throw std::runtime_error("invalid or duplicate fixed source block");
      source.block = block;
    } else {
      if (source.assignment || block || !assignment || assignment > max_tune_events)
        throw std::runtime_error("invalid or duplicate event ordinal assignment");
      const Id start = assignment - 1;
      if (start >= expected || source.events > expected - start)
        throw std::runtime_error("event ordinal interval exceeds expected tune exposure");
      add_interval(ordinals[source.tune], start, start + source.events - 1,
                   "overlapping event ordinal intervals");
      source.assignment = assignment;
    }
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
    if (!ordinals.empty() && size != source_map.at(sid).events)
      throw std::runtime_error("event range differs from assigned ordinal interval");
    add_interval(coverage, first, first + (size - 1), "overlapping event ranges");
    intervals.push_back({first, size, sid});
  }
  std::sort(intervals.begin(), intervals.end(),
            [](const Range& a, const Range& b) { return a.first < b.first; });

  Id event_id, heavy_event;
  Double_t weight;
  Int_t nch, eta1 = 0;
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

  if (projection) {
    events.bind("a15_eta1", eta1);
    heavy.bind("pt", particle.pt);
    heavy.bind("phi", particle.phi);
    heavy.bind("selected", particle.selected);
  }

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
        if (projection && particle.final && (!std::isfinite(particle.pt) || particle.pt < 0 ||
            !std::isfinite(particle.phi) || std::abs(particle.phi)>pi || particle.selected>1))
          throw std::runtime_error("invalid final heavy projection coordinates");
        if (particle.final) particles.push_back(particle);
        have_heavy = heavy.next();
      }
      if ((!source.block && !source.assignment) || source.seen >= source.events)
        throw std::runtime_error("event source accounting differs");
      increment(source.seen);
      const UInt_t event_block = source.assignment ? 1 + (source.assignment - 1 + offset) % 10
                                                    : source.block;
      if (projection) project_event(*projection, source.tune, event_block, eta1, nch, particles);
      count_event(counts, source.tune, event_block, nch, particles);
    }
  }
  if (events.next() || have_heavy) throw std::runtime_error("trailing exact rows");
  for (const auto& entry : source_map) {
    const auto& source = entry.second;
    if ((!source.block && !source.assignment) || source.seen != source.events)
      throw std::runtime_error("incomplete event source accounting");
    if (expected) {
      auto& total = exposure[source.tune];
      if (source.seen > expected - total)
        throw std::runtime_error("tune exposure exceeds expected events");
      total += source.seen;
    }
  }
}
}  // namespace

int main(int argc, char** argv) {
  try {
    if (argc < 3)
      throw std::runtime_error("usage: acceptance OUTPUT.tsv INPUT.root ... | --input-list FILE");
    Counts counts;
    Coverage coverage;
    std::vector<std::string> tunes = pinned_tunes;
    Id expected = 0;
    bool event_ordinal = false;
    std::ifstream list;
    int first_input = 2;
    const bool projecting = std::string(argv[2]) == "--projections";
    Projections projection;
    if (projecting) {
      if (argc < 5 || std::string(argv[1]) == argv[3])
        throw std::runtime_error("expected separate projection path and inputs");
      first_input = 4;
    }
    const bool custom = std::string(argv[first_input]) == "--input-list";
    if (custom) {
      if (argc != first_input+2) throw std::runtime_error("expected exactly one input list");
      list.open(argv[first_input+1]);
      std::size_t count;
      if (!(list >> expected >> count) || !expected || !count ||
          count > std::numeric_limits<UInt_t>::max())
        throw std::runtime_error("invalid input list header");
      list.ignore(std::numeric_limits<std::streamsize>::max(), '\n');
      std::string rule;
      if (!std::getline(list, rule) || (rule != "fixed" && rule != "event_ordinal"))
        throw std::runtime_error("invalid input list block rule");
      event_ordinal = rule == "event_ordinal";
      if (event_ordinal && expected > max_tune_events)
        throw std::runtime_error("expected ordinal exposure exceeds analyzed schema limit");
      tunes.clear();
      std::set<std::string> names;
      for (std::size_t i = 0; i < count; ++i) {
        std::string name;
        if (!std::getline(list, name) || name.empty() ||
            name.find('\t') != std::string::npos || !names.insert(name).second)
          throw std::runtime_error("invalid or duplicate tune name");
        tunes.push_back(name);
      }
    }
    std::vector<Id> exposure(tunes.size());
    std::vector<Coverage> ordinals(event_ordinal ? tunes.size() : 0);
    auto scan_path = [&](const std::string& path) {
      try {
        scan(path, counts, coverage, exposure, expected, ordinals, projecting ? &projection : nullptr);
      } catch (const std::exception& error) {
        throw std::runtime_error(path + ": " + error.what());
      }
    };
    if (custom) {
      std::string path;
      while (std::getline(list, path)) scan_path(path);
      // Disjoint ordinal intervals contained in the expected domain fill it
      // exactly when their event exposure sums to the expected size.
      if (!list.eof() || !std::all_of(exposure.begin(), exposure.end(),
                                     [expected](Id count) { return count == expected; }))
        throw std::runtime_error("incomplete tune exposure");
    } else {
      for (int i = first_input; i < argc; ++i) scan_path(argv[i]);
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
    if (projecting) {
      std::ofstream sidecar(argv[3]);
      sidecar << "tune\tblock\tkind\ttrigger\tassociate\tbin\tcount\n";
      for (const auto& [key, value] : projection) {
        const auto& [tune, block, kind, trigger, associate, bin] = key;
        sidecar << tunes[tune] << '\t' << block << '\t' << kind_names[static_cast<int>(kind)]
                << '\t' << trigger << '\t' << associate << '\t' << bin << '\t' << value << '\n';
      }
      sidecar.close();
      if (!sidecar) throw std::runtime_error("cannot write projection TSV");
    }
    return 0;
  } catch (const std::exception& error) {
    std::cerr << "ERROR: " << error.what() << '\n';
    return 2;
  }
}
