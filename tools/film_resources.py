"""Production dispatch admission. These budgets describe work, not FPS."""
import math
from collections import defaultdict
from itertools import product
import nwp_package as nwp

# Common SM6 group shared limit (D3D12_CS_TGSM_REGISTER_COUNT*4).
TGSM = 32768
MAX_GROUPS = 65535
# A bounded worst candidate/pixel watchdog policy, not a device throughput fact.
# Explicitly configurable per production; the immutable package separately
# validates buffer dimensions and the native player queries its allocation.
DEFAULT = {"max_surface_bytes": nwp.MAX_BUFFER_BYTES,
           "max_scene_bytes": nwp.MAX_BLOB_BYTES,
           "max_pixel_iterations": 4*1024*1024,
           "max_dispatch_samples": 64*1024*1024}

def policy(rendering):
    options=rendering.get("resource_budget",{})
    if not isinstance(options,dict) or set(options)-DEFAULT.keys():
        raise ValueError("unknown film resource_budget option")
    result=DEFAULT|options
    for key,value in result.items():
        if type(value) is not int or not 1<=value<=2**63-1:raise ValueError(f"{key} must be a positive signed-64-bit budget")
    return result

def require(name,needed,available,remedy):
    if needed>available:
        raise ValueError(f"film {name}: requires {needed}, available {available}; {remedy}")

def cohort(leaf_boxes,weights,distance):
    """Conservative spatial cohort for *any* ray segment <= distance.
    For boxes of side <= D, centers of any two intersected boxes differ
    by <= 2D in each axis. Larger boxes always count. No O(N^2) pair scan.
    """
    cells=defaultdict(int)
    always=0
    for (lo,hi),weight in zip(leaf_boxes,weights,strict=True):
        if any(b-a>distance for a,b in zip(lo,hi)):
            always+=weight
        else:
            cells[tuple(math.floor((a+b)*.5/distance) for a,b in zip(lo,hi))]+=weight
    if len(cells)<2:return always+sum(cells.values())
    offsets=list(product(range(-2,3),repeat=3))
    return always+max(sum(cells.get((x+a,y+b,z+c),0) for a,b,c in offsets) for x,y,z in cells)

def admit(dispatch,scene,recipes,bounds,rendering,emitter,effects,history,report,box_generator):
    policy_=policy(rendering)
    require("RGBA32F raster bytes",dispatch.width*dispatch.height*16,min(policy_["max_surface_bytes"],nwp.MAX_BUFFER_BYTES),
            "reduce the actual raster or select a backend/resource budget that holds the surface")
    radius=effects.get("bloom",{}).get("radius",0)
    shared=(8+2*radius)**2*(16 if history else 12)+(4+emitter.count*16 if emitter else 0)
    require("group shared bytes",shared,TGSM,"reduce bloom halo/active tile particles or split the pass")
    fields={}
    # graph_geometry returns unique definitions in child-before-parent order.
    for key,r in recipes.items():
        factor=math.prod(r["parameters"]["counts"]) if r["operator"]=="nw.geom.repeat" else 1
        fields[key]=(32 if r["operator"]=="nw.geom.displace" else 1)+factor*sum(fields[c["id"]] for c in r["children"])
    objects=list(scene.objects.values())
    boxes=list(box_generator(scene,bounds,rendering["epsilon"]))
    field_weight=cohort(boxes,(fields[o.geometry] for o in objects),rendering["max_distance"])
    rays=(1+rendering["reflection_bounces"])*(1+(len(scene.lights) if rendering["shadows"] else 0))
    steps=rendering["samples"]*rays*(field_weight*(rendering["max_steps"]+6)+2*len(objects)-1)
    require("worst pixel traversal iterations",steps,policy_["max_pixel_iterations"],
            "partition distant geometry, reduce active ray work, or select a measured max_pixel_iterations")
    samples=report["scene_samples_per_pass"]*rendering["samples"]*report["max_scene_passes"]
    require("dispatch shading samples",samples,policy_["max_dispatch_samples"],"reduce halo/samples or raise max_dispatch_samples after profiling")
    from film_scene_table import OBJECT,FIELD,MATERIAL,KEY,BRANCH,HEADER
    unique_tracks={track.keys for obj in objects for track in obj.tracks.values()}
    size=HEADER.size+OBJECT.size*len(objects)+FIELD.size*len({o.geometry for o in objects})+MATERIAL.size*len(scene.materials)+BRANCH.size*(2*len(objects)-1)+KEY.size*sum(map(len,unique_tracks))
    require("immutable scene table bytes",size,min(policy_["max_scene_bytes"],nwp.MAX_BLOB_BYTES),"reuse curves/materials or split the scene")
    return dict(report, historical_whole_frame_units=report["work_units"],work_units=steps,work_limit=policy_["max_pixel_iterations"],
                units="conservative pixel loop/field evaluations, not time",live_field_weight=field_weight,
                scene_table_bytes=size,group_shared_bytes=shared,dispatch_shading_samples=samples)
