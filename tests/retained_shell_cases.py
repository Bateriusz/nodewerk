"""Neutral source14 operands; no authored production or original-source oracle."""
import json

import nw03_compiler as compiler
from retained_composition_cases import moving_composition_document, program, put


def shell_document(levels=2):
    document = moving_composition_document()
    document.settings.update(nw06_output_width='128', nw06_output_height='72')
    render = document.nodes['render']
    render.version = '14.0.0'
    render.params['content_aspect'] = ['2', '1']
    put(render, 'camera', dict(version=2, time_scale=1,
        position=dict(x=[[0,0],[1,.25]], y=[[0,.25],[1,.5]], z=[[0,-5],[1,-4]]),
        rotation_turns=dict(x=[[0,0],[1,.01]], y=[[0,0],[1,.02]], z=[[0,0],[1,0]]),
        projection=dict(kind='infinite_source_window', zoom=[.5,1], center=[0,0],
                        near=.125, storage_extent=[128,64])))
    identity = document.nodes['model0']
    transforms = json.loads(identity.params['transforms'][0])
    transforms['stages'][0]['translation'] = [0,0,0]
    put(identity, 'transforms', transforms)
    document.nodes['shell'] = compiler.GraphNode('shell', 'nw.mesh.subdivided_shell', '1.0.0',
        'initialization', 'logical', params={})
    put(document.nodes['shell'], 'recipe', dict(version=1, levels=levels,
        position_scale=[256,16], material=99, source_pass=0))
    document.nodes['dots'] = compiler.GraphNode('dots', 'nw.texture.channels15', '3.0.0',
        'initialization', 'logical', params={})
    put(document.nodes['dots'], 'recipe', dict(width=4, height=4, base_rgba8=[8,16,24,255],
        dots=dict(color0_rgba8=[12,65,123,255], color1_rgba8=[240,7,128,255], density=8192, seed=11)))
    render.inputs.update(geometry_3=('shell','out'), image_3=('dots','out'))
    surface = program(document)
    surface['materials'].append(dict(id=99, role='unlit_mul2', image=3, base_rgb=[1,1,1],
        post_rgb=[.5,.5,.5], sampling='uv0_point_wrap_nomip_v1', cull='back'))
    surface['batches'].append(dict(geometry=3, material=99, models=[0], casts_shadow=False))
    put(render, 'surface_program', surface)
    return document
