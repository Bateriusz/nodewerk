"""Neutral ordinary inputs shared by finite support and existing wire controls."""
from copy import deepcopy
import json

import nw03_compiler as compiler
import nw13_film as film
from test_film_convex_integration import node, STOCK


def cube_faces():
    faces = (
        ((1,-1,-1),(0,2,0),(0,0,2)), ((-1,-1,1),(0,2,0),(0,0,-2)),
        ((-1,1,1),(2,0,0),(0,0,-2)), ((-1,-1,-1),(2,0,0),(0,0,2)),
        ((-1,-1,1),(2,0,0),(0,2,0)), ((1,-1,-1),(-2,0,0),(0,2,0)))
    return [dict(origin=list(o),u=list(u),v=list(v),corner2=[1,1],corners=4,sides="front") for o,u,v in faces]


def skew_face():
    return dict(origin=[-1,-1,0],u=[2,0,0],v=[.5,2,0],corner2=[1,1],corners=4,sides="front")


def document(*, selected=True, closed=True, peer=False):
    original = compiler.load_graph(STOCK)
    scene = json.loads(original.nodes["film"].params["scene"][0])
    options = json.loads(original.nodes["film"].params["production"][0])
    envelope = node("envelope","box",{"half_extents":[2,2,2]})
    scene["objects"] = [dict(id="selected",geometry="envelope",material="solid")]
    if peer:
        scene["objects"].append(dict(id="peer",geometry="peer",material="receiver",transform={"position":[4,0,0]}))
        envelope = node("shapes","union",{},envelope,node("peer","box",{"half_extents":[.25,.25,.25]}))
    if selected:
        options[film.film_finite_patches.KEY] = dict(version=1,prototypes=[
            dict(geometry="envelope",faces=cube_faces() if closed else [skew_face()])])
    text = film.import_graph(dict(schema_version=1,root=envelope),scene,options,source_name="neutral-exterior.nwgraph")
    doc,errors = compiler.parse_graph_text(text)
    assert doc is not None and not errors
    return doc


def edit(doc, field, action):
    value = json.loads(doc.nodes["film"].params[field][0])
    action(value)
    doc.nodes["film"].params[field] = [json.dumps(value,sort_keys=True,separators=(",",":"))]


def material_effects_document(*, material=True, effects=True, postlight=False, policy=True):
    """One finite face, one ordinary peer, and stationary shared shading."""
    doc = document(closed=False,peer=True)
    def options(p):
        if material or postlight:
            fields = {}
            if material:
                fields["solid"] = dict(
                    color=dict(axes=[[.25,0,0],[0,.25,0]],phase=[.125,.25],
                               low=[.125,.25,.375],high=[.75,.625,.5]),
                    bump=dict(axes=[[.25,0,0],[0,.25,0]],phase=[.125,.25],height=.125))
            if postlight:
                fields["receiver"] = dict(postlight=dict(
                    ground=[.5]*3,
                    course=dict(pattern="rounded_rect_array",axes=[[.25,0,0],[0,.25,0]],
                        phase=[.125,.375],low=[.25]*3,high=[.5,.4,.3],
                        flat_half=[.125,.125],inverse_edge=[8,8],columns=2,rows=2,
                        column_step=[.5,0],row_step=[.25,.5]),
                    wash=dict(axes=[[.125,0,0],[0,.125,0]],phase=[.125,.375],
                              low=[.5]*3,high=[.25,.5,.5])))
            p["solid_surface"] = dict(version=3 if postlight else 1,materials=fields)
        if effects:
            p["effects"] = dict(bloom=dict(radius=1,threshold=.5,intensity=.25),
                                tonemap=dict(operator="reinhard",exposure=1,gamma=2.2))
        if policy:
            p["point_shadow_casters"] = dict(version=2,exclude=[],lights=["lamp"])
    edit(doc,"production",options)
    return doc


def combined():
    from test_nw13_unlit_planar import combined_document
    doc = combined_document()
    source = compiler.emit_semantic_graph_text(doc).replace("input geometry shapes.out","input geometry all_shapes.out")+"""
node patch_envelope nw.geom.box@1.0.0 frequency=initialization residency=logical
  param half_extents 2 2 2
node all_shapes nw.geom.library@1.0.0 frequency=initialization residency=logical
  input a shapes.out
  input b patch_envelope.out
"""
    doc,errors = compiler.parse_graph_text(source)
    assert doc is not None and not errors
    edit(doc,"scene",lambda s:s["objects"].append(dict(id="finite",geometry="patch_envelope",material="solid",
                                                     transform={"position":[3,0,0]})))
    edit(doc,"production",lambda p:p.update(finite_patches=dict(version=1,prototypes=[dict(
        geometry="patch_envelope",faces=[skew_face()])])) )
    return doc


def wire_cases(folder):
    """One combined NQF2/ribbon/R3/finite/Glare package, structural DXIL only."""
    import nwp_package as nwp
    import nw20_composition as composition
    import nw20_whole_film as whole
    from test_nw20_film_glare import document as linked, structural_package
    child = combined()
    edit(child,"production",lambda p:p["rendering"].update(width=1920,height=1080))
    child.settings.update(nw05_output_width="1920",nw05_output_height="1080")
    linked(folder)
    (folder/"selected.nwgraph").write_text(compiler.emit_semantic_graph_text(child),encoding="utf-8")
    master = compiler.load_graph(folder/"neutral-film.nwgraph")
    data = composition.read(master)
    program = whole.lower_program(master,data,whole.overlay_atlas(data),(1920,1080))
    model = structural_package(master,data,program_data=program)
    yield "finite-combined",nwp.encode_package(model),None


def source_control():
    """The same actual declarations without lowering a linked film."""
    doc = combined()
    (_,recipes,bounds,scene,settings,_),dispatch,report = film.admit_film(doc,doc.nodes["film"])
    base = film.emit(doc,doc.nodes["film"],entry_point="CSMain",point_shadow_primary=False)
    roles = {role:film.specialize_common_role(base,scene,role,dispatch.extent)
             for role in ("CSMain","FilmPrepare","FilmRefit")}
    blob = film.packed_scene(scene,recipes,bounds,settings["rendering"]["epsilon"])
    return doc,scene,roles,blob,report
