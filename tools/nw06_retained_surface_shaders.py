"""RDL7 fixed prototype INIT and ordered-surface shader roles.

Prototype topology and numeric controls are typed data. Changes to a body
level, sphere resolution or cylindrical projection never change INIT code.
"""
from dataclasses import replace

import nw06_retained_motion as motion
import nw06_retained_shaders as retained
import nw06_retained_prototype as prototype
from nw06_raster_shaders import f, v


# RDL7 alone uses the bounded R3 arithmetic. Existing retained versions
# keep their original shader text and operations. See the ordered-surface
# numeric contract for coefficient, reduction, FTZ and raw branch bounds.
_BOUNDED_EULER = r'''
void Rdl7SinCos(float turns,out precise float sine,out precise float cosine){
    uint sign=asuint(turns)&0x80000000u;
    precise float absolute=asfloat(asuint(turns)&0x7fffffffu);
    precise float quarter=absolute*4.0;
    uint quadrant=(uint)floor(quarter);
    precise float base=float(quadrant)*.25;
    precise float residual=absolute-base;
    if(residual>.125){residual=residual-.25;quadrant+=1u;}
    precise float a=residual*asfloat(0x40c90fdbu),z=a*a;
    precise float sp=asfloat(0xb2d7322bu);
    sp=asfloat(0x3638ef1du)+z*sp;
    sp=asfloat(0xb9500d01u)+z*sp;
    sp=asfloat(0x3c088889u)+z*sp;
    sp=asfloat(0xbe2aaaabu)+z*sp;
    sp=1.0+z*sp;
    precise float s=a*sp;
    precise float cp=asfloat(0x310f76c7u);
    cp=asfloat(0xb493f27eu)+z*cp;
    cp=asfloat(0x37d00d01u)+z*cp;
    cp=asfloat(0xbab60b61u)+z*cp;
    cp=asfloat(0x3d2aaaabu)+z*cp;
    cp=-.5+z*cp;
    precise float c=1.0+z*cp;
    uint q=quadrant&3u;
    if(q==0u){sine=s;cosine=c;}
    else if(q==1u){sine=c;cosine=-s;}
    else if(q==2u){sine=-s;cosine=-c;}
    else{sine=-c;cosine=s;}
    sine=asfloat(asuint(sine)^sign);
}
float3x3 Euler(float3 turns){
    precise float sx,sy,sz,cx,cy,cz;
    Rdl7SinCos(turns.x,sx,cx);Rdl7SinCos(turns.y,sy,cy);Rdl7SinCos(turns.z,sz,cz);
    precise float3 r0=float3(cy*cz,cy*sz,-sy);
    precise float3 r1=float3(-cx*sz+sx*sy*cz,cx*cz+sx*sy*sz,sx*cy);
    precise float3 r2=float3(sx*sz+cx*sy*cz,-sx*cz+cx*sy*sz,cx*cy);
    return float3x3(r0,r1,r2);
}
'''

_CYLINDRICAL_U = r'''
precise float RgpOffset(float scaled,uint raw){
    uint magnitude=raw&0x7fffffffu;
    if(magnitude!=0u&&magnitude<0x00800000u){
        return (asuint(scaled)&0x7fffffffu)==0u?asfloat(raw&0x80000000u):scaled;
    }
    precise float result=scaled+asfloat(raw);return result;
}
precise float RgpCylindricalU(float x,float z){
    uint xword=asuint(x),zword=asuint(z);
    precise float ax=asfloat(xword&0x7fffffffu),az=asfloat(zword&0x7fffffffu);
    precise float t=min(ax,az)/max(ax,az),r=t;
    bool transformed=t>.5;
    if(transformed){precise float numerator=t-1.0,denominator=t+1.0;r=numerator/denominator;}
    precise float rr=r*r,p=asfloat(0xbd579436u);
    p=asfloat(0x3d70f0f1u)+rr*p;
    p=asfloat(0xbd888889u)+rr*p;
    p=asfloat(0x3d9d89d9u)+rr*p;
    p=asfloat(0xbdba2e8cu)+rr*p;
    p=asfloat(0x3de38e39u)+rr*p;
    p=asfloat(0xbe124925u)+rr*p;
    p=asfloat(0x3e4ccccdu)+rr*p;
    p=asfloat(0xbeaaaaabu)+rr*p;
    p=1.0+rr*p;
    precise float angle=r*p;
    if(transformed)angle=asfloat(0x3f490fdbu)+angle;
    precise float unit=angle/asfloat(0x40c90fdbu);
    if(ax>az)unit=.25-unit;
    if((zword&0x80000000u)!=0u){
        return (xword&0x80000000u)!=0u?1.0-unit:unit;
    }
    return (xword&0x80000000u)!=0u?.5+unit:.5-unit;
}
'''

def group_kernel():
    from nw06_static_group_shader import kernel
    source = kernel()
    old = "uint row = 16u + (12u*countbits(DrawTable[11]) + ordinal)*32u;"
    if source.count(old) != 1:
        raise ValueError("RDL7 static group kernel anchor changed")
    return source.replace(old, "uint row = 32u + (6u*countbits(DrawTable[7])*countbits(DrawTable[24]) + ordinal)*32u;")


_PROTOTYPE_COMMON = """
ByteAddressBuffer Recipe:register(t0);
Buffer<uint> DrawTable:register(t1);
RWByteAddressBuffer Vertices:register(u0);
RWBuffer<uint> Indices:register(u1);
groupshared float3 PositionA[802];
groupshared float3 PositionB[802];
uint Section(uint i){return Recipe.Load(64u+8u*i);}
uint Count(uint i){return Recipe.Load(68u+8u*i);}
float3 Position(uint i,uint bank){return bank==0u?PositionA[i]:PositionB[i];}
precise float DotOrdered(float3 a){
    precise float x=a.x*a.x,y=a.y*a.y,z=a.z*a.z;
    precise float xy=x+y;return xy+z;
}
precise float3 CrossOrdered(float3 a,float3 b){
    precise float3 ab=float3(a.y*b.z,a.z*b.x,a.x*b.y);
    precise float3 ba=float3(a.z*b.y,a.x*b.z,a.y*b.x);return ab-ba;
}
float3 PrototypeNormal(uint alias,uint bank,bool sphere){
    uint welded=Recipe.Load(Section(7u)+4u*alias);
    precise float3 center=Position(welded,bank),sum=0;
    uint begin=Recipe.Load(Section(8u)+4u*alias),end=Recipe.Load(Section(8u)+4u*(alias+1u));
    [loop]for(uint i=begin;i<end;++i){
        uint2 pair=Recipe.Load2(Section(9u)+8u*i);
        precise float3 a=Position(pair.x,bank)-center,b=Position(pair.y,bank)-center;
        precise float aa=DotOrdered(a),bb=DotOrdered(b),denominator=aa*bb;
        if(denominator>1e-20){
            precise float inverse=sphere?1.0/denominator:rsqrt(denominator);
            precise float3 scaled=CrossOrdered(a,b)*inverse;sum=sum+scaled;
        }
    }
    precise float square=DotOrdered(sum);
    return square>1e-20?sum*rsqrt(square):float3(1,0,0);
}
void ExpandPrototype(uint lane,uint bank,bool sphere){
    uint ordinal=Recipe.Load(12u),count=Recipe.Load(32u),first=0u;
    [unroll]for(uint i=0u;i<4u;++i)if(i<ordinal)first+=3u*DrawTable[20u+i];
    float4 control=asfloat(Recipe.Load4(Section(0u)));
    [loop]for(uint corner=lane;corner<3u*count;corner+=64u){
        uint alias=Recipe.Load(Section(10u)+4u*corner);
        uint welded=Recipe.Load(Section(7u)+4u*alias);
        precise float3 position=Position(welded,bank),normal=PrototypeNormal(alias,bank,sphere);
        precise float2 uv=0;
        if(sphere){
            precise float3 scaled=position*control.x;
            uint3 offsets=Recipe.Load3(Section(0u)+4u);
            precise float3 q=float3(RgpOffset(scaled.x,offsets.x),RgpOffset(scaled.y,offsets.y),RgpOffset(scaled.z,offsets.z));
            uv=float2(RgpCylindricalU(q.x,q.z),-q.y);
        }
        uint destination=first+corner;
        Vertices.Store3(32u*destination,asuint(position));
        Vertices.Store3(32u*destination+12u,asuint(normal));
        Vertices.Store2(32u*destination+24u,asuint(uv));
        Indices[destination]=destination;
    }
}
"""

_BOX = """
[numthreads(64,1,1)]
void RetainedBoxCS(uint lane:SV_GroupIndex){
    if(lane<8u)PositionA[lane]=float3(Recipe.Load3(Section(1u)+12u*lane))-.5;
    GroupMemoryBarrierWithGroupSync();
    uint levels=Recipe.Load(20u);
    [loop]for(uint level=0u;level<levels;++level){
        uint4 row=Recipe.Load4(Section(2u)+16u*level);
        [loop]for(uint i=lane;i<row.y;i+=64u){
            uint first=row.z+i,begin=Recipe.Load(Section(3u)+4u*first),end=Recipe.Load(Section(3u)+4u*(first+1u));
            precise float3 value=0;
            [loop]for(uint term=begin;term<end;++term){
                uint2 item=Recipe.Load2(Section(4u)+8u*term);
                precise float3 scaled=Position(item.x,level&1u)*asfloat(item.y);value=value+scaled;
            }
            if((level&1u)==0u)PositionB[i]=value;else PositionA[i]=value;
        }
        GroupMemoryBarrierWithGroupSync();
    }
    ExpandPrototype(lane,levels&1u,false);
}
"""

_SPHERE = """
[numthreads(64,1,1)]
void RetainedSphereCS(uint lane:SV_GroupIndex){
    uint sectors=Recipe.Load(24u),stacks=Recipe.Load(28u),rings=sectors*(stacks+1u);
    [loop]for(uint i=lane;i<rings;i+=64u){
        uint j=i/sectors,k=(i%sectors+(j==0u?0u:1u))%sectors;
        float2 longitude=asfloat(Recipe.Load2(Section(11u)+8u*k));
        float2 latitude=asfloat(Recipe.Load2(Section(12u)+8u*j));
        precise float x=longitude.x*latitude.x,z=longitude.y*latitude.x;
        PositionA[i]=float3(x,latitude.y,z);
    }
    GroupMemoryBarrierWithGroupSync();
    if(lane==0u){
        precise float inverse=asfloat(CapInverse[sectors-8u]);precise float3 bottom=0,top=0;
        [loop]for(uint i=0u;i<sectors;++i){
            uint upper=sectors*stacks+(2u*sectors-2u-i)%sectors;
            precise float3 a=PositionA[i]*inverse,b=PositionA[upper]*inverse;
            bottom=bottom+a;top=top+b;
        }
        PositionA[rings]=bottom;PositionA[rings+1u]=top;
    }
    GroupMemoryBarrierWithGroupSync();
    ExpandPrototype(lane,0u,true);
}
"""


def prototype_kernel(kind):
    if kind not in ("box", "sphere"):
        raise ValueError("unknown retained prototype kernel")
    constants = "" if kind == "box" else "static const uint CapInverse[25]={" + ",".join(
        f"0x{word:08x}u" for word in prototype.CAP_INVERSE_WORDS) + "};\n"
    return constants + _CYLINDRICAL_U + _PROTOTYPE_COMMON + (_BOX if kind == "box" else _SPHERE)


def _bounded_euler(source):
    if source.count(retained.EULER) != 1:
        raise ValueError("RDL7 Euler anchor changed")
    return source.replace(retained.EULER, _BOUNDED_EULER)


def shadow_vertex(scene, light, face):
    return _bounded_euler(motion.shadow_vertex(scene, light, face))


def camera_vertex(scene, model, batch=None):
    view = replace(scene, version=3, model_transform=model)
    source = _bounded_euler(motion.camera_vertex(view))
    if batch is None:
        return source
    # This source-specialized instance recipe is independent of the fixed
    # prototype INIT code. No final geometry is included in either shader.
    helper = f"""precise float3 RepeatRotate(float3 p,float3x3 rows){{
    precise float3 a=p.x*rows[0],b=p.y*rows[1],c=p.z*rows[2];
    precise float3 ab=a+b;return ab+c;
}}
void SurfaceInstance(uint instance,inout precise float3 p,inout precise float3 n){{
    precise float distance=float(instance)*{f(batch['normal_step'])};
    precise float3 offset=n*distance;p=p+offset;
    float3x3 step=Euler({v(batch['rotation_step_turns'])});
    float3x3 repeat=float3x3(1,0,0,0,1,0,0,0,1);
    [loop]for(uint i=0u;i<instance&&i<32u;++i){{
        precise float3 a=RepeatRotate(repeat[0],step),b=RepeatRotate(repeat[1],step),c=RepeatRotate(repeat[2],step);
        repeat=float3x3(a,b,c);
    }}
    p=RepeatRotate(p,repeat);n=RepeatRotate(n,repeat);
    p=p*{f(batch['inner_scale'])};p=p*{f(batch['batch_scale'])};
}}
"""
    marker = "RetainedVarying RetainedCameraVS(RetainedVertex input){"
    if source.count(marker) != 1:
        raise ValueError("RDL7 camera vertex anchor changed")
    source = source.replace(marker, helper+"RetainedVarying RetainedCameraVS(RetainedVertex input,uint instance:SV_InstanceID){")
    return source.replace("Model(u,input.position,input.normal,world,normal);",
                          "SurfaceInstance(instance,input.position,input.normal);Model(u,input.position,input.normal,world,normal);")


def additive_pixel(width, height):
    # Reuse the reviewed packed-mip loads and finite fallback, changing only
    # the explicit source sampler policy from aniso4 to max-axis trilinear.
    source = retained.static_post_pixel(width, height)
    start = source.index("float4 SampleStaticImage(")
    end = source.index("float4 RetainedPostPS(", start)
    levels = len(retained.abi.static_mip_layout(width, height))
    sample = f"""float4 SampleStaticImage(float2 uv,float2 dx,float2 dy){{
    if(!SamplerFinite2(uv)||!SamplerFinite2(dx)||!SamplerFinite2(dy))return SamplerFallback(uv);
    precise float2 x=dx*float2({width},{height}),y=dy*float2({width},{height});
    precise float xx=dot(x,x),yy=dot(y,y),rho=max(xx,yy);
    if(!SamplerFinite2(x)||!SamplerFinite2(y)||!SamplerFinite(rho))return SamplerFallback(uv);
    precise float lod=clamp(.5*log2(max(rho,1e-20)),0.0,{f(levels-1)});
    if(!SamplerFinite(lod))return SamplerFallback(uv);
    uint level=(uint)floor(lod);return lerp(SampleLevel(uv,level),SampleLevel(uv,min(level+1u,{levels-1}u)),frac(lod));
}}
"""
    return (source[:start]+sample+source[end:]).replace("RetainedPostPS", "RetainedAdditivePS")


def opaque_pixel(rgb8):
    return retained.HEADER+retained.VARYING+f"float4 RetainedOpaquePS(RetainedVarying i):SV_Target0{{return float4({v(tuple(x/255 for x in rgb8))},1);}}\n"


def output(scene):
    source = retained.output(scene).replace("Buffer<uint> Image:register(t1);\n", "")
    if scene.screen_layers:
        import film_screen_layers_hlsl as layers
        marker = "[numthreads(8,8,1)]"
        source = source.replace(marker, layers.shader_source(scene.screen_layers, scene.width, scene.height)+"\n"+marker)
        source = source.replace("Output.Store4(", "color=float4(nwSLApply(color.rgb,id.xy,min(Tick,"+str(scene.duration)+"u)),1);\n    Output.Store4(")
    return source
