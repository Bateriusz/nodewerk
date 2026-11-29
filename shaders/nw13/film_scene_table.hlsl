// Immutable, little-endian SRV from film_scene_table.py. Live traversal is
// stackless; no arrays proportional to instance count in a lane or group.
ByteAddressBuffer sceneData : register(t0);
uint sceneObject(uint i) { return sceneData.Load(28)+140*i; }
float3 vectorAt(uint offset) {return asfloat(sceneData.Load3(offset));}
float3 trackAt(uint offset,uint2 span,uint tick) {
    if(span.y==0)return vectorAt(offset);
    uint first=sceneData.Load(44)+20*span.x, end=first+20*(span.y-1);
    if(tick<=sceneData.Load(first))return vectorAt(first+4);
    if(tick>=sceneData.Load(end))return vectorAt(end+4);
    uint lo=1, hi=span.y-1;
    while(lo<hi){uint mid=lo+(hi-lo)/2;if(sceneData.Load(first+20*mid)<tick)lo=mid+1;else hi=mid;}
    uint r=first+20*lo, l=r-20, mode=sceneData.Load(r+16);
    float3 left=vectorAt(l+4);
    if(mode==1)return left;
    float alpha=float(tick-sceneData.Load(l))/float(sceneData.Load(r)-sceneData.Load(l));
    if(mode==2)alpha=alpha*alpha*(3-2*alpha);
    return lerp(left,vectorAt(r+4),alpha);
}
ObjectFrame frameAt(uint index,uint tick) {
    uint obj=sceneObject(index);
    uint geo=sceneData.Load(32)+28*sceneData.Load(obj+4);
    ObjectFrame frame;
    frame.low=vectorAt(geo);frame.high=vectorAt(geo+12);frame.stepScale=asfloat(sceneData.Load(geo+24));
    frame.inverse=float4x4(1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1);
    [loop] for(uint depth=0;depth<OBJECT_COUNT;++depth) {
        uint parent;
        float4x4 local;
        if(sceneData.Load(obj+52)==0 && sceneData.Load(obj+60)==0 && sceneData.Load(obj+68)==0){
            local=float4x4(asfloat(sceneData.Load4(obj+76)),asfloat(sceneData.Load4(obj+92)),
                           asfloat(sceneData.Load4(obj+108)),asfloat(sceneData.Load4(obj+124)));
            parent=sceneData.Load(obj+72);
        }else {
            local=localInverse(trackAt(obj+12,sceneData.Load2(obj+48),tick),
                                    trackAt(obj+24,sceneData.Load2(obj+56),tick),
                                    trackAt(obj+36,sceneData.Load2(obj+64),tick));
            parent=sceneData.Load(obj);
        }
        frame.inverse=mul(frame.inverse,local);
        if(parent==0xffffffffu)break;
        obj=sceneObject(parent);
    } return frame;
}
Material materialAt(uint i){
    uint address=sceneData.Load(36)+36*sceneData.Load(sceneObject(i)+8);
    Material m; m.base=vectorAt(address);m.emission=vectorAt(address+12);m.response=vectorAt(address+24);return m;
}
