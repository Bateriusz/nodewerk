"""CPU pose ownership for one source-sampled rigid actor and finite road cohort."""
from dataclasses import dataclass
import math

from film_camera_layered import TAU, basis
from film_wire_numeric import fp32

KEY = "source_pose"


def fail(reason):
    raise ValueError(f"{KEY}: {reason}")


def scalar(value, low, high):
    if type(value) not in (int,float) or not low <= value <= high:
        fail(f"expected finite scalar in [{low},{high}]")
    return fp32(value)


def vector(value, n, low, high):
    if type(value) is not list or len(value) != n:
        fail(f"expected {n} finite vector components")
    return tuple(scalar(x,low,high) for x in value)


def _neutral(obj, *, anchored=False):
    return (obj.parent is None and not obj.tracks and obj.rotation == (0.,0.,0.) and
            obj.scale == (1.,1.,1.) and (anchored or obj.position == (0.,0.,0.)))


def _mult(point, rows):
    return tuple(sum(a*b for a,b in zip(point,column,strict=True)) for column in zip(*rows,strict=True))


def _chart(point):
    # The current reusable source chart is a reflected X and 32 units per
    # Common unit. It is an exact dyadic coordinate basis, not a demo ID.
    return -point[0]/32,point[1]/32,point[2]/32


def _source(point):
    return -32*point[0],32*point[1],32*point[2]


@dataclass(frozen=True)
class SourceRigidFrame:
    local: tuple
    outer: tuple
    origin: tuple[float,float,float]
    bob_y: float
    motion_z: float
    q: float

    def point(self, point):
        a,b,c = _mult(_source(point), self.local)
        rotated = _mult((a,b+self.bob_y,c), self.outer)
        return _chart((rotated[0]+self.origin[0],rotated[1]+self.origin[1],
                       rotated[2]+self.origin[2]+self.motion_z))

    def matrix(self):
        c = self.point((0.,0.,0.))
        axes = tuple(tuple(a-b for a,b in zip(self.point(axis),c,strict=True))
                     for axis in ((1.,0.,0.),(0.,1.,0.),(0.,0.,1.)))
        return tuple(tuple(col[i] for col in axes)+(c[i],) for i in range(3))+((0.,0.,0.,1.),)

    def receiver(self, base):
        # Same source scalar, rounded in the source addition before chart
        # conversion, so owning tile and UV move at an actual seam.
        z = fp32(fp32(32*base[2][3])+fp32(self.motion_z))/32
        return base[:2]+(base[2][:3]+(z,),base[3])


@dataclass(frozen=True)
class SourcePose:
    clock: object
    actor: str
    points: tuple[str, ...]
    receivers: tuple[str, ...]
    turns_per_phase: tuple[float,...]
    bob: tuple[float,float]
    outer_y_turn: float
    origin: tuple[float,float,float]
    rate_z: float

    def frame(self, tick):
        q = self.clock.phase(tick)
        local = basis(tuple(math.tau*q*rate for rate in self.turns_per_phase))
        outer = basis((0., math.tau*self.outer_y_turn, 0.))
        return SourceRigidFrame(local,outer,self.origin,self.bob[0]*math.sin(math.tau*self.bob[1]*q),self.rate_z*q,q)


def admit(settings, scene, clock, recipes):
    raw=settings.get(KEY)
    keys={"version","motion","actor","point_lights","receivers"}
    if type(raw) is not dict or set(raw)!=keys or type(raw["version"]) is not int or raw["version"]!=1:
        fail("expected closed bounded actor, point and receiver ownership")
    actor,lights,receivers=(raw[k] for k in ("actor","point_lights","receivers"))
    if (type(actor) is not str or actor not in scene.objects or type(lights) is not list or
            not 1<=len(lights)<=2 or any(type(x) is not str for x in lights) or
            len(set(lights))!=len(lights) or not set(lights)<=set(scene.lights) or
            type(receivers) is not list or not 1<=len(receivers)<=4 or
            any(type(x) is not str for x in receivers) or len(set(receivers))!=len(receivers) or
            set(receivers)!=set(scene.film_finite_receivers) or actor in receivers):
        fail("source ownership needs one actor, up to two points and exactly its finite receivers")
    moving_objects = {actor, *receivers}
    if any(entry.parent in moving_objects for entry in scene.objects.values()):
        fail("source actor and moving receivers cannot have object descendants")
    if any(key in settings for key in ("source_point_lights","transport_script","effects","particles",
            "finite_patches","ordered_planar_layers","ordered_ribbons","media","unlit_uv",
            "convex_fields","analytic_surfaces","solid_surface","projected_surface","screen_layers")):
        fail("independent motion, alternate geometry or effects cannot also own source presentation")
    obj=scene.objects[actor]
    if not _neutral(obj) or recipes[obj.geometry]["operator"]!="nw.geom.box":
        fail("source actor requires one neutral centered stock box owner")
    for key in lights:
        light=scene.lights[key]
        if (light.type!="point" or light.position_track is not None or not 0<light.range<=256 or
                max(map(abs,light.position))>8):
            fail("moving points must be finite untracked local point owners")
    for key in receivers:
        receiver=scene.film_finite_receivers[key]
        if not _neutral(scene.objects[key],anchored=True) or receiver.axis!=1 or receiver.front!=1:
            fail("moving receiver ownership requires the original untracked top rectangles")
    policy=scene.film_point_shadow_casters
    if policy is None or policy.lights != ():
        fail("source CPU point and receiver cohort requires an explicit empty cast set")
    motion=raw["motion"]
    if type(motion) is not dict or set(motion)!={"turns_per_phase","bob","outer_y_turn","source_origin","source_z_per_phase"}:
        fail("expected bounded source-chart rotation, sine bob and one tangential translation")
    t=vector(motion["turns_per_phase"],3,-1,1)
    bob=vector(motion["bob"],2,0,16)
    outer=scalar(motion["outer_y_turn"],-1,1)
    origin=vector(motion["source_origin"],3,-1024,1024)
    z=scalar(motion["source_z_per_phase"],-256,256)
    return SourcePose(clock,actor,tuple(lights),tuple(receivers),t,bob,outer,origin,z)


def certify(scene, bounds, epsilon):
    """Independent continuous CPU swept bounds for the only dynamic owners."""
    pose=scene.film_source_pose
    lo_t,hi_t=pose.clock.crop
    z0,z1=sorted((pose.rate_z*lo_t/32,pose.rate_z*hi_t/32))
    margin=2**-10
    center=_chart(pose.origin)
    bob=pose.bob[0]/32
    obj=scene.objects[pose.actor]
    half=bounds[obj.geometry].expanded(8*epsilon).maximum

    def moving_ball(radius):
        # Two approximate Euler products have a combined norm well below 2;
        # bobs are world-Y under the fixed outer Y-only chart, independently.
        return ((center[0]-radius,center[1]-radius-bob,center[2]+z0-radius),
                (center[0]+radius,center[1]+radius+bob,center[2]+z1+radius))

    envelopes={pose.actor:moving_ball(2*math.hypot(*half)+margin)}
    for name in pose.receivers:
        o=scene.objects[name]
        size=scene.film_finite_receivers[name].half_extents
        low=tuple(a-b-8*epsilon-margin for a,b in zip(o.position,size,strict=True))
        high=tuple(a+b+8*epsilon+margin for a,b in zip(o.position,size,strict=True))
        envelopes[name]=(low[:2]+(low[2]+z0,),high[:2]+(high[2]+z1,))
    for name in pose.points:
        envelopes[name]=moving_ball(2*math.hypot(*scene.lights[name].position)+margin)
    for name,(low,high) in envelopes.items():
        if not all(scene.contains_point(p) for p in (low,high)):
            fail(f"{name}: complete source-motion envelope escaped the scene bounds")
    return envelopes
