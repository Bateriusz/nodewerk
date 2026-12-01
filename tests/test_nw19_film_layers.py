"""Independent normal film controls for display layers and a dark environment."""
from copy import deepcopy
import os
from pathlib import Path
import shutil
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import nw03_compiler
import nw13_film
from nw15.model import World, box, camera


def _controls():
    world=World("Independent title control",1)
    mat=world.material("teal",(.07,.22,.29),specular=0)
    world.add("panel",mat,box(1,.7,.1))
    world.shots.append(camera("still",0,1,(0,0,-6),(0,0,0)))
    geometry,scene=world.documents()
    return geometry,scene,{
        "rendering":{"width":64,"height":36,"work_profile":"production-v1","samples":1,
                     "max_steps":84,"max_distance":12,"shadows":False,"reflection_bounces":0,
                     "epsilon":.002,"miss_radiance":[.01,.01,.01]},
        "effects":{"bloom":{"radius":1,"threshold":.3,"intensity":.1},
                   "tonemap":{"operator":"reinhard","exposure":1.35,"gamma":1.9}}}


def _layer(**updates):
    return {"id":"first","text":"a0","rect":[.12,.23,.60,.69],"color":[1,.18,.09,.8],
            "start_tick":4000,"end_tick":16000,"fade_in_ticks":2000,"fade_out_ticks":2000,**updates}


def _resolve(geometry,scene,settings):
    source=nw13_film.import_graph(geometry,scene,settings,source_name="titles.nwgraph")
    graph,issues=nw03_compiler.parse_graph_text(source,source_name="titles.nwgraph")
    assert graph is not None and not issues
    return graph,graph.nodes["film"]


def _crop(full,rect,width=64):
    a,b,c,d=rect
    return [v for y in range(b,d) for x in range(a,c) for v in full[4*(y*width+x):4*(y*width+x)+4]]


def test_ordinary_title_edits_have_exact_crop_and_presentation_clock_semantics(tmp_path):
    geom,scene,settings=_controls()
    baseline=_resolve(geom,scene,settings)
    bare=nw13_film.FrameOracle(*baseline)
    settings["effects"]["title_layers"]=[_layer()]
    graph,root=_resolve(geom,scene,settings)
    oracle=nw13_film.FrameOracle(graph,root)
    base,base_depth,_=bare.sample(6000)
    on,depth,_=oracle.sample(6000)
    moved={i for i in range(len(base)//4) if base[i*4:i*4+3]!=on[i*4:i*4+3]}
    assert moved and all(8 <= i%64 <= 38 and 8 <= i//64 <= 24 for i in moved)
    assert on[3::4]==base[3::4] and depth==base_depth
    assert oracle.render(3999)==oracle.render(4000)==oracle.render(16000)==bare.render(4000)
    partial=oracle.render(5000)
    assert partial==oracle.render(15000)
    assert partial==pytest.approx([(a+b)/2 for a,b in zip(base,on)],abs=3e-15)
    rect=(8,9,38,25)
    assert oracle.render_crop(6000,rect)==_crop(on,rect)
    settings["effects"]["title_layers"][0].update(text="m9",rect=[.40,.08,.91,.50])
    edited=nw13_film.FrameOracle(*_resolve(geom,scene,settings)).render(6000)
    other={i for i in range(len(base)//4) if base[i*4:i*4+3]!=edited[i*4:i*4+3]}
    assert other!=moved and other and min(i%64 for i in other)>min(i%64 for i in moved)
    _,_,usage=nw13_film.admit_film(graph,root)
    _,_,before=nw13_film.admit_film(*baseline)
    assert usage["work_units"]==before["work_units"]+usage["max_display_work_per_pixel"]
    assert usage["title_layers"]==1
    code=nw13_film.emit(graph,root,entry_point="CSMain")
    assert code.index("color=pow(") < code.index("color=filmTitlePixel(color,pixel.xy,t)")
    with pytest.raises(ValueError,match="display-space title layers"):
        nw13_film.emit_guides(graph,root)
    if dxc:=shutil.which("dxc"):
        shaders,notes=nw03_compiler.lower_to_fused_hlsl(graph)
        assert not notes
        common=tmp_path/"independent-title.dxil"
        nw03_compiler.compile_generated_shader(shaders[0],common,dxc_executable=dxc,allow_unpinned_dxc=os.name!="nt")
        assert common.stat().st_size>100
        optional=nw13_film.compile_inline_ray_payload(graph,tmp_path/"dxr",dxc,allow_unpinned_dxc=os.name!="nt")
        assert optional["bounds_count"]==1


def test_scene_fade_at_end_does_not_change_depth_or_use_camera_world_clock():
    geom,scene,settings=_controls()
    settings["rendering"].update(environment={"sky_radiance":[0,0,0],"ambient_floor":.003})
    base=nw13_film.FrameOracle(*_resolve(geom,scene,settings))
    assert base.renderer._miss((0,1,0))==base.renderer._miss((0,-1,0))
    settings["effects"].update(scene_fade={"start_tick":4000,"end_tick":8000},
                               title_layers=[_layer(start_tick=7000,end_tick=16000,fade_in_ticks=0)])
    graph,root=_resolve(geom,scene,settings)
    enabled=nw13_film.FrameOracle(graph,root)
    exposed,depth,_=base.sample(6000)
    half,new_depth,_=enabled.sample(6000)
    assert exposed[0]>0 and half[0]==exposed[0]*.5
    assert depth==new_depth and enabled.render(4000)==base.render(4000)
    # At the fade's complete black point the independent 2D layer is still
    # visible; after its half-open out boundary the entire image is black.
    assert max(enabled.render(8000)[0::4])>0
    assert not any(enabled.render(16000)[0::4])
    code=nw13_film.emit(graph,root,entry_point="CSMain")
    assert "return MISS_RADIANCE+max(0,ray.y)*float3(0.0,0.0,0.0);" in code
    assert code.index("color*=float(8000u-min(t,8000u))/4000.0") < code.index("color=filmTitlePixel(color,pixel.xy,t)")


@pytest.mark.parametrize("mode",["dlss-quality","dlaa"])
def test_display_fade_alone_fails_closed_before_optional_vendor_resolution(mode):
    import nw17_reconstruction
    geom,scene,settings=_controls()
    settings["rendering"].update(width=1920,height=1080)
    regular_graph,regular_root=_resolve(geom,scene,settings)
    private,spec=nw17_reconstruction.prepare(regular_graph,mode)
    assert spec.mode==mode
    assert "nw17GuideJitter" in nw13_film.emit_guides(private,private.nodes[regular_root.node_id])
    settings["effects"].update(scene_fade={"start_tick":4000,"end_tick":8000})
    graph,root=_resolve(geom,scene,settings)
    native,spec=nw17_reconstruction.prepare(graph,"native")
    assert native is graph and spec is None
    assert "color*=float(8000u-min(t,8000u))/4000.0" in nw13_film.emit(graph,root,entry_point="CSMain")
    for run in (lambda:nw17_reconstruction.prepare(graph,mode),lambda:nw13_film.emit_guides(graph,root),
                lambda:nw13_film.emit_reconstruction(graph,root,entry_point="CSMain")):
        with pytest.raises(ValueError,match="scene_fade"):
            run()


@pytest.mark.parametrize("variant",["bad-color","bad-text","zero-rect","out-of-range","bad-fades","duplicate",
                                   "history","historical","budget","bad-sky","bad-ambient","bad-scene-fade"])
def test_display_layers_reject_ambiguous_or_unbounded_input(variant):
    geom,scene,settings=_controls()
    declaration=_layer()
    if variant in {"bad-color","bad-text","zero-rect","out-of-range","bad-fades"}:
        declaration.update({"bad-color":{"color":[0,1,float("inf"),1]},"bad-text":{"text":"hi\u2028there"},
                            "zero-rect":{"rect":[0,0,1e-8,1]},"out-of-range":{"end_tick":48001},
                            "bad-fades":{"fade_out_ticks":17000}}[variant])
    settings["effects"]["title_layers"]=[declaration]
    if variant=="duplicate":settings["effects"]["title_layers"].append(deepcopy(declaration))
    if variant=="history":settings["effects"]["temporal_feedback"]={"weight":.4,"depth_tolerance":.1}
    if variant=="historical":settings["rendering"]["work_profile"]="verification-v1"
    if variant=="budget":
        bare=deepcopy(settings);bare["effects"].pop("title_layers")
        _,_,use=nw13_film.admit_film(*_resolve(geom,scene,bare))
        settings["rendering"]["resource_budget"]={"max_pixel_iterations":use["work_units"]}
    if variant.startswith("bad-") and variant in {"bad-sky","bad-ambient"}:
        settings["rendering"]["environment"]={"sky_radiance":[0,0,2 if variant=="bad-sky" else 0],
                                             "ambient_floor":False if variant=="bad-ambient" else 0}
    if variant=="bad-scene-fade":settings["effects"]["scene_fade"]={"start_tick":12,"end_tick":12}
    with pytest.raises(ValueError):
        nw13_film.admit_film(*_resolve(geom,scene,settings))
