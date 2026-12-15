// Stored finite support. Every scalar primitive rounds separately; no FMA or
// reassociation is part of this contract. Signed FTZ is explicit at boundaries.
float patchRound(float value) {
    uint bits=asuint(value);
    return (bits&0x7f800000u)==0u?asfloat(bits&0x80000000u):value;
}
float patchAdd(float a,float b) { precise float r=patchRound(a)+patchRound(b);return patchRound(r); }
float patchSub(float a,float b) { precise float r=patchRound(a)-patchRound(b);return patchRound(r); }
float patchMul(float a,float b) { precise float r=patchRound(a)*patchRound(b);return patchRound(r); }
float patchDiv(float a,float b) { precise float r=patchRound(a)/patchRound(b);return patchRound(r); }
float patchDot(float3 a,float3 b) {
    return patchAdd(patchAdd(patchMul(a.x,b.x),patchMul(a.y,b.y)),patchMul(a.z,b.z));
}
float3 patchPoint(float4x4 inverse,float3 value,bool position) {
    precise float3 outValue=float3(patchDot(inverse[0].xyz,value),patchDot(inverse[1].xyz,value),patchDot(inverse[2].xyz,value));
    if(position)outValue=float3(patchAdd(outValue.x,inverse[0].w),patchAdd(outValue.y,inverse[1].w),patchAdd(outValue.z,inverse[2].w));
    return outValue;
}
float3 patchVector(uint address) {
    return asfloat(uint3(finitePatchWords[address],finitePatchWords[address+1u],finitePatchWords[address+2u]));
}
bool traceFinitePatchObject(ObjectFrame pose,uint i,float3 origin,float3 ray,float begin,float rayEnd,bool occlusion,inout Hit hit) {
    uint selected=finitePatchFields[pose.fieldId];
    if(selected==0u)return traceObject(pose,i,origin,ray,begin,rayEnd,hit);
    precise float3 localOrigin=patchPoint(pose.inverse,origin,true);
    precise float3 direction=patchPoint(pose.inverse,ray,false);
    if(!all(isfinite(localOrigin)) || !all(isfinite(direction)) || !isfinite(begin) || !isfinite(rayEnd))return false;
    precise float sigma=((finitePatchParity[i>>5u]>>(i&31u))&1u)!=0u?-1.0:1.0;
    uint range=4u*(selected-1u),first=finitePatchRanges[range],count=finitePatchRanges[range+1u];
    bool found=false;
    [loop] for(uint face=0u;face<count;++face){
        uint address=20u*(first+face);
        float3 o=patchVector(address),n=patchVector(address+4u);
        uint corners=finitePatchWords[address+3u],both=finitePatchWords[address+7u];
        precise float3 delta=float3(patchSub(o.x,localOrigin.x),patchSub(o.y,localOrigin.y),patchSub(o.z,localOrigin.z));
        precise float denominator=patchDot(n,direction),numerator=patchDot(n,delta);
        if(!isfinite(denominator) || !isfinite(numerator) || denominator==0.0)continue;
        if(!occlusion && both==0u && patchMul(sigma,denominator)>=0.0)continue;
        precise float distance=patchDiv(numerator,denominator);
        if(!(begin<=distance && distance<rayEnd))continue;
        if(distance>hit.distance || (distance==hit.distance && (found || i>=hit.objectId)))continue;
        precise float3 localPoint=float3(patchAdd(localOrigin.x,patchMul(distance,direction.x)),
            patchAdd(localOrigin.y,patchMul(distance,direction.y)),patchAdd(localOrigin.z,patchMul(distance,direction.z)));
        if(!all(isfinite(localPoint)) || any(localPoint<pose.low) || any(localPoint>pose.high))continue;
        delta=float3(patchSub(localPoint.x,o.x),patchSub(localPoint.y,o.y),patchSub(localPoint.z,o.z));
        precise float u=patchDot(delta,patchVector(address+8u)),v=patchDot(delta,patchVector(address+12u));
        float4 edge=asfloat(uint4(finitePatchWords[address+16u],finitePatchWords[address+17u],finitePatchWords[address+18u],finitePatchWords[address+19u]));
        precise float e1=patchAdd(patchAdd(patchMul(edge.x,u),patchMul(edge.y,v)),asfloat(finitePatchWords[address+11u]));
        precise float e2=patchAdd(patchAdd(patchMul(edge.z,u),patchMul(edge.w,v)),asfloat(finitePatchWords[address+15u]));
        if(!all(isfinite(float4(u,v,e1,e2))) || u<0.0 || v<0.0 || e1<0.0 || (corners==4u && e2<0.0))continue;
        precise float sign=sigma;
        if((occlusion || both!=0u) && patchMul(sign,denominator)>0.0)sign=-sign;
        precise float3 localNormal=float3(patchMul(sign,n.x),patchMul(sign,n.y),patchMul(sign,n.z));
        precise float3 worldNormal=float3(patchDot(float3(pose.inverse[0].x,pose.inverse[1].x,pose.inverse[2].x),localNormal),
            patchDot(float3(pose.inverse[0].y,pose.inverse[1].y,pose.inverse[2].y),localNormal),
            patchDot(float3(pose.inverse[0].z,pose.inverse[1].z,pose.inverse[2].z),localNormal));
        precise float magnitude=max(abs(worldNormal.x),max(abs(worldNormal.y),abs(worldNormal.z)));
        if(!all(isfinite(worldNormal)) || magnitude==0.0)continue;
        worldNormal=float3(patchDiv(worldNormal.x,magnitude),patchDiv(worldNormal.y,magnitude),patchDiv(worldNormal.z,magnitude));
        precise float square=patchDot(worldNormal,worldNormal);
        if(!isfinite(square) || square<=0.0)continue;
        precise float length=sqrt(square);
        hit.normal=float3(patchDiv(worldNormal.x,length),patchDiv(worldNormal.y,length),patchDiv(worldNormal.z,length));
        hit.distance=distance;hit.objectId=i;hit.localHit=localPoint;hit.finitePatch=1u;
        hit.position=float3(patchAdd(origin.x,patchMul(ray.x,distance)),patchAdd(origin.y,patchMul(ray.y,distance)),patchAdd(origin.z,patchMul(ray.z,distance)));
        found=true;
    }
    return found;
}
