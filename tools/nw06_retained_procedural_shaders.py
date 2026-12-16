"""Finite assembly6 INIT shader generation from primitive/operation controls."""
import nw06_retained_procedural as procedural
import nw06_retained_procedural_numeric as numeric
import nw06_retained_procedural_tables as tables
from nw06_retained_scalar_curve import FTZ_HLSL
from nw06_retained_surface_shaders import _BOUNDED_EULER, _CYLINDRICAL_U
from nw06_retained_shaders import f, v

ENTRY = "RetainedV12ProceduralGeometryCS"
TABLE_ENTRY = "RetainedV12ProceduralGeometryTableCS"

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


_HEX_WORDS = frozenset(("Ring", "Latitude", "Longitude", "Box", "Uv0"))
_FLOAT_ROWS = frozenset(("Box", "Uv0"))


def _access(key, section, index, typed):
    return f"{key}{section}({index})" if typed else f"{key}{section}[{index}]"


def _table(part, key, ordinal, name, typed):
    rows = part.rows(name)
    section, width = next((i, width) for i, (n, width) in enumerate(tables.SECTIONS) if n == name)
    _type = "uint" + (str(width) if width > 1 else "")
    target = "float3" if name in _FLOAT_ROWS else _type
    if not typed:
        def literal(row):
            words = (f"0x{x:08x}u" if name in _HEX_WORDS else f"{x}u" for x in row)
            value = next(words) if width == 1 else f"{_type}(" + ",".join(words) + ")"
            return f"asfloat({value})" if name in _FLOAT_ROWS else value
        return array(target, key + name, map(literal, rows))
    offset = tables.HEADER_WORDS + tables.DIRECTORY_WORDS * ordinal + 6 + 2 * section
    values = tuple(f"GeometryTables[at+{i}u]" for i in range(width))
    read = values[0] if width == 1 else f"{_type}(" + ",".join(values) + ")"
    result = f"asfloat({read})" if name in _FLOAT_ROWS else read
    return (f"{target} {key}{name}(uint i){{uint at=GeometryTables[{offset}u]+{width}u*i;"
            f"return {result};}}\n")


def _primitive(part,key,table,load):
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
        ring=table("Ring")
        low=0 if bottom else -.5
        return ring+f"""
float3 {key}Base(uint i){{
    uint row=i/{n}u;
    if(row<2u){{float2 p=asfloat({load('Ring',f'i%{n}u')});return float3(p.x,{f(low)}+float(row),p.y);}}
    precise float3 sum=0;
    [loop]for(uint j=0u;j<{n}u;++j){{float2 p=asfloat({load('Ring','j')});
         sum=Q3(sum+Q3(float3(p.x,0,p.y)*{f(numeric.stage(1/n))}));}}
    sum.y={f(low)}+float(i-{2*n}u);return sum;
}}
"""
    if kind=="capped_sphere":
        from nw06_retained_prototype import CAP_INVERSE_WORDS
        n,m=part.controls
        size=n*(m+1)
        return (table("Latitude")+table("Longitude")+"\n"+table("Upper")+table("Lower").rstrip("\n")+f"""
float3 {key}Sphere(uint i){{
    uint row=i/{n}u,lon=(i%{n}u+uint(row>0u))%{n}u;
    float2 lat=asfloat({load('Latitude','row')}),turn=asfloat({load('Longitude','lon')});
    return float3(Q(turn.x*lat.x),lat.y,Q(turn.y*lat.x));
}}
float3 {key}Base(uint i){{
    if(i<{size}u)return {key}Sphere(i);
    precise float3 sum=0;
    [loop]for(uint j=0u;j<{n}u;++j){{
        uint at=i=={size}u?{load('Lower','j')}:{load('Upper','j')};
        precise float3 item=Q3({key}Sphere(at)*asfloat(0x{CAP_INVERSE_WORDS[n-8]:08x}u));
        sum=Q3(sum+item);
    }}
    return sum;
}}
""")
    if kind!="unit_box":
        raise ValueError("assembly6 stencil geometry needs its own compute contract")
    return table("Box")+f"""float3 {key}Base(uint i){{return {load('Box','i')};}}\n"""


def _part(part, part_data, ordinal, typed):
    key=f"Part{ordinal}"
    def table(name):
        return _table(part_data, key, ordinal, name, typed)
    def load(name, index):
        return _access(key, name, index, typed)

    first = next((i for i, s in enumerate(part.steps) if s.op in procedural.REPEATS), len(part.steps))
    stages, suffix = part.steps[:first], part.steps[first:]
    base = _primitive(part, key, table, load)
    for name in ("Uv0", "Span", "Vertex", "Mask", "Edge", "Corner", "Face"):
        base += table(name)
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
            start=f"{{uint selected;float3 p={key}P{px}({load('Vertex','alias')},selected);"
            if step.op=="cubic_uv":
                start+=f"""uint2 r={load('Span','face')};bool active={mask}u==0u;
                if(!active){{active={load('Mask','face')}!=0u;
                    if({int(has_selection)}u!=0u){{
                        active=true;
                        [loop]for(uint j=0u;j<r.y;++j){{
                            uint hit;{key}P{px}({load('Vertex','r.x+j')},hit);
                            active=active&&hit!=0u;
                        }}
                    }}
                }}
                if(active){{
                    uint ignored;float3 a={key}P{px}({load('Vertex','r.x+r.y-1u')},ignored);
                    float3 b={key}P{px}({load('Vertex','r.x')},ignored),c={key}P{px}({load('Vertex','r.x+1u')},ignored);
                    result=Cubic32(p,{srt(step.values)},Cross32(Q3(b-a),Q3(c-a)));
                }}"""
            elif step.op=="cylindrical_uv":
                start+=f"p=Point32(p,{srt(step.values)});result=float3(RgpCylindricalU(p.x,p.z),-p.y,0);"
            else:
                input_name="result" if step.op=="uv_srt" else "p"
                start+=f"if({mask}u==0u||(selected&{mask}u)!=0u)result=Point32({input_name},{srt(step.values)});"
            uv.append(start+"}")
    base+=f"""float3 {key}Uv(uint face,uint alias){{
    float3 result={load('Uv0','alias')}; {''.join(uv)} return result;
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
    if factored and not typed:
        static=_placement_store(suffix[0])
    base+=f"""void {key}Emit(uint i,uint first){{
    uint lane=i%{part_data.lanes}u,instance=i/{part_data.lanes}u,face={load('Face','lane')};
    uint4 row={load('Corner','lane')};
    precise float3 p={key}Position(row.x,instance),normal=0;
    [loop]for(uint j=0u;j<row.w;++j){{
        uint2 edge={load('Edge','row.z+j')};precise float3 a=Q3({key}Position(edge.x,instance)-p),b=Q3({key}Position(edge.y,instance)-p);
        precise float denom=Q(Dot32(a,a)*Dot32(b,b));
        if(denom>1e-20)normal=Q3(normal+Q3(Cross32(a,b)*Q(1.0/denom)));
    }}
    precise float3 uv=0;
    if(row.y!=0xffffffffu)uv={key}Uv(face,row.y);
    else{{
        uint2 range={load('Span','face')};precise float inv=Q(1.0/float(range.y));
        [loop]for(uint j=0u;j<range.y;++j)uv=Q3(uv+Q3({key}Uv(face,range.x+j)*inv));
    }}
    {static}
    StoreVertex(first+i,p,Norm32(normal),uv.xy);
}}
"""
    return base,part_data.lanes*product


def _placement_store(step):
    return f"if(i<{step.values[9]}u)StoreInstance(i,Accumulate({srt(step.values)},i),Q(float(i)*{f(step.values[10])}));"


def _typed_placement(assembly):
    # The static palette owns Attributes only when view and stored counts
    # differ. A syntactic count-one offset does not own even row zero.
    if assembly.view_triangles == assembly.triangles:
        return "", ""
    part, = assembly.parts
    step, = (s for s in part.steps if s.op in procedural.REPEATS)
    if not (step.op == "repeat_normal_offset" and 1 < step.values[9] <= 32):
        raise ValueError("assembly6 typed Attributes owner")
    return "void Part0Placement(uint i){" + _placement_store(step) + "}\n", "    Part0Placement(i);\n"


def _geometry(assembly, parts, *, typed):
    sources, body=[],[]
    offset=0
    for i,(part,part_data) in enumerate(zip(assembly.parts,parts,strict=True)):
        key=f"Part{i}"
        source,count=_part(part,part_data,i,typed)
        sources.append(source)
        body.append(f"if(i<{offset+count}u){{{key}Emit(i-{offset}u,first+{offset}u);return;}}")
        offset+=count
    if offset!=3*assembly.triangles:
        raise ValueError("assembly6 shader topology/index extent")
    binding = "Buffer<uint> GeometryTables:register(t1);\n" if typed else ""
    entry = TABLE_ENTRY if typed else ENTRY
    place_decl, place_call = _typed_placement(assembly) if typed else ("", "")
    return AFFINE+BINDINGS+binding+_CYLINDRICAL_U+''.join(sources)+place_decl+f"""
[numthreads(64,1,1)]
void {entry}(uint3 thread:SV_DispatchThreadID){{
    uint row=DrawTable[18u]+12u*GeometryRecipe[3u],i=thread.x;
{place_call}    if(i>=DrawTable[row+4u])return;
    uint first=DrawTable[row+3u];
    {''.join(body)}
}}
"""


def geometry(assembly):
    """Existing historical/default generator; source-only increment leaves it unchanged."""
    return _geometry(assembly,tables.collect(assembly),typed=False)


def geometry_tables(assembly, owner, ordinal, recipe_id):
    """Return prospective typed INIT HLSL and its sidecar; no exporter activation."""
    parts, packet = tables.prepare(assembly, owner, ordinal, recipe_id)
    return _geometry(assembly, parts, typed=True), packet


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
