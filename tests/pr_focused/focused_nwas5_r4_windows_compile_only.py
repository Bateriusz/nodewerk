"""Explicit-only disposable NW-42 R4 ABI observation; never product admission."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time

REPO = "Bateriusz/nodewerk"
BASE = "4daebf81f4f40dd4d0b458f957b759ad70b4e2f0"
PR = 316
R1 = "9a887d13560cf49577b4fa54f8510646f7e75323"
REF = "refs/heads/dot/nw42-r4-windows-abi-only"
FILE = "tests/pr_focused/focused_nwas5_r4_windows_compile_only.py"
NODE = FILE + "::test_nwas5_r4_windows_compile_only"
FIXTURE = "f3ed58ff281e65db7fcad78430a768202a4c049e84c57fec40d0ba8698c447b1"
SHA = re.compile(r"[0-9a-f]{40}")
MIB = 1024**2
DIAG = 256 * 1024
CAPS = {"layout.obj": 2*MIB, "layout.asm": 2*MIB, "ordinary.i": 8*MIB, "studio.i": 8*MIB}
AUDIO_INPUTS = (
    "src/audio/procedural_audio.cpp", "src/audio/procedural_audio.h", "src/audio/nwas_wire.h",
    "src/audio/trajectory_bank.h", "src/audio/stream_progress.h", "src/player/clock_provider.h", FILE,
)
AUTHORITY = """
.github/workflows/pr-focused-tests.yml
.github/workflows/pr-build.yml
.github/actions/windows-build/action.yml
ci/focused-workloads.v1.json
ci/portable-pytest-requirements.txt
tools/ci/development.py
tools/ci/runner_budget.py
tools/ci/bounded_build.py
tools/nw01/Nw01.Windows.psm1
benchmarks/toolchain-manifest.v1.json
CMakeLists.txt
cmake/BuildProfiles.cmake
src/studio/CMakeLists.txt
src/audio/wasapi_output.cpp
src/package/nwp_format.cpp
tools/nw05_export.py
tools/audio_song.py
src/studio/nw_studio_preview_host.cpp
fixtures/audio/offline.cpp
tests/conftest.py
CMakePresets.json
tools/nw01/bootstrap-windows.ps1
""".split()+list(AUDIO_INPUTS[:-1])

TU = r"""#if !defined(_M_X64) || !defined(_MSC_FULL_VER) || _MSC_FULL_VER != 194435230 || defined(__clang__)
#error R4 requires the pinned MSVC x64 compiler.
#endif
#include "audio/procedural_audio.h"
static_assert(sizeof(std::size_t)==8);
#include <array>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <type_traits>
namespace r4_layout_only{
using U8=std::uint8_t; using U32=std::uint32_t; using U64=std::uint64_t;
template<class T> struct FlatRows{ std::unique_ptr<T[]> rows; std::size_t count; };
struct InputView{ const U8* bytes; std::size_t length; };
struct Lane{ U32 owner,first,count; };
struct Key{ U64 tick; U32 hz,reserved; };
struct Interval{ U64 start,end; U32 note,lane; };
struct MappedLane{ U32 first,count; };
struct MappedKey{ U64 frame; double alpha; };
struct Voice{
U64 start,end;
U32 event,reserved;
double left,right,alpha,filter,warming;
U32 cursor,end_key;
};
struct DecodedOwner{
U64 duration;
U32 bus_count,reserved;
FlatRows<nw::audio::Instrument> instruments;
FlatRows<nw::audio::Event> events;
FlatRows<Lane> lanes;
FlatRows<Key> keys;
};
struct StreamOwner{
const DecodedOwner* score;
U64 duration,cursor,next_boundary;
std::size_t active,first_future,tree_leaf;
nw::audio::PcmFormat format;
FlatRows<Interval> intervals;
FlatRows<U64> max_end;
FlatRows<MappedLane> mapped_lanes;
FlatRows<MappedKey> mapped_keys;
FlatRows<Voice> voices;
};
struct SweepOwner{ FlatRows<U64> ends; std::size_t used,peak; };
struct LeasePlanReceipt{
std::array<U8,32> fixture_digest;
U64 abi_tag; U32 rate,channels;
std::size_t payload_cap,charge_cap,active_voice_cap,seek_advance_cap;
};
struct CapacityPlan{
std::size_t payload_bytes,I,N,L,K,E,M,C,P,heap_rows;
std::size_t decoded_rows_bytes,mapped_rows_bytes,max_seek_advances,max_bank_updates;
U32 rate,channels;
};
struct SimultaneousHeaders{
InputView encoded;
LeasePlanReceipt lease_receipt;
CapacityPlan plan;
DecodedOwner decoded;
StreamOwner prepared;
SweepOwner scratch;
};
constexpr auto Q=sizeof(SimultaneousHeaders);
constexpr auto encoded=328u;
constexpr auto decoded=2u*sizeof(nw::audio::Instrument) + 4u*sizeof(nw::audio::Event) + 2u*sizeof(Lane) + 6u*sizeof(Key);
constexpr auto temporary=2u*sizeof(U64);
constexpr auto stream_rows(unsigned e,unsigned c){
return e*sizeof(Interval) + 8u*sizeof(U64) + 2u*sizeof(MappedLane) + c*sizeof(MappedKey) + 2u*sizeof(Voice);
}
static_assert(std::is_standard_layout_v<Lane> && std::is_trivially_copyable_v<Voice>);
#define SZ(T) sizeof(T),alignof(T)
extern "C" const U32 r4_layout_read_compile_only[]={
SZ(nw::audio::Instrument),SZ(nw::audio::Event),SZ(Lane),SZ(Key),
SZ(Interval),SZ(MappedLane),SZ(MappedKey),SZ(Voice),SZ(U64),
SZ(InputView),SZ(LeasePlanReceipt),SZ(CapacityPlan),SZ(DecodedOwner),
SZ(StreamOwner),SZ(SweepOwner),SZ(SimultaneousHeaders),SZ(FlatRows<U64>),
SZ(nw::audio::Song),SZ(nw::audio::PcmStream),SZ(nw::audio::AudioResources),
encoded,decoded,temporary,stream_rows(4,6),stream_rows(3,4),
encoded+decoded+temporary+stream_rows(4,6)+Q,
encoded+decoded+temporary+stream_rows(3,4)+Q,
2u*48000u*2u,4u*48000u*2u,2u*44100u*2u,4u*44100u*2u
};
}
"""
ROWS = ("instrument", "event", "lane", "key", "interval", "mapped_lane", "mapped_key", "voice",
        "u64", "input_view", "lease_receipt", "capacity_plan", "decoded_owner", "stream_owner",
        "sweep_owner", "simultaneous_headers", "flat_rows", "stock_song", "stock_stream", "stock_resources")
SCALARS = ("wire", "decoded", "sweep", "prepared48", "prepared44", "total48", "total44",
           "advance48", "banks48", "advance44", "banks44")
COMMON = ("/nologo", "/std:c++20", "/utf-8", "/W4", "/WX", "/EHs-c-", "/GR-", "/GS",
          "/guard:cf", "/Zc:inline", "/Gw", "/Gy", "/GF", "/Brepro",
          "/D_HAS_EXCEPTIONS=0", "/DWIN32_LEAN_AND_MEAN", "/DNOMINMAX", "/DWIN32", "/D_WINDOWS")
RELEASE = ("/MT", "/O1", "/Os", "/DNW_PROFILE_RELEASE=1", "/DNW_ENABLE_D3D12_VALIDATION=0",
           '/DNW_DEPENDENCY_CLOSURE="release"', "/DNW07_CAPTURE_CONTROLS=0", "/DNDEBUG",
           "/DNW_CRT_LINKAGE_STATIC=1", "/DNW_UCRT_LINKAGE_INBOX=1", "/DNW13_NATIVE_UHD_READER=1")
STUDIO = ("/MDd", "/Od", "/DNW_PROFILE_DEV=1", "/DNW_ENABLE_D3D12_VALIDATION=1",
          '/DNW_DEPENDENCY_CLOSURE="dev"', "/DNW07_CAPTURE_CONTROLS=0",
          "/DNW08_AUTHORING_RUNTIME=1", "/D_CRT_SECURE_NO_WARNINGS")


def need(ok, why):
    if not ok:
        raise ValueError("R4 ABI: " + why)


def object_json(value):
    def pairs(items):
        result = {}
        for key, entry in items:
            need(key not in result, "duplicate JSON key")
            result[key] = entry
        return result
    return json.loads(value, object_pairs_hook=pairs)


def local_entry(path, is_directory=False):
    status = path.lstat()
    kind = stat.S_ISDIR if is_directory else stat.S_ISREG
    need(kind(status.st_mode) and not getattr(status, "st_file_attributes", 0) & 1024
         and (is_directory or status.st_nlink == 1), "nonordinary file or directory")
    return status.st_size


def read_small(path, limit):
    need(local_entry(path) <= limit, "input exceeds approved size")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    need(len(data) <= limit, "input exceeds approved size")
    return data


def digest(data):
    return hashlib.sha256(data).hexdigest()


def tool_hash(path, end):
    need(0 < local_entry(path) <= 64*MIB, "unexpected tool size")
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(MIB):
            remaining(end)
            h.update(chunk)
    return h.hexdigest()


def environment_gate(env, platform):
    required = {"GITHUB_ACTIONS": "true", "GITHUB_JOB": "focused-tests", "GITHUB_REPOSITORY": REPO,
                "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": REF, "RUNNER_OS": "Windows",
                "RUNNER_ARCH": "X64"}
    need(platform == "win32" and all(env.get(k) == v for k, v in required.items()),
         "foreign focused lane")
    need(object_json(env.get("FOCUSED_TESTS_JSON", "null")) == [NODE], "not the sole exact selector")
    need(all(not env.get(key) for key in ("CL", "_CL_", "LINK", "_LINK_")), "tool flag override")
    head, run, attempt = (env.get(key, "") for key in ("GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"))
    need(SHA.fullmatch(head) and all(re.fullmatch(r"[1-9][0-9]*", x) for x in (run, attempt)),
         "invalid head/run/attempt")
    raw=object_json(env.get("NW_CI_CONTEXT","null"))
    want={"role":"focused-tests","repository":REPO,"source_sha":head,"source_ref":REF,
          "head_sha":head,"base_sha":BASE,"run_id":run,"run_attempt":attempt}
    need(isinstance(raw, dict) and set(raw) == set(want) | {"pr_number"}
         and all(raw[k] == v for k, v in want.items())
         and type(raw.get("pr_number")) is int and raw["pr_number"] == PR, "stale focused context")
    return raw


def admit(env, platform, get_identity, work):
    raw = environment_gate(env, platform)
    event = get_identity(raw)
    need(all(event.get(k) == v for k, v in raw.items()) and SHA.fullmatch(event.get("tree", "")),
         "checkout/dispatch mismatch")
    return work(event)


def remaining(end, cap=6):
    left = min(cap, end-time.monotonic())
    need(left > 0, "proof work deadline expired")
    return left


def git(root, end, *args):
    value = subprocess.check_output(["git", *args], cwd=root, timeout=remaining(end),
                                    stderr=subprocess.DEVNULL)
    remaining(end)
    need(len(value) <= 128*1024, "oversized Git identity result")
    return value.decode("utf-8")


def public_get(path, end):
    budget = remaining(end)
    result = []
    def fetch():
        try:
            conn = http.client.HTTPSConnection("api.github.com", timeout=budget)
            try:
                conn.request("GET", "/repos/" + REPO + "/" + path, headers={
                    "User-Agent": "nodewerk-r4-identity", "Accept": "application/vnd.github+json",
                    "Cache-Control": "no-cache", "Connection": "close"})
                res = conn.getresponse()
                need(res.status == 200, "live identity unavailable")
                body = res.read(256*1024+1)
                need(len(body) <= 256*1024, "oversized live response")
                result.append(object_json(body))
            finally:
                conn.close()
        except (OSError, ValueError, http.client.HTTPException):
            pass
    task = threading.Thread(target=fetch, daemon=True)
    task.start()
    task.join(min(budget, remaining(end)))
    need(not task.is_alive() and len(result) == 1, "live identity unavailable or timed out")
    remaining(end)
    return result[0]


def live_gate(event, query):
    main = query("git/ref/heads/main")
    row = query("pulls/" + str(PR))
    need(main["ref"] == "refs/heads/main" and main["object"]["sha"] == BASE
         and row["number"] == PR and row["state"] == "open" and row["draft"] is True,
         "PR is not an open Draft at the approved live base")
    for name, ref, sha in (("head", REF.removeprefix("refs/heads/"), event["head_sha"]),
                           ("base", "main", BASE)):
        declared = row[name]
        need((declared["repo"]["full_name"], declared["ref"], declared["sha"]) == (REPO, ref, sha),
             "live PR head/base mismatch")


def admitted_live(event, query, launch):
    live_gate(event,query)
    return launch()


def pinned_checkout(root, raw, end):
    payload = object_json(read_small(Path(os.environ["GITHUB_EVENT_PATH"]), 128*1024))
    inputs = payload.get("inputs", {})
    need(set(inputs) == {"pr", "source", "runner", "tests"}
         and inputs["pr"] == str(PR) and inputs["source"] == raw["head_sha"]
         and inputs["runner"] == "windows" and object_json(inputs["tests"]) == [NODE],
         "foreign workflow dispatch inputs")
    need(git(root, end, "rev-list", "--parents", BASE+"..HEAD").splitlines()
         == [raw["head_sha"]+" "+R1, R1+" "+BASE], "wrong parents")
    need(not git(root, end, "status", "--porcelain=v1", "--untracked-files=no").strip()
         and not git(root, end, "ls-files", "--others", "--", "src").strip(),
         "modified checkout or shadow source")
    need(git(root, end, "diff", "--name-status", "--no-renames", BASE, "HEAD").splitlines() ==
         ["A\t"+FILE], "non-disposable change")
    pinned = {}
    for row in git(root, end, "ls-tree", "-rz", BASE, "--", *AUTHORITY).strip("\0").split("\0"):
        key, path = row.split("\t", 1)
        mode, kind, sha = key.split()
        need(mode == "100644" and kind == "blob" and path not in pinned, "unexpected input")
        pinned[path] = sha
    need(set(pinned) == set(AUTHORITY), "missing tracked authority input")
    head,tree,selector_blob = git(root,end,"rev-parse","HEAD","HEAD^{tree}","HEAD:"+FILE).split()
    need(head == raw["head_sha"], "checkout head moved")
    disk = {}
    budget = 256*1024-len(TU.encode())
    for name in AUDIO_INPUTS:
        blob = read_small(root/name, budget)
        normalized = blob.replace(b"\r\n", b"\n")
        identity = hashlib.sha1(b"blob "+str(len(normalized)).encode()+b"\0"+normalized).hexdigest()
        need(identity == (selector_blob if name == FILE else pinned[name]), "compile source bytes drift")
        disk[name] = digest(blob)
        budget -= len(blob)
        remaining(end)
    return {**raw, "tree": tree, "tracked_input_sha256": disk, "source_blobs": pinned}


def effective_child(env, includes, bin_dir, system_dir):
    omit = {"INCLUDE","EXTERNAL_INCLUDE","LIB","LIBPATH","PATH"}
    child = {k:v for k,v in env.items() if k.upper() not in omit}
    need(all(p.is_absolute() for p in (*includes,bin_dir,system_dir)),"relative inputs")
    child["PATH"] = os.pathsep.join(map(str,(bin_dir,system_dir)))
    return child, ("/X", *("/I"+str(p) for p in includes))


def tooling(temp, head, end):
    from ci.native_budget import host_sample
    av = host_sample().ram_available_bytes
    free = shutil.disk_usage(temp).free
    need(av is not None and av >= 2048*MIB and free >= 128*MIB, "insufficient RAM or scratch")
    p = object_json(read_small(temp/"nw01-bootstrap-provenance.json", 256*1024))
    need(p.get("schema_version") == "1" and p.get("source_commit") == head, "foreign bootstrap")
    vc = Path(os.environ["VCToolsInstallDir"]).resolve(strict=True)
    sdk = Path(os.environ["WindowsSdkDir"]).resolve(strict=True)
    sys_root = Path(os.environ["SystemRoot"]).resolve(strict=True)
    sdkver = "10.0.26100.0"
    need(all(os.environ[key].rstrip("\\/") == sdkver for key in ("WindowsSDKVersion", "UCRTVersion"))
         and Path(os.environ["UniversalCRTSdkDir"]).resolve(strict=True) == sdk, "SDK mismatch")
    home = vc/"bin"/"Hostx64"/"x64"
    inc = (vc/"include", *(sdk/"Include"/sdkver/f for f in ("ucrt", "shared", "um")))
    for path in (*inc, home, sys_root/"System32"):
        local_entry(path, True)
        need(path.resolve(strict=True) == path, "aliased tool/include directory")
    files = {n: home/n for n in ("cl.exe", "link.exe", "c1xx.dll", "c2.dll")}
    files["rc.exe"] = sdk/"bin"/sdkver/"x64"/"rc.exe"
    for name in ("cl.exe", "link.exe", "rc.exe"):
        found = shutil.which(name)
        need(found and Path(found).resolve(strict=True) == files[name], "foreign activated tool")
    record = p["tools"]["MSVC/Windows SDK"]
    need(all(Path(record[k]).resolve(strict=True) == files[n] for k, n in
             (("executable", "cl.exe"), ("linker_executable", "link.exe"))), "bootstrap tool drift")
    files.update({"yvals_core.h": inc[0]/"yvals_core.h", "vcruntime.h": inc[0]/"vcruntime.h",
                  "corecrt.h": inc[1]/"corecrt.h", "sdkddkver.h": inc[2]/"sdkddkver.h",
                  "windows.h": inc[3]/"windows.h"})
    inherited = [Path(part.strip().strip('"')) for part in os.environ["INCLUDE"].split(";") if part.strip()]
    for key in ("yvals_core.h", "vcruntime.h", "corecrt.h", "sdkddkver.h", "windows.h"):
        first = next((d/key for d in inherited if (d/key).is_file()), None)
        need(first and first.resolve(strict=True) == files[key], "foreign activated include")
    hashes = {k: tool_hash(path, end) for k, path in files.items()}
    return files, hashes, inc, sys_root/"System32", {"available_ram": av, "free_scratch": free}


def layout(asm, obj):
    need(len(obj) >= 20 and struct.unpack_from("<H", obj)[0] == 0x8664
         and struct.unpack_from("<H", obj, 16)[0] == 0, "not an unlinked AMD64 COFF object")
    wanted = "r4_layout_read_compile_only"
    starts = 0
    reading = False
    values = []
    for line in asm.decode("utf-8-sig").splitlines():
        code = line.split(";", 1)[0].strip().split(None, 2)
        if len(code) == 3 and code[:2] == [wanted, "DD"]:
            starts += 1
            reading = True
            codes = code[2]
        elif reading and len(code) >= 2 and code[0] == "DD":
            codes=" ".join(code[1:])
        else:
            reading = False
            continue
        for word in codes.split(","):
            word = word.strip()
            need(re.fullmatch(r"(?:[0-9][0-9A-Fa-f]*[Hh]|[0-9]+)", word), "unknown MSVC listing literal")
            values.append(int(word[:-1], 16) if word[-1:].lower() == "h" else int(word))
    need(starts == 1 and len(values) == 2*len(ROWS)+len(SCALARS), "unexpected layout witness")
    dims = dict(zip(ROWS, zip(values[::2][:len(ROWS)], values[1::2][:len(ROWS)])))
    need(all(0 < a <= 64 and a & (a-1) == 0 and 0 < z <= 4096 and z % a == 0
             for z,a in dims.values()),"invalid layout")
    n = lambda name: dims[name][0]
    q = n("simultaneous_headers")
    decoded = 2*n("instrument")+4*n("event")+2*n("lane")+6*n("key")
    sweep = 2*n("u64")
    row = lambda e, c: e*n("interval")+8*n("u64")+2*n("mapped_lane")+c*n("mapped_key")+2*n("voice")
    p48, p44 = row(4, 6), row(3, 4)
    actual = dict(zip(SCALARS, values[2*len(ROWS):]))
    need(tuple(actual.values()) == (328, decoded, sweep, p48, p44, 328+q+decoded+sweep+p48,
                                    328+q+decoded+sweep+p44, 192000, 384000, 176400, 352800),
         "compile-time layout and neutral count ledger disagree")
    return {"sizes_alignments": dims, "ledger": actual}


def admission_reachability(data, roots=None):
    source = data.decode("utf-8-sig")
    for name in (r"\bbool\s+DecodeSong\s*\(", r"\bbool\s+ValidateSong\s*\(",
                 r"\bPcmStream::Start\s*\(", r"\bReadNwasV4\s*\(",
                 r"\bif\s*\(\s*version\s*==\s*4u\s*\)",
                 r"\bversion\s*!=\s*2u", r"\bversion\s*==\s*3u"):
        need(re.search(name, source), "missing stock admission marker")
    need(not re.search(r"r4_layout_read_compile_only|LeasePlanReceipt|ReadNwasV5|NWAS5",
                       source, re.IGNORECASE), "detached authority marker reached ordinary source")
    if roots is not None:
        repo, inc = roots
        seen = set()
        for path in re.findall(r'^\s*#line\s+\d+\s+"([^"]+)"', source, re.M):
            path = Path(path.replace("\\\\", "\\"))
            need(path.is_absolute(), "nonabsolute preprocessed source path")
            if path.is_relative_to(repo):
                rel = path.relative_to(repo).as_posix()
                need(rel in AUDIO_INPUTS[:-1], "foreign repository include")
                seen.add(rel)
            else:
                need(any(path.is_relative_to(d) for d in inc), "foreign effective include")
                need(path.resolve(strict=True) == path, "aliased effective include")
        need(set(AUDIO_INPUTS)-{FILE,"src/audio/stream_progress.h"} <= seen, "missing include")



def owned_arm(owner, family, envelope, parent, name, flags, outputs, inputs, roots):
    work = parent / name
    work.mkdir()
    temp = work / "tmp"
    temp.mkdir()
    local_entry(work, True)
    local_entry(temp, True)
    env = dict(envelope)
    env.update({"TMP": str(temp), "TEMP": str(temp)})
    if name == "neutral":
        with (work / "layout.cpp").open("xb") as stream:
            stream.write(TU.encode("utf-8"))
    guard = threading.Lock()
    diag_size = 0

    def bounded_pipe(which, chunk):
        nonlocal diag_size
        with guard:
            diag_size += len(chunk)
            need(diag_size <= DIAG, "diagnostic budget exceeded")
            diag[which].update(chunk)

    diag = {k:hashlib.sha256() for k in ("stdout","stderr")}
    start=time.monotonic()
    result = owner.call("r4/" + name, family, [str(inputs["cl.exe"]), *flags],
                        cwd=work, env=env, phase="build", timeout=45,
                        emit=lambda x: bounded_pipe("stdout", x),
                        emit_stderr=lambda x: bounded_pipe("stderr", x))
    need(result.safe_to_release and result.returncode == 0, "compiler retirement not confirmed")
    footprint = diag_size
    for entry in work.iterdir():
        if entry == temp:
            local_entry(temp, True)
            need(not any(temp.iterdir()), "unexpected retained compiler temporary files")
        else:
            need(entry.name in (set(outputs) | ({"layout.cpp"} if name == "neutral" else set())),
                 "unapproved compiler output")
            footprint += local_entry(entry)
    need(footprint <= 20*MIB,"footprint")
    data = {f: read_small(work/f, CAPS[f]) for f in outputs}
    payload = {"output": {f:[digest(b),len(b)] for f,b in data.items()},
               "diagnostic_sha256": {k:h.hexdigest() for k,h in diag.items()},
               "bytes":[diag_size,footprint],"retired":True,"elapsed_s":round(time.monotonic()-start,3)}
    if name == "neutral":
        payload["abi"] = layout(data["layout.asm"], data["layout.obj"])
    else:
        admission_reachability(data[outputs[0]], roots)
        payload["ordinary_admission_markers"] = True
    shutil.rmtree(work)
    need(not work.exists() and time.monotonic() < owner.work_end, "cleanup failed or exceeded deadline")
    return payload


def proof(root, event, end, query):
    from ci import runner_budget
    owner = runner_budget.OwnedBuilds(165, 45, 45, 15, hard_end=end+15)
    family = owner.family()
    temp = Path(os.environ["RUNNER_TEMP"])
    local_entry(temp, True)
    need(temp.is_absolute() and temp.resolve(strict=True) == temp, "foreign runner scratch")
    files, hashes, inc, system, capacity = tooling(temp, event["head_sha"], end)
    scratch = Path(tempfile.mkdtemp(prefix="nw42-r4-", dir=temp))
    local_entry(scratch, True)
    env, pins = effective_child(runner_budget.child_environment(1), inc, files["cl.exe"].parent, system)
    src = str(root/AUDIO_INPUTS[0])
    include = "/I" + str(root/"src")
    args = (
        ("neutral", (*COMMON, *RELEASE, *pins, include, "/GL-", "/c", "/FAu", "/Falayout.asm",
                     "/Folayout.obj", "layout.cpp"), ("layout.obj", "layout.asm")),
        ("ordinary", (*COMMON, *RELEASE, *pins, include, "/P", "/Fiordinary.i", src), ("ordinary.i",)),
        ("studio", (*COMMON, *STUDIO, *pins, include, "/P", "/Fistudio.i", src), ("studio.i",)),
    )
    results = {}
    def arms():
        for name, flags, outputs in args:
            need(not list(scratch.iterdir()), "unclean next arm")
            remaining(end)
            results[name] = owned_arm(owner,family,env,scratch,name,flags,outputs,files,(root,inc))
    admitted_live(event,query,arms)
    live_gate(event, query)
    need({n:tool_hash(p,end) for n,p in files.items()} == hashes, "tool inputs moved")
    scratch.rmdir()
    remaining(end)
    labels = dict(zip(map(str, (*inc,root)), ("<VC>","<UCRT>","<SDK/shared>","<SDK/um>","<src>")))
    def scrub(arg):
        for path, label in labels.items():
            arg = arg.replace(path,label)
        return arg
    report = {"selector":NODE,"attempt":event,"fixture":FIXTURE,"tu_sha256":digest(TU.encode()),
              "tool_sha256":hashes,"capacity":capacity,"results":results,
              "flags":{n:[scrub(a) for a in f] for n,f,_ in args}}
    line = json.dumps(report,sort_keys=True,separators=(",",":"))
    need(len(line.encode())+19 <= 64*1024, "summary too large")
    print("R4_ABI_OBSERVATION="+line,flush=True)


def test_nwas5_r4_windows_compile_only():
    entered = time.monotonic()
    environment_gate(os.environ,sys.platform)
    started = os.environ.get("NW_CI_FOCUSED_STARTED_MS","")
    need(re.fullmatch(r"[0-9]{13}",started), "missing workflow start")
    elapsed = time.time()-int(started)/1000
    need(0 <= elapsed < 1125, "unsafe job window")
    end = min(entered+165,time.monotonic()+1125-elapsed)
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0,str(root/"tools"))
    try:
        admit(os.environ,sys.platform,lambda raw:pinned_checkout(root,raw,end),
              lambda event:proof(root,event,end,lambda route:public_get(route,end)))
    finally:
        sys.path.remove(str(root/"tools"))
