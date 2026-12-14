"""Admission and lowering of the finite unlit raster recipe."""
from dataclasses import dataclass, replace
import math
import struct

from nw06_raster import (RasterLeafProgram, RasterScene, RasterShader, effective_render_extent,
                         fail, f32, integer, mip_layout, node_values, object_exact, strict_json, vector)
import nw06_multipart_layout as layout
import nw06_raster_contract as contract


def rows(value, low, high, label):
    if type(value) is not list or not low <= len(value) <= high:
        fail(label, f"expected {low}..{high} rows")
    return value


def curve(value, label, *, event=False):
    result = []
    for row in rows(value, 2, 32, label):
        rows(row, 2, 2, label)
        t = integer(row[0], 0, 0xffffff, label) if event else f32(row[0], 0, 1, label)
        val = f32(row[1], 0 if event else -4096, 1 if event else 4096, label)
        if result and t <= result[-1][0]:
            fail(label, "curve keys must strictly increase after binary32 admission")
        result.append((t, val))
    return tuple(result)


def transform(value):
    rows(value, 6, 6, "image transform")
    angle, sx, sy, tx, ty = vector(value[:5], 5, -2, 2, "image transform")
    if min(abs(sx), abs(sy)) < .25 or value[5] not in (0, 3) or type(value[5]) is not int:
        fail("image transform", "unsupported scale or border")
    return angle, sx, sy, tx, ty, value[5]


def image_recipe(value, version="1.0.0"):
    if version not in contract.OPERATOR_VERSIONS["nw.texture.channels15"]:
        fail("image", "unsupported channels15 operator version")
    colored = version == "2.0.0"
    object_exact(value, ("width","height","branches","blur","transforms"), "image")
    w, h = (integer(value[k], 2, 1024, k) for k in ("width","height"))
    if (w & (w-1)) or (h & (h-1)):
        fail("image", "power-of-two dimensions required")
    branches, bases = [], []
    for branch in rows(value["branches"], 1, 2, "image branches"):
        fields = ("base_rgba8","rectangles","transforms") if colored else ("rectangles","transforms")
        object_exact(branch, fields, "image branch")
        if colored:
            bases.append(vector(branch["base_rgba8"], 4, 0, 255, "base_rgba8", True))
        rects = []
        for r in rows(branch["rectangles"], 1, 16, "rectangles"):
            if colored:
                object_exact(r, ("center","radius","half_size","alpha","power","rgba8"), "rectangle")
                rects.append((*vector(r["center"], 2, -2, 2, "center"),
                              *vector(r["radius"], 2, 0, 2, "radius"),
                              *vector(r["half_size"], 2, 0, 2, "half_size"),
                              f32(r["alpha"], 0, 1, "alpha"), f32(r["power"], 0, 4, "power"),
                              vector(r["rgba8"], 4, 0, 255, "rgba8", True)))
            else:
                rows(r, 8, 8, "rectangle")
                rects.append((*vector(r[:2], 2, -2, 2, "center"), *vector(r[2:6], 4, 0, 2, "radii"),
                              f32(r[6], 0, 1, "alpha"), f32(r[7], 0, 4, "power")))
        branches.append((tuple(rects), tuple(map(transform, rows(branch["transforms"], 0, 4, "transforms")))))
    if len(branches) > 1 and (w*h*len(branches) > 1024**2 or (len(branches[0][1])-len(branches[1][1])) % 2):
        fail("image branches", "parallel scratch regions must fit and reach the same merge bank")
    recipe = dict(width=w, height=h, branches=tuple(branches), blur=vector(value["blur"], 2, 0, .0625, "blur"),
                  transforms=tuple(map(transform, rows(value["transforms"], 0, 4, "transforms"))))
    if colored:
        recipe.update(version=version, base_rgba8=tuple(bases))
    return recipe


@dataclass(frozen=True)
class MultipartScene:
    node_id: str
    source_nodes: tuple
    width: int
    height: int
    duration: int
    aspect: tuple
    geometry: dict
    instances: dict
    camera: dict
    textures: tuple
    height_image: dict
    clock: dict
    parts: tuple
    layers: tuple
    motion: tuple

    viewport = RasterScene.viewport

    @property
    def band_counts(self):
        n = self.geometry["stations"]
        return 8*(n+1)+8, 24*n+12


def read(document):
    reached = set()

    def expect(node, op):
        if node.operator_id != op or node.history is not None:
            fail(node.node_id, "expected stateless " + op)
        reached.add(node.node_id)
        return node

    def upstream(node, port, op):
        src, out = node.inputs[port]
        if out != ("image" if op in contract.RENDER_OPERATORS else "out"):
            fail(port, "wrong upstream output")
        return expect(document.nodes[src], op)

    def decode(node, key="recipe"):
        return strict_json(node_values(node)[key], node.node_id + "." + key)

    def image(node):
        return image_recipe(decode(node), node.version)

    def residency(parent, port, suffix, op):
        bridge = upstream(parent, port, "nw.residency.generate_"+suffix)
        if bridge.params or bridge.frequency != "initialization":
            fail(bridge.node_id, "expected pure initialization residency")
        return upstream(bridge, {"mesh":"mesh","instances":"scene","texture":"texture"}[suffix], op)

    presents = [n for n in document.nodes.values() if n.operator_id == "nw.render.present"]
    if len(presents) != 1:
        fail("closure", "expected one Present")
    present = expect(presents[0], "nw.render.present")
    render = upstream(present, "image", "nw.render.multipart")
    mesh = residency(render, "mesh", "mesh", "nw.mesh.displaced_pair")
    geom = decode(mesh)
    bounds = {"displace_y":(-8,8), "uv_u_after":(-4,4), "band_y_scale":(-32,32),
              "bend_center_x":(-1024,1024), "bend_length":(.125,4096), "bend_turns":(-16,16),
              "flash_size":(.125,1024),"flash_z":(-1024,1024)}
    object_exact(geom, (*bounds, "stations","dimensions","uv_scale","uv_offset","band_offsets"), "face grids")
    geom = {**{k:f32(geom[k], *b, k) for k,b in bounds.items()},
            "stations":integer(geom["stations"], 1, 508, "stations"),
            "dimensions":vector(geom["dimensions"], 3, 2**-10, 1024, "dimensions"),
            "uv_scale":vector(geom["uv_scale"], 2, -16, 16, "uv scale"),
            "uv_offset":vector(geom["uv_offset"], 2, -32, 32, "uv offset"),
            "band_offsets":vector(geom["band_offsets"], 2, -2048, 2048, "band offsets")}
    height_image = image(upstream(mesh,"height","nw.texture.channels15"))
    textures = tuple(image(residency(render, f"image{i}", "texture", "nw.texture.channels15")) for i in range(6))
    scene = decode(residency(render,"scene","instances","nw.scene.repeated_affine"))
    bounds = {"step_scale":(.125,1), "step_turns":(-1,1),"step_z":(-128,128),"outer_scale":(.125,16),
              "outer_z":(-2048,2048),"root_z":(-2048,2048),"root_roll":(-1,1)}
    object_exact(scene, (*bounds,"count","scale_keys","phase"), "instances")
    scene = {**{k:f32(scene[k],*b,k) for k,b in bounds.items()}, "count":integer(scene["count"],1,32,"instances"),
             "scale_keys":curve(scene["scale_keys"],"scale keys"),"phase":curve(scene["phase"],"worm phase",event=True)}
    camera_node = upstream(render, "camera", "nw.camera.tracked")
    if camera_node.version != "1.0.0":
        fail("camera", "multipart requires the v1 tracked Euler camera")
    camera = decode(camera_node)
    object_exact(camera, ("phase","position","turns","near","far","zoom"), "camera")
    camera = dict(phase=curve(camera["phase"],"camera phase",event=True),
                  **{k:tuple(curve(axis,k) for axis in rows(camera[k],3,3,k)) for k in ("position","turns")},
                  near=f32(camera["near"],.0625,1,"near"), far=f32(camera["far"],2,8192,"far"),
                  zoom=f32(camera["zoom"],.125,8,"zoom"))
    parts = []
    for part in rows(decode(render,"parts"),3,3,"materials"):
        object_exact(part, ("rgb","beat_u","blend","depth","cull"), "material")
        if (part["blend"],part["depth"]) != ("add","read") or part["cull"] not in ("back","front","none"):
            fail("material", "requires unlit additive depth-read material")
        parts.append(dict(rgb=vector(part["rgb"],3,0,255,"rgb",True),beat_u=f32(part["beat_u"],-8,8,"beat u"),
                          cull=part["cull"]))
    layers = []
    for layer in rows(decode(render,"layers"),2,2,"layers"):
        object_exact(layer, ("blend","center_size","gain"), "layer")
        rect = vector(layer["center_size"],4,0,1,"layer rectangle")
        if min(rect[2:]) < 2**-12 or layer["blend"] not in ("add","reverse_subtract"):
            fail("layer", "unsupported rectangle or blend")
        layers.append(dict(blend=layer["blend"],rect=rect,gain=curve(layer["gain"], "title gain", event=True)))
    if {l["blend"] for l in layers} != {"add","reverse_subtract"}:
        fail("layers","expected one additive and one reverse-subtractive row")
    motion = vector(decode(render,"checker_motion"),4,-256,256,"checker motion")
    clock = decode(render,"clock")
    object_exact(clock, ("origin","numerator","denominator"), "clock")
    clock = {k:integer(clock[k],0 if k=="origin" else 1,0xffffff,k) for k in clock}
    rv = node_values(render)
    duration = integer(rv["duration_ticks"],1,0xffffff,"duration")
    if clock["origin"]+duration > 0xffffff or clock["denominator"]*clock["numerator"]>0xffffffff:
        fail("clock","clock exceeds bounded exact sample arithmetic")
    aspect = vector(rv["content_aspect"],2,1,65535,"aspect",True)
    if math.gcd(*aspect)!=1 or reached!=set(document.nodes):
        fail("closure","unreduced aspect or unreachable producer")
    w,h = effective_render_extent(document)
    result = MultipartScene(render.node_id, tuple(sorted(reached)),w,h,duration,aspect,geom,scene,camera,textures,
                            height_image,clock,tuple(parts),tuple(layers),motion)
    if min(result.viewport[2:])<1:
        fail("viewport","empty raster content")
    return result


def lower(document, scene, extent):
    import nw03_compiler as compiler
    import nwp_package as nwp
    from nw06_export import _root_signature
    import nw06_multipart_images as images
    import nw06_multipart_mesh as mesh
    import nw06_multipart_surface as surface

    if extent is not None:
        w,h=vector(extent,2,2,8192,"extent",True)
        scene=replace(scene,width=w,height=h)
    if min(scene.viewport[2:])<1:fail("viewport","empty raster content")
    w,h=scene.width,scene.height
    nv,ni=scene.band_counts
    pair=2*nv
    init_family,surface_family,out_family=contract.INIT_FAMILY,contract.SURFACE_FAMILY,contract.OUTPUT_FAMILY
    uint="DXGI_FORMAT_R32_UINT"
    float4="DXGI_FORMAT_R32G32B32A32_FLOAT"
    def buffer(rid,name,size,slot,usage,family,fmt):
        return nwp.ResourceDescriptor(rid,name,"buffer",fmt,usage,family,slot,0,size_bytes=size)
    resources=[buffer(1,"params",64,0,"cbv",compiler.PASS_FAMILY,float4),
               buffer(2,"output",16*w*h,0,"uav",compiler.PASS_FAMILY,uint)]
    image_stages=tuple(images.producers(scene))
    all_images=(scene.height_image,*scene.textures)
    work_bytes=8*max(t["width"]*t["height"]*len(t["branches"]) for t in all_images)
    sizes={0:12*pair,1:24*((pair+63)//64),2:24,3:32*(pair+4),4:4*(2*ni+6),
           5:4*scene.height_image["width"]*scene.height_image["height"],6:work_bytes,8:208,
           layout.INSTANCE_SLOT:80*scene.instances["count"],layout.INSTANCE_SLOT+1:80}
    if any(7 in stage.slots for stage in image_stages):
        sizes[7]=work_bytes
    for i,tex in enumerate(scene.textures):
        end,_,_=mip_layout(tex)[-1]
        sizes[layout.IMAGE_SLOT+i]=4*(end+1)
    for i in range(len(scene.parts)):sizes[layout.ARGUMENT_SLOT+i]=20
    for slot,size in sorted(sizes.items()):
        name,usage=layout.buffer_role(slot)
        resources.append(buffer(10+slot,name,size,slot,usage,init_family,float4 if slot==3 else uint))
    color,depth=layout.COLOR_ID,layout.DEPTH_ID
    for rid,name,fmt,usage in ((color,"color","DXGI_FORMAT_R8G8B8A8_UNORM","rtv_srv"),(depth,"depth","DXGI_FORMAT_D32_FLOAT","dsv")):
        resources.append(nwp.ResourceDescriptor(rid,name,"texture2d",fmt,usage,surface_family,0,0,width=w,height=h,size_bytes=4*w*h))
    settings=compiler.normalise_nw06_settings(document.settings)
    scalar=(("time",0,"frame"),("nw05.present.width",w,"initialization"),("nw05.present.height",h,"initialization"),
            ("nw06.timeline.ticks_per_second",48000,"frame"),("nw06.timeline.duration_ticks",scene.duration,"frame"),
            ("nw06.timeline.frame_step_numerator",int(settings["nw06_frame_step_numerator"]),"frame"),
            ("nw06.timeline.frame_step_denominator",int(settings["nw06_frame_step_denominator"]),"frame"),
            ("nw06.timeline.stateless_scene",1,"frame"))
    parameters=[nwp.ParameterRecord(i,name,"uint",phase,1,struct.pack("<I",val)) for i,(name,val,phase) in enumerate(scalar,1)]
    roots=[];roles=[];dispatches=[];pipelines=[];init_roots={}
    def op(name,*args):
        return nwp.Instruction(name,tuple(nwp.InstructionOperand(k,v) for k,v in args))
    def root(family,bindings):
        rid=len(roots)+1
        rec=_root_signature(rid,family,tuple((name,usage,slot,0,i) for i,(name,usage,slot) in enumerate(bindings)),
                            constant_dwords={"time":1},flags=int(family==surface_family))
        roots.append(replace(rec,convention=family+".v2"));return rid
    def role(rid,family,entry,target,group,source):
        sid=len(roles)+1
        shader=compiler.GeneratedShader(specialization_id=f"{scene.node_id}.multipart.{sid}",entry_point=entry,target=target,
            family=family,hlsl=source,source_map=(),root_expression=scene.node_id,root_node_ids=scene.source_nodes,
            thread_group=group,execution_root=scene.node_id,execution_order=sid-1,unfused=True)
        roles.append(RasterShader(sid,rid,shader));return sid
    def table(prefix,index,resource):
        return op(prefix,("u32",index),("string","cbv_srv_uav"),("resource_ref",resource))
    stages=(*image_stages,*mesh.geometry(scene), *(mesh.instances(scene,i) for i in range(2)),
            *(mesh.arguments(i) for i in range(len(scene.parts))))
    for stage in stages:
        if stage.slots not in init_roots:
            bindings=[(layout.buffer_role(k)[0],"srv" if k==8 else "uav",k) for k in stage.slots]
            init_roots[stage.slots]=root(init_family,bindings)
        rid=init_roots[stage.slots]
        sid=role(rid,init_family,stage.entry,"cs_6_0",(64,1,1),stage.source)
        dispatches.append(op("init.set_root_signature",("root_signature_ref",rid)))
        dispatches.extend(table("init.set_descriptor_table",j,10+k) for j,k in enumerate(stage.slots))
        dispatches.append(op("init.dispatch",("u32",(stage.threads+63)//64),("u32",1),("u32",1),("shader_ref",sid)))
    frame=[op("frame.set_timeline",("u32",1),("u64",0)),op("frame.set_render_targets",("resource_ref",color),("resource_ref",depth)),
           op("frame.set_viewport_scissor",*(("u32",n) for n in scene.viewport)),
           op("frame.set_indexed_mesh",("resource_ref",13),("resource_ref",14))]
    table_words=[0x32545052,1,len(scene.parts),18]
    for i,part in enumerate(scene.parts):
        rid=root(surface_family,[("time","cbv",0),("material","srv",0),("instance","srv",1)])
        vs=role(rid,surface_family,"RasterVS","vs_6_0",(1,1,1),surface.vertex(scene,i))
        ps=role(rid,surface_family,"RasterPS","ps_6_0",(1,1,1),surface.pixel(scene,i))
        state=5+{"back":0,"front":16,"none":32}[part["cull"]]
        pipelines.append(op("init.create_graphics_pipeline_state",("shader_ref",vs),("shader_ref",ps),("root_signature_ref",rid),
                            ("resource_ref",color),("resource_ref",depth),("u32",state)))
        material=10+layout.IMAGE_SLOT+i
        instance=10+layout.INSTANCE_SLOT+int(i==2)
        args=10+layout.ARGUMENT_SLOT+i
        table_words.extend((i,args,13,14,i*ni,6 if i==2 else ni,i*nv,4 if i==2 else nv,
                            instance,0,1 if i==2 else scene.instances["count"],vs,ps,rid,material,0))
        frame.extend((op("frame.set_graphics_root_signature",("root_signature_ref",rid)),
                      op("frame.set_graphics_root_constants",("u32",0),("resource_ref",1),("u32",1)),
                      table("frame.set_graphics_descriptor_table",1,material),table("frame.set_graphics_descriptor_table",2,instance),
                      op("frame.set_graphics_pipeline",("shader_ref",vs)),op("frame.execute_indirect",("resource_ref",args),("u32",1))))
    parts=struct.pack(f"<{len(table_words)}I",*table_words)
    parameters.append(nwp.ParameterRecord(18,"nw.buffer.init.18","raster_parts_v2","initialization",len(table_words),parts))
    out=root(out_family,[("time","cbv",0),("color","srv",0),("mask0","srv",1),("mask1","srv",2),("checker","srv",3),("output","uav",0)])
    out_shader=role(out,out_family,"RasterOutputCS","cs_6_0",(8,8,1),surface.output(scene))
    frame.extend((op("frame.set_root_signature",("root_signature_ref",out)),op("frame.set_root_constants",("u32",0),("resource_ref",1),("u32",1))))
    frame.extend(table("frame.set_descriptor_table",j,rid) for j,rid in enumerate((color,10+layout.IMAGE_SLOT+3,10+layout.IMAGE_SLOT+4,10+layout.IMAGE_SLOT+5,2),1))
    frame.extend((op("frame.barrier",("u32",4),("resource_ref",2)),op("frame.dispatch",("u32",(w+7)//8),("u32",(h+7)//8),("u32",1),("shader_ref",out_shader))))
    initialization=[op("init.create_resource",("resource_ref",r.resource_id)) for r in resources]
    initialization.extend(op("init.create_root_signature",("root_signature_ref",r.root_signature_id)) for r in roots)
    initialization.extend(op("init.create_pipeline",("shader_ref",r.shader_id),("root_signature_ref",r.root_signature_id)) for r in roles if r.generated.target=="cs_6_0")
    initialization.extend(pipelines)
    initialization.append(op("init.upload_resource",("resource_ref",18)))
    initialization.extend(dispatches)
    return RasterLeafProgram(tuple(resources),tuple(parameters),tuple(roots),tuple(roles),tuple(initialization),tuple(frame),scene.duration)
