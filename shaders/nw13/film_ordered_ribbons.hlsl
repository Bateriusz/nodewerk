uint ribbonBase(){return word(112)+4u*word(116);}
uint ribbonCount(){return word(ribbonBase()+16u);}
uint ribbonMarkers(){return ribbonBase()+32u+word(ribbonBase()+12u);}
uint ribbonLine(uint index){return ribbonMarkers()+96u+72u*index;}
uint ribbonPrepared(uint base,uint index){
    uint extra=0u;
#if defined(FRACTURE_COUNT)
    extra=768u*FRACTURE_COUNT+16u;
#endif
    return base+preparedParticleOffset()+extra+1024u*index;
}
precise float ribbonDot(float3 a,float3 b){return (a.x*b.x+a.y*b.y)+a.z*b.z;}
float3 ribbonUnit(float3 v){
    precise float square=ribbonDot(v,v);
    return square>1e-20?v/sqrt(square):float3(1,0,0);
}
float3x3 ribbonBasis(Camera camera){
    float3 forward=ribbonUnit(camera.target-camera.eye);
    float3 right=ribbonUnit(cross(forward,camera.up));
    return float3x3(right,ribbonUnit(cross(right,forward)),forward);
}
float2 ribbonSlope(float2 uv,Camera camera){
    precise float2 slope=((uv*2.0-1.0)*tan(radians(camera.lens.x)*0.5))*float2(camera.lens.y,-1);
    return slope;
}

#if defined(NW_RIBBON_PREPARE_V1)
groupshared Camera ribbonCamera;

float3 ribbonAnchor(uint marker,float3 local){
    uint first=ribbonMarkers()+48u*marker;
    precise float3 result;
    [unroll] for(uint axis=0u;axis<3u;++axis){
        float4 row=asfloat(word4(first+16u*axis));
        result[axis]=ribbonDot(row.xyz,local)+row.w;
    }
    return result;
}
float3 ribbonCenter(float3 anchor,float3 delta,float sag,uint index){
    precise float phase=float(index)/31.0;
    precise float u=(float(index)-15.5)/15.5;
    precise float3 center=anchor+delta*phase;
    center.y=max(0.0,center.y-(1.0-u*u)*sag);
    return center;
}
void ribbonPrepare(uint base,uint i,Camera camera){
    uint row=ribbonLine(i), outBase=ribbonPrepared(base,i);
    float3 a=ribbonAnchor(word(row+8u),vectorAt(row+16u));
    float3 b=ribbonAnchor(word(row+12u),vectorAt(row+28u));
    precise float3 delta=b-a;
    precise float divided=asfloat(word(row+40u))/31.0;
    precise float lengthSquared=((divided*31.0)*divided)*31.0;
    precise float sag=sqrt(max(0.0,lengthSquared-ribbonDot(delta,delta)))*0.4;
    float width=asfloat(word(row+44u))*0.5;
    float3x3 basis=ribbonBasis(camera);
    float3 at=ribbonCenter(a,delta,sag,0u), earlier=at;
    [loop] for(uint index=0u;index<32u;++index){
        float3 later=ribbonCenter(a,delta,sag,min(31u,index+1u));
        float3 tangent=ribbonUnit(earlier-later);
        // Reflection changes the sign of a cross product. Keep the original
        // first edge (V=0) in the reflected world chart.
        precise float3 offset=-cross(tangent,basis[2])*width;
        [unroll] for(uint side=0u;side<2u;++side){
            precise float3 relative=(side==0u?at+offset:at-offset)-camera.eye;
            precise float3 view=float3(ribbonDot(relative,basis[0]),ribbonDot(relative,basis[1]),ribbonDot(relative,basis[2]));
            preparedScene.Store4(outBase+32u*index+16u*side,uint4(asuint(view),0u));
        }
        earlier=at;
        at=later;
    }
}
#endif

#if defined(NW_RIBBON_COMPOSITE_V1)
float3 ribbonTexel(uint base,uint side,int2 xy){
    uint2 wrapped=uint2(xy)&(side-1u);
    uint texel=word(base+4u*(wrapped.x+side*wrapped.y));
    return float3(texel&255u,(texel>>8u)&255u,(texel>>16u)&255u)/255.0;
}
float3 ribbonMip(uint mip,float2 uv){
    uint side=64u>>mip;
    uint base=ribbonLine(ribbonCount())+(16384u-4u*side*side)/3u*4u;
    float2 texel=frac(uv)*float(side)-0.5;
    int2 index=int2(floor(texel));
    float2 f=frac(texel);
    return lerp(lerp(ribbonTexel(base,side,index),ribbonTexel(base,side,index+int2(1,0)),f.x),
                lerp(ribbonTexel(base,side,index+int2(0,1)),ribbonTexel(base,side,index+1),f.x),f.y);
}
float3 ribbonTexture(float2 uv,float2 dx,float2 dy){
    dx*=64.0;
    dy*=64.0;
    if(!all(isfinite(dx)) || !all(isfinite(dy)) || any(abs(dx)>=256.0) || any(abs(dy)>=256.0))return ribbonMip(6u,0.0);
    float a=dx.x*dx.x+dy.x*dy.x;
    float b=dx.y*dx.y+dy.y*dy.y;
    float c=dx.x*dx.y+dy.x*dy.y;
    float large=(a+b+length(float2(a-b,2.0*c)))*0.5;
    float major=sqrt(large);
    float minor=major>0.0?abs(dx.x*dy.y-dx.y*dy.x)/major:0.0;
    float footprint=max(1.0,max(minor,major*0.25));
    float lod=min(6.0,log2(footprint));
    uint level=uint(floor(lod));
    uint upper=min(6u,level+1u);
    uint taps=clamp(uint(ceil(major/footprint)),1u,4u);
    float2 axis=a>=b?float2(large-b,c):float2(c,large-a);
    float norm=length(axis);
    float2 step=norm>0.0?axis*(major/(norm*64.0)):float2(0,0);
    float3 color=0;
    [loop] for(uint i=0u;i<taps;++i){
        float2 at=uv+step*((i+0.5)/taps-0.5);
        color+=lerp(ribbonMip(level,at),ribbonMip(upper,at),frac(lod));
    }
    return color/float(taps);
}
precise float ribbonEdge(float2 a,float2 b){return a.x*b.y-a.y*b.x;}
precise float ribbonDepth(float z,float2 lens){
    return saturate((lens.y/(lens.y-lens.x))*(1.0-lens.x/z));
}
float3 ribbonQ8(float3 color){
    precise float3 bytes=saturate(color)*255.0+0.5;
    return floor(bytes)/255.0;
}
float3 ribbonBlend(float3 color,uint first,uint3 ids,uint edges,uint corners,float2 ray,float2 step,float2 lens,float depth){
    float3 a=asfloat(preparedScene.Load3(first+16u*ids.x));
    float3 b=asfloat(preparedScene.Load3(first+16u*ids.y));
    float3 c=asfloat(preparedScene.Load3(first+16u*ids.z));
    precise float2 sa=a.xy-ray*a.z, sb=b.xy-ray*b.z, sc=c.xy-ray*c.z;
    precise float3 weight=float3(ribbonEdge(sb,sc),ribbonEdge(sc,sa),ribbonEdge(sa,sb));
    precise float total=(weight.x+weight.y)+weight.z;
    if(total==0.0 || (total>0.0?any(weight<0.0):any(weight>0.0)))return color;
    uint zero=(weight.x==0.0?1u:0u)|(weight.y==0.0?2u:0u)|(weight.z==0.0?4u:0u);
    if(zero!=0u){
        if((zero&(zero-1u))==0u){if((zero&edges)==0u)return color;}
        else if(((7u^zero)&corners)==0u)return color;
    }
    precise float3 bary=weight/total;
    precise float z=ribbonDot(bary,float3(a.z,b.z,c.z));
    if(z<lens.x || z>lens.y || ribbonDepth(z,lens)>depth)return color;
    float3 u=ids>>1u, v=ids&1u;
    precise float2 uv=float2(ribbonDot(bary,u),ribbonDot(bary,v));
    precise float3 d0=cross(b,c), d1=cross(c,a), d2=cross(a,b);
    precise float3 ex=float3(d0.x,d1.x,d2.x), ey=float3(d0.y,d1.y,d2.y);
    precise float2 dx=float2(ribbonDot(ex,u-uv.x),ribbonDot(ex,v-uv.y))*step.x/total;
    precise float2 dy=float2(ribbonDot(ey,u-uv.x),ribbonDot(ey,v-uv.y))*step.y/total;
    return ribbonQ8((2.0*ribbonTexture(uv,dx,dy))*color);
}
float3 ribbonComposite(float3 color,int2 pixel,Camera camera,uint base,float opaque){
    int2 local=pixel-RIBBON_ORIGIN;
    if(any(local<0) || any(local>=RIBBON_EXTENT))return color;
    float3x3 basis=ribbonBasis(camera);
    float lens=tan(radians(camera.lens.x)*0.5);
    precise float2 scale=lens*float2(camera.lens.y,-1);
    precise float2 ray=ribbonSlope((float2(local)+0.5)/float2(RIBBON_EXTENT),camera);
    precise float2 step=2.0*scale/float2(RIBBON_EXTENT);
    precise float3 direction=(basis[2]+ray.x*basis[0])+ray.y*basis[1];
    float2 clip=camera.lens.zw;
    float depth=opaque<=clip.y?ribbonDepth(opaque,clip):1.0;
    color=ribbonQ8(color);
    [loop] for(uint i=0u;i<ribbonCount();++i){
        uint row=ribbonLine(i);
        if(!boundHit(camera.eye,direction,clip.x,clip.y,vectorAt(row+48u),vectorAt(row+60u)))continue;
        uint prepared=ribbonPrepared(base,i);
        [loop] for(uint strip=0u;strip<31u;++strip){
            uint a=2u*strip;
            color=ribbonBlend(color,prepared,a+uint3(3,2,0),7u,strip==0u?7u:3u,ray,step,clip,depth);
            color=ribbonBlend(color,prepared,a+uint3(3,0,1),strip==0u?3u:2u,strip==0u?4u:0u,ray,step,clip,depth);
        }
    }
    return color;
}
#endif
