// The player creates R32_UINT typed buffer SRVs (not raw SRVs). NFS1 offsets are bytes.
Buffer<uint> sceneWords : register(t0);
uint word(uint b){return sceneWords[b/4];}
uint2 word2(uint b){return uint2(word(b),word(b+4));}
uint3 word3(uint b){return uint3(word(b),word(b+4),word(b+8));}
uint4 word4(uint b){return uint4(word(b),word(b+4),word(b+8),word(b+12));}
float3 vectorAt(uint offset) {return asfloat(word3(offset));}
float3 trackAt(uint offset,uint2 span,uint tick) {
    if(span.y==0)return vectorAt(offset);
    uint first=word(44)+20*span.x, end=first+20*(span.y-1);
    if(tick<=word(first))return vectorAt(first+4);
    if(tick>=word(end))return vectorAt(end+4);
    uint lo=1, hi=span.y-1;
    while(lo<hi){uint mid=lo+(hi-lo)/2;if(word(first+20*mid)<tick)lo=mid+1;else hi=mid;}
    uint r=first+20*lo, l=r-20, mode=word(r+16);
    float3 left=vectorAt(l+4);
    if(mode==1)return left;
    float alpha=float(tick-word(l))/float(word(r)-word(l));
    if(mode==2)alpha=alpha*alpha*(3-2*alpha);
    return lerp(left,vectorAt(r+4),alpha);
}
Camera readShot(uint p,uint t) {
    Camera c;c.eye=trackAt(p+16,word2(p+68),t);c.target=trackAt(p+28,word2(p+76),t);
    c.up=vectorAt(p+40);c.lens=asfloat(word4(p+52));return c;
}
Camera cameraAt(uint t){
    uint base=word(80),lo=0,hi=word(84)-1;
    while(lo<hi){uint mid=lo+(hi-lo+1)/2;if(word(base+84*mid)<=t)lo=mid;else hi=mid-1;}
    uint p=base+84*lo;Camera c=readShot(p,t);uint4 shot=word4(p);
    if(lo && shot.w && t-shot.x<shot.z){
        Camera prev=readShot(p-84,t);float w=float(t-shot.x)/shot.z;
        if(shot.w==2)w=w*w*(3-2*w);
        c.eye=lerp(prev.eye,c.eye,w);c.target=lerp(prev.target,c.target,w);
    } return c;
}
