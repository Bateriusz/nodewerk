// Per-render-tick GPU state. No authoring payload and no raster dependence.
// Shared ABI: 64-byte camera/header, 96-byte object records, 32-byte lights.
// History uses two full slices: current first, exact sampled predecessor second.
RWByteAddressBuffer preparedScene : register(u1);
uint preparedStride(){return 64u+96u*word(8)+32u*word(52);}
Camera readPreparedCamera(uint base){
    Camera c;
    c.eye=asfloat(preparedScene.Load3(base));
    c.target=asfloat(preparedScene.Load3(base+12));
    c.up=asfloat(preparedScene.Load3(base+24));
    c.lens=asfloat(preparedScene.Load4(base+36));
    return c;
}

#if defined(OBJECT_COUNT)
uint preparedBase(uint tick){
#if FILM_CAPTURE_DEPTH
    // At tick zero both slices have identical state.
    return tick==preparedScene.Load(52u)?0u:preparedStride();
#else
    return 0u;
#endif
}
ObjectFrame readPreparedFrame(uint base,uint index){
    uint p=base+64u+96u*index;
    ObjectFrame f;
    f.inverse=float4x4(asfloat(preparedScene.Load4(p)),
                        asfloat(preparedScene.Load4(p+16)),
                        asfloat(preparedScene.Load4(p+32)),
                        asfloat(preparedScene.Load4(p+48)));
    f.low=asfloat(preparedScene.Load3(p+64));
    f.high=asfloat(preparedScene.Load3(p+76));
    f.stepScale=asfloat(preparedScene.Load(p+88));
    f.fieldId=preparedScene.Load(p+92);
    return f;
}
Light readPreparedLight(uint base,uint index){
    uint p=base+64u+96u*OBJECT_COUNT+32u*index;
    Light l;
    l.position=asfloat(preparedScene.Load3(p));
    l.color=asfloat(preparedScene.Load3(p+12));
    l.intensity=asfloat(preparedScene.Load(p+24));
    l.range=asfloat(preparedScene.Load(p+28));
    return l;
}
uint predecessorTick(uint tick){
    uint step=tick/FILM_STEP_TICKS;
    return step?(step-1u)*FILM_STEP_TICKS:0u;
}
bool preparedResetBetween(uint past,uint tick){
    uint base=word(96),n=word(100),lo=0,hi=n;
    while(lo<hi){uint mid=lo+(hi-lo)/2;if(word(base+4*mid)<=past)lo=mid+1;else hi=mid;}
    return lo<n && word(base+4*lo)<=tick;
}
// One lane per instance/light, plus the single camera/header lane.
// Each write owns a disjoint record. The package inserts a UAV barrier
// before any renderer reads this buffer; there is no inter-group spin wait.
[numthreads(GROUP_X,GROUP_Y,1)]
void FilmPrepare(uint3 group:SV_GroupID,uint lane:SV_GroupIndex){
    uint i=group.x*(GROUP_X*GROUP_Y)+lane;
    uint t=min(presentationTick,(uint)FILM_DURATION_TICKS);
    uint base=0u;
#if FILM_CAPTURE_DEPTH
    if(group.z!=0){base=preparedStride();t=predecessorTick(t);}
#endif
    uint action=actionAt(t);
    if(i==0){
        Camera c=cameraAt(t);
        preparedScene.Store3(base,asuint(c.eye));
        preparedScene.Store3(base+12,asuint(c.target));
        preparedScene.Store3(base+24,asuint(c.up));
        preparedScene.Store4(base+36,asuint(c.lens));
        preparedScene.Store2(base+52,uint2(t,action));
        uint ready=0;
#if FILM_CAPTURE_DEPTH
        if(group.z==0 && t>=FILM_STEP_TICKS && !preparedResetBetween(predecessorTick(t),t))ready=1;
#endif
        preparedScene.Store(base+60,ready);
    }
    if(i<OBJECT_COUNT){
        ObjectFrame f=frameAt(i,action);
        uint p=base+64u+96u*i;
        [unroll] for(uint row=0;row<4;++row)preparedScene.Store4(p+16u*row,asuint(f.inverse[row]));
        preparedScene.Store3(p+64,asuint(f.low));
        preparedScene.Store3(p+76,asuint(f.high));
        preparedScene.Store2(p+88,uint2(asuint(f.stepScale),f.fieldId));
    }
    if(i<LIGHT_COUNT){
        Light l=lightAt(i,t);
        uint p=base+64u+96u*OBJECT_COUNT+32u*i;
        preparedScene.Store3(p,asuint(l.position));
        preparedScene.Store3(p+12,asuint(l.color));
        preparedScene.Store2(p+24,asuint(float2(l.intensity,l.range)));
    }
}
#endif
