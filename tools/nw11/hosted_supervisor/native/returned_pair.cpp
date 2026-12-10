#include "returned_pair.hpp"
#include <utility>

namespace nw160 {
namespace {
constexpr Status pass{Kind::Ok, "ok", 0};
Status mismatch(const char* stage) noexcept { return {Kind::Mismatch, stage, 0}; }
Status api(const char* stage) noexcept { return {Kind::ApiFailure, stage, GetLastError()}; }
bool valid(HANDLE h) noexcept {
    // Successful CreateProcess returns real, closeable handles, never either
    // of the current process/thread pseudo handles.
    return h != nullptr && h != INVALID_HANDLE_VALUE &&
           h != GetCurrentProcess() && h != GetCurrentThread();
}
Status live(HANDLE h, const char* stage) noexcept {
    const DWORD result = WaitForSingleObject(h, 0);
    if (result == WAIT_FAILED) return api(stage);
    if (result != WAIT_TIMEOUT) return {Kind::Mismatch, stage, result};
    return pass;
}
CloseResult close_one(HANDLE h) noexcept {
    if (!h) return {CloseState::NoHandle, 0};
    if (!CloseHandle(h)) return {CloseState::Unverified, GetLastError()};
    return {CloseState::Closed, 0};
}
}

ReturnedPair::ReturnedPair(ReturnedPair&& other) noexcept
    : held_(std::exchange(other.held_, PROCESS_INFORMATION{})),
      fresh_(std::exchange(other.fresh_, false)) {}
ReturnedPair::~ReturnedPair() { (void)close(); }

Status ReturnedPair::take_created(PROCESS_INFORMATION& original) noexcept {
    if (!fresh_) return mismatch("pair.not_fresh");
    if (!valid(original.hProcess) || !valid(original.hThread) ||
        original.hProcess == original.hThread ||
        !original.dwProcessId || !original.dwThreadId)
        return mismatch("pair.invalid_return");
    fresh_ = false;
    held_ = std::exchange(original, PROCESS_INFORMATION{});
    return pass;
}

Status ReturnedPair::inspect_live(const PrivateJob& job, const MemberIdentity& expected) const noexcept {
    if (!held_.hProcess || !held_.hThread) return mismatch("pair.not_owned");
    if (!expected.pid || expected.pid != held_.dwProcessId)
        return mismatch("pair.expected_process");

    DWORD flags = 0;
    if (!GetHandleInformation(held_.hThread, &flags)) return api("pair.thread_flags");
    if (flags & HANDLE_FLAG_INHERIT) return mismatch("pair.inheritable_thread");
    Status observed = live(held_.hThread, "pair.thread_initial_wait");
    if (!observed.ok()) return observed;
    const DWORD tid = GetThreadId(held_.hThread);
    if (!tid) return api("pair.thread_id");
    if (tid != held_.dwThreadId) return mismatch("pair.returned_thread");
    const DWORD pid = GetProcessIdOfThread(held_.hThread);
    if (!pid) return api("pair.thread_process_id");
    if (pid != held_.dwProcessId) return mismatch("pair.thread_wrong_process");

    // Reuse the specific-job observation on the original retained process:
    // noninheritance, live/ID/creation time/membership/live, not a PID reopen.
    observed = job.inspect_live_member(held_.hProcess, expected);
    if (!observed.ok()) return observed;
    observed = live(held_.hThread, "pair.thread_final_wait");
    if (!observed.ok()) return observed;
    return live(held_.hProcess, "pair.process_final_wait");
}

Status ReturnedPair::inspect_sole_live_worker(const PrivateJob& inner_job,
                                             const MemberIdentity& expected) const noexcept {
    const Status before = inspect_live(inner_job, expected);
    if (!before.ok()) return before;
    // The expected PID was matched to the retained process and its creation
    // time above. One lifetime admission, still active, and no other PID.
    const Status inventory = inner_job.inspect_accounting(1, {1, {expected.pid, 0}});
    if (!inventory.ok()) return inventory;
    return inspect_live(inner_job, expected);
}

PairClose ReturnedPair::close() noexcept {
    fresh_ = false;
    // Invalidate both slots first. A failed CloseHandle is unverified, never
    // retried against a numeric value that might since have been reused.
    PROCESS_INFORMATION owned = std::exchange(held_, PROCESS_INFORMATION{});
    const CloseResult thread = close_one(owned.hThread);
    const CloseResult process = close_one(owned.hProcess);
    return {thread, process};
}
} // namespace nw160
