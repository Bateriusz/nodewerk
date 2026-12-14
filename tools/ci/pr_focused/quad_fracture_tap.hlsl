// Disposable tail of the ordinary sample entry. The producers and barriers are unchanged.
    uint observerPixel=pixel.x+FRAME_WIDTH*pixel.y;
    if(observerPixel>=2624u && observerPixel<3032u){
        uint firstHalf=3u*(observerPixel-2624u);
        uint3 halves;
        [unroll] for(uint j=0u;j<3u;++j){
            uint index=firstHalf+j;
            uint address=4u*(index/2u);
            uint wordBits=0u;
            // Five uint maps leave three unwritten words at the alignment boundary.
            if(address<884u || address>=896u)wordBits=preparedScene.Load(address);
            halves[j]=(wordBits>>(16u*(index&1u)))&65535u;
        }
        outputImage.Store4(observerPixel*16u,asuint(float4(float3(halves),1.0)));
        return;
    }
    if(observerPixel>=3032u){
        if(observerPixel!=3032u)return;
        uint record[60];
        [unroll] for(uint j=0u;j<60u;++j)record[j]=0u;
        record[0]=0x51544631u;
        record[1]=1u;
        record[2]=t;
        record[3]=action;
        record[4]=asuint(float(REFIT_COORD_LIMIT));
        uint2 shadowPixel=t==0u?uint2(30u,38u):uint2(34u,38u);
        float3 forward=normalize(cam.target-cam.eye),right=normalize(cross(forward,cam.up));
        float3 up=normalize(cross(right,forward));
        float3 shadowOrigin=0,toward=0;
        float shadowEnd=0;
        uint receiver=0xffffffffu;
        bool enabled=false;
        [loop] for(uint job=0u;job<7u;++job){
            bool shadow=job>=3u;
            if(shadow&&!enabled)break;
            uint2 observed=job==2u?shadowPixel:uint2(21u,18u);
            float2 uv=(float2(observed)+0.5)/float2(FRAME_WIDTH,FRAME_HEIGHT);
            float2 q=(uv*2-1)*tan(radians(cam.lens.x)*0.5)*float2(cam.lens.y,-1);
            float3 cameraRay=normalize(forward+q.x*right+q.y*up);
            float projection=dot(cameraRay,forward);
            float3 origin=shadow?shadowOrigin:cam.eye;
            float3 ray=shadow?toward:cameraRay;
            float begin=shadow?0.0:cam.lens.z/projection;
            float end=shadow?(job==5u?1.0:shadowEnd):cam.lens.w/projection;
            uint ignored=(job==1u||job==4u)?FRACTURE_FIRST:
                job==6u?FRACTURE_FIRST+1u:(shadow?receiver:0xffffffffu);
            Hit hit;
            bool found=trace(FILM_OBJECT_ARG origin,ray,begin,end,ignored,stateBase,shadow,hit);
            if(job==0u){
                record[5]=refitRayEligible(cam.eye,ray)?1u:0u;
                record[6]=found?1u:0u;
                record[7]=hit.objectId;
                record[8]=found && hit.objectId>=FRACTURE_FIRST?hit.quadOrdinal:0xffffffffu;
                record[9]=asuint(hit.distance);
                record[10]=asuint(hit.position.x);record[11]=asuint(hit.position.y);record[12]=asuint(hit.position.z);
                record[13]=asuint(hit.normal.x);record[14]=asuint(hit.normal.y);record[15]=asuint(hit.normal.z);
                if(found && hit.objectId>=FRACTURE_FIRST){
                    record[16]=asuint(hit.quadUV.x);record[17]=asuint(hit.quadUV.y);
                }
                record[22]=asuint(ray.x);record[23]=asuint(ray.y);record[24]=asuint(ray.z);
                record[25]=asuint(begin);record[26]=asuint(end);
            }else if(job==1u){
                record[18]=found?1u:0u;
                record[19]=hit.objectId;
                record[20]=found && hit.objectId>=FRACTURE_FIRST?hit.quadOrdinal:0xffffffffu;
                record[21]=asuint(hit.distance);
            }else if(job==2u){
                receiver=hit.objectId;
                record[27]=found?1u:0u;
                record[28]=receiver;
                record[29]=asuint(hit.distance);
                record[30]=asuint(hit.position.x);record[31]=asuint(hit.position.y);record[32]=asuint(hit.position.z);
                record[33]=asuint(hit.normal.x);record[34]=asuint(hit.normal.y);record[35]=asuint(hit.normal.z);
                record[36]=asuint(ray.x);record[37]=asuint(ray.y);record[38]=asuint(ray.z);
#if FILM_CACHE_LIGHTS
                Light light=cachedLights[0];
#else
                Light light=readPreparedLight(stateBase,0u);
#endif
                float3 delta=light.position-hit.position;
                float d=length(delta);
                toward=d>=EPS?delta/d:0;
                float cosine=dot(hit.normal,toward);
                shadowOrigin=hit.position+toward*4*EPS;
                shadowEnd=d-2*EPS;
                enabled=found && SHADOWS && light.intensity!=0 && d<light.range && d>=EPS && cosine>0;
                record[39]=enabled?1u:0u;
                record[40]=refitRayEligible(shadowOrigin,toward)?1u:0u;
                record[45]=asuint(shadowOrigin.x);record[46]=asuint(shadowOrigin.y);record[47]=asuint(shadowOrigin.z);
                record[48]=asuint(toward.x);record[49]=asuint(toward.y);record[50]=asuint(toward.z);
                record[51]=asuint(shadowEnd);record[52]=asuint(cosine);record[53]=asuint(d);
                record[54]=shadowPixel.x;record[55]=shadowPixel.y;
            }else{
                record[38u+job]=found?1u:0u;
            }
        }
        [unroll] for(uint j=0u;j<40u;++j){
            uint firstHalf=3u*j;
            uint3 halves;
            [unroll] for(uint k=0u;k<3u;++k){
                uint index=firstHalf+k;
                halves[k]=(record[index/2u]>>(16u*(index&1u)))&65535u;
            }
            outputImage.Store4((3032u+j)*16u,asuint(float4(float3(halves),1.0)));
        }
        return;
    }
    uint2 oldOrdinarySite=pixel.xy;
    bool preserveColor=all(oldOrdinarySite==uint2(21u,18u))||
                       all(oldOrdinarySite==uint2(20u,38u))||
                       all(oldOrdinarySite==uint2(30u,38u))||
                       all(oldOrdinarySite==uint2(34u,38u));
    float3 retainedColor=0;
    if(preserveColor){
        float depth;retainedColor=scenePixel(int2(oldOrdinarySite),cam,t,stateBase,FILM_OBJECT_ARG depth);
    }
    outputImage.Store4(observerPixel*16u,asuint(float4(retainedColor,1)));
    return;
