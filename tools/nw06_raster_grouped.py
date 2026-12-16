"""The primary section group in the closed two-group raster consumer."""

from dataclasses import dataclass
from fractions import Fraction
import math

import nw06_indexed_cage as indexed
import nw06_raster_affine as affine
import nw06_section_surface as section


@dataclass(frozen=True)
class Primary:
    surface: section.Surface | indexed.BakedCage
    clock: dict | None
    stages: tuple
    motion: affine.Affine | None
    textures: tuple
    passes: tuple

    @property
    def cage(self):
        return self.surface if isinstance(self.surface, indexed.BakedCage) else None


def _indexed_bounds(cage, stages, camera, passes):
    from nw06_raster_motion import camera_radius
    from nw06_raster_projection import FIELD

    q = indexed.Q
    # Outward allowance for the existing binary32 shader matrices and arithmetic.
    matrix = q + q // 65536

    def scale_upper(radius, scale):
        return (radius * scale + q - 1) // q

    def norm(values):
        return indexed.length_upper(tuple(math.ceil(abs(Fraction(v)) * q) for v in values))

    radius = cage.radius
    for stage in stages:
        scale = tuple(map(Fraction, stage["scale"]))
        if "x_scale_track" in stage:
            _, _, start, end = stage["x_scale_track"]
            scale += (scale[0] + Fraction(start), scale[0] + Fraction(end))
        translation = tuple(map(Fraction, stage["translation"]))
        extent = norm(translation)
        for track in stage.get("tracks", ()):
            if track.channel == "transform.position":
                extent = max(extent, *(norm(t + Fraction(x, affine.Q) for t, x in zip(translation, endpoint, strict=True))
                                       for endpoint in (track.start, track.end)))
        radius = scale_upper(scale_upper(radius, math.ceil(max(map(abs, scale)) * q)), matrix) + extent
        indexed.require(radius <= 128*q, "transformed geometry exceeds the bounded raster domain")
    eye = math.ceil(camera_radius(camera) * q) if "look_at" in camera else norm(camera["position"])
    view = scale_upper(radius + eye, matrix)
    indexed.require(view <= 128*q, "view position exceeds the bounded raster domain")
    coordinate_radius = {"uv0": cage.uv_radius, "camera_position": view, "camera_normal": 2*q,
                         "camera_reflection": 4*q}
    for material in passes:
        radius = coordinate_radius[material["coordinates"]]
        shift = material["uv_translation"]
        extent = norm(shift)
        if FIELD in material:
            track = material[FIELD]
            extent = max(extent, *(norm((Fraction(value, affine.Q), *shift[1:]))
                                   for value in (track.start_q16, track.end_q16)))
        radius = scale_upper(radius, math.ceil(max(abs(Fraction(x)) for x in material["uv_scale"]) * q))
        indexed.require(scale_upper(radius, matrix) + extent <= 1024*q, "projected UV exceeds 1024")


def read_primary(render, source, values, duration, box, camera):
    from nw06_raster import _material_chain, fail, strict_json, transforms
    from nw06_raster_contract import INDEXED_VERSIONS

    mesh = source(render, "mesh", "nw.residency.generate_mesh", "1.0.0")
    is_cage = render.version in INDEXED_VERSIONS
    selected = source(mesh, "mesh", indexed.OPERATOR if is_cage else section.OPERATOR,
                      None if is_cage else "1.0.0")
    recipe = values[selected.node_id]["recipe"]
    if is_cage:
        version = {"1.0.0": 1, "2.0.0": 2}.get(selected.version)
        if version is None:
            fail(selected.node_id, "unsupported indexed cage authoring version")
        surface = indexed.bake(recipe, version=version)
    else:
        surface = section.read_text(recipe, len(box.positions), len(box.faces) * 6)
    instances = source(render, "scene", "nw.residency.generate_instances", "1.0.0")
    scene = source(instances, "scene", "nw.scene.affine")
    raw = strict_json(values[scene.node_id]["transforms"], scene.node_id)
    clock = motion = None
    if scene.version == "3.0.0":
        motion = affine.read(raw, duration, scene.node_id)
        stages = motion.stages
    elif scene.version == "1.0.0":
        clock, stages = transforms(raw, duration, scene.node_id)
    else:
        fail(scene.node_id, "section group requires affine v1 or v3")
    textures, passes = _material_chain(render, "material", source, values, duration, True)
    if is_cage:
        _indexed_bounds(surface, stages, camera, passes)
        return Primary(surface, clock, stages, motion, tuple(textures), tuple(passes))
    radius = max(math.hypot(*p) for part in surface.parts for p in section.evaluate(surface, part)[0])
    for stage in stages:
        scales = stage["scale"]
        if "x_scale_track" in stage:
            _, _, start, end = stage["x_scale_track"]
            scales += (scales[0] + start, scales[0] + end)
        translation = stage["translation"]
        extent = math.hypot(*translation)
        for track in stage.get("tracks", ()):
            if track.channel == "transform.position":
                extent = max(extent, *(math.hypot(*(t + x / affine.Q for t, x in zip(translation, endpoint, strict=True)))
                                       for endpoint in (track.start, track.end)))
        radius = radius * max(map(abs, scales)) + extent
        if radius > 128:
            fail(selected.node_id, "section transform extent exceeds the finite raster domain")
    if radius + math.hypot(*camera["position"]) > 128:
        fail(selected.node_id, "section view extent exceeds the finite raster domain")
    return Primary(surface, clock, stages, motion, tuple(textures), tuple(passes))


def instance_shader(group, first_row):
    instance_slot, args_slot = 9 + group, 17 + group
    base = 4 + 16 * first_row
    return f"""Buffer<uint> Parts : register(t8);
RWBuffer<uint> Instance : register(u{instance_slot});
RWBuffer<uint> Args : register(u{args_slot});
[numthreads(64,1,1)]
void RasterInstanceCS(uint3 id:SV_DispatchThreadID){{
    uint i=id.x;
    if(i<20u)Instance[i]=(i==0u||i==5u||i==10u||i==15u)?asuint(1.0):0u;
    if(i<5u)Args[i]=i==0u?Parts[{base+5}u]:i==1u?Parts[{base+10}u]:
        i==2u?Parts[{base+4}u]:i==3u?0u:Parts[{base+9}u];
}}
"""


def _position_shader(primary):
    from nw06_raster_shaders import _matrix, f, rotation, v

    moves = []
    functions = ""
    if primary.motion is not None:
        functions = affine.hlsl(primary.motion) + """
float3 AffineOffset(int3 a,int3 b,uint phase){
    if(phase>=65536u)return 0.0;
    return float3(AffineInterpolateQ16(a.x,b.x,phase),AffineInterpolateQ16(a.y,b.y,phase),
                  AffineInterpolateQ16(a.z,b.z,phase))/65536.0;
}
float3x3 AffineRotation(float3 turns){
    precise float3 a=turns*6.283185307179586;
    float3 s=sin(a),c=cos(a);
    return float3x3(c.y*c.z,c.y*s.z,-s.y,
        -c.x*s.z+s.x*s.y*c.z,c.x*c.z+s.x*s.y*s.z,s.x*c.y,
        s.x*s.z+c.x*s.y*c.z,-s.x*c.z+c.x*s.y*s.z,c.x*c.y);
}
"""
        moves.append("uint phase=AffinePhaseQ16(Tick);")
    elif any("x_scale_track" in stage for stage in primary.stages):
        clock = primary.clock
        n, d, s, b = (clock[key] for key in ("numerator", "denominator", "samples_per_beat", "event_beats"))
        moves.append(f"""uint tick=min(Tick,Duration);
    uint sample=(tick/{d}u)*{n}u+((tick%{d}u)*{n}u)/{d}u;
    uint eventQ16=((sample/{s}u)*65536u+((sample%{s}u)*65536u)/{s}u)/{b}u;""")
    for i, stage in enumerate(primary.stages):
        moves.append(f"precise float3 scale{i}={v(stage['scale'])};")
        if "x_scale_track" in stage:
            a, b, x, y = stage["x_scale_track"]
            moves.append(f"scale{i}.x+={f(x)}+({f(y)}-{f(x)})*saturate((float(eventQ16)-{f(a)})/{f(b-a)});")
        matrix = _matrix(rotation(stage["rotation_turns"]))
        translation = v(stage["translation"])
        for track in stage.get("tracks", ()):
            start = ",".join(str(x) for x in track.start)
            end = ",".join(str(x) for x in track.end)
            offset = f"AffineOffset(int3({start}),int3({end}),phase)"
            if track.channel == "transform.position":
                translation = f"({translation}+{offset})"
            else:
                matrix = f"AffineRotation({v(stage['rotation_turns'])}+{offset})"
        moves.extend((f"precise float3x3 matrix{i}={matrix};",
                      f"world=mul(world*scale{i},matrix{i})+{translation};",
                      f"normal=mul(normal/scale{i},matrix{i});"))
    return functions, "\n    ".join(moves)


def vertex_shader(scene, material, *, group=None):
    from nw06_raster_shaders import _GROUP_INTERPOLANTS, _HEADER, _matrix, f, projection, rotation, v

    functions, moves = _position_shader(scene.primary if group is None else group)
    repeated = group is not None and hasattr(group, "translation")
    if repeated:
        from nw06_raster_generated import translation_hlsl

        functions += translation_hlsl(group.translation)
        moves += f"\n    world+=GroupOffset(OffsetPhaseQ16(min(Tick,{scene.duration-1}u)));"
    instance_semantic = "uint instance_id:SV_InstanceID;" if repeated else ""
    instance_base = "input.instance_id*5u+" if repeated else ""
    normal_source = (
        """precise float3x3 cofactors=float3x3(cross(instance[1].xyz,instance[2].xyz),
        cross(instance[2].xyz,instance[0].xyz),cross(instance[0].xyz,instance[1].xyz));
    precise float3 normal=mul(input.normal,cofactors);""" if repeated else
        "precise float3 normal=mul(float4(input.normal,0),instance).xyz;"
    )
    camera = scene.camera
    if "look_at" in camera:
        from nw06_raster_motion import camera_hlsl

        camera_functions, basis = camera_hlsl(camera, scene.duration)
        functions += camera_functions
        moves += "\n    " + basis
        eye_position, view_rotation = "eyePosition", "viewRotation"
    else:
        eye_position = v(camera["position"])
        view_rotation = "transpose(" + _matrix(rotation(camera["euler_radians"], False)) + ")"
    near, far = camera["near"], camera["far"]
    uv = {"uv0": "float3(input.uv,0.0)", "camera_normal": "cameraNormal", "camera_position": "view",
          "camera_reflection": "(2.0*dot(viewEye,cameraNormal)*cameraNormal-viewEye)"}[material["coordinates"]]
    shift = v(material["uv_translation"])
    if projection.FIELD in material:
        functions += projection.hlsl(material[projection.FIELD], f(material["uv_translation"][0]))
        y, z = material["uv_translation"][1:]
        shift = f"float3(ProjectionTranslationX(Tick),{f(y)},{f(z)})"
    uv_rotation = _matrix(rotation(material["uv_rotation"]))
    lights = []
    specular = material.get("specular_mode") == "camera_local"
    ordered = scene.ordered_lights or (("point", scene.light), ("point", scene.light_aux),
                                      ("directional", scene.directional),
                                      *(("directional", row) for row in scene.directional_pair))
    for name, light in ordered:
        if light is None:
            continue
        if name == "point":
            toward = f"{v(light['position'])}-world"
            active = f"distance2>={f(2**-8)}&&distance2<={f(light['range']**2)}"
        else:
            toward = v(tuple(-x for x in light["direction"]))
            active = "true"
        contribution = f"""{{
        precise float3 toward={toward};
        precise float distance2=dot(toward,toward);
        if({active}){{
            precise float3 L=FiniteUnit(toward);
            precise float lambert=max(0.0,dot(normal,L));
            color+={f(light['amplitude'])}*({v(material['ambient'])}*{v(light['ambient'])}
                +lambert*{v(material['diffuse'])}*{v(light.get('diffuse', light.get('color')))});
"""
        if specular:
            contribution += f"""            precise float3 H=FiniteUnit(eye+L);
            if(lambert>0.0&&any(H!=0.0)&&any(eye!=0.0)){{
                precise float angle=max(0.0,dot(normal,H));
                precise float highlight=angle>0.0?pow(angle,{f(material['specular_power'])}):0.0;
                highlights+=highlight*{v(material['specular'])}*{v(light.get('specular', (0.,0.,0.)))}*{f(light['amplitude'])};
            }}
"""
        lights.append(contribution + "        }\n    }")
    return (_HEADER + _GROUP_INTERPOLANTS + functions + f"""
cbuffer RasterTime:register(b0){{uint Tick;}};
Buffer<uint> Instance:register(t2);
static const uint Duration={scene.duration}u;
struct RasterVertex{{float3 position:POSITION;float3 normal:NORMAL;float2 uv:TEXCOORD0;{instance_semantic}}};
float4 InstanceRow(uint row){{uint i=row*4u;return asfloat(uint4(Instance[i],Instance[i+1u],Instance[i+2u],Instance[i+3u]));}}
float3 FiniteUnit(float3 value){{
    precise float square=dot(value,value);
    return all(isfinite(value))&&isfinite(square)&&square>=1.4551915228366852e-11?value*rsqrt(square):0.0;
}}
RasterGroupVarying RasterVS(RasterVertex input){{
    RasterGroupVarying outv=(RasterGroupVarying)0;
    precise float4x4 instance=float4x4(InstanceRow({instance_base}0u),InstanceRow({instance_base}1u),InstanceRow({instance_base}2u),InstanceRow({instance_base}3u));
    precise float3 world=mul(float4(input.position,1),instance).xyz;
    {normal_source}
    {moves}
    normal=FiniteUnit(normal);
    precise float3 view=mul(world-{eye_position},{view_rotation});
    precise float3 cameraNormal=mul(normal,{view_rotation});
    precise float3 viewEye=FiniteUnit(-view);
    precise float3 eye=FiniteUnit({eye_position}-world);
    precise float3 color={v(material['emissive'])};
    precise float3 highlights=0.0;
    {chr(10).join(lights)}
    outv.position=float4(view.xy*{v(camera['projection_scale'])},view.z*{f(far/(far-near))}-{f(near*far/(far-near))},view.z);
    outv.uv=(mul(({uv})*{v(material['uv_scale'])},{uv_rotation})+{shift}).xy;
    outv.diffuse=saturate(color);
    outv.specular=saturate(highlights);
    return outv;
}}
""")
