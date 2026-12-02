"""Indexed, two-sided tessellated sheet stacks with animated displacement."""
from __future__ import annotations

import base64
import math
import struct
from functools import lru_cache


class ScalarMap:
    """Immutable wrapped bilinear scalar texture. Rows start at v=0."""
    def __init__(self, raw):
        if not isinstance(raw,dict) or set(raw)!={"size","format","data"}:
            raise ValueError("invalid scalar map")
        width,height=raw["size"]
        if any(type(n) is not int or n<1 or n>16384 for n in (width,height)):
            raise ValueError("invalid scalar map dimensions")
        formats={"u8":(1,255),"u15le":(2,32767)}
        if raw["format"] not in formats:
            raise ValueError("invalid scalar map format")
        self.stride,self.maximum=formats[raw["format"]]
        self.width,self.height=width,height
        size=width*height*self.stride
        if not isinstance(raw["data"],str) or len(raw["data"])!=4*((size+2)//3):
            raise ValueError("invalid scalar map payload size")
        self.data=base64.b64decode(raw["data"],validate=True)
        if len(self.data)!=size or (self.stride==2 and any(b>=128 for b in self.data[1::2])):
            raise ValueError("invalid scalar map payload")

    def texel(self,x,y):
        i=((y%self.height)*self.width+x%self.width)*self.stride
        value=self.data[i]
        if self.stride==2:
            value+=256*self.data[i+1]
        return value/self.maximum

    def sample(self,u,v):
        x,y=u*self.width-.5,v*self.height-.5
        i,j=math.floor(x),math.floor(y)
        a,b=x-i,y-j
        return ((1-b)*((1-a)*self.texel(i,j)+a*self.texel(i+1,j))+
                b*((1-a)*self.texel(i,j+1)+a*self.texel(i+1,j+1)))

    def shader(self,name):
        padded=self.data+bytes((-len(self.data))%4)
        words=[str(w[0])+"u" for w in struct.iter_unpack("<I",padded)]
        rows=",\n".join(",".join(words[i:i+16]) for i in range(0,len(words),16))
        lanes=4//self.stride
        return f"""
static const uint {name}Words[{len(words)}] = {{
{rows}
}};
float {name}Texel(uint2 p) {{
    uint i=(p.y%{self.height}u)*{self.width}u+(p.x%{self.width}u);
    return float(({name}Words[i/{lanes}u] >> ((i%{lanes}u)*{8*self.stride}u)) & {self.maximum}u)/{self.maximum}.0;
}}
float {name}Sample(float2 uv) {{
    float2 p=frac(uv)*float2({self.width},{self.height})-0.5;
    uint2 at=(uint2)((int2)floor(p)+int2({self.width},{self.height}));
    float2 w=frac(p);
    return lerp(lerp({name}Texel(at),{name}Texel(at+uint2(1,0)),w.x),
                lerp({name}Texel(at+uint2(0,1)),{name}Texel(at+1),w.x),w.y);
}}
"""


def canonical(p,axis):
    # Local coordinates in the authored, right-handed XZ sheet.
    if axis==1: return -p[0],p[1],p[2]
    if axis==2: return -p[0],p[2],-p[1]
    return p[1],p[0],p[2]


@lru_cache(maxsize=131072)
def vertex_height(texture,cells,i,j,time,uv_scale,y_turns,z_turns,gain,falling=False,uv_offset=0.,direct_gain=False):
    u,v=i/cells,1-j/cells
    ry,rz=time*y_turns*math.tau,time*z_turns*math.tau
    rx=math.cos(ry)*u
    red=texture.sample(uv_offset+uv_scale*(math.cos(rz)*rx-math.sin(rz)*v),
                       uv_scale*(math.sin(rz)*rx+math.cos(rz)*v))
    if direct_gain:return (red-.5)*gain
    return (red-.5)*gain*(1-time*time) if falling else (red-.5)*gain*time*time


def intersect(cfg,spec,tick,origin,ray,world,world_ray,begin,end,coverage):
    deform=cfg["deformation"]
    axis=spec["axis"]
    ox,oy,oz=canonical(origin,axis)
    dx,dy,dz=canonical(ray,axis)
    size=deform["size"]
    cells=deform["cells"]
    scale=cells/size
    start,stop=begin,end
    for o,d in ((ox,dx),(oz,dz)):
        if not d:
            if abs(o)>size/2:return None
            continue
        a,b=(-size/2-o)/d,(size/2-o)/d
        start,stop=max(start,min(a,b)),min(stop,max(a,b))
    if start>stop:return None
    t0,t1=deform["time_range"]
    time=t0+(t1-t0)*min(1,max(0,tick/cfg["duration"]))
    gain=deform["gain"];offset=0.;direct=bool(deform.get("gain_curve"))
    if direct:
        from film_slice_controls import value
        gain=value(deform["gain_curve"],tick/cfg["duration"]);offset=time*deform["uv_drift"]
    best=None
    for sign in (1,-1):
        gx,gz=ox*sign*scale+cells/2,oz*scale+cells/2
        vx,vz=dx*sign*scale,dz*scale
        i=max(0,min(cells-1,math.floor(gx+start*vx)))
        j=max(0,min(cells-1,math.floor(gz+start*vz)))
        entry=start
        while 0<=i<cells and 0<=j<cells and entry<=stop:
            tx=((i+(vx>0))-gx)/vx if vx else math.inf
            tz=((j+(vz>0))-gz)/vz if vz else math.inf
            leave=min(stop,tx,tz)
            def h(x,z):
                return sign*vertex_height(deform["map"],cells,x,z,time,deform["uv_scale"],
                                          *deform["rotation_turns"],gain,deform["falling"],offset,direct)
            h00,h10,h01,h11=h(i,j),h(i+1,j),h(i,j+1),h(i+1,j+1)
            for upper,(sx,sz) in enumerate(((h10-h00,h11-h10),(h11-h01,h01-h00))):
                slope=dy-sx*vx-sz*vz
                if sign*slope>=0:continue
                intercept=oy-h00-sx*(gx-i)-sz*(gz-j)
                spacing=spec["spacing"]
                center=(spec["count"]-1)/2
                a=(intercept+slope*entry)/spacing+center
                b=(intercept+slope*leave)/spacing+center
                for layer in range(max(0,math.ceil(min(a,b))-1),min(spec["count"]-1,math.floor(max(a,b))+1)+1):
                    t=((layer-center)*spacing-intercept)/slope
                    if t<entry or t>leave or t>=end or (best and t>=best[0]):continue
                    fx,fz=gx+t*vx-i,gz+t*vz-j
                    if (upper and fz<fx) or (not upper and fz>fx):continue
                    point=tuple(o+t*d for o,d in zip(world,world_ray))
                    normal=[0.,0.,0.]
                    normal[axis]=sign
                    local=tuple(o+t*d for o,d in zip(origin,ray))
                    if spec["masked"] and not coverage(cfg,tick,point,local,normal)[0]:continue
                    best=t,tuple(o+t*d for o,d in zip(origin,ray)),tuple(normal)
            if leave>=stop or (best and best[0]<=leave):break
            if tx<=tz:i+=1 if vx>0 else -1
            if tz<=tx:j+=1 if vz>0 else -1
            entry=leave
    return best
