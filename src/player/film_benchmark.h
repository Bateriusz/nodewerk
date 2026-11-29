// Opt-in telemetry for a production film. No per-frame I/O, GPU flush or readback.
#pragma once
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <vector>
#include <windows.h>

namespace nw::player {
class FilmBenchmark {
    using Clock = std::chrono::steady_clock;
    struct Sample { std::uint64_t tick; long long begin_us, end_us; };
    std::vector<Sample> samples_;
    Clock::time_point start_{}, begin_{};
    bool foreground_ = true, extent_stable_ = true, overflow_ = false;
public:
    void Start() {
        samples_.reserve(1024);
        start_ = Clock::now();
    }
    void Begin() { begin_ = Clock::now(); }
    void End(std::uint64_t tick, HWND window, bool native_extent) {
        const auto end = Clock::now();
        foreground_ = foreground_ && window && ::GetForegroundWindow() == window;
        extent_stable_ = extent_stable_ && native_extent;
        if (samples_.size() >= 65536u) { overflow_ = true; return; }
        using Us = std::chrono::microseconds;
        samples_.push_back({tick, std::chrono::duration_cast<Us>(begin_-start_).count(),
                            std::chrono::duration_cast<Us>(end-start_).count()});
    }
    void Report(bool finished) const {
        std::printf("NW14_COMPLETE_SONG=%u\nNW14_FOREGROUND=%u\nNW14_EXTENT_STABLE=%u\nNW14_TRACE_OVERFLOW=%u\n",
                    unsigned(finished),unsigned(foreground_),unsigned(extent_stable_),unsigned(overflow_));
        for (const auto& s : samples_)
            std::printf("NW14_RENDER_SAMPLE=%llu,%lld,%lld\n", static_cast<unsigned long long>(s.tick),s.begin_us,s.end_us);
    }
};
}
