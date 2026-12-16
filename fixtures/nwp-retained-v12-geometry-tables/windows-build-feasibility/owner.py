"""Private, explicitly authenticated build-only controller. No executable playback."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.utils import parsedate_to_datetime
import ctypes as C
from ctypes import wintypes as W
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import shutil
import socket
import stat
import sys
import tempfile
import threading
import time
from urllib.request import HTTPRedirectHandler, Request, build_opener
import uuid

BASE = "049fb139edd1d38295f24b23e87318451cecf595"
CARRY = "41fc562a319b2809fa76cd5cbd1a02f0d26783db"
BRANCH = "dot/nw295-rdl12-typed-geometry-tables"
REPO = "Bateriusz/nodewerk"
WORKFLOW = ".github/workflows/pr-focused-tests.yml"
WORKFLOW_SHA = "76eef151cec35071e09d79fc0e2083a0c3e3d35d"
NODE = "tests/focused_windows_nw295_neutral_build_feasibility.py::test_two_package_bound_leaves_static"
HOME = "fixtures/nwp-retained-v12-geometry-tables/windows-build-feasibility/"
SOURCE = {
    "a.nwgraph": "c4fa618a181a32f2b77a80e52b9eeffef49b9681db2084e86d2794f6cc403361",
    "b.nwgraph": "3e0594830f4d3933c61a17fe16c72df59beee3523f81b796357a8164c7939004",
    "master.nwgraph": "346355367d3defc73a4f89d86307196ae824c723b6550623be987e66df9b87d7",
    "neutral-clock.song.json": "363b8362c553cd9e2e9426329769e3117bb3542eb25834717815f32034350ad3",
}
FILES = {NODE.split("::")[0]} | {HOME + name for name in (*SOURCE, "owner.py", "assets.py",
                                                       "inject.cmake", "leaves.cmake", "sealed.cmake")}
TWO_ARM = ("ordinary", "rgt1")
GIB = 1024**3


def need(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def normal(path, directory=False):
    """Reject reparse points, aliases, alternate streams, and linked ancestors."""
    path = Path(path)
    need(path.is_absolute() and all(c not in str(path)[2:] for c in ':";\r\n[]'),
         "foreign fixture path")
    need(path == path.resolve(strict=True), "noncanonical fixture path")
    for item in (path, *path.parents):
        mode = item.lstat()
        need(not (getattr(mode, "st_file_attributes", 0) & 0x400), "reparse point in fixture path")
        if item == path and not directory:
            need(stat.S_ISREG(mode.st_mode) and mode.st_nlink == 1, "not a private regular file")
        else:
            need(stat.S_ISDIR(mode.st_mode), "non-directory ancestor")
    return path


def read(path, cap):
    p = normal(path)
    before = p.stat()
    need(0 < before.st_size <= cap, "file outside neutral read bound")
    with p.open("rb") as stream:
        raw = stream.read(cap + 1)
        same = os.fstat(stream.fileno())
    after = p.stat()
    key = lambda s: (s.st_dev, s.st_ino, s.st_mtime_ns, s.st_size)
    need(key(before) == key(after) == key(same) and len(raw) == before.st_size,
         "neutral file changed during bounded read")
    return raw


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class ClockFrames:
    """Transport observer lives in the stock bounded parent's pipe reader."""
    def __init__(self):
        self.raw=bytearray()
        self.pending=bytearray()
        self.frames=[]
        self.sampling_fault=None

    def append(self,data):
        # Record the receipt boundary *before* decode or processing. A chunk
        # can contain several lines; sharing a timestamp is conservative.
        wall0=time.time()
        mono=time.monotonic()
        wall1=time.time()
        try:
            need(len(self.raw)+len(data)<=64*1024,"bounded metadata stream overflow")
            self.raw.extend(data)
            self.pending.extend(data)
            while b"\n" in self.pending:
                boundary=self.pending.index(10)
                row=bytes(self.pending[:boundary])
                del self.pending[:boundary+1]
                need(0<len(row)<=24*1024 and len(self.frames)<6,"invalid numbered clock frame")
                decoded=json.loads(row)
                seq=len(self.frames)+1
                kind=("sent","headers","eof")[(seq-1)%3]
                need(type(decoded) is dict and decoded.get("seq")==seq and decoded.get("kind")==kind
                     and set(decoded)==({"seq","kind","mono"} | (
                         {"date","age"} if kind=="headers" else {"body"} if kind=="eof" else set())),
                     "missing, reordered or foreign clock frame")
                self.frames.append((decoded,mono,wall0,wall1))
        except BaseException as exc:
            self.sampling_fault=type(exc).__name__
            raise

    def sealed(self):
        need(not self.sampling_fault and not self.pending and len(self.frames)==6,
             "missing parent-observed numbered response frames/actual EOF")
        return tuple(self.frames)


def emit_frame(seq,kind,**facts):
    row=(json.dumps(dict(seq=seq,kind=kind,mono=time.monotonic(),**facts),
                    sort_keys=True,separators=(",",":"))+"\n").encode()
    need(0<len(row)<=24*1024,"oversize metadata response frame")
    sys.stdout.buffer.write(row)
    sys.stdout.buffer.flush()


def isolate_python(*,child=True):
    exe=normal(Path(sys.executable).resolve(strict=True))
    base=Path(sys.base_prefix).resolve(strict=True)
    tag="python"+str(sys.version_info.major)+str(sys.version_info.minor)
    allowed={base,base/"Lib",base/"DLLs",base/(tag+".zip")}
    need(sys.prefix==sys.base_prefix and exe.parent==base and sys.version_info[:2]==(3,12),
         "foreign stock CPython executable")
    if child:
        need(sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode
             and sys.flags.ignore_environment and "site" not in sys.modules and 0<len(sys.path)<=len(allowed)
             and all(p and Path(p).resolve() in allowed for p in sys.path)
             and len({Path(p).resolve() for p in sys.path})==len(sys.path),
             "foreign isolated CPython startup paths")
    need(not any((base/x).exists() or (base/x).is_symlink()
                 for x in ("python._pth",tag+"._pth")),
         "unreviewed isolated-interpreter _pth policy")
    return exe


def api(opener, route, end, number, project):
    remaining=end-time.monotonic()
    need(remaining>0,"Actions chronology read exceeded preflight")
    url="https://api.github.com/repos/"+REPO+"/actions/runs/"+route
    request=Request(url,headers={"Accept":"application/vnd.github+json",
                                 "User-Agent":"nodewerk-neutral-build-clock",
                                 "Cache-Control":"no-cache, no-store"})
    emit_frame(number,"sent")
    with opener.open(request,timeout=min(remaining,7)) as response:
        need(response.status==200 and response.url==url
             and response.headers.get("Content-Encoding","identity")=="identity",
             "foreign Actions attempt metadata")
        dates=response.headers.get_all("Date",[])
        ages=response.headers.get_all("Age",[])
        need(len(dates)==1 and len(dates[0])<=40 and len(ages)<=1 and (not ages or ages[0] in ("0","1"))
             and not re.search(r"\b(?:HIT|STALE)\b",response.headers.get("X-Cache",""),re.I)
             and not response.headers.get("Warning"),"stale or ambiguous service clock")
        date=parsedate_to_datetime(dates[0])
        need(date.utcoffset() is not None and date.utcoffset().total_seconds()==0,"non-UTC service Date")
        emit_frame(number+1,"headers",date=date.timestamp(),age=int(ages[0]) if ages else None)
        socket_owner=response.fp.raw._sock
        need(isinstance(socket_owner,socket.socket),"unknown HTTPS stream owner")
        chunks,size=[],0
        while True:
            left=end-time.monotonic()
            need(left>0,"Actions attempt body deadline expired")
            socket_owner.settimeout(min(left,1))
            item=response.read1(min(8192,256*1024+1-size))
            if not item:
                break
            chunks.append(item); size+=len(item)
            need(size<=256*1024,"Actions attempt body exceeded bound")
    emit_frame(number+2,"eof",body=project(json.loads(b"".join(chunks))))


def utc(text):
    need(type(text) is str and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ",text),"unknown Actions clock")
    return datetime.fromisoformat(text).timestamp()


def worker_metadata(argv):
    run,attempt,bound,python_sha=argv
    need(sys.platform=="win32" and os.environ.get("GITHUB_ACTIONS")=="true"
         and re.fullmatch(r"[1-9]\d{0,19}",run) and attempt=="1","foreign metadata worker parameters")
    pin=isolate_python()
    need(sha256(read(pin,128*1024**2)).hexdigest()==python_sha,"foreign worker interpreter")
    end=float(bound)
    need(0<end-time.monotonic()<=16,"foreign metadata worker lifetime")
    from urllib.request import ProxyHandler
    opener=build_opener(ProxyHandler({}),NoRedirect())
    endpoint=run+"/attempts/"+attempt
    def project_run(a):
        keep=("id","run_attempt","event","head_sha","head_branch","path","repository","head_repository",
              "status","actor","triggering_actor","run_started_at","head_commit","workflow_id")
        simple={k:a[k] for k in keep}
        for key in ("repository","head_repository"):
            simple[key]={k:a[key][k] for k in ("id","full_name")}
        for key in ("actor","triggering_actor"):
            simple[key]={k:a[key][k] for k in ("id","login")}
        simple["head_commit"]={k:a["head_commit"][k] for k in ("id","tree_id")}
        return simple
    def project_job(j):
        need(j["total_count"]==1 and len(j["jobs"])==1,"foreign metadata worker job roster")
        task=j["jobs"][0]
        task_fields=("id","name","run_id","run_attempt","head_sha","status","started_at")
        step_fields=("name","number","status","conclusion","started_at","completed_at")
        return {**{k:task[k] for k in task_fields},
                "steps":[{k:step.get(k) for k in step_fields} for step in task["steps"]]}
    api(opener,endpoint,end,1,project_run)
    api(opener,endpoint+"/jobs?per_page=3",end,4,project_job)


def stock_identity():
    need(sys.platform=="win32" and os.environ.get("GITHUB_ACTIONS")=="true"
         and os.environ.get("GITHUB_EVENT_NAME")=="workflow_dispatch"
         and os.environ.get("GITHUB_SERVER_URL")=="https://github.com"
         and os.environ.get("GITHUB_REPOSITORY")==REPO
         and os.environ.get("GITHUB_REF")=="refs/heads/"+BRANCH
         and not os.environ.get("NODEWERK_NW03_TEST_DIGEST"),"stock hosted Focused identity required")
    i=json.loads(os.environ["NW_CI_CONTEXT"])
    run=os.environ.get("GITHUB_RUN_ID","")
    head=os.environ.get("GITHUB_SHA","")
    attempt=os.environ.get("GITHUB_RUN_ATTEMPT")
    need(re.fullmatch(r"[1-9]\d{0,19}",run) and re.fullmatch(r"[0-9a-f]{40}",head)
         and attempt=="1"
         and i==dict(role="focused-tests",repository=REPO,source_sha=head,source_ref="refs/heads/"+BRANCH,
                     pr_number=299,head_sha=head,base_sha=BASE,run_id=run,run_attempt=attempt)
         and json.loads(os.environ["FOCUSED_TESTS_JSON"])==[NODE]
         and re.fullmatch(r"\d{13}",os.environ.get("NW_CI_FOCUSED_STARTED_MS",""))
         and os.environ.get("GITHUB_WORKFLOW_REF")==REPO+"/"+WORKFLOW+"@refs/heads/"+BRANCH
         and os.environ.get("GITHUB_WORKFLOW_SHA")==head,"foreign stock workflow/source/selector")
    return i


def admission(root,fixture,bb,identity,state):
    # This parent owns timing through original child tree retirement and both
    # streams. DNS, TCP, TLS and headers are inside the child's same Job.
    exe=isolate_python(child=False)
    original=sha256(read(exe,128*1024**2)).hexdigest()
    t0,u0=time.monotonic(),time.time()
    deadline=t0+16
    family=bb.BuildFamily()
    output,stderr=ClockFrames(),bytearray()
    def err(raw):
        need(len(stderr)+len(raw)<=64*1024,"bounded metadata diagnostic overflow")
        stderr.extend(raw)
    result=bb.run_command("anonymous-attempt-clock",
        [str(exe),"-I","-S","-B",str(fixture/"owner.py"),"--metadata",identity["run_id"],"1",repr(deadline),original],
        cwd=root,env=child_env(Path(os.environ["RUNNER_TEMP"])),family=family,
        window=bb.Window(deadline,deadline+20,deadline+20,20),emit=output.append,emit_stderr=err)
    m,runner_utc=time.monotonic(),time.time()
    cause=result.primary or family.first_fault
    facts=dict(exit=result.returncode,state=result.status,retired=result.safe_to_release,empty=result.tree_empty,
               eof=result.output_retired,cleanup_fault_count=len(result.cleanup_faults))
    # Freeze original result, causal phase/time and retirement before any
    # additional Python file/stream operation can replace the primary error.
    state["metadata"]=facts
    if cause:
        phase=cause.phase if re.fullmatch(r"[a-z0-9-]{1,48}",cause.phase) else "metadata"
        state.setdefault("first_fault",dict(stage="anonymous-attempt-clock",kind=phase,
                            monotonic_offset=round(cause.observed_at-t0,6),owner_result=facts))
    elif not result.safe_to_release or result.status!="succeeded" or m>deadline:
        state.setdefault("first_fault",dict(stage="anonymous-attempt-clock",kind="owner-retirement-or-deadline",
                            monotonic_offset=round(m-t0,6),owner_result=facts))
    # Stock output_retired reports stopped pumps, including pump errors.
    # Require safe release and actual admitted execution before describing
    # their bytes as complete original pipe streams.
    complete=(result.output_retired and result.safe_to_release and result.returncode is not None
              and (result.status=="succeeded" or cause is not None and cause.phase=="exit"))
    if complete:
        stdout_bytes,stderr_bytes=bytes(output.raw),bytes(stderr)
        suffix=""
        facts["diagnostic_streams"]="complete-original-immutable"
    else:
        # Never inspect mutable reader buffers without positive whole EOF.
        # These already detached, bounded stock tails cannot change later.
        stdout_bytes,stderr_bytes=result.tail,result.stderr_tail
        suffix=".partial"
        facts["diagnostic_streams"]="partial-unconfirmed-stock-tails"
    facts.update(stdout_sha256=sha256(stdout_bytes).hexdigest(),stderr_sha256=sha256(stderr_bytes).hexdigest(),
                 stdout_bytes=len(stdout_bytes),stderr_bytes=len(stderr_bytes))
    try:
        private_bytes(state["diagnostic_root"]/("anonymous-attempt-clock.stdout"+suffix),stdout_bytes)
        private_bytes(state["diagnostic_root"]/("anonymous-attempt-clock.stderr"+suffix),stderr_bytes)
    except OSError as secondary:
        facts["diagnostic_custody_error"]=type(secondary).__name__
        if result.status=="succeeded" and result.safe_to_release and m<=deadline and cause is None:
            state.setdefault("first_fault",dict(stage="anonymous-attempt-clock",kind="diagnostic-custody",
                                monotonic_offset=round(m-t0,6),owner_result=facts))
    need(result.status=="succeeded" and complete and m<=deadline and not stderr_bytes
         and not facts.get("diagnostic_custody_error") and abs((runner_utc-u0)-(m-t0))<=1,
         "stock anonymous metadata owner or clock continuity failed")
    need(original==sha256(read(exe,128*1024**2)).hexdigest(),"metadata interpreter changed")
    frames=output.sealed()  # only after the actual original stream EOF and Job retirement
    intervals=[]
    previous=t0
    for sent,headers,eof in (frames[:3],frames[3:]):
        child_prev=previous
        for row,observed,w0,w1 in (sent,headers,eof):
            child=row["mono"]
            # CPython Windows monotonic uses system QPC. Bound pipe lag and
            # validate each independent parent wall/monotonic bracket, rather
            # than pretending the worker's timing tuple is a parent readback.
            need(type(child) in (float,int) and math.isfinite(child)
                 and t0<=child<=observed<=m and observed>=previous and child>=child_prev-1
                 and observed-child<=1 and w0<=w1 and w1-w0<=1
                 and max(abs((w0+m-observed)-runner_utc),abs((w1+m-observed)-runner_utc))<=1,
                 "unbracketed worker frame or discontinuous runner clock")
            previous,child_prev=observed,child
        signal,at,_,_=headers
        date,age=signal["date"],signal["age"]
        need(type(date) in (int,float) and math.isfinite(date) and
             (age is None or type(age) is int and age in (0,1)), "unexpected service Date/Age")
        transit=at-sent[1]+1  # sent-to-observation uncertainty fits the checked 1 s lag
        center=date+(age or 0)+(m-at)
        lower=center-1-transit
        upper=center+1+transit
        need(transit<=5 and abs(center-runner_utc)<=5 and abs(upper-runner_utc)<=5,
             "Date/Age and parent UTC differ beyond conservative skew")
        intervals.append((lower,upper,center))
    (l1,h1,c1),(l2,h2,c2)=intervals
    need(abs(c1-c2)<=5 and max(l1,l2)<=min(h1,h2) and
         min(h1,h2)>=runner_utc-1 and max(l1,l2)<=runner_utc+1,
         "two independent API clocks and parent UTC do not corroborate")
    u=max(runner_utc+1,h1,h2)
    a,j=frames[2][0]["body"],frames[5][0]["body"]
    head=identity["head_sha"]
    run=int(identity["run_id"])
    need((a["id"],a["run_attempt"],a["event"],a["head_sha"],a["head_branch"],a["status"])==
         (run,1,"workflow_dispatch",head,BRANCH,"in_progress")
         and a["path"] in (WORKFLOW,WORKFLOW+"@"+BRANCH,WORKFLOW+"@refs/heads/"+BRANCH)
         and a["repository"]==a["head_repository"]==dict(
             id=int(os.environ["GITHUB_REPOSITORY_ID"]),full_name=REPO)
         and a["actor"]==a["triggering_actor"]==dict(
             id=int(os.environ["GITHUB_ACTOR_ID"]),login=os.environ["GITHUB_ACTOR"])
         and os.environ["GITHUB_TRIGGERING_ACTOR"]==a["triggering_actor"]["login"]
         and type(a["workflow_id"]) is int and a["workflow_id"]>0
         and a["head_commit"]["id"]==head and re.fullmatch(r"[0-9a-f]{40}",a["head_commit"]["tree_id"])
         and (j["name"],j["run_id"],j["run_attempt"],j["head_sha"],j["status"])==
             ("focused-tests",run,1,head,"in_progress"),"unbound Actions run/job/actor/tree")
    def step(name):
        row,=[s for s in j["steps"] if s["name"]==name]
        return row
    setup=step("Set up job")
    auth=step("Authenticate PR branch before candidate code or cache access")
    test=step("Execute only the explicitly selected Windows tests")
    mark=int(os.environ["NW_CI_FOCUSED_STARTED_MS"])/1000
    run_at,job_at,setup_at,auth_at=map(utc,(a["run_started_at"],j["started_at"],
                                         setup["started_at"],auth["started_at"]))
    auth_done,test_at=map(utc,(auth["completed_at"],test["started_at"]))
    need(run_at<=job_at<=setup_at<=utc(setup["completed_at"])<=auth_at<=mark<auth_done+1
         and auth_done<=test_at<=u and setup["number"]<auth["number"]<test["number"]
         and setup["conclusion"]==auth["conclusion"]=="success" and test["status"]=="in_progress",
         "missing earlier same-attempt native-serial chronology")
    start=min(run_at,job_at,setup_at,auth_at)-1
    need(0<=u-start<=185 and u-start+725<=910,"earlier-clock prospective budget is unavailable")
    return m,start,u,dict(job=j["id"],actor=a["actor"],workflow=a["workflow_id"],
                         source_tree=a["head_commit"]["tree_id"],chronology_utc=
                         [run_at,job_at,setup_at,auth_at,auth_done,test_at],
                         utc_upper=u,date_intervals=[list(x[:2]) for x in intervals],
                         parent_received_offsets=[round(f[1]-t0,6) for f in frames],
                         parent_wall_brackets=[list(f[2:4]) for f in frames],
                         original_metadata_pipe_eof=True,retired_monotonic_offset=round(m-t0,6))


def child_env(temp):
    # Explicit known build dependencies only. No auth, checkout, cache, proxy,
    # Actions runtime, arbitrary Python startup or compiler option overrides.
    keys = "SYSTEMROOT WINDIR SYSTEMDRIVE COMSPEC PATH PATHEXT INCLUDE LIB LIBPATH WINDOWSSDKDIR WINDOWSSDKVERSION UNIVERSALCRTSDKDIR UCRTVERSION VCTOOLSINSTALLDIR VCTOOLSVERSION VCINSTALLDIR VSINSTALLDIR VSCMD_ARG_HOST_ARCH VSCMD_ARG_TGT_ARCH VSCMD_VER PROGRAMFILES PROGRAMFILES(X86) PROGRAMDATA PROCESSOR_ARCHITECTURE NUMBER_OF_PROCESSORS".split()
    out = {k: os.environ[k] for k in keys if k in os.environ}
    out.update(GITHUB_ACTIONS="true", NW_CI_CPU_SLOTS="2", CMAKE_BUILD_PARALLEL_LEVEL="2",
               CTEST_PARALLEL_LEVEL="2", TMP=str(temp), TEMP=str(temp))
    return out


class Meter:
    def __init__(self):
        api = C.WinDLL("kernel32", use_last_error=True)
        for key, ret, args in (
            ("GetCurrentProcess", W.HANDLE, []),
            ("GetActiveProcessorGroupCount", W.WORD, []),
            ("GetProcessAffinityMask", W.BOOL, [W.HANDLE, C.POINTER(C.c_size_t), C.POINTER(C.c_size_t)]),
            ("GlobalMemoryStatusEx", W.BOOL, [C.c_void_p]),
        ):
            f = getattr(api, key)
            f.argtypes, f.restype = args, ret
        self.api = api
        self.lock = threading.Lock()
        self.samples = []
        self.mask = self.affinity()
        bits = [1 << i for i in range(C.sizeof(C.c_size_t)*8) if self.mask & (1 << i)]
        need(len(bits) >= 4, "insufficient exact core identities")
        self.masks = (bits[0] | bits[1], bits[2] | bits[3])

    def affinity(self):
        a, b = C.c_size_t(), C.c_size_t()
        need(self.api.GetActiveProcessorGroupCount() == 1 and
             self.api.GetProcessAffinityMask(self.api.GetCurrentProcess(), C.byref(a), C.byref(b))
             and a.value and a.value & ~b.value == 0, "unproved physical processor group/affinity")
        return a.value

    def snapshot(self):
        from ci import native_budget, runner_budget
        host = native_budget.host_sample()
        mem = native_budget._Memory(length=C.sizeof(native_budget._Memory))
        need(self.api.GlobalMemoryStatusEx(C.byref(mem)) and mem.page_total > 0
             and 8 * GIB <= mem.page_available <= mem.page_total
             and host.ram_total_bytes == mem.total and host.ram_available_bytes
             and min(host.ram_available_bytes, mem.available) >= 8 * GIB and mem.total >= 14 * GIB
             and self.affinity() == self.mask and runner_budget.hosted_build_slots() >= 4,
             "stock RAM, Windows commitment or 2+2 resource margin lost")
        sample = dict(ram_total=mem.total, ram_available=min(host.ram_available_bytes, mem.available),
                      process_commit_total=mem.page_total, process_commit_available=mem.page_available)
        with self.lock:
            self.samples.append(sample)


def python_chain():
    """Executable and the OS-observed in-process Python runtime DLLs."""
    exe=normal(Path(sys.executable).resolve(strict=True))
    api=C.WinDLL("kernel32",use_last_error=True)
    api.GetModuleHandleW.argtypes=[W.LPCWSTR]
    api.GetModuleHandleW.restype=W.HMODULE
    api.GetModuleFileNameW.argtypes=[W.HMODULE,W.LPWSTR,W.DWORD]
    api.GetModuleFileNameW.restype=W.DWORD
    paths={"python.exe":exe}
    required="python"+str(sys.version_info.major)+str(sys.version_info.minor)+".dll"
    for name in (required,"python3.dll","vcruntime140.dll","vcruntime140_1.dll"):
        handle=api.GetModuleHandleW(name)
        if not handle:
            need(name!=required,"active Python runtime DLL missing")
            continue
        buf=C.create_unicode_buffer(32768)
        got=api.GetModuleFileNameW(handle,buf,len(buf))
        need(0<got<len(buf)-1 and Path(buf.value).name.casefold()==name,"foreign active Python runtime")
        path=normal(Path(buf.value).resolve(strict=True))
        if name==required:
            need(path.parent==exe.parent,"active Python implementation is not provisioned sibling")
        paths[name]=path
    need(sys.version_info[:2]==(3,12),"wrong stock setup-python runtime")
    return {name:{"bytes":path.stat().st_size,"sha256":sha256(read(path,128*1024**2)).hexdigest()}
            for name,path in paths.items()}


def fixed_outputs(work):
    return {"nw02":work/"runtime/nw_graph_cli.exe",
            "nw11":work/"probe/nw11_capability_probe.exe",
            "studio":work/"studio/nodewerk-studio-preview.exe",
            "studio_overlay":work/"studio/generated/nw08-authoring-runtime/package_player.cpp"}


def sealed_facts(items):
    return {name:{"bytes":path.stat().st_size,"sha256":sha256(read(path,256*1024**2)).hexdigest()}
            for name,path in items.items()}


def private_bytes(path,value):
    with path.open("xb") as stream:
        stream.write(value)


def private_json(path,value,ceiling=128*1024):
    payload=(json.dumps(value,sort_keys=True,separators=(",",":"))+"\n").encode()
    need(0<len(payload)<=ceiling,"private evidence limit")
    with path.open("xb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())


def output_evidence(root):
    out=root/"build/pr-focused/evidence"
    out.mkdir(parents=True,exist_ok=True)
    return normal(out,True)


def run(root,fixture):
    # The protected publish/dispatch capability is EXTERNAL, not accepted
    # from any in-job file or API response. Even success facts are a candidate.
    identity=stock_identity()
    state={}
    try:
        return run_owned(root,fixture,identity,state)
    except BaseException as exc:
        # Keep the original exception causal. A failure receipt must not
        # overwrite the first fault or appear as measurement success.
        fault=state.get("first_fault",{"stage":state.get("stage","metadata"),
                                     "kind":type(exc).__name__})
        failure=dict(schema="nw295-neutral-build-only-failure-v1",status="failure",qualifies=False,
                     identity=identity,first_fault=fault,metadata=state.get("metadata"),
                     retired_commands=state.get("records",[]))
        try:
            private_json(output_evidence(root)/"nw295-neutral-build-only.failure.json",failure)
        except BaseException as secondary:
            print("Neutral failure receipt could not be sealed: "+type(secondary).__name__,flush=True)
        raise

def run_owned(root, fixture, identity, state):
    sys.path[:0] = [str(root/"tools"), str(root/"tools/ci")]
    from ci import bounded_build as bb, runner_budget
    rt=normal(Path(os.environ["RUNNER_TEMP"]).resolve(strict=True),True)
    work=normal(Path(tempfile.mkdtemp(prefix="nw295-neutral-",dir=rt)),True)
    diagnostics=work/"owned-diagnostics"
    diagnostics.mkdir()
    state["diagnostic_root"]=diagnostics
    m, started, u, clock = admission(root,fixture,bb,identity,state)
    import nw03_compiler as compiler
    native_now=time.monotonic()
    admitted_upper=u+(native_now-m)
    hard_end=m+930-(u-started)
    need(native_now>=m and 0<=admitted_upper-started<=185
         and hard_end-20-native_now>=725 and abs(time.time()-admitted_upper)<=5,
         "actual native admission loses original 185/725 margin")
    clock["native_admission_utc_upper"]=admitted_upper
    clock["native_admission_since_metadata_retire"]=native_now-m
    owner = runner_budget.OwnedBuilds(hard_end-20-native_now,75,150,20,hard_end=hard_end)
    # No stock live module observer with bounded lifetime has been established.
    # The previously attempted Job.active() override is retirement-only.
    # A before/after pin is not evidence that these DLL paths were loaded.
    state["first_fault"]={"stage":"native-admission","kind":"live-module-custody-hold"}
    need(False,"HOLD: no independently released bounded active DXC DLL custody; no build admitted")
    # Own one non-resetting time envelope. Each phase gets a smaller cutoff;
    # normal Job retirement/EOF must still occur before that phase's deadline.
    family = owner.family()
    meter = Meter()
    meter.snapshot()
    temp = work/"tmp"
    temp.mkdir()
    temp_dirs = []
    for label in ("root", "peer"):
        private_tmp = temp/label
        private_tmp.mkdir()
        temp_dirs.append(private_tmp)
    envs = tuple(child_env(d) for d in temp_dirs)
    read_lock = threading.Lock()
    records = state["records"] = []
    first_fault_lock = threading.Lock()
    dxc_runtime = None
    def first_fault(stage,kind):
        with first_fault_lock:
            state.setdefault("first_fault",{"stage":stage,"kind":kind})
    slot_lock = (threading.Lock(), threading.Lock())

    class FixedJob(bb._WindowsJob):
        def __init__(self, mask, helpers):
            super().__init__(helpers)
            try:
                info = bb._ExtendedLimit()
                info.basic.flags = 0x2000 | 0x10  # kill-on-close and exact affinity
                info.basic.affinity = mask
                self._checked(self.api.SetInformationJobObject(self.handle, 9, C.byref(info), C.sizeof(info)))
                back = bb._ExtendedLimit()
                self._checked(self.api.QueryInformationJobObject(self.handle, 9, C.byref(back), C.sizeof(back), None))
                need(back.basic.flags & 0x2000 and back.basic.flags & 0x10
                     and not back.basic.flags & (0x0800 | 0x1000)
                     and back.basic.affinity == mask and mask.bit_count() == 2,
                     "exact Job affinity or nonbreakaway read-back failed")
            except BaseException:
                self.close()
                raise

    def phase(cap, reserve):
        now = time.monotonic()
        need(now + cap + reserve <= owner.work_end, "insufficient absolute downstream margin")
        return now + cap

    def call(lane, name, args, work_end, cwd=root):
        # The ports never back-pressure a tool or print compiler paths. On a
        # truly excessive stream the native bounded owner observes a fault.
        output = [bytearray(), bytearray()]
        def drain(which):
            def write(raw):
                need(len(output[which]) + len(raw) <= 1024 * 1024, "owned stream outside bound")
                output[which].extend(raw)
            return write
        with slot_lock[lane]:
            began = time.monotonic()
            need(began < work_end <= owner.work_end, "expired native stage")
            env = dict(envs[lane])
            helpers = bb._hosted_msvc_helpers(env)
            if helpers:
                env["_MSPDBSRV_ENDPOINT_"] = "nwci-" + uuid.uuid4().hex
            window = bb.Window(work_end, work_end+20, owner.hard_end, 20)
            receipt = bb._run(name, [str(a) for a in args], cwd, env, family, window,
                              drain(0), emit_stderr=drain(1),
                              job_factory=lambda: FixedJob(meter.masks[lane], helpers),
                              child_factory=lambda *a: bb._WindowsChild(*a, separate_stderr=True))
            ended = time.monotonic()
            with read_lock:
                records.append(dict(name=name, lane=lane, start=round(began-m, 6), end=round(ended-m, 6),
                    exit=receipt.returncode, retired=receipt.safe_to_release, state=receipt.status,
                    stdout_sha256=sha256(output[0]).hexdigest(), stderr_sha256=sha256(output[1]).hexdigest()))
            if receipt.status != "succeeded" or not receipt.safe_to_release or ended > work_end:
                causal=family.first_fault
                first_fault(causal.command if causal else name,causal.phase if causal else "work-window")
                try:
                    for tag,raw in zip(("stdout","stderr"),output,strict=True):
                        private_bytes(diagnostics/(name+"."+tag),raw)  # locally retained, never uploaded
                except BaseException as secondary:
                    print("Neutral native diagnostics custody error: "+type(secondary).__name__,flush=True)
                print(json.dumps({"neutral_failure":name,"phase":receipt.primary.phase if receipt.primary else "work-window",
                    "exit":receipt.returncode,"tree_empty":receipt.tree_empty,"eof":receipt.output_retired,
                    "cleanup_faults":len(receipt.cleanup_faults)},sort_keys=True),flush=True)
            need(receipt.status == "succeeded" and receipt.safe_to_release and ended <= work_end,
                 "owned neutral stage failed: "+name)
            return bytes(output[0])

    def together(a, b):
        # Both child commands use the same immutable causal family and distinct
        # affinity masks; a non-command failure also cancels the surviving peer.
        def guarded(action):
            try:
                return action()
            except BaseException as exc:
                family.fail("parallel-arm", "fixture", type(exc).__name__)
                cause=family.first_fault
                first_fault(cause.command,cause.phase)
                raise
        with ThreadPoolExecutor(max_workers=2) as pool:
            aa, bb_ = pool.submit(guarded, a), pool.submit(guarded, b)
            return aa.result(), bb_.result()

    def find(tool):
        hit = shutil.which(tool)
        need(hit, "missing stock build tool: "+tool)
        return normal(Path(hit).resolve(strict=True))

    source_end = min(m + 60, owner.work_end - 250)
    git = find("git.exe")
    def g(*args):
        return call(0, "checked-git-"+args[0], (git, *args), source_end).decode().strip()
    head = identity["head_sha"]
    state["stage"]="source"
    tree = g("rev-parse", "HEAD^{tree}")
    need(g("rev-parse", "HEAD") == head and g("rev-list", "--parents", "-n1", "HEAD") == head+" "+CARRY
         and tree == clock["source_tree"]
         and g("status", "--porcelain", "--untracked-files=no") == ""
         and g("rev-parse", "HEAD:"+WORKFLOW) == WORKFLOW_SHA
         and g("rev-parse", "refs/remotes/origin/main") == BASE
         and set(g("diff", "--name-only", "--no-renames", CARRY, head).splitlines()) == FILES,
         "exact review-child, tree, workflow or fixture roster differs")
    inputs = work/"source"
    inputs.mkdir()
    for name, golden in SOURCE.items():
        raw = call(0,"tracked-source-"+name,(git,"cat-file","blob","HEAD:"+HOME+name),source_end)
        need(0 < len(raw) <= 16384 and sha256(raw).hexdigest() == golden, "authored neutral source bytes differ")
        with (inputs/name).open("xb") as stream:
            stream.write(raw)

    # No semantic identity/graph read or NW02 executable was called in S.
    native = compiler._active_windows_digest_tools()
    need(native is not None, "foreign pinned MSVC or SDK inputs")
    cl, link, _, _, sdk_version, *_ = native
    tools = {name: find(name + ".exe") for name in ("cmake", "ninja", "dxc", "rc")}
    tools.update(cl=normal(cl), link=normal(link))
    rc = (Path(os.environ["WindowsSdkDir"])/"bin"/sdk_version/"x64/rc.exe").resolve(strict=True)
    need(tools["rc"] == rc, "foreign pinned x64 RC")
    prov = json.loads(read(rt/"nw01-bootstrap-provenance.json", 256*1024))
    need(str(prov["schema_version"]) == "1" and prov["source_commit"] == head,
         "foreign stock bootstrap provenance")
    for label, key in (("MSVC/Windows SDK","cl"), ("CMake","cmake"), ("Ninja","ninja"), ("DXC","dxc")):
        need(Path(prov["tools"][label]["executable"]).resolve(strict=True) == tools[key],
             "active tool differs from stock bootstrap provenance")
    need(Path(prov["tools"]["MSVC/Windows SDK"]["linker_executable"]).resolve(strict=True)==tools["link"],
         "active linker differs from stock bootstrap provenance")
    dxc_runtime={"dxc":tools["dxc"],**{name:normal(tools["dxc"].parent/name)
                                          for name in ("dxcompiler.dll","dxil.dll")}}
    need(len(set(dxc_runtime.values()))==3,"aliased compiler/sibling runtime inputs")
    all_tools={**tools,**{n:p for n,p in dxc_runtime.items() if n!="dxc"}}
    initial_tools=sealed_facts(all_tools)
    initial_python=python_chain()
    need(time.monotonic() <= source_end, "neutral source slice exceeded")
    cmake = tools["cmake"]
    runtime, probe, studio = (work/x for x in ("runtime", "probe", "studio"))
    for build in (runtime, probe, studio):
        q = build/".cmake/api/v1/query"
        q.mkdir(parents=True)
        (q/"codemodel-v2").touch(exist_ok=False)
        (q/"toolchains-v1").touch(exist_ok=False)
    state['stage']='configure'
    configure_end = phase(75, 175)
    root_config = [cmake, "--preset", "nw07-release", "-B", runtime, "-DNW_BUILD_AUDIO=ON",
        "-DNW_CI_FAST_BUILD=OFF", "-DNW_ENABLE_DLSS=OFF", "-DNW_FILM_ASSETS=",
        "-DNW06_COMPILE_GPU_INITIALIZATION=ON", "-DNW06_COMPILE_INDEXED_INSTANCED_INDIRECT=ON",
        "-DCMAKE_PROJECT_TOP_LEVEL_INCLUDES="+(fixture/"inject.cmake").as_posix(),
        "-DNW295_MODE=neutral-static-v1", "-DNW295_SOURCE="+root.as_posix(),
        "-DNW295_BINARY="+runtime.as_posix(), "-DNW295_WORK="+work.as_posix(),
        "-DNW_DXC_EXECUTABLE="+tools["dxc"].as_posix(), "-DCMAKE_RC_COMPILER="+tools["rc"].as_posix()]
    probe_config = [cmake, "-S", root/"src/nw11", "-B", probe, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
                    "-DCMAKE_CXX_COMPILER="+cl.as_posix()]
    together(lambda:call(0,"configure-common",root_config,configure_end),
             lambda:call(1,"configure-stock-nw11",probe_config,configure_end))
    meter.snapshot()
    state['stage']='build'
    build_end = phase(150, 25)

    def build(lane, name, directory, *targets):
        return call(lane, name, (cmake, "--build", directory, "--parallel", "2", "--target", *targets), build_end)

    together(lambda:build(0,"build-verified-nw02-and-headers",runtime,"nw_graph_cli","nw_offline_shaders","nw_offline_display_shader"),
             lambda:build(1,"build-stock-nw11",probe,"nw11_capability_probe"))
    outputs=fixed_outputs(work)
    producer=sealed_facts({k:outputs[k] for k in ("nw02","nw11")})
    private_json(work/"verified-producer.json",{"nw02":producer["nw02"],"python":initial_python,
                                               "dxc":{n:initial_tools[n] for n in dxc_runtime}})
    headers = ("compute_fixture_dxil.h", "display_fixture_dxil.h")
    header_hashes = {name: sha256(read(runtime/"shaders/generated"/name, 8*1024**2)).hexdigest()
                     for name in headers}
    meter.snapshot()
    studio_config = [cmake, "-S", root/"src/studio", "-B", studio, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
        "-DCMAKE_TOOLCHAIN_FILE="+(root/"cmake/toolchains/msvc-x64.cmake").as_posix(),
        "-DNW_STUDIO_ROOT="+root.as_posix(), "-DNW_BUILD_PROFILE=release",
        "-DNW_STUDIO_RUNTIME_BUILD_DIR="+runtime.as_posix(),
        "-DNW_ENFORCE_PINNED_TOOLCHAIN=ON", "-DNW_CI_FAST_BUILD=OFF", "-DNW_ENABLE_DLSS=OFF"]
    interpreter = normal(Path(sys.executable).resolve(strict=True))
    args = (interpreter, "-I", "-S", "-B", fixture/"assets.py")
    def root_leaves():
        call(0, "real-nw02-and-two-release-dxc-exports", (*args, "export", root, work, tools["dxc"]), build_end)
        meter.snapshot()
        return build(0,"link-two-package-bound-leaves",runtime, *("nw295_neutral_film_"+n for n in TWO_ARM))
    def genuine_studio():
        call(1,"configure-genuine-studio-from-root-headers",studio_config,build_end)
        return build(1,"build-genuine-studio-and-overlay",studio,"nodewerk-studio-preview")
    together(root_leaves, genuine_studio)
    state["stage"]="readback"
    verify_end = phase(25, 0)
    expected_outputs=sealed_facts(outputs)
    need(all(expected_outputs[k]==v for k,v in producer.items()),"retired NW02/NW11 producer bytes changed")
    measured = json.loads(call(0, "static-only-seal", (*args, "inspect", root, work, tools["dxc"]), verify_end))
    need(all(sha256(read(runtime/"shaders/generated"/name, 8*1024**2)).hexdigest()==header_hashes[name]
             for name in headers) and initial_tools==sealed_facts(all_tools) and initial_python==python_chain()
             and expected_outputs==sealed_facts(outputs)
             and all(all(measured[k][n]==v for n,v in fact.items()) for k,fact in expected_outputs.items()),
         "verified tools, active Python, root headers or original native outputs changed")
    need(all(r["retired"] and r["state"] == "succeeded" and r["exit"] == 0 for r in records)
         and time.monotonic() < verify_end, "failed same-owner static seal")
    receipt=dict(schema="nw295-neutral-build-only-candidate-v1",status="candidate-not-pass",qualifies=False,
        role="static-build-measurement-needs-external-join",selected=NODE,
        identity={**identity,"tree":tree,"work_ref":os.environ["GITHUB_WORKFLOW_REF"],
                  "workflow_sha":os.environ["GITHUB_WORKFLOW_SHA"]},sources=SOURCE,clock=clock,
        metadata=state["metadata"],job_started_lower_utc=started,elapsed_at_owner=u-started,
        effective_masks=list(meter.masks),witnesses=records,resources=meter.samples,
        assets=measured,tool_facts=initial_tools,python_chain=initial_python,root_headers=header_hashes,
        dxc_scope="pinned sibling files only; no active-module evidence; native admission remains HOLD")
    out=output_evidence(root)
    need(time.monotonic()<verify_end,"late before neutral candidate record")
    private_json(out/"nw295-neutral-build-only.candidate.json",receipt)
    need(time.monotonic()<verify_end,"late after neutral candidate fsync (never PASS without external join)")


if __name__=="__main__":
    need(len(sys.argv)==6 and sys.argv[1]=="--metadata","not an owner metadata invocation")
    worker_metadata(sys.argv[2:])
