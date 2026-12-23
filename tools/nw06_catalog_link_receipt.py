"""Independent private CAT linked-source owner projection.

Read the linked records, not another source, exporter, or package parser.
The producer's byte totals and occurrence authority must agree with the
actual relocated root/shader/parameter records before a receipt is issued.
"""
from hashlib import sha256
import json

import nwp_package as nwp


def _require(ok, reason):
    if not ok:
        raise ValueError(f"CAT linked owner receipt: {reason}")


def _digest(source):
    digest=sha256()
    count=0
    for offset in range(0,len(source),4096):
        chunk=source[offset:offset+4096].encode("utf-8")
        count+=len(chunk)
        digest.update(chunk)
    return count,digest.hexdigest()


def _role_family(role):
    # The linker uses metadata already present on stock GeneratedShader;
    # neither user labels nor shader text elect a role's owner.
    return (role.specialization_id,role.entry_point,role.target,role.family,tuple(role.thread_group))


def _source_sequence(rows):
    digest=sha256()
    for fields,(count,body) in rows:
        digest.update(f"{fields[1:]!r} {count} {body}\n".encode("utf-8"))
    return digest.hexdigest()


def source_sequence(roles):
    # Exclude only the specialization prefix assigned by relocation; each
    # actual ordered role still binds entry point, target, family and bits.
    return _source_sequence((_role_family(s),_digest(s.hlsl)) for s in roles)


def _root_digest(root):
    fields=root.to_dict()
    del fields["root_signature_id"]
    return sha256(json.dumps(fields,sort_keys=True,separators=(",",":")).encode("utf-8")).hexdigest()


def expected_leaf_roots(leaf, root_base):
    """Read typed local role declarations, independently of INIT relocation."""
    local={r.root_signature_id:(root_base+i+1,_root_digest(r)) for i,r in enumerate(leaf.roots)}
    _require(len(local)==len(leaf.roots) and all(s.root_signature_id in local for s in leaf.shaders),
             "typed source declared unknown or aliased local root")
    return tuple(local[s.root_signature_id] for s in leaf.shaders)


def expected_shared_roots(root, roles):
    return ((root.root_signature_id,_root_digest(root)),)*len(roles)


_TYPED_REFS=frozenset(("root_signature_ref","shader_ref","resource_ref","parameter_ref"))


def _wire(ops, relocation=None):
    """Fingerprint every ordered opcode and typed operand slot/value, not just references."""
    digest=sha256()
    count=0
    for op in ops:
        refs=[]
        for i,arg in enumerate(op.operands):
            value=arg.value
            if relocation is not None and arg.type in _TYPED_REFS:
                mapping=relocation[arg.type]
                _require(arg.value in mapping,"typed source wiring has an unresolved local owner")
                value=mapping[arg.value]
            refs.append((i,arg.type,value))
        digest.update((json.dumps([op.opcode,refs],separators=(",",":"))+"\n").encode())
        count+=1
    return count,digest.hexdigest()


def expected_leaf_wiring(leaf, root_base, shader_base, resource_base):
    """Read the typed pre-relocation bank; only clock/output share other owners."""
    resources={leaf.clock_id:1,leaf.output_id:2}
    for record in leaf.resources:
        local=record.resource_id
        if local not in resources:
            resources[local]=resource_base
            resource_base+=1
    roots={r.root_signature_id:root_base+i+1 for i,r in enumerate(leaf.roots)}
    shaders={s.shader_id:shader_base+i+1 for i,s in enumerate(leaf.shaders)}
    params={leaf.parameters[0].parameter_id:1}
    params.update((p.parameter_id,resources[p.parameter_id]) for p in leaf.parameters[1:]
                  if p.parameter_id in resources and p.parameter_id not in (leaf.clock_id,leaf.output_id))
    relocation=dict(resource_ref=resources,root_signature_ref=roots,shader_ref=shaders,parameter_ref=params)
    initialization=(op for op in leaf.initialization if not (op.opcode=="init.create_resource"
                    and op.operands[0].value in (leaf.clock_id,leaf.output_id)))
    return dict(init=_wire(initialization,relocation),frame=_wire(leaf.frame_body,relocation),
                resource_owners=tuple(v for k,v in resources.items() if k not in (leaf.clock_id,leaf.output_id)))


def expected_shared_frame(frame):
    # The clip selector is derived independently from the authored window.
    _require(bool(frame) and frame[0].opcode=="frame.select_cue","missing authored shared-film select")
    return dict(init=None,frame=_wire(frame[1:]),resource_owners=())


def _instruction(op,*fields):
    return op,tuple((i,k,v) for i,(k,v) in enumerate(fields))


def _shared_init(sdf_occurrences,shared_pipeline_slots):
    # Independent allowed global ABI; raster bank-local creates and
    # references can appear only in the independently projected tail.
    resources=(1,2,*((7,) if sdf_occurrences else ()),8,
               *(16+ordinal for ordinal in sdf_occurrences))
    return (
        *(_instruction("init.create_resource",("resource_ref",rid)) for rid in resources),
        _instruction("init.create_root_signature",("root_signature_ref",1)),
        *(_instruction("init.upload_resource",("resource_ref",rid)) for rid in resources if rid not in (2,7)),
        *(_instruction("init.create_pipeline",("shader_ref",slot),("root_signature_ref",1))
          for slot in shared_pipeline_slots),
    )


def _overlay_wiring(total, extent):
    width,height=extent
    instruction=_instruction
    return (
        instruction("frame.global_clock"),
        instruction("frame.set_root_signature",("root_signature_ref",1)),
        instruction("frame.set_root_constants",("u32",0),("resource_ref",1),("u32",4)),
        instruction("frame.set_descriptor_table",("u32",1),("string","cbv_srv_uav"),("resource_ref",2)),
        instruction("frame.set_descriptor_table",("u32",2),("string","cbv_srv_uav"),("resource_ref",8)),
        instruction("frame.barrier",("u32",4),("resource_ref",2)),
        instruction("frame.dispatch",("u32",(width+7)//8),("u32",(height+7)//8),
                    ("u32",1),("shader_ref",total)),
        instruction("frame.present",("resource_ref",2)),
    )


def _projection(ops):
    return tuple((op.opcode,tuple((i,arg.type,arg.value) for i,arg in enumerate(op.operands))) for op in ops)


def verify(program, film, peers, receipt):
    resources,parameters,init,frames,roots,roles,_=program
    actual_sections=dict(RES=len(resources),PARM=len(parameters),INIT=len(init),FRAM=len(frames),
                         RSIG=len(roots),SHDR=len(roles))
    _require(receipt["section_counts"]==actual_sections and receipt["actual_roles"]==len(roles)
             and all(n<=nwp.MAX_RECORD_COUNT for n in actual_sections.values()),"linked section recensus differs")
    root_ids={r.root_signature_id:_root_digest(r) for r in roots}
    _require(len(root_ids)==len(roots),"duplicate linked root")
    pipelines={}
    for op in init:
        if op.opcode=="init.create_pipeline":
            refs=op.operands[:1]
            root=op.operands[1].value
        elif op.opcode=="init.create_graphics_pipeline_state":
            refs=op.operands[:2]
            root=op.operands[2].value
        else:
            continue
        for ref in refs:
            sid=ref.value
            _require(ref.type=="shader_ref" and sid not in pipelines and root in root_ids,
                     "unknown or multiply-owned linked shader pipeline")
            pipelines[sid]=root
    _require(set(pipelines)==set(range(1,1+len(roles))),"linked shader has no exact pipeline")

    slot=1
    total=0
    ranges={}
    groups=[]
    signatures={}
    wiring={}
    claimed_resources=set()
    raster_inits=[]
    sdf_occurrences=[]
    shared_pipeline_slots=[]
    for row in receipt["banks"]:
        actual=row["actual"]
        occurrences=row["occurrences"]
        size=actual["roles"]
        last=slot+size
        role_range=range(slot,last)
        _require(size>0 and last<=len(roles)+1,"empty or escaped linked bank range")
        expected=actual.get("pipeline_root_receipt")
        _require(type(expected) is tuple and len(expected)==size,"source bank has no typed root expectation")
        for i,(wanted,digest) in zip(role_range,expected,strict=True):
            actual_root=pipelines[i]
            _require(actual_root==wanted and root_ids[actual_root]==digest,
                     "linked pipeline differs from its source-owned root or ABI")
            signatures[i]=wanted
        batch=[(i,_role_family(roles[i-1]),_digest(roles[i-1].hlsl)) for i in role_range]
        bytes_=sum(c for _,_,(c,_) in batch)
        _require(bytes_==actual["source_bytes"] and
                 _source_sequence((fields,body) for _,fields,body in batch)==actual["source_sequence_sha256"],
                 "actual retained bank bytes or ordered role identity differ")
        total+=bytes_
        if occurrences:
            owner=occurrences[0]
            _require(sorted(set(occurrences))==occurrences and all(i in peers for i in occurrences)
                     and row["source_sha256"]==peers[owner].digest
                     and all(peers[i] is peers[owner] for i in occurrences),
                     "linked occurrence does not have exact captured source owner")
            prefix=f"cue_{owner:02d}."
            _require(all(fields[0].startswith(prefix) for _,fields,_ in batch)
                     and all(i not in ranges for i in occurrences),
                     "linked specialization does not own its declared occurrence")
            ranges.update((i,role_range) for i in occurrences)
            shape=actual.get("typed_wiring")
            _require(type(shape) is dict,"linked source bank missing exact typed wiring")
            owner_resources=shape["resource_owners"]
            _require(len(set(owner_resources))==len(owner_resources)
                     and not claimed_resources.intersection(owner_resources)
                     and not set(owner_resources).intersection((1,2,7,8)),
                     "linked typed source aliases another owned resource")
            claimed_resources.update(owner_resources)
            wiring.update((i,shape["frame"]) for i in occurrences)
            if shape["init"] is not None:
                raster_inits.append(shape["init"])
            else:
                _require(row["family"]=="legacy_sdf" and len(occurrences)==1,
                         "non-raster source is outside the shared SDF contract")
                sdf_occurrences.append(owner)
                shared_pipeline_slots.extend(role_range)
        else:
            shared_pipeline_slots.extend(role_range)
            _require(row["family"]=="master_compositor" and size==1 and last==len(roles)+1
                     and batch[0][1][:2]==("film-composition","FilmCompose"),
                     "invalid unscoped role outside the closed empty-atlas compositor")
        bank=sha256()
        root_trace=[]
        for i,fields,(count,body) in batch:
            root_id=signatures[i]
            root_trace.append((i,root_id))
            digest_line=f"{i} {fields!r} {count} {body} {root_id} {root_ids[root_id]}\n".encode("utf-8")
            bank.update(digest_line)
        groups.append(dict(owner=row["identity"],first_shader=slot,role_count=size,
                           first_occurrence=occurrences[0] if occurrences else None,
                           exact_source_bytes=bytes_,ordered_roles_sha256=bank.hexdigest(),
                           pipeline_root_bindings=root_trace,
                           typed_wiring=actual.get("typed_wiring")))
        slot=last
    _require(slot==len(roles)+1 and total==receipt["actual_source_bytes"]
             and set(ranges)==set(range(len(film.clips))),"incomplete linked source and occurrence roster")

    # The stock linker puts the exactly owned raster slices at the tail.
    init_cursor=len(init)-sum(count for count,_ in raster_inits)
    _require(init_cursor>=0,"linked raster INIT escapes its declared ownership")
    _require(_projection(init[:init_cursor])==_shared_init(sdf_occurrences,shared_pipeline_slots),
             "linked shared INIT changes canonical creation, upload or pipeline operands")
    for count,digest in raster_inits:
        _require(_wire(init[init_cursor:init_cursor+count])==(count,digest),
                 "linked INIT changes a pre-relocation typed owner reference")
        init_cursor+=count
    _require(init_cursor==len(init),"linked raster INIT ownership incomplete")
    cursor=0
    overlay=_overlay_wiring(len(roles),(film.width,film.height))
    for index,clip in enumerate(film.clips):
        selector=_instruction("frame.select_cue",("u32",clip.start),("u32",clip.end),("u32",clip.local_start))
        _require(_projection(frames[cursor:cursor+1])==(selector,),
                 "linked frame changed typed authored cut")
        count,digest=wiring[index]
        cursor+=1
        _require(_wire(frames[cursor:cursor+count])==(count,digest),
                 "linked FRAME changes a pre-relocation typed owner reference")
        cursor+=count
        _require(_projection(frames[cursor:cursor+len(overlay)])==overlay,
                 "linked compositor or shared clock/output/atlas reference differs")
        cursor+=len(overlay)
    _require(cursor==len(frames),"linked frame ownership incomplete")

    root=None
    for op in init:
        if op.opcode=="init.set_root_signature":
            root=op.operands[0].value
        if op.opcode=="init.dispatch":
            for value in (a.value for a in op.operands if a.type=="shader_ref"):
                _require(signatures.get(value)==root,"INIT dispatch uses a different source-owned root")
    ordinal=-1
    present=True
    used=False
    root_by_kind={}
    for op in frames:
        if op.opcode=="frame.select_cue":
            ordinal+=1
            _require(present and ordinal<len(film.clips),"linked frame has missing or extra cue")
            clip=film.clips[ordinal]
            _require(tuple(o.value for o in op.operands)==(clip.start,clip.end,clip.local_start),
                     "linked frame changed authored cut")
            present=False
            used=False
            root_by_kind.clear()
        _require(ordinal>=0,"linked frame runs before first source cue")
        if op.opcode in ("frame.set_root_signature","frame.set_graphics_root_signature"):
            root_by_kind[op.opcode=="frame.set_graphics_root_signature"]=op.operands[0].value
        for value in (a.value for a in op.operands if a.type=="shader_ref"):
            _require(not present and (value in ranges[ordinal] or value==len(roles)),
                     "linked frame references a different source owner")
            graphics=op.opcode=="frame.set_graphics_pipeline"
            _require(signatures[value]==root_by_kind.get(graphics),"frame shader uses a different source-owned root")
            used|=value in ranges[ordinal]
        if op.opcode=="frame.present":
            _require(not present and used,"linked cue has no privately owned work or repeats Present")
            present=True
    _require(present and ordinal==len(film.clips)-1,"linked final cue is incomplete")
    return dict(source_bytes=total,sections=actual_sections,ordered_banks=groups)
