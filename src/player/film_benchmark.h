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
    struct Sample { std::uint64_t tick; long long begin_us, end_us; std::uint64_t present_begin, present_end; };
    std::vector<Sample> samples_;
    Clock::time_point start_{}, begin_{};
    bool foreground_ = true, extent_stable_ = true, overflow_ = false;
public:
    void Start() {
        samples_.reserve(1024);
        start_ = Clock::now();
    }
    void Begin() { begin_ = Clock::now(); }
    void End(std::uint64_t tick, HWND window, bool native_extent, std::uint64_t present_begin, std::uint64_t present_end) {
        const auto end = Clock::now();
        foreground_ = foreground_ && window && ::GetForegroundWindow() == window;
        extent_stable_ = extent_stable_ && native_extent;
        if (samples_.size() >= 65536u) { overflow_ = true; return; }
        using Us = std::chrono::microseconds;
        samples_.push_back({tick, std::chrono::duration_cast<Us>(begin_-start_).count(),
                            std::chrono::duration_cast<Us>(end-start_).count(), present_begin, present_end});
    }
    void Report(bool finished) const {
        std::printf("NW14_COMPLETE_SONG=%u\nNW14_FOREGROUND=%u\nNW14_EXTENT_STABLE=%u\nNW14_TRACE_OVERFLOW=%u\n",
                    unsigned(finished),unsigned(foreground_),unsigned(extent_stable_),unsigned(overflow_));
        LARGE_INTEGER frequency{};
        ::QueryPerformanceFrequency(&frequency);
        std::printf("NW14_QPC_FREQUENCY=%lld\n", static_cast<long long>(frequency.QuadPart));
        for (const auto& s : samples_) {
            std::printf("NW14_PRESENT_QPC=%llu,%llu,%llu\n", static_cast<unsigned long long>(s.tick),
                        static_cast<unsigned long long>(s.present_begin),static_cast<unsigned long long>(s.present_end));
            std::printf("NW14_RENDER_SAMPLE=%llu,%lld,%lld\n", static_cast<unsigned long long>(s.tick),s.begin_us,s.end_us);
        }
    }
};
}
