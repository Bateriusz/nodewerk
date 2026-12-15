"""Directed, conditional admission of selected stock convex fields.

This is a compiler proof, not another per-ray intersection or uncertainty
classifier.  Its boundary is the actual finite local ray, caller slab and
scale accepted by film_convex_runtime.  Source-to-prepared angular identity
is deliberately not asserted.  All admission arithmetic below is rational;
dyadic compression rounds *each* interval outwards, never just a final
binary64 observation.  Diagnostics alone are converted to binary64.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction as Q
import math
import re
import struct

import film_convex_fields as fields_module
import film_resources
import film_scene_table as table
import film_wire_transform
from film_wire_numeric import fp32
from nwp_package import MAX_BLOB_BYTES

U = Q(1, 2**24)
ETA = Q(1, 2**126)
BETA = 32*U
SAFE = Q(2**120)
_GRID = 2**192
# Host proof accounting includes prospective arithmetic storage, not a
# serialized field. Keep a finite host ceiling independent of blob sizes;
# smaller authored geometry budgets remain controlling.
MAX_PROOF_MEMORY_BYTES = 64 * 1024 * 1024


def _fail(message):
    raise ValueError(f"convex_fields numeric admission: {message}")


def _down(x):
    return Q(x.numerator*_GRID//x.denominator, _GRID)


def _up(x):
    return -_down(-x)


class _Proof:
    """Charge prospective rational limbs and retained analysis storage."""
    def __init__(self, fields, budget, rendering):
        resource = film_resources.policy(rendering)
        self.memory_limit = min(budget.max_memory_bytes, MAX_PROOF_MEMORY_BYTES)
        self.work_limit = budget.max_evaluation_steps
        self.visit_limit = min(resource["max_scene_bytes"], MAX_BLOB_BYTES)//table.KEY.size
        self.work = sum(f.rational_work for f in fields.values())
        self.memory = sum(f.construction_bytes for f in fields.values())
        self.peak = self.memory
        self.visits = 0
        self._check()

    def _check(self):
        if self.work > self.work_limit or self.peak > self.memory_limit:
            _fail("directed proof exceeds the existing geometry memory/evaluation budget")
        if self.visits > self.visit_limit:
            _fail("directed proof visits exceed the existing scene-byte budget")

    def reserve(self, size):
        self.memory += size
        self.peak = max(self.peak, self.memory)
        self._check()

    def visit(self, n=1):
        self.visits += n
        self._check()

    def charge(self, *values):
        # A rational binary operation needs cross products of both numerator
        # and denominator.  Include unreduced prospective limbs before Python
        # allocates them.  Results are then compressed to the fixed grid.
        bits = [max(Q(x).numerator.bit_length(), Q(x).denominator.bit_length(), 1)
                for x in values]
        limbs = [(n+63)//64 for n in bits]
        self.work += 1 + sum(limbs) + math.prod(limbs)
        self.peak = max(self.peak, self.memory + 128 + (8*sum(bits)+7)//8)
        self._check()

    def value(self, lo, hi=None):
        lo, hi = Q(lo), Q(lo if hi is None else hi)
        if lo > hi:
            _fail("reversed directed interval")
        return _I(self, lo, hi)


@dataclass(frozen=True)
class _I:
    p: _Proof
    lo: Q
    hi: Q

    def _other(self, other):
        if isinstance(other, _I):
            if other.p is not self.p:
                _fail("mixed arithmetic proof contexts")
            return other
        return self.p.value(other)

    def __add__(self, other):
        b = self._other(other)
        self.p.charge(self.lo, b.lo); self.p.charge(self.hi, b.hi)
        return self.p.value(_down(self.lo+b.lo), _up(self.hi+b.hi))

    __radd__ = __add__

    def __neg__(self):
        return self.p.value(-self.hi, -self.lo)

    def __sub__(self, other):
        return self + -self._other(other)

    def __rsub__(self, other):
        return self._other(other) + -self

    def __mul__(self, other):
        b = self._other(other)
        pairs = ((self.lo,b.lo), (self.lo,b.hi), (self.hi,b.lo), (self.hi,b.hi))
        for x,y in pairs:
            self.p.charge(x,y)
        values = tuple(x*y for x,y in pairs)
        return self.p.value(_down(min(values)), _up(max(values)))

    __rmul__ = __mul__

    def __truediv__(self, other):
        b = self._other(other)
        if b.lo <= 0 <= b.hi:
            _fail("unproved nonzero divisor")
        self.p.charge(b.lo); self.p.charge(b.hi)
        return self * self.p.value(_down(1/b.hi), _up(1/b.lo))

    def __rtruediv__(self, other):
        return self._other(other)/self

    def __pow__(self, n):
        if type(n) is not int or n < 0:
            raise TypeError("nonnegative integral power required")
        result, base = self.p.value(1), self
        while n:
            if n & 1:
                result = result*base
            n >>= 1
            if n:
                base = base*base
        return result

    def absolute(self):
        return self.p.value(0 if self.lo <= 0 <= self.hi else min(abs(self.lo),abs(self.hi)),
                            max(abs(self.lo),abs(self.hi)))

    def sqrt(self):
        if self.lo < 0:
            _fail("negative squared-length enclosure")
        values = []
        for x in (self.lo,self.hi):
            self.p.charge(x, Q(_GRID*_GRID))
            floor = math.isqrt(x.numerator*_GRID*_GRID//x.denominator)
            low = Q(floor,_GRID)
            values.append((low, low if low*low == x else Q(floor+1,_GRID)))
        return self.p.value(values[0][0], values[1][1])

    @property
    def magnitude(self):
        return max(abs(self.lo), abs(self.hi))


def _norm(values):
    return sum((x.absolute()**2 for x in values), values[0].p.value(0)).sqrt()


def _finite(value, context):
    if value.magnitude > SAFE:
        _fail(f"{context} exceeds the finite 2^120 operation domain")
    return value


def _ftz(value):
    if value.lo < ETA and value.hi > -ETA:
        return value.p.value(min(value.lo,0), max(value.hi,0))
    return value


def _rounded(value, *, relative=2*U, context="field expression"):
    error = value.p.value(value.magnitude)*relative + ETA
    return _finite(value + value.p.value(-error.hi,error.hi), context)


def _add(a,b):
    return _rounded(_ftz(a)+_ftz(b))


def _mul(a,b):
    return _rounded(_ftz(a)*_ftz(b))


def _g(n):
    return 2*n*U/(1-2*n*U)


def _diagnostic(value, upper=True):
    value = value.hi if isinstance(value,_I) and upper else value.lo if isinstance(value,_I) else Q(value)
    out = float(value)
    if (upper and Q(out)<value) or (not upper and Q(out)>value):
        out = math.nextafter(out, math.inf if upper else -math.inf)
    return out


def _outward32(value, upper):
    value = Q(value)
    result = fields_module.canonical(value)
    bits = fields_module.word(result)
    if (upper and Q(result)<value) or (not upper and Q(result)>value):
        bits += 1 if upper else -1  # scale endpoints are strictly positive
        result = struct.unpack("<f",struct.pack("<I",bits))[0]
    if not math.isfinite(result) or not 2.0**-40 <= result <= 2.0**60:
        _fail("outward scale interval is outside [2^-40,2^60]")
    return result


def _shader_word(value):
    # Import at the call boundary: the film compiler imports this module too.
    from nw13_film import _literal
    return Q(fp32(float(_literal(value))))


def _pi(p):
    # Machin's identity, with alternating-series tail bounds.  This verifies
    # the pi enclosure without treating a decimal/libm constant as exact pi.
    def atan(reciprocal):
        x = p.value(Q(1,reciprocal)); term = x; total = x
        for n in range(1,81):
            term = term*x*x
            total += term*((-1 if n&1 else 1)*Q(1,2*n+1))
        tail = term*x*x/Q(163)
        return total + p.value(-tail.hi,tail.hi)
    return 16*atan(5)-4*atan(239)


def _sincos(p, degrees, pi):
    """True source sine/cosine; same exact degree reduction as portable wire."""
    degrees = Q(degrees)
    numerator, denominator = degrees.numerator, degrees.denominator
    numerator %= 360*denominator
    quadrant = (numerator+45*denominator)//(90*denominator)
    remainder = numerator-90*quadrant*denominator
    if not remainder:
        sine, cosine = p.value(0), p.value(1)
    else:
        x = pi*Q(remainder,180*denominator)
        if x.magnitude >= 1:
            _fail("portable trigonometric reduction failed")
        squared = -x*x
        sine = s = x
        cosine = c = p.value(1)
        for n in range(1,37):
            s = s*squared/Q((2*n)*(2*n+1))
            c = c*squared/Q((2*n-1)*(2*n))
            sine += s; cosine += c
        # |x|<1 and alternating decreasing terms.  Interval evaluation
        # already encloses every polynomial operation and argument error.
        tail_s = Q(1,math.factorial(75)); tail_c = Q(1,math.factorial(74))
        sine += p.value(-tail_s,tail_s); cosine += p.value(-tail_c,tail_c)
    return ((sine,cosine),(cosine,-sine),(-sine,-cosine),(-cosine,sine))[quadrant%4]


def _rotation(p, axis, sine, cosine):
    z,o = p.value(0), p.value(1)
    if axis == "x": return ((o,z,z),(z,cosine,-sine),(z,sine,cosine))
    if axis == "y": return ((cosine,z,sine),(z,o,z),(-sine,z,cosine))
    return ((cosine,-sine,z),(sine,cosine,z),(z,z,o))


def _matmul(a,b):
    return tuple(tuple(sum((x*y for x,y in zip(row,col)), row[0].p.value(0))
                       for col in zip(*b)) for row in a)


def _matvec(a,b):
    return tuple(sum((x*y for x,y in zip(row,b)), row[0].p.value(0)) for row in a)


def _source_leaf(p, leaf, recipes, pi, trig):
    A = tuple(tuple(p.value(int(i==j)) for j in range(3)) for i in range(3))
    b = tuple(p.value(0) for _ in range(3)); attenuation = p.value(1)
    for name in leaf.path:
        p.visit()
        node = recipes[name]; op = node["operator"].removeprefix("nw.geom."); args = node["parameters"]
        if op == "translate":
            b = tuple(x-Q(y) for x,y in zip(b,args["offset"]))
        elif op == "scale":
            A = tuple(tuple(x/Q(args["scale"][i]) for x in row) for i,row in enumerate(A))
            b = tuple(x/Q(y) for x,y in zip(b,args["scale"]))
            attenuation *= Q(min(args["scale"]))
        elif op == "rotate":
            angle = -Q(args["degrees"])
            if angle not in trig:
                trig[angle] = _sincos(p,angle,pi); p.reserve(1024)
            sine,cosine = trig[angle]
            rotation = _rotation(p,args["axis"],sine,cosine)
            A,b = _matmul(rotation,A),_matvec(rotation,b)
        elif op == "box":
            planes = tuple((*tuple(sign*x for x in A[k]),p.value(Q(args["half_extents"][k]))-sign*b[k])
                           for k in range(3) for sign in (-1,1))
            return planes,attenuation
    _fail("selected leaf path does not end at a box")


def _track_range(p, base, track, *, packed):
    """Enclose source values or the actual packed trackAt scalar sequence."""
    convert = fp32 if packed else float
    if not track:
        return tuple(p.value(Q(convert(v))) for v in base)
    p.visit(len(track.keys))
    # Input binary32/binary64 values have exact ordering.  Comparing their
    # words here does not perform approximate admission arithmetic.  Charge
    # bounded decode/comparison work before scanning; do no interval solve
    # per tick or per segment.  The global range also bounds every slope.
    p.work += 6*len(track.keys); p._check()
    low=[math.inf]*3;high=[-math.inf]*3
    for key in track.keys:
        for i,value in enumerate(key.value):
            value=convert(value)
            if not math.isfinite(value): _fail("nonfinite packed track control")
            low[i]=min(low[i],value);high[i]=max(high[i],value)
    interpolates=any(b.tick>a.tick and b.interpolation!="step" for a,b in zip(track.keys,track.keys[1:]))
    result=[]
    for a,b in zip(low,high):
        span=p.value(Q(a),Q(b))
        if packed and interpolates and a != b:
            # Unsigned tick conversion/division gives alpha in [0,1+16u].
            # The smoothstep polynomial is <=1 on this tiny extension; its
            # ordinary arithmetic gives [-64eta,1+32u].  At most 32u*delta
            # is extrapolation.  Two products/subtractions and the final
            # addition consume <16u*(|control|+|delta|), including fused
            # alternatives.  64u and 64eta therefore enclose both forms.
            delta=p.value(Q(b))-Q(a)
            radius=64*U*(p.value(span.magnitude)+delta)+64*ETA*(1+delta)
            span+=p.value(-radius.hi,radius.hi)
            _finite(span,"packed track interpolation")
        result.append(span)
    return tuple(result)


@dataclass(frozen=True)
class _Kernel:
    low: _I
    high: _I
    frobenius: _I
    offset: _I


def _matrix_kernel(p,flat,*,wire):
    if flat[-4:] != (0.,0.,0.,1.):
        _fail("packed inverse is not affine")
    source = tuple(tuple(Q(flat[i*4+j]) for j in range(3)) for i in range(3))
    if any(abs(x)>SAFE for r in source for x in r):
        _fail("inverse coefficient exceeds the finite operation domain")
    matrix = (tuple(tuple(Q(fields_module.canonical(x)) for x in r) for r in source)
              if wire else source)
    # Fixed binary32-sized exact inverse, same final FTZ coefficients that
    # the shader is permitted to consume.  Either retained subnormals or
    # flush-to-zero are included in the perturbation below.
    # The adjugate/determinant evaluates at most 64 scalar products/sums.
    # Three coefficient factors bound prospective rational sizes before the
    # fixed-size inversion.  This also covers actual binary64 CPU words.
    bits=max(max(x.numerator.bit_length(),x.denominator.bit_length(),1)
             for r in matrix for x in r)
    for _ in range(64): p.charge(Q(2**(3*bits)),Q(2**(3*bits)))
    inverse = film_wire_transform._inverse3(matrix)
    if inverse is None:
        _fail("cached inverse is singular in its consumed arithmetic")
    def norm(m):
        rows = [sum(map(abs,r)) for r in m]
        columns = [sum(map(abs,c)) for c in zip(*m)]
        return (p.value(max(rows))*max(columns)).sqrt()
    error = _norm(tuple(p.value(x-y) for r,s in zip(source,matrix) for x,y in zip(r,s)))
    low = 1/norm(inverse)-error
    high = norm(matrix)+error
    frobenius = _norm(tuple(p.value(x) for r in matrix for x in r))+error
    offset = _norm(tuple(p.value(flat[i*4+3]) for i in range(3)))
    return _Kernel(low,high,frobenius,offset)


def _cached(p,row):
    return _matrix_kernel(p,row[-16:],wire=True)


def _native_linear(p,rotation,scale,pi):
    for angle in rotation:
        # radians uses the actual binary32 literal, followed by an ordinary
        # multiply.  All possible interpolated arguments must be covered by
        # the documented native sin/cos [-100*pi,+100*pi] domain.
        argument = _mul(angle,p.value(_shader_word(math.pi/180)))
        if argument.magnitude > (100*pi).lo:
            _fail("tracked rotation exceeds the certified native sin/cos domain")
    magnitudes = tuple(x.absolute() for x in scale)
    if any(v.lo < ETA for v in magnitudes):
        _fail("tracked scale may be zero or subnormal")
    dmin = 1/p.value(max(v.hi for v in magnitudes))
    dmax = 1/p.value(min(v.lo for v in magnitudes))
    dF = _norm(tuple(1/v for v in magnitudes))
    root2,root3 = p.value(2).sqrt(),p.value(3).sqrt()
    a,b = 1+root2*Q(8,10000),1-root2*Q(8,10000)
    # Three shared native sin/cos pairs, Z/Y/X column rotations.  The 2*g3
    # arithmetic term and Frobenius sum bind all three basis columns.  FTZ
    # loss is absolute here; division is factored through row scaling, so
    # unlike the old flat 2048eta shorthand this works at general scales.
    rotated = a+2*_g(3)
    rotation_error = root3*(rotated**3-a**3)+256*ETA*(rotated**3+1)
    division_error = 16*U*root3*rotated**3 + 3*ETA/dmin
    error = rotation_error+division_error
    low = dmin*(b**3-error)
    high = dmax*(a**3+error)
    frobenius = dF*(a**3+error)
    if low.lo <= 0:
        _fail("tracked inverse loses its singular-value margin")
    return low,high,frobenius


def _compose(a,b):
    p = a.low.p
    # This follows the actual left-associated frame.inverse * local loop.
    # |A||B| Frobenius <= ||A||F ||B||F controls the non-precise dot4s.
    roundoff = _g(7)*a.frobenius*b.frobenius + 64*ETA*(1+a.frobenius+b.frobenius)
    low = a.low*b.low-roundoff
    high = a.high*b.high+roundoff
    frobenius = p.value(0,min((a.frobenius*b.high).hi,(a.high*b.frobenius).hi))+roundoff
    offset = (a.offset+a.high*b.offset)*(1+_g(7))+64*ETA*(1+a.high+b.offset)
    if low.lo <= 0:
        _fail("animated parent composition loses its singular-value margin")
    for value in (high,frobenius,offset): _finite(value,"prepared affine composition")
    return _Kernel(low,high,frobenius,offset)


def _incoming(p,bounces):
    if type(bounces) is not int or not 0 <= bounces <= 0xfffffffe:
        _fail("invalid reflection count")
    error = p.value(4*BETA+2*BETA*BETA+_g(9)*(1+2*(1+BETA)**2)+U)
    factor = p.value(1-error.hi,1+error.hi)
    result = p.value(1-BETA,1+BETA)
    count = bounces
    while count:
        if count&1:
            result *= factor
            if result.lo < Q(1,2**40) or result.hi > Q(2**60):
                _fail("reflection recurrence exceeds the admitted incoming-ray norm")
        count >>= 1
        if count:
            factor *= factor
            if factor.hi > Q(2**120):
                _fail("reflection recurrence exceeds its finite proof domain")
    return result


def _object_domains(p,scene,selected,rendering,portable,pi,world):
    objects = list(scene.objects.values()); ids = {o.id:i for i,o in enumerate(objects)}
    key_count = sum(len(t.keys) for o in objects for t in o.tracks.values())
    p.visit(len(objects)+key_count)
    p.reserve(len(objects)*(table.OBJECT.size+2048)+key_count*table.KEY.size)
    rows,_,_ = table._object_records(objects,ids,{o.material:0 for o in objects},
                                    {o.geometry:0 for o in objects},scene,portable=portable)
    records = [table.OBJECT.unpack_from(rows,i*table.OBJECT.size) for i in range(len(objects))]
    parents={i:(row[0] if any(row[j] for j in (13,15,17)) else row[18])
             for i,row in enumerate(records)}
    needed=set()
    for i,obj in enumerate(objects):
        if obj.geometry not in selected: continue
        for logical in (False,True):
            cur=i;seen=set()
            while cur != table.NONE:
                if cur in seen or cur not in parents: _fail("invalid packed/source parent traversal")
                seen.add(cur);needed.add(cur);p.visit()
                cur=(ids[objects[cur].parent] if objects[cur].parent is not None else table.NONE) if logical else parents[cur]
    kernels={}; source={}; linear_cache={}; source_cache={}; cpu_static={}
    for i,(obj,row) in enumerate(zip(objects,records)):
        if i not in needed: continue
        dynamic = any(row[j] for j in (13,15,17))
        # Source TRS gives a mathematical envelope independently of packed
        # cached contraction. Actual source CPU operands still meet the same
        # runtime finite/scale guard; host-libm angular parity is not proved.
        source_scale = _track_range(p,obj.scale,obj.tracks.get("transform.scale"),packed=False)
        sc = tuple(x.absolute() for x in source_scale)
        if any(x.lo <= 0 for x in sc): _fail("source scale crosses zero")
        src_low = 1/p.value(max(x.hi for x in sc))
        src_high = 1/p.value(min(x.lo for x in sc))
        source[i] = (src_low,src_high)
        if not dynamic:
            kernels[i] = _cached(p,row)
            continue
        rotation = _track_range(p,obj.rotation,obj.tracks.get("transform.rotation"),packed=True)
        scale = _track_range(p,obj.scale,obj.tracks.get("transform.scale"),packed=True)
        # Angles with different supports share the same linear envelope
        # after each has passed the native-domain predicate.
        rotation_max = max(v.magnitude for v in rotation)
        if _mul(p.value(-rotation_max,rotation_max),p.value(_shader_word(math.pi/180))).magnitude > (100*pi).lo:
            _fail("tracked rotation exceeds the certified native sin/cos domain")
        signature = tuple((v.lo,v.hi) for v in scale)
        if signature not in linear_cache:
            linear_cache[signature] = _native_linear(p,rotation,scale,pi); p.reserve(2048)
        low,high,frobenius = linear_cache[signature]
        position = _track_range(p,obj.position,obj.tracks.get("transform.position"),packed=True)
        offset = frobenius*_norm(position)*(1+_g(5))+32*ETA*(1+frobenius)
        _finite(offset,"prepared translation")
        kernels[i] = _Kernel(low,high,frobenius,offset)
    # Pre-count actual parent jumps before expanding any per-selected chain.
    depths={}
    for start in needed:
        cur=start; stack=[]; seen=set()
        while cur != table.NONE and cur not in depths:
            if cur in seen or cur not in parents: _fail("invalid packed parent traversal")
            seen.add(cur);stack.append(cur);cur=parents[cur]
        n=depths.get(cur,0)
        for cur in reversed(stack): n+=1;depths[cur]=n
    p.visit(sum(depths[i] for i,o in enumerate(objects) if o.geometry in selected))
    # Logical source products are memoized independently of cached wire jumps.
    for start in needed:
        cur=start; stack=[]
        while cur not in source_cache:
            stack.append(cur)
            parent=objects[cur].parent
            if parent is None: break
            cur=ids[parent]
        for cur in reversed(stack):
            lo,hi=source[cur];parent=objects[cur].parent
            if parent is not None:
                a,b=source_cache[ids[parent]];lo,hi=lo*a,hi*b
            source_cache[cur]=(lo,hi)
    # Static CPU poses have actual immutable binary64 matrix words.  Treat
    # those outputs as inputs to this certificate, not as an accuracy claim
    # about platform libm.  Animated source poses remain behind the actual
    # local-operand guard and the separately required source acceptance.
    from nw13_scene import multiply_matrix
    from nw13_render import invert_matrix
    static_world={};dynamic_source=set()
    for start in needed:
        stack=[];cur=start
        while cur not in static_world and cur not in dynamic_source:
            stack.append(cur)
            if objects[cur].parent is None: break
            cur=ids[objects[cur].parent]
        for cur in reversed(stack):
            obj=objects[cur];parent=ids[obj.parent] if obj.parent is not None else None
            if obj.tracks or parent in dynamic_source:
                dynamic_source.add(cur);continue
            matrix=obj.local_matrix(0)
            if parent is not None: matrix=multiply_matrix(static_world[parent],matrix)
            static_world[cur]=matrix
            inverse=invert_matrix(matrix)
            cpu_static[cur]=_matrix_kernel(p,tuple(x for row in inverse for x in row),wire=False)
    result={name:[] for name in selected}
    length = p.value(1-_g(5),1+_g(5)).sqrt()*p.value(1-2*U,1+2*U)+p.value(-U/4,U/4)
    extent = max((abs(Q(v)) for v in (*scene.bounds_min,*scene.bounds_max)),default=Q(0))
    for shot in scene.shots:
        for base,track in ((shot.position,shot.position_track),(shot.target,shot.target_track)):
            extent=max(extent,*[v.magnitude for v in _track_range(p,base,track,packed=True)])
    R=max(Q(rendering["max_distance"]),_shader_word(rendering["max_distance"]),
          *(max(Q(light.range),Q(fp32(light.range))) for light in scene.lights.values()))
    media=getattr(scene,"film_media",None)
    if media is not None:
        from film_media import shader_literal
        token=shader_literal(media.distance)
        match=re.fullmatch(r"asfloat\(0x([0-9a-fA-F]{8})u\)",token)
        if match is None: _fail("unrecognized media ray-limit literal")
        native=struct.unpack("<f",struct.pack("<I",int(match[1],16)))[0]
        if not math.isfinite(native): _fail("nonfinite media ray-limit word")
        R=max(R,Q(media.distance),Q(native))
    origin = 4*(p.value(extent)+(rendering["reflection_bounces"]+2)*(R+16*Q(rendering["epsilon"]))*world.hi)
    for i,obj in enumerate(objects):
        if obj.geometry not in selected: continue
        kernel=kernels[i];cur=parents[i]
        while cur != table.NONE:
            kernel=_compose(kernel,kernels[cur]);cur=parents[cur]
        rounding=_g(7)*kernel.frobenius*world.hi+128*ETA*(1+kernel.frobenius)
        raw_low=kernel.low*world.lo-rounding
        raw_high=kernel.high*world.hi+rounding
        if raw_low.lo <= 0 or raw_low.lo**2 < Q(1,2**80) or raw_high.hi**2 > SAFE:
            _fail("local raw vector leaves the certified normalization domain")
        low=(raw_low*length.lo).lo;high=(raw_high*length.hi).hi
        slo,shi=source_cache[i]
        low=min(low,(slo*world.lo*(1-BETA)).lo)
        high=max(high,(shi*world.hi*(1+BETA)).hi)
        # Animated CPU source matrices are checked against this upper bound
        # once per object/tick by the selected renderer.  Their mathematical
        # source singular envelope is an additional expected-domain bound,
        # never a substitute for checking the actual host-produced matrix.
        normal_frobenius=max(kernel.frobenius.hi,(p.value(3).sqrt()*shi).hi)
        if i in cpu_static:
            cpu=cpu_static[i]
            cpu_error=_g(7)*cpu.frobenius*world.hi+128*ETA*(1+cpu.frobenius)
            low=min(low,((cpu.low*world.lo-cpu_error)*length.lo).lo)
            high=max(high,((cpu.high*world.hi+cpu_error)*length.hi).hi)
            normal_frobenius=max(normal_frobenius,cpu.frobenius.hi)
            _finite((cpu.frobenius*origin+cpu.offset)*(1+_g(7))+128*ETA,
                    "static source localOrigin product")
        if low < Q(1,2**40) or high > Q(2**60):
            _fail("local scale leaves [2^-40,2^60]")
        _finite((kernel.frobenius*origin+kernel.offset)*(1+_g(7))+128*ETA,
                "localOrigin matrix product")
        result[obj.geometry].append((low,high,normal_frobenius))
    return result,R


def _field_samples(p,field,domain):
    """Bound every original selected primitive and six-sample difference.

    Independent rounding-error radii accompany coordinate intervals.  The
    latter prove finiteness; their width is not used as a geometric error.
    """
    nodes={n.id:n for n in field.nodes}; magnitudes=[]; errors=[]; unattenuated=[]
    for leaf in field.leaves:
        coords=tuple(p.value(-x,x) for x in domain)
        error=tuple(p.value(0) for _ in range(3))
        scales=[]
        for name in leaf.path:
            p.visit();node=nodes[name];args=node.parameters
            if node.op == "translate":
                next_coords=[];next_error=[]
                for x,e,c in zip(coords,error,args["offset"]):
                    real=_ftz(x)-Q(c);r=p.value(real.magnitude)*2*U+ETA
                    next_coords.append(_rounded(real));next_error.append(e+ETA+r)
                coords,error=tuple(next_coords),tuple(next_error)
            elif node.op == "scale":
                next_coords=[];next_error=[]
                for x,e,c in zip(coords,error,args["inverse"]):
                    real=_ftz(x)*Q(c);r=p.value(real.magnitude)*2*U+ETA
                    next_coords.append(_rounded(real));next_error.append(abs(Q(c))*(e+ETA)+r)
                coords,error=tuple(next_coords),tuple(next_error);scales.append(Q(args["attenuation"]))
            elif node.op == "rotate":
                matrix=_rotation(p,args["axis"],p.value(Q(args["sin"])),p.value(Q(args["cos"])))
                next_coords=[];next_error=[]
                for row in matrix:
                    value=p.value(0);radius=p.value(0)
                    for coefficient,x,e in zip(row,coords,error):
                        if not coefficient.magnitude: continue
                        product=_ftz(x)*coefficient
                        pe=p.value(product.magnitude)*2*U+ETA
                        product=_rounded(product)
                        addition=value+product;ae=p.value(addition.magnitude)*2*U+ETA
                        value=_rounded(addition)
                        radius += coefficient.absolute()*(e+ETA)+pe+ae+ETA
                    next_coords.append(value);next_error.append(radius)
                coords,error=tuple(next_coords),tuple(next_error)
            elif node.op == "box":
                q=[];qe=[]
                for x,e,h in zip(coords,error,args["half_extents"]):
                    raw=_ftz(x).absolute()-Q(h);r=p.value(raw.magnitude)*2*U+ETA
                    q.append(_rounded(raw));qe.append(e+ETA+r)
                positive=[p.value(max(0,x.lo),max(0,x.hi)) for x in q]
                squared=[_mul(x,x) for x in positive]
                summed=_add(_add(squared[0],squared[1]),squared[2])
                # Loss allowances can make a conservative squared lower
                # endpoint negative; a real sum of squares cannot be negative.
                length=_rounded(_ftz(p.value(max(0,summed.lo),summed.hi)).sqrt())
                inside=p.value(min(max(x.lo for x in q),0),min(max(x.hi for x in q),0))
                value=_add(length,inside)
                radius=_norm(qe)+(2*_g(5)+4*U)*p.value(length.magnitude)+p.value(16*ETA).sqrt()+4*ETA
                unattenuated.append((p.value(value.magnitude)+radius).hi)
                for attenuation in reversed(scales):
                    real=_ftz(value)*attenuation
                    radius=(radius+ETA)*attenuation+p.value(real.magnitude)*2*U+ETA
                    value=_rounded(real)
                magnitudes.append(value.magnitude);errors.append(radius.hi)
    return max(magnitudes),tuple(errors),tuple(unattenuated)


def _root_certificate(p,field,recipes,bound,epsilon,native_epsilon,limit,domains,pi,trig):
    if not domains:
        _fail("selected root has no object domain")
    scale_min=_outward32(min(x[0] for x in domains),False)
    scale_max=_outward32(max(x[1] for x in domains),True)
    updated=replace(field,scale_min=scale_min,scale_max=scale_max)
    inverse_norm=max(x[2] for x in domains)
    inverse_upper=_diagnostic(inverse_norm)
    padded=bound.expanded(4*float(epsilon))  # exactly the existing pack input
    low=tuple(Q(fp32(x)) for x in padded.minimum)
    high=tuple(Q(fp32(x)) for x in padded.maximum)
    B=tuple(p.value(max(abs(a),abs(b))) for a,b in zip(low,high))
    if field.empty:
        # Empty rounded support is a runtime shortcut, not an exemption from
        # source fidelity. Include the authored envelope that could be lost
        # during narrowing; the full directed residual proof below must pass
        # before this root may lower to an immediate miss.
        B=tuple(p.value(max(b.hi,abs(Q(a)),abs(Q(c))))
                for b,a,c in zip(B,padded.minimum,padded.maximum))
    D=1+BETA; T=p.value(limit)*Q(scale_max)*(1+BETA)
    _finite(T,"finite local ray end")
    ftz=64*ETA*(1+T)
    J=tuple(BETA*(2*b+D*T)/(1-BETA)+ftz for b in B)
    slack=tuple(min(field.bounds[0][i]-low[i],high[i]-field.bounds[1][i]) for i in range(3))
    # Exact empty K has no hit for a caller slab to exclude. Its authored
    # Bounds may be the ordinary empty-set point placeholder, while the
    # individual rounded leaves still span other axes. Keep the full source
    # residual proof, but do not require padding for nonexistent wire points.
    if not field.empty and any(j.hi > s for j,s in zip(J,slack)):
        _fail(f"root {field.root!r} has insufficient coordinate padding for caller slabs")
    P=tuple(b+j for b,j in zip(B,J))
    Ep=tuple(U*D*T+U*x+U*U*D*T+ftz for x in P)
    L=2*_norm(P)/(1-BETA)
    Et=U*T+(1+U)*(U*L+BETA*L)+ftz
    Pstar=tuple(x+D*Et+e for x,e in zip(P,Ep))
    # Native localHit uses the unchanged non-precise multiply/add.  Include
    # that coordinate reconstruction and the normal stencil's addition in
    # this larger finite-evaluation domain.  It is not a new hit tolerance.
    domain=tuple((x+4*e+2*max(epsilon,native_epsilon)*(1+4*U)+8*ETA).hi for x,e in zip(Pstar,Ep))
    value_bound,evaluation_errors,unattenuated=_field_samples(p,field,domain)
    evaluation_error=max(evaluation_errors)
    gradient=p.value(2*value_bound)*(1+2*U)+ETA
    # Bind the actual public outward word used by the CPU per-pose check,
    # not a slightly smaller internal rational used only by the analysis.
    transformed=_norm((gradient,gradient,gradient))*Q(inverse_upper)*(1+_g(5))+32*ETA
    _finite(transformed,"six-sample inverse-transpose normal")
    residuals=[];coefficients=[]
    gamma6=6*U/(1-6*U)
    for leaf_index,leaf in enumerate(field.leaves):
        source,attenuation=_source_leaf(p,leaf,recipes,pi,trig)
        plane_errors=[]
        for wire,canonical,authored in zip(leaf.planes,leaf.exact_planes,source):
            n=tuple(p.value(Q(x)) for x in wire[:3]);d=Q(wire[3])
            discrepancies=tuple((a-Q(c)).absolute()+(p.value(c)-b).absolute()
                                for a,c,b in zip(n,canonical[:3],authored[:3]))
            coefficient=sum((e*x for e,x in zip(discrepancies,Pstar)),p.value(0))
            coefficient+=(p.value(d)-canonical[3]).absolute()+(p.value(canonical[3])-authored[3]).absolute()
            # This includes source literals, exact portable trig enclosure,
            # canonical static operations and final RNE/signed-FTZ planes.
            coefficients.append(coefficient.hi)
            normal_error=sum((a.absolute()*e for a,e in zip(n,Ep)),p.value(0))
            magnitude=sum((a.absolute()*x for a,x in zip(n,P)),p.value(abs(d)))
            endpoint=(1+gamma6)*normal_error+gamma6*magnitude+64*ETA*(1+sum((a.absolute() for a in n),p.value(0)))+coefficient
            _finite(magnitude+endpoint,"signed plane endpoint")
            final=endpoint+_norm(n)*D*Et+2*normal_error+coefficient
            plane_errors.append(final)
        axes=tuple(p.value(0,max(plane_errors[2*i].hi,plane_errors[2*i+1].hi)) for i in range(3))
        residual=_norm(axes)*attenuation
        # The unchanged source attenuation can differ from its selected
        # canonical words.  Both positive paths, including sampled-field
        # arithmetic, must fit in the original epsilon.
        attenuation_error=(attenuation-Q(leaf.attenuation)).absolute()
        residual += attenuation_error*unattenuated[leaf_index]+evaluation_errors[leaf_index]
        if residual.hi > min(epsilon,native_epsilon):
            _fail(f"root {field.root!r} source/canonical endpoint residual exceeds unchanged epsilon")
        residuals.append(residual.hi)
    if field.empty:
        return updated,{"empty":True,"plane_count":len(field.planes),
            "scale_interval":[scale_min,scale_max],"inverse_norm_upper":inverse_upper,
            "source_plane_error":_diagnostic(max(coefficients)),
            "field_residual":_diagnostic(max(residuals)),
            "epsilon":_diagnostic(min(epsilon,native_epsilon),False),
            "boundary":"exact empty wire support; unchanged-epsilon source residual proved over authored and encoded bounds"}
    return updated,{"empty":False,"plane_count":len(field.planes),
        "scale_interval":[scale_min,scale_max],"local_ray_limit":_diagnostic(T),
        "slab_error":[_diagnostic(x) for x in J],
        "coordinate_padding":[_diagnostic(x,False) for x in slack],
        "endpoint_error":[_diagnostic(x) for x in Ep],"segment_length":_diagnostic(L),
        "reconstruction_error":_diagnostic(Et),"source_plane_error":_diagnostic(max(coefficients)),
        "field_evaluation_error":_diagnostic(evaluation_error),
        "field_residual":_diagnostic(max(residuals)),"epsilon":_diagnostic(min(epsilon,native_epsilon),False),
        "inverse_norm_upper":inverse_upper,
        "normal_component_bound":_diagnostic(transformed)}


def certify(fields,recipes,bounds,scene,rendering,*,budget,portable=False):
    """Return replaced fields and generic directed admission metadata.

    Call after ordinary scene/resource and authored-transform validation.
    ``budget`` is the actual prepared production geometry budget.  No task,
    camera, material, source rank or authored production name is selected.
    """
    if not fields: return {},{}
    p=_Proof(fields,budget,rendering)
    if scene.film_finite_patches:
        # Coexisting consumers share the actual host construction allowance.
        p.work += scene.film_finite_patches.construction_work
        p.reserve(scene.film_finite_patches.construction_bytes)
    epsilon=Q(rendering["epsilon"]);native_epsilon=_shader_word(rendering["epsilon"])
    if epsilon <= 0 or native_epsilon <= 0: _fail("epsilon must be positive")
    pi=_pi(p)
    world=_incoming(p,rendering["reflection_bounces"])
    domains,limit=_object_domains(p,scene,fields,rendering,portable,pi,world)
    updated={};roots={};trig={}
    for name,field in fields.items():
        updated[name],roots[name]=_root_certificate(p,field,recipes,bounds[name],epsilon,native_epsilon,
                                                     limit,domains[name],pi,trig)
    proof={"arithmetic":"directed rational; 192-bit outward dyadic compression",
        "world_ray_norm":[_diagnostic(world,False),_diagnostic(world)],
        "world_ray_limit":_diagnostic(limit),"work":p.work,"peak_bytes":p.peak,"visits":p.visits,
        "incoming_premise":"finite normalization input squared length in [2^-80,2^120]; finite zero-or-normalized reflection normals",
        "cpu_pose_premise":"actual source inverse Frobenius squared checked against inverse_norm_upper squared once per selected object/tick",
        "boundary":"actual local operands and guarded scale; source/prepared angular identity is separate"}
    # Authored IDs have no reserved metadata names. Keep the two namespaces
    # disjoint even when a selected root is literally named "proof" or "roots".
    return updated,{"roots":roots,"proof":proof}
