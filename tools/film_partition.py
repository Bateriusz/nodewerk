"""Finite two-sided cut surfaces of a validated convex-cell partition.

The on-disk input is neutral plane/child data, not a triangle, program or
provider-specific object. The stored local cube is the true finite domain;
the film geometry library still only owns its conservative broad phase.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import math
import struct
from pathlib import Path

RECORD = struct.Struct("<4f2i")
TABLE_HEADER = struct.Struct("<3I3d")
TABLE_MAGIC = 0x31545250  # PRT1
MAX_TABLE_BYTES = 8 * 1024 * 1024  # NWP blob limit
MAX_STACK = 128
TRAVERSAL_WORK = 40
TILE_WORK = 72
# All native locals are a simple finite stack; use the validated depth,
# never a caller-provided capacity, for the actual HLSL arrays.
TEMPLATE = Path(__file__).resolve().parents[1] / "shaders/nw13/film_partition.hlsl"


@dataclass(frozen=True)
class Partition:
    half: tuple[float, float, float]
    replicas: tuple[int, int, int]
    planes: tuple[tuple, ...]
    stack: int

    @property
    def replica_count(self):
        return math.prod(self.replicas)

    @property
    def table_bytes(self):
        return TABLE_HEADER.size + RECORD.size * len(self.planes)

    @property
    def cluster_half(self):
        return tuple(v * n for v, n in zip(self.half,self.replicas,strict=True))

    def tile(self, index):
        x,y,z=self.replicas
        indices=((index//y)%x,index%y,index//(x*y))
        return tuple((2*i+1-n)*h for i,n,h in zip(indices,self.replicas,self.half,strict=True))


def _normal_ok(normal):
    square=sum(v*v for v in normal)
    return math.isfinite(square) and abs(square-1.)<=4e-6


def parse(raw,byte_budget):
    if not isinstance(raw,dict) or set(raw)!={"half","replicas","plane_count","planes_le"}:
        raise ValueError("analytic partition requires half, replicas, plane_count and planes_le")
    half=raw["half"]
    if (not isinstance(half,list) or len(half)!=3
            or any(type(v) not in (float,int) or not 1e-6<=v<=1e6 for v in half)):
        raise ValueError("analytic partition local finite cube extents are invalid")
    replicas=raw["replicas"]
    if (not isinstance(replicas,list) or len(replicas)!=3 or
            any(type(n) is not int or not 1<=n<=0xfffffffe for n in replicas)
            or not math.prod(replicas)<=0xfffffffe):
        raise ValueError("analytic partition replica count is invalid")
    n=raw["plane_count"]
    if type(n) is not int or n<=0:
        raise ValueError("analytic partition requires a positive exact record count")
    if TABLE_HEADER.size+n*RECORD.size>min(byte_budget,MAX_TABLE_BYTES):
        raise ValueError("analytic partition exceeds the immutable scene budget")
    b=raw["planes_le"]
    if not isinstance(b,str) or len(b)!=4*((n*RECORD.size+2)//3):
        raise ValueError("analytic partition plane stream size does not match the record count")
    try:
        packed=base64.b64decode(b,validate=True)
    except ValueError as exc:
        raise ValueError("analytic partition plane stream is not well-formed base64") from exc
    if len(packed)!=n*RECORD.size:
        raise ValueError("analytic partition plane stream size does not match the record count")
    planes=tuple(RECORD.iter_unpack(packed))
    stack=_tree_depth(planes,n,half)
    return Partition(tuple(half),tuple(replicas),planes,stack)


def _tree_depth(planes,count,half):
    depth=bytearray(count)
    depth[0]=1
    stack=1
    for i,(*normal,offset,negative,positive) in enumerate(planes):
        here=depth[i]
        if not here:
            raise ValueError("analytic partition plane tree has unreachable records")
        stack=max(stack,here)
        if (not _normal_ok(normal) or not math.isfinite(offset)
                or abs(offset)>sum(abs(v)*h for v,h in zip(normal,half,strict=True))+1e-5):
            raise ValueError("analytic partition requires finite normalized cuts in its local cube")
        for child in (negative,positive):
            if child==-1:
                continue
            if not i<child<count or depth[child]:
                raise ValueError("analytic partition requires a forward single-parent tree")
            if here>=MAX_STACK:
                raise ValueError("analytic partition exceeds bounded shader traversal depth")
            depth[child]=here+1
    return stack


def pack_table(part):
    return (TABLE_HEADER.pack(TABLE_MAGIC,len(part.planes),part.stack,*part.half)
            +b"".join(RECORD.pack(*plane) for plane in part.planes))


def valid_table(data,start):
    size=len(data)-start
    if not TABLE_HEADER.size<=size<=MAX_TABLE_BYTES:
        return False
    marker,count,declared,*half=TABLE_HEADER.unpack_from(data,start)
    if (marker!=TABLE_MAGIC or not 1<=declared<=min(count,MAX_STACK)
            or size!=TABLE_HEADER.size+count*RECORD.size
            or any(not 1e-6<=extent<=1e6 for extent in half)):
        return False
    try:
        records=RECORD.iter_unpack(memoryview(data)[start+TABLE_HEADER.size:])
        return _tree_depth(records,count,half)==declared
    except ValueError:
        return False


def _dot(a,b):
    return sum(x*y for x,y in zip(a,b))


def _reflect_x(vector):
    return -vector[0],vector[1],vector[2]


def intersect(part,local_origin,local_ray,origin,ray,begin,end,covered,*,reflect_x=False,model_coordinates=False):
    """Return the nearest covered true surface, never the outer proxy hit."""
    if reflect_x:
        # Keep the original source plane, child and replica order. Flipping
        # only plane normals would exchange replica tie priority on a seam.
        answer=intersect(part,_reflect_x(local_origin),_reflect_x(local_ray),
                         origin,ray,begin,end,
                         (lambda p,l,n: covered(p,_reflect_x(l),_reflect_x(n))) if model_coordinates else covered,
                         model_coordinates=model_coordinates)
        if answer is None:
            return None
        t,local,normal=answer
        return t,_reflect_x(local),_reflect_x(normal)
    if not (math.isfinite(begin) and math.isfinite(end) and begin<end):
        return None
    best=None
    for replica in range(part.replica_count):
        o=tuple(v-offset for v,offset in zip(local_origin,part.tile(replica),strict=True))
        d=local_ray
        enter,leave,k0,sign=-math.inf,math.inf,-1,0.
        for k,(x,v,h) in enumerate(zip(o,d,part.half,strict=True)):
            if v==0:
                if abs(x)>h:
                    enter=math.inf
                    break
                continue
            a,b=(-h-x)/v,(h-x)/v
            first,last=min(a,b),max(a,b)
            if first>enter:
                enter,k0,sign=first,k,math.copysign(1.,-v)
            leave=min(leave,last)
        a,b=max(enter,begin),min(leave,end)
        if a>b or (best and a>best[0][0]):
            continue

        def consider(t,event,normal):
            nonlocal best
            key=t,replica,event
            if not (begin<=t<end) or (best and key>=best[0]):
                return
            point=tuple(o+t*v for o,v in zip(origin,ray,strict=True))
            # The texture uses whole-object model coordinates, not
            # replica-relative slice coordinates. The reflection wrapper
            # restores both the position and the face/cut normal.
            local=tuple(o+t*v for o,v in zip(local_origin,local_ray,strict=True))
            if (covered(point,local,normal) if model_coordinates else covered(point)):
                best=(key,local,normal)

        if enter>=begin and k0>=0:
            # One-sided physical exterior: looking out from INSIDE this
            # copy cannot hit its outgoing backface.
            consider(enter,0,tuple(sign if k==k0 else 0. for k in range(3)))
        todo=[(0,a,b)]
        while todo:
            index,lo,hi=todo.pop()
            if index<0 or lo>hi or (best and lo>best[0][0]):
                continue
            x,y,z,offset,negative,positive=part.planes[index]
            normal=(x,y,z)
            rate=_dot(normal,d); value=_dot(normal,o)+offset
            if rate==0:
                # A line on the separating plane has no directed crossing.
                # It may see faces along either adjoining cell's closed edge.
                if value>=0 and positive>=0:
                    todo.append((positive,lo,hi))
                if value<=0 and negative>=0:
                    todo.append((negative,lo,hi))
                continue
            t=-value/rate
            near,far=(negative,positive) if rate>0 else (positive,negative)
            if t>hi:
                todo.append((near,lo,hi))
            elif t<lo:
                todo.append((far,lo,hi))
            else:
                consider(t,1+index,tuple(v if rate<0 else -v for v in normal))
                # Carry both closed halves with deterministic equality.
                todo.append((far,t,hi))
                todo.append((near,lo,t))
    if best:
        key,local,normal=best
        return key[0],local,normal


def emit(part,literal,*,reflect_x=False):
    shader=TEMPLATE.read_text(encoding="utf-8")
    if reflect_x:
        for old,new in (("float3 o=localOrigin-", "float3 o=float3(-localOrigin.x,localOrigin.yz)-"),
                        ("float3 d=localRay;", "float3 d=float3(-localRay.x,localRay.yz);"),
                        ("    hit.normal=normalize", "    normal.x=-normal.x;\n    hit.normal=normalize")):
            if shader.count(old)!=1:
                raise ValueError("partition reflection anchor changed")
            shader=shader.replace(old,new)
    count=len(part.planes)
    x,y,z=part.replicas
    return (f"#define PARTITION_COUNT {count}u\n#define PARTITION_STACK {part.stack+1}\n"
            f"#define PARTITION_TILES {part.replica_count}u\n"
            f"static const uint3 partitionRepeats=uint3({x},{y},{z});\n"
            f"static const float3 partitionHalf={literal(part.half)};\n"
            +shader)
