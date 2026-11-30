#pragma once
#include "player/clock_provider.h"
#include <array>
#include <vector>
#include <cstddef>
#include <cstdint>

namespace nw::audio {
inline constexpr std::uint32_t kMaxEvents = 64;
inline constexpr std::uint32_t kMaxInstruments = 64;
inline constexpr std::uint32_t kMaxAutomationBuses = 8;
inline constexpr std::uint32_t kMaxAutomationKeys = 64;
inline constexpr std::uint64_t kMaxSongTicks = 48'000ull * 3600;
inline constexpr std::uint32_t kMaxSampleRate = 384'000;
struct PcmFormat {
    std::uint32_t sample_rate = 48'000;
    std::uint32_t channels = 1; // signed PCM16, interleaved when 2
};
struct Instrument {
    std::uint32_t waveform = 0; // 0 sine, 1 square, 2 saw, 3 triangle, 4 noise
    std::uint32_t seed = 0;
    std::uint32_t gain_milli = 0;
    std::int32_t pan_milli = 0;
    std::uint32_t attack_ticks = 0;
    std::uint32_t decay_ticks = 0;
    std::uint32_t sustain_milli = 0;
    std::uint32_t release_ticks = 0;
    std::uint32_t cutoff_hz = 0;
    std::uint32_t filter_type = 0; // 0 one-pole low-pass
};
struct Event {
    std::uint64_t tick = 0;
    std::uint32_t duration = 0;
    std::uint32_t frequency_millihz = 0;
    std::uint16_t gain = 0;
    std::uint32_t instrument = 0;
    std::uint32_t bus = 0;
};
struct AutomationKey {
    std::uint64_t tick = 0;
    std::uint32_t value_milli = 0;
};
struct Automation {
    std::uint32_t bus = 0;
    std::uint32_t count = 0;
    std::vector<AutomationKey> keys;
};
struct Song {
    std::uint32_t version = 1;
    std::uint64_t duration_ticks = 0;
    std::uint32_t count = 0;
    std::vector<Event> events;
    std::uint32_t instrument_count = 0;
    std::vector<Instrument> instruments;
    std::uint32_t automation_count = 0;
    std::vector<Automation> automation;
    std::uint32_t bus_count = 2;
    std::size_t active_voice_budget = 64;
};
constexpr PcmFormat SongPcmFormat(const Song& song) noexcept {
    return {48'000, song.version == 1u ? 1u : 2u};
}

// One stream per consumer. The source song must remain alive and unchanged.
// Start bounds seek work to two filter windows per active note. Render carries
// those windows across contiguous callbacks and allocates no memory.
class PcmStream {
public:
    bool Start(const Song& song, PcmFormat format, std::uint64_t first_sample) noexcept;
    // Reuse the prepared interval index and preallocated voice pool on recovery.
    bool Seek(std::uint64_t first_sample) noexcept;
    bool Render(std::int16_t* output, std::size_t count) noexcept;

private:
    struct Voice {
        std::uint64_t start = 0, end = 0;
        std::uint32_t event = 0;
        double left_gain = 0.0, right_gain = 0.0;
        double alpha = 0.0, filter = 0.0, warming_filter = 0.0;
    };
    double Advance(Voice& voice, const Event& event, std::uint64_t sample) const noexcept;
    const Song* song_ = nullptr;
    PcmFormat format_{};
    std::uint64_t cursor_ = 0, window_ = 0;
    struct Interval {
        std::uint64_t start, end;
        std::uint32_t event;
    };
    std::vector<Interval> schedule_;
    std::vector<const Automation*> curves_; // indexed by event, not sparse bus ID
    std::vector<std::uint64_t> max_end_;
    std::vector<Voice> voices_; // exact peak simultaneously audible at this sample rate
    std::size_t leaf_ = 0, next_ = 0, active_ = 0;
    std::uint64_t next_boundary_ = UINT64_MAX;
    bool Activate(const Interval& interval, std::uint64_t first_sample) noexcept;
    bool Restore(std::size_t node, std::size_t first, std::size_t last,
                 std::uint64_t sample) noexcept;
};
// NWAS v1/v2 keep their historical wire policy; v3 expands score indices,
// curves and buses. All versions are little-endian and independent of the GPU ABI.
struct AudioResources {
    // Detached inputs use the same default envelope as the NWP audio section.
    std::size_t payload_bytes = 16u * 1024u * 1024u;
    // Author defaults to 64 simultaneous voices. A caller may select another
    // realtime budget, never a cap on the total length of a score.
    std::size_t max_active_voices = 64;
};
bool DecodeSong(const std::uint8_t* bytes, std::size_t size, Song& song,
                AudioResources resources = {}) noexcept;
bool ValidateSong(const Song& song) noexcept;
// Exact peak of half-open authored intervals at the native 48 kHz rate.
// Used by authoring admission before starting the endpoint; no callback work.
bool RequiredActiveVoices(const Song& song, std::size_t& peak) noexcept;
// Floor: playback sample -> absolute tick. Ceil: first sample at or after event.
bool SampleToTick(std::uint64_t sample, std::uint32_t rate,
                  std::uint64_t& tick) noexcept;
bool TickToSample(std::uint64_t tick, std::uint32_t rate,
                  std::uint64_t& sample) noexcept;
// Absolute-sample synthesis with bounded seek reconstruction.
// `count` is a frame count; stereo output writes two PCM16 values per frame.
bool RenderPcm(const Song& song, PcmFormat format, std::uint64_t first_sample,
               std::int16_t* output, std::size_t count) noexcept;
}
