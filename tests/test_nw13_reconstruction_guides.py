"""Production-source contracts. Run nw17_film_software.py for CPU shader readback."""
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw13_film as film
import nw13_history as history


def motion_scene(*, particles=False, rotated=False, cut=False, articulated=False):
    """A moving parent and camera, and a visible child with its own local pose."""
    graph = compiler.load_graph(ROOT / "fixtures/nw14/hotel_corridor.nwgraph")
    node = compiler._reachable_shader_roots(graph)[0]
    scene = json.loads(node.params["scene"][0])
    settings = json.loads(node.params["production"][0])

    def track(positions):
        return {"channel":"transform.position", "value_type":"vec3", "keys":[
            {"tick":tick, "value":point, "interpolation":"linear"}
            for tick,point in zip((0,800,1200,1600), positions, strict=True)]}

    scene["bounds"] = {"minimum":[-100]*3,"maximum":[100]*3}
    scene["objects"] = [
        {"id":"parent","geometry":"lamp_sphere","material":"wall",
         "transform":{"position":[0,9,0]},
         "tracks":[track([[0,9,0],[-.6,9,0],[-.3,9,0],[0,9,0]])]},
        {"id":"child","geometry":"lamp_sphere","material":"wall","parent":"parent",
         "transform":{"position":[0,-9,0],"scale":[4,4,4]}},
    ]
    if articulated:
        rotation = track([[0,0,0],[0,90,0],[0,45,0],[0,0,0]])
        rotation["channel"] = "transform.rotation"
        scene["objects"][1]["tracks"] = [rotation]
    shot = scene["cameras"][0]["shots"][0]
    shot.update(position=[0,0,6],target=[0,0,0],
        projection={"aspect":4/3,"fov_degrees":60,"near":.1,"far":32},
        position_track=track([[0,0,6],[.4,0,6],[.2,0,6],[0,0,6]]),
        target_track=track([[0,0,0],[1.4 if rotated else .4,0,0],[.2,0,0],[0,0,0]]))
    if cut:
        scene["cuts"] = sorted({*scene["cuts"], 1400})
    settings["rendering"].update(width=64,height=48,samples=1,reflection_bounces=0,shadows=False)
    settings["effects"].pop("bloom",None)
    if particles:
        emitter = settings["particles"]["emitter"]
        emitter.pop("origin_track",None)
        emitter.update(origin=[1.0,0,3],size_start=.15,size_end=.15)
    else:
        settings.pop("particles",None)
    node.params.update(scene=[json.dumps(scene)],production=[json.dumps(settings)])
    graph.settings.update(nw05_output_width="64", nw05_output_height="48")
    return graph,node


def test_reconstruction_jitters_only_opted_in_production_and_tags_transparency():
    graph,root = motion_scene(particles=True)
    normal = film.emit(graph,root,entry_point="FilmSample")
    color = film.emit_reconstruction(graph,root,entry_point="FilmSample")
    guides = film.emit_guides(graph,root)
    assert "nw17Jitter" not in normal
    assert "jitter+nw17Jitter(t)" in color and "TILE_WIDTH))+.5+nw17Jitter(t)" in color
    assert "register(u2)" not in guides and "float2 nw17GuideJitter;" in guides
    assert "frameAt(primary.objectId,previousAction)" in guides and "primary.localHit" in guides
    assert "lerp(tile[slot].x,1.0,maxCoverage[slot])" in guides
    assert "nw17DeviceDepth(tileDepth[slot],cam),guide.yz,guide.x" in guides
    # The unmodified production source is reproducible after emitting both variants.
    assert film.emit(graph,root,entry_point="FilmSample") == normal


def test_reconstruction_has_distinct_vendor_and_authored_history_predecessors():
    graph,node = motion_scene(cut=True)
    (data,dispatch,_) = film.admit_film(graph,node)
    _,_,_,scene,settings,_ = data
    timing,_ = film.film_timing(scene,settings)
    composite = history.emit_composite(history.read_feedback(graph),scene,timing,*dispatch.extent,
                                       packed=True,reconstruction=True)
    guides = film.emit_guides(graph,node)
    assert history.predecessor(1600) == 1200
    assert 1400 in history.reset_ticks(scene,timing)
    assert "cameraAt(nw17PreviousTick)" in guides
    assert "preparedResetBetween(nw17PreviousTick,t)" in guides
    assert "nw17PreviousTick" not in composite
    assert "nw17Jitter((min(presentationTick,DURATION)/STEP_TICKS-1u)*STEP_TICKS)" in composite


def test_reconstruction_rejects_non_production_and_wrong_internal_extent():
    graph = compiler.load_graph(ROOT / "fixtures/nw13/hotel_corridor.inspection.nwgraph")
    root = compiler._reachable_shader_roots(graph)[0]
    with pytest.raises(ValueError,match="production NFS1"):
        film.emit_guides(graph,root)
    graph,root = motion_scene()
    with pytest.raises(ValueError,match="disagree with authored"):
        film.emit_reconstruction(graph,root,entry_point="FilmSample",width=32,height=24)
