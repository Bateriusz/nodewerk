// Composite each authored sheet once. Coplanar contacts on different stacks
// are independent fragments even when they have the same ray distance.
float3 direct(FILM_OBJECT_PARAM Hit nearest,float3 ray,uint t,uint stateBase) {
    Camera camera=readPreparedCamera(stateBase);
    float projection=dot(ray,normalize(camera.target-camera.eye));
    float nearZ=camera.lens.z/projection,farZ=camera.lens.w/projection;
    float3 accumulated=0;
    [loop] for(uint id=0;id<SURFACE_LAYER_OBJECTS;id++){
        ObjectFrame frame=FILM_OBJECT(id); SurfaceSpec s=surfaceSpec(id);
        float3 o=mul(frame.inverse,float4(camera.eye,1)).xyz;
        float3 d=mul(frame.inverse,float4(ray,0)).xyz;
        [loop] for(uint j=0;j<s.count;j++){
            uint axis=s.kind==0?s.axis:j/2;
            if(d[axis]==0)continue;
            float side=(j%2)==0?-1.0:1.0;
            float facing=s.kind==0?-sign(d[axis]):side*s.facing;
            if(facing*d[axis]>=0)continue;
            float plane=s.kind==0?(float(j)-(s.count-1)*.5)*s.spacing:side*s.halfSize[axis];
            float distance=(plane-o[axis])/d[axis];
            if(distance<nearZ || distance>=farZ)continue;
            float3 local=o+distance*d;
            if(any(abs(float2(local[(axis+1)%3],local[(axis+2)%3]))>
                       float2(s.halfSize[(axis+1)%3],s.halfSize[(axis+2)%3])))continue;
            float3 n=0;n[axis]=facing;
            Hit h=(Hit)0; h.position=camera.eye+distance*ray; h.localHit=local;h.objectId=id;
            h.normal=normalize(mul(n,(float3x3)frame.inverse));h.distance=distance;
            bool tint=false;
            if(!surfaceCoverage(h.position,local,n,actionAt(t),tint))continue;
            h.sliceTint=tint?1u:0u;
            float3 pixel=singleSurface(FILM_OBJECT_ARG h,ray,t,stateBase);
            accumulated+=pixel*(1-accumulated);
        }
    }
    return accumulated;
}
