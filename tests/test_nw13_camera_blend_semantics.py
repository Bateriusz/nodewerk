"""The production shader normalizes the effective camera, not either blend operand."""
import json
import struct

import pytest

from test_film_scene_scalability import emit_graph_text, export, film, nw09_export, nwp, scaled, scenes, wire
from test_nw13_film_numeric import _replace_scene, native_reader


def _track(start, first, last):
    return {"channel":"transform.position","value_type":"vec3","keys":[
        {"tick":start,"value":first}, {"tick":start+1,"value":last,"interpolation":"step"}]}


def _camera_graph(kind):
    graph,root=scaled(33)
    scene=json.loads(root.params["scene"][0])
    before,following=scene["cameras"][0]["shots"][:2]
    start=following["start_tick"]
    for shot in (before,following):
        shot.pop("position_track",None)
        shot.pop("target_track",None)
    x=2**24 if kind=="rounding" else (-2e38 if kind=="delta" else 0)
    eye=[x,0,4]
    target=[x+2,0,4] if kind=="rounding" else ([x,0,2] if kind=="delta" else [1,0,4])
    for shot in (before,following):
        shot.update(position=eye,target=target,up=[0,1,0],transition="cut",transition_ticks=0)
    if kind=="delta":
        scene["bounds"]={"minimum":[-3e38,-1000,-1000],"maximum":[3e38,1000,1000]}
        following["position_track"]=_track(start,[2e38,0,4],eye)
        following["target_track"]=_track(start,[2e38,0,2],target)
    else:
        scene["bounds"]={"minimum":[-3e19,-1000,-1000],"maximum":[3e19,1000,1000]}
        following.update(transition="linear",transition_ticks=10)
        first=[x+1,0,4] if kind=="rounding" else [2e19,0,4]
        following["target_track"]=_track(start,first,target)
    root.params["scene"]=[json.dumps(scene)]
    return graph,root,scene,following


def _export(tmp_path, monkeypatch, graph):
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST","1")
    path=tmp_path/"camera.nwgraph"
    path.write_text(emit_graph_text(graph),encoding="utf-8")
    result=export.export_graph(path,tmp_path/"out",allow_test_payloads=True,
        dxc_executable=nw09_export._test_dxc(tmp_path/"dxc"))
    full=result.artifacts[nwp.COMMON_PROFILE_ID].package_bytes
    raw=next(p.value for p in nwp.decode_package(full).parameters if p.type=="film_scene_v1")
    return full,raw


@pytest.mark.parametrize("kind",["rounding","wide-unselected"])
def test_blend_validates_selected_basis_but_not_unselected_gpu_basis(tmp_path, monkeypatch, native_reader, kind):
    graph,root,scene,shot=_camera_graph(kind)
    start=shot["start_tick"]
    (_,_,_,compiled,_,_),_,_=film.admit_film(graph,root)
    for t in (start-1,*range(start,start+11)):
        assert scenes.camera_state(compiled,t).forward==(1.,0.,0.)
    full,raw=_export(tmp_path,monkeypatch,graph)
    assert wire.validate(raw)
    native_reader(tmp_path/"blend.nwp",full,True)

    # A cut actually selects the incoming camera at tick zero: the previously
    # ignored squared length overflow or binary32 coincidence then matters.
    changed=bytearray(raw)
    off=wire.HEADER.unpack_from(raw)[20]+wire.SHOT.size
    struct.pack_into("<2I",changed,off+8,0,0)
    assert not wire.validate(changed)
    bad=_replace_scene(full,raw,changed)
    with pytest.raises(nwp.PackageValidationError,match="invalid initialization scene table"):
        nwp.decode_package(bad)
    native_reader(tmp_path/"cut.nwp",bad,False)

    # 2^24+1 and 2^24 produce the same packed incoming key. Nevertheless,
    # true coincidence of the *source* poses must still fail the CPU oracle.
    if kind=="rounding":
        shot["target_track"]["keys"][0]["value"]=shot["position"]
        root.params["scene"]=[json.dumps(scene)]
        with pytest.raises(ValueError,match=rf"tick {start}:.*CPU reference basis"):
            film.admit_film(graph,root)


def test_zero_weight_does_not_skip_shader_lerp_operand_checks(tmp_path,monkeypatch,native_reader):
    graph,root,scene,shot=_camera_graph("delta")
    full,raw=_export(tmp_path,monkeypatch,graph)
    native_reader(tmp_path/"safe-cut.nwp",full,True)
    start=shot["start_tick"]
    shot.update(transition="linear",transition_ticks=10)
    root.params["scene"]=[json.dumps(scene)]
    with pytest.raises(ValueError,match=rf"eye.x transition at tick {start}: binary32 shader lerp"):
        film.admit_film(graph,root)
    changed=bytearray(raw)
    off=wire.HEADER.unpack_from(raw)[20]+wire.SHOT.size
    struct.pack_into("<2I",changed,off+8,10,1)
    assert not wire.validate(changed)
    bad=_replace_scene(full,raw,changed)
    with pytest.raises(nwp.PackageValidationError,match="invalid initialization scene table"):
        nwp.decode_package(bad)
    native_reader(tmp_path/"overflowing-zero-blend.nwp",bad,False)
