"""Generate typed, reproducible source-to-Nodewerk evidence for all 15 NW-19 shots.

This is an offline reference/read-only tool, not a WZ4 loader for Nodewerk.
It will not emit the original scripts, spline rows, media, or binaries.
"""
from __future__ import annotations

import argparse
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import struct
import sys

if __package__ in (None,""):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from nw19 import clock,reference_eval as evaluator
from reference import wz4_inspect


ROOT=Path(__file__).resolve().parents[2]
BASE="productions/nw19/the-cube"
OUTPUT=ROOT/"docs/nw19/fidelity-semantics.v1.json"
CATALOGUE=ROOT/"references/operator_catalog/werkkzeug4.json"
CATALOGUE_SHA256="b34d3ffdf188dc9af131043e467f732ff2e2d3a9bbef7515f7d973ead1e8fad1"
REVISION="8c8f82c2ae01133370e649bbc05916e7aceecadd"
REF="https://github.com/farbrausch/fr_public/blob/"+REVISION+"/altona_wz4/"
# In each selected, pinned record: published name, source member, storage offset,
# and type. Unmodeled words are *not* inferred by speculative sequential zip.
CLIP=(("start_beat","StartTime",0,"f"),("duration_beats","Length",1,"f"),
      ("track","Line",2,"i"),("flags","Flags",3,"u"),("render_pass","Renderpass",4,"i"),
      ("child_start","Time0",5,"f"),("child_end","Time1",6,"f"),("enabled","Enable",7,"u"))
CAMERA=(("target","Target",0,"f3"),("position","Position",3,"f3"),("tilt","Tilt",6,"f"),
        ("zoom","Zoom",7,"f"),("near","ClipNear",8,"f"),("far","ClipFar",9,"f"),
        ("distance","Distance",10,"f"),("clear_color","ClearColor",11,"rgba"),
        ("render_pass","Renderpass",12,"i"),("mode","Mode",13,"u"),
        ("rot","Rot",14,"f3"),("clear","Clear",17,"u"),("splinetime","SplineTime",18,"f"))
MODSLICE=(("environment","Index",0,"i"),("render_pass","Renderpass",1,"i"),
          *((name.lower(),name,offset,wire) for i in range(4) for name,offset,wire in
            ((f"Pos{i}",2+4*i,"f3"),(f"Size{i}",5+4*i,"f"))),
          ("amp","Amp",18,"f"),("clipphase","ClipPhase",19,"f"),("clipsize","ClipSize",20,"f"),
          ("colphase","ColPhase",21,"f"),("colsize","ColSize",22,"f"),("color","Color",23,"rgba"),
          ("bias","Bias",24,"f"),("texamp","TexAmp",25,"f"))
SLICER=(*((f"sphere{i}",f"Sphere{i}",i*4,"f4") for i in range(4)),
        ("amp","Amp",16,"f"),("flags","Flags",17,"u"),("clip_min","ClipMin",18,"f"),
        ("clip_max","ClipMax",19,"f"),("tint_min","ColMin",20,"f"),("tint_max","ColMax",21,"f"),
        ("color","Color",22,"rgba"),("bias","Bias",23,"f"),("texture_amp","TexAmp",24,"f"))
SRT=(("scale","Scale",0,"f3"),("rotation_turns","Rot",3,"f3"),("translation","Trans",6,"f3"))
SCHEMA={
    "Wz4Render.Clip":(8,CLIP),"Wz4Render.Camera":(19,CAMERA),
    "Wz4Render.ModSlice":(26,MODSLICE),"ModShader.SphereSlicer":(25,SLICER),
    "Wz4Mesh.Grid":(4,(("tessellation","Tesselate",0,"u2"),("sides","Sides",2,"u"),("size","Size",3,"f"))),
    "Wz4Mesh.Cube":(6,(("tessellation","Tesselate",0,"u3"),("side_lengths","Scale",3,"f3"))),
    "Wz4Mesh.Multiply":(11,(*SRT,("copies","Count",9,"i"),("flags","Flags",10,"u"))),
    "Wz4Mesh.Transform":(10,(*SRT,("selection","Selection",9,"u"))),
    "Wz4Mesh.TransformEx":(11,(*SRT,("flags","Flags",9,"u"),("selection","Selection",10,"u"))),
    "Wz4Render.Transform":(10,(*SRT,("render_pass","Renderpass",9,"i"))),
    "Wz4Render.ModLight":(227,(("environment","Index",0,"i"),("render_pass","Renderpass",1,"i"),
           ("ambient","Ambient",2,"rgba"),
           *((f"light_{i}_{key}",f"{member}{i}",3+28*i+offset,kind) for i in range(8)
             for key,member,offset,kind in (
                 ("mode","Mode",0,"u"),("front","Front",1,"rgba"),("front_amp","FrontAmp",2,"f"),
                 ("middle","Middle",3,"rgba"),("middle_amp","MiddleAmp",4,"f"),
                 ("back","Back",5,"rgba"),("back_amp","BackAmp",6,"f"),("position","Pos",7,"f3"),
                 ("direction","Dir",10,"f3"),("range","Range",13,"f"))))),
    "ModMtrl.ModMaterial":(10,(("flags","Flags",0,"u"),("blend","Blend",1,"u"),("alpha_test","AlphaTest",2,"u"),
                               ("light_bits","AllowLight",6,"u"),("shadow_bits","AllowShadow",7,"u"),
                               ("features","AllowFeatures",8,"u"),("feature_flags","FeatureFlags",9,"u"))),
    "Wz4Render.ModLightEnv":(36,(("environment","Index",0,"i"),("render_pass","Renderpass",1,"i"),
        ("features","Features",2,"u"),("fog_near","FogNear",3,"f"),("fog_span","FogFar",4,"f"),
        ("fog_density","FogDensity",5,"f"),("fog_color","FogColor",6,"rgba"))),
    "ModShader.Lambert":(1,(("light_lobes","Light",0,"u"),)),
    "ModShader.Phong":(3,(("specular_power","Specular",0,"f"),("light_lobes","Light",1,"u"),
                          ("specularity_map","SpecularityMap",2,"u"))),
    "ModShader.Flat":(1,(("color","Color",0,"rgba"),)),
    "Wz4BSP.FromMesh":(1,(("plane_thickness_code","PlaneThickness",0,"u"),)),
    "Wz4BSP.SliceAndDice":(5,(("min_edge","MinSize",0,"f"),("max_edge","MaxSize",1,"f"),
                              ("random_planes_at_min","RandomPlanesAtMin",2,"f"),
                              ("seed","RandomSeed",3,"i"),("split_bound","MaxSplits",4,"i"))),
    "Wz4Render.DepthOfField2":(7,(("render_pass","Renderpass",0,"i"),("focal_depth","FocalDepth",1,"f"),
                                  ("focus_range","FocusRange",2,"f"),("unfocus_range","UnfocusRange",3,"f"),
                                  ("medium_blur","MediumBlur",4,"f"),("large_blur","LargeBlur",5,"f"),
                                  ("debug","Debug",6,"u"))),
    "Wz4Render.SSAO":(None,(("render_pass","Renderpass",0,"i"),("minimum","MinOcclude",1,"f"),
                             ("maximum","MaxOcclude",2,"f"),("sample_radius","SampleRadius",3,"f"),
                             ("normal_threshold","NormalThreshold",4,"f"),("output","Output",5,"u"),
                             ("color","Color",6,"rgba"),("quality","Quality",7,"u"))),
    "Wz4Render.Bloom":(None,(("screen_mask","CalcMaskFromScreen",0,"u"),("highlight","HighlightCol",1,"rgba"),
                               ("mask_color","MaskCol",2,"rgba"),("mask_amplitude","MaskAmp",3,"f"),("mask_bias","MaskBias",4,"f"),
                               ("use_alpha","UseAlpha",5,"u"),("use_depth","UseZBuf",8,"u"),
                               ("multiply_screen","MultiplyScreenCol",11,"u"),
                               ("blur_radius","BlurRadius",19,"f"),("blur_amplitude","BlurAmp",20,"f"),
                               ("bloom_color","CompBloomCol",21,"rgba"),("bloom_amplitude","CompBloomAmp",22,"f"),
                               ("screen_color","CompScreenCol",23,"rgba"),("screen_amplitude","CompScreenAmp",24,"f"),
                               ("composite","CompFormula",25,"u"),("debug","DebugShow",26,"u"))),
}
POST={"Wz4Render.Bloom","Wz4Render.SSAO","Wz4Render.DepthOfField2"}
# Source semantics by capability, not copied C++/script text.
SOURCE_ANCHORS={
    "editor_offsets":REF+"wz4/wz4frlib/wz4_demo2_ops.ops#L635-L654",
    "camera_pose":REF+"wz4/wz4frlib/wz4_demo2nodes.cpp#L31-L142",
    "euler_and_look":REF+"altona/main/base/math.cpp#L440-L458",
    "projection":REF+"altona/main/base/graphics.cpp#L2388-L2406",
    "clip_time":REF+"wz4/wz4frlib/wz4_demo2nodes.cpp#L934-L988",
    "environment_writer":REF+"wz4/wz4frlib/fr062.cpp#L22-L49",
    "slicer":REF+"wz4/wz4frlib/fr062_ops.ops#L36-L118",
    "arithmetic":REF+"altona/main/wz4lib/script.cpp#L1473-L1496",
    "ease":REF+"altona/main/wz4lib/script.cpp#L18-L31",
    "grid":REF+"wz4/wz4frlib/wz4_mesh_ops.ops#L208-L266",
    "multiply":REF+"wz4/wz4frlib/wz4_mesh_ops.ops#L1000-L1054",
    "look_at_basis":REF+"altona/main/base/math.cpp#L564-L575",
    "camera_spline_slot":REF+"wz4/wz4frlib/wz4_demo2_ops.ops#L250-L258",
    "spline_name_slot":REF+"wz4/wz4frlib/wz4_demo2_ops.ops#L975-L981",
    "spline_scope":REF+"wz4/wz4frlib/wz4_demo2nodes.cpp#L1303-L1312",
    "light_environment":REF+"wz4/wz4frlib/wz4_modmtrl.cpp#L1863-L1957",
    "point_attenuation":REF+"wz4/wz4frlib/wz4_modmtrlmod.cpp#L54-L79",
    "three_diffuse_lobes":REF+"wz4/wz4frlib/wz4_modmtrlmod.cpp#L237-L295",
    "material_sides":REF+"wz4/wz4frlib/wz4_modmtrl_ops.ops#L84-L109",
    "fog_state":REF+"wz4/wz4frlib/wz4_modmtrl.cpp#L2053-L2074",
    "fog_material_gate":REF+"wz4/wz4frlib/wz4_modmtrl.cpp#L1075-L1079",
    "fog_radial_response":REF+"wz4/wz4frlib/wz4_modmtrlmod.cpp#L1479-L1504",
    "fog_composite":REF+"wz4/wz4frlib/wz4_modmtrl.cpp#L1270-L1274",
    "bloom_fields":REF+"wz4/wz4frlib/tron_ops.ops#L302-L358",
    "bloom_pipeline":REF+"wz4/wz4frlib/tron.cpp#L765-L867",
    "bloom_response":REF+"wz4/wz4frlib/tron_shader.asc#L260-L306",
    "bloom_mix":REF+"wz4/wz4frlib/tron_shader.asc#L482-L486",
}
CARRIERS={"p06/s018":"regulargrid","p06/s034":"regulargridhalf","p06/s008":"morphgrid",
          "p06/s047":"morphgrid_small","p06/s017":"splittercube"}


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _decode(words,offset,kind):
    n=int(kind[-1]) if len(kind)>1 and kind[-1].isdigit() else 1
    datum=words[offset:offset+n]
    if len(datum)!=n:
        raise ValueError(f"serialized field {offset}/{n} is absent")
    wire=kind[0]
    def scalar(word):
        if wire=="f":
            value=struct.unpack("<f",struct.pack("<I",word))[0]
            if not math.isfinite(value):
                raise ValueError("nonfinite reference field")
            return value
        if wire=="i":return word if word<2**31 else word-2**32
        if wire=="r":
            return {"argb":f"{word:08x}","rgba8":[(word>>n)&255 for n in (16,8,0,24)]}
        return word
    out=list(map(scalar,datum))
    return out[0] if n==1 else out


def _type(node):
    return node["kind"]+"."+node["operator"]


def _stored(node):
    spec=SCHEMA.get(_type(node))
    if spec is None:
        return {},[]
    expected,fields=spec
    words=node["words"]
    if expected is not None and len(words)!=expected:
        raise ValueError(f"{node['id']}: reference word layout changed")
    decl={}
    for item in node["catalogue_parameters"]:
        decl.setdefault(item["name"],item)
    result={};layout=[]
    for key,member,offset,kind in fields:
        if member not in decl:
            raise ValueError(f"{node['id']}: no declaration for {member}")
        result[key]=_decode(words,offset,kind)
        layout.append([key,member,decl[member]["line"],offset,kind])
    return result,layout


def _flatten(doc):
    records={}
    def add(node):
        k=node["id"]
        if k in records:
            raise ValueError(f"reference record repeats: {k}")
        records[k]=node
        for link in node["links"]:
            if "default" in link:add(link["default"])
    for page in doc["pages"]:
        for node in page["nodes"]:
            add(node)
    return records


def _visit(records,root):
    stack=[root];seen=set()
    while stack:
        k=stack.pop()
        if k not in seen:
            seen.add(k)
            yield k
            stack.extend(link["to"] for link in reversed(records[k]["dependencies"]))
        if len(seen)>4096:raise ValueError("reference closure outside admitted scope")


def _port_edges(node,records):
    edges=[]
    for dep in node["dependencies"]:
        index=dep["slot"];producer=records[dep["to"]]
        slot=node["links"][index] if index<len(node["links"]) else {}
        ports=node["layout_ports"]
        declared=ports[min(index,len(ports)-1)] if ports else {}
        edge={"producer":producer["id"],"slot":index,"binding":dep["type"],
              "serialized_selector":slot.get("selector"),"declared_kind":declared.get("type")}
        if dep["type"]=="named":
            # The declared Camera target is always named; this published
            # edge records the source identity, not any raw string or path.
            edge["resolved_store"]=producer["id"]
        if (node["operator"]=="Transform" and node["kind"]=="Wz4Render" and producer["kind"]=="Wz4Mesh"):
            edge["implicit_conversion"]="Mesh to RenderMesh"
        edges.append(edge)
    return edges


def _record_projection(node,records):
    stored,layout=_stored(node)
    row={"operator":_type(node),"source_record_offset":node["at"],"declaration":node["catalogue_location"],
         "inputs":_port_edges(node,records),"stored":stored,"word_layout":layout,
         "unprojected_words":len(node["words"])-sum(int(w[-1]) if w[-1].isdigit() else 1 for *_,w in layout)}
    if node["array"]:
        rows=node["array"]
        body=b"".join(struct.pack(f"<{len(r)}I",*r) for r in rows)
        row["array"]={"rows":len(rows),"lanes_stored_per_row":len(rows[0]),"payload_sha256":_digest(body),
                      "state":"typed interpolation and row values not exported"}
    if node["strings"] and _type(node) in ("Wz4Render.Camera","Wz4Render.ModSlice",
                                             "Wz4Render.ModLightEnv","Wz4Render.Transform"):
        row["script_slot_0_sha256"]=_digest(node["strings"][0].encode("utf-8"))
    return row


def _field(slice_parameters,slicer,sampler):
    return {"sources":[{"center":slice_parameters[f"pos{i}"],"strength":slice_parameters[f"size{i}"]}
                       for i in range(4)],
            "flags":slicer["flags"],"amplitude":slice_parameters["amp"],"bias":slice_parameters["bias"],
            "coverage_window":[slice_parameters["clipphase"],slice_parameters["clipphase"]+slice_parameters["clipsize"]],
            "tint_window":[slice_parameters["colphase"],slice_parameters["colphase"]+slice_parameters["colsize"]],
            "texture_amplitude":slice_parameters.get("texamp"),"sampler":sampler}


def _logical_camera(values):
    seed={k:v for k,v in values.items() if k not in ("clear_color",)}
    return seed


def _effective(clip,writer,camera,slicer,sampler,beat):
    t=evaluator.child_time(clip,beat)
    if t is None:
        raise ValueError("reference witness outside half-open gate")
    mod=evaluator.evaluate_script(writer["strings"][0],{k:v for k,v in _stored(writer)[0].items() if k!="color"},
                                  t,external={"fx":None})
    view=evaluator.evaluate_script(camera["strings"][0],_logical_camera(_stored(camera)[0]),t)
    field=_field(mod["effective"],slicer,sampler)
    field["tint_color"]=_stored(writer)[0]["color"]
    mode=int(view["effective"]["mode"])&15
    render_pose=None
    pose_unresolved=None
    if mode==3:
        pose_unresolved="shot-scoped spline not evaluated"
    elif int(view["effective"]["clear"])&16:
        pose_unresolved="orthographic projection not evaluated"
    else:
        render_pose=evaluator.camera_pose(mode,view["effective"])
    return {"beat":float(beat),"child_time":t,"field":field,"field_script_writes":mod["writes"],
            "unresolved_field":mod["unresolved"],
            "camera_parameters":{k:view["effective"][k] for k in ("target","position","rot","tilt","zoom","distance","splinetime")},
            "camera_script_writes":view["writes"],"camera_pose":render_pose,"unresolved_camera":pose_unresolved}


def _require_selected(closure,records,kind):
    match=[records[k] for k in closure if _type(records[k])==kind]
    if len(match)!=1:
        raise ValueError(f"expected exactly one {kind}, got {len(match)}")
    if len(match[0]["strings"])<1 and kind in ("Wz4Render.Camera","Wz4Render.ModSlice"):
        raise ValueError(f"{kind}: serialized script slot not present")
    return match[0]


def _scoped_spline(clip_id,records,consumer_id,symbol):
    """Resolve the nearest active Spline ancestor on every render path.

    RNSpline pushes its name while visiting its render children and pops
    afterwards. A same-named sibling, unrelated scene or non-render graph
    input is not a lexical binding. This is static, not spline evaluation.
    """
    if not isinstance(symbol,str) or not symbol:
        raise ValueError(f"{consumer_id}: missing serialized spline symbol")
    active=[(clip_id,())];matches=[];visits=0
    while active:
        k,ancestors=active.pop()
        visits+=1
        if visits>4096 or k in ancestors:
            raise ValueError(f"{clip_id}: spline ancestry outside admitted scope")
        row=records[k]
        path=(*ancestors,k)
        if k==consumer_id:
            providers=[key for key in reversed(ancestors)
                       if _type(records[key])=="Wz4Render.Spline" and records[key]["strings"][:1]==[symbol]]
            if not providers or not records[providers[0]]["array"]:
                raise ValueError(f"{consumer_id}: spline '{symbol}' has no active provider")
            matches.append((providers[0],path))
        elif row["kind"]=="Wz4Render":
            active.extend((dep["to"],path) for dep in reversed(row["dependencies"])
                          if records[dep["to"]]["kind"]=="Wz4Render")
    providers={k for k,_ in matches}
    if len(providers)!=1:
        raise ValueError(f"{consumer_id}: spline '{symbol}' has no unique active provider")
    provider=next(iter(providers))
    return {"symbol":symbol,"scope_clip":clip_id,"consumer":consumer_id,
            "provider":provider,"provider_kind":"Wz4Render.Spline","provider_string_slot":0,
            "render_paths":[path for _,path in matches],"evaluation":"not-evaluated"}


def _spline_bindings(clip_id,records,camera,writer,samples):
    out=[]
    if _stored(camera)[0]["mode"]&15==3:
        if len(camera["strings"])<2:
            raise ValueError(f"{camera['id']}: missing named camera spline slot")
        edge=_scoped_spline(clip_id,records,camera["id"],camera["strings"][1])
        out.append({**edge,"binding":"camera-spline-symbol","consumer_string_slot":1})
    needs={}
    for witness in samples:
        for field,symbol in witness["unresolved_field"].items():
            if not isinstance(symbol,str):
                raise ValueError(f"{writer['id']}: unadmitted unresolved spline assignment")
            needs.setdefault(symbol,set()).add(field)
    for symbol,fields in sorted(needs.items()):
        edge=_scoped_spline(clip_id,records,writer["id"],symbol)
        out.append({**edge,"binding":"script-spline-call","consumer_string_slot":0,
                    "affected_fields":sorted(fields)})
    return out


def _nw_evidence(scene,cue):
    sid=cue["id"]
    shots=[x for track in scene["cameras"] for x in track["shots"] if x["id"]==sid]
    if len(shots)!=1:
        raise ValueError(f"missing authored camera {sid}")
    scene_objects=[o for o in scene["objects"] if o["id"].startswith(sid+"_")]
    use={o["material"] for o in scene_objects}
    mats=[{"id":m["id"],"mode":m["surface_mask"]["mode"]}
          for m in scene["materials"] if m["id"] in use and m.get("surface_mask")]
    state={"clock":"exact authored cue boundary","in_shot_behavior":"unverified approximation",
           "camera_pose":"independently authored","carrier_and_material":"independently authored",
           "post":"not a source AO/DOF kernel reproduction"}
    if sid=="lattice_b" and mats and any(m["id"]=="lattice_b_carrier" and
            m["surface_mask"].get("bias_ramp") for m in scene["materials"] if m.get("surface_mask")):
        state["camera_pose"]="source-derived nominal FOV and sampled analytic pose"
        state["carrier_and_material"]="source-derived panel positions and timed clipping; finite plates, not exact original shading"
    if sid=="tilt" and cue["carrier"]=="source_tilt":
        state.update(camera_pose="source-derived target/camera projection with X reflected",
            carrier_and_material="source-derived regular animated panels, three-center sine coverage and diffuse lobes",
            post="source-shaped radial fog and cyan bloom approximation; original SSAO is not implemented")
    return {"camera":shots[0]["id"],"scene_objects":[o["id"] for o in scene_objects],
            "masked_materials":mats,"lights":[l["id"] for l in scene["lights"] if l["id"].startswith(sid+"_")],
            "state":state}


def _ordered(rows,key,operator,producers):
    row=rows[key]
    if row["operator"]!=operator or [x["producer"] for x in row["inputs"]]!=list(producers):
        raise ValueError(f"{key}: reference carrier dependency changed")
    return row["stored"]


def _lattice_panels(rows):
    # This witness uses the selected, exact three rigid families, not a
    # tolerant general mesh emulator. An unsupported transform fails closed.
    _ordered(rows,"p09/s026","Wz4Render.Render",("p09/s018","p09/s020","p09/s063","p09/s017","p09/s029"))
    render=_ordered(rows,"p09/s017","Wz4Render.Transform",("p09/s024",))
    _ordered(rows,"p09/s024","Wz4Mesh.SetMaterial",("p09/s019","p09/s025"))
    _ordered(rows,"p09/s019","AnyType.Load",("p06/s018",))
    _ordered(rows,"p09/s029","AnyType.Load",("p06/s031",))
    if (render["scale"]!=[1.]*3 or render["rotation_turns"]!=[0.]*3 or render["translation"]!=[0.]*3 or
            render["render_pass"]!=0):
        raise ValueError("unadmitted lattice_b render transform")
    return _regular_panel_families(rows)


def _regular_panel_families(rows):
    _ordered(rows,"p06/s018","AnyType.Store",("p06/s021",))
    _ordered(rows,"p06/s021","Wz4Mesh.Add",("p06/s023","p06/s024","p06/s020","p06/s032"))
    _ordered(rows,"p06/s023","AnyType.Nop",("p06/s022",))
    xform_x=_ordered(rows,"p06/s024","Wz4Mesh.Transform",("p06/s022",))
    xform_z=_ordered(rows,"p06/s020","Wz4Mesh.Transform",("p06/s022",))
    mult=_ordered(rows,"p06/s022","Wz4Mesh.Multiply",("p06/s019",))
    grid=_ordered(rows,"p06/s019","Wz4Mesh.Grid",())
    cube=_ordered(rows,"p06/s032","Wz4Mesh.Cube",())
    if (mult["flags"]!=1 or mult["scale"]!=[1.]*3 or mult["rotation_turns"]!=[0.]*3 or
            mult["translation"][0]!=0. or mult["translation"][2]!=0. or mult["translation"][1]<=0. or
            not 1<=mult["copies"]<=64 or grid["sides"]!=2 or grid["tessellation"]!=[1,1] or
            grid["size"]<=0. or cube["tessellation"]!=[1,1,1] or min(cube["side_lengths"])<=0.):
        raise ValueError("unadmitted lattice carrier parameters")
    for xform,rotation in [(xform_x,[.25,0.,0.]),(xform_z,[0.,0.,.25])]:
        if (xform["scale"]!=[1.]*3 or xform["translation"]!=[0.]*3 or xform["selection"]!=0 or
                xform["rotation_turns"]!=rotation):
            raise ValueError("unadmitted lattice family transform")
    span=grid["size"]/2
    count,step=mult["copies"],mult["translation"][1]
    centers=[(i-(count-1)/2)*step for i in range(count)]
    # Rotate the XZ plane and its local Y axis around X and Z respectively.
    families=[{"id":key,"axis":axis,"centers":centers if sign==1 else [-x for x in centers],"half_spans":[span]*2}
              for key,axis,sign in [("p06/s023",1,1),("p06/s024",2,1),("p06/s020",0,-1)]]
    box=cube["side_lengths"]
    return families+[{"id":"p06/s032","axis":i,"centers":[-box[i]/2,box[i]/2],
                     "half_spans":[box[j]/2 for j in range(3) if j!=i]} for i in range(3)]


def _lattice_comparison(root,rows,witness):
    from dataclasses import asdict
    import nw03_compiler
    import nw13_film
    import nw13_scene

    tick=1080000
    families=_lattice_panels(rows)
    pose=witness["camera_pose"]
    events=evaluator.panel_intersections(families,pose["eye"],pose["forward"],*pose["near_far"])
    accepted=[]
    for distance,axis,center,point,key in events:
        phase,covered,tint=evaluator.evaluate_field(witness["field"],point)
        if covered:
            accepted.append({"family":key,"axis":axis,"plane_center":center,"distance":distance,"position":point,
                             "field_phase":phase,"tint_enabled":tint})
    if not accepted:
        raise ValueError("missing source-specific geometric ray witness")
    graph=nw03_compiler.load_graph(root/(BASE+".nwgraph"))
    film=graph.nodes["film"]
    oracle=nw13_film.FrameOracle(graph,film)
    camera=nw13_scene.camera_state(oracle.scene,tick)
    if camera.shot_id!="lattice_b":
        raise ValueError("authored film does not select the witness shot")
    _,recipes=nw13_film.graph_geometry(graph,film)
    objects=[]
    for key in sorted(k for k in oracle.scene.objects if k.startswith("lattice_b_web_")):
        geometry=oracle.scene.objects[key].geometry
        def recipe(row):
            return {k:row[k] for k in ("id","operator","parameters")} | {"children":[recipe(child) for child in row["children"]]}
        objects.append({"id":key,"geometry":recipe(recipes[geometry])})
    material=oracle.scene.materials["lattice_b_carrier"]
    current_mask=material.surface_mask
    if current_mask is None:
        raise ValueError("missing authored lattice surface mask")
    renderer=oracle.renderer
    renderer.action_tick=oracle.timing.at(tick)["action_tick"]
    ray=tuple(a+b*camera.near for a,b in zip(camera.position,camera.forward,strict=True))
    hit=renderer.trace(ray,camera.forward,max_distance=camera.far-camera.near)
    current_hit=({"object_id":hit.object_id,"position":hit.position,"eye_distance":hit.distance+camera.near}
                 if hit is not None else None)
    return _rounded({"tick":tick,"seconds":tick/clock.RATE,
            "reference":{"carrier_families":families,"sky_store":"p06/s031",
                         "lighting_records":["p09/s063","p09/s023","p09/s025"],
                         "sky_color":rows["p06/s026"]["stored"]["color"],
                         "camera_pose":pose,"field":witness["field"],
                         "center_ray":{"geometric_crossings":len(events),"coverage_accepted_crossings":len(accepted),
                                       "first_accepted_geometric_crossing":accepted[0]}},
            "nodewerk":{"camera_pose":asdict(camera),"carrier_objects":objects,"surface_mask":asdict(current_mask),
                        "coordinate_mapping":"reflect the source X axis and translate into the shot cell" if material.diffuse_lobes else None,
                        "diffuse_lobes":asdict(material.diffuse_lobes) if material.diffuse_lobes else None,
                        "center_ray":{"first_accepted_geometric_crossing":current_hit,
                                      "unresolved":bool(renderer.unresolved_rays)}},
            "comparison_scope":"Source geometric crossing before culling, shading, post and sky; current graph compiled independently. "
                "Structural/temporal witnesses at the same tick, not comparing coordinate units, pixel colors or visibility."})



def _tilt_audit(nodes, rows, witnesses):
    """Trace the source's in-shot geometry without inventing post effects."""
    _ordered(rows,"p09/s042","Wz4Render.Render",("p09/s034","p09/s036","p09/s043","p09/s033","p09/s031"))
    bloom=_ordered(rows,"p09/s010","Wz4Render.Bloom",("p09/s037",))
    _ordered(rows,"p09/s037","Wz4Render.SSAO",("p09/s042",))
    if (len(nodes["p09/s010"]["words"])!=27 or nodes["p09/s010"]["strings"]!=[""]
            or bloom["screen_mask"]!=1 or any(bloom[k] for k in ("use_alpha","use_depth","multiply_screen","composite","debug"))
            or bloom["mask_color"]["argb"]!="ffffffff" or bloom["mask_amplitude"]!=1 or bloom["mask_bias"]!=0
            or bloom["screen_color"]["argb"]!="ffffffff" or bloom["screen_amplitude"]!=1):
        raise ValueError("unadmitted Tilt bloom threshold, inputs or blend")
    render=_ordered(rows,"p09/s033","Wz4Render.Transform",("p09/s040",))
    _ordered(rows,"p09/s040","Wz4Mesh.SetMaterial",("p09/s035","p09/s041"))
    _ordered(rows,"p09/s035","AnyType.Load",("p06/s018",))
    _ordered(rows,"p09/s031","AnyType.Load",("p06/s031",))
    _ordered(rows,"p06/s031","AnyType.Store",("p06/s030",))
    _ordered(rows,"p06/s030","Wz4Mesh.SetMaterial",("p06/s029","p06/s027"))
    _ordered(rows,"p06/s029","Wz4Mesh.Invert",("p06/s028",))
    sky=_ordered(rows,"p06/s028","Wz4Mesh.Cube",())
    carrier=_ordered(rows,"p09/s041","ModMtrl.ModMaterial",("p09/s066","p09/s044"))
    sky_mat=_ordered(rows,"p06/s027","ModMtrl.ModMaterial",("p06/s026",))
    lobes=_ordered(rows,"p09/s066","ModShader.Lambert",())
    fog=_ordered(rows,"p09/s036","Wz4Render.ModLightEnv",())
    if (render["render_pass"]!=0 or fog["environment"]!=0 or fog["render_pass"]!=0 or fog["features"]!=1
            or not all(mat["features"]&1 and mat["feature_flags"]==0 and mat["flags"]==19
                       for mat in (carrier,sky_mat)) or lobes["light_lobes"]!=7
            or nodes["p09/s036"]["strings"]!=[""]):
        raise ValueError("unadmitted tilt fog, diffuse or material state")
    families=_regular_panel_families(rows)
    panels,outer=families[:3],families[3:]
    audited=[]
    for witness in witnesses:
        source=nodes["p09/s033"]
        if len(source["strings"])!=1:
            raise ValueError("missing tilt transform program")
        active=evaluator.evaluate_script(source["strings"][0],
            {"scale":render["scale"],"rot":render["rotation_turns"],"trans":render["translation"]},witness["child_time"])
        params=active["effective"]
        sx,sy,sz=params["scale"]
        angle,pitch,yaw=params["rot"]
        if (active["unresolved"] or not 0<sx==sy==sz or pitch or yaw or
                active["writes"]!=["rot.x","trans.x"]):
            raise ValueError("unadmitted tilt transform behavior")
        pose=witness["camera_pose"]
        if pose is None:
            raise ValueError("missing tilt perspective camera pose")
        eye=pose["eye"];direction=pose["forward"];near,far=pose["near_far"]
        local=lambda v:evaluator._rotate_basis(v,(-angle,0.,0.))
        origin=tuple(p/sx for p in local(tuple(a-b for a,b in zip(eye,params["trans"],strict=True))))
        ray=local(direction)
        # The outward source box cannot contribute from an inside ray origin.
        # The separate inward black sky is so distant that its same fog is
        # saturated before the closest face, not evaluated at TRACE_LIMIT.
        sky_radius=math.hypot(*(h/2+abs(p) for h,p in zip(sky["side_lengths"],eye,strict=True)))
        if (any(abs(a+near*b/sx)>=max(f["centers"]) for a,b,f in zip(origin,ray,outer,strict=True))
                or min(h/2-abs(p) for h,p in zip(sky["side_lengths"],eye,strict=True))
                   <=fog["fog_near"]+fog["fog_span"] or not sky_radius<far):
            raise ValueError("tilt culling or sky saturation not established")
        events=evaluator.panel_intersections(panels,origin,ray,near/sx,far/sx)
        accepted=[]
        for d,axis,center,_,pid in events:
            distance=d*sx
            point=tuple(a+distance*b for a,b in zip(eye,direction,strict=True))
            phase,covered,tint=evaluator.evaluate_field(witness["field"],point)
            if covered:
                accepted.append({"family":pid,"axis":axis,"local_center":center,"eye_distance":distance,
                                 "world_point":point,"phase":phase,"tint_enabled":tint,
                                 "radial_fog_gain":evaluator.radial_fog_gain(distance,fog)})
        audited.append({"child_time":witness["child_time"],"transform":params,
                        "camera_eye":eye,"center_ray":{"panel_crossings":len(events),
                            "covered_crossings":len(accepted),"first":next(iter(accepted),None)}})
    return _rounded({"ordered_render":"p09/s042","animated_carrier":"p09/s033","regular_carrier":"p06/s018",
        "carrier_panels_two_sided":True,"outer_carrier_cube_culled_at_center_ray_origins":True,
        "radial_fog":"p09/s036","fog_materials":["p09/s041","p06/s027"],"sky":"p06/s031",
        "sky_saturated_fog_gain":evaluator.radial_fog_gain(sys.float_info.max,fog),
        "post_source_outer_to_inner":["p09/s010","p09/s037"],
        "bloom_screen_only":True,"omitted_original_ao":"p09/s037",
        "witnesses":audited,"unmodeled":["raster shading and original post chain","Nodewerk graph still independently authored"]})


def _rounded(value):
    # Stable stored fields keep their input binary32 representation. Only
    # derived arithmetic witnesses are rounded for reproducible JSON bytes.
    if type(value) is float:return round(value,12) or 0.
    if isinstance(value,dict):return {k:_rounded(v) for k,v in value.items()}
    if isinstance(value,(tuple,list)):return [_rounded(x) for x in value]
    return value


def report(source,root=ROOT):
    source=Path(source)
    raw_catalogue=(root/"references/operator_catalog/werkkzeug4.json").read_bytes()
    if _digest(raw_catalogue)!=CATALOGUE_SHA256:
        raise ValueError("reference catalogue bytes differ from the pinned identity")
    catalogue=json.loads(raw_catalogue)
    if catalogue["source_revision"]!=REVISION:
        raise ValueError("reference revision mismatch")
    doc=wz4_inspect.document(source)
    if doc["sha256"]!=wz4_inspect.SHA256["fr-062_party.wz4"]:
        raise ValueError("reference source bytes differ from the pinned party identity")
    if doc["options"]["beats_per_second_q16"]!=clock.BEAT_Q16:
        raise ValueError("reference document does not use the verified beat rate")
    doc=wz4_inspect.bind_document(doc,catalogue)
    nodes=_flatten(doc)
    cue_data=(root/(BASE+".cues.json")).read_bytes();scene_data=(root/(BASE+".scene.json")).read_bytes()
    scene=json.loads(scene_data)
    cues=json.loads(cue_data)["visual"]
    if tuple((x["start_beat"],x["id"]) for x in cues)!=clock.SECTIONS:
        raise ValueError("Nodewerk cue ledger drifted")
    projected={}
    shots=[]
    for cue in cues:
        root_key=cue["reference"];clip_node=nodes[root_key]
        if _type(clip_node)!="Wz4Render.Clip":
            raise ValueError("cue root no longer resolves to a Clip")
        chain=list(_visit(nodes,root_key))
        unresolved={k:nodes[k]["unresolved"] for k in chain if nodes[k]["unresolved"]}
        if unresolved:
            raise ValueError("unresolved explicit dependencies in the admitted source")
        projected.update({k:_record_projection(nodes[k],nodes) for k in chain})
        clip=_stored(clip_node)[0]
        if (clip["start_beat"],clip["start_beat"]+clip["duration_beats"])!=(cue["start_beat"],cue["end_beat"]):
            raise ValueError("source clip gate differs from authored cue")
        if (clock.at_beat(cue["start_beat"]),clock.at_beat(cue["end_beat"]))!=(cue["start_tick"],cue["end_tick"]):
            raise ValueError("authored tick does not match the sample clock")
        writer=_require_selected(chain,nodes,"Wz4Render.ModSlice")
        camera=_require_selected(chain,nodes,"Wz4Render.Camera")
        slicer=_require_selected(chain,nodes,"ModShader.SphereSlicer")
        parameters=_stored(slicer)[0]
        if not (parameters["flags"]&4 and _stored(writer)[0]["environment"]==0):
            raise ValueError("unadmitted frame field binding")
        connections=slicer["dependencies"]
        if len(connections)>1:raise ValueError("unadmitted multiple slicer samplers")
        sampler=connections[0]["to"] if connections else None
        samples=[_effective(clip,writer,camera,parameters,sampler,
                            Fraction(cue["start_beat"])+clip["duration_beats"]*quarter/4)
                 for quarter in (1,2,3)]
        if cue["id"]=="lattice_b":
            samples.append(_effective(clip,writer,camera,parameters,sampler,
                                     Fraction(1080000*clock.BEAT_Q16,clock.RATE*(1<<16))))
        shots.append({"id":cue["id"],"clip":root_key,"nodes":chain,
                      "source": {"camera":camera["id"],"writer":writer["id"],"slicer":slicer["id"],"sampler":sampler,
                                 "carrier_stores":[{"record":k,"id":CARRIERS[k]} for k in chain if k in CARRIERS],
                                 "symbol_bindings":_spline_bindings(root_key,nodes,camera,writer,samples),
                                 "post_order":[k for k in chain if _type(nodes[k]) in POST]},
                      "witnesses":_rounded(samples),"nodewerk":_nw_evidence(scene,cue)})
    witness=next(c["witnesses"][-1] for c in shots if c["id"]=="lattice_b")
    return {"format":"nw19.source-to-scene-fidelity","version":1,"source_revision":REVISION,
            "source_sha256":doc["sha256"],"catalogue_sha256":CATALOGUE_SHA256,"source_anchors":SOURCE_ANCHORS,
            "nodewerk_inputs":{"cues_sha256":_digest(cue_data),"scene_sha256":_digest(scene_data),
                               "graph_sha256":_digest((root/(BASE+".nwgraph")).read_bytes())},
            "evidence_level":"typed static playback graph and independently evaluated mathematical witnesses, not raster equivalence",
            "clips":shots,"records":{k:projected[k] for k in sorted(projected)},
            "lattice_b_comparison":_lattice_comparison(root,projected,witness),
            "tilt_source_audit":_tilt_audit(nodes,projected,
                next(c["witnesses"] for c in shots if c["id"]=="tilt"))}


def encode(report_value):
    # One line per row keeps insertion and map diffs reviewable.
    head={k:v for k,v in report_value.items() if k not in ("clips","records")}
    rows=[json.dumps(x,ensure_ascii=True,separators=(",",":"),allow_nan=False) for x in report_value["clips"]]
    records=[json.dumps(k)+":"+json.dumps(v,ensure_ascii=True,separators=(",",":"),allow_nan=False)
             for k,v in report_value["records"].items()]
    return (json.dumps(head,indent=2,ensure_ascii=True,allow_nan=False)[:-2]+",\n  \"clips\":[\n    "+
            ",\n    ".join(rows)+"\n  ],\n  \"records\":{\n    "+",\n    ".join(records)+"\n  }\n}\n").encode()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference",type=Path,required=True,help="path to the exact public fr-062_party.wz4")
    parser.add_argument("--output",type=Path,default=OUTPUT)
    parser.add_argument("--check",action="store_true",help="verify exact output bytes instead of writing")
    args=parser.parse_args()
    generated=encode(report(args.reference))
    if args.check:
        if args.output.read_bytes()!=generated:
            raise SystemExit("semantic fidelity projection needs regeneration")
    else:
        args.output.write_bytes(generated)


if __name__=="__main__":
    main()
