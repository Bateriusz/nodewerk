#pragma once
#include <cstdint>

namespace nw::player {
// Separate from the authored fixed-120-Hz History simulation. Only a
// successfully evaluated and retired submission becomes the next SDK input.
struct DlssFrameClock {
    static constexpr std::uint32_t invalid = UINT32_MAX;
    std::uint32_t last = invalid;
    constexpr void invalidate() noexcept { last = invalid; }
    constexpr bool resetAt(std::uint32_t tick, bool crossedCut) const noexcept {
        return last == invalid || tick <= last || crossedCut;
    }
    constexpr void commit(std::uint32_t successfulInput) noexcept { last = successfulInput; }
};
inline float DlssJitter(std::uint32_t tick, std::uint32_t multiplier) noexcept {
    const auto phase = (tick / 400u) % 17u;
    return static_cast<float>(static_cast<int>((phase * multiplier + 8u) % 17u) - 8) / 17.f;
}
} // namespace nw::player
