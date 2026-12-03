#pragma once

// Whole-film transport policy only: no Win32 or device clock dependency.
// A scene counts as seen only after the one presenter accepted its frame.
#include <cstddef>
#include <cstdint>
#include <limits>
#include <optional>
#include <span>

namespace cube {

constexpr int kWholeFilmResource = 100;
constexpr std::uint32_t kSilentCodaTicks = 96'000;

struct Extent {
    std::uint64_t w = 0, h = 0;
    constexpr bool operator==(const Extent&) const noexcept = default;
};
constexpr bool SupportedNativeProfile(Extent e) noexcept {
    return e == Extent{1920,1080} || e == Extent{2560,1440} || e == Extent{3840,2160};
}
// All inputs are independent observations. A successful Present on a smaller
// desktop may be natively sized but clipped; desktop coverage is separate.
constexpr bool NativeExtentMatches(Extent wanted, Extent render, std::uint64_t rgba32fBytes,
                                   Extent display, Extent back, Extent source, Extent client) noexcept {
    return SupportedNativeProfile(wanted) && render == wanted && display == wanted &&
           back == wanted && source == wanted && client == wanted &&
           rgba32fBytes == wanted.w * wanted.h * 16u;
}
struct Bounds { std::int64_t left, top, right, bottom; };
constexpr bool FitsMonitor(Bounds client, Bounds monitor) noexcept {
    return client.right > client.left && client.bottom > client.top &&
           client.left >= monitor.left && client.top >= monitor.top &&
           client.right <= monitor.right && client.bottom <= monitor.bottom;
}

template<class Cue>
constexpr bool ValidTimeline(std::span<const Cue> cueSchedule, std::uint32_t audioEndTick,
                             std::uint32_t filmEndTick) noexcept {
    if (cueSchedule.empty() || audioEndTick == 0 || filmEndTick < audioEndTick ||
        (filmEndTick != audioEndTick && filmEndTick - audioEndTick != kSilentCodaTicks)) return false;
    std::uint32_t expected = 0;
    for (const auto& cue : cueSchedule) {
        if (cue.resource != kWholeFilmResource || !cue.name || !*cue.name ||
            cue.begin != expected || cue.end <= cue.begin || cue.end > audioEndTick ||
            cue.end - cue.begin - 1u > (std::numeric_limits<std::uint32_t>::max)() - cue.local_begin)
            return false;
        expected = cue.end;
    }
    return expected == audioEndTick;
}

// Source of the exposure is the uploaded caption row, not nominal cue timing.
// Require a clear (at least half opacity) frame, not the transparent first
// sample of a fade. FilmCompose uses monotone smoothstep, with midpoint 0.5.
struct CaptionExposure {
    std::uint32_t begin, end;
    float fadeIn, fadeOut;

    constexpr bool valid(std::uint32_t filmEndTick) const noexcept {
        return begin < end && end <= filmEndTick &&
               0.0f <= fadeIn && fadeIn <= fadeOut && fadeOut <= 1.0f;
    }

    constexpr bool clearly_visible(std::uint64_t sample) const noexcept {
        if (sample < begin || sample >= end) return false;
        const float u = static_cast<float>(sample - begin) / static_cast<float>(end - begin);
        return u >= 0.5f * fadeIn && (1.0f - u) >= 0.5f * (1.0f - fadeOut);
    }
};

enum class Step { Frame, Natural, Skipped, MissedCaption, ClockReversed, InvalidTimeline };
struct Selection {
    Step step;
    std::size_t segment;
    std::uint32_t localTick;
};

template<class Cue>
class PlaybackCursor {
public:
    constexpr PlaybackCursor(std::span<const Cue> cueSchedule, std::uint32_t audioEndTick,
                             std::uint32_t filmEndTick,
                             std::optional<CaptionExposure> closing = {}) noexcept
        : cues_(cueSchedule), scoreEnd_(audioEndTick), presentationEnd_(filmEndTick),
          exposure_(closing), valid_(ValidTimeline(cueSchedule, audioEndTick, filmEndTick) &&
                                     (!closing || closing->valid(audioEndTick))) {}

    // Select using the real global audio sample. Never issue an old sample to
    // disguise a missed scene, nor advance at all before a successful present.
    constexpr Selection plan(std::uint64_t sample) noexcept {
        pending_ = false;
        if (!valid_) return {Step::InvalidTimeline, 0, 0};
        if (clockSeen_ && sample < lastClock_)
            return {Step::ClockReversed, presented_, 0};
        clockSeen_ = true;
        lastClock_ = sample;
        const auto count = cues_.size();
        if (sample >= presentationEnd_) {
            const auto required = count + (presentationEnd_ > scoreEnd_ ? 1u : 0u);
            if (presented_ != required) return {Step::Skipped, presented_, 0};
            const auto last = required - 1u;
            if (exposure_ && !captionPresented_) return {Step::MissedCaption, last, 0};
            return {Step::Natural, last, 0};
        }
        std::size_t selected = count;
        std::uint32_t local = 0;
        if (sample >= scoreEnd_) {
            local = static_cast<std::uint32_t>(sample - scoreEnd_);
        } else {
            // Fixed production bound (15 clips); binary search preserves the
            // same half-open interval rule for edited cue boundaries.
            std::size_t lo = 0, hi = count;
            while (lo < hi) {
                const auto mid = lo + (hi - lo) / 2;
                if (sample < cues_[mid].end) hi = mid;
                else lo = mid + 1u;
            }
            selected = lo; // guaranteed valid before scoreEnd_
            local = cues_[selected].local_begin +
                    static_cast<std::uint32_t>(sample - cues_[selected].begin);
        }
        if (selected > presented_) return {Step::Skipped, presented_, 0};
        pending_ = true;
        planned_ = selected;
        return {Step::Frame, selected, local};
    }

    // Reject stale confirmations; count an optional legacy coda only if present.
    constexpr bool accept(std::uint64_t sample, std::size_t selected) noexcept {
        if (!pending_ || sample != lastClock_ || selected != planned_) return false;
        pending_ = false;
        if (selected == presented_) ++presented_;
        if (exposure_ && exposure_->clearly_visible(sample)) captionPresented_ = true;
        return true;
    }

    constexpr bool caption_presented() const noexcept { return captionPresented_; }
    constexpr std::size_t presented_segments() const noexcept { return presented_; }

private:
    std::span<const Cue> cues_;
    std::uint32_t scoreEnd_, presentationEnd_;
    std::optional<CaptionExposure> exposure_;
    bool valid_;
    bool captionPresented_ = false;
    bool clockSeen_ = false, pending_ = false;
    std::uint64_t lastClock_ = 0;
    std::size_t presented_ = 0, planned_ = 0;
};

} // namespace cube
