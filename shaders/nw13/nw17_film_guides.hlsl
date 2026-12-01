// One primary-surface guide per internal pixel. Use the same authored sample
// pattern, ray bounds, signed distance fields and tie-break as color. The
// previous camera and rigid hierarchy are sampled at the *vendor* predecessor,
// not the fixed-step film feedback predecessor. Never trace reflected surfaces.
float3 nw17Ray(float2 raster,Camera cam,float3 f,float3 r,float3 u) {
    float2 uv=raster/float2(FRAME_WIDTH,FRAME_HEIGHT);
    float2 q=(uv*2-1)*tan(radians(cam.lens.x)*.5)*float2(cam.lens.y,-1);
    return normalize(f+q.x*r+q.y*u);
}
float nw17DeviceDepth(float z,Camera cam) {
    if(z>=cam.lens.w)return 1;
    return saturate((1-cam.lens.z/max(cam.lens.z,z))/(1-cam.lens.z/cam.lens.w));
}
// Solve the actual prior inverse affine from frameAt (including the NFS1
// cached static-chain matrices) at the local point hit by the primary ray.
// Scale each row independently so anisotropic scales do not square/cube
// their magnitude in the determinant. A nonrepresentable previous projection
// has no usable history: report disocclusion, never propagate NaNs to DLSS.
bool nw17PreviousPoint(float4x4 inv,float3 localPoint,out float3 position) {
    position=0;
    float3 scale=float3(maxAbs3(inv[0].xyz),maxAbs3(inv[1].xyz),maxAbs3(inv[2].xyz));
    if(any(scale==0) || !all(isfinite(scale)))return false;
    precise float3 a=inv[0].xyz/scale.x,b=inv[1].xyz/scale.y,c=inv[2].xyz/scale.z;
    precise float3 rhs=(localPoint-float3(inv[0].w,inv[1].w,inv[2].w))/scale;
    precise float3 bc=cross(b,c),ca=cross(c,a),ab=cross(a,b);
    precise float determinant=dot(a,bc);
    if(determinant==0 || !isfinite(determinant))return false;
    position=(rhs.x*bc+rhs.y*ca+rhs.z*ab)/determinant;
    return all(isfinite(position));
}
bool nw17Project(Camera cam,float3 relative,bool surface,out float2 raster) {
    raster=0;
    float3 f=normalize(cam.target-cam.eye),r=normalize(cross(f,cam.up)),u=normalize(cross(r,f));
    float z=dot(relative,f);
    if(!(z>0) || (surface && (z<cam.lens.z || z>cam.lens.w)))return false;
    float2 q=float2(dot(relative,r)/cam.lens.y,-dot(relative,u))/z;
    raster=(.5+q/(2*tan(radians(cam.lens.x)*.5)))*float2(FRAME_WIDTH,FRAME_HEIGHT);
    return all(isfinite(raster));
}
// x is confidence bias (0: trust history; 1: prefer current). yz is
// unjittered, current-to-previous motion in INTERNAL pixel units. The entry
// point separately converts the selected positive axial depth to device Z.
float3 scenePixel(int2 pixel,Camera cam,uint t,uint stateBase,out float depth) {
    float3 f=normalize(cam.target-cam.eye),r=normalize(cross(f,cam.up)),u=normalize(cross(r,f));
    float2 extent=float2(FRAME_WIDTH,FRAME_HEIGHT),sampleOffset=nw17GuideJitter;
    float2 raster=float2(pixel)+.5+sampleOffset;
    float3 ray=nw17Ray(raster,cam,f,r,u);
    Hit primary=(Hit)0;
    bool surface=false;
    depth=cam.lens.w;
    [loop] for(uint s=0;s<RAY_SAMPLES;++s){
        float2 subpixel=RAY_SAMPLES==1 ? float2(.5,.5) :
            float2((s+.5)/RAY_SAMPLES,frac(.5+s*.61803398875));
        float2 site=float2(pixel)+subpixel+sampleOffset;
        float3 direction=nw17Ray(site,cam,f,r,u);
        float projection=dot(direction,f);
        Hit h;
        if(trace(cam.eye,direction,cam.lens.z/projection,cam.lens.w/projection,
                 0xffffffffu,stateBase,false,h)){
            float z=h.distance*projection;
            if(!surface || z<depth){
                primary=h;depth=z;surface=true;raster=site;
            }
        }
    }
    // A fully discontinuous input has no valid predecessor. Even if a caller
    // forgot a cut, never connect unrelated camera shots or a reverse event.
    if(nw17PreviousTick>=t)return float3(1,0,0);
    if(preparedResetBetween(nw17PreviousTick,t))return float3(1,0,0);
    Camera before=cameraAt(nw17PreviousTick);
    float3 previousRelative=ray; // Infinitely distant sky rotates but has no translation parallax.
    bool preferCurrent=false;
    if(surface){
        float3 previousPoint=primary.position;
        uint previousAction=actionAt(nw17PreviousTick),currentAction=preparedScene.Load(stateBase+56);
        if(previousAction!=currentAction){
            float4x4 old=frameAt(primary.objectId,previousAction).inverse;
            float4x4 current=FILM_OBJECT(primary.objectId).inverse;
            if(any(old[0]!=current[0]) || any(old[1]!=current[1]) || any(old[2]!=current[2])){
                if(!nw17PreviousPoint(old,primary.localHit,previousPoint))
                    return float3(1,-raster.x-1,0);
            }
        }
#if FILM_SURFACE_MASKS
        // Same object and local position can be newly revealed by an animated
        // material. Don't ask reconstruction to trust an absent old surface.
        preferCurrent=sampleFilmSurfaceMask(word(sceneObject(primary.objectId)+8),
                                            previousPoint,previousAction).w<0;
#endif
        previousRelative=previousPoint-before.eye;
    }
    float2 prior;
    if(!nw17Project(before,previousRelative,surface,prior))
        return float3(1,-raster.x-1,0);
    // Preserve the actual finite motion even when the previous image no
    // longer contains this point. Only an unprojectable point needs a sentinel.
    return float3((preferCurrent || any(prior<0) || any(prior>=extent)) ? 1.0:0.0,prior-raster);
}
