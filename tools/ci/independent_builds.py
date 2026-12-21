"""Current-source CI recipes for independent Windows build owners.

No arbitrary command or workflow input is accepted. All mutable build roots
are disjoint; runtime execution and receipt verification remain with the
existing workflow owners.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from ci import bounded_build
from ci.runner_budget import (OwnedBuilds, child_environment, hosted_build_slots,
                              run_independent, run_independent_owned)

NW02_CAPTURE_LIMIT = 64 * 1024  # per structured stream; not a command lifetime
NW02_OBSERVATION_LIMIT = 2048  # one bounded console line, never process output
NW02_OBSERVATION_PREFIX = "CI NW02 compile observation "
NW11_TARGETS = (
    "nw11_capability_probe", "nw11_common_baseline", "nw11_common_analytic",
    "nw11_fallback_common", "nw11_fallback_analytic", "nw11_optional_mesh", "nw11_optional_ray",
)
RUNTIME_NODES = (
    "tests/test_nw05_real_export.py::test_real_pe_export_is_byte_identical_in_clean_directories",
    "tests/test_nw05_real_export.py::test_unused_nw06_runtime_is_absent_from_legacy_real_pe",
    "tests/test_nw05_real_export.py::test_nw12_real_audio_and_silent_export_closure",
    "tests/test_nw09_review_fixes.py::test_real_generated_stateful_player_launches_with_link_metadata",
)


def tool(name):
    result = shutil.which(name)
    if not result:
        raise ValueError(f"missing pinned tool: {name}")
    return result


def command(args, slots, *, extra_env=None, profile=None, owner=None, family=None,
            name=None, phase="build"):
    env = child_environment(slots)
    if extra_env:
        env.update(extra_env)
    if profile:
        args = [sys.executable, "tools/ci/profile_command.py", "--exec", profile, *args]
    print("CI child command: " + subprocess.list2cmdline(args), flush=True)
    if owner is None:
        subprocess.run(args, cwd=ROOT, env=env, check=True)
    else:
        owner.call(f"{name}/{phase}", family, args, cwd=ROOT, env=env, phase=phase)


def _require_current_hosted_source(label):
    source = os.environ.get("CI_REVISION", "")
    if (os.environ.get("GITHUB_ACTIONS") != "true" or
            os.environ.get("NW_CI_CURRENT_BUILD_SCHEDULE") != "true" or
            not re.fullmatch(r"[a-f0-9]{40}", source)):
        raise ValueError(f"{label} requires the exact current hosted build route")
    return source


def _owned_recipe(bounds):
    if bounds is None:
        return None
    source = _require_current_hosted_source("owned builds")
    owner = OwnedBuilds(*bounds)
    captured = bytearray()

    def collect(chunk):
        room = 256 - len(captured)
        captured.extend(chunk[:room])
        if len(chunk) > room:
            raise ValueError("unexpected owned-build source response size")

    owner.call("owned-build/source", owner.family(), ["git", "rev-parse", "HEAD"],
               cwd=ROOT, env=child_environment(1), phase="source", emit=collect)
    if captured.strip() != source.encode("ascii"):
        raise ValueError("foreign exact revision for owned builds")
    return owner


def _run_recipe(tasks, label, *, owner, max_workers=None, total=None):
    if owner is None:
        return run_independent(tasks, max_workers=max_workers, total=total)
    return run_independent_owned([(name, label, action) for name, action in tasks],
                                 owner=owner, max_workers=max_workers, total=total).require_success()


def runtime_template(build, *, owner=None):
    target = "nw_procedural_image_player"
    if build.exists():
        raise ValueError(f"expected a fresh runtime template build: {build}")
    slots = hosted_build_slots()
    family = None if owner is None else owner.family()
    command(["cmake", "--preset", "clang-cl-release", "-B", str(build),
             f"-DNW_CI_SINGLE_LINK_TARGET={target}", f"-DNW_CI_SINGLE_LINK_THREADS={slots}"],
            slots, profile="generated.configure", owner=owner, family=family, name="runtime-template",
            phase="configure")
    command(["cmake", "--build", str(build), "--target", target, "--parallel", str(slots)],
            slots, profile="generated.player-build", owner=owner, family=family, name="runtime-template")


def shared_digest_environment():
    # Build once with the already admitted pinned MSVC helper path. Each
    # isolated child independently verifies source/hash and golden vectors.
    import nw03_compiler
    binary = nw03_compiler._ensure_windows_nw02_digest_binary()
    if binary is None:
        raise ValueError("the verified current-source NW-02 digest helper is unavailable")
    source = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    return _shared_digest_values(binary, digest, source)


def _shared_digest_values(binary, digest, source):
    print(f"CI shared NW-02 digest helper source={source} sha256={digest}", flush=True)
    return {"NW_CI_SHARED_DIGEST_HELPER": str(binary),
            "NW_CI_SHARED_DIGEST_SHA256": digest,
            "NW_CI_SHARED_DIGEST_SOURCE": source}


class _Nw02CompileObservation:
    """Path-free diagnostic for one stock generated-artifacts predecessor."""

    def __init__(self):
        self.commands = {}
        self.compile = None

    def begin(self, phase, start, window):
        if phase not in {"compile", "link", "golden"}:
            return {}
        command = bounded_build.CommandObservation(detailed=phase == "compile")
        self.commands[phase] = command
        if phase == "compile":
            self.compile = start, window
        return {"observation": command}

    def completed(self, phase, result):
        if phase == "compile":
            self.status = result.status
            self.first_fault = (result.primary.phase, result.primary.observed_at) if result.primary else (None, None)
            self.cleanup_faults = len(result.cleanup_faults)

    def publish(self):
        # Only after the runtime owner has unwound. Use the existing console
        # descriptor once, with no new file sink or retry. A direct write also
        # leaves no new pending Python buffer for shutdown to flush on failure.
        if self.compile is None:
            return
        try:
            wire = (NW02_OBSERVATION_PREFIX +
                    json.dumps(self.row(), separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")
            if len(wire) + 1 > NW02_OBSERVATION_LIMIT:  # possible Windows CRLF expansion
                return False
            written = os.write(sys.stdout.fileno(), wire)
            # Do not retry a short/failed write or give it proof semantics.
            return type(written) is int and written == len(wire)
        except Exception:
            # Telemetry is best effort, not an admission or result predicate.
            return False

    def row(self):
        start, window = self.compile
        trace = self.commands["compile"]

        def seconds(stamp):
            value = None if stamp is None else stamp - start
            return round(value, 6) if value is not None and 0 <= value <= 86400 else None

        def bounded_int(value, low=0):
            return value if type(value) is int and low <= value <= 0xffffffff else None

        def pipes(snapshot):
            return None if snapshot is None else {
                name: {"eof": eof, "reader_done": done, "reader_seconds": seconds(finished)}
                for name, (eof, done, finished) in zip(("stdout", "stderr"), snapshot, strict=True)
            }

        before = None
        if trace.before_retirement is not None:
            state, active, snapshot = trace.before_retirement
            before = {"last_observed_bootstrap": state, "last_active": bounded_int(active), "pipes": pipes(snapshot)}

        # Stock admission does not retain an identity for this working
        # directory. Do not follow a potentially replaced path after the
        # command, and do not infer object presence from the banner or exit.
        objects = {"nw_graph.obj": "unknown", "nw_graph_cli.obj": "unknown"}
        phase, when = getattr(self, "first_fault", (None, None))
        if phase not in (None, "admission", "work-deadline", "exit", "descendants-after-exit",
                         "retirement", "command", "live-output"):
            phase = "unknown"
        status = getattr(self, "status", None)
        return {
            "version": 1, "stage": "generated.nw02-predecessor.compile", "kind": "observation",
            "span": 1, "parent": None, "started_seconds": 0.0, "seconds": seconds(trace.retired_at),
            "status": status if status in ("succeeded", "failed", "cancelled", "not-started") else "unknown",
            "returncode": bounded_int(trace.exit_code, -(1 << 31)),
            "work_deadline_seconds": seconds(window.work_end),
            "hard_deadline_seconds": seconds(window.effective_hard_end),
            "first_fault": {"phase": phase, "seconds": seconds(when)},
            "cleanup_faults": bounded_int(getattr(self, "cleanup_faults", None)),
            "managed_bootstrap": {"created_seconds": seconds(trace.created_at), "admitted": trace.admitted,
                                  "gate_seconds": seconds(trace.admitted_at), "exit_seconds": seconds(trace.exit_at),
                                  "handle_closed": trace.bootstrap_handle_closed},
            "before_retirement": before, "last_active": bounded_int(trace.last_active),
            "first_nonzero_post_exit_members": bounded_int(trace.first_nonzero_post_exit_members),
            "known_idle_msvc_retire_requested": trace.known_idle_msvc_retire_requested,
            "tree_empty": trace.tree_empty, "pipes_after_retirement": pipes(trace.pipes),
            "object_status": objects,
            "link_admitted": "link" in self.commands and self.commands["link"].admitted,
            "golden_admitted": "golden" in self.commands and self.commands["golden"].admitted,
        }


class _Nw02Predecessor:
    """Explicit hosted admission only; never ambient or a new default."""

    def __init__(self, work_seconds, cleanup_seconds, *, parent=None, clock=time.monotonic, observation=None):
        if not all(math.isfinite(x) and x > 0 for x in (work_seconds, cleanup_seconds)):
            raise ValueError("invalid explicit NW-02 predecessor bounds")
        if parent is not None:
            clock = parent.clock
            # A larger predecessor reserve cannot extend its parent's hard
            # cutoff. Reduce work, never borrow retirement time or reset the
            # combined runtime owner's deadline at handoff.
            work_end = min(clock() + work_seconds, parent.work_end, parent.hard_end - cleanup_seconds)
            hard_end = parent.hard_end
        else:
            work_end = clock() + work_seconds
            hard_end = work_end + cleanup_seconds
        self.family = bounded_build.BuildFamily(clock=clock)
        self.work_end = work_end
        self.hard_end = min(work_end + cleanup_seconds, hard_end)
        if not math.isfinite(self.hard_end) or self.hard_end <= work_end:
            raise ValueError("unrepresentable absolute NW-02 predecessor bounds")
        self.cleanup = cleanup_seconds
        self.env = child_environment(1)
        self.observation = observation

    def call(self, phase, argv, *, cwd, timeout):
        name = f"nw02-predecessor/{phase}"
        start = self.family.clock()
        window_end = min(self.work_end, start + timeout)
        window = bounded_build.Window(window_end, window_end + self.cleanup,
                                      self.hard_end, self.cleanup)
        structured = phase not in {"compile", "link"}
        output = [bytearray(), bytearray()]
        overflow = [False, False]

        def sink(stream, chunk):
            if structured:
                room = NW02_CAPTURE_LIMIT - len(output[stream])
                output[stream].extend(chunk[:room])
                overflow[stream] |= len(chunk) > room
            else:
                console = (sys.stdout, sys.stderr)[stream].buffer
                console.write(chunk)
                console.flush()

        limit = max(0.0, window.work_end - start)
        print(f"START CI {name} work={limit:.3f}s cleanup={self.cleanup:.3f}s", flush=True)
        try:
            observed = self.observation
            optional = {}
            if observed is not None:
                try:
                    optional = observed.begin(phase, start, window)
                except Exception:
                    pass
            result = bounded_build.run_command(
                name, argv, cwd=cwd, env=self.env, family=self.family, window=window,
                emit=lambda chunk: sink(0, chunk), emit_stderr=lambda chunk: sink(1, chunk), **optional)
            if observed is not None:
                try:
                    observed.completed(phase, result)
                except Exception:
                    pass
            if result.status != "succeeded" or not result.safe_to_release:
                detail = result.primary.detail if result.primary is not None else result.status
                errors = "; ".join(result.cleanup_faults)
                raise ValueError(detail + (f"; secondary cleanup: {errors}" if errors else ""))
            if any(overflow):
                raise ValueError("NW-02 predecessor output exceeded its structured capture bound")
            stdout, stderr = output if structured else (result.tail, result.stderr_tail)
        except BaseException as exc:
            self.family.fail(name, "owner-command", str(exc))
            print(f"FAIL CI {name} elapsed={self.family.clock() - start:.3f}s", flush=True)
            raise
        print(f"RETIRED CI {name} exit={result.returncode} elapsed={self.family.clock() - start:.3f}s", flush=True)
        return subprocess.CompletedProcess(argv, result.returncode, stdout.decode("utf-8", "replace"),
                                           stderr.decode("utf-8", "replace"))

    def verify_checkout(self, expected, stage):
        source = self.call(f"source-{stage}", ["git", "rev-parse", "HEAD"], cwd=ROOT, timeout=30)
        if source.returncode or source.stdout.strip() != expected:
            raise ValueError("foreign exact revision for NW-02 predecessor")
        tracked = self.call(f"tracked-{stage}", ["git", "diff", "--quiet", "--no-ext-diff", expected, "--"],
                            cwd=ROOT, timeout=30)
        if tracked.returncode:
            raise ValueError("tracked NW-02 predecessor checkout differs from the planned revision")


def _bounded_shared_digest_environment(scratch, bounds, *, parent=None, observation=None):
    source = _require_current_hosted_source("bounded NW-02 predecessor")
    return prepare_shared_digest_for_checkout(scratch, bounds, source, parent=parent, observation=observation)


def prepare_shared_digest_for_checkout(scratch, bounds, source, *, parent=None, observation=None):
    """The caller authenticates its workflow route before opening this owner."""
    import nw03_compiler

    if os.environ.get("GITHUB_ACTIONS") != "true" or not re.fullmatch(r"[a-f0-9]{40}", source):
        raise ValueError("bounded NW-02 predecessor requires exact hosted Windows source")
    owner = _Nw02Predecessor(*bounds, parent=parent, observation=observation)
    root = scratch.resolve(strict=True) / "nw02-predecessor"
    began = owner.family.clock()
    print("START CI nw02-predecessor", flush=True)
    try:
        owner.verify_checkout(source, "before")
        binary, digest = nw03_compiler._prepare_hosted_windows_nw02_digest_binary(root, command=owner.call)
        owner.verify_checkout(source, "after")
        if (binary != root / "nw_graph_cli.exe" or binary.is_symlink() or not binary.is_file() or
                hashlib.sha256(binary.read_bytes()).hexdigest() != digest):
            raise ValueError("private NW-02 helper drifted before handoff")
        if owner.family.clock() >= owner.work_end:
            raise ValueError("NW-02 predecessor exhausted its work deadline before handoff")
    except BaseException as exc:
        owner.family.fail("nw02-predecessor", "handoff", str(exc))
        print(f"FAIL CI nw02-predecessor elapsed={owner.family.clock() - began:.3f}s", flush=True)
        # Never clean failed owned scratch or offer a helper to the worker pool.
        # The enclosing runner owns its disposal, including unconfirmed retirement.
        raise
    print(f"END CI nw02-predecessor verified elapsed={owner.family.clock() - began:.3f}s", flush=True)
    return _shared_digest_values(binary, digest, source)


def nw11(*, owner=None):
    cl, dxc, ninja = (tool(name) for name in ("cl.exe", "dxc.exe", "ninja.exe"))

    def arm(name, slots, family):
        directory = ROOT / "build" / name
        if directory.exists():
            raise ValueError(f"expected a fresh NW-11 build root: {directory}")
        command(["cmake", "-S", "src/nw11", "-B", str(directory), "-G", "Ninja",
                 "-DCMAKE_BUILD_TYPE=Release", f"-DCMAKE_CXX_COMPILER={cl}",
                 f"-DCMAKE_MAKE_PROGRAM={ninja}", f"-DNW11_DXC_EXECUTABLE={dxc}",
                 "-DNW_CI_NW11_BOUNDED_LINKS=ON"], slots, owner=owner, family=family,
                name=name, phase="configure")
        command(["cmake", "--build", str(directory), "--target", *NW11_TARGETS,
                 "--parallel", str(slots)], slots, owner=owner, family=family, name=name)

    _run_recipe([(name, lambda slots, family=None, name=name: arm(name, slots, family))
                 for name in ("nw11-experiments", "nw11-rebuild")], "nw11", owner=owner, max_workers=2)


def package_fixtures(*, owner=None):
    target = "nw_package_player_fixture"
    toolchain = ROOT / "cmake/toolchains/msvc-x64.cmake"

    def arm(mode, slots, family):
        directory = ROOT / "build" / f"nw08a-{mode}"
        if directory.exists():
            raise ValueError(f"expected a fresh package fixture build: {directory}")
        frozen = "ON" if mode == "frozen" else "OFF"
        command(["cmake", "-S", ".", "-B", str(directory), "-G", "Ninja",
                 f"-DCMAKE_TOOLCHAIN_FILE={toolchain}", "-DCMAKE_BUILD_TYPE=MinSizeRel",
                 "-DNW_BUILD_PROFILE=release", "-DNW_ENFORCE_PINNED_TOOLCHAIN=ON",
                 "-DNW_ENABLE_CRT_ELIMINATION_EXPERIMENT=OFF", "-DNW_USE_INBOX_UCRT=ON",
                 "-DNW07_CAPTURE_CONTROLS=OFF", f"-DNW05_FROZEN_EMBEDDED_SPECIALIZATION={frozen}",
                 f"-DNW_CI_SINGLE_LINK_TARGET={target}", f"-DNW_CI_SINGLE_LINK_THREADS={slots}"],
                slots, owner=owner, family=family, name=mode, phase="configure")
        command(["cmake", "--build", str(directory), "--target", target,
                 "--parallel", str(slots)], slots, owner=owner, family=family, name=mode)
        if not (directory / "staging/package_player/nw_package_player_fixture.exe").is_file():
            raise ValueError(f"missing package fixture: {mode}")

    _run_recipe([(mode, lambda slots, family=None, mode=mode: arm(mode, slots, family))
                 for mode in ("generic", "frozen")], "package-fixtures", owner=owner, max_workers=2)


def runtime_smoke(examples, dxc, *, helper_bounds=None, owned_bounds=None):
    if owned_bounds is not None and helper_bounds is None:
        raise ValueError("owned runtime workers require the bounded NW-02 predecessor")
    # All four pytest nodes run build-only with private scratch/build state.
    # Their named artifact destinations are distinct; the existing manifest,
    # payload seal and runtime consumer still check the complete bundle.
    for name in ("NW05_REAL_PLAYER_TEMPLATE", "NW05_RUNTIME_BUNDLE_OUTPUT",
                 "NW09_REAL_PLAYER_BUILD_OUTPUT", "NW09_REQUIRE_REAL_PLAYER"):
        if not os.environ.get(name):
            raise ValueError(f"missing runtime-smoke build environment: {name}")
    if os.environ.get("NW05_RUNTIME_BUNDLE_INPUT") or os.environ.get("NW09_REAL_PLAYER_RUNTIME_INPUT"):
        raise ValueError("runtime execution is not eligible for the build-only pool")
    scratch = Path(os.environ["RUNNER_TEMP"]) / "runtime-smoke-parallel"
    scratch.mkdir(exist_ok=False)
    staged = scratch / "examples"
    staged.mkdir()
    observation = (_Nw02CompileObservation() if owned_bounds is not None and
                   os.environ.get("GITHUB_JOB") == "generated-artifacts" else None)
    try:
        _runtime_builds(examples, dxc, scratch, staged, helper_bounds, owned_bounds, observation)
    finally:
        if observation is not None:
            observation.publish()


def _runtime_builds(examples, dxc, scratch, staged, helper_bounds, owned_bounds, observation):
    # The explicit runtime owner starts once, before the helper. The
    # predecessor must retire before worker admission; it and the pool spend
    # only the residue of that same absolute window.
    owner = _owned_recipe(owned_bounds)
    optional = {} if observation is None else {"observation": observation}
    shared = (shared_digest_environment() if helper_bounds is None
              else _bounded_shared_digest_environment(scratch, helper_bounds, parent=owner, **optional))
    if owner is not None and owner.clock() >= owner.work_end:
        raise ValueError("runtime owner work deadline before worker admission")
    import nw09_ci_examples

    def test(node, index, slots, family):
        xml = scratch / f"result-{index}.xml"
        command([sys.executable, "-m", "pytest", "-v", "-s", node,
                 "--basetemp", str(scratch / f"test-{index}"), "--junitxml", str(xml)],
                slots, extra_env=shared, profile=f"generated.pytest-{index}", owner=owner,
                family=family, name=node.split("::")[-1])
        cases = ET.parse(xml).getroot().findall(".//testcase")
        if (len(cases) != 1 or any(cases[0].find(tag) is not None
                                    for tag in ("failure", "error", "skipped"))):
            raise ValueError(f"required runtime build test did not pass exactly once: {node}")

    tasks = [(node.split("::")[-1], lambda slots, family=None, node=node, index=index:
              test(node, index, slots, family)) for index, node in enumerate(RUNTIME_NODES)]
    example_tasks = [
        (f"nw09-{name}", lambda slots, family=None, name=name: command(
            [sys.executable, "tools/ci/independent_builds.py", "engine-example",
             "--example", name, "--examples", str(staged), "--dxc", dxc],
            slots, extra_env=shared, profile=f"generated.nw09-{name}", owner=owner,
            family=family, name=f"nw09-{name}"))
        for name, _, _ in nw09_ci_examples.EXAMPLES
    ]
    # Start the expensive audio and export-reproducibility checks together;
    # next build the independent neutral examples rather than leaving a serial tail.
    tasks = [tasks[2], tasks[0], *example_tasks, tasks[1], tasks[3]]
    _run_recipe(tasks, "runtime-smoke", owner=owner, max_workers=2)
    nw09_ci_examples.publish_engine_examples(staged, examples)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipe", choices=("nw11", "package-fixtures", "runtime-template",
                                           "runtime-smoke", "engine-example"))
    parser.add_argument("--examples", type=Path)
    parser.add_argument("--example", choices=("particles", "feedback"))
    parser.add_argument("--build-root", type=Path)
    parser.add_argument("--dxc")
    parser.add_argument("--nw02-predecessor-window", type=float, nargs=2, metavar=("WORK_SECONDS", "CLEANUP_SECONDS"),
                        help="explicit current-route NW-02 predecessor bounds; no default activation")
    parser.add_argument("--owned-build-window", type=float, nargs=4,
                        metavar=("OWNER_WORK", "CONFIGURE_WORK", "BUILD_WORK", "CLEANUP"),
                        help="explicit current-route owner/command limits in seconds; no default activation")
    args = parser.parse_args()
    if args.owned_build_window is not None and (
            args.recipe == "engine-example" or
            (args.recipe == "runtime-smoke" and args.nw02_predecessor_window is None)):
        parser.error("owned build windows support NW-11, fixtures, runtime-template or runtime-smoke with a bounded predecessor")
    if args.nw02_predecessor_window is not None and args.recipe != "runtime-smoke":
        parser.error("--nw02-predecessor-window applies to runtime-smoke only")
    if os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true":
        parser.error("independent build recipes require hosted Windows")
    owner = None if args.recipe == "runtime-smoke" else _owned_recipe(args.owned_build_window)
    if args.recipe == "nw11":
        nw11(owner=owner)
    elif args.recipe == "package-fixtures":
        package_fixtures(owner=owner)
    elif args.recipe == "runtime-template":
        if args.build_root is None:
            parser.error("runtime-template requires --build-root")
        runtime_template(args.build_root, owner=owner)
    else:
        if args.examples is None or not args.dxc:
            parser.error("runtime-smoke/engine-example require --examples and --dxc")
        if args.recipe == "runtime-smoke":
            runtime_smoke(args.examples, args.dxc, helper_bounds=args.nw02_predecessor_window,
                          owned_bounds=args.owned_build_window)
        else:
            if not args.example or not os.environ.get("NW_CI_SHARED_DIGEST_HELPER"):
                parser.error("engine-example requires a named fixture and admitted shared digest helper")
            import nw09_ci_examples
            nw09_ci_examples.build_engine_example(
                args.example, player_template=Path(os.environ["NW05_REAL_PLAYER_TEMPLATE"]),
                dxc_executable=Path(args.dxc), staged_root=args.examples)


if __name__ == "__main__":
    main()
