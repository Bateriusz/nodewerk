#include "private_job.hpp"
#include <cstddef>
#include <cstdlib>
#include <cstring>
#include <iostream>

using namespace nw160;
namespace {
int j, p;
constexpr DWORD more_data_error = 234; // ERROR_MORE_DATA in the inert SDK double.
constexpr DWORD pid_bytes(DWORD count) {
    return static_cast<DWORD>(offsetof(JOBOBJECT_BASIC_PROCESS_ID_LIST, ProcessIdList))
        + count * static_cast<DWORD>(sizeof(ULONG_PTR));
}
struct Fake {
    DWORD total = 2, active = 2, assigned = 2, listed = 2;
    ULONG_PTR ids[2] = {23, 17};
    DWORD accounting_bytes = sizeof(JOBOBJECT_BASIC_ACCOUNTING_INFORMATION);
    DWORD list_bytes = pid_bytes(2);
    DWORD flags = 0, pid = 17;
    FILETIME created{10, 20};
    DWORD waits[2] = {WAIT_TIMEOUT, WAIT_TIMEOUT};
    bool accounting_ok = true, list_ok = true, flags_ok = true;
    bool times_ok = true, membership_ok = true, member = true;
    DWORD error = 234;
    int queries = 0, waits_seen = 0, memberships = 0;
} fake;
void reset() { fake = Fake{}; }
int checks = 0;
void check(bool value) {
    if (!value) { std::cerr << "check failed at index " << checks + 1 << '\n'; std::exit(1); }
    ++checks;
}
void stage(Status s, Kind kind, const char* name, DWORD value = 0) {
    check(s.kind == kind && std::strcmp(s.stage, name) == 0 && s.value == value);
}
Status accounts() { return detail::inspect_borrowed_accounting(&j, 2, {2, {17, 23}}); }
Status member() { return detail::inspect_borrowed_member(&j, &p, {17, {10, 20}}); }
}
DWORD GetLastError() { return fake.error; }
BOOL QueryInformationJobObject(HANDLE job, JOBOBJECTINFOCLASS kind, void* data, DWORD capacity, DWORD* bytes) {
    ++fake.queries;
    if (job != &j) std::abort();
    if (kind == JobObjectBasicAccountingInformation) {
        JOBOBJECT_BASIC_ACCOUNTING_INFORMATION row{};
        row.TotalProcesses = fake.total; row.ActiveProcesses = fake.active;
        if (capacity < sizeof(row)) std::abort();
        std::memcpy(data, &row, sizeof(row)); *bytes = fake.accounting_bytes;
        return fake.accounting_ok;
    }
    const DWORD counts[2] = {fake.assigned, fake.listed};
    if (capacity < sizeof(counts) + sizeof(fake.ids)) std::abort();
    std::memcpy(data, counts, sizeof(counts));
    std::memcpy(static_cast<unsigned char*>(data) + sizeof(counts), fake.ids, sizeof(fake.ids));
    *bytes = fake.list_bytes;
    return fake.list_ok;
}
DWORD WaitForSingleObject(HANDLE process, DWORD timeout) {
    if (process != &p || timeout != 0 || fake.waits_seen >= 2) std::abort();
    return fake.waits[fake.waits_seen++];
}
BOOL GetHandleInformation(HANDLE process, DWORD* flags) {
    if (process != &p) std::abort();
    *flags = fake.flags; return fake.flags_ok;
}
DWORD GetProcessId(HANDLE process) { if (process != &p) std::abort(); return fake.pid; }
BOOL GetProcessTimes(HANDLE process, FILETIME* created, FILETIME*, FILETIME*, FILETIME*) {
    if (process != &p) std::abort();
    *created = fake.created; return fake.times_ok;
}
BOOL IsProcessInJob(HANDLE process, HANDLE job, BOOL* member_out) {
    if (process != &p || job != &j) std::abort();
    ++fake.memberships; *member_out = fake.member; return fake.membership_ok;
}
int main() {
    reset(); check(accounts().ok() && fake.queries == 2);
    for (DWORD total = 0; total <= 2; ++total) {
        reset(); fake.total = total; fake.active = fake.assigned = fake.listed = 0;
        fake.list_bytes = pid_bytes(0);
        check(detail::inspect_borrowed_accounting(&j, total, {0, {0, 0}}).ok() && fake.queries == 2);
    }
    reset(); fake.total = fake.active = fake.assigned = fake.listed = 1;
    fake.ids[0] = 17; fake.list_bytes = pid_bytes(1);
    check(detail::inspect_borrowed_accounting(&j, 1, {1, {17, 0}}).ok());

    // Matching counts cannot authorize malformed or whole-slot trailing data.
    for (const DWORD written : {pid_bytes(0)+1, pid_bytes(1)}) {
        reset(); fake.active = fake.assigned = fake.listed = 0; fake.list_bytes = written;
        stage(detail::inspect_borrowed_accounting(&j, 2, {0, {0, 0}}),
              Kind::Mismatch, "pid_list.returned_bytes", written);
    }
    for (const DWORD written : {pid_bytes(1)+1, pid_bytes(2)}) {
        reset(); fake.total = fake.active = fake.assigned = fake.listed = 1;
        fake.ids[0] = 17; fake.list_bytes = written;
        stage(detail::inspect_borrowed_accounting(&j, 1, {1, {17, 0}}),
              Kind::Mismatch, "pid_list.returned_bytes", written);
    }
    reset(); fake.total = fake.active = fake.assigned = fake.listed = 1;
    fake.ids[0] = 17; fake.list_bytes = pid_bytes(1); fake.list_ok = false;
    fake.error = more_data_error;
    stage(detail::inspect_borrowed_accounting(&j, 1, {1, {17, 0}}),
          Kind::ApiFailure, "Query.occupied_pid_list", more_data_error);
    check(fake.queries == 2);

    // Reject even fully matching history with a third lifetime member.
    reset(); fake.total = 3;
    stage(detail::inspect_borrowed_accounting(&j, 3, {2, {17, 23}}),
          Kind::Mismatch, "accounting.expected_total", 3);
    check(fake.queries == 0);
    reset(); fake.total = 3; fake.active = fake.assigned = fake.listed = 0; fake.list_bytes = pid_bytes(0);
    stage(detail::inspect_borrowed_accounting(&j, 3, {0, {0, 0}}),
          Kind::Mismatch, "accounting.expected_total", 3);
    check(fake.queries == 0);
    stage(detail::inspect_borrowed_accounting(&j, 2, {0, {0, 0}}),
          Kind::Mismatch, "accounting.total", 3);
    check(fake.queries == 1);
    reset(); stage(detail::inspect_borrowed_accounting(nullptr, 2, {2, {17, 23}}), Kind::Mismatch, "accounting.job_handle"); check(fake.queries == 0);
    reset(); stage(detail::inspect_borrowed_accounting(&j, 2, {3, {17, 23}}), Kind::Mismatch, "accounting.expected_count", 3);
    reset(); stage(detail::inspect_borrowed_accounting(&j, 2, {1, {17, 23}}), Kind::Mismatch, "accounting.expected_pid_inventory");
    reset(); stage(detail::inspect_borrowed_accounting(&j, 2, {2, {17, 17}}), Kind::Mismatch, "accounting.expected_duplicate");
    reset(); fake.accounting_ok = false; stage(accounts(), Kind::ApiFailure, "Query.occupied_accounting", 234); check(fake.queries == 1);
    reset(); fake.accounting_bytes = 0; stage(accounts(), Kind::Mismatch, "accounting.returned_bytes");
    reset(); fake.accounting_bytes += 1; stage(accounts(), Kind::Mismatch, "accounting.returned_bytes", fake.accounting_bytes);
    reset(); fake.total = 3; stage(accounts(), Kind::Mismatch, "accounting.total", 3); check(fake.queries == 1);
    reset(); fake.active = 1; stage(accounts(), Kind::Mismatch, "accounting.active", 1);
    reset(); fake.list_ok = false; stage(accounts(), Kind::ApiFailure, "Query.occupied_pid_list", 234);
    reset(); fake.list_bytes = 7; stage(accounts(), Kind::Mismatch, "pid_list.returned_bytes", 7);
    reset(); fake.list_bytes += 1; stage(accounts(), Kind::Mismatch, "pid_list.returned_bytes", fake.list_bytes);
    reset(); fake.assigned = 3; stage(accounts(), Kind::Mismatch, "pid_list.assigned", 3);
    reset(); fake.listed = 1; stage(accounts(), Kind::Mismatch, "pid_list.listed", 1);
    reset(); fake.list_bytes -= 1; stage(accounts(), Kind::Mismatch, "pid_list.truncated", fake.list_bytes);
    reset(); fake.ids[0] = 17; stage(accounts(), Kind::Mismatch, "pid_list.identity");
    reset(); fake.ids[1] = 42; stage(accounts(), Kind::Mismatch, "pid_list.identity");
    reset(); check(member().ok() && fake.waits_seen == 2 && fake.memberships == 1);
    reset(); stage(detail::inspect_borrowed_member(nullptr, &p, {17, {10, 20}}), Kind::Mismatch, "member.handle");
    reset(); stage(detail::inspect_borrowed_member(&j, INVALID_HANDLE_VALUE, {17, {10, 20}}), Kind::Mismatch, "member.handle");
    reset(); stage(detail::inspect_borrowed_member(&j, &p, {17, {0, 0}}), Kind::Mismatch, "member.expected_identity");
    reset(); fake.flags_ok = false; stage(member(), Kind::ApiFailure, "member.GetHandleInformation", 234);
    reset(); fake.flags = 1; stage(member(), Kind::Mismatch, "member.inheritable", 1);
    reset(); fake.waits[0] = WAIT_OBJECT_0; stage(member(), Kind::Mismatch, "member.not_live", WAIT_OBJECT_0); check(fake.memberships == 0);
    reset(); fake.waits[0] = WAIT_FAILED; stage(member(), Kind::ApiFailure, "member.wait", 234);
    reset(); fake.pid = 0; stage(member(), Kind::ApiFailure, "member.GetProcessId", 234);
    reset(); fake.pid = 23; stage(member(), Kind::Mismatch, "member.pid");
    reset(); fake.times_ok = false; stage(member(), Kind::ApiFailure, "member.GetProcessTimes", 234);
    reset(); fake.created.dwHighDateTime++; stage(member(), Kind::Mismatch, "member.creation_time");
    reset(); fake.membership_ok = false; stage(member(), Kind::ApiFailure, "member.IsProcessInJob", 234);
    reset(); fake.member = false; stage(member(), Kind::Mismatch, "member.wrong_job");
    reset(); fake.waits[1] = WAIT_OBJECT_0; stage(member(), Kind::Mismatch, "member.not_live", WAIT_OBJECT_0);
    reset(); fake.waits[1] = WAIT_FAILED; stage(member(), Kind::ApiFailure, "member.wait", 234);
    std::cout << checks << " occupied observation assertions passed\n";
}
