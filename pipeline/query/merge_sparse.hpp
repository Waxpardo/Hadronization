#ifndef HADRONIZATION_MERGE_SPARSE_HPP
#define HADRONIZATION_MERGE_SPARSE_HPP
#include <TBufferFile.h>
#include <TFile.h>
#include <THnSparse.h>
#include <TTreeReader.h>
#include <TTreeReaderValue.h>
#include <algorithm>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

namespace PhaseAMerge {
// Never allow a serialization preflight to grow into ROOT's 30/31-bit limits.
inline char* RefuseGrowth(char*, size_t, size_t) {
    throw std::runtime_error("sparse component exceeds serialization bound");
}
// PyROOT 6.30 transfers ownership of mutable pointer arguments to C++.
// These functions only borrow their inputs for the duration of the call.
inline int SerializedSize(THnSparseD& hist, int limit) {
    if (limit <= 0 || limit > 512*1024*1024 || hist.GetChunkSize() > 16384 ||
        hist.GetNdimensions() > 24)
        throw std::runtime_error("unsupported sparse serialization bound/geometry");
    TBufferFile buffer(TBuffer::kWrite, limit);
    buffer.SetReAllocFunc(RefuseGrowth);
    hist.Streamer(buffer);
    return buffer.Length();
}
inline void AccumulateSelected(const THnSparseD& source, const std::vector<THnSparseD*>& blocks,
        int tune, const std::vector<int>& allowed) {
    if (!allowed.empty() && allowed.size() != blocks.size())
        throw std::runtime_error("sparse component selected-block geometry differs");
    std::vector<int> coord(source.GetNdimensions());
    for (Long64_t bin=0; bin<source.GetNbins(); ++bin) {
        const double value=source.GetBinContent(bin, coord.data());
        if (coord[0] != tune+1) continue;
        if (coord[1] < 1 || coord[1] > int(blocks.size()))
            throw std::runtime_error("sparse block outside original domain");
        if (!allowed.empty() && !allowed[coord[1]-1]) continue;
        auto* target=blocks.at(coord[1]-1);
        const auto out=target->GetBin(coord.data(), true);
        target->SetBinContent(out, target->GetBinContent(out)+value);
        target->SetBinError2(out, target->GetBinError2(out)+source.GetBinError2(bin));
    }
}
inline void Accumulate(const THnSparseD& source, const std::vector<THnSparseD*>& blocks, int tune) {
    AccumulateSelected(source, blocks, tune, {});
}
inline std::vector<Long64_t> Entries(TFile* file, const std::string& family,
        const std::vector<int>& tunes, const std::vector<int>& blocks, int tune, int count,
        bool allHeavy, bool allOrigin = false,
        const std::vector<Long64_t>& ordinalStarts = {}) {
    struct Range {ULong64_t first,end;UInt_t source;};
    std::vector<Range> ranges;
    TTreeReader rr("event_ranges",file);
    TTreeReaderValue<ULong64_t> first(rr,"first_id"), size(rr,"count");
    TTreeReaderValue<UInt_t> source(rr,"source_id");
    while(rr.Next()) ranges.push_back({*first,*first+*size,*source});
    if (!ordinalStarts.empty() && (ordinalStarts.size() != tunes.size() || count != 10))
        throw std::runtime_error("merge event-ordinal topology differs");
    const auto blockFor = [&](const Range& range, ULong64_t event) {
        if (ordinalStarts.empty()) return blocks.at(range.source);
        const Long64_t start = ordinalStarts.at(range.source);
        if (start < 0 || blocks.at(range.source) != 0)
            throw std::runtime_error("merge event ordinal is missing");
        return 1 + static_cast<int>((start + event - range.first) % 10);
    };
    std::vector<Long64_t> result(count,0);
    if ((family=="pairs" && allHeavy) || (family=="triggers" && allOrigin)) {
        // The old pair cache is narrower than the constructed broad sparse.
        // Count actual broad fills independently from exact event/particle rows.
        TTreeReader events("events",file), heavy("heavy",file), triggers("triggers",file);
        TTreeReaderValue<ULong64_t> eventId(events,"event_id"),
            heavyEvent(heavy,"event_id"), triggerEvent(triggers,"event_id");
        TTreeReaderValue<Int_t> heavyIndex(heavy,"heavy_index"),
            triggerIndex(triggers,"heavy_index");
        TTreeReaderValue<UChar_t> final(heavy,"final");
        TTreeReaderValue<UInt_t> rejection(triggers,"rejection_mask");
        TTreeReaderValue<Double_t> eta(heavy,"eta");
        bool haveHeavy=heavy.Next(),haveTrigger=triggers.Next();
        while(events.Next()) {
            auto at=std::upper_bound(ranges.begin(),ranges.end(),*eventId,
                [](ULong64_t id,const Range& range){return id<range.first;});
            if(at==ranges.begin() || *eventId >= (--at)->end)
                throw std::runtime_error("broad pair event has no source range");
            std::vector<int> associates;
            while(haveHeavy && *heavyEvent==*eventId) {
                if(*final && std::abs(*eta)<=4.0) associates.push_back(*heavyIndex);
                haveHeavy=heavy.Next();
            }
            while(haveTrigger && *triggerEvent==*eventId) {
                if((allOrigin || !*rejection) &&
                   std::find(associates.begin(),associates.end(),*triggerIndex)!=associates.end() &&
                   tunes.at(at->source)==tune)
                    result.at(blockFor(*at,*eventId)-1)+=
                        family=="pairs" ? static_cast<Long64_t>(associates.size()-1) : 1;
                haveTrigger=triggers.Next();
            }
        }
        if(haveHeavy || haveTrigger)
            throw std::runtime_error("broad pair count has trailing exact rows");
        return result;
    }
    const auto tree=family=="activity" ? "events" : family=="kinematics" ? "heavy" : family.c_str();
    TTreeReader rows(tree,file);
    TTreeReaderValue<ULong64_t> event(rows,"event_id");
    std::unique_ptr<TTreeReaderValue<UInt_t>> rejected;
    std::unique_ptr<TTreeReaderValue<UChar_t>> final,selected;
    std::unique_ptr<TTreeReaderValue<Int_t>> status;
    if(family=="triggers") rejected.reset(new TTreeReaderValue<UInt_t>(rows,"rejection_mask"));
    if(family=="kinematics") {
        final.reset(new TTreeReaderValue<UChar_t>(rows,"final"));
        selected.reset(new TTreeReaderValue<UChar_t>(rows,"selected"));
        status.reset(new TTreeReaderValue<Int_t>(rows,"status"));
    }
    while(rows.Next()) {
        if(rejected && **rejected != 0) continue;
        if(final && !(**final && (allHeavy || (**selected && **status>=81 && **status<=89)))) continue;
        auto at=std::upper_bound(ranges.begin(),ranges.end(),*event,
            [](ULong64_t id,const Range& range){return id<range.first;});
        if(at==ranges.begin() || *event >= (--at)->end)
            throw std::runtime_error("support event has no source range");
        if(tunes.at(at->source)==tune) ++result.at(blockFor(*at,*event)-1);
    }
    if(rows.GetEntryStatus()!=TTreeReader::kEntryBeyondEnd)
        throw std::runtime_error("cannot read sparse entry support");
    return result;
}
}
#endif
