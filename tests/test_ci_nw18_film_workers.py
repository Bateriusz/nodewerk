"""Film workers export only; the original single-thread proof admits their output."""
from contextlib import contextmanager, nullcontext
from pathlib import Path
from threading import Barrier, Lock, current_thread
from types import SimpleNamespace
import json
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler
import nw05_export
import nw13_artifact_measure as film
import nw13_evidence as evidence
import nwp_package as nwp
from ci import native_build


class OfflineBatch:
    def __init__(self, names, workers):
        self.names, self.workers = names, workers
        self.main = current_thread()
        self.barrier, self.lock = Barrier(2), Lock()
        self.active = self.peak = 0
        self.finished = set()
        self.built, self.runs = [], []

    def export(self, graph, output, build, *args, **kwargs):
        name = output.name
        cap = nw05_export._CI_BUILD_PARALLELISM.get()
        assert cap == (None if self.workers is None else 2)
        assert (current_thread() is self.main) == (self.workers != 2)
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
            self.built.append((name, Path(graph), build, kwargs))
        if self.workers == 2 and name in self.names[:2]:
            self.barrier.wait(timeout=5)
        output.mkdir(parents=True, exist_ok=True)
        with self.lock:
            self.finished.add(name)
            self.active -= 1
        return name

    def smoke(self, artifact, output, dimensions, **kwargs):
        assert current_thread() is self.main
        assert self.active == 0
        if self.workers is not None:
            assert self.finished == set(self.names)
        else:
            assert len(self.finished) == len(self.runs) + 1
        self.runs.append((output.name, dimensions, kwargs))
        return {"capture": "observed.rgba32f", "capture_sha256": "e" * 64, "status": "pass"}


def test_pure_build_ab_overlaps_and_preserves_real_proof_and_serial_launch_order(tmp_path, monkeypatch):
    labels = ["independent-a", "independent-b"]
    audio = b"same compiled song"
    summaries, diagnostic_bytes = [], []
    for workers in (None, 1, 2):
        root = tmp_path / str(workers)
        batch = OfflineBatch(labels, workers)
        monkeypatch.setattr(film, "_export", batch.export)
        monkeypatch.setattr(film, "_smoke", batch.smoke)
        monkeypatch.setattr(film, "_description", lambda artifact: {
            "audio_song_sha256": film._sha256(audio),
            "executable_sha256": "a" * 64,
            "package_sha256": "b" * 64,
            "manifest_file_sha256": "c" * 64,
            "dependency_identities": ["d3d12", "dxgi"],
        })
        with nw05_export.bounded_ci_native_build() if workers else nullcontext():
            summaries.append(film._independent_observations(
                root / "exact.nwgraph", root / "proof", root / "build", root / "template.exe",
                root / "dxc.exe", audio, (48, 27), adapter="same adapter", build_workers=workers,
            ))
        diagnostic_bytes.append((root / "proof/independent-smoke-diagnostics.json").read_bytes())
        assert batch.peak == (workers or 1)
        assert [x[0] for x in batch.runs] == labels
        assert {x[2] for x in batch.built} == {root / "build/a", root / "build/b"}
        assert all(x[1] == root / "exact.nwgraph" for x in batch.built)
    assert summaries[0] == summaries[1] == summaries[2]
    assert diagnostic_bytes[0] == diagnostic_bytes[1] == diagnostic_bytes[2]


@pytest.mark.parametrize("optional", [False, True])
def test_original_four_scene_controls_match_serial_with_same_order_and_private_paths(tmp_path, monkeypatch, optional):
    names = ["moving_occluder_shadow", "off_camera_material_reflection", "steady_lamp_off", "steady_lamp_blocked"]
    document = film.production.load_production(ROOT, ROOT / "fixtures/nw13/hotel_corridor.production.json")
    graph = nw03_compiler.load_graph(ROOT / document["graph"])
    source = tmp_path / "source"
    source.mkdir()
    (source / "native-frames.json").write_text(json.dumps({"frames": [
        {"tick": 0, "action_tick": 0, "frozen": True},
        {"tick": 1, "action_tick": 0, "frozen": True},
    ]}), encoding="utf-8")
    main = current_thread()
    length = 48 * 27 * 4
    reference = [0.2] * length
    after = [0.2] * length
    before = [0.6] * length
    moved = [0.4] * length

    def read(path, dimensions):
        assert current_thread() is main
        assert dimensions == (48, 27)
        if path.name == "observed.rgba32f":
            return b"captured", after
        return b"source", moved if path.name == "tick-000001.rgba32f" else before

    def responses(name, base, variant, tick, dimensions, cache):
        assert current_thread() is main
        resolved = nw03_compiler.load_graph(ROOT / document["graph"])
        assert [*base.nodes] == [*resolved.nodes]
        assert name in names
        cache[name] = tick
        return reference, [-0.4] * length, (0, 4, 8, 12)

    monkeypatch.setattr(film, "_read_capture", read)
    monkeypatch.setattr(film, "_response_channels", responses)
    selection = {"profile_id": "exact-admitted-optional"} if optional else None
    original = film.nw08_editor.emit_graph_text(graph)
    outputs = []
    for workers in (None, 1, 2):
        batch = OfflineBatch(names, workers)
        monkeypatch.setattr(film, "_export", batch.export)
        monkeypatch.setattr(film, "_smoke", batch.smoke)
        cache = {}
        root = tmp_path / str(workers)
        with nw05_export.bounded_ci_native_build() if workers else nullcontext():
            outputs.append(film._native_controlled_proofs(
                document, graph, source, root / "proof", root / "build", root / "same template.exe",
                root / "same dxc.exe", b"song", "same adapter", selection=selection, revision="a" * 40,
                common_proofs=tmp_path / "common" if optional else None, reference_cache=cache, build_workers=workers,
            ))
        assert [r[0] for r in batch.runs] == names
        assert [r[2]["tick"] for r in batch.runs] == [0, 148800, 0, 0]
        assert batch.peak == (workers or 1)
        assert set(cache) == set(names)
        for name, authored, build, opts in batch.built:
            assert authored == root / "build" / name / "source/probe.nwgraph"
            assert build == root / "build" / name
            assert authored.read_bytes() != original.encode()
            assert opts == {"selection": selection, "revision": "a" * 40}
        assert film.nw08_editor.emit_graph_text(graph) == original
    assert outputs[0] == outputs[1] == outputs[2]
    assert set(outputs[0]) == {"moving_camera_frozen_action", "steady_lamp_controls", *names}
    for name in names:
        assert (outputs[0][name]["matched_common"] is not None) == optional


def test_failed_build_propagates_only_after_running_worker_drains_and_never_launches(tmp_path, monkeypatch):
    from threading import Event
    a_is_running, b_finishes = Event(), Event()
    drained = []

    def export(graph, output, *args, **kwargs):
        if output.name == "independent-a":
            a_is_running.set()
            assert b_finishes.wait(5)
            drained.append(output.name)
            return "finished"
        assert a_is_running.wait(5)
        b_finishes.set()
        raise nw05_export.ExportError("independent compile failed")

    monkeypatch.setattr(film, "_export", export)
    monkeypatch.setattr(film, "_description", lambda *a: pytest.fail("partial pool was described"))
    monkeypatch.setattr(film, "_smoke", lambda *a, **k: pytest.fail("partial pool launched WARP"))
    with pytest.raises(nw05_export.ExportError, match="independent compile failed"):
        film._independent_observations(
            tmp_path/"graph", tmp_path/"proof", tmp_path/"build", tmp_path/"template", tmp_path/"dxc",
            b"song", (48, 27), build_workers=2,
        )
    assert drained == ["independent-a"]
    assert not (tmp_path/"proof/independent-smoke-diagnostics.json").exists()


@pytest.mark.parametrize(("workers", "jobs"), [(None, None), (1, 2), (1, 4), (2, 1), (2, 2)])
def test_film_entrypoint_caps_both_real_link_invocations_and_pins_once(tmp_path, monkeypatch, capsys, workers, jobs):
    from ci import native_budget

    steps, calls = [], []
    env = {} if workers is None else {"NW18_FILM_BUILD_WORKERS": str(workers), "NW18_FILM_BUILD_JOBS": str(jobs)}
    if workers is None:
        env = {"NW18_FILM_BUILD_WORKERS": "legacy", "NW18_FILM_BUILD_JOBS": "legacy"}
    monkeypatch.setattr(native_budget, "host_sample", lambda: native_budget.HostSample(
        4, 16 * native_budget.GIB, 12 * native_budget.GIB,
    ))
    template = tmp_path / "template.exe"
    template.touch()
    entries = ["CMAKE_GENERATOR:INTERNAL=Ninja", "NW_ENFORCE_PINNED_TOOLCHAIN:BOOL=ON"]
    for key in nw05_export._SPECIALIZED_TOOL_KEYS:
        tool = tmp_path / key
        tool.write_bytes(key.encode("ascii"))
        entries.append(f"{key}:FILEPATH={tool}")
    template_cache = "\n".join(entries) + "\n"
    (tmp_path / "CMakeCache.txt").write_text(template_cache, encoding="utf-8")
    monkeypatch.setattr(film, "os", SimpleNamespace(name="nt", environ=env))
    monkeypatch.setattr(nw05_export, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(film.production, "measured_revision", lambda *a, **k: "a" * 40)
    monkeypatch.setattr(film, "_query_capabilities", lambda *a: ({"raytracing_tier": 0}, None))
    monkeypatch.setattr(film, "_tracked_source", lambda root, selected, rev: (
        (root / selected).name, (root / selected).read_bytes()
    ))

    @contextmanager
    def helper(*args):
        steps.append("pin")
        try:
            yield
        finally:
            steps.append("drain")

    monkeypatch.setattr(native_build, "pinned_digest_helper", helper)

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

    def verify_actual_argv(role):
        assert ("pin" in steps) == (workers is not None)
        assert "drain" not in steps
        for phase in ("preliminary", "final"):
            nw05_export._build_specialized_player(
                template, phase, {}, nwp.COMMON_PROFILE_ID,
                build_root_override=tmp_path / "private" / role / phase,
            )
        steps.append(role)

    def builds(*args, **kwargs):
        assert kwargs["build_workers"] == workers
        assert kwargs.get("selection") is None
        verify_actual_argv("ab")
        return {"common": True}, {"a": {}, "b": {}}

    def controls(*args, **kwargs):
        assert kwargs["build_workers"] == workers and kwargs.get("selection") is None
        verify_actual_argv("controls")
        return {}

    monkeypatch.setattr(film, "_independent_observations", builds)
    monkeypatch.setattr(film, "_native_controlled_proofs", controls)
    monkeypatch.setattr(nw05_export.subprocess, "run", run)
    monkeypatch.setattr(film, "_export", lambda *a, **k: verify_actual_argv("fallback"))
    for name in ("_native_frame_set", "_native_history_proof", "_unreachable_observations",
                 "_native_edit_proof", "_description", "_smoke"):
        monkeypatch.setattr(film, name, lambda *a, **k: {})
    monkeypatch.setattr(evidence, "export_artifacts", lambda *a, **k: {
        "common": {}, "optional": [], "revision": "a" * 40, "independent_builds": True,
    })
    monkeypatch.setattr(evidence, "validate_bundle", lambda *a: [])
    monkeypatch.setattr(evidence, "matched_arms", lambda **k: {})
    assert film.main(["--repo-root", str(ROOT), "--output-dir", str(tmp_path / "proof"),
                      "--template", str(template), "--dxc", str(tmp_path / "dxc"),
                      "--probe", str(tmp_path / "probe"), "--revision", "a" * 40]) == 0
    result = json.loads((tmp_path / "proof/artifact-bundle.v1.json").read_bytes())
    expected = ["ab", "controls", "fallback"]
    assert steps == (expected if workers is None else ["pin", *expected, "drain"])
    assert calls == ([[]] if workers is None else [["--parallel", str(jobs)]]) * 6
    assert nw05_export._CI_BUILD_PARALLELISM.get() is None
    announced = capsys.readouterr().err
    if workers is None:
        assert "[NW18]" not in announced
    else:
        assert f"{workers} build worker(s), CMake --parallel {jobs}, serial WARP" in announced
        assert f"requested={workers}x{jobs}, effective={workers}x{jobs}" in announced
    assert result["optional"] == []
    assert result["optional_rebuilds"] == {}


def test_invalid_or_non_native_worker_policy_fails_before_output(tmp_path):
    with pytest.raises(evidence.EvidenceError, match="native run"):
        film.write_evidence(
            repo_root=ROOT, production_path=ROOT/"fixtures/nw13/hotel_corridor.production.json",
            output_dir=tmp_path/"must-not-exist", build_workers=2,
        )
    assert not (tmp_path/"must-not-exist").exists()


def test_explicit_delivery_policy_does_not_opt_in_film_and_manual_policy_does_not_change_plan(tmp_path, monkeypatch):
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    dispatcher = workflow.split("  workflow_dispatch:\n", 1)[1].split("  workflow_call:\n", 1)[0]
    film = workflow.split("\n  windows-film:\n", 1)[1].split("\n  windows-native-proofs:\n", 1)[0]
    assert "film_build_workers:" in dispatcher and "options: ['auto', '1', '2']" in dispatcher
    film_choice = dispatcher.split("film_build_workers:", 1)[1].split("film_toolchain_setup:", 1)[0]
    native_choice = dispatcher.split("native_production_workers:", 1)[1].split("film_build_workers:", 1)[0]
    assert film_choice.count("default: auto") == 3 and "default: auto" in native_choice
    assert film.count("NW18_FILM_BUILD_WORKERS:") == 1
    assert "delivery != 'none' && 'legacy'" in film
    assert "github.event_name == 'workflow_dispatch' && inputs.delivery == '' && inputs.film_build_workers) || 'auto'" in film
    assert "inputs.native_production_workers) || 'auto'" in workflow
    assert "film_build_jobs:" in dispatcher and "native_build_jobs:" in dispatcher
    assert "options: ['auto', '1', '2', '4']" in dispatcher
    assert "NW18_FILM_BUILD_JOBS:" in film and "inputs.film_build_jobs) || 'auto'" in film
    assert "NW18_NATIVE_BUILD_JOBS:" in workflow and "inputs.native_build_jobs) || 'auto'" in workflow
    sys.path.insert(0, str(ROOT / "tools/ci"))
    import product_plan as pp
    event = tmp_path / "event.json"
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    revision = "a" * 40
    tree = "b" * 40
    monkeypatch.setenv("GITHUB_SHA", revision)
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    contexts = []
    for value in ("auto", "1", "2"):
        event.write_text(json.dumps({"inputs": {"film_build_workers": value,
                                                "film_build_jobs": "auto" if value == "auto" else "2"}}), encoding="utf-8")
        contexts.append(pp.facts())
    assert all(ctx == ("workflow_dispatch", revision, None, None, "none") for ctx in contexts)
    with pytest.raises(ValueError, match="use auto for both"):
        pp.validate_dispatch_budgets({"film_build_workers": "auto", "film_build_jobs": "2"})
    comprehensive = pp.make("workflow_dispatch", [], revision, tree, None)
    delivery = pp.make("workflow_dispatch", [], revision, tree, None, "film-small")
    assert comprehensive["groups"]["film"] and delivery["groups"]["film"]
    assert comprehensive["delivery"] == "none" and delivery["delivery"] == "film-small"
