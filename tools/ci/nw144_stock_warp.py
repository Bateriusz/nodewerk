"""Bounded stock-v1 WARP feasibility with same-attempt reader reuse, not Stage 2."""
from __future__ import annotations

from contextlib import ExitStack
import hashlib
import ntpath
import json
import os
from pathlib import Path
import queue
import re
import struct
import sys
import subprocess as sp
import threading
import time
import zipfile

ROLE = "nw144.stock-v1-warp-feasibility.v1"
PREFIX = "NW144_STOCK_R6_PROBE="
VERSION = 4
FIXTURE = "chromatic-transit"
WIDTH, HEIGHT = 1920, 1080
PIXELS = WIDTH * HEIGHT
FRAME_BYTES = 16 * PIXELS
TICKS = (0, 1200)
TOTAL_BYTES = len(TICKS) * FRAME_BYTES
MAX_RECEIPT_BYTES = 12288
MAX_EVENT = 16384
MAX_LOG_INSPECT_BYTES = 32 * 1024 * 1024
EXE_LIMIT = 4 * 1024 * 1024
WIN_PACKAGE_SHA = "50e227461efb88c402f9d897b68f27451d9aa3b8f92d4b69bcd422b5f3d4f6c6"
ADAPTER_KEYS = {"high", "low", "vendor", "device", "subsystem", "revision", "software"}
STAGES = {
    "input": {"archive", "not_exact_v1"},
    "environment": {"powershell_51_required", "timeout"},
    "selection": {"enum", "not_canonical_warp", "not_stock_visible", "selected_luid",
                  "queried_identity", "protocol", "timeout"},
    "startup": {"timeout", "process", "protocol", "stock_dxgi_enumeration_failed",
                "stock_no_fl12_device", "stock_init_ambiguous"},
    "frame": {"timeout", "process", "protocol", "identity", "fence", "device_removed", "readback", "rgba"},
    "retire": {"timeout", "process", "protocol", "fence", "identity"},
    "collector": {"unavailable"},
}
PINNED_DXC = "a0ea17e77bca8eaf8d5da7758c9821db478c066d5ebcc6cdc5ca20f838200b5a"
ROOT_CONFIG = {"CMAKE_GENERATOR":"Ninja","CMAKE_BUILD_TYPE":"MinSizeRel",
               "NW_ACTIVE_TOOLCHAIN_ID":"msvc-ltcg","NW_BUILD_PROFILE":"release",
               "NW_ENABLE_DLSS":"OFF","NW07_CAPTURE_CONTROLS":"OFF","NW_BUILD_AUDIO":"ON",
               "NW_ENFORCE_PINNED_TOOLCHAIN":"ON","NW_USE_INBOX_UCRT":"ON"}
OPERATION = {"startup": 15, "frame": 15, "retire": 8}
SOURCE_LINE = re.compile(rb"^([0-9]{4}-[0-9]{2}-[0-9]{2}T[^ ]{5,32}Z) ")
LUID_LINE = re.compile(rb"NODEWERK_SELECTED_ADAPTER_LUID=([0-9A-Fa-f]{8}:[0-9A-Fa-f]{8})\r?\n?\Z")


# Every field/check combination that can cross the official log boundary is
# generated from these exact closed sets, never host values/exceptions.
STAGES.update({
    **{"toolchain/"+phase+"/file":{"missing","not_regular","size","encoding"}
       for phase in ("runtime-cache","runtime-generated")},
    **{"toolchain/runtime-cache/"+k:{"duplicate","syntax",*v} for k,v in {
        "version":("mismatch",),"config":("mismatch",),"home":("mismatch",),
        "directory":("mismatch",),"toolchain":("mismatch",),"compiler":(),
        "linker":(),"ninja":(),"dxc":("conflict",),"override":("conflict",),
    }.items()},
    **{"toolchain/runtime-generated/"+k:{"duplicate","syntax",*v} for k,v in {
        "compiler":(),"linker":(),"observed-linker":(),
        "compiler-id":("mismatch",),"compiler-arg":("conflict",),
    }.items()},
    **{"toolchain/absolute/"+k:{"missing","relative","canonical","digest","not_regular",
                                *(() if k=="toolchain" else ("basename",))}
       for k in ("ninja","dxc")},
    "toolchain/recipe":{"source","path","not_regular","literal"},
    "toolchain/absolute/sdk":{"mismatch"},
    "toolchain/absolute/environment":{"mismatch"},
})
STAGES.update({
    "reader":{"archive","identity","ordinary_binding","source_closure","joint_verification","pe_hash"},
    "selector":{"compile","link","exit","retire"},
    "containment":{"setup","assignment","preflight","terminate","retire","cleanup"},
})

# These causes describe an originated row, not a guessed alias mechanism.
IMAGE_CHECKS={"missing","shape","scope","reparse","not_regular","unavailable",
              "path","identity","digest","close","volume","ntfs"}
STAGES.update({
    **{"toolchain/image/"+origin:set(IMAGE_CHECKS) for origin in (
        "generated-compiler","cache-compiler","linker-anchor","generated-linker",
        "cache-linker","observed-linker")},
    **{"preflight/image/"+origin:set(IMAGE_CHECKS) for origin in ("loaded-python","runner-python")},
    **{"launch/image/"+origin:set(IMAGE_CHECKS) for origin in ("powershell","selector","reader")},
    "namespace":{"setup","delete_share","write_share","release"},
    "launch":{"create"},
})


class Failure(Exception):
    def __init__(self, stage, code):
        if code not in STAGES.get(stage, ()):
            raise ValueError("unregistered proof disposition")
        super().__init__(f"{stage}/{code}")
        self.stage, self.code = stage, code


def need(ok, stage, code):
    if not ok:
        raise Failure(stage, code)


def exact_keys(obj, names):
    return type(obj) is dict and obj.keys() == names


def uint(value, maxval=(1 << 32) - 1):
    return type(value) is int and 0 <= value <= maxval


def bounded_json(raw, limit):
    def pairs(items):
        out = {}
        for k, v in items:
            if k in out:
                raise ValueError("duplicate JSON field")
            out[k] = v
        return out

    def reject(s):
        raise ValueError("JSON non-finite numeric token")

    if type(raw) is not bytes or not 0 < len(raw) <= limit:
        raise ValueError("bounded JSON bytes expected")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=reject)


def wire(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def valid_sha(v):
    return type(v) is str and re.fullmatch(r"[a-f0-9]{64}", v) is not None


def file_sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def stock_archive(path):
    # Caller owns prior ordinary route verification and exact attempt/artifact lookup.
    from film_pe import embedded_package
    import nwp_package as nwp
    try:
        with zipfile.ZipFile(path) as z:
            name = FIXTURE + ".exe"
            files = [i for i in z.infolist() if i.filename == name]
            need(len(files) == 1 and 0 < files[0].file_size <= EXE_LIMIT
                 and files[0].compress_type == zipfile.ZIP_STORED
                 and not files[0].flag_bits & 1 and not files[0].is_dir()
                 and (files[0].external_attr >> 16) & 0o170000 in (0, 0o100000),
                 "input", "archive")
            image = z.read(files[0])
        raw = embedded_package(image)
        need(sha(raw) == WIN_PACKAGE_SHA, "input", "not_exact_v1")
        p = nwp.decode_package(raw, allow_dev=False)
        tables = [t for t in p.parameters if t.type == "film_scene_v1"]
        cues = [tuple(o.value for o in cmd.operands) for cmd in p.frame if cmd.opcode == "frame.select_cue"]
        need(len(tables) == 1 and tables[0].parameter_id == 16 and len(tables[0].value) == 1820
             and tables[0].value[:8] == b"NFS1\x01\x00\x00\x00"
             and cues == [(0, 12000, 0)] and not p.history
             and nwp._film_overlay_clock(next((t.value for t in p.parameters if
                                                 t.type=="film_overlay_v1"), b"")) == (12000, 12000, WIDTH, HEIGHT),
             "input", "not_exact_v1")
        return raw, {"sample_zip": file_sha(path), "sample_exe": sha(image),
                     "package": sha(raw), "package_bytes": len(raw), "scene_version": 1}
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as e:
        if isinstance(e, Failure):
            raise
        raise Failure("input", "archive") from e


def parse_adapter(data):
    need(exact_keys(data, ADAPTER_KEYS)
         and all(uint(data[k]) for k in ADAPTER_KEYS - {"software"})
         and data["software"] is True and bool(data["high"] or data["low"]),
         "selection", "not_canonical_warp")
    return data


def enumeration(obj):
    need(exact_keys(obj, {"schema", "warp", "matches", "enumerated"})
         and type(obj["schema"]) is int and obj["schema"] == 1
         and uint(obj["enumerated"], 256) and 1 <= obj["enumerated"], "selection", "enum")
    warp = parse_adapter(obj["warp"])
    need(type(obj["matches"]) is list and len(obj["matches"]) == 1,
         "selection", "not_stock_visible")
    need(parse_adapter(obj["matches"][0]) == warp, "selection", "not_stock_visible")
    return warp


def luid(adapter):
    return f"{adapter['high']:08X}:{adapter['low']:08X}"


def identity_fields(x, warp, package, stage):
    high = x.get("adapter_luid_high")
    requested = x.get("adapter_identity_queried") is True
    payload = (x.get("package_sha256") == package and requested
               and x.get("adapter_is_software") is True and type(high) is int
               and -(1 << 31) <= high <= (1 << 31) - 1
               and (high & ((1 << 32)-1)) == warp["high"])
    for k in ("vendor", "device", "subsystem", "low"):
        key = "adapter_luid_low" if k == "low" else "adapter_" + k + "_id"
        payload = payload and uint(x.get(key)) and x[key] == warp[k]
    driver = x.get("driver_version")
    build = x.get("windows_build_number")
    payload = payload and uint(build) and build > 0 and type(driver) is str \
              and (driver == "" or re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6}){3}", driver) is not None)
    need(payload, stage, "queried_identity" if stage == "selection" else "identity")
    return {"high": warp["high"], "low": warp["low"], "vendor": warp["vendor"],
            "device": warp["device"], "subsystem": warp["subsystem"], "software": True,
            "queried": True, "driver": driver, "windows_build": build, "package": package}


def scan_frame(path, *, pixels=PIXELS):
    # Whole-buffer validation and hashing, one finite bounded raw read at a time.
    nbytes = 16 * pixels
    need(path.is_file() and not path.is_symlink() and path.stat().st_size == nbytes,
         "frame", "readback")
    scan = hashlib.sha256()
    words = struct.Struct("<IIII")
    left = pixels
    with path.open("rb") as stream:
        while left:
            n = min(left, 65536)
            b = stream.read(n * words.size)
            need(len(b) == n * words.size, "frame", "readback")
            scan.update(b)
            for r, g, bl, a in words.iter_unpack(b):
                need(a == 0x3f800000 and all((v & 0x7f800000) != 0x7f800000 for v in (r,g,bl)),
                     "frame", "rgba")
            left -= n
        need(not stream.read(1), "frame", "readback")
    return {"bytes": nbytes, "finite_opaque_pixels": pixels, "sha256": scan.hexdigest()}


class PipeReader:
    """Bound each subprocess stream independently; unknown stdout is not ignored."""
    def __init__(self, pipe, maxline):
        self.q = queue.Queue(maxsize=24)
        self.pipe, self.maxline = pipe, maxline
        self.cancelled = threading.Event()
        self.worker = threading.Thread(target=self._pump, daemon=True)
        self.worker.start()

    def cancel(self):
        # A saturated queue cannot retain this reader after cancellation.
        # A synchronous kernel read is unblocked by retiring the writer Job,
        # not by trying to close a Python stream from the calling thread.
        self.cancelled.set()

    def _post(self, value):
        while not self.cancelled.is_set():
            try:
                self.q.put(value, timeout=.01)
                return True
            except queue.Full:
                continue
        return False

    def _pump(self):
        try:
            while not self.cancelled.is_set():
                blob = self.pipe.readline(self.maxline + 1)
                if len(blob) > self.maxline:
                    self._post(None)
                    return
                if not self._post(blob) or not blob:
                    return
        except (OSError,ValueError):
            self._post(None)

    def line(self, stage, wait):
        try:
            return self.q.get(timeout=max(.001, wait))
        except queue.Empty as e:
            raise Failure(stage, "timeout") from e


def event(stdout, stage, until):
    b = stdout.line(stage, until - time.monotonic())
    need(bool(b), stage, "protocol")
    try:
        item = bounded_json(b, MAX_EVENT)
    except (ValueError, RecursionError, UnicodeError) as e:
        raise Failure(stage, "protocol") from e
    need(type(item) is dict, stage, "protocol")
    return item


# The pinned preview formats stock PackagePlayer diagnostics as
# "code: required_value (message)". Both adapter branches return exit 21.
# Keep the raw stderr private, and never infer why no FL12_0 device was made.
STOCK_EXIT21_DIAGNOSTICS = {
    b"adapter_enumeration_failed: enumerated (DXGI adapter enumeration failed)":
        "stock_dxgi_enumeration_failed",
    b"no_d3d12_adapter: D3D_FEATURE_LEVEL_12_0 (no hardware adapter supports D3D_FEATURE_LEVEL_12_0)":
        "stock_no_fl12_device",
}


def stock_exit21(proc, stdout, stderr, until):
    stage = "startup"
    need(proc.wait(timeout=max(.001, until-time.monotonic())) == 21,
         stage, "protocol")
    need(stdout.line(stage, until-time.monotonic()) == b"", stage, "protocol")
    line = stderr.line(stage, until-time.monotonic())
    if line not in (b"", None) and stderr.line(stage, until-time.monotonic()) == b"":
        for literal, reason in STOCK_EXIT21_DIAGNOSTICS.items():
            if line in (literal + b"\n", literal + b"\r\n"):
                raise Failure(stage, reason)
    raise Failure(stage, "stock_init_ambiguous")


def session(reader, package, directory, warp, *, custody, env, application, ticks=TICKS):
    need(ticks == TICKS, "frame", "protocol")
    binary_sha, pkg_sha = file_sha(reader), file_sha(package)
    need(pkg_sha == WIN_PACKAGE_SHA, "input", "not_exact_v1")
    env = {**env,"NODEWERK_ADAPTER_LUID":luid(warp)}
    frames = directory/"frames"
    frames.mkdir()
    stats = directory/"stats.json"
    begin = time.monotonic()
    stage = "startup"
    proc=out=err=None
    try:
        proc = custody.spawn([reader,"--package",str(package),"--session","--allow-software-adapter",
                              "--width",str(WIDTH),"--height",str(HEIGHT),
                              "--capture-dir",str(frames),"--stats-json",str(stats)],
                             directory,env,capture=True,application=application)
        out=PipeReader(proc.stdout,MAX_EVENT)
        err=PipeReader(proc.stderr,MAX_EVENT)

        def send(s):
            proc.stdin.write(s.encode("ascii") + b"\n")
            proc.stdin.flush()

        until = begin + OPERATION[stage]
        init = event(out, stage, until)
        if init.get("event") == "init-failed":
            need(exact_keys(init, {"event","exit_code"}) and type(init["exit_code"]) is int,
                 stage, "protocol")
            if init["exit_code"] == 21:
                stock_exit21(proc, out, err, until)
        need(init.get("event") == "ready", stage, "process")
        stage = "selection"
        mark = err.line("startup", begin + OPERATION["startup"] - time.monotonic())
        observed = LUID_LINE.fullmatch(mark or b"")
        need(observed is not None and observed[1].decode().upper() == luid(warp), stage, "selected_luid")
        selected = identity_fields(init, warp, pkg_sha, stage)
        startup = round((time.monotonic() - begin)*1000)
        rows = []
        stage = "frame"
        for index,tick in enumerate(ticks,1):
            need(not any(frames.iterdir()) and not stats.exists(), stage, "readback")
            started = time.monotonic()
            send(f"render {tick}")
            arm = event(out, stage, started + OPERATION[stage])
            if arm.get("event") == "render-failed":
                if arm.get("device_removed") is True or arm.get("exit_code") == 51:
                    raise Failure(stage,"device_removed")
                if arm.get("exit_code") == 50:
                    raise Failure(stage,"fence")
                raise Failure(stage,"process")
            if arm.get("event") == "rendered" and arm.get("capture") is False:
                raise Failure(stage,"readback")
            need(arm.get("event") == "rendered" and arm.get("ok") is True
                 and arm.get("capture") is True and arm.get("stats") is True
                 and type(arm.get("tick")) is int and arm["tick"] == tick
                 and type(arm.get("exit_code")) is int and arm["exit_code"] == 0, stage, "process")
            need(stats.is_file() and not stats.is_symlink() and 0 < stats.stat().st_size <= MAX_EVENT,
                 stage, "protocol")
            data = bounded_json(stats.read_bytes(), MAX_EVENT)
            need(type(data) is dict and identity_fields(data, warp, pkg_sha, stage) == selected,
                 stage, "identity")
            need(all(type(data.get(k)) is int and data[k] == v for k,v in
                     {"width": WIDTH, "height": HEIGHT, "session_renders": index, "frames_rendered": index}.items())
                 and data.get("fence_retired") is True, stage, "fence")
            frame = frames/f"tick_{tick}.rgba32f"
            need(set(frames.iterdir()) == {frame}, stage, "readback")
            scan = scan_frame(frame, pixels=WIDTH*HEIGHT)
            frame.unlink()
            stats.unlink()
            elapsed = round((time.monotonic() - started)*1000)
            need(elapsed <= 1000*OPERATION[stage], stage, "timeout")
            rows.append({"tick": tick, "index": index, "fence_retired": True,
                         "elapsed_ms": elapsed, **scan})
        stage = "retire"
        started = time.monotonic()
        send("quit")
        quit_ack = event(out, stage, started + OPERATION[stage])
        need(exact_keys(quit_ack, {"event","ok","fence_retired","session_renders"})
             and quit_ack["event"] == "shutdown" and quit_ack["ok"] is True
             and quit_ack["fence_retired"] is True
             and type(quit_ack["session_renders"]) is int and quit_ack["session_renders"] == len(ticks),
             stage, "fence")
        until = started + OPERATION[stage]
        need(proc.wait(timeout=max(.001,until-time.monotonic())) == 0, stage, "process")
        need(out.line(stage, until-time.monotonic()) == b""
             and err.line(stage, until-time.monotonic()) == b"", stage, "protocol")
        need(file_sha(reader) == binary_sha and file_sha(package) == pkg_sha, stage, "identity")
        retire_ms = round((time.monotonic() - started)*1000)
        need(retire_ms <= 1000*OPERATION[stage], stage, "timeout")
        return {"requested_luid": luid(warp), "selected_luid": observed[1].decode().upper(),
                "selected": selected, "preview_sha": binary_sha, "startup_ms": startup,
                "reads": rows, "read_bytes": TOTAL_BYTES,
                "retirement": {"fence_retired": True, "exit": 0, "frames": len(ticks),
                               "elapsed_ms": retire_ms}}
    except sp.TimeoutExpired as e:
        raise Failure(stage, "timeout") from e
    except (OSError, ValueError, UnicodeError, RecursionError) as e:
        raise Failure(stage, "protocol" if isinstance(e, (ValueError, UnicodeError, RecursionError))
                      else ("queried_identity" if stage == "selection" else "process")) from e
    finally:
        if proc is not None:
            proc.finish(force=sys.exc_info()[0] is not None,readers=(out,err))

IDENT_KEYS = {"source", "source_tree", "qualified_merge", "qualified_tree",
              "effective_base", "event_base", "plan", "run", "attempt"}
BUILD_TOOLS = {
    "NW_DXC_EXECUTABLE": PINNED_DXC,
    "CMAKE_CXX_COMPILER": "fd1eb3b6314b2b1baf0664fc916b5c9c078fb3f1e97ca39daefafab14e25baa0",
    "CMAKE_LINKER": "ab1eed2aaef50c6e53c05d41a83d8815245d1bbe2a3af4a59b8cb8083a99b69c",
    "CMAKE_MAKE_PROGRAM": "68865c3276d449d746cea5065fdec2baf755d7813e161ab04205b0907b2629b8",
}
SELECTED_KEYS = {"high","low","vendor","device","subsystem","software","queried",
                 "driver","windows_build","package"}


def project_identity(ident):
    out = {k: ident[k] for k in IDENT_KEYS}
    if not (all(type(v) is str and re.fullmatch(r"[a-f0-9]{40}",v)
                for k,v in out.items() if k not in ("plan","run","attempt"))
            and valid_sha(out["plan"]) and all(type(out[k]) is str and
            re.fullmatch(r"[1-9][0-9]{0,19}",out[k]) for k in ("run","attempt"))):
        raise ValueError("invalid stock probe run/attempt identity")
    return out


CMAKE_VERSION="3.30.2"
TOOLCHAIN_SOURCE="cmake/toolchains/msvc-x64.cmake"
# Unlike the separately sealed release-template CRLF tool signature, this
# source is read from the exact LF shipping SDK used by the ordinary preview.
RECIPE={"path":TOOLCHAIN_SOURCE,"mode":"100644","blob":"415c9c97880e8ad715c62822176ae4056f521547",
        "sha256":"943804d43707864a0a91dcab029196bfbb04664da9a83f6b5b24f8d01086a14a","bytes":310}
PROBE_PATHS=("tools/ci/release_sample_delivery.py","tools/ci/nw144_stock_warp.py",
             "tools/ci/nw144_stock_warp_adapter.cpp")
CMAKE_NAMES={"CMAKE_CXX_COMPILER":"compiler","CMAKE_LINKER":"linker",
             "CMAKE_CXX_COMPILER_LINKER":"observed-linker","CMAKE_CXX_COMPILER_ID":"compiler-id",
             "CMAKE_CXX_COMPILER_ARG1":"compiler-arg","CMAKE_MAKE_PROGRAM":"ninja",
             "NW_DXC_EXECUTABLE":"dxc","CMAKE_TOOLCHAIN_FILE":"toolchain"}
EXE_NAMES={"compiler":"cl.exe","linker":"link.exe","ninja":"ninja.exe","dxc":"dxc.exe"}
OVERRIDES=("CMAKE_CXX_COMPILER_LAUNCHER","CMAKE_CXX_LINKER_LAUNCHER",
           "CMAKE_RULE_LAUNCH_COMPILE","CMAKE_RULE_LAUNCH_LINK","CMAKE_CXX_COMPILER_ARG1")


def fault(phase,field,check):
    raise Failure("toolchain/"+phase+"/"+field,check)


def _reparse(path):
    stat=path.lstat()
    return path.is_symlink() or bool(getattr(stat,"st_file_attributes",0)&0x400)


def regular(path,limit,stage,reason):
    need(path.is_absolute() and path.is_file() and not _reparse(path) and
         path.resolve()==path and 0<path.stat().st_size<=limit,stage,reason)
    return path


def tool_text(p,limit,phase):
    try:
        if not p.is_file():
            fault(phase,"file","missing")
        if _reparse(p) or p.resolve()!=p:
            fault(phase,"file","not_regular")
        if not 0<p.stat().st_size<=limit:
            fault(phase,"file","size")
        return p.read_text(encoding="utf-8")
    except UnicodeError:
        fault(phase,"file","encoding")
    except OSError:
        fault(phase,"file","not_regular")


def _tool(s,key):
    field=CMAKE_NAMES[key]
    p=Path(s or "")
    if not s:
        fault("absolute",field,"missing")
    if not p.is_absolute():
        fault("absolute",field,"relative")
    if field in EXE_NAMES and p.name.lower()!=EXE_NAMES[field]:
        fault("absolute",field,"basename")
    try:
        if not p.is_file() or _reparse(p) or p.resolve()!=p:
            fault("absolute",field,"canonical")
        if file_sha(p)!=BUILD_TOOLS[key]:
            fault("absolute",field,"digest")
    except OSError:
        fault("absolute",field,"not_regular")
    return p



def _local_image_name(s,stage):
    # Literal input must be a local drive path, not UNC/device/ADS or a
    # path through a user-selected relative component. Permit separator and
    # case spelling variations, and let the OS establish actual identity.
    need(s is not None and s!="",stage,"missing")
    need(type(s) is str and len(s)<32768,stage,"shape")
    s=s.replace("/","\\")
    need(re.fullmatch(r"[A-Za-z]:\\[^\x00-\x1f<>:\"|?*]+",s) is not None,stage,"shape")
    tokens=s[3:].split("\\")
    need(len(tokens)<=48 and all(part not in ("",".","..") and not part.endswith(("."," "))
                                for part in tokens),
         stage,"shape")
    return s,tokens



_VOLUME_PATH=re.compile(r"^(\\\\\?\\Volume\{[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}\}\\)(.*)$")


def _volume_name(path,stage):
    m=_VOLUME_PATH.fullmatch(path) if type(path) is str else None
    need(m is not None,stage,"volume")
    root,relative=m.groups()
    if relative:
        _local_image_name("C:\\"+relative,stage)
    return root.lower(),relative


def _volume_parent(path,stage):
    root,relative=_volume_name(path,stage)
    return root,ntpath.dirname(relative)


def _kernel_path(opened,expected,stage):
    need(_volume_name(opened,stage)==_volume_name(expected,stage),stage,"path")


class ImageApi:
    """Open non-reparse ancestors and executables without write/delete sharing."""
    def __init__(self):
        import ctypes as c
        from ctypes import wintypes as w

        class FileId(c.Structure):
            _fields_=[("volume",c.c_uint64),("identifier",c.c_ubyte*16)]

        self.c,self.w,self.FileId=c,w,FileId
        self.invalid=c.c_void_p(-1).value
        dll=c.WinDLL("kernel32.dll",use_last_error=True)
        for name,result,params in (
            ("CreateFileW",w.HANDLE,(w.LPCWSTR,w.DWORD,w.DWORD,w.LPVOID,w.DWORD,w.DWORD,w.HANDLE)),
            ("CloseHandle",w.BOOL,(w.HANDLE,)),
            ("GetDriveTypeW",w.UINT,(w.LPCWSTR,)),
            ("GetFileType",w.DWORD,(w.HANDLE,)),
            ("GetModuleFileNameW",w.DWORD,(w.HMODULE,w.LPWSTR,w.DWORD)),
            ("GetSystemDirectoryW",w.UINT,(w.LPWSTR,w.UINT)),
            ("GetVolumeInformationByHandleW",w.BOOL,(w.HANDLE,w.LPWSTR,w.DWORD,w.LPVOID,w.LPVOID,
                                                       w.LPVOID,w.LPWSTR,w.DWORD)),
            ("GetFinalPathNameByHandleW",w.DWORD,(w.HANDLE,w.LPWSTR,w.DWORD,w.DWORD)),
            ("GetFileInformationByHandleEx",w.BOOL,(w.HANDLE,c.c_int,w.LPVOID,w.DWORD)),
            ("GetFileSizeEx",w.BOOL,(w.HANDLE,c.POINTER(c.c_longlong))),
            ("SetFilePointerEx",w.BOOL,(w.HANDLE,c.c_longlong,w.LPVOID,w.DWORD)),
            ("ReadFile",w.BOOL,(w.HANDLE,w.LPVOID,w.DWORD,c.POINTER(w.DWORD),w.LPVOID)),
        ):
            f=getattr(dll,name)
            f.restype,f.argtypes=result,params
            setattr(self,name,f)
        need(c.sizeof(FileId)==24,"containment","setup")

    def local(self,root):
        return self.GetDriveTypeW(root)==3  # DRIVE_FIXED; no share, device or substituted remote.

    def loaded(self):
        b=self.c.create_unicode_buffer(32768)
        n=self.GetModuleFileNameW(None,b,len(b))
        need(0<n<len(b),"preflight/image/loaded-python","unavailable")
        return b.value


    def system_directory(self):
        b=self.c.create_unicode_buffer(32768)
        n=self.GetSystemDirectoryW(b,len(b))
        need(0<n<len(b),"launch/image/powershell","unavailable")
        return Path(b.value)

    def verify_ntfs(self,h,stage):
        fs=self.c.create_unicode_buffer(64)
        need(self.GetVolumeInformationByHandleW(h,None,0,None,None,None,fs,len(fs))
             and fs.value=="NTFS",stage,"ntfs")

    def _open(self,path,access,share,directory):
        # OPEN_EXISTING; non-inheritable; inspect the opened final element.
        handle=self.CreateFileW(path,access,share,None,3,
                                0x02200000 if directory else 0x00200000,None)
        return (None,self.c.get_last_error()) if not handle or handle==self.invalid else (handle,0)

    def open(self,path,directory,stage):
        # FILE_LIST_DIRECTORY is the share-participating read bit. Attributes
        # alone (R5) do not impose delete/share exclusion.
        h,error=self._open(path,0x81 if directory else 0x80000000,1,directory)
        if h is None:
            raise Failure(stage,"missing" if error in (2,3) else "unavailable")
        return h

    def competing_directory_open(self,path,access):
        # Open-only, never change the directory or issue a write/delete command.
        return self._open(path,access,7,True)

    def close(self,h):
        return bool(self.CloseHandle(h))

    def attributes(self,h,stage):
        data=(self.w.DWORD*2)()  # FILE_ATTRIBUTE_TAG_INFO
        need(self.GetFileType(h)==1 and self.GetFileInformationByHandleEx(
             h,9,self.c.byref(data),self.c.sizeof(data)),stage,"not_regular")
        return data[0]


    def final(self,h,stage,*,volume=False):
        b=self.c.create_unicode_buffer(32768)
        n=self.GetFinalPathNameByHandleW(h,b,len(b),1 if volume else 0)
        need(0<n<len(b) and b.value.startswith("\\\\?\\"),stage,"volume" if volume else "path")
        if volume:
            _volume_name(b.value,stage)
            return b.value
        return b.value[4:]

    def identity(self,h,stage):
        x=self.FileId()
        need(self.GetFileInformationByHandleEx(h,18,self.c.byref(x),self.c.sizeof(x))
             and any(x.identifier),stage,"identity")  # FileIdInfo
        return x.volume,bytes(x.identifier)

    def equivalent(self,lhs,rhs):
        # GetFinalPathNameByHandle supplies normalized on-volume names.
        # Do not fold component case (Windows can host case-sensitive dirs).
        return lhs[0].upper()==rhs[0].upper() and lhs[1:]==rhs[1:]

    def digest(self,h,stage):
        c=self.c
        n=c.c_longlong()
        need(self.GetFileSizeEx(h,c.byref(n)) and 0<n.value<=64<<20
             and self.SetFilePointerEx(h,0,None,0),stage,"not_regular")
        b=c.create_string_buffer(65536)
        read=self.w.DWORD()
        digest=hashlib.sha256()
        total=0
        while total<n.value:
            want=min(n.value-total,len(b))
            need(self.ReadFile(h,b,want,c.byref(read),None) and 0<read.value<=want,stage,"unavailable")
            digest.update(b.raw[:read.value])
            total+=read.value
        end=c.c_longlong()
        need(self.GetFileSizeEx(h,c.byref(end)) and end.value==n.value,stage,"identity")
        return digest.hexdigest()


class ImageLease:
    # Called only by the exact hosted diagnostic. Tests inject OS-level facts
    # on portable hosts; they do not enable a Linux fallback in production.
    def __init__(self,owner,api=None):
        self.api=ImageApi() if api is None else api
        self.owner=owner
        self.stack=ExitStack()
        self.closed=True

    def __enter__(self):
        self.closed=False
        return self

    def __exit__(self,typ,value,tb):
        self.closed=True
        self.stack.close()

    def _close(self,h,stage):
        try:
            need(self.api.close(h),stage,"close")
        except Exception as e:
            self.owner.unsafe=True
            raise Failure(stage,"close") from e


    def _component(self,path,directory,stage):
        h=self.api.open(path,directory,stage)
        self.stack.callback(self._close,h,stage)
        attr=self.api.attributes(h,stage)
        need(not attr&0x400,stage,"reparse")
        need(bool(attr&0x10)==directory and not attr&0x40,stage,"not_regular")
        return h

    def _chain(self,raw,stage,*,directory=False):
        need(not self.closed,stage,"unavailable")
        spelling,parts=_local_image_name(raw,stage)
        drive=spelling[:3]
        need(self.api.local(drive),stage,"scope")
        h=self._component(drive,True,stage)
        self.api.verify_ntfs(h,stage)
        volume_path=self.api.final(h,stage,volume=True)
        volume_root,root_child=_volume_name(volume_path,stage)
        need(not root_child,stage,"volume")
        ident=self.api.identity(h,stage)
        lease=[(h,volume_path,ident,True)]
        # Only the first open uses a DOS drive root. Subsequent handle walks
        # and the actual application name start from the opened volume name.
        for i,part in enumerate(parts):
            is_directory=directory or i!=len(parts)-1
            old=volume_path
            h=self._component(ntpath.join(old,part),is_directory,stage)
            volume_path=self.api.final(h,stage,volume=True)
            need(_volume_parent(volume_path,stage)==_volume_name(old,stage),stage,"path")
            ident=self.api.identity(h,stage)
            need(ident[0]==lease[0][2][0] and _volume_name(volume_path,stage)[0]==volume_root,
                 stage,"volume")
            lease.append((h,volume_path,ident,is_directory))
        normal,_=_local_image_name(self.api.final(h,stage),stage)
        need(self.api.equivalent(drive,normal[:3]),stage,"scope")
        image=(h,normal,ident,stage,tuple(lease),volume_path)
        self._check_chain(image)
        return image

    def _check_chain(self,image):
        _,_,_,stage,chain,_=image
        need(not self.closed,stage,"unavailable")
        self.api.verify_ntfs(chain[0][0],stage)
        for h,name,identity,directory in chain:
            attrs=self.api.attributes(h,stage)
            need(not attrs&0x400,stage,"reparse")
            need(bool(attrs&0x10)==directory,stage,"not_regular")
            need(self.api.identity(h,stage)==identity,stage,"identity")
            _kernel_path(self.api.final(h,stage,volume=True),name,stage)

    def anchor(self,raw,stage,*,basename,pin=None):
        image=self._chain(raw,stage)
        path=image[1]
        need(ntpath.basename(path).lower()==basename,stage,"path")
        # A canonical application is separately acquired under held parent
        # identities. Alternate generated spelling is not executable authority.
        canonical=self._chain(path,stage)
        self._match(canonical,image)
        got=self.api.digest(canonical[0],stage)
        need(pin is None or got==pin,stage,"digest")
        return canonical,got

    def _match(self,opened,anchor):
        _,final,ident,stage,_,stable=opened
        need(self.api.equivalent(final,anchor[1]),stage,"path")
        _kernel_path(stable,anchor[5],stage)
        need(ident==anchor[2],stage,"identity")

    def same(self,raw,stage,anchor):
        self._match(self._chain(raw,stage),anchor)

    def recheck(self,anchor,digest):
        h,path,_,stage,_,stable=anchor
        self._check_chain(anchor)
        normalized,_=_local_image_name(self.api.final(h,stage),stage)
        need(self.api.equivalent(normalized,path),stage,"path")
        need(self.api.digest(h,stage)==digest,stage,"digest")
        return stable


NAMESPACE_FACTS={"directory_delete_refused":True,"directory_write_refused":True,
                 "opens_after_release":True,"known_suspended_application_retired":True}


def namespace_share_control(owner):
    directory=owner.directory/"namespace-control"
    directory.mkdir()
    with (directory/"ordinary-marker").open("xb") as f:
        f.write(b"owned nonempty control")
    stage="namespace"
    origin="preflight/image/loaded-python"
    checks=((0x10080,"delete_share"),(0x82,"write_share"))  # DELETE vs FILE_ADD_FILE, plus read attributes
    with ImageLease(owner) as lease:
        directory_image=lease._chain(str(directory),origin,directory=True)
        stable=directory_image[5]
        for access,code in checks:
            h,error=lease.api.competing_directory_open(stable,access)
            if h is not None:
                lease._close(h,origin)
            need(h is None and error==32,stage,code)
        lease._check_chain(directory_image)
    # Retain exact identity but no restricting directory lease here.
    # An ACL/permission refusal above cannot stand in for share exclusion.
    for access,_ in checks:
        h,error=lease.api.competing_directory_open(stable,access)
        need(h is not None and error==0,stage,"release")
        try:
            need(lease.api.identity(h,origin)==directory_image[2] and
                 not lease.api.attributes(h,origin)&0x400,stage,"release")
        finally:
            lease._close(h,origin)


def shipping_recipe(path,sdk,raw):
    path=Path(path or "")
    bound=sdk/TOOLCHAIN_SOURCE
    stage="toolchain/recipe"
    need(type(raw) is bytes and len(raw)==RECIPE["bytes"] and b"\r" not in raw
         and sha(raw)==RECIPE["sha256"],stage,"source")
    try:
        need(path.is_absolute() and path==bound and path.resolve(strict=True)==bound,stage,"path")
        need(path.is_file() and not _reparse(path) and
             all(not _reparse(parent) for parent in (bound.parent,bound.parent.parent,sdk)),
             stage,"not_regular")
        need(path.stat().st_size==len(raw) and path.read_bytes()==raw,stage,"literal")
    except OSError as e:
        raise Failure(stage,"not_regular") from e
    return bound


def selector_tools(runtime,sdk,dxc,lease,recipe):
    # The previously successful ordinary build is inspected read-only. This
    # authority never discovers or executes CMake or searches for executables.
    cache={}
    version=("CMAKE_CACHE_MAJOR_VERSION","CMAKE_CACHE_MINOR_VERSION","CMAKE_CACHE_PATCH_VERSION")
    bindings={"CMAKE_HOME_DIRECTORY":("home",sdk),"CMAKE_CACHEFILE_DIR":("directory",runtime),
              "CMAKE_TOOLCHAIN_FILE":("toolchain",sdk/TOOLCHAIN_SOURCE)}
    fields={**dict.fromkeys(version,"version"),**dict.fromkeys(ROOT_CONFIG,"config"),
            **{k:x[0] for k,x in bindings.items()},**dict.fromkeys(OVERRIDES,"override"),
            **{k:CMAKE_NAMES[k] for k in ("CMAKE_CXX_COMPILER","CMAKE_LINKER","CMAKE_MAKE_PROGRAM","NW_DXC_EXECUTABLE")}}
    for line in tool_text(runtime/"CMakeCache.txt",1<<20,"runtime-cache").splitlines():
        p=re.fullmatch(r"(\w+):\w+=(.*)",line)
        if p and p[1] in fields:
            if p[1] in cache:
                fault("runtime-cache",fields[p[1]],"duplicate")
            cache[p[1]]=p[2]
        elif not p and line.split(":",1)[0] in fields:
            fault("runtime-cache",fields[line.split(":",1)[0]],"syntax")
    if tuple(cache.get(k) for k in version)!=tuple(CMAKE_VERSION.split(".")):
        fault("runtime-cache","version","mismatch")
    if any(cache.get(k)!=v for k,v in ROOT_CONFIG.items()):
        fault("runtime-cache","config","mismatch")
    if any(cache.get(k) for k in OVERRIDES):
        fault("runtime-cache","override","conflict")
    for k,(field,target) in bindings.items():
        p=Path(cache.get(k,""))
        if not p.is_absolute() or p.resolve()!=target:
            fault("runtime-cache",field,"mismatch")
    gen={}
    keys=tuple(k for k in CMAKE_NAMES if k.startswith("CMAKE_CXX") or k=="CMAKE_LINKER")
    wanted="|".join(keys)
    generated=runtime/"CMakeFiles"/CMAKE_VERSION/"CMakeCXXCompiler.cmake"
    for line in tool_text(generated,1<<18,"runtime-generated").splitlines():
        m=re.match(rf"^\s*set\(\s*({wanted})(?=\s|\))",line,re.I)
        if m is None:
            continue
        key=m[1].upper()
        field=CMAKE_NAMES[key]
        val=re.fullmatch(rf'set\({key} "([^"\;$<>|&]*)"\)',line)
        if val is None:
            fault("runtime-generated",field,"syntax")
        if key in gen:
            fault("runtime-generated",field,"duplicate")
        gen[key]=val[1]
    if gen.get("CMAKE_CXX_COMPILER_ID")!="MSVC":
        fault("runtime-generated","compiler-id","mismatch")
    if gen.get("CMAKE_CXX_COMPILER_ARG1"):
        fault("runtime-generated","compiler-arg","conflict")
    cc,link="CMAKE_CXX_COMPILER","CMAKE_LINKER"
    cc_image,_=lease.anchor(gen.get(cc),"toolchain/image/generated-compiler",
                            basename="cl.exe",pin=BUILD_TOOLS[cc])
    if cc in cache:
        lease.same(cache[cc],"toolchain/image/cache-compiler",cc_image)
    cc_path=Path(cc_image[1])
    # Verify the SDK/install scope before granting linker authority. No linker
    # field can select or change the allowed directory or executable.
    selected={cc:cc_path}
    env=_win_env(lease.owner.directory,selected)
    anchor=str(cc_path.with_name("link.exe"))
    link_image,_=lease.anchor(anchor,"toolchain/image/linker-anchor",
                              basename="link.exe",pin=BUILD_TOOLS[link])
    need(lease.api.equivalent(str(Path(link_image[1]).parent),str(cc_path.parent)),
         "toolchain/image/linker-anchor","path")
    lease.same(gen.get(link),"toolchain/image/generated-linker",link_image)
    if link in cache:
        lease.same(cache[link],"toolchain/image/cache-linker",link_image)
    observed=gen.get("CMAKE_CXX_COMPILER_LINKER")
    if observed:  # Both unset and the CMake template's literal empty observation.
        lease.same(observed,"toolchain/image/observed-linker",link_image)
    selected[link]=Path(link_image[1])
    selected["CMAKE_TOOLCHAIN_FILE"]=shipping_recipe(cache.get("CMAKE_TOOLCHAIN_FILE"),sdk,recipe)
    for k in ("CMAKE_MAKE_PROGRAM","NW_DXC_EXECUTABLE"):
        selected[k]=_tool(cache.get(k),k)
    if dxc.resolve()!=selected["NW_DXC_EXECUTABLE"]:
        fault("runtime-cache","dxc","conflict")
    return selected,env,{cc:cc_image,link:link_image}


def _win_env(work, tools=None):
    if (os.name!="nt" or sys.implementation.name!="cpython" or struct.calcsize("P")!=8
            or not (3,12,4)<=sys.version_info[:3]<(3,13,0)):
        raise Failure("containment","setup")
    ambient={k.upper():v for k,v in os.environ.items()}
    system=Path(ambient.get("SYSTEMROOT",""))
    if not system.is_absolute() or not (system/"System32").is_dir():
        raise Failure("containment","setup")
    env={"SystemRoot":str(system),"WINDIR":str(system),"PATH":str(system/"System32"),
         "TEMP":str(work),"TMP":str(work)}
    if tools is not None:
        cc=tools["CMAKE_CXX_COMPILER"]
        sdk=Path(ambient.get("WINDOWSSDKDIR",""))
        actual=ambient.get("WINDOWSSDKVERSION","").rstrip("/"+chr(92))
        msvc=cc.parents[3]
        installed=Path(ambient.get("PROGRAMFILES(X86)",""))
        if not (installed.is_absolute() and sdk.is_absolute() and sdk.is_dir()
                and sdk.resolve()==(installed/"Windows Kits"/"10").resolve()
                and actual=="10.0.26100.0"
                and Path(ambient.get("VCTOOLSINSTALLDIR","")).resolve()==msvc
                and (msvc/"bin"/"Hostx64"/"x64").resolve()==cc.parent
                and Path(ambient.get("UNIVERSALCRTSDKDIR","")).resolve()==sdk.resolve()
                and ambient.get("UCRTVERSION")==actual):
            fault("absolute","sdk","mismatch")
        sdk=sdk.resolve()
        include=sdk/"Include"/actual
        lib=sdk/"Lib"/actual
        # The real developer environment also contains .NET/VS auxiliary paths.
        # This fixed native, non-/clr selector must not inherit those extensions.
        required={"INCLUDE":(msvc/"include",*(include/d for d in ("ucrt","um","shared","winrt","cppwinrt"))),
                  "LIB":(msvc/"lib"/"x64",lib/"ucrt"/"x64",lib/"um"/"x64")}
        for key,directories in required.items():
            inherited={Path(v).resolve() for v in ambient.get(key,"").split(os.pathsep) if v}
            if any(not p.is_dir() or p.resolve() not in inherited for p in directories):
                fault("absolute","environment","mismatch")
            env[key]=os.pathsep.join(str(p.resolve()) for p in directories)
        env["PATH"]=str(cc.parent)+os.pathsep+env["PATH"]
    return env


def _selector(custody,work,source,tools,env,hashes,lease,images):
    cc,link=(tools[k] for k in ("CMAKE_CXX_COMPILER","CMAKE_LINKER"))
    obj,exe=work/"warp-adapter.obj",work/"warp-enumerator.exe"
    def bind():
        need(source==work/Path(PROBE_PATHS[2]).name and Path(__file__)==work/Path(PROBE_PATHS[1]).name,
             "reader","source_closure")
        for p,k in ((source,PROBE_PATHS[2]),(Path(__file__),PROBE_PATHS[1])):
            regular(p,131072,"reader","source_closure")
            need(file_sha(p)==hashes[k],"reader","source_closure")
        for key in ("CMAKE_CXX_COMPILER","CMAKE_LINKER"):
            need(tools[key]==Path(images[key][1]),images[key][3],"path")
            lease.recheck(images[key],BUILD_TOOLS[key])
    bind()
    run_tool(custody,[cc,"/nologo","/std:c++20","/W4","/WX","/EHsc","/MT","/c","/Fo"+str(obj),source],
             work,env,"selector","compile",20,
             application=lambda:lease.recheck(images["CMAKE_CXX_COMPILER"],BUILD_TOOLS["CMAKE_CXX_COMPILER"]))
    bind()
    run_tool(custody,[link,"/NOLOGO","/INCREMENTAL:NO","/MACHINE:X64","/OUT:"+str(exe),obj,"dxgi.lib"],
             work,env,"selector","link",15,
             application=lambda:lease.recheck(images["CMAKE_LINKER"],BUILD_TOOLS["CMAKE_LINKER"]))
    bind()
    regular(exe,EXE_LIMIT,"selector","link")
    return exe


PREFLIGHT_FACTS={"assignment_guard":True,"root_exit_not_retirement":True,
                 "held_no_delete_share":True,"forced_active_zero":True,"normal_active_zero":True}
DRAIN_SECONDS=5.
STREAM_CLOSE_SECONDS=1.


class WinApi:
    """Pinned CPython 3.12 CreateProcessW bridge retains the primary thread."""
    def __init__(self):
        import _winapi as win
        import ctypes as c
        from ctypes import wintypes as w
        import msvcrt
        self.win,self.c,self.msvcrt=win,c,msvcrt

        class Basic(c.Structure):
            _fields_=[("process_time",c.c_longlong),("job_time",c.c_longlong),
                      ("flags",w.DWORD),("min_ws",c.c_size_t),("max_ws",c.c_size_t),
                      ("limit",w.DWORD),("affinity",c.c_size_t),("priority",w.DWORD),
                      ("scheduling",w.DWORD)]

        class Extended(c.Structure):
            _fields_=[("basic",Basic),("io",c.c_ulonglong*6),
                      ("process_memory",c.c_size_t),("job_memory",c.c_size_t),
                      ("peak_process",c.c_size_t),("peak_job",c.c_size_t)]

        class Accounting(c.Structure):
            _fields_=[("cpu",c.c_longlong*4),("faults",w.DWORD),("total",w.DWORD),
                      ("active",w.DWORD),("terminated",w.DWORD)]

        self.ext,self.account,self.bool=Extended,Accounting,w.BOOL
        dll=c.WinDLL("kernel32.dll",use_last_error=True)
        for name,typ,args in (
            ("CreateJobObjectW",w.HANDLE,(w.LPVOID,w.LPCWSTR)),
            ("SetInformationJobObject",w.BOOL,(w.HANDLE,c.c_int,w.LPVOID,w.DWORD)),
            ("AssignProcessToJobObject",w.BOOL,(w.HANDLE,w.HANDLE)),
            ("IsProcessInJob",w.BOOL,(w.HANDLE,w.HANDLE,c.POINTER(w.BOOL))),
            ("QueryInformationJobObject",w.BOOL,(w.HANDLE,c.c_int,w.LPVOID,w.DWORD,c.POINTER(w.DWORD))),
            ("TerminateJobObject",w.BOOL,(w.HANDLE,w.UINT)),
            ("ResumeThread",w.DWORD,(w.HANDLE,)),
        ):
            f=getattr(dll,name)
            f.restype,f.argtypes=typ,args
            setattr(self,name,f)
        need(c.sizeof(Extended)==144 and c.sizeof(Accounting)==48,"containment","setup")

    def new_job(self):
        handle=self.CreateJobObjectW(None,None)
        need(bool(handle),"containment","setup")
        limits=self.ext()
        limits.basic.flags=0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE; no breakaway.
        try:
            need(self.SetInformationJobObject(handle,9,self.c.byref(limits),self.c.sizeof(limits)),
                 "containment","setup")
        except Exception:
            if not _close_kernel(self,handle):
                raise Failure("containment","cleanup")
            raise
        return handle

    def assign(self,process,job):
        member=self.bool()
        return (self.AssignProcessToJobObject(job,process)
                and self.IsProcessInJob(process,job,self.c.byref(member)) and member.value==1)

    def active(self,job):
        data=self.account()
        need(self.QueryInformationJobObject(job,1,self.c.byref(data),self.c.sizeof(data),None),
             "containment","retire")
        return data.active

    def suspended(self,argv,directory,env,inherit):
        si=sp.STARTUPINFO()
        si.dwFlags=sp.STARTF_USESTDHANDLES
        si.hStdInput,si.hStdOutput,si.hStdError=inherit
        si.lpAttributeList={"handle_list":list(inherit)}
        args=[str(a) for a in argv]
        # _winapi.CreateProcess in this pinned CPython calls CreateProcessW with
        # STARTUPINFOEX/Unicode, permits only this handle list and returns hThread.
        return self.win.CreateProcess(args[0],sp.list2cmdline(args),None,None,True,0x4,
                                      env,str(directory),si)[:2]



def _close_kernel(api,*handles):
    okay=True
    for handle in handles:
        if handle is not None:
            try:
                api.win.CloseHandle(handle)
            except Exception:
                okay=False
    return okay


def _close_streams(readers,streams,fds=()):
    # Each uncertain CRT cleanup gets its own worker, after Job backstop and
    # native handles. Neither an exception nor a stuck pipe may skip a peer.
    failed=threading.Event()
    owners=[]
    def close(fn,*args):
        try:
            fn(*args)
        except Exception:
            failed.set()
    for reader in readers:
        if reader is not None:
            close(reader.cancel)
            owners.append(reader.worker)
    for fn,arg in ([(stream.close,()) for stream in streams if stream is not None]
                   +[(os.close,(fd,)) for fd in fds]):
        try:
            worker=threading.Thread(target=close,args=(fn,*arg),daemon=True)
            worker.start()
            owners.append(worker)
        except Exception:
            failed.set()
    until=time.monotonic()+STREAM_CLOSE_SECONDS
    for worker in owners:
        worker.join(timeout=max(0.,until-time.monotonic()))
    return not failed.is_set() and not any(worker.is_alive() for worker in owners)


class JobProcess:
    def __init__(self,owner,handle,job,streams):
        self.owner,self.api,self.handle,self.job=owner,owner.api,handle,job
        self.stdin,self.stdout,self.stderr=streams
        self.closed=False

    def wait(self,timeout):
        win=self.api.win
        state=win.WaitForSingleObject(self.handle,min(0xFFFFFFFE,max(0,int(timeout*1000))))
        if state==win.WAIT_TIMEOUT:
            raise sp.TimeoutExpired("private job",timeout)
        need(state==win.WAIT_OBJECT_0,"containment","retire")
        return win.GetExitCodeProcess(self.handle)

    def active(self):
        return self.api.active(self.job)

    def await_zero(self,until):
        while self.active():
            remaining=until-time.monotonic()
            if remaining<=0:
                return False
            time.sleep(min(.01,remaining))
        return True

    def _release_native(self):
        # Independent handles, Job first. This cannot depend on the CRT or
        # on an optional PipeReader returning. Never retry a stale handle.
        job,process=self.job,self.handle
        self.job=self.handle=None
        return _close_kernel(self.api,job,process)

    def _release_streams(self,readers):
        streams=(self.stdin,self.stdout,self.stderr)
        self.stdin=self.stdout=self.stderr=None
        return _close_streams(readers,streams)

    def finish(self,*,force=False,readers=()):
        if self.closed:
            return
        self.closed=True
        reason=None
        failure=None
        try:
            active=bool(self.active())
            if active and not force:
                try:
                    self.wait(timeout=0)
                except sp.TimeoutExpired:
                    pass
                else:
                    active=not self.await_zero(time.monotonic()+DRAIN_SECONDS)
            if active:
                reason="retire"
                if not self.api.TerminateJobObject(self.job,125):
                    raise Failure("containment","terminate")
                need(self.await_zero(time.monotonic()+DRAIN_SECONDS),"containment","retire")
                self.wait(timeout=DRAIN_SECONDS)
                if force:
                    reason=None
            else:
                self.wait(timeout=DRAIN_SECONDS)
        except Exception as e:
            self.owner.unsafe=True
            failure=e if isinstance(e,Failure) else Failure("containment","retire")
        finally:
            # CloseHandle(Job) is the independent kill-on-close backstop,
            # never proof of a drain. Both native calls precede potentially
            # blocked Python closes. Any uncertainty retains private scratch.
            native=self._release_native()
            try:
                streams=self._release_streams(readers)
            except Exception:
                streams=False
            if not native or not streams:
                self.owner.unsafe=True
                if failure is None:
                    failure=Failure("containment","cleanup")
        if failure is not None:
            raise failure
        if reason is not None:
            raise Failure("containment",reason)


class Containment:
    def __init__(self,directory):
        self.directory=directory
        self.api=None
        self.unsafe=False

    def launch_image(self, path):
        _, relative = _volume_name(path, "preflight/image/loaded-python")
        need(relative.lower().endswith(".exe"), "preflight/image/loaded-python", "path")
        return path

    def spawn(self,argv,directory,env,*,application,capture=False,deny=False):
        need(not self.unsafe and Path(argv[0]).is_absolute() and directory.is_relative_to(self.directory)
             and Path(env["TEMP"])==self.directory and Path(env["TMP"])==self.directory
             and callable(application),
             "containment","setup")
        if self.api is None:
            self.api=WinApi()
        api=self.api
        fds=[]
        opened=[]
        streams=[None,None,None]
        process=thread=job=None
        assigned=False
        transferred=False
        failure=None
        try:
            job=api.new_job()
            for input_stream in (True,False,False):
                if capture:
                    read,write=os.pipe()
                    fds.extend((read,write))
                    child,parent=(read,write) if input_stream else (write,read)
                    opened.append((child,parent))
                else:
                    fd=os.open(os.devnull,os.O_RDONLY if input_stream else os.O_WRONLY)
                    fds.append(fd)
                    opened.append((fd,None))
            inherit=[]
            for fd,_ in opened:
                os.set_inheritable(fd,True)
                inherit.append(api.msvcrt.get_osfhandle(fd))
            stable_name=self.launch_image(application())
            try:
                process,thread=api.suspended([stable_name,*argv[1:]],directory,env,inherit)
            except OSError as e:
                raise Failure("launch","create") from e
            need(not deny and api.assign(process,job),"containment","assignment")
            assigned=True
            for i,(child,parent) in enumerate(opened):
                fds.remove(child)
                try:
                    os.close(child)  # Only an idle, unopened stream; process still suspended.
                except OSError as e:
                    # A failed close can leave ownership ambiguous; don't retry a stale FD.
                    self.unsafe=True
                    raise Failure("containment","cleanup") from e
                if parent is not None:
                    streams[i]=os.fdopen(parent,"wb" if i==0 else "rb",buffering=0)
                    fds.remove(parent)
            need(api.ResumeThread(thread)==1,"containment","assignment")
            released,thread=thread,None
            if not _close_kernel(api,released):
                self.unsafe=True
                raise Failure("containment","cleanup")
            proc=JobProcess(self,process,job,streams)
            transferred=True
            return proc
        except Exception as e:
            failure=e
            if isinstance(e,Failure) and e.code=="cleanup":
                self.unsafe=True
            if process is not None:
                try:
                    if assigned:
                        cleanup=JobProcess(self,process,job,(None,None,None))
                        process=job=None
                        cleanup.finish(force=True)
                    else:
                        # The root never resumed; no child could have escaped it.
                        api.win.TerminateProcess(process,125)
                        need(api.win.WaitForSingleObject(process,5000)==api.win.WAIT_OBJECT_0,
                             "containment","retire")
                except Exception as drain:
                    self.unsafe=True
                    raise Failure("containment","retire") from drain
            if isinstance(e,Failure):
                raise
            raise Failure("containment","setup") from e
        finally:
            if not transferred:
                native=_close_kernel(api,job,process,thread)
                try:
                    streams_ok=_close_streams((),streams,fds)
                except Exception:
                    streams_ok=False
                if not native or not streams_ok:
                    self.unsafe=True
                    raise Failure("containment","cleanup") from failure

    def preflight(self,env,lease,namespace_ready):
        image,pyhash=lease.anchor(lease.api.loaded(),"preflight/image/loaded-python",basename="python.exe")
        lease.same(sys.executable,"preflight/image/runner-python",image)
        python=Path(image[1])
        def application():
            return lease.recheck(image,pyhash)
        stable=application()
        private=self.directory/"containment-control"
        private.mkdir()
        def trial(script):
            return [python,"-I","-S","-c",script]
        # Exercise the actual suspended creation, terminal guard rejection and
        # non-execution; this injected refusal is not a claim that nesting fails.
        control=trial("from pathlib import Path; Path('refused-ran').touch()")
        try:
            unexpected=self.spawn(control,private,env,application=application,deny=True)
        except Failure as f:
            if (f.stage,f.code)!=("containment","assignment"):
                raise
        else:
            unexpected.finish(force=True)
            raise Failure("containment","preflight")
        need(not (private/"refused-ran").exists(),"containment","preflight")
        normal=self.spawn(trial("pass"),private,env,application=application)
        try:
            need(normal.wait(timeout=5)==0 and normal.await_zero(time.monotonic()+DRAIN_SECONDS),
                 "containment","preflight")
        finally:
            normal.finish()
        namespace_ready()
        grandchild=r"""
import ctypes as c,time
from ctypes import wintypes as w
from pathlib import Path
openfile=c.WinDLL("kernel32.dll",use_last_error=True).CreateFileW
openfile.restype=w.HANDLE
openfile.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,w.LPVOID,w.DWORD,w.DWORD,w.HANDLE]
handle=openfile("held-sentinel",0x40000000,0,None,1,0x80,None)
if not handle or handle==c.c_void_p(-1).value:
    raise SystemExit(7)
Path("holding").touch()
time.sleep(120)
"""
        def launch_child(script,*,wait):
            return ("import sys, subprocess; p=subprocess.Popen(["
                    +repr(stable)+",'-I','-S','-c',"+repr(script)+"],executable="+repr(stable)+",close_fds=True);"
                    +("sys.exit(p.wait())" if wait else "sys.exit(0)"))
        ctrl=self.spawn(trial(launch_child(launch_child(grandchild,wait=True),wait=False)),private,env,
                        application=application)
        forced=False
        try:
            need(ctrl.wait(timeout=5)==0,"containment","preflight")
            until=time.monotonic()+5.
            while not (private/"holding").is_file() and time.monotonic()<until:
                time.sleep(.01)
            sentinel=private/"held-sentinel"
            need((private/"holding").is_file() and sentinel.is_file() and ctrl.active()==2,
                 "containment","preflight")
            try:
                sentinel.unlink()
            except PermissionError as e:
                need(getattr(e,"winerror",None)==32,"containment","preflight")
            else:
                raise Failure("containment","preflight")
            need(not ctrl.await_zero(time.monotonic()+.2),"containment","preflight")
            forced=True
        finally:
            ctrl.finish(force=True)
        need(forced and not self.unsafe,"containment","preflight")
        lease.recheck(image,pyhash)
        lease.same(lease.api.loaded(),"preflight/image/loaded-python",image)
        lease.same(sys.executable,"preflight/image/runner-python",image)
        sentinel.unlink()
        with sentinel.open("xb") as f: f.write(b"retired")
        need(sentinel.read_bytes()==b"retired","containment","preflight")
        sentinel.unlink()
        (private/"holding").unlink()
        private.rmdir()
        return {"facts":dict(PREFLIGHT_FACTS),"python_sha":pyhash}


def run_tool(custody,argv,work,env,stage,code,limit,*,application,output=False):
    proc=reader=None
    started=time.monotonic()
    try:
        proc=custody.spawn(argv,work,env,capture=output,application=application)
        if output:
            reader=PipeReader(proc.stdout,MAX_EVENT)
        total=proc.wait(timeout=max(.001,started+limit-time.monotonic()))
        if stage=="selection" and total in (3,4,6):
            raise Failure(stage,"not_stock_visible" if total==6 else "not_canonical_warp")
        need(total==0,stage,code)
        if output:
            line=reader.line(stage,started+limit-time.monotonic())
            need(type(line) is bytes and 0<len(line)<=MAX_EVENT and
                 reader.line(stage,started+limit-time.monotonic())==b"",stage,code)
            return line
    except (OSError,sp.SubprocessError) as e:
        raise Failure(stage,code) from e
    finally:
        if proc is not None:
            proc.finish(force=sys.exc_info()[0] is not None,readers=(reader,))


def _binding(raw,inputs,image,reuse,pkg,reader):
    need(type(raw) is bytes and type(image) is bytes and 0<len(image)<=EXE_LIMIT
         and WIN_PACKAGE_SHA==inputs["package"]==sha(raw) and sha(image)==reuse["reader_sha"]
         and len(image)==reuse["reader_bytes"],"reader","pe_hash")
    with pkg.open("xb") as f: f.write(raw)
    with reader.open("xb") as f: f.write(image)
    def check():
        need(file_sha(pkg)==inputs["package"] and file_sha(reader)==reuse["reader_sha"]
             and reader.stat().st_size==reuse["reader_bytes"],"reader","pe_hash")
    check()
    return check


def _preflight_record(value):
    return (exact_keys(value,{"facts","python_sha"})
            and wire(value["facts"])==wire(PREFLIGHT_FACTS) and valid_sha(value["python_sha"]))


def produce(ident,work,source,custody,prepare,tools_for,hashes):
    out={"version":VERSION,"role":ROLE,"identity":project_identity(ident),"fixture":FIXTURE,
         "expected_extent":[WIDTH,HEIGHT],"budget":TOTAL_BYTES,"proof_sources":hashes}
    phase,checkpoint="input","reader"
    namespace={"status":"not_run"}
    preflight={"status":"not_run"}
    bound={}
    def launched():
        nonlocal namespace
        namespace={"status":"passed","facts":dict(NAMESPACE_FACTS)}
    def blocked(f):
        nonlocal namespace,preflight
        fail={"stage":f.stage,"code":f.code}
        if phase=="namespace":
            namespace={"status":"blocked","directory":False}
        if phase=="preflight":
            preflight={"status":"blocked"}
        return {**out,**bound,"outcome":"blocked","phase":phase,"failure":fail,
                "namespace_preflight":namespace,"job_preflight":preflight}
    try:
        raw,inputs,reader_bytes,reuse=prepare()
        pkg,reader=work/"stock-v1.nwp",work/"nodewerk-studio-preview.exe"
        snapshot=_binding(raw,inputs,reader_bytes,reuse,pkg,reader)
        bound={"inputs":inputs,"reuse":reuse}
        phase,checkpoint="namespace","namespace"
        control_env=_win_env(work)
        namespace_share_control(custody)
        namespace={"status":"blocked","directory":True}
        phase,checkpoint="preflight","containment"
        with ImageLease(custody) as lease:
            checked=custody.preflight(control_env,lease,launched)
            need(_preflight_record(checked) and not custody.unsafe and namespace["status"]=="passed",
                 "containment","preflight")
        preflight={"status":"passed",**checked}
        phase,checkpoint="after","containment"
        system=Path(control_env["SystemRoot"])
        ps=system/"System32/WindowsPowerShell/v1.0/powershell.exe"
        with ImageLease(custody) as lease:
            need(lease.api.system_directory()==system/"System32","launch/image/powershell","scope")
            ps_image,ps_pin=lease.anchor(str(ps),"launch/image/powershell",basename="powershell.exe")
            shell=run_tool(custody,[ps,"-NoLogo","-NoProfile","-NonInteractive","-Command",
                                   "[Console]::WriteLine(('{0}.{1}' -f $PSVersionTable.PSVersion.Major,$PSVersionTable.PSVersion.Minor))"],
                           work,control_env,"environment","powershell_51_required",10,
                           application=lambda:lease.recheck(ps_image,ps_pin),output=True)
        need(shell in (b"5.1\n",b"5.1\r\n"),"environment","powershell_51_required")
        checkpoint="selector"
        with ImageLease(custody) as lease:
            tools,env,images=tools_for(lease)
            selector=_selector(custody,work,source,tools,env,hashes,lease,images)
        digest,selector_bytes=file_sha(selector),selector.stat().st_size
        checkpoint="selection"
        with ImageLease(custody) as lease:
            enum_image,_=lease.anchor(str(selector),"launch/image/selector",basename=selector.name,pin=digest)
            adapter_json=bounded_json(run_tool(custody,[selector],work,env,"selection","enum",10,
                          application=lambda:lease.recheck(enum_image,digest),output=True),MAX_EVENT)
        selected=enumeration(adapter_json)
        snapshot()
        with ImageLease(custody) as lease:
            reader_image,_=lease.anchor(str(reader),"launch/image/reader",basename=reader.name,pin=reuse["reader_sha"])
            capture=session(reader,pkg,work,selected,custody=custody,env=env,
                            application=lambda:lease.recheck(reader_image,reuse["reader_sha"]))
        snapshot()
        need(capture["preview_sha"]==reuse["reader_sha"] and file_sha(selector)==digest
             and selector.stat().st_size==selector_bytes and not custody.unsafe,"retire","identity")
        result={**out,**bound,"outcome":"observed",
                "selector":{"sha":digest,"bytes":selector_bytes,"tools":BUILD_TOOLS,"recipe":RECIPE},
                "namespace_preflight":namespace,"job_preflight":preflight,"powershell":"5.1",
                "enumeration":adapter_json,"capture":capture}
        need(len(wire(result))<=MAX_RECEIPT_BYTES,"collector","unavailable")
        return result
    except Failure as f:
        return blocked(f)
    except (ValueError,OSError,RuntimeError,sp.SubprocessError,UnicodeError,RecursionError,AttributeError) as e:
        cause={"reader":"identity","namespace":"setup","containment":"setup",
               "selector":"compile","selection":"enum"}[checkpoint]
        return blocked(Failure(checkpoint,cause))


def from_job_log(log):
    """Caller must separately authenticate exact Actions job/output and attempt."""
    if type(log) is not bytes or not 0 < len(log) <= MAX_LOG_INSPECT_BYTES:
        raise ValueError("unavailable or overlarge official Actions job log")
    wanted = []
    prefix = PREFIX.encode("ascii")
    for line in log.splitlines():
        # Reject embedded prefix strings, including echo of invocation text.
        timestamp = SOURCE_LINE.match(line)
        if timestamp:
            line = line[timestamp.end():]
        if line.startswith(prefix):
            wanted.append(line[len(prefix):])
    if len(wanted) != 1:
        raise ValueError("missing or duplicate stock feasibility receipt")
    raw = wanted[0]
    doc = bounded_json(raw, MAX_RECEIPT_BYTES)
    if wire(doc) != raw:
        raise ValueError("noncanonical stock feasibility receipt")
    return doc


def _verified_binding(doc,expected_inputs,expected_reuse):
    reuse=doc.get("reuse")
    return (wire(doc.get("inputs"))==wire(expected_inputs) and expected_inputs["package"]==WIN_PACKAGE_SHA
            and wire(reuse)==wire(expected_reuse)
            and exact_keys(reuse,{"joint_zip","joint_ordinary_zip","joint_receipt","source_closure","reader_bytes","reader_sha"})
            and all(valid_sha(reuse[k]) for k in ("joint_zip","joint_ordinary_zip","joint_receipt","reader_sha"))
            and uint(reuse["reader_bytes"],EXE_LIMIT) and reuse["reader_bytes"]>0
            and exact_keys(reuse["source_closure"],{"files","sha256"})
            and uint(reuse["source_closure"]["files"],256) and reuse["source_closure"]["files"]>0
            and valid_sha(reuse["source_closure"]["sha256"]))


def verify(doc, expected_identity, expected_inputs, expected_reuse, expected_sources):
    base = {"version":VERSION,"role":ROLE,"identity":project_identity(expected_identity),
            "fixture":FIXTURE,"expected_extent":[WIDTH,HEIGHT],"budget":TOTAL_BYTES,
            "proof_sources":expected_sources}
    if not (type(doc) is dict and all(k in doc and wire(doc[k]) == wire(v) for k,v in base.items())):
        raise ValueError("stock feasibility source/run/attempt/fixture mismatch")

    preflight=doc.get("job_preflight")
    namespace=doc.get("namespace_preflight")
    namespace_passed=(exact_keys(namespace,{"status","facts"}) and namespace["status"]=="passed"
                      and wire(namespace["facts"])==wire(NAMESPACE_FACTS))
    passed=(exact_keys(preflight,{"status","facts","python_sha"}) and preflight["status"]=="passed"
            and _preflight_record({k:preflight[k] for k in ("facts","python_sha")}))
    if doc.get("outcome") == "blocked":
        failure = doc.get("failure")
        phase=doc.get("phase")
        fields={"outcome","failure","phase","namespace_preflight","job_preflight"} | ({"inputs","reuse"} if phase!="input" else set())
        if not (exact_keys(doc,base.keys() | fields)
                and exact_keys(failure,{"stage","code"})
                and type(failure["stage"]) is str and type(failure["code"]) is str
                and failure["code"] in STAGES.get(failure["stage"],set())):
            raise ValueError("invalid stock feasibility negative")
        stage=failure["stage"]
        if phase=="input":
            valid=(preflight==namespace=={"status":"not_run"} and stage in {"input","reader"})
        elif phase=="namespace":
            valid=(namespace=={"status":"blocked","directory":False} and preflight=={"status":"not_run"}
                   and (stage in {"namespace","containment"} or stage.startswith("preflight/image/"))
                   and _verified_binding(doc,expected_inputs,expected_reuse))
        elif phase=="preflight":
            valid=(preflight=={"status":"blocked"}
                   and (namespace_passed or namespace=={"status":"blocked","directory":True})
                   and (stage in {"containment","launch"} or stage.startswith("preflight/image/"))
                   and _verified_binding(doc,expected_inputs,expected_reuse))
        elif phase=="after":
            valid=(namespace_passed and passed and stage not in {"input","namespace"}
                   and not stage.startswith("preflight/image/")
                   and _verified_binding(doc,expected_inputs,expected_reuse))
        else:
            valid=False
        if not valid:
            raise ValueError("invalid stock feasibility phase and containment provenance")
        failure=Failure(stage,failure["code"])
        # Preserve evidence without turning the optional diagnostic into a pass.
        failure.namespace_preflight=namespace
        failure.job_preflight=preflight
        raise failure
    if not (exact_keys(doc,base.keys() | {"outcome","inputs","reuse","selector","namespace_preflight",
                                            "job_preflight","powershell","enumeration","capture"})
            and doc["outcome"]=="observed" and doc["powershell"]=="5.1"
            and _verified_binding(doc,expected_inputs,expected_reuse)):
        raise ValueError("invalid stock feasibility inputs or same-attempt reuse")
    reuse=doc["reuse"]
    selector=doc["selector"]
    if not (exact_keys(selector,{"sha","bytes","tools","recipe"})
            and wire(selector["tools"])==wire(BUILD_TOOLS) and wire(selector["recipe"])==wire(RECIPE)
            and valid_sha(selector["sha"]) and uint(selector["bytes"],EXE_LIMIT) and selector["bytes"]>0
            and namespace_passed and passed):
        raise ValueError("invalid selector provenance, containment or preview reuse")
    w = enumeration(doc["enumeration"])
    c = doc["capture"]
    if not (exact_keys(c,{"requested_luid","selected_luid","selected","preview_sha","startup_ms",
                          "reads","read_bytes","retirement"})
            and c["requested_luid"] == c["selected_luid"] == luid(w)
            and c["preview_sha"] == reuse["reader_sha"]
            and uint(c["startup_ms"],1000*OPERATION["startup"])
            and uint(c["read_bytes"]) and c["read_bytes"] == TOTAL_BYTES
            and type(c["reads"]) is list and len(c["reads"]) == len(TICKS)):
        raise ValueError("invalid read inventory or selected adapter")
    v = c["selected"]
    if not (exact_keys(v,SELECTED_KEYS)
            and all(uint(v[k]) and v[k] == w[k] for k in ("high","low","vendor","device","subsystem"))
            and v["software"] is True and v["queried"] is True and v["package"] == WIN_PACKAGE_SHA
            and uint(v["windows_build"]) and v["windows_build"] > 0 and type(v["driver"]) is str
            and (v["driver"] == "" or re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6}){3}",v["driver"]))):
        raise ValueError("stock preview did not observe the selected WARP adapter")
    for i,(r,t) in enumerate(zip(c["reads"],TICKS,strict=True),1):
        wanted = {"tick":t,"index":i,"bytes":FRAME_BYTES,"finite_opaque_pixels":PIXELS,"fence_retired":True}
        if not (exact_keys(r,wanted.keys() | {"sha256","elapsed_ms"})
                and all(wire(r[k]) == wire(x) for k,x in wanted.items())
                and valid_sha(r["sha256"]) and uint(r["elapsed_ms"],1000*OPERATION["frame"])):
            raise ValueError("invalid full-fence/capture receipt")
    final = c["retirement"]
    if not (exact_keys(final,{"fence_retired","exit","frames","elapsed_ms"})
            and final["fence_retired"] is True and type(final["exit"]) is int and final["exit"] == 0
            and type(final["frames"]) is int and final["frames"] == len(TICKS)
            and uint(final["elapsed_ms"],1000*OPERATION["retire"])):
        raise ValueError("invalid stock retirement")
    return {"result":"stock_v1_warp_feasibility_only","preview_sha":c["preview_sha"],
            "reads":TICKS,"read_bytes":c["read_bytes"]}


def probe_sources(sdk,revision):
    return {path:sha(sp.check_output(["git","show",revision+":"+path],cwd=sdk)) for path in PROBE_PATHS}


def verify_official(log,stock_archive_path,sdk,ident,*,finish,verified_reuse):
    """Use only the authenticated official job/attempt and independent artifact facts."""
    if finish!="success":
        raise ValueError("the independently selected Windows producer did not finish")
    path=RECIPE["path"]
    expected=f'{RECIPE["mode"]} blob {RECIPE["blob"]}\t{path}\0'.encode("ascii")
    for revision in (ident["effective_base"],ident["source"],ident["qualified_merge"]):
        row=sp.check_output(["git","ls-tree","-z",revision,"--",path],cwd=sdk)
        if row!=expected:
            raise ValueError("wrong exact shipping recipe source")
    content=sp.check_output(["git","cat-file","blob",RECIPE["blob"]],cwd=sdk)
    if len(content)!=RECIPE["bytes"] or sha(content)!=RECIPE["sha256"]:
        raise ValueError("wrong exact shipping recipe bytes")
    _,inputs=stock_archive(stock_archive_path)
    return verify(from_job_log(log),ident,inputs,verified_reuse,probe_sources(sdk,ident["source"]))
