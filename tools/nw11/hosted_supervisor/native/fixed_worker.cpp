#include "fixed_worker.hpp"
#include <limits>

namespace nw160 {
WorkerExit run_fixed_worker(WorkerArm arm, HANDLE ready, HANDLE unblock) noexcept {
    if ((arm != WorkerArm::normal && arm != WorkerArm::last_close) ||
        !ready || !unblock || ready == INVALID_HANDLE_VALUE ||
        unblock == INVALID_HANDLE_VALUE || ready == unblock ||
        CompareObjectHandles(ready, unblock)) {
        return WorkerExit::invalid_input;
    }
    // This execution is later than first possible execution, so its 20 s floor
    // is conservative. The arbiter must establish its own earlier release
    // boundary; it must not trust a timestamp or a duration supplied by W.
    LARGE_INTEGER hz{}, start{}, end{};
    if (!QueryPerformanceFrequency(&hz) || hz.QuadPart <= 0 ||
        hz.QuadPart > (std::numeric_limits<LONGLONG>::max)() / worker_floor_seconds ||
        !QueryPerformanceCounter(&start) || start.QuadPart < 0) {
        return WorkerExit::bad_clock;
    }
    // Both endpoints are manual-reset events created by the future owner,
    // initially nonsignaled. The caller must attest object roles and wait
    // for readiness before releasing the normal arm. No polling/retry loop.
    if (WaitForSingleObject(ready, 0) != WAIT_TIMEOUT ||
        WaitForSingleObject(unblock, 0) != WAIT_TIMEOUT) {
        return WorkerExit::invalid_initial_event;
    }
    if (!SetEvent(ready)) {
        return WorkerExit::readiness_failed;
    }
    const DWORD wait = WaitForSingleObject(unblock, worker_floor_seconds * 1000u);
    if (wait == WAIT_OBJECT_0) {
        return arm == WorkerArm::normal ? WorkerExit::normal_release
                                        : WorkerExit::unexpected_release;
    }
    if (wait != WAIT_TIMEOUT) {
        return WorkerExit::wait_failed;
    }
    if (!QueryPerformanceCounter(&end) || end.QuadPart < start.QuadPart ||
        end.QuadPart - start.QuadPart < hz.QuadPart * worker_floor_seconds) {
        return WorkerExit::bad_clock;
    }
    return arm == WorkerArm::last_close ? WorkerExit::voluntary_last_close_exit
                                       : WorkerExit::normal_release_timeout;
}
} // namespace nw160
