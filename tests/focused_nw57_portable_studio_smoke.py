"""Disposable NW-57 Windows feasibility probe, NOT a distributable Studio.

Uses the runner's pinned developer tools only to produce a real helper and
establish the stock baseline. The relocated child uses no developer-tool
discovery. Its interpreter is still the runner's Python: this does not prove
the CPython/Tk redistribution, native preview host or a physical preview.
Remove the focused-only file before final qualification.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

NW_CI_REQUIRED_RUNNER = "windows"

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = "fixtures/graphs/golden-field-digests.json"
GRAPH = "fixtures/nw07/production_loop.nwgraph"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command(*args):
    return subprocess.check_output(args, cwd=ROOT, timeout=30).decode().strip()


def snapshot(root):
    return {p.relative_to(root).as_posix(): sha(p) for p in root.rglob("*") if p.is_file()}


def _copy_probe_sources(stage):
    paths = subprocess.check_output(["git", "ls-files", "-z", "--",
        "tools", "shaders", "schemas", "schema", "benchmarks", "ci",
        "fixtures/graphs", "fixtures/nw07"], cwd=ROOT, timeout=30)
    for raw in paths.split(b"\0"):
        if not raw:
            continue
        name = raw.decode("utf-8")
        source = ROOT / name
        assert source.is_file() and not source.is_symlink()
        target = stage / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def _require_native(session, phase):
    status = session.semantic_digest_status
    assert status.canonical and status.provenance == "nw02", json.dumps({
        "phase": phase, "provenance": status.provenance, "reason": status.reason,
        "diagnostics": status.diagnostics,
    }, ensure_ascii=True)
    return status.digest


def _edit(session, output):
    before = _require_native(session, "before edit")
    result = session.set_parameter("material", "roughness", 0.61)
    assert result.valid, result
    after = _require_native(session, "after edit")
    assert after != before, "material edit did not change native graph identity"
    session.save(output)
    assert _require_native(session, "after save") == after
    return after


def _check_native_loop_contract(helper, root):
    """Use the same real helper that the relocated child will receive."""
    source = (ROOT / GRAPH).read_text(encoding="utf-8")
    def run(verb, text, label):
        graph = root / (label + ".nwgraph")
        graph.write_text(text, encoding="utf-8", newline="\n")
        return subprocess.run([str(helper), verb, str(graph)], cwd=helper.parent,
                              text=True, capture_output=True, timeout=30)

    def valid(verb, text, label):
        result = run(verb, text, label)
        assert result.returncode == 0, f"{label}: {result.stdout} {result.stderr}"
        return result.stdout.strip()

    original = valid("digest", source, "nw07-original")
    canonical = valid("canonical", source, "nw07-canonical") + "\n"
    assert "setting nw07_loop_ticks 960000\n" in canonical
    assert "setting nw07_loop_seconds 20\n" in canonical
    # Canonical text uses structural-hash node IDs, not editable source.
    # Inspect the canonical form, then separately test the authoring writer
    # and public JSON view; the real editor save/reopen below checks digest
    # equality without relying on the diagnostic canonical-text grammar.
    authored = valid("migrate", source, "nw07-authoring-serialization") + "\n"
    assert "setting nw07_loop_ticks 960000\n" in authored
    assert "setting nw07_loop_seconds 20\n" in authored
    view = json.loads(valid("export-json", source, "nw07-json"))
    assert view["compiler_settings"]["nw07_loop_ticks"] == 960000
    assert view["compiler_settings"]["nw07_loop_seconds"] == 20
    leading = source.replace("nw07_loop_ticks 960000", "nw07_loop_ticks 000960000")
    assert valid("digest", leading, "nw07-leading-zero") == original
    longer = source.replace("nw07_loop_ticks 960000", "nw07_loop_ticks 1920000").replace(
        "nw07_loop_seconds 20", "nw07_loop_seconds 40")
    assert valid("digest", longer, "nw07-longer-loop") != original
    without = source.replace("setting nw07_loop_ticks 960000\n", "").replace(
        "setting nw07_loop_seconds 20\n", "")
    assert valid("digest", without, "nw07-legacy-no-loop-settings") != original
    for label, bad in (
        ("zero", source.replace("nw07_loop_ticks 960000", "nw07_loop_ticks 0")),
        ("overflow", source.replace("nw07_loop_ticks 960000", "nw07_loop_ticks 4294967296")),
        ("fraction", source.replace("nw07_loop_seconds 20", "nw07_loop_seconds 20.5")),
        ("inconsistent", source.replace("nw07_loop_seconds 20", "nw07_loop_seconds 21")),
        ("unknown", source.replace("nw07_loop_seconds 20", "nw07_not_a_setting 20")),
    ):
        result = run("digest", bad, "nw07-bad-" + label)
        assert result.returncode != 0, f"{label}: native helper admitted invalid graph"
        report = json.loads(result.stdout)
        assert report["valid"] is False
        assert any(row["code"] == "invalid_compiler_setting" for row in report["diagnostics"]), report
    print(json.dumps({"phase": "native NW-07 loop contract", "digest": original,
                      "historical_golden_check": "verified during authentic helper build"}), flush=True)
    return original


def _child(stage, workspace):
    # -I drops the script directory; explicitly admit only the relocated tools.
    sys.path.insert(0, str(stage / "tools"))
    import nw03_compiler as compiler
    import nw08_editor
    import nw08_gui
    import nw08_preview
    import nw08_studio
    import nwp_package

    manifest = json.loads((stage / "probe-digest.json").read_text(encoding="utf-8"))
    helper = stage / manifest["helper"]["path"]
    original = helper.read_bytes()
    assert compiler.REPO_ROOT == stage and not (stage / ".git").exists()
    assert all(shutil.which(x) is None for x in ("git", "cl", "link", "cmake", "ninja", "dxc", "python"))
    assert compiler._ensure_windows_nw02_digest_binary() is None

    def reject(record=manifest):
        try:
            with compiler.portable_digest_runtime(stage, record, scratch_parent=workspace):
                raise AssertionError("invalid portable runtime was admitted")
        except compiler.CompilerError:
            pass

    helper.unlink()
    reject()
    helper.write_bytes(original + b"changed")
    reject()
    # A resealed but wrong executable must fail the genuine field-digest protocol.
    wrong = Path(os.environ["SystemRoot"]) / "System32/where.exe"
    helper.write_bytes(wrong.read_bytes())
    wrong_record = {**manifest, "helper": {**manifest["helper"], "sha256": sha(helper)}}
    reject(wrong_record)
    helper.write_bytes(original)
    os.environ["NODEWERK_NW03_TEST_DIGEST"] = "1"
    try:
        reject()
    finally:
        os.environ.pop("NODEWERK_NW03_TEST_DIGEST")
    os.environ["NW_CI_SHARED_DIGEST_HELPER"] = str(helper)
    try:
        reject()
    finally:
        os.environ.pop("NW_CI_SHARED_DIGEST_HELPER")

    # Observe the entire relocated tree for writes. Windows read-only file
    # attributes are not a full ACL proof; final product qualification must
    # additionally use an installation directory with a read-only DACL.
    original_inventory = snapshot(stage)
    for path in stage.rglob("*"):
        if path.is_file():
            path.chmod(stat.S_IREAD)
    try:
        with compiler.portable_digest_runtime(stage, manifest, scratch_parent=workspace):
            session = nw08_editor.GraphEditorSession.create_nw07_proof(stage / GRAPH)
            edited = _edit(session, workspace / "portable-edited.nwgraph")
            reopened = nw08_editor.GraphEditorSession.open(workspace / "portable-edited.nwgraph")
            assert _require_native(reopened, "portable reopen") == edited

            class CompileOnlyBackend:
                """Real package-host compiler; never fabricate a preview frame."""
                bundle = None
                worker_digest = None

                def render(self, document, tick, *, width, height):
                    assert compiler.portable_digest_active()
                    self.worker_digest = document.semantic_identity().digest
                    exporter = nw08_preview.RuntimePackageExporter(
                        mode="package-host", dxc_executable=str(stage / "dxc/dxc.exe"),
                        cache_dir=workspace / "shader-cache", allow_test_payloads=False)
                    self.bundle = exporter.export(document, workspace / "worker-export",
                                                  width=width, height=height)
                    # The probe intentionally stops before GPU execution.
                    raise nw08_preview.PreviewError("NW-57 compile-only feasibility probe")

            backend = CompileOnlyBackend()
            app = nw08_studio.StudioApplication.create(
                workspace / "portable-edited.nwgraph", backend=backend,
                dxc_executable=str(stage / "dxc/dxc.exe"), allow_test_payloads=False)
            dispatcher = nw08_gui.PreviewDispatcher(app)
            try:
                # The ordinary PreviewDispatcher implementation must inherit the
                # portable admission into its real worker, not a test digest.
                with nw08_gui._joined_hosted_preview_workers():
                    assert dispatcher.request(0) is not None
                    dispatcher._thread.join(timeout=240)
                    assert not dispatcher.busy
                    outcomes = dispatcher.drain()
                    assert outcomes and not any(o.accepted for o in outcomes)
                assert backend.bundle is not None, json.dumps({
                    "phase": "portable package-host worker",
                    "outcomes": [o.error for o in outcomes],
                    "diagnostics": app.pipeline.last_diagnostics,
                }, ensure_ascii=True)
                assert backend.worker_digest == edited
                assert backend.bundle.package_path.is_file()
                nwp_package.decode_package(backend.bundle.package_path.read_bytes())
                result = {"edited_digest": edited, "package_sha256": backend.bundle.package_sha256,
                          "shader_identity": backend.bundle.shader_identity,
                          "binding_identity": backend.bundle.binding_identity,
                          "actual_gpu_preview": False}
            finally:
                app.close()
        assert not list(workspace.glob("nw57-portable-digest-*")), "private helper scratch was not retired"
        assert snapshot(stage) == original_inventory, "relocated installation was modified"
        (workspace / "result.json").write_text(json.dumps(result), encoding="utf-8")
    finally:
        for path in stage.rglob("*"):
            if path.is_file():
                path.chmod(stat.S_IREAD | stat.S_IWRITE)


def test_real_portable_nw02_and_package_host_worker(tmp_path, monkeypatch):
    import pytest
    if os.name != "nt":
        pytest.skip("actual pinned Windows helper and DXC are required")
    sys.path.insert(0, str(ROOT / "tools"))
    import nw03_compiler as compiler
    import nw08_editor
    import nw08_preview
    for name in ("NODEWERK_NW03_TEST_DIGEST", "NW_CI_SHARED_DIGEST_HELPER",
                 "NW_CI_SHARED_DIGEST_SHA256", "NW_CI_SHARED_DIGEST_SOURCE"):
        monkeypatch.delenv(name, raising=False)

    helper = compiler._ensure_windows_nw02_digest_binary()
    assert helper is not None, "pinned Windows NW-02 helper is required"
    dxc = Path(compiler.resolve_dxc(None)).resolve(strict=True)
    root = tmp_path.resolve()
    stage, workspace = root / "relocated Studio install", root / "writable workspace"
    stage.mkdir()
    workspace.mkdir()
    _copy_probe_sources(stage)
    (stage / "bin").mkdir()
    shutil.copyfile(helper, stage / "bin/nw_graph_cli.exe")
    (stage / "dxc").mkdir()
    for name in ("dxc.exe", "dxcompiler.dll", "dxil.dll"):
        shutil.copyfile(dxc.parent / name, stage / "dxc" / name)
    receipt = {"role": "nw57.portable-digest.v1", "source": command("git", "rev-parse", "HEAD"),
               "tree": command("git", "rev-parse", "HEAD^{tree}"),
               "helper": {"path": "bin/nw_graph_cli.exe", "sha256": sha(stage / "bin/nw_graph_cli.exe")},
               "golden": {"path": GOLDEN, "sha256": sha(stage / GOLDEN)}}
    (stage / "probe-digest.json").write_text(json.dumps(receipt), encoding="utf-8")

    expected = _check_native_loop_contract(helper, root)
    stock = nw08_editor.GraphEditorSession.create_nw07_proof(ROOT / GRAPH)
    assert _require_native(stock, "stock original") == expected
    edited = _edit(stock, root / "stock-edited.nwgraph")
    baseline = nw08_preview.RuntimePackageExporter(mode="package-host", dxc_executable=str(dxc),
        allow_test_payloads=False).export(stock.document, root / "stock-export", width=1920, height=1080)

    child = root / "probe child.py"
    shutil.copyfile(__file__, child)
    # A minimal Windows environment, absolute interpreter, no activated
    # SDK/MSVC, inherited PYTHONPATH, Git, CMake, Ninja or ambient DXC.
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "COMSPEC", "USERPROFILE", "LOCALAPPDATA")
           if k in os.environ}
    env["PATH"] = str(Path(env["SystemRoot"]) / "System32")
    env["TEMP"] = env["TMP"] = str(workspace)
    result = subprocess.run([sys.executable, "-I", "-B", str(child), str(stage), str(workspace)],
                            env=env, cwd=workspace, capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stdout + result.stderr
    print(result.stdout, end="", flush=True)
    observed = json.loads((workspace / "result.json").read_text(encoding="utf-8"))
    assert observed == {"edited_digest": edited, "package_sha256": baseline.package_sha256,
                        "shader_identity": baseline.shader_identity, "binding_identity": baseline.binding_identity,
                        "actual_gpu_preview": False}
    print(json.dumps({"scope": "relocated NW-02 and real package-host worker; no GPU or redistributable Python claim",
                      "source": receipt["source"], **observed}, sort_keys=True))


if __name__ == "__main__":
    _child(Path(sys.argv[1]), Path(sys.argv[2]))
