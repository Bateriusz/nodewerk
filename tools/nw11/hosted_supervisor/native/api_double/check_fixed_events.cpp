#include "fixed_events.hpp"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <type_traits>

// The only OS here is a deterministic handle table. No child is launched.
namespace {
using namespace nw160;
using Events = FixedWorkerEvents;
static_assert(!std::is_copy_constructible_v<Events> && !std::is_move_constructible_v<Events>);
static_assert(!std::is_copy_assignable_v<Events> && !std::is_move_assignable_v<Events>);
int storage[4]{}, foreign{};
HANDLE token(int id) { return &storage[id]; }
int which(HANDLE h) {
    for (int i = 0; i < 4; ++i) if (h == token(i)) return i;
    return -1;
}
unsigned checks = 0;
void check(bool v) {
    ++checks;
    if (!v) { std::fprintf(stderr, "failed check %u\n", checks); std::exit(1); }
}
struct Script {
    unsigned step = 0, fail = 99, invalid = 99, bad_flags = 99, wait_at = 99;
    DWORD last = 0, wrong_flags = 0, wait_value = WAIT_TIMEOUT;
    HANDLE invalid_value = nullptr;
    unsigned close_mask = 0, bad_pairs = 0;
    bool seen[4]{}, closed[4]{}, replacement[4]{};
    unsigned replacement_closes = 0;
    unsigned closes = 0;
} s;
constexpr DWORD eid(unsigned step) { return 600u + step; }
unsigned step() { return ++s.step; }
HANDLE result_at(unsigned call, int id) {
    if (s.invalid == call) return s.invalid_value;
    s.seen[id] = true; return token(id);
}
constexpr const char* names[] = {"", "event.create_ready", "event.create_unblock",
    "event.duplicate_ready", "event.duplicate_unblock", "event.worker_ready_flags",
    "event.worker_unblock_flags", "event.monitor_ready_flags", "event.monitor_unblock_flags",
    "event.ready_pair", "event.unblock_pair", "event.crossed",
    "event.initial_ready", "event.initial_unblock"};
void inspect_close(const FixedEventClose& c, bool uncertain) {
    check(c.uncertain_acquisition == uncertain);
    const CloseResult used[] = {c.worker[0], c.monitor[1], c.monitor[0], c.worker[1]};
    for (unsigned i = 0; i < 4; ++i) {
        const auto expected = !s.seen[i] ? CloseState::NoHandle :
            ((s.close_mask >> i) & 1u) ? CloseState::Unverified : CloseState::Closed;
        check(used[i].state == expected);
        check(used[i].error == (expected == CloseState::Unverified ? 800u+i : 0));
        check(s.closed[i] == s.seen[i]);
    }
}
}
HANDLE GetCurrentProcess() { return INVALID_HANDLE_VALUE; }
HANDLE GetCurrentThread() { return reinterpret_cast<HANDLE>(static_cast<std::intptr_t>(-2)); }
DWORD GetLastError() { return s.last; }
HANDLE CreateEventExW(SECURITY_ATTRIBUTES* sa, const wchar_t* name, DWORD flags, DWORD access) {
    const unsigned i = step(); check(i == 1 || i == 2);
    check(!name && flags == CREATE_EVENT_MANUAL_RESET && access == (SYNCHRONIZE | EVENT_MODIFY_STATE));
    if (i == 1) check(sa && sa->nLength == sizeof(*sa) && !sa->lpSecurityDescriptor && sa->bInheritHandle == TRUE);
    else check(!sa);
    if (i == s.fail) { s.last = eid(i); return nullptr; }
    return result_at(i, static_cast<int>(i-1));
}
BOOL DuplicateHandle(HANDLE from, HANDLE source, HANDLE to, HANDLE* output, DWORD access, BOOL inherit, DWORD options) {
    const unsigned i = step(); check(i == 3 || i == 4);
    check(from == GetCurrentProcess() && to == GetCurrentProcess() && source == token(i == 3 ? 0 : 1));
    check(output && !*output && access == SYNCHRONIZE && inherit == (i == 3 ? FALSE : TRUE) && !options);
    if (i == s.fail) { *output = &foreign; s.last = eid(i); return FALSE; }
    *output = result_at(i, static_cast<int>(i-1)); return TRUE;
}
BOOL GetHandleInformation(HANDLE h, DWORD* flags) {
    const unsigned i = step(); check(i >= 5 && i <= 8 && flags);
    const int ids[] = {0, 3, 2, 1};
    check(h == token(ids[i-5]));
    if (i == s.fail) { s.last = eid(i); return FALSE; }
    *flags = i == s.bad_flags ? s.wrong_flags : i < 7 ? HANDLE_FLAG_INHERIT : 0; return TRUE;
}
BOOL CompareObjectHandles(HANDLE x, HANDLE y) {
    const unsigned i = step(); check(i >= 9 && i <= 11);
    const int xx[] = {0, 3, 2}, yy[] = {2, 1, 1};
    check(x == token(xx[i-9]) && y == token(yy[i-9]));
    return (i != 11) != (s.bad_pairs == i);
}
DWORD WaitForSingleObject(HANDLE h, DWORD ms) {
    const unsigned i = step(); check(!ms && (i == 12 || i == 13) && h == token(i == 12 ? 2 : 1));
    if (i == s.fail) { s.last = eid(i); return WAIT_FAILED; }
    return i == s.wait_at ? s.wait_value : WAIT_TIMEOUT;
}
BOOL CloseHandle(HANDLE h) {
    const int i = which(h); check(i >= 0);
    if (s.replacement[i]) { ++s.replacement_closes; s.replacement[i] = false; return TRUE; }
    check(s.seen[i] && !s.closed[i]);
    ++s.closes; s.closed[i] = true; s.last = 800u + static_cast<unsigned>(i);
    return !(s.close_mask & (1u << i));
}
namespace {
void exercise(Kind kind, const char* stage, DWORD value, bool uncertain) {
    unsigned calls;
    {
        Events e;
        const Status first = e.prepare();
        check(first.kind == kind && !std::strcmp(first.stage, stage) && first.value == value);
        if (!first.ok()) for (int i = 0; i != 4; ++i) check(s.seen[i] == s.closed[i]);
        else check(!s.closes);
        calls = s.step;
        check(!e.prepare().ok() && s.step == calls); // success and failure are one-shot
        inspect_close(e.close(), uncertain);
        const unsigned retired = s.closes;
        // Re-use the same numeric slots after an ambiguous close. No second
        // close may reach a replacement handle; report the original receipt.
        for (int i = 0; i < 4; ++i) s.replacement[i] = s.closed[i];
        inspect_close(e.close(), uncertain);
        check(s.closes == retired && !s.replacement_closes);
        check(!e.prepare().ok() && s.step == calls);
    }
    check(s.step == calls && !s.replacement_closes); s = {};
}
}
int main() {
    for (unsigned mask = 0; mask < 16; ++mask) {
        s.close_mask = mask; exercise(Kind::Ok, "ok", 0, false);
    }
    for (unsigned i : {1u,2u,3u,4u,5u,6u,7u,8u,12u,13u}) {
        s.fail = i; s.close_mask = 15; exercise(Kind::ApiFailure, names[i], eid(i), i == 3 || i == 4);
    }
    const char* invalid[] = {"", "event.invalid_worker_ready", "event.invalid_monitor_unblock",
                            "event.invalid_monitor_ready", "event.invalid_worker_unblock"};
    for (unsigned i = 1; i <= 4; ++i) {
        for (HANDLE h : {GetCurrentProcess(),GetCurrentThread()}) {
            s.invalid = i; s.invalid_value = h; exercise(Kind::Mismatch, invalid[i], 0, true);
        }
        for (unsigned prev = 1; prev < i; ++prev) {
            s.invalid = i; s.invalid_value = token(static_cast<int>(prev-1));
            exercise(Kind::Mismatch, invalid[i], 0, true);
        }
        if (i >= 3) { s.invalid = i; exercise(Kind::Mismatch, invalid[i], 0, true); }
    }
    for (unsigned i = 5; i <= 8; ++i) {
        for (DWORD wrong : {(i < 7 ? 0u : HANDLE_FLAG_INHERIT), 2u, 3u}) {
            s.bad_flags = i; s.wrong_flags = wrong; exercise(Kind::Mismatch, names[i], wrong, false);
        }
    }
    for (unsigned i : {9u,10u,11u}) { s.bad_pairs = i; exercise(Kind::Mismatch, names[i], 0, false); }
    for (unsigned i : {12u,13u}) {
        for (DWORD result : {WAIT_OBJECT_0, 0x80u, 77u}) {
            s.wait_at = i; s.wait_value = result; exercise(Kind::Mismatch, names[i], result, false);
        }
    }
    {
        Events e;
        inspect_close(e.close(), false); check(!e.prepare().ok());
        check(!s.step && !s.closes);
    }
    {
        Events e;
        check(e.prepare().ok()); // destructor retires retained handles, not evidence for the caller
    }
    check(s.closes == 4);
    std::printf("NW160_FIXED_EVENTS_DOUBLE=%u checks passed\n", checks);
}
