"""Frame-owned skin, one subdivision and oriented normal evaluation.

Source equations adapt BSD-licensed GenThree. See the copyright notice
and terms in nw06_raster_mesh.py. No driver trigonometry or sticky pose.
"""

from math import pi

from nw06_raster_shaders import f
from nw06_source_tcb import _phase_ratio_hlsl


def scalar(curve):
    """The actor always requires rounded phase ratios, including T=C=0."""
    base = int(curve.base[0]*65536)
    keys = [(phase, int(point[0]*65536) + base) for phase, point in curve.keys]
    lines = [_phase_ratio_hlsl("SkinRatio"), "int SkinValue(uint phase){",
             f"    if(phase<={keys[0][0]}u)return {keys[0][1]};"]
    for segment, (end, value) in zip(curve.segments, keys[1:], strict=True):
        a,b,c,d = (f(row[0]) for row in segment.coefficients)
        lines.append(f"""    if(phase=={end}u)return {value};
    if(phase<{end}u){{
        precise float t=SkinRatio(phase-{segment.begin}u,{end-segment.begin}u);
        precise float h0={d}*t;
        precise float h1=h0+{c};
        precise float h2=h1*t;
        precise float h3=h2+{b};
        precise float h4=h3*t;
        precise float h5=h4+{a};
        return int(round(h5*65536.0))+({base});
    }}""")
    return "\n".join((*lines, f"    return {keys[-1][1]};", "}", ""))


_HEADER = """
cbuffer Clock:register(b0){uint Tick;};
Buffer<uint> R:register(t25);
RWByteAddressBuffer Scratch:register(u1);
RWByteAddressBuffer Vertices:register(u2);
float3 Input3(uint at){return asfloat(uint3(R[at],R[at+1],R[at+2]));}
uint ControlAt(uint id){return (24*R[3]+4*id)*4;}
uint RefinedAt(uint id){return ControlAt(R[4]+id);}
float3 Control(uint id){return asfloat(Scratch.Load3(ControlAt(id)));}
float3 Refined(uint id){return asfloat(Scratch.Load3(RefinedAt(id)));}
uint Corner(uint h){return R[12]+4*h;}
uint Twin(uint h){return R[Corner(h)+1];}
"""

_AFFINE = """
struct Affine { float3 i,j,k,t; };
float3 Apply(float3 p, Affine m){
    precise float3 v=(p.x*m.i+p.y*m.j)+p.z*m.k;
    return v;
}
Affine LoadAffine(uint at){
    Affine m;
    m.i=asfloat(Scratch.Load3(at));
    m.j=asfloat(Scratch.Load3(at+12));
    m.k=asfloat(Scratch.Load3(at+24));
    m.t=asfloat(Scratch.Load3(at+36));
    return m;
}
"""

_TRIG = f"""
float2 Trig(float turns){{
    precise float x=turns*{f(2*pi)};
    precise float scaled=x*{f(2/pi)};
    int n=int(round(scaled));
    precise float a=x-float(n)*1.5703125;
    precise float r=a-float(n)*{f(pi/2-1.5703125)};
    precise float z=r*r;
    precise float s=((((({f(1/362880)}*z+{f(-1/5040)})*z+{f(1/120)})*z+{f(-1/6)})*z)+1.0)*r;
    precise float c=((((({f(-1/3628800)}*z+{f(1/40320)})*z+{f(-1/720)})*z+{f(1/24)})*z-0.5)*z)+1.0;
    float2 pair=(n&1)!=0?float2(c,-s):float2(s,c);
    return (n&2)!=0?-pair:pair;
}}
"""

_PALETTE = """
void SaveAffine(uint at,Affine m){
    Scratch.Store3(at,asuint(m.i));
    Scratch.Store3(at+12,asuint(m.j));
    Scratch.Store3(at+24,asuint(m.k));
    Scratch.Store3(at+36,asuint(m.t));
}
Affine Compose(Affine a,Affine b){
    Affine outM;
    outM.i=Apply(a.i,b);
    outM.j=Apply(a.j,b);
    outM.k=Apply(a.k,b);
    precise float3 t=Apply(a.t,b)+b.t;
    outM.t=t;
    return outM;
}
Affine Srt(float3 axes,float3 turns,float3 shift,bool inverse){
    float2 x=Trig(turns.x),y=Trig(turns.y),z=Trig(turns.z);
    precise float3 i=float3(y.y*z.y,y.y*z.x,-y.x);
    precise float3 j=float3(-x.y*z.x+x.x*y.x*z.y,x.y*z.y+x.x*y.x*z.x,x.x*y.y);
    precise float3 k=float3(x.x*z.x+x.y*y.x*z.y,-x.x*z.y+x.y*y.x*z.x,x.y*y.y);
    precise float3 gain=inverse?1.0/axes:axes;
    precise float3 u=(inverse?float3(i.x,j.x,k.x):i)*gain.x;
    precise float3 v=(inverse?float3(i.y,j.y,k.y):j)*gain.y;
    precise float3 w=(inverse?float3(i.z,j.z,k.z):k)*gain.z;
    Affine m;
    m.i=u; m.j=v; m.k=w; m.t=shift;
    if(inverse)m.t=Apply(-shift,m);
    return m;
}
float3 Channel(uint at,float t){
    precise float3 a=Input3(at);
    precise float3 value=a+(Input3(at+9)-a)*t;
    return value;
}
uint SkinPhase(){
    uint n=R[22],d=R[23],s=R[24],master=Tick+R[25];
    uint sampleId=(master/d)*n+((master%d)*n)/d;
    uint beat=(sampleId/s)*65536+((sampleId%s)*65536)/s;
    uint width=R[28]-R[27];
    uint shift=min(16u,uint(firstbitlow(width)));
    return ((beat-R[27])*(65536u>>shift))/(width>>shift);
}
[numthreads(1,1,1)]
void SkinPaletteCS(uint3 id:SV_DispatchThreadID){
    uint phase=SkinPhase();
    int value=SkinValue(phase);
    uint q=(asuint(value)&65535u)>>6;
    Scratch.Store(ControlAt(0)+12,Tick);
    Scratch.Store(ControlAt(1)+12,phase);
    Scratch.Store(ControlAt(2)+12,asuint(value));
    Scratch.Store(ControlAt(3)+12,q);
    float t=float(q)*(1.0/1024.0);
    [loop]for(uint j=0;j<R[3];++j){
        uint row=R[9]+28*j;
        Affine local=Srt(Channel(row+10,t),Channel(row+13,t),Channel(row+16,t),false);
        if(j!=0)local=Compose(local,LoadAffine(96*R[row]));
        SaveAffine(96*j,local);
        Affine inv=Srt(Input3(row+1),Input3(row+4),Input3(row+7),true);
        Affine m=Compose(inv,local);
        if(R[21]!=0){m.i.z=-m.i.z; m.j.z=-m.j.z; m.k.z=-m.k.z; m.t.z=-m.t.z;}
        SaveAffine(96*j+48,m);
    }
}
"""

_CONTROLS = """
[numthreads(64,1,1)]
void SkinControlsCS(uint3 id:SV_DispatchThreadID){
    uint i=id.x;
    if(i>=R[4])return;
    uint row=R[10]+5*i;
    float3 p=Input3(row);
    uint joints=R[row+3],weights=R[row+4];
    precise float3 sum=0;
    [unroll]for(uint j=0;j<4;++j){
        uint weight=(weights>>(8*j))&255u;
        uint joint=(joints>>(8*j))&255u;
        if(weight!=0){
            Affine m=LoadAffine(96*joint+48);
            precise float3 position=Apply(p,m)+m.t;
            sum=sum+position*(float(weight)/255.0);
        }
    }
    float3 shift=float3(asint(uint3(R[18],R[19],R[20])))*(1.0/65536.0);
    precise float3 value=sum*(float(R[17])*(1.0/65536.0))+shift;
    Scratch.Store3(ControlAt(i),asuint(value));
    if(i>=4)Scratch.Store(ControlAt(i)+12,0);
}
"""

_CENTRES = """
[numthreads(64,1,1)]
void SkinCentresCS(uint3 id:SV_DispatchThreadID){
    uint face=id.x;
    if(face>=R[5])return;
    uint first=R[R[11]+face],end=R[R[11]+face+1];
    precise float weight=1.0/float(end-first);
    precise float3 sum=0;
    [loop]for(uint h=first;h<end;++h)sum=sum+Control(R[Corner(h)])*weight;
    Scratch.Store4(RefinedAt(face),uint4(asuint(sum),0));
}
"""

_EDGES = """
uint FaceOf(uint h){
    uint lo=0,hi=R[5];
    [loop]while(hi-lo>1){
        uint mid=(lo+hi)>>1;
        if(R[R[11]+mid]<=h)lo=mid; else hi=mid;
    }
    return lo;
}
float3 Even(uint fan){
    uint row=R[13]+3*fan,first=R[14]+R[row+1],count=R[row+2];
    float k=float(2*count);
    precise float weight=4.0/(k*k);
    precise float3 sum=0;
    [loop]for(uint j=0;j<count;++j){
        uint h=R[first+j];
        sum=sum+Control(R[Corner(Twin(h))])*weight;
        sum=sum+Refined(FaceOf(h))*weight;
    }
    sum=sum+Control(R[row])*((k-4.0)/k);
    return sum;
}
float3 Edge(uint ordinal){
    // No edge-ID lookup allocation. Lower corner IDs enumerate one edge each.
    [loop]for(uint h=0;h<R[7];++h){
        uint other=Twin(h);
        if(h>=other)continue;
        if(ordinal!=0){--ordinal;continue;}
        uint a=(R[Corner(h)+2]&1u)==0?h:other;
        uint b=Twin(a);
        precise float3 sum=Control(R[Corner(a)])*0.25+Control(R[Corner(b)])*0.25;
        sum=sum+Refined(FaceOf(a))*0.25;
        sum=sum+Refined(FaceOf(b))*0.25;
        return sum;
    }
    return 0;
}
[numthreads(64,1,1)]
void SkinEdgesEvenCS(uint3 id:SV_DispatchThreadID){
    uint i=id.x;
    if(i>=R[6]+R[7]/2)return;
    float3 position;
    [branch]if(i<R[6])position=Even(i);else position=Edge(i-R[6]);
    Scratch.Store4(RefinedAt(R[5]+i),uint4(asuint(position),0));
}
"""

_NORMALS = """
float Norm(float3 v){
    float s=max(abs(v.x),max(abs(v.y),abs(v.z)));
    // At most sqrt(3)*s times the other edge (<=128). Such a
    // contribution cannot pass 1e-20, even before denormal flushing.
    if(s<1e-24)return 0;
    precise float3 a=v/s;
    precise float lengthSq=(a.x*a.x+a.y*a.y)+a.z*a.z;
    precise float value=s*sqrt(lengthSq);
    return value;
}
[numthreads(64,1,1)]
void SkinNormalsCS(uint3 id:SV_DispatchThreadID){
    uint i=id.x;
    if(i>=R[8])return;
    uint row=R[15]+3*i,first=R[row+2],end=R[row+3];
    if(i+1<R[8])end=R[row+5];
    float3 p=Refined(i);
    precise float3 sum=0;
    [loop]for(uint j=first;j<end;++j){
        uint at=R[16]+2*j;
        precise float3 a=Refined(R[at])-p,b=Refined(R[at+1])-p;
        precise float product=Norm(a)*Norm(b);
        if(product>1e-20){
            precise float3 oriented=a.yzx*b.zxy-a.zxy*b.yzx;
            sum=sum+oriented/product;
        }
    }
    precise float lengthSq=(sum.x*sum.x+sum.y*sum.y)+sum.z*sum.z;
    precise float3 n=float3(1,0,0);
    if(lengthSq>1e-6)n=sum/sqrt(lengthSq);
    Vertices.Store4(32*i,asuint(float4(p,n.x)));
    Vertices.Store4(32*i+16,uint4(asuint(n.yz),R[row],R[row+1]));
}
"""


def sources(curve):
    yield _HEADER + _AFFINE + _TRIG + scalar(curve) + _PALETTE
    yield _HEADER + _AFFINE + _CONTROLS
    yield _HEADER + _CENTRES
    yield _HEADER + _EDGES
    yield _HEADER + _NORMALS
