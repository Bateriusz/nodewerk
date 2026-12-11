"""Bounded build feedback, explicit focused tests and unqualified diagnostics.

These commands never produce an integration or hardware verdict. Manual
workflows authenticate their dispatch/PR identity before checking out this code.
"""
from __future__ import annotations

import argparse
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


def focused(selected: list[str], output: Path, identity: dict, root: Path = ROOT) -> int:
    # No environment-provided pytest switches or automatically loaded packages
    # may widen an explicitly selected invocation. Repository conftest still runs.
    os.environ.pop("PYTEST_ADDOPTS", None)
    os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    import pytest
    audit = FocusedAudit()
    start = time.monotonic()
    code = int(pytest.main(["-q", "-p", "no:cacheprovider", "-o", "addopts=",
                           "--rootdir", str(root), "--", *selected], plugins=[audit]))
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


def require_windows_focused_resources(requested: list[str], root: Path = ROOT) -> None:
    from portable_partition import read_json

    rule = read_json(root / "ci/portable-pytest-entrypoints.v1.json")
    if (not isinstance(rule, dict) or rule.get("schema") != "nodewerk-pytest-resources-v1"
            or not isinstance(rule.get("windows_owned_focus_exclusions"), dict)
            or not isinstance(rule.get("windows_parallel_focused"), list)):
        raise ValueError("invalid reviewed Windows focused resource policy")
    permitted = rule["windows_parallel_focused"]
    for selection in requested:
        # A whole-file request can never inherit approval from one node.
        exclusions = {owner for owner, paths in rule["windows_owned_focus_exclusions"].items()
                      if any(_selected(selection, sensitive) or _selected(sensitive, selection)
                             for sensitive in paths)}
        if exclusions:
            raise ValueError(f"Windows focused selector is reserved for {', '.join(sorted(exclusions))}: {selection}")
        if not any(_selected(selection, safe) for safe in permitted):
            raise ValueError(f"Windows focused selector has no reviewed parallel resource classification: {selection}")



def focused_hosted(selected: list[str], output: Path, identity: dict, root: Path = ROOT) -> int:
    # Only the authenticated workflow CLI calls this entry point. The public
    # in-process focused() helper is used by bounded nested regressions and
    # deliberately keeps the existing serial contract.
    if os.environ.get("GITHUB_ACTIONS") != "true" or identity.get("role") != "focused-tests":
        raise ValueError("hosted focused pytest requires the authenticated Actions entry point")
    sys.path.insert(0, str(root))
    from tools.ci import portable_cpu, portable_lane, portable_xdist
    portable_xdist.guard_top_level()
    if sys.platform == "win32":
        require_windows_focused_resources(selected, root)
    output.mkdir(parents=True, exist_ok=False)
    receipt = {"schema": "nodewerk-focused-tests-v1", "identity": identity,
               "claim": "only the recorded selected tests; no integration or hardware qualification",
               "requested": selected, "collected": [], "results": {},
               "collection_skips": [], "selection_failure": None, "exit_code": 1}
    started = time.monotonic()
    try:
        allocation = portable_cpu.capacity()
        receipt["allocation"] = allocation
        print(f"Focused allocated CPUs: {json.dumps(allocation, sort_keys=True)}", flush=True)
        collected = sorted(portable_lane.collect(selected, root=root))
        receipt["collected"] = collected
        if any(not any(_selected(node, request) for node in collected) for request in selected):
            raise ValueError("a requested selector collected no tests")
        if any(not any(_selected(node, request) for request in selected) for node in collected):
            raise ValueError("pytest collected outside the requested selection")
        audit = portable_xdist.run(root=root, selectors=selected, owned_nodes=collected,
                                  selected=collected, output=output / "workers",
                                  workers=allocation["workers"], allowed_skips={})
        receipt["results"] = {node: {phase["when"]: phase["outcome"] for phase in item["reports"]
                                    if not phase["subtest"]}
                              for node, item in audit["tests"].items()}
        receipt["actual_workers"] = sorted(audit["workers"])
        receipt["exit_code"] = 0
    except (ValueError, OSError) as err:
        receipt["selection_failure"] = str(err)
        print(f"hosted focused pytest rejected: {err}", file=sys.stderr)
    finally:
        receipt["elapsed_seconds"] = round(time.monotonic() - started, 3)
        _write(output / "focused-receipt.json", receipt)
    return receipt["exit_code"]

def build_commands(output: Path, root: Path = ROOT, *, diagnostic: bool = False) -> list[tuple[str, list[str]]]:
    runtime = output / "runtime"
    studio = output / "studio"
    commands = [
        ("python-syntax", [sys.executable, "-m", "compileall", "-q", "tools"]),
        ("compiler-cli", [sys.executable, "tools/nodewerkc.py", "--help"]),
        ("studio-cli", [sys.executable, "tools/nw08_studio.py", "--help"]),
        ("configure-release", ["cmake", "--preset", "nw07-release", "-B", str(runtime)]),
        ("build-compiler-player", ["cmake", "--build", str(runtime), "--target", "nodewerkc",
                                   "nw_procedural_image_player", "--parallel", "2"]),
        ("configure-studio", ["cmake", "-S", "src/studio", "-B", str(studio), "-G", "Ninja",
                              "-DCMAKE_BUILD_TYPE=Debug", "-DNW_BUILD_PROFILE=dev",
                              "-DNW_ENFORCE_PINNED_TOOLCHAIN=ON",
                              f"-DCMAKE_TOOLCHAIN_FILE={root / 'cmake/toolchains/msvc-x64.cmake'}",
                              f"-DNW_STUDIO_ROOT={root}",
                              f"-DNW_STUDIO_RUNTIME_BUILD_DIR={runtime.resolve()}"]),
        ("build-studio", ["cmake", "--build", str(studio), "--target",
                          "nodewerk-studio-preview", "--parallel", "2"]),
        ("native-compiler-entry", [str((runtime / "nodewerkc.exe").resolve()), "validate",
                                   "fixtures/nw03/math_noise.nwgraph"]),
    ]
    if diagnostic:
        sibling = output / "diagnostic"
        commands += [
            ("configure-diagnostics", ["cmake", "--preset", "nw07-diagnostics", "-B", str(sibling)]),
            ("build-diagnostics", ["cmake", "--build", str(sibling), "--target",
                                   "nw_procedural_image_player", "nw_package_player_fixture",
                                   "nw_clear_present_fixture", "nw_compute_shader_fixture", "--parallel", "2"]),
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


def build(output: Path, identity: dict, root: Path = ROOT, *, diagnostic: bool = False) -> int:
    if os.name != "nt":
        raise ValueError("native development builds require the pinned Windows environment")
    output = output if output.is_absolute() else root / output
    if output.exists():
        raise ValueError("build output must be fresh; old executables cannot satisfy buildability")
    output.mkdir(parents=True)
    record = {"schema": "nodewerk-development-build-v1", "identity": identity,
              "claim": "diagnostic-build-only" if diagnostic else "buildability-only",
              "configuration": {"runtime": "nw07-release", "studio": "Debug/dev",
                                "diagnostics": diagnostic, "outer_workers": 1, "ninja_jobs": 2},
              "toolchain_manifest_sha256": hashlib.sha256(
                  (root / "benchmarks/toolchain-manifest.v1.json").read_bytes()).hexdigest(),
              "commands": [], "outputs": {}, "status": "failure"}
    code = 1
    try:
        for label, command in build_commands(output, root, diagnostic=diagnostic):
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
    select = sub.add_parser("select")
    select.add_argument("--tests-json", required=True)
    sub.add_parser("check")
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
        if args.command in ("focused", "select"):
            if identity["role"] != "focused-tests":
                raise ValueError("focused execution needs its authenticated PR dispatch")
            selection = selectors(args.tests_json)
            if args.command == "select":
                if sys.platform == "win32":
                    require_windows_focused_resources(selection)
                print(json.dumps(selection))
                return 0
            if args.hosted_workers:
                return focused_hosted(selection, args.output, identity)
            return focused(selection, args.output, identity)
        expected_role = "diagnostic" if args.diagnostic else "buildability"
        if identity["role"] != expected_role:
            raise ValueError("build mode differs from the authenticated workflow role")
        return build(args.output, identity, diagnostic=args.diagnostic)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        print(f"development command rejected: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
