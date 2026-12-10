#pragma once
#include "private_job.hpp"
#include <array>

namespace nw160 {
// Only these four original monitor-local slots. A Closed result applies to
// this exact handle, never to a future process or a kernel object lifetime.
struct FixedEventClose {
    std::array<CloseResult, 2> worker;  // [ready, unblock]
    std::array<CloseResult, 2> monitor; // [ready, unblock]
    bool uncertain_acquisition;
};

// One fixture, one synchronous monitor, no externally supplied handles. Do
// not move the storage: the future creation attribute will borrow worker_.
// This increment installs no attributes and cannot launch or signal anything.
class FixedWorkerEvents {
public:
    FixedWorkerEvents() noexcept = default;
    FixedWorkerEvents(const FixedWorkerEvents&) = delete;
    FixedWorkerEvents& operator=(const FixedWorkerEvents&) = delete;
    FixedWorkerEvents(FixedWorkerEvents&&) = delete;
    FixedWorkerEvents& operator=(FixedWorkerEvents&&) = delete;
    ~FixedWorkerEvents();
    [[nodiscard]] Status prepare() noexcept;
    [[nodiscard]] FixedEventClose close() noexcept;

private:
    friend class FixedWorkerAttributes;
    Status prepare_separate_from(HANDLE occupied_job) noexcept;
    Status acquire(HANDLE occupied_job) noexcept;
    bool retain_new(HANDLE& slot, HANDLE returned, HANDLE occupied_job) noexcept;
    std::array<HANDLE, 2> worker_{};
    std::array<HANDLE, 2> monitor_{};
    bool attempted_ = false, closed_ = false;
    FixedEventClose receipt_{};
};
} // namespace nw160
