"""Finite six-face topology and forward deformation generated at initialization."""
from nw06_multipart_layout import ARGUMENT_SLOT, INSTANCE_SLOT, Producer
from nw06_multipart_images import LERP15, THREAD, declaration
from nw06_raster_shaders import f, v, array, u


def topology(scene):
    n=scene.geometry["stations"]
    verts, indices = 0,0
    faces=[]
    for axis in range(3):
        for positive in (0,1):
            nu,nv=((n,1,1)[(axis+j)%3] for j in (1,2))
            faces.append((verts,indices,axis,positive,nu,nv))
            verts+=(nu+1)*(nv+1)
            indices+=nu*nv*6
    assert (verts,indices)==scene.band_counts
    return faces


def mapping(scene):
    faces=topology(scene)
    return (array("uint4","Face",(u((a,b,c,d)) for a,b,c,d,_,_ in faces))
            +array("uint2","Cells",(u((a,b)) for *_,a,b in faces))+"""
uint FaceOf(uint i,bool index){
    uint face=0;
    [unroll]for(uint k=1;k<6;++k)if(i>=(index?Face[k].y:Face[k].x))face=k;
    return face;
}
float3 UnitPosition(uint i){
    uint face=FaceOf(i,false),axis=Face[face].z;
    uint j=i-Face[face].x;uint2 cells=Cells[face];
    float3 q=0;
    q[axis]=Face[face].w;
    q[(axis+1)%3]=float(j%(cells.x+1))/cells.x;
    q[(axis+2)%3]=float(j/(cells.x+1))/cells.y;
    return q-0.5;
}
uint TriangleVertex(uint face,uint quad,uint corner){
    uint stride=Cells[face].x+1, base=Face[face].x+(quad/Cells[face].x)*stride+quad%Cells[face].x;
    uint corners[6]={0,1,stride+1,0,stride+1,stride};
    if(Face[face].w==0)corner=(corner/3)*3+(3-corner%3)%3;
    return base+corners[corner];
}
""")


def geometry(scene):
    nv,ni=scene.band_counts
    pair=2*nv; total_indices=2*ni+6
    g=scene.geometry; w,h=scene.height_image["width"],scene.height_image["height"]
    helpers=declaration(5,"Height")+declaration(0,"Position")+mapping(scene)+LERP15+f"""
int PeriodicQ16(float uv,int dimension){{
    precise float p=uv*dimension;
    int whole=(int)p;
    precise float remainder=p-float(whole);
    int partial=(whole&(dimension-1))*65536+(int)(remainder*65536.0);
    return partial&(dimension*65536-1);
}}
int At(int2 p){{return (int)Height[(p.x&{w-1})+(p.y&{h-1})*{w}];}}
int SampleHeight(float2 uv){{
    int2 q=int2(PeriodicQ16(uv.x,{w}),PeriodicQ16(uv.y,{h}));
    int2 p=q>>16,frac=q&65535;
    int top=Interpolate15(At(p),At(p+int2(1,0)),frac.x).x;
    int bottom=Interpolate15(At(p+int2(0,1)),At(p+1),frac.x).x;
    return max(0,Interpolate15(top,bottom,frac.y).x);
}}
"""
    yield Producer("RasterDisplaceCS",(5,0),pair,helpers+THREAD+f"""void RasterDisplaceCS(uint3 thread:SV_DispatchThreadID){{
    uint id=thread.x;if(id>={pair}u)return;
    float3 unit=UnitPosition(id%{nv}u);
    precise float3 p=unit*{v(g['dimensions'])};
    precise float2 uv=p.xy*{v(g['uv_scale'])}+{v(g['uv_offset'])};
    precise float height=float(SampleHeight(uv)-16384)/32767.0;
    float aliases=abs(unit.x)==0.5?3.0:2.0;
    precise float q=-(p.y+sign(p.y)*height*{f(g['displace_y'])}/aliases)*{f(g['band_y_scale'])}-{f(g['bend_center_x'])};
    precise float y=p.x+(id<{nv}u?{f(g['band_offsets'][0])}:{f(g['band_offsets'][1])});
    precise float clipped=clamp(y,0.0,{f(g['bend_length'])});
    precise float angle=clipped/{f(g['bend_length'])}*{f(6.283185307179586*g['bend_turns'])};
    float s,c;sincos(angle,s,c);float tail=y-clipped;
    float3 warped=float3({f(g['bend_center_x'])}+c*q-s*tail,s*q+c*tail,p.z);
    uint k=id*3;Position[k]=asuint(warped.x);Position[k+1]=asuint(warped.y);Position[k+2]=asuint(warped.z);
}}
""")
    groups=(pair+63)//64
    load="""float3 LoadPosition(uint id){uint k=id*3;return asfloat(uint3(Position[k],Position[k+1],Position[k+2]));}
"""
    def reduce(entry,slots,count,read,valid):
        src=declaration(slots[0],"Position")+declaration(slots[1],"Bounds")+load+"""
groupshared float3 Low[64];groupshared float3 High[64];
"""+THREAD+f"""void {entry}(uint3 thread:SV_DispatchThreadID,uint lane:SV_GroupIndex,uint3 group:SV_GroupID){{
    uint id=thread.x;
    float3 lo=3.402823e38,hi=-3.402823e38;
    if(id<{valid}u){{{read}}}
    Low[lane]=lo;High[lane]=hi;GroupMemoryBarrierWithGroupSync();
    [unroll]for(uint step=32;step>0;step>>=1){{
        if(lane<step){{Low[lane]=min(Low[lane],Low[lane+step]);High[lane]=max(High[lane],High[lane+step]);}}
        GroupMemoryBarrierWithGroupSync();
    }}
    if(lane==0){{uint k=group.x*6;
        [unroll]for(uint a=0;a<3;++a){{Bounds[k+a]=asuint(Low[0][a]);Bounds[k+3+a]=asuint(High[0][a]);}}
    }}
}}
"""
        return Producer(entry,slots,count,src)
    yield reduce("RasterBoundsCS",(0,1),pair,"lo=LoadPosition(id);hi=lo;",pair)
    yield reduce("RasterCenterCS",(1,2),1,
                 f"for(uint j=id;j<{groups}u;j+=64){{lo=min(lo,LoadPosition(j*2));hi=max(hi,LoadPosition(j*2+1));}}",groups)
    yield Producer("RasterMeshCS",(0,2,3,4),total_indices,
                   declaration(0,"Position")+declaration(2,"Bounds")+"RWByteAddressBuffer Vertices:register(u3);\n"
                   +declaration(4,"Indices")+mapping(scene)+load+THREAD+f"""void RasterMeshCS(uint3 thread:SV_DispatchThreadID){{
    uint id=thread.x;
    if(id<{2*ni}u){{
        uint j=id%{ni}u,face=FaceOf(j,true),k=j-Face[face].y;
        Indices[id]=(id/{ni}u)*{nv}u+TriangleVertex(face,k/6,k%6);
    }}else if(id<{total_indices}u){{
        uint fan[6]={{0,1,2,0,2,3}};Indices[id]={pair}u+fan[id-{2*ni}u];
    }}
    if(id>={pair+4}u)return;
    float3 pos,normal;float2 uv;
    if(id<{pair}u){{
        uint part=id/{nv}u,local=id%{nv}u,face=FaceOf(local,false);
        uint stride=Cells[face].x+1,j=local-Face[face].x;
        int2 grid=int2(j%stride,j/stride);
        pos=LoadPosition(id);normal=0;
        [unroll]for(int dy=-1;dy<=0;++dy)[unroll]for(int dx=-1;dx<=0;++dx){{
            int2 cell=grid+int2(dx,dy);
            if(any(cell<0)||any(cell>=int2(Cells[face])))continue;
            uint quad=cell.x+cell.y*Cells[face].x;
            [unroll]for(uint tri=0;tri<2;++tri){{
                uint a=TriangleVertex(face,quad,tri*3),b=TriangleVertex(face,quad,tri*3+1),c=TriangleVertex(face,quad,tri*3+2);
                if(local==a||local==b||local==c){{
                    uint base=part*{nv}u;float3 p=LoadPosition(base+a);
                    normal+=cross(LoadPosition(base+b)-p,LoadPosition(base+c)-p);
                }}
            }}
        }}
        float len2=dot(normal,normal);normal=len2>1e-20?normal*rsqrt(len2):float3(0,0,0);
        float3 lo=asfloat(uint3(Bounds[0],Bounds[1],Bounds[2])),hi=asfloat(uint3(Bounds[3],Bounds[4],Bounds[5]));
        pos-=(lo+hi)*0.5;
        uv=UnitPosition(local).xy*{v(g['dimensions'][:2])}*{v(g['uv_scale'])}+{v(g['uv_offset'])};
        uv.x*={f(g['uv_u_after'])};
    }}else{{
        uint j=id-{pair}u;
        uv=float2(j==1||j==2,j>=2);pos=float3((uv.x-.5)*{f(g['flash_size'])},(.5-uv.y)*{f(g['flash_size'])},{f(g['flash_z'])});
        // The viewer-facing original Grid side flips U before its second quarter X turn.
        uv=1.0-uv;normal=float3(0,0,-1);
    }}
    Vertices.Store3(32*id,asuint(pos));Vertices.Store3(32*id+12,asuint(normal));Vertices.Store2(32*id+24,asuint(uv));
}}
""")


def instances(scene, bank):
    s=scene.instances
    count=s['count'] if bank==0 else 1
    setup=(f"""float scale=1,angle=0,z=0;
    for(uint k=0;k<id;++k){{z+=scale*{f(s['step_z'])};scale*={f(s['step_scale'])};angle+={f(s['step_turns'])};}}
    scale*={f(s['outer_scale'])};z=z*{f(s['outer_scale'])}+{f(s['outer_z'])};"""
           if bank==0 else "float scale=1,angle=0,z=0;")
    slot=INSTANCE_SLOT+bank
    return Producer("RasterInstanceCS",(slot,),count,declaration(slot,"Instance")+THREAD+f"""void RasterInstanceCS(uint3 thread:SV_DispatchThreadID){{
    uint id=thread.x;if(id>={count}u)return;{setup}
    float sn,cs;sincos(angle*6.28318530718,sn,cs);
    float words[20]={{scale*cs,scale*sn,0,0,-scale*sn,scale*cs,0,0,0,0,scale,0,0,0,z,1,0,0,0,0}};
    [unroll]for(uint j=0;j<20;++j)Instance[20*id+j]=asuint(words[j]);
}}
""")


def arguments(part):
    slot=ARGUMENT_SLOT+part
    return Producer("RasterArgsCS",(8,slot),5,"Buffer<uint> Parts:register(t8);\n"+declaration(slot,"Args")+THREAD+f"""void RasterArgsCS(uint3 thread:SV_DispatchThreadID){{
    uint i=thread.x;if(i>=5)return;uint row=4+16*{part};
    Args[i]=i==0?Parts[row+5]:i==1?Parts[row+10]:i==2?Parts[row+4]:0;
}}
""")
