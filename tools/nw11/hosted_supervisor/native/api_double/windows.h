#pragma once
// Inert test ABI subset. Never include this in the Windows SDK build.
#include <cstdint>
#include <cstddef>
using DWORD = std::uint32_t;
using ULONG_PTR = std::uintptr_t;
using BOOL = int;
using HANDLE = void*;
#define INVALID_HANDLE_VALUE (reinterpret_cast<HANDLE>(static_cast<std::intptr_t>(-1)))
constexpr BOOL FALSE = 0;
constexpr DWORD HANDLE_FLAG_INHERIT = 1;
constexpr DWORD WAIT_OBJECT_0 = 0;
constexpr DWORD WAIT_TIMEOUT = 258;
constexpr DWORD WAIT_FAILED = 0xffffffffu;
struct FILETIME { DWORD dwLowDateTime; DWORD dwHighDateTime; };
enum JOBOBJECTINFOCLASS { JobObjectBasicAccountingInformation, JobObjectBasicProcessIdList, JobObjectExtendedLimitInformation };
struct JOBOBJECT_BASIC_ACCOUNTING_INFORMATION {
    std::int64_t times[4];
    DWORD TotalPageFaultCount, TotalProcesses, ActiveProcesses, TotalTerminatedProcesses;
};
struct JOBOBJECT_BASIC_PROCESS_ID_LIST {
    DWORD NumberOfAssignedProcesses, NumberOfProcessIdsInList;
    ULONG_PTR ProcessIdList[1];
};
DWORD GetLastError();
BOOL QueryInformationJobObject(HANDLE, JOBOBJECTINFOCLASS, void*, DWORD, DWORD*);
DWORD WaitForSingleObject(HANDLE, DWORD);
BOOL GetHandleInformation(HANDLE, DWORD*);
DWORD GetProcessId(HANDLE);
BOOL GetProcessTimes(HANDLE, FILETIME*, FILETIME*, FILETIME*, FILETIME*);
BOOL IsProcessInJob(HANDLE, HANDLE, BOOL*);

using LONGLONG = std::int64_t;
struct LARGE_INTEGER { LONGLONG QuadPart; };
BOOL CompareObjectHandles(HANDLE, HANDLE);
BOOL QueryPerformanceFrequency(LARGE_INTEGER*);
BOOL QueryPerformanceCounter(LARGE_INTEGER*);
BOOL SetEvent(HANDLE);

struct PROCESS_INFORMATION {
    HANDLE hProcess, hThread;
    DWORD dwProcessId, dwThreadId;
};
DWORD GetThreadId(HANDLE);
DWORD GetProcessIdOfThread(HANDLE);
BOOL CloseHandle(HANDLE);
HANDLE GetCurrentProcess();
HANDLE GetCurrentThread();

constexpr BOOL TRUE = 1;
constexpr DWORD SYNCHRONIZE = 0x00100000u;
constexpr DWORD EVENT_MODIFY_STATE = 0x0002u;
constexpr DWORD CREATE_EVENT_MANUAL_RESET = 0x0001u;
struct SECURITY_ATTRIBUTES { DWORD nLength; void* lpSecurityDescriptor; BOOL bInheritHandle; };
HANDLE CreateEventExW(SECURITY_ATTRIBUTES*, const wchar_t*, DWORD, DWORD);
BOOL DuplicateHandle(HANDLE, HANDLE, HANDLE, HANDLE*, DWORD, BOOL, DWORD);

// Nonlaunching attribute storage and data-only layout controls.
using SIZE_T = std::size_t;
using DWORD_PTR = std::uintptr_t;
struct _PROC_THREAD_ATTRIBUTE_LIST;
using LPPROC_THREAD_ATTRIBUTE_LIST = _PROC_THREAD_ATTRIBUTE_LIST*;
using HLOCAL = void*;
constexpr unsigned LMEM_FIXED = 0;
constexpr DWORD ERROR_INSUFFICIENT_BUFFER = 122;
constexpr DWORD_PTR PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0x20002;
constexpr DWORD_PTR PROC_THREAD_ATTRIBUTE_JOB_LIST = 0x2000d;
HLOCAL LocalAlloc(unsigned, SIZE_T);
HLOCAL LocalFree(HLOCAL);
BOOL InitializeProcThreadAttributeList(LPPROC_THREAD_ATTRIBUTE_LIST, DWORD, DWORD, SIZE_T*);
BOOL UpdateProcThreadAttribute(LPPROC_THREAD_ATTRIBUTE_LIST, DWORD, DWORD_PTR, void*, SIZE_T, void*, SIZE_T*);
void DeleteProcThreadAttributeList(LPPROC_THREAD_ATTRIBUTE_LIST);

constexpr DWORD JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000u;
constexpr DWORD JOB_OBJECT_LIMIT_BREAKAWAY_OK = 0x0800u;
constexpr DWORD JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK = 0x1000u;
struct JOBOBJECT_EXTENDED_LIMIT_INFORMATION {
    struct { DWORD LimitFlags; } BasicLimitInformation;
};
HANDLE CreateJobObjectW(SECURITY_ATTRIBUTES*, const wchar_t*);
BOOL SetInformationJobObject(HANDLE, JOBOBJECTINFOCLASS, void*, DWORD);
