from pathlib import Path
from types import SimpleNamespace
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))

import nw03_compiler as compiler
import nw20_composition as composition
import nw20_whole_film as whole
import nw21_whole_uhd_batch as batch


def test_points_cover_all_cues_and_same_cut_and_reentry_contract():
    film=composition.read(compiler.load_graph(ROOT/composition.GRAPH))
    assert len(film.clips)==len(batch.PROBES)==15
    for i,c in enumerate(film.clips):
        points=batch.PROBES[i]
        seq=batch.parity_sequence(c.start,c.end,points)
        assert 1<=len(points)<=6
        assert len(seq)==len(points)+3+bool(i)+bool(i<14)
        assert seq[0]==max(0,c.start-1)
        assert seq[-1]==points[0][0]
        assert seq[-2]==(c.end if i<14 else c.end-1)
        assert all(c.start<=t<c.end and n in (3,7) for t,n in points)


def test_all_subsets_are_independent_exact_slot_unions():
    slots={1:(0,5),2:(0,9),3:(1,8),4:(1,8),5:(2,9),6:(2,10)}
    proposals={s:(g,i,None,"") for s,(g,i) in slots.items()}
    records={s:SimpleNamespace(blob=bytes([s])) for s in slots}
    outputs={s:bytes([s,0]) for s in slots}
    modes,deltas=batch.mode_table(proposals,records,outputs)
    for m in modes:
        ids=[s for s,(g,i) in slots.items() if m["mask"]&(1<<g)]
        assert [s["id"] for s in m["slots"]]==ids
        assert m["cues"]==sum(1<<i for i in {slots[s][1] for s in ids})
        assert [(d.id,d.blob) for d in deltas if d.mode==m["mode"]]==[(s,outputs[s]) for s in ids]
    assert len(deltas)==len(slots)*4


def test_uhd_halo_matches_every_original_lane_offset_and_boundary():
    # At 3840 the original integer tap grid has spacing 2 on both axes.
    # The 20x20 halo uses exactly those clamped coordinates.
    for y0 in (0,8,1080,2152):
        for x0 in (0,8,1920,3832):
            for lane in range(64):
                x,y=lane%8,lane//8
                center=(x+6)+20*(y+6)
                for dy in range(-3,4):
                    for dx in range(-3,4):
                        k=center+2*dx+40*dy
                        assert 0<=k<400
                        old=(x0+x+2*dx,y0+y+2*dy)
                        new=(x0+k%20-6,y0+k//20-6)
                        assert old==new
                        assert tuple(max(0,min(v,b-1)) for v,b in zip(old,batch.EXTENT))==tuple(
                            max(0,min(v,b-1)) for v,b in zip(new,batch.EXTENT))


def test_native_break_alias_is_disjoint_and_gated_by_barriers():
    film=composition.read(compiler.load_graph(ROOT/composition.GRAPH))
    c=film.clips[8]
    data,scratch,shaders,frame=whole.scene_program(c,8,24,127,batch.EXTENT,partition_stack=True)
    dispatches=[dict(instruction=i,shader=batch.fields(op)[-1],entry=shaders[batch.fields(op)[-1]-127].entry_point,
                     groups=list(batch.fields(op)[:3])) for i,op in enumerate(frame) if op.opcode=="frame.dispatch"]
    pkg=SimpleNamespace(frame=frame,resources=[SimpleNamespace(resource_id=7,size_bytes=scratch)])
    assert batch.break_footprint(pkg,c,data,scratch,dispatches)=={
        "old":[99_533_488,99_567_288],"duplicate":[149_299_888,149_333_688],
        "quarter_depth":[232_243_888,236_391_088]}
    dep=dispatches[14]["instruction"]-1
    frame[dep]=whole.barrier(2)
    with pytest.raises(ValueError,match="PREPARED UAV barrier missing"):
        batch.break_footprint(pkg,c,data,scratch,dispatches)


def test_ordinary_route_and_historical_collector_do_not_enable_new_mode():
    cmake=(ROOT/"CMakeLists.txt").read_text(encoding="utf-8")
    main=(ROOT/"src/cube/main.cpp").read_text(encoding="utf-8")
    assert "NW21_WHOLE_UHD_BATCH" not in cmake
    assert '#ifdef NW21_WHOLE_UHD_BATCH\n#include "whole_uhd_batch.inl"' in main
    assert "whole_uhd_batch" not in (ROOT/"tools/run-nw21-probes.ps1").read_text(encoding="utf-8")
