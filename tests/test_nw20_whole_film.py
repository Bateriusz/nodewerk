"""One real film graph expands to frame-program fragments, never cue packages."""
import struct
from hashlib import sha256
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))

import nw03_compiler as compiler
import nw20_composition as composition
import nw20_whole_film as whole


def test_actual_cube_single_film_program_and_overlay_assets(monkeypatch):
    def forbidden(*args,**kwargs):
        raise AssertionError("an individual cue cannot compile a standalone NWP")
    monkeypatch.setattr(compiler,"compile_package",forbidden)
    doc=compiler.load_graph(ROOT/composition.GRAPH)
    film=composition.read(doc)
    assert len(film.clips)==15 and len(film.titles)==9
    assert sha256(film.score).hexdigest()=="edd6009fd53fa826f48143808e52626f2d1480f871bd7c46fb34a46a55b4c53d"
    count=1
    for i,clip in enumerate(film.clips):
        data,scratch,shaders,frame=whole.scene_program(clip,i,16+i,count)
        count+=len(shaders)
        assert [x.value for x in frame[0].operands]==[clip.start,clip.end,clip.local_start]
        assert scratch>0 and data[4] in (1,2,3)
        assert any(p.opcode=="frame.dispatch" for p in frame)
        assert not any(p.opcode=="frame.present" for p in frame)
    assert film.clips[4].start==1974862 and film.clips[5].start==2633149
    atlas=whole.overlay_atlas(film)
    assert struct.unpack_from("<7I",atlas)==(whole.ATLAS_MAGIC,9,10368023,10368023,9,1920,1080)
    assert film.end==film.score_end and film.credit is None
    masks=[]
    for i,title in enumerate(film.titles):
        begin,end,x,y,w,h,offset,_,_,_ = whole.ATLAS_TITLE.unpack_from(atlas,28+40*i)
        assert (begin,end)==(title.start,title.end)
        assert (x,y,w,h)==composition.title_output_pixels(title)[0]
        raster=atlas[4*offset:4*offset+w*h]
        assert raster==bytes(composition.title_output_pixels(title)[1])
        masks.append(((x,y,w,h),raster))
    assert len(atlas)==4*offset+((w*h+3)//4)*4  # no hidden coda/metadata payload
    left,right=film.titles[-2:]
    assert (left.start,left.end)==(right.start,right.end)==(9956594,10285737)
    assert (left.fade_in,left.fade_out)==(right.fade_in,right.fade_out)==(.1,.9)
    assert composition.ink_bounds(*masks[-2])==(59,991,690,1054)
    assert composition.ink_bounds(*masks[-1])==(1356,991,1861,1049)
    assert masks[-2][0][1]==masks[-1][0][1]==974
    doc.nodes["title_7"].params["begin"]= ["9956600"]
    doc.nodes["title_7"].params["fade_in"]= ["0.15"]
    updated=composition.read(doc)
    bound,mirror=updated.titles[-2:]
    assert (bound.start,bound.fade_in)==(mirror.start,mirror.fade_in)==(9956600,.15)


def test_native_profiles_preserve_authored_masks_cues_and_normalized_post():
    import math
    import re

    document=compiler.load_graph(ROOT/composition.GRAPH)
    film=composition.read(document)
    clip=film.clips[5]  # c_pre_d exercises native depth-aware post and partition data.
    reference_atlas=whole.overlay_atlas(film)
    baseline=whole.scene_program(clip,5,21,1)
    assert whole.RENDER_PROFILES=={"1080p":(1920,1080),"1440p":(2560,1440),"2160p":(3840,2160)}

    def medium_taps(source):
        row=re.search(r"static const float4 dofMedium\[\d+\]=\{([^\n]+)\};",source)[1]
        return [tuple(map(float,v.split(","))) for v in re.findall(r"float4\(([^)]+)\)",row)]

    base_taps=medium_taps(baseline[2][0].hlsl)
    for name,(width,height) in whole.RENDER_PROFILES.items():
        extent=width,height
        scale=height/1080
        atlas=whole.overlay_atlas(film,extent)
        assert struct.unpack_from("<7I",atlas)==(whole.ATLAS_MAGIC,9,10368023,10368023,9,width,height)
        title_shader=whole.overlay_shader(extent).hlsl
        assert f"id.x>={width}u || id.y>={height}u" in title_shader
        assert f"id.y*{width}u+id.x" in title_shader
        assert f"titleAtlas[5]!={width}u || titleAtlas[6]!={height}u" in title_shader
        if name=="1080p":
            assert atlas==reference_atlas
            assert title_shader==(ROOT/"shaders/nw13/film_composition.hlsl").read_text(encoding="utf-8")
        else:
            assert title_shader!=whole.overlay_shader().hlsl
        margins=[]
        for row in (7,8):
            begin,end,x,y,w,h,offset,fade_in,fade_out,_=whole.ATLAS_TITLE.unpack_from(atlas,28+row*40)
            assert (begin,end)==(9956594,10285737)
            assert struct.pack("<2f",fade_in,fade_out)==struct.pack("<2f",.1,.9)
            ink=composition.ink_bounds((x,y,w,h),atlas[4*offset:4*offset+w*h])
            assert abs(ink[1]/scale-991)<=1.0
            margins.append(ink[0] if row==7 else width-ink[2])
        assert margins[0]==margins[1] and abs(margins[0]/scale-59)<=1.0

        scene,scratch,shaders,commands=whole.scene_program(clip,5,21,1,extent)
        assert scene==baseline[0]  # all scene/NFS1 inputs are identical, not rewritten.
        assert [x.value for x in commands[0].operands]==[2633149,3291436,0]
        main=next(i for i in commands if i.opcode=="frame.dispatch" and i.operands[3].value==1)
        assert [i.value for i in main.operands[:3]]==[width//8,height//8,1]
        source=shaders[0].hlsl
        assert f"#define FRAME_WIDTH {width}" in source and f"#define FRAME_HEIGHT {height}" in source
        if name=="1080p":
            assert source==baseline[2][0].hlsl and "SCREEN_REFERENCE_SCALE" not in source
        else:
            assert "*SCREEN_REFERENCE_SCALE" in source and "BLUR_RADIUS*FRAME_HEIGHT/1080.0" in source
            for actual,base in zip(medium_taps(source),base_taps,strict=True):
                assert math.isclose(actual[0],base[0]*scale,abs_tol=1e-7)
                assert math.isclose(actual[1],base[1]*scale,abs_tol=1e-7)
                assert actual[2:]==base[2:]
        prepared,_=whole.film_scene_table.prepared_layout_from_blob(scene,False)
        assert scratch==prepared+whole.film_surface_screen.scratch_bytes(*extent,True)


def test_native_uhd_partition_label_allows_a_nonpartition_production():
    from dataclasses import replace

    extent=whole.RENDER_PROFILES["2160p"]
    # Labels are independent of the referenced production. Keep the authored
    # c_pre_d label and choose existing content, with and without analytic
    # surfaces, that fits the same clip and score timeline.
    for source in ("c_intro.production.json","c_post_c.production.json"):
        document=compiler.load_graph(ROOT/composition.GRAPH)
        selected=composition.read(document).clips[5]
        document.nodes[selected.node].params["production"]=[source]
        clip=composition.read(document).clips[5]
        assert (clip.label,clip.start,clip.end,clip.local_start)==(
            selected.label,selected.start,selected.end,selected.local_start)
        assert clip.target!=selected.target
        actual=whole.scene_program(clip,5,21,71,extent,partition_stack=True)
        ordinary=whole.scene_program(replace(clip,label="arbitrary clip"),5,21,71,extent,
                                    partition_stack=True)
        data,_,shaders,_=actual
        assert data[4]!=3 and "bool tracePartition(" not in shaders[0].hlsl
        assert actual==ordinary


def test_native_uhd_canonical_partition_kernel_promotion_stays_exact():
    expected={
        5:(71,"30a0c512febf8bb806899e78f2db4a31f0a25b56c2f12e5d802b30501e990142"),
        6:(92,"fe7d665b5ad1300de45f1eba723752081eb361491b9fe38c4c4590f41eb3d9bd"),
        9:(148,"93349e26e8bfbe9e16c05922284680d043075939f702d40eb2ca5656fb1e8cbb"),
        10:(169,"0e88be5db89fc1e8ce1aad756b8a9befa249983e6ff431b1505c9492c78a9519"),
    }
    extent=whole.RENDER_PROFILES["2160p"]
    film=composition.read(compiler.load_graph(ROOT/composition.GRAPH))
    for index,(slot,digest) in expected.items():
        args=(film.clips[index],index,16+index,slot,extent)
        ordinary=whole.scene_program(*args)
        promoted=whole.scene_program(*args,partition_stack=True)
        assert promoted[0][4]==3 and promoted[:2]==ordinary[:2]
        assert promoted[2][0].hlsl_sha256==digest
        assert promoted[2][1:]==ordinary[2][1:]
        assert promoted[3]==ordinary[3]
