"""Windows Job Object containment for diagnostic children; never launch uncontained."""
from __future__ import annotations
import ctypes as C
from ctypes import wintypes as W
import os
from pathlib import Path
import subprocess
import time

class BASIC(C.Structure):
    _fields_=[("PerProcessUserTimeLimit",C.c_longlong),("PerJobUserTimeLimit",C.c_longlong),
              ("LimitFlags",W.DWORD),("MinimumWorkingSetSize",C.c_size_t),("MaximumWorkingSetSize",C.c_size_t),
              ("ActiveProcessLimit",W.DWORD),("Affinity",C.c_size_t),("PriorityClass",W.DWORD),("SchedulingClass",W.DWORD)]
class IO(C.Structure):
    _fields_=[(x,C.c_ulonglong) for x in ("ReadOperationCount","WriteOperationCount","OtherOperationCount",
             "ReadTransferCount","WriteTransferCount","OtherTransferCount")]
class EXTENDED(C.Structure):
    _fields_=[("BasicLimitInformation",BASIC),("IoInfo",IO),("ProcessMemoryLimit",C.c_size_t),
              ("JobMemoryLimit",C.c_size_t),("PeakProcessMemoryUsed",C.c_size_t),("PeakJobMemoryUsed",C.c_size_t)]
class ACCOUNT(C.Structure):
    _fields_=[(x,C.c_longlong) for x in ("TotalUserTime","TotalKernelTime","ThisPeriodTotalUserTime","ThisPeriodTotalKernelTime")]+[
        (x,W.DWORD) for x in ("TotalPageFaultCount","TotalProcesses","ActiveProcesses","TotalTerminatedProcesses")]
class STARTUP(C.Structure):
    _fields_=[("cb",W.DWORD),("lpReserved",W.LPWSTR),("lpDesktop",W.LPWSTR),("lpTitle",W.LPWSTR)]+[
        (x,W.DWORD) for x in ("dwX","dwY","dwXSize","dwYSize","dwXCountChars","dwYCountChars","dwFillAttribute","dwFlags")]+[
        ("wShowWindow",W.WORD),("cbReserved2",W.WORD),("lpReserved2",C.POINTER(C.c_ubyte)),
        ("hStdInput",W.HANDLE),("hStdOutput",W.HANDLE),("hStdError",W.HANDLE)]
class PI(C.Structure):
    _fields_=[("hProcess",W.HANDLE),("hThread",W.HANDLE),("dwProcessId",W.DWORD),("dwThreadId",W.DWORD)]

def api():
    k=C.WinDLL("kernel32",use_last_error=True)
    for name,args,result in [
        ("CreateJobObjectW",[C.c_void_p,W.LPCWSTR],W.HANDLE),
        ("SetInformationJobObject",[W.HANDLE,C.c_int,C.c_void_p,W.DWORD],W.BOOL),
        ("QueryInformationJobObject",[W.HANDLE,C.c_int,C.c_void_p,W.DWORD,C.c_void_p],W.BOOL),
        ("CreateProcessW",[W.LPCWSTR,W.LPWSTR,C.c_void_p,C.c_void_p,W.BOOL,W.DWORD,C.c_void_p,W.LPCWSTR,C.POINTER(STARTUP),C.POINTER(PI)],W.BOOL),
        ("AssignProcessToJobObject",[W.HANDLE,W.HANDLE],W.BOOL),
        ("ResumeThread",[W.HANDLE],W.DWORD),
        ("WaitForSingleObject",[W.HANDLE,W.DWORD],W.DWORD),
        ("GetExitCodeProcess",[W.HANDLE,C.POINTER(W.DWORD)],W.BOOL),
        ("TerminateJobObject",[W.HANDLE,W.UINT],W.BOOL),
        ("TerminateProcess",[W.HANDLE,W.UINT],W.BOOL),
        ("CloseHandle",[W.HANDLE],W.BOOL)]:
        f=getattr(k,name);f.argtypes=args;f.restype=result
    return k

def checked(ok):
    if not ok:raise OSError(C.get_last_error(),"Windows containment operation failed")

def contained(argv,cwd,stdout,stderr,*,cap,cleanup=5,log_cap=2*1024**2):
    if os.name!="nt":raise OSError("Windows Job Object required")
    if not (cap>cleanup>0):raise ValueError("invalid contained deadline")
    import msvcrt
    k=api();job=k.CreateJobObjectW(None,None);checked(job)
    pi=PI();assigned=False;started=time.monotonic();timed_out=False;oversize=False;clean=False;exit_code=None
    def accounting():
        a=ACCOUNT()
        checked(k.QueryInformationJobObject(job,1,C.byref(a),C.sizeof(a),None))
        return a
    def active():
        return int(accounting().ActiveProcesses)
    try:
        limits=EXTENDED();limits.BasicLimitInformation.LimitFlags=0x2000 # KILL_ON_JOB_CLOSE
        checked(k.SetInformationJobObject(job,9,C.byref(limits),C.sizeof(limits)))
        with open(os.devnull,"rb") as stdin,open(stdout,"xb",buffering=0) as out,open(stderr,"xb",buffering=0) as err:
            handles=[msvcrt.get_osfhandle(f.fileno()) for f in (stdin,out,err)]
            for h in handles:os.set_handle_inheritable(h,True)
            info=STARTUP();info.cb=C.sizeof(info);info.dwFlags=0x100
            info.hStdInput,info.hStdOutput,info.hStdError=handles
            cmd=C.create_unicode_buffer(subprocess.list2cmdline([str(x) for x in argv]))
            try:
                checked(k.CreateProcessW(str(argv[0]),cmd,None,None,True,0x4,None,str(cwd),C.byref(info),C.byref(pi)))
            finally:
                for h in handles:os.set_handle_inheritable(h,False)
            checked(k.AssignProcessToJobObject(job,pi.hProcess));assigned=True
            checked(k.ResumeThread(pi.hThread)!=0xffffffff)
            stop=started+cap-cleanup
            while True:
                result=k.WaitForSingleObject(pi.hProcess,100)
                if result==0:break
                if result!=258:checked(False)
                if Path(stdout).stat().st_size+Path(stderr).stat().st_size>log_cap:
                    oversize=True;break
                if time.monotonic()>=stop:
                    timed_out=True;break
            if not timed_out and not oversize:
                code=W.DWORD();checked(k.GetExitCodeProcess(pi.hProcess,C.byref(code)));exit_code=int(code.value)
            # Even a successfully exited parent may have live descendants.
            checked(k.TerminateJobObject(job,124))
            while active():
                if time.monotonic()>=started+cap:break
                time.sleep(.025)
            clean=active()==0
            total_processes=int(accounting().TotalProcesses)
            oversize=oversize or Path(stdout).stat().st_size+Path(stderr).stat().st_size>log_cap
    finally:
        if pi.hProcess and not assigned:k.TerminateProcess(pi.hProcess,125)
        if assigned:k.TerminateJobObject(job,124)
        if pi.hThread:k.CloseHandle(pi.hThread)
        if pi.hProcess:k.CloseHandle(pi.hProcess)
        k.CloseHandle(job)
    return {"exit":exit_code,"timeout":timed_out,"log_limit":oversize,"cleanup":clean,
            "elapsed_seconds":round(time.monotonic()-started,3),"total_processes":total_processes}
