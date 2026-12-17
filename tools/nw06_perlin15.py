"""Finite fixed-row mode-0 Work producer, distinct from legacy raster noise.

Source arithmetic: werkkzeug3/genbitmap.cpp:2523–2650 at SOURCE_PIN.
The Farbrausch notice in nw06_multipart_images.py applies. The stock
permutation and gradient coefficient generator is reused unchanged. CPU table
derivation and the point oracle are not a production image producer.
"""
from dataclasses import dataclass
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext
from functools import lru_cache
import re
import struct

from nw06_raster_noise import tables

from nw06_retained_contract import ADD15, PERLIN15, PERLIN15_FIELDS as FIELDS

MAX_PERLIN_WORDS = 1409
_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_INT = re.compile(r"[+-]?[0-9]+")


@dataclass(frozen=True)
class Perlin:
    width: int
    height: int
    frequency: int
    octaves: int
    seed: int
    fadeoff: float
    amplitude: float
    gamma: float
    low: tuple[int, int, int, int]
    high: tuple[int, int, int, int]


def f32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def read(node):
    if (node.operator_id, node.version, node.frequency, node.residency, node.history, bool(node.inputs)) != (
            PERLIN15, "1.0.0", "initialization", "logical", None, False):
        raise ValueError("perlin15 requires an input-free initialization/logical v1 source")
    if set(node.params) != set(FIELDS):
        raise ValueError("perlin15 requires exactly its declared scalar fields")
    args = {}
    for key, (kind, lo, hi) in FIELDS.items():
        raw = node.params[key]
        lexer = _INT if kind == "int" else _DECIMAL
        if len(raw) != 1 or lexer.fullmatch(raw[0]) is None:
            raise ValueError(f"perlin15 {key} requires one ASCII decimal {kind}")
        word = raw[0]
        if kind == "int":
            mag = word.lstrip("+-").lstrip("0") or "0"
            if len(mag) > 4:
                raise ValueError(f"perlin15 {key} is outside [{lo},{hi}]")
            v = int(mag) * (-1 if word.startswith("-") else 1)
        else:
            v = float(word)
            if v == 0.0 and any(c in "123456789" for c in re.split("[eE]", word)[0]):
                raise ValueError(f"perlin15 {key} underflows before binary32 admission")
        if not lo <= v <= hi:
            raise ValueError(f"perlin15 {key} is outside [{lo},{hi}]")
        if kind == "float":
            narrowed = f32(v)
            if v != 0 and abs(narrowed) < 2**-126:
                raise ValueError(f"perlin15 {key} requires zero or normal binary32")
            v = narrowed if narrowed else 0.0
        args[key] = v
    w, h = args["width"], args["height"]
    if (w & (w-1)) or (h & (h-1)):
        raise ValueError("perlin15 extents must be powers of two")
    if args["frequency"] + args["octaves"] - 1 > min(8, w.bit_length()-1, h.bit_length()-1):
        raise ValueError("perlin15 last octave exceeds the closed cell grid")
    return Perlin(*(args[k] for k in ("width", "height", "frequency", "octaves", "seed",
                                      "fadeoff", "amplitude", "gamma")),
                  *(tuple(args[f"{end}_{axis}"] for axis in "rgba") for end in ("low", "high")))


def quintic(value):
    t = f32(value)
    return f32(f32(f32(t*t)*t)*f32(10 + f32(t*f32(f32(6*t) - 15))))


@lru_cache(maxsize=32)
def gamma_table(exponent):
    with localcontext(Context(prec=80, rounding=ROUND_HALF_EVEN)):
        e = Decimal.from_float(exponent)
        return (0, *(2 * min(32767, int(((Decimal(i)/1024)**e)*32768))
                     for i in range(1, 1024)), 65534)


def x_weights(recipe):
    base = recipe.width >> recipe.frequency
    return tuple(round(f32(quintic(j/base)*16384)) for j in range(base))


def octave_weights(recipe):
    weights, scale = [], 1.0
    for _ in range(recipe.octaves):
        weights.append(round(f32(scale*16384)))
        scale = f32(scale*recipe.fadeoff)
    return tuple(weights)


def clip15(value):
    return min(32767, max(0, value))


def signed_scale(n, amp):
    mag = abs(n)
    low = (mag & 65535) * amp
    q = (mag >> 16) * amp + (low >> 16)
    return -q - int(bool(low & 65535)) if n < 0 else q


def interpolate_gamma(values, index):
    j, frac = index >> 5, index & 31
    return values[j] + (((values[j+1] - values[j])*frac) >> 5)


def _codes(values, lanes_per_word, bits):
    mask = (1 << bits) - 1
    return tuple(sum((v & mask) << (bits*j) for j,v in enumerate(values[i:i+lanes_per_word]))
                 for i in range(0, len(values), lanes_per_word))


def packed_tables(recipe):
    perm, gradients = tables()
    order = _codes(perm, 4, 8)
    pairs = tuple((int(x*32768)&65535) | ((int(y*32768)&65535)<<16) for x,y in gradients)
    poly = _codes(x_weights(recipe), 2, 16)
    gamma = _codes(gamma_table(recipe.gamma), 2, 16)
    if len(order)+len(pairs)+len(poly)+len(gamma) > MAX_PERLIN_WORDS:
        raise ValueError("perlin15 derived table cap exceeded")
    return order, pairs, poly, gamma


def reference_texel(recipe, x, y):
    """Fixed-row source-model trace for a single in-range lattice texel."""
    if not (0 <= x < recipe.width and 0 <= y < recipe.height):
        raise ValueError("perlin15 point is outside its lattice")
    perm, gradients = tables()
    poly = x_weights(recipe)
    shift_x, shift_y = 17-recipe.width.bit_length(), 17-recipe.height.bit_length()
    incoming = []
    acc = 0

    def axis(a, b, q, y0, y1):
        return f32(a[0]+f32(f32(b[0]-a[0])*q)), f32(f32(a[1]*y0)+f32(b[1]*y1))

    for k, scale in enumerate(octave_weights(recipe)):
        i = recipe.frequency + k
        mask = (1 << i) - 1
        px, py = x << (shift_x+i), y << (shift_y+i)
        vx, vy = (px >> 16) & mask, (py >> 16) & mask
        vx1, vy1 = (vx+1) & mask, (vy+1) & mask
        p0, p1 = perm[vy ^ recipe.seed], perm[vy1 ^ recipe.seed]
        t, dtx = (py & 65535)/65536, 1 << (shift_x+i)
        q = quintic(t)
        y0, y1 = f32(t*f32(1-q)), f32(f32(t-1)*q)
        h0, v0 = axis(gradients[perm[vx+p0]], gradients[perm[vx+p1]], q, y0,y1)
        h1, v1 = axis(gradients[perm[vx1+p0]], gradients[perm[vx1+p1]], q, y0,y1)
        xg = x & ((recipe.width >> i)-1)
        a = round(f32(v0*65536)) + xg*round(f32(h0*dtx))
        b = round(f32(f32(v1-h1)*65536)) + xg*round(f32(h1*dtx))
        n = a + (((b-a)*poly[xg << k]) >> 14)
        incoming.append(n)
        acc += (n*scale) >> 14
    index = clip15(signed_scale(acc, round(f32(recipe.amplitude*16384)))+16384)
    t = interpolate_gamma(gamma_table(recipe.gamma), index) >> 1
    inv = min(32767,32768-t)
    def expand(b):
        return (b<<7)|(b>>1)

    rgba = tuple(2*((expand(a)*inv>>16)+(expand(b)*t>>16)) for a,b in zip(recipe.low,recipe.high,strict=True))
    return rgba, index, tuple(incoming)


def saturated_add(left, right):
    return tuple(min(32767,a+b) for a,b in zip(left,right,strict=True))


_HLSL = """
uint Perlin15Permutation(uint i){
    return (Perlin15Order[i>>2u]>>(8u*(i&3u)))&255u;
}
uint Perlin15Word(uint bits,uint i){
    return (bits>>(16u*(i&1u)))&65535u;
}
float2 Perlin15Gradient(uint i){
    uint p=Perlin15Pairs[i];
    int2 pair=int2(int(p<<16u)>>16,int(p)>>16);
    return float2(pair)/32768.0;
}
float Perlin15Quintic(float t){
    precise float t2=t*t;
    precise float t3=t2*t;
    precise float t6=6.0*t;
    precise float inner=t6-15.0;
    precise float outer=t*inner;
    precise float shape=10.0+outer;
    precise float result=t3*shape;
    return result;
}
int2 Perlin15Row(float2 a,float2 b,float q,float y0,float y1,int dtx){
    precise float dx=b.x-a.x;
    precise float blend=dx*q;
    precise float h=a.x+blend;
    precise float v0=a.y*y0;
    precise float v1=b.y*y1;
    precise float v=v0+v1;
    precise float scaled=h*float(dtx);
    return int2(int(round(v*65536.0)),int(round(scaled)));
}
int Perlin15SignedScale(int value,uint amp){
    uint mag=uint(abs(value));
    uint low=(mag&65535u)*amp;
    uint q=(mag>>16u)*amp+(low>>16u);
    return value<0?-int(q)-int((low&65535u)!=0u):int(q);
}
int Perlin15Gamma(uint index){
    uint j=index>>5u;
    int a=int(Perlin15Word(Perlin15Curve[j>>1u],j));
    int b=int(Perlin15Word(Perlin15Curve[(j+1u)>>1u],j+1u));
    return a+(((b-a)*int(index&31u))>>5);
}
"""


def hlsl(recipe):
    from nw06_raster_shaders import array, f, u

    order,pairs,poly,gamma = packed_tables(recipe)
    arrays = "".join(array("uint", "Perlin15"+name, (f"{j}u" for j in words))
                     for name,words in (("Order",order),("Pairs",pairs),("Poly",poly),("Curve",gamma)))
    shift_x,shift_y = 17-recipe.width.bit_length(),17-recipe.height.bit_length()
    amplitude = round(f32(recipe.amplitude*16384))
    low,high = (u(tuple((b<<7)|(b>>1) for b in fields)) for fields in (recipe.low,recipe.high))
    # Each invocation reconstructs the source row's once-rounded Q16
    # recurrence at its own lattice point, so no extra image/bank is needed.
    return arrays + _HLSL + f"""
uint4 Perlin15Work(uint2 p){{
    int sum=0;
    precise float weight=1.0;
    [loop]for(uint k=0u;k<{recipe.octaves}u;++k){{
        uint i={recipe.frequency}u+k;
        uint mask=(1u<<i)-1u;
        uint2 coordinate=p<<uint2({shift_x}u+i,{shift_y}u+i);
        uint2 cell=(coordinate>>16u)&mask;
        uint2 next=(cell+1u)&mask;
        uint yA=Perlin15Permutation(cell.y^{recipe.seed}u);
        uint yB=Perlin15Permutation(next.y^{recipe.seed}u);
        float2 g00=Perlin15Gradient(Perlin15Permutation(cell.x+yA));
        float2 g01=Perlin15Gradient(Perlin15Permutation(next.x+yA));
        float2 g10=Perlin15Gradient(Perlin15Permutation(cell.x+yB));
        float2 g11=Perlin15Gradient(Perlin15Permutation(next.x+yB));
        precise float t=float(coordinate.y&65535u)/65536.0;
        precise float q=Perlin15Quintic(t);
        precise float oneMinus=1.0-q;
        precise float minusOne=t-1.0;
        precise float y0=t*oneMinus;
        precise float y1=minusOne*q;
        int dtx=1<<({shift_x}u+i);
        int2 ra=Perlin15Row(g00,g10,q,y0,y1,dtx);
        precise float dd=g11.x-g01.x;
        precise float tmp=dd*q;
        precise float h1=g01.x+tmp;
        precise float v01=g01.y*y0;
        precise float v11=g11.y*y1;
        precise float v1=v01+v11;
        precise float baseB=v1-h1;
        precise float scaledB=h1*float(dtx);
        int b0=int(round(baseB*65536.0));
        int bd=int(round(scaledB));
        int xg=int(p.x&(({recipe.width}u>>i)-1u));
        uint polyIndex=uint(xg)<<k;
        int qi=int(Perlin15Word(Perlin15Poly[polyIndex>>1u],polyIndex));
        int a=ra.x+xg*ra.y;
        int b=b0+xg*bd;
        int nn=a+(((b-a)*qi)>>14);
        precise float scaledWeight=weight*16384.0;
        sum+=(nn*int(round(scaledWeight)))>>14;
        weight=weight*{f(recipe.fadeoff)};
    }}
    uint index=uint(clamp(Perlin15SignedScale(sum,{amplitude}u)+16384,0,32767));
    uint t=uint(Perlin15Gamma(index))>>1u;
    uint inv=min(32768u-t,32767u);
    return 2u*((({low}*inv)>>16u)+(({high}*t)>>16u));
}}
"""
