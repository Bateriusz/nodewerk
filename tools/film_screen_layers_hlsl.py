"""Deterministic R2 source specialization, not graph/backend admission."""
from film_screen_layers import Q, _code

MARKER = "#define NW_SCREEN_LAYERS_V1 1"
BLEND_RGB = {
    "multiply": "saturate(color)*factor",
    "add": "saturate(saturate(color)+factor)",
    "subtract": "saturate(saturate(color)-factor)",
}
_STORE = "#if FILM_CAPTURE_DEPTH\n    outputImage.Store4((pixel.x+FRAME_WIDTH*pixel.y)*16,asuint(float4(color,tileDepth[local.x+local.y*TILE_WIDTH])));"


def _constant(codes):
    return "uint3(" + ",".join(f"{v}u" for v in codes) + ")"


def _signed(v):
    return "(-2147483647-1)" if v == -2**31 else str(v)


def _track(layer, index):
    """The balanced tree selects the last key at/before t (or first)."""
    ticks, offsets = layer.ticks, layer.offsets

    def constant(i):
        return _constant(_code(c+a) for c,a in zip(layer.base,offsets[i],strict=True))

    def leaf(i):
        if layer.interpolation == "step" or i == len(ticks)-1 or ticks[i+1]-ticks[i] <= 1:
            return f"return {constant(i)};"
        begin,end = ticks[i:i+2]
        code = []
        for c,a,b in zip(layer.base,offsets[i],offsets[i+1],strict=True):
            if max(c+a,c+b) <= 0:
                code.append("0u")
            elif min(c+a,c+b) >= Q:
                code.append("255u")
            else:
                code.append(f"nwSLCode({_signed(a)},{_signed(b)},{c}u,alpha)")
        return (f"if(t<={begin}u)return {constant(i)};\n"
                f"    precise float alpha=saturate(float(t-{begin}u)/float({end-begin}u));\n"
                "    return uint3("+",".join(code)+");")

    def branch(a,b):
        if b-a == 1:
            return leaf(a)
        mid = (a+b)//2
        return f"if(t<{ticks[mid]}u){{{branch(a,mid)}}}else{{{branch(mid,b)}}}"

    return f"uint3 nwSLTrack{index}(uint t){{\n{branch(0,len(ticks))}\n}}"


# Keep other renderers and historical short/long tracks on the existing tree.
_RASTER_STEP_MIN = 2049
_RASTER_STEP_MAX = 4096
_RASTER_STEP_PROBES = 12


def _raster_step_table(layer, index):
    count = len(layer.ticks)
    packed = []
    for offsets in layer.offsets:
        r, g, b = (_code(base + off) for base, off in zip(layer.base, offsets, strict=True))
        packed.append(r | (g << 8) | (b << 16))
    ticks = "nwSLTicks" + str(index)
    codes = "nwSLPacked" + str(index)

    def array(name, values):
        return f"static const uint {name}[{count}]={{" + ",".join(f"{v}u" for v in values) + "};"

    return f"""{array(ticks, layer.ticks)}
{array(codes, packed)}
uint3 nwSLTrack{index}(uint t){{
    uint lo=0u,hi={count}u;
    [loop]
    for(uint probe=0u;probe<{_RASTER_STEP_PROBES}u && hi-lo>1u;++probe){{
        uint mid=(lo+hi)>>1u;
        if(t<{ticks}[mid])hi=mid;else lo=mid;
    }}
    uint rgb={codes}[lo];
    return uint3(rgb&255u,(rgb>>8u)&255u,(rgb>>16u)&255u);
}}"""

_MATH = """uint nwSLCode(int a,int b,uint base,float alpha){
    precise float aa=float(a)*0.0000152587890625;
    precise float bb=float(b)*0.0000152587890625;
    precise float delta=bb-aa;
    precise float scaled=alpha*delta;
    precise float offset=aa+scaled;
    precise float q=offset+float(base)*0.0000152587890625;
    return min(255u,(uint)(saturate(q)*256.0));
}"""


def shader_source(layers, width, height, *, raster_step_tables=False):
    if not layers:
        return ""
    if type(width) is not int or type(height) is not int or not (0<width<=0xffffffff and 0<height<=0xffffffff):
        raise ValueError("screen_layers: invalid raster")
    rows = [MARKER, "#if FILM_CAPTURE_DEPTH || defined(INLINE_RAY)",
            "#error screen_layers requires ordinary opaque Common color", "#endif", _MATH]
    for i, layer in enumerate(layers):
        if (raster_step_tables and layer.blend == "multiply" and layer.interpolation == "step"
                and _RASTER_STEP_MIN <= len(layer.ticks) <= _RASTER_STEP_MAX):
            rows.append(_raster_step_table(layer, i))
        else:
            rows.append(_track(layer, i))
    rows.append("float3 nwSLApply(float3 color,uint2 pixel,uint t){")
    for i,layer in enumerate(layers):
        l,top,r,b = layer.bounds(width,height)
        op = BLEND_RGB[layer.blend]
        rows.extend((f"    if(pixel.x>={l}u && pixel.x<{r}u && pixel.y>={top}u && pixel.y<{b}u){{",
                     f"        float3 factor=float3(nwSLTrack{i}(t))/255.0;",
                     f"        color={op};", "    }"))
    rows.append("    return color;\n}")
    return "\n".join(rows)


def specialize(source, layers, width, height):
    """Apply only to the exact ordinary CSMain output boundary, once."""
    if not layers:
        return source
    entry = "[numthreads(GROUP_X,GROUP_Y,1)]\nvoid CSMain("
    if MARKER in source or source.count(entry)!=1 or source.count(_STORE)!=1:
        raise ValueError("screen_layers: unrecognized or already specialized primary")
    return source.replace(entry, shader_source(layers,width,height)+"\n"+entry).replace(
        _STORE, "    color=nwSLApply(color,pixel.xy,t);\n"+_STORE)
