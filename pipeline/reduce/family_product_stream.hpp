#ifndef HADRONIZATION_FAMILY_PRODUCT_STREAM_HPP
#define HADRONIZATION_FAMILY_PRODUCT_STREAM_HPP

#include <TTree.h>
#include <TTreeReader.h>
#include <TTreeReaderValue.h>
#include <cmath>
#include <map>
#include <set>
#include <stdexcept>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

namespace HadronizationFamilyProductStream {
using Prefix = std::tuple<std::string, std::string, int, int, int>;
using CellKey = std::tuple<int, int, int>;
using Key = std::pair<Prefix, CellKey>;
using Measure = std::pair<double, double>;

class Pairs {
public:
  explicit Pairs(TTree* tree)
      : reader(tree), entries(tree->GetEntries()) {}
  bool Next() {
    if (!reader.Next()) {
      if (count != entries) throw std::runtime_error("family primitive typed read failed");
      return false;
    }
    Key next{{*profile, *tune, *block, *activity, *trigger}, {*associate, *sign, *bin}};
    if (count && next <= key) throw std::runtime_error("duplicate or unordered pair primitive natural key");
    ++count;
    key = std::move(next);
    measure = {*yield, *sumw2};
    if (!std::isfinite(measure.first) || !std::isfinite(measure.second) || measure.second < 0.)
      throw std::runtime_error("invalid pair primitive yield or Sumw2");
    return true;
  }
  Key key;
  Measure measure;

private:
  TTreeReader reader;
  TTreeReaderValue<std::string> profile{reader, "profile_id"}, tune{reader, "tune_id"};
  TTreeReaderValue<int> block{reader, "block"}, activity{reader, "activity_bin"},
      trigger{reader, "trigger_pdg"}, associate{reader, "associate_pdg"},
      sign{reader, "sign"}, bin{reader, "dphi_bin"};
  TTreeReaderValue<double> yield{reader, "count"}, sumw2{reader, "sumw2"};
  Long64_t entries;
  Long64_t count = 0;
};

void CheckPairs(TTree* fineTree, TTree* familyTree, const std::vector<int>& species,
                const std::vector<int>& source, const std::vector<int>& target) {
  if (source.size() != target.size()) throw std::runtime_error("family membership width differs");
  const std::set<int> signedSpecies(species.begin(), species.end());
  std::map<int, int> destinations;
  for (std::size_t i = 0; i < source.size(); ++i)
    if (!destinations.emplace(source[i], target[i]).second)
      throw std::runtime_error("duplicate fine species in the grouping recipe");

  Pairs fine(fineTree), family(familyTree);
  bool hasFine = fine.Next(), hasFamily = family.Next();
  while (hasFine) {
    const Prefix prefix = fine.key.first;
    // One (profile, tune, group, activity, trigger) at a time.
    // Fine rows contribute in their authenticated order, just as at writing.
    std::map<CellKey, Measure> grouped;
    do {
      const auto [pdg, sign, bin] = fine.key.second;
      if (!signedSpecies.count(pdg)) throw std::runtime_error("fine primitive species differs");
      const auto destination = destinations.find(pdg);
      if (destination != destinations.end()) {
        auto& sum = grouped[{destination->second, sign, bin}];
        sum.first += fine.measure.first;
        sum.second += fine.measure.second;
      }
      hasFine = fine.Next();
    } while (hasFine && fine.key.first == prefix);

    for (const auto& [cell, sum] : grouped) {
      if (!hasFamily || family.key != Key{prefix, cell} || family.measure != sum)
        throw std::runtime_error("family product additive conservation differs");
      hasFamily = family.Next();
    }
  }
  if (hasFamily) throw std::runtime_error("family product additive conservation differs");
}

void CheckShared(TTree* tree, bool triggerTree) {
  TTreeReader reader(tree);
  TTreeReaderValue<std::string> tune(reader, "tune_id");
  TTreeReaderValue<int> block(reader, "block"), activity(reader, "activity_bin");
  TTreeReaderValue<double> yield(reader, "count"), sumw2(reader, "sumw2");
  using Key = std::tuple<std::string, std::string, int, int, int>;
  Key previous;
  Long64_t count = 0;
  const auto check = [&](const std::string& profile, int trigger) {
    Key key{profile, *tune, *block, *activity, trigger};
    if (count && key <= previous)
      throw std::runtime_error("duplicate shared primitive natural key");
    if (!std::isfinite(*yield) || !std::isfinite(*sumw2) || *sumw2 < 0.)
      throw std::runtime_error("invalid shared primitive yield or Sumw2");
    previous = std::move(key);
    ++count;
  };
  if (triggerTree) {
    TTreeReaderValue<std::string> profile(reader, "profile_id");
    TTreeReaderValue<int> trigger(reader, "trigger_pdg");
    while (reader.Next()) check(*profile, *trigger);
  } else {
    while (reader.Next()) check("", 0);
  }
  if (count != tree->GetEntries()) throw std::runtime_error("shared primitive typed read failed");
}
}  // namespace HadronizationFamilyProductStream

#endif
