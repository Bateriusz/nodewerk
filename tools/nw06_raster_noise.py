"""Finite gradient-noise image base from the GenThree source equations.

The BSD source attribution in nw06_raster_mesh.py applies. The shared
GenThree generator builds gradient coefficients, never output texels.
"""

from functools import lru_cache

from nw06_retained_geometry_wire import Random, perlin_permutation


@lru_cache(maxsize=1)
def tables():
    rng = Random()
    permutation = perlin_permutation(rng)
    gradients = []
    while len(gradients) < 256:
        x = rng.next() % 65536 - 32768
        y = rng.next() % 65536 - 32768
        if x * x + y * y < 32768 * 32768:
            gradients.append((x / 32768., y / 32768.))
    return permutation, tuple(gradients)


def texture_recipe(raw, label):
    from nw06_raster import _rgba, f32, fail, integer, object_exact, texture_recipe as layered_v1

    object_exact(raw, ("version", "width", "height", "base", "layers"), label)
    integer(raw["version"], 2, 2, label + ".version")
    base = raw["base"]
    if type(base) is not dict:
        fail(label, "expected an image base object")
    if base.get("type") == "flat":
        object_exact(base, ("type", "rgba8"), label + ".base")
        result = layered_v1({"version": 1, "width": raw["width"], "height": raw["height"],
                             "base_rgba8": base["rgba8"], "layers": raw["layers"]}, label, glow_alpha_max=2)
        return {**result, "signed_lanes": True}
    object_exact(base, ("type", "algorithm", "frequency", "octaves", "fadeoff", "seed",
                        "low_rgba8", "high_rgba8"), label + ".base")
    if base["type"] != "gradient_noise2d" or base["algorithm"] != "genthree_cubic_v1":
        fail(label, "unsupported image base algorithm")
    if raw["width"] != raw["height"]:
        fail(label, "gradient base requires equal power-of-two axes")
    low = _rgba(base["low_rgba8"], label + ".low_rgba8")
    high = _rgba(base["high_rgba8"], label + ".high_rgba8")
    result = layered_v1({"version": 1, "width": raw["width"], "height": raw["height"],
                         "base_rgba8": low, "layers": raw["layers"]}, label, glow_alpha_max=2)
    result["signed_lanes"] = True
    frequency = integer(base["frequency"], 0, 7, label + ".frequency")
    result["gradient_noise2d"] = {
        "frequency": frequency,
        "octaves": integer(base["octaves"], 1, 8 - frequency, label + ".octaves"),
        "fadeoff": f32(base["fadeoff"], 0, 1, label + ".fadeoff"),
        "seed": integer(base["seed"], 0, 255, label + ".seed"),
        "high_rgba8": high,
    }
    return result


def hlsl(texture):
    from nw06_raster_shaders import array, f, u, v

    recipe = texture["gradient_noise2d"]
    permutation, gradients = tables()
    begin = recipe["frequency"]
    end = begin + recipe["octaves"]
    seed = recipe["seed"]
    shift = 17 - texture["width"].bit_length()
    low = u(tuple(code << 7 for code in texture["base_rgba8"]))
    high = u(tuple(code << 7 for code in recipe["high_rgba8"]))
    return (array("uint", "NoisePermutation", (f"{index}u" for index in permutation))
            + array("float2", "NoiseGradients", (v(row) for row in gradients)) + f"""
float Noise2D(uint2 positionQ16,uint mask){{
    uint2 cell=positionQ16>>16u;
    precise float2 t=float2(positionQ16&65535u)/65536.0;
    uint p0=NoisePermutation[(cell.y&mask)^{seed}u];
    uint p1=NoisePermutation[((cell.y+1u)&mask)^{seed}u];
    uint x0=cell.x&mask,x1=(cell.x+1u)&mask;
    float2 g00=NoiseGradients[NoisePermutation[p0+x0]];
    float2 g01=NoiseGradients[NoisePermutation[p0+x1]];
    float2 g10=NoiseGradients[NoisePermutation[p1+x0]];
    float2 g11=NoiseGradients[NoisePermutation[p1+x1]];
    precise float a=g00.x*t.x+g00.y*t.y;
    precise float b=g01.x*(t.x-1.0)+g01.y*t.y;
    precise float c=g10.x*t.x+g10.y*(t.y-1.0);
    precise float d=g11.x*(t.x-1.0)+g11.y*(t.y-1.0);
    precise float2 fade=t*t*(3.0-2.0*t);
    precise float lo=a+(b-a)*fade.x;
    precise float hi=c+(d-c)*fade.x;
    precise float value=lo+(hi-lo)*fade.y;
    return value;
}}
int4 GradientNoiseBase(uint2 pixel){{
    precise float sum=0.0,weight=1.0;
    for(uint i={begin}u;i<{end}u;++i){{
        sum+=Noise2D(pixel<<({shift}u+i),(1u<<i)-1u)*weight;
        weight*={f(recipe['fadeoff'])};
    }}
    precise float factor=(sum*0.5+0.5)*32768.0;
    uint fade=uint(clamp(int(factor),0,32767))*2u;
    return Fade64(int4({low}),int4({high}),fade);
}}
""")
