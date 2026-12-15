#pragma once

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstdlib>

namespace nw::player::theta_stagec_proof {

inline constexpr std::uint64_t kMemoryBudget = 256ull * 1024u * 1024u;

using Clock = std::chrono::steady_clock;
inline thread_local Clock::time_point phase_end;

inline void BeginPhase(unsigned seconds) noexcept {
    phase_end = Clock::now() + std::chrono::seconds(seconds);
}

constexpr unsigned FenceMilliseconds(unsigned normal_limit, Clock::time_point deadline,
                                     Clock::time_point now) noexcept {
    const auto available = std::chrono::duration_cast<std::chrono::milliseconds>(deadline - now).count();
    return available > 0 ? static_cast<unsigned>(std::min<std::int64_t>(normal_limit, available)) : 0u;
}

inline unsigned FenceMilliseconds(unsigned normal_limit) noexcept {
    return FenceMilliseconds(normal_limit, phase_end, Clock::now());
}

template<class Quarantine>
void QuarantineIfRemoved(bool removed, Quarantine quarantine) {
    if (!removed) return;
    quarantine();
    std::abort();  // A failed quarantine must never resume submitted-frame work.
}

// A driver's successful event wait is only a wakeup, not a retirement receipt.
enum class FenceDisposition { Retired, Incomplete, Removed };

constexpr FenceDisposition ExactFence(std::uint64_t submitted, std::uint64_t completed,
                                      bool removed = false) noexcept {
    if (removed || completed == UINT64_MAX) return FenceDisposition::Removed;
    if (!submitted || submitted == UINT64_MAX || completed < submitted) return FenceDisposition::Incomplete;
    return FenceDisposition::Retired;
}

template<class Access>
FenceDisposition OnRetired(std::uint64_t submitted, std::uint64_t completed, bool removed, Access access) {
    const auto result = ExactFence(submitted, completed, removed);
    if (result == FenceDisposition::Retired) access();
    return result;
}

class CleanupGate {
public:
    constexpr void final_marker(FenceDisposition marker, bool idle) noexcept {
        final_retired_ = marker == FenceDisposition::Retired && idle;
    }

    constexpr void authorize(bool drain_succeeded, bool validation_succeeded, bool idle) noexcept {
        permit_ = final_retired_ && drain_succeeded && validation_succeeded && idle && !consumed_;
    }

    constexpr bool consume() noexcept {
        if (!permit_) return false;
        permit_ = false;
        consumed_ = true;
        return true;
    }

private:
    bool final_retired_ = false;
    bool permit_ = false;
    bool consumed_ = false;
};

constexpr bool Fits(std::uint64_t limit, std::uint64_t resources, std::uint64_t upload,
                    std::uint64_t descriptors, std::uint64_t staging) noexcept {
    if (resources > limit) return false;
    limit -= resources;
    if (upload > limit) return false;
    limit -= upload;
    if (descriptors > limit / 64u) return false;
    return staging <= limit - descriptors * 64u;
}

} // namespace nw::player::theta_stagec_proof
