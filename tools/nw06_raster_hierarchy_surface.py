"""Ordered hierarchy vertex roles with dimensionless normals and world lamps."""

from nw06_raster import rotation
from nw06_raster_motion import EULER_MATRIX, euler_camera_hlsl
from nw06_raster_shaders import _GROUP_INTERPOLANTS, _HEADER, _matrix, f, v
from nw06_raster_source_surface import _transform


def _lighting(scene, material):
    lines = []
    for kind, light in scene.lights:
        if not material["light_mask"] & light["mask"]:
            continue
        if kind == "point":
            toward = f"({v(light['position'])}*Reflection*0.25)-world"
            active = f"distance2>={f((2**-8/4)**2)}&&distance2<={f((light['range']/4)**2)}"
            diffuse = light["diffuse"]
        else:
            toward = f"{v(tuple(-x for x in light['direction']))}*Reflection"
            active = "true"
            diffuse = light["color"]
        lines.append(f"""    {{
        precise float3 toward={toward};
        precise float distance2=dot(toward,toward);
        if({active}){{
            precise float3 L=FiniteUnit(toward);
            precise float lambert=max(0.0,dot(normal,L));
            color+={f(light['amplitude'])}*({v(material['ambient'])}*{v(light['ambient'])}
                +lambert*{v(material['diffuse'])}*{v(diffuse)});""")
        if material["specular_mode"] == "camera_local":
            lines.append(f"""            precise float3 H=FiniteUnit(eye+L);
            if(lambert>0.0&&any(H!=0.0)&&any(eye!=0.0)){{
                precise float cosine=saturate(dot(normal,H));
                precise float gain=cosine>0.0?pow(cosine,{f(material['specular_power'])}):0.0;
                highlights+=gain*{f(light['amplitude'])}*{v(material['specular'])}*{v(light['specular'])};
            }}""")
        lines.append("        }\n    }")
    return "\n".join(lines)


def vertex(scene, group_id, pass_id, first_instance):
    group = scene.groups[group_id]
    material = scene.materials[group.prototype][pass_id]
    camera, camera_basis = euler_camera_hlsl(scene.camera, scene.duration)
    path = tuple(scene.path(group.scene))
    transforms = "".join(_transform(node.transform, f"Local{i}") for i, node in enumerate(path))
    steps = ["    Local0(viewPhase,world,normal);", "    ApplyBank(input.instanceID,world,normal);"]
    steps.extend(f"    Local{i}(viewPhase,world,normal);" for i in range(1, len(path)))
    if material["normal_mode"] == "unit":
        steps.append("    normal=FiniteUnit(normal);")
    near, far = scene.camera["near"], scene.camera["far"]
    uv = {"uv0": "float3(input.uv,0.0)", "camera_position": "view*4.0",
          "camera_normal": "cameraNormal", "camera_reflection": "2.0*dot(viewEye,cameraNormal)*cameraNormal-viewEye"}[material["coordinates"]]
    return _HEADER + _GROUP_INTERPOLANTS + EULER_MATRIX + camera + transforms + f"""
cbuffer RasterTime:register(b0){{uint Tick;}};
Buffer<uint> Instance:register(t2);
static const float3 Reflection=float3(-1,1,1);
struct RasterVertex{{float3 position:POSITION;float3 normal:NORMAL;float2 uv:TEXCOORD0;uint instanceID:SV_InstanceID;}};
float4 InstanceRow(uint offset){{return asfloat(uint4(Instance[offset],Instance[offset+1u],Instance[offset+2u],Instance[offset+3u]));}}
float3 FiniteUnit(float3 value){{
    precise float squared=dot(value,value);
    return all(isfinite(value))&&isfinite(squared)&&squared>=1.4551915228366852e-11?value*rsqrt(squared):0.0;
}}
void ApplyBank(uint instanceID,inout float3 world,inout float3 normal){{
    uint offset=(instanceID+{first_instance}u)*20u;
    precise float3x3 bank=float3x3(InstanceRow(offset).xyz,InstanceRow(offset+4u).xyz,InstanceRow(offset+8u).xyz);
    precise float3x3 cofactors=float3x3(cross(bank[1],bank[2]),cross(bank[2],bank[0]),cross(bank[0],bank[1]));
    precise float determinant=dot(bank[0],cofactors[0]);
    world=mul(world,bank)+InstanceRow(offset+12u).xyz;
    normal=mul(normal,cofactors)/determinant;
}}
RasterGroupVarying RasterVS(RasterVertex input){{
    {camera_basis}
    precise float3 world=input.position,normal=input.normal;
{chr(10).join(steps)}
    world*=Reflection*0.25;
    normal*=Reflection;
    precise float3 view=mul(world-eyePosition,viewRotation);
    precise float3 cameraNormal=mul(normal,viewRotation);
    precise float3 viewEye=FiniteUnit(-view);
    precise float3 eye=FiniteUnit(eyePosition-world);
    precise float3 color={v(material['emissive'])},highlights=0.0;
{_lighting(scene, material)}
    RasterGroupVarying outv;
    outv.position=float4(view.xy*{v(scene.camera['projection_scale'])},view.z*{f(far/(far-near))}-{f(near*far/(far-near))},view.z);
    outv.uv=(mul(({uv})*{v(material['uv_scale'])},{_matrix(rotation(material['uv_rotation']))})+{v(material['uv_translation'])}).xy;
    outv.diffuse=saturate(color);
    outv.specular=saturate(highlights);
    return outv;
}}
"""
