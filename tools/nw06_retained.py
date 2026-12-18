"""Closed editable retained-image/fragment source, independent of Bunt v1.

Source admission and CPU geometry here are not a native renderer or fidelity
oracle. Lowering generates GPU initialization and the exact owned draw bank.
"""
from dataclasses import dataclass, replace
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext
from functools import lru_cache
import hashlib
import math
import re
import struct

import nw06_retained_contract as contract
import nw06_retained_mesh as mesh
import nw06_retained_layout as abi
from nw06_raster import (object_exact, integer, f32, vector, strict_json, effective_render_extent,
                         _directional_numbers)


def fail(label, message):
    raise ValueError(f"retained {label}: {message}")


def node_values(node):
    specs = contract.operator_specs(node.version)
    if node.operator_id not in specs:
        fail(node.node_id, "unsupported retained operator version")
    output, residency, _, spec = specs[node.operator_id]
    optional = (contract.V12_OPTIONAL_PARAMETERS if node.version in (*contract.COMPOSITION_VERSIONS, contract.V16) else
                contract.V10_OPTIONAL_PARAMETERS if node.version == contract.V10 else frozenset())
    object_exact(node.params, tuple(key for key in spec if key not in optional or key in node.params), node.node_id)
    if node.residency != residency: fail(node.node_id, "incorrect typed residency")
    if node.operator_id in contract.INITIALIZATION_ONLY and node.frequency != "initialization":
        fail(node.node_id, "recipe must be initialization-only")
    if node.frequency not in ("initialization", "frame"): fail(node.node_id, "unsupported frequency")
    result = {}
    for key, typ in spec.items():
        if key in optional and key not in node.params:
            continue
        raw = node.params[key]
        if typ in ("enum", "string"):
            if len(raw) != 1: fail(key, "expected one quoted value")
            result[key] = raw[0]
        elif node.version in (contract.V5, contract.V6, contract.V7, contract.V10, contract.V11, contract.V12, contract.V13, contract.V14, contract.V15, contract.V16):
            # These source versions follow the native Vec2 / Int readers.
            # Quoted whitespace cannot become extra vector components, and
            # a scalar never splits commas. Leave legacy version spelling intact.
            if typ == "int2":
                values = _directional_numbers(raw, 2, key)
                if any(not math.isfinite(v) or not v.is_integer() for v in values):
                    fail(key, "expected finite integer components")
                result[key] = tuple(int(v) for v in values)
            else:
                if len(raw) != 1 or not re.fullmatch(r"[+-]?[0-9]+", raw[0]):
                    fail(key, "expected one native decimal integer")
                digits = raw[0].lstrip("+-").lstrip("0") or "0"
                if len(digits) > 19: fail(key, "integer outside int64")
                value = (-1 if raw[0].startswith("-") else 1)*int(digits)
                if not -(1 << 63) <= value < 1 << 63: fail(key, "integer outside int64")
                result[key] = value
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


def assembly(raw, at="assembly", *, version=1):
    fields = ("version", "prototypes", "placements", "transform")
    if version == 2 and "range_order" in raw:
        fields += ("range_order",)
    object_exact(raw, fields, at)
    integer(raw["version"], version, version, at+".version")
    prototypes=tuple(primitive(row,f"{at}.prototype[{i}]") for i,row in enumerate(_list(raw["prototypes"],1,contract.MAX_PROTOTYPES,at)))
    ids={p["id"] for p in prototypes}
    if len(ids)!=len(prototypes): fail(at,"duplicate prototype ID")
    placements=[]; used=set()
    maximum = contract.MAX_V2_PLACEMENTS if version == 2 else contract.MAX_PLACEMENTS
    for i,row in enumerate(_list(raw["placements"],1,maximum,at+".placements")):
        label=f"{at}.placement[{i}]"
        fields = ("prototype", "material", "steps")
        object_exact(row, fields + (("source_pass",) if version == 2 else ()), label)
        ref=integer(row["prototype"],0,65535,label+".prototype")
        if ref not in ids: fail(label,"foreign primitive")
        used.add(ref)
        placements.append(dict(prototype=ref,material=integer(row["material"],0,65535,label+".material"),steps=steps(row["steps"],label+".steps")))
        if version == 2:
            placements[-1]["source_pass"] = integer(row["source_pass"], 0, 65535, label+".source_pass")
    if used!=ids: fail(at,"unreferenced primitive")
    result = dict(version=version, prototypes=prototypes, placements=tuple(placements),
                  transform=_srt(raw["transform"],at+".transform"))
    if "range_order" in raw:
        result["range_order"] = tuple(vector(pair, 2, 0, 65535, at+".range_order", True)
                                      for pair in _list(raw["range_order"], 1, 80, at+".range_order"))
    return result


def fragments(raw, at="fragments", *, version=1):
    object_exact(raw,("version","branches","extrude","flatness","motion"),at)
    integer(raw["version"],version,version,at+".version")
    branches=[]; ids=set()
    for i,row in enumerate(_list(raw["branches"],1,4,at+".branches")):
        label=f"{at}.branch[{i}]"
        final_field = "post_transform" if version == 2 else "translation"
        object_exact(row, ("id", "primitive", "steps", "displacement", "uv_source", "uv_srt", final_field), label)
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
                             uv_source=row["uv_source"],uv_srt=_srt(row["uv_srt"],label)))
        branches[-1][final_field] = (_srt(row[final_field], label+".post_transform") if version == 2 else
                                     vector(row[final_field], 3, -128, 128, label+".translation"))
    m=raw["motion"]
    object_exact(m,("seed","center","rotation_rate","gravity","delay_constant","delay_distance","delay_power","delay_random",
                    "source_time_scale","time_scale","time_offset","translation","rng_axes"),at+".motion")
    if m["rng_axes"]!="zyx": fail(at,"only explicit zyx rotation draw order is admitted")
    motion=dict(seed=integer(m["seed"],1,1,at),center=vector(m["center"],3,-128,128,at),rotation_rate=vector(m["rotation_rate"],3,0,8,at),
                gravity=vector(m["gravity"],3,-64,64,at),translation=vector(m["translation"],3,-128,128,at),rng_axes="zyx")
    for key,low,high in (("delay_constant",0,16),("delay_distance",0,4),("delay_power",.125,2),("delay_random",0,4),
                         ("source_time_scale",0,1),("time_scale",0,16),("time_offset",-16 if version == 2 else 0,16)):
        motion[key]=f32(m[key],low,high,at+"."+key)
    return dict(version=version,branches=tuple(branches),extrude=f32(raw["extrude"],.001,2,at),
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


def fixed_camera(raw, at="producer camera", *, version=1):
    object_exact(raw,("position","rotation_turns","projection_scale","near","far","ambient","default_light"),at)
    light=raw["default_light"]
    object_exact(light,("position","rgb","range","gain"),at)
    near = f32(raw["near"], .0625, 256 if version == 2 else 16, at+".near")
    far = f32(raw["far"], 32, 4096, at+".far")
    if version == 2 and near >= far:
        fail(at, "producer near plane must precede its far plane")
    return dict(position=vector(raw["position"],3,-4096,4096,at),rotation_turns=vector(raw["rotation_turns"],3,-16,16,at),
                projection_scale=vector(raw["projection_scale"],2,.125,32,at),near=near,far=far,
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


def lights(raw, at="lights", *, version=1, independent_rows=False):
    fields = ("rows", "shadow_size", "shadow_near", "shadow_bias")
    object_exact(raw, fields + (("ambient",) if version == 1 else ()), at)
    if raw["shadow_size"]!=512: fail(at,"shadow faces must be 512 square")
    rows=[]
    for row in _list(raw["rows"],2,2,at):
        object_exact(row,("id","kind","rotation_turns","position","rgb","gain","range")+
                     (("shadow",) if independent_rows else ()),at)
        if row["kind"] not in ("directional","point"): fail(at,"unknown light")
        rows.append(dict(id=integer(row["id"],1,65535,at),kind=row["kind"],rotation_turns=vector(row["rotation_turns"],3,-16,16,at),
                         position=vector(row["position"],3,-4096,4096,at),rgb=_rgb(row["rgb"],at),gain=f32(row["gain"],0,4,at),range=f32(row["range"],1,4096,at)))
        if independent_rows:
            if type(row["shadow"]) is not bool: fail(at,"shadow must be a boolean")
            rows[-1]["shadow"] = row["shadow"]
    if independent_rows:
        if rows[0]["id"]==rows[1]["id"]: fail(at,"expected distinct light IDs")
    elif tuple(r["kind"] for r in rows)!=("directional","point") or rows[0]["id"]==rows[1]["id"]:
        fail(at,"expected distinct directional then point light")
    result = dict(rows=tuple(rows), shadow_size=512,
                  shadow_near=f32(raw["shadow_near"],.0625,.5,at),
                  shadow_bias=f32(raw["shadow_bias"],0,0.0010000000474974513 if version == 3 else .001,at))
    if version == 1:
        result["ambient"] = _rgb(raw["ambient"], at)
    return result


def rgb_curve(raw, at="rgb_curve"):
    mode = raw.get("mode") if type(raw) is dict else None
    if mode == "identity":
        object_exact(raw, ("mode", "version"), at)
        integer(raw["version"], 1, 1, at+".version")
        return None
    object_exact(raw, ("mode", "version", "contrast", "brightness"), at)
    integer(raw["version"], 1, 1, at+".version")
    if mode != "wz3_hscb_rgb":
        fail(at, "unknown RGB curve")
    return (f32(raw["contrast"], .125, 4, at+".contrast"),
            f32(raw["brightness"], 0, 4, at+".brightness"))


@lru_cache(maxsize=32)
def curve_table(contrast, brightness):
    """Wz3 GetGamma table, evaluated with the v2 binary32/Decimal80 rule."""
    squared = f32(contrast * contrast, .125**2, 16, "rgb_curve.contrast squared")
    with localcontext(Context(prec=80, rounding=ROUND_HALF_EVEN)):
        exponent = Decimal.from_float(squared)
        gain = Decimal.from_float(brightness)
        return tuple(int(((Decimal(i * 32) + Decimal("0.01")) / 32768)**exponent * 32768 * gain)
                     for i in range(1025))


@lru_cache(maxsize=32)
def curve_lut(contrast, brightness):
    table = curve_table(contrast, brightness)
    result = []
    for byte in range(256):
        value = (byte << 7) | (byte >> 1)
        index, fraction = divmod(value, 32)
        result.append(min(32767, table[index] + ((table[index+1] - table[index]) * fraction >> 5)))
    return tuple(result)


@dataclass(frozen=True)
class RetainedProducer:
    assembly: dict
    palette: tuple
    camera: dict
    ranges: tuple
    triangles: tuple
    curve: tuple | None = None


@dataclass(frozen=True)
class RetainedReceiver:
    recipe: dict
    faces: tuple
    material: int
    ambient: tuple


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
    producers: tuple
    observed_image: int
    version: int = 1
    receivers: tuple = ()
    draw_plan: abi.DrawPlanV2 | None = None
    geometry_recipes: bool = False

    @property
    def viewport(self):
        a,b=self.aspect; w=min(self.width,self.height*a//b); h=min(self.height,self.width*b//a)
        return ((self.width-w)//2,(self.height-h)//2,w,h)


def receiver_materials(raw, count):
    at = "receiver_materials"
    object_exact(raw, ("version", "rows"), at)
    integer(raw["version"], 1, 1, at+".version")
    result = {}
    ports = {"mesh": "texture", "mesh_aux": "texture_aux"} if count == 2 else {"mesh": "texture"}
    ids = set()
    for row in _list(raw["rows"], count, count, at+".rows"):
        object_exact(row, ("id", "ambient", "mesh_input", "texture_input"), at)
        mesh_port, texture_port = row["mesh_input"], row["texture_input"]
        material = integer(row["id"], 0, 65535, at+".id")
        if (type(mesh_port) is not str or mesh_port not in ports or ports[mesh_port] != texture_port or
                mesh_port in result or material in ids):
            fail(at, "duplicate or foreign receiver material binding")
        result[mesh_port] = (material, _rgb(row["ambient"], at+".ambient"))
        ids.add(material)
    return tuple(result[port] for port in ports)


def read(document, *, _sampled=False):
    nodes=document.nodes; presents=[n for n in nodes.values() if n.operator_id=="nw.render.present"]
    if len(presents)!=1: fail("closure","one Present required")
    reached={presents[0].node_id}
    render_port=presents[0].inputs.get("image")
    render_node=nodes.get(render_port[0]) if render_port else None
    if render_node is None or render_node.operator_id not in contract.RENDER_OPERATORS:
        fail("closure", "Present needs the retained renderer")
    if render_node.version == contract.V16:
        import nw06_retained_composition_v12
        return nw06_retained_composition_v12.read(document)
    if render_node.version in contract.COMPOSITION_VERSIONS:
        import nw06_retained_composition
        return nw06_retained_composition.read(document)
    if render_node.version == contract.V10:
        import nw06_retained_surfaces
        return nw06_retained_surfaces.read(document)
    if render_node.version in (contract.V5, contract.V6, contract.V7, contract.V11):
        import nw06_retained_motion
        return nw06_retained_motion.read(document)
    if render_node.version == contract.V3:
        import nw06_static_retained
        return nw06_static_retained.read(document)
    if render_node.version in (contract.V4, contract.V9) and not _sampled:
        import nw06_sampled_retained
        return nw06_sampled_retained.read(document)
    versions = {"1.0.0": 1, contract.V2: 2, contract.V8: 2}
    geometry_recipes = render_node.version in (contract.V8, contract.V9)
    if _sampled:
        versions = {contract.V4: 4, contract.V9: 4}
    version = versions.get(render_node.version)
    if version is None:
        fail("closure", "unsupported retained source version")

    paired = version in (2, 4)
    recipe_version = 2 if paired else 1
    if version == 4:
        import nw06_sampled_retained as sampled

    def source(n,port,expected):
        pair=n.inputs.get(port)
        if pair is None or pair[0] not in nodes: fail(n.node_id,"missing producer "+port)
        result=nodes[pair[0]]
        expected_version = contract.V2 if geometry_recipes and expected not in contract.RENDER_OPERATORS else render_node.version
        allowed_versions = (expected_version,)
        if version == 4:
            allowed_versions = ({"nw.render.retained_passes": (render_node.version,),
                                 "nw.texture.render_once": (contract.V2, contract.V3)}.get(expected, (contract.V2,)))
        if (result.operator_id!=expected or result.version not in allowed_versions or
                pair[1]!=("image" if expected in contract.RENDER_OPERATORS else "out")):
            fail(n.node_id,"unexpected producer on "+port)
        if paired and result.node_id in reached:
            fail(n.node_id, "duplicate retained source ownership on "+port)
        if paired:
            valid_inputs = (contract.operator_specs(result.version)[expected][2]
                            if expected in contract.RETAINED_OPERATORS else {})
            if set(result.inputs) - valid_inputs.keys():
                fail(result.node_id, "undeclared retained input")
        reached.add(result.node_id); return result

    render=source(presents[0],"image","nw.render.retained_passes")
    has_aux = "texture_aux" in render.inputs
    if paired and has_aux != ("mesh_aux" in render.inputs):
        fail(render.node_id, "auxiliary mesh and texture must form an owned pair")
    texture_ports = ("texture", "texture_aux") if has_aux else ("texture",)
    mesh_ports = ("mesh", "mesh_aux") if has_aux and paired else ("mesh",)
    image_nodes = [source(render, port, "nw.texture.render_once") for port in texture_ports]
    if len({n.node_id for n in image_nodes})!=len(image_nodes):fail("images","retained producers must have distinct source identities")
    houses=[source(image,"mesh","nw.mesh.assembly") for image in image_nodes]
    fragment_nodes = [source(render, port, "nw.mesh.fragments") for port in mesh_ports]
    map_nodes = [source(image, "material_texture", "nw.texture.channels15")
                 if version == 4 and image.version == contract.V3 else None for image in image_nodes]
    if render_node.version == contract.V9 and sum(node is not None for node in map_nodes) != 1:
        fail("images", "renderer9 requires exactly one sampled producer")
    if version == 4 and not any(node is not None for node in map_nodes):
        fail("images", "renderer4 requires at least one sampled producer")
    if reached!=set(nodes): fail("closure","dead side source or undeclared dependency")
    rv=node_values(render)
    if rv["output_view"] not in ("receiver","retained_level0") or not 0<=rv["observed_image"]<len(image_nodes):
        fail("output_view","view must select the actual declared image")
    producers=[]
    placement_remaining = contract.MAX_V2_PLACEMENTS
    triangle_remaining = contract.MAX_V2_PRODUCER_TRIANGLES
    for image,house,map_node in zip(image_nodes,houses,map_nodes,strict=True):
        iv,hv=node_values(image),node_values(house)
        if iv["mips"]!="wz3_rgba15_full": fail("mips","expected complete Wz3 RGBA15 chain")
        a=assembly(strict_json(hv["recipe"],house.node_id), version=recipe_version)
        p=(sampled.palette(strict_json(iv["materials"],image.node_id)) if map_node is not None
           else palette(strict_json(iv["materials"],image.node_id)))
        if paired:
            placement_remaining -= len(a["placements"])
            if placement_remaining < 0: fail("assembly", "aggregate placement count exceeds 2048")
        active_faces=mesh.assembly_faces(a, triangle_limit=triangle_remaining if paired else contract.MAX_PRODUCER_TRIANGLES)
        ranges,triangles=mesh.assembly_ranges(a,tuple(row["id"] for row in p),active_faces)
        if paired:
            triangle_remaining -= len(triangles)
            material_states={row["id"]:row["state"] for row in p}
            draw_states=[material_states[span["material"]] for span in ranges]
            if "darken" in draw_states and any(state != "darken" for state in draw_states[draw_states.index("darken"):]):
                fail("assembly", "darkening ranges must be terminal")
            if version == 4:
                sampled.check_range_order(draw_states)
                if not geometry_recipes:
                    from nw06_static_retained import _checked_geometry
                    _checked_geometry(a, active_faces)
        for _,_,face in active_faces:
            for point in face.positions:
                if max(map(abs,mesh.srt(point,a["transform"])))>128: fail("assembly","position exceeds 128")
            if any(max(map(abs,u))>4096 for u in face.uv): fail("assembly","UV exceeds finite bound")
        curve = rgb_curve(strict_json(iv["rgb_curve"], image.node_id)) if paired else None
        producer_camera = fixed_camera(strict_json(iv["camera"],image.node_id), version=recipe_version)
        if version == 4:
            producers.append(sampled.make_producer(a,p,producer_camera,ranges,triangles,curve,map_node))
        else:
            producers.append(RetainedProducer(a,p,producer_camera,ranges,triangles,curve))
    scene_lights=lights(strict_json(rv["lights"],render.node_id), version=recipe_version)
    bindings = receiver_materials(strict_json(rv["receiver_materials"], render.node_id), len(fragment_nodes)) if paired else ((0, scene_lights["ambient"]),)
    receivers = []
    fragment_remaining = contract.MAX_V2_FRAGMENTS if paired else contract.MAX_FRAGMENTS
    for receiver, (material, ambient) in zip(fragment_nodes, bindings, strict=True):
        f=fragments(strict_json(node_values(receiver)["recipe"],receiver.node_id), version=recipe_version)
        faces=mesh.receiver_faces(f)
        if not 1<=len(faces)<=fragment_remaining: fail("fragments", "active quad count outside finite bank")
        fragment_remaining -= len(faces)
        if any(len(face.positions)!=4 or max(abs(x) for p in face.positions for x in p)>128 for _,face in faces):
            fail("fragments","invalid quad or position bound")
        if paired and any(max(abs(x) for point in face.uv for x in point)>4096 for _,face in faces):
            fail("fragments", "UV exceeds finite bound")
        receivers.append(RetainedReceiver(f, faces, material, ambient))
    grade=strict_json(rv["grade"],render.node_id)
    object_exact(grade,("c0","c1","gain"),"grade")
    grade=dict(c0=_rgb(grade["c0"],"grade"),c1=_rgb(grade["c1"],"grade"),gain=f32(grade["gain"],0,4,"grade"))
    width,height=effective_render_extent(document)
    integer(width,2,8192,"width");integer(height,2,8192,"height")
    aspect=vector(rv["content_aspect"],2,1,65535,"aspect",True)
    if math.gcd(*aspect)!=1: fail("aspect","must be reduced")
    if rv["output_view"]=="retained_level0" and (width,height)!=(512,512): fail("observation","retained view requires 512 square")
    first=producers[0]
    return RetainedScene(render.node_id,tuple(sorted(nodes)),width,height,integer(rv["duration_ticks"],1,0xfffffffe,"duration"),aspect,
                         first.assembly,first.palette,first.camera,receivers[0].recipe,camera(strict_json(rv["camera"],render.node_id)),
                         scene_lights,grade,rv["output_view"],first.ranges,first.triangles,
                         tuple(row for receiver in receivers for row in receiver.faces),
                         tuple(producers),rv["observed_image"],version,tuple(receivers) if paired else (),
                         (abi.draw_plan_v4(producers, receivers, rv["observed_image"]) if version == 4 else
                          abi.draw_plan_v2(producers, receivers, rv["observed_image"])) if paired else None,
                         geometry_recipes=geometry_recipes)


def lower_program(document, extent=None):
    """Ordinary relocatable INIT producer and stateless FRAME receiver leaf."""
    scene=read(document)
    if scene.version == 12:
        import nw06_retained_v12_program
        return nw06_retained_v12_program.lower(document, scene, extent)
    if scene.version in (8, 9, 10):
        import nw06_retained_composition_program
        return nw06_retained_composition_program.lower(document, scene, extent)
    if scene.version == 7:
        import nw06_retained_surfaces
        return nw06_retained_surfaces.lower_program(document, scene, extent)
    if scene.version == 5:
        import nw06_retained_motion
        return nw06_retained_motion.lower_program(document, scene, extent)
    if scene.version in (3, 6):
        import nw06_static_retained
        return nw06_static_retained.lower_program(document, scene, extent)
    if scene.version == 4:
        import nw06_sampled_retained
        return nw06_sampled_retained.lower_program(document, scene, extent)
    return _lower_assembled(document, scene, extent)


def _lower_assembled(document, scene, extent=None):
    """Shared receiver schedule; sampled INIT is selected by renderer4 or renderer9."""
    import nw03_compiler as compiler
    import nw06_retained_geometry_recipe as recipe
    import nw06_retained_layout as abi
    import nw06_retained_shaders as shaders
    import nwp_package as nwp
    from nw06_export import _root_signature
    from nw06_raster import RasterLeafProgram, RasterShader
    import nw06_multipart_images as images
    v2=scene.version==2
    v4=scene.version==4
    if v4:
        renderer = document.nodes.get(scene.node_id)
        expected = contract.V9 if scene.geometry_recipes else contract.V4
        if renderer is None or renderer.operator_id not in contract.RENDER_OPERATORS or renderer.version != expected:
            fail("lowering", "sampled INIT must match its explicit retained renderer")
    paired=v2 or v4
    init_family,surface_family,output_family=((abi.V4_INIT,abi.V4_SURFACE,abi.V4_OUTPUT) if v4 else
        (abi.V2_INIT,abi.V2_SURFACE,abi.V2_OUTPUT) if v2 else (abi.INIT,abi.SURFACE,abi.OUTPUT))
    if extent is not None:
        width,height=vector(extent,2,2,8192,"output extent",True)
        scene=replace(scene,width=width,height=height)
        if scene.output_view=="retained_level0" and (width,height)!=(512,512):
            fail("observation","retained view requires 512 square")
    w,h=scene.width,scene.height
    if min(scene.viewport[2:])<1:fail("viewport","aspect produces an empty viewport")
    rows=scene.draw_plan.rows if paired else abi.draw_rows(tuple((p.ranges,p.palette) for p in scene.producers),len(scene.faces))
    table=scene.draw_plan.table_bytes() if paired else abi.draw_blob(rows)
    rootspec=scene.draw_plan.roots if paired else abi.root_roles(len(scene.producers),scene.observed_image)
    image_stages = tuple(tuple(images.source15_stages(p.image)) if p.image is not None else ()
                         for p in scene.producers) if v4 else ()
    compute_args = (tuple(3*len(p.triangles) for p in scene.producers),len(scene.faces),rows,(w,h),scene.observed_image)
    computes = (abi.compute_roles_v4(*compute_args, image_stages=tuple(tuple((s.entry,s.threads) for s in bank)
                                                                     for bank in image_stages)) if v4 else
                abi.compute_roles(*compute_args))
    # V4's FRAME consumer deliberately uses the existing RDL2 shader semantics.
    shader_scene = replace(scene,version=2) if v4 else scene
    def producer_scene(index):
        producer=scene.producers[index]
        return replace(shader_scene,assembly=producer.assembly,palette=producer.palette,producer_camera=producer.camera,
                       ranges=producer.ranges,triangles=producer.triangles)
    recipe_shaders = {}
    recipe_payloads = {}
    if scene.geometry_recipes:
        rootspec, computes = abi.with_geometry_recipes(rootspec, computes)
        recipe_resources = abi.geometry_recipe_resources(computes)
        for spec in computes:
            if spec.id not in recipe_resources:
                continue
            source, payload = (shaders.recipe_producer(producer_scene(spec.index), spec.index) if spec.role == "producer"
                               else shaders.recipe_receiver(shader_scene))
            recipe_shaders[spec.id] = source
            recipe_payloads[recipe_resources[spec.id]] = payload
    def ins(op,*args):return nwp.Instruction(op,tuple(nwp.InstructionOperand(k,v) for k,v in args))
    def buffer(ident,slot,size):
        name,usage,fmt=(abi.V4_BUFFER_ROLES if v4 else abi.BUFFER_ROLES)[slot]
        return nwp.ResourceDescriptor(ident,name,"buffer",fmt,usage,init_family,slot,0,size_bytes=size)
    def target(ident,slot,width,height):
        name,usage,fmt=abi.TARGET_ROLES[slot]
        return nwp.ResourceDescriptor(ident,name,"texture2d",fmt,usage,surface_family,slot,0,width=width,height=height,size_bytes=4*width*height)
    resources=[
        nwp.ResourceDescriptor(1,"params","buffer",abi.FLOAT4,"cbv",compiler.PASS_FAMILY,0,0,size_bytes=compiler.PARAMETER_BUFFER_BYTES),
        nwp.ResourceDescriptor(2,"output","buffer",abi.UINT,"uav",compiler.PASS_FAMILY,0,0,size_bytes=16*w*h),
        buffer(abi.TABLE,0,len(table)),buffer(abi.ATTENUATION,1,32**3*4),
        buffer(abi.VERTICES,2,len(scene.faces)*24*32),buffer(abi.INDICES,3,len(scene.faces)*36*4),
        buffer(abi.ATTRIBUTES,4,len(scene.faces)*32),buffer(abi.POSES,5,len(scene.faces)*64),
        target(abi.COLOR,2,w,h),target(abi.DEPTH,3,w,h),target(abi.SHADOW_COLOR,4,512,512),
        *(target(ident,5,512,512) for ident in abi.SHADOW_DEPTHS),
    ]
    for index,producer in enumerate(scene.producers):
        vb,ib,color,depth,image,work=abi.producer_resources(index)
        resources.extend((buffer(vb,6,3*len(producer.triangles)*32),buffer(ib,7,3*len(producer.triangles)*4),
                          target(color,0,512,512),target(depth,1,512,512),
                          buffer(image,8,abi.IMAGE_TEXELS*4),buffer(work,9,abi.IMAGE_TEXELS*8)))
    if v4:
        for bank, producer in enumerate(scene.producers):
            if producer.image is None:
                continue
            iw, ih, branches = producer.image["width"], producer.image["height"], len(producer.image["branches"])
            packed, work_a, work_b = abi.sampled_resources(bank)
            texels = sum(x*y for _,x,y in abi.static_mip_layout(iw,ih))
            resources.extend((buffer(packed,11,texels*4),buffer(work_a,12,iw*ih*branches*8),
                              buffer(work_b,13,iw*ih*branches*8)))
    resources.extend(buffer(row[abi.ARGUMENT],10,20) for row in rows)
    resources.extend(nwp.ResourceDescriptor(rid, recipe.RESOURCE_NAME, "buffer", abi.UINT, "srv", init_family,
                                           recipe.SLOT, 0, size_bytes=len(data))
                     for rid, data in recipe_payloads.items())
    settings=compiler.normalise_nw06_settings(document.settings)
    metadata=(("time",0,"frame"),("nw05.present.width",w,"initialization"),("nw05.present.height",h,"initialization"),
              ("nw06.timeline.ticks_per_second",48000,"frame"),("nw06.timeline.duration_ticks",scene.duration,"frame"),
              ("nw06.timeline.frame_step_numerator",int(settings["nw06_frame_step_numerator"]),"frame"),
              ("nw06.timeline.frame_step_denominator",int(settings["nw06_frame_step_denominator"]),"frame"),
              ("nw06.timeline.stateless_scene",1,"frame"))
    parameters=[nwp.ParameterRecord(i+1,name,"uint",phase,1,struct.pack("<I",value)) for i,(name,value,phase) in enumerate(metadata)]
    parameters.append(nwp.ParameterRecord(abi.TABLE,f"nw.buffer.init.{abi.TABLE}",abi.V4_TABLE_TYPE if v4 else abi.V2_TABLE_TYPE if v2 else abi.TABLE_TYPE,"initialization",len(table)//4,table))
    parameters.extend(nwp.ParameterRecord(rid, f"nw.buffer.init.{rid}", recipe.TYPE, "initialization",
                                         len(data)//4, data) for rid, data in recipe_payloads.items())
    nwp.check_geometry_recipe_parameter_budget(parameters)
    roots=tuple(_root_signature(r.id,r.family,tuple((name,usage,slot,0,i) for i,(name,usage,slot,_) in enumerate(r.bindings)),
                                constant_dwords={"time":1},flags=1 if r.graphics else 0) for r in rootspec)
    roles=[]
    def role(ident,root,entry,target,family,source,group=(1,1,1)):
        generated=compiler.GeneratedShader(specialization_id=f"{scene.node_id}.retained.{ident}",entry_point=entry,target=target,
            family=family,hlsl=source,source_map=(),root_expression=scene.node_id,root_node_ids=scene.source_nodes,
            thread_group=group,execution_root=scene.node_id,execution_order=len(roles),unfused=True)
        roles.append(RasterShader(ident,root,generated))
    for spec in computes:
        if spec.id in recipe_shaders:
            role(spec.id, spec.root, spec.entry, "cs_6_0", init_family, recipe_shaders[spec.id], spec.group)
            continue
        curve=scene.producers[spec.index].curve if spec.role=="pack" else None
        source={"arguments":lambda:shaders.arguments(rows[spec.index]).replace("uint row=4u+", "uint row=16u+") if v4 else shaders.arguments(rows[spec.index]),
                "attenuation":shaders.attenuation,
                "producer":lambda:shaders.sampled_producer(producer_scene(spec.index)) if v4 else shaders.producer(producer_scene(spec.index),spec.index),
                "sampled_image":lambda:image_stages[spec.index][spec.level].source,
                "pack":lambda:shaders.pack(curve_lut(*curve) if curve else None),"mip":lambda:shaders.mip(spec.level),
                "receiver":lambda:shaders.receiver(shader_scene),"pose":lambda:shaders.pose(shader_scene),"output":lambda:shaders.output(shader_scene)}[spec.role]()
        role(spec.id,spec.root,spec.entry,"cs_6_0",init_family if spec.phase=="init" else output_family,source,spec.group)
    camera_vertex=shaders.camera_vertex(shader_scene)
    for row in rows:
        kind=row[abi.ROLE]
        if kind==abi.PRODUCER_ROLE:
            selected=producer_scene(row[abi.IMAGE_INDEX])
            palette_index=next(i for i,m in enumerate(selected.palette) if m["id"]==row[abi.MATERIAL]) if paired else row[abi.ORDER]
            vs,ve=shaders.producer_vertex(selected),"RetainedProducerVS"
            if v4 and row[abi.STATE] == abi.SAMPLED_MULTIPLY2:
                image=scene.producers[row[abi.IMAGE_INDEX]].image
                ps,pe=shaders.sampled_producer_pixel(image["width"],image["height"]),"RetainedSampledProducerPS"
            else:
                ps,pe=shaders.producer_pixel(selected,palette_index),"RetainedProducerPS"
        elif kind==abi.SHADOW_ROLE:
            vs,ps=shaders.shadow_vertex(shader_scene,row[abi.LIGHT_INDEX]-1,row[abi.FACE]),shaders.shadow_pixel()
            ve,pe="RetainedShadowVS","RetainedShadowPS"
        else:
            vs=camera_vertex;ve="RetainedCameraVS"
            receiver=row[abi.RECEIVER_INDEX] if paired else 0
            if kind==abi.AMBIENT_ROLE:ps,pe=shaders.ambient_pixel(shader_scene,receiver),"RetainedAmbientPS"
            elif kind==abi.LIGHT_ROLE:ps,pe=shaders.light_pixel(shader_scene,row[abi.LIGHT_INDEX]-1,receiver),"RetainedLightPS"
            else:ps,pe=shaders.post_pixel(),"RetainedPostPS"
        role(row[abi.VS],row[abi.ROOT],ve,"vs_6_0",surface_family,vs)
        role(row[abi.PS],row[abi.ROOT],pe,"ps_6_0",surface_family,ps)
    init=[ins("init.create_resource",("resource_ref",r.resource_id)) for r in resources]
    init.extend(ins("init.create_root_signature",("root_signature_ref",r.root_signature_id)) for r in roots)
    init.extend(ins("init.create_pipeline",("shader_ref",r.shader_id),("root_signature_ref",r.root_signature_id)) for r in roles if r.generated.target=="cs_6_0")
    init.extend(ins("init.create_graphics_pipeline_state",("shader_ref",r[abi.VS]),("shader_ref",r[abi.PS]),("root_signature_ref",r[abi.ROOT]),
                    ("resource_ref",r[abi.TARGET_COLOR]),("resource_ref",r[abi.TARGET_DEPTH]),("u32",r[abi.STATE])) for r in rows)
    init.append(ins("init.upload_resource",("resource_ref",abi.TABLE)))
    init.extend(ins("init.upload_resource", ("resource_ref", rid)) for rid in recipe_payloads)
    root_by_id={r.id:r for r in rootspec}
    def dispatch(spec):
        phase=spec.phase;result=[ins(phase+".set_root_signature",("root_signature_ref",spec.root))]
        for i,((_,usage,_,_),resource) in enumerate(zip(root_by_id[spec.root].bindings,spec.resources,strict=True)):
            result.append(ins(phase+".set_root_constants",("u32",i),("resource_ref",resource),("u32",1)) if usage=="cbv" else
                          ins(phase+".set_descriptor_table",("u32",i),("string","cbv_srv_uav"),("resource_ref",resource)))
        if spec.role=="output":result.append(ins("frame.barrier",("u32",4),("resource_ref",abi.PRESENTED)))
        result.append(ins(phase+".dispatch",*(("u32",x) for x in spec.dispatch),("shader_ref",spec.id)))
        return result
    def targets(row,phase,viewport):
        return [ins(phase+".set_render_targets",("resource_ref",row[abi.TARGET_COLOR]),("resource_ref",row[abi.TARGET_DEPTH])),
                ins(phase+".set_viewport_scissor",*(("u32",x) for x in viewport)),
                ins(phase+".set_indexed_mesh",("resource_ref",row[abi.VERTEX]),("resource_ref",row[abi.INDEX]))]
    def graphics_root(row,phase):
        result=[ins(phase+".set_graphics_root_signature",("root_signature_ref",row[abi.ROOT]))]
        for i,(_,usage,_,resource) in enumerate(root_by_id[row[abi.ROOT]].bindings):
            result.append(ins(phase+".set_graphics_root_constants",("u32",i),("resource_ref",resource),("u32",1)) if usage=="cbv" else
                          ins(phase+".set_graphics_descriptor_table",("u32",i),("string","cbv_srv_uav"),("resource_ref",resource)))
        return result
    def draw(row,phase):
        return [ins(phase+".set_graphics_pipeline",("shader_ref",row[abi.VS])),
                ins(phase+".execute_indirect",("resource_ref",row[abi.ARGUMENT]),("u32",1))]
    for spec in computes:
        if spec.role in ("arguments","attenuation"):init.extend(dispatch(spec))
    for index in range(len(scene.producers)):
        if v4:
            for spec in computes:
                if spec.role == "sampled_image" and spec.index == index:
                    init.extend(dispatch(spec))
        init.extend(dispatch(next(s for s in computes if s.role=="producer" and s.index==index)))
        producer_rows=[r for r in rows if r[abi.PHASE]==0 and r[abi.IMAGE_INDEX]==index]
        init.extend(targets(producer_rows[0],"init",(0,0,512,512)))
        if not v4:
            init.extend(graphics_root(producer_rows[0],"init"))
        for row in producer_rows:
            if v4:
                init.extend(graphics_root(row,"init"))
            init.extend(draw(row,"init"))
        for spec in computes:
            if spec.role in ("pack","mip") and spec.index==index:init.extend(dispatch(spec))
    for spec in computes:
        if spec.role=="receiver":init.extend(dispatch(spec))
    frame=[ins("frame.set_timeline",("u32",1),("u64",0))]
    frame.extend(dispatch(next(s for s in computes if s.role=="pose")))
    frame.extend((ins("frame.barrier",("u32",4),("resource_ref",abi.POSES)),ins("frame.barrier",("u32",7),("resource_ref",abi.POSES))))
    for row in rows:
        if row[abi.ROLE]!=abi.SHADOW_ROLE:continue
        frame.extend(targets(row,"frame",(0,0,512,512)));frame.extend(graphics_root(row,"frame"));frame.extend(draw(row,"frame"))
    frame.extend(ins("frame.barrier",("u32",8),("resource_ref",resource)) for resource in abi.SHADOW_DEPTHS)
    camera_rows=[r for r in rows if r[abi.PHASE] and r[abi.ROLE]>=abi.AMBIENT_ROLE]
    frame.extend(targets(camera_rows[0],"frame",scene.viewport))
    for row in camera_rows:
        if row[abi.ROLE]==abi.POST_ROLE:
            frame.append(ins("frame.barrier",("u32",8),("resource_ref",row[abi.IMAGE])))
        frame.extend(graphics_root(row,"frame"));frame.extend(draw(row,"frame"))
    frame.extend(dispatch(next(s for s in computes if s.role=="output")))
    return RasterLeafProgram(tuple(resources),tuple(parameters),roots,tuple(roles),tuple(init),tuple(frame),scene.duration)


def build_package(document,shader_rows,extent,*,semantic_digest,allow_test_payloads):
    """Assemble the same finite leaf used by standalone and linked export."""
    import nw03_compiler as compiler
    import nwp_package as nwp
    import nw05_schedule as schedule
    import nw06_retained_geometry_recipe as recipe
    leaf=lower_program(document,extent);expected={r.shader_id:r for r in leaf.shaders}
    if len(shader_rows)!=len(expected) or {r["shader_id"] for r in shader_rows}!=set(expected):fail("shaders","source-selected inventory differs")
    records=[]
    for row in shader_rows:
        role=expected[row["shader_id"]];generated=role.generated
        if any(row[key]!=getattr(generated,key) for key in ("entry_point","target","family")) or row["hlsl_sha256"]!=generated.hlsl_sha256:
            fail("shaders","compiled role does not match the saved graph")
        records.append(nwp.ShaderRecord(role.shader_id,generated.entry_point,generated.target,bytes(row["blob"]),role.root_signature_id,
                                       generated.family,*generated.thread_group,flags=0))
    frame=[*leaf.frame_body,nwp.Instruction("frame.present",(nwp.InstructionOperand("resource_ref",leaf.output_id),))]
    derived=nwp.derive_capability_requirements(leaf.resources,leaf.initialization,frame,records,leaf.roots)
    versions={row.get("measured_dxc_version","test") for row in shader_rows}
    if len(versions)!=1:fail("toolchain","inconsistent compiler identities")
    version=versions.pop();release=not allow_test_payloads and compiler.PINNED_DXC_VERSION in version
    fingerprint = {"graph": semantic_digest,
                   "roles": [{"id": role.shader_id, "root": role.root_signature_id, "target": role.generated.target,
                              "family": role.generated.family, "hlsl": role.generated.hlsl_sha256} for role in leaf.shaders]}
    recipes = recipe.fingerprint_entries(leaf.parameters, leaf.roots, leaf.initialization)
    if recipes:
        fingerprint[recipe.FINGERPRINT_KEY] = recipes
    if any(p.type == nwp.nwp_retained.PROTOTYPE_TYPE for p in leaf.parameters):
        from nw06_retained_surface_program import fingerprint_entries
        fingerprint["retained_prototypes_v1"] = fingerprint_entries(leaf.parameters, leaf.roots, leaf.initialization)
    if any(p.type in ("retained_draws_v8", "retained_draws_v9", "retained_draws_v10", "retained_draws_v11") for p in leaf.parameters):
        from nw06_retained_composition_program import fingerprint_entries, FINGERPRINT_KEY
        fingerprint[FINGERPRINT_KEY] = fingerprint_entries(leaf.parameters)
    if any(p.type==abi.V12_TABLE_TYPE for p in leaf.parameters):
        from nw06_retained_v12_program import fingerprint_entries, FINGERPRINT_KEY
        fingerprint[FINGERPRINT_KEY]=fingerprint_entries(leaf.parameters)
    cap=nwp.CapabilityRecord(**derived,emitted_shader_targets=tuple(sorted({s.target for s in records})),
        required_init_instructions=tuple(sorted({op.opcode for op in leaf.initialization})),
        required_frame_instructions=tuple(sorted({op.opcode for op in frame})),toolchain_dxc_version=version,toolchain_identity="dxc:"+version,
        compiler_fingerprint="sha256:v1:"+hashlib.sha256(nwp.canonical_json_bytes(fingerprint)).hexdigest())
    cap=replace(cap,profile_fingerprint=cap.computed_profile_fingerprint())
    model=nwp.NwpPackage(capability=cap,resources=list(leaf.resources),parameters=list(leaf.parameters),initialization=list(leaf.initialization),
                         frame=frame,shaders=records,root_signatures=list(leaf.roots),flags=1 if release else 0)
    schedule.build_logical_schedule(model,frames_in_flight=2)
    return model
