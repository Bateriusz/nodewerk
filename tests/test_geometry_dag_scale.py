import pytest
from test_film_scene_scalability import scaled
import geometry_dag as dag
import nw13_geometry as geom
import nw13_scene as scenes
from dataclasses import replace


def node(i,op,params,children=()):
    return {"id":str(i),"operator":"nw.geom."+op,"parameters":params,"children":list(children),"version":"1.0.0"}


def test_deep_shared_dag_and_huge_lattice_are_not_expanded():
    sphere=node(0,"sphere",{"radius":.25})
    repeated=node(1,"repeat",{"counts":[700,701,1],"spacing":[1,2,1]},[sphere])
    last=repeated
    for i in range(600):
        last=node(i+2,"translate",{"offset":[.001,0,0]},[last])
    # Two references to the same 601-node chain remain two references.
    tree=node("all","union",{},[last,last])
    ordered=dag.postorder(tree,lambda n:n["children"],id)
    p=dag.prepare(tree,ordered,{})
    assert p.stats["nodes"]==603 and p.stats["depth"]==602
    assert p.stats["generated_primitives"]==2*700*701 and p.stats["memory_bytes"]<1024*1024
    assert p.bounds.minimum[0]==pytest.approx(-350.25+.6)
    assert geom.evaluate_node(repeated,(-350,700,0))==-.25
    assert geom.evaluate_node(repeated,(349, -700, .25))==0
    assert geom.evaluate_node(repeated,(400,0,0))==pytest.approx(50.75)
    with pytest.raises(geom.GeometryError,match="requires.*available"):
        dag.prepare(tree,ordered,{"max_memory_bytes":1024})
    last["children"]=[tree]
    with pytest.raises(geom.GeometryError,match="cycle"):
        dag.postorder(tree,lambda n:n["children"],id)

    for spacing in ([0,1,1],[-1,1,1],[1,1,0],[1e-7,1,1],[1,1e7,1]):
        malformed=node("bad","repeat",{"counts":[2,1,1],"spacing":spacing},[sphere])
        for operation in (lambda:dag.prepare(malformed,[sphere,malformed],{}),
                          lambda:geom.evaluate_node(malformed,(0,0,0)),
                          lambda:geom.bounds_node(malformed)):
            with pytest.raises(geom.GeometryError,match="repeat spacing"):
                operation()

    import struct,math
    import nw13_film as film
    f32=lambda v:struct.unpack("<f",struct.pack("<f",v))[0]
    assert math.floor(f32(f32(1+2**23)+.5))-2**23==2
    for count in (1,2,3,2**24-1,2**24):
        wide=node("wide","repeat",{"counts":[count,1,1],"spacing":[1,1,1]},[sphere])
        assert dag.prepare(wide,[sphere,wide],{}).stats["generated_primitives"]==count
        code=film._sdf(wide,{"0":"sphere"},production=True)
        assert "precise float3 q=clamp(p/" in code and "cell+=step(0.5,q-cell)" in code
        assert "floor(p.x/" not in code
        lo,hi=-(count//2),count-1-count//2
        for position in (lo-1,lo,lo+.5,-1.5,-1,-.5,0,.5,1,1.5,hi-.5,hi,hi+1):
            q=f32(min(hi,max(lo,f32(position))))
            lower=math.floor(q)
            cell=f32(lower+int(f32(q-lower)>=.5))
            assert geom.evaluate_node(wide,(position,0,0))==pytest.approx(
                abs(f32(f32(position)-cell))-.25)
    assert geom.evaluate_node(wide,(1,0,0))==-.25


def test_iterative_logical_parent_chain_and_cycle():
    graph,root=scaled(65)
    import json
    scene=json.loads(root.params["scene"][0])
    obj=scene["objects"][0]
    scene["objects"]=[dict(obj,id=f"bone{i}",parent=f"bone{i-1}" if i else None,
                           transform={"position":[.25,0,0]}) for i in range(101)]
    s=scenes.compile_scene(scene)
    assert scenes.object_world_position(s,"bone100",1)==(25.25,0,0)
    import film_resources
    assert set(film_resources.frame_work(s).values())=={1}  # one collapsed static span
    scene["objects"][0]["parent"]="bone100"
    with pytest.raises(scenes.SceneError,match="cycle"):scenes.compile_scene(scene)


def test_standalone_admission_and_depth_are_not_legacy_proof_limits(monkeypatch):
    leaf=node(0,"sphere",{"radius":.5})
    nested=leaf
    for i in range(1200):nested=node(i+1,"translate",{"offset":[.001,0,0]},[nested])
    p=geom.prepare({"format":"nw13.geometry","schema_version":1,"root":nested})
    assert p.stats["nodes"]==1201 and p.evaluate((1.2,0,0))==pytest.approx(-.5)
    union=node("many","union",{},[leaf for _ in range(20)])
    q=geom.prepare({"format":"nw13.geometry","schema_version":1,"root":union})
    assert q.stats["nodes"]==2 and q.evaluate((.5,0,0))==0

    calls=0
    old=geom.AABB.union
    def count_union(a,b):
        nonlocal calls
        calls+=1
        return old(a,b)
    monkeypatch.setattr(geom.AABB,"union",count_union)
    leaves=[node(i,"sphere",{"radius":.125+i/4096}) for i in range(1024)]
    for op in ("union","library"):
        calls=0; root=node("all",op,{},leaves)
        q=dag.prepare(root,[*leaves,root],{})
        assert calls==len(leaves)-1
        assert q.bounds.maximum[0]==.125+1023/4096

def test_dynamic_transform_budget_counts_every_leaf_ancestor_and_binary_search():
    import json
    import nw13_film as film
    g,r=scaled(64);src=json.loads(r.params["scene"][0]);settings=json.loads(r.params["production"][0])
    keys=[{"tick":i*1024,"value":[0,0,0],"interpolation":"linear"} for i in range(17)]
    for o in src["objects"]:
        o["tracks"]=[{"channel":"transform.position","value_type":"vec3","keys":keys}]
    r.params["scene"]=[json.dumps(src)]
    _,_,flat=film.admit_film(g,r)
    # One frame step, two endpoint comparisons, ceil(log2(17)) probes.
    per=1+2+5
    assert flat["candidate_frame_iterations"]==64*per and flat["max_hit_frame_iterations"]==per
    for i,o in enumerate(src["objects"][1:]):o["parent"]=src["objects"][i]["id"]
    r.params["scene"]=[json.dumps(src)]
    _,_,deep=film.admit_film(g,r)
    assert deep["candidate_frame_iterations"]==sum(range(1,65))*per and deep["max_hit_frame_iterations"]==64*per
    assert deep["work_units"]>flat["work_units"]
    settings["rendering"]["resource_budget"]={"max_pixel_iterations":flat["work_units"]}
    r.params["production"]=[json.dumps(settings)]
    with pytest.raises(ValueError,match="worst pixel traversal iterations: requires .* available"):film.admit_film(g,r)
