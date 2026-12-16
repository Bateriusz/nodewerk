// Prepared Common camera optics v2. Source pose and ordered local layers.
float3x3 layeredOpticsBasis(float3 angle){
    float3 s,c;
    fractureSourceSinCos(angle.x,s.x,c.x);
    fractureSourceSinCos(angle.y,s.y,c.y);
    fractureSourceSinCos(angle.z,s.z,c.z);
    precise float3 x=float3(c.y*c.z,c.y*s.z,-s.y);
    precise float3 y=float3(-c.x*s.z+s.x*s.y*c.z,c.x*c.z+s.x*s.y*s.z,s.x*c.y);
    precise float3 z=float3(s.x*s.z+c.x*s.y*c.z,-s.x*c.z+c.x*s.y*s.z,c.x*c.y);
    return float3x3(x,y,z);
}
float3 layeredOpticsLerp(float3 a,float3 b,float t){
    precise float3 value=a+(b-a)*t;
    return value;
}
float3 layeredOpticsGradient(uint3 cell){
    uint a=nwOpticsPerm[cell.x&255u];
    uint b=nwOpticsPerm[(a+cell.y)&255u];
    return nwOpticsGrad[nwOpticsPerm[(b+cell.z)&255u]&15u];
}
float3 layeredOpticsPerlin(float3 coordinate){
    int3 cell=int3(round(coordinate-0.5));
    uint3 i=uint3(cell)&255u;
    precise float3 q=saturate(coordinate-float3(cell));
    precise float3 weight=q*q*q*(10.0+q*(6.0*q-15.0));
    float3 x00=layeredOpticsLerp(layeredOpticsGradient(i),layeredOpticsGradient(i+uint3(1,0,0)),weight.x);
    float3 x10=layeredOpticsLerp(layeredOpticsGradient(i+uint3(0,1,0)),layeredOpticsGradient(i+uint3(1,1,0)),weight.x);
    float3 x01=layeredOpticsLerp(layeredOpticsGradient(i+uint3(0,0,1)),layeredOpticsGradient(i+uint3(1,0,1)),weight.x);
    float3 x11=layeredOpticsLerp(layeredOpticsGradient(i+uint3(0,1,1)),layeredOpticsGradient(i+uint3(1,1,1)),weight.x);
    return layeredOpticsLerp(layeredOpticsLerp(x00,x10,weight.y),layeredOpticsLerp(x01,x11,weight.y),weight.z);
}
float3 layeredOpticsAngles(uint layer,float phase){
    uint mode=nwOpticsModes[layer];
    bool reverse=(mode&15u)==1u;
    precise float ramp=reverse?phase:sin(phase*3.1415927410125732421875);
    precise float local=reverse?1.0-phase:phase;
    precise float3 coordinate=local*nwOpticsFrequency[layer];
    float3 amp=nwOpticsAmplitude[layer];
    precise float3 base=(mode&32u)?layeredOpticsPerlin(coordinate):(sin(coordinate*6.283185482025146484375)*amp)*ramp;
    precise float3 angles=base*amp*ramp;
    return angles;
}
float3 layeredOpticsBlend(float4 weights,float3 a,float3 b,float3 c,float3 d){
    precise float3 value=weights.x*a+weights.y*b+weights.z*c+weights.w*d;
    return value;
}
Camera applyCameraOptics(Camera camera,uint tick){
    precise float phase=NW_OPTICS_PHASE.x+NW_OPTICS_PHASE.y*(min(float(tick),NW_OPTICS_PHASE.z)/NW_OPTICS_PHASE.z);
    uint segment=NW_OPTICS_SEGMENTS-1u;
    [unroll] for(uint row=0u;row<NW_OPTICS_SEGMENTS;++row)
        if(phase<nwOpticsClock[row].y){segment=row;break;}
    float4 clock=nwOpticsClock[segment];
    precise float width=clock.y-clock.x;
    precise float u=(phase-clock.x)/width;
    precise float squared=u*u;
    precise float cube=squared*u;
    precise float4 weights=float4(((2.0*u)*u)*u-(3.0*u)*u+1.0,
                                  ((-2.0*u)*u)*u+(3.0*u)*u,
                                  ((cube-(2.0*u)*u+u)*width)/clock.z,
                                  ((cube-squared)*width)/clock.w);
    camera.eye=layeredOpticsBlend(weights,nwOpticsEyeLeft[segment],nwOpticsEyeRight[segment],
                                  nwOpticsEyeOutgoing[segment],nwOpticsEyeIncoming[segment]);
    precise float3 turns=layeredOpticsBlend(weights,nwOpticsAnglesLeft[segment],nwOpticsAnglesRight[segment],
                                           nwOpticsAnglesOutgoing[segment],nwOpticsAnglesIncoming[segment]);
    precise float3x3 basis=layeredOpticsBasis(turns*6.283185482025146484375);
    if(phase>0.0 && phase<1.0){
        basis=mul(layeredOpticsBasis(layeredOpticsAngles(0u,phase)),basis);
        basis=mul(layeredOpticsBasis(layeredOpticsAngles(1u,phase)),basis);
    }
    float3 reflect=float3(-1.0,1.0,1.0);
    camera.up=basis[1]*reflect;
    camera.target=camera.eye+basis[2]*reflect;
    return camera;
}
