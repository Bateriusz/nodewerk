"""Production NFS1 precision across admission, emitted packages and both readers."""
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess

import pytest

from test_film_scene_scalability import ROOT, emit_graph_text, export, film, nw09_export, nwp, scaled, scenes, wire


@pytest.fixture(scope="module")
def native_reader(tmp_path_factory):
    """Compile the real package decoder once and feed either NFS1 or full NWP."""
    build = tmp_path_factory.mktemp("film-numeric-native")
    compiler = shutil.which("c++") or shutil.which("clang++") or shutil.which("cl")
    assert compiler, "native film numeric proof requires a C++20 compiler"
    exe = build / "film-numeric-reader.exe"
    sources = [str(ROOT / "tests/nw13_film_numeric.cpp"), str(ROOT / "src/package/nwp_format.cpp")]
    if Path(compiler).stem.lower() == "cl":
        command = [compiler, "/nologo", "/std:c++20", f"/I{ROOT / 'src'}", *sources, f"/Fe:{exe}"]
    else:
        command = [compiler, "-std=c++20", "-O2", "-I" + str(ROOT / "src"), *sources, "-o", str(exe)]
    subprocess.run(command, cwd=build, check=True)

    def verify(path, data, valid):
        path.write_bytes(data)
        assert subprocess.run([str(exe), str(path)], check=False).returncode == (0 if valid else 1)

    return verify


def test_scale_preflight_uses_invertibility_of_active_keys_and_parent_chain():
    graph, root = scaled(33)
    scene = json.loads(root.params["scene"][0])
    obj = scene["objects"][0]
    obj["tracks"] = [{"channel":"transform.scale","value_type":"vec3","keys":[
        {"tick":0,"value":[1,1,1]}, {"tick":24000,"value":[1e-40,1,1]}]}]
    root.params["scene"] = [json.dumps(scene)]
    with pytest.raises(ValueError,match=r"instance_0 transform.scale at tick 24000: inverse"):
        film.admit_film(graph, root)

    # Individually invertible scales need not compose into an admissible world
    # transform. Detect this without sampling the playback duration.
    del obj["tracks"]
    obj["transform"]["scale"]=[1e-7,1,1]
    child=scene["objects"][1]
    child["parent"]=obj["id"]
    child["transform"]["scale"]=[1e-7,1,1]
    root.params["scene"] = [json.dumps(scene)]
    with pytest.raises(ValueError,match=r"instance_1 inherited transform.scale bounds"):
        film.admit_film(graph, root)
    child["transform"]["scale"]=[1e-4,1,1]
    root.params["scene"] = [json.dumps(scene)]
    film.admit_film(graph, root)


def test_camera_production_preflight_rejects_quantization_and_between_key_collapse():
    graph, root=scaled(33)
    scene=json.loads(root.params["scene"][0])
    scene["bounds"]={"minimum":[-20000000]*3,"maximum":[20000000]*3}
    shot=scene["cameras"][0]["shots"][0]
    shot.pop("position_track",None);shot.pop("target_track",None)
    shot.update(position=[16777216,0,4],target=[16777217,0,4],up=[0,1,0])
    root.params["scene"]=[json.dumps(scene)]
    with pytest.raises(ValueError,match=rf'{shot["id"]} at tick 0:.*NFS1 float32 basis'):
        film.admit_film(graph,root)
    shot["target"][0]=16777218 # This separation is representable; no global coord cap.
    root.params["scene"]=[json.dumps(scene)]
    film.admit_film(graph,root)

    shot.update(position=[0,0,4],target=[-1,0,4],target_track={
        "channel":"transform.position","value_type":"vec3","keys":[
            {"tick":0,"value":[-1,0,4]}, {"tick":48000,"value":[1,0,4]}]})
    root.params["scene"]=[json.dumps(scene)]
    with pytest.raises(ValueError,match=rf'{shot["id"]} at tick 24000:.*NFS1 float32 basis'):
        film.admit_film(graph,root)

    # A non-cut transition can cross into a singular blended pose even when
    # both source shots are perfect in isolation.
    del shot["target_track"]
    next_shot=scene["cameras"][0]["shots"][1]
    next_shot.pop("position_track",None); next_shot.pop("target_track",None)
    next_shot.update(position=[0,0,4],target=[1,0,4],up=[0,1,0],
                     transition="linear",transition_ticks=4800)
    root.params["scene"]=[json.dumps(scene)]
    midpoint=next_shot["start_tick"]+2400
    with pytest.raises(ValueError,match=rf'{next_shot["id"]} at tick {midpoint}:.*NFS1 float32 basis'):
        film.admit_film(graph,root)


def test_raw_nfs1_numeric_checks_agree_in_python_and_cpp(tmp_path, native_reader):
    graph, root=scaled(33)
    scene=json.loads(root.params["scene"][0])
    scene["objects"][0]["tracks"]=[{"channel":"transform.scale","value_type":"vec3","keys":[
        {"tick":0,"value":[1,1,1]}, {"tick":24000,"value":[.75,1,1]}]}]
    root.params["scene"]=[json.dumps(scene)]
    (_,recipes,bounds,compiled,opt,_),_,_=film.admit_film(graph,root)
    blob=film.packed_scene(compiled,recipes,bounds,opt["rendering"]["epsilon"])
    assert wire.validate(blob)
    header=wire.HEADER.unpack_from(blob)
    invalid=[]
    # Slot 1 is static; slot 0's scale channel points to the first key.
    for offset in (header[7]+wire.OBJECT.size+36,header[11]+4):
        raw=bytearray(blob); struct.pack_into("<f",raw,offset,1e-40); invalid.append(raw)
    # Force the first camera to use authored static controls, then collapse
    # the representable eye and target vectors with otherwise finite values.
    shot=header[20]
    raw=bytearray(blob)
    struct.pack_into("<4I",raw,shot+68,0,0,0,0)
    struct.pack_into("<6f",raw,shot+16,16777216,0,4,16777217,0,4)
    invalid.append(raw)
    raw=bytearray(blob)
    struct.pack_into("<4I",raw,shot+68,0,0,0,0)
    struct.pack_into("<9f",raw,shot+16,0,0,0,3,0,5.196152210235596,.5,0,.8660253882408142)
    invalid.append(raw)
    for target,up in (((2.0**-130,1,0),(0,1e38,0)), ((1e-32,0,1e8),(0,0,1e38))):
        raw=bytearray(blob)
        struct.pack_into("<4I",raw,shot+68,0,0,0,0)
        struct.pack_into("<9f",raw,shot+16,0,0,0,*target,*up)
        invalid.append(raw)
    raw=bytearray(blob); near=struct.unpack_from("<f",raw,shot+60)[0]
    struct.pack_into("<f",raw,shot+64,near); invalid.append(raw)
    assert all(not wire.validate(raw) for raw in invalid)

    for data, valid in [(blob, True), *((row, False) for row in invalid)]:
        native_reader(tmp_path/"scene.nfs", data, valid)


@pytest.mark.parametrize("interpolation", ["linear", "smoothstep"])
def test_large_parallel_camera_rails_do_not_share_rounding_margins_between_axes(interpolation):
    graph, root=scaled(33)
    scene=json.loads(root.params["scene"][0])
    scene["bounds"]={"minimum":[-3000000]*3,"maximum":[3000000]*3}
    shot=scene["cameras"][0]["shots"][0]
    def rail(z):
        return {"channel":"transform.position","value_type":"vec3","keys":[
            {"tick":0,"value":[2000000,0,z]},
            {"tick":48000,"value":[2000000,0,z+1],"interpolation":interpolation}]}
    shot.update(position=[2000000,0,4],target=[2000000,0,2],up=[0,1,0],
                position_track=rail(4),target_track=rail(2))
    root.params["scene"]=[json.dumps(scene)]
    (_,recipes,bounds,compiled,config,_),_,_=film.admit_film(graph,root)
    for tick in (0,1,24000,47999,48000):
        pose=scenes.camera_state(compiled,tick)
        assert pose.position[0] == pose.target[0] == 2000000
        assert pose.position[2]-pose.target[2] == pytest.approx(2)
    assert wire.validate(film.packed_scene(compiled,recipes,bounds,config["rendering"]["epsilon"]))


@pytest.mark.parametrize("translate", [False, True])
def test_composed_affine_uses_the_constant_world_linear_kernel(translate):
    graph,root=scaled(33)
    scene=json.loads(root.params["scene"][0])
    scene["bounds"]={"minimum":[-20000000]*3,"maximum":[20000000]*3}
    parent,child=scene["objects"][:2]
    parent["transform"].update(position=[0,0,0],scale=[1e-7,1e7,1])
    child["transform"].update(position=[0,0,3],scale=[1e7,1e-7,1])
    child["parent"]=parent["id"]
    if translate:
        child["tracks"]=[{"channel":"transform.position","value_type":"vec3","keys":[
            {"tick":0,"value":[0,0,3]}, {"tick":48000,"value":[0,0,3.125]}]}]
    root.params["scene"]=[json.dumps(scene)]
    (_,recipes,bounds,compiled,config,_),_,_=film.admit_film(graph,root)
    world=scenes.world_matrix(compiled,child["id"],0)
    assert world==((1,0,0,0),(0,1,0,0),(0,0,1,3),(0,0,0,1))
    blob=film.packed_scene(compiled,recipes,bounds,config["rendering"]["epsilon"])
    assert wire.validate(blob)
    object_start=wire.HEADER.unpack_from(blob)[7]
    record=wire.OBJECT.unpack_from(blob,object_start+wire.OBJECT.size)
    if translate:
        assert record[13]==2  # actual position track reaches frameAt/localInverse
        for tick,z in ((0,3),(24000,3.0625),(48000,3.125)):
            assert scenes.world_matrix(compiled,child["id"],tick)==(
                (1,0,0,0),(0,1,0,0),(0,0,1,z),(0,0,0,1))
    else:
        assert record[-16:]==(1,0,0,0,0,1,0,0,0,0,1,-3,0,0,0,1)


def test_normalized_float32_camera_requires_cross_product_clearance():
    import math
    from film_wire_numeric import fp32
    graph,root=scaled(33)
    scene=json.loads(root.params["scene"][0])
    shot=scene["cameras"][0]["shots"][0]
    shot.pop("position_track",None);shot.pop("target_track",None)
    target=3.,0.,5.196152210235596
    up=.5,0.,.8660253882408142
    length=math.sqrt(sum(v*v for v in target))
    assert abs(target[2]/length*up[0]-target[0]/length*up[2])>1e-9
    # Arithmetic equivalent to the GPU dot/rsqrt/multiply for this witness.
    norm2=fp32(fp32(target[0]**2)+fp32(target[2]**2))
    inv_length=fp32(1/math.sqrt(norm2))
    direction=tuple(fp32(v*inv_length) for v in target)
    assert fp32(direction[2]*up[0])==fp32(direction[0]*up[2])
    shot.update(position=[0,0,0],target=target,up=up)
    root.params["scene"]=[json.dumps(scene)]
    with pytest.raises(ValueError,match=rf'{shot["id"]} at tick 0:.*NFS1 float32 basis'):
        film.admit_film(graph,root)
    # A real, distinguishable small angle remains legal.
    shot["up"]=.5001,0.,up[2]
    root.params["scene"]=[json.dumps(scene)]
    film.admit_film(graph,root)


@pytest.mark.parametrize("axis",["constant-world-x","same-axis-sliding","shot-transition"])
def test_correlated_camera_channels_use_shared_interpolator(axis):
    graph,root=scaled(33)
    scene=json.loads(root.params["scene"][0])
    scene["bounds"]={"minimum":[-3000000]*3,"maximum":[3000000]*3}
    before,following=scene["cameras"][0]["shots"][:2]
    def configure(shot,z):
        start=shot["start_tick"]
        def track(a,b):
            return {"channel":"transform.position","value_type":"vec3","keys":[
                {"tick":start,"value":a},{"tick":start+48000,"value":b}]}
        if axis=="same-axis-sliding":
            eye,eye_next=[2000000,0,0],[2000001,0,0]
            target,target_next=[2000002,0,0],[2000003,0,0]
        else:
            eye,eye_next=[1000000,0,z],[1000000,0,z+4]
            target,target_next=[1000001,0,z],[1000001,0,z+4]
        shot.update(position=eye,target=target,up=[0,1,0],
                    position_track=track(eye,eye_next),target_track=track(target,target_next))
    configure(before,4)
    if axis=="shot-transition":
        configure(following,10)
        following.update(transition="smoothstep",transition_ticks=4800)
    root.params["scene"]=[json.dumps(scene)]
    (_,recipes,bounds,compiled,opt,_),_,_=film.admit_film(graph,root)
    ticks=[0,1,24000,47999,48000]
    if axis=="shot-transition": ticks += [following["start_tick"]+i for i in (0,1,2400,4799)]
    assert all(scenes.camera_state(compiled,t).forward==(1.,0.,0.) for t in ticks)
    assert wire.validate(film.packed_scene(compiled,recipes,bounds,opt["rendering"]["epsilon"]))


@pytest.mark.parametrize(("target","up"),[
    ((2.0**-130,1,0),(0,1e38,0)),
    ((1e-32,0,1e8),(0,0,1e38)),
])
def test_production_camera_does_not_depend_on_preserving_subnormals(target,up):
    import math
    from film_wire_numeric import FLOAT32_NORMAL_MIN, fp32
    graph,root=scaled(33)
    scene=json.loads(root.params["scene"][0])
    scene["bounds"]={"minimum":[-2e8]*3,"maximum":[2e8]*3}
    shot=scene["cameras"][0]["shots"][0]
    shot.pop("position_track",None);shot.pop("target_track",None)
    shot.update(position=[0,0,0],target=target,up=up)
    forward=fp32(target[0]/math.hypot(*target))
    assert 0<abs(forward)<FLOAT32_NORMAL_MIN and abs(forward*max(up))>1e-9
    root.params["scene"]=[json.dumps(scene)]
    with pytest.raises(ValueError,match=rf'{shot["id"]} at tick 0:.*NFS1 float32 basis'):
        film.admit_film(graph,root)


def _wide_motion(kind,mode,*,middle=False):
    graph,root=scaled(33)
    scene=json.loads(root.params["scene"][0])
    config=json.loads(root.params["production"][0])
    scene["bounds"]={"minimum":[-2.1e38]*3,"maximum":[2.1e38]*3}
    keys=[{"tick":0,"value":[-2e38,0,6]},
          {"tick":48000,"value":[2e38,0,6],"interpolation":mode}]
    if middle:
        keys.insert(1,{"tick":24000,"value":[0,0,6],"interpolation":mode})
    track={"channel":"transform.position","value_type":"vec3","keys":keys}
    if kind=="object":
        scene["objects"][0]["tracks"]=[track]
        name=f'film object {scene["objects"][0]["id"]} transform.position'
    elif kind=="light":
        scene["lights"][0]["position_track"]=track
        name=f'film light {scene["lights"][0]["id"]} position'
    else:
        emitter=config["particles"]["emitter"]
        emitter["origin_track"]={"keys":keys}
        name=f'film emitter {emitter["id"]} origin'
    root.params["scene"]=[json.dumps(scene)]
    root.params["production"]=[json.dumps(config)]
    return graph,root,name


@pytest.mark.parametrize("kind",["object","light","emitter"])
@pytest.mark.parametrize("mode",["linear","smoothstep"])
def test_wide_motion_requires_finite_shader_lerp_not_a_coordinate_cap(kind,mode):
    graph,root,name=_wide_motion(kind,mode)
    with pytest.raises(ValueError,match=rf"{name}\.x ticks 0\.\.48000: binary32 right-left difference"):
        film.admit_film(graph,root)
    # Large finite positions themselves are legal. A step does not run
    # lerp; inserting a midpoint keeps every arithmetic segment finite.
    for interpolation,middle in (("step",False),(mode,True)):
        graph,root,_=_wide_motion(kind,interpolation,middle=middle)
        (_,recipes,bounds,compiled,config,_),_,_=film.admit_film(graph,root)
        payload=film.packed_scene(compiled,recipes,bounds,config["rendering"]["epsilon"])
        assert wire.validate(payload)


def _wide_camera_transition(mode):
    graph,root=scaled(33)
    scene=json.loads(root.params["scene"][0])
    scene["bounds"]={"minimum":[-2.1e38]*3,"maximum":[2.1e38]*3}
    before,following=scene["cameras"][0]["shots"][:2]
    for shot,x in ((before,-2e38),(following,2e38)):
        shot.pop("position_track",None);shot.pop("target_track",None)
        shot.update(position=[x,0,4],target=[x,0,0],up=[0,1,0])
    following.update(transition=mode,transition_ticks=4800 if mode!="cut" else 0)
    root.params["scene"]=[json.dumps(scene)]
    return graph,root,following


def test_camera_blend_certifies_own_lerps_before_correlated_forward():
    for method in ("linear","smoothstep"):
        graph,root,shot=_wide_camera_transition(method)
        with pytest.raises(ValueError,match=rf'{shot["id"]} eye\.x transition at tick {shot["start_tick"]}: binary32 shader lerp'):
            film.admit_film(graph,root)
    graph,root,shot=_wide_camera_transition("cut")
    (_,defs,bounds,scene,opts,_),_,_=film.admit_film(graph,root)
    assert scenes.camera_state(scene,shot["start_tick"]).forward==(0.,0.,-1.)
    assert wire.validate(film.packed_scene(scene,defs,bounds,opts["rendering"]["epsilon"]))


def test_raw_nfs1_finite_lerp_intermediates_agree_across_readers(tmp_path, native_reader):
    from film_wire_numeric import fp32,lerp_overflow

    assert lerp_overflow(fp32(-2e38),fp32(2e38))=="right-left difference"
    assert lerp_overflow(fp32(0),fp32(2e38)) is None
    samples=[]
    for kind in ("object","light","emitter"):
        graph,root,_=_wide_motion(kind,"step")
        (_,defs,bounds,scene,opts,_),_,_=film.admit_film(graph,root)
        raw=film.packed_scene(scene,defs,bounds,opts["rendering"]["epsilon"])
        header=wire.HEADER.unpack_from(raw)
        offset=header[11]
        rows=list(wire.KEY.iter_unpack(raw[offset:offset+wire.KEY.size*header[6]]))
        right=next(i for i,row in enumerate(rows) if row[0]==48000 and row[1]>1e38 and row[4]==1)
        corrupt=bytearray(raw)
        struct.pack_into("<I",corrupt,offset+right*wire.KEY.size+16,0)
        samples.extend(((raw,0),(corrupt,1)))

    graph,root,_=_wide_camera_transition("cut")
    (_,defs,bounds,scene,opts,_),_,_=film.admit_film(graph,root)
    raw=film.packed_scene(scene,defs,bounds,opts["rendering"]["epsilon"])
    corrupt=bytearray(raw)
    struct.pack_into("<2I",corrupt,wire.HEADER.unpack_from(raw)[20]+wire.SHOT.size+8,4800,2)
    samples.extend(((raw,0),(corrupt,1)))
    assert all(wire.validate(data)==(code==0) for data,code in samples)

    for data, code in samples:
        native_reader(tmp_path/"scene.nfs", data, code == 0)


def _tracked_wide_blend(mode, *, stale=False, safe=False):
    graph,root,_=_wide_camera_transition(mode)
    doc=json.loads(root.params["scene"][0])
    old,new=doc["cameras"][0]["shots"][:2]
    # The previous shot's effective pose is read at the new shot's tick.
    # An extreme key earlier in its playback must not poison that overlap.
    x=1e38 if safe else 2e38
    for name in ("position","target"):
        old[name][0]=-x
        new[name][0]=x
        tail=[x if stale else -x,0,old[name][2]]
        keys=[{"tick":0,"value":old[name]},
              {"tick":12000,"value":tail}]
        if stale:keys.insert(1,{"tick":6000,"value":[0,0,old[name][2]]})
        old[f"{name}_track"]={"channel":"transform.position","value_type":"vec3","keys":keys}
    root.params["scene"]=[json.dumps(doc)]
    return graph,root


def test_raw_tracked_blends_validate_effective_overlap_not_unused_key_history():
    for method,safe,stale in (("cut",False,False),("smoothstep",True,False),("smoothstep",False,True)):
        graph,root=_tracked_wide_blend(method,safe=safe,stale=stale)
        (_,defs,bounds,scene,opts,_),_,_=film.admit_film(graph,root)
        data=film.packed_scene(scene,defs,bounds,opts["rendering"]["epsilon"])
        assert wire.validate(data)
    graph,root=_tracked_wide_blend("smoothstep")
    with pytest.raises(ValueError,match=r"eye\.x transition at tick"):
        film.admit_film(graph,root)


@pytest.mark.parametrize("correlated", [False, True])
def test_raw_blend_with_actually_animated_operand_ranges(correlated):
    graph,root=_tracked_wide_blend("smoothstep",safe=True)
    doc=json.loads(root.params["scene"][0])
    old,new=doc["cameras"][0]["shots"][:2]
    transition=new["start_tick"]
    for shot in (old,new):
        side=-1 if shot is old else 1
        for key in ("position","target"):
            z=shot[key][2]
            if correlated:
                points=[(transition,-2e38),(transition+2400,0),(transition+4800,2e38)]
            else:
                points=[(transition,side*1e38),(transition+4800,side*.5e38)]
            shot[f"{key}_track"]={"channel":"transform.position","value_type":"vec3","keys":[
                {"tick":tick,"value":[x,0,z]} for tick,x in points]}
    root.params["scene"]=[json.dumps(doc)]
    (_,defs,bounds,scene,opts,_),_,_=film.admit_film(graph,root)
    assert wire.validate(film.packed_scene(scene,defs,bounds,opts["rendering"]["epsilon"]))


def test_checksummed_nwp_rejects_nonfinite_mixed_tracked_blend_in_both_readers(tmp_path,monkeypatch,native_reader):
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST","1")

    def ordinary_export(mode,*,stale=False):
        graph,root=_tracked_wide_blend(mode,stale=stale)
        target=tmp_path/f"{mode}.nwgraph"
        target.write_text(emit_graph_text(graph),encoding="utf-8")
        package=export.export_graph(target,tmp_path/mode,allow_test_payloads=True,
                    dxc_executable=nw09_export._test_dxc(tmp_path/f"dxc-{mode}")).artifacts[nwp.COMMON_PROFILE_ID]
        return package.package_bytes

    good_cut=ordinary_export("cut")
    good_tracked=ordinary_export("smoothstep",stale=True)
    parsed=nwp.decode_package(good_cut)
    scene=next(p.value for p in parsed.parameters if p.type=="film_scene_v1")
    changed=bytearray(scene)
    shot=wire.HEADER.unpack_from(scene)[20]+wire.SHOT.size
    struct.pack_into("<2I",changed,shot+8,4800,2) # Same valid tracks; turn a cut into a blend.
    bad=_replace_scene(good_cut,scene,changed)
    assert len(bad)==len(good_cut)
    assert not wire.validate(changed)
    with pytest.raises(nwp.PackageValidationError,match="invalid initialization scene table"):
        nwp.decode_package(bad)
    assert nwp.decode_package(good_tracked)

    for data, valid in ((good_cut, True), (good_tracked, True), (bad, False)):
        native_reader(tmp_path/"film.nwp", data, valid)


def _replace_scene(package, scene, changed):
    assert package.count(scene) == 1 and len(scene) == len(changed)
    body = package[:-nwp.CHECKSUM_SIZE].replace(scene, changed, 1)
    return body + hashlib.sha256(body).digest()


@pytest.mark.parametrize("kind", ["track", "static-blend", "tracked-blend"])
def test_complete_readers_reject_interior_camera_basis(tmp_path, monkeypatch, native_reader, kind):
    """The same old shader can accept a cut/step and fail an interpolated camera."""
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST", "1")
    graph, root = scaled(33)
    scene = json.loads(root.params["scene"][0])
    old, new = scene["cameras"][0]["shots"][:2]
    for shot, x, direction in ((old, 0, -1), (new, 8, 1)):
        shot.pop("position_track", None)
        shot.pop("target_track", None)
        shot.update(position=[x,0,4], target=[x+direction,0,4], up=[0,1,0],
                    transition="cut", transition_ticks=0)
        if kind == "tracked-blend":
            # The true sides are the clamped animated controls, not either
            # shot's static fields. Move the complete rail, preserving basis.
            for field in ("position", "target"):
                a = list(shot[field]); b = [a[0]+1, a[1], a[2]]
                shot[field+"_track"] = {"channel":"transform.position","value_type":"vec3","keys":[
                    {"tick":0,"value":a}, {"tick":48000,"value":b}]}
    if kind == "track":
        old["target_track"] = {"channel":"transform.position","value_type":"vec3","keys":[
            {"tick":0,"value":[-1,0,4]}, {"tick":48000,"value":[1,0,4],"interpolation":"step"}]}
    root.params["scene"] = [json.dumps(scene)]
    path = tmp_path / "pose.nwgraph"
    path.write_text(emit_graph_text(graph), encoding="utf-8")
    good = export.export_graph(path, tmp_path/"export", allow_test_payloads=True,
        dxc_executable=nw09_export._test_dxc(tmp_path/"dxc")).artifacts[nwp.COMMON_PROFILE_ID].package_bytes
    parsed = nwp.decode_package(good)
    raw = next(p.value for p in parsed.parameters if p.type == "film_scene_v1")
    native_reader(tmp_path/"good.nwp", good, True)
    changed = bytearray(raw)
    head = wire.HEADER.unpack_from(raw)
    if kind == "track":
        shot = wire.SHOT.unpack_from(raw, head[20])
        first, count = shot[-2:]
        assert count == 2
        struct.pack_into("<I", changed, head[11] + (first+1)*wire.KEY.size + 16, 0)
        old["target_track"]["keys"][1]["interpolation"] = "linear"
        crossing = 24000
    else:
        struct.pack_into("<2I", changed, head[20]+wire.SHOT.size+8, 4800, 2)
        new.update(transition="smoothstep", transition_ticks=4800)
        crossing = new["start_tick"] + 2400
    root.params["scene"] = [json.dumps(scene)]
    with pytest.raises(ValueError, match=rf"tick {crossing}:.*float32 basis"):
        film.admit_film(graph, root)
    bad = _replace_scene(good, raw, changed)
    assert not wire.validate(changed)
    with pytest.raises(nwp.PackageValidationError, match="invalid initialization scene table"):
        nwp.decode_package(bad)
    native_reader(tmp_path/"old-interpolated.nwp", bad, False)


def test_scale_interpolant_cannot_cancel_to_zero(tmp_path, native_reader):
    from film_wire_numeric import fp32
    # Positive 1e-8 is representable, but the decreasing rounded delta is -1.
    alpha=fp32(47999/48000)
    weight=fp32(fp32(alpha*alpha)*fp32(3-fp32(2*alpha)))
    assert fp32(1+fp32(fp32(1e-8)-1)*weight) == 0
    for mode, duration, ok in (("smoothstep",48000,False), ("step",48000,True),
                               ("smoothstep",4,True), ("linear",48000,True)):
        graph, root=scaled(33)
        doc=json.loads(root.params["scene"][0])
        last={"tick":duration,"value":[1e-8,1,1],"interpolation":mode}
        doc["objects"][0]["tracks"]=[{"channel":"transform.scale","value_type":"vec3","keys":[
            {"tick":0,"value":[1,1,1]}, last]}]
        root.params["scene"]=[json.dumps(doc)]
        if not ok:
            with pytest.raises(ValueError, match=r"transform.scale.x.*binary32 interpolation"):
                film.admit_film(graph,root)
            last["interpolation"]="step"
            root.params["scene"]=[json.dumps(doc)]
        (_,defs,bounds,scene,opts,_),_,_=film.admit_film(graph,root)
        data=film.packed_scene(scene,defs,bounds,opts["rendering"]["epsilon"])
        if not ok:
            header=wire.HEADER.unpack_from(data)
            row=wire.OBJECT.unpack_from(data,header[7])
            first,count=row[16:18]
            assert count==2
            data=bytearray(data)
            struct.pack_into("<I",data,header[11]+(first+1)*wire.KEY.size+16,2)
        assert wire.validate(data)==ok
        native_reader(tmp_path/"scale.nfs", data, ok)


def test_wire_camera_basis_for_step_collinearity_endpoint_and_maximum_clock(tmp_path, native_reader):
    # The target never touches the eye. A linear move crosses the up direction,
    # while a step legitimately skips it. The exact final tick is rendered too.
    graph,root=scaled(33)
    doc=json.loads(root.params["scene"][0])
    shot=doc["cameras"][0]["shots"][-1]
    a,end=shot["start_tick"],shot["end_tick"]
    shot.pop("position_track",None)
    shot.update(position=[0,0,4],target=[-1,2,4],up=[0,1,0],transition="cut",transition_ticks=0,
                target_track={"channel":"transform.position","value_type":"vec3","keys":[
                    {"tick":a,"value":[-1,2,4]}, {"tick":a+24,"value":[1,2,4],"interpolation":"step"}]})
    root.params["scene"]=[json.dumps(doc)]
    (_,defs,bounds,scene,opt,_),_,_=film.admit_film(graph,root)
    raw=film.packed_scene(scene,defs,bounds,opt["rendering"]["epsilon"])
    h=wire.HEADER.unpack_from(raw)
    at=h[20]+(h[21]-1)*wire.SHOT.size
    target,count=struct.unpack_from("<II",raw,at+76)
    assert count==2 and end>=a+24
    key=h[11]+(target+1)*wire.KEY.size
    linear=bytearray(raw)
    struct.pack_into("<I",linear,key+16,0)
    final_only=bytearray(raw)
    struct.pack_into("<If",final_only,key,end,0.) # step: up-parallel only on the inclusive final clamp
    full_clock=bytearray(raw)
    struct.pack_into("<I",full_clock,at+4,0xffffffff)
    struct.pack_into("<2I",full_clock,at+76,0,0) # constant valid last pose, no clock expansion
    for data,valid in ((raw,True),(linear,False),(final_only,False),(full_clock,True)):
        assert wire.validate(data) is valid
        native_reader(tmp_path/"basis.nfs",data,valid)


def test_camera_correlated_track_error_covers_interior_ftz(tmp_path, native_reader):
    # All endpoints and the exact relative X (1.25m) are normal. Halfway
    # through the interval the individual outputs (-0.5m,+0.75m) both flush
    # to zero. A per-endpoint FTZ check incorrectly certifies their difference.
    m=2.**-126
    graph,root=scaled(33)
    doc=json.loads(root.params["scene"][0])
    shot=doc["cameras"][0]["shots"][-1]
    a=shot["start_tick"]
    def track(x,y,h):
        return {"channel":"transform.position","value_type":"vec3","keys":[
            {"tick":a,"value":[x*m,h,4]}, {"tick":a+24,"value":[y*m,h,4],"interpolation":"step"}]}
    shot.update(position=[4*m,0,4],target=[5.25*m,1,4],up=[0,1e38,0],transition="cut",transition_ticks=0,
                position_track=track(4,-5,0),target_track=track(5.25,-3.75,1))
    root.params["scene"]=[json.dumps(doc)]
    (_,defs,bounds,scene,opt,_),_,_=film.admit_film(graph,root)
    raw=film.packed_scene(scene,defs,bounds,opt["rendering"]["epsilon"])
    h=wire.HEADER.unpack_from(raw)
    at=h[20]+(h[21]-1)*wire.SHOT.size
    invalid=bytearray(raw)
    eye,ne,target,nt=struct.unpack_from("<4I",raw,at+68)
    assert (ne,nt)==(2,2)
    for first in (eye,target):
        struct.pack_into("<I",invalid,h[11]+(first+1)*wire.KEY.size+16,0)
    for data,valid in ((raw,True),(invalid,False)):
        assert wire.validate(data) is valid
        native_reader(tmp_path/"interior-ftz.nfs",data,valid)
    for label in ("position_track","target_track"):
        shot[label]["keys"][1]["interpolation"]="linear"
    root.params["scene"]=[json.dumps(doc)]
    with pytest.raises(ValueError,match=r"NFS1 float32 basis"):
        film.admit_film(graph,root)


def _affine_profile(kind, safe):
    graph,root=scaled(33)
    doc=json.loads(root.params["scene"][0])
    doc["bounds"]={"minimum":[-3.1e30]*3,"maximum":[3.1e30]*3}
    parent,child,grandchild=doc["objects"][:3]
    for obj in (parent,child,grandchild):obj["transform"]["position"]=[0,0,0]
    def step(channel,a,b):
        return {"channel":"transform."+channel,"value_type":"vec3","keys":[
            {"tick":0,"value":a}, {"tick":24000,"value":b,"interpolation":"step"}]}
    unit=[1,1,1]; small=[1e-10]*3
    if kind=="cached":
        child["parent"]=parent["id"]
        grandchild["parent"]=child["id"]
        for obj in (parent,child,grandchild):obj["transform"]["scale"]=[1e-8,1,1]
        if safe:child["transform"]["scale"]=[1e8,1,1]
    elif kind=="live":
        child["parent"]=parent["id"]
        parent["tracks"]=[step("scale",unit,small)]
        # Safe case: the two most extreme inverse scales are never active
        # together. Rejecting from independent whole-track maxima is wrong.
        child["tracks"]=[step("scale",small if safe else [.9]*3,unit if safe else small)]
    else:
        pos=[3e30,0,0]
        if kind=="axis":
            scale=[1,1e-10,1] if safe else [1e-10,1,1]
            parent["tracks"]=[step("scale",unit,scale),step("position",[0,0,0],pos)]
        else:
            assert kind=="timed"
            parent["tracks"]=[step("scale",unit,[1e-10,1,1]),
                              step("position",pos if safe else [0,0,0],[0,0,0] if safe else pos)]
    root.params["scene"]=[json.dumps(doc)]
    return graph,root


@pytest.mark.parametrize("kind", ["cached","live","axis","timed"])
def test_full_legacy_package_checks_actual_affine_hierarchy(tmp_path,monkeypatch,native_reader,kind):
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST","1")
    graph,root=_affine_profile(kind,True)
    path=tmp_path/"affine.nwgraph";path.write_text(emit_graph_text(graph),encoding="utf-8")
    good=export.export_graph(path,tmp_path/"good",allow_test_payloads=True,
        dxc_executable=nw09_export._test_dxc(tmp_path/"dxc")).artifacts[nwp.COMMON_PROFILE_ID].package_bytes
    model=nwp.decode_package(good)
    old=next(p.value for p in model.parameters if p.type=="film_scene_v1")
    assert wire.validate(old)
    native_reader(tmp_path/"good.nwp",good,True)

    badg,badr=_affine_profile(kind,False)
    with pytest.raises(ValueError,match=r"(inverse|affine)"):
        film.admit_film(badg,badr)

    # Recreate the historical ordinary v1 NFS1 encoding without *either* new
    # author preflight, then restore both before calling any public decoder.
    import film_numeric
    with monkeypatch.context() as legacy:
        legacy.setattr(film_numeric,"validate_scene",lambda *a,**kw:set())
        legacy.setattr(wire,"validate_authored_transforms",lambda *a,**kw:None)
        (_,defs,bounds,scene,opt,_),_,_=film.admit_film(badg,badr)
        badscene=film.packed_scene(scene,defs,bounds,opt["rendering"]["epsilon"])
    assert not wire.validate(badscene)
    native_reader(tmp_path/"old.nfs",badscene,False)
    # Both profiles have the same topology, key counts and packed size.
    # Only the actual serialized controls differ; recompute the full checksum.
    bad=_replace_scene(good,old,badscene)
    with pytest.raises(nwp.PackageValidationError,match="invalid initialization scene table"):
        nwp.decode_package(bad)
    native_reader(tmp_path/"old.nwp",bad,False)


def test_live_transform_ignores_unused_cached_linear_matrix(tmp_path,native_reader):
    graph,root=_affine_profile("axis",True)
    (_,defs,bounds,scene,opt,_),_,_=film.admit_film(graph,root)
    raw=bytearray(film.packed_scene(scene,defs,bounds,opt["rendering"]["epsilon"]))
    first=wire.HEADER.unpack_from(raw)[7]
    assert wire.OBJECT.unpack_from(raw,first)[13]>0
    # frameAt builds this animated object's local inverse from live
    # rotation/position/scale, not the unused legacy matrix slot.
    struct.pack_into("<16f",raw,first+76,*([0.]*16))
    assert wire.validate(raw)
    native_reader(tmp_path/"unused.nfs",raw,True)


def test_inverse_ray_length_does_not_depend_on_accumulating_subnormal_squares(tmp_path,native_reader):
    import math
    from film_wire_numeric import fp32, FLOAT32_NORMAL_MIN
    graph,root=scaled(33)
    (_,defs,bounds,scene,opt,_),_,_=film.admit_film(graph,root)
    base=film.packed_scene(scene,defs,bounds,opt["rendering"]["epsilon"])
    first=wire.HEADER.unpack_from(base)[7]
    inv=fp32(1.3e-19)
    assert inv*inv > FLOAT32_NORMAL_MIN > (inv/math.sqrt(3))**2
    # Uniform inverse and diagonal unit ray: every individual square may
    # disappear in FTZ. A single small axis and two ordinary axes are safe.
    for scale,valid in (((inv,inv,inv),False),((inv,1,1),True)):
        data=bytearray(base)
        for axis,v in enumerate(scale):struct.pack_into("<f",data,first+76+20*axis,v)
        assert wire.validate(data)==valid
        native_reader(tmp_path/"ray.nfs",data,valid)


def test_translated_anisotropic_object_keeps_unaffected_axes(tmp_path,native_reader):
    graph,root=scaled(33)
    doc=json.loads(root.params["scene"][0])
    obj=doc["objects"][0]
    obj["transform"].update(position=[0.,0.,4.],scale=[1e-8,1.,1.])
    obj["tracks"]=[{"channel":"transform.position","value_type":"vec3","keys":[
        {"tick":0,"value":[0.,0.,4.]},{"tick":48000,"value":[0.,0.,5.]}]}]
    root.params["scene"]=[json.dumps(doc)]
    (_,defs,bounds,scene,opt,_),_,_=film.admit_film(graph,root)
    assert scenes.world_matrix(scene,obj["id"],24000)[2][3]==4.5
    raw=film.packed_scene(scene,defs,bounds,opt["rendering"]["epsilon"])
    assert wire.validate(raw)
    native_reader(tmp_path/"translated.nfs",raw,True)


@pytest.mark.parametrize("along,valid",[("x",False),("z",True)])
def test_rotation_respects_dxil_intrinsic_precision_and_axis_support(tmp_path,monkeypatch,native_reader,along,valid):
    graph,root=scaled(33)
    doc=json.loads(root.params["scene"][0])
    doc["bounds"]={"minimum":[-3.1e32]*3,"maximum":[3.1e32]*3}
    obj=doc["objects"][0]; obj["transform"].update(rotation=[0,0,90])
    def step(channel,x,y):
        return {"channel":"transform."+channel,"value_type":"vec3","keys":[
            {"tick":0,"value":x},{"tick":24000,"value":y,"interpolation":"step"}]}
    pos=[0.]*3;pos["xyz".index(along)]=3e32
    obj["tracks"]=[step("position",[0.]*3,pos),step("scale",[1.]*3,[1e-10,1.,1.])]
    root.params["scene"]=[json.dumps(doc)]
    if not valid:
        # A legal +0.0004 cosine error at pi/2 gives an inverse X offset
        # of magnitude 1.2e39. Conversely a pure Z turn leaves Z intact.
        from film_wire_numeric import FLOAT32_MAX
        assert .0004*3e32/1e-10>FLOAT32_MAX
        with pytest.raises(ValueError,match=r"(affine|inverse)"):
            film.admit_film(graph,root)
    # Construct historical rows only. Restore preflight before checking
    # either current reader, as a pre-existing NFS1 scene would be read.
    with monkeypatch.context() as legacy:
        if not valid:legacy.setattr(wire,"validate_authored_transforms",lambda *a,**kw:None)
        (_,defs,bounds,scene,opt,_),_,_=film.admit_film(graph,root)
        raw=film.packed_scene(scene,defs,bounds,opt["rendering"]["epsilon"])
    assert wire.validate(raw)==valid
    native_reader(tmp_path/"rotation.nfs",raw,valid)


@pytest.mark.parametrize("degrees,live,valid",[(17999.,True,True),(-18001.,True,False),(-18001.,False,True)])
def test_dxil_domain_applies_only_to_runtime_rotations(tmp_path,monkeypatch,native_reader,degrees,live,valid):
    graph,root=scaled(33);doc=json.loads(root.params["scene"][0]);obj=doc["objects"][0]
    obj["transform"].update(rotation=[0.,0.,degrees])
    if live:
        obj["tracks"]=[{"channel":"transform.position","value_type":"vec3","keys":[
            {"tick":0,"value":[0.,0.,4.]},{"tick":48000,"value":[0.,0.,5.]}]}]
    root.params["scene"]=[json.dumps(doc)]
    if not valid:
        with pytest.raises(ValueError,match=r"(affine|inverse)"):
            film.admit_film(graph,root)
    with monkeypatch.context() as legacy:
        if not valid:legacy.setattr(wire,"validate_authored_transforms",lambda *a,**kw:None)
        (_,defs,bounds,scene,opt,_),_,_=film.admit_film(graph,root)
        raw=film.packed_scene(scene,defs,bounds,opt["rendering"]["epsilon"])
    assert wire.validate(raw)==valid
    native_reader(tmp_path/"rotation-domain.nfs",raw,valid)


@pytest.mark.parametrize("right,valid",[(17999.998046875,False),(17990.,True)])
def test_rotation_track_uses_realized_inner_key_angle(tmp_path,native_reader,right,valid):
    """The NFS1 angle range is independent of the Studio authoring UI range."""
    from dataclasses import replace
    import math
    from film_wire_numeric import fp32
    graph,root=scaled(33)
    (_,defs,bounds,scene,opt,_),_,_=film.admit_film(graph,root)
    left=-17897.21875
    # trackAt interpolates at an interior key; it does not fetch right
    # directly. The rounded end of the lerp need not equal the control.
    angle=fp32(left+fp32(right-left))
    assert fp32(right*fp32(math.pi/180)) <= 100*math.pi
    assert (fp32(angle*fp32(math.pi/180)) <= 100*math.pi)==valid
    first=next(iter(scene.objects))
    track=scenes.TypedTrack("transform.rotation","vec3",tuple(
        scenes.TrackKey(t,(0.,0.,v),mode) for t,v,mode in
        ((0,left,"linear"),(24000,right,"linear"),(48000,right,"step"))))
    obj=replace(scene.objects[first],tracks={track.channel:track})
    profile=replace(scene,objects={**scene.objects,first:obj})
    raw=film.packed_scene(profile,defs,bounds,opt["rendering"]["epsilon"])
    assert wire.validate(raw)==valid
    native_reader(tmp_path/"rotation-track.nfs",raw,valid)


def test_analytic_surface_screen_package_wire(tmp_path,monkeypatch,native_reader):
    """Compile/export the real schedule and reject malformed scratch/barriers in both readers."""
    from dataclasses import replace
    from test_nw13_analytic_surfaces import documents,graph as pilot_graph
    from film_surface_screen import ENTRIES,scratch_bytes
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST","1")
    docs=documents()
    docs[2]["rendering"].update(width=64,height=36)
    pilot_graph(tmp_path,docs)
    good=export.export_graph(tmp_path/"pilot.nwgraph",tmp_path/"good",allow_test_payloads=True,
        dxc_executable=nw09_export._test_dxc(tmp_path/"dxc")).artifacts[nwp.COMMON_PROFILE_ID].package_bytes
    model=nwp.decode_package(good)
    native_reader(tmp_path/"pilot.nwp",good,True)
    shaders=sorted(model.shaders,key=lambda s:s.shader_id)
    assert [s.entry_point for s in shaders[3:]]==list(ENTRIES)
    dispatches=[op for op in model.frame if op.opcode=="frame.dispatch"]
    assert [op.operands[3].value for op in dispatches]==[2,3,1]+list(range(4,4+len(ENTRIES)))
    from film_scene_table import prepared_layout_from_blob
    scene=next(p.value for p in model.parameters if p.type=="film_scene_v1")
    base,_=prepared_layout_from_blob(scene,False,refit=True,particles=False)
    prepared=next(r for r in model.resources if r.resource_id==7)
    assert prepared.size_bytes==base+scratch_bytes(64,36)

    broken_size=replace(model,resources=[replace(r,size_bytes=r.size_bytes-4) if r.resource_id==7 else r
                                         for r in model.resources])
    first_post=next(i for i,op in enumerate(model.frame) if op.opcode=="frame.dispatch" and op.operands[3].value==4)
    broken_barrier=replace(model,frame=list(model.frame[:first_post-1])+list(model.frame[first_post:]))
    for i,broken in enumerate((broken_size,broken_barrier)):
        assert any(d["code"]=="package_film_prepared_scene" for d in nwp.validate_package_model(broken))
        with monkeypatch.context() as unsafe:
            unsafe.setattr(nwp,"validate_package_model",lambda *a,**kw:[])
            invalid=nwp.encode_package(broken)
        with pytest.raises(nwp.PackageValidationError):
            nwp.decode_package(invalid)
        native_reader(tmp_path/f"broken-{i}.nwp",invalid,False)
