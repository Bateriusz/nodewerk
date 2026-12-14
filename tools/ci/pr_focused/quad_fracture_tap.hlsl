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

        // These are the selected center rays from sceneSample, on its prepared camera.
        [unroll] for(uint site=0u;site<2u;++site){
            uint2 observed=site==0u?uint2(21u,18u):shadowPixel;
            float2 uv=(float2(observed)+0.5)/float2(FRAME_WIDTH,FRAME_HEIGHT);
            float3 forward=normalize(cam.target-cam.eye),right=normalize(cross(forward,cam.up));
            float3 up=normalize(cross(right,forward));
            float2 q=(uv*2-1)*tan(radians(cam.lens.x)*0.5)*float2(cam.lens.y,-1);
            float3 ray=normalize(forward+q.x*right+q.y*up);
            float projection=dot(ray,forward);
            float begin=cam.lens.z/projection, limit=cam.lens.w/projection;
            Hit hit;
            bool found=trace(FILM_OBJECT_ARG cam.eye,ray,begin,limit,0xffffffffu,stateBase,false,hit);
            if(site==0u){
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
                Hit ignored;
                bool kept=trace(FILM_OBJECT_ARG cam.eye,ray,begin,limit,FRACTURE_FIRST,stateBase,false,ignored);
                record[18]=kept?1u:0u;
                record[19]=ignored.objectId;
                record[20]=kept && ignored.objectId>=FRACTURE_FIRST?ignored.quadOrdinal:0xffffffffu;
                record[21]=asuint(ignored.distance);
                record[22]=asuint(ray.x);record[23]=asuint(ray.y);record[24]=asuint(ray.z);
                record[25]=asuint(begin);record[26]=asuint(limit);
            }else{
                record[27]=found?1u:0u;
                record[28]=hit.objectId;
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
                float3 toward=d>=EPS?delta/d:0;
                float cosine=dot(hit.normal,toward);
                float3 origin=hit.position+toward*4*EPS;
                float end=d-2*EPS;
                bool enabled=found && SHADOWS && light.intensity!=0 && d<light.range && d>=EPS && cosine>0;
                record[39]=enabled?1u:0u;
                record[40]=refitRayEligible(origin,toward)?1u:0u;
                if(enabled){
                    Hit occluder;
                    record[41]=trace(FILM_OBJECT_ARG origin,toward,0,end,hit.objectId,stateBase,true,occluder)?1u:0u;
                    record[42]=trace(FILM_OBJECT_ARG origin,toward,0,end,FRACTURE_FIRST,stateBase,true,occluder)?1u:0u;
                    record[43]=trace(FILM_OBJECT_ARG origin,toward,0,1.0,hit.objectId,stateBase,true,occluder)?1u:0u;
                    record[44]=trace(FILM_OBJECT_ARG origin,toward,0,end,FRACTURE_FIRST+1u,stateBase,true,occluder)?1u:0u;
                }
                record[45]=asuint(origin.x);record[46]=asuint(origin.y);record[47]=asuint(origin.z);
                record[48]=asuint(toward.x);record[49]=asuint(toward.y);record[50]=asuint(toward.z);
                record[51]=asuint(end);record[52]=asuint(cosine);record[53]=asuint(d);
                record[54]=shadowPixel.x;record[55]=shadowPixel.y;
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
