#include "private_job.hpp"

#include <cstddef>

namespace nw160 {
namespace {
constexpr Status pass{Kind::Ok, "ok", 0};
// The enrolled N3-B.1 cohort is at most the guard's monitor and worker.
constexpr DWORD max_lifetime_processes = 2;
Status api(const char* stage) noexcept {
    return {Kind::ApiFailure, stage, GetLastError()};
}
Status mismatch(const char* stage, DWORD value = 0) noexcept {
    return {Kind::Mismatch, stage, value};
}
bool valid(HANDLE h) noexcept {
    return h != nullptr && h != INVALID_HANDLE_VALUE;
}
Status live(HANDLE process) noexcept {
    const DWORD result = WaitForSingleObject(process, 0);
    if (result == WAIT_FAILED) return api("member.wait");
    if (result != WAIT_TIMEOUT) return mismatch("member.not_live", result);
    return pass;
}
// Do not index the SDK's one-element array beyond its declared extent.
struct PidBuffer {
    DWORD assigned;
    DWORD listed;
    ULONG_PTR ids[2];
};
static_assert(offsetof(PidBuffer, ids) ==
              offsetof(JOBOBJECT_BASIC_PROCESS_ID_LIST, ProcessIdList));
static_assert(offsetof(PidBuffer, assigned) ==
              offsetof(JOBOBJECT_BASIC_PROCESS_ID_LIST, NumberOfAssignedProcesses));
static_assert(offsetof(PidBuffer, listed) ==
              offsetof(JOBOBJECT_BASIC_PROCESS_ID_LIST, NumberOfProcessIdsInList));
} // namespace

Status detail::inspect_borrowed_accounting(HANDLE job, DWORD total,
                                          const ExpectedMembers& expected) noexcept {
    if (!valid(job)) return mismatch("accounting.job_handle");
    if (expected.count > max_lifetime_processes || total < expected.count)
        return mismatch("accounting.expected_count", expected.count);
    if (total > max_lifetime_processes)
        return mismatch("accounting.expected_total", total);
    for (DWORD i = 0; i < 2; ++i) {
        if ((i < expected.count) != (expected.pids[i] != 0))
            return mismatch("accounting.expected_pid_inventory");
    }
    if (expected.count == 2 && expected.pids[0] == expected.pids[1])
        return mismatch("accounting.expected_duplicate");

    JOBOBJECT_BASIC_ACCOUNTING_INFORMATION accounts{};
    DWORD written = 0;
    constexpr DWORD accounting_capacity = static_cast<DWORD>(sizeof(accounts));
    if (!QueryInformationJobObject(job, JobObjectBasicAccountingInformation,
                                   &accounts, accounting_capacity, &written))
        return api("Query.occupied_accounting");
    if (written != accounting_capacity)
        return mismatch("accounting.returned_bytes", written);
    if (accounts.TotalProcesses != total)
        return mismatch("accounting.total", accounts.TotalProcesses);
    if (accounts.ActiveProcesses != expected.count)
        return mismatch("accounting.active", accounts.ActiveProcesses);

    PidBuffer list{};
    written = 0;
    constexpr DWORD capacity = static_cast<DWORD>(sizeof(list));
    constexpr DWORD header = static_cast<DWORD>(offsetof(PidBuffer, ids));
    if (!QueryInformationJobObject(job, JobObjectBasicProcessIdList,
                                   &list, capacity, &written))
        return api("Query.occupied_pid_list");
    // Never use output after a failed query, including ERROR_MORE_DATA.
    if (written < header || written > capacity)
        return mismatch("pid_list.returned_bytes", written);
    if (list.assigned != expected.count)
        return mismatch("pid_list.assigned", list.assigned);
    if (list.listed != expected.count)
        return mismatch("pid_list.listed", list.listed);
    // Counts are validated and bounded before computing the logical extent.
    // Buffer capacity by itself does not authenticate trailing bytes.
    const DWORD required = header + list.listed * static_cast<DWORD>(sizeof(ULONG_PTR));
    if (written < required)
        return mismatch("pid_list.truncated", written);
    if (written != required)
        return mismatch("pid_list.returned_bytes", written);
    bool found[2]{};
    for (DWORD i = 0; i < list.listed; ++i) {
        bool match = false;
        for (DWORD j = 0; j < expected.count; ++j) {
            if (!found[j] && list.ids[i] == static_cast<ULONG_PTR>(expected.pids[j])) {
                found[j] = true;
                match = true;
                break;
            }
        }
        // Do not publish raw process identifiers in a mismatch receipt.
        if (!match) return mismatch("pid_list.identity");
    }
    return pass;
}

Status detail::inspect_borrowed_member(HANDLE job, HANDLE process,
                                      const MemberIdentity& expected) noexcept {
    if (!valid(job) || !valid(process)) return mismatch("member.handle");
    if (expected.pid == 0 ||
        (expected.created.dwLowDateTime == 0 && expected.created.dwHighDateTime == 0))
        return mismatch("member.expected_identity");
    DWORD flags = 0;
    if (!GetHandleInformation(process, &flags)) return api("member.GetHandleInformation");
    if (flags & HANDLE_FLAG_INHERIT) return mismatch("member.inheritable", flags);
    Status state = live(process);
    if (!state.ok()) return state;
    const DWORD pid = GetProcessId(process);
    if (pid == 0) return api("member.GetProcessId");
    if (pid != expected.pid) return mismatch("member.pid");
    FILETIME created{}, exited{}, kernel{}, user{};
    if (!GetProcessTimes(process, &created, &exited, &kernel, &user))
        return api("member.GetProcessTimes");
    if (created.dwLowDateTime != expected.created.dwLowDateTime ||
        created.dwHighDateTime != expected.created.dwHighDateTime)
        return mismatch("member.creation_time");
    BOOL member = FALSE;
    if (!IsProcessInJob(process, job, &member)) return api("member.IsProcessInJob");
    if (member == FALSE) return mismatch("member.wrong_job");
    return live(process);
}

Status PrivateJob::inspect_accounting(DWORD total, const ExpectedMembers& expected) const noexcept {
    return detail::inspect_borrowed_accounting(handle_, total, expected);
}
Status PrivateJob::inspect_live_member(HANDLE process, const MemberIdentity& expected) const noexcept {
    return detail::inspect_borrowed_member(handle_, process, expected);
}
} // namespace nw160
