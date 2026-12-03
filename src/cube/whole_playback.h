#pragma once

// Whole-film transport policy only: no Win32 or device clock dependency.
// A scene counts as seen only after the one presenter accepted its frame.
#include <cstddef>
#include <cstdint>
#include <limits>
#include <span>

namespace cube {

constexpr int kWholeFilmResource = 100;
constexpr std::uint32_t kSilentCodaTicks = 96'000;

template<class Cue>
constexpr bool ValidTimeline(std::span<const Cue> cueSchedule, std::uint32_t audioEndTick,
                             std::uint32_t filmEndTick) noexcept {
    if (cueSchedule.empty() || audioEndTick == 0 || filmEndTick <= audioEndTick ||
        filmEndTick - audioEndTick != kSilentCodaTicks) return false;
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

enum class Step { Frame, Natural, Skipped, ClockReversed, InvalidTimeline };
struct Selection {
    Step step;
    std::size_t segment;
    std::uint32_t localTick;
};

template<class Cue>
class PlaybackCursor {
public:
    constexpr PlaybackCursor(std::span<const Cue> cueSchedule, std::uint32_t audioEndTick,
                             std::uint32_t filmEndTick) noexcept
        : cues_(cueSchedule), scoreEnd_(audioEndTick), presentationEnd_(filmEndTick),
          valid_(ValidTimeline(cueSchedule, audioEndTick, filmEndTick)) {}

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
        if (sample >= presentationEnd_)
            return {presented_ == count + 1u ? Step::Natural : Step::Skipped,
                    presented_ == count + 1u ? count : presented_, 0};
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

    // Reject stale confirmations and count each segment (including coda) once.
    constexpr bool accept(std::uint64_t sample, std::size_t selected) noexcept {
        if (!pending_ || sample != lastClock_ || selected != planned_) return false;
        pending_ = false;
        if (selected == presented_) ++presented_;
        return true;
    }

    constexpr std::size_t presented_segments() const noexcept { return presented_; }

private:
    std::span<const Cue> cues_;
    std::uint32_t scoreEnd_, presentationEnd_;
    bool valid_;
    bool clockSeen_ = false, pending_ = false;
    std::uint64_t lastClock_ = 0;
    std::size_t presented_ = 0, planned_ = 0;
};

} // namespace cube
