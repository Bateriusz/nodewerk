// Closed intervals in the original (unshifted) local ray parameter.
// Invalid payloads cannot be confused with finite valid intervals.
#define ANALYTIC_MISS float2(1.0,0.0)
#define ANALYTIC_UNKNOWN float2(2.0,0.0)
#define ANALYTIC_CONTACT float2(3.0,0.0)
#define ANALYTIC_UNCERTAIN_SPHERE float2(4.0,0.0)
#define ANALYTIC_INFINITY asfloat(0x7f800000u)

float2 analyticSlabs(float3 o,float3 d,float3 low,float3 high) {
    precise float enter=-ANALYTIC_INFINITY, leave=ANALYTIC_INFINITY;
    [unroll] for(uint i=0;i<3;++i){
        if(d[i]==0.0){
            if(o[i]<low[i] || o[i]>high[i])return ANALYTIC_MISS;
        }else{
            precise float a=(low[i]-o[i])/d[i],b=(high[i]-o[i])/d[i];
            enter=max(enter,min(a,b));leave=min(leave,max(a,b));
        }
    }
    return enter<=leave?float2(enter,leave):ANALYTIC_MISS;
}

float2 analyticPrimitive(bool sphere,float3 size,float3 o,float3 d,bool forwardOnly) {
    if(!all(isfinite(o)) || !all(isfinite(d)) || all(d==0.0))return ANALYTIC_UNKNOWN;
    if(!sphere)return analyticSlabs(o,d,-size,size);
    precise float magnitude=dot(d,d);
    if(!(magnitude>=asfloat(0x02800000u)) || !isfinite(magnitude))return ANALYTIC_UNCERTAIN_SPHERE; // 2^-122
    precise float center=-dot(o,d)/magnitude;
    precise float3 shifted=d*center,perpendicular=o+shifted;
    precise float gap=size.x*size.x-dot(perpendicular,perpendicular);
    float3 fixedAxes=abs(float3(d.x==0.0?o.x:0.0,d.y==0.0?o.y:0.0,d.z==0.0?o.z:0.0));
    uint moving=(d.x!=0.0?1u:0u)+(d.y!=0.0?1u:0u)+(d.z!=0.0?1u:0u);
    uint sides=(fixedAxes.x==size.x?1u:0u)+(fixedAxes.y==size.x?1u:0u)+(fixedAxes.z==size.x?1u:0u);
    uint nonzero=(fixedAxes.x!=0.0?1u:0u)+(fixedAxes.y!=0.0?1u:0u)+(fixedAxes.z!=0.0?1u:0u);
    if(moving==1u && sides==1u && nonzero==1u && isfinite(center))return float2(center,center);
    precise float3 largest=max(abs(o),abs(shifted));
    precise float extent=max(size.x,max(largest.x,max(largest.y,largest.z)));
    if(!isfinite(gap) || !(extent<=1152921504606846976.0))return ANALYTIC_UNCERTAIN_SPHERE;
    const float roundoff=2.384185791015625e-7; // 2^-22, above one IEEE roundoff.
    precise float centerError=8.0*roundoff*(dot(abs(o),abs(d))/magnitude+abs(center));
    precise float3 positionError=abs(d)*centerError+4.0*roundoff*(abs(o)+abs(shifted));
    precise float uncertainty=dot(2.0*abs(perpendicular)+positionError,positionError)
                              +8.0*roundoff*(size.x*size.x+dot(perpendicular,perpendicular));
    if(!(abs(gap)>uncertainty)){
        precise float origin2=dot(o,o),radius2=size.x*size.x;
        precise float radial=dot(o,d);
        if(forwardOnly && origin2-radius2>8.0*roundoff*(origin2+radius2) &&
           radial>8.0*roundoff*dot(abs(o),abs(d)))return ANALYTIC_MISS;
        // Independent cross-product comparison: no projection division.
        precise float3 a=o.yzx*d.zxy,b=o.zxy*d.yzx;
        precise float3 perpendicularArea=a-b;
        precise float3 areaError=3.0*roundoff*(abs(a)+abs(b));
        precise float area2=dot(perpendicularArea,perpendicularArea),radiusTerm=radius2*magnitude;
        precise float numerator=radiusTerm-area2;
        precise float residualGuard=dot(2.0*abs(perpendicularArea)+areaError,areaError)
                                     +8.0*roundoff*(radiusTerm+area2);
        if(!isfinite(numerator) || !(abs(numerator)>residualGuard))return ANALYTIC_UNCERTAIN_SPHERE;
        gap=numerator/magnitude;
    }
    if(gap<0.0)return ANALYTIC_MISS;
    precise float halfSpan=sqrt(gap/magnitude);
    precise float entry=center-halfSpan,leave=center+halfSpan;
    return (isfinite(entry) && isfinite(leave) && entry<leave)?float2(entry,leave):ANALYTIC_UNCERTAIN_SPHERE;
}

bool analyticCoplanarBox(float3 o,float3 d,float3 halfSize) {
    bool3 parallel=d==0.0;
    bool3 contact=abs(abs(o)-halfSize)<=max(1.0,max(abs(o),halfSize))*9.5367431640625e-7;
    return (parallel.x && contact.x) || (parallel.y && contact.y) || (parallel.z && contact.z);
}

bool analyticEligible(float2 interval,float cursor,float limit,bool exclusive) {
    return interval.x<=interval.y && interval.x<limit &&
           (interval.y>cursor || (!exclusive && interval.y==cursor));
}

float2 analyticRepeat(bool sphere,float3 size,float3 o,float3 d,int3 count,float3 spacing,
                      float cursor,float limit,float2 clip,bool exclusive,uint visits) {
    if(!all(isfinite(o)) || !all(isfinite(d)) || all(d==0.0))return ANALYTIC_UNKNOWN;
    int3 first=-(count/2), last=count-1-count/2;
    float3 lo,hi;
    int3 advanceStep;
    [unroll] for(uint i=0;i<3;++i){
        lo[i]=count[i]>1?(float(first[i])-.5)*spacing[i]:-size[i];
        hi[i]=count[i]>1?(float(last[i])+.5)*spacing[i]:size[i];
        advanceStep[i]=count[i]>1?(d[i]>0?1:(d[i]<0?-1:0)):0;
    }
    float2 grid=analyticSlabs(o,d,lo,hi);
    if(grid.x>grid.y)return grid;
    precise float t=max(max(grid.x,cursor),clip.x),end=min(min(grid.y,limit),clip.y);
    if(t>end || t>=limit)return ANALYTIC_MISS;
    int3 cell;
    [unroll] for(uint axis=0;axis<3;++axis){
        if(count[axis]>1 && (abs(o[axis])+abs(t*d[axis]))*1.192092896e-7>=
            .5*spacing[axis]-size[axis])return ANALYTIC_UNKNOWN;
        precise float q=count[axis]>1?(o[axis]+t*d[axis])/spacing[axis]:0.0;
        if(!isfinite(q))return ANALYTIC_UNKNOWN;
        // Clamp before integer conversion, keeping signed cell coefficients.
        q=clamp(q,float(first[axis])-.5,float(last[axis])+.5);
        precise float lower=floor(q);
        int at=clamp(int(lower)+(q-lower>=.5?1:0),first[axis],last[axis]);
        cell[axis]=(advanceStep[axis]<0 && q==float(at)-.5 && at>first[axis])?at-1:at;
    }
    precise float previous=-ANALYTIC_INFINITY;
    [loop] for(uint visit=0;visit<visits;++visit){
        precise float3 shifted=o-spacing*float3(cell);
        float2 candidate=analyticPrimitive(sphere,size,shifted,d,cursor>=0.0);
        if(candidate.x>candidate.y){
            if(candidate.x>=2.0)return candidate;
        }else{
            candidate=float2(max(clip.x,candidate.x),min(clip.y,candidate.y));
            if(analyticEligible(candidate,cursor,limit,exclusive)){
                if(!sphere && analyticCoplanarBox(shifted,d,size))return ANALYTIC_CONTACT;
                return candidate;
            }
        }
        precise float3 next=ANALYTIC_INFINITY;
        [unroll] for(uint j=0;j<3;++j)if(advanceStep[j]){
            precise float wall=(float(cell[j])+.5*float(advanceStep[j]))*spacing[j];
            next[j]=(wall-o[j])/d[j];
        }
        precise float advance=min(next.x,min(next.y,next.z));
        if(advance>end || advance>=limit)return ANALYTIC_MISS;
        if(!(advance>previous))return ANALYTIC_UNKNOWN;
        previous=advance;
        [unroll] for(uint axis=0;axis<3;++axis)if(next[axis]==advance)cell[axis]+=advanceStep[axis];
        if(any(cell<first) || any(cell>last))return ANALYTIC_MISS;
    }
    return ANALYTIC_UNKNOWN;
}

[noinline] float localNoiseStep(float ox,float oy,float oz,float dx,float dy,float dz,
                                float frequency,float noise,float fieldScale,uint seed,float t,float value) {
    float3 origin=float3(ox,oy,oz),direction=float3(dx,dy,dz);
    precise float3 q=(origin+direction*t)*frequency;
    if(!all(isfinite(q)) || any(abs(q)>=4194304.0))return 0.0;
    precise float3 cell=floor(q),p=q-cell;
    precise float3 guard=(max(max(1.0,abs(origin)),abs(direction*t))*frequency+
                          abs(q)+1.0)*9.5367431640625e-7;
    if(any(p<=guard) || any(1.0-p<=guard))return 0.0;
    precise float3 velocity=direction*frequency;
    precise float room=ANALYTIC_INFINITY;
    [unroll] for(uint j=0;j<3;++j)if(velocity[j]!=0.0)
        room=min(room,((velocity[j]>0.0?1.0-p[j]:p[j])-guard[j])/(1.00001*abs(velocity[j])));
    float samples[8];
    [unroll] for(uint i=0;i<8;++i)
        samples[i]=cornerNoise(int3(cell)+int3(i&1u,(i>>1u)&1u,i>>2u),seed);
    float3 v=float3(
        max(max(abs(samples[0]-samples[1]),abs(samples[2]-samples[3])),
            max(abs(samples[4]-samples[5]),abs(samples[6]-samples[7]))),
        max(max(abs(samples[0]-samples[2]),abs(samples[1]-samples[3])),
            max(abs(samples[4]-samples[6]),abs(samples[5]-samples[7]))),
        max(max(abs(samples[0]-samples[4]),abs(samples[1]-samples[5])),
            max(abs(samples[2]-samples[6]),abs(samples[3]-samples[7]))));
    v+=2.384185791015625e-7;
    precise float lip=1.00001*fieldScale*(length(direction)+noise*dot(abs(direction),v));
    return isfinite(lip) && lip>0.0?min(room,.95*value/lip):0.0;
}
