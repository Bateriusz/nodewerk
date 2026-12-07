#pragma once

#include <cstddef>
#include <cstdint>
#include <limits>
#include <optional>
#include <span>

namespace nw::package::filmwire {

// Isolated BKN1 structural reader: this is not NWP scene or schedule
// admission. The complete core, raster and numeric proof are still required.
// The backing bytes must stay immutable and outlive this non-owning view.
class BankView {
public:
    struct Track {
        std::uint32_t shot, first, count;
    };
    struct Key {
        std::uint32_t tick, phase;
    };

    static std::optional<BankView> Parse(std::span<const std::uint8_t> data) noexcept {
        constexpr std::uint64_t header=120u, shotBytes=84u, windowBytes=8u;
        if (data.size()<header || data.size()>(std::numeric_limits<std::uint32_t>::max)()) return {};
        const auto word=[&](std::uint64_t offset) { return Word(data,offset); };
        if (word(0)!=0x3153464eu || word(4)!=5u ||
            word(60)!=0u || word(68)!=0u || word(108)!=0u || word(116)!=0u) return {};
        const auto coreEnd=std::uint64_t(word(112))+4ull*word(116);
        const auto shots=std::uint64_t(word(80)), shotCount=std::uint64_t(word(84));
        const auto windows=std::uint64_t(word(72)), windowCount=std::uint64_t(word(76));
        const auto shotEnd=shots+shotBytes*shotCount;
        if (windows<header || shots!=windows+windowBytes*windowCount || shots>=shotEnd ||
            shotEnd!=word(88) || shotEnd>coreEnd || coreEnd+16u>data.size() ||
            coreEnd%4u || shots%4u) return {};
        const auto count=word(coreEnd+4), keyCount=word(coreEnd+8);
        const auto rows=coreEnd+16u, keys=rows+12ull*count;
        if (word(coreEnd)!=0x314e4b42u || word(coreEnd+12)!=0u ||
            !count || count>shotCount || keyCount<2ull*count ||
            keys+8ull*keyCount!=data.size()) return {}; // exact terminal tail; checked before reads
        const BankView view(data, rows, keys, count, keyCount);

        std::uint64_t nextKey=0;
        std::uint32_t prevShot=0;
        for (std::uint32_t i=0; i<count; ++i) {
            const Track t=view.ReadTrack(i);
            if ((i && t.shot<=prevShot) || t.shot>=shotCount || t.first!=nextKey ||
                t.count<2u || nextKey+t.count>keyCount) return {};
            const auto pose=shots+shotBytes*t.shot;
            const auto start=word(pose), end=word(pose+4u);
            if (start>=end || end==0xffffffffu) return {};
            Key previous{};
            for (std::uint32_t j=0; j<t.count; ++j) {
                const Key k=view.ReadKey(t.first+j);
                if (k.phase>0x00ffffffu || (!j && k.tick!=start) ||
                    (j+1u==t.count && k.tick!=end) ||
                    (j && (k.tick<=previous.tick ||
                           ((k.phase-previous.phase)&0x00ffffffu)==0x00800000u))) return {};
                previous=k;
            }
            prevShot=t.shot;
            nextKey+=t.count;
        }
        if (nextKey!=keyCount) return {};
        return view;
    }

    std::uint32_t TrackCount() const noexcept { return trackCount_; }
    std::uint32_t KeyCount() const noexcept { return keyCount_; }
    std::optional<Track> TrackAt(std::uint32_t index) const noexcept {
        if (index>=trackCount_) return {};
        return ReadTrack(index);
    }
    std::optional<Key> KeyAt(std::uint32_t index) const noexcept {
        if (index>=keyCount_) return {};
        return ReadKey(index);
    }

private:
    BankView(std::span<const std::uint8_t> data, std::uint64_t rows, std::uint64_t keys,
             std::uint32_t count, std::uint32_t keyCount) noexcept
        : data_(data), rows_(rows), keys_(keys), trackCount_(count), keyCount_(keyCount) {}

    static std::uint32_t Word(std::span<const std::uint8_t> data, std::uint64_t offset) noexcept {
        const auto at=static_cast<std::size_t>(offset); // parser proved byte span first
        return std::uint32_t(data[at]) | (std::uint32_t(data[at+1u])<<8u) |
            (std::uint32_t(data[at+2u])<<16u) | (std::uint32_t(data[at+3u])<<24u);
    }
    Track ReadTrack(std::uint32_t index) const noexcept {
        const auto p=rows_+12ull*index;
        return {Word(data_,p),Word(data_,p+4u),Word(data_,p+8u)};
    }
    Key ReadKey(std::uint32_t index) const noexcept {
        const auto p=keys_+8ull*index;
        return {Word(data_,p),Word(data_,p+4u)};
    }

    std::span<const std::uint8_t> data_;
    std::uint64_t rows_,keys_;
    std::uint32_t trackCount_,keyCount_;
};

} // namespace nw::package::filmwire
