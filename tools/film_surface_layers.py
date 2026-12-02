"""CPU reference for ordered sheet fragments in the additive-smooth pass."""
import math
import film_slice_controls as curves
import film_surfaces as surfaces
import nw13_scene as scenes


def render(renderer, direction, camera, config):
    from nw13_render import transform_direction, _normalize
    projection=sum(x*y for x,y in zip(direction,camera.forward))
    near,far=camera.near/projection,camera.far/projection
    color=[0.,0.,0.]
    objects=renderer._objects_at(renderer.action_tick)
    blend=config["layer_blend"]
    ordered=isinstance(blend,dict)
    if ordered:
        by_id={obj.object_id:obj for obj in objects}
        objects=[by_id[name] for name in blend["order"]]
        u=renderer.action_tick/config["duration"]
        alpha,diffuse,gain=(curves.value(blend[k],u) for k in ("alpha","diffuse","gain"))
    for obj in objects:
        spec=config["objects"][obj.object_id]
        origin=scenes.transform_point(obj.inverse,camera.position)
        ray=transform_direction(obj.inverse,direction)
        material=renderer.scene.materials[obj.material]
        for j in range(spec["count"]):
            stack=spec["kind"]=="stack"
            axis=spec["axis"] if stack else j//2
            if ray[axis]==0:continue
            side=1 if j%2 else -1
            face=-math.copysign(1,ray[axis]) if stack else side*spec["facing"]
            if face*ray[axis]>=0:continue
            plane=(j-(spec["count"]-1)/2)*spec["spacing"] if stack else side*spec["half"][axis]
            distance=(plane-origin[axis])/ray[axis]
            if not near<=distance<far:continue
            local=tuple(a+distance*b for a,b in zip(origin,ray))
            if any(abs(local[i])>spec["half"][i] for i in range(3) if i!=axis):continue
            world=tuple(a+distance*b for a,b in zip(camera.position,direction))
            normal=tuple(face if i==axis else 0 for i in range(3))
            if not surfaces.coverage(config,renderer.action_tick,world,local,normal)[0]:continue
            inverse_transpose=tuple(zip(*obj.inverse[:3]))
            wn=_normalize(transform_direction(inverse_transpose,normal))
            rgb=surfaces.shade(config,spec,renderer.action_tick,material.base_color,world,wn,distance,local,normal)
            if ordered:color=[v*diffuse+c*(1-alpha) for c,v in zip(color,rgb)]
            else:color=[c+v*(1-c) for c,v in zip(color,rgb)]
    if ordered:color=[c*gain for c in color]
    return tuple(color)
