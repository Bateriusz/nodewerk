"""Generate packed 15-bit rectangle, blur, affine and merge image producers.

The finite scalar arithmetic follows werkkzeug3/genbitmap.cpp at
8c8f82c2ae01133370e649bbc05916e7aceecadd (GlowRect bug=0, Blur flags=18,
BilinearFilter). Work pixels have four 15-bit lanes in two uint32 words.

Copyright (c) 2002-2012, Dierk Ohlerich, Fabian Giesen, Thomas Mahlke,
Christoph Muetze, Tammo Hinrichs, Bastian Zuehlke.
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE LIABLE FOR
ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
(INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND
ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
"""
import math
import struct
from nw06_multipart_layout import IMAGE_SLOT, Producer
from nw06_raster import mip_layout
from nw06_raster_shaders import f, v

THREAD = "[numthreads(64,1,1)]\n"
PACK = """
uint4 Decode15(uint2 p){return uint4(p.x&65535u,p.x>>16,p.y&65535u,p.y>>16);}
uint2 Pack15(uint4 c){return uint2(c.x|(c.y<<16),c.z|(c.w<<16));}
uint4 Decode8(uint p){return (p >> uint4(0,8,16,24)) & 255;}
uint Pack8(uint4 c){return c.x|(c.y<<8)|(c.z<<16)|(c.w<<24);}
"""
# Negative lane products use signed high multiplication and double afterwards.
LERP15 = """
int4 Interpolate15(int4 a,int4 b,int q){return a+2*(((b-a)*(q>>1))>>16);}
"""
GLOW = """
int GammaCode(float x,float power,float alpha){
    return 2*clamp((int)((1.0-pow(x,0.5/max(power,1.0/65536.0)))*alpha*32768.0),0,32767);
}
uint4 Glow(uint4 before,float2 pixel,float2 extent,float2 center,float2 radius,
           float2 halfSize,float alpha,float power){
    precise float2 d=max(abs(pixel-center*extent)-halfSize*extent,0.0);
    precise float2 r=max(radius*extent,1.0/65536.0);
    precise float2 sq=d*d/(r*r);
    precise float distance=sq.x+sq.y;
    if(distance>=1.0-1.0/32768.0)return before;
    int index=(int)round(distance*32768.0), fade;
    if(index<32)fade=GammaCode((float)index/32768.0,power,alpha);
    else {
        int a=GammaCode((float)(index>>5)/1024.0,power,alpha);
        int b=GammaCode((float)((index>>5)+1)/1024.0,power,alpha);
        fade=a+(((b-a)*(index&31))>>5);
    }
    uint t=(uint)fade>>1, inverse=min(32768u-t,32767u);
    return 2u*((before*inverse>>16)+(32767u*t>>16));
}
"""
# Keep the v1 helper and its emitted bytes intact. V2 changes only the
# authored target in Fade64; the two high products are truncated separately.
GLOW_COLOR = """
int GammaCode(float x,float power,float alpha){
    return 2*clamp((int)((1.0-pow(x,0.5/max(power,1.0/65536.0)))*alpha*32768.0),0,32767);
}
uint4 GlowColor(uint4 before,uint4 target,float2 pixel,float2 extent,float2 center,float2 radius,
           float2 halfSize,float alpha,float power){
    precise float2 d=max(abs(pixel-center*extent)-halfSize*extent,0.0);
    precise float2 r=max(radius*extent,1.0/65536.0);
    precise float2 sq=d*d/(r*r);
    precise float distance=sq.x+sq.y;
    if(distance>=1.0-1.0/32768.0)return before;
    int index=(int)round(distance*32768.0), fade;
    if(index<32)fade=GammaCode((float)index/32768.0,power,alpha);
    else {
        int a=GammaCode((float)(index>>5)/1024.0,power,alpha);
        int b=GammaCode((float)((index>>5)+1)/1024.0,power,alpha);
        fade=a+(((b-a)*(index&31))>>5);
    }
    uint t=(uint)fade>>1, inverse=min(32768u-t,32767u);
    return 2u*((before*inverse>>16)+(target*t>>16));
}
"""


def declaration(slot,name):
    return f"RWBuffer<uint> {name}:register(u{slot});\n"


def make_stage(entry, slots, count, source):
    return Producer(entry, tuple(slots), count, source)


def shader(entry, size, body, helpers=""):
    w,h=size
    return helpers+THREAD+f"""void {entry}(uint3 thread:SV_DispatchThreadID){{
    uint i=thread.x;if(i>={w*h}u)return;
    int2 pixel=int2(i%{w}u,i/{w}u);
    {body}
}}
"""


def stages(recipe, target):
    w,h = recipe["width"],recipe["height"]
    size = (w,h)
    count=w*h
    # A rectangle covering every row and an unrotated UV transform preserve
    # vertical invariance. Compute its actual 15-bit intermediates once per
    # column, including both vertical blur rounding passes. The store still
    # materializes every texel of the declared GPU destination.
    invariant = (
        all(all(r[1]-r[5] <= 0 and r[1]+r[5] >= (h-1)/h for r in rects)
            and all(row[0] == 0 for row in transforms) for rects,transforms in recipe["branches"])
        and all(row[0] == 0 for row in recipe["transforms"]))
    skip_rows = "if(pixel.y!=0)return;\n" if invariant else ""
    def binary32(value):
        return struct.unpack("<f",struct.pack("<f",value))[0]

    def work(rectangles,offset):
        draws = [f"c=Glow(c,pixel,float2({w},{h}),{v(r[:2])},{v(r[2:4])},{v(r[4:6])},{f(r[6])},{f(r[7])});"
                 for r in rectangles]
        body = skip_rows+"uint4 c=uint4(0,0,0,32767);\n"+"\n".join(draws)+f"""
    uint2 packed=Pack15(c);uint j=2u*(i+{offset}u);Out[j]=packed.x;Out[j+1u]=packed.y;"""
        return make_stage("RasterWorkCS",(6,),count,
                          shader("RasterWorkCS",size,body,declaration(6,"Out")+PACK+GLOW))

    def colored_work(rectangles,base,offset):
        def rgba15(color):
            return "uint4("+",".join(str((c<<7)|(c>>1))+"u" for c in color)+")"
        draws = [f"c=GlowColor(c,{rgba15(r[8])},pixel,float2({w},{h}),{v(r[:2])},{v(r[2:4])},{v(r[4:6])},{f(r[6])},{f(r[7])});"
                 for r in rectangles]
        body = skip_rows+f"uint4 c={rgba15(base)};\n"+"\n".join(draws)+f"""
    uint2 packed=Pack15(c);uint j=2u*(i+{offset}u);Out[j]=packed.x;Out[j+1u]=packed.y;"""
        return make_stage("RasterWorkCS",(6,),count,
                          shader("RasterWorkCS",size,body,declaration(6,"Out")+PACK+GLOW_COLOR))

    def filtered(slot,offset,body):
        dest=13-slot
        helpers=declaration(slot,"Src")+declaration(dest,"Dst")+PACK+LERP15+f"""
uint4 ReadAt(int x,int y){{
    uint j=2u*({offset}u+(uint(x)&{w-1}u)+(uint(y)&{0 if invariant else h-1}u)*{w}u);
    return Decode15(uint2(Src[j],Src[j+1]));
}}
"""
        body+=f"\nuint j=2u*(i+{offset}u);uint2 packed=Pack15(result);Dst[j]=packed.x;Dst[j+1]=packed.y;"
        return make_stage("RasterFilterCS",(slot,dest),count,shader("RasterFilterCS",size,skip_rows+body,helpers))

    def affine(slot,offset,row):
        angle,sx,sy,tx,ty,border=row
        c,s=math.cos(angle*2*math.pi),math.sin(angle*2*math.pi)
        a,b,d,e=(round(binary32(x)) for x in (c*65536/sx,s*65536*h/(sx*w),-s*65536*w/(sy*h),c*65536/sy))
        x,y=round(binary32(tx*w*65536-(w*a+h*d)/2)),round(binary32(ty*h*65536-(w*b+h*e)/2))
        period=f"int2({w*65536-1},{h*65536-1})"
        adjust=f"clamp(q,0,{period})" if border else f"q&{period}"
        body=f"""int2 q=int2({a},{b})*pixel.x+int2({d},{e})*pixel.y+int2({x},{y});
    q={adjust}; int2 p=q>>16; int2 frac=q&65535;
    int4 top=Interpolate15(ReadAt(p.x,p.y),ReadAt(p.x+1,p.y),frac.x);
    int4 bottom=Interpolate15(ReadAt(p.x,p.y+1),ReadAt(p.x+1,p.y+1),frac.x);
    uint4 result=clamp(Interpolate15(top,bottom,frac.y),0,32767);"""
        return filtered(slot,offset,body)

    for index,(rects,transforms) in enumerate(recipe["branches"]):
        slot=6
        offset=index*count
        if recipe.get("version") == "2.0.0":
            yield colored_work(rects,recipe["base_rgba8"][index],offset)
        else:
            yield work(rects,offset)
        for row in transforms:
            yield affine(slot,offset,row)
            slot=13-slot
    if len(recipe["branches"])==2:
        body=f"""uint j2=2u*({count}u+i);
    uint4 result=min(32767u,ReadAt(pixel.x,pixel.y)+Decode15(uint2(Src[j2],Src[j2+1])));"""
        yield filtered(slot,0,body)
        slot=13-slot
    for axis,span in enumerate(recipe["blur"]):
        if not span:continue
        axis_size=(w,h)[axis]
        fixed=round(binary32(128*span*axis_size))
        radius=fixed//128
        fringe=(fixed&127)//2
        gain=(65536*64)//((2*radius+1)*64+2*fringe)
        body=f"""uint4 sum=0;
    [loop]for(int k=-{radius+1};k<={radius+1};++k){{
        uint weight=abs(k)=={radius+1}?{fringe}u:64u;
        sum+=ReadAt(pixel.x+{('k','0')[axis]},pixel.y+{('0','k')[axis]})*weight;
    }}
    uint4 accum=sum>>6;
    uint4 result=min(32767u,(accum>>16)*{gain}u+(((accum&65535u)*{gain}u)>>16));"""
        for _ in range(2):
            yield filtered(slot,0,body)
            slot=13-slot
    for row in recipe["transforms"]:
        yield affine(slot,0,row)
        slot=13-slot
    source_index="uint(pixel.x)" if invariant else "i"
    body=f"uint j=2*{source_index};uint4 c=Decode15(uint2(Src[j],Src[j+1]));Out[i]="+("c.x;" if target==5 else "Pack8(c>>7);")
    yield make_stage("RasterStoreCS",(slot,target),count,
                     shader("RasterStoreCS",size,body,declaration(slot,"Src")+declaration(target,"Out")+PACK))
    if target==5:return
    levels=mip_layout(recipe)
    for (prev,pw,ph),(off,mw,mh) in zip(levels,levels[1:]):
        body=f"""uint2 p=uint2(pixel)*2;uint4 sum=0;
    [unroll]for(uint y=0;y<2;++y)[unroll]for(uint x=0;x<2;++x){{
        uint2 q=min(p+uint2(x,y),uint2({pw-1},{ph-1}));
        sum+=(Decode8(Image[{prev}u+q.x+q.y*{pw}u])&252u)>>2;
    }}
    Image[{off}u+i]=Pack8(sum);"""
        yield make_stage("RasterMipCS",(target,),mw*mh,shader("RasterMipCS",(mw,mh),body,declaration(target,"Image")+PACK))


def producers(scene):
    yield from stages(scene.height_image,5)
    for i, recipe in enumerate(scene.textures):
        yield from stages(recipe,IMAGE_SLOT+i)


def source15_layout(recipe):
    """RDL3 packs every 15-bit-derived mip, stopping at the first unit axis.

    The legacy multipart layout and packed8 stages remain independent.
    """
    width, height = recipe["width"], recipe["height"]
    levels = []
    offset = 0
    while True:
        levels.append((offset, width, height))
        offset += width * height
        if min(width, height) == 1:
            return tuple(levels)
        width //= 2
        height //= 2


def source15_stages(recipe):
    """Explicit RDL3 consumer of the unchanged channels15 level-zero program.

    All stages own the same dense root (work A/u6, work B/u7, packed image/u8).
    Store fully materializes invariant rows into the other bank before the
    first mip. Each mip reads a complete previous 15-bit level, never packed8.
    The existing stages() entry point and its emitted bytes stay frozen.
    """
    if recipe.get("version") != "2.0.0":
        raise ValueError("RDL3 requires an admitted channels15@2 recipe")
    w, h = recipe["width"], recipe["height"]
    roles = []
    for _, transforms in recipe["branches"]:
        roles.append("RetainedImageWorkCS")
        roles.extend("RetainedImageBranchAffineCS" for _ in transforms)
    if len(recipe["branches"]) == 2:
        roles.append("RetainedImageMergeCS")
    for axis, span in zip(("X", "Y"), recipe["blur"], strict=True):
        if span:
            roles.extend((f"RetainedImageBlur{axis}CS",) * 2)
    roles.extend("RetainedImageTransformCS" for _ in recipe["transforms"])
    old_stages = iter(stages(recipe, 8))
    for entry in roles:
        stage = next(old_stages)
        yield make_stage(entry, (6, 7, 8), stage.threads,
                         stage.source.replace(stage.entry, entry))
    old_store = next(old_stages)
    if old_store.entry != "RasterStoreCS":
        raise ValueError("channels15 source prefix differs from RDL3 grammar")
    source_slot = old_store.slots[0]
    # Reuse the old producer's exact invariance decision. Its Store source
    # names the source index explicitly, avoiding a second geometric rule.
    source_index = "uint(pixel.x)" if "uint j=2*uint(pixel.x);" in old_store.source else "i"
    yield from source15_finalize(w, h, source_slot, source_index)


def source15_finalize(w, h, source_slot, source_index="i"):
    """Common RDL3 Store/full-level mip tail for an admitted packed-15 producer."""
    destination_slot = 13 - source_slot
    entry = "RetainedImageStore15CS"
    helpers = declaration(source_slot, "Src") + declaration(destination_slot, "Dst") + declaration(8, "Image") + PACK
    body = f"""uint j=2u*{source_index};uint4 c=Decode15(uint2(Src[j],Src[j+1u]));
    uint2 packed=Pack15(c);Dst[2u*i]=packed.x;Dst[2u*i+1u]=packed.y;
    Image[i]=Pack8(c>>7);"""
    yield make_stage(entry, (6, 7, 8), w*h, shader(entry, (w, h), body, helpers))
    source_slot = destination_slot
    levels = source15_layout({"width": w, "height": h})
    for (_, pw, ph), (offset, width, height) in zip(levels, levels[1:]):
        destination_slot = 13 - source_slot
        entry = "RetainedImageMip15CS"
        helpers = declaration(source_slot, "Src") + declaration(destination_slot, "Dst") + declaration(8, "Image") + PACK
        body = f"""uint2 p=uint2(pixel)*2u;uint4 sum=0u;
    [unroll]for(uint y=0;y<2u;++y)[unroll]for(uint x=0;x<2u;++x){{
        uint j=2u*(p.x+x+(p.y+y)*{pw}u);
        sum+=Decode15(uint2(Src[j],Src[j+1u]));
    }}
    uint4 c=(sum+2u)>>2;uint2 packed=Pack15(c);
    Dst[2u*i]=packed.x;Dst[2u*i+1u]=packed.y;
    Image[{offset}u+i]=Pack8(c>>7);"""
        yield make_stage(entry, (6, 7, 8), width*height,
                         shader(entry, (width, height), body, helpers))
        source_slot = destination_slot
