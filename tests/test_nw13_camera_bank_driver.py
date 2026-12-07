"""Proof inputs use the real typed stock camera branch, not sampled hulls."""
from dataclasses import replace
from fractions import Fraction
import json
from math import dist, radians, sqrt, tan
from pathlib import Path
import re
import shutil
import struct
import subprocess
from types import SimpleNamespace

import pytest

import film_camera_bank as bank
import film_camera_bank_driver as driver
import film_wire_numeric as numeric
import nw03_compiler as compiler
import nw13_film as film
from nw13_scene import TrackKey, TypedTrack, camera_state
from offline_shader_pack import validate_dxil_container
from test_nw13_camera_bank_proof import independent_frame


ROOT = Path(__file__).resolve().parents[1]
ORB = ROOT / "fixtures/release-samples/chromatic-transit/orb.nwgraph"


def _graph():
    graph = compiler.load_graph(ORB)
    return graph,next(n for n in graph.nodes.values() if n.operator_id == "nw.shader.film")


def _actual_scene(graph,root):
    (*_,scene,settings,emitter),dispatch,_ = film.admit_film(graph,root)
    assert dispatch.profile == "production-v1" and emitter is None
    return scene,settings,dispatch.extent


def _bank(start,stop,first=359.75,last=361.25,body=()):
    controls = ((start,first),*body,(stop,last))
    return bank.BankTrack(start,stop,tuple(bank.BankKey(t,bank.q24(p)) for t,p in controls))


def _source_proof(scene,tracks,extent,*,visit_budget,**selected_range):
    # These are deliberately mathematical/reference witnesses. Production
    # device tangent bounds are not assumed or looked up from shot metadata.
    tangent_ranges = {i:driver.reference_tangent_bounds(shot.fov_degrees)
                      for i,shot in enumerate(scene.shots)}
    windows = []
    summary = driver.certify_camera_windows(scene,tracks,extent,tangent_ranges=tangent_ranges,
                                           visit_budget=visit_budget,observe_window=windows.append,
                                           **selected_range)
    assert summary.window_count == len(windows)
    assert summary.worst_orientation_error_sq_1080p == max(
        w.bound.orientation_error_sq_1080p for w in windows)
    return SimpleNamespace(windows=windows,visits=summary.visits)


def _assert_cover(receipt,first,last):
    assert receipt.windows[0].start_tick == first
    assert receipt.windows[-1].end_tick_inclusive == last
    assert all(l.end_tick_inclusive+1 == r.start_tick for l,r in zip(receipt.windows,receipt.windows[1:]))
    assert receipt.visits >= len(receipt.windows)


def test_unchanged_ordinary_source_fixture_full_clock_and_inner_clip_interval():
    graph,root = _graph()
    scene,_,extent = _actual_scene(graph,root)
    track = _bank(0,12000,body=((7431,361.),))
    proof = _source_proof(scene,{0:track},extent,visit_budget=50)
    _assert_cover(proof,0,12000)
    assert len(proof.windows) == 5
    assert max(sqrt(w.bound.orientation_error_sq_1080p) for w in proof.windows) < .004
    nested = _source_proof(scene,{0:track},extent,visit_budget=50,
                                            first_tick=601,last_tick=8980)
    _assert_cover(nested,601,8980)
    assert {w.shot_index for w in nested.windows} == {0}
    assert [w.start_tick for w in nested.windows] == [601,7431,7432]


def _camera_keys(*keys):
    return {"channel":"transform.position","value_type":"vec3","keys":[
        {"tick":tick,"value":value,"interpolation":mode} for tick,value,mode in keys]}


def _tracked_graph(transition):
    graph,root = _graph()
    doc = json.loads(root.params["scene"][0])
    common = doc["cameras"][0]["shots"][0]
    prev = dict(common,id="previous",end_tick=4000,up=[0,1,.25],
                position_track=_camera_keys((0,[-1,0,-4],"linear"),(4150,[1,0,-4],"smoothstep"),
                                            (9000,[2,0,-4],"smoothstep")),
                target_track=_camera_keys((0,[-1,0,0],"linear"),(4150,[1,0,0],"smoothstep"),
                                          (9000,[2,0,0],"smoothstep")))
    middle = dict(common,id="incoming",start_tick=4000,end_tick=8000,up=[0,1,0],
                  transition=transition,transition_ticks=600,
                  position_track=_camera_keys((4000,[0,0,-4],"linear"),
                                             (4200,[1,0,-4],"step"),(4200,[1.125,0,-4],"step"),
                                              (4625,[2,0,-4],"linear"),
                                             (7900,[3,0,-4],"smoothstep")),
                  target_track=_camera_keys((4000,[0,0,0],"linear"),
                                           (4200,[1,0,0],"step"),(4200,[1.125,0,0],"step"),
                                            (4625,[2,0,0],"linear"),
                                           (7900,[3,0,0],"smoothstep")))
    last = dict(common,id="cut",start_tick=8000,up=[0,1,.125],target=[.0625,0,0])
    doc["cameras"][0]["shots"] = [prev,middle,last]
    root.params["scene"] = [json.dumps(doc)]
    return graph,root


@pytest.mark.parametrize("transition",["linear","smoothstep"])
def test_stock_selected_transition_step_clamp_correlation_and_terminal(transition):
    graph,root = _tracked_graph(transition)
    scene,settings,extent = _actual_scene(graph,root)
    track = _bank(4000,8000,first=359.75,last=361.25,body=((4200,360.),(4600,360.5)))
    receipt = _source_proof(scene,{1:track},extent,visit_budget=150)
    _assert_cover(receipt,0,12000)
    assert max(sqrt(w.bound.orientation_error_sq_1080p) for w in receipt.windows) < .016
    assert receipt.visits <= 25
    # The first of the duplicate step keys still returns its previous
    # value at the exact boundary; the following tick starts from the
    # last duplicate. The transition and hard cut own different clocks.
    assert camera_state(scene,4200).position[0] < camera_state(scene,4201).position[0]
    assert [camera_state(scene,t).shot_id for t in (3999,4000,4600,7999,8000,12000)] == [
        "previous","incoming","incoming","incoming","cut","cut",
    ]
    assert camera_state(scene,4000).up == scene.shots[1].up
    # Check that actual stock lowering and packing consume these stock
    # transition flags and key data unchanged; bank proof is not wired.
    args,_,_ = film.admit_film(graph,root)
    raw = film.packed_scene(scene,args[1],args[2],settings["rendering"]["epsilon"])
    assert film.scene_table.validate(raw)
    stock = film.emit(graph,root,entry_point="CSMain")
    assert "if(lo && shot.w && t-shot.x<shot.z)" in stock and "bankPreparedUp" not in stock
    for tick in (0,3999,4000,4149,4150,4151,4199,4200,4201,4599,4600,4625,4626,7899,7900,7901,7999,8000,12000):
        window = next(w for w in receipt.windows if w.start_tick <= tick <= w.end_tick_inclusive)
        state = camera_state(scene,tick,action_tick=17)
        if window.shot_index == 1:
            right = next(i for i,k in enumerate(track.keys) if k.tick>=tick)
            a,b = track.keys[max(0,right-1)],track.keys[max(1,right)]
            angle = a.phase + Fraction(bank.shortest_delta(a.phase,b.phase)*(tick-a.tick),b.tick-a.tick)
            packed_phase = track.phase_at(tick)
        else:
            angle,packed_phase = 0,0
        actual = bank.nominal_consumed_bank_axes(state.position,state.target,state.up,packed_phase)
        ideal = independent_frame(state.position,state.target,state.up,angle)
        assert all(dist(a,b) <= err for a,b,err in zip(actual,ideal,window.bound.axis_errors,strict=True))


def test_long_pose_with_rotating_forward_subdivides_and_uses_existing_visit_budget():
    graph,root = _graph()
    doc = json.loads(root.params["scene"][0])
    doc["cameras"][0]["shots"][0].update(position=[0,0,0],
        target_track=_camera_keys((0,[1,0,0],"linear"),(12000,[0,0,1],"linear")))
    root.params["scene"] = [json.dumps(doc)]
    scene,_,extent = _actual_scene(graph,root)
    track = _bank(0,12000,first=0,last=2)
    receipt = _source_proof(scene,{0:track},extent,visit_budget=150)
    _assert_cover(receipt,0,12000)
    assert len(receipt.windows)>3 and receipt.visits>len(receipt.windows)
    with pytest.raises(bank.CameraBankError,match="existing proof visit budget exhausted"):
        _source_proof(scene,{0:track},extent,visit_budget=3)


def test_refuses_unbound_shot_and_reports_first_uncertifiable_typed_tick():
    graph,root = _graph()
    scene,_,extent = _actual_scene(graph,root)
    with pytest.raises(bank.CameraBankError,match="actual stock shot"):
        _source_proof(scene,{0:_bank(1,12000)},extent,visit_budget=100)
    with pytest.raises(bank.CameraBankError,match="outside the clip"):
        _source_proof(scene,{0:_bank(0,12000)},extent,visit_budget=100,
                                      first_tick=1,last_tick=12001)
    # Isolated invalid reader-side controls. These are deliberately not
    # admitted to stock runtime.
    track = TypedTrack("transform.position","vec3",(
        TrackKey(0,(1,0,0)),TrackKey(40,(1,0,0)),TrackKey(44,(-1,0,0)),
    ))
    changed = replace(scene,shots=(replace(scene.shots[0],position=(0,0,0),
                                           target_track=track),))
    with pytest.raises(bank.CameraBankError,match=r"shot 0 tick 42: .*forward normalization"):
        _source_proof(changed,{0:_bank(0,12000)},extent,visit_budget=160,
                                      first_tick=41,last_tick=44)


def test_outward_stock_lens_and_positive_denominator_boundary():
    for fov in (16.031,46.8,53.125,120.234,170.):
        tangent = driver.reference_tangent_bounds(fov)
        aspect = driver._stock_aspect(fov,16/9,.1,90.)
        for degrees in (fov,numeric.fp32(fov)):
            assert tangent[0] < tan(radians(degrees)*.5) < tangent[1]
        assert aspect[0]<=16/9<=numeric.fp32(16/9)<=aspect[1]
    assert driver.reference_tangent_bounds(179.99)[0] > 0
    graph,root = _graph()
    scene,_,extent = _actual_scene(graph,root)
    with pytest.raises(bank.CameraBankError,match="no independently bounded tangent"):
        driver.certify_camera_windows(scene,{0:_bank(0,12000)},extent,
                                      tangent_ranges={},visit_budget=50)


def test_actual_sm60_stock_lens_arithmetic_when_dxc_available(tmp_path):
    graph,root = _graph()
    emitted = film.emit(graph,root,entry_point="CSMain")
    # Compare against the actual stock film expression before compiling a
    # dynamically loaded scalar from that expression.
    match = re.search(r"float2 q=\(uv\*2-1\)\*(tan\(radians\(cam\.lens\.x\)\*0\.5\))",emitted)
    assert match
    dxc = shutil.which("dxc")
    if not dxc:
        return
    shader = tmp_path / "lens.hlsl"
    shader.write_text(
        "Buffer<float4> p:register(t0); RWBuffer<float> o:register(u0);\n"
        "struct Camera {float4 lens;};\n"
        "[numthreads(1,1,1)] void LensProbe() {Camera cam; cam.lens=p[0];"
        f"o[0]={match.group(1)};"+"}",encoding="utf-8",
    )
    out,asm = tmp_path/"lens.dxil",tmp_path/"lens.ll"
    cmd = [dxc,"-WX","-HV","2021","-T","cs_6_0","-E","LensProbe","-Fo",str(out),
           "-Fc",str(asm),str(shader)]
    run = subprocess.run(cmd,capture_output=True,text=True,timeout=30)
    assert run.returncode == 0,run.stdout+run.stderr
    validate_dxil_container(out.read_bytes())
    ir = asm.read_text(encoding="utf-8")
    assert re.search(r'dx\.op\.unary\.f32\(i32 14,',ir)  # Tan, not sin/cos/div.
    match = re.search(r'fmul(?: fast)? float %\d+, 0x([0-9A-Fa-f]{16})',ir)
    assert match
    assert struct.unpack(">d",bytes.fromhex(match.group(1)))[0] == driver._TAN_CONVERTER
