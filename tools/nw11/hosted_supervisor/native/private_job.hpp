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
    [[nodiscard]] CloseResult close() noexcept;

private:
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
}
} // namespace nw160
