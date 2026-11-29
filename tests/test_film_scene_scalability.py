"""Exercise the ordinary production film, not a mask demo or alternative renderer."""
import copy
import json
import struct
from pathlib import Path
import pytest
from test_nw14_native import source,film,ROOT,nwp,export,nw09_export
import film_scene_table as wire
from nw08_editor import emit_graph_text
import nw13_geometry as geometry
import nw13_scene as scenes


def scaled(count,size=(96,64),dense_keys=False):
    _,graph,root=source()
    scene=json.loads(root.params["scene"][0]); settings=json.loads(root.params["production"][0])
    scene["bounds"]={"minimum":[-100000,-100000,-100000],"maximum":[100000,100000,100000]}
    originals=[o for o in scene["objects"] if o["id"]=="character_head"]
    # More than 32 relevant in the same shot, followed by distant partitions.
    # Last stable ID is nearest on the centre line; IDs 63 and 64 coincide.
    objects=[]
    for i in range(count):
        x=0 if i<65 or i==count-1 else (i%32)*200
        y=0 if i<65 or i==count-1 else (i//32)*200
        z=-(i*.02) if i<65 else -10
        if i in (63,64): z=-1.26
        if i==count-1: z=3
        objects.append({"id":f"instance_{i}","geometry":"character_head" if i%2 else "lamp_sphere",
                        "material":"wall","transform":{"position":[x,y,z]}})
    if dense_keys:
        objects[-1]["tracks"]=[{"channel":"transform.position","value_type":"vec3",
            "keys":[{"tick":t,"value":[0,0,3+t*0.0001],"interpolation":"linear"} for t in range(4097)]}]
    scene["objects"]=objects
    for i in range(12):
        scene["lights"].append(dict(scene["lights"][0],id=f"extra{i}"))
    settings["rendering"].update(width=size[0],height=size[1],max_steps=160,max_distance=160,
                                 samples=2,reflection_bounces=2,shadows=False)
    settings["effects"]["bloom"]["radius"]=3
    graph.settings.update(nw05_output_width=str(size[0]),nw05_output_height=str(size[1]))
    root.params["scene"]=[json.dumps(scene)];root.params["production"]=[json.dumps(settings)]
    return graph,root


def branches(blob,origin,ray):
    header=wire.HEADER.unpack_from(blob)
    index=0; result=[]
    while index<header[5]:
        row=wire.BRANCH.unpack_from(blob,header[10]+index*wire.BRANCH.size)
        if geometry.ray_interval(geometry.AABB(row[:3],row[4:7]),origin,ray,0,160) is None:
            index=row[3];continue
        if row[7]!=wire.NONE: result.append(row[7])
        index+=1
    return result


@pytest.mark.parametrize("count",[33,65,1024])
def test_stackless_scene_against_linear_swept_bounds(count):
    graph,root=scaled(count,dense_keys=count==1024)
    (_,recipes,bounds,scene,settings,_),_,model=film.admit_film(graph,root)
    blob=film.packed_scene(scene,recipes,bounds,settings["rendering"]["epsilon"])
    assert wire.validate(blob) and len(blob)==model["scene_table_bytes"]
    assert model["work_units"]<=model["work_limit"]
    all_bounds=list(film._swept_candidate_bounds(scene,bounds,settings["rendering"]["epsilon"]))
    for origin in ((0,0,6),(200,600,6)):
        direction=(0,0,-1)
        expected=[i for i,(lo,hi) in enumerate(all_bounds) if geometry.ray_interval(geometry.AABB(lo,hi),origin,direction,0,160)]
        assert sorted(branches(blob,origin,direction))==expected
    assert count-1 in branches(blob,(0,0,6),(0,0,-1)) and len(branches(blob,(0,0,6),(0,0,-1)))>=33
    assert "sharedObjects[OBJECT_COUNT]" not in film.emit(graph,root,entry_point="Main")
    if count==1024:
        assert wire.HEADER.unpack_from(blob)[6]>=4097
        assert scenes.object_world_position(scene,"instance_1023",950.5)==pytest.approx((0,0,3.09505))
        oracle=film.FrameOracle(graph,root)
        hit=oracle.renderer.trace((0,0,6),(0,0,-1))
        assert hit and hit.object_id=="instance_1023"


def test_real_export_above_full_hd_with_history_and_checked_resource_failures(tmp_path,monkeypatch):
    graph,root=scaled(65,(2560,1440))
    path=tmp_path/"scene.nwgraph";path.write_text(emit_graph_text(graph))
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST","1")
    result=export.export_graph(path,tmp_path/"export",allow_test_payloads=True,
        dxc_executable=nw09_export._test_dxc(tmp_path/"dxc"),
        settings=export.ExportSettings(memory_budget=512*1024**2,byte_ceiling=None))
    artifact=result.artifacts[nwp.COMMON_PROFILE_ID]
    package=nwp.decode_package(artifact.package_bytes)
    blob=next(p.value for p in package.parameters if p.type=="film_scene_v1")
    assert wire.validate(blob) and wire.HEADER.unpack_from(blob)[2]==65
    assert package.history[0].state_bytes==2560*1440*16
    assert any(i.opcode=="frame.dispatch" and tuple(a.value for a in i.operands[:3])==(320,180,1) for i in package.frame)
    assert artifact.manifest["film_workload"]["historical_whole_frame_units"]>225_000_000_000
    for name in ("max_surface_bytes","max_pixel_iterations","max_scene_bytes","max_dispatch_samples"):
        options=json.loads(root.params["production"][0]);options["rendering"]["resource_budget"]={name:1}
        root.params["production"]=[json.dumps(options)]
        with pytest.raises(ValueError,match="requires.*available"):film.admit_film(graph,root)
    damaged=bytearray(blob);struct.pack_into("<I",damaged,48,0)
    assert not wire.validate(damaged)
