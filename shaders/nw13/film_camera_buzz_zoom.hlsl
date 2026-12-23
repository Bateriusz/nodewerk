// Standalone Event81 camera opt-in. The existing V3 template is not
// included; the splice supplies only the ordinary shared Euler basis.
uint buzzOpticsDelta(uint tick){
    uint sample=(147u*(NW_BUZZ_START+tick))/160u;
    uint beats=sample/13496u;
    uint remainder=sample%13496u;
    return (beats<<16u)+((remainder<<16u)/13496u)-NW_BUZZ_ORIGIN;
}

Camera applyCameraOptics(Camera camera,uint tick){
    // No out-of-range value is used as a clamp, extrapolation or
    // playback of the terminal inspection key.
    if(tick>=NW_BUZZ_DURATION)return camera;
    uint delta=buzzOpticsDelta(tick);
    uint segment=delta/NW_BUZZ_STRIDE;
    bool knot=(delta%NW_BUZZ_STRIDE)==0u;
    precise float3 turns;
    precise float zoom;
    if(knot){
        camera.eye=nwOpticsEyeLeft[segment];
        turns=nwOpticsAnglesLeft[segment];
        zoom=nwOpticsZoomLeft[segment];
    }else{
        // Determine the segment in integer Q16 before any rounding.
        precise float phase=float(delta)/float(NW_BUZZ_SPAN);
        float4 clock=nwOpticsClock[segment];
        precise float width=clock.y-clock.x;
        precise float u=(phase-clock.x)/width;
        precise float squared=u*u;
        precise float cube=squared*u;
        precise float4 w=float4(((2.0*u)*u)*u-(3.0*u)*u+1.0,
                                ((-2.0*u)*u)*u+(3.0*u)*u,
                                ((cube-(2.0*u)*u+u)*width)/clock.z,
                                ((cube-squared)*width)/clock.w);
        precise float3 eye=w.x*nwOpticsEyeLeft[segment]+w.y*nwOpticsEyeRight[segment]+
                           w.z*nwOpticsEyeOutgoing[segment]+w.w*nwOpticsEyeIncoming[segment];
        camera.eye=eye;
        turns=w.x*nwOpticsAnglesLeft[segment]+w.y*nwOpticsAnglesRight[segment]+
              w.z*nwOpticsAnglesOutgoing[segment]+w.w*nwOpticsAnglesIncoming[segment];
        zoom=w.x*nwOpticsZoomLeft[segment]+w.y*nwOpticsZoomRight[segment]+
             w.z*nwOpticsZoomOutgoing[segment]+w.w*nwOpticsZoomIncoming[segment];
    }
    precise float3x3 basis=float3x3(1,0,0,0,1,0,0,0,1);
    if(any(abs(turns)>=1e-6))basis=layeredOpticsBasis(turns*6.283185482025146484375);
    camera.up=basis[1]*float3(-1,1,1);
    precise float3 target=camera.eye+basis[2]*float3(-1,1,1);
    camera.target=target;
    precise float tangent=1.0/(camera.lens.y*zoom);
    camera.lens.x=tangent;
    return camera;
}
