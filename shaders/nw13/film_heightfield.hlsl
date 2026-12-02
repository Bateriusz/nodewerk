// Traverse only the projected grid cells crossed by the ray. Within a
// triangle the displaced surface is affine. All layers share its slope.
float3 heightCanonical(float3 p,uint axis) {
    if(axis==1)return float3(-p.x,p.y,p.z);
    if(axis==2)return float3(-p.x,p.z,-p.y);
    return p.yxz;
}
float heightAt(int2 cell,float4 basis,float gain) {
    float2 uv=float2(cell.x,HEIGHT_CELLS-cell.y)/float(HEIGHT_CELLS);
    return gain*(heightMapSample(float2(dot(uv,basis.xy),dot(uv,basis.zw)))-0.5);
}
bool traceHeight(ObjectFrame pose,SurfaceSpec s,uint id,uint tick,float3 origin,float3 ray,
                 float3 localOrigin,float3 localRay,float begin,float rayEnd,inout Hit hit) {
    float3 o=heightCanonical(localOrigin,s.axis),d=heightCanonical(localRay,s.axis);
    float start=begin,stop=rayEnd;
    [unroll] for(uint a=0;a<3;a+=2) {
        if(d[a]==0) { if(abs(o[a])>HEIGHT_SIZE*0.5)return false; }
        else {
            float2 slab=(float2(-0.5,0.5)*HEIGHT_SIZE-o[a])/d[a];
            start=max(start,min(slab.x,slab.y));stop=min(stop,max(slab.x,slab.y));
        }
    }
    if(start>stop)return false;
    float time=lerp(HEIGHT_TIME.x,HEIGHT_TIME.y,saturate(float(tick)/FILM_DURATION_TICKS));
    float2 angle=HEIGHT_TURNS*(6.283185307179586*time);
    float sz,cz;sincos(angle.y,sz,cz);
    float4 basis=HEIGHT_UV_SCALE*float4(cz*cos(angle.x),-sz,sz*cos(angle.x),cz);
    bool accepted=false;
    [loop] for(int side=0;side<2;side++) {
        float facing=side==0?1.0:-1.0;
        float gain=facing*HEIGHT_GAIN*time*time;
        float2 k=float2(facing,1)*float(HEIGHT_CELLS)/HEIGHT_SIZE;
        float2 g=o.xz*k+HEIGHT_CELLS*0.5,v=d.xz*k;
        int2 cell=clamp((int2)floor(g+start*v),0,HEIGHT_CELLS-1);
        float entry=start;
        [loop] while(all(cell>=0)&&all(cell<HEIGHT_CELLS)&&entry<=stop) {
            float2 edge=float2(cell)+float2(v.x>0?1:0,v.y>0?1:0);
            float tx=v.x==0?asfloat(0x7f7fffff):(edge.x-g.x)/v.x;
            float tz=v.y==0?asfloat(0x7f7fffff):(edge.y-g.y)/v.y;
            float leave=min(stop,min(tx,tz));
            float h00=heightAt(cell,basis,gain),h10=heightAt(cell+int2(1,0),basis,gain);
            float h01=heightAt(cell+int2(0,1),basis,gain),h11=heightAt(cell+1,basis,gain);
            [unroll] for(int upper=0;upper<2;upper++) {
                float2 grad=upper?float2(h11-h01,h01-h00):float2(h10-h00,h11-h10);
                float slope=d.y-dot(grad,v);
                if(facing*slope>=0)continue;
                precise float intercept=o.y-h00-dot(grad,g-float2(cell));
                float center=(float(s.count)-1)*0.5;
                float2 layers=(intercept+slope*float2(entry,leave))/s.spacing+center;
                int first=(int)clamp(ceil(min(layers.x,layers.y))-1,0,float(s.count));
                int last=(int)clamp(floor(max(layers.x,layers.y))+1,-1,float(s.count)-1);
                [loop] for(int layer=first;layer<=last;layer++) {
                    precise float t=((float(layer)-center)*s.spacing-intercept)/slope;
                    if(!(entry<=t && t<=leave && t<rayEnd))continue;
                    if(t>hit.distance || (t==hit.distance && id>=hit.objectId))continue;
                    float2 f=g+t*v-float2(cell);
                    if((upper!=0 && f.y<f.x) || (upper==0 && f.y>f.x))continue;
                    float3 p=origin+t*ray;
                    bool tinted;
                    if(s.masked && !surfaceCoverage(p,tick,tinted))continue;
                    float3 n=0;n[s.axis]=facing;
                    hit.distance=t;hit.position=p;hit.localHit=localOrigin+t*localRay;
                    hit.normal=normalize(mul(n,(float3x3)pose.inverse));hit.objectId=id;accepted=true;
                }
            }
            if(leave>=stop || hit.distance<leave)break;
            if(tx<=tz)cell.x+=v.x>0?1:-1;
            if(tz<=tx)cell.y+=v.y>0?1:-1;
            entry=leave;
        }
    }
    return accepted;
}
