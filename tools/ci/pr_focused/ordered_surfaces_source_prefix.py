"""Recompute original-shader prefix exclusions from the exact source and INIT.

This is the reviewed finite geometry proof, not a native raster receipt. Every
original target and all preceding instances are retained. The independent
native depth gate remains in the first-arm receiver.
"""
from collections import Counter
from fractions import Fraction as F
from hashlib import sha256
import math
import struct

import nw06_retained as retained
import nw06_retained_motion as motion
import nw06_retained_prototype as prototype
import nw06_retained_layout as abi
import nw06_retained_surface_layout as layout
import ordered_surfaces_stable_interval as iv


def need(value,reason):
    if not value:raise ValueError('ordered source prefix: '+reason)


def exact_add(a, b):
    return iv.I(a.lo+b.lo, a.hi+b.hi)


def exact_sub(a, b):
    return iv.I(a.lo-b.hi, a.hi-b.lo)


def exact_mul(a, b):
    values = [x*y for x in (a.lo, a.hi) for y in (b.lo, b.hi)]
    return iv.I(min(values), max(values))


def orient(a, b, p):
    return exact_sub(exact_mul(exact_sub(b[0], a[0]), exact_sub(p[1], a[1])),
                     exact_mul(exact_sub(b[1], a[1]), exact_sub(p[0], a[0])))


def nominal_euler(t):
    sx, sy, sz = [math.sin(x*math.tau) for x in t]
    cx, cy, cz = [math.cos(x*math.tau) for x in t]
    return ((cy*cz, cy*sz, -sy),
            (-cx*sz+sx*sy*cz, cx*cz+sx*sy*sz, sx*cy),
            (sx*sz+cx*sy*cz, -sx*cz+cx*sy*sz, cx*cy))


def nominal_rotate(p, matrix):
    return tuple(sum(p[k]*matrix[k][j] for k in range(3)) for j in range(3))


def verify(document,bank,vertex_bytes,index_bytes,manifest,certificate):
    scene=retained.read(document)
    need(scene.viewport==(240,0,1440,1080) and scene.aspect==(4,3),'foreign source projection')
    need(manifest['graph_sha256']==sha256(document.source_text.encode()).hexdigest() and
         manifest['minimum_required_samples']==54 and manifest['background_layers']==7 and
         len(manifest['rows'])==6,'foreign or narrowed frozen samples')
    need(certificate['observed_initialization'] is True and certificate['samples']==54 and
         certificate['graph_sha256']==manifest['graph_sha256'] and
         certificate['vertices_sha256']==sha256(vertex_bytes).hexdigest(),'foreign observed target certificate')
    observed=tuple(struct.iter_unpack('<8f',vertex_bytes))
    indices=tuple(x[0] for x in struct.iter_unpack('<I',index_bytes))
    need(len(observed)==len(indices)==3*sum(scene.triangles) and indices==tuple(range(len(indices))),
         'changed complete source index-to-vertex ownership')
    nominal_vertices=[prototype.evaluate(packet) for packet in scene.prototypes]
    for ordinal,group in enumerate(nominal_vertices):
        start=3*sum(scene.triangles[:ordinal+2])
        for expected,actual in zip(group,observed[start:start+len(group)],strict=True):
            need(struct.pack('<3f',*expected[:3])==struct.pack('<3f',*actual[:3]) and
                 all(abs(F(a)-F(b))<=iv.NORMAL_ERROR for a,b in zip(actual[3:6],expected[3:6])),
                 'actual prototype position or approved normal enclosure differs')
    body=scene.surfaces[0]
    background,=[b for b in scene.surfaces if b['prototype']==3 and b['source_pass']==0]
    need(body['count']==1 and background['count']==7,'source target instance counts differ')
    body_row=next(r for r in bank.rows if r.role==layout.OPAQUE_ROLE)
    background_row,=[r for r in bank.rows if r.role==layout.ADDITIVE_ROLE and r.reserved[1]==0]
    need((body_row.draw,background_row.draw)==(44,48) and
         (body_row.first_index,body_row.index_count,body_row.instance_count,body_row.first_instance)==(15576,2304,1,0) and
         (background_row.first_index,background_row.index_count,background_row.instance_count,background_row.first_instance)==(17880,3402,7,0),
         'foreign source target rows or original indirect arguments')

    def clip_point(world, eye, rotation, zoom):
        relative = iv.vadd(world, (-x for x in eye))
        view = tuple(iv.view_dot(relative, row) for row in rotation)
        near, far = scene.camera['near'], scene.camera['far']
        a = iv.value(iv.bits(far/(far-near)))
        b = iv.value(iv.bits(near*far/(far-near)))
        return (view[0]*zoom, (view[1]*zoom)*iv.value(iv.bits(scene.aspect[0]/scene.aspect[1])),
                view[2]*a-b, view[2])


    def project_clip(clip):
        assert clip[3].lo > 0
        x, y, depth = (v.divide(clip[3]) for v in clip[:3])
        vx, vy, w, h = scene.viewport
        sx, sy = (x+1)*(w/2)+vx, (1-y)*(h/2)+vy
        fx, fy = iv.fmad(x, iv.I(w/2), iv.I(vx+w/2)), iv.fmad(-y, iv.I(h/2), iv.I(vy+h/2))
        sx = iv.I(min(sx.lo, fx.lo), max(sx.hi, fx.hi)).expanded(iv.SNAP_ERROR)
        sy = iv.I(min(sy.lo, fy.lo), max(sy.hi, fy.hi)).expanded(iv.SNAP_ERROR)
        return sx, sy, depth


    def clip_rejections(clips):
        names = ('left', 'right', 'bottom', 'top', 'near', 'far')
        planes = [(exact_add(c[3], c[0]), exact_sub(c[3], c[0]),
                   exact_add(c[3], c[1]), exact_sub(c[3], c[1]), c[2], exact_sub(c[3], c[2]))
                  for c in clips]
        return {name: float(-max(p[k].hi for p in planes)) for k, name in enumerate(names)
                if max(p[k].hi for p in planes) < 0}


    def robust_screen(points, nominal, pixels):
        coordinate = max(max(abs(q.lo-F(n)), abs(q.hi-F(n)))
                         for actual, ref in zip(points, nominal)
                         for q, n in zip(actual[:2], ref[:2]))
        if coordinate > iv.COORDINATE_CEILING:
            return coordinate, [], None
        # Exact endpoint orientation tests under the SAME fixed 1/128-pixel
        # coordinate allowance. No floating-point predicate or tolerance is used.
        boxes = [tuple(iv.I(F(v)-iv.COORDINATE_CEILING, F(v)+iv.COORDINATE_CEILING)
                       for v in p[:2]) for p in nominal]
        winding = orient(*boxes)
        signs = []
        for x, y in pixels:
            point = iv.vec((F(2*x+1, 2), F(2*y+1, 2)))
            edges = [orient(boxes[i], boxes[(i+1)%3], point) for i in range(3)]
            outside = (winding.lo > 0 and any(e.hi < 0 for e in edges)) or (
                       winding.hi < 0 and any(e.lo > 0 for e in edges))
            inside = (winding.lo > 0 and all(e.lo > 0 for e in edges)) or (
                      winding.hi < 0 and all(e.hi < 0 for e in edges))
            signs.append(dict(pixel=[x, y], status='outside' if outside else 'inside' if inside else 'unproved',
                              edge_intervals=[e.serial() for e in edges]))
        return coordinate, signs, winding


    def project_case(fixed, batch, instance, chosen):
        tick = fixed['tick']
        u = iv.phase(scene.surface_models[0]['clock'], tick, scene.duration)
        eye, view_matrix, zoom = iv.camera(scene, u)
        k0, k1 = scene.camera['keys']
        nominal_eye = tuple(a+float(u.point())*(b-a) for a, b in zip(k0['position'], k1['position']))
        nominal_turns = tuple(a+float(u.point())*(b-a) for a, b in zip(k0['rotation_turns'], k1['rotation_turns']))
        for _, _, translation in motion.evaluate(scene.scene_translation, tick, scene.duration)[2]:
            nominal_eye = tuple(x-y for x, y in zip(nominal_eye, translation))
        nominal_view = tuple(zip(*nominal_euler(nominal_turns)))
        repeat = iv.vec((1, 0, 0)), iv.vec((0, 1, 0)), iv.vec((0, 0, 1))
        step = iv.euler(iv.vec(batch['rotation_step_turns']))
        nominal_repeat = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
        nominal_step = nominal_euler(batch['rotation_step_turns'])
        for _ in range(instance):
            repeat = tuple(iv.rotate(row, step) for row in repeat)
            nominal_repeat = tuple(nominal_rotate(row, nominal_step) for row in nominal_repeat)
        start = 3*sum(scene.triangles[:batch['prototype']])
        ordinal = batch['prototype']-2
        clips, nominal, points, observed_indices = [], [], [], []
        for index in range(3*chosen['triangle'], 3*chosen['triangle']+3):
            vertex = nominal_vertices[ordinal][index]
            actual_index = indices[start+index]
            observed_indices.append(actual_index)
            actual_vertex = observed[actual_index]
            position, normal = iv.vec(actual_vertex[:3]), iv.vec(actual_vertex[3:6])
            position = iv.vadd(position, iv.scale(normal, iv.I(instance)*batch['normal_step']))
            position = iv.scale(iv.scale(iv.rotate(position, repeat), batch['inner_scale']), batch['batch_scale'])
            world = iv.model(position, scene.surface_models[batch['model']], u)
            clip = clip_point(world, eye, view_matrix, zoom)
            clips.append(clip)
            p = tuple(x+n*(instance*batch['normal_step']) for x, n in zip(vertex[:3], vertex[3:6]))
            p = tuple(x*batch['inner_scale']*batch['batch_scale'] for x in nominal_rotate(p, nominal_repeat))
            for s, t, d in motion.evaluate(scene.surface_models[batch['model']], tick, scene.duration)[2]:
                p = tuple(x+y for x, y in zip(nominal_rotate(tuple(a*b for a, b in zip(p, s)), nominal_euler(t)), d))
            v = nominal_rotate(tuple(x-y for x, y in zip(p, nominal_eye)), nominal_view)
            near, far = scene.camera['near'], scene.camera['far']
            nominal.append((240+720*(1+v[0]/v[2]), 540*(1-v[1]*4/3/v[2]),
                            far/(far-near)-near*far/(far-near)/v[2]))
        rejected = clip_rejections(clips)
        projected = all(c[3].lo > 0 for c in clips)
        if projected:
            points = [project_clip(c) for c in clips]
        pixels = [(x, y) for y in range(fixed['crop'][1], fixed['crop'][3])
                  for x in range(fixed['crop'][0], fixed['crop'][2])]
        coordinate, screen_tests, winding = robust_screen(points, nominal, pixels) if projected else (None, [], None)
        result = dict(instance=instance, triangle=chosen['triangle'], observed_vertex_indices=observed_indices,
                      clip_intervals=[[v.serial() for v in p] for p in clips],
                      nominal_projected=nominal, projected_intervals=[[v.serial() for v in p] for p in points],
                      wholly_rejected_clip_planes=rejected, all_positive_clip_w=projected,
                      coordinate_error=float(coordinate) if coordinate is not None else None,
                      within_coordinate_ceiling=bool(coordinate is not None and coordinate <= iv.COORDINATE_CEILING),
                      screen_winding_interval=winding.serial() if winding is not None else None,
                      screen_tests=screen_tests)
        if rejected:
            result['coverage_status'] = 'excluded_by_clip_plane'
        elif screen_tests and all(p['status'] == 'outside' for p in screen_tests):
            result['coverage_status'] = 'excluded_at_all_fixed_pixels'
        elif screen_tests and all(p['status'] == 'inside' for p in screen_tests):
            result['coverage_status'] = 'covers_all_fixed_pixels'
        else:
            result['coverage_status'] = 'unproved'
        return result


    matrix=[]
    for fixed_index,fixed in enumerate(manifest['rows']):
        selections=[('body',body,0,fixed['body'],body_row)]+[
            ('background',background,i,chosen,background_row) for i,chosen in enumerate(fixed['background'])]
        for layer,(role,batch,target,chosen,row) in enumerate(selections):
            projections=[project_case(fixed,batch,instance,chosen) for instance in range(target+1)]
            target_projection=projections[-1];certified=certificate['rows'][fixed_index]['triangles'][layer]
            need(target_projection['nominal_projected']==[tuple(p) for p in certified['nominal_projected']] and
                 target_projection['projected_intervals']==certified['projected_intervals'] and
                 target_projection['coverage_status']=='covers_all_fixed_pixels' and
                 certified['analytic_geometry_depth_error']<float(iv.DEPTH_CEILING),
                 'target changed or lost its original coverage/depth certificate')
            prefixes=projections[:-1]
            need(all(p['coverage_status'] in ('excluded_by_clip_plane','excluded_at_all_fixed_pixels') for p in prefixes),
                 'an earlier instance is not proved absent at every frozen pixel')
            matrix.append(dict(tick=fixed['tick'],crop=fixed['crop'],role=role,target_instance=target,
                triangle=chosen['triangle'],observer_row=row.draw,
                draw=[3,target+1,row.first_index+3*chosen['triangle'],0,0],
                target_certificate=certified,prefix_projections=prefixes,target_projection=target_projection))
    prefixes=[p for row in matrix for p in row['prefix_projections']]
    need(len(matrix)==48 and len(prefixes)==126 and sum(len(r['crop'])==4 for r in matrix)==48,
         'prefix proof omitted an original case')
    return dict(graph_sha256=manifest['graph_sha256'],vertex_sha256=sha256(vertex_bytes).hexdigest(),
        index_sha256=sha256(index_bytes).hexdigest(),all_target_cases=48,unique_fixed_pixels=54,
        target_pixel_evaluations=432,earlier_instance_triangles=126,earlier_instance_pixel_pairs=1134,
        prefix_results=dict(Counter(p['coverage_status'] for p in prefixes)),
        coordinate_ceiling=float(iv.COORDINATE_CEILING),depth_ceiling=float(iv.DEPTH_CEILING),
        maximum_target_coordinate_error=max(r['target_certificate']['screen_coordinate_error'] for r in matrix),
        maximum_target_analytic_depth_error=max(r['target_certificate']['analytic_geometry_depth_error'] for r in matrix),
        minimum_allowed_observed_nominal_error=math.nextafter(float(min(
            iv.DEPTH_CEILING-2*F(r['target_certificate']['analytic_geometry_depth_error']) for r in matrix)),-math.inf),
        native_raster_acceptance=False,matrix=matrix,
        scope='Original source/INIT bound prefix noninterference; every original target and predicate retained. Native D32 must independently satisfy its original combined bound.')
