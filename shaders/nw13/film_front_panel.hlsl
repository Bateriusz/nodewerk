// Opt-in finite world-aligned rectangles: closed lateral edges, half-open ray.
static const float PANEL_INF=asfloat(0x7f800000u);
float panelCanonical(float v){
    return ((asuint(v)&0x7f800000u)==0u)?0.0:v;
}
float3 panelCanonical3(float3 v){
    return float3(panelCanonical(v.x),panelCanonical(v.y),panelCanonical(v.z));
}
float3 panelPosition(uint axis,float plane,float3 o,float3 d,float t){
    precise float3 p=panelCanonical3(o)+panelCanonical3(d)*t;
    p[axis]=plane;
    return p;
}
float panelOut(float v,bool hi) {
    uint bits=asuint(v);
    if(!isfinite(v))return hi?PANEL_INF:-PANEL_INF;
    if((bits&0x7f800000u)==0u)return hi?asfloat(0x00800000u):-asfloat(0x00800000u);
    float a=asfloat((v>0.0)==hi?bits+1u:bits-1u);
    return ((asuint(a)&0x7f800000u)==0u)?(hi?asfloat(0x00800000u):-asfloat(0x00800000u)):a;
}
float2 panelRange(float a,float b){return float2(panelOut(a,false),panelOut(b,true));}
float2 panelMul(float2 a,float2 b){
    precise float4 p=float4(a.x*b.x,a.x*b.y,a.y*b.x,a.y*b.y);
    if(!all(isfinite(p)))return float2(-PANEL_INF,PANEL_INF);
    return panelRange(min(min(p.x,p.y),min(p.z,p.w)),max(max(p.x,p.y),max(p.z,p.w)));
}
bool panelPow2(float v){
    uint b=asuint(v),e=b&0x7f800000u;
    return e>0u && e<0x7f800000u && !(b&0x007fffffu);
}
float2 panelDiv(float2 a,float d){
    if(d==1.0)return a;
    uint exponent=(asuint(d)>>23u)&255u;
    if(a.x==a.y && panelPow2(d) && exponent<254u){
        // Exact binary32 reciprocal for a normal power of two. Do not
        // certify a singleton from device fdiv, which permits rounding.
        float inverse=asfloat((254u-exponent)<<23u);
        precise float v=panelCanonical(a.x*inverse);
        if(v!=0.0 && isfinite(v))return v.xx;
    }
    precise float r=1.0/d;
    if(!isfinite(r) || r<asfloat(0x00800000u))return float2(-PANEL_INF,PANEL_INF);
    return panelMul(a,panelRange(panelOut(r,false),panelOut(r,true)));
}
bool panelExactSub(float a,float b){
    return a==b || a==0.0 || b==0.0 ||
        ((a>0.0)==(b>0.0) && max(abs(a),abs(b))<=2.0*min(abs(a),abs(b)));
}
float2 panelTangent(float o,float d,float2 t){
    if(d==0.0 || all(t==0.0))return o.xx;
    if(o==0.0 && t.x==t.y && (panelPow2(d)||panelPow2(t.x))){
        precise float q=panelCanonical(d*t.x);
        if(q!=0.0 && isfinite(q))return q.xx;
    }
    float2 p=panelMul(d.xx,t);
    precise float low=o+p.x,high=o+p.y;
    return panelRange(low,high);
}
precise float3 panelTrace(uint axis,float sign,float plane,float3 lo,float3 hi,
                          float3 o,float3 d,float begin,float end){
    o=panelCanonical3(o);d=panelCanonical3(d);
    begin=panelCanonical(begin);end=panelCanonical(end);
    float safe=isfinite(begin) && begin>=0.0?begin:0.0;
    if(!all(isfinite(o)) || !all(isfinite(d)) || !isfinite(begin) || !isfinite(end) ||
       all(d==0.0) || begin<0.0)return float3(2.0,safe,safe);
    if(begin>=end)return 0;
    float w=o[axis],da=d[axis];
    precise float den=-sign*da;
    if(den<=0.0 || (sign>0.0?w<plane:w>plane))return 0;
    float2 t=0.0;
    if(w!=plane){
        precise float num=panelCanonical(sign*(w-plane));
        if(!isfinite(num))return float3(2.0,safe,safe);
        float2 r=(num!=0.0 && panelExactSub(w,plane))?num.xx:panelRange(num,num);
        t=panelDiv(r,den);
    }
    if(t.y<begin || t.x>=end)return 0;
    if(!all(isfinite(t)))return float3(2.0,safe,safe);
    bool certain=t.x>=begin && t.y<end;
    [unroll] for(uint a=0;a<3u;++a){
        if(a==axis)continue;
        float2 e=panelTangent(o[a],d[a],t);
        if(e.y<lo[a] || e.x>hi[a])return 0;
        certain=certain && e.x>=lo[a] && e.y<=hi[a];
    }
    return float3(certain?1.0:2.0,max(begin,t.x),min(end,t.y));
}
