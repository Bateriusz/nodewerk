"""Both opt-in film setup routes verify the same tools without changing proof scope."""
from pathlib import Path
import copy
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from ci import film_toolchain as trial
import nw03_compiler
import nw13_production


def write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


@pytest.fixture
def film_run(tmp_path):
    revision, tree = "a" * 40, "b" * 40
    event = tmp_path / "github.json"
    payload = {"inputs": {"film_toolchain_setup": "msvc-only", "film_build_workers": "1"}}
    plan = {"delivery": "none", "revision": revision, "tree": tree, "event": "workflow_dispatch",
            "groups": {"film": True}}
    write_json(event, payload)
    env = {**os.environ, "GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "workflow_dispatch",
           "GITHUB_WORKFLOW_REF": "Bateriusz/nodewerk/.github/workflows/ci.yml@refs/heads/test",
           "GITHUB_REPOSITORY": "Bateriusz/nodewerk", "GITHUB_EVENT_PATH": str(event),
           "GITHUB_JOB": "windows-film", "PLAN": json.dumps(plan), "CI_REVISION": revision,
           "GITHUB_SHA": revision, "GITHUB_RUN_ID": "42", "GITHUB_RUN_ATTEMPT": "2",
           "RUNNER_TEMP": str(tmp_path)}
    return env, event, payload, plan


@pytest.mark.parametrize("foreign", ["other-workflow", "pr", "push", "wrong-job", "delivery", "historical-source",
                                     "profile", "wrong-sha", "missing-film", "no-controlled-workers", "different-mode"])
def test_only_exact_direct_ordinary_film_accepts_trial(film_run, foreign):
    env, event, payload, plan = film_run
    observed = trial.trial_context(env, "msvc-only")
    assert (observed["film_build_workers"], observed["film_build_jobs"]) == ("1", "2")
    if foreign == "other-workflow":
        env["GITHUB_WORKFLOW_REF"] = env["GITHUB_WORKFLOW_REF"].replace("ci.yml", "artifact-delivery.yml")
    elif foreign in {"pr", "push"}:
        env["GITHUB_EVENT_NAME"] = "pull_request" if foreign == "pr" else "push"
    elif foreign == "wrong-job":
        env["GITHUB_JOB"] = "windows-authoring"
    elif foreign == "historical-source":
        payload["inputs"]["source"] = "c" * 40
    elif foreign == "delivery":
        plan["delivery"] = "film-small"
    elif foreign == "profile":
        payload["inputs"]["profile"] = "film-small"
    elif foreign == "wrong-sha":
        env["GITHUB_SHA"] = "c" * 40
    elif foreign == "missing-film":
        plan["groups"]["film"] = False
    elif foreign == "no-controlled-workers":
        payload["inputs"]["film_build_workers"] = "legacy"
    else:
        payload["inputs"]["film_toolchain_setup"] = "full"
    write_json(event, payload)
    env["PLAN"] = json.dumps(plan)
    with pytest.raises(ValueError, match="requires"):
        trial.trial_context(env, "msvc-only")


def make_path(root, filename, content, *, executable=False):
    path = root / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    if executable:
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


@pytest.fixture
def triable_tools(tmp_path, film_run):
    env, event, payload, plan = film_run
    contract = trial.read(ROOT / "benchmarks/toolchain-manifest.v1.json")
    pins = contract["pinned_dependencies"]
    msvc = next(x for x in contract["evaluated_toolchains"] if x["toolchain_id"] == "msvc-ltcg")
    llvm = next(x for x in contract["evaluated_toolchains"] if x["toolchain_id"] == "clang-cl-lld")
    tools = tmp_path / "portable exact"
    owned = tmp_path / "msvc" / "bin" / "Hostx64" / "x64"
    h = {}
    for key, name in {**trial.EXE, "clang": "clang-cl.exe", "lld": "lld-link.exe"}.items():
        h[key] = make_path(owned if key in {"msvc", "link"} else tools, name,
                           f"fixture exact bytes: {key}".encode(), executable=True)
    for name in ("dxcompiler.dll", "dxil.dll"):
        h[name] = make_path(tools, name, name.encode())
    sdk, version = tmp_path / "versioned SDK", pins["windows_sdk_version"]
    # Independent installed SDK layout (directories transcribed from the
    # Microsoft WinSDK header inventory and x64/UCRT library documentation).
    # In particular DXGI is shared, not in UM next to d3d12.h.
    layout = {
        "INCLUDE": [
            (sdk / "Include" / version / "ucrt", ("corecrt.h",)),
            (sdk / "Include" / version / "shared", ("dxgi1_6.h", "sdkddkver.h")),
            (sdk / "Include" / version / "um", ("windows.h", "d3d12.h")),
        ],
        "LIB": [
            (sdk / "Lib" / version / "ucrt" / "x64", ("ucrt.lib",)),
            (sdk / "Lib" / version / "um" / "x64", ("kernel32.lib", "d3d12.lib", "dxgi.lib")),
        ],
    }
    roots = {}
    for kind, entries in layout.items():
        roots[kind] = [str(directory) for directory, _ in entries]
        for directory, files in entries:
            for name in files:
                h[name] = make_path(directory, name, name.encode())
    env.update({"PATH": os.pathsep.join(map(str, (owned, tools))), "WindowsSDKVersion": version + "\\",
                "WindowsSdkDir": str(sdk), "VCToolsInstallDir": str(tmp_path / "msvc"),
                **{name: ";".join(value) for name, value in roots.items()}})

    p = {
        "source_commit": plan["revision"], "visual_studio": {"windows_sdk_version": version},
        "tools": {
            name: {"expected_version": ver, "executable": str(h[k]), "source": "preinstalled-exact"}
            for k, name, ver in (
                ("msvc", "MSVC/Windows SDK", f"{msvc['compiler_version']} / {version}"),
                ("cmake", "CMake", pins["cmake_version"]), ("ninja", "Ninja", pins["ninja_version"]),
                ("dxc", "DXC", pins["dxc_version"]), ("clang", "LLVM clang-cl/lld-link", llvm["compiler_version"]),
            )
        },
    }

    def select(mode):
        payload["inputs"]["film_toolchain_setup"] = mode
        write_json(event, payload)
        provenance = copy.deepcopy(p)
        if mode == "msvc-only":
            provenance["tools"]["LLVM clang-cl/lld-link"].update(
                executable=None, source="not-required-msvc-only",
            )
        write_json(tmp_path / "nw01-bootstrap-provenance.json", provenance)
        return provenance

    return env, contract, h, select


def test_full_and_lean_capture_same_required_versions_and_hashes(triable_tools):
    env, contract, files, select = triable_tools
    prod = trial.snapshot(env, "full", contract, select("full"))
    # Model actual *absence* of LLVM executables for the lean input audit.
    files["clang"].unlink()
    files["lld"].unlink()
    lean = trial.snapshot(env, "msvc-only", contract, select("msvc-only"))
    assert prod.pop("mode") == "full" and lean.pop("mode") == "msvc-only"
    assert prod == lean
    assert lean["sha256"] == {
        key: hashlib.sha256(path.read_bytes()).hexdigest() for key, path in files.items() if key not in {"clang", "lld"}
    }
    assert lean["versions"]["sdk"] == env["WindowsSDKVersion"].rstrip("\\")


@pytest.mark.parametrize("change", ["different-cl", "different-ninja", "foreign-sdk", "wrong-sdk-version",
                                    "llvm-mode", "foreign-provenance", "unverified-source", "dxgi-wrong-directory"])
def test_capture_rejects_non_provisioned_identity_before_benchmark(triable_tools, tmp_path, change):
    env, contract, files, select = triable_tools
    provenance = select("msvc-only")
    if change == "different-cl":
        path = make_path(tmp_path / "foreign", "cl.exe", b"alternate C++ compiler", executable=True)
        env["PATH"] = str(path.parent) + os.pathsep + env["PATH"]
    elif change == "different-ninja":
        path = make_path(tmp_path / "foreign", "ninja.exe", b"alternate ninja", executable=True)
        env["PATH"] = str(path.parent) + os.pathsep + env["PATH"]
    elif change == "foreign-sdk":
        path = make_path(tmp_path / "foreign", "d3d12.h", b"alternate header")
        env["INCLUDE"] = str(path.parent) + ";" + env["INCLUDE"]
    elif change == "dxgi-wrong-directory":
        wrong = files["windows.h"].parent / files["dxgi1_6.h"].name
        files["dxgi1_6.h"].rename(wrong)
    elif change == "wrong-sdk-version":
        env["WindowsSDKVersion"] = "1.2.3.4"
    elif change == "llvm-mode":
        provenance["tools"]["LLVM clang-cl/lld-link"]["source"] = "preinstalled-exact"
    elif change == "unverified-source":
        provenance["tools"]["Ninja"]["source"] = "unchecked-ambient"
    else:
        provenance["source_commit"] = "c" * 40
    with pytest.raises(ValueError, match="SDK|activated|bootstrap|outside"):
        trial.snapshot(env, "msvc-only", contract, provenance)


@pytest.mark.parametrize("changed", [None, "dxc", "d3d12.lib", "link", "cmake", "attempt"])
def test_cli_hash_check_bound_to_the_run_and_logs_only_actual_mode(triable_tools, tmp_path, changed):
    env, _, files, select = triable_tools
    select("msvc-only")
    command = [sys.executable, str(ROOT / "tools/ci/film_toolchain.py")]

    def run(phase):
        return subprocess.run([*command, phase, "msvc-only"], env=env, capture_output=True, text=True, timeout=20)

    authorized = run("authorize")
    assert authorized.returncode == 0 and "selected windows-film setup trial: msvc-only" in authorized.stdout
    assert run("capture").returncode == 0
    assert run("capture").returncode != 0  # must not silently overwrite a preceding snapshot
    if changed == "attempt":
        env["GITHUB_RUN_ATTEMPT"] = "3"
    elif changed:
        files[changed].write_bytes(b"selected path changed after capture")
    verified = run("verify")
    profile = tmp_path / "ci-profile/film-toolchain-trial.json"
    if changed:
        assert verified.returncode != 0 and not profile.exists()
        assert "hashes or source changed" in verified.stderr
    else:
        assert verified.returncode == 0
        record = trial.read(profile)
        assert record["mode"] == "msvc-only" and set(record["sha256"]) >= {"msvc", "link", "dxc", *trial.SDK}
        assert "verified actual windows-film setup: msvc-only" in verified.stdout
        assert str(tmp_path) not in profile.read_text(encoding="utf-8")


def test_audited_film_preparation_and_selected_shader_lowering_do_not_invoke_ambient_digest(monkeypatch):
    def no_ambient(*args, **kwargs):
        pytest.fail("film selected an ambient C++ semantic helper before its pinned scope")

    monkeypatch.setattr(nw03_compiler, "_ensure_nw02_digest_binary", no_ambient)
    monkeypatch.setattr(subprocess, "Popen", no_ambient)
    for fixture in ("nw13/hotel_corridor", "nw13/hotel_corridor.inspection", "nw14/hotel_corridor"):
        doc = nw13_production.load_production(ROOT, f"fixtures/{fixture}.production.json")
        graph, _ = nw13_production.film_graph(ROOT, doc)
        song = nw13_production.playback_song(ROOT, doc, graph=graph)
        shaders, diagnostics = nw03_compiler.lower_to_fused_hlsl(graph)
        assert song and len(shaders) == 1 and not diagnostics


def test_workflow_opt_in_targets_only_film_and_leaves_existing_proofs_and_lanes():
    text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    # End at the next sibling YAML job, not a historically adjacent job.
    film = re.split(r"(?m)^  [a-z][a-z0-9-]+:[ \t]*$",
                    text.split("\n  windows-film:\n", 1)[1], maxsplit=1)[0]
    assert film.count("uses: ./.github/actions/windows-build") == 1
    assert "inputs.source == '' && inputs.delivery == ''" in film
    assert "fromJSON(needs.plan.outputs.plan).delivery == 'none'" in film
    assert "fromJSON(needs.plan.outputs.plan).revision == github.sha" in film
    assert "|| 'default' }}" in film
    assert film.count("NW18_FILM_SETUP_REQUEST:") == text.count("NW18_FILM_SETUP_REQUEST:") == 1
    assert "options: ['default', 'full', 'msvc-only']" in text
    assert "CXX: cl.exe" in film
    for proof in ("test_release_film_shaders_validate_and_report_actual_bytes",
                  "test_public_geometry_graph_validates_evaluates_and_hashes",
                  "verify capability-probe", "verify cpu-oracle", "nw13_artifact_measure.py", "receipt --job windows-film"):
        assert proof in film

    action = (ROOT / ".github/actions/windows-build/action.yml").read_text(encoding="utf-8")
    assert action.count("if: env.NW18_FILM_SETUP_REQUEST != '' && env.NW18_FILM_SETUP_REQUEST != 'default'") == 2
    save = action.split("- name: Save verified portable downloads", 1)[1].split("\n  - name:", 1)[0]
    # The cache condition is a folded YAML scalar. Check its actual logical
    # prefix independently of physical line wrapping (the routing test also
    # evaluates the complete predicate with positive/negative contexts).
    condition = " ".join(save.split("    if: >-\n", 1)[1].split("\n    with:", 1)[0].split())
    assert condition.startswith(
        "(env.NW18_FILM_SETUP_REQUEST == '' || env.NW18_FILM_SETUP_REQUEST == 'default') && "
        "steps.restore.outputs.cache-hit != 'true' && "
    )
    assert action.count("'-SkipLlvm'") == 3
    for phase in ("authorize", "capture"):
        assert f"film_toolchain.py {phase}" in action
    assert "toolchain.doctor" in action and "'-FilmTrial'" in action

    doctor = (ROOT / "tools/nw01/doctor.ps1").read_text(encoding="utf-8")
    assert "Enter-NwBuildEnvironment -RepoRoot $RepoRoot -SkipLlvm" in doctor
    assert "Get-NwDoctorResults -RepoRoot $RepoRoot -SkipLlvm" in doctor
    assert "film_toolchain.py" in doctor and "$pinVerifier verify $FilmTrial" in doctor
    assert "if ($LASTEXITCODE -ne 0)" in doctor
    module = (ROOT / "tools/nw01/Nw01.Windows.psm1").read_text(encoding="utf-8")
    assert 'if ($SkipLlvm -and $spec.Tool -in @("clang-cl", "lld-link")) { continue }' in module
