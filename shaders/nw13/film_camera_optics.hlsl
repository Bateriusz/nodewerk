// Resolve the full source-local, row-vector Euler pose once per prepared tick.
Camera applyCameraOptics(Camera camera,uint tick){
    precise float t=NW_OPTICS_PHASE.x+NW_OPTICS_PHASE.y*(float(tick)/NW_OPTICS_PHASE.z);
    if(!(t>0.0 && t<1.0))return camera;
    precise float3 gain=NW_OPTICS_AMPLITUDE*t;
    precise float3 omega=((1.0-t)*NW_OPTICS_FREQUENCY)*6.283185307179586;
    precise float3 delta=sin(omega)*(gain*gain);
    float3 s=sin(delta),c=cos(delta);
    float3 baseForward=camera.target-camera.eye;
    float distance=length(baseForward);
    float3 forward=baseForward/distance;
    float3 right=normalize(cross(forward,camera.up));
    float3 up=normalize(cross(right,forward));
    float3x3 basis=float3x3(right,up,forward);
    float3 localUp=float3(-c.x*s.z+s.x*s.y*c.z,c.x*c.z+s.x*s.y*s.z,s.x*c.y);
    float3 localForward=float3(s.x*s.z+c.x*s.y*c.z,-s.x*c.z+c.x*s.y*s.z,c.x*c.y);
    camera.up=mul(localUp,basis);
    camera.target=camera.eye+distance*normalize(mul(localForward,basis));
    return camera;
}
