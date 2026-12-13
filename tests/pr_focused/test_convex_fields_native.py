"""Disposable receiver controls; synthetic arrays are never native evidence."""
from copy import deepcopy
import math
import os
from pathlib import Path
import struct
import sys
import time

import pytest

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"tools/ci/pr_focused")]
import convex_fields_reference as reference
import convex_fields_native as witness


@pytest.mark.skipif(sys.platform!="win32" or os.environ.get("GITHUB_ACTIONS")!="true",
                   reason="requires the explicit exact-source Windows focused runner")
def test_convex_fields_prepared_windows():
    witness.produce()


@pytest.fixture(scope="module")
def oracle():
    return reference.reference()


def synthetic(oracle,case,view,tick):
    raw=bytearray(struct.pack("<4f",0,0,0,1)*math.prod(reference.EXTENT))
    for row in oracle["controls"][case][str(tick)]:
        if view=="color":
            rgb=row["color"]
        elif view=="geometry":
            rgb=(row["distance"],row["object"],reference.dot(row["normal"],row["normal"]))
        elif view=="normal":
            rgb=[.5+.5*x for x in row["normal"]] if row["object"] else (0,0,0)
        else:
            rgb=(0,0,17*row["selected_shadow_blockers"])
        x,y=row["pixel"]
        struct.pack_into("<4f",raw,16*(y*reference.EXTENT[0]+x),*rgb,1)
    return raw


def test_all_declared_views_check_complete_transports_and_independent_anchors(oracle):
    assert reference.FRAME_COUNT==16 and reference.EXTENT==(65,49)
    for _,case,view,ticks in reference.ARMS:
        for tick in ticks:
            checked=reference.compare(bytes(synthetic(oracle,case,view,tick)),case,view,tick,oracle)
            assert checked["anchors"]==len(oracle["controls"][case][str(tick)])
    # A line intersection behind the ray is not a new t=0 boundary.
    assert reference.half_lines(reference.faces((1,1,1)),(2,0,0),(1,0,0),20) is None
    assert reference.half_lines(reference.faces((1,1,1)),(0,0,0),(0,0,1),20)==1


@pytest.mark.parametrize("mutation",("old_shallow","wrong_owner","inside_entry","face_normal","norm_range","missing_shadow","invalid_normal","nonfinite"))
def test_receiving_rejects_claim_specific_donors(oracle,mutation):
    case,view,tick="mixed","geometry",0
    if mutation=="old_shallow": case,view="shallow","color"
    if mutation=="inside_entry": case="inside"
    if mutation=="face_normal": case,view="face","normal"
    if mutation in ("norm_range","missing_shadow","invalid_normal"): view="domain"
    raw=synthetic(oracle,case,view,tick)
    pixel=oracle["controls"][case][str(tick)][0]["pixel"]
    if mutation=="missing_shadow":
        pixel=next(row["pixel"] for row in oracle["controls"][case][str(tick)] if row["selected_shadow_blockers"])
    offset=16*(pixel[1]*reference.EXTENT[0]+pixel[0])
    rgb=list(struct.unpack_from("<4f",raw,offset))
    if mutation=="old_shallow": rgb[:3]=oracle["controls"]["legacy"]["0"][0]["color"]
    elif mutation=="wrong_owner": rgb[1]+=1
    elif mutation=="inside_entry": rgb[0]=.1
    elif mutation=="face_normal": rgb[0]=1
    elif mutation=="norm_range": rgb[0]=2*reference.NORM_SQUARED_ERROR
    elif mutation=="missing_shadow": rgb[2]=0
    elif mutation=="invalid_normal": rgb[2]=256
    else: rgb[0]=math.nan
    struct.pack_into("<4f",raw,offset,*rgb)
    with pytest.raises(ValueError):
        reference.compare(bytes(raw),case,view,tick,oracle)


def test_observation_keeps_ordinary_helpers_and_has_separate_source_identity():
    for case,raw in reference.sources().items():
        original=reference.roles(raw)
        for view in dict.fromkeys(v for _,c,v,_ in reference.ARMS if c==case and v!="color"):
            observed=reference.roles(raw,view)
            assert observed[0].hlsl_sha256!=original[0].hlsl_sha256
            assert observed[1:]==original[1:]
            assert "observedDistance=hit.distance" in observed[0].hlsl
            assert "observationOcclusion=occlusion" in observed[0].hlsl


def test_instrumentation_rejects_changed_or_duplicate_source_anchors():
    source=reference.roles(reference.sources()["mixed"])[0].hlsl
    for stale in (source.replace("    hit=(Hit)0;","    hit=(Hit)1;"),source+"\n    hit=(Hit)0;\n"):
        with pytest.raises(ValueError,match="anchor changed"):
            reference.instrument(stale,"domain")


def test_partial_capture_is_retained_only_after_confirmed_process_retirement(tmp_path):
    stage=tmp_path/"private";stage.mkdir()
    (stage/"first.log").write_text("original failed frame\n")
    (stage/"partial.rgba32f").write_bytes(struct.pack("<4f",1,0,0,1))
    witness.native.save(stage/"receipt.json",dict(frames_submitted=2,frames_captured=1,frames_checked=0))
    out=tmp_path/"stopped";out.mkdir()
    deadline=witness.focused.guard.Deadline(time.monotonic()+5,"synthetic closed-file control")
    witness.retain_stopped(stage,out,dict(status="stopped",reason="original failed frame"),
        [dict(phase="capture",safe_to_release=True)],deadline)
    stopped=witness.focused.read(out/"receipt.json")
    assert stopped["accepted"] is False and stopped["mutable_processes_retired"] is True
    assert stopped["partial_observation"]==dict(frames_submitted=2,frames_captured=1,frames_checked=0)
    assert (out/"partial.rgba32f").read_bytes()==(stage/"partial.rgba32f").read_bytes()
    assert not (out/witness.payload.FILE).exists()
    quarantine=tmp_path/"quarantine";quarantine.mkdir()
    witness.retain_stopped(stage,quarantine,dict(status="stopped",reason="original failed frame"),
        [dict(phase="capture",safe_to_release=False)],deadline)
    assert {p.name for p in quarantine.iterdir()}=={"receipt.json"}
    assert witness.focused.read(quarantine/"receipt.json")["mutable_processes_retired"] is False


@pytest.mark.parametrize("mutation",("linked","file_size","total_size","file_count"))
def test_failure_retention_rejects_unbounded_or_linked_trees(tmp_path,mutation):
    stage=tmp_path/"private";stage.mkdir()
    out=tmp_path/"out";out.mkdir()
    if mutation=="linked":
        other=tmp_path/"other";other.write_bytes(b"not closed")
        (stage/"link").symlink_to(other)
    elif mutation=="file_count":
        for i in range(2049):
            (stage/str(i)).touch()
    else:
        sizes=[64*1024**2+1] if mutation=="file_size" else [64*1024**2]*8+[1]
        for i,size in enumerate(sizes):
            with (stage/str(i)).open("wb") as stream:
                stream.truncate(size)
    deadline=witness.focused.guard.Deadline(time.monotonic()+5,"synthetic bound control")
    with pytest.raises(ValueError):
        witness.copy_closed(stage,out,deadline)
    assert not list(out.iterdir())
