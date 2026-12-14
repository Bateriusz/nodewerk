"""Prepare private fixed-source NW43 R3 proof inputs, independent of GPU output."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / sub) for sub in ('tools', 'tests')]
import nw03_compiler as compiler
import nw06_retained as retained
import nw13_audio
from retained_composition_cases import composition_document, program, put

EXTENT = (1920,1080)
TICKS = (0,800)
CUE = 1600
DURATION = 3200
BASE = ROOT / 'fixtures/graphs/channels15/neutral-group-deformation.nwgraph'
FILM = ROOT / 'fixtures/whole_film/projection-translation'
BOUNDS = ((-3.5, 1.75), (-1.75, 1.75), (0, 1.75), (1.75, 1.75), (3.5, 1.75))
DELTAS = (1.5, 1.75, 2.0, 2.25, 2.5)


def box(raw, scale, translation):
    out = deepcopy(raw)
    out['transform'] = [*scale,0,0,0,*translation]
    return out


def source():
    doc = composition_document()
    r = doc.nodes['render']
    ancestor = compiler.load_graph(BASE)
    doc.settings.update(nw06_output_width='1920',nw06_output_height='1080')
    r.params['duration_ticks'] = [str(DURATION)]
    r.params['content_aspect'] = ['16','9']
    source_program = program(doc)
    bend = json.loads(ancestor.nodes['mesh'].params['recipe'][0])
    perlin = json.loads(ancestor.nodes['mesh_aux'].params['recipe'][0])
    cube = json.loads(doc.nodes['geometry1'].params['recipe'][0])
    shell = json.loads(doc.nodes['geometry2'].params['recipe'][0])
    for ordinal, (recipe, version) in enumerate(((box(bend,(.25,)*3,(-3,-2,1)), '5.0.0'),
            (box(perlin,(.25,)*3,(2.75,-2,1)), '5.0.0'), (box(cube,(.75,)*3,(0,0,0)), '3.0.0'),
            (box(shell,(32,)*3,(0,0,0)), '3.0.0'))):
        name = f'geometry{ordinal}'
        node = deepcopy(ancestor.nodes['mesh'])
        node.node_id = name
        node.version = version
        put(node,'recipe',recipe)
        doc.nodes[name] = node
        r.inputs[f'geometry_{ordinal}'] = (name,'out')
    for ordinal in range(4):
        name = f'image{ordinal}'
        image = deepcopy(ancestor.nodes['pattern'])
        image.node_id = name
        values = json.loads(image.params['recipe'][0])
        branch = values['branches'][0]
        branch['base_rgba8'] = [[204,155,100,255],[96,208,156,255],[192,144,96,255],[32,96,160,255]][ordinal]
        if ordinal in (2,3):
            branch['rectangles'] = [dict(center=[.25,.5],radius=[0,0],half_size=[.25,1],
                  rgba8=[112,192,224,255] if ordinal == 2 else [160,48,32,255],alpha=1,power=.5)]
        put(image,'recipe',values)
        doc.nodes[name] = image
        r.inputs[f'image_{ordinal}'] = (name,'out')
    for ordinal in range(6):
        model = doc.nodes[f'model{ordinal}']
        recipe = json.loads(model.params['transforms'][0])
        recipe['clock'] = dict(numerator=1,denominator=1,remainder=0,offset=0,span=4096)
        stage = recipe['stages'][0]
        stage['translation'] = [0,0,0] if not ordinal else [*BOUNDS[ordinal-1],0]
        stage['terms'] = [] if not ordinal else [dict(channel='transform.position',interpolation='linear',
            phase=dict(multiply=1,add=0,repeat=False),gain=1,keys=[[0,[0,0,0]],[1,[0,DELTAS[ordinal-1],0]]])]
        put(model,'transforms',recipe)
    materials = source_program['materials']
    materials.insert(1, dict(id=310,role='lit_mul2',image=1,base_rgb=[.125,.125,.125],
              post_rgb=[.5,.5,.5],sampling='uv0_wrap_aniso4_v1',cull='back'))
    for i, material in enumerate(materials):
        material['image'] = i
    materials[2]['base_rgb'] = [.125,.125,.125]
    materials[2]['post_rgb'] = [.5,.5,.5]
    materials[3]['base_rgb'] = [.5,.5,.5]
    materials[3]['post_rgb'] = [.5,.5,.5]
    source_program['batches'] = [dict(geometry=i,material=mat['id'],models=[1,2,3,4,5] if i == 2 else [0],
                                     casts_shadow=i != 3) for i,mat in enumerate(materials)]
    put(r,'surface_program',source_program)
    put(r,'lights',dict(rows=[
        dict(id=29,position=[-6,5,-2],rgb=[1,.25,.125],gain=.1875,range=32,shadow=True),
        dict(id=3,position=[4,5,-6],rgb=[.125,.25,1],gain=.125,range=32,shadow=False),
        dict(id=17,position=[0,3,-8],rgb=[.25,1,.25],gain=.75,range=32,shadow=True),
    ],shadow_size=512,shadow_near=.125,shadow_bias=.001))
    return doc


def stage(directory):
    directory.mkdir(exist_ok=False)
    first = source()
    sibling = deepcopy(first)
    edited = sibling.nodes['model3']
    motion = json.loads(edited.params['transforms'][0])
    motion['stages'][0]['terms'][0]['gain'] = 2.5
    put(edited,'transforms',motion)
    lights = json.loads(sibling.nodes['render'].params['lights'][0])
    lights['rows'][2]['gain'] = 0
    put(sibling.nodes['render'],'lights',lights)
    for name, document in (('a',first),('b',sibling)):
        (directory/f'{name}.nwgraph').write_text(compiler.emit_semantic_graph_text(document),encoding='utf8',newline='\n')
        scene=retained.read(document)
        assert scene.viewport == (0,0,*EXTENT)
        assert (len(scene.assembly),len(scene.image),len(scene.models)) == (4,4,6)
        assert tuple(row[2] for row in scene.plan.geometries) == (2,2,1,1)
    master = compiler.load_graph(FILM/'neutral-film.nwgraph')
    template = master.nodes.pop('plate')
    master.layout.pop('plate')
    previous = 'clips'
    for index,name in enumerate(('a','b','a')):
        ident = f'cue{index}'
        clip = deepcopy(template)
        clip.node_id = ident
        clip.params = dict(production=[name+'.nwgraph'],duration=[str(CUE)],local_start=['0'],label=[ident])
        clip.inputs = {'previous':(previous,'out')}
        master.nodes[ident] = clip
        previous = ident
    master.nodes['sequence'].inputs['clips'] = (previous,'out')
    score = json.loads((FILM/'neutral-clock.song.json').read_bytes())
    score['duration_ticks'] = 3*CUE
    (directory/'neutral-clock.song.json').write_text(json.dumps(score,sort_keys=True,indent=2)+'\n',encoding='utf8',newline='\n')
    master.nodes['score'].params['sha256'] = [sha256(nw13_audio.compile_to_nwas(score)).hexdigest()]
    (directory/'linked.nwgraph').write_text(compiler.emit_semantic_graph_text(master),encoding='utf8',newline='\n')
    return first, sibling
