"""Neutral RSH1/RDI1 capacity, canonical topology and ordered scatter controls.

These are recipe-unit predicates. Package-owner and native execution claims
belong to the ordinary reader/runtime tests once those consumers are wired.
"""
from collections import Counter
from copy import deepcopy
from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import nw06_retained_dots as dots
import nw06_retained_shell_wire as shell


@pytest.mark.parametrize('level,aliases,groups,triangles,byte_count', [
    (1,54,26,48,10848),(2,150,98,192,40832),(3,486,386,768,138784),
])
def test_shell_preserves_physical_chart_aliases_and_complete_canonical_wire(level,aliases,groups,triangles,byte_count):
    topology=shell.topology(level)
    assert (topology.aliases,topology.levels[-1].groups,topology.triangles)==(aliases,groups,triangles)
    positions,uv=shell.evaluate(level)
    assert len(positions)==len(uv)==aliases
    # Incidence IDs never become the physical position/UV vertex index space.
    assert len(set(positions))>groups
    assert sum(Counter(p for face in topology.faces for p in face).values())==triangles*2
    assert set(p for face in topology.faces for p in face)==set(range(aliases))
    raw=shell.payload(level,17,(8,1.5),61,2)
    header=shell.decode_payload(raw)
    assert len(raw)==byte_count<=shell.MAX_BYTES
    assert header[2:6]==(61,2,level,17)
    assert header[10]==16 and header[11]==16+8*level


def test_shell_rejects_resealed_order_reserved_offsets_and_face_mutations():
    raw=shell.payload(1,17,(8,1.5),61,2)
    words=list(struct.unpack('<'+'I'*(len(raw)//4),raw))
    # All mutations keep a plausible packet length and ordinary small values.
    first_stencil=words[11]
    for at in (0,1,6,7,10,11,12,14,15,16+7,first_stencil+23,words[12]):
        altered=words.copy(); altered[at]^=1
        with pytest.raises(ValueError,match='RSH1'):
            shell.decode_payload(struct.pack('<'+'I'*len(altered),*altered))
    # Swap two valid references: validation owns accumulation order, not a set.
    altered=words.copy()
    altered[first_stencil+2],altered[first_stencil+3]=altered[first_stencil+3],altered[first_stencil+2]
    with pytest.raises(ValueError,match='noncanonical'):
        shell.decode_payload(struct.pack('<'+'I'*len(altered),*altered))
    for candidate in (raw[:-4],raw+b'\0\0\0\0',bytes(shell.MAX_BYTES+4)):
        with pytest.raises(ValueError,match='RSH1'):
            shell.decode_payload(candidate)


@pytest.mark.parametrize('scales', [(0,1),(3,1),(1024,1),(8,.5),(8,65),
    (True,1),(8,False),(8,float('inf')),(8,float('nan')),(8+1e-8,1)])
def test_shell_scale_controls_reject_before_rounding_or_topology_use(scales):
    with pytest.raises(ValueError,match='RSH1'):
        shell.scale_words(scales)


@pytest.mark.parametrize('level', [0,4,True,1.0,0xffffffff])
def test_shell_depth_is_a_closed_domain(level):
    with pytest.raises(ValueError,match='RSH1'):
        shell.topology(level)


def neutral_dots():
    return dict(width=4,height=4,base_rgba8=[9,20,30,255],dots=dict(
        color0_rgba8=[12,65,123,255],color1_rgba8=[240,7,128,255],density=8192,seed=11))


def test_dots_ordered_duplicate_addresses_keep_the_later_fade_and_separate_high_products():
    image=dots.recipe(neutral_dots())
    events=list(dots.events(image))
    assert len(events)==32
    assert events[:4]==[
        (13,56773,(26920,1894,16360,32764)),
        (0,30257,(15066,4910,16100,32764)),
        (0,29995,(14950,4938,16096,32766)),
        (6,26628,(13444,5322,16064,32764)),
    ]
    # A deduplicated address stream or one fused product changes this prefix.
    last={address:color for address,fade,color in events[:3]}
    assert last[0]==(14950,4938,16096,32766)
    q=events[1][1]>>1
    fused=2*((32767*(32768-q)+32767*q)>>16)
    assert fused==32766!=events[1][2][3]
    raw=dots.payload(image,91,3)
    words=dots.decode_payload(raw)
    assert len(raw)==64 and words[2:8]==(91,3,4,4,8192,11)
    assert words[11]==32 and words[12:]==(0,0,0,0)


def test_dots_effective_count_uses_wide_product_and_one_write_floor():
    assert dots.effective_count(2,2,0)==1
    assert dots.effective_count(8,8,65536)==1024
    assert dots.effective_count(1024,1024,4)==1024
    with pytest.raises(ValueError,match='exceeds 1024'):
        dots.effective_count(1024,1024,65536)
    with pytest.raises(ValueError,match='exceeds 1024'):
        dots.effective_count(1024,1024,5)


@pytest.mark.parametrize('field,value', [('width',3),('height',8),('width',True),
    ('density',-1),('density',65537),('density',False),('seed',256),('seed',1.0)])
def test_dots_rejects_noncanonical_editor_controls(field,value):
    raw=neutral_dots()
    (raw['dots'] if field in ('density','seed') else raw)[field]=value
    with pytest.raises(ValueError,match='RDI1'):
        dots.recipe(raw)


def test_dots_exact_keys_colors_count_owner_and_reserved_words():
    original=neutral_dots()
    for key in ('unknown','version'):
        raw=deepcopy(original); raw[key]=1
        with pytest.raises(ValueError,match='RDI1'):
            dots.recipe(raw)
    for color in ([1,2,3],[1,2,3,256],[1,2,3,True]):
        raw=deepcopy(original); raw['dots']['color0_rgba8']=color
        with pytest.raises(ValueError,match='RDI1'):
            dots.recipe(raw)
    packet=dots.payload(dots.recipe(original),91,3)
    words=list(struct.unpack('<16I',packet))
    for at,value in ((0,0),(1,2),(2,0),(3,4),(7,256),(11,31),(12,1),(15,1)):
        altered=words.copy(); altered[at]=value
        with pytest.raises(ValueError,match='RDI1'):
            dots.decode_payload(struct.pack('<16I',*altered))
