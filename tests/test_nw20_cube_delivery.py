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
    rails.append((delivery.SCORE_FRAMES,delivery.SCORE_FRAMES+delivery.SILENCE_FRAMES,0))
    def package():
        return Record(audio_song=score,frame=[Record(opcode="frame.select_cue",operands=[Record(value=v) for v in interval]) for interval in rails])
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
    assert record["primary_cues"]==15 and record["silent_coda_samples"]==96_000
    rails[5]=(rails[5][0]+1,*rails[5][1:])
    with pytest.raises(ValueError,match="cuts or coda"):
        delivery.verify(plan,ROOT,out)
    with pytest.raises(ValueError,match="does not embed"):
        (assets/delivery.PACKAGE).write_bytes(b"not the linked program")
        delivery.stage(plan,ROOT,assets,player,tmp_path/"other-output")
