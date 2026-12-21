"""Portable controls for the hosted build primitive (not Windows proof)."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext, redirect_stdout
from dataclasses import replace
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import sys
from threading import Event
import time
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

# Also allow focused execution without pytest or the portable collector.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from ci import bounded_build as build
from ci import bounded_build_smoke, independent_builds, runner_budget
import film_executable
import nodewerkc
import nw03_compiler as compiler
import nw09_ci_examples
import verify_nw01


class Child:
    def __init__(self, *, code=None, output=None):
        self.code = code
        self.output = output if output is not None else io.BytesIO()
        self.released = Event()
        self.terminated = Event()
        self.handle_closed = False

    def release_gate(self):
        self.released.set()

    def close_gate(self):
        pass

    def poll(self):
        return self.code

    def kill(self):
        self.code = 1
        self.terminated.set()

    def close_handle(self):
        assert self.code is not None
        self.handle_closed = True


class Job:
    def __init__(self, *, leak=False, never_empty=False, on_assign=None, on_terminate=None):
        self.leak = leak
        self.never_empty = never_empty
        self.on_assign = on_assign
        self.on_terminate = on_terminate
        self.child = None

    def assign(self, child):
        self.child = child
        if self.on_assign:
            self.on_assign()

    def active(self):
        return int(self.child.code is None or self.leak or self.never_empty)

    def terminate(self):
        self.child.kill()
        self.leak = False
        if self.on_terminate:
            self.on_terminate()

    def close(self):
        pass


def window(work=8.0, reserve=0.4):
    now = time.monotonic()
    return build.Window(now + work, now + work + reserve + 0.01,
                        now + work + reserve + 0.01, reserve)


def run(name, family, child, job=None, *, limits=None, emit=lambda _: None):
    return build._run(name, ["not-a-real-command"], None, None, family, limits or window(), emit,
                      job_factory=lambda: job or Job(), child_factory=lambda *_: child)


def test_same_family_active_peer_wakes_before_origin_cleanup():
    family, independent = build.BuildFamily(), build.BuildFamily()
    stalled = Child()
    cleanup_entered, release_cleanup = Event(), Event()

    def failing_cleanup():
        cleanup_entered.set()
        assert release_cleanup.wait(2)
        raise OSError("secondary cleanup fault")

    with ThreadPoolExecutor(max_workers=2) as pool:
        sibling = pool.submit(run, "stalled", family, stalled)
        try:
            assert stalled.released.wait(1)
            failing = pool.submit(run, "first", family, Child(code=7), Job(on_terminate=failing_cleanup))
            assert cleanup_entered.wait(1)
            assert stalled.terminated.wait(1)
            retired = sibling.result(timeout=1)
            assert retired.status == "cancelled" and retired.safe_to_release
            assert family.first_fault == retired.primary
            assert retired.primary.command == "first" and retired.primary.phase == "exit"
            assert retired.primary.detail == "command exited 7"
            assert run("healthy-Msvc", independent, Child(code=0)).status == "succeeded"
            queued = Child(code=0)
            assert run("queued", family, queued).status == "not-started"
            assert not queued.released.is_set()
        finally:
            release_cleanup.set()
        bad = failing.result(timeout=1)
    assert bad.status == "failed" and bad.returncode == 7
    assert bad.primary == retired.primary
    assert bad.cleanup_faults == ("terminate owned tree: secondary cleanup fault",)
    assert not bad.safe_to_release


def test_admission_race_and_failure_as_data_do_not_release_target():
    assigned, permit = Event(), Event()
    family, child = build.BuildFamily(), Child()

    def staged_assign():
        assigned.set()
        assert permit.wait(1)

    with ThreadPoolExecutor(max_workers=1) as pool:
        started = pool.submit(run, "Clang-next", family, child, Job(on_assign=staged_assign))
        try:
            assert assigned.wait(1)
            original = family.fail("Clang-a", "configure", "error returned as data")
            family.fail("Clang-b", "secondary", "cannot replace the first cause")
            assert family.first_fault == original
        finally:
            permit.set()
        result = started.result(timeout=1)
    assert result.status == "not-started" and not child.released.is_set()
    assert child.terminated.is_set() and result.safe_to_release
    assert result.primary == original


def test_assignment_failure_kills_bootstrap_without_gate_release():
    family, child = build.BuildFamily(), Child()

    def reject_assign():
        raise OSError("could not join the job")

    result = run("arm", family, child, Job(on_assign=reject_assign))
    assert result.status == "failed" and result.primary.phase == "admission"
    assert result.safe_to_release and child.handle_closed and child.terminated.is_set()
    assert not child.released.is_set()


def test_pinned_msvc_helper_identity_uses_windows_environment_casing():
    with TemporaryDirectory() as raw:
        root = Path(raw).resolve()
        tools = root / "bin" / "Hostx64" / "x64"
        tools.mkdir(parents=True)
        for name in ("cl.exe", "link.exe", "vctip.exe", "mspdbsrv.exe"):
            (tools / name).write_bytes(b"identity test")
        expected = frozenset(os.path.normcase(str(tools / name))
                             for name in ("vctip.exe", "mspdbsrv.exe"))
        env = {"GITHUB_ACTIONS": "true", "VCTOOLSINSTALLDIR": str(root), "PATH": str(tools)}
        with patch.object(build.shutil, "which", side_effect=lambda name, **_: str(tools / name)):
            assert build._hosted_msvc_helpers(env) == expected
            assert build._hosted_msvc_helpers({k.lower(): v for k, v in env.items()}) == expected
            assert not build._hosted_msvc_helpers({**env, "GITHUB_ACTIONS": "false"})
        with patch.object(build.shutil, "which", return_value=str(tools / "vctip.exe")):
            assert not build._hosted_msvc_helpers(env)


def test_zero_exit_with_leaked_descendant_is_not_a_pass():
    child = Child(code=0)
    result = run("arm", build.BuildFamily(), child, Job(leak=True), limits=window(0.15))
    assert result.status == "failed" and result.primary.phase == "descendants-after-exit"
    assert result.returncode == 0 and result.tree_empty and result.safe_to_release
    assert child.terminated.is_set() and child.handle_closed

    class ClassifiedHelperJob(Job):
        def retire_idle_msvc(self):
            self.terminate()
            return True

    # A specifically classified helper may retire only after the actual command
    # exited successfully; successful status still requires empty accounting.
    helper = Child(code=0)
    retired = run("msvc", build.BuildFamily(), helper, ClassifiedHelperJob(leak=True),
                  limits=window(3.0))
    assert retired.status == "succeeded" and retired.returncode == 0
    assert retired.tree_empty and retired.output_retired and retired.safe_to_release
    stubborn = run("msvc", build.BuildFamily(), Child(code=0),
                   ClassifiedHelperJob(leak=True, never_empty=True), limits=window(1.3, 0.1))
    assert stubborn.status == "failed" and not stubborn.safe_to_release


def test_unconfirmed_empty_tree_quarantines_even_if_bootstrap_exits_zero():
    child = Child(code=0)
    result = run("arm", build.BuildFamily(), child,
                 Job(leak=True, never_empty=True), limits=window(0.15, 0.1))
    assert result.status == "failed" and result.returncode == 0
    assert not result.tree_empty and not result.safe_to_release
    assert "owned tree retirement not confirmed" in result.cleanup_faults


def test_live_output_while_process_is_running_and_bounded_tail():
    read_fd, write_fd = os.pipe()
    emitted = Event()
    log = bytearray()

    def emit(chunk):
        log.extend(chunk)
        emitted.set()

    child = Child(output=os.fdopen(read_fd, "rb", buffering=0))
    with ThreadPoolExecutor(max_workers=1) as pool:
        awaiting = pool.submit(run, "compile", build.BuildFamily(), child, emit=emit)
        try:
            assert child.released.wait(1)
            initial = b"compile started\n"
            os.write(write_fd, initial)
            assert emitted.wait(1) and child.code is None
            assert log == initial
            expected = b"c" * (build.TAIL_BYTES + 50)
            assert os.write(write_fd, expected) == len(expected)
        finally:
            os.close(write_fd)
            child.code = 0
        result = awaiting.result(timeout=1)
    assert result.status == "succeeded" and result.safe_to_release
    assert result.tail == expected[-build.TAIL_BYTES:]
    assert log == initial + expected


def test_retirement_cutoff_is_failure_relative_and_capped_by_owner():
    owner_window = build.Window(10.0, 20.0, 15.0, 4.0)
    assert owner_window.retirement_end(None) == 15.0
    early = build.Fault("cause", "exit", "nonzero", 2.0)
    late = build.Fault("cause", "exit", "nonzero", 13.0)
    assert owner_window.retirement_end(early) == 6.0
    assert owner_window.retirement_end(late) == 15.0


def test_split_structured_stdout_never_reclassifies_stderr_as_stdout():
    child = Child(code=0, output=io.BytesIO(b"golden JSON stdout"))
    child.error_output = io.BytesIO(b"stderr diagnostic")
    stdout, stderr = bytearray(), bytearray()
    result = build._run("golden", ["unused"], None, None, build.BuildFamily(), window(),
                        stdout.extend, emit_stderr=stderr.extend,
                        job_factory=Job, child_factory=lambda *_: child)
    assert result.status == "succeeded" and result.safe_to_release
    assert stdout == result.tail == b"golden JSON stdout"
    assert stderr == result.stderr_tail == b"stderr diagnostic"
    for name, argv, code, accepted in (
            ("nw02-predecessor/link-banner", [r"C:\pinned\link.exe", "/?"], 1100, True),
            ("nw02-predecessor/link", [r"C:\pinned\link.exe", "/?"], 1100, False),
            ("nw02-predecessor/link-banner", [r"C:\pinned\link.exe", "/OUT:bad.exe"], 1100, False),
            ("nw02-predecessor/link-banner", [r"C:\pinned\link.exe", "/?"], 7, False),
            ("nw02-predecessor/link-banner", ["link.exe", "/?"], 1100, False)):
        result = build._run(name, argv, None, None, build.BuildFamily(), window(),
                            lambda _: None, job_factory=Job,
                            child_factory=lambda *_: Child(code=code))
        assert (result.status == "succeeded") is accepted
        assert result.safe_to_release


@contextmanager
def _mock_hosted(root, *, fail_phase=None, stderr_golden=False, wrong_checkout=False,
                 wrong_link_banner=False):
    stdout = (compiler.REPO_ROOT / "fixtures/graphs/golden-field-digests.json").read_bytes()
    source = "e" * 40
    binary_bytes = b"synthetic NW-02 helper test double"
    compiler_tool, linker_tool = root / "pinned/cl.exe", root / "pinned/link.exe"
    env = {"GITHUB_ACTIONS": "true", "NW_CI_CURRENT_BUILD_SCHEDULE": "true", "CI_REVISION": source,
           "RUNNER_TEMP": str(root), "NW05_REAL_PLAYER_TEMPLATE": "fixture",
           "NW05_RUNTIME_BUNDLE_OUTPUT": "fixture", "NW09_REAL_PLAYER_BUILD_OUTPUT": "fixture",
           "NW09_REQUIRE_REAL_PLAYER": "1"}
    calls = []

    def command(name, argv, *, cwd, env, family, window, emit, emit_stderr):
        phase = name.split("/")[-1]
        calls.append((phase, argv, cwd, window))
        if fail_phase == phase:
            fault = family.fail(name, "exit", f"injected {phase} failure")
            return build.Result("failed", 2, fault, ("owned tree retirement not confirmed",),
                                False, True, b"")
        if phase.startswith("source-"):
            emit(((("f" * 40) if wrong_checkout else source) + "\n").encode())
        elif phase.startswith("tracked-"):
            assert argv == ["git", "diff", "--quiet", "--no-ext-diff", source, "--"]
        elif phase == "cl-banner":
            assert argv == [str(compiler_tool), "/HELP"]
            emit_stderr(b"Microsoft (R) C/C++ Optimizing Compiler Version 19.44.35230 for x64\n")
        elif phase == "link-banner":
            assert argv == [str(linker_tool), "/?"]
            emit(b"Microsoft (R) Incremental Linker Version 14.44.35230.0\n"
                 if not wrong_link_banner else b"unexpected tool 14.44.35230.0\n")
        elif phase == "compile":
            assert argv[0] == str(compiler_tool) and "/c" in argv and "/MT" in argv
            assert str(compiler.REPO_ROOT / "src/graph/nw_graph.cpp") in argv
        elif phase == "link":
            assert argv[0] == str(linker_tool) and "/MACHINE:X64" in argv
            (cwd / "nw_graph_cli.exe").write_bytes(binary_bytes)
        elif phase == "golden":
            assert argv == [str(cwd / "nw_graph_cli.exe"), "field-digest"]
            (emit_stderr if stderr_golden else emit)(stdout)
        else:
            raise AssertionError(f"unexpected predecessor command {phase}")
        return build.Result("succeeded", 1100 if phase == "link-banner" else 0, None, (), True, True, b"")

    pool, publish = [], []
    with (patch.dict(os.environ, env, clear=True),
          patch.object(compiler, "_active_windows_digest_tools",
                       return_value=(compiler_tool, linker_tool, "19.44.35230", "14.44.35230.0")),
          patch.object(compiler, "_ci_shared_digest_binary", side_effect=AssertionError("foreign shared cache")),
          patch.object(build, "run_command", side_effect=command),
          patch.object(independent_builds, "run_independent", side_effect=lambda *a, **k: pool.append((a, k))),
          patch.object(nw09_ci_examples, "publish_engine_examples", side_effect=lambda *a: publish.append(a))):
        yield calls, pool, publish, binary_bytes


def test_runtime_smoke_admits_real_helper_entry_points_before_any_mocked_pool():
    with TemporaryDirectory() as raw:
        root = Path(raw).resolve()
        with _mock_hosted(root) as (calls, pool, publish, binary_bytes):
            independent_builds.runtime_smoke(root / "outputs", "dxc", helper_bounds=(90, 2))
        phases = [phase for phase, *_ in calls]
        assert phases == ["source-before", "tracked-before", "cl-banner", "link-banner", "compile",
                          "link", "golden", "source-after", "tracked-after"]
        cap = {row[3].owner_hard_end for row in calls}
        assert len(cap) == 1
        assert all(w.hard_end <= w.owner_hard_end and w.cleanup_reserve == 2 for _, _, _, w in calls)
        assert len(pool) == len(publish) == 1
        path = root / "runtime-smoke-parallel/nw02-predecessor/nw_graph_cli.exe"
        assert path.read_bytes() == binary_bytes
        tasks = pool[0][0][0]
        with patch.object(independent_builds, "command") as downstream:
            # One example is sufficient to check that proof-bearing variables
            # are handed to the scheduled workers, not stored globally.
            action = next(action for name, action in tasks if name.startswith("nw09-"))
            action(1)
        receipt = downstream.call_args.kwargs["extra_env"]
        assert receipt == {"NW_CI_SHARED_DIGEST_HELPER": str(path),
                           "NW_CI_SHARED_DIGEST_SHA256": sha256(binary_bytes).hexdigest(),
                           "NW_CI_SHARED_DIGEST_SOURCE": "e" * 40}


def test_predecessor_compile_or_link_fault_admits_no_pool_and_keeps_scratch():
    for phase in ("compile", "link"):
        with TemporaryDirectory() as raw:
            root = Path(raw).resolve()
            with _mock_hosted(root, fail_phase=phase) as (calls, pool, publish, _):
                try:
                    independent_builds.runtime_smoke(root / "outputs", "dxc", helper_bounds=(90, 2))
                except ValueError as exc:
                    assert f"injected {phase} failure" in str(exc)
                    assert "owned tree retirement not confirmed" in str(exc)
                else:
                    raise AssertionError("failed predecessor admitted the pool")
            assert calls[-1][0] == phase and not pool and not publish
            assert (root / "runtime-smoke-parallel/nw02-predecessor").is_dir()

    _check_stock_compile_observation()

def _check_stock_compile_observation():
    """Exercise exact runtime-smoke with simulated owned process/pipe clocks."""
    for case, job_name, sink in (
        ("success", "generated-artifacts", "full"),
        ("success", "legacy-native-producer", "full"),
        ("success", "generated-artifacts", "broken"),
        ("success", "generated-artifacts", "short"),
        ("success", "generated-artifacts", "oversize"),
        ("known-helper", "generated-artifacts", "full"),
        ("quiet", "generated-artifacts", "full"),
        ("zero-at-cutoff", "generated-artifacts", "full"),
        ("descendant", "generated-artifacts", "full"),
        ("pipe", "generated-artifacts", "full"),
        ("nonzero", "generated-artifacts", "full"),
        ("nonzero", "generated-artifacts", "broken"),
        ("nonzero", "generated-artifacts", "short"),
        ("nonzero", "legacy-native-producer", "full"),
    ):
        with TemporaryDirectory() as raw:
            root = Path(raw).resolve()
            profile = root / "ci-profile" / "generated.nw02-predecessor.jsonl"
            sentinel = b"existing retained file must not be changed"
            protected = profile.parent if sink == "broken" else root / "outside-ci-profile"
            protected.write_bytes(sentinel)
            if sink != "broken":
                profile.parent.mkdir()
                try:
                    profile.symlink_to(protected)
                except OSError:
                    os.link(protected, profile)
            descriptors = []

            class Console(io.StringIO):
                def fileno(self):
                    return 73  # a fake descriptor, never opened by the test

            def write(fd, wire):
                assert fd == 73 and type(wire) is bytes
                descriptors.append(wire)
                if sink == "broken":
                    raise BrokenPipeError("fixture optional console failure")
                return len(wire) - int(sink == "short")

            now = [100.0]
            clock = lambda: now[0]

            def elapse(duration):
                now[0] += duration

            phases, readers, terminated, pool = [], [], [], []
            passing = case in {"success", "known-helper"}
            work = 1.5 if case == "known-helper" else .25
            with _mock_hosted(root) as (_, _, published, _):
                original = build.run_command
                owner = runner_budget.OwnedBuilds(8, 2, 4, .125, clock=clock)

                class Reader:
                    """Timestamped fixed-state pipe; no real waits or child shell."""
                    def __init__(self, _pipe, _emit, _clock, _error):
                        self.done = self
                        self.eof = False
                        self.finished_at = None
                        self.error = None
                        self.tail = b"fixture compiler tail must not be copied"
                        readers.append(self)
                        if case not in {"quiet", "pipe", "descendant", "zero-at-cutoff", "known-helper"}:
                            self.close()

                    def close(self):
                        self.eof = True
                        self.finished_at = clock()

                    def is_set(self):
                        return self.finished_at is not None

                    def wait(self, duration):
                        elapse(duration)
                        return self.is_set()

                def windows(name, argv, *, cwd, env, family, window, emit, emit_stderr=None, observation=None):
                    phase = name.split("/")[-1]
                    phases.append(name)
                    if name == "owned-build/source":
                        emit(b"e"*40+b"\n")
                        return build.Result("succeeded", 0, None, (), True, True, b"")
                    if phase != "compile":
                        result = original(name, argv, cwd=cwd, env=env, family=family, window=window,
                                          emit=emit, emit_stderr=emit_stderr)
                        if observation is not None:
                            assert phase in {"link", "golden"} and not observation.detailed
                            observation.admitted = True
                        return result

                    assert window.work_end == 100.0+work and window.effective_hard_end == 100.125+work
                    assert (observation is not None) == (job_name == "generated-artifacts")
                    child = Child(code=7 if case == "nonzero" else None if case in {"quiet", "zero-at-cutoff"} else 0)
                    child.error_output = io.BytesIO()
                    if case == "zero-at-cutoff":
                        def poll():
                            if clock() >= window.work_end and not child.terminated.is_set():
                                child.code = 0
                            return child.code
                        child.poll = poll

                    # Metadata fixtures do not imply the native files are complete.
                    (cwd / "nw_graph.obj").write_bytes(b"partial-or-complete metadata example")
                    if passing:
                        (cwd / "nw_graph_cli.obj").write_bytes(b"second metadata example")

                    def cleanup():
                        terminated.append(clock())
                        if case == "nonzero":
                            raise OSError("injected secondary retirement fault")
                        for reader in readers:
                            reader.close()

                    class KnownHelperJob(Job):
                        def retire_idle_msvc(self):
                            self.terminate()
                            return True

                    job = (KnownHelperJob if case == "known-helper" else Job)(
                        leak=case in {"descendant", "known-helper"}, on_terminate=cleanup)
                    with (patch.object(build, "_Output", Reader),
                          patch.object(build.time, "sleep", side_effect=elapse),
                          patch.object(family, "wait", side_effect=elapse)):
                        return build._run(name, argv, cwd, env, family, window, emit,
                            emit_stderr=emit_stderr, observation=observation,
                            job_factory=lambda: job,
                            child_factory=lambda *_: child)

                def workers(tasks, role, **_):
                    assert role == "runtime-smoke" and tasks and not descriptors
                    pool.append(role)

                argv = ["independent_builds.py", "runtime-smoke", "--examples", str(root / "output"), "--dxc", "dxc",
                        "--nw02-predecessor-window", str(work), ".125",
                        "--owned-build-window", "8", "2", "4", ".125"]
                oversized = (patch.object(independent_builds._Nw02CompileObservation, "row",
                                          return_value={"fixture": "x"*independent_builds.NW02_OBSERVATION_LIMIT})
                             if sink == "oversize" else nullcontext())
                with (patch.dict(os.environ, {"GITHUB_JOB":job_name}), oversized,
                      patch.object(independent_builds, "os", SimpleNamespace(name="nt", environ=os.environ, write=write)),
                      patch.object(sys, "argv", argv), patch.object(sys, "stdout", Console()),
                      patch.object(independent_builds, "OwnedBuilds", return_value=owner),
                      patch.object(independent_builds, "_run_recipe", side_effect=workers),
                      patch.object(build, "run_command", side_effect=windows)):
                    try:
                        independent_builds.main()
                    except ValueError as exc:
                        assert not passing
                        error = str(exc)
                        expected = {"quiet":"command exceeded work deadline",
                                    "zero-at-cutoff":"command exceeded work deadline",
                                    "descendant":"job still has active members after command exit",
                                    "pipe":"stdout retirement not confirmed within cutoff",
                                    "nonzero":"command exited 7; secondary cleanup: terminate owned tree: "
                                              "injected secondary retirement fault"}
                        assert error.startswith(expected[case]), error
                    else:
                        assert passing
                assert bool(pool) == bool(published) == passing
            assert phases[0] == "owned-build/source"
            assert ("nw02-predecessor/link" in phases) == ("nw02-predecessor/golden" in phases) == passing
            if case in {"quiet", "zero-at-cutoff", "descendant"}:
                assert terminated == [100.25]
            assert protected.read_bytes() == sentinel
            if sink != "broken":
                assert profile.read_bytes() == sentinel and profile.samefile(protected)
            if job_name != "generated-artifacts" or sink == "oversize":
                assert not descriptors
                continue
            # Failed or partial descriptor output is attempted only once and
            # the success/primary-error assertions above remain authoritative.
            wire, = descriptors
            prefix = independent_builds.NW02_OBSERVATION_PREFIX.encode("ascii")
            assert len(wire) + 1 <= independent_builds.NW02_OBSERVATION_LIMIT and wire.count(b"\n") == 1
            assert wire.startswith(prefix)
            assert str(root).encode() not in wire and b"fixture compiler tail" not in wire
            row = json.loads(wire.removeprefix(prefix))
            assert row["stage"] == "generated.nw02-predecessor.compile"
            assert row["work_deadline_seconds"] == work and row["hard_deadline_seconds"] == work+.125
            assert row["link_admitted"] == row["golden_admitted"] == passing
            assert row["managed_bootstrap"]["admitted"]
            assert row["managed_bootstrap"]["created_seconds"] == row["managed_bootstrap"]["gate_seconds"] == 0
            assert row["object_status"] == {"nw_graph.obj": "unknown", "nw_graph_cli.obj": "unknown"}
            if case in {"quiet", "zero-at-cutoff"}:
                assert row["before_retirement"]["last_observed_bootstrap"] == ("running" if case == "quiet" else "exited")
                assert not row["before_retirement"]["pipes"]["stdout"]["eof"]
                assert row["first_fault"] == {"phase":"work-deadline", "seconds":.25}
                assert row["returncode"] == (1 if case == "quiet" else 0)
                assert row["managed_bootstrap"]["exit_seconds"] == .25
            elif case == "descendant":
                assert row["first_fault"]["phase"] == "descendants-after-exit"
                assert row["before_retirement"]["last_observed_bootstrap"] == "exited"
                assert row["before_retirement"]["last_active"] == 1
            elif case == "pipe":
                assert row["first_fault"]["phase"] == "retirement"
                assert row["before_retirement"]["last_active"] == row["last_active"] == 0
                assert not row["pipes_after_retirement"]["stdout"]["reader_done"]
            elif case == "nonzero":
                assert row["first_fault"]["phase"] == "exit" and row["cleanup_faults"] == 1
            else:
                assert row["status"] == "succeeded" and row["returncode"] == row["last_active"] == 0
                assert row["tree_empty"] and row["pipes_after_retirement"]["stderr"]["eof"]
                assert row["known_idle_msvc_retire_requested"] == (case == "known-helper")
                assert row["first_nonzero_post_exit_members"] == (1 if case == "known-helper" else None)



def test_runtime_smoke_rejects_stderr_only_golden_and_wrong_checkout():
    for options, final_phase, error in (
            ({"stderr_golden": True}, "golden", "did not return golden field digests"),
            ({"wrong_checkout": True}, "source-before", "foreign exact revision"),
            ({"wrong_link_banner": True}, "link-banner", "requires the exact pinned x64 MSVC toolchain")):
        with TemporaryDirectory() as raw:
            root = Path(raw).resolve()
            with _mock_hosted(root, **options) as (calls, pool, publish, _):
                try:
                    independent_builds.runtime_smoke(root / "outputs", "dxc", helper_bounds=(90, 2))
                except (ValueError, compiler.CompilerError) as exc:
                    assert error in str(exc)
                else:
                    raise AssertionError("bad predecessor admitted the pool")
            assert calls[-1][0] == final_phase and not pool and not publish


def test_runtime_smoke_default_does_not_activate_the_explicit_hosted_bounds():
    with TemporaryDirectory() as raw:
        root = Path(raw).resolve()
        with (_mock_hosted(root) as (calls, pool, publish, _),
              patch.object(independent_builds, "shared_digest_environment", return_value={"legacy": "1"}) as legacy):
            independent_builds.runtime_smoke(root / "outputs", "dxc")
        assert legacy.call_count == len(pool) == len(publish) == 1
        assert not calls and not (root / "runtime-smoke-parallel/nw02-predecessor").exists()


def test_owned_pool_preserves_healthy_family_and_never_ends_failure_as_data():
    owner = runner_budget.OwnedBuilds(12, 4, 8, 0.3)
    entered, first_failure = Event(), Event()
    callbacks = []

    def offender(slots, family):
        assert slots == 2 and entered.wait(1)
        callbacks.append("offender")
        family.fail("clang-a/configure", "exit", "exact configure failure")
        first_failure.set()
        return ("fixture", OSError("old error-as-data path"))

    def active_sibling(slots, family):
        assert slots == 2
        callbacks.append("active")
        entered.set()
        assert family.wait(1)
        return "raw retired result cannot promote"

    def healthy(slots, family):
        assert slots == 2 and first_failure.wait(1) and family.first_fault is None
        callbacks.append("healthy")
        return "healthy independent evidence"

    out = io.StringIO()
    with redirect_stdout(out):
        report = runner_budget.run_independent_owned(
            [("clang-a", "Clang", offender), ("clang-b", "Clang", active_sibling),
             ("clang-c", "Clang", lambda *_: callbacks.append("must-not-launch")),
             ("msvc-a", "MSVC", healthy)], owner=owner, total=4, max_workers=2)
    assert [arm.status for arm in report.arms] == ["failed", "cancelled", "not-started", "succeeded"]
    assert report.arms[-1].value == "healthy independent evidence"
    assert report.arms[0].fault == report.arms[1].fault == report.arms[2].fault
    assert "must-not-launch" not in callbacks
    assert "END CI build clang-" not in out.getvalue()
    assert "FAIL CI build clang-a" in out.getvalue() and "CANCEL CI build clang-b" in out.getvalue()
    try:
        report.require_success()
    except RuntimeError as exc:
        assert "exact configure failure" in str(exc)
    else:
        raise AssertionError("failed family was masked by successful independent evidence")


@contextmanager
def _mock_owned_recipe(root, *, fail_phase=None, foreign=False):
    revision = "d" * 40
    env = {"GITHUB_ACTIONS": "true", "NW_CI_CURRENT_BUILD_SCHEDULE": "true", "CI_REVISION": revision}
    calls = []

    def bounded(name, argv, *, cwd, env, family, window, emit=None, **_):
        calls.append((name, argv, family, window, env[runner_budget.ENV]))
        if name == "owned-build/source":
            assert argv == ["git", "rev-parse", "HEAD"]
            emit((("f" * 40 if foreign else revision) + "\n").encode())
        elif name == fail_phase:
            fault = family.fail(name, "exit", f"injected {name}")
            return build.Result("failed", 1, fault, (), True, True, b"")
        elif name in {"generic/build", "frozen/build"}:
            output = Path(argv[argv.index("--build") + 1]) / "staging/package_player"
            output.mkdir(parents=True)
            (output / "nw_package_player_fixture.exe").write_bytes(b"fixture")
        elif "--junitxml" in argv:
            xml = Path(argv[argv.index("--junitxml") + 1])
            xml.write_text("<testsuite><testcase/></testsuite>", encoding="ascii")
        return build.Result("succeeded", 0, None, (), True, True, b"")

    with (patch.dict(os.environ, env),
          patch.object(independent_builds, "ROOT", root),
          patch.object(independent_builds, "tool", side_effect=lambda name: str(root / name)),
          patch.object(runner_budget, "hosted_build_slots", return_value=4),
          patch.object(independent_builds, "hosted_build_slots", return_value=4),
          patch.object(build, "run_command", side_effect=bounded)):
        yield calls


def test_owned_nw11_and_fixtures_use_actual_recipe_argv_and_one_owner():
    for method, arms, target in (
            (independent_builds.nw11, ("nw11-experiments", "nw11-rebuild"), "nw11_capability_probe"),
            (independent_builds.package_fixtures, ("generic", "frozen"), "nw_package_player_fixture")):
        with TemporaryDirectory() as raw:
            root = Path(raw).resolve()
            with _mock_owned_recipe(root) as calls:
                method(owner=independent_builds._owned_recipe((60, 9, 17, 3)))
            assert calls[0][0] == "owned-build/source"
            by_name = {row[0]: row for row in calls[1:]}
            assert set(by_name) == {f"{arm}/{phase}" for arm in arms for phase in ("configure", "build")}
            assert len({id(row[2]) for row in by_name.values()}) == 1
            assert len({row[3].owner_hard_end for row in calls}) == 1
            for arm in arms:
                configured, built = by_name[f"{arm}/configure"], by_name[f"{arm}/build"]
                assert "-B" in configured[1] and target in built[1]
                assert configured[3].work_end < built[3].work_end
                assert built[1][-2:] == ["--parallel", "2"] and built[-1] == "2"


def test_owned_runtime_paths_preserve_template_profile_and_wait_for_predecessor():
    with TemporaryDirectory() as raw:
        root = Path(raw).resolve()
        fixtures = {"RUNNER_TEMP": str(root), "NW05_REAL_PLAYER_TEMPLATE": "fixture",
                    "NW05_RUNTIME_BUNDLE_OUTPUT": "fixture", "NW09_REAL_PLAYER_BUILD_OUTPUT": "fixture",
                    "NW09_REQUIRE_REAL_PLAYER": "1"}
        with (_mock_owned_recipe(root) as calls,
              patch.dict(os.environ, fixtures),
              patch.object(independent_builds, "_bounded_shared_digest_environment",
                           side_effect=lambda *_, **__: calls.append(("predecessor",)) or {"NW02_TEST": "admitted"}),
              patch.object(nw09_ci_examples, "publish_engine_examples") as published):
            independent_builds.runtime_template(root / "template",
                                               owner=independent_builds._owned_recipe((60, 9, 17, 3)))
            assert [row[0] for row in calls] == ["owned-build/source", "runtime-template/configure",
                                                "runtime-template/build"]
            assert "generated.configure" in calls[1][1] and "generated.player-build" in calls[2][1]
            calls.clear()
            independent_builds.runtime_smoke(root / "examples", "dxc", helper_bounds=(90, 2),
                                            owned_bounds=(60, 9, 17, 3))
            assert [row[0] for row in calls[:2]] == ["owned-build/source", "predecessor"]
            assert len(calls[2:]) == len(independent_builds.RUNTIME_NODES) + len(nw09_ci_examples.EXAMPLES)
            assert all(row[0].endswith("/build") for row in calls[2:])
            assert all("tools/ci/profile_command.py" in row[1] for row in calls[2:])
            assert all(row[4] == "2" for row in calls[2:])
            published.assert_called_once()


def test_owned_route_rejects_foreign_checkout_and_never_launches_failing_configure_build():
    with TemporaryDirectory() as raw:
        root = Path(raw).resolve()
        with _mock_owned_recipe(root, foreign=True) as calls:
            try:
                independent_builds._owned_recipe((60, 9, 17, 3))
            except ValueError as exc:
                assert "foreign exact revision" in str(exc)
            else:
                raise AssertionError("foreign checkout admitted")
            assert [row[0] for row in calls] == ["owned-build/source"]
        with _mock_owned_recipe(root, fail_phase="nw11-experiments/configure") as calls:
            try:
                independent_builds.nw11(owner=independent_builds._owned_recipe((60, 9, 17, 3)))
            except RuntimeError as exc:
                assert "injected nw11-experiments/configure" in str(exc)
            else:
                raise AssertionError("failed configuration admitted")
            assert "nw11-experiments/build" not in {row[0] for row in calls}


def test_nw01_fixture_failure_as_data_stops_only_its_actual_family():
    # One measured slot makes queued-path behavior deterministic; the A1/A3
    # controls exercise active sibling teardown separately.
    revision = "a" * 40
    with TemporaryDirectory() as raw:
        root = Path(raw).resolve()
        calls = []

        def windows(name, argv, *, cwd, env, family, window, emit=None, **_):
            calls.append((name, argv, env[runner_budget.ENV]))
            if name.startswith("nw01-fixtures/checkout-"):
                assert argv[:3] == ["git", "-C", str(root)]
                if argv[3] == "rev-parse":
                    emit((revision + "\n").encode())
            elif name == "repro-clean-a/configure":
                (root / "build/repro-clean-a").mkdir(parents=True)
                fault = family.fail(name, "exit", "exact clang configure failure")
                return build.Result("failed", 7, fault, ("owned tree retirement not confirmed",),
                                    False, True, b"")
            return build.Result("succeeded", 0, None, (), True, True, b"")

        out = io.StringIO()
        with (patch.dict(os.environ, {"CI_REVISION": revision}), redirect_stdout(out),
              patch.object(runner_budget, "hosted_build_slots", return_value=1),
              patch.object(build, "run_command", side_effect=windows)):
            prepared = verify_nw01._prepare_hosted_fixture_builds(
                root, "cmake", owner=runner_budget.OwnedBuilds(50, 8, 20, 1))

        assert all(slots == "1" for _, _, slots in calls)
        actual = {name for name, *_ in calls if not name.startswith("nw01-fixtures/checkout-")}
        assert actual == {"repro-clean-a/configure",
                          *(f"{arm}/{phase}" for phase in ("configure", "build") for arm in
                            ("msvc-release-ltcg-clean-a", "msvc-release-ltcg-clean-b", "msvc-debug-symbols"))}
        assert len([name for name, *_ in calls if name.startswith("nw01-fixtures/checkout-")]) == 6
        names = prepared.outcomes
        assert names["repro-clean-a"]["status"] == "failed"
        assert names["repro-clean-a"]["cleanup_faults"] == ["owned tree retirement not confirmed"]
        assert names["repro-clean-b"]["status"] == names["clang-cl-debug-symbols"]["status"] == "not-started"
        assert names["repro-clean-b"]["causal_arm"] == "repro-clean-a/configure"
        assert all(item["status"] == "succeeded" for item in names.values() if item["family"] == "MSVC")
        assert "END CI build repro-clean-a" not in out.getvalue()
        assert "FAIL CI build repro-clean-a" in out.getvalue()
        assert (root / "build/repro-clean-a").is_dir()
        try:
            verify_nw01._require_prepared(prepared, root / "build/repro-clean-a")
        except ValueError as exc:
            assert "exact clang configure failure" in str(exc)
        else:
            raise AssertionError("failed family fixture was admitted")
        verify_nw01._require_prepared(prepared, root / "build/msvc-release-ltcg-clean-a")


def test_owned_nw01_retained_debug_evidence_is_not_reported_as_skipped():
    states = {"clang-cl-debug-symbols": {"status": "succeeded", "reason": None}}
    evidence = verify_nw01._debug_not_attested(
        verify_nw01._OwnedFixtureBuilds({}, states), "clang-cl-debug-symbols", "release pair failed")
    assert evidence["built"] and evidence["build_status"] == "succeeded"
    assert not evidence["passed"] and "skipped" not in evidence
    assert "built before dependent attestation stopped" in evidence["reason"]
    prior = verify_nw01._debug_not_attested({}, "clang-cl-debug-symbols", "release pair failed")
    assert prior == {"passed": False, "reason": "Skipped because release pair failed"}


def test_whole_film_cmake_default_keeps_existing_runner_and_opt_in_owns_both_phases():
    with TemporaryDirectory() as raw:
        root = Path(raw).resolve()
        target = root / "build"
        configure = ["cmake", "--preset", "nw07-release", "-B", str(target)]
        compile = ["cmake", "--build", str(target), "--parallel", "3"]
        with patch.object(film_executable, "_run") as legacy:
            film_executable._configure_and_build(configure, compile, cwd=root, build=target, jobs=3,
                                                 bounds=None, quarantine=[])
        assert [x.args[0] for x in legacy.call_args_list] == [configure, compile]
        phases = []
        family = build.BuildFamily()

        def run(name, actual_family, argv, *, cwd, env, phase):
            assert actual_family is family and cwd == root
            assert env[runner_budget.ENV] == "3"
            assert (target / film_executable._OWNED_CMAKE_MARKER).is_file()
            phases.append((name, phase, argv))

        bounds = (100, 8, 30, 2)
        with (patch.object(film_executable, "_owned_film_owner", return_value=(SimpleNamespace(call=run), family)),
              patch.object(film_executable, "_run", side_effect=AssertionError("unowned execution"))):
            film_executable._configure_and_build(configure, compile, cwd=root, build=target, jobs=3,
                                                 bounds=bounds, quarantine=[])
        assert phases == [("whole-film/configure", "configure", configure), ("whole-film/build", "build", compile)]
        assert not (target / film_executable._OWNED_CMAKE_MARKER).exists()


def test_whole_film_link_preserves_old_outputs_and_keeps_unconfirmed_owned_stage():
    for retired in (False, True):
        with TemporaryDirectory() as raw:
            root = Path(raw).resolve()
            original = root / "player.exe"
            original.write_bytes(b"old executable")
            assets = root / "player.export"
            assets.mkdir()
            (assets / "composition.json").write_text("old metadata", encoding="ascii")
            family = build.BuildFamily()
            calls = []

            def run(name, actual_family, argv, *, cwd, env, phase):
                calls.append((name, phase))
                fault = family.fail(name, "exit", "exact CMake failure")
                result = build.Result("failed", 2, fault, (), retired, retired, b"")
                raise runner_budget.BoundedCommandFailure(result)

            def export(graph, output, **_):
                output.mkdir()
                (output / "film.nwp").write_bytes(b"not yet linked")
                return SimpleNamespace(report={"package_file": "film.nwp"})

            with (patch.object(film_executable, "_check_windows"),
                  patch.object(film_executable.nw05_export, "export_graph", side_effect=export),
                  patch.object(film_executable.nw03_compiler, "resolve_dxc", return_value=root / "dxc"),
                  patch.object(film_executable, "_owned_film_owner",
                               return_value=(SimpleNamespace(call=run), family))):
                try:
                    film_executable.link(root / "test.nwgraph", original, assets, build_directory=root / "shared",
                                         export_options={}, report_path=None, owned_build_bounds=(90, 8, 30, 2))
                except film_executable.nw05_export.ExportError as exc:
                    assert "exact CMake failure" in str(exc)
                else:
                    raise AssertionError("failed CMake path replaced an artifact")
            assert calls == [("whole-film/configure", "configure")]
            assert bool(list(root.glob(".film-link-*"))) == (not retired)
            marker = root / "shared" / film_executable._OWNED_CMAKE_MARKER
            assert marker.exists() == (not retired)
            if not retired:
                try:
                    film_executable._check_build_quarantine(root / "shared")
                except film_executable.nw05_export.ExportError as exc:
                    assert "quarantined" in str(exc)
                else:
                    raise AssertionError("unretired shared directory was readmitted")
            assert original.read_bytes() == b"old executable"
            assert (assets / "composition.json").read_text(encoding="ascii") == "old metadata"


def test_whole_film_owned_option_rejects_non_executable_output():
    with TemporaryDirectory() as raw:
        out, err = io.StringIO(), io.StringIO()
        graph = film_executable.ROOT / "fixtures/whole_film/signal.nwgraph"
        with redirect_stdout(out), patch.object(sys, "stderr", err):
            code = nodewerkc.main(["export", str(graph), str(Path(raw) / "film.nwp"),
                                   "--film-owned-build-window", "100", "8", "30", "2"])
    assert code == 1 and "--film-owned-build-window requires a whole-film .exe output" in err.getvalue()


def test_runtime_workers_get_only_the_residue_after_bounded_helper():
    for expired in (False, True):
        now = [100.0]
        clock = lambda: now[0]
        owner = runner_budget.OwnedBuilds(10, 4, 8, 2, clock=clock)
        caps = []

        def windows(name, argv, *, cwd, env, family, window, **_):
            caps.append((name, window))
            return build.Result("succeeded", 0, None, (), True, True, b"")

        def prepare(scratch, bounds, *, parent):
            assert parent is owner
            helper = independent_builds._Nw02Predecessor(*bounds, parent=parent)
            assert helper.work_end == 109.0 and helper.hard_end == owner.hard_end == 112.0
            now[0] = 108.75
            helper.call("golden", ["helper"], cwd=scratch, timeout=30)
            if expired:
                now[0] = 110.0
            return {"verified": "helper"}

        def dispatch(tasks, recipe, *, owner, **_):
            assert recipe == "runtime-smoke" and tasks
            owner.call("runtime/worker", owner.family(), ["worker"], cwd=Path("."),
                       env=runner_budget.child_environment(1), phase="build")

        with TemporaryDirectory() as raw:
            root = Path(raw).resolve()
            env = {"RUNNER_TEMP": str(root), "NW05_REAL_PLAYER_TEMPLATE": "fixture",
                   "NW05_RUNTIME_BUNDLE_OUTPUT": "fixture", "NW09_REAL_PLAYER_BUILD_OUTPUT": "fixture",
                   "NW09_REQUIRE_REAL_PLAYER": "1"}
            with (patch.dict(os.environ, env),
                  patch.object(independent_builds, "_owned_recipe", return_value=owner),
                  patch.object(independent_builds, "_bounded_shared_digest_environment", side_effect=prepare),
                  patch.object(independent_builds, "_run_recipe", side_effect=dispatch) as pool,
                  patch.object(nw09_ci_examples, "publish_engine_examples") as published,
                  patch.object(build, "run_command", side_effect=windows)):
                try:
                    independent_builds.runtime_smoke(root / "examples", "dxc", helper_bounds=(90, 3),
                                                    owned_bounds=(10, 4, 8, 2))
                except ValueError as exc:
                    assert expired and "before worker admission" in str(exc)
                else:
                    assert not expired
                assert pool.call_count == published.call_count == int(not expired)
        assert [name for name, _ in caps] == (["nw02-predecessor/golden"] if expired else
                                                ["nw02-predecessor/golden", "runtime/worker"])
        helper_window = caps[0][1]
        assert helper_window.work_end - 108.75 == 0.25
        if not expired:
            worker_window = caps[1][1]
            assert worker_window.work_end - 108.75 == 1.25
            assert worker_window.owner_hard_end == helper_window.owner_hard_end == 112.0


def test_nw01_postcheck_diff_or_deadline_keeps_arm_evidence_but_refuses_attestation():
    for timeout in (False, True):
        revision = "0" * 40
        diffs = 0

        def windows(name, argv, *, cwd, env, family, window, emit=None, **_):
            nonlocal diffs
            if name == "nw01-fixtures/checkout-rev-parse":
                emit((revision + "\n").encode())
            elif name == "nw01-fixtures/checkout-diff":
                diffs += 1
                if diffs == 2:
                    if timeout:
                        reason = "post checkout timed out"
                        fault = family.fail(name, "work-deadline", reason)
                        return build.Result("failed", 1, fault, (), True, True, b"")
                    emit(b"tools/verify_nw01.py\n")
            elif name == "repro-clean-a/configure":
                fault = family.fail(name, "exit", "earlier Clang configure fault")
                return build.Result("failed", 7, fault, (), True, True, b"")
            return build.Result("succeeded", 0, None, (), True, True, b"")

        with TemporaryDirectory() as raw:
            root = Path(raw).resolve()
            with (patch.dict(os.environ, {"CI_REVISION": revision}),
                  patch.object(runner_budget, "hosted_build_slots", return_value=1),
                  patch.object(build, "run_command", side_effect=windows)):
                retained = verify_nw01._prepare_hosted_fixture_builds(
                    root, "cmake", owner=runner_budget.OwnedBuilds(45, 8, 18, 1))
            status = retained.summary()
            assert not status["passed"] and diffs == 2
            assert status["first_arm_fault"] == {"command": "repro-clean-a/configure",
                                                 "phase": "exit", "reason": "earlier Clang configure fault"}
            assert status["checkout_failure"] == ("post checkout timed out" if timeout else
                                                  "Uncommitted authored build inputs cannot establish reproducibility")
            assert status["arms"]["repro-clean-a"]["status"] == "failed"
            assert status["arms"]["repro-clean-b"]["status"] == "not-started"
            assert all(item["status"] == "succeeded" for item in status["arms"].values() if item["family"] == "MSVC")
            for arm, expected in (("repro-clean-a", "earlier Clang configure fault"),
                                  ("msvc-release-ltcg-clean-a", "unverified checkout after fixture pool")):
                try:
                    verify_nw01._require_prepared(retained, root / "build" / arm)
                except ValueError as exc:
                    assert expected in str(exc)
                else:
                    raise AssertionError("post-check failure admitted unverified fixture bytes")


def test_zero_exit_close_handle_fault_wakes_family_before_blocked_output_sink():
    class BadJob(Job):
        def close(self):
            assert sink_entered.wait(1)
            raise OSError("CloseHandle failed")

    sink_entered, release_sink = Event(), Event()
    family, stalled = build.BuildFamily(), Child()
    complete = Child(code=0, output=io.BytesIO(b"pending output"))

    def block_sink(chunk):
        sink_entered.set()
        release_sink.wait(5)

    with ThreadPoolExecutor(max_workers=2) as pool:
        sibling = pool.submit(run, "stalled", family, stalled)
        try:
            assert stalled.released.wait(1)
            origin = pool.submit(run, "zero-exit", family, complete, BadJob(), emit=block_sink,
                                 limits=window(8, 0.3))
            assert stalled.terminated.wait(1)
            assert family.first_fault.phase == "retirement"
            assert family.first_fault.detail == "close job: CloseHandle failed"
            queued = Child(code=0)
            assert run("queued", family, queued).status == "not-started" and not queued.released.is_set()
            owner_result = origin.result(timeout=1)
            assert owner_result.returncode == 0 and owner_result.status == "failed"
            assert not owner_result.safe_to_release
            assert "stdout retirement not confirmed within cutoff" in owner_result.cleanup_faults
            assert sibling.result(timeout=1).primary == owner_result.primary
        finally:
            release_sink.set()


def test_stderr_pump_fault_is_latched_before_blocked_stdout_in_drain_order():
    sink_entered, release_sink = Event(), Event()
    family, stalled = build.BuildFamily(), Child()
    complete = Child(code=0, output=io.BytesIO(b"pending output"))
    complete.error_output = io.BytesIO(b"stderr")

    def block_sink(chunk):
        sink_entered.set()
        release_sink.wait(5)

    def failed_sink(chunk):
        assert sink_entered.wait(1)
        raise OSError("stderr sink failed")

    def run_split():
        return build._run("zero-exit", ["unused"], None, None, family, window(8, 0.3),
                          block_sink, emit_stderr=failed_sink, job_factory=Job,
                          child_factory=lambda *_: complete)

    with ThreadPoolExecutor(max_workers=2) as pool:
        sibling = pool.submit(run, "stalled", family, stalled)
        try:
            assert stalled.released.wait(1)
            origin = pool.submit(run_split)
            assert stalled.terminated.wait(1)
            assert family.first_fault.phase == "live-output"
            assert family.first_fault.detail == "stderr: stderr sink failed"
            owner_result = origin.result(timeout=1)
            assert owner_result.status == "failed" and not owner_result.safe_to_release
            assert "stdout retirement not confirmed within cutoff" in owner_result.cleanup_faults
            assert sibling.result(timeout=1).primary == owner_result.primary
        finally:
            release_sink.set()


def test_windows_smoke_context_binds_portable_admission_to_exact_focus_attempt():
    source, tree, base = "a" * 40, "b" * 40, "c" * 40
    ref = "refs/heads/dot/control"
    context = {"role": "focused-tests", "repository": "Bateriusz/nodewerk", "source_sha": source,
               "head_sha": source, "base_sha": base, "source_ref": ref, "run_id": "51", "run_attempt": "2",
               "pr_number": 225}
    env = {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": ref,
           "GITHUB_REPOSITORY": "Bateriusz/nodewerk", "GITHUB_SHA": source, "GITHUB_RUN_ID": "51",
           "GITHUB_RUN_ATTEMPT": "2", "NW_CI_CONTEXT": json.dumps(context)}
    def git(_, *args):
        return {("rev-parse", "HEAD"): source, ("rev-parse", "HEAD^{tree}"): tree,
                ("ls-files", "--error-unmatch", "--", *bounded_build_smoke.CONTROL_FILES):
                    "\n".join(bounded_build_smoke.CONTROL_FILES)}.get(args, "")

    with patch.object(bounded_build_smoke, "_git", side_effect=git):
        actual = bounded_build_smoke.identity(Path("."), source, env)
        assert actual["tree"] == tree and actual["run_attempt"] == "2"
        assert actual["host_scope"] == "hosted-windows-focused-control"
        for bad in ({"GITHUB_RUN_ATTEMPT": "3"}, {"GITHUB_EVENT_NAME": "pull_request"},
                    {"GITHUB_REF": "refs/heads/foreign"}, {"GITHUB_SHA": base},
                    {"NW_CI_CONTEXT": json.dumps({**context, "head_sha": base})}):
            try:
                bounded_build_smoke.identity(Path("."), source, {**env, **bad})
            except ValueError as exc:
                assert "authorized PR Focused Tests attempt" in str(exc)
            else:
                raise AssertionError("Windows smoke admitted a foreign run or checkout")
        local = bounded_build_smoke.identity(Path("."), source, {})
        assert local == {"source": source, "tree": tree, "host_scope": "local-windows-control"}


def test_windows_smoke_contract_requires_all_lifetime_observations_and_first_fault():
    first = build.Fault("first-failure", "exit", "command exited 7", 8.0)
    successful = build.Result("succeeded", 0, None, (), True, True, b"")
    samples = {
        "normal": bounded_build_smoke.Observation(live_count=3, live_at=1.0, zero_at=1.5,
                                                  close_at=1.6, returned_at=1.8, hard_end=85.0,
                                                  result=successful),
        "stalled": bounded_build_smoke.Observation(
            active_before_terminate=3, zero_at=8.5, close_at=8.6, returned_at=8.75, work_end=75, hard_end=85.0,
            result=build.Result("cancelled", 1, first, (), True, True, b"")),
        "first-failure": bounded_build_smoke.Observation(
            zero_at=8.2, close_at=8.3, returned_at=8.4, hard_end=85.0,
            result=build.Result("failed", 7, first, (), True, True, b"")),
        "independent": bounded_build_smoke.Observation(zero_at=8.8, close_at=8.9, returned_at=9.0,
                                                       hard_end=85.0, result=successful),
    }
    pool = runner_budget.OwnedReport((
        runner_budget.Arm("stalled", "dependent", "cancelled", fault=first),
        runner_budget.Arm("first-failure", "dependent", "failed", fault=first),
        runner_budget.Arm("queued", "dependent", "not-started", fault=first),
        runner_budget.Arm("independent", "peer", "succeeded"),
    ))
    with TemporaryDirectory() as raw:
        scratch = Path(raw)
        (scratch / "independent-ran").touch()
        evidence = bounded_build_smoke._validate(samples, pool, list(samples), scratch)
        assert evidence["first_fault"]["exit_code"] == 7
        assert evidence["stalled_ordinary_seconds_remaining"] == 67.0
        assert evidence["stalled_seconds_to_zero"] == 0.5
        assert evidence["stalled_seconds_to_close"] == 0.6
        assert evidence["stalled_seconds_to_return"] == 0.75
        assert evidence["stalled_retirement_cutoff_seconds"] == 10.0
        assert evidence["zero_before_close"] == sorted(samples)
        for key, fields in (
                ("normal", {"live_at": 1.7}),
                ("stalled", {"active_before_terminate": 2}),
                ("stalled", {"zero_at": 19.0, "close_at": 20.0, "returned_at": 20.1}),
                ("stalled", {"close_at": 29.0, "returned_at": 29.1}),
                ("stalled", {"returned_at": 19.0}),
                ("stalled", {"returned_at": 8.55}),
                ("stalled", {"hard_end": 8.7}),
                ("stalled", {"work_end": 32.0}),
                ("independent", {"zero_at": None})):
            try:
                bounded_build_smoke._validate({**samples, key: replace(samples[key], **fields)},
                                              pool, list(samples), scratch)
            except ValueError:
                pass
            else:
                raise AssertionError(f"accepted absent or late mandatory observation: {key}: {fields}")
        (scratch / "queued-ran").touch()
        try:
            bounded_build_smoke._validate(samples, pool, list(samples), scratch)
        except ValueError:
            pass
        else:
            raise AssertionError("queued target launch passed the smoke")


def test_windows_smoke_has_no_posix_substitute_and_focus_is_explicit_only():
    root = Path(__file__).resolve().parents[1]
    run = root / "tests" / "focused_windows_bounded_build_smoke.py"
    assert run.is_file() and not run.name.startswith("test_")
    with patch.object(bounded_build_smoke.sys, "platform", "linux"):
        try:
            bounded_build_smoke.run("a" * 40, str(root))
        except ValueError as exc:
            assert "actual x64 Windows Python required" in str(exc)
        else:
            raise AssertionError("Windows smoke admitted a POSIX result")


def test_late_successful_job_close_never_makes_the_real_command_result_releasable():
    for cancelled in (False, True):
        now = [0.0]
        family = build.BuildFamily(clock=lambda: now[0])
        completed = Event()
        completed.set()
        output = SimpleNamespace(done=completed, error=None, finished_at=0.0, tail=b"")

        class Task(Child):
            def poll(self):
                if cancelled and family.first_fault is None:
                    family.fail("first-failure", "exit", "earlier exit 7")
                return super().poll()

        class SlowClose(Job):
            def close(self):
                now[0] = 3.0 if cancelled else 15.0  # after the 2s or 12s cutoff, respectively

        command_window = build.Window(10.0, 12.0, 12.0, 2.0)
        with patch.object(build, "_Output", return_value=output):
            result = run("observed-close", family, Task(code=0), SlowClose(), limits=command_window)
        assert result.tree_empty and result.output_retired
        assert not result.safe_to_release
        assert "command retirement completed after cutoff" in result.cleanup_faults
        if cancelled:
            assert result.status == "cancelled" and result.primary.command == "first-failure"
            assert result.primary.detail == "earlier exit 7"
        else:
            assert result.status == "failed" and result.primary.phase == "retirement"


if __name__ == "__main__":
    cases = sorted((name, case) for name, case in globals().items() if name.startswith("test_"))
    for name, case in cases:
        case()
        print(f"PASS {name}")


def test_portable_provisioning_failure_stops_active_sibling_and_queued_tool():
    from ci import windows_provision
    owner = runner_budget.OwnedBuilds(10, 4, 8, 0.3)
    entered = Event()
    calls = []

    def command(name, family, argv, *, cwd, env, phase):
        calls.append(name)
        assert env[runner_budget.ENV] == "1" and phase == "build"
        if name == "stalled":
            entered.set()
            assert family.wait(2)
            return "retired sibling"
        assert name == "failed" and entered.wait(2)
        family.fail(name, "exit", "exact provisioning failure")
        raise RuntimeError("exact provisioning failure")

    with patch.object(owner, "call", command):
        report = windows_provision.provision_commands(
            [("stalled", ["a"]), ("failed", ["b"]), ("queued", ["c"])],
            cwd=Path.cwd(), total=2, owner=owner)
    assert [arm.status for arm in report.arms] == ["cancelled", "failed", "not-started"]
    assert set(calls) == {"stalled", "failed"}
    assert report.arms[0].fault == report.arms[1].fault == report.arms[2].fault
    try:
        report.require_success()
    except RuntimeError as exc:
        assert "exact provisioning failure" in str(exc)
    else:
        raise AssertionError("partial provisioning must not publish")


def test_owned_gate_uses_windowless_powershell_and_explicit_standard_handles():
    import io
    import subprocess
    from types import SimpleNamespace
    from unittest.mock import patch
    for program, flag in ((r"C:\\Program Files\\PowerShell\\7\\pwsh.EXE", 0x08000000),
                          ("powershell.exe", 0x08000000), ("cmake.exe", 0x00000008)):
        seen = []
        gate = SimpleNamespace(buffer=io.BytesIO(b"G"))
        def run(argv, **kwargs):
            seen.append((argv, kwargs))
            return SimpleNamespace(returncode=7)
        with patch.object(sys, "stdin", gate), patch.object(sys, "argv", ["-c", program, "-File", "probe.ps1"]), \
                patch.object(subprocess, "run", side_effect=run):
            try:
                exec(build.GATE, {})
            except SystemExit as exc:
                assert exc.code == 7
            else:
                raise AssertionError("gate lost the command exit")
        assert seen == [([program, "-File", "probe.ps1"], {
            "stdin": subprocess.DEVNULL, "stdout": sys.stdout, "stderr": sys.stderr,
            "creationflags": flag})]
