"""Pinned host build helpers shared by independent offline CI export lanes."""
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from contextlib import ExitStack, contextmanager
from contextvars import copy_context
from pathlib import Path
from threading import Event
import hashlib
import os
import shutil
import subprocess

from ci import release_inputs, runner_budget
from ci.profiling import stage
from nw03_compiler import verified_parallel_digest_helper, _ci_shared_digest_binary
import nw05_export


def build_pinned_digest_helper(repo, template, dxc, private_root, *, reference=None):
    """Build the real graph CLI with the same pinned host toolchain as the release template."""
    source = nw05_export._cmake_build_root_from_template(template)
    entries = release_inputs.cache_entries(source)

    def require_tool(value, name):
        exe = Path(value)
        if not exe.is_absolute() or exe.name.lower() != name or not exe.is_file():
            raise ValueError(f"release template has no pinned absolute {name} executable")
        return exe

    def cache_value(key):
        return entries.get(key, ("", ""))[1]

    cmake = require_tool(cache_value("CMAKE_COMMAND"), "cmake.exe")
    ninja = require_tool(cache_value("CMAKE_MAKE_PROGRAM"), "ninja.exe")
    dxc = require_tool(dxc, "dxc.exe")
    vc = Path(os.environ.get("VCToolsInstallDir", ""))
    if not vc.is_absolute() or not vc.is_dir():
        raise ValueError("the pinned MSVC environment is not active")
    owned_bin = vc / "bin/Hostx64/x64"
    cxx_candidate = Path(cache_value("CMAKE_CXX_COMPILER"))
    link_candidate = Path(cache_value("CMAKE_LINKER"))
    cxx = require_tool(cxx_candidate if cxx_candidate.is_absolute() else owned_bin / "cl.exe", "cl.exe")
    link = require_tool(link_candidate if link_candidate.is_absolute() else cxx.parent / "link.exe", "link.exe")
    if cxx.resolve() != (owned_bin / "cl.exe").resolve() or link.resolve() != (owned_bin / "link.exe").resolve():
        raise ValueError("release compiler/linker does not belong to the selected pinned MSVC toolset")

    # Studio does not treat the shared CMake tree as immutable: earlier
    # reconstruction exports have changed its feature cache. An optional
    # reference comes from its independently authenticated release payload.
    expected = release_inputs.configuration(source) if reference is None else reference
    for key, exe in (("CMAKE_CXX_COMPILER", cxx), ("CMAKE_LINKER", link),
                     ("CMAKE_MAKE_PROGRAM", ninja), ("NW_DXC_EXECUTABLE", dxc)):
        with exe.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected["tools"][key]:
                raise ValueError(f"private NW-02 helper {key} disagrees with the verified release tools")

    # The producer's pinned helper has already passed source, payload and
    # local toolchain authentication. Preserve the private root and the
    # verified_parallel_digest_helper golden-vector/hash checks on each consumer.
    shared = _ci_shared_digest_binary()
    if shared is not None:
        executable = private_root / "nw_graph_cli.exe"
        shutil.copyfile(shared, executable)
        if hashlib.sha256(executable.read_bytes()).hexdigest() != os.environ["NW_CI_SHARED_DIGEST_SHA256"]:
            raise ValueError("shared graph digest copy changed")
        return executable

    # The tracked MSVC toolchain file resolves cl/link by name. Give it only the
    # already approved directories as the higher-priority candidates, and
    # verify the effective CMake settings / executables again before linking.
    env = dict(os.environ)
    priority = [str(p.parent) for p in (cxx, link, ninja, dxc, cmake)]
    env["PATH"] = os.pathsep.join([*dict.fromkeys(priority), env.get("PATH", "")])
    build = private_root / "build"
    subprocess.run([str(cmake), "--preset", "nw07-release", "-S", str(repo), "-B", str(build),
                    f"-DCMAKE_MAKE_PROGRAM:FILEPATH={ninja}", f"-DNW_DXC_EXECUTABLE:FILEPATH={dxc}"],
                   cwd=private_root, env=env, check=True, timeout=120)
    if release_inputs.configuration(build) != expected:
        raise ValueError("private NW-02 helper configuration disagrees with the verified release template")
    subprocess.run([str(cmake), "--build", str(build), "--target", "nw_graph_cli", "--parallel",
                    str(runner_budget.build_slots())],
                   cwd=private_root, env=env, check=True, timeout=240)
    return build / "nw_graph_cli.exe"


def pinned_digest_helper(repo, template, dxc, *, temporary_root=None, reference=None):
    def build(private_root):
        if reference is None:
            return build_pinned_digest_helper(repo, template, dxc, private_root)
        return build_pinned_digest_helper(repo, template, dxc, private_root, reference=reference)

    return verified_parallel_digest_helper(build, temporary_root=temporary_root)


@contextmanager
def controlled_exports(repo, template, dxc, helper_stage, *, build_jobs=None):
    """Use the verified helper and a detected or explicitly admitted child job cap."""
    if build_jobs is None:
        build_jobs = runner_budget.build_slots()
    with ExitStack() as stack:
        # Record helper admission without including the export workload in
        # its timing. Verification/cleanup still binds the entire scope.
        with stage(helper_stage):
            stack.enter_context(pinned_digest_helper(repo, template, dxc))
        with nw05_export.bounded_ci_native_build(build_jobs):
            yield


def bounded_exports(tasks, *, workers):
    """Run the same build batch on one or two workers, in stable result order."""
    if type(workers) is not int or workers not in (1, 2):
        raise ValueError("controlled build workers must be 1 or 2")
    if workers == 1:
        return [task() for task in tasks]
    stop = Event()

    def worker(task):
        if stop.is_set():
            return None
        try:
            return task()
        except BaseException:
            stop.set()
            raise

    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="native-export")
    try:
        # Copy per call: workers inherit the verified helper, child job cap
        # and thread-safe profiler, but no Context may be entered twice.
        futures = [pool.submit(copy_context().run, worker, task) for task in tasks]
        done, _ = wait(futures, return_when=FIRST_EXCEPTION)
        for future in futures:
            if future in done:
                future.result()
        return [future.result() for future in futures]
    finally:
        stop.set()
        # The caller cannot launch a proof or remove scratch until this drains,
        # including worker failure and interruption of the coordinating thread.
        pool.shutdown(wait=True, cancel_futures=True)
