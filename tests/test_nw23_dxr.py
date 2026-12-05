"""Portable exact binding and real offline DXIL checks for the NW-23 arm."""
from dataclasses import replace
from pathlib import Path
import math
import shutil
import struct
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import nw03_compiler as compiler
import nw13_film
import nw23_dxr as dxr
import nw23_ray_sources as rays
from test_nw13_film_partition import pack, shot


def test_spatial_cut_boxes_bind_the_exact_authored_subtree_ranges():
    import film_partition
    p=film_partition.parse(pack([(1.,0.,0.,0.,1,2),(0.,1.,0.,0.,-1,-1),(0.,0.,1.,0.,-1,-1)]),4096)
    boxes,words=rays.fine_cut_boxes(p)
    assert words==(0x2ffff,0x10000,0x20001)
    assert boxes[0][3]<.01 and boxes[0][0]>-.01
    assert boxes[1][3]<.01<=boxes[2][3] and boxes[2][0]>-.01
    assert rays.fine_cut_boxes(replace(p,replicas=(32,1,1)))==((),())


def test_hint_source_preserves_complete_partition_and_deterministic_hit_work():
    d,r=shot(masked=True)
    (admission,_,_)=nw13_film.admit_film(d,r)
    p=admission[3].film_surfaces["partition"]
    native=nw13_film.emit(d,r,entry_point="CSMain")
    optional=rays.specialize_fine_trace(native,p,rays.fine_cut_boxes(p)[1])
    assert "query.TraceRayInline(objectBounds" in optional
    assert "CommitProceduralPrimitiveHit" not in optional
    assert "const bool qualified=nw23ProofDomain(o,d,low,candidateEnd);" in optional
    assert "if(qualified && !nw23AnyCut(uint(node),cutBins))continue;" in optional
    assert "if(a>b || a>hit.distance)continue;" in optional
    assert "replica,1u+uint(node),t" in optional
    assert "if(masked && !surfaceCoverage(worldHit,tick,tinted))return;" in optional
    assert "if(links.y>=0)" in optional and "if(links.x>=0)" in optional


def test_sidecar_rejects_mismatched_sha_unordered_ranges_box_and_shader_bytes(monkeypatch):
    common=b"exact authoritative common program"
    cases=[dict(index=0,begin=0,end=100,boxes=[(-1.,-1.,-1.,1.,1.,1.)],ray_slots=[1]),
           dict(index=1,begin=100,end=200,boxes=[(-.5,-.5,-.5,.5,.5,.5)],ray_slots=[8,13])]
    # Unit-test the framing independently; the next test runs real offline DXC.
    monkeypatch.setattr(compiler,"validate_dxil_container",
        lambda b,**_k: dict(shader_model="cs_6_5",is_test_container=False,feature_flags=dxr.RAY_TIER_1_1 if b[:4]==b"DXBC" else 0))
    shaders=[(1,0,b"DXBC0001"),(8,1,b"DXBC0008"),(13,1,b"DXBC0013")]
    raw=dxr.pack_sidecar(common,cases,shaders)
    assert dxr.inspect_sidecar(raw,common)[0]==[(0,100,0,1,0,0),(100,200,1,1,0,0)]
    with pytest.raises(ValueError,match="Common SHA"):
        dxr.inspect_sidecar(raw,common+b"x")
    with pytest.raises(ValueError,match="inventory"):
        dxr.inspect_sidecar(raw+b"x",common)
    for offset,value in ((dxr.HEADER.size+dxr.CUE.size,101), # hole between cues
                         (dxr.HEADER.size+2*dxr.CUE.size+8,1), # unbound first DXIL offset
                         (dxr.HEADER.size+2*dxr.CUE.size+3*dxr.ROW.size,0x7fc00000)): # NaN AABB
        bad=bytearray(raw)
        struct.pack_into("<I",bad,offset,value)
        with pytest.raises(ValueError):
            dxr.inspect_sidecar(bytes(bad),common)
    with pytest.raises(ValueError,match="unbound"):
        dxr.pack_sidecar(common,cases,shaders+[(14,1,b"DXBC0014")])
    cases[0]["boxes"]=[(-1.,-1.,-1.,1.,1.,math.inf)]
    with pytest.raises(ValueError,match="finite"):
        dxr.pack_sidecar(common,cases,shaders)


def test_real_inline_shader_requires_ray_query_and_cs65_when_dxc_available(tmp_path):
    exe=shutil.which("dxc")
    if not exe:
        return # The linked Windows candidate always executes real pinned DXC.
    d,r=shot()
    (admission,_,_)=nw13_film.admit_film(d,r)
    p=admission[3].film_surfaces["partition"]
    generated,issues=compiler.lower_to_fused_hlsl(d)
    assert len(generated)==1 and not issues
    shader=replace(generated[0],target="cs_6_5",hlsl=rays.specialize_fine_trace(generated[0].hlsl,p,rays.fine_cut_boxes(p)[1]))
    compiled=compiler.compile_generated_shader(shader,tmp_path/"ray.dxil",dxc_executable=exe,
                allow_unpinned_dxc=True,qualified_shader_model="cs_6_5")
    assert compiled["validation"]["feature_flags"] & dxr.RAY_TIER_1_1
    cases=[dict(index=0,begin=0,end=100,boxes=[(-1.,-1.,-1.,1.,1.,1.)],ray_slots=[1])]
    raw=dxr.pack_sidecar(b"common",cases,[(1,0,compiled["blob"])])
    assert dxr.inspect_sidecar(raw,b"common")[1][0]["dxil_sha256"]==dxr.digest(compiled["blob"])
