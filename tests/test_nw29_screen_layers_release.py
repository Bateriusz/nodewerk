"""Real editable mixed film and independent ordered RGB oracle."""
from dataclasses import replace
from pathlib import Path
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools"),str(ROOT/"tools/ci")]
import nw03_compiler as compiler
import nw13_film as film
import nw20_composition as composition
import nw20_whole_film as whole
import release_sample_delivery as delivery
import screen_layer_rgba_proof as rgba

FIX=ROOT/"fixtures/release-samples/screen-layers"


def test_real_mixed_screen_layer_source_demand():
    doc=compiler.load_graph(FIX/"screen-layers.nwgraph")
    authored=composition.read(doc)
    assert authored.end==12000 and len(authored.titles)==1
    delivery.check_screen_layer_sources(authored)
    off=authored.clips[rgba.MATCHED_OFF]
    assert "0.12" in off.graph
    altered=replace(off,graph=off.graph.replace("0.12","0.13",1))
    with pytest.raises(ValueError,match="must differ only"):
        delivery.check_screen_layer_sources(replace(authored,clips=(*authored.clips[:-1],altered)))
    assert rgba.SEQUENCE[-2:]==(4600,8000) and rgba.REENTRY==8000
    assert len(set(rgba.SEQUENCE))==len(rgba.SEQUENCE)==12
    atlas=whole.overlay_atlas(authored)
    resources,params,init,frame,root,shaders,_=whole.lower_program(doc,authored,atlas,(1920,1080))
    assert delivery.declared_patterns(authored)==[(False,False),(False,True),(False,True),(True,True),(False,True),(True,False)]
    cases=delivery.demanded_primary_slots(authored,frame,shaders)
    primaries=[(i,s) for i,s in enumerate(shaders,1) if s.entry_point=="CSMain"]
    assert [i for i,_ in cases]==[i for i,_ in primaries[1:]]
    assert cases[0][1].hlsl_sha256==cases[3][1].hlsl_sha256
    assert cases[0][0]!=cases[3][0]
    assert cases[0][1].hlsl_sha256!=cases[1][1].hlsl_sha256
    tables=[p.value for p in params if p.type=="film_scene_v1"]
    assert len(tables)==6 and tables==[tables[0]]*6
    # Actual lowering must still schedule the ordinary three entries followed
    # by the global title compositor in each cue, without new GPU passes.
    entries=[shaders[op.operands[-1].value-1].entry_point for op in frame if op.opcode=="frame.dispatch"]
    assert entries==["FilmPrepare","FilmRefit","CSMain","FilmCompose"]*6
    stale=list(shaders)
    slot=cases[0][0]-1
    stale[slot]=replace(stale[slot],hlsl=primaries[0][1].hlsl)
    with pytest.raises(ValueError,match="wrong feature markers"):
        delivery.demanded_primary_slots(authored,frame,stale)
    bad=list(frame)
    at=next(i for i,op in enumerate(bad) if op.opcode=="frame.select_cue")
    op=bad[at]
    bad[at]=replace(op,operands=(*op.operands[:2],replace(op.operands[2],value=1)))
    with pytest.raises(ValueError,match="wrong source time range"):
        delivery.demanded_primary_slots(authored,bad,shaders)


def test_real_keyed_screen_layers_cpu_order_coverage_and_reentry():
    renderers=[]
    for name in ("neutral","layered","reversed","patterned-layered","layered","patterned-off"):
        doc=compiler.load_graph(FIX/(name+".nwgraph"))
        renderers.append(film.FrameOracle(doc,doc.nodes["film"]))
    region=(959,539,962,542)
    for tick in (0,600,1200,1500,2400):
        before,depth,_=renderers[0].sample(tick,region)
        for i,renderer in enumerate(renderers[1:3]):
            after,actual_depth,_=renderer.sample(tick,region)
            assert actual_depth==depth and after[3::4]==[1.]*9
            for j in range(9):
                assert after[4*j:4*j+3]==pytest.approx(rgba.oracle(before[4*j:4*j+3],959+j%3,tick,bool(i)),abs=1e-12)
    assert renderers[1].sample(600,region)==renderers[1].sample(600,region)

    # Exercise the native witness evaluator with source values. This only
    # qualifies the evaluator; the sealed Windows readback remains separate.
    frames = {}
    for tick in rgba.SEQUENCE:
        cue = tick//2000
        local = tick%2000 + (600 if cue==rgba.REPEAT else 0)
        renderer = renderers[cue]
        pixels = {p:tuple(renderer.sample(local,(*p,p[0]+1,p[1]+1))[0]) for p in rgba.POINTS}
        frames[tick] = (pixels,rgba.sha(repr(pixels).encode("ascii")))
    proof = rgba.BoundFixture(b"",{"not_native":True})
    fresh = rgba.Capture({rgba.REENTRY:frames[rgba.REENTRY]},{"test-only":True},True)
    check = lambda rows: rgba.verify_captures(proof,rgba.Capture(rows,fresh.adapter,True),fresh)
    result = check(frames)
    assert result["min_mixed_material_difference"] > .03
    assert result["max_abs_rgb_error"] < 1e-12
    assert result["max_mixed_abs_rgb_error"] < 1e-12
    assert result["min_visible_material_difference_local600"] > .04
    assert result["max_background_difference_local600"] == 0.
    # R3's exact clamp negative: .88/.95 + 32/255 saturate to the
    # same layered red. Controls still distinguish distinct off inputs,
    # and the full signed forward blend still agrees.
    p=(960,527)
    fake={tick: dict(value[0]) for tick,value in frames.items()}
    for cue,source in ((rgba.STOCK,.88),(rgba.MATCHED_OFF,.95),(rgba.ORDERED,.88),
                       (rgba.REVERSED,.88),(rgba.REPEAT,.88),(rgba.MIXED,.95)):
        rgb=(source,.4,.4)
        if cue not in (rgba.STOCK,rgba.MATCHED_OFF):
            rgb=rgba.oracle(rgb,p[0],600,cue==rgba.REVERSED)
        fake[rgba.global_tick(cue,600)][p]=(*rgb,1.)
    with pytest.raises(ValueError,match="no longer visible"):
        rgba.compare(fake)
    # A background drift can satisfy the forward oracle if both mixed
    # material arms drift. It still must fail independent R3 matching.
    p=(100,527)
    fake={tick:dict(value[0]) for tick,value in frames.items()}
    off_tick=rgba.global_tick(rgba.MATCHED_OFF,600)
    mix_tick=rgba.global_tick(rgba.MIXED,600)
    red,green,blue,alpha=fake[off_tick][p]
    fake[off_tick][p]=(red+.005,green,blue,alpha)
    fake[mix_tick][p]=(*rgba.oracle(fake[off_tick][p][:3],p[0],600,False),alpha)
    with pytest.raises(ValueError,match="changed layered background"):
        rgba.compare(fake)
    with pytest.raises(ValueError,match="disagrees with matched off"):
        check({**frames,rgba.global_tick(rgba.MIXED,600):frames[rgba.global_tick(rgba.MATCHED_OFF,600)]})
    with pytest.raises(ValueError,match="disagrees with matched off"):
        check({**frames,rgba.global_tick(rgba.MATCHED_OFF,1500):frames[1500]})
    with pytest.raises(ValueError,match="wrong RGB"):
        check({**frames,rgba.global_tick(rgba.ORDERED,1500):frames[rgba.global_tick(rgba.REVERSED,1500)]})
    with pytest.raises(ValueError,match="opaque"):
        p=rgba.POINTS[0]
        check({**frames, 600:({**frames[600][0],p:(0.0,0.0,0.0,0.5)},frames[600][1])})
    with pytest.raises(ValueError,match="previous frame was not distinct"):
        check({**frames,rgba.SEQUENCE[-2]:frames[rgba.REENTRY]})
    with pytest.raises(ValueError,match="wrong capture order"):
        check(dict(reversed(list(frames.items()))))
    with pytest.raises(ValueError,match="did not retire"):
        rgba.verify_captures(proof,rgba.Capture(frames,fresh.adapter,False),fresh)


def test_studio_key_edit_restore_changes_both_reachable_primaries(tmp_path):
    import screen_layer_edit_proof as proof

    report = proof.prove(tmp_path)
    assert report["scope"] == "source only" and not report["package_sha256"]
    assert report["changed_shader_slots"] == [4, 13]
