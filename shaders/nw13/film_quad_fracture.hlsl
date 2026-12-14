// Ordered quad-fracture NQF1 / prepared layout 1.
uint fractureBase(){return word(112)+4u*word(116);}
uint fractureGroup(uint group){return fractureBase()+32u+96u*group;}
uint fracturePlacement(uint placement){return fractureGroup(word(fractureBase()+16u))+552u*placement;}
uint fractureRank(uint rank){return fracturePlacement(word(fractureBase()+20u))+96u*rank;}
uint fracturePayload(uint base,uint rank){return base+preparedParticleOffset()+768u*rank;}
float3 fractureSafeUnit(float3 v){
    precise float square=v.x*v.x+v.y*v.y+v.z*v.z;
    return square<1e-20?float3(1,0,0):v/sqrt(square);
}
float3 fractureQuadNormal(float3 a,float3 b,float3 c){
    precise float3 ab=b-a, ac=c-a;
    precise float3 n=float3(ab.y*ac.z-ab.z*ac.y,ab.z*ac.x-ab.x*ac.z,ab.x*ac.y-ab.y*ac.x);
    return fractureSafeUnit(n);
}
float3 fractureAffine(uint first,float3 p,bool position){
    precise float3 v;
    [unroll] for(uint j=0;j<3;++j){
        float4 row=asfloat(word4(first+16u*j));
        v[j]=row.x*p.x+row.y*p.y+row.z*p.z+(position?row.w:0.0);
    }
    return v;
}
float3 fractureNoise(float3 p){
    uint table=fractureRank(word(fractureBase()+24u));
    int3 floorP=int3(floor(p));
    uint3 cell=uint3(floorP)&255u;
    precise float3 f=p-float3(floorP);
    precise float3 w=saturate(f*f*f*(10.0+f*(6.0*f-15.0)));
    precise float3 value=0;
    [loop] for(uint corner=0;corner<8;++corner){
        uint3 offset=uint3(corner&1u,(corner>>1u)&1u,corner>>2u);
        uint x=word(table+4u*(cell.x+offset.x));
        uint y=word(table+4u*(x+cell.y+offset.y));
        uint z=word(table+4u*(y+cell.z+offset.z));
        int3 g=asint(word4(table+2048u+16u*(z&15u)).xyz);
        precise float3 selected=float3(offset.x?w.x:1.0-w.x,offset.y?w.y:1.0-w.y,offset.z?w.z:1.0-w.z);
        precise float weight=selected.x*selected.y*selected.z;
        value+=weight*float3(g);
    }
    return value;
}
float3 fracturePoint(uint place,uint packed,out float3 uvPoint,out float3 lattice){
    uint3 coord=uint3(packed&1023u,(packed>>10u)&1023u,packed>>20u);
    uint3 tess=word4(place+16u).xyz;
    precise float3 p=float3(coord)/float3(tess)-0.5;
    if((word(place+12u)&1u)==0u)p.y=0;
    lattice=p;
    p=fractureAffine(place+48u,p,true);
    float3 amplitude=vectorAt(place+180u);
    if(any(amplitude!=0.0) && all(abs(p-vectorAt(place+144u))<=vectorAt(place+156u))){
        p+=fractureNoise(p*vectorAt(place+168u))*amplitude;
    }
    uvPoint=p;
    return fractureAffine(place+96u,p,true);
}
float3 fractureInputFace(uint place,uint row){
    uint4 corners=word4(row+16u);
    float3 unused0,unused1;
    float3 a=fracturePoint(place,corners.x,unused0,unused1);
    float3 b=fracturePoint(place,corners.y,unused0,unused1);
    float3 c=fracturePoint(place,corners.z,unused0,unused1);
    return fractureQuadNormal(a,b,c);
}
float2 fractureUV(uint place,uint side,float3 q,float3 uvPoint){
    if(word(place+12u)&4u)return fractureAffine(place+192u+48u*side,uvPoint,true).xy;
    float3 uv;
    if(!(word(place+12u)&1u)){
        uv=float3(side==0u?q.x+0.5:0.5-q.x,0.5-q.z,0);
    }else{
        float3 size=vectorAt(place+532u);
        float signSide=(side&1u)?1:-1;
        switch(side>>1u){
        case 0u:uv=float3((signSide*q.z+0.5)*size.z,(0.5-q.y)*size.y,0);break;
        case 1u:uv=float3((q.x+0.5)*size.x,(0.5-signSide*q.z)*size.z,0);break;
        default:uv=float3((0.5-signSide*q.x)*size.x,(0.5-q.y)*size.y,0);break;
        }
        if(word(place+32u)&2u){
            if(side==4u)uv.x+=size.z;
            if(side==1u)uv.x+=size.z+size.x;
            if(side==5u)uv.x+=2.0*size.z+size.x;
        }
    }
    return fractureAffine(place+192u+48u*side,uv,true).xy;
}
uint fractureJump(uint state,uint n){
    uint multiplier=0x343fdu, increment=0x269ec3u;
    [loop] while(n!=0u){
        if(n&1u)state=multiplier*state+increment;
        increment=multiplier*increment+increment;
        multiplier*=multiplier;
        n>>=1u;
    }
    return state;
}
float fractureRandom(inout uint state){
    uint a=state*0x343fdu+0x269ec3u;
    state=a*0x343fdu+0x269ec3u;
    return float(((state>>10u)&0xffffu)|((a<<6u)&0x3fff0000u))*0x1p-30;
}
float3 fractureRotate(float3 p,float3 s,float3 c){
    precise float3 x=float3(p.x,c.x*p.y-s.x*p.z,s.x*p.y+c.x*p.z);
    precise float3 y=float3(c.y*x.x+s.y*x.z,x.y,-s.y*x.x+c.y*x.z);
    precise float3 z=float3(c.z*y.x-s.z*y.y,s.z*y.x+c.z*y.y,y.z);
    return z;
}
void fractureStore(uint address,float3 position,float3 normal,float2 uv){
    preparedScene.Store4(address,asuint(float4(position,normal.x)));
    preparedScene.Store4(address+16u,asuint(float4(normal.yz,uv)));
}
void fracturePrepare(uint base,uint rank,uint action,inout SceneBranch branch){
    // The recipe bound is proved against the last packed shot endpoint.
    uint lastShot=word(80u)+84u*(word(84u)-1u);
    action=min(action,word(lastShot+4u));
    uint row=fractureRank(rank);
    uint place=fracturePlacement(word(row));
    uint group=fractureGroup(word(place));
    uint4 corners=word4(row+16u);
    float3 front[4],back[4],fn[4],bn[4];
    float2 uv[4];
    precise float3 center;
    [unroll] for(uint i=0;i<4;++i){
        float3 sourceUV,lattice;
        front[i]=fracturePoint(place,corners[i],sourceUV,lattice);
        uv[i]=fractureUV(place,word(row+8u),lattice,sourceUV);
    }
    center=(front[0]+front[1]+front[2]+front[3])*0.25;
    float3 frontA=fractureQuadNormal(front[0],front[1],front[2]);
    float3 frontB=fractureQuadNormal(front[0],front[2],front[3]);
    [unroll] for(uint j=0;j<4;++j){
        uint4 links=word4(row+32u+16u*j);
        precise float3 combined=0;
        [loop] for(uint k=0;k<4;++k){
            if(links[k]==0xffffffffu)break;
            combined+=links[k]==rank?frontA:fractureInputFace(place,fractureRank(links[k]));
        }
        back[j]=center+(1.0-asfloat(word(group+28u)))*(front[j]-center)
                -asfloat(word(group+24u))*fractureSafeUnit(combined);
    }
    fn[0]=fn[2]=fractureSafeUnit(frontA+frontB);fn[1]=frontA;fn[3]=frontB;
    float3 backA=fractureQuadNormal(back[2],back[1],back[0]);
    float3 backB=fractureQuadNormal(back[3],back[2],back[0]);
    bn[0]=bn[2]=fractureSafeUnit(backA+backB);bn[1]=backA;bn[3]=backB;
    uint rng=fractureJump(word(group+8u),word(row+4u)*14u);
    float3 speed;
    speed.x=fractureRandom(rng);speed.y=fractureRandom(rng);speed.z=fractureRandom(rng);
    float delayDraw=fractureRandom(rng);
    float3 rate;
    rate.z=fractureRandom(rng);rate.y=fractureRandom(rng);rate.x=fractureRandom(rng);
    precise float3 offset=center-vectorAt(group+32u);
    precise float radialSquare=offset.x*offset.x+offset.y*offset.y+offset.z*offset.z;
    float exponent=asfloat(word(group+48u));
    float radial=exponent==0.0?1.0:pow(radialSquare,exponent);
    precise float delay=asfloat(word(group+56u))+asfloat(word(group+44u))*radial+
                        asfloat(word(group+52u))*delayDraw;
    precise float time=asfloat(word(group+16u))+asfloat(word(group+20u))*(float(action)/float(word(group+12u)));
    precise float elapsed=max(0.0,time-delay);
    precise float3 velocity=(2.0*speed-1.0)*vectorAt(group+72u)+asfloat(word(group+84u))*frontA;
    precise float3 pose=center+velocity*elapsed;
    pose.y+=asfloat(word(group+88u))*elapsed*elapsed;
    float3 sn,cs;
    sincos((2.0*rate-1.0)*vectorAt(group+60u)*elapsed*6.283185307179586,sn,cs);
    uint output=fracturePayload(base,rank);
    float3 lo=512.0,hi=-512.0;
    float3 posedF[4],posedB[4];
    float normalScale=asfloat(word(place+528u));
    [unroll] for(uint v=0;v<4;++v){
        posedF[v]=fractureAffine(place+480u,pose+fractureRotate(front[v]-center,sn,cs),true);
        posedB[v]=fractureAffine(place+480u,pose+fractureRotate(back[v]-center,sn,cs),true);
        lo=min(lo,min(posedF[v],posedB[v]));hi=max(hi,max(posedF[v],posedB[v]));
        float3 frontN=fractureAffine(place+480u,fractureRotate(fn[v],sn,cs),false)/normalScale;
        float3 backN=fractureAffine(place+480u,fractureRotate(bn[v],sn,cs),false)/normalScale;
        fractureStore(output+32u*v,posedF[v],frontN,uv[v]);
        fractureStore(output+32u*(v+4u),posedB[v],backN,uv[v]);
    }
    [unroll] for(uint a=0;a<4;++a){
        uint b=(a+1u)&3u;
        float3 n=fractureQuadNormal(back[a],back[b],front[b]);
        n=fractureAffine(place+480u,fractureRotate(n,sn,cs),false)/normalScale;
        uint slot=output+32u*(8u+4u*a);
        fractureStore(slot,posedB[a],n,uv[a]);fractureStore(slot+32u,posedB[b],n,uv[b]);
        fractureStore(slot+64u,posedF[b],n,uv[b]);fractureStore(slot+96u,posedF[a],n,uv[a]);
    }
    precise float3 paddedLow=lo-0x1p-7,paddedHigh=hi+0x1p-7;
    // Use the independently certified swept leaf whenever dynamic extrema
    // are unusable. Never intersect their enclosure with the swept interval.
    if(all(isfinite(paddedLow)) && all(isfinite(paddedHigh)) && all(paddedLow<=paddedHigh)){
        branch.low=paddedLow;branch.high=paddedHigh;
    }
}
