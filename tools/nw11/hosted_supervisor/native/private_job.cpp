#include "private_job.hpp"

#include <cstddef>
#include <utility>

namespace nw160 {
namespace {
constexpr Status pass{Kind::Ok, "ok", 0};
Status api(const char* stage) noexcept {
    return {Kind::ApiFailure, stage, GetLastError()};
}
Status mismatch(const char* field, DWORD observed) noexcept {
    return {Kind::Mismatch, field, observed};
}

// Query outputs are not examined unless the call succeeded and enough bytes
// were returned. In particular ERROR_MORE_DATA never means an empty PID list.
template <class T>
Status read_job(HANDLE h, JOBOBJECTINFOCLASS info, T& out,
                const char* operation, const char* length_field,
                DWORD minimum = static_cast<DWORD>(sizeof(T))) noexcept {
    constexpr DWORD capacity = static_cast<DWORD>(sizeof(T));
    DWORD written = 0;
    if (!QueryInformationJobObject(h, info, &out, capacity, &written))
        return api(operation);
    if (written < minimum || written > capacity)
        return mismatch(length_field, written);
    return pass;
}
} // namespace

Status detail::inspect_borrowed_empty(HANDLE h) noexcept {
    // NULL would query the hosting job under QueryInformationJobObject.
    if (h == nullptr) return mismatch("job.nonnull", 0);

    DWORD flags = 0;
    if (!GetHandleInformation(h, &flags)) return api("GetHandleInformation");
    if (flags & HANDLE_FLAG_INHERIT) return mismatch("handle.inheritable", flags);

    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits{};
    Status q = read_job(h, JobObjectExtendedLimitInformation, limits,
                        "Query.extended_limits", "extended_limits.returned_bytes");
    if (!q.ok()) return q;
    const DWORD policy = limits.BasicLimitInformation.LimitFlags;
    if (!(policy & JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)) return mismatch("job.kill_on_close", policy);
    if (policy & JOB_OBJECT_LIMIT_BREAKAWAY_OK) return mismatch("job.breakaway", policy);
    if (policy & JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK) return mismatch("job.silent_breakaway", policy);

    BOOL member = FALSE;
    if (!IsProcessInJob(GetCurrentProcess(), h, &member)) return api("IsProcessInJob");
    if (member != FALSE) return mismatch("job.monitor_member", static_cast<DWORD>(member));

    JOBOBJECT_BASIC_ACCOUNTING_INFORMATION accounts{};
    q = read_job(h, JobObjectBasicAccountingInformation, accounts,
                 "Query.accounting", "accounting.returned_bytes");
    if (!q.ok()) return q;
    if (accounts.TotalProcesses != 0) return mismatch("job.total_processes", accounts.TotalProcesses);
    if (accounts.ActiveProcesses != 0) return mismatch("job.active_processes", accounts.ActiveProcesses);

    JOBOBJECT_BASIC_PROCESS_ID_LIST ids{};
    // Empty lists need just the header. Never access the one-element tail.
    q = read_job(h, JobObjectBasicProcessIdList, ids, "Query.pid_list", "pid_list.returned_bytes",
                 static_cast<DWORD>(offsetof(JOBOBJECT_BASIC_PROCESS_ID_LIST, ProcessIdList)));
    if (!q.ok()) return q;
    if (ids.NumberOfAssignedProcesses != 0)
        return mismatch("pid_list.assigned", ids.NumberOfAssignedProcesses);
    if (ids.NumberOfProcessIdsInList != 0)
        return mismatch("pid_list.listed", ids.NumberOfProcessIdsInList);
    return pass;
}

PrivateJob::PrivateJob(PrivateJob&& other) noexcept
    : handle_(std::exchange(other.handle_, nullptr)) {}

PrivateJob::~PrivateJob() {
    (void)close(); // last resort only; the acceptance path explicitly checks close()
}

CloseResult PrivateJob::close() noexcept {
    HANDLE h = std::exchange(handle_, nullptr); // one attempt; never retry a stale handle
    if (h == nullptr) return {CloseState::NoHandle, 0};
    if (!CloseHandle(h)) return {CloseState::Unverified, GetLastError()};
    return {CloseState::Closed, 0};
}

Status PrivateJob::inspect_empty() const noexcept {
    return detail::inspect_borrowed_empty(handle_);
}

Creation PrivateJob::create() noexcept {
    PrivateJob owner(CreateJobObjectW(nullptr, nullptr));
    if (owner.handle_ == nullptr) {
        const Status first = api("CreateJobObjectW");
        return {std::move(owner), first, {CloseState::NoHandle, 0}};
    }
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits{};
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    Status first = pass;
    if (!SetInformationJobObject(owner.handle_, JobObjectExtendedLimitInformation, &limits,
                                 static_cast<DWORD>(sizeof(limits))))
        first = api("Set.extended_limits");
    else
        first = owner.inspect_empty(); // independent OS readback, not the struct passed to Set
    if (!first.ok()) {
        const CloseResult closed = owner.close();
        return {std::move(owner), first, closed};
    }
    return {std::move(owner), pass, {CloseState::StillOwned, 0}};
}
} // namespace nw160
