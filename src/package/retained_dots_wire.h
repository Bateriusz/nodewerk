#pragma once

#include <cstdint>
#include <span>

namespace nw::package::dotswire {
struct Shape {
    std::uint32_t owner=0u,ordinal=0u,width=0u,height=0u,count=0u;
};

inline bool Decode(std::span<const std::uint8_t> bytes,Shape& result) {
    if (bytes.size()!=64u) return false;
    const auto word=[&](unsigned at) {
        at*=4u;
        return std::uint32_t(bytes[at])|(std::uint32_t(bytes[at+1u])<<8u)|
            (std::uint32_t(bytes[at+2u])<<16u)|(std::uint32_t(bytes[at+3u])<<24u);
    };
    const auto width=word(4u),height=word(5u),density=word(6u);
    if (word(0u)!=0x31494452u || word(1u)!=1u || !word(2u) || word(3u)>3u ||
        width<2u || width>1024u || width!=height || (width&(width-1u)) ||
        density>65536u || word(7u)>255u || word(12u) || word(13u) || word(14u) || word(15u)) return false;
    // The complete editor domain reaches 2^36 before its effective-count gate.
    const auto product=std::uint64_t(width)*height*density;
    const auto count=product<4096u?1u:product/4096u;
    if (count>1024u || word(11u)!=count) return false;
    result={word(2u),word(3u),width,height,static_cast<std::uint32_t>(count)};
    return true;
}
} // namespace nw::package::dotswire
