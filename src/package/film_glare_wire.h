#pragma once

#include <array>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string_view>

namespace nw::package::glarewire {

inline constexpr std::uint32_t kResource = 9u;
inline constexpr std::string_view kParameter = "nw.buffer.init.9";
inline constexpr std::string_view kType = "film_glare_v1";
inline constexpr std::uint32_t kWide = 512u, kHigh = 256u;
inline constexpr std::array<std::string_view,8> kStages{
    "FilmGlareGrab", "FilmGlareDownsample", "FilmGlareThreshold", "FilmGlareX0",
    "FilmGlareY0", "FilmGlareX1", "FilmGlareY1", "FilmGlareComposite"
};
inline constexpr std::size_t kPrefixCommands = 8u;
inline constexpr std::size_t kFrameCommands = kPrefixCommands+2u*kStages.size()-1u;

struct Clock {
    std::uint32_t begin, end;
    bool Intersects(std::uint32_t first,std::uint32_t past) const noexcept { return first<end && past>begin; }
};

inline std::optional<Clock> Read(std::span<const std::uint8_t> data) noexcept {
    if (data.size()!=60u) return {};
    const auto u=[&](unsigned offset) {
        return data[offset] | (std::uint32_t(data[offset+1u])<<8u) |
            (std::uint32_t(data[offset+2u])<<16u) | (std::uint32_t(data[offset+3u])<<24u);
    };
    const auto f=[&](unsigned offset){return std::bit_cast<float>(u(offset));};
    const auto owner=u(8u), begin=u(20u), end=u(24u);
    if (u(0u)!=0x31414c47u || u(4u)!=1u || !owner || owner==0xffffffffu || u(12u)!=31u ||
        u(16u) || begin>=end || end==0xffffffffu || u(28u)>254u || u(32u)>0xffffffu || u(36u)) return {};
    for (unsigned offset : {40u,44u}) if (!(0x1p-16f<=f(offset) && f(offset)<=.125f)) return {};
    for (unsigned offset : {48u,52u,56u}) {
        const auto value=f(offset);
        if (!(0.0f<=value && value<=(offset==56u?1.0f:4.0f)) || (value>0.0f && value<0x1p-126f)) return {};
    }
    return Clock{begin,end};
}

inline std::uint64_t ScratchBytes(std::uint32_t width,std::uint32_t height) noexcept {
    return 4ull*width*height+8ull*kWide*kHigh;
}

}
