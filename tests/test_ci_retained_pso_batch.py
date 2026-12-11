"""Portable preflight for the bounded NW-42 diagnostic batch."""
from copy import deepcopy
from dataclasses import replace
import hashlib
from pathlib import Path
import sys
import zipfile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/ci"))
import retained_pso_batch as batch


def test_frozen_inventory_and_budget():
    plan = batch.plan()
    ids = [row["id"] for row in plan["cases"]]
    assert ids == ("H02 H03 I01 I02 I03 I04 C01 C02 I05 I06 I07 N01 N02 N03 "
                   "R01 R02 R03 R04 R05 R06 R07 R08 O01 O02 O03 O04 O05 D01 D02 "
                   "D03 D04 D05 S01 S02 S03 S04 S05 S06 S07 S08 H01 E01 E02 E03 E04 X01").split()
    core = [row for row in plan["cases"] if row["priority"] == "core"]
    assert len(core) == 38
    assert sum(row["cap"] for row in core) == 2250
    budget = plan["budget"]
    assert sum(row["cap"] for row in plan["cases"]) == budget["cases"] == 2655
    assert budget["preflight"] + budget["finalization"] + budget["reserve"] + budget["cases"] == 3300
    assert all(row["cap"] > budget["cleanup_per_case_included"] for row in plan["cases"])
    assert set(plan["archives"]) == {"P0", "P1", "K"}
    assert sum(a["size"] for a in plan["archives"].values()) == 42511297
    assert plan["h01"]["status"] == "NOT_AVAILABLE"
    assert plan["red_pair"]["P0_shader"] == 85 and plan["red_pair"]["P1_shader"] == 112
    assert plan["kind"] == "diagnostic-plan-not-qualification"
    batch.validate_plan(plan)


def test_exact_inventory_rejects_mutations():
    for edit in (
        lambda p: p["cases"].pop(),
        lambda p: p["cases"].append(deepcopy(p["cases"][0])),
        lambda p: p["cases"].reverse(),
        lambda p: p["cases"][4].update(alias="I04"),
        lambda p: p["cases"][30].update(backend="HW"),
        lambda p: p["cases"][0].update(cap=91),
        lambda p: p["archives"]["P1"].update(attempt=2),
        lambda p: p["h01"].update(status="PASS"),
    ):
        plan = batch.plan()
        edit(plan)
        with pytest.raises(ValueError, match="frozen R2"):
            batch.validate_plan(plan)


def _archive_fixture(tmp_path):
    archive = tmp_path / "sample.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("test.txt", "diagnostic control")
    data = archive.read_bytes()
    pin = replace(batch.ARCHIVES["P0"], size=len(data), sha256=hashlib.sha256(data).hexdigest())
    metadata = {"id": pin.artifact, "name": pin.name, "size_in_bytes": pin.size,
                "digest": "sha256:" + pin.sha256, "expired": False,
                "workflow_run": {"id": pin.run, "repository_id": 1451966100,
                                 "head_repository_id": 1451966100,
                                 "head_sha": pin.source, "head_branch": "main"}}
    return pin, metadata, archive


def test_archive_identity_accepts_verified_bytes(tmp_path):
    pin, metadata, archive = _archive_fixture(tmp_path)
    result = batch.verify_archive(pin, metadata, archive)
    assert result == {"artifact": pin.artifact, "run": pin.run, "attempt": 1,
                      "source": pin.source, "bytes": pin.size, "sha256": pin.sha256,
                      "status": "archive-identity-verified"}


def test_archive_identity_rejects_foreign_or_stale_metadata(tmp_path):
    pin, metadata, archive = _archive_fixture(tmp_path)
    for edit in (
        lambda m: m.update(id=0),
        lambda m: m.update(expired=True),
        lambda m: m.update(expired=0),
        lambda m: m.update(name=pin.name[:-1] + "2"),
        lambda m: m.update(digest="sha256:" + "0" * 64),
        lambda m: m["workflow_run"].update(id=0),
        lambda m: m["workflow_run"].update(repository_id=0),
        lambda m: m["workflow_run"].update(head_repository_id=0),
        lambda m: m["workflow_run"].update(head_sha=batch.BASELINE),
        lambda m: m["workflow_run"].update(head_branch="other"),
    ):
        wrong = deepcopy(metadata)
        edit(wrong)
        with pytest.raises(ValueError):
            batch.verify_archive(pin, wrong, archive)


def test_archive_identity_rejects_tampered_truncated_or_oversized_bytes(tmp_path):
    pin, metadata, archive = _archive_fixture(tmp_path)
    original = archive.read_bytes()
    for wrong in (bytes([original[0] ^ 1]) + original[1:], original[:-1], original + b"x"):
        archive.write_bytes(wrong)
        with pytest.raises(ValueError):
            batch.verify_archive(pin, metadata, archive)

def test_measured_gate_rejects_missing_or_over_budget_samples():
    samples={name:dict(seconds=2.0,validation_seconds=1.0,dxil_bytes=100,hlsl_bytes=200,ir_bytes=300)
             for name in ("red","neutral")}
    neutral={"seconds":2.0,"gate_elapsed_seconds":5.0,"passed":True}
    accepted=batch.measured_gate(samples,neutral,historical_bytes=1024)
    assert accepted["decision"]=="PROCEED"
    assert accepted["variant_phase_estimated_seconds"]==228
    assert accepted["early_gate_estimated_seconds"]==15
    assert accepted["early_validation_seconds"]==2
    assert accepted["early_other_measured_seconds"]==1
    assert accepted["remaining_hosted_estimated_seconds"]==148
    assert accepted["early_gate_cap_seconds"]==120 and accepted["remaining_hosted_cap_seconds"]==480
    assert batch.measured_gate(samples)["reasons"]==["neutral_warp_missing"]
    assert batch.compile_measurement_gate(samples)["decision"]=="PROCEED"
    for field in ("seconds","validation_seconds","dxil_bytes","ir_bytes"):
        missing=deepcopy(samples);del missing["red"][field]
        with pytest.raises(ValueError):batch.measured_gate(missing,neutral)
    with pytest.raises(ValueError):batch.measured_gate({"red":samples["red"]},neutral)
    changed=deepcopy(samples);changed["red"]["seconds"]=20
    assert "variant_phase_estimate_exceeds_cap" in batch.measured_gate(changed,neutral)["reasons"]
    assert batch.compile_measurement_gate(changed)["decision"]=="STOP"
    # Astra's aggregate-fits / remaining-does-not counterexample.
    thirty=batch.measured_gate(samples,{"seconds":30.0,"gate_elapsed_seconds":35.0,"passed":True})
    assert thirty["early_gate_estimated_seconds"]==45
    assert thirty["remaining_hosted_estimated_seconds"]==540
    assert 45+540<=600 and thirty["decision"]=="STOP"
    assert thirty["reasons"]==["hosted_remaining_estimate_exceeds_cap"]
    assert "hosted_remaining_estimate_exceeds_cap" in batch.measured_gate(samples,{"seconds":50.0,"gate_elapsed_seconds":55.0,"passed":True})["reasons"]
    assert "early_gate_estimate_exceeds_cap" in batch.measured_gate(samples,{"seconds":2.0,"gate_elapsed_seconds":111.0,"passed":True})["reasons"]
    assert "neutral_warp_not_verified" in batch.measured_gate(samples,{**neutral,"passed":False})["reasons"]
    with pytest.raises(ValueError):batch.measured_gate(samples,{"seconds":2.0,"passed":True})
    with pytest.raises(ValueError):batch.measured_gate(samples,{**neutral,"gate_elapsed_seconds":3.0})
    assert "bundle_estimate_exceeds_cap" in batch.measured_gate(samples,neutral,historical_bytes=batch.CI_BUNDLE_BYTES)["reasons"]
    with pytest.raises(ValueError):batch.measured_gate(samples,{"passed":True})
