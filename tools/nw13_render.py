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
import nw13_particles as particles
import nw13_scene as scene_module
import film_surface_mask
import film_front_panel
import film_atmosphere
import film_diffuse_lobes
import film_ray_analytic
import film_ray_intervals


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
        sky_radiance: Sequence[float] = (0.10, 0.14, 0.22),
        ambient_floor: float = 0.025,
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
        self.sky_radiance = tuple(float(value) for value in sky_radiance)
        self.ambient_floor = float(ambient_floor)
        self.objects: list[RenderObject] = []
        self.presentation_tick = 0
        self.action_tick = 0
        self.objects_by_tick: dict[int, list[RenderObject]] = {}
        self.light_gain: Mapping[str, float] = {}
        self.analytic_plans = getattr(scene, "film_analytic_plans", {})
        self.mask_envelopes = getattr(scene, "film_mask_envelopes", {})
        self.front_panels = getattr(scene, "film_front_panels", {})
        if any(obj.analytic_panel is not None and obj.id not in self.front_panels for obj in scene.objects.values()):
            raise RenderError("analytic_panel requires validated production film admission")
        self.incomplete_ray_searches = 0
        self.unresolved_rays = 0

    def _objects_at(self, tick: int) -> list[RenderObject]:
        if tick in self.objects_by_tick:
            return self.objects_by_tick[tick]
        objects: list[RenderObject] = []
        for obj in self.scene.objects.values():
            node = self.geometry_index.get(obj.geometry)
            if node is None:
                raise RenderError(f"scene object '{obj.id}' references unknown geometry '{obj.geometry}'")
            world = scene_module.world_matrix(self.scene, obj.id, tick)
            inverse = invert_matrix(world)
            local_bounds = self.geometry_bounds[obj.geometry]
            local_center = local_bounds.center
            center = scene_module.transform_point(world, local_center)
            # Use the world-space distance from the transformed bound corners.
            radius = 0.0
            for x in (local_bounds.minimum[0], local_bounds.maximum[0]):
                for y in (local_bounds.minimum[1], local_bounds.maximum[1]):
                    for z in (local_bounds.minimum[2], local_bounds.maximum[2]):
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

    def _march_node(self, node: Mapping[str, Any], origin: Sequence[float], direction: Sequence[float],
                    max_distance: float, *, coverage=None) -> tuple[float, tuple[float, float, float]] | None:
        return self._march_bounded(node, origin, direction, max_distance, coverage=coverage)[0]

    def _march_bounded(self, node, origin, direction, max_distance, *, coverage=None, certified=None, directional=None, local=None, coplanar=False):
        """Return (hit, incomplete); only interval exit establishes a miss."""
        identifier = node["id"]
        interval = geometry.ray_interval(self.field_domains[identifier], origin, direction, 0.0, max_distance)
        if interval is None:
            return None, False
        distance, end = interval
        if certified is not None:
            distance,end=max(distance,certified[0]),min(end,certified[1])
            if distance>end:
                return None, False
        lipschitz = self.field_lipschitz[identifier]
        if directional is not None:
            lipschitz = min(lipschitz,directional)
        rejected_band = False
        contact_pending = False
        for _ in range(self.max_steps):
            if distance>=max_distance:
                return None, contact_pending
            point = tuple(origin[i] + direction[i] * distance for i in range(3))
            value = geometry.evaluate_node(node, point)
            if abs(value) <= self.epsilon:
                if coplanar:
                    contact_pending=True
                    # The expanded entrance is not a coplanar face. Only
                    # an actual zero can authorize a visible sample here.
                    if value==0.:
                        if coverage is None or coverage(distance):
                            return (distance, point), False
                        return None, True  # a continuous face may admit later points in this band
                elif not rejected_band and (coverage is None or coverage(distance)):
                    return (distance, point), False
                rejected_band = True
            else:
                rejected_band = False
            step = geometry.bounded_field_step(value, lipschitz)
            if local:
                step=max(step,film_ray_analytic.local_noise_step(local,distance,value))
            following = (film_surface_mask.continue_band(distance, max(self.epsilon*.25, step))
                         if rejected_band else distance + step)
            if following > end or following>=max_distance:
                return None, contact_pending
            if not following > distance:
                return None, True
            distance = following
        return None, True

    def _trace_masked_object(self,node,origin,direction,limit,coverage):
        return self._masked_search(node,origin,direction,limit,coverage)[0]

    def _masked_search(self,node,origin,direction,limit,coverage,*,classify_material=None):
        """Return (known hit, earliest possibly unresolved local distance)."""
        coplanar=False
        if (plan:=self.analytic_plans.get(node["id"])) is not None:
            try:
                distance=film_ray_analytic.intersection(plan,origin,direction,0.,limit,coverage)
            except film_ray_analytic.Coplanar:
                coplanar=True
            except film_ray_analytic.UncertainSphere:
                slab=geometry.ray_interval(self.field_domains[node["id"]],origin,direction,0.,limit)
                if slab is None:
                    return None,None
                self.incomplete_ray_searches+=1
                return None,slab[0]  # an EPS-band sample cannot disambiguate the isolated root
            except film_ray_analytic.Indeterminate:
                pass  # The bounded SDF path may still resolve the ray.
            else:
                result=None if distance is None else (distance,tuple(o+d*distance for o,d in zip(origin,direction)))
                return result,None
        certified=directional=local=None
        if envelope:=self.mask_envelopes.get(node["id"]):
            try:
                certified,directional,local=film_ray_analytic.envelope_interval(envelope,origin,direction,limit,self.epsilon)
            except film_ray_analytic.Indeterminate:
                pass  # The wider fallback may still resolve the ray.
            else:
                if certified is None:
                    return None,None
        result,incomplete=self._march_bounded(node,origin,direction,limit,coverage=coverage,certified=certified,
                                              directional=directional,local=local,coplanar=coplanar)
        if not incomplete:
            return result,None
        slab=geometry.ray_interval(self.field_domains[node["id"]],origin,direction,0.,limit)
        assert slab is not None
        start,end=slab
        if certified is not None:
            start,end=max(start,certified[0]),min(end,certified[1])
        # Never override a concluded legacy hit or change its epsilon.
        # An unresolved typed field may prove a complete absence or an
        # ordered bracket of real, covered crossings.
        if local and classify_material:
            proof=film_ray_intervals.first_covered_contour(
                local[0],origin,direction,start,end,self.epsilon,classify_material)
            if proof is True:
                return None,None
            if isinstance(proof,film_ray_intervals.RootBracket):
                return proof,None
        self.incomplete_ray_searches+=1
        return None,start

    def trace(self, origin: Sequence[float], direction: Sequence[float], *,
              ignore: str | None = None, max_distance: float | None = None,
              occlusion: bool = False, primary_segment=None) -> Hit | None:
        ray = _normalize(direction)
        if ray == (0.0, 0.0, 0.0):
            if self.front_panels:
                self.unresolved_rays+=1
            return None
        limit = self.max_distance if max_distance is None else min(self.max_distance, max_distance)
        # Existing solids keep the original near-shifted ray and its
        # distances. Opted panels use the absolute eye/near/far segment
        # used by the shader; compare the two paths in world distance.
        eye,offset,panel_end=primary_segment or (origin,0.,limit)
        panel_ray=direction if primary_segment is not None else ray
        compare_end=max(limit+offset,film_surface_mask._f32(panel_end)) if self.front_panels else limit
        best: Hit | None = None
        best_key = (compare_end, -1)
        best_bounds = (compare_end,compare_end)
        incomplete_from = compare_end

        def absolute(bounds):
            lo,hi=bounds
            if offset==0.:
                return bounds
            if lo==hi:
                t=lo+offset
                return t,t
            return math.nextafter(lo+offset,-math.inf),math.nextafter(hi+offset,math.inf)

        for obj in self._objects_at(self.action_tick):
            if ignore is not None and obj.object_id == ignore:
                continue
            if (panel:=self.front_panels.get(obj.object_id)) is not None:
                panel_mask = self.scene.materials[obj.material].surface_mask
                state,lo,hi=film_front_panel.classify(panel,eye,panel_ray,offset,panel_end)
                if state==film_front_panel.MISS:
                    continue
                if state==film_front_panel.UNKNOWN:
                    incomplete_from=min(incomplete_from,lo)
                    continue
                coverage=film_front_panel.contact(panel,eye,panel_ray,(lo,hi),panel_mask,self.action_tick)
                if coverage<=0:
                    if coverage==0:
                        incomplete_from=min(incomplete_from,lo)
                    continue
                bounds=lo,hi
                at=film_front_panel.midpoint(bounds)
                world_distance=max(0.,at-offset)  # Only the reported depth is relative.
            else:
                sphere = self._ray_sphere(origin, ray, obj.center, obj.radius + self.epsilon)
                if sphere is None or sphere[1] <= 0.0:
                    continue
                local_origin, local_direction = self._local_ray(obj, origin, ray)
                if local_direction == (0.0, 0.0, 0.0):
                    continue
                # Normalizing the transformed ray makes its parameter local distance.
                raw_local = transform_direction(obj.inverse, ray)
                scale = _length(raw_local)
                local_limit = min(limit * scale, sphere[1] * scale + 1.0)
                mask = self.scene.materials[obj.material].surface_mask
                if mask:
                    def covered(local_distance, mask=mask, scale=scale):
                        world = tuple(a + b*(local_distance/scale) for a,b in zip(origin, ray))
                        return film_surface_mask.weight(mask, world, self.action_tick) is not None
                    def classify(a,b,mask=mask,scale=scale):
                        return film_ray_intervals.mask_disposition(mask,origin,ray,scale,self.action_tick,a,b)
                    march,unresolved = self._masked_search(obj.node,local_origin,local_direction,local_limit,covered,
                                                          classify_material=classify if mask.mode in ("linear","repeat") else None)
                    if unresolved is not None:
                        incomplete_from=min(incomplete_from,absolute((unresolved/scale,)*2)[0])
                else:
                    march = self._march_node(obj.node, local_origin, local_direction, local_limit)
                if march is None:
                    continue
                if isinstance(march,film_ray_intervals.RootBracket):
                    local_bounds=march.world_bounds(scale)
                    if not local_bounds[1]<limit:
                        incomplete_from=min(incomplete_from,absolute(local_bounds)[0])
                        continue
                    local_distance=march.distance
                    local_point=tuple(o+d*local_distance for o,d in zip(local_origin,local_direction))
                else:
                    local_distance, local_point = march
                    local_bounds=(local_distance/scale,)*2
                world_distance = local_distance / scale
                bounds=absolute(local_bounds)
                at=world_distance+offset
                if not world_distance < limit:
                    continue
            key = (at, self.object_indices[obj.object_id])
            if best is not None and (bounds[0]!=bounds[1] or best_bounds[0]!=best_bounds[1]):
                if bounds[0]<=best_bounds[1] and best_bounds[0]<=bounds[1]:
                    incomplete_from=min(incomplete_from,bounds[0],best_bounds[0])
            if key >= best_key:
                continue
            if panel is not None:
                position=film_front_panel.point(panel,eye,panel_ray,at)
                local_point=scene_module.transform_point(obj.inverse,position)
                world_normal=film_front_panel.normal(panel)
            else:
                normal = self._local_normal(obj.node, local_point)
                inverse_transpose = tuple(tuple(row) for row in zip(*obj.inverse[:3]))
                world_normal = _normalize(transform_direction(inverse_transpose, normal))  # type: ignore[arg-type]
                position = (
                    origin[0] + ray[0] * world_distance,
                    origin[1] + ray[1] * world_distance,
                    origin[2] + ray[2] * world_distance,
                )
            best = Hit(world_distance, position, world_normal, obj.object_id, obj.material, local_point)
            best_key = key
            best_bounds = bounds
        # The representative midpoint cannot certify that another
        # candidate is behind the true surface. A point hit has equal
        # bounds; when there is no winner the default upper bound is the end.
        if incomplete_from<compare_end and incomplete_from<=best_bounds[1] and not (occlusion and best is not None):
            self.unresolved_rays+=1
        return best

    def _local_normal(self, node: Mapping[str, Any], point: Sequence[float]) -> tuple[float, float, float]:
        delta = self.epsilon * 2.0
        dx = geometry.evaluate_node(node, (point[0] + delta, point[1], point[2])) - geometry.evaluate_node(node, (point[0] - delta, point[1], point[2]))
        dy = geometry.evaluate_node(node, (point[0], point[1] + delta, point[2])) - geometry.evaluate_node(node, (point[0], point[1] - delta, point[2]))
        dz = geometry.evaluate_node(node, (point[0], point[1], point[2] + delta)) - geometry.evaluate_node(node, (point[0], point[1], point[2] - delta))
        return _normalize((dx, dy, dz))

    def _miss(self, direction: Sequence[float]) -> tuple[float, float, float]:
        # A stable directional sky component makes reflection misses measurable.
        up = max(0.0, direction[1])
        return tuple(base+sky*up for base,sky in zip(self.miss_radiance,self.sky_radiance,strict=True))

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
        hit = self.trace(origin, direction, ignore=ignore, max_distance=distance - self.epsilon * 2.0, occlusion=True)
        return hit is not None

    def _direct(self,hit,view_direction):
        material = self.scene.materials[hit.material]
        normal = hit.normal
        base = material.base_color[:3]
        if mask := material.surface_mask:
            blend = film_surface_mask.weight(mask, hit.position, self.action_tick) or 0
            base = tuple(a+(b-a)*blend for a,b in zip(base,mask.edge_tint))
        if model:=material.diffuse_lobes:
            energy=film_diffuse_lobes.evaluate(model,self.scene.lights,hit.position,normal,
                                               self.presentation_tick,self.light_gain,self.epsilon)
            return [a*b+c for a,b,c in zip(base,energy,material.emission,strict=True)]
        color = [self.ambient_floor + channel * 0.04 for channel in base]
        for light in self.scene.lights.values():
            intensity = light.intensity * self.light_gain.get(light.id, 1.0)
            if intensity == 0.0:
                continue
            at = light.position_track.value_at(self.presentation_tick) if light.position_track else light.position
            to_light = _sub(at, hit.position)
            distance = _length(to_light)
            if not self.epsilon <= distance < light.range:
                continue
            direction = _normalize(to_light)
            ndotl = max(0.0, _dot(normal, direction))
            if ndotl <= 0.0:
                continue
            falloff = (1.0 - distance / light.range) ** 2
            attenuation = falloff * intensity / (1.0 + distance * distance)
            shadow = 0.0 if self._shadowed(hit.position, at, hit.object_id) else 1.0
            for channel in range(3):
                color[channel] += base[channel] * light.color[channel] * ndotl * attenuation * shadow
            half_vector = _normalize((direction[0] - view_direction[0], direction[1] - view_direction[1], direction[2] - view_direction[2]))
            specular = max(0.0, _dot(normal, half_vector)) ** max(2.0, 64.0 * (1.0 - material.roughness))
            specular_strength = material.specular * (0.25 + material.metallic)
            for channel in range(3):
                color[channel] += specular * specular_strength * light.color[channel] * attenuation * shadow
        for channel in range(3):
            color[channel] += material.emission[channel]
        return color

    def shade(self, hit: Hit, view_direction: Sequence[float], bounce: int = 0) -> tuple[float,float,float]:
        # Preserve the historical blend order while avoiding recursion for
        # legitimate high-bounce materials.
        layers=[]
        while True:
            color=self._direct(hit,view_direction)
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
        fog: film_atmosphere.Fog | None = None,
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
        forward = _normalize(camera.forward)
        right = _normalize(_cross(forward, camera.up))
        up = _normalize(_cross(right, forward))
        tangent = math.tan(math.radians(camera.fov_degrees) * 0.5)
        image = [0.0] * (region_width * region_height * 4)
        depth = [math.inf] * (region_width * region_height)
        for row, y in enumerate(range(y0, y1)):
            for column, x in enumerate(range(x0, x1)):
                local_pixel=row*region_width+column
                pixel=local_pixel*4
                before=self.unresolved_rays
                for sample in range(self.samples):
                    sx,sy=(.5,.5) if self.samples==1 else ((sample+.5)/self.samples,(.5+sample*.61803398875)%1)
                    ny=(1.0-2.0*(y+sy)/height)*tangent
                    nx = (2.0 * (x + sx) / width - 1.0) * tangent * camera.aspect
                    direction = _normalize((
                        forward[0] + right[0] * nx + up[0] * ny,
                        forward[1] + right[1] * nx + up[1] * ny,
                        forward[2] + right[2] * nx + up[2] * ny,
                    ))
                    view_projection = _dot(direction, forward)
                    near_distance = camera.near / view_projection
                    far_distance = min(camera.far / view_projection, self.max_distance)
                    start = tuple(camera.position[i] + direction[i] * near_distance for i in range(3))
                    if self.front_panels:
                        hit = self.trace(start,direction,max_distance=far_distance-near_distance,
                                         primary_segment=(camera.position,near_distance,far_distance))
                    else:
                        hit = self.trace(start, direction, max_distance=far_distance - near_distance)
                    if hit is None:
                        color = self._miss(direction)
                    else:
                        color = self.shade(hit, direction)
                        depth[local_pixel] = min(depth[local_pixel],(hit.distance + near_distance) * view_projection)
                    if fog is not None:
                        color=film_atmosphere.mix(fog,color,hit.distance+near_distance if hit else None)
                    for c in range(3): image[pixel+c]+=color[c]/self.samples
                image[pixel + 3] = -1.0 if self.unresolved_rays>before else 1.0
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

