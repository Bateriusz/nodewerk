#pragma once

#if defined(_WIN32) && (!defined(_M_X64) || defined(_M_ARM64EC))
#error NW160 childless job control requires the native x64 target
#endif
#include <windows.h>

namespace nw160 {

// A state mismatch is not a fabricated Win32 error. value is the raw native
// error for ApiFailure, the observed field for Mismatch, zero on success.
enum class Kind { Ok, ApiFailure, Mismatch };
struct Status {
    Kind kind;
    const char* stage;
    DWORD value;
    bool ok() const noexcept { return kind == Kind::Ok; }
};

enum class CloseState { NoHandle, StillOwned, Closed, Unverified };
struct CloseResult {
    CloseState state;
    DWORD error;
};

// N3-B.1: quiescent expectations from retained live objects, never a PID reopen.
struct ExpectedMembers {
    DWORD count;
    DWORD pids[2]; // fixed one-worker/monitor+worker scope; unused entries are zero
};
struct MemberIdentity {
    DWORD pid;
    FILETIME created;
};

struct Creation;
class PrivateJob {
public:
    static Creation create() noexcept;
    PrivateJob(const PrivateJob&) = delete;
    PrivateJob& operator=(const PrivateJob&) = delete;
    PrivateJob(PrivateJob&& other) noexcept;
    PrivateJob& operator=(PrivateJob&&) = delete;
    ~PrivateJob();

    // Requery the same held job. No attach-by-name, handle release, or copy.
    Status inspect_empty() const noexcept;
    // Read-only observations in the sole owner's synchronous context. The
    // caller must retain the exact returned process handle and ensure the
    // job is quiescent for accounting. Neither method grants resume or
    // proves suspension, continuity, deadline, termination or cleanup.
    Status inspect_accounting(DWORD total, const ExpectedMembers& expected) const noexcept;
    Status inspect_live_member(HANDLE process, const MemberIdentity& expected) const noexcept;
    [[nodiscard]] CloseResult close() noexcept;

private:
    friend class FixedWorkerAttributes; // no public handle export
    explicit PrivateJob(HANDLE h) noexcept : handle_(h) {}
    HANDLE handle_;
};

struct Creation {
    PrivateJob job;    // live only on success
    Status first;
    CloseResult cleanup;
};

namespace detail {
// Internal observation seam for the childless SDK tests. Never closes,
// assigns, configures or assumes ownership of the supplied handle.
Status inspect_borrowed_empty(HANDLE h) noexcept;
// Same synchronous, read-only borrow contract; tests can inject API doubles.
Status inspect_borrowed_accounting(HANDLE job, DWORD total, const ExpectedMembers& expected) noexcept;
Status inspect_borrowed_member(HANDLE job, HANDLE process, const MemberIdentity& expected) noexcept;
}
} // namespace nw160
