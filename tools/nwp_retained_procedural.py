"""Portable bounded assembly6 packet. All geometry is reconstructible."""
import struct

import nw06_retained_procedural as procedural

TYPE = "retained_procedural_geometry_v1"
RESOURCE_NAME = "procedural_geometry_recipe"
SLOT = 14
MAGIC = 0x31475052
VERSION = 1
MAX_BYTES = 128 * 1024
HEADER = struct.Struct("<12I")
PART = struct.Struct("<8I")
STEP = struct.Struct("<14I")
STEPS = (*procedural.TRANSFORMS,*procedural.REPEATS,"cube_select","crease_angle")
COUNTS = dict(zip(STEPS,(9,9,9,9,9,11,11,6,1),strict=True))


def _words(values):
    return struct.unpack("<"+"I"*len(values),struct.pack("<"+"f"*len(values),*values))


def _floats(words):
    return struct.unpack("<"+"f"*len(words),struct.pack("<"+"I"*len(words),*words))


def _pack_step(step):
    values=_words(step.values)
    if step.op in procedural.REPEATS:
        values=(*values[:9],step.values[9],values[10])
    return STEP.pack(STEPS.index(step.op),step.mask,len(values),*values,*(0,)*(11-len(values)))


def payload(assembly,owner,ordinal):
    if type(owner) is not int or not 1<=owner<=0xffffffff or type(ordinal) is not int or not 0<=ordinal<=7:
        raise ValueError("assembly6 recipe owner or ordinal")
    records=[]
    for part in assembly.parts:
        controls=part.controls
        if part.kind=="closed_torus":
            controls=(*controls[:2],*_words(controls[2:]))
        records.append(PART.pack(procedural.PRIMITIVES.index(part.kind),len(part.steps),*controls,
                                 *(0,)*(5-len(controls)),0))
        records.extend(_pack_step(s) for s in part.steps)
    body=b"".join(records)
    return HEADER.pack(MAGIC,VERSION,owner,ordinal,assembly.material,assembly.source_pass,len(assembly.parts),
                       assembly.triangles,assembly.view_triangles,assembly.placements,
                       HEADER.size+len(body),0)+body


def _primitive(kind,words):
    if kind=="closed_torus":
        outer,inner,phase=_floats(words[2:])
        return dict(major=words[0],minor=words[1],outer=outer,inner=inner,phase=phase)
    count=1 if kind=="unit_box" else 2
    if any(words[count:]):
        raise ValueError("assembly6 reserved seed words")
    a,b=words[:2]
    if kind=="capped_cylinder":
        if b>1:
            raise ValueError("assembly6 cylinder origin word")
        return dict(segments=a,bottom_origin=bool(b))
    if kind=="capped_sphere":
        return dict(sectors=a,stacks=b)
    if kind=="unit_box":
        return dict(flags=a)
    if b>1:
        raise ValueError("assembly6 shell winding word")
    return dict(levels=a,orientation=("inward","outward")[b])


def _step(words):
    tag, mask, n, *values = words
    if tag>=len(STEPS) or n!=COUNTS[STEPS[tag]] or any(values[n:]):
        raise ValueError("assembly6 order/step width or unused words")
    op=STEPS[tag]
    if op in procedural.TRANSFORMS:
        return dict(op=op,mask=mask,srt=_floats(values[:9]))
    if mask:
        raise ValueError("assembly6 reserved selector")
    if op in procedural.REPEATS:
        result=dict(op=op,srt=_floats(values[:9]),count=values[9])
        if op=="repeat_normal_offset":
            result["offset"],=_floats(values[10:11])
        elif values[10]:
            raise ValueError("assembly6 non-offset repeat carries displacement")
        return result
    if op=="crease_angle":
        return dict(op=op,angle=_floats(values[:1])[0])
    return dict(op=op,center=_floats(values[:3]),extent=_floats(values[3:6]))


def decode(raw):
    if not HEADER.size<=len(raw)<=MAX_BYTES:
        raise ValueError("assembly6 bounded recipe bytes")
    magic,version,owner,ordinal,material,source_pass,n,stored,view,placements,total,zero=HEADER.unpack_from(raw)
    if ((magic,version)!=(MAGIC,VERSION) or not owner or ordinal>7 or not 1<=n<=procedural.MAX_PARTS
            or material>65535 or source_pass>65535 or total!=len(raw) or zero):
        raise ValueError("assembly6 recipe header")
    parts=[]
    at=HEADER.size
    for _ in range(n):
        if at+PART.size>len(raw):
            raise ValueError("assembly6 truncated primitive")
        index,count,*words,zero=PART.unpack_from(raw,at)
        at+=PART.size
        if index>=len(procedural.PRIMITIVES) or count>procedural.MAX_STEPS or zero or at+count*STEP.size>len(raw):
            raise ValueError("assembly6 primitive descriptor or span")
        kind=procedural.PRIMITIVES[index]
        steps=[_step(STEP.unpack_from(raw,at+i*STEP.size)) for i in range(count)]
        at+=count*STEP.size
        parts.append(dict(kind=kind,primitive=_primitive(kind,words),steps=steps))
    assembly=procedural.read(dict(version=6,material=material,source_pass=source_pass,parts=parts))
    if (at!=len(raw) or (assembly.triangles,assembly.view_triangles,assembly.placements)!=(stored,view,placements)
            or payload(assembly,owner,ordinal)!=raw):
        raise ValueError("assembly6 derived fields or canonical bytes")
    return owner,ordinal,assembly


def relocate(raw,resource_ids):
    owner,ordinal,assembly=decode(raw)
    return payload(assembly,resource_ids[owner],ordinal)
