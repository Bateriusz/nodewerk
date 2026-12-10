"""Closed editable retained-image/fragment source, independent of Bunt v1.

Source admission and CPU geometry here are not a native renderer or fidelity
oracle. Lowering generates GPU initialization and the exact owned draw bank.
"""
from dataclasses import dataclass
import math
import re

import nw06_retained_contract as contract
import nw06_retained_mesh as mesh
from nw06_raster import object_exact, integer, f32, vector, strict_json, effective_render_extent


def fail(label, message):
    raise ValueError(f"retained {label}: {message}")


def node_values(node):
    output, residency, _, spec = contract.OPERATORS[node.operator_id]
    object_exact(node.params, tuple(spec), node.node_id)
    if node.residency != residency: fail(node.node_id, "incorrect typed residency")
    if node.operator_id in contract.INITIALIZATION_ONLY and node.frequency != "initialization":
        fail(node.node_id, "recipe must be initialization-only")
    if node.frequency not in ("initialization", "frame"): fail(node.node_id, "unsupported frequency")
    result = {}
    for key, typ in spec.items():
        raw = node.params[key]
        if typ in ("enum", "string"):
            if len(raw) != 1: fail(key, "expected one quoted value")
            result[key] = raw[0]
        else:
            words = [w for token in raw for w in re.split(r"[,\s]+", token) if w]
            count = 2 if typ == "int2" else 1
            if len(words) != count or any(not re.fullmatch(r"-?(0|[1-9][0-9]*)", w) for w in words):
                fail(key, "expected decimal integer components")
            values = tuple(int(w) for w in words)
            result[key] = values if count > 1 else values[0]
    return result


def _list(value, low, high, at):
    if type(value) is not list or not low <= len(value) <= high: fail(at, f"expected {low}..{high} rows")
    return value


def _srt(value, at):
    result = vector(value, 9, -4096, 4096, at)
    if any(abs(x) < 2**-16 for x in result[:3]): fail(at, "singular scale")
    return result


def _rgb(value, at): return vector(value, 3, 0, 1, at)


def primitive(raw, at):
    object_exact(raw, ("id", "kind", "tessellation", "flags", "srt"), at)
    ident = integer(raw["id"], 0, 65535, at+".id")
    kind = raw["kind"]
    if kind not in ("box", "grid", "cylinder8"): fail(at, "unknown primitive")
    tess = vector(raw["tessellation"], 3, 1, 32, at+".tessellation", True)
    flags = integer(raw["flags"], 0, 15, at+".flags")
    if kind == "grid" and (tess[2] != 1 or flags > 3): fail(at, "grid shape/flags")
    if kind == "cylinder8" and (tess != (8,1,1) or flags != 0): fail(at, "only the closed cylinder8 recipe is admitted")
    return dict(id=ident, kind=kind, tessellation=tess, flags=flags, srt=_srt(raw["srt"], at+".srt"))


def steps(raw, at):
    result = []
    for i, row in enumerate(_list(raw, 0, 48, at)):
        label = f"{at}[{i}]"
        if type(row) is not dict: fail(label, "expected object")
        op = row.get("op")
        if op in ("position_srt", "uv_srt"):
            object_exact(row, ("op", "mask", "srt"), label)
            result.append(dict(op=op, mask=integer(row["mask"],0,255,label+".mask"), srt=_srt(row["srt"],label+".srt")))
        elif op == "select_box":
            object_exact(row,("op","bit","center","size"),label)
            bit=integer(row["bit"],1,128,label+".bit")
            if bit & (bit-1): fail(label,"selection needs one mask bit")
            result.append(dict(op=op,bit=bit,center=vector(row["center"],3,-128,128,label+".center"),
                               size=vector(row["size"],3,2**-16,256,label+".size")))
        elif op == "drop_faces":
            object_exact(row,("op","mask"),label)
            result.append(dict(op=op,mask=integer(row["mask"],1,255,label+".mask")))
        elif op == "invert":
            object_exact(row,("op",),label); result.append(dict(op=op))
        elif op == "uv_project":
            object_exact(row,("op","srt"),label)
            result.append(dict(op=op,srt=_srt(row["srt"],label+".srt")))
        elif op == "bend":
            object_exact(row,("op","a","b","range"),label)
            interval=vector(row["range"],2,-128,128,label+".range")
            if interval[1]-interval[0] < 2**-16: fail(label,"empty bend domain")
            result.append(dict(op=op,a=_srt(row["a"],label+".a"),b=_srt(row["b"],label+".b"),range=interval))
        else: fail(label,"unknown mesh step")
    return tuple(result)


def assembly(raw, at="assembly"):
    object_exact(raw,("version","prototypes","placements","transform"),at)
    integer(raw["version"],1,1,at+".version")
    prototypes=tuple(primitive(row,f"{at}.prototype[{i}]") for i,row in enumerate(_list(raw["prototypes"],1,contract.MAX_PROTOTYPES,at)))
    ids={p["id"] for p in prototypes}
    if len(ids)!=len(prototypes): fail(at,"duplicate prototype ID")
    placements=[]; used=set()
    for i,row in enumerate(_list(raw["placements"],1,contract.MAX_PLACEMENTS,at+".placements")):
        label=f"{at}.placement[{i}]"
        object_exact(row,("prototype","material","steps"),label)
        ref=integer(row["prototype"],0,65535,label+".prototype")
        if ref not in ids: fail(label,"foreign primitive")
        used.add(ref)
        placements.append(dict(prototype=ref,material=integer(row["material"],0,65535,label+".material"),steps=steps(row["steps"],label+".steps")))
    if used!=ids: fail(at,"unreferenced primitive")
    return dict(version=1,prototypes=prototypes,placements=tuple(placements),transform=_srt(raw["transform"],at+".transform"))


def fragments(raw, at="fragments"):
    object_exact(raw,("version","branches","extrude","flatness","motion"),at)
    integer(raw["version"],1,1,at+".version")
    branches=[]; ids=set()
    for i,row in enumerate(_list(raw["branches"],1,4,at+".branches")):
        label=f"{at}.branch[{i}]"
        object_exact(row,("id","primitive","steps","displacement","uv_source","uv_srt","translation"),label)
        ident=integer(row["id"],0,65535,label+".id")
        if ident in ids: fail(label,"duplicate branch ID")
        ids.add(ident); p=primitive(row["primitive"],label+".primitive")
        if p["kind"] not in ("box","grid"): fail(label,"fragment source must be quads")
        noise=row["displacement"]
        if noise is not None:
            object_exact(noise,("center","size","domain","amplitude"),label+".displacement")
            noise=dict(center=vector(noise["center"],3,-128,128,label),size=vector(noise["size"],3,2**-16,256,label),
                       domain=vector(noise["domain"],3,2**-16,16,label),amplitude=vector(noise["amplitude"],3,-1,1,label))
        if row["uv_source"] not in ("position","uv"): fail(label,"unknown UV source")
        branches.append(dict(id=ident,primitive=p,steps=steps(row["steps"],label),displacement=noise,
                             uv_source=row["uv_source"],uv_srt=_srt(row["uv_srt"],label),translation=vector(row["translation"],3,-128,128,label)))
    m=raw["motion"]
    object_exact(m,("seed","center","rotation_rate","gravity","delay_constant","delay_distance","delay_power","delay_random",
                    "source_time_scale","time_scale","time_offset","translation","rng_axes"),at+".motion")
    if m["rng_axes"]!="zyx": fail(at,"only explicit zyx rotation draw order is admitted")
    motion=dict(seed=integer(m["seed"],1,1,at),center=vector(m["center"],3,-128,128,at),rotation_rate=vector(m["rotation_rate"],3,0,8,at),
                gravity=vector(m["gravity"],3,-64,64,at),translation=vector(m["translation"],3,-128,128,at),rng_axes="zyx")
    for key,low,high in (("delay_constant",0,16),("delay_distance",0,4),("delay_power",.125,2),("delay_random",0,4),
                         ("source_time_scale",0,1),("time_scale",0,16),("time_offset",0,16)):
        motion[key]=f32(m[key],low,high,at+"."+key)
    return dict(version=1,branches=tuple(branches),extrude=f32(raw["extrude"],.001,2,at),
                flatness=f32(raw["flatness"],0,.5,at),motion=motion)


def palette(raw, at="materials"):
    object_exact(raw,("version","rows"),at); integer(raw["version"],1,1,at)
    result=[]; ids=set(); dark=False
    for row in _list(raw["rows"],1,32,at):
        object_exact(row,("id","kind","state","color0","color1","period","modulation"),at)
        ident=integer(row["id"],0,65535,at)
        if ident in ids: fail(at,"duplicate material ID")
        ids.add(ident)
        kind=row["kind"]; state=row["state"]
        if kind not in ("flat","brick","rust","garage","glass","cutout","sign","darken"): fail(at,"unknown material pattern")
        expected="cutout" if kind=="cutout" else "darken" if kind=="darken" else "opaque"
        if state!=expected: fail(at,"material pattern/state mismatch")
        if dark and state!="darken": fail(at,"darkening passes must be terminal")
        dark=dark or state=="darken"
        result.append(dict(id=ident,kind=kind,state=state,color0=_rgb(row["color0"],at),color1=_rgb(row["color1"],at),
                           period=vector(row["period"],2,2**-16,16,at),modulation=f32(row["modulation"],0,.25,at)))
    return tuple(result)


def fixed_camera(raw, at="producer camera"):
    object_exact(raw,("position","rotation_turns","projection_scale","near","far","ambient","default_light"),at)
    light=raw["default_light"]
    object_exact(light,("position","rgb","range","gain"),at)
    return dict(position=vector(raw["position"],3,-4096,4096,at),rotation_turns=vector(raw["rotation_turns"],3,-16,16,at),
                projection_scale=vector(raw["projection_scale"],2,.125,32,at),near=f32(raw["near"],.0625,16,at),far=f32(raw["far"],32,4096,at),
                ambient=_rgb(raw["ambient"],at),default_light=dict(position=vector(light["position"],3,-4096,4096,at),
                rgb=_rgb(light["rgb"],at),range=f32(light["range"],.125,4096,at),gain=f32(light["gain"],0,4,at)))


def camera(raw, at="receiver camera"):
    object_exact(raw,("interpolation","keys","near","far","time_scale"),at)
    if raw["interpolation"]!="hermite_time": fail(at,"expected time-aware Hermite keys")
    rows=[]
    for row in _list(raw["keys"],2,8,at):
        object_exact(row,("time","position","rotation_turns","zoom"),at)
        rows.append(dict(time=f32(row["time"],0,1,at),position=vector(row["position"],3,-128,128,at),
                         rotation_turns=vector(row["rotation_turns"],3,-16,16,at),zoom=f32(row["zoom"],.125,16,at)))
    if rows[0]["time"]!=0 or rows[-1]["time"]!=1 or any(b["time"]-a["time"]<2**-16 for a,b in zip(rows,rows[1:])):
        fail(at,"keys must strictly span 0..1")
    return dict(interpolation="hermite_time",keys=tuple(rows),near=f32(raw["near"],.0625,16,at),
                far=f32(raw["far"],32,4096,at),time_scale=f32(raw["time_scale"],0,1,at))


def lights(raw, at="lights"):
    object_exact(raw,("ambient","rows","shadow_size","shadow_near","shadow_bias"),at)
    if raw["shadow_size"]!=512: fail(at,"shadow faces must be 512 square")
    rows=[]
    for row in _list(raw["rows"],2,2,at):
        object_exact(row,("id","kind","rotation_turns","position","rgb","gain","range"),at)
        if row["kind"] not in ("directional","point"): fail(at,"unknown light")
        rows.append(dict(id=integer(row["id"],1,65535,at),kind=row["kind"],rotation_turns=vector(row["rotation_turns"],3,-16,16,at),
                         position=vector(row["position"],3,-4096,4096,at),rgb=_rgb(row["rgb"],at),gain=f32(row["gain"],0,4,at),range=f32(row["range"],1,4096,at)))
    if tuple(r["kind"] for r in rows)!=("directional","point") or rows[0]["id"]==rows[1]["id"]:
        fail(at,"expected distinct directional then point light")
    return dict(ambient=_rgb(raw["ambient"],at),rows=tuple(rows),shadow_size=512,
                shadow_near=f32(raw["shadow_near"],.0625,.5,at),shadow_bias=f32(raw["shadow_bias"],0,.001,at))


@dataclass(frozen=True)
class RetainedScene:
    node_id: str
    source_nodes: tuple
    width: int
    height: int
    duration: int
    aspect: tuple
    assembly: dict
    palette: tuple
    producer_camera: dict
    fragments: dict
    camera: dict
    lights: dict
    grade: dict
    output_view: str
    ranges: tuple
    triangles: tuple
    faces: tuple

    @property
    def viewport(self):
        a,b=self.aspect; w=min(self.width,self.height*a//b); h=min(self.height,self.width*b//a)
        return ((self.width-w)//2,(self.height-h)//2,w,h)


def read(document):
    nodes=document.nodes; presents=[n for n in nodes.values() if n.operator_id=="nw.render.present"]
    if len(presents)!=1: fail("closure","one Present required")
    reached=set()
    def source(n,port,expected):
        pair=n.inputs.get(port)
        if pair is None or pair[0] not in nodes: fail(n.node_id,"missing producer "+port)
        result=nodes[pair[0]]
        if result.operator_id!=expected or pair[1]!=("image" if expected in contract.RENDER_OPERATORS else "out"):
            fail(n.node_id,"unexpected producer on "+port)
        reached.add(result.node_id); return result
    reached.add(presents[0].node_id)
    render=source(presents[0],"image","nw.render.retained_passes")
    image=source(render,"texture","nw.texture.render_once")
    house=source(image,"mesh","nw.mesh.assembly")
    receiver=source(render,"mesh","nw.mesh.fragments")
    if reached!=set(nodes): fail("closure","dead side source or undeclared dependency")
    rv,iv,hv,fv=(node_values(n) for n in (render,image,house,receiver))
    if iv["mips"]!="wz3_rgba15_full": fail("mips","expected complete Wz3 RGBA15 chain")
    if rv["output_view"] not in ("receiver","retained_level0") or rv["observed_image"]!=0:
        fail("output_view","view must select the actual declared image")
    a=assembly(strict_json(hv["recipe"],house.node_id)); p=palette(strict_json(iv["materials"],image.node_id))
    ranges,triangles=mesh.assembly_ranges(a,tuple(row["id"] for row in p))
    if len(triangles)>contract.MAX_PRODUCER_TRIANGLES: fail("assembly","triangle count exceeds 4096")
    for _,_,face in mesh.assembly_faces(a):
        for point in face.positions:
            if max(map(abs,mesh.srt(point,a["transform"])))>128: fail("assembly","position exceeds 128")
        if any(max(map(abs,u))>4096 for u in face.uv): fail("assembly","UV exceeds finite bound")
    f=fragments(strict_json(fv["recipe"],receiver.node_id)); faces=mesh.receiver_faces(f)
    if not 1<=len(faces)<=contract.MAX_FRAGMENTS: fail("fragments","expected 1..1024 active quads")
    if any(len(face.positions)!=4 or max(abs(x) for p in face.positions for x in p)>128 for _,face in faces):
        fail("fragments","invalid quad or position bound")
    grade=strict_json(rv["grade"],render.node_id)
    object_exact(grade,("c0","c1","gain"),"grade")
    grade=dict(c0=_rgb(grade["c0"],"grade"),c1=_rgb(grade["c1"],"grade"),gain=f32(grade["gain"],0,4,"grade"))
    width,height=effective_render_extent(document)
    integer(width,2,8192,"width");integer(height,2,8192,"height")
    aspect=vector(rv["content_aspect"],2,1,65535,"aspect",True)
    if math.gcd(*aspect)!=1: fail("aspect","must be reduced")
    if rv["output_view"]=="retained_level0" and (width,height)!=(512,512): fail("observation","retained view requires 512 square")
    return RetainedScene(render.node_id,tuple(sorted(nodes)),width,height,integer(rv["duration_ticks"],1,0xfffffffe,"duration"),aspect,
                         a,p,fixed_camera(strict_json(iv["camera"],image.node_id)),f,camera(strict_json(rv["camera"],render.node_id)),
                         lights(strict_json(rv["lights"],render.node_id)),grade,rv["output_view"],ranges,triangles,faces)
