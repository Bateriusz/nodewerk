#include "fixed_attributes.hpp"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <type_traits>

// Real attribute, event AND private-job source; only SDK calls are doubled.
// Save the value pointers (not copies) until deletion to test owner lifetime.
namespace {
using namespace nw160;
using Attributes = FixedWorkerAttributes;
static_assert(!std::is_move_constructible_v<Attributes> && !std::is_copy_constructible_v<Attributes>);
static_assert(!std::is_move_assignable_v<Attributes> && !std::is_copy_assignable_v<Attributes>);
int slots[5];
HANDLE h(int i) { return &slots[i]; } // J, worker-ready, monitor-unblock, monitor-ready, worker-unblock
alignas(std::max_align_t) unsigned char memory[128]{};
unsigned checks = 0;
void need(bool x) {
    ++checks; if (!x) { std::fprintf(stderr,"failed at check %u\n", checks); std::abort(); }
}
enum class Fault { None, JobCreate, JobSet, CheckFlags, FlagsInherit, FlagsProtect, EventCreate,
                   ProbeSuccess, ProbeError, NoSize, Alloc, Init, ZeroUsed, OverUsed, JobList, HandleList };
struct Table {
    Fault fault = Fault::None; unsigned bad_alias = 0, close_mask = 0;
    bool free_fails = false;
    bool live[5]{}, recycled[5]{};
    unsigned event_count = 0, dup_count = 0, job_flags = 0, handle_closes = 0;
    bool probed = false, allocated = false, initialized = false, deleted = false, freed = false;
    HANDLE *job_value = nullptr, *event_value = nullptr;
    DWORD last = 0;
} s;
BOOL err(DWORD e) { s.last=e; return FALSE; }
HANDLE take(int i) {
    need(!s.live[i]);
    if (i && s.bad_alias == static_cast<unsigned>(i)) return h(0); // collision with already-held J
    s.live[i]=true; return h(i);
}
void check_values() {
    if (s.job_value) need(s.live[0] && s.job_value[0] == h(0));
    if (s.event_value) need(s.live[1] && s.live[4] && s.event_value[0] == h(1) && s.event_value[1] == h(4));
}
}
DWORD GetLastError() { return s.last; }
HANDLE GetCurrentProcess() { return INVALID_HANDLE_VALUE; }
HANDLE GetCurrentThread() { return reinterpret_cast<HANDLE>(static_cast<std::intptr_t>(-2)); }
HANDLE CreateJobObjectW(SECURITY_ATTRIBUTES* sa,const wchar_t* name) {
    need(!sa && !name);
    if (s.fault==Fault::JobCreate) {err(7);return nullptr;}
    return take(0);
}
BOOL SetInformationJobObject(HANDLE j,JOBOBJECTINFOCLASS kind,void* p,DWORD bytes) {
    need(j==h(0) && s.live[0] && kind==JobObjectExtendedLimitInformation &&
         bytes==sizeof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION) &&
         static_cast<JOBOBJECT_EXTENDED_LIMIT_INFORMATION*>(p)->BasicLimitInformation.LimitFlags==JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE);
    return s.fault==Fault::JobSet ? err(8) : TRUE;
}
BOOL QueryInformationJobObject(HANDLE j,JOBOBJECTINFOCLASS kind,void* p,DWORD bytes,DWORD* written) {
    need(j==h(0) && s.live[0] && p && written);
    if (kind==JobObjectExtendedLimitInformation) {
        need(bytes==sizeof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION));
        static_cast<JOBOBJECT_EXTENDED_LIMIT_INFORMATION*>(p)->BasicLimitInformation.LimitFlags=JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    } else {
        need((kind==JobObjectBasicAccountingInformation && bytes==sizeof(JOBOBJECT_BASIC_ACCOUNTING_INFORMATION)) ||
             (kind==JobObjectBasicProcessIdList && bytes==sizeof(JOBOBJECT_BASIC_PROCESS_ID_LIST)));
        std::memset(p,0,bytes);
    }
    *written=bytes; return TRUE;
}
BOOL IsProcessInJob(HANDLE p,HANDLE j,BOOL* value) {
    need(p==GetCurrentProcess() && j==h(0) && s.live[0] && value); *value=FALSE; return TRUE;
}
BOOL GetHandleInformation(HANDLE x,DWORD* flags) {
    for(int i=0;i<5;++i) if(x==h(i)) {
        need(s.live[i] && flags);
        if (!i && ++s.job_flags==2) {
            if(s.fault==Fault::CheckFlags) return err(13);
            if(s.fault==Fault::FlagsInherit || s.fault==Fault::FlagsProtect) {
                *flags=s.fault==Fault::FlagsInherit ? HANDLE_FLAG_INHERIT : 2u;return TRUE;
            }
        }
        *flags=(i==1 || i==4) ? HANDLE_FLAG_INHERIT : 0;return TRUE;
    }
    std::abort();
}
HANDLE CreateEventExW(SECURITY_ATTRIBUTES* sa,const wchar_t* name,DWORD flags,DWORD access) {
    const unsigned i=++s.event_count;
    need(s.live[0] && s.job_flags==2 && !name && i<=2 && flags==CREATE_EVENT_MANUAL_RESET &&
         access==(SYNCHRONIZE|EVENT_MODIFY_STATE) && (i==1 ? (sa && sa->bInheritHandle) : !sa));
    if(s.fault==Fault::EventCreate) { err(9);return nullptr; }
    return take(static_cast<int>(i));
}
BOOL DuplicateHandle(HANDLE from,HANDLE src,HANDLE to,HANDLE* dest,DWORD access,BOOL inh,DWORD opts) {
    const unsigned i=++s.dup_count;need(i<=2 && !opts && access==SYNCHRONIZE && dest && !*dest &&
        from==GetCurrentProcess() && to==from && src==h(static_cast<int>(i)) && inh==(i==2));
    *dest=take(static_cast<int>(i)+2);return TRUE;
}
BOOL CompareObjectHandles(HANDLE x,HANDLE y) {
    return (x==h(1) && y==h(3)) || (x==h(4) && y==h(2));
}
DWORD WaitForSingleObject(HANDLE x,DWORD ms) { need(!ms && (x==h(2) || x==h(3)));return WAIT_TIMEOUT; }
BOOL CloseHandle(HANDLE x) {
    need(!s.allocated || s.freed); // list destroyed and free attempted before retiring the inputs
    for(int i=0;i<5;++i) if(x==h(i)) {
        need(s.live[i] && !s.recycled[i]);s.live[i]=false;s.recycled[i]=true;++s.handle_closes;
        return s.close_mask & (1u<<i) ? err(100u+static_cast<DWORD>(i)) : TRUE;
    }
    std::abort();
}
HLOCAL LocalAlloc(unsigned flags,SIZE_T n) {
    need(!flags && s.probed && !s.allocated && n==sizeof(memory));
    if(s.fault==Fault::Alloc) {err(20);return nullptr;}
    s.allocated=true;return memory;
}
HLOCAL LocalFree(HLOCAL p) {
    need(p==memory && s.allocated && !s.freed && (!s.initialized || s.deleted));
    check_values();s.freed=true;
    if(s.free_fails) {err(30);return p;}
    return nullptr;
}
BOOL InitializeProcThreadAttributeList(LPPROC_THREAD_ATTRIBUTE_LIST list,DWORD count,DWORD flags,SIZE_T* size) {
    need(count==2 && !flags && size);
    if (!list) {
        need(!s.probed && !*size && s.live[4]);s.probed=true;
        *size=s.fault==Fault::NoSize ? 0 : sizeof(memory);
        if(s.fault==Fault::ProbeSuccess) return TRUE;
        return err(s.fault==Fault::ProbeError ? 17 : ERROR_INSUFFICIENT_BUFFER);
    }
    need(static_cast<void*>(list)==memory && s.allocated && !s.initialized && *size==sizeof(memory));
    if(s.fault==Fault::Init) return err(21);
    s.initialized=true;
    *size=s.fault==Fault::ZeroUsed ? 0 : s.fault==Fault::OverUsed ? sizeof(memory)+1 : sizeof(memory)-1;
    return TRUE;
}
BOOL UpdateProcThreadAttribute(LPPROC_THREAD_ATTRIBUTE_LIST l,DWORD flags,DWORD_PTR attr,void* value,
                              SIZE_T bytes,void* previous,SIZE_T* ret) {
    need(static_cast<void*>(l)==memory && s.initialized && !s.deleted && !flags && !previous && !ret && value);
    if(!s.job_value) {
        need(attr==PROC_THREAD_ATTRIBUTE_JOB_LIST && bytes==sizeof(HANDLE)); s.job_value=static_cast<HANDLE*>(value);
        check_values();return s.fault==Fault::JobList ? err(22) : TRUE;
    }
    need(!s.event_value && attr==PROC_THREAD_ATTRIBUTE_HANDLE_LIST && bytes==2*sizeof(HANDLE));
    s.event_value=static_cast<HANDLE*>(value);check_values();return s.fault==Fault::HandleList ? err(23) : TRUE;
}
void DeleteProcThreadAttributeList(LPPROC_THREAD_ATTRIBUTE_LIST l) {
    need(static_cast<void*>(l)==memory && s.allocated && s.initialized && !s.deleted && !s.freed);
    check_values();s.deleted=true; // VOID; no made-up success/error readback
}
namespace {
void exercise(Kind k,const char* stage,DWORD value=0) {
    {
        Attributes a;
        const Status first=a.prepare();
        need(first.kind==k && !std::strcmp(first.stage,stage) && first.value==value);
        if(first.ok()) {need(s.event_value && !s.deleted && !s.freed && !s.handle_closes);check_values();}
        need(!a.prepare().ok());
        for(unsigned repetition=0;repetition<2;++repetition) {
            const auto c=a.close();
            need(c.list_deleted==s.initialized && s.deleted==s.initialized && s.allocated==s.freed);
            need(c.storage.state==(!s.allocated ? CloseState::NoHandle :
                 s.free_fails ? CloseState::Unverified : CloseState::Closed));
            need(c.storage.error==(s.allocated && s.free_fails ? 30u : 0u));
            need(c.events.uncertain_acquisition==(s.bad_alias!=0));
            const CloseResult all[]{c.job,c.events.worker[0],c.events.monitor[1],c.events.monitor[0],c.events.worker[1]};
            for(unsigned i=0;i<5;++i) {
                const bool bad=s.recycled[i] && (s.close_mask&(1u<<i));
                need(!s.live[i] && all[i].state==(!s.recycled[i]?CloseState::NoHandle:bad?CloseState::Unverified:CloseState::Closed));
                need(all[i].error==(bad?100u+i:0));
            }
        }
        need(!a.prepare().ok());
    }
    s={};
}
}
int main() {
    for(unsigned mask=0;mask<64;++mask) {
        s.close_mask=mask&31; s.free_fails=(mask&32)!=0; exercise(Kind::Ok,"ok");
    }
    struct Case { Fault f; Kind k; const char* stage; DWORD value; };
    for(const Case c : {Case{Fault::JobCreate,Kind::ApiFailure,"CreateJobObjectW",7},
                        {Fault::JobSet,Kind::ApiFailure,"Set.extended_limits",8},
                        {Fault::CheckFlags,Kind::ApiFailure,"attributes.job_flags",13},
                        {Fault::FlagsInherit,Kind::Mismatch,"attributes.job_flags",1},
                        {Fault::FlagsProtect,Kind::Mismatch,"attributes.job_flags",2},
                        {Fault::EventCreate,Kind::ApiFailure,"event.create_ready",9},
                        {Fault::ProbeSuccess,Kind::Mismatch,"attributes.size_query_succeeded",0},
                        {Fault::ProbeError,Kind::ApiFailure,"attributes.size_query",17},
                        {Fault::NoSize,Kind::Mismatch,"attributes.empty_size",0},
                        {Fault::Alloc,Kind::ApiFailure,"attributes.allocate",20},
                        {Fault::Init,Kind::ApiFailure,"attributes.initialize",21},
                        {Fault::ZeroUsed,Kind::Mismatch,"attributes.initialized_size",0},
                        {Fault::OverUsed,Kind::Mismatch,"attributes.initialized_size",0},
                        {Fault::JobList,Kind::ApiFailure,"attributes.job_list",22},
                        {Fault::HandleList,Kind::ApiFailure,"attributes.handle_list",23}}) {
        s.close_mask=31;s.free_fails=true;s.fault=c.f;exercise(c.k,c.stage,c.value);
    }
    const char* aliases[]={"","event.invalid_worker_ready","event.invalid_monitor_unblock",
                            "event.invalid_monitor_ready","event.invalid_worker_unblock"};
    for(unsigned i=1;i<=4;++i) { s.bad_alias=i;exercise(Kind::Mismatch,aliases[i]); }
    { Attributes a;auto c=a.close();need(!c.list_deleted && c.storage.state==CloseState::NoHandle);
      need(!a.prepare().ok() && !s.probed && !s.handle_closes); }
    { Attributes a;need(a.prepare().ok()); }
    need(s.handle_closes==5 && s.freed && s.deleted);
    std::printf("NW160_FIXED_ATTRIBUTES_DOUBLE=%u checks passed\n",checks);
}
