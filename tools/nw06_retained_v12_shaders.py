"""RDL12 frame poses, material phases and source-window projection."""
from types import SimpleNamespace

import nw06_retained_composition_shaders as common
import nw06_retained_composition_v12_layout as layout
import nw06_retained_procedural as procedural
import nw06_retained_procedural_shaders as geom
import nw06_retained_shaders as stock
from nw06_retained_shaders import f, v

POSE = """
ByteAddressBuffer Poses:register(t9);
ByteAddressBuffer Attributes:register(t10);
Affine32 ReadMatrix(uint offset,bool frame){
    Affine32 result;
    if(frame){
        result.rows=float3x3(asfloat(Poses.Load3(offset)),asfloat(Poses.Load3(offset+16u)),asfloat(Poses.Load3(offset+32u)));
        result.move=asfloat(Poses.Load3(offset+48u));
    }else{
        result.rows=float3x3(asfloat(Attributes.Load3(offset)),asfloat(Attributes.Load3(offset+16u)),asfloat(Attributes.Load3(offset+32u)));
        result.move=asfloat(Attributes.Load3(offset+48u));
    }
    return result;
}
precise float3 TransformNormal(float3 normal,float3x3 rows){
    float3x3 cofactors=float3x3(Cross32(rows[1],rows[2]),Cross32(rows[2],rows[0]),Cross32(rows[0],rows[1]));
    return Norm32(Linear(normal,cofactors));
}
"""


def _models(scene,batch):
    index=scene.batches[batch].geometry
    assembly=scene.assembly[index]
    tail=()
    if isinstance(assembly,procedural.Assembly):
        tail=next((part.steps[i+1:] for part in assembly.parts for i,step in enumerate(part.steps)
                   if step.op=="repeat_normal_offset"),())
    outer=''.join(f"""{{Affine32 a={geom.srt(step.values)};
        world=Point32(world,a);normal=TransformNormal(normal,a.rows);}}""" for step in tail)
    return geom.AFFINE+POSE+common.TABLE+f"""
void ApplyPlacement(uint instance,float3 position,float3 seedNormal,out precise float3 world,out precise float3 normal){{
    uint batch=DrawTable[21u]+8u*{batch}u;
    uint row=DrawTable[22u]+2u*(DrawTable[batch+3u]+instance);
    uint kind=DrawTable[row],ordinal=DrawTable[row+1u];
    world=position;normal=seedNormal;
    if(kind==1u){{
        Affine32 p=ReadMatrix(64u*ordinal,true);
        world=Point32(position,p);normal=TransformNormal(seedNormal,p.rows);
    }}else if(kind==2u){{
        uint at=80u*ordinal;
        Affine32 p=ReadMatrix(at,false);
        float distance=asfloat(Attributes.Load(at+64u));
        world=Point32(Q3(position+Q3(seedNormal*distance)),p);
        normal=TransformNormal(seedNormal,p.rows);
        {outer}
    }}
}}
"""


def camera_vertex(scene,batch):
    near,zoom,center=scene.projection
    width,height=scene.viewport[2:]
    return stock.HEADER+stock.VERTEX+stock.VARYING+_models(scene,batch)+f"""
RetainedVarying RetainedV12CameraVS(RetainedVertex input,uint instance:SV_InstanceID){{
    RetainedVarying o=(RetainedVarying)0;precise float3 world,normal;
    ApplyPlacement(instance,input.position,input.normal,world,normal);
    Affine32 camera=ReadMatrix(0u,true);
    precise float3 relative=Q3(world-camera.move);
    precise float3 view=float3(Dot32(relative,camera.rows[0]),Dot32(relative,camera.rows[1]),Dot32(relative,camera.rows[2]));
    precise float2 scaled=view.xy*{v(zoom)},centered=view.z*{v(center)};
    precise float2 shifted=scaled+centered;
    precise float2 sourceClip=shifted+{v((-1/width,1/height))};
    precise float2 pixelCenter=float2(view.z/float({width}u),-view.z/float({height}u));
    precise float2 adjusted=sourceClip+pixelCenter;
    o.position=float4(adjusted,view.z-{f(near)},view.z);
    o.model=world;o.world=world;o.normal=normal;o.uv=input.uv;return o;
}}
"""


def shadow_vertex(scene,batch,light,face):
    row=scene.lights["rows"][light]
    near,far=scene.lights["shadow_near"],row["range"]
    forward,up=stock.FACES[face]
    right=stock.mesh.cross(up,forward)
    return stock.HEADER+stock.VERTEX+_models(scene,batch)+f"""
float4 RetainedV12ShadowVS(RetainedVertex input,uint instance:SV_InstanceID):SV_Position{{
    precise float3 world,normal;
    ApplyPlacement(instance,input.position,input.normal,world,normal);
    precise float3 p=world-{v(row['position'])};
    precise float3 view=float3(Dot32(p,{v(right)}),Dot32(p,{v(up)}),Dot32(p,{v(forward)}));
    return float4(view.xy,view.z*{f(far/(far-near))}-{f(near*far/(far-near))},view.z);
}}
"""


def base_pixel(batch):
    source=common.base_pixel(batch,layout.VERSION)
    return common._once(source,'DrawTable[row+7u])),1);','DrawTable[row+7u])),0);','ordinary zero light alpha')


def light_pixel(scene,batch,light):
    source=stock.light_pixel(SimpleNamespace(version=3,lights=scene.lights),light)
    source=common._once(source,'RetainedLightPS(','RetainedV12LightPS(','ordinary light entry')
    row=scene.lights["rows"][light]
    if not scene.materials[scene.batches[batch].material].specular[0]:
        return source
    color=f"saturate({v(row['rgb'])}*{f(row['gain'])}*lambert*att*"
    marker="    return float4("+color+("Visible(i.world)" if row["shadow"] else "1.0")+"),0);"
    modifier=common._material_row(batch)+f"""
    precise float power=asfloat(DrawTable[row+11u]),gain=asfloat(DrawTable[row+12u]);
    precise float z=(1.0/7.336032)+(power-8.0)*0.01565302,w=(1.0/7.336032)-z;
    float3 eye=asfloat(Poses.Load3(48u));
    float3 halfVector=Unit(Unit(eye-i.world)+Unit({v(row['position'])}-i.world));
    precise float lobe=saturate(4.0*(saturate(dot(Unit(i.normal),halfVector))*z+w));
    lobe=2.0*lobe*lobe;lobe=2.0*lobe*lobe;lobe=saturate(2.0*lobe*lobe);
    precise float visible={'Visible(i.world)' if row['shadow'] else '1.0'};
    precise float alpha=saturate(((lobe*att)*gain)*({f(row['gain'])}*visible));
    return float4({color}visible),alpha);"""
    return common.TABLE+"ByteAddressBuffer Poses:register(t9);\n"+common._once(source,marker,modifier,'tri light-alpha write')


def sampled_pixel(width,height,batch,additive):
    source=common.post_pixel(width,height,batch,layout.VERSION)
    if additive:
        source=common._once(source,"RetainedV12PostPS(","RetainedV12AdditivePS(","ONE/ONE entry")
    return common._once(source,"return float4(color,1);","return float4(color,0);","sampled phase preserves light alpha")
