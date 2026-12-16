float3 fractureCyclic(float3 p,uint axis){return axis==0u?p.yzx:axis==1u?p.zxy:p;}
float3 fracturePosition(uint p){return asfloat(preparedScene.Load3(p));}
float3 fractureNormal(uint p){return asfloat(preparedScene.Load3(p+12u));}
float2 fractureTexcoord(uint p){return asfloat(preparedScene.Load2(p+24u));}

bool traceFracture(uint i,uint stateBase,float3 origin,float3 direction,float begin,float rayEnd,
                   bool occlusion,inout Hit hit){
    uint rank=i-FRACTURE_FIRST;
    uint payload=fracturePayload(stateBase,rank);
    bool reflected=(word(fracturePlacement(word(fractureRank(rank)))+12u)&8u)!=0u;
    precise float3 magnitude=abs(direction);
    uint k=magnitude.x>=magnitude.y && magnitude.x>=magnitude.z?0u:magnitude.y>=magnitude.z?1u:2u;
    precise float3 ray=fractureCyclic(direction,k);
    if(!(all(abs(origin)<=512.0)&&all(magnitude<=2.0)&&abs(ray.z)>=0.5&&
         begin>=0.0&&begin<rayEnd&&rayEnd<=256.0))return false;
    precise float2 shear=ray.xy/ray.z;
    precise float reciprocal=1.0/ray.z;
    bool reverse=(ray.z<0.0)!=!reflected;
    float best=hit.distance;
    uint ordinal=0xffffffffu;
    uint3 address=0;
    precise float3 barycentric=0, world=0;
    [loop] for(uint j=0;j<12;++j){
        uint strip=8u+4u*((j-4u)>>1u);
        uint3 vertices=j<2u?uint3(0,j+1u,j+2u):j<4u?uint3(j+4u,j+3u,4u):
                       (j&1u)?uint3(strip,strip+2u,strip+3u):uint3(strip,strip+1u,strip+2u);
        uint3 a=payload+32u*vertices;
        precise float3 p=fracturePosition(a.x),q=fracturePosition(a.y),s=fracturePosition(a.z);
        precise float3 A=fractureCyclic(p-origin,k),B=fractureCyclic(q-origin,k),C=fractureCyclic(s-origin,k);
        precise float2 x=A.xy-A.z*shear,y=B.xy-B.z*shear,z=C.xy-C.z*shear;
        precise float3 edges=float3(y.x*z.y-y.y*z.x,z.x*x.y-z.y*x.x,x.x*y.y-x.y*y.x);
        if(reverse)edges=-edges;
        precise float determinant=(edges.x+edges.y)+edges.z;
        if(any(edges<0.0)||!(determinant>=0x1p-100))continue;
        precise float3 weights=edges/determinant;
        precise float depth=((weights.x*A.z+weights.y*B.z)+weights.z*C.z)*reciprocal;
        if(!(depth>=begin&&depth<rayEnd))continue;
        precise float3 candidate=origin+depth*direction;
        precise float3 low=min(p,min(q,s))-0x1p-10,high=max(p,max(q,s))+0x1p-10;
        if(any(candidate<low)||any(candidate>high))continue;
        if(occlusion)return true;
        if(depth>best || (depth==best && (i>hit.objectId || ordinal!=0xffffffffu ||
            (i==hit.objectId && j>=hit.quadOrdinal))))continue;
        best=depth;ordinal=j;world=candidate;address=a;barycentric=weights;
    }
    if(ordinal==0xffffffffu)return false;
    precise float3 w=barycentric;
    precise float3 n=w.x*fractureNormal(address.x)+w.y*fractureNormal(address.y)+w.z*fractureNormal(address.z);
    precise float square=(n.x*n.x+n.y*n.y)+n.z*n.z;
    hit.distance=best;hit.objectId=i;hit.position=world;
    hit.normal=square>=1e-20?n/sqrt(square):float3(0,0,0);
    hit.quadOrdinal=ordinal;
    hit.quadUV=w.x*fractureTexcoord(address.x)+w.y*fractureTexcoord(address.y)+w.z*fractureTexcoord(address.z);
    return true;
}
