#include "fixed_worker.hpp"
#include <cstdlib>
#include <cstdio>
#include <limits>
#include <string>

namespace {
int one{}, two{};
const HANDLE ready = &one, unblock = &two;
struct Script {
    std::string calls;
    LONGLONG hz = 10000000, start = 29, end = 200000029;
    DWORD initial_ready = WAIT_TIMEOUT, initial_unblock = WAIT_TIMEOUT;
    DWORD final_wait = WAIT_TIMEOUT;
    bool same = false, set = true, frequency = true, entry = true, finish = true;
    unsigned qpc = 0;
} s;
unsigned tests = 0;
using nw160::WorkerArm;
using nw160::WorkerExit;
void check(WorkerArm arm, WorkerExit result, const char* trace,
           HANDLE r = ready, HANDLE u = unblock) {
    ++tests;
    if (nw160::run_fixed_worker(arm, r, u) != result || s.calls != trace) {
        std::fprintf(stderr, "case %u: trace '%s', expected '%s'\n",
                     tests, s.calls.c_str(), trace);
        std::exit(1);
    }
    s = {};
}
}

BOOL CompareObjectHandles(HANDLE r, HANDLE u) {
    if (r != ready || u != unblock) std::abort();
    s.calls += 'C'; return s.same;
}
BOOL QueryPerformanceFrequency(LARGE_INTEGER* out) {
    s.calls += 'F'; out->QuadPart = s.hz; return s.frequency;
}
BOOL QueryPerformanceCounter(LARGE_INTEGER* out) {
    if (++s.qpc == 1) { s.calls += 'S'; out->QuadPart = s.start; return s.entry; }
    if (s.qpc != 2) std::abort();
    s.calls += 'E'; out->QuadPart = s.end; return s.finish;
}
DWORD WaitForSingleObject(HANDLE h, DWORD ms) {
    if (!ms && h == ready) { s.calls += 'r'; return s.initial_ready; }
    if (!ms && h == unblock) { s.calls += 'u'; return s.initial_unblock; }
    if (ms != 20000 || h != unblock) std::abort();
    s.calls += 'W'; return s.final_wait;
}
BOOL SetEvent(HANDLE h) {
    if (h != ready) std::abort();
    s.calls += 'R'; return s.set;
}

int main() {
    constexpr auto n = WorkerArm::normal, l = WorkerArm::last_close;
    using E = WorkerExit;
    check(static_cast<WorkerArm>(2), E::invalid_input, "");
    check(n, E::invalid_input, "", nullptr, unblock);
    check(n, E::invalid_input, "", ready, nullptr);
    check(n, E::invalid_input, "", INVALID_HANDLE_VALUE, unblock);
    check(n, E::invalid_input, "", ready, INVALID_HANDLE_VALUE);
    check(l, E::invalid_input, "", ready, ready);
    s.same = true; check(l, E::invalid_input, "C");
    s.frequency = false; check(n, E::bad_clock, "CF");
    s.hz = 0; check(n, E::bad_clock, "CF");
    s.hz = -1; check(l, E::bad_clock, "CF");
    s.hz = std::numeric_limits<LONGLONG>::max() / 20 + 1;
    check(l, E::bad_clock, "CF");
    s.entry = false; check(n, E::bad_clock, "CFS");
    s.start = -1; check(n, E::bad_clock, "CFS");
    for (DWORD bad : {WAIT_OBJECT_0, WAIT_FAILED, DWORD{0x80}}) {
        s.initial_ready = bad; check(l, E::invalid_initial_event, "CFSr");
        s.initial_unblock = bad; check(n, E::invalid_initial_event, "CFSru");
    }
    s.set = false; check(n, E::readiness_failed, "CFSruR");
    s.final_wait = WAIT_OBJECT_0; check(n, E::normal_release, "CFSruRW");
    s.final_wait = WAIT_OBJECT_0; check(l, E::unexpected_release, "CFSruRW");
    for (DWORD bad : {WAIT_FAILED, DWORD{0x80}, DWORD{99}}) {
        s.final_wait = bad; check(l, E::wait_failed, "CFSruRW");
    }
    s.finish = false; check(l, E::bad_clock, "CFSruRWE");
    s.end = s.start - 1; check(l, E::bad_clock, "CFSruRWE");
    --s.end; check(l, E::bad_clock, "CFSruRWE");
    check(l, E::voluntary_last_close_exit, "CFSruRWE");
    ++s.end; check(l, E::voluntary_last_close_exit, "CFSruRWE");
    check(n, E::normal_release_timeout, "CFSruRWE");
    s.hz = std::numeric_limits<LONGLONG>::max() / 20;
    s.start = 0; s.end = s.hz * 20;
    check(l, E::voluntary_last_close_exit, "CFSruRWE");
    std::printf("NW160_FIXED_WORKER_DOUBLE=%u cases passed\n", tests);
}
