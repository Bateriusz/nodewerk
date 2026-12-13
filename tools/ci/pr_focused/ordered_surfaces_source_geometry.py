"""Disposable complete-source nominal geometry for the two Theta observations.

Every camera-depth writer is considered: both legacy ambient rows and all new
opaque batches. Source-only overlap selection never consumes captured pixels.
Observed INIT may be supplied for nearest-owner diagnostics, which remain
nominal geometry, not a portable raster/depth error certificate.
"""
from __future__ import annotations

from dataclasses import astuple, replace
from hashlib import sha256
import json
import math
import struct
from types import SimpleNamespace

import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_layout as abi
import nw06_retained_motion as motion
import nw06_retained_prototype as prototype
import nw06_retained_surface_layout as layout
import nw06_static_group as groups
import nwp_retained

TICK = 250434
GRID = 16
MINIMUM_BARYCENTRIC = .025
MAXIMUM_SPOT_RADIUS = .16
OPAQUE_EXCLUSION_MARGIN = .01
SUPERSEDED_PIXEL = (752, 272)
# Frozen by source-only selection; admission recomputes these exact identities.
PIXEL = (1568, 240)
LAYERS = ((0, 455), (5, 569))


def need(condition, reason):
    if not condition:
        raise ValueError('ordered source geometry: '+reason)


def digest(raw):
    return sha256(raw).hexdigest()


def euler(turns):
    sx, sy, sz = [math.sin(x*math.tau) for x in turns]
    cx, cy, cz = [math.cos(x*math.tau) for x in turns]
    return ((cy*cz, cy*sz, -sy),
            (-cx*sz+sx*sy*cz, cx*cz+sx*sy*sz, sx*cy),
            (sx*sz+cx*sy*cz, -sx*cz+cx*sy*sz, cx*cy))


def rotate(point, matrix):
    return tuple(sum(point[k]*matrix[k][j] for k in range(3)) for j in range(3))


def interpolate(a, b, t):
    return tuple(x+t*(y-x) for x, y in zip(a, b, strict=True))


def source_vertices(scene):
    vertices = []
    for group in scene.assembly:
        primitives = {p['id']: p for p in group['prototypes']}
        for placement in group['placements']:
            primitive = primitives[placement['prototype']]
            for face, keys in enumerate(groups.topology(primitive)):
                points, uvs, normals = groups.evaluate_face(
                    primitive, face, keys, placement['steps'], group['transform'])
                for end in range(2, len(points)):
                    for lane in (0, end-1, end):
                        vertices.append((*points[lane], *normals[lane], *uvs[lane][:2]))
    for packet in scene.prototypes:
        vertices.extend(prototype.evaluate(packet))
    need(len(vertices) == 3*sum(scene.triangles), 'source vertex inventory differs')
    # INIT storage is binary32, even when the source evaluator uses binary64
    # temporaries. Use those stored words for the source-only nominal replay.
    return b''.join(struct.pack('<8f', *vertex) for vertex in vertices)


def source_rows(scene):
    rows = layout.draw_rows(scene.ranges, scene.triangles, scene.batch_rows,
                            len(scene.lights['rows']), scene.shadow_mask, scene.caster_mask)
    return tuple(nwp_retained.Draw(*row[:27], tuple(row[27:])) for row in rows)


def row_identity(row):
    return dict(row=row.draw, role=row.role, state=row.state, prototype=row.reserved[0],
                source_pass=row.reserved[1], batch=row.reserved[2], material=row.material,
                image=row.image, retained=row.retained, vertex=row.vertex, index=row.index,
                first_index=row.first_index, index_count=row.index_count,
                first_instance=row.first_instance, instance_count=row.instance_count,
                vertex_shader=row.vs, pixel_shader=row.ps, depth_resource=row.depth)


def clip_polygon(points):
    """Nominal Sutherland-Hodgman clipping in homogeneous D3D clip space.

    The last two coordinates are pre-perspective UV, interpolated with the
    same edge parameter. No divided behind-camera triangle is raster-tested.
    """
    planes = (('left', lambda p: p[3]+p[0]), ('right', lambda p: p[3]-p[0]),
              ('bottom', lambda p: p[3]+p[1]), ('top', lambda p: p[3]-p[1]),
              ('near', lambda p: p[2]), ('far', lambda p: p[3]-p[2]))
    polygon, clipped = list(points), []
    for name, distance in planes:
        if not polygon:
            break
        if all(distance(p) >= 0 for p in polygon):
            continue
        clipped.append(name)
        result = []
        for a, b in zip(polygon, polygon[1:]+polygon[:1]):
            da, db = distance(a), distance(b)
            if da >= 0:
                result.append(a)
            if (da >= 0) != (db >= 0):
                result.append(interpolate(a, b, da/(da-db)))
        polygon = result
    return polygon, clipped


def triangle_record(row, index, instance, points, clipped, vertex_indices):
    q0, q1, q2 = points
    aa, bb = q0[0]-q2[0], q1[0]-q2[0]
    cc, dd = q0[1]-q2[1], q1[1]-q2[1]
    determinant = aa*dd-bb*cc
    # The ordinary ambient/opaque PSOs cull back faces; screen y points down,
    # so their clockwise front faces have a positive determinant. Additive
    # surfaces preserve their ordinary CULL_NONE state.
    if abs(determinant) <= 1e-8 or (row.role != layout.ADDITIVE_ROLE and determinant <= 0):
        return None
    return dict(row=row, triangle=index, instance=instance, points=points,
                inverse=((dd/determinant, -bb/determinant), (-cc/determinant, aa/determinant)),
                determinant=determinant, clipped=clipped, vertex_indices=vertex_indices)


def barycentric(triangle, pixel):
    q2 = triangle['points'][2]
    delta = pixel[0]+.5-q2[0], pixel[1]+.5-q2[1]
    b0, b1 = (sum(x*y for x, y in zip(row, delta)) for row in triangle['inverse'])
    return b0, b1, 1-b0-b1


def bounds(triangle, margin=0):
    # lambda_i >= -margin is an expanded barycentric triangle. These bounds
    # include its entire hull, not just the unexpanded projected bounding box.
    values = tuple(zip(*triangle['points']))
    return tuple(((1+3*margin)*min(v)-margin*sum(v),
                  (1+3*margin)*max(v)-margin*sum(v)) for v in values[:2])


def in_bounds(box, pixel):
    return all(low <= coordinate+.5 <= high for (low, high), coordinate in zip(box, pixel))


def hit(triangle, pixel):
    weights = barycentric(triangle, pixel)
    points = triangle['points']
    depth = sum(w*p[2] for w, p in zip(weights, points))
    inverse_w = sum(w*p[3] for w, p in zip(weights, points))
    need(inverse_w > 0 and math.isfinite(depth), 'nonfinite or behind-camera covered sample')
    uv = tuple(sum(w*p[j] for w, p in zip(weights, points))/inverse_w for j in (4, 5))
    row = triangle['row']
    return dict(**row_identity(row), triangle=triangle['triangle'], instance=triangle['instance'],
                global_triangle=row.first_index//3+triangle['triangle'],
                vertex_indices=list(triangle['vertex_indices']), depth=depth,
                barycentrics=list(weights), minimum_barycentric=min(weights),
                determinant=triangle['determinant'], clipped_planes=list(triangle['clipped']),
                uv=list(uv), wrapped_uv=[v-math.floor(v) for v in uv])


class Geometry:
    def __init__(self, document, bank=None, vertex_bytes=None, index_bytes=None):
        self.document = document
        self.scene = retained.read(document)
        need(self.scene.version == 7, 'source must be an admitted RDL7 scene')
        if bank is not None:
            need(bank.version == 7, 'observed bank is not RDL7')
            self.scene = replace(self.scene, width=bank.width, height=bank.height)
        canonical_rows = source_rows(self.scene)
        self.bank = bank or SimpleNamespace(table=abi.TABLE, width=self.scene.width,
            height=self.scene.height, version=7, rows=canonical_rows)
        self.rows = self.bank.rows
        # IDs can be relocated by the ordinary linked owner. The nonrelocated
        # draw semantics and source ordinals must still match in full.
        fields = ('draw', 'phase', 'role', 'order', 'image', 'first_index', 'index_count',
                  'first_vertex', 'vertex_count', 'first_instance', 'instance_count',
                  'state', 'material', 'light', 'face', 'reserved')
        need(len(self.rows) == len(canonical_rows) and all(
            all(getattr(actual, field) == getattr(want, field) for field in fields)
            for actual, want in zip(self.rows, canonical_rows)), 'bank draw semantics differ from the complete source')
        canonical = source_vertices(self.scene)
        count = len(canonical)//32
        canonical_indices = struct.pack('<'+'I'*count, *range(count))
        need((vertex_bytes is None) == (index_bytes is None), 'INIT vertices and indices must be supplied together')
        self.observed = vertex_bytes is not None
        vertex_bytes = canonical if vertex_bytes is None else vertex_bytes
        index_bytes = canonical_indices if index_bytes is None else index_bytes
        need(type(vertex_bytes) is bytes and type(index_bytes) is bytes and len(vertex_bytes) == len(canonical)
             and index_bytes == canonical_indices, 'foreign or incomplete INIT vertex/index inventory')
        need(all(vertex_bytes[i:i+12] == canonical[i:i+12] for i in range(0, len(canonical), 32)),
             'INIT positions differ from the complete source')
        self.vertices = tuple(struct.iter_unpack('<8f', vertex_bytes))
        self.indices = tuple(value[0] for value in struct.iter_unpack('<I', index_bytes))
        need(all(math.isfinite(value) for vertex in self.vertices for value in vertex), 'nonfinite INIT vertex word')
        self.depth_rows = tuple(row for row in self.rows if row.role in (abi.AMBIENT_ROLE, layout.OPAQUE_ROLE))
        need(len(self.depth_rows) == 2+sum(batch['prototype'] == 2 for batch in self.scene.surfaces)
             and {row.state for row in self.depth_rows} == {abi.AMBIENT, abi.OPAQUE}
             and len({row.depth for row in self.depth_rows}) == 1, 'camera-depth writer inventory differs')
        self.identity = dict(graph_sha256=digest(document.source_text.encode()),
            semantic_source_sha256=digest(compiler.emit_semantic_graph_text(document).encode()),
            vertices_sha256=digest(vertex_bytes), indices_sha256=digest(index_bytes),
            observed_initialization=self.observed, bank=self.bank.table,
            extent=[self.scene.width, self.scene.height], viewport=list(self.scene.viewport),
            draw_table_sha256=digest(json.dumps([astuple(row) for row in self.rows], separators=(',', ':')).encode()),
            depth_writer_rows=[row_identity(row) for row in self.depth_rows])

    def triangles(self, tick, rows):
        scene = self.scene
        need(type(tick) is int and 0 <= tick <= scene.duration, 'tick outside the source duration')
        k0, k1 = scene.camera['keys']
        need((k0['time'], k1['time'], k0['zoom'], k1['zoom'], scene.camera['time_scale']) == (0, 1, 1, 1, 1),
             'nominal camera requires the admitted two-key unit-zoom source')
        _, u = motion.phase_value(scene.surface_models[0]['clock'], tick, scene.duration)
        eye = interpolate(k0['position'], k1['position'], u)
        for _, _, translation in motion.evaluate(scene.scene_translation, tick, scene.duration)[2]:
            eye = tuple(x-y for x, y in zip(eye, translation))
        camera = tuple(zip(*euler(interpolate(k0['rotation_turns'], k1['rotation_turns'], u))))
        near, far = scene.camera['near'], scene.camera['far']
        a, b = far/(far-near), near*far/(far-near)
        vx, vy, width, height = scene.viewport
        aspect = scene.aspect[0]/scene.aspect[1]
        for row in rows:
            batch = scene.surfaces[row.reserved[2]] if row.role in (layout.OPAQUE_ROLE, layout.ADDITIVE_ROLE) else None
            recipe = scene.surface_models[batch['model']] if batch else scene.model_transform[row.reserved[0]]
            stages = [(scale, euler(turns), translation) for scale, turns, translation in
                      motion.evaluate(recipe, tick, scene.duration)[2]]
            repeat = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
            step = euler(batch['rotation_step_turns']) if batch else None
            for instance in range(row.instance_count):
                points = {}
                for index in self.indices[row.first_index:row.first_index+row.index_count]:
                    vertex = self.vertices[index]
                    position = vertex[:3]
                    if batch:
                        position = tuple(x+n*(instance*batch['normal_step']) for x, n in zip(position, vertex[3:6]))
                        position = tuple(x*batch['inner_scale']*batch['batch_scale'] for x in rotate(position, repeat))
                    for scale, rotation, translation in stages:
                        position = tuple(x+y for x, y in zip(rotate(tuple(x*s for x, s in zip(position, scale)), rotation), translation))
                    view = rotate(tuple(x-y for x, y in zip(position, eye)), camera)
                    points[index] = (view[0], view[1]*aspect, a*view[2]-b, view[2], *vertex[6:8])
                for triangle in range(row.index_count//3):
                    start = row.first_index+3*triangle
                    selected = self.indices[start:start+3]
                    polygon, clipped = clip_polygon([points[index] for index in selected])
                    if len(polygon) < 3:
                        continue
                    need(all(point[3] > 0 for point in polygon), 'clipped polygon has nonpositive w')
                    projected = [(vx+width*.5*(1+p[0]/p[3]), vy+height*.5*(1-p[1]/p[3]),
                                  p[2]/p[3], 1/p[3], p[4]/p[3], p[5]/p[3]) for p in polygon]
                    for end in range(2, len(projected)):
                        item = triangle_record(row, triangle, instance,
                            (projected[0], projected[end-1], projected[end]), clipped, selected)
                        if item is not None:
                            yield item
                if batch:
                    repeat = tuple(rotate(part, step) for part in repeat)


def covering(triangles, pixel):
    found = {}
    for triangle in triangles:
        if not in_bounds(bounds(triangle), pixel) or min(barycentric(triangle, pixel)) < 0:
            continue
        value = hit(triangle, pixel)
        key = value['row'], value['instance'], value['triangle']
        # Clipping may split one source primitive into several fan triangles.
        # Keep one physical source owner rather than inventing a runner-up.
        previous = found.get(key)
        if previous is None or value['minimum_barycentric'] > previous['minimum_barycentric']:
            found[key] = value
    return sorted(found.values(), key=lambda item: (item['depth'], -item['row'], -item['instance'], -item['triangle']))


def nearest(document, bank, vertex_bytes, index_bytes, fixed_rows):
    """Bind every supplied fixed sample to the complete nominal depth owners.

    Supply both INIT byte buffers for observed-input diagnostics, or both None
    for canonical source geometry. ``bank`` may be None for source row IDs.
    Native D32 values are intentionally not an input to owner selection.
    """
    geometry = Geometry(document, bank, vertex_bytes, index_bytes)
    result, samples = [], 0
    for fixed in fixed_rows:
        left, top, right, bottom = fixed['crop']
        need(all(type(v) is int for v in fixed['crop']) and 0 <= left < right <= geometry.scene.width
             and 0 <= top < bottom <= geometry.scene.height, 'invalid fixed crop')
        triangles = list(geometry.triangles(fixed['tick'], geometry.depth_rows))
        points = []
        for y in range(top, bottom):
            for x in range(left, right):
                ranked = covering(triangles, (x, y))
                points.append(dict(pixel=[x, y], nearest_nominal=ranked[0] if ranked else None,
                    runner_up=ranked[1] if len(ranked) > 1 else None,
                    gap_to_next_distinct=ranked[1]['depth']-ranked[0]['depth'] if len(ranked) > 1 else None,
                    covering=ranked))
                samples += 1
        result.append(dict(tick=fixed['tick'], crop=list(fixed['crop']), samples=points))
    need(result and samples, 'empty fixed sample set')
    return dict(**geometry.identity, rows=result, samples=samples, native_raster_acceptance=False,
        scope='Complete-source nominal owner/coverage/runner-up diagnostic with homogeneous clipping and ordinary culling; no portable raster/depth error certificate.')


def additive_identity(geometry):
    scene = geometry.scene
    rows = [row for row in geometry.rows if row.role == layout.ADDITIVE_ROLE and row.reserved[1] == 0]
    need(len(rows) == 1, 'expected one source-pass-zero additive batch')
    row = rows[0]
    batch = scene.surfaces[row.reserved[2]]
    material = next(m for m in scene.surface_materials if m['id'] == row.material)
    need(row.image == 2 and row.retained == layout.IMAGES[2] and row.instance_count == 7
         and row.reserved[0] == batch['prototype'] == 3 and batch['source_pass'] == material['pass'] == 0
         and batch['material'] == row.material and material['texture_input'] == 'texture_add',
         'source additive image/material/batch mapping differs')
    render = geometry.document.nodes[scene.node_id]
    node_id, output = render.inputs[material['texture_input']]
    node = geometry.document.nodes[node_id]
    need(output == 'out' and node.operator_id == 'nw.texture.channels15', 'foreign additive source image')
    raw_recipe = node.params['recipe'][0]
    recipe = json.loads(raw_recipe)
    need(recipe['width'] == recipe['height'] == 512 and len(recipe['branches']) == 1
         and recipe['blur'] == [0, 0] and not recipe['transforms'], 'source spot chain differs')
    branch = recipe['branches'][0]
    need(branch['base_rgba8'] == [0, 0, 0, 0] and not branch['transforms']
         and len(branch['rectangles']) == 1, 'source spot branch differs')
    spot = branch['rectangles'][0]
    need(spot['center'] == [.5, .5] and spot['radius'] == [.25, .25] and spot['half_size'] == [0, 0]
         and spot['alpha'] == 1 and spot['power'] > 0 and any(v > 0 for v in spot['rgba8'][:3]),
         'source image no longer supports the frozen circular-spot criterion')
    return row, dict(**row_identity(row), image_node=node_id, texture_input=material['texture_input'],
        image_extent=[recipe['width'], recipe['height']], image_recipe_sha256=digest(raw_recipe.encode()),
        spot=spot)


def overlap_layers(triangles, pixel):
    candidates = []
    for triangle in triangles:
        if triangle['clipped'] or not in_bounds(bounds(triangle), pixel):
            continue
        if min(barycentric(triangle, pixel)) <= MINIMUM_BARYCENTRIC:
            continue
        value = hit(triangle, pixel)
        radius = math.hypot(*(v-.5 for v in value['wrapped_uv']))
        if radius < MAXIMUM_SPOT_RADIUS:
            candidates.append(dict(**value, nominal_spot_radius=radius))
    return sorted(candidates, key=lambda value: (value['instance'], value['triangle']))


def foreground_free(triangles, pixel):
    return all(not in_bounds(bounds(triangle, OPAQUE_EXCLUSION_MARGIN), pixel)
               or min(barycentric(triangle, pixel)) <= -OPAQUE_EXCLUSION_MARGIN for triangle in triangles)


def foreground_receipt(triangles, rows, pixel):
    """Retain an explicit exclusion decision for every source depth writer."""
    receipt = []
    for row in rows:
        fragments = [triangle for triangle in triangles if triangle['row'].draw == row.draw]
        minimums = [(min(barycentric(triangle, pixel)), triangle) for triangle in fragments]
        closest = max(minimums, key=lambda value: value[0]) if minimums else None
        covered = covering(fragments, pixel)
        need(not covered and (closest is None or closest[0] <= -OPAQUE_EXCLUSION_MARGIN),
             f'frozen overlap is not excluded by the unchanged margin for row {row.draw}')
        receipt.append(dict(**row_identity(row), decision='excluded',
            source_triangles=row.index_count//3*row.instance_count,
            projected_front_fragments=len(fragments),
            projected_source_triangles=len({(triangle['instance'], triangle['triangle']) for triangle in fragments}),
            clipped_front_fragments=sum(bool(triangle['clipped']) for triangle in fragments),
            covering=covered, maximum_minimum_barycentric=closest[0] if closest else None,
            margin_beyond_required=-OPAQUE_EXCLUSION_MARGIN-closest[0] if closest else None,
            closest_projected=dict(instance=closest[1]['instance'], triangle=closest[1]['triangle'],
                barycentrics=list(barycentric(closest[1], pixel)),
                clipped_planes=list(closest[1]['clipped'])) if closest else None))
    return receipt


def overlap(document, *, select=False):
    """Select or admit one source-only point with two visible additive spots.

    Selection uses the original 16-pixel grid and unchanged .025/.16/.01
    nominal criteria. Admission checks every legacy/new camera-depth writer.
    The selected point and layer IDs must be frozen before native capture.
    """
    geometry = Geometry(document)
    need(geometry.scene.viewport == (240, 0, 1440, 1080) and geometry.scene.aspect == (4, 3),
         'overlap witness requires its original FHD viewport')
    background, image = additive_identity(geometry)
    opaque = list(geometry.triangles(TICK, geometry.depth_rows))
    shells = list(geometry.triangles(TICK, (background,)))
    if select:
        vx, vy, width, height = geometry.scene.viewport
        selected = None
        for y in range(vy, vy+height, GRID):
            for x in range(vx, vx+width, GRID):
                pixel = x, y
                layers = overlap_layers(shells, pixel)
                distinct = {value['instance'] for value in layers}
                if len(distinct) >= 2 and foreground_free(opaque, pixel):
                    chosen = [layers[0], next(value for value in layers if value['instance'] != layers[0]['instance'])]
                    selected = pixel, chosen
                    break
            if selected is not None:
                break
        need(selected is not None, 'no complete-source foreground-free additive overlap on the frozen grid')
        pixel, chosen = selected
    else:
        need(PIXEL is not None and LAYERS is not None, 'source-only overlap selection has not been frozen')
        pixel = PIXEL
        need(foreground_free(opaque, pixel), 'frozen overlap is not clear of every camera-depth writer')
        layers = {(value['instance'], value['triangle']): value for value in overlap_layers(shells, pixel)}
        need(all(key in layers for key in LAYERS), 'frozen additive coverage or source spot support differs')
        chosen = [layers[key] for key in LAYERS]
    need(len(chosen) == 2 and chosen[0]['instance'] != chosen[1]['instance'], 'two distinct additive instances required')
    foreground = foreground_receipt(opaque, geometry.depth_rows, pixel)
    old = covering(opaque, SUPERSEDED_PIXEL)
    need(old, 'superseded overlap no longer has its source-only opaque obstruction')
    return dict(**geometry.identity, tick=TICK, pixel=list(pixel), layers=chosen, additive_source=image,
        minimum_nominal_barycentric=MINIMUM_BARYCENTRIC, maximum_nominal_spot_radius=MAXIMUM_SPOT_RADIUS,
        opaque_exclusion_margin=OPAQUE_EXCLUSION_MARGIN, depth_writer_covering=[],
        depth_writer_decisions=foreground,
        checked_depth_writer_triangles=sum(row.index_count//3*row.instance_count for row in geometry.depth_rows),
        supersedes=dict(pixel=list(SUPERSEDED_PIXEL), nearest_nominal=old[0],
                        reason='Previous sample omitted the legacy camera-depth writers.'),
        selection='Frozen source-only row-major 16-pixel grid; complete legacy/new depth-writer exclusion, clipping and ordinary culling.',
        native_raster_acceptance=False,
        claim='Nominal source geometry admission only; native ordinary/black-background-image comparison remains mandatory.')
