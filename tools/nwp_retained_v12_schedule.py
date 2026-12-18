"""Canonical source-free RDL12 resource and instruction schedule."""
import nw06_retained_layout as abi
import nw06_retained_composition_v12_layout as layout
import nw06_retained_shell_wire as shell
import nwp_retained_spatial as spatial


def _build_schedule(plan, rootspec, computes, resource_ids, recipe_ids):
    from nwp_package import Instruction, InstructionOperand

    def ins(op,*args):
        return Instruction(op,tuple(InstructionOperand(kind,value) for kind,value in args))

    def refs(kind,ids):
        return tuple((kind,ident) for ident in ids)

    def root(phase,ident,ids,graphics=False):
        mode='graphics_' if graphics else ''
        yield ins(phase+".set_"+mode+"root_signature",("root_signature_ref",ident))
        signature=rootspec[ident]
        for i,((_,access,_,_),resource) in enumerate(zip(signature.bindings,ids,strict=True)):
            if access=="cbv":
                yield ins(phase+".set_"+mode+"root_constants",("u32",i),("resource_ref",resource),("u32",1))
            else:
                yield ins(phase+".set_"+mode+"descriptor_table",("u32",i),("string","cbv_srv_uav"),("resource_ref",resource))

    def dispatch(spec):
        return ins(spec.phase+".dispatch",*refs("u32",spec.dispatch),("shader_ref",spec.id))

    def frame_compute(spec):
        yield from root("frame",spec.root,spec.resources)
        yield barrier(4,spec.resources[-1])
        yield dispatch(spec)

    def barrier(state,ident):
        return ins("frame.barrier",("u32",state),("resource_ref",ident))

    init=[ins("init.create_resource",("resource_ref",r)) for r in resource_ids]
    init.extend(ins("init.create_root_signature",("root_signature_ref",r)) for r in rootspec)
    seen=set()
    for spec in computes:
        if spec.id not in seen:
            init.append(ins("init.create_pipeline",("shader_ref",spec.id),("root_signature_ref",spec.root)))
            seen.add(spec.id)
    init.extend(ins("init.create_graphics_pipeline_state",*refs("shader_ref",(row[abi.VS],row[abi.PS])),
        ("root_signature_ref",row[abi.ROOT]),*refs("resource_ref",(row[abi.TARGET_COLOR],row[abi.TARGET_DEPTH])),
        ("u32",row[abi.STATE])) for row in plan.draws)
    init.extend(ins("init.upload_resource",("resource_ref",i)) for i in recipe_ids)
    last_image=None
    for spec in computes:
        if spec.phase!="init":
            break
        if spec.role!="image" or last_image!=spec.index:
            init.extend(root("init",spec.root,spec.resources))
        init.append(dispatch(spec))
        last_image=spec.index if spec.role=="image" else None

    def targets(color,depth,viewport):
        return (ins("frame.set_render_targets",*refs("resource_ref",(color,depth))),
                ins("frame.set_viewport_scissor",*refs("u32",viewport)),
                ins("frame.set_indexed_mesh",*refs("resource_ref",(abi.VERTICES,abi.INDICES))))

    def draw(row):
        rid=row[abi.ROOT]
        yield from root("frame",rid,tuple(b[3] for b in rootspec[rid].bindings),True)
        yield ins("frame.set_graphics_pipeline",("shader_ref",row[abi.VS]))
        yield ins("frame.execute_indirect",("resource_ref",row[abi.ARGUMENT]),("u32",1))

    frame=[ins("frame.set_timeline",("u32",1),("u64",0)),barrier(14,abi.TABLE)]
    frame.extend(frame_compute(next(spec for spec in computes if spec.role=="pose")))
    frame.extend((barrier(14,abi.POSES),barrier(14,abi.ATTRIBUTES)))
    depths=layout.inherited.shadow_depths(plan.header[12])
    cursor,casters=0,plan.header[13].bit_count()
    for depth in depths:
        frame.extend(targets(abi.SHADOW_COLOR,depth,(0,0,512,512)))
        for row in plan.draws[cursor:cursor+casters]:
            frame.extend(draw(row))
        cursor+=casters
    frame.extend(barrier(8,depth) for depth in depths)
    frame.extend(targets(abi.COLOR,abi.DEPTH,plan.aperture.viewport))
    sampled=set()
    for row in plan.draws[cursor:]:
        image=row[abi.IMAGE]
        if image and image not in sampled:
            frame.append(barrier(8,image))
            sampled.add(image)
        frame.extend(draw(row))
    for spec in computes:
        if spec.phase=="frame" and spec.role!="pose":
            frame.extend(frame_compute(spec))
    return tuple(init),tuple(frame)


def resource_rows(plan,recipes):
    """The complete canonical shape is shared by source planning and readback."""
    from nwp_package import ResourceDescriptor

    width,height=plan.aperture.present
    storage=plan.aperture.storage
    vertex_count=3*plan.header[14]
    static_max=max((plan.batches[i][4] for i,row in enumerate(plan.batches)
                    if plan.instances[2*row[3]]==layout.STATIC_INSTANCE),default=1)

    def buffer(ident,slot,size,layout_name=None):
        name,usage,fmt=abi.V3_BUFFER_ROLES[slot] if layout_name is None else layout_name
        return ResourceDescriptor(ident,name,"buffer",fmt,usage,layout.INIT,slot,0,size_bytes=size)

    def texture(ident,slot,w,h):
        name,usage,fmt=abi.V3_TARGET_ROLES[slot]
        return ResourceDescriptor(ident,name,"texture2d",fmt,usage,layout.SURFACE,slot,0,
                                  width=w,height=h,size_bytes=4*w*h)

    rows=[
        ResourceDescriptor(abi.CLOCK,"params","buffer",abi.FLOAT4,"cbv","compute.math_noise",0,0,
                           size_bytes=64),
        ResourceDescriptor(abi.PRESENTED,"output","buffer",abi.UINT,"uav","compute.math_noise",0,0,size_bytes=16*width*height),
        buffer(abi.TABLE,8,plan.header[2]*4,("draw_table","srv",abi.UINT)),
        buffer(abi.ATTENUATION,1,32**3*4),
        buffer(abi.VERTICES,2,vertex_count*32),buffer(abi.INDICES,3,vertex_count*4),
        buffer(abi.ATTRIBUTES,layout.ATTRIBUTES_SLOT,static_max*80,("attributes","uav_srv",abi.UINT)),
        buffer(abi.POSES,layout.POSES_SLOT,plan.header[8]*64,("poses","uav_srv",abi.UINT)),
        buffer(layout.IMAGE_WORK_A,5,8*1024**2),buffer(layout.IMAGE_WORK_B,6,8*1024**2),
    ]
    for row in plan.images:
        rows.append(buffer(row[1],4,4*sum(w*h for _,w,h in abi.static_mip_layout(*row[4:6]))))
    for rid,_,slot,name,data in recipes:
        rows.append(buffer(rid,slot,len(data),(name,"srv",abi.UINT)))
    aliases=max(layout.inherited.shell_shape((row[0],row[1],layout.SHELL,*row[3:]))[1]
                for row in plan.geometries if row[2] in (layout.SHELL,layout.OUTWARD))
    for rid,slot,name in ((layout.SHELL_WORK_A,shell.WORK_A_SLOT,"shell_work_a"),
                          (layout.SHELL_WORK_B,shell.WORK_B_SLOT,"shell_work_b")):
        rows.append(buffer(rid,slot,32*aliases,(name,"uav",abi.FLOAT4)))
    rows.extend((texture(abi.COLOR,0,*storage),texture(abi.DEPTH,1,*storage),texture(abi.SHADOW_COLOR,2,512,512)))
    rows.extend(texture(i,3,512,512) for i in layout.inherited.shadow_depths(plan.header[12]))
    rows.extend(ResourceDescriptor(rid,name,"texture2d",abi.RGBA8,"uav_srv",layout.SURFACE,1,0,
                                   width=storage[0],height=storage[1],size_bytes=4*storage[0]*storage[1])
                for rid,name in spatial.PLANES)
    rows.extend(buffer(row[abi.ARGUMENT],7,20) for row in plan.draws)
    if len({r.resource_id for r in rows})!=len(rows):
        raise ValueError("RDL12 canonical resource namespace collision")
    return tuple(rows)
