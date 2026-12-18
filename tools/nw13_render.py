#!/usr/bin/env python3
"""NW-13 bounded CPU reference renderer and image evidence helpers.

The renderer evaluates the same backend-neutral geometry/scene documents used
by the common and optional paths.  It is intentionally small: shadows are
bounded ray queries, reflections are at most one bounce, and particles use the
actual scene depth buffer.  Tests compare declared regions and tolerances rather
than treating this as a production GPU renderer.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from film_wire_numeric import TRANSFORM_PIVOT_EPSILON

import nw13_geometry as geometry
import film_surfaces
import film_solid_surface
import film_convex_fields
import film_convex_runtime
import nw13_particles as particles
import nw13_scene as scene_module


class RenderError(ValueError):
    pass


def _sub(a: Sequence[float], b: Sequence[float]) -> tuple[float, float, float]:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Sequence[float], b: Sequence[float]) -> tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _length(v: Sequence[float]) -> float:
    return math.sqrt(_dot(v, v))


def _normalize(v: Sequence[float]) -> tuple[float, float, float]:
    length = _length(v)
    if length <= 1.0e-12:
        return (0.0, 0.0, 0.0)
    return (v[0] / length, v[1] / length, v[2] / length)


def invert_matrix(m: scene_module.Mat4) -> scene_module.Mat4:
    aug = [list(row) + [1.0 if row_index == column else 0.0 for column in range(4)] for row_index, row in enumerate(m)]
    for column in range(4):
        pivot = max(range(column, 4), key=lambda row: abs(aug[row][column]))
        if abs(aug[pivot][column]) <= TRANSFORM_PIVOT_EPSILON:
            raise RenderError("world transform is singular")
        aug[column], aug[pivot] = aug[pivot], aug[column]
        divisor = aug[column][column]
        aug[column] = [value / divisor for value in aug[column]]
        for row in range(4):
            if row == column:
                continue
            factor = aug[row][column]
            if factor:
                aug[row] = [aug[row][index] - factor * aug[column][index] for index in range(8)]
    return tuple(tuple(row[4:]) for row in aug)  # type: ignore[return-value]


def transform_direction(m: scene_module.Mat4, direction: Sequence[float]) -> tuple[float, float, float]:
    return (
        m[0][0] * direction[0] + m[0][1] * direction[1] + m[0][2] * direction[2],
        m[1][0] * direction[0] + m[1][1] * direction[1] + m[1][2] * direction[2],
        m[2][0] * direction[0] + m[2][1] * direction[1] + m[2][2] * direction[2],
    )


@dataclass(frozen=True)
class Hit:
    distance: float
    position: tuple[float, float, float]
    normal: tuple[float, float, float]
    object_id: str
    material: str
    local_point: tuple[float, float, float]
    local_normal: tuple[float, float, float] | None = None
    quad_ordinal: int | None = None
    uv: tuple[float,float] | None = None
    patch_ordinal: int | None = None


@dataclass
class RenderObject:
    object_id: str
    node: Mapping[str, Any]
    world: scene_module.Mat4
    inverse: scene_module.Mat4
    center: tuple[float, float, float]
    radius: float
    material: str
    bounds: geometry.AABB


def _walk_nodes(node: Mapping[str, Any], index: dict[str, Mapping[str, Any]]) -> None:
    identifier = node.get("id")
    if isinstance(identifier, str):
        index[identifier] = node
    for child in node.get("children", []):
        if isinstance(child, Mapping):
            _walk_nodes(child, index)


class Renderer:
    def __init__(
        self,
        scene: scene_module.Scene,
        geometry_document: Mapping[str, Any],
        *,
        width: int = 48,
        height: int = 27,
        max_steps: int = 96,
        epsilon: float = 2.0e-3,
        max_distance: float = 48.0,
        samples: int = 1,
        shadows: bool = True,
        reflection_bounces: int = 1,
        miss_radiance: Sequence[float] = (0.035, 0.045, 0.065),
        backend: str = "common",
        production_resources: bool = False,
    ) -> None:
        if not production_resources and (max(width,height)>2048 or max_steps>512 or samples>8 or reflection_bounces>1):
            raise RenderError("historical verification profile exceeded")
        if min(width,height)<1 or width*height*16>64*1024**2:
            raise RenderError("render dimensions are outside the bounded range")
        if not 1 <= max_steps < 0xffffffff:
            raise RenderError("ray march steps are outside the bounded range")
        if not 1 <= samples < 0xffffffff:
            raise RenderError("invalid ray sample loop length")
        if not 0 <= reflection_bounces < 0xffffffff:
            raise RenderError("invalid reflection loop length")
        if backend != "common":
            raise RenderError("optional film rendering requires the native GPU artifact")
        self.scene = scene
        # The packed scene indexes objects in authored insertion order.
        # Keep that key explicit even if the candidate enumeration changes.
        self.object_indices = {identifier: index for index, identifier in enumerate(scene.objects)}
        self.geometry_index: dict[str, Mapping[str, Any]] = {}
        prepared = geometry_document if isinstance(geometry_document,geometry.PreparedGeometry) else geometry.prepare(geometry_document)
        import geometry_dag
        for node in geometry_dag.postorder(prepared.root,lambda n:n.get("children",()),id):
            if isinstance(node.get("id"),str):self.geometry_index[node["id"]]=node
        needed={obj.geometry for obj in scene.objects.values()}
        self.geometry_bounds = {
            identifier: geometry.bounds_node(node)
            for identifier, node in self.geometry_index.items() if identifier in needed
        }
        scene_module._check_scene_bounds(scene, {
            identifier: (bounds.minimum, bounds.maximum)
            for identifier, bounds in self.geometry_bounds.items()
        })
        self.field_domains = {key: domain.expanded(4.0 * epsilon)
                              for key, domain in self.geometry_bounds.items()}
        self.field_lipschitz = {key: geometry.field_lipschitz(node, self.field_domains[key])
                                 for key,node in self.geometry_index.items() if key in needed}
        self.width = width
        self.height = height
        self.max_steps = max_steps
        self.epsilon = epsilon
        self.max_distance = max_distance
        self.samples = samples
        self.shadows = shadows
        self.reflection_bounces = reflection_bounces
        self.backend = backend
        self.miss_radiance = tuple(float(value) for value in miss_radiance)
        self.objects: list[RenderObject] = []
        self.presentation_tick = 0
        self.action_tick = 0
        self.surface_camera_position = None
        self.objects_by_tick: dict[int, list[RenderObject]] = {}
        self.fracture_tick = None
        self.fracture_ranks = ()
        self.light_gain: Mapping[str, float] = {}

    def _objects_at(self, tick: int) -> list[RenderObject]:
        if tick in self.objects_by_tick:
            return self.objects_by_tick[tick]
        objects: list[RenderObject] = []
        for obj in self.scene.objects.values():
            if self.scene.film_quad_fracture and obj.id in self.scene.film_quad_fracture.boxes:
                continue
            node = self.geometry_index.get(obj.geometry)
            if node is None:
                raise RenderError(f"scene object '{obj.id}' references unknown geometry '{obj.geometry}'")
            world = scene_module.world_matrix(self.scene, obj.id, tick)
            inverse = invert_matrix(world)
            if obj.geometry in self.scene.film_convex_fields:
                # The CPU retains host source-pose arithmetic. Check its
                # actual binary64 inverse once per pose against the admitted
                # Frobenius envelope, without a host-libm accuracy premise.
                from fractions import Fraction
                values = [value for row in inverse[:3] for value in row[:3]]
                upper = self.scene.film_convex_inverse_norms[obj.geometry]
                if (not all(map(math.isfinite,values)) or
                        sum(Fraction(value)**2 for value in values) > Fraction(upper)**2):
                    raise RenderError("convex_fields CPU pose exceeds the certified inverse-norm domain")
            local_bounds = self.geometry_bounds[obj.geometry]
            local_center = local_bounds.center
            center = scene_module.transform_point(world, local_center)
            sphere_bounds = (self.field_domains[obj.geometry] if obj.geometry in self.scene.film_convex_fields
                             else local_bounds)
            # Use the world-space distance from the transformed bound corners.
            # Selected canonical geometry is admitted within the unchanged
            # stored padded local domain. Include that same domain in the CPU
            # sphere so an earlier unpadded source bound cannot exclude it.
            radius = 0.0
            for x in (sphere_bounds.minimum[0], sphere_bounds.maximum[0]):
                for y in (sphere_bounds.minimum[1], sphere_bounds.maximum[1]):
                    for z in (sphere_bounds.minimum[2], sphere_bounds.maximum[2]):
                        radius = max(radius, _length(_sub(scene_module.transform_point(world, (x, y, z)), center)))
            objects.append(RenderObject(obj.id, node, world, inverse, center, radius, obj.material, local_bounds))
        self.objects_by_tick = {tick: objects}
        return objects

    def _local_ray(self, obj: RenderObject, origin: Sequence[float], direction: Sequence[float]) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        local_origin = scene_module.transform_point(obj.inverse, (origin[0], origin[1], origin[2]))
        local_direction = transform_direction(obj.inverse, direction)
        length = _length(local_direction)
        if length <= 1.0e-12:
            return local_origin, (0.0, 0.0, 0.0)
        return local_origin, (local_direction[0] / length, local_direction[1] / length, local_direction[2] / length)

    @staticmethod
    def _ray_sphere(origin: Sequence[float], direction: Sequence[float], center: Sequence[float], radius: float) -> tuple[float, float] | None:
        oc = _sub(origin, center)
        b = _dot(oc, direction)
        c = _dot(oc, oc) - radius * radius
        discriminant = b * b - c
        if discriminant < 0.0:
            return None
        root = math.sqrt(discriminant)
        return (-b - root, -b + root)

    def _march_node(self, node: Mapping[str, Any], origin: Sequence[float], direction: Sequence[float], max_distance: float) -> tuple[float, tuple[float, float, float]] | None:
        identifier = node["id"]
        interval = geometry.ray_interval(self.field_domains[identifier], origin, direction, 0.0, max_distance)
        if interval is None:
            return None
        distance, end = interval
        lipschitz = self.field_lipschitz[identifier]
        for _ in range(self.max_steps):
            point = tuple(origin[i] + direction[i] * distance for i in range(3))
            value = geometry.evaluate_node(node, point)
            if abs(value) <= self.epsilon:
                return distance, point
            following = distance + geometry.bounded_field_step(value, lipschitz)
            if following > end or following <= distance:
                break
            distance = following
        return None

    def _convex_node(self, selected, origin, direction, scale, limit):
        """Selected policy at the existing source-pose local-ray boundary.

        The source world-matrix/inverse path is unchanged. The selected scalar
        query uses binary32 operands, the ordinary stored padded local bounds,
        and one world division after returning local t.
        """
        fp = film_convex_runtime
        origin, direction = tuple(map(fp.f32, origin)), tuple(map(fp.f32, direction))
        begin, end = 0.0, fp.f32(3.4028234663852886e38)
        domain = self.field_domains[selected.root]
        for axis in range(3):
            low, high = map(fp.f32, (domain.minimum[axis], domain.maximum[axis]))
            if direction[axis] == 0:
                if origin[axis] < low or origin[axis] > high:
                    return None
            else:
                a = fp._div(fp._sub(low, origin[axis]), direction[axis])
                b = fp._div(fp._sub(high, origin[axis]), direction[axis])
                begin, end = max(begin, min(a,b)), min(end, max(a,b))
        distance = fp.intersect(selected.planes, origin, direction, begin, end, scale, limit,
            scale_min=selected.scale_min, scale_max=selected.scale_max, empty=selected.empty)
        if distance is None:
            return None
        point = tuple(fp._add(x, fp._mul(v,distance)) for x,v in zip(origin,direction))
        return fp.world_distance(distance, scale), point

    def trace(self, origin: Sequence[float], direction: Sequence[float], *, ignore: str | None = None,
              max_distance: float | None = None, point_occlusion: bool = False) -> Hit | None:
        ray = _normalize(direction)
        if ray == (0.0, 0.0, 0.0):
            return None
        limit = self.max_distance if max_distance is None else min(self.max_distance, max_distance)
        best: Hit | None = None
        best_key = (limit, -1)  # Exclusive ray end; all authored IDs are nonnegative.
        policy = self.scene.film_point_shadow_casters
        for obj in self._objects_at(self.action_tick):
            if ignore is not None and obj.object_id == ignore:
                continue
            if point_occlusion and policy is not None and self.object_indices[obj.object_id] in policy.ordinals:
                continue
            sphere = self._ray_sphere(origin, ray, obj.center, obj.radius + self.epsilon)
            if sphere is None or sphere[1] <= 0.0:
                continue
            patches = self.scene.film_finite_patches
            patch = patches.prototypes.get(obj.node["id"]) if patches else None
            if patch:
                import film_patch_runtime as patch_fp
                local_origin = patch_fp.point(obj.inverse, origin, True)
                raw_local = patch_fp.point(obj.inverse, ray, False)
            else:
                local_origin, local_direction = self._local_ray(obj, origin, ray)
                if local_direction == (0.0, 0.0, 0.0):
                    continue
                # Normalizing an ordinary transformed ray makes its parameter local distance.
                raw_local = transform_direction(obj.inverse, ray)
                scale = _length(raw_local)
                local_limit = min(limit * scale, sphere[1] * scale + 1.0)
            surface = self.scene.film_surfaces
            selected = self.scene.film_convex_fields.get(obj.node["id"])
            receiver = self.scene.film_finite_receivers.get(obj.object_id)
            uv = None
            patch_ordinal = None
            if patch is not None:
                intersection = patch_fp.intersect(patch,local_origin,raw_local,0.,limit,
                    patches.parity[self.object_indices[obj.object_id]],occlusion=point_occlusion,inverse=obj.inverse)
                if intersection is None:
                    continue
                world_distance,local_point,normal,patch_ordinal = (intersection.distance,intersection.point,
                    intersection.normal,intersection.face)
            elif receiver is not None:
                from film_finite_receivers import intersect as intersect_receiver
                intersection = intersect_receiver(receiver,local_origin,raw_local,0.,limit)
                if intersection is None:
                    continue
                world_distance,local_point,normal,uv = intersection
            elif surface is not None:
                intersection = film_surfaces.intersect(surface, surface["objects"][obj.object_id],
                    self.action_tick, local_origin, raw_local, origin, ray, 0., limit)
                if intersection is None:
                    continue
                world_distance, local_point, normal = intersection
            elif selected is not None:
                intersection = self._convex_node(selected, local_origin, local_direction, scale, limit)
                if intersection is None:
                    continue
                world_distance, local_point = intersection
            else:
                march = self._march_node(obj.node, local_origin, local_direction, local_limit)
                if march is None:
                    continue
                local_distance, local_point = march
                world_distance = local_distance / scale
            key = (world_distance, self.object_indices[obj.object_id])
            ray_end = film_convex_runtime.f32(limit) if selected is not None or patch is not None else limit
            if not world_distance < ray_end or key >= best_key:
                continue
            if selected is not None:
                normal = film_convex_fields.gradient(selected, local_point, self.epsilon)
            elif surface is None and receiver is None and patch is None:
                normal = self._local_normal(obj.node, local_point)
            inverse_transpose = tuple(tuple(row) for row in zip(*obj.inverse[:3]))
            if patch is not None:
                world_normal = intersection.world_normal
            elif selected is not None:
                # Preserve raw differences through inverse transpose. Local
                # metadata reuses the same six samples and cannot add work.
                world_normal = film_convex_runtime.normal(transform_direction(inverse_transpose, normal))
                normal = film_convex_runtime.normal(normal)
            else:
                world_normal = _normalize(transform_direction(inverse_transpose, normal))  # type: ignore[arg-type]
            position = (
                origin[0] + ray[0] * world_distance,
                origin[1] + ray[1] * world_distance,
                origin[2] + ray[2] * world_distance,
            )
            if patch is not None:
                position = tuple(patch_fp.add(x,patch_fp.mul(r,world_distance)) for x,r in zip(origin,ray,strict=True))
            best = Hit(world_distance, position, world_normal, obj.object_id, obj.material, local_point,normal,
                       uv=uv,patch_ordinal=patch_ordinal)
            best_key = key
            if point_occlusion and self.scene.film_quad_fracture:
                return best
        if self.scene.film_quad_fracture:
            from film_quad_runtime import intersect, prepare
            recipe = self.scene.film_quad_fracture
            if self.fracture_tick != self.action_tick:
                self.fracture_ranks = prepare(recipe,self.action_tick)
                self.fracture_tick = self.action_tick
            for index, (identifier,rank) in enumerate(zip(recipe.boxes,self.fracture_ranks,strict=True),recipe.first_object):
                if identifier==ignore:
                    continue
                if point_occlusion and policy is not None and index in policy.ordinals:
                    continue
                candidate = intersect(rank,origin,ray,0.,limit,occlusion=point_occlusion)
                if candidate is None or (candidate.distance,index)>=best_key:
                    continue
                material = self.scene.objects[identifier].material
                best = Hit(candidate.distance,candidate.position,candidate.normal,identifier,material,
                           candidate.position,candidate.normal,candidate.ordinal,candidate.uv)
                best_key = candidate.distance,index
                if point_occlusion:
                    return best
        return best

    def _local_normal(self, node: Mapping[str, Any], point: Sequence[float]) -> tuple[float, float, float]:
        delta = self.epsilon * 2.0
        dx = geometry.evaluate_node(node, (point[0] + delta, point[1], point[2])) - geometry.evaluate_node(node, (point[0] - delta, point[1], point[2]))
        dy = geometry.evaluate_node(node, (point[0], point[1] + delta, point[2])) - geometry.evaluate_node(node, (point[0], point[1] - delta, point[2]))
        dz = geometry.evaluate_node(node, (point[0], point[1], point[2] + delta)) - geometry.evaluate_node(node, (point[0], point[1], point[2] - delta))
        return _normalize((dx, dy, dz))

    def _miss(self, direction: Sequence[float]) -> tuple[float, float, float]:
        if self.scene.film_surfaces is not None:
            return self.miss_radiance
        # A stable directional sky component makes reflection misses measurable.
        up = max(0.0, direction[1])
        return (
            self.miss_radiance[0] + 0.10 * up,
            self.miss_radiance[1] + 0.14 * up,
            self.miss_radiance[2] + 0.22 * up,
        )

    def _shadowed(self, point: Sequence[float], light_position: Sequence[float], ignore: str) -> bool:
        if not self.shadows:
            return False
        to_light = _sub(light_position, point)
        distance = _length(to_light)
        if distance <= self.epsilon:
            return False
        direction = _normalize(to_light)
        origin = (
            point[0] + direction[0] * self.epsilon * 4.0,
            point[1] + direction[1] * self.epsilon * 4.0,
            point[2] + direction[2] * self.epsilon * 4.0,
        )
        if self.scene.film_point_shadow_casters is None:
            hit = self.trace(origin, direction, ignore=ignore, max_distance=distance - self.epsilon * 2.0)
        else:
            hit = self.trace(origin, direction, ignore=ignore, max_distance=distance - self.epsilon * 2.0,
                             point_occlusion=True)
        return hit is not None

    def _direct(self,hit,view_direction,*,projection=None,relief_camera=None):
        material = self.scene.materials[hit.material]
        normal = hit.normal
        unlit = self.scene.film_unlit_uv
        if unlit and hit.material in unlit.materials:
            return unlit.materials[hit.material].at(hit.object_id,hit.local_point,self.presentation_tick)
        if self.scene.film_surfaces is not None:
            config = self.scene.film_surfaces
            if config.get("layer_blend"):
                import film_surface_layers
                camera=scene_module.camera_state(self.scene,self.presentation_tick,action_tick=self.action_tick)
                return film_surface_layers.render(self,view_direction,camera,config)
            camera_distance = None
            if config["fog"] is not None:
                eye = self.surface_camera_position
                if eye is None:
                    eye = scene_module.camera_state(self.scene,self.presentation_tick,action_tick=self.action_tick).position
                camera_distance=math.dist(hit.position,eye)
            return film_surfaces.shade(config,config["objects"][hit.object_id],self.action_tick,
                                       material.base_color,hit.position,normal,camera_distance,hit.local_point,hit.local_normal)
        base, shading_normal = material.base_color[:3], normal
        fields = self.scene.film_solid_surfaces
        field = fields.get(hit.material) if fields else None
        live_relief = field is not None and field.relief is not None and field.relief.height != 0
        if field is not None:
            inverse = self.scene.film_portable_transforms[hit.object_id]
            p = film_solid_surface.material_point(inverse,hit.position)
            base, shading_normal = film_solid_surface.response(field,inverse,p,normal,base)
            if live_relief:
                if relief_camera is None:
                    raise RenderError("rounded_relief requires the resolved primary camera")
                from film_solid_relief import response
                shading_normal = response(field.postlight.course,field.relief,inverse,p,hit.position,
                                          normal,view_direction,relief_camera)
        postlight = field.postlight if field is not None else None
        projected=self.scene.film_projected_surfaces
        if projected and projection is None:
            raise RenderError("projected_surface requires the resolved camera basis")
        if projected and (layers:=projected.get(hit.material)):
            from film_projected_surface import color_at
            eye,basis,tick=projection
            base=color_at(layers,base,eye,basis,hit.position,hit.normal,tick)
        profile = self.scene.film_source_point_lights
        source_receivers = profile.receivers.get(hit.material,()) if profile is not None else ()
        if source_receivers:
            color = [channel*ambient for channel,ambient in zip(base,profile.ambient,strict=True)]
            from film_source_point_lights import response
        else:
            color = [0.025 + base[0] * 0.04, 0.025 + base[1] * 0.04, 0.025 + base[2] * 0.04]
        source_time = profile.scene_time(self.presentation_tick) if profile is not None else 0.
        policy = self.scene.film_point_shadow_casters
        for light in self.scene.lights.values():
            intensity = light.intensity * self.light_gain.get(light.id, 1.0)
            if intensity == 0.0:
                continue
            at = light.position_track.value_at(self.presentation_tick) if light.position_track else light.position
            if profile is not None and (move:=profile.movement.get(light.id)) is not None:
                at = move.position(at,source_time)
                intensity = move.intensity(intensity,source_time)
                if intensity == 0.0:
                    continue
            to_light = _sub(at, hit.position)
            distance = _length(to_light)
            if not self.epsilon <= distance < light.range:
                continue
            if postlight and (not film_solid_surface.normal_ok(normal) or
                              not film_solid_surface.normal_ok(shading_normal)):
                continue
            direction = _normalize(to_light)
            ndotl = max(0.0, _dot(normal, direction))
            if ndotl <= 0.0:
                continue
            if field is not None and field.bump is not None:
                ndotl = _dot(shading_normal,direction)
                if ndotl <= 0.0:
                    continue
            falloff = (1.0 - distance / light.range) ** 2
            attenuation = falloff * intensity / (1.0 + distance * distance)
            casts = policy is None or policy.lights is None or light.id in policy.lights
            shadow = 0.0 if casts and self._shadowed(hit.position, at, hit.object_id) else 1.0
            if live_relief:
                ndotl = _dot(shading_normal,direction)
                if ndotl <= 0.0:
                    continue
            if light.id in source_receivers:
                half_vector = _normalize(_sub(direction,view_direction))
                specular = max(0.0, _dot(shading_normal,half_vector)) ** max(2.0,64.0*(1.0-material.roughness))
                shine = specular*material.specular*(0.25+material.metallic)
                for channel in range(3):
                    color[channel] += shadow*response(base[channel]*ndotl,shine,light.color[channel],
                                                      distance,light.range,intensity)
                continue
            for channel in range(3):
                color[channel] += base[channel] * light.color[channel] * ndotl * attenuation * shadow
            half_vector = _normalize((direction[0] - view_direction[0], direction[1] - view_direction[1], direction[2] - view_direction[2]))
            specular = max(0.0, _dot(shading_normal, half_vector)) ** max(2.0, 64.0 * (1.0 - material.roughness))
            specular_strength = material.specular * (0.25 + material.metallic)
            for channel in range(3):
                color[channel] += specular * specular_strength * light.color[channel] * attenuation * shadow
        for channel in range(3):
            color[channel] += material.emission[channel]
        if postlight is not None:
            from film_solid_postlight import factor
            return [x*y for x,y in zip(color,factor(postlight,p),strict=True)]
        return color

    def shade(self, hit: Hit, view_direction: Sequence[float], bounce: int = 0, *, projection=None, relief_camera=None) -> tuple[float,float,float]:
        # Preserve the historical blend order while avoiding recursion for
        # legitimate high-bounce materials.
        layers=[]
        while True:
            if relief_camera is not None:
                color = self._direct(hit,view_direction,projection=projection,relief_camera=relief_camera)
            else:
                color = (self._direct(hit,view_direction) if projection is None else
                         self._direct(hit,view_direction,projection=projection))
            material=self.scene.materials[hit.material]
            if bounce>=self.reflection_bounces or material.metallic<=.2:break
            normal=hit.normal
            reflected=_normalize(tuple(view_direction[i]-2*_dot(view_direction,normal)*normal[i] for i in range(3)))
            origin=tuple(hit.position[i]+reflected[i]*self.epsilon*6 for i in range(3))
            layers.append((color,material.metallic*(1-material.roughness*.5)))
            hit=self.trace(origin,reflected,ignore=hit.object_id)
            if hit is None:
                color=self._miss(reflected);break
            view_direction=reflected;bounce+=1
        for direct,weight in reversed(layers):color=[direct[i]*(1-weight)+color[i]*weight for i in range(3)]
        return tuple(max(0,v) for v in color)

    def render(
        self,
        tick: int,
        *,
        action_tick: int | None = None,
        camera_tick: float | None = None,
        light_gain: Mapping[str, float] | None = None,
    ) -> tuple[list[float], list[float]]:
        return self.render_region(
            tick, (0, 0, self.width, self.height), action_tick=action_tick,
            camera_tick=camera_tick, light_gain=light_gain,
        )

    def render_region(
        self,
        tick: int,
        region: tuple[int, int, int, int],
        *,
        action_tick: int | None = None,
        camera_tick: float | None = None,
        light_gain: Mapping[str, float] | None = None,
        media_work=None,
        primary_tags=None,
    ) -> tuple[list[float], list[float]]:
        """Render a compact crop at this renderer's full-raster pixel centers."""
        x0, y0, x1, y1 = region
        width, height = self.width, self.height
        if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
            raise RenderError("region must be a nonempty rectangle inside the raster")
        region_width, region_height = x1 - x0, y1 - y0
        self.presentation_tick=tick
        self.action_tick = tick if action_tick is None else action_tick
        self.light_gain = light_gain or {}
        camera = scene_module.camera_state(self.scene, tick if camera_tick is None else camera_tick, action_tick=self.action_tick)
        self.surface_camera_position=camera.position
        medium = self.scene.film_media
        if medium:
            import film_media
        forward = _normalize(camera.forward)
        right = _normalize(_cross(forward, camera.up))
        up = _normalize(_cross(right, forward))
        projection=None
        if self.scene.film_projected_surfaces:
            if type(tick) is not int or not 0<=tick<=self.scene.duration_ticks:
                raise RenderError("projected_surface requires an in-range integer presentation tick")
            projection=(camera.position,(right,up,forward),tick)
        tangent = (camera.vertical_tangent if isinstance(camera, scene_module.ZoomCameraState)
                   else math.tan(math.radians(camera.fov_degrees) * 0.5))
        optics = self.scene.film_camera_optics
        left,top,content_width,content_height = optics.rectangle(width,height) if optics else (0,0,width,height)
        relief_camera = None
        if any(field.relief is not None and field.relief.height
               for field in (self.scene.film_solid_surfaces or {}).values()):
            x_step = (2 * tangent * camera.aspect) / content_width
            y_step = (-2 * tangent) / content_height
            relief_camera = (camera.position,forward,tuple(v*x_step for v in right),tuple(v*y_step for v in up))
        image = [0.0] * (region_width * region_height * 4)
        depth = [math.inf] * (region_width * region_height)
        if primary_tags is not None:
            if self.scene.film_ordered_planar is None or self.samples != 1:
                raise RenderError("primary tags require an admitted one-sample planar layer profile")
            primary_tags[:] = [0] * (region_width * region_height)
        for row, y in enumerate(range(y0, y1)):
            for column, x in enumerate(range(x0, x1)):
                local_pixel=row*region_width+column
                pixel=local_pixel*4
                image[pixel + 3] = 1.0
                if optics and not (left <= x < left+content_width and top <= y < top+content_height):
                    continue
                if medium:
                    total=film_media.RADIANCE_ZERO
                for sample in range(self.samples):
                    sx,sy=(.5,.5) if self.samples==1 else ((sample+.5)/self.samples,(.5+sample*.61803398875)%1)
                    ny=(1.0-2.0*(y-top+sy)/content_height)*tangent
                    nx = (2.0 * (x-left+sx) / content_width - 1.0) * tangent * camera.aspect
                    direction = _normalize((
                        forward[0] + right[0] * nx + up[0] * ny,
                        forward[1] + right[1] * nx + up[1] * ny,
                        forward[2] + right[2] * nx + up[2] * ny,
                    ))
                    view_projection = _dot(direction, forward)
                    near_distance = camera.near / view_projection
                    far_distance = min(camera.far / view_projection, self.max_distance)
                    start = tuple(camera.position[i] + direction[i] * near_distance for i in range(3))
                    hit = self.trace(start, direction, max_distance=far_distance - near_distance)
                    if hit is None:
                        color = self._miss(direction)
                    else:
                        if primary_tags is not None:
                            primary_tags[local_pixel] = 2 if hit.material == self.scene.film_ordered_planar.sky else 1
                        if relief_camera is not None:
                            color = self.shade(hit,direction,projection=projection,relief_camera=relief_camera)
                        else:
                            color = (self.shade(hit,direction) if projection is None else
                                     self.shade(hit,direction,projection=projection))
                        depth[local_pixel] = min(depth[local_pixel],(hit.distance + near_distance) * view_projection)
                    if medium:
                        end = far_distance if hit is None else min(far_distance, hit.distance + near_distance)
                        value=film_media.composite(medium, camera.position, direction, near_distance, end,
                                                   self.action_tick / film_media.TICK_RATE, color, work=media_work)
                        total=film_media.add_radiance(total,value)
                    else:
                        for c in range(3): image[pixel+c]+=color[c]/self.samples
                if medium:
                    image[pixel:pixel+3]=film_media.mean_radiance(total,self.samples)
        return image, depth

    def depth_camera(self, tick: int, *, action_tick: int | None = None) -> particles.CameraDepth:
        camera = scene_module.camera_state(self.scene, tick, action_tick=action_tick)
        return particles.CameraDepth(
            position=camera.position,
            forward=camera.forward,
            up=camera.up,
            fov_degrees=camera.fov_degrees,
            near=camera.near,
            far=camera.far,
            aspect=camera.aspect,
            width=self.width,
            height=self.height,
        )

    def render_particles(
        self,
        image: Sequence[float],
        depth: Sequence[float],
        emitter_document: Mapping[str, Any],
        tick: int,
        *,
        action_tick: int | None = None,
        film_cycle: bool = False,
        region: tuple[int, int, int, int] | None = None,
    ) -> list[float]:
        x0, y0, x1, y1 = region or (0, 0, self.width, self.height)
        width, height = x1-x0, y1-y0
        if (not (0 <= x0 < x1 <= self.width and 0 <= y0 < y1 <= self.height)
                or len(depth) != width*height or len(image) != width*height*4
                or (region is not None and not film_cycle)):
            raise RenderError("invalid film particle crop/depth")
        emitter = particles.compile_emitter(emitter_document)
        step = max(0, (tick if action_tick is None else action_tick) // particles.TICKS_PER_STEP)
        state = (particles.film_particles(emitter, step) if film_cycle else
                 particles.ParticleHistory(emitter, max_steps=240).advance_to(step))
        camera = self.depth_camera(tick, action_tick=action_tick)
        mask = [False] * len(state) if film_cycle else particles.occlusion_mask(state, camera, list(depth))
        tint = self.scene.materials[emitter.material].base_color if film_cycle else (0.65, 0.55, 0.45)
        rgba = [0.0] * len(image)
        for particle, occluded in zip(state, mask):
            if occluded:
                continue
            projected = camera.project(particle.position)
            if projected is None:
                continue
            px, py, z = projected
            radius = max(0.6, particle.size * self.width / max(0.1, z))
            for y in range(max(y0, int(py - radius)), min(y1, int(py + radius) + 1)):
                for x in range(max(x0, int(px - radius)), min(x1, int(px + radius) + 1)):
                    pixel = (y-y0)*width+(x-x0)
                    if z > depth[pixel] + emitter.depth_bias:
                        continue
                    dx = (x + 0.5 - px) / radius
                    dy = (y + 0.5 - py) / radius
                    strength = max(0.0, 1.0 - dx * dx - dy * dy)
                    if strength <= 0.0:
                        continue
                    index = pixel * 4
                    for channel in range(3):
                        rgba[index + channel] = max(rgba[index + channel], tint[channel] * (1.0 if film_cycle else strength))
                    rgba[index + 3] = max(rgba[index + 3], min(1.0, strength * 0.8))
        return particles.composite(image, rgba, width=width, height=height)


def render_backend(
    scene: scene_module.Scene,
    geometry_document: Mapping[str, Any],
    backend: str,
    **settings: Any,
) -> Renderer:
    """Construct the common or capability-qualified DXR reference path."""
    return Renderer(scene, geometry_document, backend=backend, **settings)


def to_ppm(image: Sequence[float], width: int, height: int, path: str | Path, *, exposure: float = 1.0) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = bytearray(f"P6\n{width} {height}\n255\n".encode("ascii"))
    for pixel in range(width * height):
        base = pixel * 4
        for channel in range(3):
            value = max(0.0, image[base + channel] * exposure)
            value = value / (1.0 + value)
            value = value ** (1.0 / 2.2)
            payload.append(max(0, min(255, int(round(value * 255.0)))))
    path.write_bytes(bytes(payload))


def contact_sheet(frames: Sequence[Sequence[float]], width: int, height: int, columns: int, path: str | Path, *, exposure: float = 1.0) -> None:
    if not frames:
        raise RenderError("contact sheet requires at least one frame")
    columns = max(1, columns)
    rows = (len(frames) + columns - 1) // columns
    sheet_width = width * columns
    sheet_height = height * rows
    sheet = [0.0] * (sheet_width * sheet_height * 4)
    for index, frame in enumerate(frames):
        ox = (index % columns) * width
        oy = (index // columns) * height
        for y in range(height):
            for x in range(width):
                source = (y * width + x) * 4
                target = ((oy + y) * sheet_width + ox + x) * 4
                for channel in range(4):
                    sheet[target + channel] = frame[source + channel]
    to_ppm(sheet, sheet_width, sheet_height, path, exposure=exposure)


def luma(image: Sequence[float], width: int, height: int, x0: int, y0: int, x1: int, y1: int) -> float:
    total = 0.0
    count = 0
    for y in range(max(0, y0), min(height, y1)):
        for x in range(max(0, x0), min(width, x1)):
            base = (y * width + x) * 4
            total += 0.2126 * image[base] + 0.7152 * image[base + 1] + 0.0722 * image[base + 2]
            count += 1
    return total / max(1, count)


def image_difference(a: Sequence[float], b: Sequence[float]) -> dict[str, float]:
    if len(a) != len(b):
        raise RenderError("images have different sizes")
    maximum = 0.0
    total = 0.0
    for index in range(0, len(a), 4):
        for channel in range(3):
            delta = abs(a[index + channel] - b[index + channel])
            maximum = max(maximum, delta)
            total += delta * delta
    count = max(1, (len(a) // 4) * 3)
    return {"max_abs_channel_error": maximum, "rmse": math.sqrt(total / count)}

