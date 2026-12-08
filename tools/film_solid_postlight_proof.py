"""Outward v2-only Common and reference radiance admission."""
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


def _prove_unselected(scene, assignments, bounds, packed, lights, world_peak, eps, authored_eps, consumer):
    """Use a strict separating axis before an unselected normal is inspected.

    The initial proof recognises light exclusion, not arbitrary gradient
    conditioning. It refuses overlaps instead of changing legacy diffuse,
    half-vector, shadow or bump behavior on other material slots.
    """
    if not lights:
        return
    from nw13_render import invert_matrix
    from nw13_scene import world_matrix

    static = film_wire_transform.cached(scene)
    u = _ROUND[consumer]
    for obj in scene.objects.values():
        assignment = assignments.get(obj.material)
        if assignment is not None and assignment.postlight:
            continue
        if obj.id not in static:
            raise ValueError(f"{consumer}: nonconsumer normal not certified for animated receiver {obj.id!r}")
        # A canonical portable inverse only proves isolation, not which
        # transform either renderer actually uses to trace. Common uses
        # the validated NFS1 row (portable whole-film or legacy standalone);
        # CPU computes the inverse of its legacy libm world matrix.
        inverse = packed[obj.id] if consumer=="Common" else invert_matrix(world_matrix(scene,obj.id,0))
        # Common reads the same expanded local field endpoints as the
        # scene-table writer, quantized to f32; CPU reads the authored
        # double bounds. Include possible native flush-to-zero in the
        # outward local interval rather than relying on a transformed
        # broad-phase leaf (which can use a third representation).
        local = bounds[obj.geometry].expanded(4*authored_eps)
        lower,upper = local.minimum,local.maximum
        if consumer=="Common":
            def outward_end(value,combine):
                packed_end=fp32(value)
                if 0 < abs(packed_end) < 2.0**-126:
                    return combine(value,packed_end,0.)
                return combine(value,packed_end)
            lower=tuple(outward_end(v,min) for v in lower)
            upper=tuple(outward_end(v,max) for v in upper)
        low,high = film_wire_transform.static_bounds((lower,upper),inverse)
        forward = film_wire_transform._exact_forward(inverse)
        inverse_norm=max(sum(abs(Q(x)) for x in row[:3]) for row in inverse[:3])
        forward_norm=max(sum(abs(x) for x in row[:3]) for row in forward)
        shift=max(abs(Q(row[3])) for row in inverse[:3])
        # Static slab y = M x + a is marched with a separately normalized
        # direction and recovered world t. Bound the evaluated local
        # coordinate between slab faces (rounded subtract/divide, the product
        # back into direction, origin/point sums); bound reconstruction back
        # to x using the *stored* inverse block, allowing either sign. Absolute
        # terms (not the cancelled result) are used on both sides.
        world_abs=max(world_peak,*map(abs,map(Q,low)),*map(abs,map(Q,high)))
        local_abs=inverse_norm*world_abs+shift
        pad=eps+512*u*(1+world_abs+forward_norm*(1+local_abs))
        for light, positions, radius in lights:
            # One strictly separated axis suffices for the actual Euclidean
            # range gate. Include the CPU/float32 track endpoints, distance
            # rounding, and a margin for the packed positive range.
            distance_slack=64*u*max(1,world_abs,*(abs(x) for row in positions for x in row),radius)
            if not any(a-Q(v)>radius+pad+distance_slack or Q(w)-b>radius+pad+distance_slack
                       for v,w,(a,b) in zip(high,low,positions,strict=True)):
                raise ValueError(f"{consumer}: nonconsumer normal not certified: light {light.id!r} may reach {obj.id!r}")


def _direct_bound(scene, assignments, lights, world, rendering, consumer):
    rnd=lambda x,where,steps=1:_rounded(x,consumer,where,steps=steps)
    pack=lambda x:_packed(consumer,x)
    world_peak=max(abs(x) for row in world for x in row)
    missed=[rnd(abs(_literal(consumer,v))+rnd(Q(5,4)*_literal(consumer,k),"miss gradient"),"miss radiance")
            for v,k in zip(rendering["miss_radiance"],(.10,.14,.22),strict=True)]
    upper=list(missed)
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
        if selected:
            strength=rnd(abs(pack(m.specular))*rnd(Q(1,4)+abs(pack(m.metallic)),"metal strength"),"specular strength")
            for light,positions,radius in lights:
                # The guarded active distance is positive and normal; native
                # length and d*d are computed even before attenuation. The
                # camera/ray domain contains every actual stock selected hit.
                deltas=[rnd(max(abs(a-q),abs(b-p)),"light delta")
                        for (a,b),(p,q) in zip(positions,world,strict=True)]
                squares=[rnd(x*x,"light distance square") for x in deltas]
                rnd(1+rnd(sum(squares),"light squared norm",steps=8),"attenuation denominator",steps=8)
                # The native d/range is only evaluated after the actual
                # distance gate. Certified normals and guarded point
                # direction components are bounded by 1.25, so 5 encloses
                # the geometric/shading dot including roundoff. Common's
                # shine input is saturated. CPU normalized directions keep
                # the unclamped power bounded by 2 with large margin.
                intensity=rnd(abs(pack(light.intensity)),"active light intensity",steps=16)
                for c,k in enumerate(map(lambda v:abs(pack(v)),light.color)):
                    if consumer=="Common":
                        raw=rnd(rnd(base[c]*5,"diffuse factor")+strength,"direct factor")
                        value=rnd(rnd(raw*k,"light color product")*intensity,"attenuated light")
                        direct[c]=rnd(direct[c]+value,"direct color sum")
                    else:
                        diffuse=rnd(rnd(rnd(base[c]*k,"diffuse color product")*5,"diffuse cosine")*intensity,"attenuated diffuse")
                        specular=rnd(rnd(rnd(2*strength,"specular power")*k,"specular color product")*intensity,"attenuated specular")
                        direct[c]=rnd(rnd(direct[c]+diffuse,"direct diffuse add")+specular,"direct specular add")
        if consumer=="CPU":
            direct=[rnd(a+e,"emissive result") for a,e in zip(direct,emission,strict=True)]
        if selected:
            direct=[rnd(x*2,"selected postlight product") for x in direct]
        upper=[max(x,y) for x,y in zip(upper,direct,strict=True)]
    return tuple(upper)


def certify(scene,settings,dispatch,bounds,packed):
    from nw13_film import _literal as emitted
    rendering=settings["rendering"]
    effects=settings.get("effects",{})
    eps=float(rendering["epsilon"])
    limit=float(rendering["max_distance"])
    native_eps=fp32(float(emitted(eps)))
    native_limit=fp32(float(emitted(limit)))
    assignments=scene.film_solid_surfaces
    slots=tuple((obj,assignments[obj.material].postlight)
                for obj in scene.objects.values()
                if obj.material in assignments and assignments[obj.material].postlight is not None)
    try:
        for consumer,_,world,error in precision._ray_domains(scene,(0,0),(Q(native_limit),Q(limit)),
                                                             (Q(native_eps),Q(eps))):
            outward=tuple(precision._wide(span,delta) for span,delta in zip(world,error,strict=True))
            for obj, recipe in slots:
                inv=packed[obj.id] if consumer=="Common" else scene.film_portable_transforms[obj.id]
                course=tuple(precision.phase_error(inv,recipe.course.axes,recipe.course.phase,world,error))
                wash=tuple(precision.phase_error(inv,recipe.wash.axes,recipe.wash.phase,world,error))
                if max(*course,*wash)>=Q(1,256) or max(postlight.factor_error_bound(recipe,course,wash))>=Q(1,255):
                    raise ValueError(f"{consumer}: postlight phase/factor cannot be certified for {obj.id!r}")
            lights=tuple((light,_track_points(light,consumer),_packed(consumer,light.range))
                         for light in scene.lights.values() if _packed(consumer,light.intensity)!=0)
            if any(radius<=0 or (consumer=="Common" and radius<Q(2)**-126) for _,_,radius in lights):
                raise ValueError(f"{consumer}: unsafe packed point-light range")
            _prove_unselected(scene,assignments,bounds,packed,lights,max(abs(x) for row in outward for x in row),
                              Q(native_eps if consumer=="Common" else eps),eps,consumer)
            upper=_direct_bound(scene,assignments,lights,outward,rendering,consumer)
            prove_effects(consumer,upper,samples=rendering["samples"],width=dispatch.width,height=dispatch.height,
                          bloom=effects.get("bloom"),tone=effects.get("tonemap"))
    except (OverflowError,ValueError,TypeError) as error:
        raise ValueError(f"solid_surface v2: {error}") from None
