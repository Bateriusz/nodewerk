"""Bound the offline native export pool without weakening isolated build proofs."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import copy_context
from pathlib import Path
from threading import Barrier, Lock
from types import SimpleNamespace
import json
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/ci"))
import native_production as prod
import nw03_compiler
import nw05_export
import nwp_package
from ci import native_build
from ci.profiling import record_to
from production_targets import select


EXPECTED_NATIVE_TARGETS = {
    "nw14.hotel_corridor.native", "nw15.latchkey", "nw15.umbra",
    "scale.latchkey", "scale.umbra", "detail.latchkey", "detail.umbra",
}


# Keep the original scheduler stress size even though the Cube now has its own
# one-film lane. These synthetic targets use mocked work only; they never add
# production registry entries, independent exports, or CI artifacts.
HISTORICAL_STRESS_COUNT = 22


def assert_full_target_set(p):
    ids = [t["id"] for t in p["targets"]]
    assert len(ids) == len(EXPECTED_NATIVE_TARGETS)
    assert set(ids) == EXPECTED_NATIVE_TARGETS


def plan(targets=None, *, delivery="none"):
    if targets is None:
        targets, _ = select([], root=ROOT)
    return {"targets": targets, "revision": "a" * 40, "tree": "b" * 40, "delivery": delivery}


def stress_targets(p):
    real = p["targets"]
    return real + [dict(real[i % len(real)], id=f"scheduler.fixture.{i:02d}")
                   for i in range(HISTORICAL_STRESS_COUNT - len(real))]


def args(tmp_path, p):
    return tmp_path, p, tmp_path / "source template.exe", tmp_path / "offline dxc.exe", p["revision"]


def install_fake_helper(monkeypatch, log):
    @contextmanager
    def helper(*args):
        log.append("warm")
        try:
            yield
        finally:
            log.append("cold")
    monkeypatch.setattr(native_build, "pinned_digest_helper", helper)


def test_all_exact_targets_overlap_bounded_and_keep_original_publication_order(tmp_path, monkeypatch):
    p = plan()
    assert_full_target_set(p)
    p["targets"] = stress_targets(p)
    assert len(p["targets"]) == HISTORICAL_STRESS_COUNT
    presented = [t["id"] for t in p["targets"]]
    lifecycle = []
    calls = {}
    finished = set()
    lock = Lock()
    barrier = Barrier(2)
    active = peak = 0

    install_fake_helper(monkeypatch, lifecycle)

    def fake_build(repo, path, output, template, dxc, rev, *, derived_graph):
        nonlocal active, peak
        target_id = output.name
        with lock:
            active += 1
            peak = max(active, peak)
            calls[target_id] = (path, output, template, dxc, rev, derived_graph,
                                nw05_export._CI_BUILD_PARALLELISM.get())
        if target_id in presented[:2]:
            barrier.wait(timeout=5)
        output.mkdir(parents=True)
        with lock:
            active -= 1
            finished.add(target_id)

    def qualify(repo, rev, path, out, role, *, derived_graph):
        assert out.is_dir()
        assert role.name == out.name
        role.mkdir()

    def assemble(actual, root):
        assert lifecycle == ["warm", "cold"]
        assert finished == set(presented)
        assert [x["id"] for x in actual["targets"]] == presented
        assert {x.name for x in (root / "targets").iterdir()} == set(presented)
        lifecycle.append("assemble")

    monkeypatch.setattr(prod.inspection, "build", fake_build)
    monkeypatch.setattr(prod, "qualify", qualify)
    monkeypatch.setattr(prod, "attach_inputs", lambda *a: None)
    monkeypatch.setattr(prod, "assemble", assemble)
    monkeypatch.setattr(prod, "verify_set", lambda *a: lifecycle.append("verify"))
    record = tmp_path / "profile.jsonl"
    with record_to(record):
        prod.build_native_set(*args(tmp_path, p), requested_workers="2")

    assert peak == 2 and active == 0
    assert lifecycle == ["warm", "cold", "assemble", "verify"]
    for target in p["targets"]:
        ident = target["id"]
        assert calls[ident] == (
            Path(target["manifest"]), tmp_path / "build/film-native" / ident,
            tmp_path / "source template.exe", tmp_path / "offline dxc.exe", p["revision"],
            target["graph_authority"] == "derived-from-tracked-json", 2,
        )
    profiles = [json.loads(line) for line in record.read_text(encoding="utf-8").splitlines()]
    assert len({r["span"] for r in profiles}) == len(profiles)
    pool_span = next(r["span"] for r in profiles if r["stage"] == "production.controlled-workers")
    assert {r["stage"] for r in profiles if r["parent"] == pool_span} == {
        f"production.target.{ident}" for ident in presented
    }


@pytest.mark.parametrize(("workers", "jobs", "scope", "target_count"), [
    (None, None, "none", HISTORICAL_STRESS_COUNT), (None, None, "none", 1),
    ("1", "legacy", "production", HISTORICAL_STRESS_COUNT),
    ("2", "legacy", "film-native", HISTORICAL_STRESS_COUNT),
])
def test_serial_default_and_explicit_delivery_remain_legacy(tmp_path, monkeypatch, workers, jobs, scope, target_count):
    p = plan(delivery=scope)
    p["targets"] = stress_targets(p)[:target_count]
    assert len(p["targets"]) == target_count
    recorded = []
    monkeypatch.setattr(native_build, "pinned_digest_helper",
                        lambda *a: pytest.fail("serial path was changed"))
    monkeypatch.setattr(prod, "build_native_target", lambda repo, root, target, *other: recorded.append(
        (target["id"], nw05_export._CI_BUILD_PARALLELISM.get())))
    monkeypatch.setattr(prod, "assemble", lambda a, b: None)
    monkeypatch.setattr(prod, "verify_set", lambda a, b: None)
    prod.build_native_set(*args(tmp_path, p), requested_workers=workers, requested_jobs=jobs)
    assert recorded == [(item["id"], None) for item in p["targets"]]


@pytest.mark.parametrize("workers", ["0", "3", "100", "", "2.0"])
def test_worker_limits_fail_before_touching_outputs(tmp_path, workers):
    p = plan()
    with pytest.raises(ValueError, match="must be 1, 2, or auto"):
        prod.build_native_set(*args(tmp_path, p), requested_workers=workers)
    assert not (tmp_path / "build").exists()


@pytest.mark.parametrize("interrupt", [False, True])
def test_failed_or_interrupted_worker_pool_never_assembles(tmp_path, monkeypatch, interrupt):
    p = plan()
    lifecycle = []
    install_fake_helper(monkeypatch, lifecycle)
    monkeypatch.setattr(prod, "assemble", lambda *a: pytest.fail("partial pool was assembled"))
    monkeypatch.setattr(prod, "verify_set", lambda *a: pytest.fail("partial pool was qualified"))

    def target(repo, root, target, *extra):
        if not interrupt and target == p["targets"][0]:
            raise RuntimeError("native compile failed")

    monkeypatch.setattr(prod, "build_native_target", target)
    if interrupt:
        def interrupt_after_submissions(*a, **k):
            raise KeyboardInterrupt
        monkeypatch.setattr(native_build, "wait", interrupt_after_submissions)
    with pytest.raises(KeyboardInterrupt if interrupt else RuntimeError):
        prod.build_native_set(*args(tmp_path, p), requested_workers="2")
    assert lifecycle == ["warm", "cold"]
    assert not (tmp_path / "build/current-production/production-index.json").exists()


@pytest.mark.parametrize("substitution", ["test", "bad-golden", "replaced"])
def test_parallel_digest_helper_rejects_noncanonical_or_replaced_binary(tmp_path, monkeypatch, substitution):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    if substitution == "test":
        monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST", "1")
    golden = (ROOT / "fixtures/graphs/golden-field-digests.json").read_text(encoding="utf-8")

    def build(root):
        assert not root.is_relative_to(ROOT)
        executable = root / "nw_graph_cli.exe"
        executable.write_bytes(b"fresh private fake native helper")
        return executable

    monkeypatch.setattr(nw03_compiler.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a[0], 0, "{}" if substitution == "bad-golden" else golden, ""))

    with pytest.raises(nw03_compiler.CompilerError):
        with nw03_compiler.verified_parallel_digest_helper(build):
            if substitution != "replaced":
                pytest.fail("non-native helper admitted")
            executable, _ = nw03_compiler._PARALLEL_DIGEST_HELPER.get()
            executable.write_bytes(b"different after pool")
    assert nw03_compiler._PARALLEL_DIGEST_HELPER.get() is None


def test_real_private_helper_ignores_ambient_cache_and_produces_native_semantics(monkeypatch):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    if not nw03_compiler._nw02_digest_compiler():
        pytest.skip("native C++ compiler unavailable")
    docs = [nw03_compiler.load_graph(ROOT / path) for path in
            ("fixtures/graphs/valid_typed_pipeline.nwgraph", "fixtures/graphs/valid_cache.nwgraph")]
    monkeypatch.setattr(nw03_compiler, "_NW02_DIGEST_CACHE", {
        nw03_compiler.sha256_hex(d.source_text.encode("utf-8")): "ambient result must not be used" for d in docs
    })
    def build_portable_fixture(root):
        helper = root / ("nw_graph_cli.exe" if nw03_compiler.os.name == "nt" else "nw_graph_cli")
        assert nw03_compiler._compile_nw02_digest_binary(
            nw03_compiler._nw02_digest_compiler(), nw03_compiler._nw02_digest_sources(), helper, cwd=root,
        )
        return helper

    with nw03_compiler.verified_parallel_digest_helper(build_portable_fixture):
        helper, _ = nw03_compiler._PARALLEL_DIGEST_HELPER.get()
        assert helper.is_file() and not helper.is_relative_to(ROOT)
        with ThreadPoolExecutor(2) as pool:
            values = [pool.submit(copy_context().run, doc.semantic_identity) for doc in docs]
            identities = [f.result() for f in values]
        for doc, identity in zip(docs, identities, strict=True):
            with subprocess.Popen([str(helper), "digest", doc.source_name], cwd=ROOT, text=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
                stdout, stderr = proc.communicate()
            assert proc.returncode == 0, stderr
            assert identity.provenance == "nw02" and identity.digest == stdout.strip()
    assert not helper.exists()


def test_private_specialized_build_uses_explicit_child_cap_and_keeps_both_links(tmp_path, monkeypatch):
    template_root = tmp_path / "template"
    template_root.mkdir()
    entries = ["CMAKE_GENERATOR:INTERNAL=Ninja", "NW_ENFORCE_PINNED_TOOLCHAIN:BOOL=ON"]
    for key in nw05_export._SPECIALIZED_TOOL_KEYS:
        tool = tmp_path / key
        tool.write_bytes(key.encode("ascii"))
        entries.append(f"{key}:FILEPATH={tool}")
    template_cache = "\n".join(entries) + "\n"
    (template_root / "CMakeCache.txt").write_text(template_cache, encoding="utf-8")
    template = template_root / "player.exe"
    template.write_bytes(b"unchanged native template")
    owned = tmp_path / "target-a"
    calls = []
    monkeypatch.setattr(nw05_export, "os", SimpleNamespace(name="nt"))

    def fake_cmake(command, **kwargs):
        calls.append(command)
        if "--build" in command:
            root = Path(command[2])
            linked = root / "nw05-generated/nw05_generated_player.exe"
            linked.parent.mkdir(exist_ok=True)
            linked.write_bytes(b"fresh result")
        else:
            root = Path(command[command.index("-B") + 1])
            for key in nw05_export._SPECIALIZED_TOOL_KEYS:
                if key == "CMAKE_COMMAND":
                    assert Path(command[0]) == tmp_path / key
                else:
                    assert f"-D{key}={tmp_path / key}" in command
            (root / "CMakeCache.txt").write_text(template_cache, encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(nw05_export.subprocess, "run", fake_cmake)
    with nw05_export.bounded_ci_native_build():
        for arm in (owned, tmp_path / "target-b"):
            for phase in ("preliminary", "final"):
                assert nw05_export._build_specialized_player(
                    template, phase, {}, nwp_package.COMMON_PROFILE_ID, build_root_override=arm,
                ) == b"fresh result"
        with pytest.raises(nw05_export.ExportError, match="private specialized"):
            nw05_export._build_specialized_player(template, "unsafe", {}, nwp_package.COMMON_PROFILE_ID)
    assert len(calls) == 8
    for cmd in calls[1::2]:
        assert cmd[-2:] == ["--parallel", "2"] and Path(cmd[2]) != template_root
    assert template.read_bytes() == b"unchanged native template"
    assert not (template_root / "nw05-generated-src").exists()


def test_duplicate_target_cannot_reuse_another_workers_outputs(tmp_path):
    p = plan()
    p["targets"][1] = {**p["targets"][1], "id": p["targets"][0]["id"].upper()}
    with pytest.raises(ValueError, match="duplicate native production targets"):
        prod.build_native_set(*args(tmp_path, p), requested_workers="2")
    assert not (tmp_path / "build").exists()


@pytest.mark.parametrize("foreign", [None, "template-linker", "private-compiler", "studio-mutated-source"])
def test_worker_helper_build_uses_only_exact_release_tool_identity(tmp_path, monkeypatch, foreign):
    from ci import release_inputs

    staging = tmp_path / "existing exact release"
    staging.mkdir()
    vc = tmp_path / "pinned toolchain"
    owned_bin = vc / "bin/Hostx64/x64"
    owned_bin.mkdir(parents=True)
    cl, link = owned_bin / "cl.exe", owned_bin / "link.exe"
    general = tmp_path / "exact tools"
    general.mkdir()
    cmake, ninja, dxc, toolchain = (general / name for name in
                                    ("cmake.exe", "ninja.exe", "dxc.exe", "msvc-pin.cmake"))
    wrong = tmp_path / "different cl.exe"
    outside = tmp_path / "ambient"
    outside.mkdir()
    foreign_linker = outside / "link.exe"
    for exe in (cl, link, cmake, ninja, dxc, toolchain, wrong, foreign_linker):
        exe.write_text(exe.name, encoding="utf-8")
    (staging / "player.exe").touch()
    cache = {**release_inputs.EXPECTED,
             "CMAKE_COMMAND": cmake, "CMAKE_CXX_COMPILER": cl, "CMAKE_LINKER": link,
             "CMAKE_MAKE_PROGRAM": ninja, "NW_DXC_EXECUTABLE": dxc, "CMAKE_TOOLCHAIN_FILE": toolchain}
    if foreign == "template-linker":
        cache["CMAKE_LINKER"] = foreign_linker

    def write_cache(root, settings):
        (root / "CMakeCache.txt").write_text(
            "".join(f"{key}:STRING={value}\n" for key, value in settings.items()), encoding="utf-8",
        )

    write_cache(staging, cache)
    reference = None
    if foreign == "studio-mutated-source":
        reference = release_inputs.configuration(staging)
        with (staging / "CMakeCache.txt").open("a", encoding="utf-8", newline="\n") as handle:
            handle.write("NW_ENABLE_DLSS:BOOL=ON\n")
        assert release_inputs.configuration(staging) != reference
    private = tmp_path / "private build scratch"
    private.mkdir()
    monkeypatch.setenv("VCToolsInstallDir", str(vc))
    monkeypatch.setenv("PATH", str(outside))
    monkeypatch.setattr(nw03_compiler, "_nw02_digest_compiler",
                        lambda: pytest.fail("ambient compiler selected"))
    calls = []

    def cmake_run(command, **kwargs):
        calls.append(command)
        assert kwargs["cwd"] == private
        assert kwargs["env"]["PATH"].split(native_build.os.pathsep)[0] == str(owned_bin)
        assert command[0] == str(cmake)
        build = private / "build"
        if "--preset" in command:
            assert command[1:7] == ["--preset", "nw07-release", "-S", str(ROOT), "-B", str(build)]
            build.mkdir()
            private_cache = dict(cache)
            if foreign == "private-compiler":
                private_cache["CMAKE_CXX_COMPILER"] = wrong
            write_cache(build, private_cache)
        else:
            assert command[1:] == ["--build", str(build), "--target", "nw_graph_cli", "--parallel", str(native_build.runner_budget.build_slots())]
            (build / "nw_graph_cli.exe").touch()
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(native_build.subprocess, "run", cmake_run)
    if foreign in (None, "studio-mutated-source"):
        assert native_build.build_pinned_digest_helper(
            ROOT, staging/"player.exe", dxc, private, reference=reference,
        ) == private/"build/nw_graph_cli.exe"
        assert len(calls) == 2
    else:
        with pytest.raises(ValueError, match="pinned MSVC|configuration disagrees"):
            native_build.build_pinned_digest_helper(ROOT, staging/"player.exe", dxc, private)
        assert len(calls) == (0 if foreign == "template-linker" else 1)


def test_same_source_manual_selector_preserves_plan_identity_and_records_actual_policy(tmp_path, monkeypatch, capsys):
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    dispatch = workflow.split("  workflow_dispatch:\n", 1)[1].split("  workflow_call:\n", 1)[0]
    assert "native_production_workers" in dispatch
    assert "type: choice" in dispatch and "options: ['auto', '1', '2']" in dispatch
    assert "default: auto" in dispatch.split("native_production_workers:", 1)[1].split("film_build_workers:", 1)[0]
    assert "github.event_name == 'workflow_dispatch' && inputs.delivery == ''" in workflow
    assert "delivery != 'none' && '1'" in workflow
    import product_plan as pp
    event = tmp_path / "event.json"
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    revision = "a" * 40
    tree = "b" * 40
    monkeypatch.setenv("GITHUB_SHA", revision)
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    contexts = []
    for value in ("1", "2"):
        event.write_text(json.dumps({"inputs": {"native_production_workers": value}}), encoding="utf-8")
        contexts.append(pp.facts())
    assert contexts[0] == contexts[1] == ("workflow_dispatch", revision, None, None, "none")
    p = pp.make("workflow_dispatch", [], revision, tree, None, legacy_demo=True)
    assert_full_target_set(p)
    assert all(p["groups"].values())

    monkeypatch.setattr(prod, "build_native_target", lambda *a: None)
    monkeypatch.setattr(prod, "assemble", lambda *a: None)
    monkeypatch.setattr(prod, "verify_set", lambda *a: None)
    for value in ("1", "2"):
        with monkeypatch.context() as trial:
            lifecycle = []
            install_fake_helper(trial, lifecycle)
            repo = tmp_path / f"worker-{value}"
            prod.build_native_set(*args(repo, p), requested_workers=value)
            assert lifecycle == ["warm", "cold"]
        announced = capsys.readouterr().out
        assert f"offline native production: {value} worker(s), {len(EXPECTED_NATIVE_TARGETS)} planned target(s)" in announced
        assert "controlled, CMake --parallel 2" in announced


@pytest.mark.parametrize(("workers", "jobs", "count", "expected"), [
    ("1", "4", 2, 1), ("2", "1", 2, 2), ("1", "2", 2, 1), ("2", "2", 2, 2),
    ("2", None, 1, 1), (None, None, 2, None),
])
def test_production_worker_modes_reach_real_specialized_cmake_argv(
    tmp_path, monkeypatch, capsys, workers, jobs, count, expected,
):
    # Exercise the actual command constructor from the production scheduler,
    # including the one-target serial fallback and the old unbounded route.
    import product_plan as pp
    from ci import native_budget

    p = plan(select([], root=ROOT)[0][:count])
    _, _, template, dxc, revision = args(tmp_path, p)
    monkeypatch.setattr(pp, "check", lambda actual: actual == p or pytest.fail("plan changed"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PLAN", json.dumps(p))
    monkeypatch.setattr(sys, "argv", ["native_production.py", "native", "--template", str(template),
                                     "--dxc", str(dxc), "--revision", revision])
    for name, value in (("NW18_NATIVE_PRODUCTION_WORKERS", workers), ("NW18_NATIVE_BUILD_JOBS", jobs)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    monkeypatch.setattr(native_budget, "host_sample", lambda: native_budget.HostSample(
        4, 16 * native_budget.GIB, 12 * native_budget.GIB,
    ))
    template.touch()
    entries = ["CMAKE_GENERATOR:INTERNAL=Ninja", "NW_ENFORCE_PINNED_TOOLCHAIN:BOOL=ON"]
    for key in nw05_export._SPECIALIZED_TOOL_KEYS:
        tool = tmp_path / key
        tool.write_bytes(key.encode("ascii"))
        entries.append(f"{key}:FILEPATH={tool}")
    template_cache = "\n".join(entries) + "\n"
    (tmp_path / "CMakeCache.txt").write_text(template_cache, encoding="utf-8")
    lifecycle, calls = [], []
    install_fake_helper(monkeypatch, lifecycle)
    monkeypatch.setattr(nw05_export, "os", SimpleNamespace(name="nt"))

    def run(argv, **kwargs):
        if "--build" in argv:
            calls.append(argv[5:])
            linked = Path(argv[2]) / "nw05-generated/nw05_generated_player.exe"
            linked.parent.mkdir(exist_ok=True)
            linked.write_bytes(b"fresh native fixture")
        else:
            root = Path(argv[argv.index("-B") + 1])
            for key in nw05_export._SPECIALIZED_TOOL_KEYS:
                if key == "CMAKE_COMMAND":
                    assert Path(argv[0]) == tmp_path / key
                else:
                    assert f"-D{key}={tmp_path / key}" in argv
            (root / "CMakeCache.txt").write_text(template_cache, encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0, "", "")

    def target(repo, root, selection, template, dxc, revision):
        assert lifecycle == ([] if expected is None else ["warm"])
        for phase in ("preliminary", "final"):
            nw05_export._build_specialized_player(
                template, phase, {}, nwp_package.COMMON_PROFILE_ID,
                build_root_override=root / selection["id"] / phase,
            )

    monkeypatch.setattr(nw05_export.subprocess, "run", run)
    monkeypatch.setattr(prod, "build_native_target", target)
    monkeypatch.setattr(prod, "assemble", lambda *a: None)
    monkeypatch.setattr(prod, "verify_set", lambda *a: None)
    prod.main()
    assert lifecycle == ([] if expected is None else ["warm", "cold"])
    assert calls == ([[]] if expected is None else [["--parallel", jobs or "2"]]) * (count * 2)
    announced = capsys.readouterr().out
    assert f"{expected or 1} worker(s), {count} planned target(s)" in announced
    if expected is not None:
        assert f"requested={workers}x{jobs or '2'}, effective={expected}x{jobs or '2'}" in announced
