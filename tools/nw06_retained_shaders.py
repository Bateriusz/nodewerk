"""Procedural retained-lit v1 shader roles selected by the editable source.

Integer topology, source SRT recipes and authored material constants are code
inputs. GPU INIT generates positions, normals, pixels, mips and arguments.
Source equations adapt the BSD code attributed in nw06_retained_mesh.py.
"""
import math
from string import Template

import nw06_retained_geometry_recipe as geom_recipe
import nw06_retained_layout as abi
import nw06_retained_mesh as mesh
from nw06_retained_geometry_recipe import topology as _topology
from nw06_raster import rotation
from nw06_raster_shaders import f, v, u, array

HEADER = "// Source-selected retained-lit v1. No uploaded final geometry or image.\n"
V2_HEADER = "// Source-selected retained-lit v2. No uploaded final geometry or image.\n"
THREAD = "[numthreads(64,1,1)]\n"
TIME = "cbuffer RetainedTime:register(b0){uint Tick;};\n"
UNIT = "float3 Unit(float3 p){float q=dot(p,p);return q>1e-20?p*rsqrt(q):float3(0,0,0);}\n"


def matrix(rows):
    return "float3x3("+",".join(f(x) for row in rows for x in row)+")"


def geometry_recipe(prototypes, placements):
    """Historical shader-literal serialization of the shared geometry records."""
    source = geom_recipe.source_geometry(prototypes, placements)
    primitives, faces, corners = geom_recipe.legacy_topology(prototypes, source)
    text = array("float3", "Scale", (v(s[:3]) for s in source.srts))
    text += array("float3x3", "Rotation", (matrix(rotation(s[3:6])) for s in source.srts))
    text += array("float3", "Translation", (v(s[6:]) for s in source.srts))
    text += array("float3", "Extra", (v(e) for e in source.extras or [(0, 0, 0)]))
    text += array("uint4", "Primitive", (u(p) for p in primitives))
    text += array("uint3", "Tessellation", (u(p["tessellation"]) for p in prototypes))
    text += array("uint2", "FaceIndex", (u(p) for p in faces))
    text += array("uint4", "Corner", (u(p) for p in corners))
    text += array("uint4", "Step", (u(p) for p in source.steps or [(3, 0, 0, 0)]))
    text += array("uint3", "Placement", (u(p) for p in source.placements))
    return text + _geometry_source(raw=False)


def _table_access(name, index):
    return f"{name}[{index}]"


def _raw_access(name, index):
    return f"Load{name}({index})"


def _geometry_source(*, raw):
    read = _raw_access if raw else _table_access
    face_index = "uint3 fi=LoadFaceIndex(face)" if raw else "uint2 fi=FaceIndex[spec.y+face]"
    cylinder_face = ("uint k=fi.z+(j>=2u?1u:0u)" if raw else "uint k=face+(j>=2u?1u:0u)")
    return UNIT + _GEOMETRY_OPERATIONS.substitute(
        scale_n=read("Scale", "n"), rotation_n=read("Rotation", "n"), translation_n=read("Translation", "n"),
        primitive=read("Primitive", "prototype"), tessellation=read("Tessellation", "prototype"),
        face_index=face_index, corner=read("Corner", "fi.x+j"), scale_primitive=read("Scale", "spec.w"),
        cylinder_face=cylinder_face, placement=read("Placement", "instance"), step=read("Step", "s"),
        extra_z=read("Extra", "step.z"), extra_w=read("Extra", "step.w"),
    )


_GEOMETRY_OPERATIONS = Template("""
float3 Transform(float3 p,uint n){precise float3 q=p*${scale_n};return mul(q,${rotation_n})+${translation_n};}
struct FaceData{float3 p[4];float3 uv[4];uint mask[4];uint count;};
FaceData PrimitiveFace(uint prototype,uint face){
    FaceData d=(FaceData)0;uint4 spec=${primitive};uint3 tess=${tessellation};
    ${face_index};d.count=fi.y;
    for(uint j=0;j<4u;++j){
        uint4 key=${corner};float3 p=0,uv=0;
        if(spec.x==0u){
            p=float3(key.xyz)/float3(tess)-0.5;
            float3 scale=(spec.z&8u)!=0u?${scale_primitive}:float3(1,1,1);
            uint side=key.w;float bm=(side&1u)!=0u?1.0:-1.0;
            if(side/2u==0u)uv=float3(bm*p.z*scale.z+scale.z*.5,-p.y*scale.y+scale.y*.5,0);
            else if(side/2u==1u)uv=float3(p.x*scale.x+scale.x*.5,-bm*p.z*scale.z+scale.z*.5,0);
            else uv=float3(-bm*p.x*scale.x+scale.x*.5,-p.y*scale.y+scale.y*.5,0);
            if((spec.z&2u)!=0u){if(side==4u)uv.x+=scale.z;else if(side==1u)uv.x+=scale.z+scale.x;else if(side==5u)uv.x+=2*scale.z+scale.x;}
            if((spec.z&4u)!=0u)p.y+=.5;
            d.mask[j]=1u<<side;
        }else if(spec.x==1u){
            p=float3(float(key.x)/float(tess.x)-.5,0,float(key.z)/float(tess.y)-.5);
            uv=float3(key.w==0u?p.x+.5:.5-p.x,.5-p.z,0);d.mask[j]=key.w==0u?1u:2u;
        }else{
            float angle=float(key.x)*6.283185307179586/8.0;
            p=float3(key.z!=0u?0:.5*sin(angle),float(key.y)-.5,key.z!=0u?0:-.5*cos(angle));
            if(key.w==0u){${cylinder_face};uv=float3(float(k)/8.0,1.0-float(key.y),0);d.mask[j]=0u;}
            else{uv=float3(p.x+.5,.5-p.z*(key.w==1u?1.0:-1.0),0);d.mask[j]=1u;}
        }
        d.p[j]=Transform(p,spec.w);d.uv[j]=uv;
    }
    return d;
}
FaceData AuthoredFace(uint instance,uint face){
    uint3 placement=${placement};FaceData d=PrimitiveFace(placement.x,face);
    for(uint s=placement.y;s<placement.y+placement.z;++s){
        uint4 step=${step};
        if(step.x<=1u){for(uint j=0;j<d.count;++j)if(step.y==0u||(d.mask[j]&step.y)!=0u){
            if(step.x==0u)d.p[j]=Transform(d.p[j],step.z);else d.uv[j]=Transform(d.uv[j],step.z);}}
        else if(step.x==2u){for(uint j=0;j<d.count;++j){bool selected=all(abs(d.p[j]-${extra_z})<=${extra_w}*.5);d.mask[j]=(d.mask[j]&~step.y)|(selected?step.y:0u);}}
        // Deletions selected the integer triangle topology before lowering.
        else if(step.x==4u){for(uint j=0;j<d.count/2u;++j){uint k=d.count-1u-j;float3 p=d.p[j],uv=d.uv[j];uint m=d.mask[j];d.p[j]=d.p[k];d.uv[j]=d.uv[k];d.mask[j]=d.mask[k];d.p[k]=p;d.uv[k]=uv;d.mask[k]=m;}}
        else if(step.x==5u){float3 n=cross(d.p[1]-d.p[0],d.p[2]-d.p[0]);float3 a=abs(n);uint axis=a.x>=a.y&&a.x>=a.z?0u:(a.y>=a.z?1u:2u);float sign=n[axis]>0?1.0:-1.0;
            for(uint j=0;j<d.count;++j){float3 q=Transform(d.p[j],step.z);d.uv[j]=axis==0u?float3(sign*q.z,-q.y,0):(axis==1u?float3(q.x,-sign*q.z,0):float3(-sign*q.x,-q.y,0));}}
        else if(step.x==6u){for(uint j=0;j<d.count;++j){float t=saturate((d.p[j].y-${extra_w}.x)/(${extra_w}.y-${extra_w}.x));float3 a=Transform(d.p[j],step.y),b=Transform(d.p[j],step.z);d.p[j]=a+(b-a)*t;}}
    }
    return d;
}
""")


def _recipe_reads(role):
    """Closed scalar/vector instructions for the versioned raw DWORD layout."""
    text = """ByteAddressBuffer Recipe:register(t0);
uint RecipeSection(uint i){return Recipe.Load(32u+8u*i);}
uint RecipeCount(uint i){return Recipe.Load(36u+8u*i);}
float3 RecipeTransform(float3 p,uint a){
    float3 scale=asfloat(Recipe.Load3(a));
    float3x3 rotation=float3x3(asfloat(Recipe.Load3(a+12u)),asfloat(Recipe.Load3(a+24u)),asfloat(Recipe.Load3(a+36u)));
    return mul(p*scale,rotation)+asfloat(Recipe.Load3(a+48u));
}
"""
    for ordinal, (name, kind, width) in enumerate(geom_recipe.SECTIONS[role]):
        if kind is None:
            continue
        if kind == "float3x3":
            rows = ",".join(f"asfloat(Recipe.Load3(a+{12*i}u))" for i in range(3))
            expression = f"float3x3({rows})"
        else:
            load = "Load" if width == 1 else f"Load{width}"
            expression = f"Recipe.{load}(a)"
            if kind.startswith("float"):
                expression = f"asfloat({expression})"
        text += (f"{kind} Load{name}(uint i){{uint a=RecipeSection({ordinal}u)+i*{width*4}u;"
                 f"return {expression};}}\n")
    return text

PRODUCER_OUTPUTS = "RWByteAddressBuffer Vertices:register(u0);\nRWBuffer<uint> Indices:register(u1);\n"


def producer(scene, index=0):
    a = scene.assembly
    t = a["transform"]
    metadata = array("uint2", "TriangleFace", (u((instance, face)) for instance, face, _ in scene.triangles))
    metadata += array("uint3", "TriangleCorners", (u(corners) for _, _, corners in scene.triangles))
    transform = f"mul(d.p[k]*{v(t[:3])},{matrix(rotation(t[3:6]))})+{v(t[6:])}"
    return (HEADER + PRODUCER_OUTPUTS + geometry_recipe(a["prototypes"], a["placements"]) + metadata
            + _producer_shader(f"{3*len(scene.triangles)}u", transform, _table_access))


def recipe_producer(scene, index=0):
    payload = geom_recipe.pack(geom_recipe.PRODUCER, index, abi.TABLE, geom_recipe.producer_tables(scene))
    source = (V2_HEADER + PRODUCER_OUTPUTS + _recipe_reads(geom_recipe.PRODUCER) + _geometry_source(raw=True)
              + _producer_shader("3u*RecipeCount(10u)", "RecipeTransform(d.p[k],RecipeSection(12u))", _raw_access))
    return source, payload


def _producer_shader(limit, transform, read):
    return THREAD + f"""void RetainedProducerCS(uint3 id:SV_DispatchThreadID){{
    uint i=id.x;if(i>={limit})return;
    uint tri=i/3u;uint2 item={read("TriangleFace","tri")};uint3 corners={read("TriangleCorners","tri")};
    FaceData d=AuthoredFace(item.x,item.y);
    for(uint k=0;k<d.count;++k)d.p[k]={transform};
    float3 normal=Unit(cross(d.p[1]-d.p[0],d.p[2]-d.p[0]));uint corner=corners[i%3u];
    Vertices.Store3(i*32u,asuint(d.p[corner]));Vertices.Store3(i*32u+12u,asuint(normal));
    Vertices.Store2(i*32u+24u,asuint(d.uv[corner].xy));Indices[i]=i;
}}
"""


def static_producer(scene):
    """RDL3 arithmetic order also used by its binary32 source admission.

    Keep the historical producer text unchanged for RDL1/RDL2. This only fixes
    rounding boundaries; geometry is still constructed from the authored
    primitive, integer topology and transform recipes on the GPU.
    """
    from nw06_static_retained import CYLINDER8_TRIG
    basis = array("uint2", "Cylinder8Trig",
                  (f"uint2(0x{sine:08x}u,0x{cosine:08x}u)" for sine, cosine in CYLINDER8_TRIG))
    source = basis + producer(scene).replace("RetainedProducerCS", "RetainedStaticCS")
    old_ring = """float angle=float(key.x)*6.283185307179586/8.0;
            p=float3(key.z!=0u?0:.5*sin(angle),float(key.y)-.5,key.z!=0u?0:-.5*cos(angle));"""
    new_ring = """float2 trig=asfloat(Cylinder8Trig[key.x]);
            p=float3(key.z!=0u?0:.5*trig.x,float(key.y)-.5,key.z!=0u?0:-.5*trig.y);"""
    assert old_ring in source
    source = source.replace(old_ring, new_ring)
    old = "float3 Transform(float3 p,uint n){precise float3 q=p*Scale[n];return mul(q,Rotation[n])+Translation[n];}"
    new = """float3 StaticTransform(float3 p,float3 scale,float3x3 rotation,float3 translation){
    precise float3 q=p*scale;
    precise float3 r=q.x*rotation[0]+q.y*rotation[1];r+=q.z*rotation[2];r+=translation;return r;
}
float3 Transform(float3 p,uint n){return StaticTransform(p,Scale[n],Rotation[n],Translation[n]);}"""
    assert old in source
    source = source.replace(old, new).replace("float3 p=0,uv=0;", "precise float3 p=0,uv=0;")
    source = source.replace("bool selected=all(abs(d.p[j]-Extra[step.z])<=Extra[step.w]*.5);",
                            "precise float3 offset=d.p[j]-Extra[step.z];precise float3 halfSize=Extra[step.w]*.5;bool selected=all(abs(offset)<=halfSize);")
    source = source.replace("float t=saturate(", "precise float t=saturate(")
    source = source.replace("d.p[j]=a+(b-a)*t;", "precise float3 bent=a+(b-a)*t;d.p[j]=bent;")
    source = source.replace("float3 n=cross(d.p[1]-d.p[0],d.p[2]-d.p[0]);", "precise float3 n=cross(d.p[1]-d.p[0],d.p[2]-d.p[0]);")
    t = scene.assembly["transform"]
    source = source.replace(f"mul(d.p[k]*{v(t[:3])},{matrix(rotation(t[3:6]))})+{v(t[6:])}",
                            f"StaticTransform(d.p[k],{v(t[:3])},{matrix(rotation(t[3:6]))},{v(t[6:])})")
    source = source.replace("float3 normal=Unit(cross(", "precise float3 normal=Unit(cross(")
    return source.replace("float q=dot(p,p);", "precise float q=(p.x*p.x+p.y*p.y)+p.z*p.z;")


RANDOM = """
uint NextRandom(inout uint seed){uint a=seed*0x343fdu+0x269ec3u;seed=a*0x343fdu+0x269ec3u;return ((seed>>10u)&0xffffu)|((a<<6u)&0xffff0000u);}
uint InitialRandom(){uint seed=146u;uint initial=seed;for(uint i=0;i<3u;++i){NextRandom(seed);seed^=initial;}NextRandom(seed);return seed;}
float RandomUnit(inout uint seed){return float(NextRandom(seed)&0x3fffffffu)/1073741824.0;}
"""


def _noise():
    return (array("uint", "Permutation", (str(x)+"u" for x in mesh.permutation()))
            + array("float3", "Gradients", (v(g) for g in mesh.GRADIENTS)) + _noise_shader(_table_access))


def _noise_shader(read):
    index = read("Permutation", "c.x+x")
    index = read("Permutation", index+"+c.y+y")
    return _NOISE_OPERATIONS.substitute(
        permutation=read("Permutation", index+"+c.z+z"), gradient=read("Gradients", "n"))


_NOISE_OPERATIONS = Template("""
float3 VectorPerlin(float3 p){int3 cell=int3(floor(p));float3 q=p-float3(cell);q=q*q*q*(10+q*(6*q-15));uint3 c=uint3(cell)&255u;float3 value=0;
    for(uint z=0;z<2u;++z)for(uint y=0;y<2u;++y)for(uint x=0;x<2u;++x){uint n=${permutation}&15u;
        float weight=(x!=0u?q.x:1-q.x)*(y!=0u?q.y:1-q.y)*(z!=0u?q.z:1-q.z);value+=weight*${gradient};}return value;}
""")


def receiver(scene):
    if scene.version == 2:
        return receiver_v2(scene)
    recipe=scene.fragments;branches=recipe["branches"]
    placements=[dict(prototype=b["primitive"]["id"],steps=b["steps"]) for b in branches]
    bindex={b["id"]:i for i,b in enumerate(branches)}
    ordered=[(bindex[branch],face.source_face) for branch,face in scene.faces]
    # Input vertex identity follows each side's original lattice/UV aliases.
    # Adjacency is topology only; displaced positions/normals are recomputed.
    topology=[_topology(b["primitive"]) for b in branches];by_vertex={}
    for fid,(branch,face) in enumerate(ordered):
        for key in topology[branch][face][0]:by_vertex.setdefault((branch,key),[]).append(fid)
    offsets=[0];neighbors=[]
    for branch,face in ordered:
        for key in topology[branch][face][0]:
            neighbors.extend(by_vertex[(branch,key)]);offsets.append(len(neighbors))
    body=[]
    for i,b in enumerate(branches):
        noise=b["displacement"]
        code=f"if(branch=={i}u){{\n"
        if noise:
            code+=f"for(uint j=0;j<4u;++j)if(all(abs(d.p[j]-{v(noise['center'])})<={v(noise['size'])}*.5))d.p[j]+=VectorPerlin(d.p[j]*{v(noise['domain'])})*{v(noise['amplitude'])};\n"
        sr=b["uv_srt"]
        uv="d.p[j]" if b["uv_source"]=="position" else "d.uv[j]"
        code+=f"for(uint j=0;j<4u;++j){{d.uv[j]=mul({uv}*{v(sr[:3])},{matrix(rotation(sr[3:6]))})+{v(sr[6:])};d.p[j]+={v(b['translation'])};}}\n}}\n"
        body.append(code)
    m=recipe["motion"]
    return HEADER+"RWByteAddressBuffer Vertices:register(u0);\nRWBuffer<uint> Indices:register(u1);\nRWBuffer<uint> Attributes:register(u2);\n"+geometry_recipe(tuple(b["primitive"] for b in branches),placements)+_noise()+RANDOM+array("uint2","FragmentFace",(u(row) for row in ordered))+array("uint","NormalStart",(str(x)+"u" for x in offsets))+array("uint","NormalFace",(str(x)+"u" for x in neighbors))+"""
FaceData ReceiverFace(uint fid){uint2 item=FragmentFace[fid];uint branch=item.x;FaceData d=AuthoredFace(branch,item.y);
"""+"".join(body)+"return d;}\n"+"""
float3 InputNormal(uint fid,uint corner){float3 n=0;uint first=fid*4u+corner;
    for(uint q=NormalStart[first];q<NormalStart[first+1u];++q){FaceData f=ReceiverFace(NormalFace[q]);n+=Unit(cross(f.p[1]-f.p[0],f.p[2]-f.p[0]));}return Unit(n);}
void StoreVertex(uint i,float3 p,float3 n,float2 uv){Vertices.Store3(i*32u,asuint(p));Vertices.Store3(i*32u+12u,asuint(n));Vertices.Store2(i*32u+24u,asuint(uv));}
"""+THREAD+f"""void RetainedReceiverCS(uint3 id:SV_DispatchThreadID){{
    uint fid=id.x;if(fid>={len(scene.faces)}u)return;FaceData d=ReceiverFace(fid);
    float3 center=(d.p[0]+d.p[1]+d.p[2]+d.p[3])*.25;float3 back[4];
    for(uint j=0;j<4u;++j)back[j]=center+(d.p[j]-center)*{f(1-recipe['flatness'])}-InputNormal(fid,j)*{f(recipe['extrude'])};
    float3 fn0=Unit(cross(d.p[1]-d.p[0],d.p[2]-d.p[0])),fn1=Unit(cross(d.p[2]-d.p[0],d.p[3]-d.p[0]));
    float3 bn0=Unit(cross(back[1]-back[2],back[0]-back[2])),bn1=Unit(cross(back[2]-back[3],back[0]-back[3]));
    uint first=fid*24u;
    for(uint j=0;j<4u;++j){{float3 fn=j==1u?fn0:(j==3u?fn1:Unit(fn0+fn1));float3 bn=j==1u?bn0:(j==3u?bn1:Unit(bn0+bn1));
        StoreVertex(first+j,d.p[j],fn,d.uv[j].xy);StoreVertex(first+4u+j,back[j],bn,d.uv[j].xy);
        uint k=(j+1u)&3u;float3 side=Unit(cross(back[k]-back[j],d.p[k]-back[j]));uint s=first+8u+4u*j;
        StoreVertex(s,d.p[j],side,d.uv[j].xy);StoreVertex(s+1u,d.p[k],side,d.uv[k].xy);
        StoreVertex(s+2u,back[j],side,d.uv[j].xy);StoreVertex(s+3u,back[k],side,d.uv[k].xy);
    }}
    uint ii=fid*36u;uint top[12]={{0u,1u,2u,0u,2u,3u,6u,5u,4u,7u,6u,4u}};
    for(uint j=0;j<12u;++j)Indices[ii+j]=first+top[j];
    uint sideIndices[6]={{2u,3u,1u,2u,1u,0u}};
    for(uint j=0;j<4u;++j)for(uint k=0;k<6u;++k)Indices[ii+12u+6u*j+k]=first+8u+4u*j+sideIndices[k];
    uint random=InitialRandom();for(uint j=0;j<fid*7u+3u;++j)NextRandom(random);
    float3 distance=center-{v(m['center'])};float delay={f(m['delay_constant'])}+{f(m['delay_distance'])}*pow(dot(distance,distance),{f(m['delay_power'])})+{f(m['delay_random'])}*RandomUnit(random);
    float rz=(RandomUnit(random)*2-1)*{f(m['rotation_rate'][2])};float ry=(RandomUnit(random)*2-1)*{f(m['rotation_rate'][1])};float rx=(RandomUnit(random)*2-1)*{f(m['rotation_rate'][0])};
    uint a=fid*8u;Attributes[a]=asuint(center.x);Attributes[a+1u]=asuint(center.y);Attributes[a+2u]=asuint(center.z);Attributes[a+3u]=asuint(delay);
    Attributes[a+4u]=asuint(rx);Attributes[a+5u]=asuint(ry);Attributes[a+6u]=asuint(rz);Attributes[a+7u]=0u;
}}
"""


def _receiver_selector(scene, argument="fragment"):
    """Use owned aggregate ranges, never a source material/node identifier."""
    if len(scene.receivers) == 1:
        return f"uint ReceiverIndex(uint {argument}){{return 0u;}}\n"
    first_count = len(scene.receivers[0].faces)
    return f"uint ReceiverIndex(uint {argument}){{return {argument}<{first_count}u?0u:1u;}}\n"


def receiver_v2(scene):
    """Generate both sources into disjoint ranges of one retained mesh bank.

    Primitive/branch identities and adjacency are private to each receiver.
    The concatenated face ID addresses storage; only the receiver-local face
    ID advances that receiver's source RNG.
    """
    branches=[];placements=[];ordered=[];first_faces=[];face_count=0
    for receiver in scene.receivers:
        first_faces.append(face_count)
        branch_map={}
        for branch in receiver.recipe["branches"]:
            slot=len(branches)
            primitive=dict(branch["primitive"],id=slot+1)
            branches.append(dict(branch,primitive=primitive))
            placements.append(dict(prototype=slot+1,steps=branch["steps"]))
            branch_map[branch["id"]]=slot
        ordered.extend((branch_map[branch],face.source_face) for branch,face in receiver.faces)
        face_count+=len(receiver.faces)
    topology=[_topology(branch["primitive"]) for branch in branches]
    by_vertex={}
    for fid,(branch,face) in enumerate(ordered):
        for key in topology[branch][face][0]:
            by_vertex.setdefault((branch,key),[]).append(fid)
    offsets=[0];neighbors=[]
    for branch,face in ordered:
        for key in topology[branch][face][0]:
            neighbors.extend(by_vertex[(branch,key)]);offsets.append(len(neighbors))
    body=[]
    for i,branch in enumerate(branches):
        noise=branch["displacement"]
        code=f"if(branch=={i}u){{\n"
        if noise:
            code+=f"for(uint j=0;j<4u;++j)if(all(abs(d.p[j]-{v(noise['center'])})<={v(noise['size'])}*.5))d.p[j]+=VectorPerlin(d.p[j]*{v(noise['domain'])})*{v(noise['amplitude'])};\n"
        sr=branch["uv_srt"]
        uv="d.p[j]" if branch["uv_source"]=="position" else "d.uv[j]"
        code+=f"for(uint j=0;j<4u;++j){{d.uv[j]=mul({uv}*{v(sr[:3])},{matrix(rotation(sr[3:6]))})+{v(sr[6:])};"
        if "post_transform" in branch:
            post=branch["post_transform"]
            code+=f"d.p[j]=mul(d.p[j]*{v(post[:3])},{matrix(rotation(post[3:6]))})+{v(post[6:])};"
        else:
            code+=f"d.p[j]+={v(branch['translation'])};"
        body.append(code+"}\n}\n")
    motions=[receiver.recipe["motion"] for receiver in scene.receivers]
    metadata=array("uint2","FragmentFace",(u(row) for row in ordered))
    metadata+=array("uint","NormalStart",(str(x)+"u" for x in offsets))
    metadata+=array("uint","NormalFace",(str(x)+"u" for x in neighbors))
    metadata+=array("uint","ReceiverFirst",(str(x)+"u" for x in first_faces))
    metadata+=array("float2","Shape",(v((1-r.recipe["flatness"],r.recipe["extrude"])) for r in scene.receivers))
    metadata+=array("float3","MotionCenter",(v(m["center"]) for m in motions))
    metadata+=array("float4","Delay",(v((m["delay_constant"],m["delay_distance"],m["delay_power"],m["delay_random"])) for m in motions))
    metadata+=array("float3","RotationRate",(v(m["rotation_rate"]) for m in motions))
    return (V2_HEADER + RECEIVER_OUTPUTS + geometry_recipe(tuple(b["primitive"] for b in branches), placements)
            + _noise() + RANDOM + metadata + _receiver_selector(scene)
            + _receiver_v2_shader(f"{face_count}u", "".join(body), _table_access))


RECEIVER_OUTPUTS = PRODUCER_OUTPUTS + "RWBuffer<uint> Attributes:register(u2);\n"


def recipe_receiver(scene):
    role = geom_recipe.RECEIVER
    payload = geom_recipe.pack(role, 0, abi.TABLE, geom_recipe.receiver_tables(scene))
    selector = ("uint ReceiverIndex(uint fragment){if(RecipeCount(13u)==1u)return 0u;"
                "return fragment<LoadReceiverFirst(1u)?0u:1u;}\n")
    source = (V2_HEADER + RECEIVER_OUTPUTS + _recipe_reads(role) + _geometry_source(raw=True)
              + _noise_shader(_raw_access) + RANDOM + selector
              + _receiver_v2_shader("RecipeCount(10u)", _RAW_BRANCH_OPERATIONS, _raw_access))
    return source, payload


_RAW_BRANCH_OPERATIONS = """    uint a=RecipeSection(18u)+branch*184u;uint flags=Recipe.Load(a);
    if((flags&1u)!=0u){
        float3 center=asfloat(Recipe.Load3(a+4u)),size=asfloat(Recipe.Load3(a+16u));
        float3 domain=asfloat(Recipe.Load3(a+28u)),amplitude=asfloat(Recipe.Load3(a+40u));
        for(uint j=0;j<4u;++j)if(all(abs(d.p[j]-center)<=size*.5))d.p[j]+=VectorPerlin(d.p[j]*domain)*amplitude;
    }
    for(uint j=0;j<4u;++j){
        float3 sourceUv=(flags&2u)!=0u?d.p[j]:d.uv[j];
        d.uv[j]=RecipeTransform(sourceUv,a+52u);
        d.p[j]=RecipeTransform(d.p[j],a+124u);
    }
"""


_RECEIVER_FACE = Template("""
FaceData ReceiverFace(uint fid){uint2 item=${fragment_face};uint branch=item.x;FaceData d=AuthoredFace(branch,item.y);
""")
_RECEIVER_NORMALS = Template("""
float3 InputNormal(uint fid,uint corner){float3 n=0;uint first=fid*4u+corner;
    for(uint q=${normal_first};q<${normal_past};++q){FaceData f=ReceiverFace(${normal_face});n+=Unit(cross(f.p[1]-f.p[0],f.p[2]-f.p[0]));}return Unit(n);}
void StoreVertex(uint i,float3 p,float3 n,float2 uv){Vertices.Store3(i*32u,asuint(p));Vertices.Store3(i*32u+12u,asuint(n));Vertices.Store2(i*32u+24u,asuint(uv));}
""")


def _receiver_v2_shader(limit, branches, read):
    face = _RECEIVER_FACE.substitute(fragment_face=read("FragmentFace", "fid"))
    normals = _RECEIVER_NORMALS.substitute(
        normal_first=read("NormalStart", "first"), normal_past=read("NormalStart", "first+1u"),
        normal_face=read("NormalFace", "q"))
    return face + branches + "return d;}\n" + normals + THREAD + f"""void RetainedReceiverCS(uint3 id:SV_DispatchThreadID){{
    uint fid=id.x;if(fid>={limit})return;uint receiver=ReceiverIndex(fid);FaceData d=ReceiverFace(fid);
    float3 center=(d.p[0]+d.p[1]+d.p[2]+d.p[3])*.25;float3 back[4];
    for(uint j=0;j<4u;++j)back[j]=center+(d.p[j]-center)*{read("Shape", "receiver")}.x-InputNormal(fid,j)*{read("Shape", "receiver")}.y;
    float3 fn0=Unit(cross(d.p[1]-d.p[0],d.p[2]-d.p[0])),fn1=Unit(cross(d.p[2]-d.p[0],d.p[3]-d.p[0]));
    float3 bn0=Unit(cross(back[1]-back[2],back[0]-back[2])),bn1=Unit(cross(back[2]-back[3],back[0]-back[3]));
    uint first=fid*24u;
    for(uint j=0;j<4u;++j){{float3 fn=j==1u?fn0:(j==3u?fn1:Unit(fn0+fn1));float3 bn=j==1u?bn0:(j==3u?bn1:Unit(bn0+bn1));
        StoreVertex(first+j,d.p[j],fn,d.uv[j].xy);StoreVertex(first+4u+j,back[j],bn,d.uv[j].xy);
        uint k=(j+1u)&3u;float3 side=Unit(cross(back[k]-back[j],d.p[k]-back[j]));uint s=first+8u+4u*j;
        StoreVertex(s,d.p[j],side,d.uv[j].xy);StoreVertex(s+1u,d.p[k],side,d.uv[k].xy);
        StoreVertex(s+2u,back[j],side,d.uv[j].xy);StoreVertex(s+3u,back[k],side,d.uv[k].xy);
    }}
    uint ii=fid*36u;uint top[12]={{0u,1u,2u,0u,2u,3u,6u,5u,4u,7u,6u,4u}};
    for(uint j=0;j<12u;++j)Indices[ii+j]=first+top[j];
    uint sideIndices[6]={{2u,3u,1u,2u,1u,0u}};
    for(uint j=0;j<4u;++j)for(uint k=0;k<6u;++k)Indices[ii+12u+6u*j+k]=first+8u+4u*j+sideIndices[k];
    uint local_face=fid-{read("ReceiverFirst", "receiver")};
    uint random=InitialRandom();for(uint j=0;j<local_face*7u+3u;++j)NextRandom(random);
    float3 distance=center-{read("MotionCenter", "receiver")};float4 delay_spec={read("Delay", "receiver")};
    float delay=delay_spec.x+delay_spec.y*pow(dot(distance,distance),delay_spec.z)+delay_spec.w*RandomUnit(random);
    float rz=(RandomUnit(random)*2-1)*{read("RotationRate", "receiver")}.z;float ry=(RandomUnit(random)*2-1)*{read("RotationRate", "receiver")}.y;float rx=(RandomUnit(random)*2-1)*{read("RotationRate", "receiver")}.x;
    uint a=fid*8u;Attributes[a]=asuint(center.x);Attributes[a+1u]=asuint(center.y);Attributes[a+2u]=asuint(center.z);Attributes[a+3u]=asuint(delay);
    Attributes[a+4u]=asuint(rx);Attributes[a+5u]=asuint(ry);Attributes[a+6u]=asuint(rz);Attributes[a+7u]=0u;
}}
"""


EULER = """
float3x3 Euler(float3 turns){float3 a=turns*6.283185307179586;float sx=sin(a.x),sy=sin(a.y),sz=sin(a.z),cx=cos(a.x),cy=cos(a.y),cz=cos(a.z);
    return float3x3(cy*cz,cy*sz,-sy,-cx*sz+sx*sy*cz,cx*cz+sx*sy*sz,sx*cy,sx*sz+cx*sy*cz,-sx*cz+cx*sy*sz,cx*cy);}
"""


def pose(scene):
    if scene.version == 2:
        return pose_v2(scene)
    m=scene.fragments["motion"]
    return HEADER+TIME+"Buffer<uint> Attributes:register(t0);\nRWBuffer<uint> Poses:register(u0);\n"+EULER+THREAD+f"""void RetainedPoseCS(uint3 id:SV_DispatchThreadID){{
    uint i=id.x;if(i>={len(scene.faces)}u)return;uint a=i*8u;
    precise float u=float(min(Tick,{scene.duration}u))/float({scene.duration}u);
    precise float time={f(m['time_scale'])}*({f(m['source_time_scale'])}*u)+{f(m['time_offset'])};
    precise float tau=max(0.0,time-asfloat(Attributes[a+3u]));
    float3 center=asfloat(uint3(Attributes[a],Attributes[a+1u],Attributes[a+2u]));
    float3 rate=asfloat(uint3(Attributes[a+4u],Attributes[a+5u],Attributes[a+6u]));
    precise float3x3 rotation=Euler(rate*tau);precise float3 translation=center+{v(m['gravity'])}*(tau*tau)-mul(center,rotation);
    uint p=i*16u;for(uint r=0;r<3u;++r){{Poses[p+4u*r]=asuint(rotation[r].x);Poses[p+4u*r+1u]=asuint(rotation[r].y);Poses[p+4u*r+2u]=asuint(rotation[r].z);Poses[p+4u*r+3u]=0u;}}
    Poses[p+12u]=asuint(translation.x);Poses[p+13u]=asuint(translation.y);Poses[p+14u]=asuint(translation.z);Poses[p+15u]=asuint(1.0);
}}
"""


def pose_v2(scene):
    motions=[receiver.recipe["motion"] for receiver in scene.receivers]
    controls=array("float3","Clock",(v((m["time_scale"],m["source_time_scale"],m["time_offset"])) for m in motions))
    controls+=array("float3","Gravity",(v(m["gravity"]) for m in motions))
    return V2_HEADER+TIME+"Buffer<uint> Attributes:register(t0);\nRWBuffer<uint> Poses:register(u0);\n"+EULER+controls+_receiver_selector(scene)+THREAD+f"""void RetainedPoseCS(uint3 id:SV_DispatchThreadID){{
    uint i=id.x;if(i>={len(scene.faces)}u)return;uint a=i*8u;uint receiver=ReceiverIndex(i);
    precise float u=float(min(Tick,{scene.duration}u))/float({scene.duration}u);
    precise float time=Clock[receiver].x*(Clock[receiver].y*u)+Clock[receiver].z;
    precise float tau=max(0.0,time-asfloat(Attributes[a+3u]));
    float3 center=asfloat(uint3(Attributes[a],Attributes[a+1u],Attributes[a+2u]));
    float3 rate=asfloat(uint3(Attributes[a+4u],Attributes[a+5u],Attributes[a+6u]));
    precise float3x3 rotation=Euler(rate*tau);precise float3 translation=center+Gravity[receiver]*(tau*tau)-mul(center,rotation);
    uint p=i*16u;for(uint r=0;r<3u;++r){{Poses[p+4u*r]=asuint(rotation[r].x);Poses[p+4u*r+1u]=asuint(rotation[r].y);Poses[p+4u*r+2u]=asuint(rotation[r].z);Poses[p+4u*r+3u]=0u;}}
    Poses[p+12u]=asuint(translation.x);Poses[p+13u]=asuint(translation.y);Poses[p+14u]=asuint(translation.z);Poses[p+15u]=asuint(1.0);
}}
"""


def arguments(row):
    return HEADER+"Buffer<uint> DrawTable:register(t0);\nRWBuffer<uint> Arguments:register(u0);\n[numthreads(1,1,1)]\n"+f"""void RetainedArgsCS(uint3 id:SV_DispatchThreadID){{
    uint row=4u+{row[abi.DRAW_ID]}u*32u;
    Arguments[0]=DrawTable[row+{abi.INDEX_COUNT}u];Arguments[1]=DrawTable[row+{abi.INSTANCE_COUNT}u];
    Arguments[2]=DrawTable[row+{abi.FIRST_INDEX}u];Arguments[3]=0u;Arguments[4]=DrawTable[row+{abi.FIRST_INSTANCE}u];
}}
"""


def attenuation():
    return HEADER+"RWBuffer<uint> Attenuation:register(u0);\n"+THREAD+"""void RetainedAttenuationCS(uint3 id:SV_DispatchThreadID){
    uint i=id.x;if(i>=32768u)return;uint3 pixel=uint3(i&31u,(i>>5u)&31u,i>>10u);
    precise float3 p=(float3(pixel)-16.0)*(2.0/30.0);precise float a=max(1.0-dot(p,p),0.0);
    // Wz3 MakeAttenuationVolume with nearest-even byte quantization.
    Attenuation[i]=(uint)round(a*255.0);
}
"""


PACK = """
uint Pack(uint4 c){return c.x|(c.y<<8u)|(c.z<<16u)|(c.w<<24u);}
void Store15(uint i,uint4 c){ImageWork[2u*i]=c.x|(c.y<<16u);ImageWork[2u*i+1u]=c.z|(c.w<<16u);}
uint4 Load15(uint i){uint a=ImageWork[2u*i],b=ImageWork[2u*i+1u];return uint4(a&65535u,a>>16u,b&65535u,b>>16u);}
"""


def pack(lookup=None):
    correction = ""
    table = ""
    packed = "c"
    if lookup is not None:
        table = array("uint", "CorrectedRgb15", (f"{value}u" for value in lookup))
        correction = "expanded.rgb=uint3(CorrectedRgb15[c.r],CorrectedRgb15[c.g],CorrectedRgb15[c.b]);"
        packed = "expanded>>7u"
    return HEADER+"Texture2D<float4> Color:register(t0);\nRWBuffer<uint> ImageWork:register(u0);\nRWBuffer<uint> Image:register(u1);\n"+table+PACK+THREAD+f"""void RetainedPackCS(uint3 id:SV_DispatchThreadID){{
    uint i=id.x;if(i>=262144u)return;uint4 c=(uint4)floor(saturate(Color.Load(int3(i%512u,i/512u,0)))*255.0+.5);
    uint4 expanded=(c<<7u)|(c>>1u);{correction}Store15(i,expanded);Image[i]=Pack({packed});
}}
"""


def mip(level):
    size=512>>level;prior=abi.MIP_OFFSETS[level-1];offset=abi.MIP_OFFSETS[level]
    return HEADER+"RWBuffer<uint> ImageWork:register(u0);\nRWBuffer<uint> Image:register(u1);\n"+PACK+THREAD+f"""void RetainedMipCS(uint3 id:SV_DispatchThreadID){{
    uint i=id.x;if(i>={size*size}u)return;uint2 p=uint2(i%{size}u,i/{size}u)*2u;uint first={prior}u+p.x+p.y*{2*size}u;
    uint4 c=(Load15(first)+Load15(first+1u)+Load15(first+{2*size}u)+Load15(first+{2*size+1}u)+2u)>>2u;
    Store15({offset}u+i,c);Image[{offset}u+i]=Pack(c>>7u);
}}
"""


VERTEX = "struct RetainedVertex{float3 position:POSITION;float3 normal:NORMAL;float2 uv:TEXCOORD0;uint vertex:SV_VertexID;};\n"
VARYING = "struct RetainedVarying{float4 position:SV_Position;float3 model:TEXCOORD0;float3 normal:TEXCOORD1;float2 uv:TEXCOORD2;float3 world:TEXCOORD3;};\n"


def _camera(scene):
    keys=scene.camera["keys"]
    text=array("float","KeyTime",(f(k["time"]) for k in keys))
    text+=array("float3","KeyPosition",(v(k["position"]) for k in keys))
    text+=array("float4","KeyRotationZoom",(v((*k["rotation_turns"],k["zoom"])) for k in keys))
    text+=f"""
void Camera(float phase,out float3 position,out float3 turns,out float zoom){{
    float time=saturate(phase*{f(scene.camera['time_scale'])});uint k=0u;
    for(uint j=1u;j<{len(keys)-1}u;++j)if(time>=KeyTime[j])k=j;
    uint a=k==0u?k:k-1u,b=min(k+2u,{len(keys)-1}u);float dt=KeyTime[k+1u]-KeyTime[k];float t=saturate((time-KeyTime[k])/dt);
    float h0=2*t*t*t-3*t*t+1,h1=-2*t*t*t+3*t*t,h2=t*t*t-2*t*t+t,h3=t*t*t-t*t;
    float3 p0=KeyPosition[k],p1=KeyPosition[k+1u];float3 pd=p1-p0;
    float3 d0=k==0u?pd:dt*(p1-KeyPosition[a])/(KeyTime[k+1u]-KeyTime[a]);
    float3 d1=k=={len(keys)-2}u?pd:dt*(KeyPosition[b]-p0)/(KeyTime[b]-KeyTime[k]);
    position=h0*p0+h1*p1+h2*d0+h3*d1;
    float4 r0=KeyRotationZoom[k],r1=KeyRotationZoom[k+1u],rd=r1-r0;
    float4 rd0=k==0u?rd:dt*(r1-KeyRotationZoom[a])/(KeyTime[k+1u]-KeyTime[a]);
    float4 rd1=k=={len(keys)-2}u?rd:dt*(KeyRotationZoom[b]-r0)/(KeyTime[b]-KeyTime[k]);
    float4 r=h0*r0+h1*r1+h2*rd0+h3*rd1;turns=r.xyz;zoom=r.w;
}}
"""
    return text


POSE_READ = """
Buffer<uint> Poses:register(t0);
float4 PoseRow(uint base,uint row){uint i=base+4u*row;return asfloat(uint4(Poses[i],Poses[i+1u],Poses[i+2u],Poses[i+3u]));}
float4x4 Pose(uint vertex){uint base=(vertex/24u)*16u;return float4x4(PoseRow(base,0),PoseRow(base,1),PoseRow(base,2),PoseRow(base,3));}
"""


def camera_vertex(scene):
    near,far=scene.camera["near"],scene.camera["far"]
    translations,placement=_placements(scene)
    return HEADER+TIME+VERTEX+VARYING+POSE_READ+UNIT+EULER+_camera(scene)+translations+f"""RetainedVarying RetainedCameraVS(RetainedVertex input){{
    RetainedVarying o=(RetainedVarying)0;float4x4 pose=Pose(input.vertex);
    precise float3 model=mul(float4(input.position,1),pose).xyz;
    precise float3 world=model+{placement};
    float3 eye,turns;float zoom;Camera(float(min(Tick,{scene.duration}u))/float({scene.duration}u),eye,turns,zoom);
    precise float3 view=mul(world-eye,transpose(Euler(turns)));
    o.position=float4(view.x*zoom,view.y*zoom*{f(scene.aspect[0]/scene.aspect[1])},view.z*{f(far/(far-near))}-{f(near*far/(far-near))},view.z);
    o.model=model;o.world=world;o.normal=Unit(mul(float4(input.normal,0),pose).xyz);o.uv=input.uv;return o;
}}
"""


FACES = (((1,0,0),(0,1,0)),((-1,0,0),(0,1,0)),((0,1,0),(0,0,-1)),((0,-1,0),(0,0,1)),((0,0,1),(0,1,0)),((0,0,-1),(0,1,0)))


def _placements(scene):
    if scene.version == 1:
        return "",v(scene.fragments["motion"]["translation"])
    table=array("float3","PlacementTranslation",(v(r.recipe["motion"]["translation"]) for r in scene.receivers))
    return table+_receiver_selector(scene),"PlacementTranslation[ReceiverIndex(input.vertex/24u)]"


def shadow_vertex(scene,light,face):
    origin=scene.lights["rows"][light]["position"];near=scene.lights["shadow_near"];far=scene.lights["rows"][light]["range"]
    forward,up=FACES[face];right=mesh.cross(up,forward)
    translations,placement=_placements(scene)
    return HEADER+TIME+VERTEX+POSE_READ+translations+f"""float4 RetainedShadowVS(RetainedVertex input):SV_Position{{
    float3 world=mul(float4(input.position,1),Pose(input.vertex)).xyz+{placement};
    float3 p=world-{v(origin)};float3 view=float3(dot(p,{v(right)}),dot(p,{v(up)}),dot(p,{v(forward)}));
    return float4(view.xy,view.z*{f(far/(far-near))}-{f(near*far/(far-near))},view.z);
}}
"""


def shadow_pixel():
    return HEADER+"float4 RetainedShadowPS():SV_Target0{return 0;}\n"


def producer_vertex(scene):
    c=scene.producer_camera;near,far=c["near"],c["far"]
    return HEADER+VERTEX+VARYING+f"""RetainedVarying RetainedProducerVS(RetainedVertex input){{
    RetainedVarying o=(RetainedVarying)0;float3 p=input.position;
    float3 view=mul(p-{v(c['position'])},transpose({matrix(rotation(c['rotation_turns']))}));
    o.position=float4(view.xy*{v(c['projection_scale'])},view.z*{f(far/(far-near))}-{f(near*far/(far-near))},view.z);
    o.model=p;o.world=p;o.normal=input.normal;o.uv=input.uv;return o;
}}
"""


ATTEN_SAMPLE = """
float Attenuate(float3 q){float3 p=clamp(q*32.0-.5,0.0,31.0);uint3 lo=uint3(floor(p)),hi=min(lo+1u,31u);float3 t=p-float3(lo);float value=0;
    for(uint z=0;z<2u;++z)for(uint y=0;y<2u;++y)for(uint x=0;x<2u;++x){uint3 c=uint3(x!=0u?hi.x:lo.x,y!=0u?hi.y:lo.y,z!=0u?hi.z:lo.z);
        float w=(x!=0u?t.x:1-t.x)*(y!=0u?t.y:1-t.y)*(z!=0u?t.z:1-t.z);value+=float(Attenuation[c.x+32u*c.y+1024u*c.z])*w/255.0;}return value;}
"""


def producer_pixel(scene,material_index):
    row=scene.palette[material_index];kind=row["kind"]
    body=f"float3 color={v(row['color0'])};float3 alternate={v(row['color1'])};float2 cell=i.uv/{v(row['period'])};\n"
    if kind=="brick":body+="float row=floor(cell.y);float2 q=frac(cell+float2(frac(row*.5),0));float mortar=(q.x<.03125||q.y<.03125)?1.0:0.0;color=lerp(color,alternate,mortar);\n"
    elif kind=="rust":body+="float h=frac(sin(dot(floor(cell),float2(12.9898,78.233)))*43758.5453);color=lerp(color,alternate,step(.62,h));\n"
    elif kind=="garage":body+="color=lerp(color,alternate,frac(cell.y)<.125?1.0:0.0);\n"
    elif kind=="glass":body+=f"float3 view=Unit({v(scene.producer_camera['position'])}-i.world);float r=saturate(.5+.5*reflect(-view,Unit(i.normal)).y);color=lerp(color,alternate,r);\n"
    elif kind=="cutout":body+="float band=frac(i.uv.y*8.0);clip(band-.125);color=lerp(color,alternate,step(.8,band));\n"
    elif kind=="sign":body+="uint strokes[28]={14u,17u,16u,14u,1u,17u,14u,17u,17u,17u,31u,17u,17u,17u,14u,17u,17u,17u,17u,17u,14u,30u,17u,17u,30u,16u,16u,16u};int2 p=int2(floor(frac(i.uv)*float2(24,9)))-int2(0,1);bool ink=false;if(p.x>=0&&p.x<24&&p.y>=0&&p.y<7){uint letter=uint(p.x)/6u,x=uint(p.x)%6u;if(x<5u)ink=(strokes[letter*7u+uint(p.y)]&(1u<<(4u-x)))!=0u;}color=ink?alternate:color;\n"
    elif kind=="darken":body+="float2 q=frac(i.uv);float edge=saturate(min(min(q.x,1-q.x),min(q.y,1-q.y))*8.0);color=clamp(lerp(alternate,color,edge),.45,1.0);\n"
    if row["modulation"]:
        body+=f"float variation=frac(sin(dot(floor(cell),float2(41.153,67.17)))*15731.13);color*=1.0+{f(row['modulation'])}*(2*variation-1);\n"
    if kind!="darken":
        light=scene.producer_camera["default_light"]
        body+=f"float3 toLight={v(light['position'])}-i.world;float lambert=max(0.0,dot(Unit(i.normal),Unit(toLight)));float att=Attenuate(.5+(i.world-{v(light['position'])})/{f(2*light['range'])});\n"
        body+=f"color*=saturate({v(scene.producer_camera['ambient'])}+lambert*att*{f(light['gain'])}*{v(light['rgb'])});\n"
    return HEADER+VARYING+UNIT+"Buffer<uint> Attenuation:register(t0);\n"+ATTEN_SAMPLE+"float4 RetainedProducerPS(RetainedVarying i):SV_Target0{\n"+body+"return float4(saturate(color),1);}\n"


def ambient_pixel(scene,receiver=0):
    ambient=scene.receivers[receiver].ambient if scene.version in (2,3) else scene.lights["ambient"]
    return HEADER+VARYING+f"float4 RetainedAmbientPS(RetainedVarying i):SV_Target0{{return float4({v(ambient)},1);}}\n"


def light_pixel(scene,index,receiver=0):
    row=scene.lights["rows"][index];origin=row["position"];near=scene.lights["shadow_near"];far=row["range"]
    if row["kind"]=="point":
        if scene.version == 3:
            c4=origin
        else:
            recipe=scene.receivers[receiver].recipe if scene.version==2 else scene.fragments
            c4=mesh.sub(origin,recipe["motion"]["translation"])
        illumination=f"Unit({v(origin)}-i.world)"
    else:
        c4=rotation(row["rotation_turns"])[2]
        illumination=v(mesh.unit(c4))
    body="""
float ShadowLoad(uint face,int2 pixel){
    if(face==0u)return Shadow0.Load(int3(pixel,0));if(face==1u)return Shadow1.Load(int3(pixel,0));
    if(face==2u)return Shadow2.Load(int3(pixel,0));if(face==3u)return Shadow3.Load(int3(pixel,0));
    if(face==4u)return Shadow4.Load(int3(pixel,0));return Shadow5.Load(int3(pixel,0));}
"""
    body+=array("float3","Forward",(v(row[0]) for row in FACES))+array("float3","Up",(v(row[1]) for row in FACES))
    body+=f"""float Visible(float3 world){{
    float3 p=world-{v(origin)},a=abs(p);uint axis=a.x>=a.y&&a.x>=a.z?0u:(a.y>=a.z?1u:2u);uint face=2u*axis+(p[axis]<0?1u:0u);
    float3 forward=Forward[face],up=Up[face],right=cross(up,forward);float z=dot(p,forward);
    if(z<{f(near)}||z>{f(far)})return 1.0;
    float2 uv=float2(dot(p,right),-dot(p,up))/z*.5+.5;
    if(any(uv<0)||any(uv>1))return 1.0;
    float depth={f(far/(far-near))}-{f(near*far/(far-near))}/z;
    int2 pixel=clamp(int2(floor(uv*512.0)),0,511);return depth<=ShadowLoad(face,pixel)+{f(scene.lights['shadow_bias'])}?1.0:0.0;
}}
"""
    shadow_bindings="".join(f"Texture2D<float> Shadow{i}:register(t{2+i});\n" for i in range(6))
    visibility="Visible(i.world)"
    if row.get("shadow", True) is False:
        # Source6 keeps the existing owned shadow resources/draws. Only this
        # light's pixel specialization omits their reads and uses visibility1.
        body=""
        shadow_bindings=""
        visibility="1.0"
    body+=f"""float4 RetainedLightPS(RetainedVarying i):SV_Target0{{
    float lambert=max(0.0,dot(Unit(i.normal),{illumination}));
    float att=Attenuate(.5+(i.model-{v(c4)})/{f(2*row['range'])});
    return float4(saturate({v(row['rgb'])}*{f(row['gain'])}*lambert*att*{visibility}),0);
}}
"""
    return HEADER+VARYING+UNIT+"Buffer<uint> Attenuation:register(t1);\n"+shadow_bindings+ATTEN_SAMPLE+body


def post_pixel():
    return HEADER+VARYING+"Buffer<uint> Image:register(t1);\n"+array("uint","MipOffset",(str(x)+"u" for x in abi.MIP_OFFSETS))+"""
float4 Decode(uint p){return float4(uint4(p,p>>8u,p>>16u,p>>24u)&255u)/255.0;}
float4 SampleLevel(float2 uv,uint level){uint size=512u>>level;float2 p=frac(uv)*float(size)-.5;int2 lo=int2(floor(p));float2 t=p-float2(lo);uint mask=size-1u;uint offset=MipOffset[level];
    float4 a=Decode(Image[offset+(uint(lo.x)&mask)+(uint(lo.y)&mask)*size]);float4 b=Decode(Image[offset+(uint(lo.x+1)&mask)+(uint(lo.y)&mask)*size]);
    float4 c=Decode(Image[offset+(uint(lo.x)&mask)+(uint(lo.y+1)&mask)*size]);float4 d=Decode(Image[offset+(uint(lo.x+1)&mask)+(uint(lo.y+1)&mask)*size]);return lerp(lerp(a,b,t.x),lerp(c,d,t.x),t.y);}
float4 RetainedPostPS(RetainedVarying i):SV_Target0{float2 x=ddx(i.uv)*512.0,y=ddy(i.uv)*512.0;float rho=max(dot(x,x),dot(y,y));float lod=clamp(.5*log2(max(rho,1e-20)),0.0,9.0);uint level=uint(floor(lod));return lerp(SampleLevel(i.uv,level),SampleLevel(i.uv,min(level+1u,9u)),frac(lod));}
"""


def output(scene):
    w,h=scene.width,scene.height
    if scene.output_view=="retained_level0":
        code="uint packed=Image[id.x+512u*id.y];float4 color=float4(uint4(packed,packed>>8u,packed>>16u,packed>>24u)&255u)/255.0;"
    else:
        grade=scene.grade
        code=f"float3 c=Color.Load(int3(id.xy,0)).rgb;float g=saturate((c.x+c.y+c.z)/3.0);float3 graded={f(grade['gain'])}*saturate(c*(g*{v(grade['c0'])}+(1.0-g)*{v(grade['c1'])}));float3 stored=floor(saturate(graded)*255.0+.5)/255.0;float4 color=float4(stored,1);"
    # PresentedOutput is the shared compute.nw03 raw UAV used by ordinary
    # scenes and linked films. Private retained images are typed R32_UINT;
    # that does not change the presented output's byte-address view.
    return HEADER+TIME+"Texture2D<float4> Color:register(t0);\nBuffer<uint> Image:register(t1);\nRWByteAddressBuffer Output:register(u0);\n[numthreads(8,8,1)]\n"+f"""void RetainedOutputCS(uint3 id:SV_DispatchThreadID){{
    if(id.x>={w}u||id.y>={h}u)return;{code}
    Output.Store4(16u*(id.x+{w}u*id.y),asuint(color));
}}
"""


def static_camera_vertex(scene):
    """The assembly initializer has already authored world positions/UV0."""
    near, far = scene.camera["near"], scene.camera["far"]
    return HEADER+TIME+VERTEX+VARYING+UNIT+EULER+_camera(scene)+f"""RetainedVarying RetainedCameraVS(RetainedVertex input){{
    RetainedVarying o=(RetainedVarying)0;precise float3 world=input.position;
    float3 eye,turns;float zoom;Camera(float(min(Tick,{scene.duration}u))/float({scene.duration}u),eye,turns,zoom);
    precise float3 view=mul(world-eye,transpose(Euler(turns)));
    o.position=float4(view.x*zoom,view.y*zoom*{f(scene.aspect[0]/scene.aspect[1])},view.z*{f(far/(far-near))}-{f(near*far/(far-near))},view.z);
    o.model=world;o.world=world;o.normal=Unit(input.normal);o.uv=input.uv;return o;
}}
"""


def static_shadow_vertex(scene, light, face):
    origin = scene.lights["rows"][light]["position"]
    near, far = scene.lights["shadow_near"], scene.lights["rows"][light]["range"]
    forward, up = FACES[face]; right = mesh.cross(up, forward)
    return HEADER+TIME+VERTEX+f"""float4 RetainedShadowVS(RetainedVertex input):SV_Position{{
    float3 p=input.position-{v(origin)};float3 view=float3(dot(p,{v(right)}),dot(p,{v(up)}),dot(p,{v(forward)}));
    return float4(view.xy,view.z*{f(far/(far-near))}-{f(near*far/(far-near))},view.z);
}}
"""


def static_post_pixel(width, height):
    levels = abi.static_mip_layout(width, height)
    return HEADER+VARYING+"Buffer<uint> Image:register(t1);\n"+array(
        "uint", "MipOffset", (str(offset)+"u" for offset, _, _ in levels))+f"""
float4 Decode(uint p){{return float4(uint4(p,p>>8u,p>>16u,p>>24u)&255u)/255.0;}}
bool SamplerFinite(float value){{return (asuint(value)&0x7f800000u)!=0x7f800000u;}}
bool SamplerFinite2(float2 value){{return all((asuint(value)&0x7f800000u)!=0x7f800000u);}}
float4 SampleLevel(float2 uv,uint level){{
    uint2 size=uint2({width}u,{height}u)>>level;precise float2 p=frac(uv)*float2(size)-.5;
    int2 lo=int2(floor(p));precise float2 t=p-float2(lo);uint2 mask=size-1u;uint offset=MipOffset[level];
    float4 a=Decode(Image[offset+(uint(lo.x)&mask.x)+(uint(lo.y)&mask.y)*size.x]);
    float4 b=Decode(Image[offset+(uint(lo.x+1)&mask.x)+(uint(lo.y)&mask.y)*size.x]);
    float4 c=Decode(Image[offset+(uint(lo.x)&mask.x)+(uint(lo.y+1)&mask.y)*size.x]);
    float4 d=Decode(Image[offset+(uint(lo.x+1)&mask.x)+(uint(lo.y+1)&mask.y)*size.x]);
    return lerp(lerp(a,b,t.x),lerp(c,d,t.x),t.y);
}}
float4 SamplerFallback(float2 uv){{
    float2 safe=float2(SamplerFinite(uv.x)?uv.x:0.0,SamplerFinite(uv.y)?uv.y:0.0);
    return SampleLevel(safe,{len(levels)-1}u);
}}
float4 SampleStaticImage(float2 baseUV,float2 dx,float2 dy){{
    if(!SamplerFinite2(baseUV)||!SamplerFinite2(dx)||!SamplerFinite2(dy))return SamplerFallback(baseUV);
    precise float2 x=dx*float2({width},{height}),y=dy*float2({width},{height});
    if(!SamplerFinite2(x)||!SamplerFinite2(y))return SamplerFallback(baseUV);
    precise float xx=dot(x,x),yy=dot(y,y),determinant=x.x*y.y-x.y*y.x;
    if(!SamplerFinite(xx)||!SamplerFinite(yy)||!SamplerFinite(determinant))return SamplerFallback(baseUV);
    bool xMajor=xx>=yy;precise float a=sqrt(max(xx,yy));
    precise float b=a>0.0?abs(determinant)/a:0.0;
    if(!SamplerFinite(a)||!SamplerFinite(b))return SamplerFallback(baseUV);
    precise float2 major=xMajor?dx:dy;precise float rho=max(1.0,max(b,a/4.0));
    precise float ratio=a/rho,lod=clamp(log2(rho),0.0,{f(len(levels)-1)});
    if(!SamplerFinite(rho)||!SamplerFinite(ratio)||!SamplerFinite(lod))return SamplerFallback(baseUV);
    uint taps=(uint)clamp(ceil(ratio),1.0,4.0);
    uint level=(uint)floor(lod);float4 result=0;
    [loop]for(uint j=0u;j<taps;++j){{
        precise float2 uv=baseUV+major*((float(j)+.5)/float(taps)-.5);
        if(!SamplerFinite2(uv))return SamplerFallback(baseUV);
        result+=lerp(SampleLevel(uv,level),SampleLevel(uv,min(level+1u,{len(levels)-1}u)),frac(lod));
    }}
    return result/float(taps);
}}
float4 RetainedPostPS(RetainedVarying i):SV_Target0{{
    precise float2 dx=ddx_fine(i.uv),dy=ddy_fine(i.uv);
    return SampleStaticImage(i.uv,dx,dy);
}}
"""


def sampled_producer(scene):
    """The new INIT consumer shares the reviewed staged geometry arithmetic."""
    return static_producer(scene).replace("RetainedStaticCS", "RetainedProducerCS")


def sampled_producer_pixel(width, height):
    """RDL4's finite clamp adaptation; repaired RDL3 wrap bytes stay frozen."""
    source = static_post_pixel(width, height)
    source = source.replace("precise float2 p=frac(uv)*float2(size)-.5;",
                            "precise float2 p=saturate(uv)*float2(size)-.5;")
    source = source.replace("uint2 mask=size-1u;", "int2 hi=int2(size)-1;")
    for axis in ("x", "y"):
        for offset in ("", "+1"):
            source = source.replace(f"(uint(lo.{axis}{offset})&mask.{axis})",
                                    f"uint(clamp(lo.{axis}{offset},0,hi.{axis}))")
    return source.replace("RetainedPostPS", "RetainedSampledProducerPS")
