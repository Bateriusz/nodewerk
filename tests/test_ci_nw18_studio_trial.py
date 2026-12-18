"""The opt-in Studio helper preserves real independent CLI semantics and worker lifetimes."""
from contextvars import ContextVar
from io import BytesIO
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace
import json
import os
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from ci import studio_trial as trial
import nw03_compiler as compiler
import nw08_gui as gui


@pytest.fixture
def lease_fixture(tmp_path):
    revision, tree = "a" * 40, "b" * 40
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"inputs": {"studio_digest_helper": "pinned"}}), encoding="utf-8")
    env = {**os.environ, "GITHUB_ACTIONS": "true", "GITHUB_JOB": "windows-authoring",
           "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_WORKFLOW_REF": "Bateriusz/nodewerk/.github/workflows/ci.yml@refs/heads/ci",
           "GITHUB_REPOSITORY": "Bateriusz/nodewerk", "GITHUB_EVENT_PATH": str(event),
           "GITHUB_RUN_ID": "42", "GITHUB_RUN_ATTEMPT": "3", "GITHUB_SHA": revision, "CI_REVISION": revision,
           "RUNNER_TEMP": str(tmp_path.resolve()), "PYTHONPATH": str(ROOT / "tools"),
           "PLAN": json.dumps({"event": "workflow_dispatch", "delivery": "none", "revision": revision,
                               "tree": tree, "groups": {"studio": True}})}
    env.pop("NODEWERK_NW03_TEST_DIGEST", None)
    root = tmp_path.resolve() / "nw18-nw02-fixture"
    (root / "build").mkdir(parents=True)
    (root / "build/CMakeCache.txt").write_text(f"CMAKE_HOME_DIRECTORY:INTERNAL={ROOT.as_posix()}\n", encoding="utf-8")
    path = root / "build/nw_graph_cli.exe"
    path.write_bytes(b"private binary fixture")
    work = tmp_path.resolve() / "nw08-integration-fixture"
    work.mkdir()
    authored = work / "edited.nwgraph"
    authored.write_text("invalid graph for real CLI exit parity\n", encoding="utf-8")
    record = {"version": 1, **trial.authority(env), "parent": os.getpid(),
              "directory": str(root), "work": str(work), "helper_sha256": trial.sha(path),
              "release_signature_sha256": "c" * 64, "edited_sha256": trial.sha(authored),
              "dxc": "the existing DXC path", "template": "the existing player template path"}
    return env, record, path, work


@pytest.mark.parametrize("change", ["wrong-job", "pull-request", "reusable", "delivery", "historical", "not-opted"])
def test_trial_admission_is_only_ordinary_exact_authoring_dispatch(lease_fixture, change):
    env, record, _, _ = lease_fixture
    assert trial.authority(env)["revision"] == record["revision"]
    path = Path(env["GITHUB_EVENT_PATH"])
    event = json.loads(path.read_bytes())
    if change == "wrong-job":
        env["GITHUB_JOB"] = "windows-film"
    elif change == "pull-request":
        env["GITHUB_EVENT_NAME"] = "pull_request"
    elif change == "reusable":
        env["GITHUB_WORKFLOW_REF"] = env["GITHUB_WORKFLOW_REF"].replace("ci.yml", "artifact-delivery.yml")
    elif change == "delivery":
        plan = json.loads(env["PLAN"])
        plan["delivery"] = "film-small"
        env["PLAN"] = json.dumps(plan)
    elif change == "historical":
        event["inputs"]["source"] = "d" * 40
    else:
        event["inputs"]["studio_digest_helper"] = "default"
    path.write_text(json.dumps(event), encoding="utf-8")
    with pytest.raises(ValueError, match="requires"):
        trial.authority(env)


@pytest.mark.parametrize("bad", ["attempt", "parent", "arguments", "edited", "outside", "binary", "reference",
                                 "wrong-cache-source", "oversize", "output-directory", "linked-output"])
def test_private_child_rejects_bad_lease_before_cli_or_ambient_lookup(lease_fixture, monkeypatch, tmp_path, bad):
    env, record, path, work = lease_fixture
    monkeypatch.setattr(trial.os, "getppid", lambda: record["parent"] if bad != "parent" else 9876)
    monkeypatch.setattr(trial, "require_activated_tools", lambda *args: None)
    monkeypatch.setattr(trial, "authenticated_reference", lambda _: ({}, "c" * 64))
    monkeypatch.setattr(trial.release_inputs, "configuration", lambda _: {})
    monkeypatch.setattr(compiler, "_ensure_nw02_digest_binary", lambda: pytest.fail("ambient helper was used"))
    monkeypatch.setattr(trial.profile_command, "main", lambda *args: pytest.fail("unadmitted CLI was entered"))
    arguments = trial.export_arguments(work, record["dxc"], record["template"])
    if bad == "attempt":
        env["GITHUB_RUN_ATTEMPT"] = "4"
    elif bad == "arguments":
        arguments += ["--allow-test-payloads"]
    elif bad == "edited":
        (work / "edited.nwgraph").write_text("different", encoding="utf-8")
    elif bad == "outside":
        path = tmp_path.parent / "nw18-nw02-external"
        record["directory"] = str(path)
    elif bad == "binary":
        path.write_bytes(b"changed")
    elif bad == "reference":
        record["release_signature_sha256"] = "d" * 64
    elif bad == "wrong-cache-source":
        (path.parent / "CMakeCache.txt").write_text("CMAKE_HOME_DIRECTORY:INTERNAL=/foreign\n", encoding="utf-8")
    elif bad == "output-directory":
        (work / "cli-export").mkdir()
    elif bad == "linked-output":
        try:
            (work / "cli-export").symlink_to(tmp_path / "absent-link-destination", target_is_directory=True)
        except OSError:
            pytest.skip("fixture cannot create a symlink on this developer host")
    raw = json.dumps(record).encode()
    if bad == "oversize":
        raw += b" " * trial.MAX_LEASE
    with pytest.raises((ValueError, compiler.CompilerError)):
        trial.run_export_child(arguments, BytesIO(raw), env)


def test_separate_cli_runs_actual_tracked_entry_with_real_helper_and_same_exit(lease_fixture):
    env, record, helper, work = lease_fixture
    cxx = shutil.which("c++") or shutil.which("g++")
    if os.name == "nt" or not cxx:
        pytest.skip("portable real C++ helper test; pinned Windows exercised by the hosted lane")
    assert compiler._compile_nw02_digest_binary(cxx, compiler._nw02_digest_sources(), helper, cwd=helper.parent)
    record["helper_sha256"] = trial.sha(helper)
    arguments = trial.export_arguments(work, record["dxc"], record["template"])
    direct = subprocess.run([sys.executable, str(ROOT / "tools/nodewerkc.py"), *arguments],
                            env=env, cwd=ROOT, capture_output=True, text=True, timeout=30)
    # This launcher substitutes only Windows setup/auth metadata, not the
    # actual NW-02 C++ proof, graph, real tracked nodewerkc main or process.
    launch = """import os, sys
from ci import studio_trial as trial
trial.require_activated_tools = lambda *a: None
trial.authenticated_reference = lambda env: ({}, 'c' * 64)
trial.release_inputs.configuration = lambda root: {}
sys.exit(trial.run_export_child(sys.argv[1:], sys.stdin.buffer, os.environ))
"""
    scoped = subprocess.run([sys.executable, "-c", launch, *arguments],
                            input=json.dumps(record), env=env, cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert (scoped.returncode, scoped.stdout, scoped.stderr) == (direct.returncode, direct.stdout, direct.stderr)
    assert scoped.returncode == 1 and "invalid" in scoped.stderr.lower()
    profile, = (Path(env["RUNNER_TEMP"]) / "ci-profile").glob("nodewerkc-*.jsonl")
    assert json.loads(profile.read_text(encoding="utf-8").splitlines()[-1])["returncode"] == scoped.returncode


def test_only_scoped_gui_requests_inherit_and_drain_superseded_worker(monkeypatch):
    context = ContextVar("fixture Studio helper", default="ambient")
    started, cancelled, release, finished, scoped_done = [Event() for _ in range(5)]
    observations = []
    calls = []

    def next_job(tick):
        job = SimpleNamespace(job_id=len(calls) + 1)
        calls.append(job.job_id)
        return job

    dispatcher = gui.PreviewDispatcher(SimpleNamespace(
        session=SimpleNamespace(document=compiler.load_graph(ROOT / "fixtures/nw08/shader_edit_probe.nwgraph")),
        submit_preview=next_job, cancel_preview=lambda token: cancelled.set() or True,
    ))

    def work(token, serial):
        observations.append((token.job_id, context.get()))
        if token.job_id == 2:
            started.set()
            assert release.wait(5)
            finished.set()

    monkeypatch.setattr(dispatcher, "_work", work)
    default = context.set("parent-default")
    try:
        dispatcher.request()
        dispatcher._thread.join(2)
    finally:
        context.reset(default)
    assert observations == [(1, "ambient")]

    def scoped_session():
        token = context.set("pinned")
        try:
            with gui._joined_hosted_preview_workers():
                dispatcher.request()
                assert started.wait(2)
                dispatcher.request()
                dispatcher._thread.join(2)
                assert not dispatcher.busy
            scoped_done.set()
        finally:
            context.reset(token)

    controller = Thread(target=scoped_session, daemon=True)
    controller.start()
    try:
        assert started.wait(2) and cancelled.wait(2)
        assert not scoped_done.wait(0.1) and not finished.is_set()
    finally:
        release.set()
        controller.join(5)
    assert scoped_done.is_set() and finished.is_set()
    assert observations == [(1, "ambient"), (2, "pinned"), (3, "pinned")]


def test_benchmark_only_selects_one_authoring_proof_with_default_original_cli():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    author = workflow.split("\n  windows-authoring:\n", 1)[1].split("\n  windows-film:\n", 1)[0]
    assert workflow.count("NW18_STUDIO_HELPER_TRIAL:") == author.count("NW18_STUDIO_HELPER_TRIAL:") == 1
    assert "options: ['default', 'pinned']" in workflow
    assert "github.event_name == 'workflow_dispatch' && inputs.source == '' && inputs.delivery == ''" in author
    assert "fromJSON(needs.plan.outputs.plan).revision == github.sha" in author
    integration = author.split("    - name: Run Windows integration validation (real export path)\n", 1)[1].split("\n    - name:", 1)[0]
    assert "shell: pwsh" in integration and "shell: bash" not in integration
    assert "$integration = 'tools/nw08_windows_integration.py'" in integration
    assert "$integration = 'tools/ci/studio_trial.py'" in integration
    assert "python @proof $integration" in integration
    assert integration.index("if ($status -ne 0 -and $status -ne 2)") < integration.index("report = json.loads")
    assert integration.index("if ($LASTEXITCODE -ne 0)") < integration.index("if ($status -eq 2)")
    assert "receipt --job windows-authoring" in author
    assert "runtime_fence_safe_cache" in author and "real_preview" in author
