"""Finite ordered source15 scatter controls and the RDI1 packet.

Random and lane arithmetic follow the source-derived helpers documented in
nw06_retained_geometry_wire and nw06_multipart_images. The packet stores only
controls, never a bitmap or an authored address stream.

Copyright (c) 2002-2012, Dierk Ohlerich, Fabian Giesen, Thomas Mahlke,
Christoph Muetze, Tammo Hinrichs, Bastian Zuehlke. All rights reserved.
Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:
1. Redistributions of source code must retain the above copyright notice,
   this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.
THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE
LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.
"""
import struct

from nw06_retained_geometry_wire import Random

TYPE = 'retained_ordered_dots_v1'
RESOURCE_NAME = 'ordered_dots_recipe'
MAGIC, VERSION, SLOT = 0x31494452, 1, 18
BYTES = 64


def _uint(value, low, high, at):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'RDI1 {at}: expected integer in [{low},{high}]')
    return value


def _color(value, at):
    if type(value) not in (list,tuple) or len(value) != 4:
        raise ValueError(f'RDI1 {at}: four RGBA8 lanes required')
    return tuple(_uint(c,0,255,at) for c in value)


def effective_count(width, height, density):
    _uint(width,2,1024,'width'); _uint(height,2,1024,'height')
    if width != height or width & (width-1):
        raise ValueError('RDI1 square power-of-two extent required')
    _uint(density,0,65536,'density')
    # C++ performs this product in uint64_t; the editor domain reaches 2^36.
    count = max(1,width*height*density//4096)
    if count > 1024:
        raise ValueError('RDI1 effective write count exceeds 1024')
    return count


def recipe(raw):
    if type(raw) is not dict or set(raw) != {'width','height','base_rgba8','dots'}:
        raise ValueError('RDI1 exact width/height/base_rgba8/dots recipe required')
    dots = raw['dots']
    if type(dots) is not dict or set(dots) != {'color0_rgba8','color1_rgba8','density','seed'}:
        raise ValueError('RDI1 exact endpoint/density/seed controls required')
    width,height,density = raw['width'],raw['height'],dots['density']
    count = effective_count(width,height,density)
    return dict(width=width,height=height,version='3.0.0',
                base_rgba8=_color(raw['base_rgba8'],'base_rgba8'),
                color0_rgba8=_color(dots['color0_rgba8'],'color0_rgba8'),
                color1_rgba8=_color(dots['color1_rgba8'],'color1_rgba8'),
                density=density,seed=_uint(dots['seed'],0,255,'seed'),count=count,
                branches=(((),()),))


def pack_color(color):
    return sum(c << (8*i) for i,c in enumerate(color))


def unpack_color(word):
    return tuple((word >> (8*i)) & 255 for i in range(4))


def payload(image, owner, ordinal):
    _uint(owner,1,0xffffffff,'owner'); _uint(ordinal,0,3,'image ordinal')
    width,height,density,seed = (image[k] for k in ('width','height','density','seed'))
    count = effective_count(width,height,density); _uint(seed,0,255,'seed')
    if count != image['count']:
        raise ValueError('RDI1 derived write count mismatch')
    colors = tuple(pack_color(_color(image[k],k)) for k in ('base_rgba8','color0_rgba8','color1_rgba8'))
    return struct.pack('<16I',MAGIC,VERSION,owner,ordinal,width,height,density,seed,*colors,count,0,0,0,0)


def decode_payload(raw):
    if len(raw) != BYTES:
        raise ValueError('RDI1 exact 64-byte packet required')
    words = struct.unpack('<16I',raw)
    if words[:2] != (MAGIC,VERSION) or any(words[12:]):
        raise ValueError('RDI1 typed header or reserved words')
    _uint(words[2],1,0xffffffff,'owner'); _uint(words[3],0,3,'image ordinal'); _uint(words[7],0,255,'seed')
    if words[11] != effective_count(*words[4:7]):
        raise ValueError('RDI1 derived write count mismatch')
    return words


def events(image):
    """Ordered diagnostic values; duplicate addresses remain distinct writes."""
    rng = Random(image['seed'])
    a,b = (tuple((c << 7)|(c >> 1) for c in image[key]) for key in ('color0_rgba8','color1_rgba8'))
    count = effective_count(image['width'],image['height'],image['density'])
    for _ in range(count):
        fade,address = rng.next()%65536,rng.next()%(image['width']*image['height'])
        q = fade >> 1; inverse = min(32768-q,32767)
        color = tuple(2*((x*inverse >> 16)+(y*q >> 16)) for x,y in zip(a,b,strict=True))
        yield address,fade,color


def stages(image):
    """One clear, one ordered scatter, then the existing wide store/mip math."""
    from nw06_multipart_images import declaration,make_stage,shader,PACK,source15_layout
    width,height = image['width'],image['height']
    size = width,height
    recipe_srv = 'Buffer<uint> Dots:register(t0);\n'
    entry = 'RetainedV10DotsClear15CS'
    body = 'uint4 c=Decode8(Dots[8u]);c=(c<<7u)|(c>>1u);uint2 p=Pack15(c);Out[2u*i]=p.x;Out[2u*i+1u]=p.y;'
    yield make_stage(entry,(6,7,8),width*height,shader(entry,size,body,recipe_srv+declaration(6,'Out')+PACK))
    entry = 'RetainedV10DotsScatter15CS'
    source = recipe_srv+declaration(6,'Out')+PACK+'''
uint DotsNext(inout uint state){
    uint first=state*214013u+2531011u;state=first*214013u+2531011u;
    return ((state>>10u)&65535u)|((first<<6u)&0xffff0000u);
}
[numthreads(1,1,1)]
void RetainedV10DotsScatter15CS(uint3 id:SV_DispatchThreadID){
    if(any(id!=0u))return;
    uint seed=Dots[7u];uint mixed=seed+17u*seed+121u*seed+(121u*seed)/17u;
    uint state=mixed;
    [unroll]for(uint j=0u;j<3u;++j){DotsNext(state);state^=mixed;}DotsNext(state);
    uint4 a=Decode8(Dots[9u]),b=Decode8(Dots[10u]);a=(a<<7u)|(a>>1u);b=(b<<7u)|(b>>1u);
    [loop]for(uint write=0u;write<Dots[11u];++write){
        uint fade=DotsNext(state)%65536u;uint address=DotsNext(state)%(Dots[4u]*Dots[5u]);
        uint q=fade>>1u,inverse=min(32768u-q,32767u);
        uint4 color=2u*((a*inverse>>16u)+(b*q>>16u));uint2 packed=Pack15(color);
        Out[2u*address]=packed.x;Out[2u*address+1u]=packed.y;
    }
}
'''
    yield make_stage(entry,(6,7,8),1,source)
    entry = 'RetainedImageStore15CS'
    helpers = declaration(6,'Src')+declaration(7,'Dst')+declaration(8,'Image')+PACK
    body = '''uint j=2u*i;uint4 c=Decode15(uint2(Src[j],Src[j+1u]));
    uint2 packed=Pack15(c);Dst[2u*i]=packed.x;Dst[2u*i+1u]=packed.y;
    Image[i]=Pack8(c>>7);'''
    yield make_stage(entry,(6,7,8),width*height,shader(entry,size,body,helpers))
    source_slot = 7
    levels = source15_layout(image)
    for (_,pw,ph),(offset,w,h) in zip(levels,levels[1:]):
        destination_slot = 13-source_slot; entry = 'RetainedImageMip15CS'
        helpers = declaration(source_slot,'Src')+declaration(destination_slot,'Dst')+declaration(8,'Image')+PACK
        body = f'''uint2 p=uint2(pixel)*2u;uint4 sum=0u;
    [unroll]for(uint y=0;y<2u;++y)[unroll]for(uint x=0;x<2u;++x){{
        uint j=2u*(p.x+x+(p.y+y)*{pw}u);
        sum+=Decode15(uint2(Src[j],Src[j+1u]));
    }}
    uint4 c=(sum+2u)>>2;uint2 packed=Pack15(c);
    Dst[2u*i]=packed.x;Dst[2u*i+1u]=packed.y;
    Image[{offset}u+i]=Pack8(c>>7);'''
        yield make_stage(entry,(6,7,8),w*h,shader(entry,(w,h),body,helpers))
        source_slot = destination_slot
