"""Neutral ordinary-film consumers of the opt-in convex stock-field policy."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import film_convex_fields as convex
import film_convex_runtime as fp
import film_role_demand as demand
import nw03_compiler as compiler
import nw08_editor as editor
import nw08_studio as studio
import nw13_film as film
import nw13_render as render
import nw13_scene as scenes

STOCK = ROOT / "fixtures/release-samples/point-shadow/neutral-stock.nwgraph"


def node(name, operation, parameters=None, *children):
    return dict(id=name, operator="nw.geom."+operation, version="1.0.0",
                parameters=parameters or {}, children=list(children))


def edit(document, field, action):
    root = document.nodes["film"]
    value = json.loads(root.params[field][0])
    action(value)
    root.params[field] = [json.dumps(value, sort_keys=True, separators=(",", ":"))]


def document(*, selected=True, simple=False, single=False, geometry=None):
    """Small authored-neutral geometry, ordinary mixed peers and two lights."""
    source = compiler.load_graph(STOCK)
    scene = json.loads(source.nodes["film"].params["scene"][0])
    production = json.loads(source.nodes["film"].params["production"][0])
    box = node("solid", "box", {"half_extents":[1,1,1]})
    if not simple:
        base = node("base", "box", {"half_extents":[1,.9,.7]})
        cut = node("cut", "box", {"half_extents":[.82,1.7,.9]})
        rotate = node("rotate", "rotate", {"axis":"z", "degrees":29}, cut)
        move = node("move", "translate", {"offset":[.16,0,0]}, rotate)
        box = node("solid", "intersection", {}, base, move)
    if geometry is not None:
        box = geometry
    peer = node("peer", "sphere", {"radius":.65})
    floor = node("floor", "box", {"half_extents":[4,.1,3]})
    tree = box if single else node("library", "union", {}, box, peer, floor)
    scene["objects"] = [dict(id="selected", geometry=box["id"], material="solid",
                             transform={} if single else {"scale":[.8,1.3,.55]})]
    if not single:
        scene["objects"] += [
            dict(id="peer", geometry="peer", material="receiver",
                 transform={"position":[2.4,-.5,-.4]}),
            dict(id="floor", geometry="floor", material="receiver",
                 transform={"position":[0,-1.7,-.5]})]
    shot = scene["cameras"][0]["shots"][0]
    shot.update(position=[4.2,2.4,6], target=[.2,-.15,0])
    scene["lights"].append(dict(id="fill", kind="point", position=[4,2,1],
                                color=[.5,.7,1], intensity=7, range=8))
    production["rendering"].update(max_steps=120, epsilon=.0015)
    if selected:
        production[convex.KEY] = dict(version=1, roots=[box["id"]])
    text = film.import_graph(dict(schema_version=1, root=tree), scene, production,
                             source_name="neutral-convex.nwgraph")
    result, errors = compiler.parse_graph_text(text, source_name="neutral-convex.nwgraph")
    assert result is not None and not errors
    return result


def oracle(doc):
    return film.FrameOracle(doc, doc.nodes["film"])


def admit(doc):
    return film.admit_film(doc, doc.nodes["film"])


def box_interval(origin, direction, half):
    """Independent geometric oracle: ideal box faces, no extracted planes."""
    enter, leave = -math.inf, math.inf
    on = False
    inside = all(abs(x) <= h for x,h in zip(origin,half))
    for x,v,h in zip(origin,direction,half):
        on |= abs(x) == h
        if v == 0:
            if abs(x) > h:
                return None
            continue
        a,b = (-h-x)/v, (h-x)/v
        enter,leave = max(enter,min(a,b)),min(leave,max(a,b))
    if enter > leave or leave < 0:
        return None
    return (0. if on else leave) if inside else max(0.,enter)


def test_absent_policy_keeps_existing_shader_scene_and_cpu_identity():
    stock = compiler.load_graph(STOCK)
    hlsl = film.emit(stock, stock.nodes["film"], entry_point="CSMain")
    assert sha256(hlsl.encode()).hexdigest() == "b7d0b0ed5b590dabd4c5bf1dde721cf5504cbe0a5192476ccaa10cb30928bcd4"
    (_, recipes, bounds, scene, settings, _), _, _ = admit(stock)
    assert not scene.film_convex_fields and convex.MARKER not in hlsl
    assert sha256(film.packed_scene(scene,recipes,bounds,settings["rendering"]["epsilon"])).hexdigest() == \
        "ec2ae4d40e52158b6f86586926041622f341b26cf4680fb8ac060a0f55e8beef"
    values, _, _ = oracle(stock).sample(0,(34,17,35,18))
    assert values[:3] == pytest.approx((.053,.049,.045), abs=1e-14)


@pytest.mark.parametrize("members", [
    '"version":1,"version":1,"roots":["solid"]',
    '"version":1.0,"roots":["solid"]',
    '"version":1e0,"roots":["solid"]',
    '"version":1,"roots":["solid"],"roots":["solid"]',
])
def test_original_json_is_rejected_before_lowering_or_studio_rewrite(members):
    doc = document(selected=False)
    root = doc.nodes["film"]
    raw = root.params["production"][0][:-1] + ',"convex_fields":{' + members + '}}'
    root.params["production"] = [raw]
    with pytest.raises(ValueError, match="convex_fields"):
        admit(doc)
    session = editor.GraphEditorSession(doc)
    app = studio.StudioApplication(session=session,pipeline=None)
    with pytest.raises(editor.EditorError, match="convex_fields"):
        app.set_film_budgets("film", {}, {})
    assert root.params["production"] == [raw]


def test_mixed_work_is_per_candidate_and_keeps_source_table_abi():
    selected, stock = document(), document(selected=False)
    data, _, after = admit(selected)
    before_data, _, before = admit(stock)
    _,recipes,bounds,scene,settings,_ = data
    _,old_recipes,old_bounds,old_scene,old_settings,_ = before_data
    assert after["convex_field_planes"] == {"solid":12}
    # All three neutral boxes share the cohort: selected weight 5 becomes
    # 48*12+128+6*5; the ordinary sphere and floor retain (120+6) each.
    expected = 48*12+128+6*5+2*(120+6)
    assert after["convex_field_candidate_work"] == expected
    assert after["work_units"]-before["work_units"] == 3*(expected-7*126)
    assert film.packed_scene(scene,recipes,bounds,settings["rendering"]["epsilon"]) == \
        film.packed_scene(old_scene,old_recipes,old_bounds,old_settings["rendering"]["epsilon"])
    limit = after["work_units"]
    edit(selected,"production",lambda p:p["rendering"].update(resource_budget={"max_pixel_iterations":limit-1}))
    with pytest.raises(ValueError,match="worst pixel traversal"):
        admit(selected)
    edit(selected,"production",lambda p:p["rendering"].update(resource_budget={"max_pixel_iterations":limit}))
    assert admit(selected)[2]["work_units"] == limit


@pytest.mark.parametrize("name", ["proof", "roots"])
def test_authored_root_ids_do_not_collide_with_certificate_metadata(name):
    doc = document(single=True, geometry=node(name, "box", {"half_extents":[1,1,1]}))
    data, _, work = admit(doc)
    scene = data[3]
    report = work["convex_field_certificates"]
    assert set(report) == {"roots", "proof"} and set(report["roots"]) == {name}
    assert report["proof"]["work"] > 0
    assert scene.film_convex_inverse_norms[name] == report["roots"][name]["inverse_norm_upper"]
    hit = oracle(doc).renderer.trace((0,0,3),(0,0,-1))
    assert hit is not None and hit.distance == 2 and hit.normal == (0,0,1)


def test_ordinary_parallel_outside_ray_keeps_rne_before_ftz_in_all_host_modes(tmp_path):
    """The nominal CPU path must not inherit a host float32 narrowing mode."""
    if platform.machine().lower() not in ("amd64", "x86_64", "x64", "i386", "i686"):
        pytest.skip("MXCSR is an x86-specific host boundary")
    import ctypes
    source = tmp_path / "mode.cpp"
    source.write_text('''#include <xmmintrin.h>
#if defined(_WIN32)
#define API extern "C" __declspec(dllexport)
#else
#define API extern "C"
#endif
API unsigned get_mode() { return _mm_getcsr(); }
API void set_mode(unsigned value) { _mm_setcsr(value); }
''', encoding="utf-8")
    if os.name == "nt":
        cc = shutil.which("clang-cl") or shutil.which("cl")
        assert cc, "ordinary Windows native compiler required"
        library = tmp_path / "mode.dll"
        command = [cc, "/nologo", "/LD", str(source), "/Fe:"+str(library)]
    else:
        cc = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
        assert cc, "ordinary portable C++ compiler required"
        library = tmp_path / "mode.so"
        command = [cc, "-shared", "-fPIC", str(source), "-o", str(library)]
    subprocess.run(command, cwd=tmp_path, check=True, capture_output=True, timeout=30)
    modes = ctypes.CDLL(str(library))
    modes.get_mode.restype = ctypes.c_uint
    modes.set_mode.argtypes = [ctypes.c_uint]
    baseline = modes.get_mode()
    box = node("box", "box", {"half_extents":[1,1,1]})
    moved = node("left", "translate", {"offset":[-1,0,0]}, box)
    scaled = node("solid", "scale", {"scale":[1/(1-2**-24),1,1]}, moved)
    renderer = oracle(document(geometry=scaled,single=True)).renderer
    assert tuple(map(convex.word,renderer.scene.film_convex_fields["solid"].planes[1])) == (0x3f7fffff,0,0,0)
    midpoint = 2.0**-126 * (1-2.0**-24)
    controls = ((math.nextafter(midpoint,0),0), (midpoint,0x00800000),
                (math.nextafter(midpoint,math.inf),0x00800000), (2.0**-126,0x00800000))
    try:
        for selected in (0,0x40,0x8000,0x8040):
            modes.set_mode((baseline & ~0x8040) | selected)
            for value, expected in controls:
                assert convex.word(fp.f32(value)) == expected
                assert convex.word(fp.f32(-value)) == expected | 0x80000000
            assert convex.word(fp._mul(1-2**-24,2.0**-126)) == 0x00800000
            assert renderer.trace((2.0**-126,0,0),(0,0,1)) is None
            assert renderer.trace((0,0,0),(0,0,1)).distance == 0
    finally:
        modes.set_mode(baseline)
    assert modes.get_mode() == baseline


def test_stable_shallow_ray_resolves_the_unmodified_bounded_march_miss():
    selected = oracle(document(simple=True,single=True)).renderer
    stock = oracle(document(selected=False,simple=True,single=True)).renderer
    origin, direction = (-2,1.01,0),(1,-.005,0)
    unit = render._normalize(direction)
    expected = box_interval(origin,unit,(1,1,1))
    assert expected is not None and stock.trace(origin,direction) is None
    hit = selected.trace(origin,direction)
    assert hit is not None and abs(hit.distance-expected) < 2e-5
    assert hit.normal == pytest.approx((0,1,0),abs=2e-6)
    assert hit.object_id == "selected" and hit.material == "solid"
    assert selected.max_steps == stock.max_steps == 120


@pytest.mark.parametrize("end,visible", [(1-2**-24,False),(1.,False),(1+2**-23,True),(2.,True)])
def test_inside_exit_obeys_the_exclusive_world_endpoint(end,visible):
    renderer = oracle(document(simple=True,single=True)).renderer
    hit = renderer.trace((0,0,0),(0,0,1),max_distance=end)
    assert (hit is not None) == visible
    if hit:
        assert hit.distance == 1 and hit.normal == (0,0,1)


def test_closed_shared_face_keeps_depth_material_and_finite_zero_normal():
    box = node("box","box",{"half_extents":[1,1,1]})
    left = node("left","translate",{"offset":[-1,0,0]},box)
    right = node("right","translate",{"offset":[1,0,0]},box)
    root = node("solid","intersection",{},left,right)
    renderer = oracle(document(single=True,geometry=root)).renderer
    hit = renderer.trace((-3,0,0),(1,0,0))
    assert hit is not None and hit.distance == 3 and hit.normal == (0,0,0)
    assert hit.material == "solid" and hit.local_normal == (0,0,0)
    assert renderer.trace((-3,0,0),(1,0,0),max_distance=2.99) is None
    assert all(math.isfinite(x) for x in renderer.shade(hit,(1,0,0)))


def test_rounded_empty_outer_box_lowers_to_immediate_miss():
    from_word = lambda w:struct.unpack("<f",struct.pack("<I",w))[0]
    half,right = map(from_word,(0x358637be,0x358637bf))
    box = node("box","box",{"half_extents":[half,1,1]})
    a = node("a","translate",{"offset":[-half,0,0]},box)
    b = node("b","translate",{"offset":[right,0,0]},box)
    doc = document(single=True,geometry=node("solid","intersection",{},a,b))
    fields = admit(doc)[0][3].film_convex_fields
    assert fields["solid"].empty
    shader = film.emit(doc,doc.nodes["film"],entry_point="CSMain")
    assert "float rayEnd){return -1.0;}" in shader
    assert "static const float4 planes[" not in shader
    assert oracle(doc).renderer.trace((-3,0,0),(1,0,0)) is None


def test_empty_rounded_support_cannot_erase_a_regular_authored_solid():
    midpoint, offset, half = 2**18+1/64, 1/1024, 1/128
    box = node("box","box",{"half_extents":[half,1,1]})
    left = node("left","translate",{"offset":[midpoint-offset,0,0]},box)
    right = node("right","translate",{"offset":[midpoint+offset,0,0]},box)
    root = node("solid","intersection",{},left,right)
    doc = document(geometry=root,single=True)
    edit(doc,"scene",lambda s:s["objects"][0].update(transform={"position":[-midpoint,0,0]}))
    # Independent authored intersection has a stable interior wider than EPS.
    assert half-offset > .0015
    with pytest.raises(ValueError,match="coordinate padding|source/canonical endpoint residual"):
        admit(doc)
    edit(doc,"production",lambda p:p.pop(convex.KEY))
    hit = oracle(doc).renderer.trace((0,0,-2),(0,0,1))
    assert hit is not None and abs(hit.distance-1) < .0015


def test_reversed_visitation_keeps_authored_distance_tie_and_mixed_peer():
    doc = document(simple=True)
    def objects(scene):
        scene["objects"].insert(1,dict(scene["objects"][0],id="equal",material="receiver"))
    edit(doc,"scene",objects)
    renderer = oracle(doc).renderer
    forward = renderer.trace((0,0,4),(0,0,-1))
    peer = renderer.trace((2.4,-.5,4),(0,0,-1))
    renderer.objects_by_tick[0] = list(reversed(renderer._objects_at(0)))
    assert renderer.trace((0,0,4),(0,0,-1)) == forward
    assert forward.object_id == "selected" and peer.object_id == "peer"
    assert renderer.trace((2.4,-.5,4),(0,0,-1)) == peer


def test_animated_nonuniform_pose_and_ordinary_shadow_use_same_boundary():
    doc = document(simple=True,single=True)
    def animated(scene):
        obj=scene["objects"][0]
        obj["transform"]={"scale":[.8,1.3,.55]}
        obj["tracks"]=[{"channel":"transform.rotation","value_type":"vec3","keys":[
            {"tick":0,"value":[0,0,0]},{"tick":2400,"value":[25,55,17]}]}]
    edit(doc,"scene",animated)
    renderer=oracle(doc).renderer
    for tick in (0,1200,2399):
        renderer.action_tick=tick
        matrix=scenes.world_matrix(renderer.scene,"selected",tick)
        origin=scenes.transform_point(matrix,(0,0,3))
        column=tuple(row[2] for row in matrix[:3])
        direction=tuple(-v for v in column)
        hit=renderer.trace(origin,direction)
        assert hit is not None and hit.distance == pytest.approx(2*render._length(column),abs=2e-6)
        assert hit.normal == pytest.approx(render._normalize(column),abs=2e-5)
        far=scenes.transform_point(matrix,(0,0,-3))
        assert renderer._shadowed(origin,far,"unrelated")
        near=scenes.transform_point(matrix,(0,0,2))
        assert not renderer._shadowed(origin,near,"unrelated")


def test_actual_cpu_pose_outside_certified_inverse_domain_is_rejected(monkeypatch):
    renderer=oracle(document(simple=True,single=True)).renderer
    monkeypatch.setattr(render,"invert_matrix",lambda matrix:
        ((2**30,0,0,0),(0,1,0,0),(0,0,1,0),(0,0,0,1)))
    with pytest.raises(render.RenderError,match="certified inverse-norm"):
        renderer.trace((0,0,4),(0,0,-1))


def test_selected_only_private_helpers_and_normal_policy_keep_shared_stock_body():
    doc = document()
    edit(doc,"scene",lambda s:s["objects"].append(dict(id="shared",geometry="base",
         material="receiver",transform={"position":[-3,0,0]})))
    selected = film.emit(doc,doc.nodes["film"],entry_point="CSMain")
    edit(doc,"production",lambda p:p.pop(convex.KEY))
    stock = film.emit(doc,doc.nodes["film"],entry_point="CSMain")
    old_fields = [line for line in stock.splitlines() if line.startswith("float field")]
    assert all(line in selected.splitlines() for line in old_fields)
    assert convex.MARKER in selected and "convexStock" in selected
    assert "else hit.normal=normalize(mul(normal,(float3x3)pose.inverse));" in selected
    assert selected.count("worldRayDistance(t,scale)>=rayEnd") == 3


def test_mixed_loft_stencil_and_normal_share_one_selected_route():
    source=document(single=True)
    scene=json.loads(source.nodes["film"].params["scene"][0])
    production=json.loads(source.nodes["film"].params["production"][0])
    solid=node("solid","box",{"half_extents":[1,1,1]})
    loft=node("loft","section_loft",{"sections":json.dumps([[-.3,0,0,.2,.15],[.3,0,0,.2,.15]])})
    scene["objects"].append(dict(id="loft",geometry="loft",material="receiver",transform={"position":[3,0,0]}))
    raw=film.import_graph(dict(schema_version=1,root=node("library","union",{},solid,loft)),
                          scene,production,source_name="mixed-loft.nwgraph")
    doc,errors=compiler.parse_graph_text(raw,source_name="mixed-loft.nwgraph")
    assert doc is not None and not errors
    shader=film.emit(doc,doc.nodes["film"],entry_point="CSMain")
    assert shader.count("convexFieldSelected(pose.fieldId)")==1
    selected,stock=shader.split("if(convexFieldSelected(pose.fieldId)){",1)[1].split("}else{",1)
    assert "sampleIndex<6" in selected and "hit.normal=convexNormal(" in selected
    assert "for(uint axis=0;axis<3;++axis)" in stock and "hit.normal=normalize(" in stock
    hit=oracle(doc).renderer.trace((0,0,3),(0,0,-1))
    assert hit is not None and hit.object_id=="selected" and hit.normal==(0,0,1)


def test_source_role_demand_binds_declared_selection_and_rejects_missing_marker():
    doc = document()
    text = compiler.emit_semantic_graph_text(doc)
    clip = SimpleNamespace(graph=text,target="neutral.nwgraph",sources={"neutral":sha256(text.encode()).hexdigest()},
                           start=0,end=2400,local_start=0)
    cue, = demand.authored_cues(SimpleNamespace(clips=[clip]))
    feature, = cue.features
    assert feature.name == convex.KEY and feature.entries == ("CSMain","FilmPrepare","FilmRefit")
    assert feature.marker in demand.known_material_markers()
    import nw20_whole_film as whole
    shaders=[SimpleNamespace(entry_point=entry,target="cs_6_0",thread_group=(8,8,1),
                             hlsl=convex.MARKER if entry != "FilmCompose" else "")
             for entry in ("FilmPrepare","FilmRefit","CSMain","FilmCompose")]
    commands=[whole.ins("frame.select_cue",("u32",0),("u32",2400),("u32",0)),
              whole.ins("frame.set_descriptor_table",("u32",2),("string","cbv_srv_uav"),("resource_ref",16)),
              *(whole.ins("frame.dispatch",("u32",8),("u32",6),("u32",1),("shader_ref",slot))
                for slot in range(1,5))]
    resolved=demand.resolve(commands,shaders,(cue,),known_markers=demand.known_material_markers())
    assert [row.entry for row in resolved] == ["FilmPrepare","FilmRefit","CSMain"]
    for slot in range(3):
        stale=deepcopy(shaders)
        stale[slot].hlsl=""
        with pytest.raises(ValueError,match="wrong feature markers"):
            demand.resolve(commands,stale,(cue,),known_markers=demand.known_material_markers())
    edit(doc,"production",lambda p:p[convex.KEY].update(roots=["floor"]))
    changed = compiler.emit_semantic_graph_text(doc)
    replacement = SimpleNamespace(**{**vars(clip),"graph":changed,"sources":{"neutral":sha256(changed.encode()).hexdigest()}})
    other, = demand.authored_cues(SimpleNamespace(clips=[replacement]))
    assert other.child_digest != cue.child_digest and other.features[0].binding_digest != feature.binding_digest


def test_original_duplicate_policy_is_rejected_before_production_import(tmp_path):
    import nw13_production
    doc=document(selected=False)
    spec=json.loads(doc.nodes["film"].params["production"][0])
    spec.update(format="nw13.production",version=1,id="neutral",graph="neutral.nwgraph",
                geometry="absent.geometry.json",scene="absent.scene.json",song="absent.song.json")
    raw=json.dumps(spec)[:-1]+',"convex_fields":{"version":0,"version":1,"roots":["solid"]}}'
    path=tmp_path/"neutral.production.json"
    path.write_text(raw)
    with pytest.raises(nw13_production.ProductionError,match="duplicate"):
        nw13_production.load_production(tmp_path,path)


def test_incompatible_options_and_reconstruction_fail_before_compilation(tmp_path):
    doc = document()
    source = film.emit(doc,doc.nodes["film"],entry_point="CSMain")
    shader = SimpleNamespace(hlsl=source,target="cs_6_0")
    for optimization in ("O0","O1","Od"):
        with pytest.raises(ValueError,match="convex_fields"):
            convex.require_shader(shader,optimization)
    with pytest.raises(ValueError,match="convex_fields"):
        film.emit_reconstruction(doc,doc.nodes["film"],entry_point="CSMain")
    convex.require_shader(shader,"O2")
    convex.require_shader(SimpleNamespace(hlsl=source,target="cs_6_5"),"O3")


def test_studio_round_trip_preserves_selection_and_actual_geometry_edit(tmp_path):
    path = tmp_path / "neutral.nwgraph"
    doc = document(simple=True,single=True)
    path.write_text(compiler.emit_semantic_graph_text(doc),encoding="utf-8")
    app = studio.StudioApplication.create(path,width=64,height=48)
    session = app.session
    before = oracle(session.document).renderer.trace((0,0,4),(0,0,-1))
    app.set_film_budgets("film",{}, {})
    session.set_parameter("solid","half_extents",["1","1","1.25"])
    after = oracle(session.document).renderer.trace((0,0,4),(0,0,-1))
    assert before.distance == 3 and after.distance == 2.75
    session.save(path)
    reopened = editor.GraphEditorSession.open(path)
    assert oracle(reopened.document).renderer.trace((0,0,4),(0,0,-1)).distance == 2.75
    assert json.loads(reopened.node("film").params["production"][0])[convex.KEY] == {"version":1,"roots":["solid"]}
    session.undo()
    assert oracle(session.document).renderer.trace((0,0,4),(0,0,-1)).distance == 3
