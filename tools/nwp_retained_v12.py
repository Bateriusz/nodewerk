"""Portable RDL12 directories and typed owner relocation."""
from dataclasses import replace
import struct

import nw06_retained_layout as abi
import nw06_retained_composition_v12_layout as layout
from nw06_retained_aperture import Aperture
from nw06_retained_composition_layout import TablePlan
from nwp_raster import require


def read_header(payload):
    require(128 <= len(payload) <= 4*layout.MAX_WORDS and len(payload)%4==0,"RDL12 table byte capacity")
    words=struct.unpack("<"+"I"*(len(payload)//4),payload)
    h=words[:32]
    magic,version,total,owner,d,g,i,m,poses,batches,instances,lights,shadows,casters=h[:14]
    require((magic,version)==(layout.MAGIC,layout.VERSION) and total==len(words) and owner
            and 1<=d<=80 and 1<=g<=8 and 1<=i<=8 and 1<=m<=8 and 1<=poses<=32 and 1<=batches<=12
            and batches<=instances<=32*batches and 1<=lights<=8 and shadows<1<<lights and shadows.bit_count()<=4
            and casters<1<<batches and 1<=h[14]<=16384 and 1<=h[15]<=2048 and 1<=h[16]<=131072
            and 1<=h[17]<=262144 and h[30] and h[31] and len({owner,h[30],h[31]})==3,"RDL12 header")
    a=Aperture(h[24:26],h[26:28],h[28:30])
    counts=(g,i,m,batches,instances,d)
    widths=(12,8,16,8,2,32)
    offsets=[32]
    for count,width in zip(counts[:-1],widths[:-1],strict=True):
        offsets.append(offsets[-1]+count*width)
    require(tuple(offsets)==h[18:24] and offsets[-1]+d*32==total,"RDL12 canonical layout")
    g_rows,i_rows,m_rows,b_rows,p_rows,d_rows=(
        tuple(words[offset+j*width:offset+(j+1)*width] for j in range(count))
        for offset,width,count in zip(offsets,widths,counts,strict=True))
    geos=tuple(layout.Geometry(row[4]//3,row[7],row[8],row[9],row[10],row[2]) for row in g_rows)
    dims=tuple(row[4:7] for row in i_rows)
    def floats(words):
        return struct.unpack("<"+"f"*len(words),struct.pack("<"+"I"*len(words),*words))
    mats=tuple(layout.Material(*row[:5],floats(row[5:8]),floats(row[8:11]),floats(row[11:13])) for row in m_rows)
    batch=tuple(layout.Batch(row[1],row[2],p_rows[row[3]:row[3]+row[4]],bool(row[5])) for row in b_rows)
    expected=layout.plan(geos,dims,mats,batch,poses,lights,shadows,a)
    self=TablePlan(h,g_rows,i_rows,m_rows,b_rows,tuple(x for row in p_rows for x in row),d_rows)
    bind(self,expected)
    return self


def bind(actual,expected):
    by_kind={"resource_ref":{},"root_signature_ref":{},"shader_ref":{}}
    def record(kind,original,supplied):
        table=by_kind[kind]
        if original==0:
            require(supplied==0,"RDL12 reserved zero reference")
            return
        require(supplied!=0 and (original in table or supplied not in table.values()),"RDL12 reference alias")
        require(table.setdefault(original,supplied)==supplied,"RDL12 inconsistent reference")
    def compare_rows(rows,wanted,typed):
        for row,expected_row in zip(rows,wanted,strict=True):
            for i,(real,old) in enumerate(zip(row,expected_row,strict=True)):
                if i in typed:
                    record(typed[i],old,real)
                else:
                    require(real==old,"RDL12 noncanonical directory or draw")
    compare_rows((actual.header,),(expected.header,),{i:"resource_ref" for i in (3,30,31)})
    compare_rows(actual.geometries,expected.geometries,{1:"resource_ref",11:"resource_ref"})
    compare_rows(actual.images,expected.images,{i:"resource_ref" for i in (1,2,3)})
    require((actual.materials,actual.batches,actual.instances)==(expected.materials,expected.batches,expected.instances),
            "RDL12 noncanonical material/batch/palette")
    typed={i:"resource_ref" for i in abi.RESOURCE_WORDS}
    typed.update({i:"shader_ref" for i in abi.SHADER_WORDS})
    typed[abi.ROOT]="root_signature_ref"
    compare_rows(actual.draws,expected.draws,typed)
    return by_kind


def relocate(payload,resource_ids,root_ids,shader_ids):
    shape=read_header(payload)
    h=list(shape.header)
    for i in (3,30,31):
        h[i]=resource_ids[h[i]]
    geo=tuple((row[0],resource_ids[row[1]],*row[2:11],resource_ids[row[11]] if row[11] else 0)
              for row in shape.geometries)
    imgs=tuple((row[0],*(resource_ids[row[k]] for k in (1,2,3)),*row[4:]) for row in shape.images)
    draws=[]
    for row in shape.draws:
        mutable=list(row)
        for i in abi.RESOURCE_WORDS:
            if row[i]:
                mutable[i]=resource_ids[row[i]]
        for i in abi.SHADER_WORDS:
            mutable[i]=shader_ids[row[i]]
        mutable[abi.ROOT]=root_ids[row[abi.ROOT]]
        draws.append(tuple(mutable))
    return h[3],replace(shape,header=tuple(h),geometries=geo,images=imgs,draws=tuple(draws)).encode()


def _recipe_modules():
    import nw06_retained_dots as dots
    import nw06_retained_image_program as images
    import nw06_retained_pose_bank as pose
    import nw06_retained_shell_wire as shell
    import nwp_retained_outward as outward
    import nwp_retained_procedural as procedural
    import nwp_retained_spatial as spatial
    return procedural,outward,shell,images,dots,pose,spatial


def _table_module():
    # Pre-transport curated tools intentionally cannot decode the new role.
    # Never require its semantic decoder on old/no-typed input.
    try:
        import nw06_retained_procedural_tables
    except ModuleNotFoundError as error:
        if error.name != "nw06_retained_procedural_tables":
            raise
        raise ValueError("RDL12 typed geometry table decoder is not installed") from error
    return nw06_retained_procedural_tables


def recipe_types():
    return frozenset(module.TYPE for module in _recipe_modules()) | {layout.PROCEDURAL_TABLES_TYPE}


def recipe_limits():
    return {"retained_procedural_geometry_v1": 128*1024,
            "retained_outward_shell_v1": 160*1024+36,
            "retained_image_program_v1": 48+16*44+36+24,
            "retained_frame_pose_v1": 16384,
            layout.PROCEDURAL_TABLES_TYPE: layout.PROCEDURAL_TABLES_MAX_BYTES}


def owner(parameter):
    import nwp_retained_spatial as spatial
    at=16 if parameter.type==spatial.TYPE else 8
    require(len(parameter.value)>=at+4,"RDL12 truncated sidecar")
    return struct.unpack_from("<I",parameter.value,at)[0]


def relocate_recipe(parameter,resource_ids,*,parameters=None):
    if parameter.type==layout.PROCEDURAL_TABLES_TYPE:
        require(parameters is not None, "RDL12 missing table relocation authority")
        draw_id=owner(parameter)
        require(draw_id in parameters,"RDL12 missing table relocation owner")
        plan=read_header(parameters[draw_id].value)
        matches=[row for row in plan.geometries
                 if row[2]==layout.PROCEDURAL_TABLES and row[11]==parameter.parameter_id]
        require(len(matches)==1,"RDL12 missing or shared table relocation role")
        row=matches[0]
        require(row[1] in parameters,"RDL12 missing table relocation recipe")
        return _table_module().relocate(parameter.value,parameters[row[1]].value,resource_ids,
                               owner=draw_id,ordinal=row[0],recipe_id=row[1])
    for module in _recipe_modules():
        if parameter.type==module.TYPE and hasattr(module,"relocate"):
            return module.relocate(parameter.value,resource_ids)
    raise ValueError("RDL12 payload relocation requires its exact typed scheme")


def _canonical(actual):
    h=actual.header
    surfaces=[]
    def rgb(words):
        return struct.unpack("<"+"f"*len(words),struct.pack("<"+"I"*len(words),*words))
    for row in actual.materials:
        surfaces.append(layout.Material(*row[:5],rgb(row[5:8]),rgb(row[8:11]),rgb(row[11:13])))
    return layout.plan(
        tuple(layout.Geometry(row[4]//3,row[7],row[8],row[9],row[10],row[2]) for row in actual.geometries),
        tuple(row[4:7] for row in actual.images),tuple(surfaces),
        tuple(layout.Batch(row[1],row[2],tuple(actual.instances[2*j:2*j+2] for j in range(row[3],row[3]+row[4])),
                           bool(row[5])) for row in actual.batches),
        h[8],h[11],h[12],actual.aperture)


def _recipe_records(actual,parameters):
    procedural,outward,shell,images,dots,pose,spatial=_recipe_modules()
    records=[]
    kinds={layout.SHELL:shell,layout.OUTWARD:outward,layout.PROCEDURAL:procedural,
           layout.PROCEDURAL_TABLES:procedural}
    for i,row in enumerate(actual.geometries):
        require(row[1] in parameters,"RDL12 missing geometry recipe")
        records.append((150+i,parameters[row[1]],kinds[row[2]],i))
        if row[2]==layout.PROCEDURAL_TABLES:
            require(row[11] in parameters,"RDL12 missing geometry tables")
            records.append((layout.PROCEDURAL_TABLES_BASE+i,parameters[row[11]],_table_module(),i))
    image_records=tuple(p for p in parameters.values() if p.type in (images.TYPE,dots.TYPE))
    for i,row in enumerate(actual.images):
        mod=dots if row[6]==layout.DOTS else images
        candidates=[p for p in image_records if p.type==mod.TYPE and len(p.value)>=16
                    and struct.unpack_from("<I",p.value,12)[0]==i]
        require(len(candidates)==1,"RDL12 missing or shared image program ordinal")
        records.append((layout.IMAGE_RECIPES[i],candidates[0],mod,i))
    records.extend(((layout.POSE_RECIPE,parameters[actual.header[31]],pose,0),(
        spatial.RESOURCE,parameters[actual.header[30]],spatial,0)))
    require({p.parameter_id for _,p,_,_ in records}==set(parameters) and len(records)==len(parameters),
            "RDL12 exact sidecar owner set")
    return records


def fingerprint_recipes(actual,parameters):
    import hashlib
    records=_recipe_records(actual,{i:p for i,p in parameters.items()
                                    if p.type in recipe_types() and owner(p)==actual.header[3]})
    result=[]
    for _,p,mod,ordinal in records:
        record=dict(local_ordinal=ordinal,resource_id=p.parameter_id,type=mod.TYPE,
                    recipe_sha256=hashlib.sha256(p.value).hexdigest())
        if mod.TYPE==layout.PROCEDURAL_TABLES_TYPE:
            record.update(recipe_resource_id=actual.geometries[ordinal][1],table_bytes=len(p.value),
                          descriptor_slot=layout.PROCEDURAL_TABLES_SLOT,shader_register=1,root_parameter=5)
        result.append(record)
    return result


def _input_sidecars(actual,plan,parameters):
    from types import SimpleNamespace
    from nw06_retained_procedural import verify
    from nw06_retained_shell import certify

    procedural,outward,shell,images,dots,pose,spatial=_recipe_modules()
    roles=[];spec=[];geometries={};post=None;pose_bank=None;sky=None
    for local,param,mod,i in _recipe_records(actual,parameters):
        rid=param.parameter_id
        require(param.type==mod.TYPE and param.name==f"nw.buffer.init.{rid}"
                and param.phase=="initialization" and 4*param.component_count==len(param.value)
                and not (param.timeline_start_frame or param.timeline_end_frame or param.timeline_step)
                and param.timeline_interpolation=="none" and owner(param)==actual.header[3],
                "RDL12 typed sidecar parameter/owner association")
        if mod.TYPE==layout.PROCEDURAL_TABLES_TYPE:
            row=actual.geometries[i]
            mod.decode(param.value,parameters[row[1]].value,owner=actual.header[3],
                          ordinal=i,recipe_id=row[1])
        elif mod==shell:
            h=shell.decode_payload(param.value)
            geo=actual.geometries[i]
            require((h[3],h[5],h[6],12*4**h[4])==(i,geo[7],geo[8],geo[4]//3),
                    "RDL12 inward shell directory")
            require(sky is None,"RDL12 one inward shell owner required")
            sky=dict(levels=h[4],position_scale=tuple(shell.value(w) for w in h[8:10]))
        elif mod in (outward,procedural):
            _,ordinal,assembly=mod.decode(param.value)
            geo=actual.geometries[i]
            require(ordinal==i and (assembly.triangles,assembly.material,assembly.source_pass,len(assembly.parts),assembly.placements)==
                    (geo[4]//3,geo[7],geo[8],geo[9],geo[10]),"RDL12 procedural geometry directory")
            geometries[i]=assembly
        elif mod==images:
            _,ordinal,program=mod.decode(param.value)
            require(ordinal==i and program.extent==actual.images[i][4:6],"RDL12 image program extent and ordinal")
            roles.append(tuple(mod.stage_roles(program)))
        elif mod==dots:
            h=mod.decode_payload(param.value)
            require(h[3]==i and h[4:6]==actual.images[i][4:6],"RDL12 Dots extent and ordinal")
            w,h=actual.images[i][4:6]
            roles.append((("RetainedV10DotsClear15CS",w*h),("RetainedV10DotsScatter15CS",1),("RetainedImageStore15CS",w*h),
                          *(("RetainedImageMip15CS",a*b) for _,a,b in abi.static_mip_layout(w,h)[1:])))
        elif mod==pose:
            _,result,pose_bank=mod.decode(param.value)
            require(result==actual.draws[0][abi.POSE] and pose_bank.rows==actual.header[8],"RDL12 frame pose association")
        else:
            observed=spatial.decode(param.value)
            require(observed.resource==rid and observed.storage==actual.aperture.storage and
                    observed.active==actual.aperture.viewport[2:],"RDL12 spatial post geometry")
            post=spatial.Bank.plan(spatial.RESOURCE,abi.TABLE,plan.aperture.storage,
                                   plan.aperture.viewport[2:],observed.control)
        spec.append((local,param.type,mod.SLOT,mod.RESOURCE_NAME,param.value))
    require(pose_bank is not None and post is not None and sky is not None
            and len(roles)==len(plan.images),"RDL12 live recipe closure")
    hulls=tuple(track.bounds for track in pose_bank.positions)
    if pose_bank.jump:
        hulls=tuple((min(q)-2**-16,max(q)+2**-16)
                    for a,b in zip(pose_bank.positions,pose_bank.jump,strict=True)
                    for q in ([x+pose_bank.gain*y for x in a.bounds for y in b.bounds],))
    near,zoom,center=pose_bank.projection
    certify(sky,dict(position=tuple(SimpleNamespace(bounds=bound) for bound in hulls),near=near,zoom=zoom,center=center),
            None,plan.aperture.viewport)
    radii={i: verify(item,radius=True) for i,item in geometries.items()}
    models=tuple(model for model in pose_bank.models for _ in range(model.count))
    for batch in plan.batches:
        geometry=batch[1]
        palette=tuple(plan.instances[2*j:2*j+2] for j in range(batch[3],batch[3]+batch[4]))
        if geometry not in geometries:
            require(palette==((layout.IDENTITY,0),),"RDL12 inward shell must stay fixed")
            continue
        assembly=geometries[geometry]
        factored=assembly.view_triangles!=assembly.triangles
        require(factored==any(kind==layout.STATIC_INSTANCE for kind,_ in palette) and radii[geometry]<=128,
                "RDL12 static placement producer or finite support")
        for model in {models[i-1] for kind,i in palette if kind==layout.FRAME_POSE}:
            pose.model_bound(model,pose_bank.jump,radii[geometry])
    return tuple(spec),tuple(roles),post


def descriptor_shape(r):
    if (r.binding_space or r.flags or r.array_size!=1 or r.mip_levels!=1 or r.depth or not r.size_bytes
            or r.size_bytes>8*1024**2):
        return False
    if r.pass_family==layout.SURFACE:
        if r.kind!="texture2d" or r.size_bytes!=4*r.width*r.height:
            return False
        if r.name in ("retained_spatial_a","retained_spatial_b"):
            return r.binding_slot==1 and r.usage=="uav_srv" and r.format==abi.RGBA8
        if not 0<=r.binding_slot<4:
            return False
        return (r.name,r.usage,r.format)==abi.V3_TARGET_ROLES[r.binding_slot]
    if r.pass_family!=layout.INIT or r.kind!="buffer" or r.width or r.height or r.size_bytes%4:
        return False
    procedural,outward,shell,images,dots,pose,spatial=_recipe_modules()
    roles={i:(row,) for i,row in enumerate(abi.V3_BUFFER_ROLES)}
    roles.update({8:(abi.V3_BUFFER_ROLES[0],),shell.WORK_A_SLOT:(("shell_work_a","uav",abi.FLOAT4),),
                  shell.WORK_B_SLOT:(("shell_work_b","uav",abi.FLOAT4),),
                  layout.ATTRIBUTES_SLOT:(("attributes","uav_srv",abi.UINT),),
                  layout.POSES_SLOT:(("poses","uav_srv",abi.UINT),)})
    if r.binding_slot==layout.PROCEDURAL_TABLES_SLOT:
        return (r.size_bytes<=layout.PROCEDURAL_TABLES_MAX_BYTES and
                (r.name,r.usage,r.format)==(layout.PROCEDURAL_TABLES_NAME,"srv",abi.UINT))
    for mod in (procedural,outward,shell,images,dots,pose,spatial):
        roles[mod.SLOT]=(*roles.get(mod.SLOT,()),(mod.RESOURCE_NAME,"srv",abi.UINT))
    return (r.name,r.usage,r.format) in roles.get(r.binding_slot,())


def validate_bank(package, table, draw_rows, resources, roots, shaders, created, uploads, bodies, actual, parameters):
    from nwp_retained import Program,RetainedBank,_check_creation
    from nwp_retained_v8 import check_root
    from nwp_raster import _shader
    from nwp_retained_v12_schedule import _build_schedule,resource_rows

    plan=_canonical(actual)
    bindings=bind(actual,plan)
    spec,image_sequences,post=_input_sidecars(actual,plan,parameters or {})
    program=Program(resources,roots,shaders,12)
    for kind,values in bindings.items():
        for local,rid in values.items():
            program.bind(kind,local,rid)
    for local,param,_,_ in _recipe_records(actual,parameters):
        program.bind("resource_ref",local,param.parameter_id)
    root_specs={r.id:r for r in layout.roots(plan,post)}
    compute_roles=layout.computes(plan,image_sequences,plan.aperture.present,post)
    descriptors=resource_rows(plan,spec)
    recipe_ids=(abi.TABLE,*(a[0] for a in spec))
    init,expected=_build_schedule(plan,root_specs,compute_roles,(r.resource_id for r in descriptors),recipe_ids)
    begin_at=next(i for i,op in enumerate(init) if op.opcode=="init.set_root_signature")
    init=init[begin_at:]
    init_actual=package.initialization
    begins=[i-1 for i,op in enumerate(init_actual) if i>0 and op.opcode=="init.set_descriptor_table"
            and tuple((a.type,a.value) for a in op.operands)==(("u32",0),("string","cbv_srv_uav"),("resource_ref",table))]
    require(begins and begins[0]>=0,"RDL12 missing argument program")
    begin=begins[0]

    def match(stream,expected,first,end):
        cursor=program.cursor(stream,first,end)
        root=None
        for op in expected:
            cursor.take(op.opcode,*tuple((a.type,a.value) for a in op.operands))
            if op.opcode.endswith("root_signature"):
                local=op.operands[0].value
                root=program.ids["root_signature_ref"][local]
            elif op.opcode.endswith("descriptor_table"):
                program.bindings.add((root,op.operands[0].value,program.ids["resource_ref"][op.operands[2].value]))
            elif op.opcode.endswith("root_constants"):
                program.bindings.add((root,op.operands[0].value,program.ids["resource_ref"][op.operands[1].value]))
        require(cursor.pos==end,"RDL12 instructions beyond the sealed schedule")

    match(init_actual,init,begin,begin+len(init))
    require(bodies and all(body==bodies[0][2] for _,_,body in bodies),"RDL12 missing body or inconsistent cue re-entry")
    body=bodies[0][2]
    match(body,expected,0,len(body))
    ids=program.ids
    require(set(ids["root_signature_ref"])==set(root_specs) and set(ids["resource_ref"])==
            {r.resource_id for r in descriptors},"RDL12 missing complete root/resource roles")
    for local,r in root_specs.items():
        root=roots[ids["root_signature_ref"][local]]
        check_root(root,r)
        if local==layout.PROCEDURAL_TABLES_ROOT:
            from nwp_package import make_root_signature_blob
            require(root.blob==make_root_signature_blob(r.family,root.bindings),
                    "RDL12 exact serialized typed geometry root")
    for spec_row in compute_roles:
        shader=shaders[ids["shader_ref"][spec_row.id]]
        _shader(shader,root_specs[spec_row.root].family,ids["root_signature_ref"][spec_row.root],
                spec_row.entry,"cs_6_0",spec_row.group)
    pe={abi.SHADOW_ROLE:"RetainedShadowPS",abi.AMBIENT_ROLE:"RetainedV12BasePS",abi.LIGHT_ROLE:"RetainedV12LightPS",
        abi.POST_ROLE:"RetainedV12PostPS",layout.ADD_ROLE:"RetainedV12AdditivePS"}
    for row in plan.draws:
        root=ids["root_signature_ref"][row[abi.ROOT]]
        ve="RetainedV12ShadowVS" if row[abi.ROLE]==abi.SHADOW_ROLE else "RetainedV12CameraVS"
        _shader(shaders[ids["shader_ref"][row[abi.VS]]],layout.SURFACE,root,ve,"vs_6_0",(1,1,1))
        _shader(shaders[ids["shader_ref"][row[abi.PS]]],layout.SURFACE,root,pe[row[abi.ROLE]],"ps_6_0",(1,1,1))
    for row in descriptors:
        rid=ids["resource_ref"][row.resource_id]
        require(resources[rid]==replace(row,resource_id=rid),"RDL12 descriptor differs from the canonical shape")
    _check_creation(program,package,created,plan.draws,begin)
    uploaded=set()
    for local in recipe_ids:
        rid=ids["resource_ref"][local]
        require(created["resource_ref"][rid]<uploads[rid]<begin,"RDL12 immutable upload order")
        uploaded.add(uploads[rid])
    used={kind:frozenset(values.values()) for kind,values in ids.items()}
    used["resource_ref"]-=frozenset((abi.CLOCK,abi.PRESENTED))
    init_span=set(range(begin,begin+len(init)))|uploaded
    for kind,identifiers in used.items():
        init_span.update(created[kind][i] for i in identifiers)
    for label,value in zip(("width","height"),plan.aperture.present,strict=True):
        row,=(p for p in package.parameters if p.name==f"nw05.present.{label}")
        require((row.type,row.phase,row.component_count,row.value)==("uint","initialization",1,struct.pack("<I",value)),
                "RDL12 aperture differs from the declared canvas")
    return (RetainedBank(table,draw_rows,used["resource_ref"],used["root_signature_ref"],used["shader_ref"],
                         body,*plan.aperture.present,layout.VERSION),init_span,program.bindings)
