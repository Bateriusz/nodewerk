"""Profiling must not change proof outcomes or replace the exact readiness gate."""
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
from ci import benchmark


def invoke(tmp_path, monkeypatch, *args):
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    return subprocess.run(
        [sys.executable, str(TOOLS / "ci/profile_command.py"), *map(str, args)],
        text=True,
        capture_output=True,
        cwd=ROOT,
    )


def records(tmp_path):
    (profile,) = (tmp_path / "ci-profile").glob("*.jsonl")
    return [json.loads(line) for line in profile.read_text(encoding="utf-8").splitlines()]


def test_wrapped_python_uses_same_args_and_exit_two_preserves_report(tmp_path, monkeypatch):
    script = tmp_path / "proof_stage.py"
    script.write_text(
        "import subprocess, sys\n"
        "from ci.profiling import stage\n"
        "with stage('studio.gui-check'):\n"
        "    subprocess.run([sys.executable, '-c', 'print(17)'], check=True)\n"
        "    print(sys.argv[1])\n"
        "raise SystemExit(2)\n",
        encoding="utf-8",
    )
    result = invoke(tmp_path, monkeypatch, script, "private path with space")
    assert result.returncode == 2
    assert result.stdout.splitlines() == ["17", "private path with space"]
    child, scope, command = records(tmp_path)
    assert (child["kind"], child["parent"], child["returncode"]) == ("subprocess", scope["span"], 0)
    assert (scope["stage"], scope["parent"]) == ("studio.gui-check", command["span"])
    assert (command["status"], command["returncode"], command["parent"]) == ("nonzero", 2, None)
    assert 0 <= command["started_seconds"] <= scope["started_seconds"] <= child["started_seconds"]
    for row in (child, scope, command):
        assert row["seconds"] >= 0
        assert "private" not in json.dumps(row)
        assert not {key for key in row if "argv" in key or "cwd" in key or "path" in key}


def test_external_command_preserves_stdout_and_exit_status(tmp_path, monkeypatch):
    result = invoke(tmp_path, monkeypatch, "--exec", "generated.compile", sys.executable,
                    "-c", "import sys; print(sys.argv[1]); sys.exit(7)", "one arg")
    assert result.returncode == 7 and result.stdout == "one arg\n"
    (row,) = records(tmp_path)
    assert (row["stage"], row["status"], row["returncode"]) == ("generated.compile", "nonzero", 7)


def test_failed_telemetry_neither_hides_exception_nor_changes_exit(tmp_path, monkeypatch):
    (tmp_path / "ci-profile").write_text("not a directory", encoding="utf-8")
    result = invoke(tmp_path, monkeypatch, "--exec", "test.failure", sys.executable, "-c",
                    "import sys; sys.stderr.write('proof-error'); sys.exit(4)")
    assert result.returncode == 4
    assert "proof-error" in result.stderr
    assert result.stderr.count("timings unavailable") == 1


def test_workflow_progress_never_replaces_selected_proofs():
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    film = ci.split("\n  windows-film:\n", 1)[1].split("\n  windows-native-proofs:\n", 1)[0]
    native = ci.split("\n  windows-native-proofs:\n", 1)[1].split("\n  native-artifacts:\n", 1)[0]
    gpu = ci.split("\n  native-artifacts:\n", 1)[1].split("\n  generated-artifacts:\n", 1)[0]
    generated = ci.split("\n  generated-artifacts:\n", 1)[1].split("\n  legacy-native-producer:\n", 1)[0]
    verdict = ci.split("\n  ci-verdict:\n", 1)[1]
    assert film.index("Verify release-template source") < film.index("Validate release film shader profiles")
    assert film.index("Exercise actual Windows C++ geometry and audio contracts") < film.index("Locate authenticated film capability probe")
    assert film.index("Verify independent CPU payload") < film.index("Independently export, smoke-test")
    assert gpu.count("Ready gpu ") == 1
    for marker in ("Build current-head runtime-smoke inputs", "Seal generated payload",
                   "Upload current-head runtime-smoke inputs", "Ready generated "):
        assert generated.count(marker) == 1
    assert generated.index("Upload current-head runtime-smoke inputs") < generated.index("Ready generated ")
    assert native.index("Run NW-01 Windows harness behaviour tests") < native.index("Verify NW-01 concrete build")
    assert native.index("Verify NW-01 concrete build") < native.index("Record exact-source completion")
    assert '"nw01-generated-clang-release"' in generated
    for required in ("windows-native-proofs", "native-artifacts", "generated-artifacts", "generated-runtime", "gpu-runtime"):
        assert f"    - {required}" in verdict


def test_readiness_benchmark_reports_later_required_marker_and_keeps_lag_distinct():
    def stamp(second):
        return f"2026-12-01T11:00:{second:02d}Z"

    def producer(role, marker, end):
        return {"started_at": stamp(3), "completed_at": stamp(end), "steps": [
            {"name": f"Ready {role} {'a' * 64} 42 {'b' * 64}",
             "conclusion": "success", "started_at": stamp(marker - 1), "completed_at": stamp(marker)},
        ]}

    jobs = {"native-artifacts": producer("gpu", 21, 54),
            "windows-production": producer("canonical", 24, 43),
            "gpu-runtime": {"started_at": stamp(25), "completed_at": stamp(33)}}
    result = benchmark.readiness_timeline(jobs)["gpu"]
    assert result["last_marker_to_consumer_start_seconds"] == 1
    assert result["required_roles"]["gpu"]["marker_to_consumer_start_seconds"] == 4
    assert result["required_roles"]["gpu"]["producer_end_minus_consumer_start_seconds"] == 29

    historical={**jobs,"windows-native-proofs":jobs["native-artifacts"]}
    del historical["native-artifacts"]
    historical["windows-native-proofs"]={**historical["windows-native-proofs"],"steps":[
        *historical["windows-native-proofs"]["steps"],*producer("generated",10,40)["steps"]]}
    historical["generated-runtime"]={"started_at":stamp(15),"completed_at":stamp(22)}
    old=benchmark.readiness_timeline(historical)
    assert old["generated"]["required_roles"]["generated"]["producer"]=="windows-native-proofs"
    assert old["gpu"]["required_roles"]["gpu"]["producer"]=="windows-native-proofs"
    with pytest.raises(ValueError,match="unique successful"):
        benchmark.readiness_timeline({**historical,"native-artifacts":jobs["native-artifacts"]})
    mixed_owners={**historical,"native-artifacts":jobs["native-artifacts"],
                  "windows-native-proofs":producer("generated",10,40)}
    with pytest.raises(ValueError,match="mixed readiness producer layouts"):
        benchmark.readiness_timeline(mixed_owners)
    harmless={"steps":[],"started_at":stamp(3),"completed_at":stamp(59)}
    assert benchmark.readiness_timeline({**jobs,"windows-native-proofs":harmless})["gpu"]==result

    split = {**jobs, "windows-native-proofs": harmless,
             "generated-artifacts": producer("generated", 10, 40),
             "generated-runtime": historical["generated-runtime"]}
    modern = benchmark.readiness_timeline(split)
    assert modern["gpu"] == result
    assert modern["generated"]["required_roles"]["generated"]["producer"] == "generated-artifacts"

    run = {"id": 345, "run_attempt": 1, "head_sha": "a" * 40, "created_at": stamp(0),
           "status": "completed", "conclusion": "success", "path": ".github/workflows/ci.yml",
           "name": "Continuous Integration", "html_url": "https://github.com/example/repo/actions/runs/345"}
    verdict = producer("canonical", 58, 59)
    verdict["steps"][0]["name"] = f"Qualified {'c' * 40} tree {'d' * 40}"

    def measure(executed, skipped=()):
        observed = {**executed, "ci-verdict": verdict, **dict.fromkeys(skipped, harmless)}
        rows = [{**data, "steps": data.get("steps", []), "name": name, "id": index,
                 "run_id": run["id"], "run_attempt": run["run_attempt"], "head_sha": run["head_sha"],
                 "status": "completed", "conclusion": "skipped" if name in skipped else "success",
                 "html_url": f"{run['html_url']}/job/{index}"}
                for index, (name, data) in enumerate(observed.items(), 1)]
        return benchmark.measure(run, {"jobs": rows, "total_count": len(rows)})["readiness"]

    assert measure(historical) == old
    assert measure(historical, skipped=("native-artifacts", "generated-artifacts")) == old
    assert measure(split) == modern
    for consumer, owner in (("gpu-runtime", "native-artifacts"), ("generated-runtime", "generated-artifacts")):
        single = {name: data for name, data in historical.items() if not name.endswith("-runtime") or name == consumer}
        family = consumer.removesuffix("-runtime")
        assert measure(single, skipped=(owner,)) == {family: old[family]}
        for legacy in (historical, single):
            expected = "native-artifacts" if legacy is historical else owner
            with pytest.raises(ValueError, match=rf"mixed readiness producer layouts: .* expected {expected}"):
                measure({**legacy, owner: harmless})
    mixed=producer("canonical",24,43)
    mixed["steps"][0]["name"]=mixed["steps"][0]["name"].replace("a"*64,"c"*64)
    with pytest.raises(ValueError,match="different plans"):
        benchmark.readiness_timeline({**jobs,"windows-production":mixed})

    # No measured admission without both successful age-matched markers.
    jobs["windows-production"]["steps"][0]["conclusion"] = "skipped"
    with pytest.raises(ValueError, match="successful readiness marker"):
        benchmark.readiness_timeline(jobs)
    jobs["windows-production"] = producer("canonical", 26, 43)
    with pytest.raises(ValueError, match="invalid readiness timeline"):
        benchmark.readiness_timeline(jobs)


def test_studio_profiles_all_checks_without_changing_their_report(tmp_path, monkeypatch):
    from ci.profiling import record_to
    import nw08_windows_integration as studio

    observed = []
    check_names = [
        "_nw01_provisioning_contract", "_export_equivalence", "_shader_recovery",
        "_device_recreation", "_fence_safe_cache", "_gui_window_interaction",
        "_runtime_shader_recovery", "_runtime_device_recreation", "_runtime_fence_safe_cache",
        "_real_preview", "_embedded_preview_compatibility",
    ]

    def check(name):
        def run(*args, **kwargs):
            observed.append(name)
            return {"name": name[1:], "status": "passed"}
        return run

    for name in check_names:
        monkeypatch.setattr(studio, name, check(name))
    monkeypatch.setattr(studio, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(studio, "platform", SimpleNamespace(system=lambda: "Windows", machine=lambda: "AMD64"))
    report = tmp_path / "report.json"
    executable = tmp_path / "fake.exe"
    executable.touch()
    args = [
        "--player-template", str(executable), "--dxc", str(executable),
        "--preview-executable", str(executable), "--report", str(report),
        "--execution-kind", "software_adapter",
    ]
    baseline = studio.main(args), report.read_bytes(), observed.copy()
    observed.clear()
    profile = tmp_path / "profile.jsonl"
    with record_to(profile):
        profiled = studio.main(args), report.read_bytes(), observed
    assert baseline == profiled
    assert baseline[0] == 2  # A hosted preview must not claim physical validation.
    assert observed == check_names
    stages = [json.loads(row)["stage"] for row in profile.read_text(encoding="utf-8").splitlines()]
    assert len(set(stages)) == len(check_names)
    assert "studio.runtime-shader-recovery" in stages


def test_unprofiled_studio_worker_keeps_native_subprocess_results(tmp_path, monkeypatch):
    script = tmp_path / "threaded_proof.py"
    script.write_text(
        "from ci.profiling import stage\n"
        "import queue, subprocess, sys, threading\n"
        "result = queue.Queue()\n"
        "def worker():\n"
        "    try:\n"
        "        first = subprocess.run([sys.executable, '-c', 'print(17)'], capture_output=True, text=True)\n"
        "        second = subprocess.run([sys.executable, '-c', 'print(23); raise SystemExit(29)'], capture_output=True, text=True)\n"
        "        result.put((first.returncode, first.stdout.strip(), second.returncode, second.stdout.strip()))\n"
        "    except BaseException as e:\n"
        "        result.put(e)\n"
        "with stage('studio.wait-for-real-worker'):\n"
        "    t = threading.Thread(target=worker)\n"
        "    t.start()\n"
        "    t.join()\n"
        "    assert result.get_nowait() == (0, '17', 29, '23')\n"
        "    print('worker complete')\n",
        encoding="utf-8",
    )
    result = invoke(tmp_path, monkeypatch, script)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "worker complete\n"
    child, root = records(tmp_path)
    assert child["stage"] == "studio.wait-for-real-worker"
    assert child["parent"] == root["span"]
    assert child["seconds"] > 0


def actual_workflow_bridge():
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    native = ci.split("\n  generated-artifacts:\n", 1)[1].split("\n  legacy-native-producer:\n", 1)[0]
    source = native.split("        @'\n", 1)[1].split("\n        '@ | Set-Content", 1)[0]
    return "\n".join(line[8:] for line in source.splitlines()) + "\n"


@pytest.mark.parametrize("profile", ["audio", "examples"])
def test_authorized_legacy_delivery_executes_real_workflow_bridge(tmp_path, monkeypatch, profile):
    import os
    from shutil import copyfile
    from ci.authorize_source import REQUIRED, authorize

    repo = tmp_path / "exact historical source"
    repo.mkdir()
    runner_temp = tmp_path / "current runner staging"
    runner_temp.mkdir()
    launcher = runner_temp / "nw18-native-proof.py"
    launcher.write_text(actual_workflow_bridge(), encoding="utf-8")
    monkeypatch.chdir(repo)

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()

    git("init", "-q")
    registry_path = "ci/production-targets.v1.json"
    registry = json.loads((ROOT / registry_path).read_text(encoding="utf-8"))
    inputs = set()
    for entry in registry["native"].values():
        manifest = entry["manifest"]
        graph = json.loads((ROOT / manifest).read_text(encoding="utf-8"))
        inputs.update([manifest, graph["song"], graph["scene"], graph["geometry"]])
        if entry["graph_authority"] != "derived-from-tracked-json":
            inputs.add(graph["graph"])
        inputs.update(item["path"] for item in entry["additional_inputs"])
    for path in set(REQUIRED) | inputs | {"ci/impact-map.v1.json", "tools/ci/changed_scope.py",
                                         "tools/ci/release_samples.py", "tools/ci/catalog_blobs.py"}:
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(ROOT / path, target)
    # The fixture represents a reviewed historical planner that predates the
    # split native artifact owners. Remove those declarations from the copied
    # current planner so this exercises the real legacy producer/readiness path.
    planner = repo / "tools/ci/product_plan.py"
    planner_text = planner.read_text(encoding="utf-8")
    split_declaration = '        "native-artifacts": ("gpu",), "generated-artifacts": ("core",),\n'
    assert planner_text.count(split_declaration) == 1
    planner_text = planner_text.replace(split_declaration, "")
    split_selection = '    jobs["native-artifacts"] = groups["gpu"]\n    jobs["generated-artifacts"] = groups["core"]\n'
    assert planner_text.count(split_selection) == 1
    planner.write_text(planner_text.replace(split_selection, ""), encoding="utf-8")
    # These admitted revisions predate both film roles. Do not copy new
    # declarations for files the historical source tree never contained.
    historical_registry = {key: registry[key] for key in ("version", "current", "native", "reference_sources")}
    (repo / registry_path).write_text(json.dumps(historical_registry) + "\n", encoding="utf-8")
    (repo / ".github/actions/windows-build/action.yml").write_text(
        "name: Historical pinned Windows build\n"
        "runs:\n  using: composite\n  steps:\n"
        "  - shell: pwsh\n    run: pwsh ./tools/nw01/bootstrap-windows.ps1 -Ci\n",
        encoding="utf-8",
    )
    old_profiler = repo / "tools/ci/profile_command.py"
    old_profiler.write_text(
        "import runpy, sys\n"
        "sys.argv = sys.argv[1:]\n"
        "runpy.run_path(sys.argv[0], run_name='__main__')\n",
        encoding="utf-8",
    )
    proof = repo / "tools/example_native_proof.py"
    proof.write_text(
        "import os, sys\n"
        "print(sys.argv[1]); print(os.environ['CI_REVISION']); raise SystemExit(7)\n",
        encoding="utf-8",
    )
    git("add", ".")
    git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "commit", "-qm", "Admitted historical product-CI source without external profiling support")
    revision = git("rev-parse", "HEAD")
    git("update-ref", "refs/remotes/origin/main", revision)
    authorize(revision, profile=profile)
    assert not (repo / "tools/ci/profiling.py").exists()
    assert not (repo / "tools/ci/native_build_limits.py").exists()

    event = runner_temp / "event.json"
    event.write_text(json.dumps({"inputs": {"source": revision, "profile": profile}}), encoding="utf-8")
    output = runner_temp / "output"
    summary = runner_temp / "summary"
    env = {
        **os.environ,
        "GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_SHA": revision, "GITHUB_EVENT_PATH": str(event),
        "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(summary),
        "RUNNER_TEMP": str(runner_temp), "CI_REVISION": revision, "PYTHONDONTWRITEBYTECODE": "1",
    }

    command = [sys.executable, "tools/ci/product_plan.py"]
    subprocess.run([*command, "plan"], cwd=repo, env=env, check=True)
    env["PLAN"] = output.read_text(encoding="utf-8").split("=", 1)[1]
    planning = json.loads(env["PLAN"])
    assert planning["delivery"] == profile
    assert not planning["cube_player"] and planning["cube_target"] is None
    assert planning["jobs"]["windows-whole-film-proof"] is False
    assert planning["revision"] == revision and planning["tree"] == git("rev-parse", "HEAD^{tree}")
    assert all(planning["jobs"][j] for j in ("windows-native-proofs", "generated-ready", "generated-runtime"))
    assert "native-artifacts" not in planning["jobs"] and "generated-artifacts" not in planning["jobs"]
    subprocess.run([*command, "check"], cwd=repo, env=env, check=True)

    for argv in ([str(proof), "one path with spaces"],
                 ["--exec", "generated.example", sys.executable, str(proof), "one path with spaces"]):
        result = subprocess.run([sys.executable, str(launcher), *argv], cwd=repo, env=env,
                                text=True, capture_output=True)
        assert result.returncode == 7, result.stderr
        assert result.stdout.splitlines() == ["one path with spaces", revision]
    assert not (runner_temp / "ci-profile").exists()
    assert git("status", "--short") == ""

    # An incomplete modern checkout is not an older schema. A modern
    # declaration without its tracked files must still fail closed.
    from ci.production_targets import resolve
    incomplete = {**historical_registry,
                  "whole_film_fixture_inputs": registry["whole_film_fixture_inputs"]}
    (repo / registry_path).write_text(json.dumps(incomplete) + "\n", encoding="utf-8")
    git("add", registry_path)
    git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "commit", "-qm", "Modern registry missing its tracked fixture data")
    with pytest.raises(ValueError, match="whole-film fixture inputs must be explicitly registered tracked data"):
        resolve([], root=repo)


def test_new_source_workflow_bridge_does_not_repeat_a_failed_profiled_command(tmp_path, monkeypatch):
    launcher = tmp_path / "nw18-native-proof.py"
    launcher.write_text(actual_workflow_bridge(), encoding="utf-8")
    log = tmp_path / "child state"
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    result = subprocess.run(
        [sys.executable, str(launcher), "--exec", "generated.example", sys.executable, "-c",
         "import sys; from pathlib import Path; p = Path(sys.argv[1]); "
         "with_open = p.open('a'); with_open.write('one execution'); with_open.close(); "
         "print(sys.argv[2]); sys.exit(9)", str(log), "arg with spaces"],
        cwd=ROOT, text=True, capture_output=True,
    )
    assert result.returncode == 9, result.stderr
    assert result.stdout == "arg with spaces\n"
    assert log.read_text(encoding="utf-8") == "one execution"
    (profile,) = records(tmp_path)
    assert (profile["stage"], profile["returncode"]) == ("generated.example", 9)


def test_versioned_matched_worker_rows_preserve_exact_scope_and_timing_boundary():
    baseline = json.loads((ROOT / "benchmarks/ci/product-ci.v1.json").read_bytes())
    rows = {r["run_id"]: r for r in baseline["hosted_observations"]
            if r.get("comparison") == "nw18-r7-matched-hosted-export-worker-pair"}
    assert set(rows) == {46651675478, 46651681181}
    serial, parallel = (rows[n] for n in (46651675478, 46651681181))
    for key in ("tested_source", "tested_tree", "plan_id", "runner_image", "image_version",
                "cache", "selected_groups", "production_targets", "skipped_jobs"):
        assert serial[key] == parallel[key]
    assert serial["production_targets"] == 7
    for workers, row, elapsed, runner_seconds in (("1", serial, 1819, 7069), ("2", parallel, 1196, 5896)):
        assert row["trigger"] == "workflow_dispatch" and row["attempt"] == 1
        assert row["inputs"] == {"native_production_workers": workers, "film_build_workers": workers}
        assert len(row["job_seconds"]) == 12 and len(row["skipped_jobs"]) == 2
        assert row["elapsed_seconds"] == elapsed and row["runner_seconds"] == runner_seconds
        assert sum(row["job_seconds"].values()) == runner_seconds
        assert row["runner_minutes"] == round(runner_seconds / 60, 2)
        assert row["measured_proofs"]["native"]["proof_links"] == 56
        assert row["measured_proofs"]["film"]["proof_links"] == 36
        assert row["measured_proofs"]["film"]["warp_readbacks"] == 49
        assert set(row["artifact_zip_sha256"]) == {
            "native-evidence", "native-profile", "film-offline-evidence", "film-profile", "film-warp",
        }
