"""Portable controls for the pinned NW-19 semantic evidence, not a WZ4 runtime."""
from copy import deepcopy
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))

from nw19 import clock, fidelity, reference_eval as e


def _report():
    return json.loads(fidelity.OUTPUT.read_bytes())


def test_visual_closures_cross_match_cues_and_canonical_assets():
    report=_report()
    records=report["records"]
    project=fidelity.ROOT/"productions/nw19"
    sha=lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    cue=project/"the-cube.cues.json"
    assert report["nodewerk_inputs"]=={"cues_sha256":sha(cue),
        "scene_sha256":sha(project/"the-cube.scene.json"),
        "graph_sha256":sha(project/"the-cube.nwgraph")}
    assert report["source_revision"]=="8c8f82c2ae01133370e649bbc05916e7aceecadd"
    assert report["source_sha256"]=="f9fec3ac2cabe5864d2a195e37494a17e8cd9fc0b255d00f85b89a2811e65197"
    assert report["catalogue_sha256"]==sha(fidelity.CATALOGUE)
    assert fidelity.encode(report)==fidelity.OUTPUT.read_bytes()
    assert len(report["clips"])==15
    flags=[];reachable=set()
    for c,expected in zip(report["clips"],json.loads(cue.read_bytes())["visual"],strict=True):
        assert c["id"]==expected["id"]==c["nodewerk"]["camera"]
        assert c["clip"]==expected["reference"]==c["nodes"][0]
        assert c["nodewerk"]["state"]["in_shot_behavior"]=="unverified approximation"
        walked=set();todo=[c["clip"]]
        while todo:
            k=todo.pop()
            if k not in walked:
                walked.add(k)
                todo.extend(edge["producer"] for edge in records[k]["inputs"])
        assert walked==set(c["nodes"]) and len(walked)==len(c["nodes"])
        reachable|=walked
        clip=records[c["clip"]]["stored"]
        assert clip["enabled"]==clip["flags"]==1 and clip["render_pass"]==0 and clip["track"]==5
        a,b=expected["start_beat"],expected["end_beat"]
        assert clip["start_beat"]==a and clip["duration_beats"]==b-a
        assert e.child_time(clip,Fraction(a))==clip["child_start"]
        assert e.child_time(clip,Fraction(b)) is None
        assert (clock.at_beat(a),clock.at_beat(b))==(expected["start_tick"],expected["end_tick"])
        flags.append(c["witnesses"][0]["field"]["flags"])
        for sample in c["witnesses"]:
            assert a<sample["beat"]<b
            assert sample["child_time"]==pytest.approx(e.child_time(clip,sample["beat"]),abs=2e-12)
    assert reachable==records.keys() and len(reachable)==346
    assert sum(bool(row["word_layout"]) for row in records.values())==142
    assert flags==[6,14,6,5,14,14,53,14,30,14,14,14,6,13,39]


def test_visual_witnesses_preserve_affine_time_missing_inputs_and_ordered_links():
    report=_report()
    rows=report["records"]
    shots={row["id"]:row for row in report["clips"]}
    assert [row["producer"] for row in rows["p09/s026"]["inputs"]]==[
        "p09/s018","p09/s020","p09/s063","p09/s017","p09/s029"]
    assert rows["p09/s017"]["inputs"][0]["implicit_conversion"]=="Mesh to RenderMesh"
    assert rows["p09/s029"]["inputs"][0]=={"producer":"p06/s031","slot":0,"binding":"named",
        "serialized_selector":1,"declared_kind":"AnyType","resolved_store":"p06/s031"}
    assert shots["lattice_b"]["source"]["post_order"]==["p09/s065","p09/s021"]
    assert rows["p09/s065"]["operator"]=="Wz4Render.Bloom"
    assert rows["p09/s021"]["operator"]=="Wz4Render.SSAO"
    assert rows[shots["lattice_a"]["clip"]]["stored"]["child_end"]==pytest.approx(.829)
    assert shots["return"]["witnesses"][0]["child_time"]==pytest.approx(-.15)
    assert shots["fractured_return"]["witnesses"][0]["child_time"]==pytest.approx(.09625)
    for k in ("fractured_path","cavern"):
        assert all(w["camera_pose"] is None and w["unresolved_camera"]=="shot-scoped spline not evaluated"
                   for w in shots[k]["witnesses"])
    cavern=shots["cavern"]["witnesses"][1]
    assert cavern["unresolved_field"]=={"texamp":"fx"}
    cavity=shots["cavern"]["source"]["symbol_bindings"]
    fractured=shots["fractured_path"]["source"]["symbol_bindings"]
    all_edges=[edge for shot in shots.values() for edge in shot["source"]["symbol_bindings"]]
    assert all_edges==fractured+cavity
    assert [(b["consumer"],b["symbol"],b["provider"],b["consumer_string_slot"],b["binding"]) for b in all_edges]==[
        ("p11/s019","cs","p11/s030",1,"camera-spline-symbol"),
        ("p12/s029","sc","p12/s075",1,"camera-spline-symbol"),
        ("p12/s024","fx","p12/s003",0,"script-spline-call")]
    assert fractured[0]["render_paths"]==[["p11/s015","p11/s030","p11/s019"]]
    assert cavity[0]["render_paths"]==[["p12/s000","p12/s003","p12/s075","p12/s029"]]
    assert cavity[1]["affected_fields"]==["texamp"]
    for binding,nrows in zip(all_edges,(16,40,63),strict=True):
        assert binding["evaluation"]=="not-evaluated"
        provider=rows[binding["provider"]]["array"]
        assert provider["rows"]==nrows and provider["lanes_stored_per_row"]==4
        assert all(path[0]==binding["scope_clip"] and binding["provider"] in path[:-1]
                   and path[-1]==binding["consumer"] for path in binding["render_paths"])
    assert cavern["field"]["texture_amplitude"] is None and cavern["field"]["sampler"]=="p12/s005"
    with pytest.raises(e.MissingInput,match="texture amplitude"):
        e.evaluate_field(cavern["field"],(5.,6.,7.),.125)


def test_lattice_actual_graph_and_independent_center_ray_discriminate_inputs():
    w=_report()["lattice_b_comparison"]
    assert w["tick"]==1080000 and w["seconds"]==22.5
    source=w["reference"]
    assert sorted((f["axis"],len(f["centers"])) for f in source["carrier_families"])==[
        (0,2),(0,32),(1,2),(1,32),(2,2),(2,32)]
    layers=[f for f in source["carrier_families"] if len(f["centers"])==32]
    assert all(sorted(f["centers"])==[i-.5 for i in range(-15,17)] and f["half_spans"]==[16.4375]*2
               for f in layers)
    # From the independent camera geometry: target L + Euler forward*distance.
    p=source["camera_pose"]
    t=Fraction(1080000*152917,48000*65536)
    u=float((t-48)/16)
    d=30-25/(2-u)
    # Use the known script itself for X and distance; the expected forward
    # numbers below come from the pinned Euler equations, not current NW orbit.
    assert p["fov_y_degrees"]==pytest.approx(2*math.degrees(math.atan(2/3)))
    assert math.dist(p["eye"],(-2*u,0,0))==pytest.approx(d)
    assert p["forward"]==pytest.approx((-.29245572129,.436413284214,.85088959122))
    assert p["eye"][2]+p["forward"][2]*d==pytest.approx(0.,abs=2e-11)
    assert source["field"]["bias"]==pytest.approx((1-u)/2)
    assert source["field"]["coverage_window"]==pytest.approx((.08,.185))
    assert source["field"]["tint_window"]==pytest.approx((.165,.185))
    result=source["center_ray"]
    assert result["geometric_crossings"]==55 and result["coverage_accepted_crossings"]==7
    first=result["first_accepted_geometric_crossing"]
    t0=(-7.5-p["eye"][2])/p["forward"][2]
    q=tuple(a+t0*b for a,b in zip(p["eye"],p["forward"],strict=True))
    potential=15.025000572205/math.hypot(*q)+(1-u)/2
    assert (first["axis"],first["plane_center"],first["tint_enabled"])==(2,-7.5,False)
    assert first["position"]==pytest.approx(q) and first["distance"]==pytest.approx(t0)
    assert first["field_phase"]==pytest.approx(potential%1)

    actual=w["nodewerk"]
    assert actual["camera_pose"]["shot_id"]=="lattice_b" and actual["camera_pose"]["fov_degrees"]==44
    assert len(actual["surface_mask"]["sources"])==4
    assert actual["surface_mask"]["window"]==pytest.approx((.18,.67))
    for obj in actual["carrier_objects"]:
        top=obj["geometry"]
        assert top["operator"]=="nw.geom.intersection"
        repeat,ellipsoid=top["children"]
        if repeat["operator"]=="nw.geom.rotate":
            repeat=repeat["children"][0]
        assert repeat["operator"]=="nw.geom.repeat" and math.prod(repeat["parameters"]["counts"])==13
        assert repeat["children"][0]["operator"]=="nw.geom.box"
        assert ellipsoid["operator"]=="nw.geom.scale" and ellipsoid["children"][0]["operator"]=="nw.geom.sphere"


def test_carrier_witness_rejects_modified_source_or_coplanar_ray():
    rows=_report()["records"]
    changed=deepcopy(rows)
    changed["p06/s020"]["stored"]["rotation_turns"][2]=.34
    with pytest.raises(ValueError,match="family transform"):
        fidelity._lattice_panels(changed)
    changed=deepcopy(rows)
    changed["p09/s026"]["inputs"].reverse()
    with pytest.raises(ValueError,match="dependency changed"):
        fidelity._lattice_panels(changed)
    a=[{"id":"known","axis":1,"centers":[-.5,.5],"half_spans":[1.,1.]}]
    assert e.panel_intersections(a,(0.,0.,0.),(0.,1.,0.),.5,1.)==[(.5,1,.5,(0.,.5,0.),"known")]
    assert e.panel_intersections(a,(0.,0.,0.),(0.,1.,0.),0.,.5)==[]
    assert e.panel_intersections(a,(2.,0.,0.),(0.,1.,0.),0.,2.)==[]
    with pytest.raises(e.MissingInput,match="coplanar"):
        e.panel_intersections(a,(0.,.5,0.),(1.,0.,0.),0.,1.)


def test_reference_sampler_distinguishes_clip_tint_reciprocal_and_signed_phase():
    field={"sources":[{"center":(0,0,0),"strength":2.}],"flags":8|2,
           "amplitude":.25,"bias":-.125,"coverage_window":(.125,.375),
           "tint_window":(.25,.375),"sampler":None}
    test=lambda z:e.evaluate_field(field,(0,0,z))
    assert test(2)==(.125,True,False)  # inclusive lower visibility
    assert test(3)==(.25,True,False)  # strict lower tint
    assert test(3.5)==(.3125,True,True)
    assert test(4)==(.375,True,False)  # inclusive visibility, strict upper tint
    assert test(1.5)==(.0625,False,False)
    field["flags"]|=16  # inverse colour is still independent of visibility
    assert test(3)==(.25,True,True) and test(3.5)==(.3125,True,False)
    field["flags"]=2
    field["bias"]=-.625
    assert test(2)==(.625,False,False)
    assert e.remap_field(-.25,1)==-1. and e.remap_field(-.25,3)==0.
    assert e.remap_field(.25,32|1)==0.
    with pytest.raises(e.MissingInput,match="source singularity"):test(0)
    field["flags"]=8
    field["sources"].append({"center":(0,0,0),"strength":-2.})
    with pytest.raises(e.MissingInput,match="reciprocal singularity"):test(2)


def test_ordered_reference_arithmetic_handles_comments_swizzles_and_unbound_spline():
    r=e.evaluate_script("""// amp=999.;
          phase = PHASE + width; # use base width first
          width = width + time; /* clip width changes only after phase. */
          pos.x = -Pos.z; pos = pos*(1+time);
          tmp:float = ExpEase(time,2)+sin1(time);
          x = fx(time)[0]; amp = tmp;
        """,{"phase":.1,"width":.2,"pos":[1.,2.,3.],"x":2.,"amp":4.},.5,external={"fx":None})
    assert r["writes"]==["phase","width","pos.x","pos","x","amp"]
    assert r["unresolved"]=={"x":"fx"}
    assert r["effective"]["phase"]==pytest.approx(.3)
    assert r["effective"]["width"]==pytest.approx(.7)
    assert r["effective"]["pos"]==(-4.5,3.,4.5)
    assert 0<r["effective"]["amp"]<1
    for invalid in ("amp = ignored(time);","amp = pos.__class__;","amp = [1,2,3];","amp = time"):
        with pytest.raises(ValueError):
            e.evaluate_script(invalid,{"amp":1.,"pos":[1.,2.,3.]},0.)


def test_scoped_spline_uses_nearest_ancestor_and_not_siblings():
    def node(op,children=(),name=None):
        return {"kind":"Wz4Render","operator":op,"strings":[name] if name else [],
                "array":[[0,0,0,0]] if name else [],"dependencies":[{"to":x} for x in children]}
    records={"clip":node("Clip",("outer","sibling")),
             "outer":node("Spline",("inner",),"shared"),
             "inner":node("Spline",("camera",),"shared"),
             "camera":node("Camera"),"sibling":node("Spline",(),"shared")}
    edge=fidelity._scoped_spline("clip",records,"camera","shared")
    assert edge["provider"]=="inner" and edge["render_paths"]==[("clip","outer","inner","camera")]
    records["clip"]=node("Clip",("outer","sibling","camera"))
    with pytest.raises(ValueError,match="no active provider"):
        fidelity._scoped_spline("clip",records,"camera","shared")
    records["clip"]=node("Clip",("outer","sibling"))
    records["sibling"]=node("Spline",("camera",),"shared")
    with pytest.raises(ValueError,match="no unique active provider"):
        fidelity._scoped_spline("clip",records,"camera","shared")
