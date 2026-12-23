"""Procedural raster specializations from admitted editable operator values.

Only integer topology, subdivision weights, authored outlines and packed
constants are emitted. Positions, normals, packed texels, mips and the indexed
draw record are generated on the GPU. Source equations adapt the BSD-licensed
GenThree code identified in nw06_raster_mesh.py; its copyright notice applies.
"""
import struct

import film_screen_layers_hlsl
from nw06_raster import mip_layout, rotation
import nw06_raster_projection as projection


def bits(v):return struct.unpack("<I",struct.pack("<f",v))[0]
def f(v):return f"asfloat(0x{bits(v):08x}u)"
def v(values):return f"asfloat(uint{len(values)}("+",".join(f"0x{bits(x):08x}u" for x in values)+"))"
def u(values):return f"uint{len(values)}("+",".join(f"{x}u" for x in values)+")"
def array(type_,name,values):
    values=tuple(values)
    return f"static const {type_} {name}[{len(values)}]={{"+",".join(values)+"};\n"


_HEADER="// Source-selected NW06 procedural raster; no serialized geometry or pixels.\n"
_THREAD="[numthreads(64,1,1)]\n"


def seed(scene):
    grid=array("uint3","Grid",(u(p) for p in scene.grid))
    return _HEADER+f"RWBuffer<uint> Position : register(u0);\n"+grid+_THREAD+f"""void RasterSeedCS(uint3 id:SV_DispatchThreadID){{
    uint i=id.x;if(i>={len(scene.grid)}u)return;
    precise float3 q=float3(Grid[i])/float3({','.join(str(x) for x in scene.tessellation)})-0.5;
    precise float3 p=q*{v(scene.mesh_scale)}+{v(scene.mesh_translation)};
    Position[i*3u]=asuint(p.x);Position[i*3u+1u]=asuint(p.y);Position[i*3u+2u]=asuint(p.z);
}}
"""


def subdivision_tables(stencils):
    offsets, terms = [0], []
    for row in stencils:
        terms.extend(row)
        offsets.append(len(terms))
    return offsets, terms


def subdivide(scene,level, *, slots=(0, 1, 2)):
    stencils=scene.levels[level].stencils
    offsets,terms=subdivision_tables(stencils)
    return _HEADER+f"""RWBuffer<uint> Previous : register(u{slots[level-1]});
RWBuffer<uint> Position : register(u{slots[level]});
"""+array("uint","Offsets",(f"{n}u" for n in offsets))+array("uint2","Terms",(f"uint2({i}u,0x{bits(weight):08x}u)" for i,weight in terms))+_THREAD+f"""void RasterSubdivideCS(uint3 id:SV_DispatchThreadID){{
    uint i=id.x;if(i>={len(stencils)}u)return;
    precise float3 p=0;
    for(uint q=Offsets[i];q<Offsets[i+1u];++q){{
        uint2 term=Terms[q];uint j=term.x*3u;
        precise float3 old=asfloat(uint3(Previous[j],Previous[j+1u],Previous[j+2u]));
        p+=old*asfloat(term.y);
    }}
    Position[i*3u]=asuint(p.x);Position[i*3u+1u]=asuint(p.y);Position[i*3u+2u]=asuint(p.z);
}}
"""


def subdivide_stencils(scene, level, *, slots):
    """Same ordered binary32 calculation, with an immutable byte-address table."""
    count = len(scene.levels[level].stencils)
    terms = 4 * (count + 1)
    return _HEADER + f"""RWBuffer<uint> Previous : register(u{slots[level-1]});
RWBuffer<uint> Position : register(u{slots[level]});
ByteAddressBuffer Stencils : register(t0);
""" + _THREAD + f"""void RasterSubdivideStencilsCS(uint3 id:SV_DispatchThreadID){{
    uint i=id.x;if(i>={count}u)return;
    uint begin=Stencils.Load(4u*i),end=Stencils.Load(4u*(i+1u));
    precise float3 p=0;
    for(uint q=begin;q<end;++q){{
        uint at={terms}u+8u*q;
        uint j=Stencils.Load(at)*3u;
        uint weight=Stencils.Load(at+4u);
        precise float3 old=asfloat(uint3(Previous[j],Previous[j+1u],Previous[j+2u]));
        p+=old*asfloat(weight);
    }}
    Position[i*3u]=asuint(p.x);Position[i*3u+1u]=asuint(p.y);Position[i*3u+2u]=asuint(p.z);
}}
"""


def final_mesh(scene, *, position_slot=None, mapped_vertices=(), mapped_indices=(), zero_normals=False):
    level=scene.levels[-1];offsets=[0];pairs=[];indices=[]
    for row in level.normal_pairs():pairs.extend(row);offsets.append(len(pairs))
    for a,b,c,d in level.faces:indices.extend((a,b,c,a,c,d))
    slot = scene.iterations if position_slot is None else position_slot
    attributes = ""
    corner = "i"
    uv = "uint2(0,0)"
    vertex_count = len(level.positions)
    if mapped_vertices:
        indices = mapped_indices
        attributes = array("uint3", "Corner", (f"uint3({i}u,0x{bits(x):08x}u,0x{bits(y):08x}u)"
                                             for i, x, y in mapped_vertices))
        corner, uv = "Corner[i].x", "Corner[i].yz"
        vertex_count = len(mapped_vertices)
    normal_tables = array("uint","Offsets",(f"{x}u" for x in offsets))+array("uint2","Pairs",(u(p) for p in pairs))
    normal_source = f"""    precise float3 p=LoadPosition({corner}),accum=0;
    bool valid=all(isfinite(p));
    for(uint q=Offsets[{corner}];q<Offsets[{corner}+1u];++q){{
        uint2 pair=Pairs[q];precise float3 a=LoadPosition(pair.x)-p,b=LoadPosition(pair.y)-p;
        precise float aa=dot(a,a),bb=dot(b,b);
        if(all(isfinite(a))&&all(isfinite(b))&&isfinite(aa)&&isfinite(bb)&&aa>={f(2**-28)}&&bb>={f(2**-28)}){{
            precise float divisor=aa*bb;
            accum+=cross(a,b)*rsqrt(divisor);
        }}else valid=false;
    }}
    precise float nn=dot(accum,accum);float3 normal=0;
    if(valid&&all(isfinite(accum))&&isfinite(nn)&&nn>={f(2**-16)})normal=accum*rsqrt(nn);
"""
    if zero_normals:
        normal_tables = ""
        normal_source = f"    precise float3 p=LoadPosition({corner});\n    float3 normal=0;\n"
    return _HEADER+f"""RWBuffer<uint> Position : register(u{slot});
RWByteAddressBuffer Vertices : register(u3);
RWBuffer<uint> Indices : register(u4);
"""+normal_tables+array("uint","Fan",(f"{x}u" for x in indices))+attributes+f"""
float3 LoadPosition(uint i){{i*=3u;return asfloat(uint3(Position[i],Position[i+1u],Position[i+2u]));}}
"""+_THREAD+f"""void RasterMeshCS(uint3 id:SV_DispatchThreadID){{
    uint i=id.x;
    if(i<{len(indices)}u)Indices[i]=Fan[i];
    if(i>={vertex_count}u)return;
{normal_source}    Vertices.Store3(i*32u,asuint(p));Vertices.Store3(i*32u+12u,asuint(normal));
    Vertices.Store2(i*32u+24u,{uv});
}}
"""


def generated_final_mesh_tables(scene):
    """The same face order, normal-pair order and mapped UV bits as final_mesh."""
    offsets, pairs = [0], []
    for row in scene.levels[-1].normal_pairs():
        pairs.extend(row)
        offsets.append(len(pairs))
    corner = tuple((index, bits(u), bits(v)) for index,u,v in scene.vertices)
    return offsets, scene.indices, pairs, corner


def final_mesh_topology(scene, *, position_slot, layout):
    level=scene.levels[-1]
    vertex_count, index_count = len(scene.vertices), len(scene.indices)
    fan, pairs, corner, _ = layout
    corner_source = f"uint3 corner=Topology.Load3({corner}u+12u*i);"
    if scene.normals == "zero":
        normal_source = "    precise float3 p=LoadPosition(corner.x);\n    float3 normal=0;\n"
    else:
        normal_source = f"""    precise float3 p=LoadPosition(corner.x),accum=0;
    bool valid=all(isfinite(p));
    for(uint q=Topology.Load(4u*corner.x);q<Topology.Load(4u*(corner.x+1u));++q){{
        uint2 pair=Topology.Load2({pairs}u+8u*q);precise float3 a=LoadPosition(pair.x)-p,b=LoadPosition(pair.y)-p;
        precise float aa=dot(a,a),bb=dot(b,b);
        if(all(isfinite(a))&&all(isfinite(b))&&isfinite(aa)&&isfinite(bb)&&aa>={f(2**-28)}&&bb>={f(2**-28)}){{
            precise float divisor=aa*bb;
            accum+=cross(a,b)*rsqrt(divisor);
        }}else valid=false;
    }}
    precise float nn=dot(accum,accum);float3 normal=0;
    if(valid&&all(isfinite(accum))&&isfinite(nn)&&nn>={f(2**-16)})normal=accum*rsqrt(nn);
"""
    return _HEADER+f"""RWBuffer<uint> Position : register(u{position_slot});
RWByteAddressBuffer Vertices : register(u3);
RWBuffer<uint> Indices : register(u4);
ByteAddressBuffer Topology : register(t0);
float3 LoadPosition(uint i){{i*=3u;return asfloat(uint3(Position[i],Position[i+1u],Position[i+2u]));}}
"""+_THREAD+f"""void RasterMeshTopologyCS(uint3 id:SV_DispatchThreadID){{
    uint i=id.x;
    if(i<{index_count}u)Indices[i]=Topology.Load({fan}u+4u*i);
    if(i>={vertex_count}u)return;
    {corner_source}
{normal_source}    Vertices.Store3(i*32u,asuint(p));Vertices.Store3(i*32u+12u,asuint(normal));
    Vertices.Store2(i*32u+24u,corner.yz);
}}
"""


def instance(scene):
    return _HEADER+"""RWBuffer<uint> Instance : register(u5);
RWBuffer<uint> Args : register(u6);
"""+_THREAD+f"""void RasterInstanceCS(uint3 id:SV_DispatchThreadID){{
    uint i=id.x;
    if(i<20u)Instance[i]=(i==0u||i==5u||i==10u||i==15u)?asuint(1.0):0u;
    if(i<5u)Args[i]=i==0u?{len(scene.levels[-1].faces)*6}u:(i==1u?1u:0u);
}}
"""


_FADE="""uint4 Fade64(uint4 old,uint4 target,uint fade){
    uint factor=min(fade>>1u,32767u);
    uint inverse=min(32768u-(fade>>1u),32767u);
    // Two separately truncated signed high products; every operand is positive.
    return (((old*inverse)>>16u)+((target*factor)>>16u))<<1u;
}
uint Pack(uint4 code){return code.x|(code.y<<8u)|(code.z<<16u)|(code.w<<24u);}
"""


_SIGNED_FADE="""int4 Fade64(int4 old,int4 target,uint fade){
    int halfFade=int(fade>>1u);
    int toward=clamp(halfFade,-32768,32767);
    int away=clamp(32768-halfFade,-32768,32767);
    int4 words=((old*away)>>16)+((target*toward)>>16);
    // Reproduce packed signed sixteen-bit addition and left shift.
    return ((words*2+32768)&65535)-32768;
}
uint Pack(uint4 code){return code.x|(code.y<<8u)|(code.z<<16u)|(code.w<<24u);}
"""


def _image_parts(scene,index, *, image_slot=7, _catalog_private_noise=False):
    tex=scene.textures[index];w,h=tex["width"],tex["height"]
    signed = tex.get("signed_lanes", False)
    lane = "int4" if signed else "uint4"
    coverage_max = "131072.0" if signed else "65536.0"
    metadata=[];body=[]
    for li,layer in enumerate(tex["layers"]):
        rgba=u(tuple(x<<7 for x in layer["rgba8"]))
        if signed:
            rgba = f"int4({rgba})"
        if layer["type"]=="glow_rect":
            # Every arithmetic boundary stays binary32 in the emitted kernel.
            body.append(f"""{{
        precise float2 center={v(layer['center'])}*float2({w},{h});
        precise float2 radius=max({v(layer['radius'])}*float2({w},{h}),{f(2**-16)});
        precise float2 halfSize={v(layer['half_size'])}*float2({w},{h});
        precise float2 d=max(abs(float2(pixel)-center)-halfSize,0.0);
        precise float2 square=radius*radius;
        precise float a=1.0-(d.x*d.x/square.x+d.y*d.y/square.y);
        if(a>0.0){{
            precise float exponent=0.25/{f(layer['power'] or 2**-16)};
            precise float coverage=pow(saturate(a),exponent)*{f(layer['alpha']*65536)};
            uint factor=(uint)round(clamp(coverage,0.0,{coverage_max}));
            color=Fade64(color,{rgba},factor);
        }}
    }}""")
        else:
            flattened=[];starts=[0]
            for edges in layer["edges"]:
                for a,b in edges:flattened.append((a[0],a[1],b[0]-a[0],b[1]-a[1]))
                starts.append(len(flattened))
            metadata.append(array("int4",f"Glyph{li}",("int4("+",".join(str(x) for x in e)+")" for e in flattened)))
            metadata.append(array("uint",f"GlyphStarts{li}",(str(x)+"u" for x in starts)))
            metadata.append(array("uint4",f"GlyphBounds{li}",("uint4("+",".join(str(x)+"u" for x in box)+")"
                                                            for box in layer["pixel_bounds"])))
            body.append(f"""{{
        uint covered=0u;
        for(uint sy=0u;sy<4u;++sy)for(uint sx=0u;sx<4u;++sx){{
            int2 sampleQ=int2(pixel)*65536+int2((2u*sx+1u)*8192u,(2u*sy+1u)*8192u);
            bool insideAny=false;
            for(uint glyph=0u;glyph<{len(layer['edges'])}u;++glyph){{
                uint4 bounds=GlyphBounds{li}[glyph];
                if(any(pixel<bounds.xy)||any(pixel>=bounds.zw))continue;
                bool inside=false;
                for(uint e=GlyphStarts{li}[glyph];e<GlyphStarts{li}[glyph+1u];++e){{
                    int4 edge=Glyph{li}[e];int dy=edge.w;
                    if(dy!=0 && ((edge.y>sampleQ.y)!=(edge.y+dy>sampleQ.y))){{
                        // Differences are exact bounded signed integers before conversion.
                        int py=sampleQ.y-edge.y,px=sampleQ.x-edge.x;
                        precise float fraction=float(py)/float(dy);
                        precise float crossing=float(edge.z)*fraction;
                        if(float(px)<crossing)inside=!inside;
                    }}
                }}
                insideAny=insideAny||inside;
            }}
            covered+=insideAny?1u:0u;
        }}
        uint coverage=(covered*255u+8u)/16u;
        color=Fade64(color,{rgba},coverage*257u);
    }}""")
    base = u(tuple(x << 7 for x in tex["base_rgba8"]))
    packed = "color>>7u"
    if signed:
        base = f"int4({base})"
        packed = "uint4(color>>7)&255u"
    if "gradient_noise2d" in tex:
        import nw06_raster_noise
        metadata.insert(0, nw06_raster_noise._private_hlsl(tex) if _catalog_private_noise
                        else nw06_raster_noise.hlsl(tex))
        base = "GradientNoiseBase(pixel)"
    return (_HEADER, f"RWBuffer<uint> Image : register(u{image_slot+index});\n",
            _SIGNED_FADE if signed else _FADE, *metadata, _THREAD,
            f"""void RasterImageCS(uint3 id:SV_DispatchThreadID){{
    uint i=id.x;if(i>={w*h}u)return;uint2 pixel=uint2(i%{w}u,i/{w}u);
    {lane} color={base};
    """, "\n    ".join(body), f"\n    Image[i]=Pack({packed});\n}}\n")



def image(scene, index, *, image_slot=7):
    return "".join(_image_parts(scene, index, image_slot=image_slot))


def mip(scene,index,level, *, image_slot=7):
    layout=mip_layout(scene.textures[index]);offset,w,h=layout[level];prior,pw,ph=layout[level-1]
    return _HEADER+f"RWBuffer<uint> Image : register(u{image_slot+index});\n"+_THREAD+f"""void RasterMipCS(uint3 id:SV_DispatchThreadID){{
    uint i=id.x;if(i>={w*h}u)return;uint2 p=uint2(i%{w}u,i/{w}u)*2u;
    uint4 total=0;
    for(uint y=0u;y<2u;++y)for(uint x=0u;x<2u;++x){{
        uint2 q=min(p+uint2(x,y),uint2({pw-1}u,{ph-1}u));
        uint code=Image[{prior}u+q.x+{pw}u*q.y];
        uint4 rgba=uint4(code,code>>8u,code>>16u,code>>24u)&255u;
        total+=(rgba&252u)>>2u;
    }}
    Image[{offset}u+i]=total.x|(total.y<<8u)|(total.z<<16u)|(total.w<<24u);
}}
"""


_INTERPOLANTS="""struct RasterVarying {
    float4 position:SV_Position;
    float2 uv0:TEXCOORD0;float3 color0:COLOR0;
    float2 uv1:TEXCOORD1;float3 color1:COLOR1;
};
"""


_GROUP_INTERPOLANTS="""struct RasterGroupVarying {
    float4 position:SV_Position;
    float2 uv:TEXCOORD0;
    float3 diffuse:COLOR0;
    float3 specular:COLOR1;
};
"""


def _matrix(rows):return "float3x3("+",".join(f(x) for row in rows for x in row)+")"


def vertex(scene, *, tracked_pass=False):
    clock=scene.clock;n,d,s,b=(clock[x] for x in ("numerator","denominator","samples_per_beat","event_beats"))
    transforms=[]
    for i,stage in enumerate(scene.stages):
        transforms.append(f"precise float3 scale{i}={v(stage['scale'])};")
        if "x_scale_track" in stage:
            start,end,offset_start,offset_end=stage["x_scale_track"]
            transforms.append(f"precise float a{i}=saturate((float(eventQ16)-{f(start)})/{f(end-start)});")
            transforms.append(f"scale{i}.x+={f(offset_start)}+({f(offset_end)}-{f(offset_start)})*a{i};")
        matrix=_matrix(rotation(stage["rotation_turns"]))
        transforms.append(f"world=mul(world*scale{i},{matrix})+{v(stage['translation'])};")
        transforms.append(f"normal=mul(normal/scale{i},{matrix});")
    camera=scene.camera;camrot=_matrix(rotation(camera["euler_radians"],False))
    near,far=camera["near"],camera["far"]
    materials=[]
    clock_shader = ""
    point_source = []
    points = (("", scene.light), ("Aux", scene.light_aux))
    for suffix, light in points:
        if light is None:
            continue
        point_source.append(f"""    precise float3 toLight{suffix}={v(light['position'])}-world;
    precise float distance2{suffix}=dot(toLight{suffix},toLight{suffix});float lambert{suffix}=0;
    bool validLight{suffix}=all(isfinite(toLight{suffix}))&&isfinite(distance2{suffix})&&distance2{suffix}>={f(2**-8)};
    if(validLight{suffix})lambert{suffix}=max(0.0,dot(normal,toLight{suffix}*rsqrt(distance2{suffix})));
    float inRange{suffix}=validLight{suffix}&&distance2{suffix}<={f(light['range']**2)}?1.0:0.0;
""")
    directional_source = ""
    if scene.directional is not None:
        toward = tuple(-x for x in scene.directional['direction'])
        directional_source = (f"    precise float3 directionalToward={v(toward)};\n"
                              "    float directionalLambert=max(0.0,dot(normal,directionalToward));\n")
    for i, light in enumerate(scene.directional_pair):
        toward = tuple(-x for x in light["direction"])
        directional_source += (f"    precise float3 directionalToward{i}={v(toward)};\n"
                               f"    precise float directionalLambert{i}=max(0.0,dot(normal,directionalToward{i}));\n")
    for i,pas in enumerate(scene.passes):
        coord="cameraNormal" if pas["coordinates"]=="camera_normal" else "view"
        shift = v(pas["uv_translation"])
        if tracked_pass and projection.FIELD in pas:
            clock_shader = projection.hlsl(pas[projection.FIELD], f(pas["uv_translation"][0]))
            y,z=pas["uv_translation"][1:]
            shift = f"float3(ProjectionTranslationX(Tick),{f(y)},{f(z)})"
        materials.append(f"outv.uv{i}=(mul({coord}*{v(pas['uv_scale'])},{_matrix(rotation(pas['uv_rotation']))})+{shift}).xy;")
        terms = [v(pas['emissive'])]
        for suffix, light in points:
            if light is not None:
                terms.append(f"inRange{suffix}*{f(light['amplitude'])}*({v(pas['ambient'])}*{v(light['ambient'])}+lambert{suffix}*{v(pas['diffuse'])}*{v(light['diffuse'])})")
        if scene.directional is not None:
            sun = scene.directional
            terms.append(f"{f(sun['amplitude'])}*({v(pas['ambient'])}*{v(sun['ambient'])}+directionalLambert*{v(pas['diffuse'])}*{v(sun['color'])})")
        for slot, sun in enumerate(scene.directional_pair):
            terms.append(f"{f(sun['amplitude'])}*({v(pas['ambient'])}*{v(sun['ambient'])}"
                         f"+directionalLambert{slot}*{v(pas['diffuse'])}*{v(sun['color'])})")
        materials.append(f"outv.color{i}=saturate({'+'.join(terms)});")
    return _HEADER+"cbuffer RasterTime:register(b0){uint Tick;};\nBuffer<uint> Instance:register(t2);\n"+_INTERPOLANTS+clock_shader+"""struct RasterVertex{float3 position:POSITION;float3 normal:NORMAL;float2 uv:TEXCOORD0;uint instance_id:SV_InstanceID;};
float4 InstanceRow(uint row){uint i=row*4u;return asfloat(uint4(Instance[i],Instance[i+1u],Instance[i+2u],Instance[i+3u]));}
RasterVarying RasterVS(RasterVertex input){
    RasterVarying outv=(RasterVarying)0;
    precise float4x4 instance=float4x4(InstanceRow(0u),InstanceRow(1u),InstanceRow(2u),InstanceRow(3u));
    precise float3 world=mul(float4(input.position,1),instance).xyz;
    precise float3 normal=mul(float4(input.normal,0),instance).xyz;
"""+f"""    uint tick=min(Tick,{scene.duration}u);
    uint sample=(tick/{d}u)*{n}u+((tick%{d}u)*{n}u)/{d}u;
    uint beatQ16=(sample/{s}u)*65536u+((sample%{s}u)*65536u)/{s}u;
    uint eventQ16=beatQ16/{b}u;
    """+"\n    ".join(transforms)+f"""
    precise float nn=dot(normal,normal);
    if(all(isfinite(normal))&&isfinite(nn)&&nn>={f(2**-36)}&&nn<={f(2**20)})normal*=rsqrt(nn);else normal=0;
    precise float3 view=mul(world-{v(camera['position'])},transpose({camrot}));
    precise float3 cameraNormal=mul(normal,transpose({camrot}));
"""+"".join(point_source)+directional_source+f"""    outv.position=float4(view.xy*{v(camera['projection_scale'])},view.z*{f(far/(far-near))}-{f(near*far/(far-near))},view.z);
    """+"\n    ".join(materials)+"\n    return outv;\n}\n"


def pixel(scene,index, *, grouped=False):
    texture=scene.textures[index];layout=mip_layout(texture);max_level=len(layout)-1
    slot = 0 if grouped else index
    varyings = _GROUP_INTERPOLANTS if grouped else _INTERPOLANTS
    varying_type = "RasterGroupVarying" if grouped else "RasterVarying"
    uv = "input.uv" if grouped else f"input.uv{index}"
    color = "texel.rgb*input.diffuse+input.specular" if grouped else f"texel.rgb*input.color{index}"
    return _HEADER+f"Buffer<uint> Image:register(t{slot});\n"+varyings+array("uint3","Mips",(u(row) for row in layout))+f"""
float4 Decode(uint code){{return float4(uint4(code,code>>8u,code>>16u,code>>24u)&255u)/255.0;}}
float4 Bilinear(float2 wrapped,uint level){{
    uint3 mip=Mips[level];precise float2 p=wrapped*float2(mip.yz)-0.5;
    int2 base=int2(floor(p));precise float2 fraction=p-float2(base);
    uint2 a=uint2((base+int2(mip.yz))%int2(mip.yz));
    uint2 b=(a+1u)%mip.yz;
    float4 c00=Decode(Image[mip.x+a.x+a.y*mip.y]);
    float4 c10=Decode(Image[mip.x+b.x+a.y*mip.y]);
    float4 c01=Decode(Image[mip.x+a.x+b.y*mip.y]);
    float4 c11=Decode(Image[mip.x+b.x+b.y*mip.y]);
    precise float4 top=c00+(c10-c00)*fraction.x,bottom=c01+(c11-c01)*fraction.x;
    return top+(bottom-top)*fraction.y;
}}
float4 RasterPS({varying_type} input):SV_Target{{
    float2 uv={uv};bool valid=all(isfinite(uv))&&all(abs(uv)<=4096.0);
    float2 safeUV=valid?uv:float2(0,0);
    // Derivatives execute uniformly even when a neighboring UV is invalid.
    precise float2 dx=ddx(safeUV)*float2({texture['width']},{texture['height']});
    precise float2 dy=ddy(safeUV)*float2({texture['width']},{texture['height']});
    precise float rho2=max(dot(dx,dx),dot(dy,dy));
    float lod=0;
    if(isfinite(rho2)&&rho2>1.0)lod=min(0.5*log2(rho2),{f(max_level)});
    if(!valid)return float4(0,0,0,1);
    precise float2 wrapped=uv-floor(uv);
    uint lo=(uint)floor(lod),hi=min(lo+1u,{max_level}u);
    float4 a=Bilinear(wrapped,lo),b=Bilinear(wrapped,hi);
    precise float4 texel=a+(b-a)*(lod-float(lo));
    return float4({color},1);
}}
"""


def output(scene):
    x,y,w,h=scene.viewport
    late=film_screen_layers_hlsl.shader_source(scene.layers,w,h,raster_step_tables=True)
    apply=f"if(pixel.x>={x}u&&pixel.x<{x+w}u&&pixel.y>={y}u&&pixel.y<{y+h}u)color=nwSLApply(color,pixel-uint2({x}u,{y}u),min(Tick,{scene.duration}u));" if scene.layers else ""
    return _HEADER+"""cbuffer RasterTime:register(b0){uint Tick;};
Texture2D<float4> Color:register(t0);
RWByteAddressBuffer Output:register(u0);
"""+late+f"""
[numthreads(8,8,1)]
void RasterOutputCS(uint3 id:SV_DispatchThreadID){{
    uint2 pixel=id.xy;if(pixel.x>={scene.width}u||pixel.y>={scene.height}u)return;
    float3 color=Color.Load(int3(pixel,0)).rgb;
    {apply}
    Output.Store4((pixel.x+{scene.width}u*pixel.y)*16u,asuint(float4(color,1)));
}}
"""
