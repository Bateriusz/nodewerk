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

# Representative source knot controls, not captured frames or a spline remake.
# Farbrausch fr_public@8c8f82c2ae01133370e649bbc05916e7aceecadd,
# genthree/data/candytron_final_064.csl: Viewport 15/33, Spline 34/35 and
# 79/80. Included facts are signed 16.16 words. Keep source-specific values
# in the test, not the proof driver. The neutral FHD lens is not FR's aspect.
_BANK_PASSAGES = (
    ("rotate_josie_fx",3316289,3914912,(0x27200,0x54b00,0x21500),(0xd118,0x299500,0),
     (0xfffcb2ff,0xfff91aff,0xffefb1ff),(0xffff8a00,0,0),
     ((0,(0,0,0)),(0x6200,(0xffffec00,0xfffff600,0x2600)),
      (0xbf00,(0xffffb100,0x3500,0)),(65536,(0,0,0)))),
    ("zusammenbruch2",5410787,5541693,(0xffff5e84,0xffff4ba1,0x5e900),(0x4049,0x35400,0),
     (0xfffe53ff,0xffff7b00,0xfffd25ff),(0xfffe64ff,0xfffefdff,0xfffc04ff),
     ((0,(0xffff2500,0xffff5600,0x5000)),(0x86f6,(0xffff7700,0xffff7500,0xffff6700)),
      (65536,(0,0,0)))),
)


def _source_camera_clip(folder, spec):
    from math import atan2, cos, degrees, sin
    from test_nw13_camera_bank_route import PROJECTED
    name, begin, end, pos, rotation, pos0, pos1, keys = spec
    child = (PROJECTED/"moving-stock.nwgraph").read_text(encoding="utf-8")
    match = re.search(r"^  param scene (.+)$",child,re.M)
    doc = json.loads(json.loads(match[1]))
    shot = doc["cameras"][0]["shots"][0]
    duration = end-begin
    doc["duration_ticks"] = max(duration,2400)
    shot.update(id="camera",start_tick=0,end_tick=duration,up=[0,1,0])
    shot["projection"]["fov_degrees"] = 45.123456  # deliberately not exact binary32
    def fixed(word):
        return (word-(1<<32) if word >= 1<<31 else word)/65536
    eyes,targets,banks = [],[],[]
    for k,delta in keys:
        frac = k/65536
        tick = round(duration*frac)
        # Exact source endpoint translations; the interior uses an explicitly
        # reduced linear rail. The rotation values are original spline knots.
        eye = [fixed(p)+(1-frac)*fixed(a)+frac*fixed(b) for p,a,b in zip(pos,pos0,pos1,strict=True)]
        x,y,z = [fixed(r)+fixed(d) for r,d in zip(rotation,delta,strict=True)]
        sx,sy,sz,cx,cy,cz = sin(x),sin(y),sin(z),cos(x),cos(y),cos(z)
        # genthree/_types.cpp::InitEulerPI2 rows k (forward) and j (up),
        # as selected by genfx.cpp::RH_BeginViewport in rotate mode.
        forward = (sx*sz+cx*sy*cz,-sx*cz+cx*sy*sz,cx*cy)
        source_up = (-cx*sz+sx*sy*cz,cx*cz+sx*sy*sz,sx*cy)
        h = sqrt(forward[0]**2+forward[2]**2)
        right = (-forward[2]/h,0,forward[0]/h)
        up = (-forward[0]*forward[1]/h,h,-forward[2]*forward[1]/h)
        banks.append({"tick":tick,"degrees":degrees(atan2(sum(a*b for a,b in zip(right,source_up)),
                                                          sum(a*b for a,b in zip(up,source_up))))})
        eyes.append((tick,eye,"linear"))
        # The source defines an Euler direction, not a 1-unit focus depth.
        # A longer collinear target avoids needless binary32 eye/target
        # cancellation; it changes neither knot orientation nor the error gate.
        targets.append((tick,[p+8*f for p,f in zip(eye,forward,strict=True)],"linear"))
    for _, point, _ in eyes + targets:
        for axis, value in enumerate(point):
            for k, op in (("minimum", min), ("maximum", max)):
                doc["bounds"][k][axis] = op(doc["bounds"][k][axis], value)
    shot.update(position_track=_camera_keys(*eyes),target_track=_camera_keys(*targets))
    def graph(scene):
        return child[:match.start(1)] + json.dumps(json.dumps(scene)) + child[match.end(1):]
    (folder/(name+".nwgraph")).write_text(graph(doc),encoding="utf-8")
    doc["version"]=2
    shot["bank_track"]={"keys":banks}
    return json.dumps(doc)


def _two_passage_parent(tmp_path):
    from hashlib import sha256
    import nw13_audio
    from test_nw13_camera_bank_route import PROJECTED
    # The gaps preserve both original cue positions on the single 48 kHz
    # presentation clock. Farbrausch's 132 BPM gives 20045 whole source
    # samples/beat at 44.1 kHz, mapped to the first included output tick.
    from math import ceil
    assert [ceil(Fraction(b)*20045*160/147) for b in (152,Fraction(2871,16),248,254)] == [
        _BANK_PASSAGES[0][1],_BANK_PASSAGES[0][2],_BANK_PASSAGES[1][1],_BANK_PASSAGES[1][2]]
    declarations = [_source_camera_clip(tmp_path,s) for s in _BANK_PASSAGES]
    filler = (PROJECTED/"moving-stock.nwgraph").read_text(encoding="utf-8")
    match = re.search(r"^  param scene (.+)$",filler,re.M)
    d = json.loads(json.loads(match[1]))
    d["duration_ticks"] = d["cameras"][0]["shots"][0]["end_tick"] = _BANK_PASSAGES[0][1]
    (tmp_path/"gap.nwgraph").write_text(filler[:match.start(1)]+json.dumps(json.dumps(d))+
                                         filler[match.end(1):],encoding="utf-8")
    a,b = _BANK_PASSAGES
    # Replay an inner nonzero-offset window after the second cut.
    schedule = [("gap",0,a[1]),(a[0],0,a[2]-a[1]),("gap",0,b[1]-a[2]),
                (b[0],0,b[2]-b[1]),(a[0],73,513)]
    song = json.loads((PROJECTED/"step.song.json").read_text())
    song["duration_ticks"] = sum(duration for _,_,duration in schedule)
    (tmp_path/"step.song.json").write_text(json.dumps(song),encoding="utf-8")
    digest = sha256(nw13_audio.compile_to_nwas(song)).hexdigest()
    template = (PROJECTED/"projected-material.nwgraph").read_text()
    prefix, end = template.split("node cue0 ",1)[0],template[template.index("node titles "):]
    end = re.sub(r'param sha256 "[0-9a-f]+"',f'param sha256 "{digest}"',end).replace("cue5.out","cue4.out")
    rows = [prefix]
    for i,(name,offset,duration) in enumerate(schedule):
        rows.append(f'node c{i} nw.film.clip@1.0.0 frequency=initialization residency=logical\n'
                    f'  param production "{name}.nwgraph"\n  param label "cue {i}"\n'
                    f'  param local_start {offset}\n  param duration {duration}\n'
                    f'  input previous {("c"+str(i-1)) if i else "clips"}.out\n')
    path=tmp_path/"neutral.nwgraph"
    path.write_text("".join(rows)+end.replace("cue4.out","c4.out"),encoding="utf-8")
    return path, declarations


def test_prepared_bank_windows_bind_two_source_passages_cuts_offset_and_reentry(tmp_path, monkeypatch):
    import film_camera_bank_source as source
    import film_camera_bank_wire as wire
    from test_nw13_camera_bank_route import lower
    path, declarations = _two_passage_parent(tmp_path)
    parent, film_source, ordinary = lower(path)
    params = ordinary[1]
    import film_camera_bank_tangent as tangent
    packed_fovs = []
    original = tangent.certify_bank_tangent

    def checked(fov, aspect):
        packed_fovs.append(fov)
        return original(fov, aspect)

    monkeypatch.setattr(tangent, "certify_bank_tangent", checked)
    monkeypatch.setattr(driver, "reference_tangent_bounds", lambda *_: pytest.fail("not a stock Tan proof"))
    samples = {}
    for i, index in ((1,0),(3,1),(4,0)):
        raw = declarations[index]
        # Independent actual lowerer's core (no invented blob strides); bank
        # track for the single source shot is constructed from authored keys.
        clip=film_source.clips[i]
        core, = (p.value for p in params if p.parameter_id==16+i and p.type=="film_scene_v1")
        tail = wire.encode_tail(core,{0:source.read(raw).banks[0].track})
        clock=(clip.start,clip.end,clip.local_start)
        observed=driver.BankCueObservation(clip.sources["graph"],clock,(1920,1080),16+i,
                    core[:4]+struct.pack("<I",wire.BANK_VERSION)+core[8:]+tail)
        windows=[]
        receipt=driver.certify_linked_bank_windows(parent,i,raw,observed,observe_window=windows.append)
        assert receipt.window_count == len(windows) and receipt.worst_orientation_error_sq_1080p <= Fraction(2,25)**2
        _assert_cover(SimpleNamespace(windows=windows,visits=receipt.visits),
                      clip.local_start,clip.local_start+clip.end-clip.start-1)
        samples[i]=observed
    assert packed_fovs == [numeric.fp32(45.123456)]*3
    assert samples[1].scene_bytes == samples[4].scene_bytes
    assert samples[1].child_sha256 == samples[4].child_sha256
    assert samples[1].clock == (3316289,3914912,0)
    assert samples[3].clock == (5410787,5541693,0)
    assert samples[4].clock == (5541693,5542206,73)
    with pytest.raises(bank.CameraBankError,match="wrong selected presentation/local clock"):
        driver.certify_linked_bank_windows(parent,4,declarations[0],samples[1])
    wrong_core = bytearray(samples[1].scene_bytes)
    _, shot_table, _ = wire._core(memoryview(wrong_core), wire.BANK_VERSION)
    struct.pack_into("<f", wrong_core, shot_table+13*4, 46.)  # same layout, valid different lens
    for change, reason in (({"extent":(3840,2160)},"raster"),
                           ({"scene_bytes":bytes(wrong_core)},"core or canonical"),
                           ({"child_sha256":samples[3].child_sha256},"source graph"),
                           ({"scene_resource":samples[3].scene_resource},"scene binding"),
                           ({"scene_bytes":samples[3].scene_bytes},"core or canonical"),
                           ({"scene_bytes":samples[1].scene_bytes[:-1]+bytes([samples[1].scene_bytes[-1]^1])},
                            "core or canonical")):
        with pytest.raises(bank.CameraBankError,match=reason):
            driver.certify_linked_bank_windows(parent,1,declarations[0],replace(samples[1],**change))
    stale=json.loads(declarations[0])
    stale["cameras"][0]["shots"][0]["projection"]["fov_degrees"] += .25
    with pytest.raises(bank.CameraBankError,match="declaration does not match"):
        driver.certify_linked_bank_windows(parent,1,json.dumps(stale),samples[1])
    # Original immutable v1 lowering did not change; the stock path still
    # refuses these v7 tables. No scheduled Bank shader/native proof here.
    import film_scene_table
    assert all(not film_scene_table.validate(o.scene_bytes) for o in samples.values())
    assert lower(path)[2] == ordinary
