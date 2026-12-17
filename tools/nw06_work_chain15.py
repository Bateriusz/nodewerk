"""Bounded editable packed-15 Work chain for the sole RDL3 texture owner.

The pointwise arithmetic follows GlowRect (bug=0, wrap=0), Fade64, and
HSCB (hue=0) from werkkzeug3/genbitmap.cpp at the pinned SOURCE_PIN.
The Farbrausch notice in nw06_multipart_images.py applies.
"""
from dataclasses import dataclass
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext
import re
import struct

from nw06_retained_contract import (ADD15, FILTER15_FIELDS, GLOW15, PERLIN15, TONE15,
                                    MAX_WORK15_GLOWS, RAMP15, work15_node)
import nw06_ramp15 as ramps
import nw06_perlin15 as noise

_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_INT = re.compile(r"[+-]?[0-9]+")
_MESSAGE = "packed-15 Work chain requires a sole closed retained_passes@3 texture owner, assembly@2 and Present@1"


@dataclass(frozen=True)
class Glow:
    cx: float
    cy: float
    rx: float
    ry: float
    sx: float
    sy: float
    r: int
    g: int
    b: int
    a: int
    alpha: float
    power: float


@dataclass(frozen=True)
class Tone:
    saturation: float
    contrast: float
    brightness: float


@dataclass(frozen=True)
class Chain:
    ramp: ramps.Ramp
    filters: tuple[Glow | Tone, ...]
    node_ids: tuple[str, ...]
    perlin: noise.Perlin | None = None
    suffix: tuple[Glow, Tone] | None = None


def f32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def _read_add(node, version):
    if node.params:
        raise ValueError(f"add15 does not define parameter '{min(node.params)}'")
    if (node.version, node.frequency, node.residency, node.history, set(node.inputs)) != (
            version, "initialization", "logical", None, {"left", "right"}):
        raise ValueError(f"add15 requires a parameterless initialization/logical {version} owner with left and right")


def read_node(node):
    if node.operator_id == PERLIN15:
        return noise.read(node)
    if node.operator_id == ADD15:
        return _read_add(node, "2.0.0" if node.version == "2.0.0" else "1.0.0")
    if (node.operator_id, node.version) == (RAMP15, "2.0.0"):
        return ramps.read(node, version="2.0.0")
    if (node.operator_id not in FILTER15_FIELDS or node.version != "1.0.0" or
            node.frequency != "initialization" or node.residency != "logical" or
            node.history is not None or set(node.inputs) != {"source"}):
        raise ValueError("packed-15 filter requires one source on initialization/logical v1")
    fields = FILTER15_FIELDS[node.operator_id]
    if set(node.params) != set(fields):
        raise ValueError("packed-15 filter requires exactly its declared scalar fields")
    args = {}
    for key, (kind, lo, hi) in fields.items():
        raw = node.params[key]
        lexer = _INT if kind == "int" else _DECIMAL
        if len(raw) != 1 or lexer.fullmatch(raw[0]) is None:
            raise ValueError(f"packed-15 {key} requires one ASCII decimal {kind}")
        word = raw[0]
        if kind == "int":
            mag = word.lstrip("+-").lstrip("0") or "0"
            if len(mag) > 3:
                raise ValueError(f"packed-15 {key} is outside [{lo},{hi}]")
            v = int(mag) * (-1 if word.startswith("-") else 1)
        else:
            v = float(word)
            if v == 0.0 and any(c in "123456789" for c in re.split("[eE]", word)[0]):
                raise ValueError(f"packed-15 {key} underflows before binary32 admission")
        if not lo <= v <= hi:
            raise ValueError(f"packed-15 {key} is outside [{lo},{hi}]")
        if kind == "float":
            narrow = f32(v)
            if v != 0 and abs(narrow) < 2**-126:
                raise ValueError(f"packed-15 {key} requires zero or normal binary32")
            v = narrow if narrow else 0.0
        args[key] = v
    return (Glow if node.operator_id == GLOW15 else Tone)(**args)


def owned_source(document):
    with_suffix = any((node.operator_id, node.version) == (ADD15, "2.0.0")
                      for node in document.nodes.values())
    return _owned_source(document, with_suffix=with_suffix)


def owned_suffix_source(document):
    """Prove the reciprocal Add v2 owner; public graph admission is separate."""
    return _owned_source(document, with_suffix=True)


def _owned_source(document, *, with_suffix):
    nodes = document.nodes
    recipe = {node.node_id: node for node in nodes.values() if work15_node(node)}
    if not recipe and not with_suffix:
        return None

    def shape(node, key, version, frequency, residency, ports):
        return node is not None and (
            node.operator_id, node.version, node.frequency, node.residency, node.history, set(node.inputs)
        ) == (key, version, frequency, residency, None, set(ports))

    joins = [node for node in recipe.values() if node.operator_id in (PERLIN15, ADD15)]
    # The original terminal-Add and standalone inspectors retain their former
    # aggregate bound. The suffix's two mandatory nodes get a separate count;
    # enforce the tighter total Glow, pre-Tone and post-Tone bounds below.
    if with_suffix:
        if len(joins) != 2 or not 9 <= len(nodes) <= 24 or len(nodes) != len(recipe) + 3:
            raise ValueError(_MESSAGE)
    elif (len(joins) not in (0, 2) or not 2 <= len(recipe)-len(joins) <= MAX_WORK15_GLOWS+2 or
            len(nodes) != len(recipe) + 3):
        raise ValueError(_MESSAGE)
    uses = {node_id: [] for node_id in recipe}
    for owner in nodes.values():
        for port, (source, out) in owner.inputs.items():
            if source in recipe:
                uses[source].append((owner.node_id, port, out))
    presents = [node for node in nodes.values() if node.operator_id == "nw.render.present"]
    present = presents[0] if len(presents) == 1 else None
    if not shape(present, "nw.render.present", "1.0.0", "frame", "gpu", ("image",)) or present.params:
        raise ValueError(_MESSAGE)
    render_id, output = present.inputs["image"]
    render = nodes.get(render_id)
    if output != "image" or not shape(render, "nw.render.retained_passes", "3.0.0", "frame", "gpu", ("texture", "mesh")):
        raise ValueError(_MESSAGE)
    mesh_id, mesh_port = render.inputs["mesh"]
    if mesh_port != "out" or not shape(nodes.get(mesh_id), "nw.mesh.assembly", "2.0.0", "initialization", "logical", ()):
        raise ValueError(_MESSAGE)
    visited = []
    filters = []
    consumer, port = render_id, "texture"
    node_id, out = render.inputs[port]
    perlin = None
    suffix = None
    if with_suffix:
        reverse = []
        for operator in (TONE15, GLOW15):
            owner = recipe.get(node_id)
            if (out != "out" or not shape(owner, operator, "1.0.0", "initialization", "logical", ("source",))
                    or uses[node_id] != [(consumer, port, "out")]):
                raise ValueError(_MESSAGE)
            reverse.append(read_node(owner))
            visited.append(node_id)
            consumer, port = node_id, "source"
            node_id, out = owner.inputs[port]
        suffix = (reverse[1], reverse[0])
    if joins:
        join = recipe.get(node_id)
        if out != "out" or join is None or join.operator_id != ADD15 or uses[node_id] != [(consumer, port, "out")]:
            raise ValueError(_MESSAGE)
        _read_add(join, "2.0.0" if with_suffix else "1.0.0")
        right_id, right_port = join.inputs["right"]
        right = recipe.get(right_id)
        if (right_port != "out" or right is None or right.operator_id != PERLIN15 or
                uses[right_id] != [(join.node_id, "right", "out")]):
            raise ValueError(_MESSAGE)
        perlin = read_node(right)
        visited.extend((node_id,right_id))
        consumer, port = join.node_id, "left"
        node_id, out = join.inputs["left"]
    while node_id in recipe and node_id not in visited:
        if out != "out" or uses[node_id] != [(consumer, port, "out")]:
            break
        node = recipe[node_id]
        if node.operator_id not in (RAMP15, *FILTER15_FIELDS):
            break
        value = read_node(node)
        visited.append(node_id)
        if isinstance(value, ramps.Ramp):
            if (not filters or len(visited) != len(recipe) or
                    sum(isinstance(f, Glow) for f in filters) > MAX_WORK15_GLOWS - int(with_suffix) or
                    sum(isinstance(f, Tone) for f in filters) > 1):
                break
            if perlin is not None and (perlin.width, perlin.height) != (value.width, value.height):
                raise ValueError("add15 requires equal packed-15 extents")
            return Chain(value, tuple(reversed(filters)), tuple(reversed(visited)), perlin, suffix)
        filters.append(value)
        consumer, port = node_id, "source"
        node_id, out = node.inputs[port]
    raise ValueError(_MESSAGE)


def coverage_tables(row):
    exponent = f32(f32(.25 / row.power) * 2)
    amplitude = f32(row.alpha * 32768)
    with localcontext(Context(prec=80, rounding=ROUND_HALF_EVEN)):
        e, gain = Decimal.from_float(exponent), Decimal.from_float(amplitude)

        def sample(i, width):
            p = (Decimal(i) / width)**e if 0 < i < width else Decimal(bool(i))
            return 2 * min(32767, max(0, int((1 - p) * gain)))

        return tuple(sample(i, 32768) for i in range(32)) + tuple(sample(i, 1024) for i in range(1025))


_GLOW = """
uint CoverageWord(uint offset){
    return (Coverage[offset>>1u]>>(16u*(offset&1u)))&65535u;
}
uint4 GlowWork(uint4 before,uint4 target,int2 p,float2 center,float2 halfSize,
               float2 inverseSquared,uint offset){
    precise float2 delta=float2(p)-center;
    precise float2 d=max(abs(delta)-halfSize,0.0);
    precise float xs=d.x*d.x;
    precise float x=xs*inverseSquared.x;
    precise float ys=d.y*inverseSquared.y;
    precise float y=d.y*ys;
    precise float distance=x+y;
    if(distance>=1.0-1.0/32768.0)return before;
    precise float scaled=distance*32768.0;
    uint i=uint(round(scaled));
    int fade;
    if(i<32u)fade=int(CoverageWord(offset+i));
    else {
        uint j=offset+32u+(i>>5u);
        int a=int(CoverageWord(j)),b=int(CoverageWord(j+1u));
        fade=a+(((b-a)*int(i&31u))>>5);
    }
    uint t=uint(fade)>>1u,inv=min(32768u-t,32767u);
    return 2u*((before*inv>>16u)+(target*t>>16u));
}
"""

_TONE = """
int ToneGamma(uint v){
    uint i=v>>5u;
    int a=ToneCurve[i],b=ToneCurve[i+1u];
    return a+(((b-a)*int(v&31u))>>5);
}
int DivQ16(int n,uint d){
    uint v=uint(abs(n))<<13u;
    uint q=v/d,r=v%d;
    int m=int((q<<3u)+((r<<3u)/d));
    return n<0?-m:m;
}
uint MulQ16(uint a,uint b){
    return (a>>16u)*b+((a&65535u)*(b>>16u))+(((a&65535u)*(b&65535u))>>16u);
}
uint4 ToneWork(uint4 src,uint sat){
    int3 c=int3(ToneGamma(src.x),ToneGamma(src.y),ToneGamma(src.z));
    if(sat!=65536u){
        int hi=max(c.x,max(c.y,c.z)),lo=min(c.x,min(c.y,c.z));
        uint span=uint(hi-lo);
        int h=0;
        if(span!=0u){
            if(c.x==hi)h=65536+DivQ16(c.y-c.z,span);
            else if(c.y==hi)h=196608+DivQ16(c.z-c.x,span);
            else h=327680+DivQ16(c.x-c.y,span);
        }
        span=MulQ16(span,sat);
        lo=hi-int(span);
        int phase=h&131071;
        int a=lo+int(MulQ16(uint(max(0,phase-65536)),span));
        int b=lo+int(MulQ16(uint(max(0,65536-phase)),span));
        c=h<131072?int3(hi,a,b):h<262144?int3(b,hi,a):int3(a,b,hi);
    }
    return uint4(uint3(clamp(c,0,32767)),src.w);
}
"""


# Only v2 chooses offsets. The original symbols and exact _TONE string
# are deliberately preserved for all old graph exports.
_SUFFIX_TONE = (_TONE.replace("ToneGamma(uint v)", "ToneGammaSuffix(uint v,uint offset)")
                .replace("ToneCurve[i]", "ToneCurveSuffix[offset+i]")
                .replace("ToneCurve[i+1u]", "ToneCurveSuffix[offset+i+1u]")
                .replace("ToneWork(uint4 src,uint sat)", "ToneWorkSuffix(uint4 src,uint sat,uint offset)")
                .replace("ToneGamma(src.x)", "ToneGammaSuffix(src.x,offset)")
                .replace("ToneGamma(src.y)", "ToneGammaSuffix(src.y,offset)")
                .replace("ToneGamma(src.z)", "ToneGammaSuffix(src.z,offset)"))
_GLOW_CODES = 1058  # Low32 + Gamma1025 + one explicit 16-bit pad.
_TONE_WORDS = 1025
_MAX_SUFFIX_RAW_BYTES = 47692


def _check_suffix_budget(chain):
    if (chain.perlin is None or not chain.filters or
            not all(isinstance(row, (Tone, Glow)) for row in chain.filters) or
            len(chain.suffix) != 2 or not isinstance(chain.suffix[0], Glow) or
            not isinstance(chain.suffix[1], Tone)):
        raise ValueError("packed-15 Add suffix requires a closed prefix, Perlin, Glow and Tone")
    glows = 1 + sum(isinstance(row, Glow) for row in chain.filters)
    tones = 1 + sum(isinstance(row, Tone) for row in chain.filters)
    if glows > MAX_WORK15_GLOWS or tones > 2:
        raise ValueError("packed-15 Add suffix exceeds its whole-Work filter budget")
    if (chain.ramp.width, chain.ramp.height) != (chain.perlin.width, chain.perlin.height):
        raise ValueError("add15 requires equal packed-15 extents")
    # Use Perlin's reviewed max before allocating any of the component tables.
    bound = glows * _GLOW_CODES * 2 + tones * _TONE_WORDS * 4 + noise.MAX_PERLIN_WORDS * 4
    if bound > _MAX_SUFFIX_RAW_BYTES:
        raise ValueError("packed-15 Add suffix exceeds its whole-Work raw table budget")


def work_stage(chain):
    from nw06_multipart_images import PACK, declaration, make_stage, shader
    from nw06_raster_shaders import array, u, v
    from nw06_retained import curve_table

    if chain.suffix is not None:
        _check_suffix_budget(chain)
    w, h = chain.ramp.width, chain.ramp.height
    helper, words, ops = PACK, [], [ramps.ramp_body(chain.ramp)]
    tone_words, tone_wrappers = [], []

    def tone(row, role):
        nonlocal helper
        lut = curve_table(row.contrast, row.brightness)
        if chain.suffix is None:
            helper += array("int", "ToneCurve", (str(i) for i in lut)) + _TONE
            ops.append(f"c=ToneWork(c,{int(row.saturation*65536)}u);")
        else:
            if len(lut) != _TONE_WORDS:
                raise ValueError("invalid packed-15 Tone table")
            offset = len(tone_words)
            tone_words.extend(lut)
            name = f"ToneWork{role}"
            tone_wrappers.append(f"uint4 {name}(uint4 c,uint sat){{return ToneWorkSuffix(c,sat,{offset}u);}}\n")
            ops.append(f"c={name}(c,{int(row.saturation*65536)}u);")

    def glow(row):
        codes = (*coverage_tables(row), 0)
        if chain.suffix is not None and len(codes) != _GLOW_CODES:
            raise ValueError("invalid packed-15 Glow table")
        offset = 2*len(words)
        words.extend(codes[j] | (codes[j+1]<<16) for j in range(0, len(codes), 2))
        center = (f32(row.cx*w), f32(row.cy*h))
        size = (f32(row.sx*w), f32(row.sy*h))
        radius = (max(f32(row.rx*w), 2**-16), max(f32(row.ry*h), 2**-16))
        reciprocal = tuple(f32(1 / f32(x*x)) for x in radius)
        target = u(tuple((b<<7) | (b>>1) for b in (row.r, row.g, row.b, row.a)))
        ops.append(f"c=GlowWork(c,{target},pixel,{v(center)},{v(size)},{v(reciprocal)},{offset}u);")
    for row in chain.filters:
        if isinstance(row, Tone):
            tone(row, "Pre")
        else:
            glow(row)
    add = "c=min(32767u,c+Perlin15Work(uint2(pixel)));"
    if chain.suffix is not None:
        ops.append(add)
        glow(chain.suffix[0])
        tone(chain.suffix[1], "Post")
        helper += array("int", "ToneCurveSuffix", (str(i) for i in tone_words))
        helper += _SUFFIX_TONE + "".join(tone_wrappers)
    if words:
        helper += array("uint", "Coverage", (f"{i}u" for i in words)) + _GLOW
    if chain.perlin is not None:
        helper += noise.hlsl(chain.perlin)
        if chain.suffix is None:
            ops.append(add)
    ops.append("uint2 packed=Pack15(c);Out[2u*i]=packed.x;Out[2u*i+1u]=packed.y;")
    entry = "RetainedImageWorkCS"
    source = shader(entry, (w, h), "\n    ".join(ops), declaration(6, "Out") + helper)
    if chain.perlin is not None and len(source.encode("utf-8")) > 256*1024:
        raise ValueError("Perlin/add Work exceeds the reviewed HLSL cap")
    return make_stage(entry, (6, 7, 8), w*h, source)
