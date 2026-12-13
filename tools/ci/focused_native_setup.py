"""Private Windows reader, compiler custody and closed focused evidence."""
from functools import partial
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import sys
import time

import bunt_raster_native as native
import common_reader_transfer as reader_proof
import debris_retained_geometry as guard
import development
import nw03_compiler as compiler
import payload
from production_distribution import object_json
from retained_geometry_native import bounded_file, elapsed
import runner_budget

ROOT = native.ROOT
SETUP_SECONDS = 480
CLEANUP_SECONDS = 20
COMMAND_POLL_SECONDS = 1
COMMAND_HEARTBEAT_SECONDS = 15
COMMAND_TAIL_BYTES = 2048
DXC_FILES = ("dxc.exe", "dxcompiler.dll", "dxil.dll")
BASE_INPUTS = ("CMakeLists.txt", "CMakePresets.json", "src", "tools", "schemas", "cmake", "shaders",
               "fixtures/graphs/golden-field-digests.json")
RUNTIME_HEADERS = ("compute_fixture_dxil.h", "display_fixture_dxil.h")
SETUP_FILES = {
    "bootstrap-provenance.json", "toolchain.json", "source-files.json", reader_proof.OBJECTS, "setup.json",
    "graphics-tools.log", "runtime-configure.log", "runtime-build.log", "reader-configure.log",
    "reader-build.log", "reader-CMakeCache.txt", "reader-CMakeCXXCompiler.cmake",
}


def need(condition, message):
    if not condition:
        raise ValueError("focused native setup: " + message)


def read(path):
    return object_json(bounded_file(path, 4 * 1024**2))


def focused_context(selector):
    context = development.context()
    need(sys.platform == "win32" and os.environ.get("GITHUB_JOB") == "focused-tests"
         and context["role"] == "focused-tests" and context["event"] == "workflow_dispatch"
         and context["source_sha"] == context["head_sha"]
         and re.fullmatch(r"[a-f0-9]{40}", context["base_sha"]),
         "authenticated focused Windows source required")
    need(selector in development.selectors(os.environ["FOCUSED_TESTS_JSON"]), "exact source selector required")
    return {**context, "selector": selector}


def command_notice(message):
    try:
        print(message, flush=True)
    except (OSError, ValueError):
        # A closed console does not supersede the child result or evidence.
        pass


def command_progress(log, stage, offset):
    # Read a bounded tail without changing the child's original evidence stream.
    try:
        with log.open("rb") as file:
            end = file.seek(0, os.SEEK_END)
            if end <= offset:
                return offset
            start = max(offset, end - COMMAND_TAIL_BYTES)
            file.seek(start)
            tail = file.read(end - start).decode("utf-8", errors="replace")
    except OSError:
        return offset
    if start > offset:
        command_notice(f"PROGRESS focused {stage} omitted_console_bytes={start - offset}")
    for line in tail.splitlines():
        command_notice(f"[{stage}] {line}")
    return end


def setup_command(work, cleanup, arguments, *, cwd, log, timeout=360, env=None):
    log = Path(log)
    stage = log.stem
    process = None
    argv = [str(arg) for arg in arguments]
    command = json.dumps(argv)
    started = time.monotonic()
    offset = None
    try:
        remaining = work.remaining("launch " + stage)
        command_notice(f"START focused {stage} work_seconds={min(timeout, remaining):.3f} argv={command}")
        with log.open("w", encoding="utf-8") as file:
            file.write(command + "\n")
            file.flush()
            offset = file.buffer.tell()
            process = subprocess.Popen(argv, cwd=cwd, env=env, stdout=file, stderr=subprocess.STDOUT)
            expires = min(work.expires, time.monotonic() + timeout)
            heartbeat = started + COMMAND_HEARTBEAT_SECONDS
            while True:
                left = expires - time.monotonic()
                if left <= 0:
                    raise subprocess.TimeoutExpired(argv, min(timeout, remaining))
                try:
                    code = process.wait(timeout=min(left, COMMAND_POLL_SECONDS))
                    break
                except subprocess.TimeoutExpired:
                    offset = command_progress(log, stage, offset)
                    now = time.monotonic()
                    if now >= heartbeat:
                        command_notice(f"PROGRESS focused {stage} elapsed={now - started:.3f}s log_bytes={offset}")
                        heartbeat = now + COMMAND_HEARTBEAT_SECONDS
            offset = command_progress(log, stage, offset)
            need(code == 0, f"{stage} exited {code}")
            work.remaining("finish " + stage)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        status = "timeout" if isinstance(error, subprocess.TimeoutExpired) else str(error)
        code = process.poll() if process is not None else None
        command_notice(f"FAIL focused {stage} elapsed={time.monotonic() - started:.3f}s "
                       f"exit={code} reason={status} argv={command}")
        raise
    finally:
        guard.cleanup_process(process, cleanup, {}, tree=True)
        if offset is not None:
            command_progress(log, stage, offset)
    command_notice(f"END focused {stage} elapsed={time.monotonic() - started:.3f}s exit=0")


def tracked_inputs(extra_inputs):
    return native.git(ROOT, "ls-files", "--", *BASE_INPUTS, *extra_inputs).splitlines()


def recorded_tools(bound, tools, *, reader_required=True):
    selected = bound["tools"]
    expected = {"nw02", "dxc", *DXC_FILES[1:]}
    if reader_required:
        expected.add("reader")
    need(set(selected) == expected, "incomplete checked tools")
    for key, name in zip(("dxc", *DXC_FILES[1:]), DXC_FILES, strict=True):
        need(selected[key] == tools["files"][name], "active compiler component differs: " + name)
    executable = PureWindowsPath(selected["dxc"]["path"])
    need(all(PureWindowsPath(selected[name]["path"]) == executable.with_name(name) for name in DXC_FILES[1:]),
         "checked DXC libraries are outside their executable distribution")
    for row in selected.values():
        need(set(row) == {"path", "sha256"} and re.fullmatch(r"[a-f0-9]{64}", row["sha256"]),
             "malformed active tool identity")
    return selected


def prepare_graphics_tools(directory, work, cleanup):
    powershell = (
        "$ErrorActionPreference = 'Stop'; "
        "$capability = Get-WindowsCapability -Online | "
        "Where-Object { $_.Name -like 'Tools.Graphics.DirectX*' } | Select-Object -First 1; "
        "if ($null -eq $capability) { throw 'Windows Graphics Tools unavailable' }; "
        "if ($capability.State -ne 'Installed') { Add-WindowsCapability -Online -Name $capability.Name }"
    )
    setup_command(work, cleanup, ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", powershell],
                  cwd=ROOT, log=directory / "graphics-tools.log")


def prepare_reader_runtime(directory, scratch, context, work, cleanup, *, minimal=False):
    bootstrap = Path(os.environ["RUNNER_TEMP"]) / "nw01-bootstrap-provenance.json"
    selected_dxc = shutil.which("dxc.exe")
    need(selected_dxc is not None, "pinned Windows DXC is missing")
    dxc = Path(selected_dxc).resolve()
    tools = work.call("verify pinned Windows tools", native.toolchain, ROOT, bootstrap, dxc, context["source_sha"])
    if not minimal:
        prepare_graphics_tools(directory, work, cleanup)
    run = partial(setup_command, work, cleanup)
    runtime = scratch / "runtime"
    targets = ("nw_offline_shaders", "nw_offline_display_shader") if minimal else ("nw_package_player_fixture",)
    run(["cmake", "--preset", "clang-cl-dev", "-B", runtime], cwd=ROOT, log=directory / "runtime-configure.log")
    run(["cmake", "--build", runtime, "--target", *targets, "nw_graph_cli",
         "--parallel", str(runner_budget.build_slots())], cwd=ROOT, log=directory / "runtime-build.log")
    return tools


def build_reader(directory, scratch, context, *, extra_inputs=(), qualify=None, setup_seconds=SETUP_SECONDS,
                 expires=None, prepared_runtime=None):
    started = time.monotonic() if prepared_runtime is None else prepared_runtime[0]
    end = started + setup_seconds
    if expires is not None:
        end = min(end, expires)
    work = guard.Deadline(end - CLEANUP_SECONDS, "focused private reader setup")
    cleanup = guard.Deadline(end, "focused setup retirement")
    run = partial(setup_command, work, cleanup)
    previous = native._command_deadline
    native._command_deadline = work.expires
    if prepared_runtime is None:
        directory.mkdir()
    try:
        bootstrap = Path(os.environ["RUNNER_TEMP"]) / "nw01-bootstrap-provenance.json"
        tools = (prepare_reader_runtime(directory, scratch, context, work, cleanup) if prepared_runtime is None
                 else prepared_runtime[1])
        dxc = Path(tools["files"]["dxc.exe"]["path"])
        slots = runner_budget.build_slots()
        runtime = scratch / "runtime"
        staging = scratch / "reader-evidence"
        staging.mkdir()
        try:
            reader = work.call("build one private proof reader", native.build_reader, ROOT, runtime, staging, tools,
                               build_slots=slots, run=run)
        finally:
            for name in ("reader-configure.log", "reader-build.log", "reader-CMakeCache.txt",
                         "reader-CMakeCXXCompiler.cmake"):
                if (staging / name).is_file():
                    shutil.copyfile(staging / name, directory / name)
        helper = runtime / "nw_graph_cli.exe"
        paths = {"reader": reader, "nw02": helper, "dxc": dxc,
                 **{name: dxc.with_name(name) for name in DXC_FILES[1:]}}
        active = {name: {"path": str(path), "sha256": native.digest(path)} for name, path in paths.items()}
        headers = {name: native.digest(runtime / "shaders/generated" / name) for name in RUNTIME_HEADERS}
        bound = {"identity": context, "tools": active, "slots": slots, "setup_seconds_limit": setup_seconds,
                 "runtime_headers": headers}
        recorded_tools(bound, tools)
        if prepared_runtime is None:
            with compiler._verified_nw02_executable(helper, runtime, expected_hash=active["nw02"]["sha256"]):
                work.remaining("verify private graph helper")
        else:
            need(active["nw02"] == prepared_runtime[2], "prepared private graph helper changed")
        native.save(directory / "toolchain.json", tools)
        shutil.copyfile(bootstrap, directory / "bootstrap-provenance.json")
        sources = work.call("hash tracked reader source", lambda: {
            name: native.digest(ROOT / name) for name in tracked_inputs(extra_inputs)})
        native.save(directory / "source-files.json", sources)
        native.save(directory / reader_proof.OBJECTS, work.call("bind tracked source Git objects",
                                                                 reader_proof.source_objects, sources))
        guard.verify_tools(active, work)
        if qualify is not None:
            bound["eligibility"] = work.call("observe reader eligibility", qualify, {key: dict(value) for key, value in active.items()},
                                                dict(sources), run, work)
        guard.verify_tools(active, work)
        for member, member_digest in (("toolchain.json", "toolchain_sha256"),
                                       ("source-files.json", "source_files_sha256"),
                                       ("bootstrap-provenance.json", "bootstrap_sha256")):
            bound[member_digest] = native.digest(directory / member)
        bound["setup_seconds"] = time.monotonic() - started
        guard.seal(directory / "setup.json", bound, cleanup)
        return bound, tools
    finally:
        native._command_deadline = previous


def seal(out, role, context, deadline):
    files = deadline.call("inventory focused evidence", payload.inventory, out)
    guard.seal(out / payload.FILE, {"role": role, "identity": context, "files": files}, deadline)


def receive(out, focused_receipt, role, selector, expected):
    receipt = read(focused_receipt)
    need(receipt["schema"] == "nodewerk-focused-tests-v1" and receipt["exit_code"] == 0
         and receipt["selection_failure"] is None and selector in receipt["requested"]
         and selector in receipt["collected"] and receipt["results"][selector] ==
         {"setup": "passed", "call": "passed", "teardown": "passed"}, "exact focused selector did not pass")
    context = {**receipt["identity"], "selector": selector}
    need(all(context.get(k) == v for k, v in expected.items())
         and context["role"] == "focused-tests" and context["event"] == "workflow_dispatch"
         and context["source_sha"] == context["head_sha"] == development.git(ROOT, "rev-parse", "HEAD")
         and context["tree"] == development.git(ROOT, "rev-parse", "HEAD^{tree}")
         and re.fullmatch(r"[a-f0-9]{40}", context["base_sha"])
         and all(re.fullmatch(r"[1-9][0-9]{0,19}", context[k]) for k in ("run_id", "run_attempt")),
         "foreign focused source or attempt")
    need(read(out / payload.FILE) == {"role": role, "identity": context, "files": payload.inventory(out)},
         "focused payload custody differs")
    return context


def verify_setup(directory, context, *, extra_inputs=(), setup_seconds=SETUP_SECONDS):
    need({p.name for p in directory.iterdir()} == SETUP_FILES, "private build evidence membership differs")
    bound, tools = read(directory / "setup.json"), read(directory / "toolchain.json")
    need(bound["identity"] == context and bound["setup_seconds_limit"] == setup_seconds
         and elapsed(bound["setup_seconds"], setup_seconds - CLEANUP_SECONDS)
         and type(bound["slots"]) is int and bound["slots"] > 0, "private setup timing or source differs")
    for name, field in (("toolchain.json", "toolchain_sha256"), ("source-files.json", "source_files_sha256"),
                        ("bootstrap-provenance.json", "bootstrap_sha256")):
        need(native.digest(directory / name) == bound[field], "changed private setup provenance: " + name)
    sources = read(directory / "source-files.json")
    need(set(sources) == set(tracked_inputs(extra_inputs))
         and read(directory / reader_proof.OBJECTS) == reader_proof.source_objects(sources),
         "private reader source closure differs")
    bootstrap = read(directory / "bootstrap-provenance.json")
    need(bootstrap["source_commit"] == context["source_sha"]
         and tools["bootstrap_sha256"] == bound["bootstrap_sha256"], "private bootstrap source differs")
    recorded_tools(bound, tools)
    need(set(bound["runtime_headers"]) == set(RUNTIME_HEADERS)
         and all(re.fullmatch(r"[a-f0-9]{64}", value) for value in bound["runtime_headers"].values()),
         "private generated runtime header inventory differs")
    cache = (directory / "reader-CMakeCache.txt").read_text(encoding="utf-8")
    for key, value in reader_proof.PROFILE.items():
        need(re.search(r"^" + re.escape(key) + r":[^=\n]+=" + re.escape(value) + r"$", cache, re.M) is not None,
             "private CMake reader profile changed: " + key)
    cmake = (directory / "reader-CMakeCXXCompiler.cmake").read_text(encoding="utf-8")
    configured = re.findall(r'^set\(CMAKE_CXX_COMPILER "([^";]+)"\)$', cmake, re.M)
    need(len(configured) == 1 and PureWindowsPath(configured[0]) == PureWindowsPath(tools["files"]["clang-cl.exe"]["path"]),
         "private reader compiler metadata differs")
    return bound, tools
