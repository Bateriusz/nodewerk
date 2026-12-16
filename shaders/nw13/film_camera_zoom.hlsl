// Follows the common layered Euler and gradient helpers in FilmPrepare.
float3 zoomOpticsAngles(uint layer,float phase){
    uint mode=nwOpticsModes[layer];
    precise float ramp=mode==32u?1.0-phase:(mode==1u?phase:1.0);
    precise float local=mode==1u?1.0-phase:phase;
    precise float3 cycles=local*nwOpticsFrequency[layer];
    float3 amplitude=nwOpticsAmplitude[layer];
    precise float3 wave;
    if(layer==0u){
        wave=layeredOpticsPerlin(cycles);
    }else{
        // Preserve the rounded radian argument before reducing its period.
        precise float3 angle=cycles*6.283185482025146484375;
        precise float3 periods=round(cycles);
        precise float3 reduced=(angle-periods*6.28125)-periods*0.001935307179586477;
        wave=(sin(reduced)*amplitude)*ramp;
    }
    precise float3 result=(wave*amplitude)*ramp;
    return result;
}

Camera applyCameraOptics(Camera camera,uint tick){
    uint duration=uint(NW_OPTICS_PHASE.z);
    uint i=min(tick,duration);
    bool active=i>0u && i<duration;
    precise float phase=0.0;
    precise float3 turns;
    precise float zoom;
    if(active){
        // Keep the integer decision even if a reciprocal/product rounds to one.
        precise float ratio=float(i)/float(duration);
        phase=clamp(ratio,0.000000059604644775390625,0.999999940395355224609375);
        uint segment=NW_OPTICS_SEGMENTS-1u;
        [unroll] for(uint row=0u;row<NW_OPTICS_SEGMENTS;++row)
            if(phase<nwOpticsClock[row].y){segment=row;break;}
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
    }else{
        uint last=NW_OPTICS_SEGMENTS-1u;
        camera.eye=i==0u?nwOpticsEyeLeft[0]:nwOpticsEyeRight[last];
        turns=i==0u?nwOpticsAnglesLeft[0]:nwOpticsAnglesRight[last];
        zoom=i==0u?nwOpticsZoomLeft[0]:nwOpticsZoomRight[last];
    }
    precise float3x3 basis=float3x3(1,0,0,0,1,0,0,0,1);
    if(any(abs(turns)>=1e-6))basis=layeredOpticsBasis(turns*6.283185482025146484375);
    if(active){
        basis=mul(layeredOpticsBasis(zoomOpticsAngles(0u,phase)),basis);
        basis=mul(layeredOpticsBasis(zoomOpticsAngles(1u,phase)),basis);
    }
    camera.up=basis[1]*float3(-1,1,1);
    precise float3 target=camera.eye+basis[2]*float3(-1,1,1);
    camera.target=target;
    // Private to the matched v3 primary. The shot table remains in degrees.
    precise float tangent=1.0/(camera.lens.y*zoom);
    camera.lens.x=tangent;
    return camera;
}
