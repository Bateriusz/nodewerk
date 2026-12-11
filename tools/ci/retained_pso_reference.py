"""Independent finite source-face geometry witness, and runtime readback checks."""
from __future__ import annotations
import math
import struct

def need(ok,message):
    if not ok:
        raise ValueError(message)

def f32(x):
    return struct.unpack("<f",struct.pack("<f",x))[0]

def vec(values):
    return tuple(f32(v) for v in values)

def transform(p,srt):
    from nw06_raster import rotation
    s,t=vec(srt[:3]),vec(srt[6:])
    r=tuple(vec(row) for row in rotation(srt[3:6]))
    q=vec(p[i]*s[i] for i in range(3))
    return vec(f32(f32(f32(q[0]*r[0][j])+f32(q[1]*r[1][j]))+f32(q[2]*r[2][j]))+t[j] for j in range(3))

def cross(a,b):
    return vec(f32(a[(i+1)%3]*b[(i+2)%3])-f32(a[(i+2)%3]*b[(i+1)%3]) for i in range(3))

def generate(scene):
    """Use admitted source faces, not emitted HLSL, packed tables or GPU bytes."""
    from dataclasses import replace
    import nw06_retained_mesh as mesh
    recipe=scene.assembly
    prototypes={p["id"]:mesh.primitive_faces(p) for p in recipe["prototypes"]}
    faces={}
    for instance,placement in enumerate(recipe["placements"]):
        for face in prototypes[placement["prototype"]]:
            cooked=replace(face,positions=tuple(map(vec,face.positions)),uv=tuple(map(vec,face.uv)))
            for step in placement["steps"]:
                cooked=mesh.apply_steps(cooked,(step,))
                cooked=replace(cooked,positions=tuple(map(vec,cooked.positions)),uv=tuple(map(vec,cooked.uv)))
            points=tuple(transform(p,recipe["transform"]) for p in cooked.positions)
            c=cross(vec(points[1][i]-points[0][i] for i in range(3)),
                    vec(points[2][i]-points[0][i] for i in range(3)))
            length=f32(f32(f32(c[0]*c[0])+f32(c[1]*c[1]))+f32(c[2]*c[2]))
            normal=vec(x/math.sqrt(length) for x in c) if length>1e-20 else (0.,0.,0.)
            # 2 = unambiguous zero branch, 1 = conditioning-limited normal.
            condition=2 if length<1e-21 else (1 if length<=1e-16 else 0)
            faces[(instance,face.source_face)]=(points,cooked.uv,normal,condition)
    out,mask=bytearray(),bytearray()
    for instance,face,corners in scene.triangles:
        points,uv,normal,condition=faces[instance,face]
        for c in corners:
            row=(*points[c],*normal,*uv[c][:2])
            need(all(map(math.isfinite,row)),"nonfinite CPU geometry")
            out.extend(struct.pack("<8f",*row));mask.append(condition)
    count=len(mask)
    out.extend(struct.pack("<"+"I"*count,*range(count)))
    return bytes(out),bytes(mask)

class InvalidWitness(ValueError):
    """The expected witness or observed extent cannot support comparison."""


class SemanticMismatch(ValueError):
    """A comparable actual result violates the independently checked reference."""


def compare(actual,expected,mask,*,neutral=False):
    """All vertices/indices; validate the reference before judging actual data."""
    count=len(mask)
    if count==0 or len(expected)!=count*36:
        raise InvalidWitness("invalid_expected_extent")
    if not set(mask)<={0,1,2} or (neutral and any(mask)):
        raise InvalidWitness("invalid_expected_mask")
    if expected[count*32:]!=struct.pack("<"+"I"*count,*range(count)):
        raise InvalidWitness("invalid_expected_topology")
    if any(not all(map(math.isfinite,row)) for row in struct.iter_unpack("<8f",expected[:count*32])):
        raise InvalidWitness("invalid_expected_nonfinite")
    if len(actual)!=len(expected):
        raise InvalidWitness("invalid_actual_extent")
    if actual[count*32:]!=expected[count*32:]:
        raise SemanticMismatch("topology_mismatch")
    max_error=[0.,0.,0.]
    for i,(a,b) in enumerate(zip(struct.iter_unpack("<8f",actual[:count*32]),
                                 struct.iter_unpack("<8f",expected[:count*32]),strict=True)):
        if not all(map(math.isfinite,a)):
            raise SemanticMismatch("nonfinite_geometry")
        for j in (0,1,2,6,7):
            error=abs(a[j]-b[j]);group=0 if j<3 else 2
            max_error[group]=max(max_error[group],error)
            if error>(2e-5 if neutral else 1e-4)+2e-5*abs(b[j]):
                raise SemanticMismatch("numeric_mismatch")
        nerr=max(abs(a[j]-b[j]) for j in (3,4,5))
        max_error[1]=max(max_error[1],nerr)
        if mask[i]==0:
            limit=1e-4 if neutral else 2e-3
            if nerr>limit or (neutral and abs(math.sqrt(sum(x*x for x in a[3:6]))-1)>1e-4):
                raise SemanticMismatch("numeric_mismatch")
        elif mask[i]==2:
            if max(map(abs,a[3:6]))>2e-3:
                raise SemanticMismatch("numeric_mismatch")
    return {"vertices":count,"near_degenerate":mask.count(1),"zero_normals":mask.count(2),
            "max_position_error":max_error[0],"max_normal_error":max_error[1],"max_uv_error":max_error[2]}


def check_words(actual,expected):
    if not expected or len(expected)%4:
        raise InvalidWitness("invalid_expected_extent")
    if len(actual)!=len(expected):
        raise InvalidWitness("invalid_actual_extent")
    if actual!=expected:
        raise SemanticMismatch("word_mismatch")
    return {"words":len(actual)//4}
