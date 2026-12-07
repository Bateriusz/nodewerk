"""Real editable mixed film and independent ordered RGB oracle."""
from dataclasses import replace
from fractions import Fraction as Q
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

FIX=ROOT/"fixtures/release-samples/screen-layers"


def test_real_mixed_screen_layer_source_demand():
    doc=compiler.load_graph(FIX/"screen-layers.nwgraph")
    authored=composition.read(doc)
    assert authored.end==12000 and len(authored.titles)==1
    assert [c.local_start for c in authored.clips]==[0,0,0,0,600]
    atlas=whole.overlay_atlas(authored)
    resources,params,init,frame,root,shaders,_=whole.lower_program(doc,authored,atlas,(1920,1080))
    assert delivery.declared_patterns(authored)==[(False,False),(False,True),(False,True),(True,True),(False,True)]
    cases=delivery.demanded_primary_slots(authored,frame,shaders)
    primaries=[(i,s) for i,s in enumerate(shaders,1) if s.entry_point=="CSMain"]
    assert [i for i,_ in cases]==[i for i,_ in primaries[1:]]
    assert cases[0][1].hlsl_sha256==cases[-1][1].hlsl_sha256
    assert cases[0][0]!=cases[-1][0]
    assert cases[0][1].hlsl_sha256!=cases[1][1].hlsl_sha256
    tables=[p.value for p in params if p.type=="film_scene_v1"]
    assert len(tables)==5 and tables==[tables[0]]*5
    # Actual lowering must still schedule the ordinary three entries followed
    # by the global title compositor in each cue, without new GPU passes.
    entries=[shaders[op.operands[-1].value-1].entry_point for op in frame if op.opcode=="frame.dispatch"]
    assert entries==["FilmPrepare","FilmRefit","CSMain","FilmCompose"]*5
    stale=list(shaders)
    slot=cases[0][0]-1
    stale[slot]=replace(stale[slot],hlsl=primaries[0][1].hlsl)
    with pytest.raises(ValueError,match="feature demand"):
        delivery.demanded_primary_slots(authored,frame,stale)
    bad=list(frame)
    at=next(i for i,op in enumerate(bad) if op.opcode=="frame.select_cue")
    op=bad[at]
    bad[at]=replace(op,operands=(*op.operands[:2],replace(op.operands[2],value=1)))
    with pytest.raises(ValueError,match="cue clock"):
        delivery.demanded_primary_slots(authored,bad,shaders)


def oracle(rgb,x,tick,reverse):
    # Independent rational factors from the fixture's authored constants,
    # including signed offset before clamp and floor-to-Q8 conversion.
    t=Q(tick,1200) if tick<=1200 else Q(tick-1200,1800)
    start,end=((-16384,0,0),(16384,-32768,16384)) if tick<=1200 else ((16384,-32768,16384),(0,0,0))
    offset=[a+(b-a)*t for a,b in zip(start,end,strict=True)]
    q=lambda base,off: [max(0,min(255,(Q(a)+b)//256))/255 for a,b in zip(base,off,strict=True)]
    mult=q((49152,65536,32768),offset)
    add=q((8192,0,16384),(0,8192,-8192) if tick<1500 else (8192,16384,0))
    c=list(rgb)
    for blend in (("add","multiply") if reverse else ("multiply","add")):
        if blend=="multiply" and x<960:
            c=[max(0,min(1,v))*k for v,k in zip(c,mult,strict=True)]
        elif blend=="add" and x>=480:
            c=[min(1,max(0,min(1,v))+k) for v,k in zip(c,add,strict=True)]
    return c


def test_real_keyed_screen_layers_cpu_order_coverage_and_reentry():
    renderers=[]
    for name in ("neutral","layered","reversed"):
        doc=compiler.load_graph(FIX/(name+".nwgraph"))
        renderers.append(film.FrameOracle(doc,doc.nodes["film"]))
    region=(959,539,962,542)
    for tick in (0,600,1200,1500,2400):
        before,depth,_=renderers[0].sample(tick,region)
        for i,renderer in enumerate(renderers[1:]):
            after,actual_depth,_=renderer.sample(tick,region)
            assert actual_depth==depth and after[3::4]==[1.]*9
            for j in range(9):
                assert after[4*j:4*j+3]==pytest.approx(oracle(before[4*j:4*j+3],959+j%3,tick,bool(i)),abs=1e-12)
    assert renderers[1].sample(600,region)==renderers[1].sample(600,region)


def test_studio_key_edit_restore_changes_both_reachable_primaries(tmp_path):
    import screen_layer_edit_proof as proof

    report = proof.prove(tmp_path)
    assert report["scope"] == "source only" and not report["package_sha256"]
    assert report["changed_shader_slots"] == [4, 13]
