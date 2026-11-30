// Immutable, little-endian SRV from film_scene_table.py. Live traversal is
// stackless; no arrays proportional to instance count in a lane or group.
uint sceneObject(uint i) { return word(28)+140*i; }
ObjectFrame frameAt(uint index,uint tick) {
    uint obj=sceneObject(index);
    ObjectFrame frame;
    frame.fieldId=word(obj+4);
    uint geo=word(32)+28*frame.fieldId;
    frame.low=vectorAt(geo);frame.high=vectorAt(geo+12);frame.stepScale=asfloat(word(geo+24));
    frame.inverse=float4x4(1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1);
    [loop] for(uint depth=0;depth<OBJECT_COUNT;++depth) {
        uint parent;
        float4x4 local;
        if(word(obj+52)==0 && word(obj+60)==0 && word(obj+68)==0){
            local=float4x4(asfloat(word4(obj+76)),asfloat(word4(obj+92)),
                           asfloat(word4(obj+108)),asfloat(word4(obj+124)));
            parent=word(obj+72);
        }else {
            local=localInverse(trackAt(obj+12,word2(obj+48),tick),
                                    trackAt(obj+24,word2(obj+56),tick),
                                    trackAt(obj+36,word2(obj+64),tick));
            parent=word(obj);
        }
        // Avoid multiplying a cached inverse by identity on every candidate.
        if(depth==0)frame.inverse=local;
        else frame.inverse=mul(frame.inverse,local);
        if(parent==0xffffffffu)break;
        obj=sceneObject(parent);
    } return frame;
}
struct SceneBranch { float3 low; uint next; float3 high; uint leaf; };
SceneBranch readBranch(uint address){
    uint4 a=word4(address), b=word4(address+16);
    SceneBranch node;
    node.low=asfloat(a.xyz);node.next=a.w;node.high=asfloat(b.xyz);node.leaf=b.w;
    return node;
}
Material materialAt(uint i){
    uint address=word(36)+36*word(sceneObject(i)+8);
    Material m; m.base=vectorAt(address);m.emission=vectorAt(address+12);m.response=vectorAt(address+24);return m;
}
bool inWindow(uint2 span,uint t){
    if(span.y==0xffffffffu)return true;
    uint lo=0, hi=span.y,base=word(72)+8*span.x;
    [loop] while(lo<hi){uint mid=lo+(hi-lo)/2;if(word(base+mid*8)<=t)lo=mid+1;else hi=mid;}
    // HLSL scalar logical operators need not short-circuit. Never form
    // an out-of-span predecessor address for an empty/before-first window.
    if(lo==0)return false;
    return t<word(base+8*(lo-1)+4);
}
Light lightAt(uint index,uint t){
    uint a=word(48)+48*index;
    Light l;l.position=trackAt(a,word2(a+32),t);l.color=vectorAt(a+12);
    l.intensity=inWindow(word2(a+40),t)?asfloat(word(a+24)):0;
    l.range=asfloat(word(a+28));return l;
}
