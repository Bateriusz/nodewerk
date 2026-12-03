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
    assert len(film.clips)==15 and len(film.titles)==8
    assert sha256(film.score).hexdigest()=="ec311c7965a7ca03e35630ca5bcb8c92cb57e653b6155cae05a7151c71bf2d77"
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
    assert struct.unpack_from("<7I",atlas)==(whole.ATLAS_MAGIC,8,10368023,10464023,8,1920,1080)
    for i,title in enumerate(film.titles):
        begin,end,x,y,w,h,offset,_,_,_ = whole.ATLAS_TITLE.unpack_from(atlas,28+40*i)
        assert (begin,end)==(title.start,title.end)
        assert (x,y,w,h)==composition.title_pixels(title.asset)[0]
        assert atlas[4*offset:4*offset+w*h]==bytes(composition.title_pixels(title.asset)[1])
    begin,end,x,y,w,h,offset,fi,fo,_=whole.ATLAS_TITLE.unpack_from(atlas,28+40*8)
    assert (begin,end,fi,fo)==(film.score_end,film.end,0,1)
    assert x==(1920-w)//2 and y==(1080-h)//2
    assert any(atlas[offset*4:offset*4+w*h])
