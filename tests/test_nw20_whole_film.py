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
    assert composition.ink_bounds(*masks[-1])==(1220,991,1861,1041)
    assert masks[-2][0][1]==masks[-1][0][1]==974
    doc.nodes["title_7"].params["begin"]= ["9956600"]
    doc.nodes["title_7"].params["fade_in"]= ["0.15"]
    updated=composition.read(doc)
    bound,mirror=updated.titles[-2:]
    assert (bound.start,bound.fade_in)==(mirror.start,mirror.fade_in)==(9956600,.15)
