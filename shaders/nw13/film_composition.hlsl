// Whole-film title and credit pass, after the authored scene's tone mapping.
cbuffer Params : register(b0) { uint globalSample; };
RWByteAddressBuffer outputImage : register(u0);
Buffer<uint> titleAtlas : register(t0);

[numthreads(8,8,1)]
void FilmCompose(uint3 id : SV_DispatchThreadID) {
    if(id.x>=1920u || id.y>=1080u)return;
    const uint pixel=16u*(id.y*1920u+id.x);
    uint words; titleAtlas.GetDimensions(words);
    if(words<7u)return;
    if(titleAtlas[0]!=0x31414643u)return;
    const uint titles=titleAtlas[1], scoreEnd=titleAtlas[2], finalEnd=titleAtlas[3];
    if(titles>100u || titleAtlas[4]!=titles || scoreEnd==0u || scoreEnd>finalEnd ||
       titleAtlas[5]!=1920u || titleAtlas[6]!=1080u || globalSample>=finalEnd)return;
    const bool hasCoda=finalEnd>scoreEnd;
    const uint rows=titles+(hasCoda?1u:0u);
    if(words<7u+10u*rows)return;
    const bool closing=hasCoda && globalSample>=scoreEnd;
    float3 color=0.0;
    bool writePixel=closing;
    const uint first=closing?titles:0u, last=closing?rows:titles;
    [loop] for(uint i=first;i<last;i++){
        uint row=7u+10u*i, begin=titleAtlas[row], end=titleAtlas[row+1u];
        if(globalSample<begin || globalSample>=end)continue;
        uint x=titleAtlas[row+2u],y=titleAtlas[row+3u],w=titleAtlas[row+4u],h=titleAtlas[row+5u];
        if(id.x<x || id.y<y || id.x-x>=w || id.y-y>=h)continue;
        uint at=(id.y-y)*w+id.x-x, start=titleAtlas[row+6u];
        if(start>=words || (at>>2u)>=words-start)continue;
        uint mask=(titleAtlas[start+(at>>2u)] >> (8u*(at&3u))) & 255u;
        float alpha=1.0;
        if(!closing) {
            float u=float(globalSample-begin)/float(end-begin);
            float fi=asfloat(titleAtlas[row+7u]), fo=asfloat(titleAtlas[row+8u]);
            float v=u<fi?u/fi:u>fo?(1.0-u)/(1.0-fo):1.0;
            alpha=floor(255.0*v*v*(3.0-2.0*v)+0.5)/255.0;
        }
        if(!mask || alpha<=0.0)continue;
        [branch] if(!writePixel) color=saturate(asfloat(outputImage.Load3(pixel)));
        color=lerp(color,1.0,alpha*float(mask)/255.0);
        writePixel=true;
    }
    if(writePixel)outputImage.Store4(pixel,asuint(float4(color,1.0)));
}
