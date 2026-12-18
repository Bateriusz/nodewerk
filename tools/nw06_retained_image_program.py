"""Bounded packed15 image programs for retained composition INIT."""
from dataclasses import dataclass
from fractions import Fraction
import struct

from nw06_multipart import transform
from nw06_raster import integer, object_exact
from nw06_retained_procedural_numeric import bounded_vector, sincos
from nw06_retained_scalar_curve import stage

TYPE = "retained_image_program_v1"
RESOURCE_NAME = "retained_image_recipe"
SLOT = 18
MAGIC = 0x31495052
VERSION = 1
HEADER = struct.Struct("<12I")
GLOW = struct.Struct("<11I")
REPEAT = struct.Struct("<9I")
AFFINE = struct.Struct("<6I")
MAX_STAGES = 147
MAX_REPEATS = 67
MAX_GLOWS = 16
A, B, IMAGE = 6, 7, 8


@dataclass(frozen=True)
class Glow:
    center: tuple
    radius: tuple
    half_size: tuple
    color: int
    alpha: float
    power: float
    wrap: int


@dataclass(frozen=True)
class Repeat:
    affine: tuple
    count: int
    tint: int
    fade: int


@dataclass(frozen=True)
class ImageProgram:
    width: int
    height: int
    base: int
    glows: tuple
    repeat: Repeat | None
    final_affine: tuple | None

    @property
    def extent(self):
        return self.width, self.height


def _color(raw):
    if type(raw) not in (list, tuple) or len(raw) != 4:
        raise ValueError("channels15@4 requires four RGBA8 lanes")
    return sum(integer(lane, 0, 255, "image color") << (8 * i) for i, lane in enumerate(raw))


def _rgba(word):
    return [(word >> (8 * i)) & 255 for i in range(4)]


def _power_of_two(value, label):
    n = integer(value, 2, 1024, label)
    if n & (n - 1):
        raise ValueError("channels15@4 requires a power-of-two extent")
    return n


def read(raw):
    object_exact(raw, ("width", "height", "base_rgba8", "glows", "transform_mul", "final_affine"), "image program")
    width, height = (_power_of_two(raw[key], key) for key in ("width", "height"))
    if width != height or type(raw["glows"]) is not list or not 1 <= len(raw["glows"]) <= MAX_GLOWS:
        raise ValueError("channels15@4 requires a square image with a bounded glow list")
    glows = []
    for row in raw["glows"]:
        object_exact(row, ("center", "radius", "half_size", "rgba8", "alpha", "power", "wrap"), "ordered glow")
        alpha, = bounded_vector((row["alpha"],), 1, 0, 1, "glow alpha")
        power, = bounded_vector((row["power"],), 1, 0, 4, "glow power")
        glows.append(Glow(bounded_vector(row["center"], 2, -2, 2, "glow center"),
                          bounded_vector(row["radius"], 2, 0, 2, "glow radius"),
                          bounded_vector(row["half_size"], 2, 0, 2, "glow half size"),
                          _color(row["rgba8"]), alpha, power, integer(row["wrap"], 0, 2, "glow wrap")))
    repeat = None
    if row := raw["transform_mul"]:
        object_exact(row, ("affine", "count", "tint_rgba8", "fade_rgba8"), "ordered transform multiply")
        repeat = Repeat(transform(row["affine"]), integer(row["count"], 1, MAX_REPEATS, "image repeat count"),
                        _color(row["tint_rgba8"]), _color(row["fade_rgba8"]))
    elif raw["transform_mul"] is not None:
        raise ValueError("empty transform multiply must be null")
    affine = None if raw["final_affine"] is None else transform(raw["final_affine"])
    program = ImageProgram(width, height, _color(raw["base_rgba8"]), tuple(glows), repeat, affine)
    if sum(1 for _ in schedule(program)) > MAX_STAGES:
        raise ValueError("channels15@4 generated stage limit")
    return program


def _float_words(values):
    return struct.unpack("<" + "I" * len(values), struct.pack("<" + "f" * len(values), *values))


def _floats(words):
    return struct.unpack("<" + "f" * len(words), struct.pack("<" + "I" * len(words), *words))


def payload(program, owner, ordinal):
    integer(owner, 1, 0xffffffff, "image program owner")
    integer(ordinal, 0, 7, "image program ordinal")
    mult, affine = program.repeat, program.final_affine
    data = HEADER.pack(MAGIC, VERSION, owner, ordinal, program.width, program.height, program.base,
                       len(program.glows), int(mult is not None), int(affine is not None), 0, 0)
    for row in program.glows:
        data += GLOW.pack(*_float_words((*row.center, *row.radius, *row.half_size,
                                      row.alpha, row.power)), row.color, row.wrap, 0)
    if mult is not None:
        data += REPEAT.pack(*_float_words(mult.affine[:5]), mult.affine[5], mult.count, mult.tint, mult.fade)
    if affine is not None:
        data += AFFINE.pack(*_float_words(affine[:5]), affine[5])
    return data


def decode(data):
    if len(data) < HEADER.size:
        raise ValueError("retained image program header")
    magic, version, owner, ordinal, width, height, base, n, has_repeat, has_final, r0, r1 = HEADER.unpack_from(data)
    if ((magic, version) != (MAGIC, VERSION) or not owner or ordinal >= 8 or r0 or r1
            or not 1 <= n <= MAX_GLOWS or max(has_repeat, has_final) > 1
            or len(data) != HEADER.size + GLOW.size*n + REPEAT.size*has_repeat + AFFINE.size*has_final):
        raise ValueError("retained image program controls or byte count")
    rows, at = [], HEADER.size
    for _ in range(n):
        words = GLOW.unpack_from(data, at)
        at += GLOW.size
        if words[-1]:
            raise ValueError("retained image program reserved glow word")
        center_x, center_y, radius_x, radius_y, half_x, half_y, alpha, power = _floats(words[:8])
        rows.append(dict(center=(center_x, center_y), radius=(radius_x, radius_y), half_size=(half_x, half_y),
                         rgba8=_rgba(words[8]), alpha=alpha, power=power, wrap=words[9]))
    mult = affine = None
    if has_repeat:
        words = REPEAT.unpack_from(data, at)
        at += REPEAT.size
        mult = dict(affine=[*_floats(words[:5]), words[5]], count=words[6],
                    tint_rgba8=_rgba(words[7]), fade_rgba8=_rgba(words[8]))
    if has_final:
        words = AFFINE.unpack_from(data, at)
        affine = [*_floats(words[:5]), words[5]]
    program = read(dict(width=width, height=height, base_rgba8=_rgba(base), glows=rows,
                        transform_mul=mult, final_affine=affine))
    if payload(program, owner, ordinal) != data:
        raise ValueError("retained image program is not canonical")
    return owner, ordinal, program


def relocate(data, resource_ids):
    owner, ordinal, program = decode(data)
    return payload(program, resource_ids[owner], ordinal)


def _root_f32(value, count):
    """Nearest-even binary32 positive nth root without host pow differences."""
    value = Fraction(value)
    lower, upper = 0x3e800000, 0x40000000
    while lower < upper:
        middle = (lower + upper) // 2
        a, b = map(Fraction, _floats((middle, middle+1)))
        boundary = ((a+b)/2) ** count
        if value > boundary or (value == boundary and middle & 1):
            lower = middle+1
        else:
            upper = middle
    return _floats((lower,))[0]


def repeat_affines(recipe):
    angle, sx, sy, tx, ty, border = recipe.affine
    n = recipe.count
    angle = stage(angle/n)
    tx, ty = (stage(stage(x-.5)/n) for x in (tx, ty))
    dx, dy = (stage(stage(_root_f32(abs(x), n) * (-1 if x < 0 else 1))-1.) for x in (sx, sy))
    for k in range(1, n+1):
        yield (stage(angle*k), stage(stage(dx*k)+1.), stage(stage(dy*k)+1.),
               stage(stage(tx*k)+.5), stage(stage(ty*k)+.5), border)


def fixed_affine(row, size):
    angle, sx, sy, tx, ty, border = row
    if min(abs(sx), abs(sy)) < .25:
        raise ValueError("channels15@4 copy scale becomes singular")
    sn, cs = sincos(angle)
    a, b, d, e = (round(stage(stage(x*65536)/s)) for x, s in ((cs, sx), (sn, sx), (-sn, sy), (cs, sy)))
    origin = tuple(round(stage(stage(stage(t*size)*65536)-stage((size*p+size*q)/2)))
                   for t, p, q in ((tx, a, d), (ty, b, e)))
    if any(max(abs(offset), abs(first*size+offset), abs(second*size+offset),
               abs((first+second)*size+offset)) >= 2**31
           for first, second, offset in ((a, d, origin[0]), (b, e, origin[1]))):
        raise ValueError("channels15@4 affine address arithmetic exceeds signed 32 bits")
    return a, b, d, e, *origin, border


def schedule(program):
    yield "glow", A, A
    live = A
    if program.repeat:
        yield "seed", A, B
        for affine in repeat_affines(program.repeat):
            fixed_affine(affine, program.width)
            if program.repeat.fade != 0xffffffff:
                yield "fade", A, A
            yield "add_copy", A, B
        live = B
    if program.final_affine:
        fixed_affine(program.final_affine, program.width)
        yield "affine", live, 13-live
        live = 13-live
    yield "store", live, 13-live
    live = 13-live
    for _ in range(program.width.bit_length()-1):
        yield "mip", live, 13-live
        live = 13-live


def stage_roles(program):
    labels={"glow":"Glow","seed":"Seed","fade":"Fade","add_copy":"Copy","affine":"Affine","store":"Store","mip":"Mip"}
    width=program.width
    for operation,_,_ in schedule(program):
        if operation=="mip":
            width//=2
        yield "RetainedImageProgram"+labels[operation]+"CS",width*width


def _glow_centers(glow):
    rx, ry = glow.radius
    sx, sy = glow.half_size

    def positioned(x, y, wrap):
        if wrap == 1:
            if stage(stage(x+rx)+sx) > 1:
                yield from positioned(stage(x-1), y, 2)
            if stage(stage(x-rx)-sx) < 0:
                yield from positioned(stage(x+1), y, 2)
        if wrap:
            if stage(stage(y+ry)+sy) > 1:
                yield x, stage(y-1)
            if stage(stage(y-ry)-sy) < 0:
                yield x, stage(y+1)
        yield x, y

    yield from positioned(*glow.center, glow.wrap)


def _rgba15(word):
    return "uint4(" + ",".join(f"{(c << 7) | (c >> 1)}u" for c in _rgba(word)) + ")"


def _write(name):
    return f"uint2 packed=Pack15(result);{name}[2u*i]=packed.x;{name}[2u*i+1u]=packed.y;"


def _read(name, index="i"):
    return f"Decode15(uint2({name}[2u*({index})],{name}[2u*({index})+1u]))"


def _sample_hlsl(slot, size, row):
    from nw06_multipart_images import LERP15, PACK, declaration

    a,b,d,e,x,y,border = fixed_affine(row, size)
    if border:
        sample_position = f"q=clamp(q,0,{size*65536-1});"
        address = f"int2 address=clamp(p,0,{size-1});"
    else:
        sample_position = f"q=q&{size*65536-1};"
        address = f"int2 address=p&{size-1};"
    helpers = declaration(slot, "Src") + PACK + LERP15 + f"""
uint4 WorkAt(int2 p){{
    {address}
    uint index=uint(address.x+address.y*{size});
    return {_read("Src", "index")};
}}
uint4 AffineSample(int2 pixel){{
    int2 q=int2({a},{b})*pixel.x+int2({d},{e})*pixel.y+int2({x},{y});
    {sample_position}
    int2 p=q>>16;int2 r=q&65535;
    int4 top=Interpolate15(WorkAt(p),WorkAt(p+int2(1,0)),r.x);
    int4 bottom=Interpolate15(WorkAt(p+int2(0,1)),WorkAt(p+int2(1,1)),r.x);
    return uint4(clamp(Interpolate15(top,bottom,r.y),0,32767));
}}
"""
    return helpers


def stages(program):
    """Fixed root u6/u7/u8. Each emitted stage has a sealed logical bank role."""
    from nw06_multipart_images import GLOW_COLOR, PACK, declaration, make_stage, shader
    from nw06_raster_shaders import f, v

    size = program.extent

    def emit(entry, shape, body, helpers):
        return make_stage(entry, (A, B, IMAGE), shape[0]*shape[1], shader(entry, shape, body, helpers))

    lines = [f"uint4 result={_rgba15(program.base)};"]
    for row in program.glows:
        for center in _glow_centers(row):
            lines.append(f"result=GlowColor(result,{_rgba15(row.color)},pixel,float2({size[0]},{size[1]}),"
                         f"{v(center)},{v(row.radius)},{v(row.half_size)},{f(row.alpha)},{f(row.power)});")
    yield emit("RetainedImageProgramGlowCS", size, "\n".join((*lines, _write("Out"))),
               declaration(A, "Out")+PACK+GLOW_COLOR)
    live = A
    if mult := program.repeat:
        yield emit("RetainedImageProgramSeedCS", size,
                   f"uint4 result=2u*(({_read('AccumSource')}*{_rgba15(mult.tint)})>>16);"
                   +_write("AccumSource")+"Accum[2u*i]=packed.x;Accum[2u*i+1u]=packed.y;",
                   declaration(A, "AccumSource")+declaration(B, "Accum")+PACK)
        for affine in repeat_affines(mult):
            if mult.fade != 0xffffffff:
                yield emit("RetainedImageProgramFadeCS", size,
                           f"uint4 result=2u*(({_read('Work')}*{_rgba15(mult.fade)})>>16);"+_write("Work"),
                           declaration(A, "Work")+PACK)
            yield emit("RetainedImageProgramCopyCS", size,
                       f"uint4 result=min(32767u, {_read('Accum')}+AffineSample(pixel));"+_write("Accum"),
                       _sample_hlsl(A, size[0], affine)+declaration(B, "Accum"))
        live = B
    if program.final_affine:
        yield emit("RetainedImageProgramAffineCS", size, "uint4 result=AffineSample(pixel);"+_write("Out"),
                   _sample_hlsl(live, size[0], program.final_affine)+declaration(13-live, "Out"))
        live = 13-live
    yield emit("RetainedImageProgramStoreCS", size, f"uint4 result={_read('Src')};"+_write("Dst")+"Image[i]=Pack8(result>>7);",
               declaration(live, "Src")+declaration(13-live,"Dst")+declaration(IMAGE,"Image")+PACK)
    prev, offset, live = size[0], 0, 13-live
    while prev > 1:
        current, current_offset = prev//2, offset + prev**2
        neighbors = []
        for x,y in ((0,0),(1,0),(0,1),(1,1)):
            neighbors.append(_read("Src", f"uint(2*pixel.x+{x}+(2*pixel.y+{y})*{prev})"))
        body = "uint4 result=(2u+"+"+".join(neighbors)+")>>2;"
        yield emit("RetainedImageProgramMipCS", (current,current),
                   body+_write("Dst")+f"Image[{current_offset}u+i]=Pack8(result>>7);",
                   declaration(live,"Src")+declaration(13-live,"Dst")+declaration(IMAGE,"Image")+PACK)
        prev, offset, live = current, current_offset, 13-live
