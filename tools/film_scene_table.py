"""Immutable film scene SRV, generated offline from the typed scene.

Byte offsets, not GPU pointers. Opposite a shader permutation per instance,
only distinct procedural *field definitions* remain code. All instances,
materials, swept BVH leaves and interpolation samples are plain records.
"""
from __future__ import annotations

import math
import struct


NONE = 0xffffffff
OBJECT = struct.Struct("<3I9f7I16f")
FIELD = struct.Struct("<7f")
MATERIAL = struct.Struct("<9f")
BRANCH = struct.Struct("<3fI3fI")
KEY = struct.Struct("<I3fI")
HEADER = struct.Struct("<12I")
RESOURCE_ID = 6
PARAMETER = "nw.buffer.init.6"


def flatten(tree):
    """Preorder skip links: a miss jumps past the entire subtree."""
    rows = []
    def visit(node):
        lo, hi, children = node
        index = len(rows)
        rows.append(None)
        leaf = children if isinstance(children, int) else NONE
        if leaf == NONE:
            for child in children:
                visit(child)
        rows[index] = (*lo, len(rows), *hi, leaf)
    visit(tree)
    return rows


def pack(scene, recipes, bounds, geometry_ids, tree, epsilon):
    import nw13_geometry as geometry
    objects = list(scene.objects.values())
    object_ids = {obj.id: i for i, obj in enumerate(objects)}
    material_ids = {name: i for i, name in enumerate(scene.materials)}
    from nw13_render import invert_matrix
    import nw13_scene
    # Contract runs of non-animated ancestors into one inverse. Thousands of
    # static instances never rebuild sin/cos or walk their entire hierarchy
    # in the pixel path. Logical parent IDs are retained independently.
    cached={}
    for obj in objects:
        stack=[]
        cur=obj
        while cur is not None and cur.id not in cached:
            stack.append(cur); cur=scene.objects.get(cur.parent)
        for cur in reversed(stack):
            jump=object_ids.get(cur.parent,NONE)
            local=invert_matrix(cur.local_matrix(0))
            if not cur.tracks and cur.parent and not scene.objects[cur.parent].tracks:
                jump,prior=cached[cur.parent]
                local=nw13_scene.multiply_matrix(local,prior)
            cached[cur.id]=jump,local
    curves = bytearray()
    indexed = {}
    rows = bytearray()
    for obj in objects:
        spans = []
        for channel in ("position","rotation","scale"):
            track = obj.tracks.get(f"transform.{channel}")
            if not track:
                spans.extend((0,0))
                continue
            if track.keys not in indexed:
                indexed[track.keys] = len(curves)//KEY.size
                for key in track.keys:
                    curves.extend(KEY.pack(key.tick,*key.value,("linear","step","smoothstep").index(key.interpolation)))
            spans.extend((indexed[track.keys],len(track.keys)))
        rows.extend(OBJECT.pack(object_ids.get(obj.parent,NONE),geometry_ids[obj.geometry],material_ids[obj.material],
                                *obj.position,*obj.rotation,*obj.scale,*spans,cached[obj.id][0],
                                *(v for row in cached[obj.id][1] for v in row)))
    fields = bytearray()
    for name in geometry_ids:
        bound = bounds[name].expanded(4*epsilon)
        lip = geometry.field_lipschitz(recipes[name],bound)
        fields.extend(FIELD.pack(*bound.minimum,*bound.maximum,0.95/lip))
    materials = b"".join(MATERIAL.pack(*m.base_color[:3],*m.emission,m.roughness,m.metallic,m.specular)
                         for m in scene.materials.values())
    branches = b"".join(BRANCH.pack(*row) for row in flatten(tree))
    tables = (rows, fields, materials, branches, curves)
    offsets = []
    offset = HEADER.size
    for table in tables:
        offsets.append(offset)
        offset += len(table)
    if offset > 0xffffffff:
        raise ValueError(f"film scene table requires {offset} bytes; addressable 4294967295. Split the scene.")
    return HEADER.pack(0x3153464e,1,len(objects),len(fields)//FIELD.size,len(material_ids),
                       len(branches)//BRANCH.size,len(curves)//KEY.size,*offsets)+b"".join(tables)


def validate(data):
    """Independent wire checks before a scene table is uploaded to the GPU."""
    if len(data)<HEADER.size:
        return False
    magic,ver,n,g,m,b,k,*starts=HEADER.unpack_from(data)
    if (magic,ver)!=(0x3153464e,1) or not n or not g or not m or b!=2*n-1:
        return False
    sizes=(OBJECT.size*n,FIELD.size*g,MATERIAL.size*m,BRANCH.size*b,KEY.size*k)
    at=HEADER.size
    for start,size in zip(starts,sizes,strict=True):
        if start!=at: return False
        at+=size
    if at!=len(data): return False
    parents=[]
    for i in range(n):
        parent,field,material,*rest=OBJECT.unpack_from(data,starts[0]+i*OBJECT.size)
        if (parent!=NONE and parent>=n) or field>=g or material>=m or not all(math.isfinite(v) for v in rest[:9]): return False
        parents.append(parent)
        if (rest[15]!=NONE and rest[15]>=n) or not all(math.isfinite(v) for v in rest[16:]):return False
        for start,count in zip(rest[9:15:2],rest[10:15:2],strict=True):
            if start+count>k: return False
    done=set()
    for i in range(n):
        path=set()
        while i!=NONE and i not in done:
            if i in path:return False
            path.add(i);i=parents[i]
        done.update(path)
    for i in range(b):
        *_,end, x,y,z,leaf=BRANCH.unpack_from(data,starts[3]+i*BRANCH.size)
        if end<=i or end>b or (leaf!=NONE and (leaf>=n or end!=i+1)):return False
    return True
