"""Ordinary current-main stock controls; never stub parsing or admission."""
import json
import math
from pathlib import Path
import shutil
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))


def test_real_moving_parent_stock_and_v1_negative(tmp_path):
    import nw03_compiler as compiler
    import nw08_editor as studio
    import nw13_film as film
    import film_projected_surface as ps
    import film_projected_surface_hlsl as hlsl

    path=tmp_path/"tread.nwgraph"
    shutil.copyfile(ROOT/"fixtures/release-samples/solid-surface/tread.nwgraph",path)
    stock=compiler.load_graph(path)
    root=stock.nodes["film"]
    film.admit_film(stock,root,portable_scene=True)
    scene=json.loads(root.params["scene"][0])
    stand=next(obj for obj in scene["objects"] if obj["id"]=="stand")
    stand["tracks"]=[{"channel":"transform.position","keys":[
        {"tick":0,"value":[0,0,-1.5]},{"tick":1200,"value":[0,0,-1.25]}]}]
    scene_json=json.dumps(scene)
    root.params["scene"]=[scene_json]
    with pytest.raises(ValueError,match="requires an isolated world-static instance"):
        film.admit_film(stock,root,portable_scene=True)

    # The same moving receiver with the static material option removed must
    # follow the real stock path, including a Studio save/reopen.
    session=studio.GraphEditorSession.open(path)
    settings=json.loads(session.node("film").params["production"][0])
    settings.pop("solid_surface")
    assert session.set_parameter("film","production",[json.dumps(settings)]).valid
    report=session.set_parameter("film","scene",[scene_json]);assert report.valid
    session.save(path)
    assert studio.GraphEditorSession.open(path).semantic_digest==report.semantic_digest
    moved=compiler.load_graph(path);root=moved.nodes["film"]
    film.admit_film(moved,root,portable_scene=True)
    oracle=film.FrameOracle(moved,root)
    region=(960,540,961,541)
    _,a,_=oracle.sample(0,region)
    _,b,_=oracle.sample(1200,region)
    assert len(a)==len(b)==1 and math.isfinite(a[0]) and math.isfinite(b[0])
    assert a[0]-b[0]==pytest.approx(.25,abs=.02)
    assert oracle.sample(0,region)[1]==a

    # Check the emitted source hook on a genuine lowered primary. Do not
    # claim the generated projected variant was admitted or compiled yet.
    generated,issues=compiler.lower_to_fused_hlsl(moved,portable_scene=True)
    assert not issues and len(generated)==1
    field={"coordinates":"camera_position","axes":[[1,0,0],[0,1,0]],
           "phase":[.5,.5],"pattern":"pulse_rect","color":[1,0,0],"opacity":1}
    typed=ps.parse({"version":1,"materials":{"plaster":{"layers":[field]}}},
                   oracle.scene.duration_ticks,["plaster","trim"])
    specialized=hlsl.specialize(generated[0].hlsl,typed,oracle.scene.materials)
    assert specialized.count(hlsl.MARKER)==1
    assert hlsl.specialize(generated[0].hlsl,{},[])==generated[0].hlsl
