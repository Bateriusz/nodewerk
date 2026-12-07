"""Real graph/Studio/CPU and exact-source mixed-film role checks."""
from dataclasses import replace
import json
from pathlib import Path
import shutil
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools"),str(ROOT/"tools/ci")]
import film_role_demand as demands
import film_projected_surface_hlsl as emitter
import nw03_compiler as compiler
import nw08_editor as editor
import nw13_film as film
import nw13_render
import nw20_composition
import nw20_whole_film

FIXTURE=ROOT/"fixtures/release-samples/projected-material"
REGION=(957,537,962,542)


def graph(name="projected.nwgraph"):
    return compiler.load_graph(FIXTURE/name)


def lowering(doc):
    got,diagnostics=compiler.lower_to_fused_hlsl(doc,portable_scene=True)
    assert not diagnostics and len(got)==1
    return got[0].hlsl


def test_studio_phase_edit_preserves_scene_bytes_and_ordinary_projection_uses_same_hit(tmp_path):
    p=tmp_path/"projected.nwgraph"
    shutil.copyfile(FIXTURE/"projected.nwgraph",p)
    candidate=compiler.load_graph(p)
    root=candidate.nodes["film"]
    current=film.FrameOracle(candidate,root)
    stock=graph("moving-stock.nwgraph")
    plain=film.FrameOracle(stock,stock.nodes["film"])
    for tick in (0,599,1200,2399,1200):
        a,b,_=current.sample(tick,REGION)
        c,d,_=plain.sample(tick,REGION)
        assert a!=c and b==d
    def at(renderer,pose):
        return renderer.render_region(200,REGION,action_tick=650,camera_tick=pose)
    for pose in (25.5,1300.5):
        _,projected_depth=at(current.renderer,pose)
        _,plain_depth=at(plain.renderer,pose)
        assert projected_depth==plain_depth
    assert at(current.renderer,25.5)!=at(current.renderer,1300.5)
    hit=current.renderer.trace((0.,0.,3.),(0.,0.,-1.))
    assert hit is not None
    with pytest.raises(nw13_render.RenderError,match="resolved camera basis"):
        current.renderer.shade(hit,(0.,0.,-1.))
    original=lowering(candidate)
    session=editor.GraphEditorSession.open(p)
    opt=json.loads(session.node("film").params["production"][0])
    opt["projected_surface"]["materials"]["plaster"]["layers"][0]["phase_track"]["keys"][1]["value"]=[.25,.25]
    update=session.set_parameter("film","production",[json.dumps(opt,sort_keys=True,separators=(",",":"))])
    assert update.valid
    session.save(p)
    reopened=editor.GraphEditorSession.open(p)
    assert reopened.semantic_digest==update.semantic_digest
    changed=compiler.load_graph(p)
    assert changed.nodes["film"].params["scene"]==candidate.nodes["film"].params["scene"]
    changed_source=lowering(changed)
    assert emitter.MARKER in changed_source and changed_source!=original


def test_authored_mixed_film_demands_real_roles_and_reentry_not_stock(tmp_path):
    doc=graph("projected-material.nwgraph")
    movie=nw20_composition.read(doc)
    extent=(1920,1080)
    atlas=nw20_whole_film.overlay_atlas(movie,extent)
    _,params,_,frame,_,shaders,_=nw20_whole_film.lower_program(doc,movie,atlas,extent)
    sources=tuple(demands.authored_cues(movie))
    assert len(sources)==6 and sources[0].features==()
    assert sources[2].child_digest==sources[5].child_digest
    assert sources[2].features==sources[5].features
    assert sources[2].features!=sources[3].features!=sources[4].features
    rows=demands.resolve(frame,shaders,sources,known_markers=demands.known_material_markers())
    assert [(n.cue,n.entry) for n in rows]==[(1,"CSMain"),*[
        (i,r) for i in (2,3,4,5) for r in ("FilmPrepare","FilmRefit","CSMain")]]
    tables=[p.value for p in params if p.type=="film_scene_v1"]
    assert all(tables[i]==tables[0] for i in (2,3,4,5))
    first=next(n for n in rows if n.cue==2 and n.entry=="FilmPrepare")
    stale=list(shaders)
    stale[first.slot-1]=replace(shaders[first.slot-1],hlsl=shaders[first.slot-1].hlsl.replace(emitter.MARKER,""))
    with pytest.raises(ValueError,match="wrong feature markers"):
        demands.resolve(frame,stale,sources,known_markers=demands.known_material_markers())
    shifted=list(frame)
    at=next(i for i,op in enumerate(frame) if op.opcode=="frame.dispatch" and op.operands[-1].value==first.slot)
    shifted[at]=replace(frame[at],operands=frame[at].operands[:-1]+(replace(frame[at].operands[-1],value=first.slot+1),))
    with pytest.raises(ValueError,match="repeated shader slot"):
        demands.resolve(shifted,shaders,sources,known_markers=demands.known_material_markers())


def test_actual_projected_feature_fails_closed_for_unsupported_profiles_and_json(tmp_path):
    doc=graph()
    root=doc.nodes["film"]
    options=json.loads(root.params["production"][0])
    for mutation in (
        lambda p:p["rendering"].update(reflection_bounces=1),
        lambda p:p.update(solid_surface={}),
        lambda p:p.update(analytic_surfaces={}),
        lambda p:p.update(media={}),
    ):
        altered=json.loads(json.dumps(options))
        mutation(altered)
        root.params["production"]=[json.dumps(altered)]
        with pytest.raises(ValueError,match="ordinary stateless solid Common"):
            film.admit_film(doc,root)
    duplicate=json.dumps(options)
    root.params["production"]=['{"unrelated": 1, "unrelated": 2,'+duplicate[1:]]
    with pytest.raises(ValueError,match="duplicate authored JSON"):
        film.admit_film(doc,root)
    root.params["production"]=[json.dumps(options)]
    with pytest.raises(ValueError,match="not DLSS/DLAA"):
        film.emit_reconstruction(doc,root,entry_point="CSMain")
    with pytest.raises(ValueError,match="not inline DXR"):
        film.compile_inline_ray_payload(doc,tmp_path,None)
    lowered,diagnostics=compiler.lower_to_fused_hlsl(doc,target="cs_6_5")
    assert not lowered and "Common cs_6_0" in str(diagnostics)
