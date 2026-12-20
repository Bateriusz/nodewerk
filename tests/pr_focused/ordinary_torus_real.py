"""Disposable NW-43 ordinary torus Focused proof; no device or player."""
from contextlib import ExitStack, contextmanager
import hashlib
import json
import locale
import os
from pathlib import Path
from io import BytesIO
import re
import shutil
import stat
import subprocess
import sys
import time
from threading import Event, Thread
from types import FunctionType, SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
PATH = "tests/pr_focused/ordinary_torus_real.py"
SELECTOR = PATH + "::test_real_dxc_crossed_torus"
REPO = "Bateriusz/nodewerk"
BRANCH = "refs/heads/dot/nw43-ordinary-closed-torus"
MAIN = "refs/heads/main"
WORKFLOW = ".github/workflows/pr-focused-tests.yml"
WORKFLOW_BLOB = "bddf82ce9129275f7d65564d18d32e2b3e1c5de0"
BASE = "2db15d57509880ced4d482135a82a5109073dc3a"
PRODUCT = "669ae456dd51de9e2a267ef7e7420960aa41c2c3"
FILES = {
    "src/package/nwp_retained_v12_recipes.inl": ("5542ef35f93a37d6d8564da281fbbbed51db153c", "87f4c15e3129052b8f6fbf00180abb9991f5ea6f"),
    "tools/nw06_retained_procedural.py": ("823400889aee15e59c500a110d1f6db5effff09d", "81a9d7827caa212f594912936c168da15ecad8d9"),
    "tests/test_nw06_procedural_delivery.py": ("f830d119a9df88cfb5a1992f57b65c8478f84a84", "de36f5b49ab0331eb77868d2e48ca65e71869bb6"),
    "tests/test_nw06_retained_procedural.py": ("eac6994d1b0db424fa31319082cb76f58ca1329b", "90cf86d96474455020c7910a31438bc5dd926276"),
}
ROLE = "nw43-ordinary-torus-dxc-v1"
DXC_MEMBERS = ("dxc.exe", "dxcompiler.dll", "dxil.dll")
ENTRY = "RetainedV12ProceduralGeometryCS"
ARMS = (("a", (24, 37)), ("b", (37, 24)))
EXTENT = (1920, 1080)
WORK, RETIRE, FINALIZE, UPLOAD, JOB = (420, 20, 15, 210, 1200)
SHA = re.compile(r"[0-9a-f]{40}")
RUN = re.compile(r"[1-9][0-9]{0,19}")
HLSL_CAP, DXIL_CAP, NWP_CAP = (512 << 10, 4 << 20, 24 << 20)
STDIO_CAP, DXC_COMMAND, VERSION_COMMAND = (128 << 10, 75, 20)
READER_SOURCES = ("tests/nw06_raster_package_contract.cpp", "src/package/nwp_format.cpp",
                  "src/player/resource_plan.cpp")
# Ordinary/full CPU reader, not frozen or tools-only ingress. Use the
# applicable Windows SDK header defines from BuildProfiles.cmake.
READER_DEFINES = ("WIN32_LEAN_AND_MEAN", "NOMINMAX", "NW05_FROZEN_EMBEDDED_SPECIALIZATION=0",
                  "NW06_COMPILE_INDEXED_INSTANCED_INDIRECT=1", "NW06_COMPILE_GPU_INITIALIZATION=1",
                  "NW10_COMPACT_PACKAGE=0")
READER_FLAGS = ("/nologo", "/c", "/std:c++20", "/EHsc", "/O2", "/MT", "/GS", "/guard:cf", "/Brepro")
READER_LINK = ("/NOLOGO", "/MACHINE:X64", "/DYNAMICBASE", "/HIGHENTROPYVA", "/NXCOMPAT",
               "/CETCOMPAT", "/guard:cf", "/Brepro", "/INCREMENTAL:NO")
PAYLOAD = {"compile-observation.json", "ci-payload.json"} | {
    tag + suffix for tag, _ in ARMS for suffix in (".nwgraph", ".nwp", ".hlsl", ".dxil")
}


def require(ok, message):
    if not ok:
        raise ValueError("ordinary torus Focused: " + message)


def imports():
    for part in ("tools", "tools/ci", "tests"):
        directory = str(ROOT / part)
        if directory not in sys.path:
            sys.path.insert(0, directory)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def ordinary(path):
    return not path.is_symlink() and not getattr(path, "is_junction", lambda: False)()


def read(path, cap):
    require(ordinary(path) and path.is_file(), "not an ordinary input")
    size = path.stat().st_size
    require(0 < size <= cap, "file extent")
    with path.open("rb") as stream:
        raw = stream.read(cap + 1)
    require(len(raw) == size == path.stat().st_size, "file extent moved")
    return raw


def hash_file(path, cap):
    return digest(read(path, cap))


def raw_delta(raw):
    if not raw:
        return {}
    fields = raw.split("\0")
    require(fields.pop() == "" and len(fields) % 2 == 0, "truncated raw Git roster")
    result = {}
    for header, path in zip(fields[::2], fields[1::2], strict=True):
        row = re.fullmatch(r":([0-7]{6}) (100644) ([0-9a-f]{40}) ([0-9a-f]{40}) ([AM])", header)
        require(row and path and path not in result, "unexpected Git roster row")
        result[path] = row.groups()
    return result


def pins(product_diff, selector_diff, combined_diff):
    seen = raw_delta(product_diff)
    require(seen == {p: ("100644", "100644", before, after, "M")
                     for p, (before, after) in FILES.items()}, "product atom changed")
    helper = raw_delta(selector_diff)
    require(set(helper) == {PATH}, "not a single disposable selector")
    row = helper[PATH]
    require(row[:3] == ("000000", "100644", "0" * 40) and row[3] != "0" * 40 and row[4] == "A",
            "selector is not a new regular blob")
    require(raw_delta(combined_diff) == {**seen, **helper}, "unexpected combined tree")
    return row[3]


def refs(raw, source):
    require(sorted(raw.splitlines()) == sorted((BASE + "\t" + MAIN, source + "\t" + BRANCH)),
            "main or source ref moved, missing or ambiguous")


def bounded_capture(argv, cwd, env, seconds, *, limit=STDIO_CAP, progress=lambda: None):
    """Bound each pipe; the outer stock Job still owns all descendants."""
    deadline = time.monotonic() + seconds
    process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    failures = []
    fault = Event()
    buffers = [bytearray(), bytearray()]
    done = [Event(), Event()]

    def read_stream(index, pipe):
        try:
            with pipe:
                while data := pipe.read1(8192):
                    room = limit - len(buffers[index])
                    if len(data) > room:
                        buffers[index].extend(data[:room])
                        failures.append(ValueError("command stdout/stderr cap exceeded"))
                        fault.set()
                        return
                    buffers[index].extend(data)
        except (OSError, ValueError) as exc:
            failures.append(exc)
            fault.set()
        finally:
            done[index].set()

    try:
        for i, pipe in enumerate((process.stdout, process.stderr)):
            Thread(target=read_stream, args=(i, pipe), daemon=True).start()
        beat = time.monotonic() + 10
        while True:
            code = process.poll()
            now = time.monotonic()
            if fault.is_set():
                # Keep an already-observed nonzero result as the first failure.
                if code is not None and code != 0:
                    break
                raise failures[0]
            if code is not None and all(e.is_set() for e in done):
                break
            if now >= deadline:
                if code is not None and code != 0:
                    break
                raise subprocess.TimeoutExpired(argv, seconds)
            if now >= beat:
                progress()
                beat = now + 10
            fault.wait(min(deadline - now, 0.05))

        def decoded(buf):
            return bytes(buf).decode(locale.getpreferredencoding(False), errors="replace").replace(
                "\r\n", "\n").replace("\r", "\n")
        return subprocess.CompletedProcess(argv, code, decoded(buffers[0]), decoded(buffers[1]))
    finally:
        if process.poll() is None:
            try:
                process.kill()
                process.wait(timeout=2)
            except (OSError, subprocess.SubprocessError):
                # Preserve the first failure; the enclosing Job owns cleanup.
                pass


def command(deadline, phase, argv, *, cwd=ROOT, timeout=100, env=None):
    args = list(map(str, argv))
    start = time.monotonic()
    try:
        remaining = min(timeout, deadline.remaining(phase))
        print(f"START ordinary torus {phase} cap_seconds={remaining:.3f}", flush=True)
        reply = bounded_capture(args, cwd, env, remaining,
                                progress=lambda: print(f"RUNNING ordinary torus {phase}", flush=True))
        # MSVC LINK /? may return 1100 only in the stock banner probe.
        allowed = (0, 1100) if phase == "nw02-link-banner" else (0,)
        if reply.returncode not in allowed:
            print(f"FAIL ordinary torus {phase} exit={reply.returncode}", flush=True)
            return reply  # stock callers propagate the exact tool exit
        deadline.remaining("retire " + phase)
        print(f"END ordinary torus {phase} exit={reply.returncode} elapsed={time.monotonic()-start:.3f}s", flush=True)
        return reply
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"FAIL ordinary torus {phase} elapsed={time.monotonic()-start:.3f}s {type(error).__name__}: {error}",
              flush=True)
        raise


def stock_subprocess(function, run):
    """Invoke exact stock argv/parse code with only its run boundary scoped."""
    boundary = SimpleNamespace(run=run, TimeoutExpired=subprocess.TimeoutExpired)
    adapter = FunctionType(function.__code__, {**function.__globals__, "subprocess": boundary},
                           function.__name__, function.__defaults__, function.__closure__)
    adapter.__kwdefaults__ = function.__kwdefaults__
    return adapter


def git(deadline, *args, strip=True):
    result = command(deadline, "git-" + args[0], ["git", "-c", "credential.helper=", *args], timeout=20)
    require(result.returncode == 0, "Git source/authority check failed")
    return result.stdout.strip() if strip else result.stdout


def live_refs(deadline, source):
    require(git(deadline, "remote", "get-url", "origin") in
            (f"https://github.com/{REPO}", f"https://github.com/{REPO}.git"), "foreign origin")
    refs(git(deadline, "ls-remote", "--exit-code", "--refs", "origin", MAIN, BRANCH, strip=False), source)


def context(deadline):
    import development
    from production_distribution import object_json

    require(sys.platform == "win32" and os.environ.get("GITHUB_ACTIONS") == "true" and
            os.environ.get("GITHUB_JOB") == "focused-tests" and
            os.environ.get("GITHUB_WORKFLOW_REF") == f"{REPO}/{WORKFLOW}@{BRANCH}", "only stock Windows Focused")
    with patch.object(development, "git", lambda root, *args: git(deadline, *args)):
        bound = development.context(ROOT)
        tests = os.environ["FOCUSED_TESTS_JSON"]
        require(development.selectors(tests, ROOT) == [SELECTOR] and
                development.focused_workload(ROOT, bound, [SELECTOR], "windows") == "native-serial",
                "literal singleton must be native-serial")
    source = bound["source_sha"]
    event = object_json(read(Path(os.environ["GITHUB_EVENT_PATH"]), 256 << 10))
    require(bound["repository"] == REPO == event["repository"]["full_name"] and
            bound["source_ref"] == BRANCH and bound["base_sha"] == BASE and bound["pr_number"] == 373 and
            bound["event"] == "workflow_dispatch" and bound["role"] == "focused-tests" and
            source == bound["head_sha"] == os.environ.get("GITHUB_WORKFLOW_SHA") and
            SHA.fullmatch(source) and SHA.fullmatch(bound["tree"]) and RUN.fullmatch(bound["run_id"]) and
            bound["run_attempt"] == "1" and event["inputs"] ==
            {"pr": "373", "source": source, "runner": "windows", "tests": tests}, "foreign run or attempt")
    require(git(deadline, "rev-parse", "--abbrev-ref", "HEAD") == "HEAD" and
            git(deadline, "show", "-s", "--format=%P", source) == PRODUCT and
            git(deadline, "merge-base", PRODUCT, BASE) == BASE and
            git(deadline, "rev-parse", f"{source}:{WORKFLOW}") == WORKFLOW_BLOB ==
            git(deadline, "rev-parse", f"{BASE}:{WORKFLOW}"), "wrong disposable successor or workflow")
    def delta(before, after):
        return git(deadline, "diff-tree", "--no-commit-id", "--raw", "--full-index", "--no-abbrev", "-r",
                   "--no-renames", "-z", before, after, strip=False)
    helper = pins(delta(BASE, PRODUCT), delta(PRODUCT, source), delta(BASE, source))
    for p, identity in {PATH: helper, **{p: hashes[1] for p, hashes in FILES.items()}}.items():
        require(git(deadline, "rev-parse", f"{source}:{p}") == identity, "tracked proof input differs")
    live_refs(deadline, source)
    return {**bound, "selector": SELECTOR}


def dxc_custody(deadline, identity):
    import bunt_raster_native as stock
    from production_distribution import object_json

    runner = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    cache = runner / "nw01-download-cache"
    record = runner / "nw01-bootstrap-provenance.json"
    archived = cache / "DXC.zip"
    require(ordinary(cache) and cache == Path(os.environ["NW01_DOWNLOAD_CACHE"]).resolve(strict=True),
            "foreign stock DXC cache")
    exe = Path(shutil.which("dxc.exe") or "invalid")
    require(exe.is_absolute() and ordinary(exe), "missing active pinned DXC")
    exe = exe.resolve(strict=True)
    observations = []
    def probe(phase, args, **kw):
        require(not observations and phase == "dxc-version" and list(map(str, args)) == [str(exe), "--version"]
                and kw == {"cwd": ROOT, "timeout": 20}, "foreign DXC version command")
        result = command(deadline, phase, args, cwd=ROOT, timeout=VERSION_COMMAND)
        require(result.returncode == 0, f"DXC version exited {result.returncode}")
        observations.append(result)
        return result

    info = stock.toolchain(ROOT, record, exe, identity["source_sha"], probe=probe)
    require(len(observations) == 1, "one actual version result required")
    # Use the stock version parser on the same captured bytes. Never issue an
    # ambient version subprocess in each ordinary compile-generated call.
    import nw03_compiler as compiler
    def from_receipt(argv, **kw):
        require(argv == [str(exe), "--version"] and
                kw == {"capture_output": True, "text": True, "check": False}, "unexpected stock version request")
        return observations[0]
    version = stock_subprocess(compiler.query_dxc_version, from_receipt)(str(exe))
    require(version == "1.8.2407.7", "unexpected stock DXC parsed version")
    hashes = {n: hash_file(exe.with_name(n), 32 << 20) for n in DXC_MEMBERS}
    require(hashes == {n: info["files"][n]["sha256"] for n in DXC_MEMBERS}, "active DXC member moved")
    pin = object_json(read(ROOT / "tools/nw01/toolchain-sources.json", 16 << 10))["dxc"]["sha256"]
    distribution = read(archived, 64 << 20)
    require(digest(distribution) == pin, "DXC archive pin")
    with ZipFile(BytesIO(distribution)) as archive:
        members = archive.infolist()
        require(len(members) <= 1024, "DXC archive member count")
        for name in DXC_MEMBERS:
            rows = [r for r in members if r.filename.casefold() == "bin/x64/" + name]
            require(len(rows) == 1 and not rows[0].is_dir() and not stat.S_ISLNK(rows[0].external_attr >> 16)
                    and 0 < rows[0].file_size <= (32 << 20), "bad pinned DXC member")
            with archive.open(rows[0]) as member:
                require(digest(member.read((32 << 20) + 1)) == hashes[name], "foreign pinned DXC member")
    deadline.remaining("DXC validated")
    return exe, {"archive_sha256": pin, "members": hashes, "banner": info["dxc_banner"], "version": version,
                 "bootstrap_sha256": info["bootstrap_sha256"], "sdk": info["windows_sdk_version"],
                 "identity_rules_sha256": info["identity_rules_sha256"]}


def build_cpu_tools(scratch, deadline):
    import nw03_compiler as compiler
    import runner_budget
    from ci.film_toolchain import SDK, sdk_file

    cl_link = compiler._active_windows_digest_tools()
    require(cl_link is not None, "no stock pinned x64 MSVC/SDK")
    cl, link = cl_link[:2]
    sources = [ROOT / p for p in READER_SOURCES]
    sdk_root = Path(os.environ["WindowsSdkDir"])
    # The stock NW02 check already verifies first-match pinned MSVC/UCRT/SDK
    # inputs. Also bind dxgi.h, directly included by this particular reader.
    required_headers = {name: SDK[name] for name in ("windows.h", "d3d12.h")}
    required_headers["dxgi.h"] = ("INCLUDE", "Include", "shared")
    sdk_hashes = {name: hash_file(sdk_file(os.environ, sdk_root, cl_link[4], name, *choice), 8 << 20)
                  for name, choice in required_headers.items()}
    output = scratch / "reader"
    output.mkdir()
    reader = output / "retained-reader.exe"

    def run_reader(slots):
        env = runner_budget.child_environment(slots)
        build = command(deadline, "reader-compile", [cl, *READER_FLAGS, *("/D" + d for d in READER_DEFINES),
                        "/I", ROOT / "src", *sources], cwd=output, env=env, timeout=150)
        require(build.returncode == 0, "CPU reader compile failed: " + build.stderr[-2048:])
        linked = command(deadline, "reader-link", [link, *READER_LINK, f"/OUT:{reader}",
                         *(output / (p.stem + ".obj") for p in sources)], cwd=output, env=env)
        require(linked.returncode == 0 and reader.is_file(), "CPU reader link failed")

    def run_helper(slots):
        env = runner_budget.child_environment(slots)
        def run(phase, args, **kw):
            return command(deadline, "nw02-" + phase, args, env=env, **kw)
        return compiler._prepare_hosted_windows_nw02_digest_binary(scratch / "nw02", command=run)

    helper, _ = runner_budget.run_independent((("torus NW02", run_helper), ("torus CPU reader", run_reader)),
                                              max_workers=2, total=runner_budget.hosted_build_slots())
    return helper, reader, {"reader_sha256": hash_file(reader, 16 << 20),
                            "cl_sha256": hash_file(cl, 16 << 20), "link_sha256": hash_file(link, 16 << 20),
                            "reader_sources": {p: hash_file(ROOT/p, 4 << 20) for p in READER_SOURCES},
                            "reader_compile_flags": list(READER_FLAGS), "reader_defines": list(READER_DEFINES),
                            "reader_link_flags": list(READER_LINK), "sdk_headers": sdk_hashes,
                            "msvc_version": cl_link[2], "linker_version": cl_link[3], "sdk_version": cl_link[4]}


def source_plan(shape):
    import nw03_compiler as compiler
    import nw05_optimizer
    import nw06_retained
    from test_nw06_procedural_delivery import document

    neutral = document(torus=shape)
    neutral.settings.update(nw06_output_width="1920", nw06_output_height="1080")
    graph = compiler.emit_semantic_graph_text(neutral).encode("utf-8")
    incoming, errors = compiler.parse_graph_text(graph.decode("utf-8"))
    require(not errors and incoming is not None, "neutral source rejected")
    optimized = nw05_optimizer.optimize_graph(incoming)
    retained = optimized.materialize_document(apply_accepted_fusions=False)
    leaf = nw06_retained.lower_program(retained, extent=EXTENT)
    return graph, incoming, leaf


def key(shader):
    return (shader.hlsl_sha256, shader.entry_point, shader.target, shader.family, tuple(shader.thread_group))


def binding(expected, actual, label):
    require(expected == actual, "foreign compiled " + label)


def validate_body(raw, shader):
    import nw03_compiler as compiler
    parsed = compiler.validate_dxil_container(raw, allow_test_container=False, reject_debug_reflection=True)
    require(not parsed.get("is_test_container") and parsed.get("shader_model") == shader.target, "wrong real shader target")


def staged_source(shader):
    raw = shader.hlsl.encode("utf-8")
    require(0 < len(raw) <= HLSL_CAP and b"\r" not in raw and digest(raw) == shader.hlsl_sha256,
            "foreign or oversized LF shader")
    staged = shader.hlsl.replace("\n", "\r\n").encode("utf-8")
    require(len(staged) <= HLSL_CAP, "oversized staged CRLF shader")
    return staged


def regular_windows_attributes(attributes):
    # FILE_ATTRIBUTE_DIRECTORY, DEVICE, REPARSE_POINT; do not follow a
    # junction/symlink even if the target has an otherwise acceptable extent.
    require(not (attributes & (0x10 | 0x40 | 0x400)), "DXIL output is a directory, device or reparse point")


def open_windows_dxil(path):
    import ctypes as c
    from ctypes import wintypes as w
    import msvcrt

    class Attributes(c.Structure):
        _fields_ = [("attributes", w.DWORD), ("tag", w.DWORD)]

    kernel = c.WinDLL("kernel32", use_last_error=True)
    open_file = kernel.CreateFileW
    open_file.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD, c.c_void_p, w.DWORD, w.DWORD, w.HANDLE)
    open_file.restype = w.HANDLE
    info = kernel.GetFileInformationByHandleEx
    info.argtypes = (w.HANDLE, c.c_int, c.c_void_p, w.DWORD)
    info.restype = w.BOOL
    get_type = kernel.GetFileType
    get_type.argtypes = (w.HANDLE,)
    get_type.restype = w.DWORD
    close = kernel.CloseHandle
    close.argtypes = (w.HANDLE,)
    close.restype = w.BOOL
    # GENERIC_READ, share READ only (exclude any writer or deletion/rename),
    # OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT. No creation or fallback.
    handle = open_file(str(path), 0x80000000, 0x1, None, 3, 0x00200000, None)
    if handle in (None, c.c_void_p(-1).value):
        raise c.WinError(c.get_last_error())
    try:
        require(get_type(handle) == 1, "DXIL output is not a disk file")
        attributes = Attributes()
        if not info(handle, 9, c.byref(attributes), c.sizeof(attributes)):  # FileAttributeTagInfo
            raise c.WinError(c.get_last_error())
        regular_windows_attributes(attributes.attributes)
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        close(handle)
        raise
    return fd  # the CRT stream now owns the handle


@contextmanager
def hold_dxil(output):
    """Admit and pin actual zero-exit bytes before stock opens the path."""
    require(output.is_absolute() and output.parent.resolve() == output.parent and ordinary(output),
            "DXIL output is linked or outside the owned staging path")
    try:
        initial = output.lstat()
    except FileNotFoundError as exc:
        raise ValueError("DXIL output is missing after zero exit") from exc
    require(stat.S_ISREG(initial.st_mode) and initial.st_nlink == 1, "DXIL output is not an ordinary single-link file")
    require(0 < initial.st_size <= DXIL_CAP, "DXIL output is empty or over its cap")
    fd = (open_windows_dxil(output) if sys.platform == "win32" else
          os.open(output, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK))
    try:
        stream = os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise
    with stream:
        locked = os.fstat(stream.fileno())
        require(stat.S_ISREG(locked.st_mode) and locked.st_nlink == 1 and ordinary(output) and
                os.path.samestat(initial, locked) and os.path.samestat(output.lstat(), locked) and
                0 < locked.st_size == initial.st_size <= DXIL_CAP, "DXIL output identity or extent moved")
        yield stream, locked.st_size


def role_command(stock, run, exe, scratch, output, shader, staged, receipt, *, arm, role_id, lease, held):
    """Wrap one exact ordinary compiler role, leaving stock argv construction intact."""
    hlsl_file = output.with_suffix(".hlsl")
    folder = output.parent
    require(arm in ("a", "b") and type(role_id) is int and role_id > 0 and output.is_absolute() and
            folder.resolve() == folder and folder.is_relative_to(scratch) and output.name == f"raster-{role_id}.dxil",
            "unowned DXC staging paths")
    label = f"dxc-{arm}-{role_id}-{shader.entry_point}"
    flags = ["-T", shader.target, "-E", shader.entry_point, "-HV", "2021",
             "-O2", "-Qstrip_reflect", "-Qstrip_debug", "-Fo", output.name, hlsl_file.name]
    before = len(receipt)

    def transfer(argv, **kwargs):
        require(len(receipt) == before and list(argv) == [str(exe), *flags] and
                kwargs == {"capture_output": True, "text": True, "check": False, "cwd": str(folder)},
                "unexpected stock DXC command or duplicate")
        require(not os.path.lexists(output) and ordinary(output) and read(hlsl_file, HLSL_CAP) == staged,
                "pre-command staged source changed, missing or oversize")
        started = time.monotonic()
        result = run(label, argv, cwd=folder, timeout=DXC_COMMAND)
        row = {"arm": arm, "role_id": role_id, "entry": shader.entry_point, "target": shader.target,
               "argv": ["dxc.exe", *flags], "staged_sha256": digest(staged), "exit": result.returncode,
               "elapsed_seconds": round(time.monotonic() - started, 3)}
        receipt.append(row)
        if result.returncode == 0:
            try:
                # The stock compile caller uses Path.read_bytes after this
                # return; keep the deny-write/deny-delete handle until it
                # returns and the same held bytes are compared.
                held.append(lease.enter_context(hold_dxil(output)))
                row["dxil_bytes"] = held[0][1]
            except (OSError, ValueError) as error:
                print(f"FAIL ordinary torus {label} output custody: {error}", flush=True)
                raise
        return result  # do not replace the first nonzero result with a path error

    scoped = stock_subprocess(stock, transfer)
    def launch(dxc_bin, source, destination, *, target, entry_point, optimization, working_directory=None):
        require((dxc_bin, source, destination, target, entry_point, optimization, working_directory) ==
                (str(exe), hlsl_file, output, shader.target, shader.entry_point, "O2", folder),
                "role/target/options/cwd differ before stock launch")
        return scoped(dxc_bin, source, destination, target=target, entry_point=entry_point,
                      optimization=optimization, working_directory=working_directory)
    return launch


def digest_command(stock, run, helper):
    """Bound the stock canonical helper subprocess as well as its build/probe."""
    path, expected_hash = helper
    def transfer(argv, **kwargs):
        require(len(argv) == 3 and argv[:2] == [str(path), "digest"] and
                kwargs == {"capture_output": True, "text": True, "check": False,
                           "cwd": path.parent, "timeout": 30}, "unexpected native canonical request")
        graph = Path(argv[2])
        require(graph.is_absolute() and graph.parent == path.parent and graph.resolve() == graph and
                re.fullmatch(r"nw02-digest-[A-Za-z0-9_]+\.nwgraph", graph.name) and
                hash_file(path, 16 << 20) == expected_hash,
                "canonical graph/helper is foreign")
        read(graph, HLSL_CAP)
        return run("nw02-canonical", argv, cwd=path.parent, timeout=30)
    return stock_subprocess(stock, transfer)


def compile_arms(scratch, evidence, deadline, identity, exe, tool, reader):
    import nw03_compiler as compiler
    import nwp_package
    import nwp_retained
    import nwp_retained_procedural as recipe

    source = identity["source_sha"]
    seen = {}
    native = compiler.compile_generated_shader
    stock_run = compiler._run_dxc
    run_log = []
    arms = []
    actual = []
    def measured(path):
        require(path == str(exe), "unadmitted real DXC version caller")
        return tool["version"]  # parsed from the one bounded actual bootstrap probe above
    for tag, shape in ARMS:
        graph, _, leaf = source_plan(shape)
        roles = {r.shader_id: r for r in leaf.shaders}
        selected = roles[601]
        require(selected.generated.entry_point == ENTRY and selected.generated.target == "cs_6_0"
                and tuple(selected.generated.thread_group) == (64, 1, 1), "torus geometry role changed")
        job = scratch / tag
        job.mkdir()
        (job / "neutral.nwgraph").write_bytes(graph)
        expected = {key(r.generated): r.generated.hlsl for r in roles.values()}
        first_role = {}
        for role in leaf.shaders:
            first_role.setdefault(key(role.generated), role.shader_id)

        def captured(shader, output_path, **options):
            record = key(shader)
            require(expected.get(record) == shader.hlsl and options == {
                "dxc_executable": str(exe), "optimization": "O2", "allow_unpinned_dxc": False,
                "allow_test_payloads": False}, "unexpected stock compiler input")
            if record not in seen:
                require(len(seen) < 80, "too many real compile keys")
                staged = staged_source(shader)  # bound LF and CRLF before stock creates a file
                before = len(run_log)
                held = []
                with ExitStack() as lease:
                    scoped = role_command(stock_run, lambda phase, argv, **kw: command(deadline, phase, argv, **kw),
                                          exe, job, output_path, shader, staged, run_log, arm=tag,
                                          role_id=first_role[record], lease=lease, held=held)
                    with patch.object(compiler, "_run_dxc", scoped), patch.object(compiler, "query_dxc_version", measured):
                        got = native(shader, output_path, **options)
                    require(len(held) == 1 and len(run_log) == before + 1 and run_log[-1]["exit"] == 0 and
                            read(output_path.with_suffix(".hlsl"), HLSL_CAP) == staged, "wrong or missing scoped compile")
                    stream, size = held[0]
                    raw = stream.read(DXIL_CAP + 1)
                    require(len(raw) == size and raw == got["blob"] and
                            got["hlsl_sha256"] == digest(shader.hlsl.encode("utf-8")),
                            "preassembly DXIL or HLSL moved")
                    validate_body(raw, shader)
                seen[record] = (staged, got)
                deadline.remaining("validated " + shader.entry_point)
            return seen[record][1]

        live_refs(deadline, source)
        with patch.object(compiler, "compile_generated_shader", captured):
            report = compiler.compile_package(job / "neutral.nwgraph", job / "neutral.nwp",
                                              dxc_executable=str(exe), optimization="O2",
                                              allow_unpinned_dxc=False, allow_test_payloads=False)
        require(read(job / "neutral.nwgraph", HLSL_CAP) == graph, "authored source moved after export")
        require(report["source_graph"]["semantic_digest_test_identity"] is False, "non-native NW02 identity")
        package_bytes = read(job / "neutral.nwp", NWP_CAP)
        package = nwp_package.decode_package(package_bytes, allow_dev=False)
        require(package.flags & 1 and not nwp_package.check_release_leakage(package_bytes), "not an ordinary release package")
        bank, = nwp_retained.parse_ownership(package).banks
        require(bank.version == 12 and (bank.width, bank.height) == EXTENT, "wrong ordinary output extent")
        for r in package.shaders:
            want = roles[r.shader_id]
            binding(want.root_signature_id, r.root_signature_id, "root")
            binding(seen[key(want.generated)][1]["blob"], r.blob, "shader body")
        geometry, = (p for p in package.parameters if p.type == recipe.TYPE and
                     int.from_bytes(p.value[12:16], "little") == 0)
        owner, ordinal, assembly = recipe.decode(geometry.value)
        require(owner == bank.table and ordinal == 0 and assembly.parts[0].controls[:2] == shape
                and assembly.triangles == 1776, "wrong torus RPG1 owner/shape")
        row, = (r for r in package.shaders if r.shader_id == selected.shader_id)
        staged, result = seen[key(selected.generated)]
        body = result["blob"]
        validate_body(body, selected.generated)
        output = job / "roundtrip.nwp"
        result = command(deadline, "reader-" + tag, [reader, job / "neutral.nwp", output, "roundtrip"],
                         cwd=job, timeout=30)
        require(result.returncode == 0 and read(output, NWP_CAP) == package_bytes, "native CPU reader roundtrip")
        hlsl = selected.generated.hlsl.encode("utf-8")
        for suffix, payload in ((".nwgraph", graph), (".nwp", package_bytes), (".hlsl", hlsl), (".dxil", body)):
            (evidence / (tag + suffix)).write_bytes(payload)
        arms.append({"tag": tag, "shape": list(shape), "slot": row.shader_id, "root": row.root_signature_id,
                     "entry": row.entry_point, "target": row.target, "family": row.family,
                     "group": [row.thread_group_x,row.thread_group_y,row.thread_group_z],
                     "owner": owner, "ordinal": ordinal, "recipe_sha256": digest(geometry.value),
                     "graph_sha256": digest(graph), "hlsl_sha256": digest(hlsl), "staged_sha256": digest(staged),
                     "package_sha256": digest(package_bytes), "dxc_body_sha256": digest(body),
                     "canonical_source": report["source_graph"]["canonical_semantic_digest"],
                     "reader_stdout_sha256": digest(result.stdout.encode("utf-8"))})
        actual.append((row.blob, body))
    require(arms[0]["hlsl_sha256"] != arms[1]["hlsl_sha256"] and actual[0][1] != actual[1][1]
            and arms[0]["recipe_sha256"] != arms[1]["recipe_sha256"], "widened arms are not distinguishable")
    for (loaded, _), (_, foreign) in ((actual[0], actual[1]), (actual[1], actual[0])):
        try:
            binding(foreign, loaded, "crossed geometry body")
        except ValueError as exc:
            require(str(exc).endswith("foreign compiled crossed geometry body"), "wrong crossed failure")
        else:
            raise AssertionError("crossed actual Windows DXIL passed")
    require({n: hash_file(exe.with_name(n), 32 << 20) for n in DXC_MEMBERS} == tool["members"],
            "DXC rebind after compilation differs")
    require(len(run_log) == len(seen), "compile/receipt cardinality differs")
    return arms, len(seen), run_log


def locations():
    run, attempt = os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_RUN_ATTEMPT"]
    require(RUN.fullmatch(run) and attempt == "1", "invalid run or attempt")
    root = ROOT / "build"
    dest = root / "pr-focused/evidence/ordinary-torus-dxc"
    pending = root / f"torus-{run}-{attempt}.pending"
    require(all(p.resolve() == p and ordinary(p) for p in (root, dest.parent.parent, dest.parent, pending, dest)),
            "linked work/evidence path")
    return pending, dest


def worker(end):
    require(sys.platform == "win32", "only stock Windows Focused")
    import nw03_compiler as compiler
    from debris_retained_geometry import Deadline
    from focused_native_setup import seal

    now = time.monotonic()
    require(now < end <= now + WORK, "worker not under stock time envelope")
    deadline = Deadline(end, "ordinary torus owned child")
    identity = context(deadline)
    pending, dest = locations()
    require(not pending.exists() and not dest.exists(), "proof scratch not fresh")
    pending.mkdir(parents=True)
    evidence = pending / "sealed"
    evidence.mkdir()
    exe, tool = dxc_custody(deadline, identity)
    helper, reader, native = build_cpu_tools(pending, deadline)
    def run(phase, args, **kw):
        return command(deadline, phase, args, **kw)
    canonical = digest_command(compiler._native_nw02_digest, run, helper)
    with compiler._verified_nw02_executable(helper[0], helper[0].parent, expected_hash=helper[1], command=run):
        with patch.object(compiler, "_native_nw02_digest", canonical):
            arms, keys, commands = compile_arms(pending, evidence, deadline, identity, exe, tool, reader)
    require(hash_file(reader, 16 << 20) == native["reader_sha256"] and context(deadline) == identity,
            "reader, source or run moved before seal")
    info = {"schema": ROLE, "product_head": PRODUCT, "identity": identity, "extent": list(EXTENT),
            "claim": "Windows real DXC and CPU reader only; pending independent replay",
            "toolchain": tool, "native": native, "nw02_sha256": helper[1],
            "unique_compiled_keys": keys, "arms": arms, "role_commands": commands,
            "crossed_preassembly_rejections": 2}
    (evidence / "compile-observation.json").write_text(json.dumps(info, sort_keys=True, allow_nan=False)+"\n",
                                                      encoding="utf-8", newline="\n")
    seal(evidence, ROLE, identity, deadline)


def test_real_dxc_crossed_torus():
    require(sys.platform == "win32", "only stock Windows Focused")
    imports()
    from ci import bounded_build as stock
    from debris_retained_geometry import Deadline

    started = os.environ.get("NW_CI_FOCUSED_STARTED_MS", "")
    require(re.fullmatch(r"[0-9]{13}", started), "missing stock dispatch clock")
    age = time.time() - int(started) / 1000
    require(0 <= age and age + WORK + RETIRE + FINALIZE + UPLOAD <= JOB, "insufficient stock job budget")
    pending, dest = locations()
    require(not pending.exists() and not dest.exists(), "non-fresh Focused proof")
    end = time.monotonic() + WORK
    window = stock.Window(end, end + RETIRE, end + RETIRE, RETIRE)
    env = {k:v for k,v in os.environ.items()
           if k.upper() not in ("GH_TOKEN", "GITHUB_TOKEN", "GITHUB_PAT", "CL", "_CL_", "LINK", "_LINK_",
                            "GIT_ASKPASS", "SSH_ASKPASS", "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS")}
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "Never"
    reply = stock.run_command("ordinary-torus", [sys.executable, "-IB", __file__, "_owner_worker", str(end)],
                              cwd=ROOT, env=env, family=stock.BuildFamily(), window=window)
    require(reply.status == "succeeded" and reply.returncode == 0 and reply.safe_to_release,
            "proof child did not retire safely")
    finalize = Deadline(window.effective_hard_end + FINALIZE, "ordinary torus publication handoff")
    ready = pending / "sealed"
    members = finalize.call("verify retired evidence files", lambda: {p.name for p in ready.iterdir()})
    require(members == PAYLOAD and ordinary(ready) and all(ordinary(p) and p.is_file() for p in ready.iterdir()),
            "unexpected retired evidence inventory")
    finalize.call("create stock evidence parent", dest.parent.mkdir, parents=True, exist_ok=True)
    finalize.call("promote complete evidence atomically", ready.rename, dest)
    print("Ordinary torus candidate retained; exact successful stock receipt and offline replay required", flush=True)


def preflight():
    raw = "".join(f":100644 100644 {before} {after} M\0{p}\0" for p,(before,after) in FILES.items())
    helper = ":000000 100644 " + "0"*40 + " " + "a"*40 + " A\0" + PATH + "\0"
    require(pins(raw, helper, raw + helper) == "a"*40, "exact local roster")
    for label, fn in (
        ("stale", lambda: refs("b"*40 + "\t" + BRANCH + "\n" + "e"*40 + "\t" + MAIN + "\n", "b"*40)),
        ("foreign path", lambda: pins(raw, helper, raw+helper.replace(PATH, "tests/not-selected.py"))),
        ("stale product", lambda: pins(raw.replace(next(iter(FILES.values()))[1], "f"*40), helper, raw+helper)),
        ("duplicate", lambda: raw_delta(helper + helper)),
        ("truncated", lambda: raw_delta(helper[:-1])),
        ("wrong host binding", lambda: binding(b"wrong compiled control", b"positive", "crossed")),
    ):
        try:
            fn()
        except ValueError:
            pass
        else:
            raise AssertionError(label)
    print("portable source/selector/binding guards: 1 exact + 6 refusal; no hosted authority or DXIL")


if __name__ == "__main__":
    if sys.argv[1:] == ["--preflight"]:
        preflight()
    elif len(sys.argv) == 3 and sys.argv[1] == "_owner_worker":
        imports()
        worker(float(sys.argv[2]))
    else:
        raise SystemExit("use the exact stock Focused selector")
