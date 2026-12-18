"""Ordinary source-scene vertex roles for dimensionless affine normals."""

from nw06_raster import rotation
from nw06_raster_motion import EULER_MATRIX, curve_hlsl, euler_camera_hlsl
from nw06_raster_shaders import _GROUP_INTERPOLANTS, _HEADER, _matrix, f, v


def _transform(transform, name, *, directions=False):
    functions, body = [], []
    if transform.translation is not None:
        functions.append(curve_hlsl(transform.translation, name + "Position"))
    if transform.rotation is not None:
        functions.append(curve_hlsl(transform.rotation, name + "Angles"))
    for i, stage in enumerate(transform.stages):
        last = i == len(transform.stages) - 1
        matrix = (f"EulerRasterMatrix({name}Angles(phase)*6.283185307179586)"
                  if last and transform.rotation else _matrix(rotation(stage["rotation_turns"])))
        shift = f"{name}Position(phase)" if last and transform.translation else v(stage["translation"])
        body.extend((f"    precise float3x3 matrix{i}={matrix};",
                     f"    worldPosition=mul(worldPosition*{v(stage['scale'])},matrix{i})+{shift};",
                     f"    normal=mul(normal/{v(stage['scale'])},matrix{i});"))
    functions.append(f"void {name}(uint phase,inout float3 worldPosition,inout float3 normal){{\n" + "\n".join(body) + "\n}\n")
    if directions:
        linear = "\n".join(line for line in body if "worldPosition=" not in line)
        functions.append(f"float3 {name}Direction(uint phase,float3 normal){{\n{linear}\n    return normal;\n}}\n")
    return "".join(functions)


def _lighting(scene, material):
    if not any(material["light_mask"] & light["mask"] for light in scene.lights):
        return ""
    lines = []
    for matrix in scene.banks[0].matrices():
        linear = _matrix(tuple(row[:3] for row in matrix[:3]))
        for light in scene.lights:
            if not material["light_mask"] & light["mask"]:
                continue
            lines.append(f"""    {{
        precise float3 repeated=mul({v(tuple(-x for x in light['direction']))},{linear});
        precise float3 L=FiniteUnit(RotorDirection(viewPhase,repeated)*Reflection);
        precise float lambert=max(0.0,dot(normal,L));
        color+={f(light['amplitude'])}*({v(material['ambient'])}*{v(light['ambient'])}
            +lambert*{v(material['diffuse'])}*{v(light['color'])});""")
            if material["specular_mode"] == "camera_local":
                lines.append(f"""        precise float3 H=FiniteUnit(eye+L);
        if(lambert>0.0&&any(H!=0.0)&&any(eye!=0.0)){{
            precise float cosine=saturate(dot(normal,H));
            precise float gain=cosine>0.0?pow(cosine,{f(material['specular_power'])}):0.0;
            highlights+=gain*{f(light['amplitude'])}*{v(material['specular'])}*{v(light['specular'])};
        }}""")
            lines.append("    }")
    return "\n".join(lines)


def vertex(scene, owner_id, pass_id, first_instance):
    owner = scene.owners[owner_id]
    material = owner.materials[pass_id]
    camera, camera_basis = euler_camera_hlsl(scene.camera, scene.duration)
    transforms = _transform(owner.transform, "Owner") + _transform(scene.rotor, "Rotor", directions=True)
    local = "    Owner(viewPhase,world,normal);"
    bank = "    ApplyBank(input.instanceID,world,normal);"
    steps = [local, bank] if owner_id < 2 else [bank, local]
    if owner_id != 4:
        steps.append("    Rotor(viewPhase,world,normal);")
    if material["normal_mode"] == "unit":
        steps.append("    normal=FiniteUnit(normal);")
    near, far = scene.camera["near"], scene.camera["far"]
    # Position texgen is defined in original camera-local units. Direction and
    # inverse-transpose magnitudes already use the source's dimensionless axes.
    coordinates = {"uv0": "float3(input.uv,0.0)", "camera_position": "view*4.0",
                   "camera_normal": "cameraNormal",
                   "camera_reflection": "2.0*dot(viewEye,cameraNormal)*cameraNormal-viewEye"}
    uv = coordinates[material["coordinates"]]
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
