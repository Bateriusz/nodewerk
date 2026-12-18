"""Portable routing and receipts; real native processes are owned by Windows CI."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ci"))

import payload
import product_plan as pp
import whole_film_proof as proof
from test_ci_product_plan import plan, states
from test_nw20_cube_delivery import pe
from test_nw29_whole_film import portable_dxc, project   # pytest fixtures


def test_signal_narrows_and_preserves_independent_coverage():
    job = pp.WHOLE_FILM_JOB
    for paths in ([pp.WHOLE_FILM_GRAPH], ["tests/test_nw29_whole_film.py"], ["fixtures/whole_film/lantern.scene.json"]):
        isolated = plan(paths)
        assert not isolated["docs_only"]
        assert {k for k, v in isolated["jobs"].items() if v} == {"portable-contracts", job}
        assert not isolated["cube_player"] and not isolated["release_template"]
    for path in ("src/player/package_player.cpp", "fixtures/nw14/hotel_corridor.production.json",
                 "tools/nw23_warp_fixture.py", "src/cube/main.cpp", "tools/film_executable.py", ".github/actions/windows-build/action.yml"):
        baseline = plan([path])
        mixed = plan([path, pp.WHOLE_FILM_GRAPH])
        assert mixed["jobs"][job]
        assert mixed["groups"] == baseline["groups"] and mixed["targets"] == baseline["targets"]
        assert mixed["cube_target"] == baseline["cube_target"]
        assert {k for k, v in mixed["jobs"].items() if v and k != job} == {
            k for k, v in baseline["jobs"].items() if v and k != job
        }
    docs = plan([pp.production_targets.WHOLE_FILM_FIXTURE_DOC])
    assert docs["docs_only"] and not any(docs["jobs"].values())
    assert plan(["unknown.data"])["jobs"][job]
    assert plan([], "push")["jobs"][job]
    assert not plan([], "workflow_dispatch", "film-native")["jobs"][job]
    assert plan([pp.WHOLE_FILM_GRAPH], "pull_request", "production")["jobs"][job]
    fallback = pp.make("pull_request", [], "a"*40, "b"*40, "c"*40, bad_diff=pp.DIFF_FALLBACK)
    assert fallback["jobs"][job]


def test_signal_verdict_requires_exact_successful_artifact_before_download(monkeypatch, tmp_path):
    p = plan([pp.WHOLE_FILM_GRAPH])
    job = pp.WHOLE_FILM_JOB
    valid = states(p)
    pp.verdict(p, valid)
    for result in ("failure", "cancelled", "skipped", "missing"):
        n = deepcopy(valid)
        if result == "missing":
            del n[job]
        else:
            n[job]["result"] = result
        with pytest.raises(ValueError, match=f"{job}: required=True, actual={result}"):
            pp.verdict(p, n)
    for key, value in [("signal", ""), ("signal_id", "0"), ("signal_id", "12,13"), ("rings", ""), ("rings_id", "12,13"), ("receipt", "0"*64)]:
        n = deepcopy(valid)
        n[job]["outputs"][key] = value
        with pytest.raises(ValueError, match="missing or"):
            pp.verdict(p, n)
    (tmp_path / "signal.exe").write_bytes(b"test bytes")
    monkeypatch.setenv("GITHUB_RUN_ID", "45")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    first = payload.bind(tmp_path, p, pp.WHOLE_FILM_ROLE)
    assert first["run"] == "45" and first["attempt"] == "1"
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    assert payload.bind(tmp_path, p, pp.WHOLE_FILM_ROLE) != first
    rings = payload.bind(tmp_path, p, pp.FILM_DXR_ROLE)
    assert rings["run"] == "45" and rings["attempt"] == "2" and rings["configuration"] == pp.FILM_DXR_ROLE
    monkeypatch.delenv("GITHUB_RUN_ID")
    with pytest.raises(ValueError, match="exact run and attempt"):
        payload.bind(tmp_path, p, pp.WHOLE_FILM_ROLE)


def _git_proof_checkouts(tmp_path):
    """Use actual Windows/Linux Git newline policies, not patched byte loaders."""
    repository = tmp_path / "source-policy"
    repository.mkdir()
    shutil.copyfile(ROOT / ".gitattributes", repository / ".gitattributes")
    manifest = repository / proof.TOOLCHAIN
    manifest.parent.mkdir()
    shutil.copyfile(ROOT / proof.TOOLCHAIN, manifest)
    shutil.copytree(ROOT / proof.GRAPH.parent, repository / proof.GRAPH.parent)
    subprocess.run(["git", "init", "-q"], cwd=repository, check=True)
    subprocess.run(["git", "-c", "core.autocrlf=false", "add", "."], cwd=repository, check=True)
    subprocess.run(["git", "-c", "user.name=CI fixture", "-c", "user.email=ci@example.invalid",
                    "commit", "-qm", "Exact source-policy test inputs"], cwd=repository, check=True)
    producer, consumer = tmp_path / "windows-eol", tmp_path / "linux-eol"
    for folder, autocrlf in ((producer, "true"), (consumer, "false")):
        subprocess.run(["git", "clone", "-q", "--config", f"core.autocrlf={autocrlf}",
                        str(repository), str(folder)], check=True)
    return producer, consumer


def test_signal_ordinary_export_is_independently_rechecked(project, portable_dxc, monkeypatch, tmp_path):
    # Portable DXIL stand-in is only for testing CI plumbing, never a Windows
    # run. Exercise real ordinary composition lowering and real PE extraction.
    import nodewerkc

    export = tmp_path / "signal.export"
    player = tmp_path / proof.PLAYER
    out = tmp_path / "proof"
    build = tmp_path / "build"
    build.mkdir()
    cache = build / "CMakeCache.txt"
    cache.write_text("".join(f"{key}:STRING={value}\n" for key,value in proof.CONFIG.items()),encoding="utf-8")
    assert nodewerkc.main(["export", str(project), str(export), "--allow-unpinned-dxc"]) == 0
    raw = (export / "film.nwp").read_bytes()
    image = pe(raw)
    player.write_bytes(image)
    report_file = export / proof.COMPILER
    report = json.loads(report_file.read_bytes())
    report.update(executable_sha256=proof.sha256(image).hexdigest(),
                  executable_bytes=len(image), delivery_state="whole-film-executable", native_assets_verified=True)
    report_file.write_text(json.dumps(report), encoding="utf-8")
    producer, consumer = _git_proof_checkouts(tmp_path)
    monkeypatch.setattr(proof, "windows_imports", lambda path: ["KERNEL32.dll"])
    modes = []

    def smoke(path, mode, expected):
        modes.append(mode)
        if mode == proof.REJECTION:
            assert proof.embedded_package(path.read_bytes()) == raw[:-1]+bytes([raw[-1]^1])
        else:
            assert path == player
        return {"exit_code": 70 if mode == proof.REJECTION else 0,
                "markers": proof._expected_markers(mode, expected), "elapsed_ms": 1}

    monkeypatch.setattr(proof, "_run_smoke", smoke)
    p = plan([pp.WHOLE_FILM_GRAPH])
    extra = export / "foreign.nwp"
    extra.write_bytes(raw)
    with pytest.raises(ValueError, match="exactly one"):
        proof.stage(p, producer, player, out, build)
    extra.unlink()
    player.write_bytes(pe(b"foreign program"))
    with pytest.raises(ValueError, match="does not match"):
        proof.stage(p, producer, player, out, build)
    player.write_bytes(image)
    original_cache = cache.read_bytes()
    cache.write_bytes(original_cache.replace(b"NW_ENFORCE_PINNED_TOOLCHAIN:STRING=ON", b"NW_ENFORCE_PINNED_TOOLCHAIN:STRING=OFF"))
    with pytest.raises(ValueError, match="pinned release configuration"):
        proof.stage(p, producer, player, out, build)
    cache.write_bytes(original_cache)
    proof.stage(p, producer, player, out, build)
    assert modes == ["--verify-assets", "--verify-transport", proof.REJECTION]
    (out / "ci-payload.json").write_text("{}", encoding="ascii")  # payload.py authenticates separately.
    proof.verify(p, consumer, out)
    manifest = producer / proof.TOOLCHAIN
    exact = (consumer / proof.TOOLCHAIN).read_bytes()
    assert manifest.read_bytes() == exact and b"\r\n" not in exact
    manifest.write_bytes(exact.replace(b"\n", b"\r\n"))
    with pytest.raises(ValueError, match="toolchain manifest bytes differ from the tested tree"):
        proof._build_facts(producer, build)

    evidence = out / proof.EVIDENCE
    receipt = json.loads(evidence.read_bytes())
    receipt["hosted_checks"]["--verify-transport"]["markers"][1] = "NW_FILM_PACKAGE_SHA256=wrong"
    evidence.write_text(json.dumps(receipt), encoding="utf-8")
    with pytest.raises(ValueError, match="wrong native Signal evidence"):
        proof.verify(p, consumer, out)
    with pytest.raises(ValueError, match="disagree: executable_sha256"):
        expected = proof.describe(p, consumer, image)
        proof.verify_compiler_report({**report, "executable_sha256": "0"*64}, expected)
    with pytest.raises(ValueError, match="not independently selected"):
        proof.describe(plan(["README.md"]), ROOT, image)
    with pytest.raises(ValueError, match="cannot locate"):
        proof._corrupt_checksum(raw + raw, raw)


def test_signal_input_bytes_come_from_git_and_exclude_source_readme(tmp_path):
    def git(*args):
        return subprocess.check_output(["git",*args], cwd=tmp_path, text=True).strip()

    git("init", "-q")
    graph = tmp_path / proof.GRAPH
    graph.parent.mkdir(parents=True)
    graph.write_bytes(b"exact graph\n")
    (tmp_path / pp.production_targets.WHOLE_FILM_FIXTURE_DOC).write_text("help", encoding="utf-8")
    git("add", ".")
    git("-c","user.name=CI fixture","-c","user.email=ci@example.invalid","commit","-qm","fixture")
    assert proof._tracked_inputs(tmp_path) == {pp.WHOLE_FILM_GRAPH: git("rev-parse","HEAD:"+pp.WHOLE_FILM_GRAPH)}
    graph.write_bytes(b"exact graph\r\n")
    with pytest.raises(ValueError, match="differs from tested tree"):
        proof._tracked_inputs(tmp_path)


def test_signal_workflow_is_one_scoped_producer_and_verified_historical_skip():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    job = ci.split("\n  windows-whole-film-proof:\n", 1)[1].split("\n  windows-film:\n", 1)[0]
    assert "needs: plan" in job and "runs-on: windows-2025" in job
    assert "whole_film_proof.py preflight" in job and job.count("uses: ./.github/actions/windows-build") == 1
    assert job.index("whole_film_proof.py preflight") < job.index("uses: ./.github/actions/windows-build")
    assert job.count("tools/nodewerkc.py export fixtures/whole_film/signal.nwgraph") == 1
    assert "shell: powershell" in job and "continue-on-error" not in job
    assert (job.index("whole_film_proof.py stage") < job.index("payload.py seal")
            < job.index("whole_film_proof.py verify") < job.index("actions/upload-artifact")
            < job.index("product_plan.py receipt"))
    verdict = ci.split("\n  ci-verdict:\n", 1)[1]
    # Exercise the actual workflow pre-verdict code, not obsolete literal syntax.
    import json, os, subprocess, sys, textwrap
    gate = verdict.split("NEEDS=\"$(python - <<'PY'\n", 1)[1].split("\n        PY", 1)[0]
    gate = textwrap.dedent(gate)
    role = "windows-whole-film-proof"
    roles = ("windows-nw23-proof", "windows-whole-film-proof", "windows-release-samples",
             "windows-native-raster-base", "windows-python-harness-a", "windows-python-harness-b",
             "windows-authoring-compact", "windows-production-native", "windows-native-work-graphs",
             "windows-release-samples-extra")
    portable = ("portable-prep", "portable-ancillary", "portable-debris", "portable-theta", "portable-stairwell")
    planned = {"portable-contracts": False, "windows-native-proofs": False, **{r: False for r in roles if r != role}}
    needs = {r: {"result": "skipped"} for r in (*roles, *portable, "native-artifacts", "generated-artifacts", "legacy-native-producer", "windows-native-proofs")}
    def run(mode, explicit, actual):
        return subprocess.run([sys.executable, "-c", gate], capture_output=True, text=True,
                              env={**os.environ, "PLAN": json.dumps({"jobs": planned}), "NEEDS": json.dumps(actual),
                                   "PORTABLE_MODE": mode, "EXPLICIT_SOURCE": explicit})
    good = run("v1", "true", needs)
    assert good.returncode == 0 and role not in json.loads(good.stdout)
    for mode, explicit in (("v1", "false"), ("v2", "true")):
        assert run(mode, explicit, needs).returncode != 0
    for result in ("success", "failure", "cancelled"):
        assert run("v1", "true", {**needs, role: {"result": result}}).returncode != 0
    assert run("v1", "true", {r: v for r,v in needs.items() if r != role}).returncode != 0
    assert (verdict.index("product_plan.py verdict") < verdict.index("needs.windows-whole-film-proof.outputs.signal_id")
            < verdict.index("payload.py verify whole-film-signal.v1")
            < verdict.index("whole_film_proof.py verify"))
    assert "merge-multiple: true" in verdict.split("needs.windows-whole-film-proof.outputs.signal_id", 1)[1]


def test_rings_sources_are_rebound_from_checkout_before_consuming_artifacts(tmp_path):
    import film_dxr_proof as rings

    windows, linux = _git_proof_checkouts(tmp_path)
    p = plan([rings.GRAPH.as_posix()])
    p["revision"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=linux, text=True).strip()
    p["tree"] = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=linux, text=True).strip()
    win, win_film, win_inputs = rings.source(p, windows)
    consumer, linux_film, linux_inputs = rings.source(p, linux)
    assert win.semantic_digest() == consumer.semantic_digest() == win_film.digest == linux_film.digest
    assert win_inputs == linux_inputs
    assert set(linux_inputs) == {rings.GRAPH.with_name(f).as_posix() for f in (
        "rings.nwgraph", "arc.production.json", "arc.scene.json", "arc.geometry.json", "signal.song.json",
        "sopho-b-control-00.json")}
    path = linux / rings.GRAPH.with_name("arc.scene.json")
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="working fixture differs from tested Rings source"):
        rings.source(p, linux)
