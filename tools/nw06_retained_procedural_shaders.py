"""Finite assembly6 INIT shader generation from primitive/operation controls."""
import struct

import nw06_retained_procedural as procedural
import nw06_retained_procedural_numeric as numeric
from nw06_retained_geometry_wire import cylinder_ring
from nw06_retained_scalar_curve import FTZ_HLSL
from nw06_retained_surface_shaders import _BOUNDED_EULER, _CYLINDRICAL_U
from nw06_retained_shaders import f, v

ENTRY = "RetainedV12ProceduralGeometryCS"

AFFINE = FTZ_HLSL+_BOUNDED_EULER+"""
struct Affine32 { float3x3 rows; float3 move; };
float Q(float x){return RetainedScalarFTZ(x);}
precise float3 Q3(float3 x){return float3(Q(x.x),Q(x.y),Q(x.z));}
precise float3 Linear(float3 x,float3x3 r){
    precise float3 a=Q3(x.x*r[0]),b=Q3(x.y*r[1]),c=Q3(x.z*r[2]);
    return Q3(Q3(a+b)+c);
}
precise float Dot32(float3 a,float3 b){
    precise float3 p=Q3(a*b);return Q(Q(p.x+p.y)+p.z);
}
precise float3 Cross32(float3 a,float3 b){return Q3(Q3(a.yzx*b.zxy)-Q3(a.zxy*b.yzx));}
Affine32 Srt(float3 scale,float3 turns,float3 move){
    float3x3 r=abs(turns.x)<1e-6&&abs(turns.y)<1e-6&&abs(turns.z)<1e-6
        ?float3x3(1,0,0,0,1,0,0,0,1):Euler(turns);
    Affine32 a;a.rows=float3x3(Q3(scale.x*r[0]),Q3(scale.y*r[1]),Q3(scale.z*r[2]));a.move=move;return a;
}
Affine32 Then(Affine32 a,Affine32 b){
    Affine32 r;
    r.rows=float3x3(Linear(a.rows[0],b.rows),Linear(a.rows[1],b.rows),Linear(a.rows[2],b.rows));
    r.move=Q3(Linear(a.move,b.rows)+b.move);return r;
}
Affine32 Accumulate(Affine32 step,uint n){
    Affine32 value=Srt(float3(1,1,1),float3(0,0,0),float3(0,0,0));
    [loop]for(uint i=0u;i<n;++i)value=Then(value,step);
    return value;
}
precise float3 Point32(float3 p,Affine32 x){return Q3(Linear(p,x.rows)+x.move);}
precise float3 Norm32(float3 p){precise float d=Q(sqrt(Dot32(p,p)));return Q3(p/d);}
precise float3 Cubic32(float3 p,Affine32 a,float3 n){
    float3 m=abs(n);uint axis=m.x>=m.y&&m.x>=m.z?0u:(m.y>=m.z?1u:2u);
    precise float sign=n[axis]>0?1.0:-1.0;
    float3x3 columns=transpose(a.rows);
    uint u=axis==0u?2u:0u,v=axis==1u?2u:1u;
    precise float us=axis==0u?sign:(axis==1u?1.0:-sign),vs=axis==1u?-sign:-1.0;
    precise float x=Q(Dot32(p,us*columns[u])+us*a.move[u]);
    precise float y=Q(Dot32(p,vs*columns[v])+vs*a.move[v]);
    return float3(x,y,0);
}
"""

BINDINGS = """Buffer<uint> GeometryRecipe:register(t0);
Buffer<uint> DrawTable:register(t8);
RWByteAddressBuffer Vertices:register(u0);
RWBuffer<uint> Indices:register(u1);
RWByteAddressBuffer Attributes:register(u2);
void StoreVertex(uint i,float3 p,float3 n,float2 uv){
    uint at=32u*i;
    Vertices.Store3(at,asuint(p));Vertices.Store3(at+12u,asuint(n));Vertices.Store2(at+24u,asuint(uv));
    Indices[i]=i;
}
void StoreInstance(uint i,Affine32 a,float offset){
    uint at=80u*i;
    Attributes.Store4(at,asuint(float4(a.rows[0],0)));
    Attributes.Store4(at+16u,asuint(float4(a.rows[1],0)));
    Attributes.Store4(at+32u,asuint(float4(a.rows[2],0)));
    Attributes.Store4(at+48u,asuint(float4(a.move,1)));
    Attributes.Store4(at+64u,asuint(float4(offset,0,0,0)));
}
"""


def srt(values):
    return "Srt("+",".join(v(values[i:i+3]) for i in (0,3,6))+")"


def array(typename, name, values):
    items=tuple(values)
    return f"static const {typename} {name}[{len(items)}]={{"+",".join(items)+"};\n"


def _bits(value):
    return struct.unpack("<I",struct.pack("<f",value))[0]


def _float2_words(rows,name):
    return array("uint2",name,(f"uint2(0x{a:08x}u,0x{b:08x}u)" for a,b in rows))


def _primitive(part,key,seed):
    kind=part.kind
    if kind=="closed_torus":
        major,minor,outer,inner,phase=part.controls
        return f"""
float3 {key}Base(uint i){{
    uint ring=i/{minor}u,corner=i%{minor}u;
    precise float q=Q(Q({f(phase)}/{f(minor)})+Q(float(corner)/{f(minor)}));float sn,cs;Rdl7SinCos(q,sn,cs);
    precise float3 p=float3(Q(Q(sn*{f(inner)})-{f(outer)}),Q(-cs*{f(inner)}),0);
    Affine32 step={srt((1,1,1,0,numeric.stage(1/major),0,0,0,0))};
    [loop]for(uint j=0u;j<ring;++j)p=Point32(p,step);
    return p;
}}
"""
    if kind=="capped_cylinder":
        n,bottom=part.controls
        ring=_float2_words(cylinder_ring(n),key+"Ring")
        low=0 if bottom else -.5
        return ring+f"""
float3 {key}Base(uint i){{
    uint row=i/{n}u;
    if(row<2u){{float2 p=asfloat({key}Ring[i%{n}u]);return float3(p.x,{f(low)}+float(row),p.y);}}
    precise float3 sum=0;
    [loop]for(uint j=0u;j<{n}u;++j){{float2 p=asfloat({key}Ring[j]);
         sum=Q3(sum+Q3(float3(p.x,0,p.y)*{f(numeric.stage(1/n))}));}}
    sum.y={f(low)}+float(i-{2*n}u);return sum;
}}
"""
    if kind=="capped_sphere":
        from nw06_retained_prototype import CAP_INVERSE_WORDS, PrototypeSpec, _tables
        n,m=part.controls
        tables,_,rings=_tables(PrototypeSpec("sphere",sectors=n,stacks=m,uv_scale=1.))
        upper="{"+",".join(f"{i}u" for i in rings[1])+"}"
        lower="{"+",".join(f"{i}u" for i in rings[0])+"}"
        size=n*(m+1)
        return (_float2_words(tables["Latitude"],key+"Latitude")+
                _float2_words(tables["Longitude"],key+"Longitude")+f"""
static const uint {key}Upper[{n}]={upper};
static const uint {key}Lower[{n}]={lower};
float3 {key}Sphere(uint i){{
    uint row=i/{n}u,lon=(i%{n}u+uint(row>0u))%{n}u;
    float2 lat=asfloat({key}Latitude[row]),turn=asfloat({key}Longitude[lon]);
    return float3(Q(turn.x*lat.x),lat.y,Q(turn.y*lat.x));
}}
float3 {key}Base(uint i){{
    if(i<{size}u)return {key}Sphere(i);
    precise float3 sum=0;
    [loop]for(uint j=0u;j<{n}u;++j){{
        uint at=i=={size}u?{key}Lower[j]:{key}Upper[j];
        precise float3 item=Q3({key}Sphere(at)*asfloat(0x{CAP_INVERSE_WORDS[n-8]:08x}u));
        sum=Q3(sum+item);
    }}
    return sum;
}}
""")
    if kind!="unit_box":
        raise ValueError("assembly6 stencil geometry needs its own compute contract")
    return array("float3",key+"Box",map(v,seed.points))+f"float3 {key}Base(uint i){{return {key}Box[i];}}\n"


def _part(part,key):
    seed=procedural.seed(part)
    geometry,suffix=procedural.prepare_part(part)
    stages=part.steps[:len(part.steps)-len(suffix)]
    polygons,fans=procedural.corner_fans(geometry)
    # This directory contains primitive indices and ordered edges. There are
    # no substituted transformed positions, UVs, normals or placement rows.
    p_edges,p_triangles,p_inputs,p_ranges,p_polys,p_hull=[],[],[],[],[],[]
    fan_offsets={}
    for face,attributes in zip(seed.faces,geometry.faces,strict=True):
        offset=len(p_inputs)
        p_inputs.extend(zip(face.corners,face.uv,strict=True))
        p_ranges.append((offset,len(face.corners)))
        p_hull.append(face.mask)
        def record(polygon,vertex,uv_lookup):
            fan=fans[(polygon,vertex)]
            start=fan_offsets.get(fan)
            if start is None:
                start=len(p_edges)
                fan_offsets[fan]=start
                p_edges.extend(fan)
            p_triangles.append((vertex,uv_lookup.get(vertex,0xffffffff),start,len(fan)))
        lookup={vertex:offset+j for j,vertex in enumerate(face.corners)}
        if face.fan is None:
            polygon=len(p_polys)
            p_polys.append(len(p_ranges)-1)
            for triangle in procedural.corners_of(attributes):
                for vertex,_ in triangle:
                    record(polygon,vertex,lookup)
        else:
            for triangle in procedural.corners_of(attributes):
                polygon=len(p_polys)
                p_polys.append(len(p_ranges)-1)
                for vertex,_ in triangle:
                    record(polygon,vertex,lookup)
    base=_primitive(part,key,seed)
    if len(polygons)!=len(p_polys):
        raise ValueError("assembly6 topology and fan directory differ")
    base+=array("float3",key+"Uv0",(v(q) for _,q in p_inputs))
    base+=array("uint2",key+"Span",(f"uint2({a}u,{n}u)" for a,n in p_ranges))
    base+=array("uint",key+"Vertex",(f"{i}u" for i,_ in p_inputs))
    base+=array("uint",key+"Mask",(f"{i}u" for i in p_hull))
    base+=array("uint2",key+"Edge",(f"uint2({a}u,{b}u)" for a,b in p_edges))
    base+=array("uint4",key+"Corner",(f"uint4({i}u,{j}u,{a}u,{n}u)" for i,j,a,n in p_triangles))
    face_per_vertex=tuple(p_polys[i] for i,polygon in enumerate(polygons)
                          for _ in procedural.corners_of(polygon) for __ in range(3))
    if len(face_per_vertex)!=len(p_triangles):
        raise ValueError("assembly6 per-vertex primitive directory")
    base+=array("uint",key+"Face",(f"{i}u" for i in face_per_vertex))
    initial=1 if part.kind=="capped_cylinder" else 0
    base+=f"float3 {key}P0(uint i,out uint selected){{selected={initial}u;return {key}Base(i);}}\n"
    px=0;has_selection=False;uv=[]
    for j,step in enumerate(stages,1):
        mask=step.mask
        if step.op=="position_srt":
            base+=f"""float3 {key}P{j}(uint i,out uint selected){{
                float3 p={key}P{px}(i,selected);
                if({mask}u==0u||(selected&{mask}u)!=0u)p=Point32(p,{srt(step.values)});
                return p;
            }}\n"""
            px=j
        elif step.op=="cube_select":
            has_selection=True
            base+=f"""float3 {key}P{j}(uint i,out uint selected){{
                float3 p={key}P{px}(i,selected);
                selected=uint(all(abs(Q3(p-{v(step.values[:3])}))<=Q3({v(step.values[3:])}*.5)));
                return p;
            }}\n"""
            px=j
        elif step.op in procedural.TRANSFORMS:
            start=f"{{uint selected;float3 p={key}P{px}({key}Vertex[alias],selected);"
            if step.op=="cubic_uv":
                start+=f"""uint2 r={key}Span[face];bool active={mask}u==0u;
                if(!active){{active={key}Mask[face]!=0u;
                    if({int(has_selection)}u!=0u){{
                        active=true;
                        [loop]for(uint j=0u;j<r.y;++j){{
                            uint hit;{key}P{px}({key}Vertex[r.x+j],hit);
                            active=active&&hit!=0u;
                        }}
                    }}
                }}
                if(active){{
                    uint ignored;float3 a={key}P{px}({key}Vertex[r.x+r.y-1u],ignored);
                    float3 b={key}P{px}({key}Vertex[r.x],ignored),c={key}P{px}({key}Vertex[r.x+1u],ignored);
                    result=Cubic32(p,{srt(step.values)},Cross32(Q3(b-a),Q3(c-a)));
                }}"""
            elif step.op=="cylindrical_uv":
                start+=f"p=Point32(p,{srt(step.values)});result=float3(RgpCylindricalU(p.x,p.z),-p.y,0);"
            else:
                input_name="result" if step.op=="uv_srt" else "p"
                start+=f"if({mask}u==0u||(selected&{mask}u)!=0u)result=Point32({input_name},{srt(step.values)});"
            uv.append(start+"}")
    base+=f"""float3 {key}Uv(uint face,uint alias){{
    float3 result={key}Uv0[alias]; {''.join(uv)} return result;
}}
"""
    factored=bool(suffix and suffix[0].op=="repeat_normal_offset")
    product,operations=1,[]
    if not factored:
        for step in suffix:
            if step.op=="repeat_srt":
                operations.append(f"p=Point32(p,Accumulate({srt(step.values)},instance/{product}u%{step.values[9]}u));")
                product*=step.values[9]
            else:
                operations.append(f"p=Point32(p,{srt(step.values)});")
    base+=f"""float3 {key}Position(uint i,uint instance){{
    uint unused;float3 p={key}P{px}(i,unused);{''.join(operations)}return p;
}}
"""
    static=""
    if factored:
        step=suffix[0]
        static=f"""if(i<{step.values[9]}u)StoreInstance(i,Accumulate({srt(step.values)},i),Q(float(i)*{f(step.values[10])}));"""
    base+=f"""void {key}Emit(uint i,uint first){{
    uint lane=i%{len(p_triangles)}u,instance=i/{len(p_triangles)}u,face={key}Face[lane];
    uint4 row={key}Corner[lane];
    precise float3 p={key}Position(row.x,instance),normal=0;
    [loop]for(uint j=0u;j<row.w;++j){{
        uint2 edge={key}Edge[row.z+j];precise float3 a=Q3({key}Position(edge.x,instance)-p),b=Q3({key}Position(edge.y,instance)-p);
        precise float denom=Q(Dot32(a,a)*Dot32(b,b));
        if(denom>1e-20)normal=Q3(normal+Q3(Cross32(a,b)*Q(1.0/denom)));
    }}
    precise float3 uv=0;
    if(row.y!=0xffffffffu)uv={key}Uv(face,row.y);
    else{{
        uint2 range={key}Span[face];precise float inv=Q(1.0/float(range.y));
        [loop]for(uint j=0u;j<range.y;++j)uv=Q3(uv+Q3({key}Uv(face,range.x+j)*inv));
    }}
    {static}
    StoreVertex(first+i,p,Norm32(normal),uv.xy);
}}
"""
    return base,len(p_triangles)*product


def geometry(assembly):
    sources, body=[],[]
    offset=0
    for i,part in enumerate(assembly.parts):
        key=f"Part{i}"
        source,count=_part(part,key)
        sources.append(source)
        body.append(f"if(i<{offset+count}u){{{key}Emit(i-{offset}u,first+{offset}u);return;}}")
        offset+=count
    if offset!=3*assembly.triangles:
        raise ValueError("assembly6 shader topology/index extent")
    return AFFINE+BINDINGS+_CYLINDRICAL_U+''.join(sources)+f"""
[numthreads(64,1,1)]
void {ENTRY}(uint3 thread:SV_DispatchThreadID){{
    uint row=DrawTable[18u]+12u*GeometryRecipe[3u],i=thread.x;
    if(i>=DrawTable[row+4u])return;
    uint first=DrawTable[row+3u];
    {''.join(body)}
}}
"""


def outward():
    from nw06_retained_shell_shaders import emit
    from nw06_retained_composition_shaders import _once
    body=_once(emit(),'RetainedV10ShellEmitCS(','RetainedV12OutwardEmitCS(','outward entry')
    body=_once(body,'uint3(0u,2u,3u):uint3(0u,1u,2u)',
               'uint3(1u,3u,2u):uint3(1u,0u,3u)','outward original face fan')
    start='''    precise float3 first=ShellLoad(alias).xyz*asfloat(ShellRecipe[8u]);
    return first*asfloat(ShellRecipe[9u]);'''
    edited='''    uint a=ShellRecipe[14u];
    float3 s=asfloat(uint3(ShellRecipe[a],ShellRecipe[a+1u],ShellRecipe[a+2u]));
    float3 r=asfloat(uint3(ShellRecipe[a+3u],ShellRecipe[a+4u],ShellRecipe[a+5u]));
    float3 t=asfloat(uint3(ShellRecipe[a+6u],ShellRecipe[a+7u],ShellRecipe[a+8u]));
    return Point32(ShellLoad(alias).xyz,Srt(s,r,t));'''
    return AFFINE+_once(body,start,edited,'outward post-stencil source SRT')
