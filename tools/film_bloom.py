"""Bounded opt-in half-resolution film colored post; no new renderer bindings."""
from __future__ import annotations

from dataclasses import dataclass
import math
import struct
from typing import Mapping

OPTION="colored_bloom"
STAGES=(
    "FilmBloomExtract",
    "FilmBloomTent",
    "FilmBloomXNear",
    "FilmBloomYNear",
    "FilmBloomXFar",
    "FilmBloomYFar",
    "FilmBloomCompose",
)
PRESENT_WIDTH="nw05.present.width"
PRESENT_HEIGHT="nw05.present.height"
LAYOUT_PARAMETER="nw13.film.colored_bloom.v1"
_GROUP=8
_GRID=256
_AREA=_GRID*_GRID
_BAD=256
_RADIANCE=255
ROW_BYTES=32


@dataclass(frozen=True)
class Bloom:
    # Thresholding uses the sum of the three bounded display channels.
    highlight: float
    tint: tuple[float,float,float]
    gain: float


def _f32(x):
    return struct.unpack("<f",struct.pack("<f",x))[0]


def parse(value):
    if not isinstance(value,Mapping) or set(value)!={"highlight","tint","gain"}:
        raise ValueError("colored_bloom requires highlight, tint and gain")
    def rgb(name):
        data=value[name]
        if (not isinstance(data,list) or len(data)!=3 or
            any(type(x) not in (int,float) or not 0<=x<=1 for x in data)):
            raise ValueError(f"colored_bloom {name} requires finite unit RGB")
        return tuple(v if v>=2**-126 else 0. for v in map(_f32,data))
    h=rgb("highlight")
    tint=rgb("tint")
    g=value["gain"]
    if type(g) not in (int,float) or not 0<g<=16 or _f32(g)<2**-126:
        raise ValueError("colored_bloom gain must be finite and in (0,16]")
    return Bloom(_f32(_f32(h[0]+h[1])+h[2]),tint,_f32(g))


def selected(rows):
    return tuple(row for row in rows if row.bloom is not None)


@dataclass(frozen=True)
class Layout:
    width: int
    height: int

    @property
    def half(self):
        return (self.width+1)//2,(self.height+1)//2

    @property
    def image_bytes(self):
        return 16*self.width*self.height

    @property
    def plane_bytes(self):
        x,y=self.half
        return 4*x*y

    @property
    def allocation_bytes(self):
        return (self.image_bytes+2*self.plane_bytes+15)&~15

    @property
    def extra_bytes(self):
        return self.allocation_bytes-self.image_bytes

    def groups(self, name):
        if name not in STAGES:
            raise ValueError("unrecognized film colored-bloom stage")
        w,h=(self.width,self.height) if name==STAGES[-1] else self.half
        return (w+_GROUP-1)//_GROUP,(h+_GROUP-1)//_GROUP,1

    def report(self,rows):
        # Bound actual rounded dispatches, including inactive lanes.
        # Taps use four producer cells even though integer offsets can
        # reduce reads. Compose once, never raymarch at post radius.
        gates=16+8*len(rows)
        work=(48, len(tent_weights())*80+24,*([9*80+24]*4),96)
        charged=[gates+c for c in work]
        pixels=self.width*self.height
        total=(gates*pixels+
               sum(math.prod(self.groups(name))*_GROUP**2*c for name,c in zip(STAGES,charged,strict=True)))
        # Admission is a per-output-pixel bound. A 1x1 raster still
        # executes complete rounded workgroups: charge an explicit ceil.
        stages=[list(self.groups(name)) for name in STAGES]
        constants=ROW_BYTES*len(rows)+16*(len(tent_weights())+4*9+len(STAGES))
        return dict(colored_bloom_records=len(rows),
                    colored_bloom_constant_bytes=constants,
                    colored_bloom_scratch_bytes=self.extra_bytes,
                    colored_bloom_output_bytes=self.allocation_bytes,
                    colored_bloom_dispatch_groups=stages,
                    colored_bloom_work_total=total,
                    colored_bloom_work_per_pixel=gates+max(sum(charged),(total+pixels-1)//pixels))


def for_shaders(width,height,shaders):
    """Recognize the exact reserved stage shape, not an arbitrary pass set."""
    names=tuple(s.entry_point for s in shaders if s.entry_point.startswith("FilmBloom"))
    if not names:
        return None
    if names!=STAGES:
        raise ValueError("incomplete or unordered film colored-bloom stages")
    return Layout(width,height)


def tent_weights():
    # Normalized, symmetric projected tent. Store Q8 coefficients; the
    # center compensates for rounding and makes the sum exactly 256.
    taps=[(x,y,4-math.hypot(x,y)) for y in range(-3,4) for x in range(-3,4) if x*x+y*y<16]
    total=math.fsum(t for _,_,t in taps)
    fixed=[(x,y,round(_GRID*t/total)) for x,y,t in taps]
    adjust=_GRID-sum(t for _,_,t in fixed)
    return tuple((x,y,t+(adjust if x==y==0 else 0)) for x,y,t in fixed if t or x==y==0)


def kernels(height):
    # Constant normalized shape: ~50 half-surface texels of support at 1080.
    # Snap source-independent raster addresses to a 1/256 half-texel grid.
    from fractions import Fraction
    scaling=lambda n:round(Fraction(_GRID*n*height,1080))
    near,far=8,38
    tent=tuple((scaling(x),scaling(y),w) for x,y,w in tent_weights())
    result=[(tent,_GRID//2)] # gain 2 assigned to the tent, once
    for radius in (near,far):
        steps=tuple((round(Fraction(_GRID*i*radius*height,4*1080)),5-abs(i)) for i in range(-4,5))
        result.extend((tuple((d if a==0 else 0,d if a else 0,w) for d,w in steps),25)
                      for a in range(2))
    return tuple(result)


def _clamp_int(x,n):
    return min(n-1,max(0,x))


def _grow(rect,hshape,dx,dy):
    x,y,a,b=rect;w,h=hshape
    return max(0,x-dx),max(0,y-dy),min(w,a+dx),min(h,b+dy)


def crop_plan(layout,rect):
    x,y,r,b=rect;hw,hh=layout.half
    # Bilinear center coordinates (x+.5)/2-.5, in a fixed sample grid.
    target=(_clamp_int((2*x-1)//4,hw),_clamp_int((2*y-1)//4,hh),
            _clamp_int((2*(r-1)-1)//4+1,hw)+1,_clamp_int((2*(b-1)-1)//4+1,hh)+1)
    needed=[target]
    for taps,_ in reversed(kernels(layout.height)):
        dx=(max(abs(a) for a,b,w in taps)+_GRID-1)//_GRID
        dy=(max(abs(b) for a,b,w in taps)+_GRID-1)//_GRID
        needed.append(_grow(needed[-1],layout.half,dx,dy))
    lo,top,hi,bot=needed[-1]
    full=(min(x,2*lo),min(y,2*top),max(r,min(layout.width,2*hi)),max(b,min(layout.height,2*bot)))
    return full,tuple(reversed(needed))


def _indices(rect):
    left,top,right,bottom=rect
    return ((x,y) for y in range(top,bottom) for x in range(left,right))


def _address(rect,x,y):
    left,top,right,bottom=rect
    if not (left<=x<right and top<=y<bottom):
        raise ValueError("colored bloom sampled outside its admitted crop dependencies")
    return (y-top)*(right-left)+x-left


def _weighted_at(get,xq,yq,shape):
    x,u=divmod(xq,_GRID)
    y,v=divmod(yq,_GRID)
    w,h=shape
    result,invalid=0,0
    for dy,wy in ((0,_GRID-v),(1,v)):
        for dx,wx in ((0,_GRID-u),(1,u)):
            if wx and wy:
                entry=get(_clamp_int(x+dx,w),_clamp_int(y+dy,h))
                result+=(entry&_RADIANCE)*wx*wy
                invalid|=entry&_BAD
    return result,invalid


def _invalid(p):
    return p[3]<0 or not all(map(math.isfinite,p))


def _sample(get,x,y,layout,row):
    total=0.
    bad=0
    for dy in (0,1):
        for dx in (0,1):
            p=get(min(layout.width-1,2*x+dx),min(layout.height-1,2*y+dy))
            if _invalid(p):
                bad=_BAD
                continue
            total=_f32(total+_f32(_f32(_f32(p[0])+_f32(p[1]))+_f32(p[2])))
    amount=min(1.,max(0.,_f32(_f32(total*.25)-row.highlight)))
    return bad|int(_f32(_f32(amount*85.)+.5))


def _filter(get,x,y,shape,taps,normalization):
    v=bad=0
    for dx,dy,w in taps:
        if w:
            a,b=_weighted_at(get,x*_GRID+dx,y*_GRID+dy,shape)
            bad|=b; v+=a*w
    divisor=normalization*_AREA
    return bad|min(_RADIANCE,(v+divisor//2)//divisor)


def compose(layout,row,pixels,depth,expanded,rect):
    """Whole-frame partition independence and strict negative status propagation."""
    _,stages=crop_plan(layout,rect)
    def base(x,y):
        i=4*_address(expanded,x,y)
        return pixels[i:i+4]
    curr=[_sample(base,x,y,layout,row) for x,y in _indices(stages[0])]
    for i,(taps,normalization) in enumerate(kernels(layout.height)):
        curr=[_filter(lambda x,y:curr[_address(stages[i],x,y)],
                      x,y,layout.half,taps,normalization) for x,y in _indices(stages[i+1])]
    result,z=[],[]
    for x,y in _indices(rect):
        v,bad=_weighted_at(lambda u,w:curr[_address(stages[-1],u,w)],
                          x*128-64,y*128-64,layout.half)
        p=base(x,y)
        g=_f32(_f32(v/(_RADIANCE*_AREA))*row.gain)
        for a,b in zip(p[:3],row.tint,strict=True):
            added=_f32(b*g)
            # Zero tint/signal is exactly the original channel, including
            # binary64 CPU previews. Underflow is not visible bloom.
            result.append(min(1.,max(0.,_f32(_f32(a)+added)))
                          if added>=2**-126 and math.isfinite(a) else a)
        failed=bool(bad) or _invalid(p)
        result.append(-1. if failed else p[3])
        z.append(-1. if failed else depth[_address(expanded,x,y)])
    return result,z


def selector(rows,literal):
    code=["struct BloomConfig { float3 tint; float highlight,gain; uint active; };",
          "BloomConfig filmBloomConfig(uint tick){","    BloomConfig b=(BloomConfig)0;"]
    for row in rows:
        stop="<=" if row.final else "<"
        v=row.bloom
        code.append(f"    if(tick>={row.start}u && tick{stop}{row.end}u){{")
        code.append(f"        b.tint={literal(v.tint)}; b.highlight={literal(v.highlight)}; b.gain={literal(v.gain)}; b.active=1u; return b;")
        code.append("    }")
    return "\n".join(code+["    return b;","}"])+"\n"


def emit(template,entry,layout,rows,duration,literal,titles,composite):
    if entry not in STAGES or not rows:
        raise ValueError("unadmitted film colored-bloom stage source")
    stage=STAGES.index(entry)
    hw,hh=layout.half
    definitions="\n".join(f"#define {key} {value}" for key,value in {
        "FRAME_WIDTH":layout.width,"FRAME_HEIGHT":layout.height,
        "BLOOM_WIDTH":hw,"BLOOM_HEIGHT":hh,
        "FILM_DURATION_TICKS":duration,"PLANE_A":f"{layout.image_bytes}u",
        "PLANE_B":f"{layout.image_bytes+layout.plane_bytes}u",
    }.items())
    kernel=""
    if stage==0:
        body="""if(xy.x>=BLOOM_WIDTH || xy.y>=BLOOM_HEIGHT)return;
    precise float total=0.0;
    uint bad=0u;
    [unroll] for(uint j=0u;j<2u;++j) {
        [unroll] for(uint i=0u;i<2u;++i) {
            uint2 src=min(xy*2u+uint2(i,j),uint2(FRAME_WIDTH-1,FRAME_HEIGHT-1));
            float4 v=asfloat(outputImage.Load4(fullAddress(src)));
            if(invalidPixel(v)) bad=InvalidBit;
            else { precise float s=(v.x+v.y)+v.z; total+=s; }
        }
    }
    precise float amount=saturate(total*0.25-optics.highlight);
    precise float q=amount*85.0+0.5;
    outputImage.Store(halfAddress(int2(xy),PLANE_A),bad|uint(q));"""
    elif stage==len(STAGES)-1:
        body="""if(xy.x>=FRAME_WIDTH || xy.y>=FRAME_HEIGHT)return;
    uint addr=fullAddress(xy);
    float4 value=asfloat(outputImage.Load4(addr));
    uint2 v=halfSample(int2(xy)*128-64,PLANE_B);
    precise float ratio=float(v.x)/16711680.0;
    precise float intensity=ratio*optics.gain;
    precise float3 added=optics.tint*intensity;
    precise float3 sum=value.xyz+added;
    const float minimumNormal=1.17549435e-38;
    float3 color=float3(added.x>=minimumNormal && isfinite(value.x)?saturate(sum.x):value.x,
                        added.y>=minimumNormal && isfinite(value.y)?saturate(sum.y):value.y,
                        added.z>=minimumNormal && isfinite(value.z)?saturate(sum.z):value.z);
"""+composite+"""
    float status=(v.y!=0u || invalidPixel(value))?-1.0:value.w;
    outputImage.Store4(addr,asuint(float4(color,status)));"""
    else:
        taps,norm=kernels(layout.height)[stage-1]
        kernel=f"static const uint TAP_COUNT={len(taps)}u;\n"
        kernel+="static const int2 OFFSETS[TAP_COUNT]={"+",".join(f"int2({x},{y})" for x,y,_ in taps)+"};\n"
        kernel+="static const uint WEIGHTS[TAP_COUNT]={"+",".join(f"{w}u" for _,_,w in taps)+"};\n"
        src,dest=("PLANE_A","PLANE_B") if stage%2 else ("PLANE_B","PLANE_A")
        body=f"""if(xy.x>=BLOOM_WIDTH || xy.y>=BLOOM_HEIGHT)return;
    uint2 combined=0;
    [loop] for(uint i=0u;i<TAP_COUNT;++i) {{
        if(WEIGHTS[i]==0u)continue;
        uint2 v=halfSample(int2(xy)*256+OFFSETS[i],{src});
        combined.x+=WEIGHTS[i]*v.x;
        combined.y|=v.y;
    }}
    const uint divisor={norm}u*FractionArea;
    uint q=min(PixelMask,(combined.x+divisor/2u)/divisor);
    outputImage.Store(halfAddress(int2(xy),{dest}),combined.y|q);"""
    return (template.replace("/* FILM_BLOOM_LAYOUT */",definitions)
            .replace("/* FILM_BLOOM_SELECTOR */",selector(rows,literal))
            .replace("/* FILM_BLOOM_TITLES */",titles if stage==len(STAGES)-1 else "")
            .replace("/* FILM_BLOOM_KERNEL */",kernel)
            .replace("/* FILM_BLOOM_BODY */",body)
            .replace("FILM_BLOOM_ENTRY",entry))
