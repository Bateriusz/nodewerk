"""Explicit native qualification for the neutral grouped two-point-light pair."""
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/ci/pr_focused"))

import grouped_v6_points_native as proof


def test_grouped_v6_two_points_windows(capsys):
    with capsys.disabled():
        proof.produce()


def test_grouped_v6_capture_comparison_survives_json_roundtrip(tmp_path, monkeypatch):
    hashes = {name: [name] for name in proof.DIRECT}
    hashes["linked"] = ["both", "exchange", "both"]
    receipt = {"frames_submitted": proof.FRAME_COUNT, "frames_captured": proof.FRAME_COUNT,
               "adapter": "checked-neutral-adapter", "sessions": [
                   {"captures": [{"sha256": value} for value in hashes[name]]} for name in proof.ARMS]}
    packages = {name: name for name in proof.ARMS}
    monkeypatch.setattr(proof, "require_session", lambda *args, **kwargs: None)

    def pixels(path, x, y):
        return (0, 0, 0) if (x, y) == (960, 540) else proof.EXPECTED[path.parent.name][proof.SITES.index((x, y))]

    monkeypatch.setattr(proof, "code_at", pixels)
    receipt["comparison"] = proof.capture_checks(tmp_path, packages, receipt)
    saved = tmp_path / "receipt.json"
    saved.write_text(json.dumps(receipt), encoding="utf-8")
    reloaded = json.loads(saved.read_text(encoding="utf-8"))
    assert reloaded["comparison"] == proof.capture_checks(tmp_path, packages, reloaded, receive=True)


def test_grouped_v6_linked_export_stages_only_the_verified_nwp(tmp_path, monkeypatch):
    work = tmp_path / "worker-linked"
    work.mkdir()
    packages = tmp_path / "evidence/packages"
    packages.mkdir(parents=True)
    identity = {"source_sha": "c" * 40}
    tools = {"nw02": {"path": "nw_graph_cli.exe", "sha256": "a" * 64},
             "dxc": {"path": "dxc.exe", "sha256": proof.indexed.FIXED_DXC_EXE}}
    monkeypatch.chdir(work)
    monkeypatch.setattr(proof.focused, "focused_context", lambda selector: identity)
    monkeypatch.setattr(proof.focused, "read", lambda path: {"identity": identity, "tools": tools})
    monkeypatch.setattr(proof.focused.guard, "verify_tools", lambda *args: None)

    def export(work_deadline, cleanup_deadline, argv, *, cwd, **kwargs):
        assert argv[3] == "export" and cwd == work
        package = Path(argv[5])
        package.write_bytes(b"ordinary package")
        companion = package.with_suffix(".export")
        companion.mkdir()
        (companion / "composition.json").write_bytes(b"ordinary companion")

    def verify(path, name):
        assert name == "linked" and path.parent == work
        assert path.read_bytes() == b"ordinary package"

    monkeypatch.setattr(proof.focused, "setup_command", export)
    monkeypatch.setattr(proof, "release_package", verify)
    proof.worker("linked", tmp_path, time.monotonic() + 10)
    assert {path.name for path in packages.iterdir()} == {"linked.nwp"}
    assert (packages / "linked.nwp").read_bytes() == b"ordinary package"
    assert (work / "program.export/composition.json").is_file()
