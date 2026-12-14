"""Canonical editable source inputs for the five ordinary qualification arms."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import json

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
import nw03_compiler as compiler
import nw13_audio

SOURCE = HERE / "grid-foreground.nwgraph"
FIXTURE = ROOT / "fixtures/whole_film/projection-translation"
GEOMETRY = ROOT / "fixtures/graphs/channels15/neutral-group-deformation.nwgraph"
SOURCE_HASH = "699247f7a57caf11ded68ecf78fbb877fd2fac4a141c8889b77a811ace5365d5"
IDENTITY = [1,1,1,0,0,0,0,0,0]


def put(node, name, value):
    node.params[name] = [json.dumps(value, separators=(",", ":"))]



def controls(current):
    graph=compiler.load_graph(GEOMETRY)
    grid=compiler.load_graph(SOURCE)
    stock=graph.nodes
    render=stock['render']
    render.version='13.0.0' if current else '12.0.0'
    render.inputs.clear()
    del render.params['receiver_materials'],render.params['sampling']
    graph.nodes={k:stock[k] for k in ('render','present')}
    graph.layout={k:v for k,v in graph.layout.items() if k in graph.nodes}
    graph.settings.update(nw06_output_width='256',nw06_output_height='144')
    render.params.update(duration_ticks=['333913'],content_aspect=['2','1'])
    point=dict(id=1,position=[0,3,-2],rgb=[1,1,1],gain=0,range=16,shadow=False)
    put(render,'lights',dict(rows=[point],shadow_size=512,shadow_near=.125,shadow_bias=.001))
    put(render,'grade',dict(c0=[1]*3,c1=[1]*3,gain=1))
    if current:
        axis=dict.fromkeys('xyz',[[0,0],[1,0]])
        put(render,'camera',dict(version=2,time_scale=1,position={**axis,'x':[[0,0],[.125,0],[.5,.125],[1,0]]},rotation_turns=axis,
            projection=dict(kind='infinite_source_window',zoom=[.5,1],center=[0,0],near=.125,storage_extent=[1024,512])))
    else:
        put(render,'camera',dict(interpolation='hermite_time',time_scale=0,near=.125,far=32,
            keys=[dict(time=t,position=[0]*3,rotation_turns=[0]*3,zoom=.5) for t in (0,1)]))

    def bind(prototype,key,ordinal,version):
        node=deepcopy(prototype)
        node.node_id=key+str(ordinal)
        node.version=version
        graph.nodes[node.node_id]=node
        render.inputs[f'{key}_{ordinal}']=(node.node_id,'out')
        return node

    model=bind(grid.nodes['grid_identity'],'model',0,'2.0.0')
    put(model,'transforms',json.loads(model.params['transforms'][0]))
    bind(grid.nodes['white_flat_equivalent'],'image',0,'2.0.0')
    groups=[
        [((.025,.02,.015),(-.052734375,.013671875,.09375)),
         ((.035,.035,.015),(-.0732421875,.0244140625,.171875)),
         ((.01171875,.125,.015625),(.4453125,.546875,2.0)),
         ((.125,.01171875,.015625),(-1.9,.396484375,2.0))],
        [((6,5,.5),(12,-9,64.25))],
    ]
    colors=[(0,.25,.5),(.5,.125,0)]
    if current:
        groups.extend([[((.125,.125,.125),(.625,0,0))],[((.125,.07,.125),(0,0,0))]])
        colors.extend([(.5,0,.25),(.25,.5,0)])
        for ordinal,source_id,ver,offset in ((1,'rotated_0',2,[0,.25,3]),(2,'pseudoramp_1',4,[-.77,-.5,1.75])):
            model=bind(grid.nodes[source_id],'model',ordinal,f'{ver}.0.0')
            raw=json.loads(model.params['transforms'][0]);raw['stages']=raw['stages'][:1]
            raw['stages'][0]['translation']=offset
            if ver==4: raw['stages'][0]['terms'][0]['gain']=4
            put(model,'transforms',raw)
    materials,batches=[],[]
    for i,boxes in enumerate(groups):
        ident=11+i
        item=bind(stock['mesh'],'geometry',i,'3.0.0')
        put(item,'recipe',dict(version=3,prototypes=[dict(id=j+1,kind='box',tessellation=[1,1,1],flags=1,
                srt=[*scale,0,0,0,*position]) for j,(scale,position) in enumerate(boxes)],
            placements=[dict(prototype=j+1,material=ident,source_pass=0,steps=[]) for j in range(len(boxes))],transform=IDENTITY))
        materials.append(dict(id=ident,role='lit_mul2' if i==0 else 'unlit_mul2',image=0,base_rgb=colors[i],post_rgb=[.5]*3,
            sampling='uv0_wrap_trilinear_v1' if i==0 else 'uv0_point_wrap_nomip_v1',cull='back'))
        batches.append(dict(geometry=i,material=ident,models=[max(0,i-1)],casts_shadow=False))
    put(render,'surface_program',dict(version=1,materials=materials,batches=batches))
    return graph


def write(document,path):
    path.write_text(compiler.emit_semantic_graph_text(document),encoding='utf-8',newline='\n')


def inputs(folder):
    folder.mkdir(exist_ok=True)
    for name,current in (('analytic',True),('finite-far',False)):
        write(controls(current),folder/(name+'.nwgraph'))
    raw = SOURCE.read_bytes()
    if sha256(raw).hexdigest() != SOURCE_HASH:
        raise ValueError("different authored Grid source")
    (folder/'grid-foreground.nwgraph').write_bytes(raw)
    silent=json.loads((FIXTURE/'neutral-clock.song.json').read_bytes())
    silent['duration_ticks']=146089
    score=nw13_audio.compile_to_nwas(silent)
    (folder/'neutral-clock.song.json').write_text(json.dumps(silent,sort_keys=True,separators=(',',':'))+'\n',encoding='utf-8',newline='\n')
    for arm,child_source in (('grid','grid-foreground'),('analytic','analytic')):
        child=compiler.load_graph(folder/(child_source+'.nwgraph'))
        child.settings.update(nw06_output_width='1920',nw06_output_height='1080')
        write(child,folder/(arm+'-child.nwgraph'))
        master=compiler.load_graph(FIXTURE/'neutral-film.nwgraph')
        master.nodes['plate'].params.update(production=[arm+'-child.nwgraph'],duration=['146089'],
                                            local_start=['41738'],label=['Grid Stage A'])
        master.nodes['score'].params['sha256']=[sha256(score).hexdigest()]
        write(master,folder/(arm+'-linked.nwgraph'))


    return {name: folder / (name + ".nwgraph") for name in (
        "grid-foreground", "grid-linked", "analytic", "analytic-linked", "finite-far")}
