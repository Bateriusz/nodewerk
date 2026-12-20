"""Boundaries that keep fast feedback scoped and manual execution source-bound."""
import json
import os
from pathlib import Path, PurePosixPath
from queue import Queue
import re
import shutil
import subprocess
import sys
import textwrap
from threading import Thread
import time
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/ci"))
import development as dev


@pytest.fixture
def test_root(tmp_path):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_small.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("value", ["[]", "{}", '[1]', '["--help"]', '["tests"]',
    '["tests/../test_small.py"]', '["/tests/test_small.py"]', '["tests//test_small.py"]',
    '["tests/test_missing.py"]', '["tests/test_small.py", "tests/test_small.py"]',
    '["tests/test_small.py::--collect-only"]', '["tests/test_small.py::"]',
    '["tests/test_small.py\\n--help"]', '["tests/test_small.py --help"]'])
def test_selector_rejects_empty_escaping_unknown_or_option_inputs(test_root, value):
    with pytest.raises(ValueError):
        dev.selectors(value, test_root)


def test_selector_accepts_file_or_specific_parameter_as_data(test_root):
    choices = ["tests/test_small.py::test_ok[a b;$(no-shell)]"]
    assert dev.selectors(json.dumps(choices), test_root) == choices
    assert dev.selectors('["tests/test_small.py"]', test_root) == ["tests/test_small.py"]


def test_selector_rejects_symlink_even_within_test_directory(test_root):
    (test_root / "tests/link.py").symlink_to(test_root / "tests/test_small.py")
    with pytest.raises(ValueError, match="symlinks"):
        dev.selectors('["tests/link.py"]', test_root)


def _focused_subprocess(root, selected):
    code = """
import json, os, sys
from pathlib import Path
sys.path.insert(0, os.environ['DEVELOPMENT_MODULE'])
import development
root = Path.cwd()
selected = development.selectors(os.environ['FOCUSED_SELECTION'], root)
raise SystemExit(development.focused(selected, root / 'out', {'role': 'focused-tests'}, root))
"""
    result = subprocess.run([sys.executable, "-c", code], cwd=root,
        env={**os.environ, "DEVELOPMENT_MODULE": str(ROOT / "tools/ci"),
             "FOCUSED_SELECTION": json.dumps(selected), "PYTEST_ADDOPTS": "--collect-only"},
        capture_output=True, text=True)
    record = json.loads((root / "out/focused-receipt.json").read_text())
    return result, record


def test_focused_executes_selected_nodes_and_ignores_ambient_options(test_root):
    (test_root / "tests/test_other.py").write_text("raise RuntimeError('must not collect')\n")
    result, record = _focused_subprocess(test_root, ["tests/test_small.py::test_ok"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert record["collected"] == ["tests/test_small.py::test_ok"]
    assert record["results"] == {"tests/test_small.py::test_ok": {
        "setup": "passed", "call": "passed", "teardown": "passed"}}


def test_windows_focused_streams_owned_child_before_exit(test_root):
    _check_stream(test_root, "focused_native_setup")


def test_windows_focused_streams_owned_two_group_child_before_exit(test_root):
    _check_stream(test_root, "channels15_groups_native")


def _check_stream(test_root, module):
    (test_root / "work.py").write_text(textwrap.dedent("""\
        from pathlib import Path
        import sys
        import time

        print("child before release", flush=True)
        while not Path("continue").exists():
            time.sleep(.025)
        print("child after release", file=sys.stderr, flush=True)
        """), encoding="utf-8")
    (test_root / "tests/test_small.py").write_text(textwrap.dedent("""\
        from pathlib import Path
        import subprocess
        import sys
        import time
        import pytest
        import MODULE_TO_TEST as setup

        def test_ok():
            root = Path.cwd()
            expires = time.monotonic() + 15
            work = setup.guard.Deadline(expires - 2, "focused test work")
            cleanup = setup.guard.Deadline(expires, "focused test retirement")
            setup.setup_command(work, cleanup, [sys.executable, "work.py"], cwd=root, log=root / "ready.log")
            with pytest.raises(subprocess.TimeoutExpired):
                setup.setup_command(work, cleanup, [sys.executable, "-c", "import time; time.sleep(30)"],
                                    cwd=root, log=root / "slow.log", timeout=.3)
            setup.setup_command(work, cleanup, [sys.executable, "-c", "raise SystemExit(17)"],
                                cwd=root, log=root / "failed.log")
        """).replace("MODULE_TO_TEST", module), encoding="utf-8")
    code = textwrap.dedent("""\
        import os, sys
        from pathlib import Path
        from types import SimpleNamespace
        sys.path.insert(0, os.environ["DEVELOPMENT_MODULE"])
        import development
        development.sys = SimpleNamespace(platform="win32")
        root = Path.cwd()
        raise SystemExit(development.focused(["tests/test_small.py::test_ok"], root / "out",
                                             {"role": "focused-tests"}, root))
        """)
    with subprocess.Popen([sys.executable, "-c", code], cwd=test_root, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                          env={**os.environ, "DEVELOPMENT_MODULE": str(ROOT / "tools/ci")}) as process:
        lines = Queue()

        def collect():
            for line in process.stdout:
                lines.put(line.rstrip())
            lines.put(None)

        reader = Thread(target=collect, daemon=True)
        reader.start()
        observed = []
        deadline = time.monotonic() + 20
        try:
            while True:
                line = lines.get(timeout=max(.01, deadline - time.monotonic()))
                if line is None:
                    break
                observed.append(line)
                if line == "[ready] child before release" and not (test_root / "continue").exists():
                    assert process.poll() is None
                    (test_root / "continue").touch()
            code = process.wait(timeout=2)
        finally:
            if process.poll() is None:
                process.kill()
            reader.join(timeout=2)
        assert code == 1, observed
    assert any(line.startswith("START focused ready") for line in observed)
    assert "[ready] child before release" in observed and "[ready] child after release" in observed
    assert any(line.startswith("END focused ready") and "exit=0" in line for line in observed)
    assert any(line.startswith("FAIL focused slow") and "reason=timeout" in line for line in observed)
    assert any(line.startswith("FAIL focused failed") and "exit=17" in line for line in observed)
    command, *evidence = (test_root / "ready.log").read_text(encoding="utf-8").splitlines()
    assert json.loads(command) == [sys.executable, "work.py"]
    assert evidence == ["child before release", "child after release"]
    receipt = json.loads((test_root / "out/focused-receipt.json").read_text(encoding="utf-8"))
    assert receipt["collected"] == ["tests/test_small.py::test_ok"]
    assert receipt["results"]["tests/test_small.py::test_ok"]["call"] == "failed"


@pytest.mark.parametrize("source", [
    "import pytest\ndef test_ok():\n    pytest.skip('not executed')\n",
    "import pytest\npytest.skip('whole module', allow_module_level=True)\n",
    "def test_ok():\n    assert False\n",
    "# No tests\n",
])
def test_focused_cannot_pass_failed_skipped_or_empty_collection(test_root, source):
    (test_root / "tests/test_small.py").write_text(source)
    result, record = _focused_subprocess(test_root, ["tests/test_small.py"])
    assert result.returncode != 0
    assert record["exit_code"] != 0


def test_build_failures_stop_before_later_commands_and_record_nonzero(tmp_path, monkeypatch):
    manifest = tmp_path / "benchmarks/toolchain-manifest.v1.json"
    manifest.parent.mkdir()
    manifest.write_text('{}')
    monkeypatch.setattr(dev, "os", SimpleNamespace(name="nt"))
    calls = []
    def run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=17 if len(calls) == 2 else 0)
    monkeypatch.setattr(dev.subprocess, "run", run)
    output = tmp_path / "build"
    assert dev.build(output, {"role": "buildability"}, tmp_path) == 17
    record = json.loads((output / "build-receipt.json").read_text())
    assert len(calls) == 2 and record["commands"][-1]["exit_code"] == 17
    assert record["status"] == "failure" and not record["outputs"]


def test_successful_command_without_executable_is_not_a_pass(tmp_path, monkeypatch):
    manifest = tmp_path / "benchmarks/toolchain-manifest.v1.json"
    manifest.parent.mkdir()
    manifest.write_text('{}')
    monkeypatch.setattr(dev, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(dev.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0))
    output = tmp_path / "build"
    with pytest.raises(ValueError, match="missing built executable"):
        dev.build(output, {"role": "buildability"}, tmp_path)
    assert json.loads((output / "build-receipt.json").read_text())["status"] == "failure"


def test_build_commands_cover_native_tools_and_reuse_local_headers(tmp_path):
    # A direct tools/ci script is not launched with pytest's sys.path.
    # Reproduce that entry shape in a clean interpreter; the lazy native
    # memory sampler must resolve the same package even on Windows.
    subprocess.run([sys.executable, "-I", "-c",
        "import sys; sys.path.insert(0, sys.argv[1]); "
        "import runner_budget; from ci.native_budget import host_sample; "
        "assert callable(host_sample)",
        str(ROOT / "tools/ci")], cwd=tmp_path, check=True, timeout=30)
    commands = dict(dev.build_commands(tmp_path / "out", tmp_path))
    assert commands["build-compiler-player"][-5:] == ["--target", "nodewerkc", "nw_procedural_image_player", "--parallel", "2"]
    assert "-DCMAKE_BUILD_TYPE=Debug" in commands["configure-studio"]
    assert f"-DNW_STUDIO_RUNTIME_BUILD_DIR={tmp_path / 'out/runtime'}" in commands["configure-studio"]
    assert commands["build-studio"][-4:] == ["--target", "nodewerk-studio-preview", "--parallel", "2"]
    for count in (1, 4, 8):
        dynamic = dict(dev.build_commands(tmp_path / "out", tmp_path, diagnostic=True, jobs=count))
        for name in ("build-compiler-player", "build-studio", "build-diagnostics"):
            assert dynamic[name][-2:] == ["--parallel", str(count)]
    assert not any(part in ("pytest", "--film-capture") for command in commands.values() for part in command)


@pytest.mark.parametrize(("total", "budgets"), [(4, [2, 1, 1]), (6, [2, 2, 2]), (8, [3, 3, 2])])
def test_owned_diagnostic_build_uses_measured_parallel_waves(tmp_path, monkeypatch, total, budgets):
    from types import SimpleNamespace
    import runner_budget

    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(runner_budget, "hosted_build_slots", lambda: total)
    calls, batches = [], []

    class Owner:
        def call(self, name, family, argv, *, cwd, env, phase):
            calls.append((name, argv, env["NW_CI_CPU_SLOTS"], phase))
            return SimpleNamespace(returncode=0)

        def family(self):
            return object()

    def schedule(tasks, *, owner, max_workers=None, total=None):
        batches.append([(name, max_workers, total) for name, _, _ in tasks])
        for _, _, action in tasks:
            action(1, owner.family())

        class Report:
            def require_success(self):
                return []

        return Report()

    monkeypatch.setattr(runner_budget, "OwnedBuilds", lambda *args: Owner())
    monkeypatch.setattr(runner_budget, "run_independent_owned", schedule)
    record = {"configuration": {}, "commands": []}
    dev.run_hosted_build(tmp_path / "out", {"role": "diagnostic"}, tmp_path,
                         record, diagnostic=True)

    assert [name for name, _, _ in batches[0]] == ["release-headers", "python-checks"]
    assert [name for name, _, _ in batches[1]] == ["release", "studio", "diagnostics"]
    assert record["configuration"]["outer_workers"] == 3
    assert record["configuration"]["child_budgets"] == budgets
    assert record["configuration"]["release_link_threads"] == min(budgets)
    configure = next(argv for name, argv, _, _ in calls if name == "release-headers/configure-release")
    assert f"-DNW_CI_SINGLE_LINK_THREADS={min(budgets)}" in configure
    assert [entry[0] for entry in calls[-2:]] == [
        "diagnostics/configure-diagnostics", "diagnostics/build-diagnostics"]
    assert calls[-1][1][-2:] == ["--parallel", "1"]
    workflow = (ROOT / ".github/workflows/diagnostic-artifacts.yml").read_text()
    assert "development.py build --diagnostic --owned-parallel" in workflow


def test_output_manifest_is_bound_to_actual_bytes(tmp_path):
    for relative in dev.BUILD_OUTPUTS.values():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"MZfixture")
    first = dev.output_hashes(tmp_path)
    (tmp_path / dev.BUILD_OUTPUTS["compiler"]).write_bytes(b"MZdifferent")
    assert dev.output_hashes(tmp_path)["compiler"]["sha256"] != first["compiler"]["sha256"]
    with pytest.raises(ValueError, match="diagnostic-player"):
        dev.output_hashes(tmp_path, diagnostic=True)


def test_fixture_outputs_follow_the_real_cmake_staging_function(tmp_path):
    """Evaluate the real CMake path policy, without pretending to compile on Windows."""
    project = (ROOT / "CMakeLists.txt").read_text()
    outputs = {**dev.BUILD_OUTPUTS, **dev.DIAGNOSTIC_OUTPUTS}
    helper = ROOT / "cmake/DependencyCheck.cmake"
    for role, relative in outputs.items():
        if role in ("compiler", "studio"):
            continue
        target = PurePosixPath(relative).stem
        fixture = re.search(r'nw_attach_dependency_check\(' + re.escape(target) + r' "([^"]+)"\)', project).group(1)
        build_root = (tmp_path / PurePosixPath(relative).parts[0]).as_posix()
        script = tmp_path / "paths.cmake"
        script.write_text(
            f'include("{helper.as_posix()}")\n'
            'set(Python3_Interpreter_FOUND FALSE)\n'
            f'set(CMAKE_BINARY_DIR "{build_root}")\n'
            'function(set_target_properties target)\n'
            '  message("ACTUAL_PROPERTIES=${ARGV}")\n'
            'endfunction()\n'
            f'nw_attach_dependency_check({target} "{fixture}")\n')
        result = subprocess.run(["cmake", "-P", str(script)], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        expected = (tmp_path / relative).parent.as_posix()
        assert "RUNTIME_OUTPUT_DIRECTORY;" + expected + ";" in result.stderr


def test_diagnostic_bundle_contains_only_bound_general_outputs(tmp_path):
    import hashlib
    output = tmp_path / "out"
    for relative in {**dev.BUILD_OUTPUTS, **dev.DIAGNOSTIC_OUTPUTS}.values():
        path = output / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"MZfixture")
    (tmp_path / "benchmarks").mkdir()
    (tmp_path / "benchmarks/toolchain-manifest.v1.json").write_text('{}')
    (tmp_path / "fixtures/nw03").mkdir(parents=True)
    (tmp_path / "fixtures/nw03/math_noise.nwgraph").write_text('input')
    record = {"outputs": dev.output_hashes(output, diagnostic=True), "claim": "diagnostic-build-only"}
    dev.stage_diagnostics(output, record, tmp_path)
    bundle = output / "bundle"
    hashes = json.loads((bundle / "sha256.json").read_text())
    assert all(hashlib.sha256((bundle / name).read_bytes()).hexdigest() == digest
               for name, digest in hashes.items())
    assert {item["download_path"] for item in record["outputs"].values()} <= set(hashes)
    assert "not production demos, qualified hardware bundles" in (bundle / "README.md").read_text()
    assert not any(Path(name).is_absolute() for name in hashes)


def test_context_binds_the_exact_merge_parents_and_tree(tmp_path, monkeypatch):
    base, head, merge, tree = (char * 40 for char in "abcd")
    repository = {"full_name": "Bateriusz/nodewerk"}
    payload = {"number": 234, "repository": repository,
               "pull_request": {"base": {"ref": "main", "sha": base, "repo": repository},
                                "head": {"sha": head, "repo": repository}}}
    event = tmp_path / "event.json"
    event.write_text(json.dumps(payload))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    for key, value in {"GITHUB_SHA": merge, "GITHUB_EVENT_NAME": "pull_request",
                       "GITHUB_REF": "refs/pull/234/merge", "GITHUB_REPOSITORY": "Bateriusz/nodewerk",
                       "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "2"}.items():
        monkeypatch.setenv(key, value)
    responses = {("rev-parse", "HEAD"): merge, ("rev-parse", "HEAD^{tree}"): tree,
                 ("status", "--porcelain", "--untracked-files=no"): "",
                 ("rev-list", "--parents", "-n", "1", merge): f"{merge} {base} {head}",
                 ("rev-list", "--first-parent", "refs/remotes/origin/main"): base}
    monkeypatch.setattr(dev, "git", lambda root, *args: responses[args])
    monkeypatch.setattr(dev.release_samples, "git", lambda root, *args: responses[args].encode())
    identity = dev.context(tmp_path)
    assert identity["tree"] == tree and identity["head_sha"] == head
    actual_base = "e" * 40
    responses[("rev-list", "--parents", "-n", "1", merge)] = f"{merge} {actual_base} {head}"
    responses[("rev-list", "--first-parent", "refs/remotes/origin/main")] = actual_base + "\n" + base
    identity = dev.context(tmp_path)
    assert identity["base_sha"] == actual_base and identity["advertised_base_sha"] == base
    responses[("rev-list", "--parents", "-n", "1", merge)] = f"{merge} {head} {base}"
    with pytest.raises(ValueError, match="parents"):
        dev.context(tmp_path)


def test_manual_context_rejects_another_attempt_or_checkout(tmp_path, monkeypatch):
    sha = "a" * 40
    identity = {"source_sha": sha, "source_ref": "refs/heads/topic", "repository": "Bateriusz/nodewerk",
                "run_id": "123", "run_attempt": "1", "role": "focused-tests"}
    for key, value in {"GITHUB_SHA": sha, "GITHUB_EVENT_NAME": "workflow_dispatch",
                       "GITHUB_REF": "refs/heads/topic", "GITHUB_REPOSITORY": "Bateriusz/nodewerk",
                       "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "2",
                       "NW_CI_CONTEXT": json.dumps(identity)}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(dev, "git", lambda root, *args: "" if args[0] == "status" else sha)
    with pytest.raises(ValueError, match="manual context"):
        dev.context(tmp_path)
    monkeypatch.setenv("GITHUB_SHA", "b" * 40)
    with pytest.raises(ValueError, match="exact workflow source"):
        dev.context(tmp_path)


def _workflow(name):
    return (ROOT / ".github/workflows" / name).read_text()


def _guard(workflow, pr=None, *, checkout=None, **changes):
    assert shutil.which("node"), "Node is required to exercise the actual workflow authorization script"
    sha = changes.pop("source", "a" * 40)
    request = {
        "context": {"eventName": "workflow_dispatch", "sha": sha, "ref": "refs/heads/topic",
                    "repo": {"owner": "Bateriusz", "repo": "nodewerk"}, "runId": 123},
        "pr": pr or {"number": 234, "state": "open", "head": {"sha": sha, "ref": "topic",
            "repo": {"full_name": "Bateriusz/nodewerk"}}, "base": {
            "ref": "main", "sha": changes.pop("advertised", "b" * 40),
            "repo": {"full_name": "Bateriusz/nodewerk"}}},
        "refs": {"heads/main": "b" * 40, "heads/topic": sha},
        "main": {"sha": sha},
    }
    request.update(changes.pop("payload", {}))
    scripts = [textwrap.dedent(body) for body in re.findall(
        r"        script: \|\n((?:          .*(?:\n|$))+)", _workflow(workflow))]
    resolve = scripts[1] if checkout else ""
    harness = """
import {createRequire} from 'node:module';
const require = createRequire(import.meta.url);
const data = JSON.parse(process.env.PROBE_DATA);
const context = data.context;
const outputs = {};
let second = false;
const github = {rest: {
  pulls: {get: async () => ({data: second && data.closed ? {...data.pr, state: 'closed'} : data.pr})},
  repos: {getCommit: async () => ({data: data.main})},
  git: {
    getRef: async ({ref}) => {
      if (!data.refs[ref]) throw new Error('missing ref');
      const sha = second && data.move === ref ? 'f'.repeat(40) : data.refs[ref];
      return {data: {ref: 'refs/' + ref, object: {type: data.kind || 'commit', sha}}};
    },
    getCommit: async ({commit_sha}) => ({data: {sha: commit_sha,
      parents: data.parents.map(sha => ({sha}))}})
  }
}};
const core = {info: () => {}, setOutput: (key, value) => {
  if (!['started', 'identity', 'snapshot'].includes(key)) throw new Error('unexpected output');
  outputs[key] = value;
}};
try {
  await (async () => { AUTHORIZE })();
  if (data.context.eventName === 'workflow_dispatch' && process.env.EXPECT_TIMING &&
      !/^[0-9]{13}$/.test(outputs.started)) throw new Error('missing start time');
  if (process.env.RUN_RESOLVE) {
    second = true;
    process.env.ADVERTISED = outputs.identity;
    process.env.SNAPSHOT = outputs.snapshot;
    delete outputs.identity;
    await (async () => { RESOLVE })();
  }
  process.stdout.write(outputs.identity);
} catch (error) { process.stderr.write(error.message); process.exitCode = 1; }
""".replace("{ AUTHORIZE }", "{ " + scripts[0] + " }").replace("{ RESOLVE }", "{ " + resolve + " }")
    return subprocess.run(["node", "--input-type=module", "-e", harness], capture_output=True, text=True,
        cwd=checkout, timeout=15,
        env={**os.environ, "RUN_RESOLVE": "1" if checkout else "",
             "EXPECT_TIMING": "1" if workflow == "pr-focused-tests.yml" else "",
             "PROBE_DATA": json.dumps(request), "EXPECTED_SOURCE": sha,
             "EXPECTED_PR": "234", "SELECTED_RUNNER": "ubuntu", "GITHUB_RUN_ATTEMPT": "2", **changes})


@pytest.mark.parametrize("workflow", ["pr-focused-tests.yml", "diagnostic-artifacts.yml"])
def test_actual_manual_guard_accepts_only_matching_open_source(workflow):
    result = _guard(workflow)
    assert result.returncode == 0, result.stderr
    identity = json.loads(result.stdout)
    assert identity["source_ref"] == "refs/heads/topic" and identity["run_attempt"] == "2"
    assert _guard(workflow, EXPECTED_SOURCE="c" * 40).returncode != 0
    for field, value in [("state", "closed"), ("head", {"sha": "c" * 40, "ref": "topic",
            "repo": {"full_name": "Bateriusz/nodewerk"}}), ("base", {"ref": "other", "sha": "b" * 40})]:
        pr = {"number": 234, "state": "open", "head": {"sha": "a" * 40, "ref": "topic",
            "repo": {"full_name": "Bateriusz/nodewerk"}}, "base": {"ref": "main", "sha": "b" * 40}}
        pr[field] = value
        assert _guard(workflow, pr).returncode != 0


def test_focused_guard_rejects_main_and_foreign_branch_context(tmp_path):
    request = {"context": {"eventName": "workflow_dispatch", "sha": "a" * 40, "ref": "refs/heads/main",
        "repo": {"owner": "Bateriusz", "repo": "nodewerk"}, "runId": 123}}
    assert _guard("pr-focused-tests.yml", payload=request).returncode != 0
    assert _guard("pr-focused-tests.yml", SELECTED_RUNNER="self-hosted").returncode != 0
    assert _guard("diagnostic-artifacts.yml", EXPECTED_PR="0").returncode != 0

    def git(*args):
        return subprocess.check_output(["git", "-c", "user.name=Fixture", "-c",
            "user.email=fixture@example.invalid", *args], cwd=tmp_path, text=True, timeout=10).strip()

    git("init", "-q")
    revisions = []
    for label in ("old", "main", "topic"):
        git("commit", "-q", "--allow-empty", "-m", label)
        revisions.append(git("rev-parse", "HEAD"))
    old, main, head = revisions
    git("update-ref", "refs/remotes/origin/main", main)
    merge = "pull/234/merge"
    refs = {"heads/main": main, "heads/topic": head}

    def run(base, **payload):
        return _guard("pr-focused-tests.yml", checkout=tmp_path, source=head, advertised=base,
                      payload={"refs": refs, "parents": [main, head], **payload})

    equal = run(main)
    assert equal.returncode == 0, equal.stderr
    assert run(old).returncode != 0  # No synthetic ref.
    refs[merge] = "d" * 40
    stale = run(old)
    assert stale.returncode == 0, stale.stderr
    assert json.loads(stale.stdout) == json.loads(equal.stdout) == {
        "role": "focused-tests", "repository": "Bateriusz/nodewerk", "source_sha": head,
        "source_ref": "refs/heads/topic", "pr_number": 234, "head_sha": head,
        "base_sha": main, "run_id": "123", "run_attempt": "2"}
    assert run(head).returncode != 0  # Ahead of main.
    for parents in ([head, main], [main], [main, old], [main, head, old]):
        assert run(old, parents=parents).returncode != 0
    for ref in refs:
        assert run(old, move=ref).returncode != 0
    assert run(old, closed=True).returncode != 0
    assert run(old, kind="tag").returncode != 0
    git("update-ref", "refs/remotes/origin/main", old)
    assert run(old).returncode != 0


def test_workflow_roles_are_separate_and_authorization_precedes_checkout():
    fast = _workflow("pr-build.yml")
    assert "'on':\n  pull_request:" in fast and "workflow_dispatch:" not in fast
    assert "types: [opened, reopened, synchronize]" in fast
    assert re.findall(r"^  ([a-z0-9-]+):\n    runs-on:", fast, re.M) == ["pr-build"]
    for name in ("pr-focused-tests.yml", "diagnostic-artifacts.yml"):
        workflow = _workflow(name)
        assert "'on':\n  workflow_dispatch:" in workflow and "\n  pull_request:" not in workflow
        assert workflow.index("id: authorize") < workflow.index("uses: actions/checkout")
        assert "persist-credentials: false" in workflow
        assert "contents: read" in workflow and "pull-requests: read" in workflow
        assert ": write" not in workflow
        assert "ci-verdict" not in workflow


def test_windows_focused_restores_stock_selection_and_serial_entry(test_root, monkeypatch):
    # Files/node IDs were accepted before NW-53 without a parallel allowlist.
    # Test the authenticated CLI boundary with the Windows route indicator,
    # then run the actual original serial helper on this portable synthetic test.
    monkeypatch.setattr(dev, "sys", SimpleNamespace(platform="win32", stderr=sys.stderr))
    monkeypatch.setattr(dev, "context", lambda: {"role": "focused-tests"})
    real_selectors = dev.selectors
    monkeypatch.setattr(dev, "selectors", lambda value: real_selectors(value, test_root))
    real_focused = dev.focused
    monkeypatch.setattr(dev, "focused", lambda selected, output, identity:
                        real_focused(selected, output, identity, test_root))
    monkeypatch.chdir(test_root)
    monkeypatch.setenv("PYTEST_ADDOPTS", "--collect-only")
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    for item in ("tests/test_small.py", "tests/test_small.py::test_ok"):
        assert dev.main(["select", "--tests-json", json.dumps([item])]) == 0
    command = ["focused", "--tests-json", '["tests/test_small.py"]',
               "--output", str(test_root / "out")]
    assert dev.main(command) == 0
    record = json.loads((test_root / "out/focused-receipt.json").read_text())
    assert "allocation" not in record and "actual_workers" not in record
    assert record["collected"] == ["tests/test_small.py::test_ok"]
    assert record["results"]["tests/test_small.py::test_ok"] == {
        "setup": "passed", "call": "passed", "teardown": "passed"}
    assert dev.main([*command, "--hosted-workers"]) != 0


def test_windows_focused_workflow_preserves_auth_validation_and_stock_commands():
    workflow = _workflow("pr-focused-tests.yml")
    assert workflow.index("id: authorize") < workflow.index("uses: actions/checkout")
    assert workflow.index("id: resolve") < workflow.index("development.py select")
    assert workflow.count("NW_CI_CONTEXT: ${{ steps.resolve.outputs.identity }}") == 6
    assert workflow.count("if: always() && steps.resolve.outcome == 'success'") == 3
    assert workflow.index("development.py select") < workflow.index("development.py classify")
    assert workflow.index("development.py classify") < workflow.index("uses: ./.github/actions/windows-build")
    assert "steps.workload.outputs.mode != 'isolated-cpu'" in workflow
    assert "steps.workload.outputs.mode == 'native-serial'" in workflow
    assert "steps.workload.outputs.mode == 'isolated-native'" in workflow
    assert "python -m pip install -r ci/portable-pytest-requirements.txt" in workflow
    assert "continue-on-error" not in workflow
    assert workflow.count("focused --hosted-workers") == 2
    assert "development.py validate-evidence --output build/pr-focused" in workflow
    assert "steps.focused_evidence.outcome == 'success'" in workflow
    assert "!build/pr-focused/evidence/**/.git/**" in workflow
    assert "test_real_windows_spatial_studio_export_and_native_reader" not in workflow
    assert "vars." not in workflow
    assert "statuses: write" not in workflow
    assert _guard("pr-focused-tests.yml", SELECTED_RUNNER="windows").returncode == 0
    assert _guard("pr-focused-tests.yml", SELECTED_RUNNER="windows", EXPECTED_SOURCE="c" * 40).returncode != 0


def test_focused_workload_requires_reviewed_exact_selection_and_unchanged_inputs(tmp_path, monkeypatch):
    node = "tests/test_small.py::test_ok"
    harness = "tests/test_harness.py::test_ok"
    added = "tests/test_added.py::test_ok"
    identity = {"base_sha": "b" * 40}
    name = "ci/focused-workloads.v1.json"
    base = {"schema": "nodewerk-focused-workloads-v1", "workloads": [
        {"mode": "isolated-cpu", "nodes": [node], "inputs": ["tests/test_small.py"]},
        {"mode": "isolated-harness", "nodes": [harness], "inputs": ["tools/", "tests/test_harness.py"]}]}
    candidate = json.loads(json.dumps(base))
    changed = []
    base_present = True
    def git_stub(root, *args):
        if args == ("show", "HEAD:" + name):
            return json.dumps(candidate, indent=2)
        if args == ("ls-tree", identity["base_sha"], "--", name):
            return "100644 blob " + "c" * 40 + "\t" + name if base_present else ""
        if args == ("show", identity["base_sha"] + ":" + name):
            return json.dumps(base)
        assert args == ("diff", "--name-only", "--no-renames", "-z", identity["base_sha"], "HEAD")
        return "\0".join(changed)
    monkeypatch.setattr(dev, "git", git_stub)
    def classify(*nodes):
        return dev.focused_workload(tmp_path, identity, list(nodes), "windows")
    assert classify(node) == "isolated-cpu"
    assert classify(harness) == "isolated-harness"
    assert classify() == classify("tests/test_small.py") == classify(node, harness) == "native-serial"
    changed[:] = ["tests/test_small.py", "tools/helper.py"]
    assert classify(node) == classify(harness) == "native-serial"
    changed.append(name)
    # A reformat or reordering is not a new selected declaration.
    candidate["workloads"].reverse()
    candidate["workloads"][0]["inputs"].reverse()
    assert classify(node) == classify(harness) == "native-serial"
    # Adding a new unrelated class qualifies only that declaration.
    candidate["workloads"].append({"mode": "isolated-cpu", "nodes": [added], "inputs": ["tools/"]})
    assert classify(added) == "isolated-cpu"
    assert classify(node) == classify(harness) == classify(added, harness) == "native-serial"
    # A genuinely revised selected declaration can itself be qualified.
    candidate["workloads"][0]["inputs"].append("tests/extra.py")
    assert classify(harness) == "isolated-harness"
    assert classify(node) == "native-serial"
    # The first registry adoption can qualify all declared exact classes.
    base_present = False
    assert classify(node) == "isolated-cpu"
    assert classify(harness) == "isolated-harness"
    assert classify(node, added) == "native-serial"
    base_present = True
    def unreadable_base(root, *args):
        if args == ("show", identity["base_sha"] + ":" + name):
            raise subprocess.CalledProcessError(1, ["git"])
        return git_stub(root, *args)
    monkeypatch.setattr(dev, "git", unreadable_base)
    assert classify(added) == "native-serial"


def test_focused_evidence_rejects_unapproved_hidden_paths(tmp_path, monkeypatch):
    import hashlib

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    source = repo / "samples/example"
    source.mkdir(parents=True)
    contents = {".gitattributes": b"* text=auto\n", ".gitignore": b"build/\n",
                "delivery.json": b'{"example": true}\n', "example.nwgraph": b"tracked graph\n"}
    for name, data in contents.items():
        (source / name).write_bytes(data)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=CI", "-c", "user.email=ci@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "-qm", "source kit"], check=True)
    revision = dev.git(repo, "rev-parse", "HEAD")
    tree = dev.git(repo, "rev-parse", "HEAD^{tree}")
    inputs = {}
    for name in contents:
        path = "samples/example/" + name
        inputs[path] = {"role": "repo-metadata" if name.startswith(".") else "source",
                        "name": name, "blob": dev.git(repo, "rev-parse", "HEAD:" + path)}
    def catalog(root, sha):
        assert root == repo and sha == revision
        return {"example": {"inputs": inputs}}
    monkeypatch.setattr(dev.release_samples, "catalog", catalog)
    identity = {"role": "focused-tests", "source_sha": revision, "head_sha": revision,
                "tree": tree, "repository": "example/repo", "run_id": "123", "run_attempt": "1"}
    selector = "tests/test_small.py::test_ok"
    output = tmp_path / "output"
    evidence = output / "evidence"
    evidence.mkdir(parents=True)
    receipt = {"schema": "nodewerk-focused-tests-v1", "identity": identity, "exit_code": 0,
               "selection_failure": None, "requested": [selector], "collected": [selector],
               "results": {selector: {"setup": "passed", "call": "passed", "teardown": "passed"}}}
    (output / "focused-receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
    def validate():
        dev.validate_focused_evidence(output, identity, repo)
    def seal(folder, bound=None):
        record = {"role": "focused-source-example.v1", "identity": bound or {**identity, "selector": selector},
                  "files": {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                            for p in folder.rglob("*") if p.is_file() and p != folder / "ci-payload.json"
                            and ".git" not in p.relative_to(folder).parts}}
        (folder / "ci-payload.json").write_text(json.dumps(record), encoding="utf-8")

    # The generic upload handles both an editable-source layout and the
    # nested source kit layout used by the retained focused native evidence.
    for role, relative in (("editable-source", "source"), ("start004-studio", "candidate/source")):
        folder = evidence / role
        kit = folder / relative
        kit.mkdir(parents=True)
        for name, entry in inputs.items():
            (kit / entry["name"]).write_bytes(dev.release_samples.git(repo, "cat-file", "blob", entry["blob"]))
        (folder / "ordinary.json").write_text("{}", encoding="utf-8")
        seal(folder)
    validate()
    monkeypatch.setattr(dev, "context", lambda: identity)
    monkeypatch.setattr(dev, "ROOT", repo)
    assert dev.main(["validate-evidence", "--output", str(output)]) == 0
    folder = evidence / "start004-studio"
    kit = folder / "candidate/source"
    # A byte-for-byte metadata file outside the exact kit is not admitted.
    unrelated = folder / ".gitignore"
    unrelated.write_bytes((kit / ".gitignore").read_bytes())
    seal(folder)
    with pytest.raises(ValueError, match="tracked source kit"):
        validate()
    unrelated.unlink()
    # Modified metadata fails even after the surrounding seal is recomputed.
    original = (kit / ".gitattributes").read_bytes()
    (kit / ".gitattributes").write_bytes(b"changed metadata\n")
    seal(folder)
    with pytest.raises(ValueError, match="tracked source kit"):
        validate()
    (kit / ".gitattributes").write_bytes(original)
    seal(folder, {**identity, "run_attempt": "2", "selector": selector})
    with pytest.raises(ValueError, match="foreign or unselected seal"):
        validate()
    seal(folder)
    (folder / "ordinary.json").write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="sealed upload inventory"):
        validate()
    seal(folder)
    (folder / "ci-payload.json").unlink()
    with pytest.raises(ValueError, match="enclosing source-bound seal"):
        validate()
    seal(folder)
    (evidence / ".env").write_text("not for artifacts", encoding="utf-8")
    with pytest.raises(ValueError, match="hidden"):
        validate()
    (evidence / ".env").unlink()
    validate()


def test_windows_focused_cli_invalid_selector_or_role_cannot_start_pytest(test_root, monkeypatch):
    monkeypatch.setattr(dev, "sys", SimpleNamespace(platform="win32", stderr=sys.stderr))
    monkeypatch.setattr(dev, "context", lambda: {"role": "focused-tests"})
    real_selectors = dev.selectors
    monkeypatch.setattr(dev, "selectors", lambda value: real_selectors(value, test_root))
    monkeypatch.setattr(dev, "focused", lambda *args: pytest.fail("invalid input reached pytest"))
    assert dev.main(["select", "--tests-json", '["tests/missing.py"]']) == 1
    monkeypatch.setattr(dev, "context", lambda: {"role": "diagnostic"})
    assert dev.main(["select", "--tests-json", '["tests/test_small.py"]']) == 1


def test_focused_reviewed_harness_reuses_exact_shards_and_prefix_guards(tmp_path, monkeypatch):
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    registry = json.loads((root / "ci/focused-workloads.v1.json").read_text())
    shards = json.loads((root / "ci/native-harness-parallel.v1.json").read_text())["shards"]
    groups = [item for item in registry["workloads"] if item["mode"] == "isolated-harness"]
    assert [group["nodes"] for group in groups] == list(shards.values())
    first, second = [group["nodes"][0] for group in groups]
    changes = []
    def git_stub(root, *args):
        if args[0] == "show":
            assert args == ("show", "HEAD:ci/focused-workloads.v1.json")
            return json.dumps(registry)
        assert args[0] == "diff" and "--no-renames" in args
        return "\0".join(changes)
    monkeypatch.setattr(dev, "git", git_stub)
    identity = {"base_sha": "a" * 40}
    assert dev.focused_workload(tmp_path, identity, [first], "windows") == "isolated-harness"
    assert dev.focused_workload(tmp_path, identity, [first, second], "windows") == "native-serial"
    changes[:] = ["tools_extra/unrelated.py"]
    assert dev.focused_workload(tmp_path, identity, [first], "windows") == "isolated-harness"
    changes[:] = ["TOOLS/ci/native_harness_partition.py"]
    assert dev.focused_workload(tmp_path, identity, [first], "windows") == "native-serial"


def test_changed_and_cross_shard_harness_serial_fallback_executes(tmp_path, monkeypatch):
    tests = tmp_path / "tests"
    tests.mkdir()
    harness = "tests/test_nw01_windows_harness.py"
    first, second = [harness + "::test_" + name for name in ("first", "second")]
    (tmp_path / harness).write_text(
        "import os, pytest\n"
        "pytestmark = pytest.mark.skipif(os.environ.get('NW_HARNESS_BEHAVIOR_TESTS') != '1', reason='flag')\n"
        "def test_first(): assert os.environ['NW_HARNESS_BEHAVIOR_TESTS'] == '1'\n"
        "def test_second(): assert os.environ['NW_HARNESS_BEHAVIOR_TESTS'] == '1'\n"
        "def test_unselected(): raise AssertionError('not selected')\n", encoding="utf-8")
    registry = json.dumps({"schema": "nodewerk-focused-workloads-v1", "workloads": [
        {"mode": "isolated-harness", "nodes": [node], "inputs": ["tools/"]}
        for node in (first, second)]})
    changed = ["tools/nw01/Nw01.Windows.psm1"]
    monkeypatch.setattr(dev, "git", lambda root, *args: registry if args[0] == "show" else "\0".join(changed))
    monkeypatch.setattr(dev, "sys", SimpleNamespace(platform="win32", stderr=sys.stderr))
    monkeypatch.delenv("NW_HARNESS_BEHAVIOR_TESTS", raising=False)
    monkeypatch.chdir(tmp_path)
    identity = {"role": "focused-tests", "base_sha": "a" * 40}
    # The outer portable collector may already have imported the real harness.
    # Isolate this nested synthetic collection without changing production pytest.
    module_name = "test_nw01_windows_harness"
    original_module = sys.modules.pop(module_name, None)
    try:
        for i, selection in enumerate(([first], [first, second])):
            if i:
                changed.clear()
                monkeypatch.setenv("NW_HARNESS_BEHAVIOR_TESTS", "previous")
            assert dev.focused_workload(tmp_path, identity, selection, "windows") == "native-serial"
            out = tmp_path / str(i)
            assert dev.focused(selection, out, identity, tmp_path) == 0
            result = json.loads((out / "focused-receipt.json").read_text())
            assert sorted(result["collected"]) == sorted(selection)
            assert all(row["call"] == "passed" for row in result["results"].values())
            assert "actual_workers" not in result
            assert os.environ.get("NW_HARNESS_BEHAVIOR_TESTS") == ("previous" if i else None)
    finally:
        sys.modules.pop(module_name, None)
        if original_module is not None:
            sys.modules[module_name] = original_module


@pytest.mark.parametrize("fault", ["pass", "failed", "foreign", "build-only", "odd-budget"])
def test_current_artifact_native_exports_flatten_reference_and_independent_arms(tmp_path, monkeypatch, fault):
    """The actual current candidate owner uses one pool, not nested target pools."""
    import native_production as prod
    from ci import runner_budget
    from contextlib import contextmanager
    import nw03_compiler
    repo = tmp_path / "repo"
    repo.mkdir()
    template, dxc = repo / "template.exe", repo / "dxc.exe"
    template.touch()
    dxc.touch()
    identity = {"revision": "a" * 40, "tree": "b" * 40, "plan": "c" * 64, "run": "12", "attempt": "1"}
    targets = [{"id": name, "manifest": name + ".json", "graph_authority": "imported"}
               for name in ("first", "second")]
    plan = {"revision": identity["revision"], "tree": identity["tree"], "targets": targets,
            "delivery": "film-native"}
    monkeypatch.setattr(prod, "owned_identity", lambda *a: identity)
    total_slots = 3 if fault == "odd-budget" else 4
    expected_workers = 1 if fault == "odd-budget" else 2
    child_slots = total_slots // expected_workers
    monkeypatch.setattr(runner_budget, "hosted_build_slots", lambda: total_slots)
    monkeypatch.setattr(prod, "owned_helper", lambda repo, template, scratch, owner, slots: scratch / "helper.exe")
    @contextmanager
    def helper(path, root):
        yield path, "d" * 64
    monkeypatch.setattr(nw03_compiler, "_verified_nw02_executable", helper)
    monkeypatch.setattr(prod.inspection, "prepare", lambda repo, manifest, *a, **k:
                        ({"target": manifest.stem, "native": True, "record": {}}, None, None))
    monkeypatch.setattr(prod.inspection, "verify_prepared", lambda *a: None)
    scratch = tmp_path / "owned-scratch"
    def private_root(**kwargs):
        scratch.mkdir()
        return str(scratch)
    monkeypatch.setattr(prod.tempfile, "mkdtemp", private_root)
    finished = []
    calls = []
    def finish(prepared, output, rows):
        assert set(rows) == {"common", "fallback", "dxr", "dxr-copy"}
        finished.append(prepared["target"])
    monkeypatch.setattr(prod.inspection, "finish", finish)
    monkeypatch.setattr(prod, "qualify", lambda *a, **k: None)
    monkeypatch.setattr(prod, "attach_inputs", lambda *a: None)
    monkeypatch.setattr(prod, "assemble", lambda *a: finished.append("assemble"))
    monkeypatch.setattr(prod, "verify_set", lambda *a, **k: finished.append("verify"))

    class Owner:
        def call(self, label, family, argv, *, cwd, env, phase):
            assert env["NW_CI_CPU_SLOTS"] == str(child_slots)
            assert env["NW_CI_SHARED_DIGEST_SHA256"] == "d" * 64
            request = Path(argv[-1])
            row = json.loads(request.read_text())
            calls.append(label)
            result_identity = ({**identity, "attempt": "2"}
                               if fault == "foreign" and label == "first/common" else identity)
            prod.handoff.write_json(request.parent / (row["task"] + ".result.json"),
                {"identity": result_identity, "target": row["target"], "task": row["task"],
                 "request": prod.handoff.sha(request),
                 "value": None if row["task"] == "reference" else {"observed": {}, "seconds": 1}})
    monkeypatch.setattr(runner_budget, "OwnedBuilds", lambda *a: Owner())

    class Report:
        def require_success(self):
            if fault == "failed":
                raise RuntimeError("causal child failure")
            assert len(calls) == (8 if fault == "build-only" else 10)
    def pool(tasks, *, owner, max_workers, total):
        assert max_workers == expected_workers and total == total_slots
        arms = ("common", "fallback", "dxr", "dxr-copy")
        if fault != "build-only":
            arms = ("reference", *arms)
        expected = [name + "/" + arm for name in ("first", "second") for arm in arms]
        assert [row[0] for row in tasks] == expected
        assert {row[1] for row in tasks} == {"native-production"}
        # Complete out of order; only the final selected target order is published.
        for _, _, action in reversed(tasks[:1] if fault == "failed" else tasks):
            action(child_slots, object())
        return Report()
    monkeypatch.setattr(runner_budget, "run_independent_owned", pool)
    def invoke():
        prod.build_native_set(repo, plan, template, dxc, identity["revision"],
                              requested_workers="auto", requested_jobs="auto", owned=True,
                              build_only=fault == "build-only")
    if fault == "failed":
        with pytest.raises(RuntimeError, match="causal child failure"):
            invoke()
    elif fault == "foreign":
        with pytest.raises(ValueError, match="foreign or changed independent"):
            invoke()
    else:
        invoke()
    if fault in {"pass", "build-only", "odd-budget"}:
        assert finished == ["first", "second", "assemble", "verify"] and not scratch.exists()
    else:
        assert not finished and scratch.is_dir()
        assert not (repo / "build/current-production/production-index.json").exists()

    text = (ROOT / ".github/workflows/ci.yml").read_text()
    assert text.count("if ($env:NATIVE_OWNED -eq 'true') { $exportMode = @('--owned') }") == 2
    assert text.count("inputs.candidate_delivery && 'auto' || fromJSON(needs.plan.outputs.plan).delivery != 'none'") == 4

def test_focused_workload_rejects_declared_windows_test_before_collection(test_root):
    path = test_root / "tests/test_windows.py"
    path.write_text('NW_CI_REQUIRED_RUNNER = "windows"\nraise RuntimeError("do not import")\n')
    assert dev.focused_workload(test_root, {}, ["tests/test_small.py"], "ubuntu") == "linux-portable"
    for choice in ("tests/test_windows.py", "tests/test_windows.py::test_example"):
        with pytest.raises(ValueError, match="requires runner=windows"):
            dev.focused_workload(test_root, {}, ["tests/test_small.py", choice], "ubuntu")
        assert dev.focused_workload(test_root, {}, [choice], "windows") == "native-serial"
    path.write_text("NW_CI_REQUIRED_RUNNER = get_runner()\n")
    with pytest.raises(ValueError, match="invalid NW_CI_REQUIRED_RUNNER"):
        dev.focused_workload(test_root, {}, ["tests/test_windows.py"], "ubuntu")
