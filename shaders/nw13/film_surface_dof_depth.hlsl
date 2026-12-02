    if(!inQuarter(pixel.xy))return;
    float3 forward=normalize(cam.target-cam.eye),right=normalize(cross(forward,cam.up));
    float3 up=normalize(cross(right,forward));
    float2 uv=(float2(pixel.xy)+.5)/float2(DW,DH);
    float2 q=(uv*2-1)*tan(radians(cam.lens.x)*.5)*float2(cam.lens.y,-1);
    float3 ray=normalize(forward+q.x*right+q.y*up);
    float projection=dot(ray,forward),depth=cam.lens.w;
    Hit hit;
    if(trace(FILM_OBJECT_ARG cam.eye,ray,cam.lens.z/projection,cam.lens.w/projection,0xffffffffu,stateBase,false,hit))
        depth=hit.distance*projection;
    preparedScene.Store(dofZAddress(pixel.xy,0u),asuint(depth));
}
