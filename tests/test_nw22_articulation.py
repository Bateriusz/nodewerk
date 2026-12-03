"""Portable native and authoring controls: no NumPy, FFmpeg or original required."""
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools/nw22"))
import articulation as m


def authored():
    return json.loads((ROOT/"productions/nw22/sopho-candidate.json").read_text())


def test_independent_arms_and_no_production_selection():
    s=authored()
    sides={a:m.compile_patch(s,a) for a in m.ARMS}
    assert sides["B"]==sides["tune"]
    assert len(sides["candidate"])==len(sides["bass"])+len(sides["drums"])-len(sides["B"])
    graph=(ROOT/"productions/nw20/the_cube.nwgraph").read_text()
    assert m.B_SHA in graph and "nw22" not in graph


@pytest.mark.parametrize("change",["overlap","legato","integer","unknown","bad_patch","bad_hit"])
def test_reject_invalid_edited_scores(change):
    s=authored()
    if change=="overlap":s["notes"][1]["tick"]=s["notes"][0]["tick"]+1
    elif change=="legato":s["notes"][0]["legato"]=True
    elif change=="integer":s["bass"]["level"]=True
    elif change=="unknown":s["notes"][0]["pcm"]=[1]
    elif change=="bad_patch":s["bass"]["wave"]="recording"
    else:s["hits"].reverse()
    with pytest.raises(ValueError):m.compile_patch(s,"candidate")


@pytest.fixture(scope="module")
def exe(tmp_path_factory):
    compiler=shutil.which("c++") or shutil.which("clang++")
    if not compiler:pytest.skip("portable C++20 compiler unavailable")
    path=tmp_path_factory.mktemp("nw22-native")/"render"
    subprocess.run([compiler,"-std=c++20","-O2","-Isrc","fixtures/audio/nw22_offline.cpp","-o",path],
                   cwd=ROOT,check=True)
    return path


def test_native_reuse_reset_and_coverage(tmp_path,exe):
    # A different MIDI phrase and different, non-grid drum pattern reuse the patches.
    s=authored();s["frames"]=12000
    s["notes"]=[dict(tick=161,gate=2401,midi=45,velocity=500,legato=False),
                dict(tick=2562,gate=1923,midi=52,velocity=900,legato=True)]
    s["hits"]=[dict(tick=6811,velocity=350),dict(tick=9407,velocity=950)]
    base=dict(format=m.tr.FORMAT,version=1,frames=12000,rate=48000,tone_hop=960,noise_hop=240,slots=48,
              bands=[[65,200]],tone_keys=[[] for _ in range(m.tr.row_count(12000,960))],
              noise_keys=[[[0,0,0]] for _ in range(m.tr.row_count(12000,240))])
    data=m.tr.HEADER.pack(b"NWAS",4,s["frames"])+m.tr.compile_bank(base)
    bk=tmp_path/"base";bk.write_bytes(data);side=tmp_path/"events";out=tmp_path/"pcm"
    def render(input_,block=321,expected=0):
        side.write_bytes(input_)
        run=subprocess.run([exe,bk,side,out,str(block)],capture_output=True)
        assert run.returncode==expected
        if not expected:return out.read_bytes()
    candidate=m.compile_patch(s,"candidate")
    pcm=render(candidate)
    assert pcm==render(candidate,2048)
    assert len(pcm)==48000
    silent=bytes(len(pcm));start=4*161
    assert pcm[:start]==silent[:start]
    bass=render(m.compile_patch(s,"bass"));drums=render(m.compile_patch(s,"drums"))
    assert any(bass[start:4*2562]) and not any(drums[:4*6811])
    assert any(drums[4*6811:]) and pcm[:4*6811]==bass[:4*6811]
    assert render(m.compile_patch(s,"tune"))==silent
    s["bass"]["wave"]="square";assert render(m.compile_patch(s,"bass"))!=bass
    s["drum"]["pitch_decay"]*=2;assert render(m.compile_patch(s,"drums"))!=drums
    for bad in (candidate[:-1],candidate+b"x",b"XXXX"+candidate[4:],
                candidate[:8]+struct.pack("<I",11999)+candidate[12:],
                candidate[:80]+b"\xff"*4+candidate[84:]):
        render(bad,expected=3)


def test_muting_either_or_both_replacements_keeps_the_matching_tuned_material():
    s=authored();s["frames"]=4800
    s["notes"]=[dict(tick=0,gate=4300,midi=45,velocity=850,legato=False)]
    s["hits"]=[dict(tick=240,velocity=900)]
    base=dict(format=m.tr.FORMAT,version=1,frames=4800,rate=48000,tone_hop=960,noise_hop=240,slots=48,
              bands=[[65,200]],tone_keys=[[[0,110000,29000,26000,0]] for _ in range(m.tr.row_count(4800,960))],
              noise_keys=[[[20000,21000,1000]] for _ in range(m.tr.row_count(4800,240))])
    tuned=m.compile_arm(base,s,"tune")[0]
    for voice,other in (("bass","drums"),("drum","bass")):
        name="bass" if voice=="bass" else "drums"
        assert m.compile_arm(base,s,name)[0]!=tuned
        muted={**s,voice:{**s[voice],"level":0}}
        assert m.compile_arm(base,muted,name)==m.compile_arm(base,muted,"tune")
        assert m.compile_arm(base,muted,"candidate")==m.compile_arm(base,muted,other)
    s["bass"]["level"]=s["drum"]["level"]=0
    assert m.compile_arm(base,s,"candidate")==m.compile_arm(base,s,"tune")
