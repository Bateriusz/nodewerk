"""Composition wrappers around qualified geometry, motion, lighting and sampling math."""
from dataclasses import replace

import nw06_retained_motion as motion
import nw06_retained_shaders as retained
import nw06_retained_surface_shaders as surface

TABLE = "Buffer<uint> DrawTable:register(t8);\n"


def _once(source, old, new, at):
    if source.count(old) != 1:
        raise ValueError("RDL8 inherited "+at+" anchor changed")
    return source.replace(old, new)


def arguments(row, version=8):
    source = retained.arguments(row)
    source = _once(source, "DrawTable:register(t0)", "DrawTable:register(t8)", "argument binding")
    source = _once(source, "uint row=4u+", "uint row=DrawTable[23u]+", "argument directory")
    return _once(source, "void RetainedArgsCS(", f"void RetainedV{version}ArgsCS(", "argument entry")


def geometry_kernel(deformed, version=8):
    if deformed:
        from nw06_static_deform_shader import kernel
    else:
        from nw06_static_group_shader import kernel
    source = kernel()
    source = _once(source, "DrawTable : register(t1)", "DrawTable : register(t8)", "geometry binding")
    source = _once(source, "uint row = 16u + (12u*countbits(DrawTable[11]) + ordinal)*32u;",
                   "uint row = DrawTable[18u] + ordinal*12u;", "geometry directory")
    source = _once(source, "DrawTable[row+9u]", "DrawTable[row+4u]", "geometry count")
    source = _once(source, "DrawTable[row+8u]", "DrawTable[row+3u]", "geometry span")
    return _once(source, "void RetainedStaticGroupDeformedCS(" if deformed else "void RetainedStaticGroupCS(",
                   f"void RetainedV{version}{'Deformed' if deformed else 'Static'}GroupCS(", "geometry entry")


def model_bank(scene, batch):
    """Identical palette lookup/evaluation helper in camera and shadow roles."""
    result = TABLE
    for ordinal, recipe in enumerate(scene.models):
        result += _once(motion._recipe_hlsl(recipe, f"ModelBank{ordinal}"), "void Model(",
                        f"void Model{ordinal}(", "finite model entry")
    result += f"""void Model(float u,uint instance,float3 p,float3 n,out precise float3 position,out precise float3 normal){{
    uint batch=DrawTable[21u]+8u*{batch}u;
    uint first=DrawTable[batch+3u];
    uint selected=DrawTable[DrawTable[22u]+first+instance];
    switch(selected){{
"""
    for ordinal in range(len(scene.models)):
        result += f"    case {ordinal}u:Model{ordinal}(u,p,n,position,normal);return;\n"
    # The reader proves every palette ordinal and the true instance count.
    # Keep defined outputs for the unreachable default without another model.
    return result+"    default:position=0;normal=0;return;\n    }\n}\n"


def _model_source(source, scene, batch):
    source = surface._bounded_euler(source)
    source = _once(source, motion._recipe_hlsl(scene.model_transform, "Model"), model_bank(scene, batch), "model bank")
    return _once(source, "Model(u,input.position,input.normal,world,normal);",
                  "Model(u,instance,input.position,input.normal,world,normal);", "model selection")


def camera_vertex(scene, batch):
    source = _model_source(motion.camera_vertex(scene), scene, batch)
    return _once(source, "RetainedCameraVS(RetainedVertex input)",
                  f"RetainedV{scene.version}CameraVS(RetainedVertex input,uint instance:SV_InstanceID)", "camera entry")


def shell_camera_vertex(scene):
    if scene.version!=10:
        raise ValueError('RDL10 shell camera requires its explicit consumer')
    source=surface._bounded_euler(motion.camera_vertex(scene))
    source=_once(source,motion._recipe_hlsl(scene.model_transform,'Model'),'','identity shell model')
    source=_once(source,'Model(u,input.position,input.normal,world,normal);',
                 'world=input.position;normal=input.normal;','static shell position')
    return _once(source,'RetainedCameraVS(RetainedVertex input)',
                 'RetainedV10ShellCameraVS(RetainedVertex input)','shell camera entry')


def shadow_vertex(scene, batch, light, face):
    source = _model_source(motion.shadow_vertex(scene, light, face), scene, batch)
    return _once(source, "RetainedShadowVS(RetainedVertex input)",
                  f"RetainedV{scene.version}ShadowVS(RetainedVertex input,uint instance:SV_InstanceID)", "shadow entry")


def _material_row(batch):
    return f"uint material=DrawTable[DrawTable[21u]+8u*{batch}u+2u];uint row=DrawTable[20u]+16u*material;\n"


def base_pixel(batch, version=8):
    return retained.HEADER+retained.VARYING+TABLE+f"float4 RetainedV{version}BasePS(RetainedVarying i):SV_Target0{{\n"+_material_row(batch)+"""
    return float4(asfloat(uint3(DrawTable[row+5u],DrawTable[row+6u],DrawTable[row+7u])),1);
}
"""


def light_pixel(scene, light):
    # v3 selects the already qualified static/world point-light coordinates.
    # RDL8's complete model bank has produced those same varying coordinates.
    source = retained.light_pixel(replace(scene, version=3), light)
    return _once(source, "RetainedLightPS(", f"RetainedV{scene.version}LightPS(", "light entry")


def post_pixel(width, height, batch, version=8):
    # Both filtering branches preserve the existing qualified function bodies.
    # The table selects the sampler uniformly per draw, independent of DXIL.
    aniso = retained.static_post_pixel(width, height)
    source = aniso[:aniso.index("float4 RetainedPostPS(")].replace("SampleStaticImage(", "SampleAniso4(")
    trilinear = surface.additive_pixel(width, height)
    start = trilinear.index("float4 SampleStaticImage(")
    end = trilinear.index("float4 RetainedAdditivePS(", start)
    source += trilinear[start:end].replace("SampleStaticImage(", "SampleTrilinear(")
    source += TABLE+f"""float4 SamplePoint(float2 uv){{
    precise float2 safe=float2(SamplerFinite(uv.x)?uv.x:0.0,SamplerFinite(uv.y)?uv.y:0.0);
    uint2 pixel=uint2(floor(frac(safe)*float2({width}u,{height}u)))&uint2({width-1}u,{height-1}u);
    return Decode(Image[pixel.x+{width}u*pixel.y]);
}}
float4 RetainedV{version}PostPS(RetainedVarying i):SV_Target0{{
"""+_material_row(batch)+"""    uint sampling=DrawTable[row+3u];float4 sampled;
    if(sampling==2u)sampled=SamplePoint(i.uv);
    else{
        precise float2 dx=ddx_fine(i.uv),dy=ddy_fine(i.uv);
        sampled=sampling==0u?SampleAniso4(i.uv,dx,dy):SampleTrilinear(i.uv,dx,dy);
    }
    precise float3 post=asfloat(uint3(DrawTable[row+8u],DrawTable[row+9u],DrawTable[row+10u]));
    precise float3 color=sampled.rgb*post;return float4(color,1);
}
"""
    return source


def output(scene, *, spatial_post=False):
    entry = 'RetainedSpatialOutputCS' if spatial_post else f'RetainedV{scene.version}OutputCS'
    source = _once(surface.output(scene), 'void RetainedOutputCS(', f'void {entry}(', 'output entry')
    if spatial_post:
        source = _once(source, 'Texture2D<float4> Color:register(t0);',
                       'Texture2D<float4> Color:register(t1);', 'merged color binding')
    aperture = scene.aperture
    if aperture is None:
        return source
    x, y, width, height = aperture.destination
    aw, ah = aperture.viewport[2:]
    if (aw, ah) == (width, height):
        sample = 'return Color.Load(int3(local,0)).rgb;'
    else:
        sample = f'''precise float2 cell=float2(local)+0.5;
    precise float2 normalized=cell/float2({width}u,{height}u);
    precise float2 scaled=normalized*float2({aw}u,{ah}u);
    precise float2 p=scaled-0.5;
    float2 lower=floor(p);precise float2 fraction=p-lower;
    int2 maximum=int2({aw-1},{ah-1});int2 lo=clamp(int2(lower),0,maximum),hi=clamp(int2(lower)+1,0,maximum);
    precise float3 a=Color.Load(int3(lo,0)).rgb,b=Color.Load(int3(hi.x,lo.y,0)).rgb;
    precise float3 c=Color.Load(int3(lo.x,hi.y,0)).rgb,d=Color.Load(int3(hi,0)).rgb;
    precise float3 top=a+(b-a)*fraction.x,bottom=c+(d-c)*fraction.x;
    precise float3 result=top+(bottom-top)*fraction.y;return result;'''
    marker = '[numthreads(8,8,1)]'
    source = _once(source, marker, f'float3 SampleSourceWindow(uint2 local){{\n    {sample}\n}}\n'+marker, 'source sampling')
    clip = f'''if(any(id.xy<uint2({x}u,{y}u))||any(id.xy>=uint2({x+width}u,{y+height}u))){{
        Output.Store4(16u*(id.x+{scene.width}u*id.y),asuint(float4(0,0,0,1)));return;
    }}
    float3 c=SampleSourceWindow(id.xy-uint2({x}u,{y}u));'''
    return _once(source, 'float3 c=Color.Load(int3(id.xy,0)).rgb;', clip, 'presentation aperture')
