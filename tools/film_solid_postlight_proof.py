"""Conditional outward v2 Common and CPU radiance admission.

This bounds the new material arithmetic and the complete mixed sample/effects
chain. It does NOT prove that every legacy SDF hit supplies a valid normal.
For reached ordinary Common direct lighting, the premise is finite hit/light
positions in the consumer's outward ray/track domains, a finite normalized
incident ray, and finite positive-normal evaluated squared lengths (including
their predecessors) for geometric, unbumped shading and stock half-vector
normalization. In particular zero stencils, zero stock half-vectors and an
FTZ-to-zero squared length are outside that Common premise. The unchanged
CPU normalization's finite length <= 1e-12 zero return is inside its separate
domain; an overflowing or nonfinite producer is not. Admission is not evidence
that either premise holds on all rays, nor that Common native output ran.

Under those premises, normalized components fit 5/4, direct dots fit 5 with
rounding, and the existing certified v1 bump fits its 257/256 length ceiling.
The Common saturated shine and CPU's unclamped positive power both fit 2:
(257/256 + 128*2**-53)**64 < 2 for CPU; Common's positive log/exp error is
well below 2. At saturated zero, Common pow may pass through log(0)=-inf
before returning zero: this is a result bound, not an all-instructions-finite
claim. Selected normal/half-vector guards and all renderer behavior remain
unchanged. See the fixture README for the accepted claim and provenance.
"""
from fractions import Fraction as Q
import math
import struct

import film_solid_postlight as postlight
import film_solid_precision as precision
import film_wire_transform
from film_wire_numeric import fp32

_ROUND = {'Common':Q(2)**-24,'CPU':Q(2)**-53}
_MAX = {'Common':(Q(2)-Q(2)**-23)*Q(2)**127,'CPU':(Q(2)-Q(2)**-52)*Q(2)**1023}
_LUMA = (.2126,.7152,.0722)


def _literal(consumer,n):
    if not math.isfinite(float(n)):
        raise ValueError(f'{consumer}: nonfinite radiance control')
    if consumer=='Common':
        # Reproduce _literal's 9-significant-digit HLSL decimal, then its
        # binary32 conversion. Packed material/light evidence is supplied
        # independently; this conversion is only for emitted constants.
        n=struct.unpack('<f',struct.pack('<f',float(format(float(n),'.9g'))))[0]
    return Q(n)


def _check(x,consumer,stage):
    if x<0 or x>_MAX[consumer]:
        raise ValueError(f'{consumer}: cannot certify {stage} as finite')
    return x


def _rounded(x,consumer,stage,*,steps=1):
    if not x:
        return x
    # Coarsely enclose round-to-nearest result by one relative unit per
    # arithmetic step. FTZ can only decrease an absolute-value ceiling.
    # The absolute bound remains conservative for subnormal
    # operations by adding one minimum subnormal per rounded operation.
    floor=Q(2)**(-149 if consumer=='Common' else -1074)
    return _check((x+floor*steps)/(1-steps*_ROUND[consumer]),consumer,stage)


def _sum_bound(x,n,consumer,stage):
    if not x:
        return x
    # k absolute adds of terms <= x obey k*x*(1+u)^k (plus tiny
    # subnormal slack). A bounded-size rational upper bound follows from
    # (1+u)^k <= 1/(1-k*u) for k*u<1. Use fixed blocks of at most
    # 1/(2*u) adds to avoid an exact integer with billions of bits.
    u=_ROUND[consumer]
    block=int(1/(2*u));q,r=divmod(n,block)
    base=Q(2)**q/(1-r*u)
    floor=Q(2)**(-149 if consumer=='Common' else -1074)
    return _check(n*(x+floor)*base,consumer,stage)


def _abs3(values):
    out=tuple(abs(Q(x)) for x in values)
    if len(out)!=3: raise ValueError('expected RGB bounds')
    return out


def prove_effects(consumer,sample_rgb,*,samples,width,height,bloom=None,tone=None):
    """Outward upper magnitudes for the real consumer order, not a simulator."""
    if consumer not in ('Common','CPU'):
        raise ValueError('unknown radiance consumer')
    if any(type(n) is not int or n<1 or n>0xfffffffe for n in (samples,width,height)):
        raise ValueError('invalid native sample/raster bound')
    f=lambda n:_literal(consumer,n)
    rnd=lambda n,s,**kw:_rounded(n,consumer,s,**kw)
    result={'sample_rgb':_abs3(sample_rgb)}
    for x in result['sample_rgb']:
        _check(x,consumer,'input sample')
    if consumer=='Common':
        sums=tuple(_sum_bound(v,samples,consumer,'unnormalized sample sum') for v in result['sample_rgb'])
        # u32->float conversion and Common divide: model divisor drift and
        # reciprocal/multiply. Sample count 1 is exact on both routes.
        c=_ROUND[consumer]
        rgb=sums if samples==1 else tuple(rnd(t/(samples*(1-c)),'sample mean',steps=8) for t in sums)
    else:
        # CPU FrameOracle sums color/samples contributions, not sum-then-divide.
        rgb=tuple(_sum_bound(rnd(v/samples,'divided sample'),samples,consumer,'sample sum')
                  for v in result['sample_rgb'])
    result['mean']=rgb
    # CPU has no bloom when document absent, but generated Common still
    # runs the one radius-zero tap even at omitted/zero gain.
    if bloom is not None or consumer=='Common':
        b=bloom or {}
        radius=b.get('radius',0 if consumer=='Common' else 2)
        if type(radius) is not int or not 0<=radius<0x3fffffff:
            raise ValueError('invalid bloom halo')
        max_count=min(2*radius+1,width)*min(2*radius+1,height)
        if max_count>0xffffffff:
            raise ValueError('bloom population does not fit native count')
        gain=abs(f(b.get('intensity',0.0 if consumer=='Common' else .3)))
        th=f(b.get('threshold',1.0 if consumer=='Common' else .7))
        terms=[rnd(v*w,'bloom luminance product') for v,w in zip(rgb,map(f,_LUMA),strict=True)]
        lum=rnd(rnd(sum(terms[:2]),'bloom luminance partial')+terms[2],'bloom luminance')
        safe_tightening=0 if consumer=='Common' and 0<th<Q(2)**-126 else max(Q(0),2*th)
        gate=max(Q(0),rnd(lum+abs(th),'bloom threshold difference')-safe_tightening)
        # Gate bound uses the subtraction result's absolute upper bound and
        # restores positive-threshold tightening. Thus negative thresholds
        # don't incorrectly decrease the certified worst contribution.
        result['bloom_gate']=gate
        if consumer=='CPU':
            bright=rnd(gate*gain,'gain-before-bloom-tap')
            taps=tuple(rnd(v*bright,'bloom tap') for v in rgb)
            sums=tuple(_sum_bound(z,max_count,consumer,'unnormalized bloom sum') for z in taps)
            # Bound normalized mean at every clipped border count. A smaller
            # divisor also means fewer summands: use the per-tap bound times
            # the terminal relative growth and the small subnormal reserve.
            corr=tuple(rnd(x/max_count,'bloom correction mean',steps=8) for x in sums)
        else:
            taps=tuple(rnd(v*gate,'bloom tap') for v in rgb)
            sums=tuple(_sum_bound(z,max_count,consumer,'unnormalized bloom sum') for z in taps)
            div=rnd(gain,'bloom gain over nonzero count',steps=8)
            # Maximum relative sum growth is attained at max_count. Undo
            # that count before applying absolute gain. Still separately
            # certify the running sum and gain/count even if gain is zero.
            corr=tuple(rnd((x/max_count)*div,'bloom correction mean and gain',steps=8) for x in sums)
        result['bloom_taps']=taps
        result['bloom_sum']=sums
        rgb=tuple(rnd(a+b,'signed post-bloom RGB') for a,b in zip(rgb,corr,strict=True))
    result['post_bloom']=rgb
    if tone is not None:
        exposure=f(tone.get('exposure',1.0))
        gamma=f(tone.get('gamma',2.2))
        if exposure<0 or not Q('.1')-Q(1,10**8)<=gamma<=5 or tone.get('operator','reinhard')!='reinhard':
            raise ValueError('invalid v2 tone controls')
        for v in rgb:
            x=rnd(v*exposure,'tone exposure')
            rnd(1+x,'Reinhard denominator')
        rnd(1/gamma,'tone exponent')
        # x/(1+x) ranges from zero to one mathematically. Finite division
        # can round slightly above one; even max gamma exponent fits easily.
        # Zero output must stay zero at the actual shader lowering.
        rgb=(Q(2),)*3
    result['output']=rgb
    return result



def _packed(consumer,value):
    raw = fp32(value) if consumer=="Common" else float(value)
    if not math.isfinite(raw):
        raise ValueError(f"{consumer}: nonfinite scene radiance input")
    return Q(raw)


def _track_points(light, consumer):
    positions = [light.position]
    if light.position_track is not None:
        positions.extend(key.value for key in light.position_track.keys)
    values = tuple(tuple(_packed(consumer,c) for c in point) for point in positions)
    # validate_scene has already verified the scene's linear/eased tracks.
    # A finite rounded interpolation can still leave the endpoint hull
    # slightly; keep its actual encoded operand and arithmetic allowance.
    u = _ROUND[consumer]
    return tuple((min(row)-64*u*max(1,*map(abs,row)),
                  max(row)+64*u*max(1,*map(abs,row)))
                 for row in zip(*values,strict=True))


def _require_static_receivers(scene, assignments):
    """Keep the existing lit-stock scope without pretending to prove normals."""
    if not any(light.intensity != 0 for light in scene.lights.values()):
        return
    static = film_wire_transform.cached(scene)
    for obj in scene.objects.values():
        assignment = assignments.get(obj.material)
        if assignment is not None and assignment.postlight:
            continue
        if obj.id not in static:
            raise ValueError(f"conditional direct-light scope excludes animated stock receiver {obj.id!r}")


def _light_bound(light, positions, radius, world, consumer):
    """Executed distance prefixes and attenuation, before any color reduction.

    Common computes delta/length before testing intensity. CPU tests intensity
    first. Source flash/lane gains are booleans (film lightAt/FrameOracle), so
    every authored nonzero intensity is potentially active; no disjoint-window,
    shadow, range-separation or cancellation credit is taken here.
    """
    rnd=lambda x,where,steps=1:_rounded(x,consumer,where,steps=steps)
    intensity=abs(_packed(consumer,light.intensity))
    if consumer=="CPU" and not intensity:
        return Q(0)
    if radius<=0 or (consumer=="Common" and radius<Q(2)**-126):
        raise ValueError(f"{consumer}: unsafe packed point-light range")
    for span in (*positions,*world):
        for value in span:
            _check(abs(value),consumer,"prepared light/hit coordinate")
    deltas=[rnd(max(abs(a-q),abs(b-p)),"light delta")
            for (a,b),(p,q) in zip(positions,world,strict=True)]
    squares=[rnd(x*x,"light distance square") for x in deltas]
    norm=rnd(rnd(squares[0]+squares[1],"light squared norm partial")+squares[2],
             "light squared norm",steps=2)
    # A split dot, sqrt and subsequent d*d, or their fused lowering, fit
    # this eight-unit reserve. Check d*d and 1+d*d even though a large
    # denominator would later reduce attenuation. No overflow cancellation.
    distance_square=rnd(norm,"rounded distance square",steps=8)
    rnd(1+distance_square,"attenuation denominator",steps=2)
    if not intensity:
        return Q(0)
    # The reached distance gate supplies 0 <= d/range < 1 and a nonzero
    # normal divisor. Common saturates the falloff; CPU squares 1-d/range.
    # Eight units cover reciprocal/multiply division, rather than charging
    # one nominal rounding for an unspecified lowering.
    ratio=rnd(Q(1),"reached distance/range",steps=8 if consumer=="Common" else 1)
    rnd(1+ratio,"falloff subtraction")
    active=rnd(intensity,"active light intensity")
    if consumer=="Common":
        falloff=Q(1)  # saturate is an exact [0,1] range restriction
        numerator=rnd(rnd(active*falloff,"first intensity/falloff product")*falloff,
                      "second intensity/falloff product")
        return rnd(numerator,"attenuation division",steps=8)
    falloff=rnd(Q(1),"CPU falloff difference")
    squared=rnd(falloff*falloff,"CPU squared falloff",steps=2)
    numerator=rnd(squared*active,"CPU falloff/intensity product")
    return rnd(numerator,"CPU attenuation division")


def _direct_bound(scene, assignments, lights, world, rendering, consumer):
    rnd=lambda x,where,steps=1:_rounded(x,consumer,where,steps=steps)
    pack=lambda x:_packed(consumer,x)
    missed=[rnd(abs(_literal(consumer,v))+rnd(Q(5,4)*_literal(consumer,k),"miss gradient"),"miss radiance")
            for v,k in zip(rendering["miss_radiance"],(.10,.14,.22),strict=True)]
    upper=list(missed)
    # One prefix per authored light, including Common's zero-intensity
    # prefixes. Reuse its bound for every material, never only opted slots.
    light_bounds=tuple((light,_light_bound(light,positions,radius,world,consumer))
                       for light,positions,radius in lights)
    used={obj.material for obj in scene.objects.values()}
    for name in sorted(used):
        m=scene.materials[name]
        bound=assignments.get(name)
        selected=bound is not None and bound.postlight is not None
        if bound is not None and bound.color is not None:
            _,a,b=bound.color
            base=[rnd(max(abs(pack(l)),abs(pack(h))),"prelight color",steps=16) for l,h in zip(a,b,strict=True)]
        else:
            base=[abs(pack(x)) for x in m.base_color[:3]]
        emission=[abs(pack(x)) for x in m.emission]
        ambient=[rnd(_literal(consumer,.025)+rnd(b*_literal(consumer,.04),"ambient color"),"ambient sum") for b in base]
        direct=list(ambient)
        if consumer=="Common":
            direct=[rnd(a+e,"emissive base") for a,e in zip(direct,emission,strict=True)]
        metal=rnd(Q(1,4)+abs(pack(m.metallic)),"metal strength",steps=2)
        strength=rnd(abs(pack(m.specular))*metal,"specular strength",steps=2)
        for light,attenuation in light_bounds:
            if not attenuation:
                continue
            for c,k in enumerate(map(lambda v:abs(pack(v)),light.color)):
                if consumer=="Common":
                    # Preserve the Common expression's predecessors, also
                    # allowing split products and contracted multiply/adds.
                    shine_spec=rnd(2*abs(pack(m.specular)),"shine/specular product",steps=2)
                    highlight=rnd(shine_spec*metal,"highlight/metal product",steps=2)
                    raw=rnd(rnd(base[c]*5,"diffuse factor",steps=2)+highlight,"direct factor",steps=2)
                    value=rnd(rnd(raw*k,"light color product",steps=2)*attenuation,"attenuated light",steps=2)
                    direct[c]=rnd(direct[c]+value,"direct color sum",steps=2)
                else:
                    diffuse=rnd(rnd(rnd(base[c]*k,"diffuse color product")*5,"diffuse cosine")*attenuation,"attenuated diffuse")
                    specular=rnd(rnd(rnd(2*strength,"specular power")*k,"specular color product")*attenuation,"attenuated specular")
                    direct[c]=rnd(rnd(direct[c]+diffuse,"direct diffuse add")+specular,"direct specular add")
        if consumer=="CPU":
            direct=[rnd(a+e,"emissive result") for a,e in zip(direct,emission,strict=True)]
        if selected:
            direct=[rnd(x*2,"selected postlight product") for x in direct]
        upper=[max(x,y) for x,y in zip(upper,direct,strict=True)]
    return tuple(upper)


def certify(scene,settings,dispatch,packed):
    """Conditional magnitude bound for layered materials or finite effects.

    The finite consumer reuses this complete mixed-scene/effects proof even
    without a postlight assignment. Its static receiver and normalization
    premises are unchanged; this is not a geometry or hit-parity certificate.
    """
    from nw13_film import _literal as emitted
    rendering=settings["rendering"]
    effects=settings.get("effects",{})
    eps=float(rendering["epsilon"])
    limit=float(rendering["max_distance"])
    native_eps=fp32(float(emitted(eps)))
    native_limit=fp32(float(emitted(limit)))
    assignments=scene.film_solid_surfaces or {}
    slots=tuple((obj,assignments[obj.material].postlight)
                for obj in scene.objects.values()
                if obj.material in assignments and assignments[obj.material].postlight is not None)
    rounded_bounds=[]
    def upward_float(value):
        candidate=float(value)
        return math.nextafter(candidate,math.inf) if Q(candidate)<value else candidate
    try:
        _require_static_receivers(scene,assignments)
        for consumer,_,world,error in precision._ray_domains(scene,(0,0),(Q(native_limit),Q(limit)),
                                                             (Q(native_eps),Q(eps))):
            outward=tuple(precision._wide(span,delta) for span,delta in zip(world,error,strict=True))
            for obj, recipe in slots:
                inv=packed[obj.id] if consumer=="Common" else scene.film_portable_transforms[obj.id]
                course=tuple(precision.phase_error(inv,recipe.course.axes,recipe.course.phase,world,error))
                wash=tuple(precision.phase_error(inv,recipe.wash.axes,recipe.wash.phase,world,error))
                factors=postlight.factor_error_bound(recipe,course,wash)
                rounded=isinstance(recipe.course,postlight.RoundedRectArray)
                if max(*course,*wash)>=Q(1,256) or (not rounded and max(factors)>=Q(1,255)):
                    raise ValueError(f"{consumer}: postlight phase/factor cannot be certified for {obj.id!r}")
                if rounded:
                    # The exact fractions are the authority. Decimal diagnostics
                    # round upward too, rather than understating a rational bound.
                    rounded_bounds.append(dict(receiver=obj.id,material=obj.material,consumer=consumer,
                        pattern="rounded_rect_array",criterion="finite_reported_factor_bound",
                        course_phase_upper=list(map(upward_float,course)),course_phase_fraction=list(map(str,course)),
                        wash_phase_upper=list(map(upward_float,wash)),wash_phase_fraction=list(map(str,wash)),
                        factor_upper=list(map(upward_float,factors)),factor_fraction=list(map(str,factors))))
            lights=tuple((light,_track_points(light,consumer),_packed(consumer,light.range))
                         for light in scene.lights.values())
            upper=_direct_bound(scene,assignments,lights,outward,rendering,consumer)
            prove_effects(consumer,upper,samples=rendering["samples"],width=dispatch.width,height=dispatch.height,
                          bloom=effects.get("bloom"),tone=effects.get("tonemap"))
    except (OverflowError,ValueError,TypeError) as error:
        context=(f"solid_surface v{settings['solid_surface']['version']}"
                 if "solid_surface" in settings else "finite_patches effects")
        raise ValueError(f"{context}: {error}") from None
    # Keep every v1/v2 report byte unchanged. This new report is conditional
    # material arithmetic, not hit parity, image error or fidelity acceptance.
    return rounded_bounds or None
