"""AB-only opt-in scope and necessary-condition proof with binary32 leaf slabs."""
from ctypes import c_float
from math import inf, isnan
from pathlib import Path
from random import Random
import struct
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
sys.path.insert(0,str(ROOT/"tools/ci"))
import nw21_post_ab_row as row
import nw21_probe_delivery as delivery


def test_only_ab_partition_loop_and_shared_slabs_change():
    film=row.composition.read(row.compiler.load_graph(row.ROOT/row.composition.GRAPH))
    packed,_,entries,frame=row.post.program(film,row.CUE)
    assert row.CUE.primary==169 and row.CUE.instruction==636 and packed and frame
    old=entries[0].hlsl
    new=row.candidate(old)
    start=old.index("bool tracePartition(")
    assert new[:start]==old[:start]
    after=old.index("bool traceObject(")
    assert new[new.index("bool traceObject("):]==old[after:]
    tie_and_mask=old[old.index("void partitionConsider("):start]
    assert "t==hit.distance" in tie_and_mask and "surfaceCoverage" in tie_and_mask
    traversal=old[old.index("        float entry="):after]
    assert traversal[traversal.index("            if(a>entry)"):traversal.rindex("\n    }\n    return found;")] in new
    assert "if(boundedY && ordered && (rowLow>rowHigh || rowLow>hit.distance))continue;" in new
    with pytest.raises(ValueError,match="2x2x2 layout"):
        row.candidate(old.replace("partitionRepeats=uint3(2,2,2)","partitionRepeats=uint3(2,1,4)"))


def f32(x):
    return c_float(x).value


def value(bits):
    return struct.unpack("<f",struct.pack("<I",bits))[0]


def slab(origin,direction,cell):
    shifted=f32(origin-(cell-.5))
    if direction==0:
        return (inf if abs(shifted)>.5 else -inf),inf
    a=f32(f32(-.5-shifted)/direction)
    b=f32(f32(.5-shifted)/direction)
    # DXIL min/max are numeric for the admitted inputs in the proof.
    return min(a,b),max(a,b)


def visits(o,d,begin,end,best):
    """Transport shader order and count of eligible actual leaf comparisons."""
    def interval(axes):
        return max(begin,*(axis[0] for axis in axes)),min(end,*(axis[1] for axis in axes))
    def passes(a,b):
        return a<=b and not a>best
    leaf_ids=[]
    row_candidates=[]
    for i in range(4):
        x=(i%2)^(d[0]<0)
        z=(i//2)^(d[2]<0)
        slabs=slab(o[0],d[0],x),slab(o[2],d[2],z)
        valid=abs(o[1])<=2**32 and (d[1]==0 or 2**-32<=abs(d[1])<inf)
        bounds=interval(slabs)
        skip=valid and all(not isnan(v) for v in (*slabs[0],*slabs[1],begin,end,best)) and (
            bounds[0]>bounds[1] or bounds[0]>best)
        for j in range(2):
            y=j^(d[1]<0)
            ident=y+2*(x+2*z)
            explicit=[slab(k,l,n) for k,l,n in zip(o,d,(x,y,z),strict=True)]
            if passes(*interval(explicit)):
                leaf_ids.append(ident)
                if not skip:
                    row_candidates.append(ident)
    return leaf_ids,row_candidates


@pytest.mark.parametrize("origin,direction,begin,end,best,expected",[
    ((0,-2,0),(0,1,-0.),0,4,4,[0,1,2,3,4,5,6,7]),
    ((0,2,0),(-0.,-1,0),0,4,4,[1,0,3,2,5,4,7,6]),
    ((0,-2,0),(0,1,0),1,4,1,[0,2,4,6]), # exact covered-hit tie remains live
    ((-2,.25,-2),(1,0,1),0,1,1,[1]),   # corner grazing at exclusive ray end still visits original leaf
    ((1,-2,1),(0.,1,-0.),0,4,4,[6,7]),
    ((value(0x3f800001),-2,1),(0,1,0),0,4,4,[]), # one FP32 step outside the face
    ((0,-2,0),(0,value(1),0),0,4,4,[]),          # tiny nonzero Y: guard disabled
],ids=["seam-positive","seam-negative","covered-tie","grazing-end","parallel-edge","outside-next","tiny-y"])
def test_seam_grazing_zero_end_and_original_order(origin,direction,begin,end,best,expected):
    leaves,candidate=visits(origin,direction,begin,end,best)
    assert leaves==candidate==expected


def test_ordered_finite_binary32_fuzz_keeps_current_covered_hit_and_ties():
    rng=Random(7273384)
    near=(0.,-0.,value(1),-value(1),-.5,.5,-1.,1.)
    for _ in range(4000):
        o=tuple(rng.choice(near) if rng.randrange(3)==0 else f32(rng.uniform(-8,8)) for i in range(3))
        d=tuple(rng.choice(near) if rng.randrange(3)==0 else f32(rng.uniform(-3,3)) for i in range(3))
        begin=rng.choice((0.,.5,1.))
        end=rng.choice((1.,2.,10.))
        current=rng.choice((begin,end,f32(rng.uniform(begin,end))))
        leaves,candidate=visits(o,d,begin,end,current)
        assert leaves==candidate,(o,d,begin,end,current,leaves,candidate)


@pytest.mark.parametrize("mutation",["", "empty", "wrong_device", "different", "unpaired", "missing", "not_exact"])
def test_warp_gate_accepts_only_native_nonempty_equivalent_controls(mutation):
    head=f"tick:7273384 vendor:1414 device:008c driver:exact fp32_image_sha256:{'a'*64} fp32_normals_sha256:{'b'*64}"
    rows=[f"NW21_POST_PRIMARY_ARM=mode:{name} {head}" for name in row.MODES]
    rows.append("NW21_POST_AB_ROW_WARP=cue:c_post_ab tick:7273384 canvas:3840x2160 "
                "strip:3840x128 ordinary_hits:491520 row_hits:491520 exact:1")
    if mutation:
        if mutation=="empty": rows[2]=rows[2].replace("491520","0")
        if mutation=="wrong_device": rows[0]=rows[0].replace("008c","2c05")
        if mutation=="different": rows[1]=rows[1][:-1]+"d"
        if mutation=="unpaired": rows[2]=rows[2].replace("row_hits:491520","row_hits:491519")
        if mutation=="missing": rows.pop(0)
        if mutation=="not_exact": rows[2]=rows[2].replace("exact:1","exact:0")
        with pytest.raises(ValueError,match="[Aa][Bb] row software"):
            delivery.post_ab_row_warp_result("\n".join(rows))
    else:
        observed=delivery.post_ab_row_warp_result("\n".join(rows))
        assert observed["exact"] and observed["row_hits"]==491520

def test_pr_only_warp_gate_precedes_optional_archive():
    ci=(ROOT/".github/workflows/ci.yml").read_text()
    start=ci.index("    - name: Validate and stage the optional NW-21 fused AB replica rows")
    end=ci.index("    - name: Export targeted native ray diagnostic",start)
    block=ci[start:end]
    assert block.count("github.event.pull_request.number == 70")==2
    assert block.count("github.event.pull_request.head.repo.full_name == github.repository")==2
    assert block.index("--post-ab-row --dxc")<block.index("name: the-cube-nw21-post-ab-row-")
    build=Path(delivery.__file__).read_text().split("def build_post_ab_row(",1)[1].split("def post_primary_warp_result(",1)[0]
    assert build.index("result.check_returncode()")<build.index("post_ab_row_warp_result(result.stdout)")<build.index("publish_delivery(")
    assert "profile-post-ab-row" not in build
