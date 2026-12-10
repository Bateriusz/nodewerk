#pragma once
#include <windows.h>

namespace nw160 {
// Only the two reviewed fixture arms exist. These exit codes are positive
// observations of the fixture itself, never proof that closing a job killed it.
enum class WorkerArm { normal, last_close };
enum class WorkerExit : DWORD {
    normal_release = 0,
    invalid_input = 71, bad_clock = 72, invalid_initial_event = 73,
    readiness_failed = 74, wait_failed = 75, unexpected_release = 76,
    normal_release_timeout = 77, voluntary_last_close_exit = 78
};
inline constexpr DWORD worker_floor_seconds = 20;
// Borrow dedicated, independently allowlisted inherited events for one call.
// No process creation, termination, command dispatch or job handle access.
WorkerExit run_fixed_worker(WorkerArm arm, HANDLE ready, HANDLE unblock) noexcept;
} // namespace nw160
