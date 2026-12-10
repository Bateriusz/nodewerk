from __future__ import annotations

from contextlib import nullcontext
import hashlib
import json
import shutil
import subprocess
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools.ci import nw12a_producer as producer
from tools.ci import nw12a_producer_plan as authority

_ROOT = Path(__file__).resolve().parents[1]
_REPO = {"full_name": authority.REPO}
_BASE, _HEAD, _REVISION = "a" * 40, "b" * 40, "c" * 40
_ROLE = {"role": authority.KIND, "pr": 47, "head": _HEAD, "required": True, "delivery": "none"}


def _event(action="ready_for_review"):
    return {"repository": dict(_REPO), "number": 47, "action": action,
            "pull_request": {"number": 47, "base": {"sha": _BASE, "ref": "main", "repo": dict(_REPO)},
                             "head": {"sha": _HEAD, "ref": authority.BRANCH, "repo": dict(_REPO)}}}


def _plan(*paths, delivery="none", routing_error=None):
    return {"event": "pull_request", "base": _BASE, "revision": _REVISION,
            "paths": list(paths), "routing_error": routing_error, "delivery": delivery}


def _prospect(raw, plan, parents=(_BASE, _HEAD)):
    return authority.prospect(raw=raw, event="pull_request", plan=plan, ordered_parents=parents)


def test_scoped_plan_retains_required_role_for_relevant_source_fallback_and_explicit_delivery():
    assert _prospect(_event(), _plan("fixtures/nw12a/story.json")) == _ROLE
    assert _prospect(_event(), _plan(routing_error="diff lost")) == _ROLE
    assert _prospect(_event(), _plan(delivery="examples")) == {**_ROLE, "delivery": "examples"}
    assert _prospect(_event(), _plan("docs/README.md")) is None
    assert _prospect(_event("labeled"), _plan(delivery="examples")) is None
    other = {**_event(), "number": 46}
    assert _prospect(other, _plan(delivery="examples")) is None


def test_wrong_parents_fork_or_profile_cannot_authorize_nw12a():
    with pytest.raises(ValueError, match="two-parent"):
        _prospect(_event(), _plan("fixtures/nw12a/story.json"), (_HEAD, _BASE))
    event = _event()
    event["pull_request"]["head"]["repo"] = {"full_name": "Fork/nodewerk"}
    with pytest.raises(ValueError, match="same-repository"):
        _prospect(event, _plan("fixtures/nw12a/story.json"))
    with pytest.raises(ValueError, match="profile"):
        _prospect(_event(), _plan("fixtures/nw12a/story.json", delivery="film-native"))


def test_admission_fails_without_current_measurement_and_never_qualifies_provider_alone(monkeypatch):
    def missing(*_, **__):
        raise authority.subprocess.CalledProcessError(1, ["git"])
    monkeypatch.setattr(authority.subprocess, "check_output", missing)
    with pytest.raises(ValueError, match="CALIBRATION_PENDING"):
        authority.exact_producer_budget(_plan())
    with pytest.raises(ValueError, match="CALIBRATION_PENDING"):
        authority.exact_hosted_budget(_plan(), "runtime")


def test_calibrated_cap_is_read_only_from_exact_revision_and_finite(monkeypatch):
    value = {"role": authority.KIND, "producer_seconds": 200, "runtime_seconds": 300, "calibration_receipt_sha256": "a" * 64}
    requests = []
    def result(command, **_):
        requests.append(command)
        return json.dumps(value).encode()
    monkeypatch.setattr(authority.subprocess, "check_output", result)
    assert authority.exact_producer_budget(_plan()) == 200
    assert requests[0][-1] == f"{_REVISION}:{authority.ADMISSION}"
    value["producer_seconds"] = 901
    with pytest.raises(ValueError, match="calibration"):
        authority.exact_producer_budget(_plan())


def _fake_stock(tmp_path, monkeypatch):
    export = producer.audio_demo.export
    template = tmp_path / "template" / "player.exe"
    template.parent.mkdir()
    template.write_bytes(b"untouched template")
    monkeypatch.setattr(export, "_cmake_build_root_from_template", lambda path: path.parent)
    monkeypatch.setattr(producer.audio_demo, "_template_snapshot", lambda path: path.read_bytes())
    monkeypatch.setattr(producer.audio_demo, "_story_specialization", lambda *_: nullcontext())
    return template


def test_all_four_exports_have_distinct_private_roots_and_a_read_only_template(tmp_path, monkeypatch):
    template = _fake_stock(tmp_path, monkeypatch)
    siblings = []
    def fake_export(*_, settings, **__):
        root = Path(settings.specialized_build_root)
        assert not root.exists()
        assert all((path / "origin").read_bytes() == path.name.encode() for path in siblings)
        root.mkdir()
        (root / "origin").write_bytes(root.name.encode())
        siblings.append(root)
        return SimpleNamespace(artifacts={producer.audio_demo.nwp.COMMON_PROFILE_ID: object()})
    monkeypatch.setattr(producer.audio_demo.export, "export_graph", fake_export)
    p = producer.audio_demo._export_outputs(
        tmp_path / "out", score=producer.audio_demo.SCORE, template=template, dxc="pinned",
        specialized_root=tmp_path / "products",
    )
    assert set(p) == {"neon-breach", *producer.audio_demo.CHAPTERS}
    assert [root.name for root in siblings] == ["release-main", *producer.audio_demo.CHAPTERS]
    assert template.read_bytes() == b"untouched template"


def test_root_alias_and_late_template_mutation_fail_before_more_exports(tmp_path, monkeypatch):
    template = _fake_stock(tmp_path, monkeypatch)
    publisher = producer.audio_demo
    with pytest.raises(ValueError, match="isolated"):
        publisher._fresh_export_roots(template.parent / "bad", template, tmp_path / "out")
    existing = tmp_path / "reused"
    existing.mkdir()
    with pytest.raises(ValueError, match="fresh"):
        publisher._fresh_export_roots(existing, template, tmp_path / "out")
    exports = []
    def fail_link(*_, **__):
        exports.append("once")
        template.write_bytes(b"mutated template")
        raise RuntimeError("link failed")
    monkeypatch.setattr(producer.audio_demo.export, "export_graph", fail_link)
    with pytest.raises(RuntimeError, match="changed the stock template"):
        publisher._export_outputs(tmp_path / "out", score=publisher.SCORE, template=template, dxc="pinned",
                                  specialized_root=tmp_path / "products")
    assert exports == ["once"]


def _stage_fixture(tmp_path, monkeypatch):
    rel, diag, transfer = (tmp_path / role for role in ("release", "diagnostic", "transfer"))
    for d in (rel, diag, transfer):
        d.mkdir()
    for path in producer._PRODUCT:
        target = rel / path
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(f"release member {path}".encode())
    (diag / producer.audio_demo_capture.CAPTURE_EXE).write_bytes(b"diagnostic")
    identity = {"package_sha256": "p", "nwas_sha256": "q"}
    report = {
        "exact_release_payload": identity,
        "release_executable_sha256": hashlib.sha256((rel / "neon-breach.exe").read_bytes()).hexdigest(),
        "diagnostic_executable_sha256": hashlib.sha256(
            (diag / producer.audio_demo_capture.CAPTURE_EXE).read_bytes()).hexdigest(),
        "ticks": list(producer.audio_demo_capture.CAPTURE_TICKS),
    }
    (diag / producer.audio_demo_capture.BUILD_REPORT).write_text(json.dumps(report))
    monkeypatch.setattr(producer.audio_demo.export, "extract_embedded_package", lambda _: (b"payload", b"{}"))
    monkeypatch.setattr(producer.audio_demo.nwp, "decode_package", lambda *_, **__: None)
    probe = tmp_path / "admitted-probe.exe"
    raw = bytearray(128)
    raw[:2] = b"MZ"
    struct.pack_into("<I", raw, 0x3c, 64)
    raw[64:70] = b"PE\0\0\x64\x86"
    raw[88:90] = b"\x0b\x02"
    probe.write_bytes(raw)
    return rel, diag, transfer, probe, lambda _: (b"payload", b"manifest", identity)


def test_closed_generated_transfer_is_producer_only_and_unmodified(tmp_path, monkeypatch):
    release, diagnostic, transfer, probe, identify = _stage_fixture(tmp_path, monkeypatch)
    dest = producer.stage_transfer(release, diagnostic, transfer, {"run": 5}, probe=probe, probe_source_sha="a"*64, verify_identity=identify)
    assert dest == transfer / "nw12a"
    assert (dest / "release" / "neon-breach.exe").read_bytes() == (release / "neon-breach.exe").read_bytes()
    receipt = json.loads((dest / "producer.json").read_bytes())
    assert receipt["runtime_executed"] is False
    assert set(receipt["members"]["release"]) == set(producer._PRODUCT)
    assert receipt["context"] == {"run": 5}


@pytest.mark.parametrize("negative", ["foreign-diagnostic", "extra-file", "missing-chapter", "symlink"])
def test_failed_witness_never_stages_positive_generated_transfer(tmp_path, monkeypatch, negative):
    release, diagnostic, transfer, probe, identify = _stage_fixture(tmp_path, monkeypatch)
    if negative == "foreign-diagnostic":
        (diagnostic / producer.audio_demo_capture.CAPTURE_EXE).write_bytes(b"other diagnostic")
    elif negative == "extra-file":
        (release / "debug.dll").write_bytes(b"leaked")
    elif negative == "missing-chapter":
        (release / "chapters/orbit-atlas.exe").unlink()
    else:
        chapter = release / "chapters/orbit-atlas.exe"
        chapter.unlink()
        chapter.symlink_to(release / "neon-breach.exe")
    with pytest.raises(ValueError):
        producer.stage_transfer(release, diagnostic, transfer, {"run": 5}, probe=probe, probe_source_sha="a"*64, verify_identity=identify)
    assert not (transfer / "nw12a").exists()


def test_provider_is_before_existing_seal_and_no_incomplete_delivery_can_qualify(tmp_path, monkeypatch):
    from test_nw12a_demo import _unique_step, _workflow_job
    import nw12a_archive_authority
    import nw12a_verdict_bootstrap

    workflow = (_ROOT / ".github/workflows/ci.yml").read_text()
    provider = _workflow_job(workflow, "windows-native-proofs")
    assert (_unique_step(provider, "tools/ci/nw12a_producer.py produce")[0]
            < _unique_step(provider, "tools/ci/payload.py seal generated")[0]
            < _unique_step(provider, "Upload current-head runtime-smoke inputs")[0])
    verdict = _workflow_job(workflow, "ci-verdict")
    assert (_unique_step(verdict, "tools/ci/product_plan.py verdict")[0]
            < _unique_step(verdict, "bootstrap.launch(snapshot_tree=authority.snapshot_tree")[0]
            < _unique_step(verdict, "name: Qualified")[0])

    # The *live* launch method uses exact tracked bits, not a fictional temporary stop.
    # This fixture deliberately omits only the measured calibration; no real token or API.
    checkout = tmp_path / "source"
    checkout.mkdir()
    temp = tmp_path / "temp"
    temp.mkdir()
    git = Path(shutil.which("git")).resolve()
    def git_do(*args):
        return subprocess.check_output([str(git), "-C", str(checkout), *args], stderr=subprocess.PIPE).decode().strip()
    git_do("init", "-q")
    for path in nw12a_verdict_bootstrap.ROOT_PATHS:
        if path == authority.ADMISSION:
            continue
        target = checkout / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((_ROOT / path).read_bytes())
    git_do("add", ".")
    tree = git_do("write-tree")
    revision = git_do("-c", "user.name=fixture", "-c", "user.email=fixture@example.test",
                      "commit-tree", tree, "-m", "unmeasured NW12A test")
    monkeypatch.setenv("GITHUB_WORKSPACE", str(checkout))
    monkeypatch.setenv("RUNNER_TEMP", str(temp))
    original = subprocess.run
    def no_credential_launch(argv, **kwargs):
        assert "not-a-live-token" not in str(kwargs.get("env"))
        assert "nw12a_verdict_entry.py" not in str(argv)
        return original(argv, **kwargs)
    monkeypatch.setattr(subprocess, "run", no_credential_launch)
    with pytest.raises(ValueError, match="missing or non-regular enrolled Git path"):
        nw12a_verdict_bootstrap.launch(snapshot_tree=nw12a_archive_authority.snapshot_tree,
                                     recheck_snapshot=nw12a_archive_authority.recheck_snapshot,
                                     token="not-a-live-token", plan={"revision": revision, "tree": tree}, git_exe=git)


def test_runtime_reopens_that_exact_generated_transfer_as_data_only(tmp_path, monkeypatch):
    release, diagnostic, transfer, probe, identify = _stage_fixture(tmp_path, monkeypatch)
    context = {"run": 5, "attempt": 1}
    dest = producer.stage_transfer(release, diagnostic, transfer, context, probe=probe, probe_source_sha="a"*64, verify_identity=identify)
    receipt = producer.accept_runtime_transfer(transfer, context, probe_source_sha="a"*64, verify_identity=identify)
    assert receipt["runtime_executed"] is False
    with pytest.raises(ValueError, match="run context"):
        producer.accept_runtime_transfer(transfer, {"run": 5, "attempt": 2}, probe_source_sha="a"*64, verify_identity=identify)
    path = dest / "producer.json"
    changed = {**receipt, "context": {**context, "attempt": True}}
    path.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="run context"):
        producer.accept_runtime_transfer(transfer, context, probe_source_sha="a"*64, verify_identity=identify)
    path.write_text(json.dumps(receipt))
    (dest / "release" / "README.txt").write_bytes(b"same layout but tampered producer bytes")
    with pytest.raises(ValueError, match="runtime inputs"):
        producer.accept_runtime_transfer(transfer, context, probe_source_sha="a"*64, verify_identity=identify)


def test_runtime_receipt_duplicate_key_and_extra_role_do_not_look_like_a_pass(tmp_path, monkeypatch):
    release, diagnostic, transfer, probe, identify = _stage_fixture(tmp_path, monkeypatch)
    dest = producer.stage_transfer(release, diagnostic, transfer, {"run": 5}, probe=probe, probe_source_sha="a"*64, verify_identity=identify)
    path = dest / "producer.json"
    path.write_text('{"context":{},"context":{}}')
    with pytest.raises(ValueError, match="duplicate"):
        producer.accept_runtime_transfer(transfer, {"run": 5}, probe_source_sha="a"*64, verify_identity=identify)
    (dest / "uploaded-preview").mkdir()
    with pytest.raises(ValueError, match="member roles"):
        producer.accept_runtime_transfer(transfer, {"run": 5}, probe_source_sha="a"*64, verify_identity=identify)
