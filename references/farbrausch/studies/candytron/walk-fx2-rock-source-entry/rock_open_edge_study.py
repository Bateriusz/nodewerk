"""Private editable one-pose Rock open edges + closed body, not an engine ABI.

Original GenThree thick-line elevation math is adapted in `source_quads` from
`genthree/genmaterial.cpp` (BSD; copyright and link in README). This module
only produces data to inspect; ordinary Nodewerk graph entry points never
load it. It does not create shader/state records or native packages.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
from math import isfinite

import numpy as np
import nw06_indexed_cage4 as cage4
from nw06_indexed_cage import Q, _object, _nonfinite
from nw06_raster import rotation

FRAME_TICK=2269040
LANES=(588,586,2344)
EDGES=1172
MAX_SOURCE_PEER=128*1024  # detached 54KiB one-pose authoring envelope, not a package ceiling
MAX_STUDY_CONSTRUCTION=8*1024*1024  # measured 5MiB private envelope, not product default


def need(ok,msg):
    if not ok: raise ValueError(f'rock one-pose authoring: {msg}')


def exact(record, fields, label):
    need(type(record) is dict and set(record)==set(fields), 'unexpected '+label+' fields')


def vector(raw, lo, hi, label):
    need(type(raw) is list and len(raw)==3 and all(type(x) is int and lo<=x<=hi for x in raw),
         'invalid signed-Q16 '+label)
    return np.array(raw,dtype=float)/65536


def matrix(stages):
    need(type(stages) is list and len(stages)==3,'original three-stage SRT closure')
    result=np.eye(4)
    for i,stage in enumerate(stages):
        exact(stage,('scale_q16','rotation_q16','translation_q16'),'affine')
        s=vector(stage['scale_q16'],8192,64*65536,'scale')
        r=vector(stage['rotation_q16'],-16*65536,16*65536,'rotation')
        t=vector(stage['translation_q16'],-64*65536,64*65536,'translation')
        m=np.eye(4)
        m[:3,:3]=np.array(rotation(r))*s[:,None]
        m[3,:3]=t
        result=result@m
    return result


@dataclass(frozen=True)
class Stream:
    owner: str
    vertices: bytes
    indices: bytes


@dataclass(frozen=True)
class Pose:
    source_tick: int
    common: tuple
    camera: tuple
    edge: Stream
    body: Stream
    edge_order_sha256: str
    min_axis: float


def source_quads(shape, m, camera, size, aspect):
    topo=shape.topology; order=shape.source_order
    need(shape.passes==0 and len(shape.positions)==LANES[0] and len(topo.faces)==LANES[1] and
         len(topo.corners)==LANES[2] and all(len(f)==4 for f in topo.faces),
         'expected exact original fixed-sample topology, not a broader engine cap')
    oriented=[r[i:]+r[:i] for r,i in zip(topo.faces,order.anchors,strict=True)]
    native_order=[c for f in oriented for c in f]
    local=np.array(shape.positions,dtype=float)/Q
    where={}
    for c,r in enumerate(order.halfedges):
        pid=topo.corners[c][0]
        if r>order.halfedges[where.get(pid,c)]:where[pid]=c
        else:where.setdefault(pid,c)
    n=np.zeros_like(local)
    for pid,v in enumerate(local):
        base=where[pid]; c=base; axes=[]
        while True:
            axes.append(local[topo.corners[topo.twin[c]][0]]-v)
            c=topo.twin[topo.previous[c]]
            need(len(axes)<=64,'invalid source fan for first sample')
            if c==base:break
        for x,y in zip(axes,axes[1:]+axes[:1],strict=True):
            d=np.linalg.norm(x)*np.linalg.norm(y)
            if d>1e-20:n[pid]+=np.cross(x,y)/d
        d=np.linalg.norm(n[pid]);need(isfinite(d) and d>1e-20,'source final normal vanishes');n[pid]/=d
    eye,angles,_=camera
    camera_basis=np.array(rotation(angles,turns=False))
    mv=m[:3,:3]@camera_basis.T
    view=local@mv+(m[3,:3]-eye)@camera_basis.T
    t=mv.T
    s0=size*aspect;s1=size/aspect
    quads=np.empty((EDGES*4,8),dtype='<f4')
    seq=np.empty(EDGES,dtype='<u2')
    index=np.empty((EDGES,6),dtype='<u4')
    taken=set();minimum=float('inf')
    for c in native_order:
        h=order.halfedges[c];eid=h//2
        if eid in taken:continue
        idx=len(taken);taken.add(eid);need(idx<EDGES,'unexpected extra native edge')
        va=topo.corners[c][0];vb=topo.corners[topo.twin[c]][0]
        p0,p1=local[va],local[vb];v0,v1=view[va],view[vb]
        # Deny a crossing/near-axis study sample; do not silently clamp or
        # drop the edge. A general all-tick clipper is a separate architecture.
        need(min(v0[2],v1[2])>.125,'actual pose enters unadmitted divide/near domain')
        direction=v0[:2]/v0[2]-v1[:2]/v1[2];length=np.linalg.norm(direction)
        need(isfinite(length) and length>1e-15,'projected direction degeneracy')
        minimum=min(minimum,float(length));dx,dy=direction/length
        vy=(-dx*s1)*t[0]+(-dy*s1)*t[1];vx=(-dy*s0)*t[0]+(dx*s0)*t[1]
        v0n=n[va];v1n=n[vb];k=4*idx
        quads[k:k+4]=[(*tuple(p0-vx-vy),*v0n,0,0),(*tuple(p1-vx+vy),*v1n,1,0),
                       (*tuple(p1+vx+vy),*v1n,1,1),(*tuple(p0+vx-vy),*v0n,0,1)]
        index[idx]=(k,k+1,k+2,k,k+2,k+3);seq[idx]=h
    need(taken==set(range(EDGES)) and np.all(np.isfinite(quads)), 'complete original finite open edge stream')
    return quads.tobytes(),index.tobytes(),sha256(seq.tobytes()).hexdigest(),minimum


def admit(raw, *, construction_limit):
    need(type(raw) is bytes and 0<len(raw)<=MAX_SOURCE_PEER,'bounded immutable source-only authoring bytes')
    need(type(construction_limit) is int and 0<construction_limit<=MAX_STUDY_CONSTRUCTION,
         'private host construction reservation required')
    try: record=json.loads(raw,object_pairs_hook=_object,parse_constant=_nonfinite)
    except (ValueError,RecursionError) as error: raise ValueError('rock one-pose authoring: malformed unique JSON') from error
    exact(record,('format','sample','cage4','camera','common','edge'),'study')
    need(record['format']=='nodewerk.private.rock-two-streams.v1' and type(record['sample']) is int and
         record['sample']==FRAME_TICK,'only the explicitly retained source pose')
    exact(record['edge'],('size_q16','aspect_q16'),'thicklines')
    size,aspect=(record['edge'][k] for k in ('size_q16','aspect_q16'))
    need(type(size) is int and 0<size<=65536 and type(aspect) is int and 65536//8<=aspect<=8*65536,
         'nonfinite/unbounded editable thick-line widths')
    c=record['camera'];exact(c,('eye_q16','euler_q16','zoom_q16'),'camera')
    eye=vector(c['eye_q16'],-64*65536,64*65536,'eye');angles=vector(c['euler_q16'],-32*65536,32*65536,'camera Euler')
    zoom=c['zoom_q16'];need(type(zoom) is int and 16384<=zoom<=8*65536,'camera zoom'); camera=eye,angles,zoom/65536
    world=matrix(record['common']); staged=record['cage4']
    hdr,parts,expected=cage4._preflight(staged,len(raw))
    need((hdr.positions,hdr.faces,hdr.corners)==LANES and hdr.mode==0,'source capsule no longer owns exact single-pose Rock')
    charge=cage4._charge(hdr,parts,len(raw)).total
    # One real CPU carrier at a time; this covers native-order open geometry
    # (including copies and topology helpers) in addition to the cage reader.
    edge_charge=EDGES*(4*(32+24)+6*4+32)+LANES[0]*256+LANES[2]*64
    need(charge+edge_charge<=construction_limit,'insufficient combined edge + cage reservation before decode')
    shape=cage4._shape(hdr,cage4._read_wire(hdr,parts,expected))
    body=cage4._bake(hdr,shape)
    v,i,order,minimum=source_quads(shape,world,camera,size/65536,aspect/65536)
    return Pose(record['sample'],tuple(map(tuple,world)),(tuple(eye),tuple(angles),zoom/65536),
                Stream('rock-MPP_THICKLINES-0',v,i),Stream('rock-MPP_DYNAMIC-1',body.vertex_bytes,body.index_bytes),
                order,minimum)
