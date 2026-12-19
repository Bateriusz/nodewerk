"""Ordinary RDL12 INIT/FRAME lowering and reusable owner provenance."""
from dataclasses import replace
import hashlib
import struct

import nw06_retained_layout as abi
import nw06_retained_composition_v12_layout as layout
import nw06_retained_composition_shaders as common
import nw06_retained_dots as dots
import nw06_retained_image_program as images
import nw06_retained_pose_bank as pose
import nw06_retained_procedural_shaders as geometry
import nw06_retained_procedural_tables as geometry_tables
import nw06_retained_shell_shaders as shell_shaders
import nw06_retained_shell_wire as shell
import nw06_retained_spatial_shaders as post_shaders
import nw06_retained_v12_shaders as graphics
import nwp_retained_outward as outward
import nwp_retained_procedural as procedural
import nwp_retained_spatial as spatial
from nw06_retained_aperture import Aperture

FINGERPRINT_KEY = "retained_procedural_compositions_v1"
RECIPE_TYPES = frozenset((pose.TYPE,shell.TYPE,dots.TYPE,outward.TYPE,procedural.TYPE,images.TYPE,geometry_tables.TYPE))


from nwp_retained_v12_schedule import _build_schedule, resource_rows


def lower(document,scene,extent=None):
    return _lower(document,scene,extent,typed=False)


def _lower_typed_transport(document,scene,extent=None):
    """Internal wire lowering; the caller owns authenticated source admission."""
    return _lower(document,scene,extent,typed=True)


def _lower_typed_for_neutral(document,scene,extent=None):
    return _lower_typed_transport(document,scene,extent)


def _lower(document,scene,extent,*,typed):
    import nw03_compiler as compiler
    import nwp_package as nwp
    from nw06_raster import RasterLeafProgram, RasterShader
    from nw06_export import _root_signature

    if extent is not None:
        scene=replace(scene,aperture=Aperture(scene.aperture.storage,extent,scene.aperture.aspect))
    plan=replace(scene.plan,header=(*scene.plan.header[:24],*scene.aperture.header_words()[:6],
                                   *scene.plan.header[30:]))
    post=spatial.Bank.plan(spatial.RESOURCE,abi.TABLE,scene.aperture.storage,
                           scene.viewport[2:],scene.spatial_post)
    if typed:
        rows=tuple((*row[:2],layout.PROCEDURAL_TABLES,*row[3:11],layout.PROCEDURAL_TABLES_BASE+i)
                   if row[2]==layout.PROCEDURAL else row for i,row in enumerate(plan.geometries))
        plan=replace(plan,geometries=rows)
    recipes=[];image_stages=[];typed_sources={}
    for i,geo in enumerate(scene.assembly):
        rid=plan.geometries[i][1]
        if plan.geometries[i][2]==layout.SHELL:
            mod=shell
            packet=shell.payload(geo["levels"],geo["material"],geo["position_scale"],abi.TABLE,i)
        elif plan.geometries[i][2]==layout.OUTWARD:
            mod=outward
            packet=outward.payload(geo,abi.TABLE,i)
        else:
            mod=procedural
            packet=procedural.payload(geo,abi.TABLE,i)
        recipes.append((rid,mod.TYPE,mod.SLOT,mod.RESOURCE_NAME,packet))
        if plan.geometries[i][2]==layout.PROCEDURAL_TABLES:
            typed_sources[i], payload=geometry.geometry_tables(geo,abi.TABLE,i,rid)
            recipes.append((plan.geometries[i][11],geometry_tables.TYPE,geometry_tables.SLOT,
                            geometry_tables.RESOURCE_NAME,payload))
    for i,img in enumerate(scene.image):
        mod=dots if plan.images[i][6]==layout.DOTS else images
        recipes.append((layout.IMAGE_RECIPES[i],mod.TYPE,mod.SLOT,mod.RESOURCE_NAME,mod.payload(img,abi.TABLE,i)))
        image_stages.append(tuple(mod.stages(img)))
    recipes.extend(((layout.POSE_RECIPE,pose.TYPE,pose.SLOT,pose.RESOURCE_NAME,pose.payload(scene.pose,abi.TABLE,abi.POSES)),
                    (spatial.RESOURCE,spatial.TYPE,spatial.SLOT,spatial.RESOURCE_NAME,post.encode())))
    sequence=tuple(tuple((stage.entry,stage.threads) for stage in chain) for chain in image_stages)
    computes=layout.computes(plan,sequence,scene.aperture.present,post)
    rootspec={spec.id:spec for spec in layout.roots(plan,post)}
    roots=tuple(_root_signature(r.id,r.family,tuple((name,usage,slot,0,i)
        for i,(name,usage,slot,_) in enumerate(r.bindings)),constant_dwords={"time":1},flags=int(r.graphics))
        for r in rootspec.values())
    resources=resource_rows(plan,recipes)
    roles={}
    def role(ident,root,entry,target,family,source,group=(1,1,1)):
        prior=roles.get(ident)
        if prior is not None:
            if prior.generated.hlsl!=source or prior.generated.entry_point!=entry or prior.root_signature_id!=root:
                raise ValueError("RDL12 reused shader role has different complete inputs")
            return
        generated=compiler.GeneratedShader(specialization_id=f"{scene.node_id}.retained.{ident}",
            entry_point=entry,target=target,family=family,hlsl=source,source_map=(),
            root_expression=scene.node_id,root_node_ids=scene.source_nodes,thread_group=group,
            execution_root=scene.node_id,execution_order=len(roles),unfused=True)
        roles[ident]=RasterShader(ident,root,generated)
    for spec in computes:
        text={
            "arguments":lambda:common.arguments(plan.draws[spec.index],layout.VERSION),
            "attenuation":graphics.stock.attenuation,
            "procedural":lambda:geometry.geometry(scene.assembly[spec.index]),
            "procedural_tables":lambda:typed_sources[spec.index],
            "shell_seed":shell_shaders.seed,
            "shell_step":lambda:shell_shaders.step(spec.level),
            "shell_emit":shell_shaders.emit,
            "outward_emit":geometry.outward,
            "image":lambda:image_stages[spec.index][spec.level].source,
            "pose":lambda:pose.shader(scene.pose),
            "spatial_color":lambda:post_shaders.color(post),
            "spatial_blur":lambda:post_shaders.blur(post,spec.index),
            "spatial_merge":lambda:post_shaders.merge(post),
            "output":lambda:common.output(scene,spatial_post=True),
        }[spec.role]()
        role(spec.id,spec.root,spec.entry,"cs_6_0",rootspec[spec.root].family,text,spec.group)
    cameras=tuple(graphics.camera_vertex(scene,i) for i in range(len(scene.batches)))
    for row in plan.draws:
        kind,batch=row[abi.ROLE],row[layout.inherited.BATCH]
        root=row[abi.ROOT]
        if kind==abi.SHADOW_ROLE:
            vertex,ve=graphics.shadow_vertex(scene,batch,row[abi.LIGHT_INDEX]-1,row[abi.FACE]),"RetainedV12ShadowVS"
            fragment,pe=graphics.stock.shadow_pixel(),"RetainedShadowPS"
        else:
            vertex,ve=cameras[batch],"RetainedV12CameraVS"
            if kind==abi.AMBIENT_ROLE:
                fragment,pe=graphics.base_pixel(batch),"RetainedV12BasePS"
            elif kind==abi.LIGHT_ROLE:
                fragment,pe=graphics.light_pixel(scene,batch,row[abi.LIGHT_INDEX]-1),"RetainedV12LightPS"
            else:
                w,h=plan.images[row[abi.IMAGE_INDEX]][4:6]
                additive=kind==layout.ADD_ROLE
                fragment=graphics.sampled_pixel(w,h,batch,additive)
                pe="RetainedV12AdditivePS" if additive else "RetainedV12PostPS"
        role(row[abi.VS],root,ve,"vs_6_0",layout.SURFACE,vertex)
        role(row[abi.PS],root,pe,"ps_6_0",layout.SURFACE,fragment)
    settings=compiler.normalise_nw06_settings(document.settings)
    width,height=scene.aperture.present
    metadata=(("time",0,"frame"),("nw05.present.width",width,"initialization"),
              ("nw05.present.height",height,"initialization"),("nw06.timeline.ticks_per_second",48000,"frame"),
              ("nw06.timeline.duration_ticks",scene.duration,"frame"),
              ("nw06.timeline.frame_step_numerator",int(settings["nw06_frame_step_numerator"]),"frame"),
              ("nw06.timeline.frame_step_denominator",int(settings["nw06_frame_step_denominator"]),"frame"),
              ("nw06.timeline.stateless_scene",1,"frame"))
    parameters=[nwp.ParameterRecord(i+1,name,"uint",phase,1,struct.pack("<I",value))
                for i,(name,value,phase) in enumerate(metadata)]
    records=((abi.TABLE,layout.TYPE,0,"draw_table",plan.encode()),*recipes)
    parameters.extend(nwp.ParameterRecord(rid,f"nw.buffer.init.{rid}",kind,"initialization",len(data)//4,data)
                      for rid,kind,_,_,data in records)
    nwp.check_geometry_recipe_parameter_budget(parameters)
    init,frame=_build_schedule(plan,rootspec,computes,(r.resource_id for r in resources),(r[0] for r in records))
    for name,rows in (("RES",resources),("PARM",parameters),("INIT",init),
                      ("FRAM",(*frame,None)),("RSIG",roots),("SHDR",roles)):
        if len(rows)>nwp.MAX_RECORD_COUNT:
            raise ValueError(f"RDL12 {name} has {len(rows)} records, above {nwp.MAX_RECORD_COUNT}")
    return RasterLeafProgram(resources,tuple(parameters),roots,tuple(roles.values()),init,frame,scene.duration)


def fingerprint_entries(parameters):
    """Hash source-typed records against their independently relocated owners."""
    import nwp_retained_v12 as wire
    rows={p.parameter_id:p for p in parameters}
    entries=[]
    for owner in parameters:
        if owner.type!=layout.TYPE:
            continue
        plan=wire.read_header(owner.value)
        entries.append(dict(owner_table_id=owner.parameter_id,table_sha256=hashlib.sha256(owner.value).hexdigest(),
                            recipes=wire.fingerprint_recipes(plan,rows)))
    return sorted(entries,key=lambda r:r["owner_table_id"])
