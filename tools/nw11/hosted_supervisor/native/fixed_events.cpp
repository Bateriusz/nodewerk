#include "fixed_events.hpp"
#include <utility>

namespace nw160 {
namespace {
constexpr Status pass{Kind::Ok, "ok", 0};
constexpr unsigned ready = 0, unblock = 1;
Status api(const char* stage) noexcept { return {Kind::ApiFailure, stage, GetLastError()}; }
Status mismatch(const char* stage, DWORD observed = 0) noexcept {
    return {Kind::Mismatch, stage, observed};
}
CloseResult retire(HANDLE& slot) noexcept {
    HANDLE h = std::exchange(slot, nullptr);
    if (!h) return {CloseState::NoHandle, 0};
    if (!CloseHandle(h)) return {CloseState::Unverified, GetLastError()};
    return {CloseState::Closed, 0};
}
Status flags(HANDLE h, DWORD expected, const char* stage) noexcept {
    DWORD value = 0;
    if (!GetHandleInformation(h, &value)) return api(stage);
    return value == expected ? pass : mismatch(stage, value);
}
}

bool FixedWorkerEvents::retain_new(HANDLE& slot, HANDLE returned, HANDLE occupied_job) noexcept {
    if (!returned || returned == occupied_job || returned == INVALID_HANDLE_VALUE || returned == GetCurrentThread() ||
        returned == GetCurrentProcess() || returned == worker_[ready] ||
        returned == worker_[unblock] || returned == monitor_[ready] ||
        returned == monitor_[unblock]) {
        // Never retire a pseudo handle or close the first owner twice.
        receipt_.uncertain_acquisition = true;
        return false;
    }
    slot = returned;
    return true;
}

Status FixedWorkerEvents::acquire(HANDLE occupied_job) noexcept {
    SECURITY_ATTRIBUTES inheritable{static_cast<DWORD>(sizeof(SECURITY_ATTRIBUTES)), nullptr, TRUE};
    constexpr DWORD signal_and_wait = SYNCHRONIZE | EVENT_MODIFY_STATE;
    // Two unnamed fresh objects, not a handle supplied by the caller or an
    // OpenEvent by name. No initially-set flag. Only the signaler gets write.
    HANDLE r = CreateEventExW(&inheritable, nullptr, CREATE_EVENT_MANUAL_RESET, signal_and_wait);
    if (!r) return api("event.create_ready");
    if (!retain_new(worker_[ready], r, occupied_job)) return mismatch("event.invalid_worker_ready");
    HANDLE u = CreateEventExW(nullptr, nullptr, CREATE_EVENT_MANUAL_RESET, signal_and_wait);
    if (!u) return api("event.create_unblock");
    if (!retain_new(monitor_[unblock], u, occupied_job)) return mismatch("event.invalid_monitor_unblock");

    const HANDLE self = GetCurrentProcess();
    HANDLE copy = nullptr;
    if (!DuplicateHandle(self, r, self, &copy, SYNCHRONIZE, FALSE, 0)) {
        const Status first = api("event.duplicate_ready");
        receipt_.uncertain_acquisition = true; // do not adopt an undefined output on failure
        return first;
    }
    if (!retain_new(monitor_[ready], copy, occupied_job)) return mismatch("event.invalid_monitor_ready");
    copy = nullptr;
    if (!DuplicateHandle(self, u, self, &copy, SYNCHRONIZE, TRUE, 0)) {
        const Status first = api("event.duplicate_unblock");
        receipt_.uncertain_acquisition = true;
        return first;
    }
    if (!retain_new(worker_[unblock], copy, occupied_job)) return mismatch("event.invalid_worker_unblock");

    Status observed = flags(worker_[ready], HANDLE_FLAG_INHERIT, "event.worker_ready_flags");
    if (!observed.ok()) return observed;
    observed = flags(worker_[unblock], HANDLE_FLAG_INHERIT, "event.worker_unblock_flags");
    if (!observed.ok()) return observed;
    observed = flags(monitor_[ready], 0, "event.monitor_ready_flags");
    if (!observed.ok()) return observed;
    observed = flags(monitor_[unblock], 0, "event.monitor_unblock_flags");
    if (!observed.ok()) return observed;

    // Require affirmative same-object observations, not equality of integers.
    if (!CompareObjectHandles(worker_[ready], monitor_[ready])) return mismatch("event.ready_pair");
    if (!CompareObjectHandles(worker_[unblock], monitor_[unblock])) return mismatch("event.unblock_pair");
    // Disjointness originates in two successful unnamed CreateEventExW calls;
    // a FALSE comparison, by itself, is not valid evidence of a fresh event.
    if (CompareObjectHandles(monitor_[ready], monitor_[unblock])) return mismatch("event.crossed");
    for (unsigned index : {ready, unblock}) {
        const char* stage = index == ready ? "event.initial_ready" : "event.initial_unblock";
        const DWORD wait = WaitForSingleObject(monitor_[index], 0);
        if (wait == WAIT_FAILED) return api(stage);
        if (wait != WAIT_TIMEOUT) return mismatch(stage, wait);
    }
    return pass;
}

Status FixedWorkerEvents::prepare() noexcept {
    return prepare_separate_from(nullptr);
}

Status FixedWorkerEvents::prepare_separate_from(HANDLE occupied_job) noexcept {
    if (attempted_ || closed_) return mismatch("event.not_fresh");
    attempted_ = true;
    const Status first = acquire(occupied_job);
    if (!first.ok()) (void)close();
    return first;
}

FixedEventClose FixedWorkerEvents::close() noexcept {
    if (!closed_) {
        closed_ = true;
        for (unsigned index : {ready, unblock}) receipt_.worker[index] = retire(worker_[index]);
        for (unsigned index : {ready, unblock}) receipt_.monitor[index] = retire(monitor_[index]);
    }
    return receipt_; // original close outcomes, even after a failure or repeated call
}
FixedWorkerEvents::~FixedWorkerEvents() { (void)close(); }
} // namespace nw160
