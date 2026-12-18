"""Finite outward cube stencils for an assembly6 subdivision leaf.

The inward RSH1 byte format and its reader stay unchanged. This branch uses
the same generated stencil records with the outward corner order and the
typed source position operation after subdivision.
"""
import struct

import nw06_retained_procedural as procedural
import nw06_retained_shell_wire as shell

TYPE = "retained_outward_shell_v1"
RESOURCE_NAME = shell.RESOURCE_NAME
SLOT = shell.SLOT
MAGIC = 0x32485352
SRT = struct.Struct("<9f")
MAX_BYTES = shell.MAX_BYTES+SRT.size


def outward(assembly):
    candidates = [p for p in assembly.parts if p.kind == "subdivided_box"]
    if not candidates:
        return None
    if len(assembly.parts)!=1 or len(candidates)!=1:
        raise ValueError("outward shell must own its subdivision directory")
    part = candidates[0]
    levels, orientation = part.controls
    if (orientation!=1 or len(part.steps)!=1
            or part.steps[0].op!="position_srt" or part.steps[0].mask or assembly.source_pass):
        raise ValueError("outward shell requires its own outward stencils and one all-face SRT")
    return levels,part.steps[0].values


def payload(assembly,owner,ordinal):
    if type(ordinal) is not int or not 0<=ordinal<=7:
        raise ValueError("outward shell recipe ordinal")
    levels,values=outward(assembly)
    original=shell.payload(levels,assembly.material,(1,1),owner,0)
    header=list(struct.unpack_from("<16I",original))
    header[0],header[3]=MAGIC,ordinal
    header[14]=header[13]
    header[13]+=SRT.size//4
    return struct.pack("<16I",*header)+original[64:]+SRT.pack(*values)


def decode(raw):
    if not 64+SRT.size<=len(raw)<=MAX_BYTES or len(raw)%4:
        raise ValueError("outward shell byte capacity")
    header=struct.unpack_from("<16I",raw)
    if (header[0]!=MAGIC or header[1]!=1 or not header[2] or header[3]>7 or
            header[13]*4!=len(raw) or header[14]!=header[13]-SRT.size//4):
        raise ValueError("outward shell exact header")
    levels=header[4]
    controls=SRT.unpack_from(raw,4*header[14])
    assembly=procedural.read(dict(version=6,material=header[5],source_pass=0,parts=[
        dict(kind="subdivided_box",primitive=dict(levels=levels,orientation="outward"),
             steps=[dict(op="position_srt",srt=controls,mask=0)])]))
    if payload(assembly,header[2],header[3])!=raw:
        raise ValueError("outward shell noncanonical stencil directory")
    return header[2],header[3],assembly


def relocate(raw,resource_ids):
    owner,ordinal,assembly=decode(raw)
    return payload(assembly,resource_ids[owner],ordinal)
