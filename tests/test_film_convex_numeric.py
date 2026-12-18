"""Neutral directed admission contracts; no authored production fixtures."""
from dataclasses import replace
from fractions import Fraction as Q
from pathlib import Path
from types import SimpleNamespace
import struct
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import film_convex_fields as convex
import film_convex_numeric as numeric
import nw13_geometry as geometry
from nw13_scene import Scene, SceneObject, TypedTrack, TrackKey


def recipe(name,op,parameters=None,*children):
    return {"id":name,"operator":"nw.geom."+op,"parameters":parameters or {},"children":list(children)}


def curve(channel,values,interpolation="linear"):
    return TypedTrack(channel,"vec3",tuple(TrackKey(i*100,tuple(v),interpolation) for i,v in enumerate(values)))


def fixture(root=None,nodes=(),objects=None,*,epsilon=.0015,distance=20,bounces=0):
    root=root or recipe("box","box",{"half_extents":(1,1,1)})
    recipes={n["id"]:n for n in (*nodes,root)}
    budget=geometry.Budget(max_evaluation_steps=4*1024*1024)
    field=convex.construct(root["id"],recipes,budget)
    objects=objects or [SceneObject("object",root["id"],"material",None)]
    scene=Scene(1000,{o.id:o for o in objects},{},{},(),(),(),(-100,-100,-100),(100,100,100),{})
    bounds={root["id"]:geometry.bounds_node(root)}
    rendering={"epsilon":epsilon,"max_distance":distance,"reflection_bounces":bounces}
    return {root["id"]:field},recipes,bounds,scene,rendering,budget


def certify(args,*,portable=True):
    fields,recipes,bounds,scene,rendering,budget=args
    return numeric.certify(fields,recipes,bounds,scene,rendering,budget=budget,portable=portable)


def test_static_matrix_actual_words_and_outward_scale_interval():
    args=fixture(objects=[SceneObject("a","box","material",None,scale=(.25,2,.5))])
    fields,report=certify(args)
    field=fields["box"]
    # Independent diagonal inverse: singular values .5, 2 and 4.
    assert 0<field.scale_min<.5<4<field.scale_max
    assert report["roots"]["box"]["field_residual"] < .0015
    assert all(a>b for a,b in zip(report["roots"]["box"]["coordinate_padding"],report["roots"]["box"]["slab_error"]))
    assert report["proof"]["work"] < args[-1].max_evaluation_steps
    assert report["proof"]["peak_bytes"] < args[-1].max_memory_bytes


@pytest.mark.parametrize("portable",[False,True])
def test_static_hierarchy_follows_actual_cached_contraction(portable):
    parent=SceneObject("parent","box","material",None,position=(2,3,4),rotation=(0,0,45),scale=(2,2,2))
    child=SceneObject("child","box","material","parent",position=(1,0,0),rotation=(90,0,0),scale=(.5,.5,.5))
    args=fixture(objects=[child,parent])
    fields,report=certify(args,portable=portable)
    # The parent's inverse has norm .5; child's world inverse is orthogonal.
    assert fields["box"].scale_min < .5
    assert fields["box"].scale_max > 1
    assert report["roots"]["box"]["normal_component_bound"] < 2**120
    assert report["roots"]["box"]["inverse_norm_upper"] >= 3**.5


def test_cached_large_turn_does_not_inherit_native_trig_domain():
    args=fixture(objects=[SceneObject("a","box","material",None,rotation=(45000,0,0))])
    fields,_=certify(args)
    assert fields["box"].scale_min < 1 < fields["box"].scale_max


@pytest.mark.parametrize("scale",[(1,1,1),(-1,2,.5),(.1,1,.5)])
def test_tracked_flat_native_domains_include_ideal_scale_extrema(scale):
    rotation=curve("transform.rotation",[(0,0,0),(270,450,720)])
    obj=SceneObject("a","box","material",None,scale=scale,tracks={rotation.channel:rotation})
    fields,_=certify(fixture(objects=[obj]))
    field=fields["box"]
    assert field.scale_min < 1/max(map(abs,scale))
    assert field.scale_max > 1/min(map(abs,scale))


def test_animated_parent_composes_only_actual_cached_jumps():
    move=curve("transform.position",[(0,0,0),(1,2,3)],"smoothstep")
    parent=SceneObject("p","box","material",None,scale=(2,2,2),tracks={move.channel:move})
    middle=SceneObject("m","box","material","p",scale=(.5,.5,.5))
    child=SceneObject("c","box","material","m",rotation=(0,90,0))
    fields,report=certify(fixture(objects=[child,middle,parent]))
    assert fields["box"].scale_min < .5
    assert fields["box"].scale_max > 1
    assert report["proof"]["visits"] < 100


def test_scale_track_and_reflection_norm_recurrence_are_conservative():
    track=curve("transform.scale",[(1,2,1),(.5,1,2)],"smoothstep")
    obj=SceneObject("a","box","material",None,tracks={track.channel:track})
    args=fixture(objects=[obj],bounces=3)
    fields,report=certify(args)
    assert fields["box"].scale_min < .5
    assert fields["box"].scale_max > 2
    lo,hi=report["proof"]["world_ray_norm"]
    assert lo < 1-32*2**-24 and hi > 1+32*2**-24


def test_unselected_unrelated_native_pose_is_not_newly_admitted():
    turns=curve("transform.rotation",[(0,0,0),(36000,0,0)])
    other=SceneObject("unselected","other","material",None,tracks={turns.channel:turns})
    args=fixture(objects=[SceneObject("a","box","material",None),other])
    fields,_=certify(args)
    assert set(fields)=={"box"}


@pytest.mark.parametrize("scale",[2.0**-41,2.0**61])
def test_unsafe_local_scale_domain_rejects(scale):
    args=fixture(objects=[SceneObject("a","box","material",None,scale=(scale,scale,scale))])
    with pytest.raises(ValueError,match="(scale|normalization|singular)"):
        certify(args)


def test_tracked_scale_cancellation_and_native_argument_domain_reject():
    scale=curve("transform.scale",[(1,1,1),(1e-10,1,1)])
    obj=SceneObject("a","box","material",None,tracks={scale.channel:scale})
    with pytest.raises(ValueError,match="scale"):
        certify(fixture(objects=[obj]))
    rotation=curve("transform.rotation",[(0,0,0),(36000,0,0)])
    obj=SceneObject("a","box","material",None,tracks={rotation.channel:rotation})
    with pytest.raises(ValueError,match="sin/cos"):
        certify(fixture(objects=[obj]))


def test_huge_reflection_count_is_rejected_without_per_bounce_expansion():
    with pytest.raises(ValueError,match="reflection recurrence"):
        certify(fixture(bounces=0xfffffffe))


def test_coordinate_padding_uses_exact_rounded_leaf_support():
    box=recipe("box","box",{"half_extents":(.001,1,1)})
    root=recipe("scaled","scale",{"scale":(100000,1,1)},box)
    args=fixture(root,(box,),epsilon=.000096,distance=.1)
    field=args[0]["scaled"]
    normal=Q(convex.canonical(Q(1,100000)))
    offset=Q(convex.canonical(.001))
    # The source support is 100; this residual is in leaf plane units.
    plane_error=abs(normal*100-offset)
    axis_movement=abs(offset/normal-100)
    assert field.bounds[1][0]==offset/normal
    assert axis_movement > 100000*plane_error
    assert plane_error < Q(args[4]["epsilon"])
    with pytest.raises(ValueError,match="coordinate padding"):
        certify(args)


def test_long_cancellation_domain_rejects_without_a_nominal_ray_sample():
    box=recipe("box","box",{"half_extents":(1,1,1)})
    root=recipe("translated","translate",{"offset":(100000,0,0)},box)
    with pytest.raises(ValueError,match="coordinate padding"):
        certify(fixture(root,(box,)))


def test_source_transform_discrepancy_is_part_of_residual():
    args=fixture()
    args[1]["box"]["parameters"]={"half_extents":(1.002,1,1)}
    # The stale canonical plan is still geometrically finite and padded.
    # Source-to-canonical mismatch must fail, rather than only testing wire.
    with pytest.raises(ValueError,match="source/canonical endpoint residual"):
        certify(args)


def test_normal_primitive_overflow_rejects_even_when_attenuated_field_is_small():
    box=recipe("box","box",{"half_extents":(1,1,1)})
    nodes=[box];root=box
    for i in range(5):
        root=recipe("s"+str(i),"scale",{"scale":(1e-6,1e-6,1e-6)},root)
        nodes.append(root)
    with pytest.raises(ValueError,match=r"finite 2\^120 operation domain"):
        certify(fixture(root,tuple(nodes[:-1])))


def test_closed_shared_face_and_static_empty_bound_remain_distinct():
    box=recipe("box","box",{"half_extents":(1,1,1)})
    left=recipe("left","translate",{"offset":(-1,0,0)},box)
    right=recipe("right","translate",{"offset":(1,0,0)},box)
    root=recipe("root","intersection",{},left,right)
    fields,report=certify(fixture(root,(box,left,right)))
    assert not fields["root"].empty and not report["roots"]["root"]["empty"]
    right=recipe("right","translate",{"offset":(1.001,0,0)},box)
    root=recipe("root","intersection",{},left,right)
    # An empty intersection has no ordinary Bounds object.  Keep the former
    # padded envelope: construction already proves exact static emptiness.
    args=list(fixture(recipe("root","intersection",{},left,recipe("right","translate",{"offset":(1,0,0)},box)),
                      (box,left,recipe("right","translate",{"offset":(1,0,0)},box))))
    args[1]={n["id"]:n for n in (box,left,right,root)}
    args[0]={"root":convex.construct("root",args[1],args[-1])}
    fields,report=certify(args)
    assert fields["root"].empty and report["roots"]["root"]["empty"]
    assert report["roots"]["root"]["field_residual"] < .0015
    # A stale empty wire plan cannot erase a newly expanded authored solid.
    args[1]["box"]["parameters"]={"half_extents":(1.01,1,1)}
    with pytest.raises(ValueError,match="source/canonical endpoint residual"):
        certify(args)


def test_unchanged_shader_literal_words_are_used(monkeypatch):
    import nw13_film
    args=fixture(distance=20,epsilon=.0015)
    actual=nw13_film._literal
    monkeypatch.setattr(nw13_film,"_literal",lambda v:"21.0" if v==20 else actual(v))
    _,report=certify(args)
    assert report["proof"]["world_ray_limit"]==21
    assert report["roots"]["box"]["local_ray_limit"]>21
    monkeypatch.setattr(nw13_film,"_literal",lambda v:"1.0e-8" if v==.0015 else actual(v))
    with pytest.raises(ValueError,match="unchanged epsilon"):
        certify(args)


def test_actual_geometry_budget_is_shared_with_construction_and_proof():
    args=list(fixture())
    args[-1]=replace(args[-1],max_evaluation_steps=args[0]["box"].rational_work+10)
    with pytest.raises(ValueError,match="geometry memory/evaluation budget"):
        certify(args)
    args=list(fixture())
    args[-1]=replace(args[-1],max_memory_bytes=args[0]["box"].construction_bytes)
    with pytest.raises(ValueError,match="geometry memory/evaluation budget"):
        certify(args)


def test_host_proof_storage_is_distinct_from_serialized_blob_ceiling():
    args=list(fixture())
    original,baseline=certify(args)
    # A retained conservative storage charge may exceed a serialized field
    # ceiling without changing the field or any arithmetic certificate.
    args[0]={"box":replace(args[0]["box"],construction_bytes=numeric.MAX_BLOB_BYTES+1024)}
    args[-1]=replace(args[-1],max_memory_bytes=16*1024*1024)
    fields,report=certify(args)
    assert numeric.MAX_BLOB_BYTES < report["proof"]["peak_bytes"] < args[-1].max_memory_bytes
    assert fields["box"].planes==original["box"].planes
    assert report["roots"]==baseline["roots"]
    args[-1]=replace(args[-1],max_memory_bytes=numeric.MAX_BLOB_BYTES)
    with pytest.raises(ValueError,match="geometry memory/evaluation budget"):
        certify(args)


def test_larger_authored_budget_cannot_bypass_finite_host_proof_ceiling():
    p=numeric._Proof({},geometry.Budget(max_memory_bytes=2*numeric.MAX_PROOF_MEMORY_BYTES),{})
    # reserve charges prospective storage before any corresponding allocation.
    p.reserve(numeric.MAX_PROOF_MEMORY_BYTES)
    with pytest.raises(ValueError,match="geometry memory/evaluation budget"):
        p.reserve(1)


def test_scene_byte_policy_still_limits_proof_visits():
    p=numeric._Proof({},geometry.Budget(),{"resource_budget":{"max_scene_bytes":numeric.table.KEY.size}})
    p.visit()
    with pytest.raises(ValueError,match="proof visits exceed the existing scene-byte budget"):
        p.visit()


def test_media_trace_limit_uses_its_actual_bit_literal(monkeypatch):
    import film_media
    args=fixture(distance=20)
    args[3].film_media=SimpleNamespace(distance=25.)
    _,report=certify(args)
    assert report["proof"]["world_ray_limit"]==25
    monkeypatch.setattr(film_media,"shader_literal",lambda v:"asfloat(0x42000000u)")
    _,report=certify(args)
    assert report["proof"]["world_ray_limit"]==32
    monkeypatch.setattr(film_media,"shader_literal",lambda v:"asfloat(0x7f800000u)")
    with pytest.raises(ValueError,match="nonfinite media"):
        certify(args)


def test_directed_root_and_portable_trig_enclose_independent_exact_values():
    p=numeric._Proof({},geometry.Budget(max_evaluation_steps=4*1024*1024),{})
    for x in (Q(2),Q(1,3),Q(1,2**126),Q(2**100)+Q(1,3)):
        r=p.value(x).sqrt()
        assert r.lo*r.lo<=x<=r.hi*r.hi
        assert r.hi-r.lo<=Q(1,2**192)
    sine,cosine=numeric._sincos(p,Q(30),numeric._pi(p))
    assert sine.lo<=Q(1,2)<=sine.hi
    assert cosine.lo*cosine.lo<=Q(3,4)<=cosine.hi*cosine.hi
    # Huge integral turns reduce exactly before any multiplication by pi.
    same=numeric._sincos(p,Q(30+360*10**30),numeric._pi(p))
    assert same==(sine,cosine)


def test_outward_binary32_endpoints_do_not_double_round():
    midpoint=1+Q(1,2**24)
    below=midpoint-Q(1,2**200);above=midpoint+Q(1,2**200)
    assert numeric._outward32(below,False)==1
    assert numeric._outward32(above,False)==1
    assert numeric._outward32(below,True)==struct.unpack("<f",struct.pack("<I",0x3f800001))[0]
    assert numeric._outward32(above,True)==struct.unpack("<f",struct.pack("<I",0x3f800001))[0]
