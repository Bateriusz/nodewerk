"""Finite mathematical controls for native Bunt readbacks.

This is a non-rendering reference: it does not rasterize a scene, emulate a
historical driver or supply a source/native fidelity result. Texture equations
follow the pinned GenThree GlowRect/Fade64/MakeTexture arithmetic; glyph tests
use exact integer crossings, independent of the shader's float crossing code.
Only the selected GPU readbacks can establish native agreement with these
controls. No reference arrays are consumed by production lowering.
"""
from array import array
import math
import struct

import nw06_raster as raster
import nw06_raster_mesh as mesh


def binary32(value):return struct.unpack("<f",struct.pack("<f",value))[0]
def rgba(code):return tuple((code>>(8*i))&255 for i in range(4))
def packed(code):return sum(x<<(8*i) for i,x in enumerate(code))


def fade64(old,target,factor):
    """The signed pmulhw inputs stay positive in this closed color domain."""
    a=min(factor//2,32767);b=min(32768-factor//2,32767)
    return tuple(2*((x*b//65536)+(y*a//65536)) for x,y in zip(old,target,strict=True))


def glow_factor(layer,width,height,x,y):
    f=binary32
    displacement=[];radius2=[]
    for axis,coordinate in enumerate((x,y)):
        size=(width,height)[axis]
        center=f(layer["center"][axis]*size)
        radius=max(f(layer["radius"][axis]*size),2**-16)
        half=f(layer["half_size"][axis]*size)
        displacement.append(max(f(abs(f(coordinate-center))-half),0.))
        radius2.append(f(radius*radius))
    dx,dy=displacement
    support=f(1-f(f(f(dx*dx)/radius2[0])+f(f(dy*dy)/radius2[1])))
    if support<=0:return None
    exponent=f(.25/(layer["power"] or 2**-16))
    # pow's implementation is intentionally not called historical x87 parity.
    coverage=f(f(math.pow(min(support,1.),exponent))*f(layer["alpha"]*65536))
    return round(min(65536,max(0,coverage)))


def glyph_coverage(layer,x,y):
    # Exact pixel/outline bounding boxes avoid evaluating crossings for the
    # background of the large procedural image. No rasterization is assumed.
    relevant=[]
    for edges in layer["edges"]:
        points=[p for edge in edges for p in edge]
        if (x*65536<max(p[0] for p in points) and (x+1)*65536>min(p[0] for p in points)
                and y*65536<max(p[1] for p in points) and (y+1)*65536>min(p[1] for p in points)):
            relevant.append(edges)
    if not relevant:return 0
    count=0
    for sy in range(4):
        for sx in range(4):
            px=x*65536+(2*sx+1)*8192;py=y*65536+(2*sy+1)*8192
            hit=False
            for edges in relevant:
                inside=False
                for a,b in edges:
                    dy=b[1]-a[1]
                    if not dy or (a[1]>py)==(b[1]>py):continue
                    # The rational crossing comparison is exact in integers.
                    left=(px-a[0])*dy;right=(py-a[1])*(b[0]-a[0])
                    if (left<right if dy>0 else left>right):inside=not inside
                hit |= inside
            count+=hit
    return (count*255+8)//16


def texture_pixel(texture,x,y):
    old=tuple(c*128 for c in texture["base_rgba8"])
    for layer in texture["layers"]:
        if layer["type"]=="glow_rect":
            factor=glow_factor(layer,texture["width"],texture["height"],x,y)
            if factor is None:continue
        else:factor=glyph_coverage(layer,x,y)*257
        old=fade64(old,tuple(c*128 for c in layer["rgba8"]),factor)
    return tuple(c//128 for c in old)


def texture_levels(texture):
    width,height=texture["width"],texture["height"]
    values=array("I",(packed(texture_pixel(texture,x,y)) for y in range(height) for x in range(width)))
    levels=[(width,height,values)]
    while (width,height)!=(1,1):
        nw,nh=max(1,width//2),max(1,height//2);out=array("I")
        for y in range(nh):
            for x in range(nw):
                taps=[rgba(values[min(2*y+dy,height-1)*width+min(2*x+dx,width-1)]) for dy in (0,1) for dx in (0,1)]
                out.append(packed(tuple(sum((tap[c]//4) for tap in taps) for c in range(4))))
        width,height,values=nw,nh,out;levels.append((width,height,values))
    return tuple(levels)


def sample(levels,uv,lod):
    if not all(math.isfinite(x) and abs(x)<=4096 for x in uv):return (0.,0.,0.,1.)
    uv=tuple(x-math.floor(x) for x in uv);lod=min(len(levels)-1,max(0.,lod))
    def bilinear(level):
        w,h,codes=levels[level];p=(uv[0]*w-.5,uv[1]*h-.5);base=tuple(math.floor(x) for x in p)
        frac=tuple(p[i]-base[i] for i in range(2));color=[0.]*4
        for dy in (0,1):
            for dx in (0,1):
                weight=(frac[0] if dx else 1-frac[0])*(frac[1] if dy else 1-frac[1])
                tap=rgba(codes[((base[1]+dy)%h)*w+(base[0]+dx)%w])
                for k in range(4):color[k]+=tap[k]/255*weight
        return tuple(color)
    lo=int(lod);hi=min(lo+1,len(levels)-1);alpha=lod-lo
    return tuple(a*(1-alpha)+b*alpha for a,b in zip(bilinear(lo),bilinear(hi),strict=True))


def vertex_attributes(scene,tick):
    """Source-ordered ideal local geometry and packed authored transforms."""
    _,event=scene.source_time(tick)
    phase=event/65536
    normals,_,_=scene.levels[-1].normals();camera=scene.camera
    camrot=raster.rotation(camera["euler_radians"],False)
    rows=[]
    for local,normal in zip(scene.levels[-1].positions,normals,strict=True):
        world=local
        for stage in scene.stages:
            world=raster.transform_point(world,stage,phase)
            scale=list(stage["scale"])
            if "x_scale_track" in stage:
                a,b,x,y=stage["x_scale_track"];scale[0]+=x+(y-x)*min(1,max(0,(event-a)/(b-a)))
            rot=raster.rotation(stage["rotation_turns"])
            scaled=tuple(normal[k]/scale[k] for k in range(3))
            normal=tuple(sum(scaled[j]*rot[j][k] for j in range(3)) for k in range(3))
        normal=mesh.mul(normal,1/math.sqrt(mesh.dot(normal,normal)))
        view=tuple(mesh.dot(mesh.sub(world,camera["position"]),row) for row in camrot)
        view_normal=tuple(mesh.dot(normal,row) for row in camrot)
        light=mesh.sub(scene.light["position"],world);distance=math.sqrt(mesh.dot(light,light))
        lambert=max(0.,mesh.dot(normal,mesh.mul(light,1/distance))) if distance>=.0625 else 0.
        amplitude=scene.light["amplitude"] if .0625<=distance<=scene.light["range"] else 0.
        uv=[];colors=[]
        for pas in scene.passes:
            coordinate=view_normal if pas["coordinates"]=="camera_normal" else view
            uv.append(raster.transform_point(coordinate,{"scale":pas["uv_scale"],"rotation_turns":pas["uv_rotation"],"translation":pas["uv_translation"]},0)[:2])
            colors.append(tuple(min(1.,max(0.,pas["emissive"][k]+amplitude*(pas["ambient"][k]*scene.light["ambient"][k]+lambert*pas["diffuse"][k]*scene.light["diffuse"][k]))) for k in range(3)))
        near,far=camera["near"],camera["far"]
        clip=(view[0]*camera["projection_scale"][0],view[1]*camera["projection_scale"][1],view[2]*far/(far-near)-near*far/(far-near),view[2])
        rows.append(dict(local=local,world=world,normal=normal,view=view,clip=clip,uv=tuple(uv),color=tuple(colors)))
    return tuple(rows)
