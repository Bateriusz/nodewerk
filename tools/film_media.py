"""Opt-in bounded primary-ray media for ordinary procedural films."""
from dataclasses import dataclass
from hashlib import sha256
import math
from pathlib import Path
import struct

from film_wire_numeric import FLOAT32_MAX, FLOAT32_NORMAL_MIN, fp32

from film_media_wire import (COORD_LIMIT, HEADER, MAGIC, NOISE_COORD_LIMIT, RECORD,
                             TICK_RATE, shape_resolution, valid_tail)

_VOLUME_KEYS = {"id", "kind", "center", "axis", "inner_radius", "outer_radius",
                "half_height", "density", "absorption", "emission"}


@dataclass(frozen=True)
class Volume:
    center: tuple
    axis: tuple
    inner: float
    outer: float
    height: float
    density: float
    absorption: float
    emission: tuple
    frequency: float
    strength: float
    advection: tuple
    seed: int

    def bytes(self):
        return RECORD.pack(*self.center, *self.axis, self.inner, self.outer,
                           self.height, self.density, self.absorption,
                           *self.emission, self.frequency, self.strength,
                           *self.advection, self.seed)


# Author the coefficients once; Common gets these exact binary32 bits.
_LUMA32 = tuple(map(fp32,(.2126,.7152,.0722)))


def _optical_f32(value):
    """The opt-in postprocess operates on rounded normal binary32 or +0."""
    value=fp32(value)
    return value if abs(value)>=FLOAT32_NORMAL_MIN else 0.


def _bloom_tap(rgb, threshold):
    values=tuple(map(_optical_f32,rgb))
    r,g,b=(_optical_f32(a*k) for a,k in zip(values,_LUMA32,strict=True))
    luma=_optical_f32(_optical_f32(r+g)+b)
    weight=_optical_f32(max(luma,threshold)-threshold)
    return tuple(_optical_f32(value*weight) for value in values)


def signed_bloom_correction(total, count, gain):
    """Use one rounded normal-or-zero intermediate, then the safe final order."""
    total,gain=map(_optical_f32,(total,gain))
    cutoff=count*FLOAT32_NORMAL_MIN
    if abs(gain)<=1. or abs(total)<cutoff:
        # A small gain may put even a normal mean near the final boundary.
        # Apply it before the exact divide. A large gain can recover a tiny
        # mean; the admitted small-sum first product is bounded.
        product=_optical_f32(total*gain)
        return _wide_mean(_wide_float(product),count)
    # A large gain cannot subsequently make this normal mean subnormal.
    mean=_wide_mean(_wide_float(total),count)
    return _optical_f32(mean*gain)


def _bloom_combine(base, total, count, gain):
    return _optical_f32(_optical_f32(base)+signed_bloom_correction(total,count,gain))


def _reference_tone(color, exposure, inverse_gamma):
    exposed=_optical_f32(max(0.,_optical_f32(color))*exposure)
    denominator=_optical_f32(1.+exposed)
    mapped=_optical_f32(exposed/denominator)
    if not mapped:
        return 0.
    log=_optical_f32(math.log2(mapped))
    power=_optical_f32(log*inverse_gamma)
    return _optical_f32(2.**power)


@dataclass(frozen=True)
class OutputEffects:
    bloom_radius: int
    bloom_threshold: float
    bloom_gain: float
    tone_enabled: bool
    tone_exposure: float
    tone_gamma: float

    @classmethod
    def from_settings(cls, settings):
        effects = settings.get("effects", {})
        bloom = effects.get("bloom", {})
        tone = effects.get("tonemap", {})
        gamma = _number(tone.get("gamma", 2.2), "tone gamma")
        _require(tone.get("operator", "reinhard") == "reinhard" and .1 <= gamma <= 5,
                 "Common tone mapping requires Reinhard and gamma in [0.1,5]")
        return cls(bloom.get("radius", 0), _number(bloom.get("threshold", 1), "bloom threshold"),
                   _number(bloom.get("intensity", 0), "bloom gain"), "tonemap" in effects,
                   _number(tone.get("exposure", 1), "tone exposure"), gamma)

    def apply_reference(self, image: list[float], width: int, height: int) -> list[float]:
        """Match Common's signed raw RGB postprocess, leaving opaque alpha alone."""
        if not self.bloom_gain and not self.tone_enabled:
            return image
        result = image.copy()
        if self.bloom_gain:
            taps = [_bloom_tap(image[i:i+3],self.bloom_threshold) for i in range(0,len(image),4)]
            radius = self.bloom_radius
            for y in range(height):
                top, bottom = max(0, y-radius), min(height, y+radius+1)
                for x in range(width):
                    left, right = max(0, x-radius), min(width, x+radius+1)
                    rgb = [0., 0., 0.]
                    for row in range(top, bottom):
                        for col in range(left, right):
                            for c, v in enumerate(taps[row*width+col]):
                                rgb[c] = _optical_f32(rgb[c]+v)
                    count = (bottom-top)*(right-left)
                    i = 4*(y*width+x)
                    for c, v in enumerate(rgb):
                        result[i+c] = _bloom_combine(result[i+c],v,count,self.bloom_gain)
        if self.tone_enabled:
            reciprocal = _optical_f32(1. / self.tone_gamma)
            for i in range(0, len(result), 4):
                for c in range(3):
                    result[i+c] = _reference_tone(result[i+c],self.tone_exposure,reciprocal)
        return result


@dataclass(frozen=True)
class Media:
    step: float
    volumes: tuple[Volume, ...]
    max_cells: int
    distance: float
    duration: int
    effects: OutputEffects | None = None

    @property
    def size(self):
        return HEADER.size + RECORD.size * len(self.volumes)

    def wire(self):
        return HEADER.pack(MAGIC, len(self.volumes), self.step, self.distance, self.duration, self.max_cells) + b"".join(
            v.bytes() for v in self.volumes)


def _require(condition, explanation):
    if not condition:
        raise ValueError(f"film media: {explanation}")


def _number(value, name):
    _require(type(value) in (int, float), f"{name} must be a finite binary32 number")
    try:
        # Treat signed zero and hardware flush-to-zero consistently.
        x = fp32(value)
    except (OverflowError, struct.error):
        raise ValueError(f"film media: {name} must be a finite binary32 number") from None
    _require(math.isfinite(x), f"{name} must be a finite binary32 number")
    return x if abs(x) >= FLOAT32_NORMAL_MIN else 0.


def optical_miss(rgb):
    return tuple(_number(value,"miss radiance") for value in rgb)


def _vector(value, name):
    _require(isinstance(value, list) and len(value) == 3, f"{name} must have three components")
    return tuple(_number(x, name) for x in value)


def _positive(value, name, *, allow_zero=False):
    x = _number(value, name)
    _require(x >= 0 if allow_zero else x > 0, f"{name} must be {'nonnegative' if allow_zero else 'positive'}")
    return x


def compile_media(settings, scene, dispatch, emitter, feedback):
    if "media" not in settings:
        return None
    doc = settings["media"]
    _require(isinstance(doc, dict) and set(doc) == {"volumes", "step_m"}
             and isinstance(doc["volumes"], list), "expected an ordered volumes list and step_m")
    step = _positive(doc["step_m"], "step_m")
    if not doc["volumes"]:
        return None
    _require(dispatch.profile == "production-v1" and "analytic_surfaces" not in settings
             and emitter is None and feedback is None,
             "nonempty media uses ordinary production-v1, without analytic surfaces, particle emitters or History")
    distance = fp32(settings["rendering"]["max_distance"])
    durations = scene.duration_ticks / TICK_RATE
    eyes = max(abs(x) for shot in scene.shots
               for p in ([shot.position] + ([k.value for k in shot.position_track.keys] if shot.position_track else []))
               for x in p)
    _require(eyes + distance <= COORD_LIMIT, "camera and distance overflow binary32 intersection arithmetic; normalize scene units")
    # Use integer-indexed segment cells, but ensure nearby centers remain
    # distinguishable at the longest legal depth under binary32 rounding.
    _require(step >= distance * 2.0**-21,
             "step_m is below binary32 resolution at max_distance")
    volumes = []
    ids = set()
    for raw in doc["volumes"]:
        _require(isinstance(raw, dict) and set(raw) in (_VOLUME_KEYS, _VOLUME_KEYS | {"noise"}),
                 "each volume needs the tapered annulus fields and optionally noise")
        ident = raw["id"]
        _require(isinstance(ident, str) and ident and ident not in ids, "volume IDs must be distinct nonempty strings")
        ids.add(ident)
        _require(raw["kind"] == "tapered_annulus", "unknown volume kind")
        center = _vector(raw["center"], "center")
        axis = _vector(raw["axis"], "axis")
        axis_len = math.hypot(*axis)
        _require(axis_len > 0, "axis cannot be zero")
        axis = tuple(_number(x / axis_len, "normalized axis") for x in axis)
        inner = _positive(raw["inner_radius"], "inner_radius", allow_zero=True)
        outer = _positive(raw["outer_radius"], "outer_radius")
        height = _positive(raw["half_height"], "half_height")
        _require(0 <= inner < outer and outer - inner >= math.ldexp(outer, -21)
                 and min(outer, height) >= 2.0**-60 and max(outer, height, *map(abs, center)) <= COORD_LIMIT,
                 "annular radii, thickness or center cannot be represented safely in binary32")
        density = _positive(raw["density"], "density", allow_zero=True)
        absorption = _positive(raw["absorption"], "absorption", allow_zero=True)
        emission = _vector(raw["emission"], "emission")
        _require(min(emission) >= 0, "emission must be nonnegative linear RGB")
        freq, strength, advection = 0., 0., (0., 0., 0.)
        if "noise" in raw:
            noise = raw["noise"]
            _require(isinstance(noise, dict) and set(noise) == {"frequency", "strength", "advection"},
                     "noise needs frequency, strength and advection")
            freq = _positive(noise["frequency"], "noise.frequency")
            strength = _positive(noise["strength"], "noise.strength", allow_zero=True)
            advection = _vector(noise["advection"], "noise.advection")
            _require(strength <= 1, "noise.strength must be in [0,1]")
            # Noise uses a signed integer lattice and two spatial octaves.
            # Charge the full local cylinder radius and the action-time drift.
            _require(3 * freq * (math.hypot(outer, height) + durations * max(map(abs, advection)))
                     <= NOISE_COORD_LIMIT, "noise lattice exceeds binary32 integer-cell resolution; rescale frequency or drift")
            _require(durations * max(map(abs, advection)) <= COORD_LIMIT, "advection overflows safe coordinates")
        if density and (absorption or any(emission)):
            resolution = shape_resolution(center, outer, height, distance)
            _require(min(outer-inner, height) >= resolution and (inner == 0. or inner >= resolution),
                     "annular width, hole or half-height is below binary32 ray interval resolution; "
                     "normalize scene units/coordinates or enlarge the actual volume")
            seed = int.from_bytes(sha256(ident.encode("utf-8")).digest()[:4], "little")
            volumes.append(Volume(center, axis, inner, outer, height, density, absorption,
                                  emission, freq, strength, advection, seed))
    if not volumes:
        return None
    # Check the arithmetic, not an arbitrary HDR or object count limit.
    _require(max(1., distance) * math.fsum(v.density * max(v.absorption, *v.emission) for v in volumes)
             <= FLOAT32_MAX / 16, "density/coefficient product overflows integrated binary32 radiance")
    # There are at most four boundaries per annulus. Each occupied subsegment
    # contributes one ceil rounding, in addition to the occupied distance.
    # Charge all finite depth, not a numerically delicate tangent estimate.
    max_cells = math.ceil(distance / step * (1. + 2.0**-20)) + 4 * len(volumes)
    _require(max_cells <= 0xfffffffe, "step proof cannot be represented by the native loop")
    need = Media(step, tuple(volumes), max_cells, distance, scene.duration_ticks, OutputEffects.from_settings(settings))
    _validate_radiance(settings, scene, need)
    return need


def shader_literal(value):
    """Emit the exact bits of an admitted binary32 control, without decimal round-trip."""
    bits, = struct.unpack("<I", struct.pack("<f", value))
    return f"asfloat(0x{bits:08x}u)"


def _validate_radiance(settings, scene, medium):
    """Admit only representable stock Common shader intermediates for new media."""
    limit = FLOAT32_MAX / 16
    def bound(values, stage):
        values = tuple(values)
        _require(all(math.isfinite(x) and x <= limit for x in values),
                 f"{stage} exceeds the finite binary32 radiance envelope; "
                 "reduce emission, active lighting, bloom support/gain or exposure")
        return values

    def magnitude(x, name):
        return max(abs(float(x)), abs(_number(x, name)))

    rendering = settings["rendering"]
    miss = [magnitude(x, "miss radiance")+.22 for x in rendering["miss_radiance"]]
    colors = [tuple(magnitude(x, "light color") for x in l.color) for l in scene.lights.values()]
    intensity = [magnitude(l.intensity, "light intensity") for l in scene.lights.values()]
    upper = list(miss)
    used = {o.material for o in scene.objects.values()}
    for material_id in used:
        m = scene.materials[material_id]
        base = tuple(magnitude(x, "opaque base color") for x in m.base_color[:3])
        emission = tuple(magnitude(x, "opaque emission") for x in m.emission)
        specular = magnitude(m.specular, "opaque specular")*(.25+magnitude(m.metallic, "opaque metallic"))
        direct = [.025 + .04*b + e for b,e in zip(base,emission,strict=True)]
        for rgb,gain in zip(colors,intensity,strict=True):
            if gain == 0.:
                continue
            # This shader multiplies by color before attenuation. It must
            # remain finite even when attenuation is small or zero at runtime.
            product = bound(((b+specular)*k for b,k in zip(base,rgb,strict=True)), "opaque light product")
            for c,x in enumerate(product):
                direct[c] += x*gain
        upper = [max(a,b) for a,b in zip(upper,direct,strict=True)]

    # Each reflection level can add at most one absolute bounded term. The
    # final primary medium is nonnegative, with emission no larger than its
    # finite geometric chord times source density and RGB. A 16-fold reserve
    # covers binary32 arithmetic (including coefficient and row sums).
    bounces = rendering["reflection_bounces"]
    medium_chord = [min(medium.distance,2*math.hypot(v.outer,v.height)) for v in medium.volumes]
    rgb = bound(((1+bounces)*base + math.fsum(v.density*v.emission[c]*d
                for v,d in zip(medium.volumes,medium_chord,strict=True)) for c,base in enumerate(upper)), "primary radiance")
    bound((x*rendering["samples"] for x in rgb), "subpixel radiance sum")
    controls = medium.effects
    gain, threshold = controls.bloom_gain,controls.bloom_threshold
    if gain:
        luma = math.fsum(v*w for v,w in zip(rgb,_LUMA32,strict=True))
        bright = luma+max(0.,-threshold)
        bound((luma,bright), "bloom luminance")
        taps = (2*controls.bloom_radius+1)**2
        # A mean cannot exceed a single tap's bound, even with clipping.
        # Gain-first for |gain|<=1 cannot exceed the admitted tap sum.
        # Gain-first with a large gain only takes |s|<count*FLT_MIN, so this
        # product is <=~4*count, independently of the original scene HDR.
        average = tuple(x*bright for x in rgb)
        bound((x*taps for x in average), "unnormalised bloom neighborhood")
        if abs(gain)>1.:
            bound((taps*FLOAT32_NORMAL_MIN*abs(gain),), "small-sum bloom intermediate")
        correction = bound((x*abs(gain) for x in average), "signed bloom correction")
        rgb = bound((x+y for x,y in zip(rgb,correction,strict=True)), "bloom combination")
    if controls.tone_enabled:
        exposure = controls.tone_exposure
        _require(exposure >= 0., "tone exposure must be nonnegative for a finite Reinhard result")
        bound((x*exposure+1. for x in rgb), "Reinhard input and denominator")
        # A nonzero quantized quotient is in [FLT_MIN,1]. Consequently
        # log2's input is finite and positive, its exponent is in [-126,0],
        # and admitted gamma bounds keep exp2's exponent finite and <=0.


def _dot(a, b):
    return sum(x*y for x, y in zip(a, b, strict=True))


def _cross(a, b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])


def _cylinder(p, d, radius, lo, hi):
    speed = math.hypot(*d)
    if speed == 0:
        return (lo, hi) if math.hypot(*p) < radius else (lo, lo)
    direction = tuple(x/speed for x in d)
    along = _dot(p, direction)
    radial = math.hypot(*(x - along*y for x, y in zip(p, direction, strict=True)))
    if radial >= radius:
        return lo, lo
    delta = math.sqrt((radius-radial)*(radius+radial))
    return max(lo, (-along-delta)/speed), min(hi, (-along+delta)/speed)


def intervals(volume, origin, ray, lo, hi):
    """Half-open annular cylinder support; actual radial/height taper is sampled inside."""
    p = tuple(x-y for x, y in zip(origin, volume.center, strict=True))
    h, speed = _dot(p, volume.axis), _dot(ray, volume.axis)
    if speed == 0:
        if abs(h) >= volume.height:
            return ()
    else:
        a, b = (-volume.height-h)/speed, (volume.height-h)/speed
        lo, hi = max(lo, min(a,b)), min(hi, max(a,b))
        if lo >= hi:
            return ()
    o, d = _cross(p, volume.axis), _cross(ray, volume.axis)
    lo, hi = _cylinder(o, d, volume.outer, lo, hi)
    if lo >= hi:
        return ()
    if not volume.inner:
        return ((lo, hi),)
    a, b = _cylinder(o, d, volume.inner, lo, hi)
    if a >= b:
        return ((lo, hi),)
    return tuple((start, end) for start, end in ((lo, a), (b, hi)) if start < end)


def _mix(x):
    x = ((x ^ (x >> 16))*0x7feb352d) & 0xffffffff
    x = ((x ^ (x >> 15))*0x846ca68b) & 0xffffffff
    return (x ^ (x >> 16)) * 2.0**-32


def _noise(p, seed):
    q = tuple(map(math.floor, p))
    f = tuple(x-i for x, i in zip(p, q, strict=True))
    f = tuple(x*x*x*(x*(x*6.-15.)+10.) for x in f)
    def mix(a,b,x):
        return a+(b-a)*x
    def corner(x,y,z):
        return _mix((((q[0]+x)*0x9e3779b9) ^ ((q[1]+y)*0x85ebca6b)
                     ^ ((q[2]+z)*0xc2b2ae35) ^ seed) & 0xffffffff)
    def row(y,z):
        return mix(corner(0,y,z),corner(1,y,z),f[0])
    return mix(mix(row(0,0),row(1,0),f[1]),mix(row(0,1),row(1,1),f[1]),f[2])


_WIDE_ZERO = (0.,0)
_LOG2E = fp32(math.log2(math.e))
_TAU_TAIL = 256.


def _wide_float(value):
    """Binary32 significand plus separate exponent; no subnormal input state."""
    value=_optical_f32(value)
    if value==0.:
        return _WIDE_ZERO
    m,e=math.frexp(value)
    return 2.*m,e-1


def _wide_product(a,b):
    if not a[0] or not b[0]:
        return _WIDE_ZERO
    m,e=math.frexp(fp32(a[0]*b[0]))
    return 2.*m,e-1+a[1]+b[1]


def _wide_add(a,b):
    if not a[0] or not b[0]:
        return a if a[0] else b
    if a[1]<b[1]:
        a,b=b,a
    delta=b[1]-a[1]
    if delta < -25:
        return a
    v=fp32(a[0]+math.ldexp(b[0],delta))
    if not v:
        return _WIDE_ZERO
    m,e=math.frexp(v)
    return 2.*m,e-1+a[1]


def _wide_narrow(value):
    return _optical_f32(math.ldexp(*value))


RADIANCE_ZERO = (_WIDE_ZERO,) * 3


def wide_rgb(rgb):
    return tuple(map(_wide_float, rgb))


def add_radiance(a,b):
    return tuple(_wide_add(x,y) for x,y in zip(a,b,strict=True))


def _mean_class(m,e,count):
    """0: below-normal after rounding; 1: exactly minimum; 2: normal fast path."""
    if not m or e < -127:
        return 0
    shift=e+127
    if shift>=34:
        return 2
    # Compare M * 2^(E+127) with N * (2^24 +/- 1). Those two
    # half-ULP midpoints both round to the even minimum normal.
    significand,=struct.unpack("<I",struct.pack("<f",m))
    scaled=((significand&0x7fffff)|0x800000)<<shift
    middle=count<<24
    return 0 if scaled<middle-count else (1 if scaled<=middle+count else 2)


def _wide_mean(total,count):
    if count==1:
        return _wide_narrow(total)
    m,e=total
    band=_mean_class(m,e,count)
    if band<2:
        return math.copysign(FLOAT32_NORMAL_MIN,m) if band else 0.
    # A uint divisor leaves a normalized significand normal; hardware
    # division approximation cannot flip the exact terminal decision.
    q,shift=_wide_float(m/fp32(count))
    rounded=_wide_narrow((q,e+shift))
    return math.copysign(max(abs(rounded),FLOAT32_NORMAL_MIN),m)


def mean_radiance(total,count):
    return tuple(_wide_mean(channel,count) for channel in total)


def _wide_transmission(tau):
    if tau==0.:
        return (1.,0)
    if tau>=_TAU_TAIL:
        return _WIDE_ZERO
    scaled=fp32(-tau*_LOG2E)
    integer=math.floor(scaled)
    fraction=fp32(scaled-integer)
    m,e=_wide_float(2.**fraction)
    return m,e+integer


def density_shape_at(v, p, seconds):
    p = tuple(x-y for x, y in zip(p, v.center, strict=True))
    h = _dot(p,v.axis)
    r = math.hypot(*_cross(p,v.axis))
    u = min(1., max(0., (r-v.inner)/(v.outer-v.inner)))
    edge = 4.*u*(1.-u) if v.inner else 1.-u*u
    slab = h / v.height
    density = max(0., edge - slab*slab)
    if v.inner and r < v.inner:
        return 0.
    if density and v.strength:
        q = tuple(v.frequency*(x-seconds*y) for x,y in zip(p,v.advection,strict=True))
        n = .73*_noise(q,v.seed)+.27*_noise(tuple(2.*x for x in q),v.seed^0x7f4a7c15)
        density *= 1.-v.strength*(1.-n)
    return min(density,1.)


def density_at(v,p,seconds):
    return v.density*density_shape_at(v,p,seconds)


@dataclass
class Work:
    rays: int = 0
    interval_tests: int = 0
    intersecting_rays: int = 0
    occupied_segments: int = 0
    steps: int = 0
    density_samples: int = 0


def composite(media, origin, ray, lo, hi, seconds, background, work=None):
    """Return one signed wide RGB primary ray for the pixel reducer."""
    if work is not None:
        work.rays += 1
    if hi <= lo:
        return wide_rgb(background)
    events = []
    for i, v in enumerate(media.volumes):
        if work is not None:
            work.interval_tests += 1
        for a,b in intervals(v,origin,ray,lo,hi):
            events.extend(((a,i,True),(b,i,False)))
    if not events:
        return wide_rgb(background)
    if work is not None:
        work.intersecting_rays += 1
    events.sort()
    active = set()
    prev = events[0][0]
    out, depth = [_WIDE_ZERO]*3, _WIDE_ZERO
    coefficients=[(_wide_float(v.density),_wide_float(v.absorption),tuple(map(_wide_float,v.emission)))
                  for v in media.volumes]
    cells = 0
    for bound,i,entries in events:
        if prev < bound and active:
            if work is not None:
                work.occupied_segments += 1
            count = math.ceil((bound-prev)/media.step)
            dt = (bound-prev)/count
            cells += count
            _require(cells <= media.max_cells, "ray exceeded the admitted step proof")
            # Sum overlapping media in authored order, not layer sorting.
            volumes = [(media.volumes[k],coefficients[k]) for k in sorted(active)]
            length=_wide_float(dt)
            for j in range(count):
                if work is not None:
                    work.steps += 1
                    work.density_samples += len(volumes)
                t = prev+(j+.5)*dt
                p = tuple(a+t*d for a,d in zip(origin,ray,strict=True))
                sigma, emit = _WIDE_ZERO, [_WIDE_ZERO]*3
                for v,(peak,absorption,emission) in volumes:
                    den=_wide_product(peak,_wide_float(density_shape_at(v,p,seconds)))
                    sigma=_wide_add(sigma,_wide_product(den,absorption))
                    for k,e in enumerate(emission):
                        emit[k]=_wide_add(emit[k],_wide_product(den,e))
                cell_depth=_wide_product(sigma,length)
                optical,tau=_wide_narrow(cell_depth),_wide_narrow(depth)
                weight=1-optical*(.5-optical/6) if optical<.01 else -math.expm1(-optical)/optical
                path=_wide_product(length,_wide_float(weight))
                transport=_wide_product(path,_wide_transmission(tau))
                for k,e in enumerate(emit):
                    out[k]=_wide_add(out[k],_wide_product(transport,e))
                depth=_wide_add(depth,cell_depth)
                if _wide_narrow(depth)>=_TAU_TAIL:
                    return tuple(out)
        if entries:
            active.add(i)
        else:
            active.discard(i)
        prev = bound
    transmission=_wide_transmission(_wide_narrow(depth))
    return tuple(_wide_add(a,_wide_product(_wide_float(b),transmission))
                 for a,b in zip(out,background,strict=True))


def specialize(source, media):
    if not media:
        return source
    def once(old,new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError(f"film media specialization requires one stock entry: {old!r}")
        source = source.replace(old,new,1)
    entry = "float3 sceneSample(int2 pixel"
    module = Path(__file__).resolve().parents[1] / "shaders/nw13/film_media.hlsl"
    wire = f"#define MEDIA_COUNT {len(media.volumes)}u\n#define MEDIA_MAX_CELLS {media.max_cells}u\n"
    controls=media.effects
    optics = ""
    if controls.bloom_gain or controls.tone_enabled:
        flags = f"#define MEDIA_OPTICAL_BLOOM {int(bool(controls.bloom_gain))}\n"
        flags += "".join(f"#define MEDIA_LUMA_{channel} {shader_literal(value)}\n"
                         for channel,value in zip("RGB",_LUMA32,strict=True))
        optics = "\n"+flags+module.with_name("film_media_optics.hlsl").read_text(encoding="utf-8")
    once(entry, wire + module.read_text(encoding="utf-8") + optics + "\n" +
         entry.replace("float3 ", "MediaWideRGB ", 1))
    hit = "    float projection=dot(ray,forward);\n    Hit hit;"
    once(hit, hit.replace("    Hit hit;","    float3 mediaRay=ray;\n"
        "    float mediaBegin=cam.lens.z/projection,mediaEnd=min(cam.lens.w/projection,TRACE_LIMIT);\n    Hit hit;"))
    stop = "        depth=hit.distance*projection;"
    once(stop, stop+"\n        mediaEnd=min(mediaEnd,hit.distance);")
    end = "    return color;\n}\nfloat3 scenePixel(int2 pixel,Camera cam,uint t,uint stateBase"
    once(end, end.replace("    return color;", "    return mediaComposite(cam.eye,mediaRay,mediaBegin,mediaEnd,actionAt(t),color);"))
    once("    float3 color=0; depth=1e20;", "    MediaWideRGB color=mediaWideRGB(0); depth=1e20;")
    sample="        float d;color+=sceneSample(pixel,jitter,cam,t,stateBase,FILM_OBJECT_ARG d);depth=min(depth,d);"
    once(sample, "        float d;\n"
                 "        MediaWideRGB value=sceneSample(pixel,jitter,cam,t,stateBase,FILM_OBJECT_ARG d);\n"
                 "        color=mediaWideSumRGB(color,value);depth=min(depth,d);")
    once("    return color/RAY_SAMPLES;", "    return mediaMeanRGB(color,uint(RAY_SAMPLES));")
    # Do not evaluate zero-gain bloom. In particular 0*infinity cannot
    # arise from a finite but huge opted-in linear scene with bloom off.
    once("    float3 bloom=0;", "    if(BLOOM_GAIN!=0) {\n    float3 bloom=0;")
    if controls.bloom_gain:
        once("            bloom+=value*max(dot(value,float3(0.2126,0.7152,0.0722))-BLOOM_THRESHOLD,0);",
             "            bloom=mediaAddBloom(bloom,value);")
        combine = ("    uint count=max(neighbors,1u);\n"
                   "    color=float3(mediaBloomCombine(color.r,bloom.r,count),"
                       "mediaBloomCombine(color.g,bloom.g,count),mediaBloomCombine(color.b,bloom.b,count));")
    else:
        combine = "    color+=bloom*(BLOOM_GAIN/max(neighbors,1u));"
    once("    color+=bloom*(BLOOM_GAIN/max(neighbors,1u));",combine+"\n    }")
    if controls.tone_enabled:
        once("    color=max(color,0)*EXPOSURE;\n    color=pow(color/(1+color),1.0/GAMMA);",
             "    color=float3(mediaOpticalTone(color.r),mediaOpticalTone(color.g),mediaOpticalTone(color.b));")
    return source
