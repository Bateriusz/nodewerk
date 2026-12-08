"""Private proposal: bounded stock-v1 WARP feasibility, not Stage 2 activation."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import queue
import re
import struct
import subprocess as sp
import threading
import time
import zipfile

ROLE = "nw144.stock-v1-warp-feasibility.v1"
PREFIX = "NW144_STOCK_V1_PROBE="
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
ROOT_MAIN = "0f0d829452f624f198c784b1baec45e78a7c2e6b"
ADAPTER_KEYS = {"high", "low", "vendor", "device", "subsystem", "revision", "software"}
STAGES = {
    "input": {"archive", "not_exact_v1", "missing_stock_build"},
    "environment": {"windows_required", "powershell_51_required"},
    "build": {"stock_inputs", "runtime_config", "shader_headers", "preview_config",
              "preview_build", "overlay", "enumerator_build", "tool_metadata",
              "tool_mismatch", "cache_binding"},
    "selection": {"enum", "not_canonical_warp", "not_stock_visible", "selected_luid",
                  "queried_identity", "protocol"},
    "startup": {"timeout", "process", "protocol"},
    "frame": {"timeout", "process", "protocol", "identity", "fence", "device_removed", "readback", "rgba"},
    "retire": {"timeout", "process", "protocol", "fence", "identity"},
    "collector": {"unavailable"},
}
BLOB_PREFIX = ("CMakeLists.txt", "CMakePresets.json", "cmake", "src/studio",
               "src/player", "src/package", "src/platform", "src/audio", "src/nw13",
               "shaders/compute_fixture.hlsl", "shaders/display_fixture.hlsl",
               "tools/nw08_authoring_runtime_overlay.py", "tools/offline_shader_pack.py",
               "benchmarks/toolchain-manifest.v1.json", "tools/nw01/toolchain-sources.json")
HEADER_PINS = {
    "compute_fixture_dxil.h": "dd2020d6b7422d91f55f1d48e77b50c2ec65631b0efee3f7457634b8d663dc13",
    "display_fixture_dxil.h": "6ed54148a54c84145313c3c8fe56e903c356066d7679473d932f40bcbf6abb08",
}
PINNED_DXC = "a0ea17e77bca8eaf8d5da7758c9821db478c066d5ebcc6cdc5ca20f838200b5a"
PREVIEW_CONFIG = {"CMAKE_GENERATOR": "Ninja", "CMAKE_BUILD_TYPE": "MinSizeRel",
                  "NW_ACTIVE_TOOLCHAIN_ID": "msvc-ltcg", "NW_BUILD_PROFILE": "release",
                  "NW_ENABLE_DLSS": "OFF", "NW07_CAPTURE_CONTROLS": "OFF"}
ROOT_CONFIG = {**PREVIEW_CONFIG,"NW_BUILD_AUDIO":"ON","NW_ENFORCE_PINNED_TOOLCHAIN":"ON",
               "NW_USE_INBOX_UCRT":"ON"}
OPERATION = {"startup": 15, "frame": 15, "retire": 8}
SOURCE_LINE = re.compile(rb"^([0-9]{4}-[0-9]{2}-[0-9]{2}T[^ ]{5,32}Z) ")
LUID_LINE = re.compile(rb"NODEWERK_SELECTED_ADAPTER_LUID=([0-9A-Fa-f]{8}:[0-9A-Fa-f]{8})\r?\n?\Z")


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
        self.worker = threading.Thread(target=self._pump, daemon=True)
        self.worker.start()

    def _pump(self):
        try:
            while True:
                blob = self.pipe.readline(self.maxline + 1)
                if len(blob) > self.maxline:
                    self.q.put(None)
                    return
                self.q.put(blob)
                if not blob:
                    return
        except OSError:
            self.q.put(None)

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


def session(reader, package, directory, warp, *, ticks=TICKS):
    need(ticks == TICKS, "frame", "protocol")
    binary_sha, pkg_sha = file_sha(reader), file_sha(package)
    need(pkg_sha == WIN_PACKAGE_SHA, "input", "not_exact_v1")
    env = {k: v for k,v in os.environ.items() if k.upper() != "NODEWERK_ADAPTER_LUID"}
    env["NODEWERK_ADAPTER_LUID"] = luid(warp)
    frames = directory/"frames"
    frames.mkdir()
    stats = directory/"stats.json"
    begin = time.monotonic()
    stage = "startup"
    proc = None
    try:
        proc = sp.Popen([str(reader), "--package", str(package), "--session", "--allow-software-adapter",
                         "--width", str(WIDTH), "--height", str(HEIGHT),
                         "--capture-dir", str(frames), "--stats-json", str(stats)],
                        cwd=directory, env=env, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE)
        out, err = PipeReader(proc.stdout, MAX_EVENT), PipeReader(proc.stderr, MAX_EVENT)

        def send(s):
            proc.stdin.write(s.encode("ascii") + b"\n")
            proc.stdin.flush()

        init = event(out, stage, begin + OPERATION[stage])
        if init.get("event") == "init-failed" and init.get("exit_code") == 21:
            raise Failure("selection","not_stock_visible")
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
            if proc.poll() is None:
                # A timed out/terminated process is a failure, never a successful retirement.
                proc.kill()
                proc.wait(timeout=5)
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                pipe.close()

IDENT_KEYS = {"source", "source_tree", "qualified_merge", "qualified_tree",
              "effective_base", "event_base", "plan", "run", "attempt"}
BUILD_TOOLS = {
    "CMAKE_COMMAND": "52e92ee42d17fa73998efb7cc9abcbb183f76ab8274dd3f0948c22181e6215e5",
    "NW_DXC_EXECUTABLE": PINNED_DXC,
    "CMAKE_CXX_COMPILER": "fd1eb3b6314b2b1baf0664fc916b5c9c078fb3f1e97ca39daefafab14e25baa0",
    "CMAKE_LINKER": "ab1eed2aaef50c6e53c05d41a83d8815245d1bbe2a3af4a59b8cb8083a99b69c",
    "CMAKE_MAKE_PROGRAM": "68865c3276d449d746cea5065fdec2baf755d7813e161ab04205b0907b2629b8",
    "CMAKE_TOOLCHAIN_FILE": "7235f0713638d0e919c1a3e45a2023e46ab744d41c27bb0d5d4a7962c3b81b98",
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


def _git(sdk, *args):
    return sp.check_output(["git",*args],cwd=sdk)


def source_inputs(sdk, revision, *, working=False):
    revision = revision.lower()
    if not re.fullmatch(r"[a-f0-9]{40}",revision):
        raise Failure("build","stock_inputs")
    def tree(rev):
        return _git(sdk,"ls-tree","-rz",rev,"--",*BLOB_PREFIX)
    raw = tree(revision)
    need(bool(raw) and raw == tree(ROOT_MAIN), "build","stock_inputs")
    if working:
        for row in raw.rstrip(b"\0").split(b"\0"):
            prefix, name = row.decode("ascii").split("\t", 1)
            mode, kind, oid = prefix.split()
            p = sdk/name
            need(kind == "blob" and mode in ("100644","100755")
                 and p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(sdk),
                 "build","stock_inputs")
            disk = _git(sdk,"hash-object","--no-filters","--",name).decode().strip()
            need(disk == oid,"build","stock_inputs")
    return sha(raw)


def overlay_expected(sdk, revision, temp):
    # Validator actually executes only the exact trusted pinned generator in
    # a verified checkout and hashes the two regenerated source outputs.
    snapshot = temp/"overlay-exact-inputs"
    base = snapshot/"src/player"
    base.mkdir(parents=True)
    for n in ("package_player.cpp","package_player.h"):
        (base/n).write_bytes(_git(sdk,"show",revision+":src/player/"+n))
    generator = temp/"generate.py"
    generator.write_bytes(_git(sdk,"show",revision+":tools/nw08_authoring_runtime_overlay.py"))
    expected = temp/"overlay-expected"
    import sys
    sp.run([sys.executable,str(generator),"--repo-root",str(snapshot),
            "--output-dir",str(expected)],check=True,stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=10)
    return {p.name: file_sha(p) for p in (expected/"package_player.cpp",expected/"package_player.h")}


def _run(args, cwd, stage, code, limit, *, output=False, env=None):
    try:
        # Machine/path output never enters the public feasibility receipt.
        dst = sp.PIPE if output else sp.DEVNULL
        p = sp.run([str(x) for x in args],cwd=cwd,check=True,timeout=limit,env=env,
                   stdin=sp.DEVNULL,stdout=dst,stderr=sp.DEVNULL)
        return p.stdout if output else None
    except (OSError,sp.SubprocessError) as e:
        if stage == "selection" and isinstance(e,sp.CalledProcessError):
            if e.returncode in (3,4):
                raise Failure(stage,"not_canonical_warp") from e
            if e.returncode == 6:
                raise Failure(stage,"not_stock_visible") from e
        raise Failure(stage,code) from e


CMAKE_VERSION="3.30.2"
TOOLCHAIN_SOURCE="cmake/toolchains/msvc-x64.cmake"
TOOL_EXE_NAMES={
    "CMAKE_COMMAND":"cmake.exe",
    "CMAKE_CXX_COMPILER":"cl.exe",
    "CMAKE_LINKER":"link.exe",
    "CMAKE_MAKE_PROGRAM":"ninja.exe",
    "NW_DXC_EXECUTABLE":"dxc.exe",
}
COMPILER_META=("CMAKE_CXX_COMPILER","CMAKE_LINKER","CMAKE_CXX_COMPILER_LINKER",
               "CMAKE_CXX_COMPILER_ID","CMAKE_CXX_COMPILER_ARG1")
CACHE_COMPILER_OVERRIDES=("CMAKE_CXX_COMPILER_LAUNCHER","CMAKE_CXX_LINKER_LAUNCHER",
                          "CMAKE_RULE_LAUNCH_COMPILE","CMAKE_RULE_LAUNCH_LINK",
                          "CMAKE_CXX_COMPILER_ARG1")
PROBE_PATHS=("tools/ci/release_sample_delivery.py","tools/ci/nw144_stock_warp.py",
             "tools/ci/nw144_stock_warp_adapter.cpp")


def _checked_text(path,limit,stage,code):
    need(path.is_absolute() and path.is_file() and not path.is_symlink()
         and path.resolve()==path and 0<path.stat().st_size<=limit,stage,code)
    return path.read_text(encoding="utf-8")


def _cache(build):
    text=_checked_text(build/"CMakeCache.txt",1<<20,"build","tool_metadata")
    vals={}
    for line in text.splitlines():
        p=re.fullmatch(r"(\w+):\w+=(.*)",line)
        if p:
            need(p[1] not in vals,"build","tool_metadata")
            vals[p[1]]=p[2]
    return vals


def _absolute_tool(s,key):
    p=Path(s or "")
    need(p.is_absolute() and p.is_file() and not p.is_symlink() and p.resolve()==p,
         "build","tool_metadata")
    if key in TOOL_EXE_NAMES:
        need(p.name.lower()==TOOL_EXE_NAMES[key],"build","tool_metadata")
    return p


def _bound_build(build,sdk,kind,*,runtime=None,dxc=None,pre=None):
    """Use generated resolved CXX metadata, not PATH or generated CMake execution."""
    cache=_cache(build)
    expect=PREVIEW_CONFIG if kind=="preview" else ROOT_CONFIG
    home=sdk/"src/studio" if kind=="preview" else sdk
    bind={"CMAKE_HOME_DIRECTORY":home,"CMAKE_CACHEFILE_DIR":build,"CMAKE_TOOLCHAIN_FILE":sdk/TOOLCHAIN_SOURCE}
    if kind=="preview":
        bind.update(NW_STUDIO_ROOT=sdk,NW_STUDIO_RUNTIME_BUILD_DIR=runtime)
    need(all(cache.get(k)==v for k,v in expect.items()) and
         all(Path(cache.get(k,"")).is_absolute() and Path(cache[k]).resolve()==v
             for k,v in bind.items()) and
         all(not cache.get(k) for k in CACHE_COMPILER_OVERRIDES),"build","cache_binding")
    parts=("CMAKE_CACHE_MAJOR_VERSION","CMAKE_CACHE_MINOR_VERSION","CMAKE_CACHE_PATCH_VERSION")
    need(tuple(cache.get(k) for k in parts)==tuple(CMAKE_VERSION.split(".")),
         "build","tool_metadata")
    meta=build/"CMakeFiles"/CMAKE_VERSION/"CMakeCXXCompiler.cmake"
    text=_checked_text(meta,1<<18,"build","tool_metadata")
    names="|".join(COMPILER_META)
    any_definition=re.compile(rf"^\s*set\(\s*({names})(?=\s|\))",re.IGNORECASE)
    exact_definition=re.compile(rf'^set\(({names}) "([^"\\;$<>|&]*)"\)$')
    gen={}
    for line in text.splitlines():
        if any_definition.match(line):
            p=exact_definition.fullmatch(line)
            need(p is not None and p[1] not in gen,"build","tool_metadata")
            gen[p[1]]=p[2]
    need(gen.get("CMAKE_CXX_COMPILER_ID")=="MSVC" and not gen.get("CMAKE_CXX_COMPILER_ARG1"),
         "build","tool_metadata")
    cc,link=("CMAKE_CXX_COMPILER","CMAKE_LINKER")
    selected={k:_absolute_tool(gen.get(k),k) for k in (cc,link)}
    selected.update({k:_absolute_tool(cache.get(k),k) for k in ("CMAKE_COMMAND","CMAKE_MAKE_PROGRAM")})
    selected["CMAKE_TOOLCHAIN_FILE"]=_absolute_tool(cache.get("CMAKE_TOOLCHAIN_FILE"),"CMAKE_TOOLCHAIN_FILE")
    for k in (cc,link):
        if k in cache:
            need(_absolute_tool(cache[k],k)==selected[k],"build","tool_mismatch")
    if gen.get("CMAKE_CXX_COMPILER_LINKER"):
        need(_absolute_tool(gen["CMAKE_CXX_COMPILER_LINKER"],link)==selected[link],"build","tool_mismatch")
    if kind=="runtime":
        selected["NW_DXC_EXECUTABLE"]=_absolute_tool(cache.get("NW_DXC_EXECUTABLE"),"NW_DXC_EXECUTABLE")
        need(dxc is not None and dxc==selected["NW_DXC_EXECUTABLE"],"build","tool_mismatch")
    else:
        need(pre is not None and selected=={k:pre[k] for k in selected},"build","tool_mismatch")
        need("NW_DXC_EXECUTABLE" not in cache,"build","tool_metadata")
    need({k:file_sha(v) for k,v in selected.items()}=={k:BUILD_TOOLS[k] for k in selected},
         "build","tool_mismatch")
    return selected


def _clean_build_env(cc,link):
    need(cc.parent==link.parent,"build","tool_mismatch")
    suppressed={"CL","_CL_","LINK","_LINK_","CC","CXX","CCACHE_PREFIX","CMAKE_TOOLCHAIN_FILE",
                "CMAKE_PROJECT_INCLUDE","CMAKE_PROJECT_INCLUDE_BEFORE","CMAKE_PROJECT_TOP_LEVEL_INCLUDES"}
    env={k:v for k,v in os.environ.items() if k.upper() not in suppressed|{"PATH"}}
    inherited=next((v for k,v in os.environ.items() if k.upper()=="PATH"),"")
    # CMake's unchanged toolchain defines normal cl/link names. Its configure
    # search begins in the already verified SDK bin directory. It is not
    # our authority; the generated absolute identities and hashes must agree.
    env["PATH"]=str(cc.parent)+os.pathsep+inherited
    return env


def _bound_probe_material(directory,enum_source,sources):
    helper=Path(__file__)
    for path,role in ((helper,PROBE_PATHS[1]),(enum_source,PROBE_PATHS[2])):
        need(path==directory/Path(role).name and path.is_absolute() and path.is_file()
             and not path.is_symlink() and path.resolve()==path and 0<path.stat().st_size<=131072
             and file_sha(path)==sources[role],"build","stock_inputs")


def build_stock(sdk,revision,directory,runtime,enum_source,dxc):
    need(runtime.is_dir(),"input","missing_stock_build")
    inputs=source_inputs(sdk,revision,working=True)
    tools=_bound_build(runtime,sdk,"runtime",dxc=dxc)
    cc,link=tools["CMAKE_CXX_COMPILER"],tools["CMAKE_LINKER"]
    env=_clean_build_env(cc,link)
    cmake=tools["CMAKE_COMMAND"]
    _run([cmake,"--build",runtime,"--target","nw_offline_shaders","nw_offline_display_shader",
          "--parallel","2"],sdk,"build","shader_headers",60,env=env)
    need(_bound_build(runtime,sdk,"runtime",dxc=dxc)==tools,"build","tool_mismatch")
    shader_headers={k:file_sha(runtime/"shaders/generated"/k) for k in HEADER_PINS}
    need(shader_headers==HEADER_PINS,"build","shader_headers")
    cm=directory/"preview"
    _run([cmake,"-S",sdk/"src/studio","-B",cm,"-G","Ninja",
          "-DCMAKE_BUILD_TYPE=MinSizeRel","-DNW_BUILD_PROFILE=release","-DNW_ENABLE_DLSS=OFF",
          "-DNW07_CAPTURE_CONTROLS=OFF","-DCMAKE_TOOLCHAIN_FILE="+str(sdk/TOOLCHAIN_SOURCE),
          "-DCMAKE_CXX_COMPILER:FILEPATH="+str(cc),"-DCMAKE_LINKER:FILEPATH="+str(link),
          "-DCMAKE_MAKE_PROGRAM:FILEPATH="+str(tools["CMAKE_MAKE_PROGRAM"]),
          "-DNW_STUDIO_ROOT="+str(sdk),"-DNW_STUDIO_RUNTIME_BUILD_DIR="+str(runtime)],
         sdk,"build","preview_config",60,env=env)
    preview_tools=_bound_build(cm,sdk,"preview",runtime=runtime,pre=tools)
    expected=overlay_expected(sdk,revision,directory)
    overlay=cm/"generated/nw08-authoring-runtime"
    need({k:file_sha(overlay/k) for k in expected}==expected,"build","overlay")
    _run([cmake,"--build",cm,"--target","nodewerk-studio-preview","--parallel","2"],
         sdk,"build","preview_build",180,env=env)
    reader=cm/"nodewerk-studio-preview.exe"
    need(reader.is_file() and not reader.is_symlink() and 0<reader.stat().st_size<=EXE_LIMIT,
         "build","preview_build")
    need(_bound_build(cm,sdk,"preview",runtime=runtime,pre=tools)==preview_tools and
         _bound_build(runtime,sdk,"runtime",dxc=dxc)==tools,"build","tool_mismatch")
    need({k:file_sha(overlay/k) for k in expected}==expected and
         {k:file_sha(runtime/"shaders/generated"/k) for k in HEADER_PINS}==HEADER_PINS and
         source_inputs(sdk,revision,working=True)==inputs,"build","overlay")
    sources=probe_sources(sdk,revision)
    _bound_probe_material(directory,enum_source,sources)
    obj,exe=directory/"warp-adapter.obj",directory/"warp-enumerator.exe"
    # Compile and link separately: never let cl resolve a different child link.exe.
    _run([cc,"/nologo","/std:c++20","/W4","/WX","/EHsc","/MT","/c","/Fo"+str(obj),enum_source],
         directory,"build","enumerator_build",20,env=env)
    _run([link,"/NOLOGO","/INCREMENTAL:NO","/MACHINE:X64","/OUT:"+str(exe),obj,"dxgi.lib"],
         directory,"build","enumerator_build",15,env=env)
    _bound_probe_material(directory,enum_source,sources)
    need(exe.is_file() and not exe.is_symlink() and 0<exe.stat().st_size<=EXE_LIMIT and
         file_sha(cc)==BUILD_TOOLS["CMAKE_CXX_COMPILER"] and
         file_sha(link)==BUILD_TOOLS["CMAKE_LINKER"],"build","enumerator_build")
    return reader,exe,{"stock_inputs":inputs,"generated_headers":shader_headers,"overlay":expected,
                       "tools":BUILD_TOOLS,"compiler_metadata_schema":"generated-msvc-v1",
                       "config":PREVIEW_CONFIG,"proof_sources":sources,
                       "enumerator_sha":file_sha(exe),"enumerator_bytes":exe.stat().st_size,
                       "preview_bytes":reader.stat().st_size,"preview_sha":file_sha(reader)}


def probe_sources(sdk,revision):
    return {path:sha(_git(sdk,"show",revision+":"+path)) for path in PROBE_PATHS}

def powershell_51():
    need(os.name == "nt","environment","windows_required")
    root = os.environ.get("SystemRoot","")
    need(bool(root),"environment","powershell_51_required")
    ps = Path(root) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    r = _run([ps,"-NoLogo","-NoProfile","-NonInteractive","-Command",
              "[Console]::Write(('{0}.{1}' -f $PSVersionTable.PSVersion.Major,$PSVersionTable.PSVersion.Minor))"],
             ps.parent,"environment","powershell_51_required",10,output=True)
    need(r == b"5.1","environment","powershell_51_required")


def produce(sdk, ident, archive, runtime, work, enum_source, dxc):
    # Caller prints ONE compact sanitized line, outside its product outputs.
    out = {"version":1,"role":ROLE,"identity":project_identity(ident),"fixture":FIXTURE,
           "expected_extent":[WIDTH,HEIGHT],"budget":TOTAL_BYTES}
    checkpoint = "input"
    try:
        raw, facts = stock_archive(archive)
        powershell_51()
        p = work/"stock-v1.nwp"
        with p.open("xb") as f:
            f.write(raw)
        checkpoint = "build"
        reader,exe,build = build_stock(sdk,ident["source"],work,runtime,enum_source,dxc)
        checkpoint = "selection"
        need(file_sha(exe)==build["enumerator_sha"] and exe.stat().st_size==build["enumerator_bytes"],
             "selection","enum")
        adapter_json = bounded_json(_run([exe],work,"selection","enum",10,output=True), MAX_EVENT)
        select = enumeration(adapter_json)
        captured = session(reader,p,work,select)
        need(captured["preview_sha"] == build["preview_sha"] and
             file_sha(exe) == build["enumerator_sha"],"retire","identity")
        result = {**out,"outcome":"observed","inputs":facts,"build":build,
                  "powershell":"5.1","enumeration":adapter_json,"capture":captured}
        if len(wire(result)) > MAX_RECEIPT_BYTES:
            raise Failure("collector","unavailable")
        return result
    except Failure as f:
        return {**out,"outcome":"blocked","failure":{"stage":f.stage,"code":f.code}}
    except (ValueError,OSError,sp.SubprocessError,UnicodeError,RecursionError) as e:
        code = {"selection":"enum","input":"archive","build":"stock_inputs"}[checkpoint]
        return {**out,"outcome":"blocked","failure":{"stage":checkpoint,"code":code}}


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


def verify(doc, expected_identity, expected_inputs, expected_stock_build):
    base = {"version":1,"role":ROLE,"identity":project_identity(expected_identity),
            "fixture":FIXTURE,"expected_extent":[WIDTH,HEIGHT],"budget":TOTAL_BYTES}
    if not (type(doc) is dict and all(k in doc and wire(doc[k]) == wire(v) for k,v in base.items())):
        raise ValueError("stock feasibility source/run/attempt/fixture mismatch")
    if doc.get("outcome") == "blocked":
        failure = doc.get("failure")
        if not (exact_keys(doc,base.keys() | {"outcome","failure"})
                and exact_keys(failure,{"stage","code"})
                and type(failure["stage"]) is str and type(failure["code"]) is str
                and failure["code"] in STAGES.get(failure["stage"],set())):
            raise ValueError("invalid stock feasibility negative")
        raise Failure(failure["stage"],failure["code"])
    if not (exact_keys(doc,base.keys() | {"outcome","inputs","build","powershell","enumeration","capture"})
            and doc["outcome"] == "observed" and doc["powershell"] == "5.1" and
            wire(doc["inputs"]) == wire(expected_inputs) and doc["inputs"]["package"] == WIN_PACKAGE_SHA):
        raise ValueError("invalid stock feasibility positive or stock NWP digest")
    build = doc["build"]
    aliases = {"preview_sha","preview_bytes","enumerator_sha","enumerator_bytes"}
    if not (exact_keys(build,expected_stock_build.keys() | aliases)
            and all(k in build and wire(build[k]) == wire(v) for k,v in expected_stock_build.items())
            and all(valid_sha(build[k]) for k in ("preview_sha","enumerator_sha"))
            and all(uint(build[k],EXE_LIMIT) and build[k]>0 for k in ("preview_bytes","enumerator_bytes"))):
        raise ValueError("invalid preview provenance")
    w = enumeration(doc["enumeration"])
    c = doc["capture"]
    if not (exact_keys(c,{"requested_luid","selected_luid","selected","preview_sha","startup_ms",
                          "reads","read_bytes","retirement"})
            and c["requested_luid"] == c["selected_luid"] == luid(w)
            and c["preview_sha"] == build["preview_sha"]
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


def stock_build_expectation(sdk, revision, scratch):
    return {"stock_inputs":source_inputs(sdk,revision),"generated_headers":HEADER_PINS,
            "overlay":overlay_expected(sdk,revision,scratch),"tools":BUILD_TOOLS,
            "config":PREVIEW_CONFIG,"compiler_metadata_schema":"generated-msvc-v1",
            "proof_sources":probe_sources(sdk,revision)}

def verify_official(log, archive, sdk, ident, scratch, *, finish):
    """Call with an externally authenticated official job/attempt and verified artifact.

    The caller must positively identify a unique selected expected job and exact
    attempt from Actions metadata; this function is not a log downloader or an
    authority for signature/job identity. Never pass a pasted/untrusted log.
    """
    if finish != "success":
        raise ValueError("the independently selected Windows producer did not finish")
    _, inputs = stock_archive(archive)
    expectation = stock_build_expectation(sdk,ident["source"],scratch)
    return verify(from_job_log(log),ident,inputs,expectation)
