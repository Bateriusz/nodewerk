"""Focused NW-45 source witness and portable controls for its reusable custody."""
import os
from pathlib import Path
import struct
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import focused_native_setup as setup
import nw45_point_shadow_native as witness
from point_shadow_reference import encoded


def test_focused_pair_records_failed_arm_and_capture_stage(tmp_path, monkeypatch):
    out = tmp_path / "pair"
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    identity = {"selector": witness.SELECTOR}
    bound = {"tools": {"reader": {"path": "owned-reader.exe"}}, "eligibility": {"adapter": {}}}
    total = witness.guard.Deadline(time.monotonic() + witness.TOTAL_SECONDS + 1, "test proof")
    previous = witness.native._command_deadline
    calls = []
    failure = ValueError("controlled capture failure")

    def prepare(*args, **kwargs):
        (out / "prepared.json").write_bytes(encoded({}))

    def check_tools(tools, deadline):
        deadline.remaining("read dxil.dll")

    def stop(_reader, package, *args, **kwargs):
        calls.append(package)
        raise failure

    monkeypatch.setattr(witness.focused, "setup_command", prepare)
    monkeypatch.setattr(witness.guard, "verify_tools", check_tools)
    monkeypatch.setattr(witness.native, "capture_session", stop)
    with pytest.raises(ValueError) as raised:
        witness.observe_pair(out, scratch, bound, identity, total)
    assert raised.value is failure
    receipt = setup.read(out / "receipt.json")
    assert receipt["status"] == "failed" and receipt["failure"] == str(failure)
    assert receipt["first_arm"] == "stock" and receipt["first_operation"] == "capture stock source frame at tick 540000"
    assert calls == [out / "stock/scene.nwp"]
    assert witness.native._command_deadline == previous


def test_private_focused_custody_requires_colocated_active_compiler(tmp_path):
    dxc = tmp_path / "dxc.exe"
    active = {}
    for key, path in (("reader", tmp_path / "reader.exe"), ("nw02", tmp_path / "nw02.exe"),
                      ("dxc", dxc), *((name, dxc.with_name(name)) for name in setup.DXC_FILES[1:])):
        path.write_text(key)
        active[key] = {"path": str(path), "sha256": setup.native.digest(path)}
    pinned = {"files": {name: dict(active[key]) for name, key in zip(setup.DXC_FILES, ("dxc", *setup.DXC_FILES[1:]), strict=True)}}
    assert setup.recorded_tools({"tools": active}, pinned) == active
    for name in setup.DXC_FILES[1:]:
        changed = tmp_path / ("other-" + name)
        changed.write_text(name)
        pinned["files"][name]["path"] = str(changed)
        active[name]["path"] = str(changed)
        with pytest.raises(ValueError, match="outside their executable distribution"):
            setup.recorded_tools({"tools": active}, pinned)
        pinned["files"][name]["path"] = active[name]["path"] = str(dxc.with_name(name))
        changed = dxc.with_name(name)
        changed.write_text("substitution")
        with pytest.raises(ValueError, match=name + " changed"):
            setup.guard.verify_tools(active)
        changed.write_text(name)


def test_focused_evidence_rejects_foreign_attempt_and_resealed_members(tmp_path, monkeypatch):
    context = {"role": "focused-tests", "event": "workflow_dispatch", "source_sha": "a"*40, "head_sha": "a"*40,
               "tree": "b"*40, "base_sha": "c"*40, "run_id": "123", "run_attempt": "2",
               "repository": "example/nodewerk", "pr_number": 224}
    monkeypatch.setattr(setup.development, "git", lambda _root, _command, revision:
                        context["tree"] if revision == "HEAD^{tree}" else context["source_sha"])
    selector = witness.SELECTOR
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    member = evidence / "raw.json"
    member.write_bytes(encoded({"source": "original"}))
    receipt = tmp_path / "focused-receipt.json"
    receipt.write_bytes(encoded({"schema": "nodewerk-focused-tests-v1", "exit_code": 0, "selection_failure": None,
        "identity": context, "requested": [selector], "collected": [selector],
        "results": {selector: {"setup": "passed", "call": "passed", "teardown": "passed"}}}))
    seal = setup.guard.Deadline(time.monotonic() + 10, "test seal")
    selected = {**context, "selector": selector}
    setup.seal(evidence, witness.ROLE, selected, seal)
    assert setup.receive(evidence, receipt, witness.ROLE, selector, {"run_attempt": "2"}) == selected
    with pytest.raises(ValueError, match="foreign focused"):
        setup.receive(evidence, receipt, witness.ROLE, selector, {"run_attempt": "1"})
    member.write_bytes(encoded({"source": "swapped"}))
    with pytest.raises(ValueError, match="payload custody differs"):
        setup.receive(evidence, receipt, witness.ROLE, selector, {"run_attempt": "2"})
    setup.seal(evidence, witness.ROLE, {**selected, "run_attempt": "1"}, seal)
    with pytest.raises(ValueError, match="payload custody differs"):
        setup.receive(evidence, receipt, witness.ROLE, selector, {"run_attempt": "2"})


def test_reduced_gallery_preserves_exact_source_and_rejects_each_pixel_counterexample(tmp_path):
    variants = witness.source.reduced_sources((ROOT / witness.source.SOURCE).read_bytes())
    oracle = witness.reference(variants)
    assert oracle["source_sha256"]["stock"] == witness.source.STOCK_WITNESS_SHA
    assert oracle["trace"]["selected"] == [[witness.source.RECEIVER, None],
           [witness.source.RECEIVER, witness.source.RIB], [witness.source.ROOF, None]]
    assert oracle["tick"] == 540000 and oracle["tolerance"] == .004
    path = tmp_path / "frame.rgba32f"
    width, height = witness.source.EXTENT
    sample = bytearray(struct.pack("<4f", 0, 0, 0, 1) * (width*height))
    for (x,y), rgb in zip(witness.source.ANCHORS, witness.RGB["selected"], strict=True):
        struct.pack_into("<3f", sample, 16*(y*width+x), *rgb)
    # Ordinary film readback remains linear outside the frozen interior anchors.
    struct.pack_into("<3f", sample, 0, 1.46525, 1.284418, 1.103586)
    path.write_bytes(sample)
    assert witness.compare_frame(path, "selected")["bytes"] == 230400
    for index, donor in witness.NEGATIVES:
        changed = bytearray(sample)
        x,y = witness.source.ANCHORS[index]
        struct.pack_into("<3f", changed, 16*(y*width+x), *witness.RGB[donor][index])
        path.write_bytes(changed)
        with pytest.raises(ValueError, match="predeclared source RGB"):
            witness.compare_frame(path, "selected")


def test_fhd_donors_are_independently_lowered_at_the_late_repeated_slot(tmp_path):
    revision = setup.development.git(ROOT, "rev-parse", "HEAD")
    target = witness.shipping_target(revision)
    witness.distribution.stage_sources(ROOT, target, tmp_path)
    roles, slot, selected = witness.fhd_roles(target, tmp_path, tmp_path / "donors")
    assert slot == 28 and set(roles) == {"stock", "wrong-mask"}
    assert all(r.entry_point == "CSMain" and r.target == "cs_6_0" for r in (*roles.values(), selected))
    assert len({r.hlsl_sha256 for r in (*roles.values(), selected)}) == 3


@pytest.mark.skipif(sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true",
                    reason="explicit authenticated Windows source and native linked delivery qualification")
def test_nw45_reduced_source_pair_and_fhd_receiving_windows():
    witness.run_focused((ROOT / "build/pr-focused/evidence/nw45-point-shadow").resolve())
