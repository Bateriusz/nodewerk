"""Portable acceptance checks for the exact Cube executable, not GPU tests."""
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
from types import SimpleNamespace as Record

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"/"ci"))
import cube_delivery as delivery


def pe(payload):
    """Minimal AMD64 PE containing one neutral RCDATA leaf."""
    raw,virtual=0x200,0x1000
    size=0x60+len(payload)
    data=bytearray(raw+size)
    data[:2]=b"MZ"
    put=lambda form,at,*values: struct.pack_into(form,data,at,*values)
    put("<I",0x3c,0x80);data[0x80:0x84]=b"PE\0\0"
    put("<HH",0x84,0x8664,1);put("<H",0x94,0xF0)
    optional=0x98
    put("<H",optional,0x20B)
    put("<I",optional+108,16);put("<II",optional+128,virtual,size)
    section=optional+0xF0
    data[section:section+5]=b".rsrc"
    put("<IIII",section+8,size,virtual,size,raw)
    for at,key,target in [(0,10,0x80000018),(24,100,0x80000030),(48,0,0x48)]:
        put("<HHII",raw+at+12,0,1,key,target)
    put("<IIII",raw+0x48,virtual+0x60,len(payload),0,0)
    data[raw+0x60:]=payload
    return bytes(data)


def test_one_exact_pe_package_and_no_runtime_execution():
    payload=b"whole-film archive"
    image=pe(payload)
    assert delivery.embedded_package(image)==payload
    # Extra former per-shot RCDATA, corrupt ranges and foreign machine.
    for offset,fmt,value in [(0x200+24+16,"<I",101),(0x200+0x48,"<I",0xffffffff),
                             (0x200+0x4c,"<I",0xffffffff),(0x84,"<H",0x14c)]:
        foreign=bytearray(image);struct.pack_into(fmt,foreign,offset,value)
        with pytest.raises(ValueError):delivery.embedded_package(foreign)
    with pytest.raises(ValueError):delivery.embedded_package(image[:-1])


def test_one_packaged_artifact_rejects_mismatched_program_and_extra_packages(tmp_path,monkeypatch):
    # Simulate the independent decoded package facts; real native decode is
    # additionally exercised by Cube --verify-assets in the Windows build.
    score=b"accepted NWAS fixture"
    monkeypatch.setattr(delivery,"SCORE_SHA",sha256(score).hexdigest())
    timeline=json.loads((ROOT/delivery.TIMELINE).read_bytes())
    rails=[(cue["startTick"],cue["endTick"],0) for cue in timeline["primary"]]
    intervals=[(title["startTick"],title["endTick"]) for title in timeline["overlays"]]
    intervals.append(intervals[-1])
    last=delivery.SCORE_FRAMES
    atlas=bytearray(delivery.CFA1_HEADER.pack(delivery.CFA1_MAGIC,9,last,last,9,1920,1080))
    mask_base=delivery.CFA1_HEADER.size+9*delivery.CFA1_ROW.size
    for lane,(begin,end) in enumerate(intervals):
        atlas.extend(delivery.CFA1_ROW.pack(begin,end,60 if lane<8 else 1856,994,3,2,
                                           (mask_base+8*lane)//4,.1,.9,0))
    # Rows have transparent left bearing; the mirrored last title deliberately
    # has no ink under the common top, unlike the original descender.
    atlas.extend(bytes([0,255,255,0,0,255,0,0])*8+bytes([0,255,255,0,0,0,0,0]))
    good_atlas=bytes(atlas)

    def package():
        return Record(audio_song=score,
                      frame=[Record(opcode="frame.select_cue",operands=[Record(value=v) for v in interval])
                             for interval in rails],
                      parameters=[Record(name="nw.buffer.init.8",type="film_overlay_v1",value=bytes(atlas))])
    monkeypatch.setattr(delivery.nwp_package,"decode_package",lambda data:package())
    plan={"cube_player":True,"cube_target":{"id":"nw20.the_cube","graph":"productions/nw20/the_cube.nwgraph",
         "inputs":{"productions/nw20/the_cube.nwgraph":"a"*40}},"targets":[],"revision":"b"*40,"tree":"c"*40}
    assets=tmp_path/"assets";assets.mkdir()
    player=tmp_path/"player.exe";player.write_bytes(pe(b"actual program"))
    (assets/delivery.PACKAGE).write_bytes(b"actual program")
    (assets/"former-shot.nwp").write_bytes(b"not allowed")
    out=tmp_path/"out"
    with pytest.raises(ValueError,match="exactly one"):
        delivery.stage(plan,ROOT,assets,player,out)
    (assets/"former-shot.nwp").unlink()
    delivery.stage(plan,ROOT,assets,player,out)
    (out/"ci-payload.json").write_text("{}",encoding="utf-8")
    delivery.verify(plan,ROOT,out)
    record=json.loads((out/delivery.RECEIPT).read_bytes())
    assert record["standalone_cube_scene_targets"]==0 and record["whole_film_packages"]==1
    assert record["primary_cues"]==15 and record["silent_coda_samples"]==0 and record["score_nwas_version"]==4
    assert record["presentation_end_tick_exclusive"]==10_368_023 and record["title_overlays"]==9
    assert (record["outro_caption_begin_tick"],record["outro_caption_end_tick_exclusive"])==(9_956_594,10_285_737)
    assert record["outro_caption_ink_margin_px"]==61
    assert record["outro_caption_ink_bounds"]=={"left":[61,994,63,996],"right":[1857,994,1859,995]}

    # Historical coda is still generic wire data but must never authenticate
    # as the current project deliverable.
    rails.append((last,last+96_000,0))
    with pytest.raises(ValueError,match="primary cuts or added a coda"):
        delivery.verify(plan,ROOT,out)
    rails.pop()
    saved=rails[5]
    rails[5]=(saved[0]+1,*saved[1:])
    with pytest.raises(ValueError,match="primary cuts"):
        delivery.verify(plan,ROOT,out)
    rails[5]=saved
    for offset,fmt,value,failure in [
        (12,"<I",last+96_000,"without a coda"),
        (4,"<I",8,"nine overlays"),
        (delivery.CFA1_HEADER.size+8*delivery.CFA1_ROW.size,"<I",intervals[-1][0]+1,"caption exposure"),
        (delivery.CFA1_HEADER.size+8*delivery.CFA1_ROW.size+28,"<f",.2,"caption exposure"),
        (delivery.CFA1_HEADER.size+2*delivery.CFA1_ROW.size,"<I",intervals[2][0]+1,"reference title order"),
        (delivery.CFA1_HEADER.size+8*delivery.CFA1_ROW.size+8,"<I",1857,"mirrored margins"),
        (delivery.CFA1_HEADER.size+8*delivery.CFA1_ROW.size+12,"<I",995,"mirrored margins"),
        (mask_base+8*8,"<I",0,"empty outro caption ink"),
    ]:
        struct.pack_into(fmt,atlas,offset,value)
        with pytest.raises(ValueError,match=failure):
            delivery.verify(plan,ROOT,out)
        atlas[:]=good_atlas
    delivery.verify(plan,ROOT,out)
    with pytest.raises(ValueError,match="does not embed"):
        (assets/delivery.PACKAGE).write_bytes(b"not the linked program")
        delivery.stage(plan,ROOT,assets,player,tmp_path/"other-output")
