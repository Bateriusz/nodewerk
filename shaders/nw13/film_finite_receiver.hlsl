// The box row is a culling envelope. Its visible surface is the local axis plane.
bool traceFiniteReceiver(ObjectFrame pose,uint objectId,float3 origin,float3 ray,float begin,float rayEnd,
                         uint axis,uint u,uint v,float front,float2 halfExtent,float2 uvMin,float2 uvMax,
                         inout Hit hit){
    precise float3 localOrigin=mul(pose.inverse,float4(origin,1)).xyz;
    precise float3 localRay=mul(pose.inverse,float4(ray,0)).xyz;
    if(!(front*localRay[axis]<0.0))return false;
    precise float distance=-localOrigin[axis]/localRay[axis];
    if(!(distance>=begin && distance<rayEnd))return false;
    if(distance>hit.distance || (distance==hit.distance && objectId>=hit.objectId))return false;
    precise float2 planePoint=float2(localOrigin[u],localOrigin[v])+float2(localRay[u],localRay[v])*distance;
    if(!all(abs(planePoint)<=halfExtent))return false;
    float3 localNormal=0;localNormal[axis]=front;
    hit.distance=distance;
    hit.position=origin+ray*distance;
    hit.localHit=0;hit.localHit[u]=planePoint.x;hit.localHit[v]=planePoint.y;
    hit.normal=normalize(mul(localNormal,(float3x3)pose.inverse));
    hit.receiverUV=lerp(uvMin,uvMax,0.5+0.5*planePoint/halfExtent);
    hit.finiteReceiver=1u;
    hit.objectId=objectId;
    return true;
}
