"""Closed editable retained-image/fragment source, independent of Bunt v1.

Source admission and CPU geometry here are not a native renderer or fidelity
oracle. Lowering generates GPU initialization and the exact owned draw bank.
"""
from dataclasses import dataclass, replace
import hashlib
import math
import re
import struct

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
class RetainedProducer:
    assembly: dict
    palette: tuple
    camera: dict
    ranges: tuple
    triangles: tuple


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
    image_nodes=[source(render,"texture","nw.texture.render_once")]
    if "texture_aux" in render.inputs:image_nodes.append(source(render,"texture_aux","nw.texture.render_once"))
    if len({n.node_id for n in image_nodes})!=len(image_nodes):fail("images","retained producers must have distinct source identities")
    houses=[source(image,"mesh","nw.mesh.assembly") for image in image_nodes]
    receiver=source(render,"mesh","nw.mesh.fragments")
    if reached!=set(nodes): fail("closure","dead side source or undeclared dependency")
    rv,fv=node_values(render),node_values(receiver)
    if rv["output_view"] not in ("receiver","retained_level0") or not 0<=rv["observed_image"]<len(image_nodes):
        fail("output_view","view must select the actual declared image")
    producers=[]
    for image,house in zip(image_nodes,houses,strict=True):
        iv,hv=node_values(image),node_values(house)
        if iv["mips"]!="wz3_rgba15_full": fail("mips","expected complete Wz3 RGBA15 chain")
        a=assembly(strict_json(hv["recipe"],house.node_id)); p=palette(strict_json(iv["materials"],image.node_id))
        ranges,triangles=mesh.assembly_ranges(a,tuple(row["id"] for row in p))
        if len(triangles)>contract.MAX_PRODUCER_TRIANGLES: fail("assembly","triangle count exceeds 4096")
        for _,_,face in mesh.assembly_faces(a):
            for point in face.positions:
                if max(map(abs,mesh.srt(point,a["transform"])))>128: fail("assembly","position exceeds 128")
            if any(max(map(abs,u))>4096 for u in face.uv): fail("assembly","UV exceeds finite bound")
        producers.append(RetainedProducer(a,p,fixed_camera(strict_json(iv["camera"],image.node_id)),ranges,triangles))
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
    first=producers[0]
    return RetainedScene(render.node_id,tuple(sorted(nodes)),width,height,integer(rv["duration_ticks"],1,0xfffffffe,"duration"),aspect,
                         first.assembly,first.palette,first.camera,f,camera(strict_json(rv["camera"],render.node_id)),
                         lights(strict_json(rv["lights"],render.node_id)),grade,rv["output_view"],first.ranges,first.triangles,faces,
                         tuple(producers),rv["observed_image"])


def lower_program(document, extent=None):
    """Ordinary relocatable INIT producer and stateless FRAME receiver leaf."""
    import nw03_compiler as compiler
    import nw06_retained_layout as abi
    import nw06_retained_shaders as shaders
    import nwp_package as nwp
    from nw06_export import _root_signature
    from nw06_raster import RasterLeafProgram, RasterShader
    scene=read(document)
    if extent is not None:
        width,height=vector(extent,2,2,8192,"output extent",True)
        scene=replace(scene,width=width,height=height)
        if scene.output_view=="retained_level0" and (width,height)!=(512,512):
            fail("observation","retained view requires 512 square")
    w,h=scene.width,scene.height
    if min(scene.viewport[2:])<1:fail("viewport","aspect produces an empty viewport")
    rows=abi.draw_rows(tuple((p.ranges,p.palette) for p in scene.producers),len(scene.faces))
    table=abi.draw_blob(rows)
    rootspec=abi.root_roles(len(scene.producers),scene.observed_image)
    computes=abi.compute_roles(tuple(3*len(p.triangles) for p in scene.producers),len(scene.faces),rows,(w,h),scene.observed_image)
    def producer_scene(index):
        producer=scene.producers[index]
        return replace(scene,assembly=producer.assembly,palette=producer.palette,producer_camera=producer.camera,
                       ranges=producer.ranges,triangles=producer.triangles)
    def ins(op,*args):return nwp.Instruction(op,tuple(nwp.InstructionOperand(k,v) for k,v in args))
    def buffer(ident,slot,size):
        name,usage,fmt=abi.BUFFER_ROLES[slot]
        return nwp.ResourceDescriptor(ident,name,"buffer",fmt,usage,abi.INIT,slot,0,size_bytes=size)
    def target(ident,slot,width,height):
        name,usage,fmt=abi.TARGET_ROLES[slot]
        return nwp.ResourceDescriptor(ident,name,"texture2d",fmt,usage,abi.SURFACE,slot,0,width=width,height=height,size_bytes=4*width*height)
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
    resources.extend(buffer(row[abi.ARGUMENT],10,20) for row in rows)
    settings=compiler.normalise_nw06_settings(document.settings)
    metadata=(("time",0,"frame"),("nw05.present.width",w,"initialization"),("nw05.present.height",h,"initialization"),
              ("nw06.timeline.ticks_per_second",48000,"frame"),("nw06.timeline.duration_ticks",scene.duration,"frame"),
              ("nw06.timeline.frame_step_numerator",int(settings["nw06_frame_step_numerator"]),"frame"),
              ("nw06.timeline.frame_step_denominator",int(settings["nw06_frame_step_denominator"]),"frame"),
              ("nw06.timeline.stateless_scene",1,"frame"))
    parameters=[nwp.ParameterRecord(i+1,name,"uint",phase,1,struct.pack("<I",value)) for i,(name,value,phase) in enumerate(metadata)]
    parameters.append(nwp.ParameterRecord(abi.TABLE,f"nw.buffer.init.{abi.TABLE}",abi.TABLE_TYPE,"initialization",len(table)//4,table))
    roots=tuple(_root_signature(r.id,r.family,tuple((name,usage,slot,0,i) for i,(name,usage,slot,_) in enumerate(r.bindings)),
                                constant_dwords={"time":1},flags=1 if r.graphics else 0) for r in rootspec)
    roles=[]
    def role(ident,root,entry,target,family,source,group=(1,1,1)):
        generated=compiler.GeneratedShader(specialization_id=f"{scene.node_id}.retained.{ident}",entry_point=entry,target=target,
            family=family,hlsl=source,source_map=(),root_expression=scene.node_id,root_node_ids=scene.source_nodes,
            thread_group=group,execution_root=scene.node_id,execution_order=len(roles),unfused=True)
        roles.append(RasterShader(ident,root,generated))
    for spec in computes:
        source={"arguments":lambda:shaders.arguments(rows[spec.index]),"attenuation":shaders.attenuation,
                "producer":lambda:shaders.producer(producer_scene(spec.index),spec.index),"pack":shaders.pack,"mip":lambda:shaders.mip(spec.level),
                "receiver":lambda:shaders.receiver(scene),"pose":lambda:shaders.pose(scene),"output":lambda:shaders.output(scene)}[spec.role]()
        role(spec.id,spec.root,spec.entry,"cs_6_0",abi.INIT if spec.phase=="init" else abi.OUTPUT,source,spec.group)
    camera_vertex=shaders.camera_vertex(scene)
    for row in rows:
        kind=row[abi.ROLE]
        if kind==abi.PRODUCER_ROLE:
            selected=producer_scene(row[abi.IMAGE_INDEX])
            vs,ps=shaders.producer_vertex(selected),shaders.producer_pixel(selected,row[abi.ORDER])
            ve,pe="RetainedProducerVS","RetainedProducerPS"
        elif kind==abi.SHADOW_ROLE:
            vs,ps=shaders.shadow_vertex(scene,row[abi.LIGHT_INDEX]-1,row[abi.FACE]),shaders.shadow_pixel()
            ve,pe="RetainedShadowVS","RetainedShadowPS"
        else:
            vs=camera_vertex;ve="RetainedCameraVS"
            if kind==abi.AMBIENT_ROLE:ps,pe=shaders.ambient_pixel(scene),"RetainedAmbientPS"
            elif kind==abi.LIGHT_ROLE:ps,pe=shaders.light_pixel(scene,row[abi.LIGHT_INDEX]-1),"RetainedLightPS"
            else:ps,pe=shaders.post_pixel(),"RetainedPostPS"
        role(row[abi.VS],row[abi.ROOT],ve,"vs_6_0",abi.SURFACE,vs)
        role(row[abi.PS],row[abi.ROOT],pe,"ps_6_0",abi.SURFACE,ps)
    init=[ins("init.create_resource",("resource_ref",r.resource_id)) for r in resources]
    init.extend(ins("init.create_root_signature",("root_signature_ref",r.root_signature_id)) for r in roots)
    init.extend(ins("init.create_pipeline",("shader_ref",r.shader_id),("root_signature_ref",r.root_signature_id)) for r in roles if r.generated.target=="cs_6_0")
    init.extend(ins("init.create_graphics_pipeline_state",("shader_ref",r[abi.VS]),("shader_ref",r[abi.PS]),("root_signature_ref",r[abi.ROOT]),
                    ("resource_ref",r[abi.TARGET_COLOR]),("resource_ref",r[abi.TARGET_DEPTH]),("u32",r[abi.STATE])) for r in rows)
    init.append(ins("init.upload_resource",("resource_ref",abi.TABLE)))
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
        init.extend(dispatch(next(s for s in computes if s.role=="producer" and s.index==index)))
        producer_rows=[r for r in rows if r[abi.PHASE]==0 and r[abi.IMAGE_INDEX]==index]
        init.extend(targets(producer_rows[0],"init",(0,0,512,512)))
        init.extend(graphics_root(producer_rows[0],"init"))
        for row in producer_rows:init.extend(draw(row,"init"))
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
    cap=nwp.CapabilityRecord(**derived,emitted_shader_targets=tuple(sorted({s.target for s in records})),
        required_init_instructions=tuple(sorted({op.opcode for op in leaf.initialization})),
        required_frame_instructions=tuple(sorted({op.opcode for op in frame})),toolchain_dxc_version=version,toolchain_identity="dxc:"+version,
        compiler_fingerprint="sha256:v1:"+hashlib.sha256(nwp.canonical_json_bytes({"graph":semantic_digest,
            "roles":[{"id":role.shader_id,"root":role.root_signature_id,"target":role.generated.target,
                      "family":role.generated.family,"hlsl":role.generated.hlsl_sha256} for role in leaf.shaders]})).hexdigest())
    cap=replace(cap,profile_fingerprint=cap.computed_profile_fingerprint())
    model=nwp.NwpPackage(capability=cap,resources=list(leaf.resources),parameters=list(leaf.parameters),initialization=list(leaf.initialization),
                         frame=frame,shaders=records,root_signatures=list(leaf.roots),flags=1 if release else 0)
    schedule.build_logical_schedule(model,frames_in_flight=2)
    return model
