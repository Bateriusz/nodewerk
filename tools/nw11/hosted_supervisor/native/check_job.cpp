// Childless SDK controls: no process/job assignment, worker or GPU.
#include "private_job.hpp"

#include <cstring>
#include <iostream>
#include <type_traits>
#include <utility>

namespace {
using namespace nw160;
static_assert(!std::is_copy_constructible_v<PrivateJob>);
static_assert(!std::is_copy_assignable_v<PrivateJob>);
static_assert(std::is_nothrow_move_constructible_v<PrivateJob>);

bool outcome(const char* label, Status got, Kind kind, const char* stage) {
    if (got.kind == kind && std::strcmp(got.stage, stage) == 0) return true;
    std::cerr << label << ": unexpected stage=" << got.stage
              << " kind=" << static_cast<int>(got.kind) << " value=" << got.value << '\n';
    return false;
}
bool win_failure(const char* stage, DWORD error) {
    std::cerr << stage << " Win32=" << error << '\n';
    return false;
}
bool close_test_handle(HANDLE h) {
    if (!CloseHandle(h)) return win_failure("fixture.close", GetLastError());
    return true;
}

bool positive() {
    Creation born = PrivateJob::create();
    if (!outcome("create", born.first, Kind::Ok, "ok") ||
        born.cleanup.state != CloseState::StillOwned) {
        std::cerr << "factory cleanup=" << static_cast<int>(born.cleanup.state)
                  << " error=" << born.cleanup.error << '\n';
        return false;
    }
    PrivateJob owner(std::move(born.job));
    bool ok = outcome("moved-from", born.job.inspect_empty(), Kind::Mismatch, "job.nonnull");
    if (!outcome("moved-to", owner.inspect_empty(), Kind::Ok, "ok")) ok = false;
    const auto closed = owner.close();
    if (closed.state != CloseState::Closed) {
        std::cerr << "explicit close state=" << static_cast<int>(closed.state)
                  << " Win32=" << closed.error << '\n';
        ok = false;
    }
    if (owner.close().state != CloseState::NoHandle) ok = false;
    return ok;
}

// Configure only a fresh disposable fixture. Production has no policy knobs.
bool policy_negative(DWORD flags, bool inheritable, const char* field) {
    HANDLE h = CreateJobObjectW(nullptr, nullptr);
    if (!h) return win_failure("fixture.create", GetLastError());
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION config{};
    config.BasicLimitInformation.LimitFlags = flags;
    bool ok = true;
    if (!SetInformationJobObject(h, JobObjectExtendedLimitInformation, &config,
                                 static_cast<DWORD>(sizeof(config))))
        ok = win_failure("fixture.set", GetLastError());
    else if (inheritable && !SetHandleInformation(h, HANDLE_FLAG_INHERIT, HANDLE_FLAG_INHERIT))
        ok = win_failure("fixture.set_inherit", GetLastError());
    else {
        const Status got = detail::inspect_borrowed_empty(h);
        ok = outcome("policy control", got, Kind::Mismatch, field);
        const DWORD observed = inheritable ? HANDLE_FLAG_INHERIT : flags;
        // The returned diagnostic is the complete observed mask, not a made-up error.
        if (ok && got.value != observed) {
            std::cerr << field << " mask=" << got.value << " expected=" << observed << '\n';
            ok = false;
        }
    }
    const bool closed = close_test_handle(h);  // the observer never owned it
    return ok && closed;
}

bool non_job() {
    HANDLE event = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    if (!event) return win_failure("fixture.create_event", GetLastError());
    const Status got = detail::inspect_borrowed_empty(event);
    bool ok = outcome("borrowed event", got, Kind::ApiFailure, "Query.extended_limits");
    if (got.value == ERROR_SUCCESS) ok = false;
    // A real kernel call still succeeds on the borrowed object's original handle.
    if (!SetEvent(event)) ok = win_failure("fixture.event_still_owned", GetLastError());
    const bool closed = close_test_handle(event);
    return ok && closed;
}
} // namespace

int main() {
    if (!positive() ||
        !policy_negative(0, false, "job.kill_on_close") ||
        !policy_negative(JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_BREAKAWAY_OK,
                         false, "job.breakaway") ||
        !policy_negative(JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK,
                         false, "job.silent_breakaway") ||
        !policy_negative(JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE, true, "handle.inheritable") ||
        !non_job()) return 1;
    std::cout << "NW160_N3A_CHILDLESS_CHECKS=PASS\n";
    return 0;
}
