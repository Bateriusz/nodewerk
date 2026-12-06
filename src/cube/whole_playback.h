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

// Rank usable single-monitor viewports independent of enumeration order.
struct MonitorViewport { Bounds bounds; bool primary, physical; };
constexpr std::optional<Bounds> CenteredNativeClient(MonitorViewport monitor,
                                                     Extent extent) noexcept {
    const auto b = monitor.bounds;
    if (!monitor.physical || !SupportedNativeProfile(extent) ||
        b.left < INT32_MIN || b.top < INT32_MIN ||
        b.right > INT32_MAX || b.bottom > INT32_MAX ||
        b.right <= b.left || b.bottom <= b.top) return {};
    const auto w = static_cast<std::int64_t>(extent.w), h = static_cast<std::int64_t>(extent.h);
    if (b.right - b.left < w || b.bottom - b.top < h) return {};
    const auto x = b.left + (b.right - b.left - w) / 2;
    const auto y = b.top + (b.bottom - b.top - h) / 2;
    return Bounds{x,y,x+w,y+h};
}
constexpr bool PreferMonitor(MonitorViewport a, MonitorViewport b) noexcept {
    const auto x = a.bounds, y = b.bounds;
    if (a.primary != b.primary) return a.primary;
    if (x.top != y.top) return x.top < y.top;
    if (x.left != y.left) return x.left < y.left;
    if (x.bottom != y.bottom) return x.bottom < y.bottom;
    return x.right < y.right;
}

template<class Cue>
constexpr bool ValidTimeline(std::span<const Cue> cueSchedule, std::uint32_t audioEndTick,
                             std::uint32_t filmEndTick, bool authoredCoda = false) noexcept {
    if (cueSchedule.empty() || audioEndTick == 0 || filmEndTick < audioEndTick ||
        (!authoredCoda && filmEndTick != audioEndTick && filmEndTick-audioEndTick != kSilentCodaTicks)) return false;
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
    constexpr bool fully_visible(std::uint64_t sample) const noexcept {
        if (sample < begin || sample >= end) return false;
        const float u = static_cast<float>(sample - begin) / static_cast<float>(end - begin);
        return u >= fadeIn && u <= fadeOut;
    }
};

struct GlyphArea {
    std::uint32_t x = 0, y = 0, width = 0, height = 0;
};
struct GlyphEvidence {
    std::uint32_t opaque = 0, opaqueWhite = 0, clear = 0, clearContrast = 0;
    constexpr bool passed() const noexcept {
        return opaque >= 16u && opaque == opaqueWhite && clear >= 16u &&
               clearContrast >= (clear + 1u) / 2u;
    }
};

// FilmCompose's full-fade, fully opaque mask cells produce exact white on
// the RGBA8 display; transparent mask cells leave the scene untouched. Check
// the whole opaque stencil AND contrast with its interior/background gaps
// so a white placeholder rectangle or a stale scene cannot satisfy a row.
constexpr GlyphEvidence VerifyOpaqueGlyphs(Extent raster, GlyphArea area,
        std::span<const std::uint8_t> mask, std::span<const std::uint8_t> rgba) noexcept {
    GlyphEvidence result;
    if (!SupportedNativeProfile(raster) || area.width == 0 || area.height == 0 ||
        std::uint64_t(area.x) + area.width > raster.w || std::uint64_t(area.y) + area.height > raster.h ||
        std::uint64_t(area.width) * area.height != mask.size() ||
        raster.w * raster.h * 4u != rgba.size()) return result;
    for (std::size_t y = 0; y < area.height; ++y) {
        for (std::size_t x = 0; x < area.width; ++x) {
            const auto ink = mask[y * area.width + x];
            if (ink != 0u && ink != 255u) continue;
            const auto at = static_cast<std::size_t>(4u * ((area.y+y) * raster.w + area.x+x));
            if (ink == 255u) {
                ++result.opaque;
                if (rgba[at] == 255u && rgba[at+1] == 255u && rgba[at+2] == 255u)
                    ++result.opaqueWhite;
            } else {
                ++result.clear;
                if (rgba[at] < 224u || rgba[at+1] < 224u || rgba[at+2] < 224u)
                    ++result.clearContrast;
            }
        }
    }
    return result;
}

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
                             std::optional<CaptionExposure> closing = {}, bool authoredCoda = false) noexcept
        : cues_(cueSchedule), scoreEnd_(audioEndTick), presentationEnd_(filmEndTick),
          exposure_(closing), valid_(ValidTimeline(cueSchedule, audioEndTick, filmEndTick, authoredCoda) &&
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
            // Binary search over the authored schedule preserves the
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
