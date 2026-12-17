"""Disposable, explicit-only NW-42 R4 evidence. No fixture intake or product code.

This module is intentionally not named test_*.py or *_test.py. A focused
dispatch requires separate authorization; a stock PR Build is not this proof.
"""
import hashlib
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
    "src/audio/trajectory_bank.h", "src/audio/stream_progress.h", FILE,
)
BLOBS = {
    "AGENTS.md": "521e56a17599a5a4bdc76a72d0c94aaf2e69dedf",
    ".github/workflows/pr-focused-tests.yml": "76eef151cec35071e09d79fc0e2083a0c3e3d35d",
    ".github/workflows/pr-build.yml": "b4e99c1a69ed0ee030ab885f02d2eeb684cd8af7",
    ".github/actions/windows-build/action.yml": "d4d3c3d8b5c40b7bb11654b19f2994e6429eb758",
    "ci/focused-workloads.v1.json": "d2e498d455f8cc2f074a2098687813715bf20036",
    "ci/portable-pytest-requirements.txt": "72cc3b56550956d935740c26cb6ef257f8820339",
    "tools/ci/development.py": "e1df41d35aa3e86cb1702551e2ccb0f22c762f6b",
    "tools/ci/runner_budget.py": "b89fc8c3d3426aeac8e23a7189c17f82f4bbfb00",
    "tools/ci/bounded_build.py": "1bd79e407782c9b113129157469d36adf409e1f7",
    "tools/ci/native_budget.py": "47daa1459dda1623e8066d441944203111a85cba",
    "tools/nw01/Nw01.Windows.psm1": "4874820dd100da0019788791eb2274be09c4ecde",
    "tools/nw01/doctor.ps1": "26a6e82585186826b621639a02a2768e8ed4b95e",
    "benchmarks/toolchain-manifest.v1.json": "f588f50d17de3e8a12acfdf9d3b81b0cd068561b",
    "CMakeLists.txt": "345ca72cfc2e0de8cc1db1cb7c94f36aa9b79a8d",
    "cmake/BuildProfiles.cmake": "0d5ad966e39b10eb43da8b8d26f368a34c1f24cb",
    "src/studio/CMakeLists.txt": "1baa58ffd58ef3f16e2f010a46a3653d26f0c370",
    "src/audio/procedural_audio.cpp": "2665528a619c32a5699ab672fd88aad668d27700",
    "src/audio/procedural_audio.h": "5fb61c63a806424349a5f609532f9ecce49e26d8",
    "src/audio/nwas_wire.h": "5374d6a242dca3ecb694f7e3527fb8b44aed8191",
    "src/audio/trajectory_bank.h": "97f337c3e9f1e7c60eba6171f0e7e1b917935798",
    "src/audio/stream_progress.h": "4113245d3d1244dfdc99967d6cad71e649e2d8ff",
    "src/audio/wasapi_output.cpp": "662785a6d87a26aa17d36918e2ab5dcc3aac8226",
    "src/package/nwp_format.cpp": "19c7b6f1ae92cf6b28161d500fe4767332956c2d",
    "tools/nw05_export.py": "04608794214e5c27c9bc262f8848f87e5a54266f",
    "tools/audio_song.py": "e25521f7fbf55a7c6684c0cbd74bf9e4ccce8637",
    "src/studio/nw_studio_preview_host.cpp": "668626c5e05539dd6d771e169dbc7cf4b6bd2f4d",
    "fixtures/audio/offline.cpp": "47c4a4454a37dd6e9edb785b23ae6dc18001e953",
    "CMakePresets.json": "a7c782332b92592823b18921e3dfe49faeef2210",
    "tools/nw08_authoring_runtime_overlay.py": "e2bb4497529c0a59271f4d92eb141b188e024852",
    "tools/nw01/bootstrap-windows.ps1": "794610abd0818836c87a97033dc36478f4b0f47a",
    "tools/ci/focused_native_setup.py": "7a1206f2ad87c5558d09249d8021668e6e27f7aa",
    "pytest.ini": "e16fccc770485fe5d39a51b0ee9303ec78f50d20",
    "tests/conftest.py": "37cf228bdb1c3d854686cd488a5cff0bb2f9b730"
}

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

// Disposable accounting schema, not production code, playback, or authority.
namespace r4_layout_only {
using U8 = std::uint8_t; using U32 = std::uint32_t; using U64 = std::uint64_t;
template<class T> struct FlatRows { std::unique_ptr<T[]> rows; std::size_t count; };
struct InputView { const U8* bytes; std::size_t length; };
struct Lane { U32 owner, first, count; };
struct Key { U64 tick; U32 hz, reserved; };
struct Interval { U64 start, end; U32 note, lane; };
struct MappedLane { U32 first, count; };
struct MappedKey { U64 frame; double alpha; };
struct Voice {
    U64 start, end;
    U32 event, reserved;
    double left, right, alpha, filter, warming;
    U32 cursor, end_key;
};
struct DecodedOwner {
    U64 duration;
    U32 bus_count, reserved;
    FlatRows<nw::audio::Instrument> instruments;
    FlatRows<nw::audio::Event> events;
    FlatRows<Lane> lanes;
    FlatRows<Key> keys;
};
struct StreamOwner {
    const DecodedOwner* score;
    U64 duration, cursor, next_boundary;
    std::size_t active, first_future, tree_leaf;
    nw::audio::PcmFormat format;
    FlatRows<Interval> intervals;
    FlatRows<U64> max_end;
    FlatRows<MappedLane> mapped_lanes;
    FlatRows<MappedKey> mapped_keys;
    FlatRows<Voice> voices;
};
struct SweepOwner { FlatRows<U64> ends; std::size_t used, peak; };
struct LeasePlanReceipt {
    std::array<U8, 32> fixture_digest;
    U64 abi_tag; U32 rate, channels;
    std::size_t payload_cap, charge_cap, active_voice_cap, seek_advance_cap;
};
struct CapacityPlan {
    std::size_t payload_bytes, I, N, L, K, E, M, C, P, heap_rows;
    std::size_t decoded_rows_bytes, mapped_rows_bytes, max_seek_advances, max_bank_updates;
    U32 rate, channels;
};
struct SimultaneousHeaders {
    InputView encoded;
    LeasePlanReceipt lease_receipt;
    CapacityPlan plan;
    DecodedOwner decoded;
    StreamOwner prepared;
    SweepOwner scratch;
};
constexpr auto Q = sizeof(SimultaneousHeaders);
constexpr auto encoded = 328u;
constexpr auto decoded = 2u*sizeof(nw::audio::Instrument) + 4u*sizeof(nw::audio::Event) + 2u*sizeof(Lane) + 6u*sizeof(Key);
constexpr auto temporary = 2u*sizeof(U64);
constexpr auto stream_rows(unsigned e,unsigned c) {
    return e*sizeof(Interval) + 8u*sizeof(U64) + 2u*sizeof(MappedLane) + c*sizeof(MappedKey) + 2u*sizeof(Voice);
}
static_assert(std::is_standard_layout_v<Lane> && std::is_trivially_copyable_v<Voice>);
#define SZ(T) sizeof(T), alignof(T)
extern "C" const U32 r4_layout_read_compile_only[] = {
   SZ(nw::audio::Instrument), SZ(nw::audio::Event), SZ(Lane), SZ(Key),
   SZ(Interval), SZ(MappedLane), SZ(MappedKey), SZ(Voice), SZ(U64),
   SZ(InputView), SZ(LeasePlanReceipt), SZ(CapacityPlan), SZ(DecodedOwner),
   SZ(StreamOwner), SZ(SweepOwner), SZ(SimultaneousHeaders), SZ(FlatRows<U64>),
   SZ(nw::audio::Song), SZ(nw::audio::PcmStream), SZ(nw::audio::AudioResources),
   encoded, decoded, temporary, stream_rows(4,6), stream_rows(3,4),
   encoded+decoded+temporary+stream_rows(4,6)+Q,
   encoded+decoded+temporary+stream_rows(3,4)+Q,
   2u*48000u*2u, 4u*48000u*2u, 2u*44100u*2u, 4u*44100u*2u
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


def tool_hash(path):
    size = local_entry(path)
    need(0 < size <= 64*MIB, "unexpected tool size")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def environment_gate(env, platform):
    required = {"GITHUB_ACTIONS": "true", "GITHUB_JOB": "focused-tests", "GITHUB_REPOSITORY": REPO,
                "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": REF, "RUNNER_OS": "Windows",
                "RUNNER_ARCH": "X64"}
    need(platform == "win32" and all(env.get(k) == v for k, v in required.items()),
         "not the expected authenticated Windows focused lane")
    need(object_json(env.get("FOCUSED_TESTS_JSON", "null")) == [NODE], "not the sole exact selector")
    need(all(not env.get(key) for key in ("CL", "_CL_", "LINK", "_LINK_")), "tool flag override")
    head, run, attempt = (env.get(key, "") for key in ("GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"))
    need(SHA.fullmatch(head) and all(re.fullmatch(r"[1-9][0-9]*", x) for x in (run, attempt)),
         "invalid head/run/attempt")
    raw = object_json(env.get("NW_CI_CONTEXT", "null"))
    want = {"role": "focused-tests", "repository": REPO, "source_sha": head, "source_ref": REF,
            "head_sha": head, "base_sha": BASE, "run_id": run, "run_attempt": attempt}
    need(isinstance(raw, dict) and set(raw) == set(want) | {"pr_number"}
         and all(raw[k] == v for k, v in want.items())
         and type(raw.get("pr_number")) is int and raw["pr_number"] > 0, "foreign or stale focused context")
    return raw


def admit(env, platform, get_identity, work):
    raw = environment_gate(env, platform)
    event = get_identity(raw)
    need(all(event.get(k) == v for k, v in raw.items()) and SHA.fullmatch(event.get("tree", "")),
         "checkout and authenticated dispatch disagree")
    return work(event)


def git(root, *args):
    # Read-only Git identity probes. The 3-child limit is for compiler invocations.
    return subprocess.check_output(["git", *args], cwd=root, timeout=6,
                                   stderr=subprocess.DEVNULL).decode("utf-8")


def verify_refs(root, head):
    origin = git(root, "remote", "get-url", "origin").strip()
    need(origin.casefold() in ("https://github.com/bateriusz/nodewerk",
                              "https://github.com/bateriusz/nodewerk.git"), "foreign origin")
    rows = git(root, "ls-remote", "--refs", "origin", "refs/heads/main", REF).splitlines()
    need(sorted(rows) == sorted((BASE + "\trefs/heads/main", head + "\t" + REF)),
         "remote base or head moved; observation rejected")


def pinned_checkout(root, raw):
    from ci import development
    event = development.context(root)
    payload = object_json(read_small(Path(os.environ["GITHUB_EVENT_PATH"]), 128*1024).decode("utf-8"))
    inputs = payload.get("inputs", {})
    need(set(inputs) == {"pr", "source", "runner", "tests"}
         and inputs["pr"] == str(raw["pr_number"]) and inputs["source"] == raw["head_sha"]
         and inputs["runner"] == "windows" and object_json(inputs["tests"]) == [NODE],
         "foreign workflow dispatch inputs")
    need(git(root, "rev-list", "--parents", "-n", "1", "HEAD").split() == [raw["head_sha"], BASE],
         "candidate must have one exact approved base parent")
    need(git(root, "diff", "--name-status", "--no-renames", BASE, "HEAD").splitlines() == ["A\t" + FILE],
         "candidate changes more than the review-only file")
    pinned = []
    for row in git(root, "ls-tree", "-rz", "HEAD", "--", *BLOBS).split("\0"):
        if row:
            key, path = row.split("\t", 1)
            mode, kind, sha = key.split()
            need(mode == "100644" and kind == "blob", "nonordinary pinned Git source")
            pinned.append((path, sha))
    need(len(pinned) == len(BLOBS) and dict(pinned) == BLOBS, "pinned source/authority drift")
    need(sum(local_entry(root / path) for path in AUDIO_INPUTS) + len(TU.encode()) <= 256*1024,
         "repository compiler input limit")
    return event


def tooling(temp, head):
    from ci.native_budget import host_sample
    available = host_sample().ram_available_bytes
    free = shutil.disk_usage(temp).free
    need(available is not None and available >= 2*1024*MIB and free >= 128*MIB,
         "insufficient observed RAM or scratch")
    provenance = object_json(read_small(temp / "nw01-bootstrap-provenance.json", 256*1024).decode())
    need(provenance.get("schema_version") == "1" and provenance.get("source_commit") == head,
         "foreign bootstrap provenance")
    vc = Path(os.environ["VCToolsInstallDir"]).resolve(strict=True)
    sdk = Path(os.environ["WindowsSdkDir"]).resolve(strict=True)
    sdk_version = "10.0.26100.0"
    need(all(os.environ[key].rstrip("\\/") == sdk_version for key in ("WindowsSDKVersion", "UCRTVersion"))
         and Path(os.environ["UniversalCRTSdkDir"]).resolve(strict=True) == sdk, "SDK identity mismatch")
    home = vc / "bin" / "Hostx64" / "x64"
    actual = {n: home/n for n in ("cl.exe", "link.exe")}
    for name, path in actual.items():
        found = shutil.which(name)
        need(found and Path(found).resolve(strict=True) == path, "unexpected activated " + name)
    record = provenance["tools"]["MSVC/Windows SDK"]
    need(all(Path(record[k]).resolve(strict=True) == actual[n] for k, n in
             (("executable", "cl.exe"), ("linker_executable", "link.exe"))), "bootstrap tool identity mismatch")
    rc = shutil.which("rc.exe")
    actual["rc.exe"] = sdk / "bin" / sdk_version / "x64" / "rc.exe"
    need(rc and Path(rc).resolve(strict=True) == actual["rc.exe"], "activated SDK executable mismatch")
    paths = tuple(Path(part.strip().strip('"')) for part in os.environ["INCLUDE"].split(";") if part.strip())
    for name, home_dir in {
        "yvals_core.h": vc/"include", "vcruntime.h": vc/"include",
        "corecrt.h": sdk/"Include"/sdk_version/"ucrt", "sdkddkver.h": sdk/"Include"/sdk_version/"shared",
        "windows.h": sdk/"Include"/sdk_version/"um",
    }.items():
        matched = next((path/name for path in paths if (path/name).is_file()), None)
        actual[name] = home_dir/name
        need(matched and matched.resolve(strict=True) == actual[name], "foreign first include " + name)
    hashes = {key: tool_hash(path) for key, path in actual.items()}
    return actual, hashes, {"available_ram": available, "free_scratch": free}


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
            codes = " ".join(code[1:])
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
             for z, a in dims.values()), "invalid measured layout")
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


def admission_reachability(data):
    source = data.decode("utf-8-sig")
    for name in (r"\bbool\s+DecodeSong\s*\(", r"\bbool\s+ValidateSong\s*\(",
                 r"\bPcmStream::Start\s*\(", r"\bReadNwasV4\s*\(",
                 r"\bif\s*\(\s*version\s*==\s*4u\s*\)",
                 r"\bversion\s*!=\s*2u", r"\bversion\s*==\s*3u"):
        need(re.search(name, source), "missing stock admission marker")
    need(not re.search(r"r4_layout_read_compile_only|LeasePlanReceipt|ReadNwasV5|NWAS5",
                       source, re.IGNORECASE), "detached authority marker reached ordinary source")


def owned_arm(owner, family, envelope, parent, name, flags, outputs, inputs):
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

    diag = {key: hashlib.sha256() for key in ("stdout", "stderr")}
    start = time.monotonic()
    result = owner.call("r4/" + name, family, [str(inputs["cl.exe"]), *flags],
                        cwd=work, env=env, phase="build", timeout=45,
                        emit=lambda x: bounded_pipe("stdout", x),
                        emit_stderr=lambda x: bounded_pipe("stderr", x))
    need(result.safe_to_release and result.returncode == 0, "compiler retirement not confirmed")
    footprint = diag_size
    for entry in work.iterdir():
        if entry == temp:
            # This precise operation does not retain compiler temporary files.
            local_entry(temp, True)
            need(not any(temp.iterdir()), "unexpected retained compiler temporary files")
        else:
            need(entry.name in (set(outputs) | ({"layout.cpp"} if name == "neutral" else set())),
                 "unapproved compiler output")
            footprint += local_entry(entry)
    need(footprint <= 20*MIB, "private output footprint exceeded")
    data = {f: read_small(work/f, CAPS[f]) for f in outputs}
    need(all(data.values()), "empty proof output")
    payload = {"output": {f: {"sha256": digest(data[f]), "bytes": len(data[f])} for f in outputs},
               "diagnostic_sha256": {k: x.hexdigest() for k, x in diag.items()},
               "diagnostic_bytes": diag_size, "retired_bytes": footprint, "retired": True,
               "elapsed_s": round(time.monotonic()-start, 3)}
    if name == "neutral":
        payload["abi"] = layout(data["layout.asm"], data["layout.obj"])
    else:
        admission_reachability(data[outputs[0]])
        payload["ordinary_admission_markers"] = True
    # Do not reuse or scrub an unretired owner. Any failure exits without starting
    # another arm; runner disposal handles unconfirmed scratch, never the PR.
    shutil.rmtree(work)
    need(not work.exists() and time.monotonic() < owner.work_end, "cleanup failed or exceeded deadline")
    return payload


def proof(root, event):
    from ci import runner_budget
    started = os.environ.get("NW_CI_FOCUSED_STARTED_MS", "")
    need(re.fullmatch(r"[0-9]{13}", started), "missing workflow start identity")
    elapsed = time.time() - int(started)/1000
    need(0 <= elapsed < 1125, "stock job has no safe proof window remaining")
    owner = runner_budget.OwnedBuilds(165, 45, 45, 15, hard_end=time.monotonic()+1140-elapsed)
    family = owner.family()
    temp = Path(os.environ["RUNNER_TEMP"])
    local_entry(temp, True)
    need(temp.is_absolute() and temp.resolve(strict=True) == temp, "foreign runner scratch")
    inputs, hashes, capacity = tooling(temp, event["head_sha"])
    verify_refs(root, event["head_sha"])
    scratch = Path(tempfile.mkdtemp(prefix="nw42-r4-", dir=temp))
    local_entry(scratch, True)
    envelope = runner_budget.child_environment(1)
    src = str(root/"src"/"audio"/"procedural_audio.cpp")
    include = "/I" + str(root/"src")
    args = (
        ("neutral", (*COMMON, *RELEASE, include, "/GL-", "/c", "/FAu", "/Falayout.asm",
                     "/Folayout.obj", "layout.cpp"), ("layout.obj", "layout.asm")),
        ("ordinary", (*COMMON, *RELEASE, include, "/P", "/Fiordinary.i", src), ("ordinary.i",)),
        ("studio", (*COMMON, *STUDIO, include, "/I"+str(root/"src"/"player"),
                    "/I"+str(root/"src"/"package"), "/P", "/Fistudio.i", src), ("studio.i",)),
    )
    results = {}
    for name, flags, outputs in args:
        need(time.monotonic() < owner.work_end and not list(scratch.iterdir()), "unclean next arm")
        results[name] = owned_arm(owner, family, envelope, scratch, name, flags, outputs, inputs)
    verify_refs(root, event["head_sha"])
    need({name: tool_hash(path) for name, path in inputs.items()} == hashes, "activated tool inputs moved")
    scratch.rmdir()
    need(time.monotonic() < owner.work_end, "proof deadline exceeded")
    report = {
        "claim": "compile/preprocess observation only; no LTCG/link/runtime/physical result",
        "selector": NODE, "attempt": event, "fixture_sha256_metadata_only": FIXTURE,
        "tu_sha256": digest(TU.encode()), "tool_sha256": hashes,
        "activated": {"msvc": "19.44.35230", "link_banner_only": "14.44.35230.0", "sdk": "10.0.26100.0"},
        "source_blobs": BLOBS, "capacity_observation": capacity, "results": results,
        "argv_without_host_paths": {name: [x.replace(str(root), "<source>") for x in flags]
                                    for name, flags, _ in args},
    }
    line = json.dumps(report, sort_keys=True, separators=(",", ":"))
    need(len(line.encode()) + len("R4_ABI_OBSERVATION=") <= 64*1024, "summary too large")
    print("R4_ABI_OBSERVATION=" + line, flush=True)


def test_nwas5_r4_windows_compile_only():
    # Importing/collecting this file does not locate or start a compiler.
    root = Path(__file__).resolve().parents[2]
    # Reject local/wrong dispatch before adding repo tools to the import path.
    environment_gate(os.environ, sys.platform)
    sys.path.insert(0, str(root/"tools"))
    try:
        admit(os.environ, sys.platform, lambda raw: pinned_checkout(root, raw),
              lambda event: proof(root, event))
    finally:
        sys.path.remove(str(root/"tools"))
