"""Bounded build feedback, explicit focused tests and unqualified diagnostics.

These commands never produce an integration or hardware verdict. Manual
workflows authenticate their dispatch/PR identity before checking out this code.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
import release_samples
SHA = re.compile(r"[0-9a-f]{40}")
BUILD_OUTPUTS = {
    "compiler": "runtime/nodewerkc.exe",
    "player": "runtime/staging/procedural_image_player/nw_procedural_image_player.exe",
    "studio": "studio/nodewerk-studio-preview.exe",
}
DIAGNOSTIC_OUTPUTS = {
    "diagnostic-player": "diagnostic/staging/procedural_image_player/nw_procedural_image_player.exe",
    "package-fixture": "diagnostic/staging/package_player/nw_package_player_fixture.exe",
    "present-fixture": "diagnostic/staging/clear_present/nw_clear_present_fixture.exe",
    "compute-fixture": "diagnostic/staging/compute_shader/nw_compute_shader_fixture.exe",
}


def git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


def context(root: Path = ROOT) -> dict:
    """Bind every receipt to the checkout and actual Actions run attempt."""
    source = git(root, "rev-parse", "HEAD")
    if not SHA.fullmatch(source) or source != os.environ.get("GITHUB_SHA"):
        raise ValueError("checkout is not the exact workflow source")
    if git(root, "status", "--porcelain", "--untracked-files=no"):
        raise ValueError("tracked source differs from the workflow commit")
    event = os.environ.get("GITHUB_EVENT_NAME")
    if event == "pull_request":
        payload = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
        pr = payload["pull_request"]
        number = payload["number"]
        if (pr["base"]["ref"] != "main" or
                os.environ.get("GITHUB_REF") != f"refs/pull/{number}/merge"):
            raise ValueError("pull request merge parents or base do not match the event")
        actual_base = release_samples.authenticated_pr_base(
            root, source, pr["base"]["sha"], pr["head"]["sha"], event=payload)
        identity = {"pr_number": number, "head_sha": pr["head"]["sha"],
                    "base_sha": actual_base, "advertised_base_sha": pr["base"]["sha"], "role": "buildability"}
    elif event == "workflow_dispatch":
        identity = json.loads(os.environ["NW_CI_CONTEXT"])
        if (identity.get("source_sha") != source or
                identity.get("source_ref") != os.environ.get("GITHUB_REF") or
                identity.get("repository") != os.environ.get("GITHUB_REPOSITORY") or
                identity.get("run_id") != os.environ.get("GITHUB_RUN_ID") or
                identity.get("run_attempt") != os.environ.get("GITHUB_RUN_ATTEMPT") or
                identity.get("role") not in ("focused-tests", "diagnostic")):
            raise ValueError("manual context does not match this workflow run")
    else:
        raise ValueError("development command requires a PR or explicit dispatch")
    return {**identity, "source_sha": source, "tree": git(root, "rev-parse", "HEAD^{tree}"),
            "source_ref": os.environ["GITHUB_REF"], "event": event,
            "repository": os.environ["GITHUB_REPOSITORY"],
            "run_id": os.environ["GITHUB_RUN_ID"],
            "run_attempt": os.environ["GITHUB_RUN_ATTEMPT"]}


def selectors(value: str, root: Path = ROOT) -> list[str]:
    """Accept only existing test files/node IDs; the dispatch is data, not argv."""
    selected = json.loads(value)
    if not isinstance(selected, list) or not selected:
        raise ValueError("tests must be a nonempty JSON array of pytest selectors")
    if any(not isinstance(item, str) for item in selected):
        raise ValueError("each test selector must be a string")
    if len(set(selected)) != len(selected):
        raise ValueError("duplicate test selector")
    for item in selected:
        path, *nodes = item.split("::")
        parts = PurePosixPath(path).parts
        if (not path.startswith("tests/") or not path.endswith(".py") or
                PurePosixPath(path).as_posix() != path or
                any(part in (".", "..") or not re.fullmatch(r"[A-Za-z0-9_.-]+", part)
                    or part.startswith("-") for part in parts) or
                any(not node or node.startswith("-") for node in nodes) or
                any(ord(char) < 32 or ord(char) == 127 for char in item)):
            raise ValueError("selector must name a normal tests/*.py file or node ID")
        candidate = root.joinpath(*parts)
        if any(root.joinpath(*parts[:index]).is_symlink() for index in range(1, len(parts) + 1)):
            raise ValueError("test selector must not follow symlinks")
        if not candidate.is_file() or not candidate.resolve().is_relative_to((root / "tests").resolve()):
            raise ValueError("test selector is missing or escapes tests/")
    return selected


def _selected(node: str, requested: str) -> bool:
    return node == requested or node.startswith(requested + "::") or node.startswith(requested + "[")


class FocusedAudit:
    def __init__(self):
        self.nodes: list[str] = []
        self.results: dict[str, dict[str, str]] = {}
        self.collection_skips: list[str] = []

    def pytest_collection_finish(self, session):
        self.nodes = [item.nodeid for item in session.items]

    def pytest_collectreport(self, report):
        if report.skipped:
            self.collection_skips.append(report.nodeid)

    def pytest_runtest_logreport(self, report):
        self.results.setdefault(report.nodeid, {})[report.when] = report.outcome

    def verify(self, requested: list[str]):
        if not self.nodes or len(self.nodes) != len(set(self.nodes)):
            raise ValueError("focused collection is empty or duplicated")
        if any(not any(_selected(node, selection) for node in self.nodes) for selection in requested):
            raise ValueError("a requested selector collected no tests")
        if any(not any(_selected(node, selection) for selection in requested) for node in self.nodes):
            raise ValueError("pytest collected outside the requested selection")
        if self.collection_skips or set(self.nodes) != set(self.results):
            raise ValueError("focused selection was not fully executed")
        if any(stages != {"setup": "passed", "call": "passed", "teardown": "passed"}
               for stages in self.results.values()):
            raise ValueError("focused selection contains failed, skipped or incomplete tests")


def _write(path: Path, record: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _needs_windows_harness(selected):
    return sys.platform == "win32" and any(
        item.split("::", 1)[0].casefold() == "tests/test_nw01_windows_harness.py"
        for item in selected)


def focused(selected: list[str], output: Path, identity: dict, root: Path = ROOT) -> int:
    # No environment-provided pytest switches or automatically loaded packages
    # may widen an explicitly selected invocation. Repository conftest still runs.
    os.environ.pop("PYTEST_ADDOPTS", None)
    os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    import pytest
    audit = FocusedAudit()
    start = time.monotonic()
    # Forward flushed phase markers from selected Windows native proofs.
    capture = ["--capture=no"] if sys.platform == "win32" else []
    harness = _needs_windows_harness(selected)
    previous = os.environ.get("NW_HARNESS_BEHAVIOR_TESTS")
    try:
        # Set before collection, including changed-input and cross-shard
        # serial selections. Never grant parallel admission via this flag.
        if harness:
            os.environ["NW_HARNESS_BEHAVIOR_TESTS"] = "1"
        code = int(pytest.main(["-q", "-p", "no:cacheprovider", "-o", "addopts=",
                               *capture, "--rootdir", str(root), "--", *selected], plugins=[audit]))
    finally:
        if harness:
            if previous is None:
                os.environ.pop("NW_HARNESS_BEHAVIOR_TESTS", None)
            else:
                os.environ["NW_HARNESS_BEHAVIOR_TESTS"] = previous
    failure = None
    try:
        audit.verify(selected)
    except ValueError as exc:
        failure = str(exc)
        code = code or 1
    _write(output / "focused-receipt.json", {
        "schema": "nodewerk-focused-tests-v1", "identity": identity,
        "claim": "only the recorded selected tests; no integration or hardware qualification",
        "requested": selected, "collected": audit.nodes, "results": audit.results,
        "collection_skips": audit.collection_skips, "selection_failure": failure,
        "exit_code": code, "elapsed_seconds": round(time.monotonic() - start, 3),
    })
    return code



def _focused_declarations(document):
    """Compare workload declarations semantically, not registry file bytes."""
    if (not isinstance(document, dict) or set(document) != {"schema", "workloads"} or
            document["schema"] != "nodewerk-focused-workloads-v1" or not isinstance(document["workloads"], list)):
        raise ValueError("invalid reviewed focused workload registry")
    declarations = []
    for item in document["workloads"]:
        if (not isinstance(item, dict) or set(item) != {"mode", "nodes", "inputs"} or
                item["mode"] not in {"isolated-cpu", "isolated-native", "isolated-harness"} or
                not isinstance(item["nodes"], list) or not item["nodes"] or
                not all(isinstance(n, str) and "::" in n for n in item["nodes"]) or
                not isinstance(item["inputs"], list) or not item["inputs"] or
                not all(isinstance(p, str) and p and "\\" not in p and not p.startswith("/") and
                        all(part not in {"", ".", ".."} for part in p.rstrip("/").split("/"))
                        for p in item["inputs"])):
            raise ValueError("malformed reviewed focused workload")
        nodes = frozenset(item["nodes"])
        inputs = frozenset(rule.casefold() for rule in item["inputs"])
        if len(nodes) != len(item["nodes"]) or len(inputs) != len(item["inputs"]):
            raise ValueError("duplicate focused workload member")
        declarations.append((item["mode"], nodes, inputs))
    if len(set(declarations)) != len(declarations):
        raise ValueError("duplicate focused workload declaration")
    return declarations


def focused_workload(root, identity, selected, runner):
    """Route exact focused selectors; this is scheduling, not merge authorization."""
    if runner == "ubuntu":
        # Explicit module-level declarations are data, never imported or executed.
        # Reject the wrong runner before pytest collection or native provisioning.
        for path in sorted({item.split("::", 1)[0] for item in selected}):
            module = ast.parse((root / path).read_text(encoding="utf-8-sig"), filename=path)
            for statement in module.body:
                if isinstance(statement, ast.Assign) and any(
                    isinstance(target, ast.Name) and target.id == "NW_CI_REQUIRED_RUNNER"
                    for target in statement.targets
                ):
                    if not isinstance(statement.value, ast.Constant) or statement.value.value != "windows":
                        raise ValueError(f"{path}: invalid NW_CI_REQUIRED_RUNNER declaration")
                    raise ValueError(f"{path}: requires runner=windows, not ubuntu")
        return "linux-portable"
    if runner != "windows":
        raise ValueError("unknown focused runner")
    base = identity.get("base_sha", "")
    if not SHA.fullmatch(base):
        return "native-serial"
    registry = "ci/focused-workloads.v1.json"
    try:
        # The dispatcher runs the authenticated PR's own code read-only.
        candidate = _focused_declarations(json.loads(git(root, "show", "HEAD:" + registry)))
        changed = {path.casefold() for path in
                   git(root, "diff", "--name-only", "--no-renames", "-z", base, "HEAD").split("\0")}
        prior = candidate
        if registry.casefold() in changed:
            # Initial adoption is distinct from an unreadable or malformed
            # base. Only a genuinely absent registry admits all new classes.
            if git(root, "ls-tree", base, "--", registry):
                prior = _focused_declarations(json.loads(git(root, "show", base + ":" + registry)))
            else:
                prior = []
    except (OSError, ValueError, subprocess.SubprocessError):
        return "native-serial"
    requested = set(selected)
    matches = [declaration for declaration in candidate if requested and requested <= declaration[1]]
    if len(matches) != 1:
        return "native-serial"
    mode, nodes, inputs = declaration = matches[0]
    affected = any(path == rule or (rule.endswith("/") and path.startswith(rule))
                   for path in changed for rule in inputs)
    # Changing a separate declaration, order or formatting cannot qualify an
    # affected, unchanged class. The exemption is local to the selected class.
    if declaration not in prior or not affected:
        return mode
    return "native-serial"


_SOURCE_DOTFILES = frozenset({".gitattributes", ".gitignore"})


def _focused_file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _verify_focused_source_kits(output, evidence, ordinary, hidden, identity, root):
    """Admit metadata only in an exact, tracked, attempt-sealed source kit."""
    if not identity or identity.get("role") != "focused-tests":
        raise ValueError("hidden focused evidence requires an authenticated source")
    receipt_path = output / "focused-receipt.json"
    if receipt_path.is_symlink() or not receipt_path.is_file():
        raise ValueError("hidden focused evidence lacks its selected-test receipt")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    if (receipt.get("schema") != "nodewerk-focused-tests-v1" or receipt.get("identity") != identity
            or receipt.get("exit_code") != 0 or receipt.get("selection_failure") is not None):
        raise ValueError("hidden focused evidence has foreign or failed selection")
    revision = identity["source_sha"]
    if (git(root, "rev-parse", "HEAD") != revision or
            git(root, "rev-parse", "HEAD^{tree}") != identity["tree"]):
        raise ValueError("hidden focused evidence has foreign checkout")
    catalog = release_samples.catalog(root, revision)
    checked_seals = set()
    for kit in {path.parent for path in hidden}:
        # The source kit's full relative member inventory must match one
        # registered editable-source closure. The directory can be nested in
        # any generic focused evidence role; no selector-specific branch.
        members = {path.relative_to(kit).as_posix(): path for path in ordinary
                   if path.is_relative_to(kit)}
        matches = []
        for sample in catalog.values():
            expected = {entry["name"]: entry for entry in sample["inputs"].values()}
            if set(members) != set(expected):
                continue
            if any(expected[path.name]["role"] != "repo-metadata"
                   for path in hidden if path.parent == kit):
                continue
            if all(path.read_bytes() == release_samples.git(root, "cat-file", "blob", expected[name]["blob"])
                   for name, path in members.items()):
                matches.append(sample)
        if len(matches) != 1:
            raise ValueError("hidden focused evidence is not an exact tracked source kit")

        seal_root = kit
        while seal_root.is_relative_to(evidence) and seal_root / "ci-payload.json" not in ordinary:
            seal_root = seal_root.parent
        if not seal_root.is_relative_to(evidence):
            raise ValueError("hidden focused evidence lacks its enclosing source-bound seal")
        if seal_root in checked_seals:
            continue
        seal_path = seal_root / "ci-payload.json"
        seal = json.loads(seal_path.read_text(encoding="utf-8"))
        if not isinstance(seal, dict) or set(seal) != {"role", "identity", "files"}:
            raise ValueError("hidden focused evidence has malformed seal")
        bound = seal["identity"]
        selector = bound.get("selector") if isinstance(bound, dict) else None
        if (not isinstance(seal["role"], str) or not seal["role"] or not isinstance(selector, str)
                or bound != {**identity, "selector": selector}
                or selector not in receipt.get("requested", [])
                or selector not in receipt.get("collected", [])
                or receipt.get("results", {}).get(selector) !=
                    {"setup": "passed", "call": "passed", "teardown": "passed"}):
            raise ValueError("hidden focused evidence has foreign or unselected seal")
        actual = {path.relative_to(seal_root).as_posix(): _focused_file_digest(path)
                  for path in ordinary if path != seal_path and path.is_relative_to(seal_root)}
        if seal["files"] != actual:
            raise ValueError("hidden focused evidence differs from sealed upload inventory")
        checked_seals.add(seal_root)


def validate_focused_evidence(output: Path, identity=None, root: Path = ROOT):
    """Only ordinary files and exact sealed tracked source kits are transferred."""
    if not output.is_dir() or output.is_symlink() or getattr(output, "is_junction", lambda: False)():
        raise ValueError("missing ordinary focused output")
    evidence = output / "evidence"
    if not evidence.exists():
        return
    if evidence.is_symlink() or getattr(evidence, "is_junction", lambda: False)() or not evidence.is_dir():
        raise ValueError("linked focused evidence root")
    ordinary, hidden, folded = set(), set(), set()
    for directory, folders, files in os.walk(evidence, followlinks=False):
        for name in list(folders):
            path = Path(directory) / name
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                raise ValueError("linked focused evidence directory")
            if name == ".git":
                folders.remove(name)
                continue
            if name.startswith("."):
                raise ValueError("hidden focused evidence directory")
        for name in files:
            path = Path(directory) / name
            if name.startswith(".") and name not in _SOURCE_DOTFILES:
                raise ValueError("unapproved hidden focused evidence file")
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)() or not path.is_file():
                raise ValueError("nonregular focused evidence file")
            key = path.relative_to(evidence).as_posix().casefold()
            if key in folded:
                raise ValueError("case-aliased focused evidence file")
            folded.add(key)
            ordinary.add(path)
            if name in _SOURCE_DOTFILES:
                hidden.add(path)
    if hidden:
        _verify_focused_source_kits(output, evidence, ordinary, hidden, identity, root)


def focused_hosted(selected: list[str], output: Path, identity: dict, root: Path = ROOT) -> int:
    # Only the authenticated workflow CLI calls this entry point. The public
    # in-process focused() helper is used by bounded nested regressions and
    # deliberately keeps the existing serial contract.
    platform = "windows" if sys.platform == "win32" else "linux" if sys.platform == "linux" else None
    if platform is None:
        raise ValueError("unsupported focused worker host")
    mode = focused_workload(root, identity, selected, "windows" if platform == "windows" else "ubuntu")
    if platform == "windows" and mode not in {"isolated-cpu", "isolated-native", "isolated-harness"}:
        raise ValueError("Windows parallel focused execution requires a reviewed isolated workload")
    if os.environ.get("GITHUB_ACTIONS") != "true" or identity.get("role") != "focused-tests":
        raise ValueError("hosted focused pytest requires the authenticated Actions entry point")
    sys.path.insert(0, str(root))
    from tools.ci import portable_cpu, portable_lane, portable_xdist
    portable_xdist.guard_top_level()
    output.mkdir(parents=True, exist_ok=False)
    receipt = {"schema": "nodewerk-focused-tests-v1", "identity": identity,
               "claim": "only the recorded selected tests; no integration or hardware qualification",
               "requested": selected, "collected": [], "results": {},
               "collection_skips": [], "selection_failure": None, "exit_code": 1}
    started = time.monotonic()
    previous_harness = os.environ.get("NW_HARNESS_BEHAVIOR_TESTS")
    try:
        if mode == "isolated-harness":
            os.environ["NW_HARNESS_BEHAVIOR_TESTS"] = "1"
        allocation = portable_cpu.capacity()
        portable_cpu.validate_record(allocation, platform=platform)
        receipt["allocation"] = allocation
        print(f"Focused allocated CPUs: {json.dumps(allocation, sort_keys=True)}", flush=True)
        collected = sorted(portable_lane.collect(selected, root=root))
        receipt["collected"] = collected
        if any(not any(_selected(node, request) for node in collected) for request in selected):
            raise ValueError("a requested selector collected no tests")
        if any(not any(_selected(node, request) for request in selected) for node in collected):
            raise ValueError("pytest collected outside the requested selection")
        workers = allocation["workers"]
        if platform == "windows":
            if mode == "isolated-native":
                from runner_budget import hosted_build_slots
                workers = min(workers, hosted_build_slots())
            workers = min(workers, len(collected))
        receipt["workload"] = mode
        receipt["effective_workers"] = workers
        audit = portable_xdist.run(root=root, selectors=selected, owned_nodes=collected,
                                  selected=collected, output=output / "workers",
                                  workers=workers, allowed_skips={})
        receipt["results"] = {node: {phase["when"]: phase["outcome"] for phase in item["reports"]
                                    if not phase["subtest"]}
                              for node, item in audit["tests"].items()}
        receipt["actual_workers"] = sorted(audit["workers"])
        receipt["exit_code"] = 0
    except (ValueError, OSError) as err:
        receipt["selection_failure"] = str(err)
        print(f"hosted focused pytest rejected: {err}", file=sys.stderr)
    finally:
        if mode == "isolated-harness":
            if previous_harness is None:
                os.environ.pop("NW_HARNESS_BEHAVIOR_TESTS", None)
            else:
                os.environ["NW_HARNESS_BEHAVIOR_TESTS"] = previous_harness
        receipt["elapsed_seconds"] = round(time.monotonic() - started, 3)
        _write(output / "focused-receipt.json", receipt)
    return receipt["exit_code"]

def build_commands(output: Path, root: Path = ROOT, *, diagnostic: bool = False, jobs: int = 2) -> list[tuple[str, list[str]]]:
    if type(jobs) is not int or jobs < 1:
        raise ValueError("invalid build CPU budget")
    runtime = output / "runtime"
    studio = output / "studio"
    commands = [
        ("python-syntax", [sys.executable, "-m", "compileall", "-q", "tools"]),
        ("compiler-cli", [sys.executable, "tools/nodewerkc.py", "--help"]),
        ("studio-cli", [sys.executable, "tools/nw08_studio.py", "--help"]),
        ("configure-release", ["cmake", "--preset", "nw07-release", "-B", str(runtime)]),
        ("build-compiler-player", ["cmake", "--build", str(runtime), "--target", "nodewerkc",
                                   "nw_procedural_image_player", "--parallel", str(jobs)]),
        ("configure-studio", ["cmake", "-S", "src/studio", "-B", str(studio), "-G", "Ninja",
                              "-DCMAKE_BUILD_TYPE=Debug", "-DNW_BUILD_PROFILE=dev",
                              "-DNW_ENFORCE_PINNED_TOOLCHAIN=ON",
                              f"-DCMAKE_TOOLCHAIN_FILE={root / 'cmake/toolchains/msvc-x64.cmake'}",
                              f"-DNW_STUDIO_ROOT={root}",
                              f"-DNW_STUDIO_RUNTIME_BUILD_DIR={runtime.resolve()}"]),
        ("build-studio", ["cmake", "--build", str(studio), "--target",
                          "nodewerk-studio-preview", "--parallel", str(jobs)]),
        ("native-compiler-entry", [str((runtime / "nodewerkc.exe").resolve()), "validate",
                                   "fixtures/nw03/math_noise.nwgraph"]),
    ]
    if diagnostic:
        sibling = output / "diagnostic"
        commands += [
            ("configure-diagnostics", ["cmake", "--preset", "nw07-diagnostics", "-B", str(sibling)]),
            ("build-diagnostics", ["cmake", "--build", str(sibling), "--target",
                                   "nw_procedural_image_player", "nw_package_player_fixture",
                                   "nw_clear_present_fixture", "nw_compute_shader_fixture", "--parallel", str(jobs)]),
        ]
    return commands


def output_hashes(output: Path, *, diagnostic: bool = False) -> dict:
    required = {**BUILD_OUTPUTS, **(DIAGNOSTIC_OUTPUTS if diagnostic else {})}
    records = {}
    for role, relative in required.items():
        path = output / relative
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"missing built executable for {role}")
        data = path.read_bytes()
        if not data.startswith(b"MZ"):
            raise ValueError(f"built output for {role} is not a Windows executable")
        download = PurePosixPath(relative).parts[0] + "/" + PurePosixPath(relative).name
        records[role] = {"path": relative, "download_path": download,
                         "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    return records


def stage_diagnostics(output: Path, record: dict, root: Path = ROOT):
    bundle = output / "bundle"
    bundle.mkdir()
    for item in record["outputs"].values():
        source = output / item["path"]
        target = bundle / item["download_path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        if hashlib.sha256(target.read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError("diagnostic staging changed an executable")
        pdb = source.with_suffix(".pdb")
        if pdb.is_file() and not pdb.is_symlink():
            shutil.copyfile(pdb, target.with_suffix(".pdb"))
    shutil.copyfile(root / "benchmarks/toolchain-manifest.v1.json", bundle / "toolchain-manifest.v1.json")
    shutil.copyfile(root / "fixtures/nw03/math_noise.nwgraph", bundle / "math_noise.nwgraph")
    _write(bundle / "build-receipt.json", record)
    (bundle / "README.md").write_text(
        "# Nodewerk diagnostic executables\n\n"
        "Built from the exact source and run in build-receipt.json. These are general developer diagnostics; "
        "they are not production demos, qualified hardware bundles or clean-system artifacts.\n\n"
        "Use a Windows x64 development machine with the pinned compiler runtime. Debug executables "
        "require its Debug CRT. This workflow builds the graphics executables without launching them.\n\n"
        "From this folder, validate the included input with:\n\n"
        "```powershell\n.\\runtime\\nodewerkc.exe validate .\\math_noise.nwgraph\n```\n\n"
        "`runtime/` contains the release compiler and content-free player template; `studio/` contains "
        "the Debug preview host. `diagnostic/` contains the Debug player and package/Present/compute "
        "fixtures. Use a package appropriate to the exact source contract when running a fixture. "
        "Optional PDB files accompany their executables. `sha256.json` lists every delivered file.\n",
        encoding="utf-8")
    hashes = {path.relative_to(bundle).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
              for path in sorted(bundle.rglob("*")) if path.is_file()}
    _write(bundle / "sha256.json", hashes)



def run_hosted_build(output, identity, root, record, *, diagnostic=False):
    """One bounded owner; share headers, never concurrently mutate a Ninja tree."""
    from threading import Lock
    from runner_budget import (OwnedBuilds, child_environment, hosted_build_slots,
                               partition_slots, run_independent_owned)

    expected_roles = {"diagnostic"} if diagnostic else {"buildability"}
    if os.environ.get("GITHUB_ACTIONS") != "true" or identity["role"] not in expected_roles:
        raise ValueError("parallel development build requires the matching authenticated hosted role")
    total = hosted_build_slots()
    second_workers = 3 if diagnostic else 2
    budgets = partition_slots(total, second_workers)
    # The Release arm may receive any budget from the second wave. Keep its
    # configure-time LTCG cap no larger than the smallest applicable arm slot
    # allocation (notably 2 for both 6-slot and 8-slot diagnostic runners).
    link_threads = min(budgets)
    owner = OwnedBuilds(600, 150, 360, 20)
    lock = Lock()
    record["configuration"].update(outer_workers=len(budgets), ninja_jobs=total,
                                   release_link_threads=link_threads, child_budgets=list(budgets))
    runtime = output / "runtime"

    def run(arm, name, argv, slots, family, phase):
        start = time.monotonic()
        entry = {"operation": name, "slots": slots, "started_monotonic": start, "exit_code": 1}
        try:
            env = child_environment(slots)
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            result = owner.call(arm + "/" + name, family, argv, cwd=root, env=env, phase=phase)
            entry["exit_code"] = result.returncode
        except Exception as error:
            result = getattr(error, "result", None)
            entry["exit_code"] = getattr(result, "returncode", None)
            entry["failure"] = str(error)
            raise
        finally:
            entry["elapsed_seconds"] = round(time.monotonic() - start, 3)
            with lock:
                record["commands"].append(entry)

    def prepare(slots, family):
        commands = dict(build_commands(output, root, jobs=slots))
        run("release-headers", "configure-release", commands["configure-release"] + [
            "-DNW_ENFORCE_PINNED_TOOLCHAIN=ON",
            "-DNW_CI_SINGLE_LINK_TARGET=nw_procedural_image_player",
            f"-DNW_CI_SINGLE_LINK_THREADS={link_threads}"], slots, family, "configure")
        run("release-headers", "build-offline-headers", ["cmake", "--build", str(runtime),
            "--target", "nw_offline_shaders", "nw_offline_display_shader",
            "--parallel", str(slots)], slots, family, "build")

    def python_checks(slots, family):
        commands = dict(build_commands(output, root, jobs=slots))
        for name in ("python-syntax", "compiler-cli", "studio-cli"):
            run("python-checks", name, commands[name], slots, family, "source")

    def release(slots, family):
        commands = dict(build_commands(output, root, jobs=slots))
        # One Release tree. A multi-target invocation could run another link
        # while player LTCG uses its child slots, so admit single target links.
        for target in ("nodewerkc", "nw_procedural_image_player"):
            run("release", "build-" + target, ["cmake", "--build", str(runtime),
                "--target", target, "--parallel", str(slots)], slots, family, "build")
        run("release", "native-compiler-entry", commands["native-compiler-entry"], slots, family, "source")

    def studio(slots, family):
        commands = dict(build_commands(output, root, jobs=slots))
        run("studio", "configure-studio", commands["configure-studio"], slots, family, "configure")
        run("studio", "build-studio", commands["build-studio"], slots, family, "build")

    def diagnostics(slots, family):
        commands = dict(build_commands(output, root, diagnostic=True, jobs=slots))
        run("diagnostics", "configure-diagnostics", commands["configure-diagnostics"],
            slots, family, "configure")
        run("diagnostics", "build-diagnostics", commands["build-diagnostics"],
            slots, family, "build")

    run_independent_owned([("release-headers", "development", prepare),
                           ("python-checks", "development", python_checks)],
                          owner=owner, total=total).require_success()
    # Only the generated headers are a prerequisite of the Debug/dev Studio.
    second_wave = [("release", "development", release),
                   ("studio", "development", studio)]
    if diagnostic:
        second_wave.append(("diagnostics", "development", diagnostics))
    run_independent_owned(second_wave,
                          owner=owner, total=total).require_success()


def build(output: Path, identity: dict, root: Path = ROOT, *, diagnostic: bool = False, owned_parallel: bool = False) -> int:
    if os.name != "nt":
        raise ValueError("native development builds require the pinned Windows environment")
    output = output if output.is_absolute() else root / output
    if output.exists():
        raise ValueError("build output must be fresh; old executables cannot satisfy buildability")
    from runner_budget import build_slots
    jobs = build_slots()
    print(f"[development] CMake/Ninja slots: {jobs}", flush=True)
    output.mkdir(parents=True)
    record = {"schema": "nodewerk-development-build-v1", "identity": identity,
              "claim": "diagnostic-build-only" if diagnostic else "buildability-only",
              "configuration": {"runtime": "nw07-release", "studio": "Debug/dev",
                                "diagnostics": diagnostic, "outer_workers": 1, "ninja_jobs": jobs},
              "toolchain_manifest_sha256": hashlib.sha256(
                  (root / "benchmarks/toolchain-manifest.v1.json").read_bytes()).hexdigest(),
              "commands": [], "outputs": {}, "status": "failure"}
    code = 1
    try:
        if owned_parallel:
            run_hosted_build(output, identity, root, record, diagnostic=diagnostic)
        else:
            for label, command in build_commands(output, root, diagnostic=diagnostic, jobs=jobs):
                print(f"[development] {label}", flush=True)
                start = time.monotonic()
                result = subprocess.run(command, cwd=root, check=False)
                record["commands"].append({"operation": label, "exit_code": result.returncode,
                                           "elapsed_seconds": round(time.monotonic() - start, 3)})
                if result.returncode:
                    return result.returncode
        record["outputs"] = output_hashes(output, diagnostic=diagnostic)
        record["status"] = "success"
        if diagnostic:
            stage_diagnostics(output, record, root)
        code = 0
        return code
    finally:
        if code:
            record["status"] = "failure"
        _write(output / "build-receipt.json", record)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    native = sub.add_parser("build")
    native.add_argument("--output", type=Path, required=True)
    native.add_argument("--diagnostic", action="store_true")
    native.add_argument("--owned-parallel", action="store_true")
    select = sub.add_parser("select")
    select.add_argument("--tests-json", required=True)
    sub.add_parser("check")
    classify = sub.add_parser("classify")
    classify.add_argument("--tests-json", required=True)
    classify.add_argument("--runner", choices=("ubuntu", "windows"), required=True)
    evidence = sub.add_parser("validate-evidence")
    evidence.add_argument("--output", type=Path, required=True)
    test = sub.add_parser("focused")
    test.add_argument("--tests-json", required=True)
    test.add_argument("--output", type=Path, required=True)
    test.add_argument("--hosted-workers", action="store_true")
    args = parser.parse_args(argv)
    try:
        identity = context()
        if args.command == "check":
            print(json.dumps(identity, sort_keys=True))
            return 0
        if args.command == "validate-evidence":
            if identity["role"] != "focused-tests":
                raise ValueError("focused evidence requires its authenticated PR dispatch")
            validate_focused_evidence(args.output, identity, ROOT)
            return 0
        if args.command in ("focused", "select", "classify"):
            if identity["role"] != "focused-tests":
                raise ValueError("focused execution needs its authenticated PR dispatch")
            selection = selectors(args.tests_json)
            if args.command == "select":
                print(json.dumps(selection))
                return 0
            if args.command == "classify":
                mode = focused_workload(ROOT, identity, selection, args.runner)
                print("Focused workload: " + mode, flush=True)
                with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                    print("mode=" + mode, file=output)
                return 0
            if args.hosted_workers:
                return focused_hosted(selection, args.output, identity)
            return focused(selection, args.output, identity)
        expected_role = "diagnostic" if args.diagnostic else "buildability"
        if identity["role"] != expected_role:
            raise ValueError("build mode differs from the authenticated workflow role")
        return build(args.output, identity, diagnostic=args.diagnostic, owned_parallel=args.owned_parallel)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        print(f"development command rejected: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
