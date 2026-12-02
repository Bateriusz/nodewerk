"""Source-backed editable carrier/field/rig for the NW-19 lattice_b shot.

The original affine child time is 0..1. No reference code or assets are
loaded at playback. The original and film camera conventions have opposite
handedness; reflect X, then translate into the ordinary shot cell at unit
scale. Finite plates stand in for zero-thickness mesh
panels; source culling and material shading are not implicit in this data.
"""
from __future__ import annotations

from fractions import Fraction
import math

from nw15.model import box,move,repeated
from nw19.clock import at_beat


# Audited p06/s019, p06/s022, p06/s020, p06/s024 and p06/s032.
PLANE_SPAN=32.875
LAYER_COUNT=32
PLATE_HALF_THICKNESS=.003
CUBE_SIDE=33.


def carrier(*, half_thickness=PLATE_HALF_THICKNESS):
    for axis in (2,1,0):
        extent=[PLANE_SPAN/2]*3
        extent[axis]=half_thickness
        copies=[1]*3
        copies[axis]=LAYER_COUNT
        # The regular repeat's even-count centers are -16..15; translate
        # its selected axis half a spacing to get the reference centers.
        shift=[0.]*3
        shift[axis]=.5
        yield move(repeated(box(*extent),copies,(1.,1.,1.)),*shift)
    # The source carrier also includes outward cube faces, but its
    # single-sided material cannot show them from this inside camera.
    # Do not let a solid SDF backface become a false occluder. The exact
    # geometry is still in the source projection for editor/reference use.


def surface_mask(z,start,end):
    # Audited p09/s018 writer feeding p09/s028 in repeat mode. All admitted
    # carrier surfaces are at least .497 scene units from the origin, so the
    # canonical finite core is unreachable for this material on this carrier.
    core=1/512
    return {"sources":[{"center":[0.,0.,z],"core":core,"strength":1.}],
            "mode":"repeat","scale":15.02500057220459/core,"bias":.5,
            "bias_ramp":{"start_tick":at_beat(start),"end_tick":at_beat(end),
                         "start_value":.5,"end_value":0.},
            "window":[.07999999821186066,.1850000023841858],
            "tint_window":[.16500000283122063,.1850000023841858],
            "edge_width":0.,"edge_tint":[164/255,0.,116/255]}


def position(source,cell):
    return (*direction(source)[:2],source[2]+cell)


def direction(source):
    x,y,z=source
    return -x,y,z


def camera_keys(start,end,z):
    # Audited p09/s022 target/orbit mode; the two varying Euler turns have
    # zero roll, so the ordinary camera's world-up gives the same local axes.
    for i in range(65):
        t=i/64
        pitch=math.tau*(.1*t-.1)
        yaw=math.tau*(.25*t-.12300000339746475)
        sy,cy=math.sin(yaw),math.cos(yaw)
        sp,cp=math.sin(pitch),math.cos(pitch)
        r=30-25/(2-t)
        aim=(-2*t,0.,0.)
        eye=(aim[0]-r*sy*cp,r*sp,-r*cy*cp)
        beat=Fraction((64-i)*start+i*end,64)
        yield at_beat(beat),position(eye,z),position(aim,z)


def projection():
    return {"fov_degrees":math.degrees(2*math.atan(2/3)),
            "near":.125,"far":1024.,"aspect":16/9}


def lighting(cell, name, world):
    # p09/s063 ModLight and the diffuse-only (flags 7) p09/s023 Phong.
    # Outside the source-facing materials these are still ordinary typed
    # records with normal presentation gates. A module only selects them
    # via these named immutable diffuse bindings.
    def rgb(value,amp=1.):
        return [amp*((value>>shift)&255)/255 for shift in (16,8,0)]
    a,b=name+"_key",name+"_fill"
    world.lamp(a,position((-.7749999761581421,-.9699999690055847,-20.41499900817871),cell),
               rgb(0xff7412,1.3049999475479126),1.,1.)
    world.lamp(b,(0.,0.,cell),rgb(0x244040),1.,1.)
    return {"ambient":rgb(0x042428),"bindings":[
        {"light":a,"middle":rgb(0x9e3874,.03500000014901161),"back":[0.,0.,0.],
         "linear_range":84.27499389648438},
        {"light":b,"middle":rgb(0x260000),"back":rgb(0x361000),
         "toward":list(direction((1.,.690000057220459,.09000000357627869)))}]}


def prove_inside_culled_box(keys,near,aspect,fov_degrees):
    # A perspective ray's displacement from its eye to the near plane is
    # bounded by the diagonal at that plane. Linear key interpolation remains
    # inside every convex per-axis bound, including the cut endpoints.
    near_offset=near*math.sqrt(1+(1+aspect*aspect)*math.tan(math.radians(fov_degrees)/2)**2)
    if any(max(abs(v) for v in eye)+near_offset>=CUBE_SIDE/2 for eye in keys):
        raise ValueError("the lattice camera can see a source cube front face")
