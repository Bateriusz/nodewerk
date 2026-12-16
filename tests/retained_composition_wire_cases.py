"""Neutral structural RDL8 inputs for both public package readers.

No authored-demo data, private evidence, DXC or native render enters these
fixtures. Existing qualified neutral RGR grammar supplies the packet inputs;
structural DXIL isolates typed ownership and complete command validation.
"""
from dataclasses import replace
from pathlib import Path
import struct
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'tools'), str(ROOT/'tests')]
import nw06_retained_composition_layout as layout
import nw06_retained_layout as abi
import nwp_package as wire
import nwp_retained_geometry_recipe as reader
import test_nw06_retained_static_group_wire as recipes
from nw06_export import _root_signature
from test_nw03_package_contract import make_dxil_container
from test_nw06_raster_package import op, with_capability


def make_model(shadow_mask=5, caster=True, four=True):
    """Complete direct package, including all immutable uploads and draw roles."""
    _, deformed = recipes.deformed_payloads()
    packet0 = recipes.parameter(recipes.payload(8))
    original = [packet0, *deformed, packet0] if four else [packet0]
    raw_packets, geometry = [], []
    for i, parameter in enumerate(original):
        decoded = reader.decode(parameter, static_group=True)
        raw = bytearray(parameter.value)
        struct.pack_into('<I',raw,12,i)
        version = 2 if parameter.type.endswith('_v2') else 1
        raw_packets.append((bytes(raw), parameter.type))
        geometry.append(layout.Geometry(len(decoded.tables['TriangleFace']),7+i,3+i,
            len(decoded.tables['Primitive']),len(decoded.tables['Placement']),version))
    mats = (layout.Material(7,0,0,1,0,(-0.0,.25,1),(.5,.75,1)),
            layout.Material(8,0,1,0,0,(0,0,0),(1,1,1)),
            layout.Material(9,1,2,2,1,(1,1,1),(.5,.5,.5)),
            layout.Material(10,1,3,2,0,(0,0,0),(1,1,1)))[:len(geometry)]
    batches = (layout.Batch(0,0,(0,1,2,3,4),caster), layout.Batch(1,1,(5,),caster),
               layout.Batch(2,2,(6,),False),layout.Batch(3,3,(7,),False))[:len(geometry)]
    plan = layout.plan(tuple(geometry), ((4,4,1),)*len(geometry),mats,batches,8 if four else 5,3,shadow_mask)
    table = plan.encode()
    chains = [(SimpleNamespace(entry='RetainedImageWorkCS',threads=16),
               SimpleNamespace(entry='RetainedImageStore15CS',threads=16),
               SimpleNamespace(entry='RetainedImageMip15CS',threads=4),
               SimpleNamespace(entry='RetainedImageMip15CS',threads=1))]*len(geometry)
    computes = layout.computes(plan,chains,(1920,1080))
    root_specs = layout.roots(plan)
    by_root = {r.id:r for r in root_specs}
    roots = [_root_signature(r.id,r.family,tuple((name,usage,slot,0,i) for i,(name,usage,slot,_) in enumerate(r.bindings)),
        constant_dwords={'time':1},flags=int(r.graphics)) for r in root_specs]

    def buffer(ident,slot,size):
        name,usage,fmt = abi.V3_BUFFER_ROLES[0 if slot==8 else slot]
        return wire.ResourceDescriptor(ident,name,'buffer',fmt,usage,layout.INIT,slot,0,size_bytes=size)

    def target(ident,slot,w,h):
        name,usage,fmt = abi.V3_TARGET_ROLES[slot]
        return wire.ResourceDescriptor(ident,name,'texture2d',fmt,usage,layout.SURFACE,slot,0,
            width=w,height=h,size_bytes=4*w*h)

    resources = [wire.ResourceDescriptor(1,'params','buffer',abi.FLOAT4,'cbv','compute.math_noise',0,0,size_bytes=64),
        wire.ResourceDescriptor(2,'output','buffer',abi.UINT,'uav','compute.math_noise',0,0,size_bytes=16*1920*1080),
        buffer(10,8,len(table)),buffer(11,1,131072),buffer(12,2,96*plan.header[14]),buffer(13,3,12*plan.header[14]),
        target(20,0,1920,1080),target(21,1,1920,1080)]
    for i in range(len(geometry)):
        rid = layout.image_id(i)
        resources.extend((buffer(rid,4,84),buffer(rid+1,5,128),buffer(rid+2,6,128)))
    for i,(raw,_) in enumerate(raw_packets):
        resources.append(wire.ResourceDescriptor(150+i,'geometry_recipe','buffer',abi.UINT,'srv',layout.INIT,14,0,size_bytes=len(raw)))
    depths = layout.shadow_depths(shadow_mask)
    if depths:
        resources.append(target(22,2,512,512))
        resources.extend(target(depth,3,512,512) for depth in depths)
    resources.extend(buffer(r[abi.ARGUMENT],7,20) for r in plan.draws)
    metadata = [('time',0,'frame'),('nw05.present.width',1920,'initialization'),('nw05.present.height',1080,'initialization'),
        ('nw06.timeline.ticks_per_second',48000,'frame'),('nw06.timeline.duration_ticks',48000,'frame'),
        ('nw06.timeline.frame_step_numerator',800,'frame'),('nw06.timeline.frame_step_denominator',1,'frame'),
        ('nw06.timeline.stateless_scene',1,'frame')]
    params = [wire.ParameterRecord(i+1,name,'uint',phase,1,struct.pack('<I',value)) for i,(name,value,phase) in enumerate(metadata)]
    params.append(wire.ParameterRecord(10,'nw.buffer.init.10',layout.TABLE_TYPE,'initialization',len(table)//4,table))
    params.extend(wire.ParameterRecord(150+i,f'nw.buffer.init.{150+i}',kind,'initialization',len(raw)//4,raw)
        for i,(raw,kind) in enumerate(raw_packets))
    shaders = [wire.ShaderRecord(s.id,s.entry,'cs_6_0',make_dxil_container(shader_type=5),s.root,
        layout.OUTPUT if s.phase=='frame' else layout.INIT,*s.group) for s in computes]
    pixel = {1:'RetainedShadowPS',2:'RetainedV8BasePS',3:'RetainedV8LightPS',4:'RetainedV8PostPS'}
    for row in plan.draws:
        shaders.extend((wire.ShaderRecord(row[abi.VS],'RetainedV8ShadowVS' if row[abi.ROLE]==1 else 'RetainedV8CameraVS',
            'vs_6_0',make_dxil_container(shader_type=1),row[abi.ROOT],layout.SURFACE,1,1,1),
            wire.ShaderRecord(row[abi.PS],pixel[row[abi.ROLE]],'ps_6_0',make_dxil_container(shader_type=0),
                row[abi.ROOT],layout.SURFACE,1,1,1)))
    init = [op('init.create_resource',('resource_ref',r.resource_id)) for r in resources]
    init.extend(op('init.create_root_signature',('root_signature_ref',r.root_signature_id)) for r in roots)
    init.extend(op('init.create_pipeline',('shader_ref',s.shader_id),('root_signature_ref',s.root_signature_id))
        for s in shaders if s.target=='cs_6_0')
    init.extend(op('init.create_graphics_pipeline_state',('shader_ref',r[abi.VS]),('shader_ref',r[abi.PS]),
        ('root_signature_ref',r[abi.ROOT]),('resource_ref',r[abi.TARGET_COLOR]),('resource_ref',r[abi.TARGET_DEPTH]),('u32',r[abi.STATE]))
        for r in plan.draws)
    init.extend(op('init.upload_resource',('resource_ref',rid)) for rid in (10,*range(150,150+len(geometry))))

    def set_root(phase,rid,resource_ids=None,graphics=False):
        spec = by_root[rid]; mode = 'graphics_' if graphics else ''
        ids = resource_ids if resource_ids is not None else [b[3] for b in spec.bindings]
        result = [op(phase+'.set_'+mode+'root_signature',('root_signature_ref',rid))]
        for i,(binding,resource) in enumerate(zip(spec.bindings,ids,strict=True)):
            result.append(op(phase+'.set_'+mode+'root_constants',('u32',i),('resource_ref',resource),('u32',1))
                if binding[1]=='cbv' else op(phase+'.set_'+mode+'descriptor_table',('u32',i),('string','cbv_srv_uav'),('resource_ref',resource)))
        return result

    def dispatch(spec):
        result = set_root(spec.phase,spec.root,spec.resources)
        if spec.phase=='frame': result.append(op('frame.barrier',('u32',4),('resource_ref',2)))
        return [*result,op(spec.phase+'.dispatch',*(('u32',n) for n in spec.dispatch),('shader_ref',spec.id))]

    def targets(color,depth,w,h):
        return [op('frame.set_render_targets',('resource_ref',color),('resource_ref',depth)),
            op('frame.set_viewport_scissor',('u32',0),('u32',0),('u32',w),('u32',h)),
            op('frame.set_indexed_mesh',('resource_ref',12),('resource_ref',13))]

    def draw(row):
        return [*set_root('frame',row[abi.ROOT],graphics=True),op('frame.set_graphics_pipeline',('shader_ref',row[abi.VS])),
            op('frame.execute_indirect',('resource_ref',row[abi.ARGUMENT]),('u32',1))]

    for spec in computes[:-1]: init.extend(dispatch(spec))
    frame = [op('frame.set_timeline',('u32',1),('u64',0)),op('frame.barrier',('u32',14),('resource_ref',10))]
    cursor = 0; casters = plan.header[13].bit_count()
    for depth in depths:
        frame.extend(targets(22,depth,512,512))
        for row in plan.draws[cursor:cursor+casters]: frame.extend(draw(row))
        cursor += casters
    frame.extend(op('frame.barrier',('u32',8),('resource_ref',d)) for d in depths)
    frame.extend(targets(20,21,1920,1080))
    sampled = set()
    for row in plan.draws[cursor:]:
        image = row[abi.IMAGE]
        if image and image not in sampled:
            frame.append(op('frame.barrier',('u32',8),('resource_ref',image))); sampled.add(image)
        frame.extend(draw(row))
    frame.extend(dispatch(computes[-1])); frame.append(op('frame.present',('resource_ref',2)))
    return with_capability(wire.NwpPackage(capability=wire.CapabilityRecord(compiler_fingerprint='sha256:v1:'+'8'*64),
        resources=resources,parameters=params,initialization=init,frame=frame,shaders=shaders,root_signatures=roots,flags=0))


def mutations(model):
    def resource(name, ident, **changes):
        return name,replace(model,resources=[replace(r,**changes) if r.resource_id==ident else r for r in model.resources])
    yield resource('table-slot0',10,binding_slot=0)
    yield resource('table-space1',10,binding_space=1)
    yield resource('table-combined',10,usage='uav_srv')
    yield resource('recipe-slot0',150,binding_slot=0)
    yield resource('recipe-space1',150,binding_space=1)
    yield resource('recipe-old-family',150,pass_family=abi.V7_INIT)
    yield 'missing-table-barrier',replace(model,frame=[op for i,op in enumerate(model.frame) if i!=1])
    yield 'duplicate-table-upload',replace(model,initialization=[*model.initialization,op('init.upload_resource',('resource_ref',10))])
    source = next(p for p in model.parameters if p.parameter_id==151)
    for name,index,value in (('recipe-owner',4,11),('recipe-ordinal',3,0)):
        data = bytearray(source.value); struct.pack_into('<I',data,4*index,value)
        yield name,replace(model,parameters=[replace(p,value=bytes(data)) if p.parameter_id==151 else p for p in model.parameters])
    yield 'deformed-entry-mismatch',replace(model,shaders=[replace(s,entry_point='RetainedV8StaticGroupCS')
        if s.shader_id==602 else s for s in model.shaders])
    table = next(p for p in model.parameters if p.parameter_id==10)
    words = struct.unpack('<'+'I'*(len(table.value)//4),table.value); first = words[23]
    for name,index,value in (('draw-material-ordinal',first+30,3),('draw-instance-count',first+14,1),
                              ('draw-legacy-state',first+20,0x103),('draw-future-state',first+20,0x186),
                              ('work-resource-alias',words[19]+2,100),('geometry-resource-alias',32+12+1,150)):
        data = bytearray(table.value); struct.pack_into('<I',data,4*index,value)
        yield name,replace(model,parameters=[replace(p,value=bytes(data)) if p.parameter_id==10 else p for p in model.parameters])
    for name,rid,index,value in (('root-table-register',80,1,0),('root-recipe-register',51,3,14)):
        root = next(r for r in model.root_signatures if r.root_signature_id==rid)
        bindings = tuple(replace(b,slot=value) if b.root_parameter==index else b for b in root.bindings)
        blob = wire.make_root_signature_blob(root.family,bindings,{'time':1},flags=int(rid==80))
        changed = replace(root,bindings=bindings,blob=blob)
        yield name,replace(model,root_signatures=[changed if r==root else r for r in model.root_signatures])


def relocated(model, shift):
    """Apply the declared typed relocation maps to one complete neutral bank."""
    import nwp_retained
    import nw06_retained_geometry_recipe as packets
    resources = {r.resource_id:r.resource_id if r.resource_id in (1,2) else r.resource_id+shift for r in model.resources}
    roots = {r.root_signature_id:r.root_signature_id+shift for r in model.root_signatures}
    shaders = {s.shader_id:s.shader_id+shift for s in model.shaders}
    parameters = []
    for p in model.parameters:
        if p.type == layout.TABLE_TYPE:
            ident, raw = nwp_retained.relocate(p.value,resources,roots,shaders)
            parameters.append(replace(p,parameter_id=ident,name=f'nw.buffer.init.{ident}',value=raw))
        elif p.type in packets.TYPES:
            ident = resources[p.parameter_id]
            parameters.append(replace(p,parameter_id=ident,name=f'nw.buffer.init.{ident}',value=packets.relocate(p.value,resources)))
        else: parameters.append(p)
    maps = {'resource_ref':resources,'root_signature_ref':roots,'shader_ref':shaders}
    def command(row):
        return replace(row,operands=tuple(replace(a,value=maps[a.type][a.value]) if a.type in maps else a for a in row.operands))
    return replace(model,resources=[replace(r,resource_id=resources[r.resource_id]) for r in model.resources],
        parameters=parameters,root_signatures=[replace(r,root_signature_id=roots[r.root_signature_id]) for r in model.root_signatures],
        shaders=[replace(s,shader_id=shaders[s.shader_id],root_signature_id=roots[s.root_signature_id]) for s in model.shaders],
        initialization=[command(row) for row in model.initialization],frame=[command(row) for row in model.frame])


def linked_return(first, second):
    """Ownership/planner A/B/A fixture; ordinary film tests own CFA1/audio.

    The eight empty suffix slots follow the established isolated reader test.
    They are never a production film, renderer or release qualification.
    """
    sibling = relocated(second,10000)
    suffix = [op('frame.global_clock')]*8
    frame = []
    for i,bank in enumerate((first,sibling,first)):
        frame.extend([op('frame.select_cue',('u32',10*i),('u32',10*(i+1)),('u32',100*i)),*bank.frame[:-1],*suffix])
    return with_capability(replace(first,
        resources=[*first.resources,*(r for r in sibling.resources if r.resource_id not in (1,2))],
        parameters=[*first.parameters,*(p for p in sibling.parameters if p.type == layout.TABLE_TYPE or p.type in reader.wire.TYPES)],
        root_signatures=[*first.root_signatures,*sibling.root_signatures],shaders=[*first.shaders,*sibling.shaders],
        initialization=[*first.initialization,*(row for row in sibling.initialization
            if not (row.opcode == 'init.create_resource' and row.operands[0].value in (1,2)))],frame=frame))

