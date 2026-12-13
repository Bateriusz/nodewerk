"""Portable controls for the selected neutral retained sampling CI evidence."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import struct
import sys
import time
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import retained_sampling_artifact as artifact
import retained_sampling_native as proof
from test_ci_product_plan import plan, legacy_plan, states


def test_retained_sampling_routes_only_the_current_neutral_owner_and_requires_custody(monkeypatch, tmp_path):
    pp = proof.pp
    for path in ("fixtures/nw06/retained-sampled-recipe/neutral.nwgraph", "src/studio/nw_studio_preview_host.cpp",
                 "tools/ci/production_distribution.py", "tools/nw05_schedule.py", "tools/ci/retained_sampling_artifact.py"):
        p = plan([path])
        assert p["retained_sampling_pair"] and p["jobs"][pp.NATIVE_RASTER_BASE], path
        assert not p["targets"] and "debris-village-study" not in p["release_samples"], path
        pp.verdict(p, states(p))
    p = plan(["fixtures/nw06/retained-sampled-recipe/neutral.nwgraph"])
    assert not p["share_common_reader"] and not p["retained_geometry_pair"]
    for key in ("retained_sampling", "retained_sampling_id", "retained_sampling_archive"):
        bad = states(p)
        del bad[pp.NATIVE_RASTER_BASE]["outputs"][key]
        with pytest.raises(ValueError, match="retained_sampling.* payload"):
            pp.verdict(p, bad)
    assert plan(["some-new-core-input"])["retained_sampling_pair"]
    for selector in (plan(["README.md"]), plan(["fixtures/nw06/retained-sampled-recipe/README.md"]),
                     plan(["samples/debris-village-study/retained-facades.nwgraph"]),
                     legacy_plan([], "workflow_dispatch"), plan([], "workflow_dispatch", "film-small")):
        assert not selector.get("retained_sampling_pair")
    for k,v in {"GITHUB_RUN_ID":"123", "GITHUB_RUN_ATTEMPT":"2", "GITHUB_REPOSITORY":"example/nodewerk"}.items():
        monkeypatch.setenv(k,v)
    (tmp_path / "member.json").write_text("{}")
    binding = proof.payload.bind(tmp_path, p, proof.ROLE)
    assert binding["run"] == "123" and binding["attempt"] == "2" and binding["repository"] == "example/nodewerk"
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "3")
    assert proof.payload.bind(tmp_path, p, proof.ROLE) != binding
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "steps.neutral_spatial.outcome == 'success'" in workflow
    assert "steps.retained_sampling_upload.outputs.artifact-digest" in workflow
    assert "retained_sampling_native.py receive build/delivered-retained-sampling" in workflow


def frames():
    width,height = proof.EXTENT
    a = bytearray(struct.pack("<4f", 0,0,0,1) * (width*height))
    b = bytearray(a)
    for x0,y0,_,_ in proof.POSITIVE + proof.NEGATIVE:
        struct.pack_into("<4f", a, 16*(x0+width*y0), 96/255,96/255,96/255,1)
    x,y,_,_ = proof.NEGATIVE[0]
    struct.pack_into("<4f", b, 16*(x+width*y), 96/255,96/255,96/255,1)
    return bytes(a), bytes(b)


def test_retained_sampling_frozen_pixels_reject_wrong_sign_changed_underlay_and_subcode_drift():
    a,b = frames()
    result = proof.compare_neutral(a,b,b)
    assert result["preflight_nearest_address_hits"] == 176 and result["bytes_compared"] == 110592
    assert [row["largest_rgb8_decrease"] for row in result["positive"]] == [96,96]
    for left,right in ((a,a),(b,a)):
        with pytest.raises(ValueError, match="positive box .* did not darken"):
            proof.compare_neutral(left,right,right)
    x,y,_,_ = proof.NEGATIVE[0]
    with pytest.raises(ValueError, match="negative box"):
        changed = bytearray(b)
        struct.pack_into("<f", changed, 16*(x+y*proof.EXTENT[0]), 64/255)
        proof.compare_neutral(a,changed,changed)
    for value, channel, message in ((.5, 3, "nonopaque"), (float("nan"), 0, "nonfinite")):
        changed = bytearray(b)
        struct.pack_into("<f", changed, channel*4, value)
        with pytest.raises(ValueError, match=message):
            proof.compare_neutral(a,changed,changed)
    with pytest.raises(ValueError, match="capture length"):
        proof.compare_neutral(a,b[:32],b[:32])
    changed = bytearray(b)
    struct.pack_into("<f", changed, 0, 1.e-9)
    with pytest.raises(ValueError, match="hot and cold bytes differ"):
        proof.compare_neutral(a,b,changed)


def test_retained_sampling_archive_rejects_foreign_id_wrong_zip_and_nonordinary_members(tmp_path):
    identity = {"attempt":"2", "run":"123", "plan":"b"*64}
    payload = "a"*64
    name = f"neutral-retained-sampling-2-{'b'*64}-{payload}"
    raw = BytesIO()
    with ZipFile(raw, "w") as z:
        z.writestr("nested/proof.json", "{}")
    data = raw.getvalue()
    archive_sha = sha256(data).hexdigest()
    row = {"name":name, "id":42, "digest":"sha256:"+archive_sha,
           "workflow_run":{"id":123}, "size_in_bytes":len(data), "expired":False}
    assert artifact.validate_metadata(row, "42", identity, payload, archive_sha) == len(data)
    for key,value in (("name",name.replace("-2-","-1-")), ("expired",True), ("workflow_run",{"id":124}), ("id",43), ("digest","sha256:"+"c"*64)):
        bad = {**row,key:value}
        with pytest.raises(ValueError, match="stale, foreign"):
            artifact.validate_metadata(bad, "42", identity, payload, archive_sha)
    deadline = proof.guard.Deadline(time.monotonic()+10, "portable ZIP custody")
    path = tmp_path / "artifact.zip"
    with pytest.raises(ValueError, match="service archive SHA-256"):
        artifact.verified_zip(BytesIO(data), path, "c"*64, len(data), deadline)
    path.unlink()
    artifact.verified_zip(BytesIO(data), path, archive_sha, len(data), deadline)
    artifact.extract(path, tmp_path / "accepted", deadline)
    assert (tmp_path / "accepted/nested/proof.json").read_bytes() == b"{}"
    with ZipFile(path, "w") as z:
        z.writestr("../foreign.json", "{}")
    with pytest.raises(ValueError, match="nonordinary or duplicate"):
        artifact.extract(path, tmp_path / "rejected", deadline)
    assert not (tmp_path / "foreign.json").exists()


def test_retained_sampling_checks_actual_repeated_slots_against_one_fresh_program(tmp_path, monkeypatch):
    shader = SimpleNamespace(hlsl="frozen source", hlsl_sha256="a"*64, entry_point="RetainedImageWorkCS",
                             target="cs_6_0", family=proof.control.abi.V4_INIT, thread_group=(64,1,1))
    def package(blob):
        actual = proof.nwp.ShaderRecord(828, shader.entry_point, shader.target, blob, 3, shader.family, *shader.thread_group)
        expected = SimpleNamespace(shader_id=828, root_signature_id=3, generated=shader)
        return SimpleNamespace(shaders=(actual,)), [expected]
    before = b"independent exact expected program"
    seen = []
    def prepare(generated, blob, token):
        assert generated is shader and blob == before
        seen.append(token)
        (tmp_path / (token + ".dxil")).write_bytes(blob)
        (tmp_path / (token + ".ll")).write_bytes(b"checked Windows IR")
    monkeypatch.setattr(proof, "seen_program", lambda folder, token, *_:
                        ((folder/(token+".dxil")).read_bytes(), "b"*64))
    tools = {name:{"sha256":"d"*64} for name in proof.DXC_COMPONENTS}
    deadline = proof.guard.Deadline(time.monotonic()+10, "portable repeated slots")
    models = {"one":package(before),"two":package(before)}
    record = proof.compare_programs(models, tmp_path, tools, deadline, prepare=prepare,
                                    expected_keys=1, expected_slots=2, donor_pairs=())
    assert record["fresh_compiles"] == len(seen) == 1 and record["compared_slots"] == 2
    changed = {**models,"two":package(b"foreign same-entry program")}
    with pytest.raises(ValueError, match="material role bytes differ"):
        proof.compare_programs(changed, tmp_path, tools, deadline, expected_keys=1, expected_slots=2, donor_pairs=())


def test_retained_sampling_receiving_checks_full_init_and_exact_capture(tmp_path):
    adapter = {"adapter_vendor_id":0x1414,"adapter_device_id":0x8c,"adapter_subsystem_id":0,"adapter_luid_low":3,
               "adapter_luid_high":0,"adapter_is_software":True,"driver_version":"10.0.26100.33648","windows_build_number":26100}
    package = {}
    for arm in proof.ARMS:
        source = tmp_path / "packages" / arm
        source.mkdir(parents=True)
        path = source / "material.nwp"
        path.write_text(arm)
        package[arm] = sha256(arm.encode()).hexdigest()
    a,b = proof.ARMS
    before,edited = frames()
    receipt = {"adapter":adapter,"sessions":[],"pixel_controls":proof.compare_neutral(before,edited,edited)}
    def stats(role, renders):
        return {**adapter,"adapter_identity_queried":True,"package_sha256":package[role],"fence_retired":True,
                "frames_rendered":renders,"session_renders":renders,"width":48,"height":48,"post_initialization_allocation_violation":False}
    for name,pixels in (("hot", (before,edited)), ("cold", (edited,))):
        hot = name == "hot"
        path = tmp_path / "sessions" / name
        path.mkdir(parents=True)
        selected = package[a if hot else b]
        ready = {**adapter,"event":"ready","adapter_identity_queried":True,"package_sha256":selected}
        rendered = {"event":"rendered","ok":True,"tick":0,"capture":True,"stats":True,"exit_code":0}
        shutdown = {"event":"shutdown","ok":True,"fence_retired":True,"session_renders":len(pixels)}
        row = {"return_code":0,"package_sha256": selected,"d3d12_debug_layer_requested":True,
               "command":["--software-adapter-only"],"captures":[],"events":[ready,rendered]}
        if hot:
            row["reload"] = {"event":"reload","ok":True,"requires_device_recreation":False,"exit_code":0,
                             "package_sha256":package[b],"reused_resources":3,"executed_init_dispatches":52,"skipped_init_dispatches":0}
            row["events"].extend([row["reload"], rendered])
            (path / "before-edit-stats.json").write_bytes(proof.guard.encoded(stats(a,1)))
        row["events"].append(shutdown)
        (path / "events.json").write_bytes(proof.guard.encoded(row["events"]))
        (path / "stderr.log").touch()
        for file,raw in zip(proof.SESSION_FRAMES[name],pixels,strict=True):
            frame = path / file
            frame.write_bytes(raw)
            observed = proof.native.scan_capture(frame, extent=proof.EXTENT)
            observed["file"] = frame.relative_to(tmp_path).as_posix()
            row["captures"].append({"tick":0,**observed})
        fin = path / "stats.json"
        fin.write_bytes(proof.guard.encoded(stats(b,len(pixels))))
        row["stats_sha256"] = proof.native.digest(fin)
        receipt["sessions"].append(row)
    deadline = proof.guard.Deadline(time.monotonic()+10, "portable WARP transcript")
    proof.verify_sessions(tmp_path,receipt,package,deadline)
    hot = tmp_path / "sessions/hot/events.json"
    wrong = deepcopy(receipt)
    body = wrong["sessions"][0]
    body["reload"].update(executed_init_dispatches=51, skipped_init_dispatches=1)
    hot.write_text(json.dumps(body["events"]))
    with pytest.raises(ValueError, match="partial 52/0"):
        proof.verify_sessions(tmp_path,wrong,package,deadline)
