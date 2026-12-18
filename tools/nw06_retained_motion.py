"""Finite affine tracks for the versioned source15-lit retained consumer.

The existing static bank still initializes geometry, images and arguments.
Only the vertex roles evaluate motion from the ordinary uint Tick. The v3
allocation and all its non-vertex shader text are preserved by construction.
"""
from copy import deepcopy
from dataclasses import dataclass, fields, replace
from fractions import Fraction
import math
import re
import struct

import nw06_retained as retained
import nw06_retained_layout as abi
import nw06_retained_mesh as mesh
import nw06_retained_scalar_curve as scalar_curve
import nw06_static_retained as static
from nw06_raster import f32, integer, object_exact, strict_json, vector
from nw06_raster_shaders import array, f, v

UINT_MAX = 0xffffffff


def _round(value):
    # Same finite/FTZ arithmetic domain as the static geometry initializer.
    try:
        value = struct.unpack('<f', struct.pack('<f', value))[0]
    except (OverflowError, struct.error):
        retained.fail('motion', 'nonfinite binary32 intermediate')
    if not math.isfinite(value):
        retained.fail('motion', 'nonfinite binary32 intermediate')
    return math.copysign(0., value) if 0 < abs(value) < 2**-126 else value


def clock(raw, duration, at):
    object_exact(raw, ('numerator', 'denominator', 'remainder', 'offset', 'span'), at)
    n = integer(raw['numerator'], 1, 65535, at+'.numerator')
    d = integer(raw['denominator'], 1, 65535, at+'.denominator')
    if math.gcd(n, d) != 1:
        retained.fail(at, 'clock ratio must be reduced')
    span = integer(raw['span'], 1, 1 << 24, at+'.span')
    if span & (span-1):
        retained.fail(at, 'clock span must be a power of two')
    rem = integer(raw['remainder'], 0, d-1, at+'.remainder')
    offset = integer(raw['offset'], 0, span, at+'.offset')
    product = duration*n+rem
    if product > UINT_MAX or offset+product//d > UINT_MAX:
        retained.fail(at, 'clock arithmetic exceeds uint32')
    return dict(numerator=n, denominator=d, remainder=rem, offset=offset, span=span)


def phase_value(clock, tick, duration):
    """The admitted integer source phase, also used by portable controls."""
    t = min(integer(tick, 0, UINT_MAX, 'tick'), duration)
    q = min(clock['span'], clock['offset']+(t*clock['numerator']+clock['remainder'])//clock['denominator'])
    return q, _round(q/clock['span'])


def _curve_interval(keys):
    # t is rounded into [0,1]. Multiplication/addition are monotone, so rounded
    # segment endpoints bound all executed a + t*(b-a), including cancellation.
    low = [min(value[k] for _, value in keys) for k in range(3)]
    high = [max(value[k] for _, value in keys) for k in range(3)]
    for (_, a), (_, b) in zip(keys, keys[1:]):
        for k in range(3):
            end = _round(a[k]+_round(b[k]-a[k]))
            low[k], high[k] = min(low[k], end), max(high[k], end)
    return tuple(zip(low, high))


def _add_interval(current, interval, gain):
    result = []
    for (lo, hi), (a, b) in zip(current, interval):
        x, y = sorted((_round(a*gain), _round(b*gain)))
        result.append((_round(lo+x), _round(hi+y)))
    return tuple(result)


def recipe(raw, duration, at='affine motion', *, version=2):
    object_exact(raw, ('version', 'clock', 'stages'), at)
    integer(raw['version'], version, version, at+'.version')
    checked_clock = clock(raw['clock'], duration, at+'.clock')
    stages, term_count, key_count, cubic_count = [], 0, 0, 0
    for i, stage in enumerate(retained._list(raw['stages'], 1, 3, at+'.stages')):
        label = f'{at}.stages[{i}]'
        object_exact(stage, ('scale', 'rotation_turns', 'translation', 'terms'), label)
        scale = vector(stage['scale'], 3, .125, 32, label+'.scale')
        rotation = vector(stage['rotation_turns'], 3, -16, 16, label+'.rotation_turns')
        translation = vector(stage['translation'], 3, -64, 64, label+'.translation')
        intervals = {'transform.rotation': tuple((x, x) for x in rotation),
                     'transform.position': tuple((x, x) for x in translation)}
        terms = []
        for j, term in enumerate(retained._list(stage['terms'], 0, 4, label+'.terms')):
            where = f'{label}.terms[{j}]'
            cubic = version == 4 and type(term) is dict and term.get('interpolation') == 'cubic'
            members = ('channel', 'interpolation', 'phase', 'gain', 'keys')
            object_exact(term, (*members, 'axis') if cubic else members, where)
            channel = term['channel']
            if channel not in ('transform.rotation', 'transform.position') or (not cubic and term['interpolation'] != 'linear'):
                retained.fail(where, 'expected a finite linear position or rotation term')
            phase = object_exact(term['phase'], ('multiply', 'add', 'repeat'), where+'.phase')
            if type(phase['repeat']) is not bool:
                retained.fail(where, 'repeat must be boolean')
            control = scalar_curve.control if cubic else f32
            phase = dict(multiply=control(phase['multiply'], 0, 16, where+'.multiply'),
                         add=control(phase['add'], -16, 16, where+'.add'), repeat=phase['repeat'])
            gain = control(term['gain'], -4, 4, where+'.gain')
            limit = 16 if channel == 'transform.rotation' else 64
            if cubic:
                axis = term['axis']
                if axis not in ('x', 'y', 'z'):
                    retained.fail(where, 'cubic term requires one scalar axis')
                curve = scalar_curve.read(term['keys'], -limit, limit, where)
                index = 'xyz'.index(axis)
                bounds = list(intervals[channel])
                bounds[index], = _add_interval((bounds[index],), (curve.bounds,), gain)
                intervals[channel] = tuple(bounds)
                terms.append(dict(channel=channel, interpolation='cubic', phase=phase, gain=gain, axis=axis, curve=curve))
                cubic_count += 1
            else:
                keys = []
                for key in retained._list(term['keys'], 2, 32, where+'.keys'):
                    retained._list(key, 2, 2, where+'.key')
                    keys.append((f32(key[0], 0, 1, where+'.time'),
                                 vector(key[1], 3, -64, 64, where+'.value')))
                if any(b[0]-a[0] < 2**-16 for a, b in zip(keys, keys[1:])):
                    retained.fail(where, 'key times must increase by at least 2^-16')
                intervals[channel] = _add_interval(intervals[channel], _curve_interval(keys), gain)
                terms.append(dict(channel=channel, interpolation='linear', phase=phase, gain=gain, keys=tuple(keys)))
                key_count += len(keys)
            if any(lo < -limit or hi > limit for lo, hi in intervals[channel]):
                retained.fail(where, 'ordered channel sum exceeds its finite bound')
            term_count += 1
        stages.append(dict(scale=scale, rotation_turns=rotation, translation=translation, terms=tuple(terms),
                           translation_interval=intervals['transform.position']))
    if term_count > 4 or key_count > 32:
        retained.fail(at, 'recipe exceeds four terms or 32 key rows')
    if version == 4 and not cubic_count:
        retained.fail(at, 'affine v4 requires an owned cubic term')
    return dict(version=version, clock=checked_clock, stages=tuple(stages))


def _translation_only(recipe, at):
    bounds = ((0., 0.),)*3
    for stage in recipe['stages']:
        if (stage['scale'] != (1., 1., 1.) or stage['rotation_turns'] != (0., 0., 0.) or
                any(t['channel'] != 'transform.position' for t in stage['terms'])):
            retained.fail(at, 'common scene translation cannot scale or rotate')
        bounds = _add_interval(bounds, stage['translation_interval'], 1.)
    if any(lo < -64 or hi > 64 for lo, hi in bounds):
        retained.fail(at, 'common translation exceeds its finite bound')


def _camera_bound(camera):
    keys = camera['keys']
    for k in range(len(keys)-1):
        p0, p1 = keys[k]['position'], keys[k+1]['position']
        a, b = max(0, k-1), min(k+2, len(keys)-1)
        dt = _round(keys[k+1]['time']-keys[k]['time'])
        for axis in range(3):
            pd = _round(p1[axis]-p0[axis])
            d0 = pd if k == 0 else _round(_round(dt*_round(p1[axis]-keys[a]['position'][axis])) /
                                          _round(keys[k+1]['time']-keys[a]['time']))
            d1 = pd if k == len(keys)-2 else _round(_round(dt*_round(keys[b]['position'][axis]-p0[axis])) /
                                                   _round(keys[b]['time']-keys[k]['time']))
            # Exact rational controls avoid an inward-rounded host admission.
            controls = (Fraction(p0[axis]), Fraction(p0[axis])+Fraction(d0)/3,
                        Fraction(p1[axis])-Fraction(d1)/3, Fraction(p1[axis]))
            if any(abs(x) > 127 for x in controls):
                retained.fail('motion camera', 'Hermite position hull exceeds the reserved finite domain')


@dataclass(frozen=True)
class MotionScene(static.StaticScene):
    version: int = 5
    model_transform: dict | None = None
    scene_translation: dict | None = None


def read(document):
    nodes = document.nodes
    presents = [n for n in nodes.values() if n.operator_id == 'nw.render.present']
    if len(presents) != 1:
        retained.fail('motion closure', 'one Present required')
    present = presents[0]
    if (present.version != '1.0.0' or present.frequency != 'frame' or present.residency != 'gpu' or
            present.history is not None or present.params or set(present.inputs) != {'image'}):
        retained.fail('motion closure', 'ordinary frame/gpu Present v1 required')
    reached = {present.node_id}

    def upstream(node, port, operator, version, output):
        pair = node.inputs.get(port)
        source = nodes.get(pair[0]) if pair and len(pair) == 2 else None
        versions = (version,) if isinstance(version, str) else version
        if (source is None or pair[1] != output or source.operator_id != operator or source.version not in versions or
                source.history is not None or source.node_id in reached):
            retained.fail(node.node_id, 'unexpected or shared producer on '+port)
        reached.add(source.node_id)
        return source

    render = upstream(present, 'image', 'nw.render.retained_passes', ('5.0.0', '6.0.0', '7.0.0', '11.0.0'), 'image')
    required = {'texture', 'mesh', 'model_transform'}
    deformed = render.version == '11.0.0'
    paired = render.version == '7.0.0' or deformed
    if paired:
        required |= {name + '_aux' for name in required}
    if (set(render.inputs) not in (required, required | {'scene_translation'}) or
            render.frequency != 'frame' or render.residency != 'gpu'):
        retained.fail('motion render', 'expected frame consumer with texture, mesh and model_transform')
    values = retained.node_values(render)
    duration = integer(values['duration_ticks'], 1, 0xfffffffe, 'duration')
    producers = {}
    for suffix in ('', '_aux') if paired else ('',):
        for port, operator in (('texture', 'nw.texture.channels15'), ('mesh', 'nw.mesh.assembly')):
            version = ('5.0.0' if deformed else '3.0.0') if paired and port == 'mesh' else '2.0.0'
            node = upstream(render, port+suffix, operator, version, 'out')
            if node.inputs or node.frequency != 'initialization' or node.residency != 'logical':
                retained.fail(node.node_id, 'recipe must be initialization/logical with no inputs')
            producers[port+suffix] = node
    affine = {}
    for port in ('model_transform', 'model_transform_aux', 'scene_translation'):
        if port not in render.inputs:
            continue
        node = upstream(render, port, 'nw.scene.affine', '2.0.0', 'out')
        if (node.inputs or node.frequency != 'initialization' or node.residency != 'cpu' or
                set(node.params) != {'transforms'} or len(node.params['transforms']) != 1):
            retained.fail(node.node_id, 'affine recipe must be initialization/cpu with one transforms string')
        affine[port] = recipe(strict_json(node.params['transforms'][0], node.node_id), duration, node.node_id)
    if reached != set(nodes):
        retained.fail('motion closure', 'dead side source or undeclared dependency')
    model, common = affine['model_transform'], affine.get('scene_translation')
    if common is not None:
        if model['clock'] != common['clock']:
            retained.fail('motion clock', 'model and common translation clocks differ')
        _translation_only(common, 'scene_translation')
    if paired:
        from nw06_retained_groups import read_pair
        return read_pair(document, render, values, producers, affine)
    # Use the unchanged, explicit v3 mesh/image/material/camera admission.
    projected = deepcopy(document)
    # Native-equivalent numeric spellings are already validated above.
    # Feed their values to the unchanged V3 implementation, whose historical
    # source grammar deliberately remains separate from the new consumer.
    projected.nodes[render.node_id].params['duration_ticks'] = [str(values['duration_ticks'])]
    projected.nodes[render.node_id].params['content_aspect'] = [str(x) for x in values['content_aspect']]
    for port in ('model_transform', 'scene_translation'):
        pair = projected.nodes[render.node_id].inputs.pop(port, None)
        if pair is not None:
            del projected.nodes[pair[0]]
    projected.nodes[render.node_id].version = '3.0.0'
    # The explicit source version selects validated per-row light policy;
    # no placeholder directional row or new package version is synthesized.
    base = static.read(projected, _independent_lights=render.version == '6.0.0')
    _camera_bound(base.camera)
    active = mesh.assembly_faces(base.assembly, triangle_limit=abi.MAX_V2_PRODUCER_TRIANGLES)
    radius = static._checked_geometry(base.assembly, active, radius=True)
    check_radius(model, radius)
    values = {row.name: getattr(base, row.name) for row in fields(static.StaticScene)}
    values.update(source_nodes=tuple(sorted(nodes)), version=5, model_transform=model, scene_translation=common)
    return MotionScene(**values)


def check_radius(model, radius):
    for stage in model['stages']:
        translation = tuple(max(abs(lo), abs(hi)) for lo, hi in stage['translation_interval'])
        radius = math.nextafter(max(stage['scale'])*radius+math.hypot(*translation)+1/64, math.inf)
        if radius > 128:
            retained.fail('motion', 'transformed position sphere exceeds 128')



def evaluate(recipe, tick, duration):
    """Finite scalar semantics; runtime evaluation remains in the vertex roles."""
    q, u = phase_value(recipe['clock'], tick, duration)
    result = []
    for stage in recipe['stages']:
        rotation, position = list(stage['rotation_turns']), list(stage['translation'])
        for term in stage['terms']:
            phase = _round(_round(u*term['phase']['multiply'])+term['phase']['add'])
            phase = _round(phase-math.floor(phase)) if term['phase']['repeat'] else min(1., max(0., phase))
            target = rotation if term['channel'] == 'transform.rotation' else position
            if term['interpolation'] == 'cubic':
                axis = 'xyz'.index(term['axis'])
                value = scalar_curve.evaluate(term['curve'], phase)
                target[axis] = _round(target[axis]+_round(value*term['gain']))
                continue
            keys = term['keys']
            if phase <= keys[0][0]:
                value = keys[0][1]
            elif phase >= keys[-1][0]:
                value = keys[-1][1]
            else:
                k = next(i for i in range(len(keys)-1) if phase < keys[i+1][0])
                a, b = keys[k], keys[k+1]
                t = _round(_round(phase-a[0])/_round(b[0]-a[0]))
                value = tuple(_round(x+_round(t*_round(y-x))) for x, y in zip(a[1], b[1]))
            target[:] = [_round(x+_round(y*term['gain'])) for x, y in zip(target, value)]
        result.append((stage['scale'], tuple(rotation), tuple(position)))
    return q, u, tuple(result)


def _clock_hlsl(scene):
    c = scene.model_transform['clock']
    return f'''float MotionPhase(){{
    uint t=min(Tick,{scene.duration}u);uint product=t*{c['numerator']}u+{c['remainder']}u;
    uint q=min({c['span']}u,{c['offset']}u+product/{c['denominator']}u);
    precise float phase=float(q)/float({c['span']}u);return phase;
}}
'''


def _track_hlsl(term, name):
    if term['interpolation'] == 'cubic':
        phase = term['phase']
        # A normal shifted value in [0,1) survives subtraction from floor
        # zero. For all other shifted values a nonzero fraction is normal.
        select = 'shifted-floor(shifted)' if phase['repeat'] else 'saturate(shifted)'
        return scalar_curve.shader(term['curve'], name+'Curve')+f'''float {name}(float u){{
    precise float multiplied=RetainedScalarFTZ(u*{f(phase['multiply'])});
    precise float shifted=RetainedScalarFTZ(multiplied+{f(phase['add'])});
    precise float phase={select};
    precise float value={name}Curve(phase);
    return RetainedScalarFTZ(value*{f(term['gain'])});
}}
'''
    keys = term['keys']
    source = array('float', name+'Time', (f(t) for t, _ in keys))
    source += array('float3', name+'Value', (v(value) for _, value in keys))
    phase = term['phase']
    source += f'''float3 {name}(float u){{
    precise float multiplied=u*{f(phase['multiply'])};precise float shifted=multiplied+{f(phase['add'])};
    precise float phase={"shifted-floor(shifted)" if phase['repeat'] else "saturate(shifted)"};
    precise float3 value;
    if(phase<={name}Time[0])value={name}Value[0];
    else if(phase>={name}Time[{len(keys)-1}u])value={name}Value[{len(keys)-1}u];
    else{{uint k=0u;for(uint j=1u;j<{len(keys)-1}u;++j)if(phase>={name}Time[j])k=j;
        precise float numerator=phase-{name}Time[k];precise float denominator={name}Time[k+1u]-{name}Time[k];
        precise float t=numerator/denominator;precise float3 delta={name}Value[k+1u]-{name}Value[k];
        precise float3 scaled=t*delta;value={name}Value[k]+scaled;
    }}
    precise float3 result=value*{f(term['gain'])};return result;
}}
'''
    return source


def _recipe_hlsl(recipe, prefix, *, common=False):
    if recipe is None:
        return 'float3 CommonTranslation(float u){return float3(0,0,0);}\n'
    source = ''
    for i, stage in enumerate(recipe['stages']):
        for j, term in enumerate(stage['terms']):
            source += _track_hlsl(term, f'{prefix}Track{i}_{j}')
    source += ('float3 CommonTranslation(float u){precise float3 result=0;\n' if common else
               'void Model(float u,float3 inputPosition,float3 inputNormal,out precise float3 position,out precise float3 normal){\n    position=inputPosition;normal=inputNormal;\n')
    for i, stage in enumerate(recipe['stages']):
        source += f'{{precise float3 translation={v(stage["translation"])};\n'
        if not common:
            source += f'precise float3 turns={v(stage["rotation_turns"])};\n'
        for j, term in enumerate(stage['terms']):
            target = 'turns' if term['channel'] == 'transform.rotation' else 'translation'
            if term['interpolation'] == 'cubic':
                lane = f'{target}.{term["axis"]}'
                source += f'{lane}=RetainedScalarFTZ({lane}+{prefix}Track{i}_{j}(u));\n'
            else:
                source += f'{target}={target}+{prefix}Track{i}_{j}(u);\n'
        if common:
            source += 'result=result+translation;}\n'
        else:
            source += f'''float3x3 rotation=Euler(turns);
    precise float3 scaled=position*{v(stage['scale'])};
    precise float3 p0=scaled.x*rotation[0],p1=scaled.y*rotation[1],p2=scaled.z*rotation[2];
    precise float3 sum=p0+p1;precise float3 rotated=sum+p2;position=rotated+translation;
    precise float3 divided=normal/{v(stage['scale'])};
    precise float3 n0=divided.x*rotation[0],n1=divided.y*rotation[1],n2=divided.z*rotation[2];
    precise float3 nsum=n0+n1;normal=nsum+n2;
}}
'''
    return source+('return result;}\n' if common else 'normal=Unit(normal);}\n')


def _camera_hlsl(scene):
    import nw06_retained_shaders as shaders
    source = shaders._camera(scene)
    start = source.index('void Camera(')
    # Precision applies only to this new version, including out parameters.
    return source[:start]+re.sub(r'\bfloat([34]?)\s+', r'precise float\1 ', source[start:])


def scalar_json(text, at):
    def number(token):
        value = float(token)
        if not math.isfinite(value) or (value == 0 and any(digit in '123456789' for digit in token.lower().split('e')[0])):
            retained.fail(at, 'scalar source number outside finite binary32')
        return value

    return strict_json(text, at, parse_float=number, parse_int=lambda token: -0.0 if token == '-0' else int(token))


def scalar_camera(raw):
    at = 'camera'
    object_exact(raw, ('version', 'time_scale', 'position', 'rotation_turns', 'projection'), at)
    integer(raw['version'], 2, 2, at+'.version')
    camera = {'time_scale': scalar_curve.control(raw['time_scale'], 0, 1, at+'.time_scale')}
    for channel, control_limit, hull_limit in (('position', 128, 127), ('rotation_turns', 16, 16)):
        axes = object_exact(raw[channel], ('x', 'y', 'z'), at+'.'+channel)
        curves = tuple(scalar_curve.read(axes[axis], -control_limit, control_limit, at+'.'+channel+'.'+axis)
                       for axis in 'xyz')
        if any(lo < -hull_limit or hi > hull_limit for lo, hi in (curve.bounds for curve in curves)):
            retained.fail(at, channel+' scalar hull exceeds its finite bound')
        camera[channel] = curves
    projection = object_exact(raw['projection'], ('kind', 'zoom', 'center', 'near', 'storage_extent'), at+'.projection')
    if projection['kind'] != 'infinite_source_window':
        retained.fail(at, 'expected the source storage projection')
    camera.update(zoom=vector(projection['zoom'], 2, .125, 16, at+'.zoom'),
                  center=vector(projection['center'], 2, -1, 1, at+'.center'),
                  near=f32(projection['near'], .0625, 16, at+'.near'),
                  storage=vector(projection['storage_extent'], 2, 2, 1024, at+'.storage_extent', True))
    return camera


def _source_camera_vertex(scene):
    import nw06_retained_shaders as shaders

    width, height = scene.viewport[2:]
    zx, zy = scene.camera['zoom']
    cx, cy = scene.camera['center']
    source = shaders.HEADER+shaders.TIME+shaders.VERTEX+shaders.VARYING+shaders.UNIT+shaders.EULER
    source += scalar_curve.FTZ_HLSL+_clock_hlsl(scene)+_recipe_hlsl(scene.model_transform, 'Model')
    source += _recipe_hlsl(scene.scene_translation, 'Common', common=True)
    for name in ('position', 'rotation_turns'):
        for axis, curve in zip('XYZ', scene.camera[name], strict=True):
            source += scalar_curve.shader(curve, name+axis)
    return source+f'''RetainedVarying RetainedCameraVS(RetainedVertex input){{
    RetainedVarying o=(RetainedVarying)0;precise float u=MotionPhase();precise float3 world,normal;
    Model(u,input.position,input.normal,world,normal);
    precise float time=RetainedScalarFTZ(u*{f(scene.camera['time_scale'])});
    precise float3 eye=float3(positionX(time),positionY(time),positionZ(time));
    precise float3 turns=float3(rotation_turnsX(time),rotation_turnsY(time),rotation_turnsZ(time));
    precise float3 common=CommonTranslation(u);eye=eye-common;precise float3 relative=world-eye;
    precise float3 view=mul(relative,transpose(Euler(turns)));
    precise float2 scaled=view.xy*{v((zx, zy))};precise float2 centered=view.z*{v((cx, cy))};
    precise float2 shifted=scaled+centered;
    precise float2 sourceClip=shifted+{v((-1/width, 1/height))};
    precise float2 pixelCenter=float2(view.z/float({width}u),-view.z/float({height}u));
    precise float2 adjusted=sourceClip+pixelCenter;
    precise float4 projected=float4(adjusted,view.z-{f(scene.camera['near'])},view.z);
    o.position=projected;o.model=world;o.world=world;o.normal=normal;o.uv=input.uv;return o;
}}
'''


def camera_vertex(scene):
    import nw06_retained_shaders as shaders
    if scene.version in (9,10):
        return _source_camera_vertex(scene)
    near, far = scene.camera['near'], scene.camera['far']
    source = shaders.HEADER+shaders.TIME+shaders.VERTEX+shaders.VARYING+shaders.UNIT+shaders.EULER
    source += _clock_hlsl(scene)+_recipe_hlsl(scene.model_transform, 'Model')
    source += _recipe_hlsl(scene.scene_translation, 'Common', common=True)+_camera_hlsl(scene)
    return source+f'''RetainedVarying RetainedCameraVS(RetainedVertex input){{
    RetainedVarying o=(RetainedVarying)0;precise float u=MotionPhase();precise float3 world,normal;
    Model(u,input.position,input.normal,world,normal);
    precise float3 eye,turns;precise float zoom;Camera(u,eye,turns,zoom);
    precise float3 common=CommonTranslation(u);eye=eye-common;precise float3 relative=world-eye;
    precise float3 view=mul(relative,transpose(Euler(turns)));
    precise float4 projected=float4(view.x*zoom,view.y*zoom*{f(scene.aspect[0]/scene.aspect[1])},view.z*{f(far/(far-near))}-{f(near*far/(far-near))},view.z);
    o.position=projected;o.model=world;o.world=world;o.normal=normal;o.uv=input.uv;return o;
}}
'''


def shadow_vertex(scene, light, face):
    import nw06_retained_shaders as shaders
    origin = scene.lights['rows'][light]['position']
    near, far = scene.lights['shadow_near'], scene.lights['rows'][light]['range']
    forward, up = shaders.FACES[face]
    right = mesh.cross(up, forward)
    source = shaders.HEADER+shaders.TIME+shaders.VERTEX+shaders.UNIT+shaders.EULER
    if scene.version in (9,10):
        source += scalar_curve.FTZ_HLSL
    source += _clock_hlsl(scene)+_recipe_hlsl(scene.model_transform, 'Model')
    return source+f'''float4 RetainedShadowVS(RetainedVertex input):SV_Position{{
    precise float u=MotionPhase();precise float3 world,normal;Model(u,input.position,input.normal,world,normal);
    precise float3 p=world-{v(origin)};precise float3 view=float3(dot(p,{v(right)}),dot(p,{v(up)}),dot(p,{v(forward)}));
    precise float4 projected=float4(view.xy,view.z*{f(far/(far-near))}-{f(near*far/(far-near))},view.z);return projected;
}}
'''


def lower_program(document, scene, extent=None):
    from nw06_export import _root_signature
    if extent is not None:
        scene = replace(scene, width=integer(extent[0], 2, 8192, 'width'),
                        height=integer(extent[1], 2, 8192, 'height'))
    base = static.lower_program(document, replace(scene, version=3))
    families = {abi.V3_INIT: abi.V5_INIT, abi.V3_SURFACE: abi.V5_SURFACE, abi.V3_OUTPUT: abi.V5_OUTPUT}
    resources = tuple(replace(row, pass_family=families.get(row.pass_family, row.pass_family)) for row in base.resources)
    parameters = []
    for row in base.parameters:
        if row.type == abi.V3_TABLE_TYPE:
            value = struct.pack('<2I', abi.V5_DRAW_MAGIC, 5)+row.value[8:]
            row = replace(row, type=abi.V5_TABLE_TYPE, value=value)
        parameters.append(row)
    roots = tuple(_root_signature(row.id, families[row.family],
                  tuple((name, usage, slot, 0, i) for i, (name, usage, slot, _) in enumerate(row.bindings)),
                  constant_dwords={'time': 1}, flags=1 if row.graphics else 0) for row in abi.static_roots())
    rows = abi.static_draw_rows(3*len(scene.triangles), scene.ranges[0]['material'], scene.ranges[0]['source_pass'])
    vertices = {row[abi.VS]: (shadow_vertex(scene, row[abi.LIGHT_INDEX]-1, row[abi.FACE])
                            if row[abi.ROLE] == abi.SHADOW_ROLE else camera_vertex(scene)) for row in rows}
    shaders = tuple(replace(role, generated=replace(role.generated, family=families[role.generated.family],
                            hlsl=vertices.get(role.shader_id, role.generated.hlsl))) for role in base.shaders)
    return replace(base, resources=resources, parameters=tuple(parameters), roots=roots, shaders=shaders)
