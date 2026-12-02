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

    def shader(self,name,slot):
        lanes=4//self.stride
        return f"""
float {name}Texel(uint base,uint2 p) {{
    uint i=(p.y%{self.height}u)*{self.width}u+(p.x%{self.width}u);
    return float((sceneWords[base+i/{lanes}u] >> ((i%{lanes}u)*{8*self.stride}u)) & {self.maximum}u)/{self.maximum}.0;
}}
float {name}Sample(float2 uv) {{
    uint base=scalarMapWords({slot}u,uint3({self.width}u,{self.height}u,{self.stride}u));
    if(base==0xffffffffu)return 0.0;
    float2 p=frac(uv)*float2({self.width},{self.height})-0.5;
    uint2 at=(uint2)((int2)floor(p)+int2({self.width},{self.height}));
    float2 w=frac(p);
    return lerp(lerp({name}Texel(base,at),{name}Texel(base,at+uint2(1,0)),w.x),
                lerp({name}Texel(base,at+uint2(0,1)),{name}Texel(base,at+1),w.x),w.y);
}}
"""


# NFS version 2 appends exactly two optional, implicitly placed scalar maps.
# Format: little-endian SFM1 tag, then (width,height,stride) for field and height.
SCALAR_MAP_DIRECTORY = struct.Struct("<7I")
SCALAR_MAP_MAGIC = 0x314d4653


def scalar_maps(config):
    if not config:
        return None,None
    field, height = config["field"]["texture"], config.get("deformation")
    return field["map"] if field else None,height["map"] if height else None


def padded_bytes(length):
    return (length+3)&~3


def scalar_map_tail_size(config,*,directory=False):
    maps=tuple(m for m in scalar_maps(config) if m is not None)
    return SCALAR_MAP_DIRECTORY.size+sum(padded_bytes(len(m.data)) for m in maps) if maps or directory else 0


def pack_scalar_map_tail(config,*,directory=False):
    maps=scalar_maps(config)
    if not any(maps) and not directory:
        return b""
    header=SCALAR_MAP_DIRECTORY.pack(SCALAR_MAP_MAGIC,*(v for m in maps
        for v in ((m.width,m.height,m.stride) if m else (0,0,0))))
    return header+b"".join(m.data+bytes((-len(m.data))%4) for m in maps if m)


def scalar_map_end(data,start,*,allow_empty=False):
    if start+SCALAR_MAP_DIRECTORY.size>len(data):
        return None
    marker,wf,hf,sf,wh,hh,sh=SCALAR_MAP_DIRECTORY.unpack_from(data,start)
    if marker!=SCALAR_MAP_MAGIC or not (allow_empty or any((wf,hf,sf,wh,hh,sh))):
        return None
    offset=start+SCALAR_MAP_DIRECTORY.size
    for w,h,stride in ((wf,hf,sf),(wh,hh,sh)):
        if (w,h,stride)==(0,0,0):
            continue
        if not 1<=w<=16384 or not 1<=h<=16384 or stride not in (1,2):
            return None
        size=w*h*stride
        end=offset+padded_bytes(size)
        if end>len(data) or any(data[offset+size:end]):
            return None
        if stride==2 and any(value&128 for value in memoryview(data)[offset+1:offset+size:2]):
            return None
        offset=end
    return offset


# Dynamic offsets refer only to the authenticated, bounded typed scene SRV.
# An unrelated legacy table or mismatched descriptor never indexes a map.
SCALAR_MAP_HLSL = """
uint scalarMapWords(uint slot,uint3 expected) {
    uint count;sceneWords.GetDimensions(count);
    if(count<30u || slot>1u)return 0xffffffffu;
    if(word(4)!=2u)return 0xffffffffu;
    uint start=(word(112)>>2u)+word(116);
    if(start>count || count-start<7u)return 0xffffffffu;
    uint base=start*4u;
    if(word(base)!=0x314d4653u)return 0xffffffffu;
    if(any(word3(base+4u+12u*slot)!=expected))return 0xffffffffu;
    uint packed=start+7u;
    if(slot==1u) {
        uint3 field=word3(base+4u);
        if(any(field.xy>16384u) || field.z>2u)return 0xffffffffu;
        packed+=(field.x*field.y*field.z+3u)>>2u;
    }
    uint required=(expected.x*expected.y*expected.z+3u)>>2u;
    if(packed>count || required>count-packed)return 0xffffffffu;
    return packed;
}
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
