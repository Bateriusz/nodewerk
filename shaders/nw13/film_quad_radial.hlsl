// Ordered quad-fracture NQF1 / prepared layout 1.
// NQF3 radial grid.
// NQF_SHARED_BINDINGS

float radialSin(float x,bool flip){
    precise float square=x*x;
    precise float value=-1.854219680e-4*square+8.314273770e-3;
    value=value*square-1.666585317e-1;
    value=(value*square+1.0)*asfloat(asuint(x)^(flip?0x80000000u:0u));
    return value;
}
void radialSinCos(float angle,out float sn,out float cs){
    precise float turns=trunc(angle*0.15915493667125701904296875)-(angle<0.0?1.0:0.0);
    precise float reduced=angle-turns*6.283185482025146484375;
    precise float pivot=3.1415927410125732421875-reduced;
    precise float magnitude=abs(pivot);
    precise float first=min(magnitude,3.1415927410125732421875-magnitude);
    precise float second=1.57079637050628662109375-first;
    sn=radialSin(first,(asuint(pivot)&0x80000000u)!=0u);
    cs=radialSin(second,magnitude<1.57079637050628662109375);
}

struct RadialAxes { float3 x,y,z; };
RadialAxes radialRotation(float3 angles){
    precise float3 s,c;
    [unroll] for(uint j=0;j<3;++j)radialSinCos(angles[j],s[j],c[j]);
    precise float3 x=float3(c.y*c.z,c.y*s.z,-s.y);
    precise float3 y=float3(-c.x*s.z+(s.x*s.y)*c.z,c.x*c.z+(s.x*s.y)*s.z,s.x*c.y);
    precise float3 z=float3(s.x*s.z+(c.x*s.y)*c.z,-s.x*c.z+(c.x*s.y)*s.z,c.x*c.y);
    RadialAxes axes;
    axes.x=x;axes.y=y;axes.z=z;
    return axes;
}
float3 radialRotate(RadialAxes axes,float3 v){
    precise float3 value=(axes.x*v.x+axes.y*v.y)+axes.z*v.z;
    return value;
}
float3 radialUnit(float3 n){
    // Both passes have a certified lower squared length of 2^-32.
    precise float square=(n.x*n.x+n.y*n.y)+n.z*n.z;
    precise float3 v=n*rsqrt(square);
    return v;
}
float3 radialFace(float3 a,float3 b,float3 c){
    precise float3 x=b-a,y=c-a;
    precise float3 n=float3(x.y*y.z-x.z*y.y,x.z*y.x-x.x*y.z,x.x*y.y-x.y*y.x);
    return radialUnit(n);
}

void fracturePrepare(uint base,uint rank,uint action,inout SceneBranch branch){
    uint row=fractureRank(rank);
    uint place=fracturePlacement(word(row));
    uint group=fractureGroup(word(place));
    uint releases=fractureRank(FRACTURE_COUNT);
    uint binds=releases+8u*FRACTURE_COUNT;
    uint4 corners=word4(row+16u);
    precise float3 front[4],back[4];
    float fan[4];
    float2 uv[4];
    [unroll] for(uint j=0;j<4;++j){
        uint at=binds+32u*corners[j];
        front[j]=vectorAt(at+8u);
        uv[j]=float2(asfloat(word(at+20u)),asfloat(word(at+24u)));
        fan[j]=asfloat(word(at+28u));
    }
    precise float3 center=(((front[0]+front[1])+front[2])+front[3])*0.25;
    precise float shrink=1.0-asfloat(word(group+28u));
    [unroll] for(uint k=0;k<4;++k){
        back[k]=((front[k]-center)*shrink+center)
                +float3(0,-asfloat(word(group+24u))*fan[k],0);
    }
    precise float3 fa=radialFace(front[0],front[1],front[2]);
    precise float3 fb=radialFace(front[0],front[2],front[3]);
    precise float3 ba=radialFace(back[2],back[1],back[0]);
    precise float3 bb=radialFace(back[3],back[2],back[0]);
    precise float3 fsum=fa+fb,bsum=ba+bb;
    uint rng=fractureJump(word(group+8u),14u*word(row+4u));
    precise float3 speed,rate;
    speed.x=fractureRandom(rng);speed.y=fractureRandom(rng);speed.z=fractureRandom(rng);
    fractureRandom(rng);
    rate.z=fractureRandom(rng);rate.y=fractureRandom(rng);rate.x=fractureRandom(rng);
    uint duration=word(group+12u);
    precise float phase=action>=duration?1.0:saturate(float(action)/float(duration));
    precise float clockValue=phase*asfloat(word(group+44u))+asfloat(word(group+48u));
    precise float elapsed=max(0.0,max(0.0,clockValue)+asfloat(word(releases+8u*rank+4u)));
    precise float3 velocity=(2.0*speed-1.0)*vectorAt(group+72u);
    precise float3 angularRate=(2.0*rate-1.0)*vectorAt(group+60u);
    precise float3 angles=(angularRate*6.283185482025146484375)*elapsed;
    RadialAxes axes=radialRotation(angles);
    precise float3 travel=center+velocity*elapsed;
    precise float elapsedSquared=elapsed*elapsed;
    travel.y+=asfloat(word(group+88u))*elapsedSquared;
    precise float3 translation=radialRotate(axes,-center)+travel;
    uint chart=place+480u;
    uint output=fracturePayload(base,rank);
    float3 lo=512.0,hi=-512.0;
    float3 posedF[4],posedB[4];
    [unroll] for(uint v=0;v<4;++v){
        precise float3 fp=radialRotate(axes,front[v])+translation;
        precise float3 bp=radialRotate(axes,back[v])+translation;
        posedF[v]=fractureAffine(chart,fp,true);
        posedB[v]=fractureAffine(chart,bp,true);
        lo=min(lo,min(posedF[v],posedB[v]));
        hi=max(hi,max(posedF[v],posedB[v]));
        float3 fn=radialUnit(v==1u?fa:v==3u?fb:fsum);
        float3 bn=radialUnit(v==1u?ba:v==3u?bb:bsum);
        fractureStore(output+32u*v,posedF[v],fractureAffine(chart,radialRotate(axes,fn),false),uv[v]);
        fractureStore(output+32u*(v+4u),posedB[v],fractureAffine(chart,radialRotate(axes,bn),false),uv[v]);
    }
    [unroll] for(uint a=0;a<4;++a){
        uint b=(a+1u)&3u;
        float3 n=radialUnit(radialFace(back[a],back[b],front[b]));
        n=fractureAffine(chart,radialRotate(axes,n),false);
        uint slot=output+32u*(8u+4u*a);
        fractureStore(slot,posedB[a],n,uv[a]);fractureStore(slot+32u,posedB[b],n,uv[b]);
        fractureStore(slot+64u,posedF[b],n,uv[b]);fractureStore(slot+96u,posedF[a],n,uv[a]);
    }
    precise float3 paddedLow=lo-0x1p-7,paddedHigh=hi+0x1p-7;
    if(all(isfinite(paddedLow)) && all(isfinite(paddedHigh)) && all(paddedLow<=paddedHigh)){
        branch.low=paddedLow;branch.high=paddedHigh;
    }
}
