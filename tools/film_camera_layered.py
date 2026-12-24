"""Finite Hermite and ordered local rotation for Common camera optics."""
from dataclasses import dataclass, replace
from math import atan, degrees, hypot, sin

from film_camera_envelope import Certificate, checked_sine
from film_quad_source import PI, TAU, sincos
from film_wire_numeric import fp32
from nw06_retained_geometry_wire import GRADIENTS, permutation


PERMUTATION = tuple(permutation()[:256])


def add(a,b):
    return fp32(a+b)


def subtract(a,b):
    return fp32(a-b)


def multiply(a,b):
    return fp32(a*b)


def divide(a,b):
    return fp32(a/b)


def dot3(a,b):
    return add(add(multiply(a[0],b[0]),multiply(a[1],b[1])),multiply(a[2],b[2]))


def matrix_product(local,previous):
    columns=tuple(zip(*previous,strict=True))
    return tuple(tuple(dot3(row,column) for column in columns) for row in local)


def basis(angles):
    (sa,ca),(sb,cb),(sc,cc)=map(sincos,angles)
    return ((multiply(cb,cc),multiply(cb,sc),-sb),
            (add(-multiply(ca,sc),multiply(multiply(sa,sb),cc)),
             add(multiply(ca,cc),multiply(multiply(sa,sb),sc)),multiply(sa,cb)),
            (add(multiply(sa,sc),multiply(multiply(ca,sb),cc)),
             add(-multiply(sa,cc),multiply(multiply(ca,sb),sc)),multiply(ca,cb)))


def _lerp(a,b,t):
    return tuple(add(x,multiply(subtract(y,x),t)) for x,y in zip(a,b,strict=True))


def vector_perlin(position):
    indices,weights=[],[]
    for coordinate in position:
        cell=round(subtract(coordinate,.5))
        q=min(1.,max(0.,subtract(coordinate,cell)))
        weights.append(multiply(multiply(multiply(q,q),q),
                                add(10.,multiply(q,subtract(multiply(6.,q),15.)))))
        indices.append(cell & 255)
    x,y,z=indices

    def corner(a,b,c):
        first=PERMUTATION[a&255]
        second=PERMUTATION[(first+b)&255]
        return GRADIENTS[PERMUTATION[(second+c)&255]&15]

    low=_lerp(_lerp(corner(x,y,z),corner(x+1,y,z),weights[0]),
              _lerp(corner(x,y+1,z),corner(x+1,y+1,z),weights[0]),weights[1])
    high=_lerp(_lerp(corner(x,y,z+1),corner(x+1,y,z+1),weights[0]),
               _lerp(corner(x,y+1,z+1),corner(x+1,y+1,z+1),weights[0]),weights[1])
    return _lerp(low,high,weights[2])


@dataclass(frozen=True)
class Layer:
    mode: int
    amplitude: tuple
    frequency: tuple

    def angles(self,time):
        if self.mode&15 == 1:
            ramp,local=time,subtract(1.,time)
        else:
            ramp,local=fp32(sin(multiply(time,PI))),time
        if self.mode&32:
            vector=vector_perlin(tuple(multiply(local,f) for f in self.frequency))
        else:
            vector=tuple(multiply(multiply(fp32(sin(multiply(multiply(local,f),TAU))),a),ramp)
                         for f,a in zip(self.frequency,self.amplitude,strict=True))
        return tuple(multiply(multiply(v,a),ramp) for v,a in zip(vector,self.amplitude,strict=True))


@dataclass(frozen=True)
class Segment:
    first: float
    last: float
    left: tuple
    right: tuple
    outgoing: tuple
    incoming: tuple
    denominators: tuple

    def at(self,phase):
        width=subtract(self.last,self.first)
        u=divide(subtract(phase,self.first),width)
        squared=multiply(u,u)
        cube=multiply(squared,u)
        # Keep the original multiplication and accumulation sequence.
        f1=add(subtract(multiply(multiply(multiply(2.,u),u),u),multiply(multiply(3.,u),u)),1.)
        f2=add(multiply(multiply(multiply(-2.,u),u),u),multiply(multiply(3.,u),u))
        f3=divide(multiply(add(subtract(cube,multiply(multiply(2.,u),u)),u),width),self.denominators[0])
        f4=divide(multiply(subtract(cube,squared),width),self.denominators[1])
        samples=[]
        for a,b,c,d in zip(self.left,self.right,self.outgoing,self.incoming,strict=True):
            samples.append(add(add(add(multiply(f1,a),multiply(f2,b)),multiply(f3,c)),multiply(f4,d)))
        return tuple(samples)

    def bounds(self):
        width=self.last-self.first
        output=[]
        for a,b,c,d in zip(self.left,self.right,self.outgoing,self.incoming,strict=True):
            c*=width/self.denominators[0]
            d*=width/self.denominators[1]
            hull=(a,a+c/3,b-d/3,b)
            # Outward reserve covers the packed source-time conversion,
            # four Hermite weights and their rounded coefficient products.
            margin=(1.+abs(a)+abs(b)+abs(c)+abs(d))*2**-14
            output.append((min(hull)-margin,max(hull)+margin))
        return tuple(output)


def segments(keys):
    segments=[]
    for index in range(1,len(keys)):
        p1,p2=keys[index-1],keys[index]
        begin,stop=p1[0],p2[0]
        width=subtract(stop,begin)
        if index==1:
            p0,t0,sign0=p2,subtract(begin,width),-1.
        else:
            p0,t0,sign0=keys[index-2],keys[index-2][0],1.
        if index==len(keys)-1:
            p3,t3,sign3=p1,add(stop,width),-1.
        else:
            p3,t3,sign3=keys[index+1],keys[index+1][0],1.
        outgoing=tuple(add(multiply(sign0,subtract(b,a)),subtract(c,b))
                       for a,b,c in zip(p0[1:],p1[1:],p2[1:],strict=True))
        incoming=tuple(add(subtract(c,b),multiply(sign3,subtract(d,c)))
                       for b,c,d in zip(p1[1:],p2[1:],p3[1:],strict=True))
        denominators=(add(width,subtract(begin,t0)),add(width,subtract(t3,stop)))
        segments.append(Segment(begin,stop,p1[1:],p2[1:],outgoing,incoming,denominators))
    return tuple(segments)


@dataclass(frozen=True)
class LayeredOptics:
    aspect: tuple
    offset: float
    span: float
    duration: int
    segments: tuple
    layers: tuple

    @property
    def prepare_work(self):
        # Three local Euler matrices, two bounded oscillator evaluations,
        # one Hermite segment, vector Perlin and two matrix products.
        return 1024+16*len(self.segments)

    @property
    def eye_bounds(self):
        boxes=tuple(segment.bounds() for segment in self.segments)
        return tuple((min(box[i][0] for box in boxes),max(box[i][1] for box in boxes)) for i in range(3))

    def rectangle(self,width,height):
        from film_camera_optics import content_rectangle

        return content_rectangle(self.aspect,width,height)

    def pose(self,tick):
        phase=add(self.offset,multiply(self.span,divide(min(tick,self.duration),self.duration)))
        segment=next((row for row in self.segments if phase<row.last),self.segments[-1])
        sample=segment.at(phase)
        orientation=basis(tuple(multiply(value,TAU) for value in sample[3:]))
        if 0. < phase < 1.:
            for layer in self.layers:
                orientation=matrix_product(basis(layer.angles(phase)),orientation)
        return sample[:3],orientation

    def camera(self,base,tick):
        eye,orientation=self.pose(tick)
        # Authored eye keys already use the reflected-X source chart. Apply
        # the same reflection to the two direction rows at this boundary.
        up=orientation[1]
        forward=orientation[2]
        up=(-up[0],up[1],up[2])
        forward=(-forward[0],forward[1],forward[2])
        target=tuple(add(a,b) for a,b in zip(eye,forward,strict=True))
        length=hypot(*forward)
        return replace(base,position=eye,target=target,up=up,forward=tuple(v/length for v in forward))


@dataclass(frozen=True)
class ZoomLayer(Layer):
    def angles(self, phase):
        ramp = {35: 1., 32: subtract(1., phase), 1: phase, 3: 1.}[self.mode]
        local = subtract(1., phase) if self.mode == 1 else phase
        coordinate = tuple(multiply(local, f) for f in self.frequency)
        if self.mode & 32:
            vector = vector_perlin(coordinate)
        else:
            # The first store follows the double sine AND its two double
            # products. Only the second gain has two binary32 products.
            def first_gain(x, amplitude):
                angle = multiply(x, TAU)
                return fp32(checked_sine(x, angle, sin(angle))*amplitude*ramp)

            vector = tuple(first_gain(x, a) for x, a in zip(coordinate, self.amplitude, strict=True))
        return tuple(multiply(multiply(x, a), ramp)
                     for x, a in zip(vector, self.amplitude, strict=True))


@dataclass(frozen=True)
class ZoomOptics(LayeredOptics):
    certificate: Certificate

    @property
    def enclosure(self):
        return self.certificate.channels

    @property
    def prepare_work(self):
        return super().prepare_work + 128

    @property
    def eye_bounds(self):
        return self.enclosure[:3]

    def presentation_tick(self, tick):
        if type(tick) is not int and not (type(tick) is float and tick.is_integer()):
            raise ValueError("camera_optics: expected finite integer presentation tick")
        return min(self.duration, max(0, int(tick)))

    def pose(self, tick):
        i = self.presentation_tick(tick)
        active = 0 < i < self.duration
        if active:
            phase = min(1 - 2**-24, max(2**-24, divide(i, self.duration)))
            row = next(piece for piece in self.segments if phase < piece.last)
            sample = row.at(phase)
        else:
            sample = self.segments[0].left if not i else self.segments[-1].right
        turns = sample[3:6]
        if max(map(abs, turns)) < fp32(1e-6):
            orientation = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
        else:
            orientation = basis(tuple(multiply(t, TAU) for t in turns))
        if active:
            for layer in self.layers:
                orientation = matrix_product(basis(layer.angles(phase)), orientation)
        return sample[:3], orientation, sample[6]

    def camera(self, base, tick):
        from nw13_scene import ZoomCameraState, _normalize

        eye, orientation, zoom = self.pose(tick)
        up, forward = ((-x, y, z) for x, y, z in orientation[1:])
        target = tuple(add(x, y) for x, y in zip(eye, forward, strict=True))
        direction = tuple(subtract(x, y) for x, y in zip(target, eye, strict=True))
        aspect = fp32(base.aspect)
        tangent = divide(1., multiply(aspect, zoom))
        state = replace(base, position=eye, target=target, up=up, forward=_normalize(direction),
                        aspect=aspect, near=fp32(base.near), far=fp32(base.far),
                        fov_degrees=degrees(2*atan(tangent)))
        return ZoomCameraState(**vars(state), vertical_tangent=tangent)


# Closed Event81 source-clock domain. The largest admitted numerator even
# at the inspection endpoint is below 2**31; every delta is exact FP32.
BUZZ_BEGIN = 7286004
BUZZ_END = 7873585
BUZZ_DURATION = BUZZ_END - BUZZ_BEGIN
BUZZ_Q16_ORIGIN = 496 << 16
BUZZ_Q16_SPAN = 40 << 16
BUZZ_Q16_STRIDE = BUZZ_Q16_SPAN // 8


@dataclass(frozen=True)
class BuzzZoomOptics(ZoomOptics):
    """Standalone-only exact Event81 integer transport without Shaker."""

    @property
    def prepare_work(self):
        return super().prepare_work + 32

    def presentation_tick(self, tick):
        if type(tick) is not int or not 0 <= tick < self.duration:
            raise ValueError("camera_optics: Buzz playback requires an in-range integer tick")
        return tick

    def phase_address(self, tick):
        tick = self.presentation_tick(tick)
        sample = (147 * (BUZZ_BEGIN + tick)) // 160
        beats, remainder = divmod(sample, 13496)
        delta = (beats << 16) + ((remainder << 16) // 13496) - BUZZ_Q16_ORIGIN
        segment, within = divmod(delta, BUZZ_Q16_STRIDE)
        if not 0 <= segment < len(self.segments):
            raise ValueError("camera_optics: Buzz phase escaped its authored segment range")
        return delta, segment, within

    def terminal_knot(self):
        """Inspection only; the exclusive playback tick never selects it."""
        return self.segments[-1].right

    def pose(self, tick):
        delta, segment, within = self.phase_address(tick)
        row = self.segments[segment]
        sample = row.left if not within else row.at(divide(delta, BUZZ_Q16_SPAN))
        turns = sample[3:6]
        if max(map(abs, turns)) < fp32(1e-6):
            orientation = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
        else:
            orientation = basis(tuple(multiply(t, TAU) for t in turns))
        return sample[:3], orientation, sample[6]


@dataclass(frozen=True)
class SampleCropZoomOptics(ZoomOptics):
    """Existing bounded zoom/Mode35 on one authenticated source crop (CPU)."""

    clock: object
    thresholds: tuple[int, ...]

    def presentation_tick(self, tick):
        return self.clock.check_tick(tick)

    def pose_at_phase(self, delta, phase):
        from bisect import bisect_right

        segment = bisect_right(self.thresholds, delta)-1
        if not 0 <= segment < len(self.segments):
            raise ValueError("camera_optics: source crop escaped its finite key range")
        row = self.segments[segment]
        sample = row.left if phase == row.first else row.at(phase)
        turns = sample[3:6]
        if max(map(abs, turns)) < fp32(1e-6):
            orientation = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
        else:
            orientation = basis(tuple(multiply(t, TAU) for t in turns))
        if 0. < phase < 1.:
            orientation = matrix_product(basis(self.layers[0].angles(phase)), orientation)
        return sample[:3], orientation, sample[6]

    def pose(self, tick):
        delta, phase = self.clock.sample(tick)
        return self.pose_at_phase(delta, phase)


def shader_data(optics,literal):
    def array(kind,name,values):
        joined=",".join(literal(value) for value in values)
        return f"static const {kind} {name}[{len(values)}]={{{joined}}};\n"

    rows=optics.segments
    output=f"#define NW_OPTICS_SEGMENTS {len(rows)}u\n"
    output+=array("float4","nwOpticsClock",[(r.first,r.last,*r.denominators) for r in rows])
    for attribute in ("left","right","outgoing","incoming"):
        values=[getattr(row,attribute) for row in rows]
        output+=array("float3","nwOpticsEye"+attribute.title(),[item[:3] for item in values])
        output+=array("float3","nwOpticsAngles"+attribute.title(),[item[3:6] for item in values])
        if isinstance(optics, ZoomOptics):
            output+=array("float","nwOpticsZoom"+attribute.title(),[item[6] for item in values])
    if not isinstance(optics, BuzzZoomOptics):
        output+=array("uint","nwOpticsModes",[row.mode for row in optics.layers])
        output+=array("float3","nwOpticsAmplitude",[row.amplitude for row in optics.layers])
        output+=array("float3","nwOpticsFrequency",[row.frequency for row in optics.layers])
        output+=array("uint","nwOpticsPerm",PERMUTATION)
        output+=array("float3","nwOpticsGrad",GRADIENTS)
    return output
