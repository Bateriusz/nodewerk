"""Real linked graph, title, bloom and typed post-path baseline controls."""
import base64
import json
import math
from pathlib import Path
import shutil
import sys
import zlib

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))


def test_real_stock_linked_bloom_title_and_post_negative(tmp_path):
    import nw03_compiler as compiler
    import nw08_editor as studio
    import nw13_film as film
    import nw20_composition as composition
    import nw20_whole_film as whole
    import film_screen_layers as sl
    import film_screen_layers_hlsl as hlsl

    folder=tmp_path/"fixture"
    shutil.copytree(ROOT/"fixtures/release-samples/solid-surface",folder)
    child=folder/"tread-neutral.nwgraph"
    session=studio.GraphEditorSession.open(child)
    settings=json.loads(session.node("film").params["production"][0])
    assert "solid_surface" not in settings
    settings["effects"]={"bloom":{"threshold":0.,"intensity":.5,"radius":1},
                         "tonemap":{"operator":"reinhard","exposure":1.,"gamma":1.}}
    report=session.set_parameter("film","production",[json.dumps(settings)])
    assert report.valid
    session.save(child)
    assert studio.GraphEditorSession.open(child).semantic_digest==report.semantic_digest
    text=child.read_text(encoding="utf-8")
    assert composition._linked_graph(lambda name,suffix:text.encode(),child.name,1920,1080)[2]==2400
    d=compiler.load_graph(child)
    oracle=film.FrameOracle(d,d.nodes["film"])
    pix,depth,_=oracle.sample(600,(959,539,962,542))
    assert len(depth)==9 and all(math.isfinite(v) for v in pix)
    assert pix[3::4]==[1.]*9

    for node in (
        'node post nw.post.tonemap@1.0.0 frequency=frame residency=gpu\n'
        '  param exposure 1\n  param gamma 1\n  param operator reinhard\n'
        '  input image corridor_render.image\n',
        'node post nw.render.composite@1.0.0 frequency=frame residency=gpu\n'
        '  input color corridor_render.image\n  input normal corridor_render.image\n',
    ):
        bad=text.replace("input image corridor_render.image","input image post.out")+"\n"+node
        bad_doc,issues=compiler.parse_graph_text(bad,source_name="negative.nwgraph")
        assert bad_doc is not None and not issues, issues
        with pytest.raises(ValueError,match="Present must be fed by a stateless film render"):
            composition._linked_graph(lambda name,suffix:bad.encode(),"negative.nwgraph",1920,1080)

    # Legal source-selected global title on the same stock linked child.
    # Use the existing score and cue clock, and a tiny neutral mask.
    master=folder/"solid-surface.nwgraph"
    text=master.read_text(encoding="utf-8")
    for name in ("tread","tread-color","tread-bump","wall"):
        text=text.replace(f'param production "{name}.nwgraph"','param production "tread-neutral.nwgraph"')
    title='node test_title nw.film.title@1.0.0 frequency=initialization residency=logical\n'
    title+='  param source "neutral-title.json"\n  param layer "neutral"\n'
    title+='  param begin 0\n  param end 2400\n  input previous titles.out\n'
    text=text.replace("node score ",title+"node score ").replace("input titles titles.out","input titles test_title.out")
    master.write_text(text,encoding="utf-8")
    (folder/"neutral-title.json").write_text(json.dumps({"layers":[{"id":"neutral","extent":[1,1],
        "center":[.25,.5],"size":[.01,.01],"mask":base64.b64encode(zlib.compress(b"\xff")).decode()}]}),encoding="utf-8")
    doc=compiler.load_graph(master);f=composition.read(doc)
    assert len(f.clips)==5 and len(f.titles)==1 and f.end==12000
    atlas=whole.overlay_atlas(f)
    _,_,_,frame,_,shaders,_=whole.lower_program(doc,f,atlas,(1920,1080))
    assert [s.entry_point for s in shaders]==["CSMain","FilmPrepare","FilmRefit"]*5+["FilmCompose"]
    assert sum(op.opcode=="frame.present" for op in frame)==5
    layer=sl.parse({"version":1,"layers":[{"blend":"multiply","rect_q16":[0,0,65536,65536],
         "base_rgb_q16":[16384,32768,65536],"offset_q16":[0,0,0]}]},2400)
    source=shaders[0].hlsl
    assert hlsl.specialize(source,(),1920,1080)==source
    assert hlsl.specialize(source,layer,1920,1080).count(hlsl.MARKER)==1


def test_real_screen_layers_edit_and_primary(tmp_path):
    import nw03_compiler as compiler
    import nw08_editor as studio
    import nw13_film as film
    import film_screen_layers_hlsl as hlsl

    child=tmp_path/"tread-neutral.nwgraph"
    shutil.copyfile(ROOT/"fixtures/release-samples/solid-surface/tread-neutral.nwgraph",child)
    old=compiler.load_graph(child)
    region=(959,539,962,542)
    stock=film.FrameOracle(old,old.nodes["film"])
    before,depth,_=stock.sample(600,region)
    session=studio.GraphEditorSession.open(child)
    settings=json.loads(session.node("film").params["production"][0])
    settings["screen_layers"]={"version":1,"layers":[{"blend":"multiply",
         "rect_q16":[0,0,32768,65536],"base_rgb_q16":[65536,0,32768],
         "offset_q16":[0,0,0]}]}
    report=session.set_parameter("film","production",[json.dumps(settings)])
    assert report.valid
    session.save(child)
    assert studio.GraphEditorSession.open(child).semantic_digest==report.semantic_digest
    changed=compiler.load_graph(child)
    new=film.FrameOracle(changed,changed.nodes["film"])
    after,actual_depth,_=new.sample(600,region)
    assert actual_depth==depth and after[3::4]==[1.]*9
    for i in range(9):
        rgb=before[4*i:4*i+3]
        if i%3==0:
            rgb=[max(0.,min(1.,v))*k for v,k in zip(rgb,(1.,0.,128/255),strict=True)]
        assert after[4*i:4*i+3]==pytest.approx(rgb)
    generated,issues=compiler.lower_to_fused_hlsl(changed,portable_scene=True)
    assert not issues and len(generated)==1 and hlsl.MARKER in generated[0].hlsl
    assert "color=nwSLApply(color,pixel.xy,t);" in generated[0].hlsl
    _,issues=compiler.lower_to_fused_hlsl(changed,target="cs_6_5")
    assert issues
    with pytest.raises(ValueError,match="screen_layers requires Common"):
        film.emit_reconstruction(changed,changed.nodes["film"],entry_point="CSMain")
    changed.nodes["film"].params["production"]=[json.dumps(settings)[:-1]+',"screen_layers":null}']
    with pytest.raises(ValueError,match="duplicate authored JSON field"):
        film.admit_film(changed,changed.nodes["film"])
