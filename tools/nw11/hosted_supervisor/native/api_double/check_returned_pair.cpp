#include "returned_pair.hpp"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <type_traits>
#include <utility>
#include <vector>

using namespace nw160;
namespace {
int pt, tt, jt;
const HANDLE ph = &pt, th = &tt, jh = &jt;
constexpr DWORD pid = 123, tid = 456;
const MemberIdentity expected{pid,{4,5}};
PROCESS_INFORMATION original() { return {ph, th, pid, tid}; }
bool empty(const PROCESS_INFORMATION& p) {
    return !p.hProcess && !p.hThread && !p.dwProcessId && !p.dwThreadId;
}
struct Controls {
    const char* fail = "";
    DWORD flagsT=0, flagsP=0, thread=tid, threadProcess=pid, process=pid;
    FILETIME creation{4,5};
    bool member=true;
    DWORD waitT[4]{WAIT_TIMEOUT,WAIT_TIMEOUT,WAIT_TIMEOUT,WAIT_TIMEOUT};
    DWORD waitP[6]{WAIT_TIMEOUT,WAIT_TIMEOUT,WAIT_TIMEOUT,WAIT_TIMEOUT,WAIT_TIMEOUT,WAIT_TIMEOUT};
    bool expect_inventory=false, lose_membership_after=false;
    unsigned accounting_reads=0, list_reads=0;
    DWORD total=1, active=1, assigned=1, listed=1;
    ULONG_PTR listed_pid=pid;
    DWORD list_bytes=2*sizeof(DWORD)+sizeof(ULONG_PTR);
    unsigned ti=0, pi=0;
    bool closeT=true, closeP=true; DWORD last=0;
    std::vector<HANDLE> closed;
} s;
unsigned assertions=0;
void need(bool x) { if (!x) { std::fprintf(stderr, "failed assertion %u\n",assertions+1); std::abort(); } ++assertions; }
void reset() { s=Controls{}; }
bool fail(const char* x) {
    if (std::strcmp(s.fail,x)==0) { s.last=87; return true; }
    return false;
}
void check(Status r,Kind k,const char* stage,DWORD value=0) {
    need(r.kind==k && std::strcmp(r.stage,stage)==0 && r.value==value);
}
}

// The test substitutes ONLY the childless job factory/destructor. All
// process/thread checking, including PrivateJob::inspect_live_member, is the
// unmodified implementation bound to this token and inert SDK doubles.
Creation PrivateJob::create() noexcept {
    return {PrivateJob(jh),{Kind::Ok,"ok",0},{CloseState::StillOwned,0}};
}
PrivateJob::~PrivateJob() = default;
HANDLE GetCurrentProcess() { return INVALID_HANDLE_VALUE; }
HANDLE GetCurrentThread() { return reinterpret_cast<HANDLE>(static_cast<std::intptr_t>(-2)); }
DWORD GetLastError() { return s.last; }
BOOL GetHandleInformation(HANDLE h,DWORD* f) {
    if (h==th) { *f=s.flagsT; return !fail("flagsT"); }
    if (h!=ph) std::abort();
    *f=s.flagsP; return !fail("flagsP");
}
DWORD GetThreadId(HANDLE h) { if(h!=th) std::abort(); return fail("tid")?0:s.thread; }
DWORD GetProcessIdOfThread(HANDLE h) { if(h!=th) std::abort(); return fail("owner")?0:s.threadProcess; }
DWORD GetProcessId(HANDLE h) { if(h!=ph) std::abort(); return fail("pid")?0:s.process; }
BOOL GetProcessTimes(HANDLE h,FILETIME* c,FILETIME*,FILETIME*,FILETIME*) {
    if(h!=ph) std::abort();
    *c=s.creation; return !fail("times");
}
BOOL IsProcessInJob(HANDLE p,HANDLE j,BOOL* m) {
    if(p!=ph || j!=jh) std::abort();
    *m=s.member; return !fail("member");
}
DWORD WaitForSingleObject(HANDLE h,DWORD ms) {
    if(ms!=0) std::abort();
    s.last=87;
    if(h==th && s.ti<4) return s.waitT[s.ti++];
    if(h==ph && s.pi<6) return s.waitP[s.pi++];
    std::abort();
}
BOOL QueryInformationJobObject(HANDLE j,JOBOBJECTINFOCLASS kind,void* out,DWORD capacity,DWORD* written) {
    // Reject a foreign job, early enumeration or second enumeration. These
    // calls must sit between two point observations, not before or after both.
    need(s.expect_inventory && j==jh && out && written && s.ti==2 && s.pi==3);
    if(kind==JobObjectBasicAccountingInformation) {
        need(++s.accounting_reads==1 && !s.list_reads);
        JOBOBJECT_BASIC_ACCOUNTING_INFORMATION row{};
        need(capacity==sizeof(row));row.TotalProcesses=s.total;row.ActiveProcesses=s.active;
        std::memcpy(out,&row,sizeof(row));*written=sizeof(row);
        return !fail("accounting");
    }
    need(kind==JobObjectBasicProcessIdList && s.accounting_reads==1 && ++s.list_reads==1);
    struct List { DWORD assigned, listed; ULONG_PTR ids[2]; };
    const List row{s.assigned,s.listed,{s.listed_pid,pid+1}};
    need(capacity==sizeof(row));std::memcpy(out,&row,sizeof(row));*written=s.list_bytes;
    if(s.lose_membership_after) s.member=false;
    return !fail("inventory");
}
BOOL CloseHandle(HANDLE h) {
    s.closed.push_back(h);
    if(h==th) {s.last=101;return s.closeT;}
    if(h==ph) {s.last=102;return s.closeP;}
    std::abort();
}

int main() {
    static_assert(!std::is_copy_constructible_v<ReturnedPair> && !std::is_copy_assignable_v<ReturnedPair>);
    static_assert(std::is_nothrow_move_constructible_v<ReturnedPair> && !std::is_move_assignable_v<ReturnedPair>);
    const auto j=PrivateJob::create();
    for(unsigned i=0;i<9;++i) {
        ReturnedPair a;auto p=original();
        switch(i) {
        case 0:p.hProcess=nullptr;break; case 1:p.hThread=nullptr;break;
        case 2:p.hProcess=INVALID_HANDLE_VALUE;break; case 3:p.hThread=INVALID_HANDLE_VALUE;break;
        case 4:p.hThread=p.hProcess;break; case 5:p.dwProcessId=0;break; case 6:p.dwThreadId=0;break;
        case 7:p.hThread=GetCurrentThread();break; case 8:p.hProcess=GetCurrentThread();break;
        }
        const auto old=p;
        check(a.take_created(p), Kind::Mismatch, "pair.invalid_return");
        need(p.hProcess==old.hProcess && p.hThread==old.hThread &&
             p.dwProcessId==old.dwProcessId && p.dwThreadId==old.dwThreadId);
        check(a.inspect_live(j.job,expected),Kind::Mismatch,"pair.not_owned");
    }
    need(s.closed.empty());
    auto inspect=[&](Kind kind,const char* label,DWORD value=0,MemberIdentity e=expected) {
        ReturnedPair a;auto p=original();need(a.take_created(p).ok());need(empty(p));
        p.hProcess=jh;p.hThread=jh;p.dwProcessId=1;p.dwThreadId=2; // source no longer aliases owner
        check(a.inspect_live(j.job,e),kind,label,value);
        const auto c=a.close();need(c.thread.state==CloseState::Closed && c.process.state==CloseState::Closed);
        need(s.closed==std::vector<HANDLE>{th,ph});
        reset();
    };
    inspect(Kind::Ok,"ok");
    inspect(Kind::Mismatch,"pair.expected_process",0,{pid+1,{4,5}});
    inspect(Kind::Mismatch,"member.expected_identity",0,{pid,{0,0}});
    s.fail="flagsT";inspect(Kind::ApiFailure,"pair.thread_flags",87);
    s.flagsT=HANDLE_FLAG_INHERIT;inspect(Kind::Mismatch,"pair.inheritable_thread");
    s.waitT[0]=WAIT_FAILED;inspect(Kind::ApiFailure,"pair.thread_initial_wait",87);
    s.waitT[0]=WAIT_OBJECT_0;inspect(Kind::Mismatch,"pair.thread_initial_wait");
    s.fail="tid";inspect(Kind::ApiFailure,"pair.thread_id",87);
    s.thread=tid+1;inspect(Kind::Mismatch,"pair.returned_thread");
    s.fail="owner";inspect(Kind::ApiFailure,"pair.thread_process_id",87);
    s.threadProcess=pid+1;inspect(Kind::Mismatch,"pair.thread_wrong_process");
    s.fail="flagsP";inspect(Kind::ApiFailure,"member.GetHandleInformation",87);
    s.flagsP=HANDLE_FLAG_INHERIT;inspect(Kind::Mismatch,"member.inheritable",HANDLE_FLAG_INHERIT);
    s.waitP[0]=WAIT_FAILED;inspect(Kind::ApiFailure,"member.wait",87);
    s.process=pid+1;inspect(Kind::Mismatch,"member.pid");
    s.creation.dwHighDateTime++;inspect(Kind::Mismatch,"member.creation_time");
    s.fail="member";inspect(Kind::ApiFailure,"member.IsProcessInJob",87);
    s.member=false;inspect(Kind::Mismatch,"member.wrong_job");
    s.waitP[1]=WAIT_OBJECT_0;inspect(Kind::Mismatch,"member.not_live");
    s.waitT[1]=WAIT_FAILED;inspect(Kind::ApiFailure,"pair.thread_final_wait",87);
    s.waitT[1]=WAIT_OBJECT_0;inspect(Kind::Mismatch,"pair.thread_final_wait");
    s.waitP[2]=WAIT_FAILED;inspect(Kind::ApiFailure,"pair.process_final_wait",87);
    s.waitP[2]=WAIT_OBJECT_0;inspect(Kind::Mismatch,"pair.process_final_wait");

    // Fixed one-worker observation, using the actual membership AND accounting
    // sources. A read of either alone is not a successful combined check.
    auto sole=[&](Kind kind,const char* stage,DWORD value,unsigned accounting,unsigned lists,
                  unsigned tw,unsigned pw,MemberIdentity identity=expected) {
        s.expect_inventory=true;
        ReturnedPair a;auto p=original();need(a.take_created(p).ok() && empty(p));
        check(a.inspect_sole_live_worker(j.job,identity),kind,stage,value);
        need(s.accounting_reads==accounting && s.list_reads==lists && s.ti==tw && s.pi==pw);
        need(s.closed.empty());const auto c=a.close();
        need(c.thread.state==CloseState::Closed && c.process.state==CloseState::Closed);
        need(s.closed==std::vector<HANDLE>{th,ph});reset();
    };
    sole(Kind::Ok,"ok",0,1,1,4,6);
    sole(Kind::Mismatch,"pair.expected_process",0,0,0,0,0,{pid+1,{4,5}});
    s.creation.dwHighDateTime++;sole(Kind::Mismatch,"member.creation_time",0,0,0,1,1);
    s.waitT[1]=WAIT_OBJECT_0;sole(Kind::Mismatch,"pair.thread_final_wait",0,0,0,2,2);
    s.total=2;sole(Kind::Mismatch,"accounting.total",2,1,0,2,3);
    s.active=0;sole(Kind::Mismatch,"accounting.active",0,1,0,2,3);
    s.assigned=2;sole(Kind::Mismatch,"pid_list.assigned",2,1,1,2,3);
    s.listed=2;sole(Kind::Mismatch,"pid_list.listed",2,1,1,2,3);
    s.listed_pid=pid+1;sole(Kind::Mismatch,"pid_list.identity",0,1,1,2,3);
    ++s.list_bytes;sole(Kind::Mismatch,"pid_list.returned_bytes",s.list_bytes,1,1,2,3);
    s.fail="accounting";sole(Kind::ApiFailure,"Query.occupied_accounting",87,1,0,2,3);
    s.fail="inventory";sole(Kind::ApiFailure,"Query.occupied_pid_list",87,1,1,2,3);
    s.lose_membership_after=true;sole(Kind::Mismatch,"member.wrong_job",0,1,1,3,4);
    s.waitT[2]=WAIT_OBJECT_0;sole(Kind::Mismatch,"pair.thread_initial_wait",0,1,1,3,3);
    s.waitP[5]=WAIT_FAILED;sole(Kind::ApiFailure,"pair.process_final_wait",87,1,1,4,6);

    for(unsigned mask=0;mask<4;++mask) {
        {
            ReturnedPair a;auto p=original();need(a.take_created(p).ok() && empty(p));
            auto copy=original();check(a.take_created(copy),Kind::Mismatch,"pair.not_fresh");
            need(copy.hThread==th && copy.hProcess==ph);
            ReturnedPair b(std::move(a));check(a.inspect_live(j.job,expected),Kind::Mismatch,"pair.not_owned");
            check(a.take_created(copy),Kind::Mismatch,"pair.not_fresh");
            auto inert=a.close();need(inert.thread.state==CloseState::NoHandle && inert.process.state==CloseState::NoHandle);
            s.closeT=(mask&1)==0;s.closeP=(mask&2)==0;
            const auto c=b.close();
            need(c.thread.state==(s.closeT?CloseState::Closed:CloseState::Unverified) && c.thread.error==(s.closeT?0u:101u));
            need(c.process.state==(s.closeP?CloseState::Closed:CloseState::Unverified) && c.process.error==(s.closeP?0u:102u));
            check(b.take_created(copy),Kind::Mismatch,"pair.not_fresh"); // numeric value may now be reused
            auto again=b.close();need(again.thread.state==CloseState::NoHandle && again.process.state==CloseState::NoHandle);
            check(b.inspect_live(j.job,expected),Kind::Mismatch,"pair.not_owned");
        }
        need(s.closed==std::vector<HANDLE>{th,ph}); reset();
    }
    { ReturnedPair a;auto p=original();need(a.take_created(p).ok()); }
    need(s.closed==std::vector<HANDLE>{th,ph});
    std::printf("NW160_RETURNED_PAIR_DOUBLE=%u assertions passed\n",assertions);
}
