"""Prepare the edited sample's ordinary peers and inspect its native film/clock.

No asset generation; render evidence uses Nodewerk's existing film CPU oracle.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SDK = Path(os.environ.get('NODEWERK_SDK_ROOT', HERE.parents[1])).resolve()
sys.path.insert(0, str(SDK / 'tools'))
GRAPH = 'in-walks-barbarella.nwgraph'
CHAPTERS = ('astrolabe', 'immersion', 'the_gilt_leaf', 'orchid_lounge',
            'mercury_exchange', 'still_life', 'the_violet_arcade', 'after_the_threshold',
            'last_guest', 'the_register')
VISUAL = tuple(n + '.nwgraph' for n in CHAPTERS) + ('letterpress.json',)
SCORE = 'nw26.song.json'
BLOCKS = tuple(f'sopho-b-control-{i:02}.json' for i in range(10))
SCORE_SHA = 'a2d0db4cbc306138b789a4e97fda983aee40ded82552bd124a97fab0d39b4c4a'
END, RATE = 10939392, 48000
REFERENCE_FPS, REFERENCE_WIDTH = 8, 320
# Presentation clock, inclusive first frame, count. Never fit a short clip
# to a cue label: cover the performance on both sides of the actual beat.
REFERENCE_CLIPS = (
    ('astrolabe', 216000, 16),
    ('the_gilt_leaf', 1012800, 16),
    ('still_life', 4698000, 114),
    ('the_violet_arcade', 6648000, 63),
    ('after_the_threshold', 7656000, 70),
)


def reference_ticks(begin, count):
    step = RATE // REFERENCE_FPS
    return tuple(range(begin, begin + count * step, step))

# Presentation cue ticks; action ticks legitimately differ after transport turns.
CUES = {'first_signal':7248,'transit':399360,'impact':1046400,'first_contact':2598720,
        'signal_reply':3504480,'held_pulse':4667520,'recovery':5705280,
        'independent_exit':6739680,'counterlight':7776000,'quiet_room':8811840,
        'credits':10362720,'last_echo':10770720}
SHA = lambda b: hashlib.sha256(b).hexdigest()


def require(value, message):
    if not value:
        raise ValueError(message)


def prepare(destination):
    import audio_trajectory
    destination = Path(destination).resolve()
    # Prefer the source closure beside the graph in an extracted release.
    # A Git checkout need not contain duplicate editable controls.
    source = HERE if (HERE / SCORE).exists() or (HERE / SCORE).is_symlink() else SDK / 'productions/nw26'
    files = [(HERE, n) for n in (GRAPH, *VISUAL)] + [(source, n) for n in (SCORE,*BLOCKS)]
    for folder, name in files:
        path = folder / name
        require(path.is_file() and not path.is_symlink(), f'missing or linked source: {name}')
        target = destination / name
        require(not target.is_symlink(), f'linked destination: {name}')
        if target.exists() and not target.samefile(path):
            require(target.is_file() and target.read_bytes() == path.read_bytes(),
                    f'will not overwrite different source: {name}')
    manifest = json.loads((source / SCORE).read_bytes())
    require(tuple(manifest['blocks']) == BLOCKS, 'unexpected NW-26 peer names')
    def block(n, limit):
        require(n in BLOCKS and (source/n).stat().st_size <= limit, 'invalid NW-26 block')
        return json.loads((source/n).read_bytes())
    require(SHA(audio_trajectory.compile_authored(manifest, block)) == SCORE_SHA, 'NW-26 digest mismatch')
    destination.mkdir(parents=True, exist_ok=True)
    for folder, name in files:
        if not (destination/name).exists():
            shutil.copyfile(folder/name, destination/name)
    return destination / GRAPH


def load(path):
    import nw03_compiler as compiler
    import nw20_composition as composition
    return composition.read(compiler.load_graph(path))


def picture(clip):
    import nw03_compiler as compiler
    graph, errors = compiler.parse_graph_text(clip.graph, source_name=clip.target)
    require(graph is not None and not errors, 'invalid editable picture')
    root, = compiler._reachable_shader_roots(graph)
    return graph, root


def inspect(path):
    import nw13_film
    import nw13_scene

    film = load(path)
    require((film.rate, film.score_end, film.end, film.credit, len(film.titles))
            == (RATE, END, END, None, 3), 'score, end titles or coda changed')
    require(SHA(film.score) == SCORE_SHA and len(film.score) == 3839628, 'changed selected native score')
    require(tuple(c.target for c in film.clips) == VISUAL[:-1], 'chapter links or ordering changed')
    scenes, timings, evidence, landmarks = {}, {}, [], {}
    for clip in film.clips:
        graph, root = picture(clip)
        data, dispatch, _ = nw13_film.admit_film(graph, root)
        _, _, _, scene, settings, emitter = data
        require(dispatch.extent == (1920,1080) and emitter is None, 'wrong raster or stateful emitter')
        require(clip.local_start == clip.start and len(scene.shots) >= 1, 'incorrect shared time domain')
        scenes[clip.target], timings[clip.target] = scene, nw13_film.film_timing(scene, settings)[0]
        events = {q['id']:timings[clip.target].cue_onsets(q['id']) for q in scene.cues}
        for label, onsets in events.items():
            require(len(onsets)==1 and clip.start<=onsets[0]<clip.end and label not in landmarks,
                    f'{label} must fire once, in its visible scene')
            landmarks[label] = onsets[0]
        evidence.append({'source':clip.target,'label':clip.label,'start':clip.start,'end':clip.end,
                         'objects':len(scene.objects),'shots':len(scene.shots)})
    require(landmarks == CUES, 'score landmarks drifted')
    def target(t):
        return next(c.target for c in film.clips if c.start <= t < c.end)
    def world(name,t):
        child=target(t)
        return nw13_scene.object_world_position(scenes[child],name,timings[child].at(t)['action_tick'])
    def transform(scene_name, t):
        scene=scenes[scene_name]
        action=timings[scene_name].at(round(t*RATE))['action_tick']
        return tuple(nw13_scene.world_matrix(scene,n,action) for n in scene.objects)
    still='still_life.nwgraph'
    require(transform(still,101.25)==transform(still,103.5) and
            transform(still,99.5)==transform(still,105.5)==transform(still,110.5),'transport mismatch')
    camera=lambda t:nw13_scene.camera_state(scenes[still],round(t*RATE))
    require(all((camera(t).position,camera(t).target)==(camera(99.5).position,camera(99.5).target)
                for t in (101.25,103.5,105.5,110.5)), 'held-beat camera drift')
    xs=[world('light_comma_3',round(t*RATE))[0] for t in (97.24,98.24,99.24,100.24,101)]
    speeds=[(b-a)/d for a,b,d in zip(xs,xs[1:],(1.,1.,1.,.76))]
    require(all(a>b>0 for a,b in zip(speeds,speeds[1:])), 'lead pulse must decelerate')
    exit_tick=CUES['independent_exit']
    arch=world('violet_arch_back_0',exit_tick)[0]
    def crest(t):
        return world('comet_comet_crest',t)[0]
    lo, hi=exit_tick-RATE//60,exit_tick+RATE//60
    require(all(crest(t)<arch for t in range(125*RATE,lo,RATE//60)) and
            crest(lo)<arch<=crest(hi),'crest missed the exit beat')
    while hi-lo>1:
        mid=(lo+hi)//2
        if crest(mid)<arch:lo=mid
        else:hi=mid
    require(all(crest(t)>=arch for t in range(hi,144*RATE,RATE//60)) and
            world('b_pelvis',141*RATE)[0]<2 and world('comet_pelvis',146*RATE)[0]>5,'independent exit lost')
    require(world('b_pelvis',161*RATE)[1]>.8 and world('b_pelvis',166*RATE)[1]<.3 and
            world('comet_pelvis',166*RATE)[1]>.8,'reversal lost')
    def local_scale(n,t):
        child=target(t*RATE)
        return scenes[child].objects[n].tracks['transform.scale'].value_at(timings[child].at(t*RATE)['action_tick'])[0]
    require(local_scale('comet_prism',141)<.01 and local_scale('comet_docked_lens',141)==1 and
            local_scale('comet_prism',158)==1 and local_scale('comet_docked_lens',158)<.01,'prism must be drawn after exit')
    require(scenes[target(exit_tick)].objects['comet_comet_crest'].parent=='comet_head','identity lost')
    require(scenes[target(22*RATE)].objects['door_hinge'].tracks['transform.rotation'].value_at(22*RATE)[1]>55,
            'door failed to swing')
    return dict(graph=GRAPH, extent=[1920,1080],clock=film.rate,score_end=film.score_end,
                picture_end=film.end,cues=landmarks,exit_crossing_tick=hi,exit_arch_x=arch,
                exit_cue_error_samples=hi-exit_tick,chapters=evidence,shots=sum(e['shots'] for e in evidence),
                score_sha256=SHA(film.score),pulse_speeds_m_per_second=[round(x,4) for x in speeds],
                freeze_ticks=[4848000,4992000],reverse_ticks=[4992000,5184000],original_titles=len(film.titles))




def carried_poses(path):
    """Sample every same-action join on both authored sides, not just the edited child."""
    import math
    import nw13_film as film
    import nw13_scene as scene_api

    children = []
    for clip in load(path).clips:
        doc, root = picture(clip)
        (_, _, _, scene, settings, _), _, _ = film.admit_film(doc,root)
        children.append((clip,scene,film.film_timing(scene,settings)[0]))
    rows = []
    for (a,sa,ta),(b,sb,tb) in zip(children,children[1:]):
        tick = b.start
        out = ta.at(a.local_start+tick-a.start)['action_tick']
        incoming = tb.at(b.local_start)['action_tick']
        require(out==incoming,'a neighboring chapter reset the authored action clock')
        ids = sorted(k for k in sa.objects if k.startswith(('b_','comet_')) and
                     k in sb.objects and sa.objects[k].geometry==sb.objects[k].geometry)
        require(bool(ids),'missing the carried cast at a same-action cut')
        displacements,linear = [], []
        for k in ids:
            x,y = scene_api.world_matrix(sa,k,out),scene_api.world_matrix(sb,k,incoming)
            displacements.append(math.dist([r[3] for r in x[:3]],[r[3] for r in y[:3]]))
            linear.append(max(abs(x[i][j]-y[i][j]) for i in range(3) for j in range(3)))
        # The authored teleport deliberately restages local facial detail,
        # including orientation; it is a position-only comparison here.
        # All other handoffs carry the same complete authored transforms.
        same_pose = (max(displacements)<=.003 if tick==399360 else
                     max(displacements)<=1e-8 and max(linear)<=1e-8)
        require(same_pose,f'carried pose jumps at the {tick} presentation cut')
        rows.append(dict(from_child=a.target,to_child=b.target,presentation_tick=tick,
                         shared_action_tick=out,shared_transforms=len(ids),
                         max_position_delta=max(displacements),max_linear_delta=max(linear)))
    return rows

def corridor_grounding(path,child="after_the_threshold"):
    """Certify the visible outsole support against the original solid runner."""
    from itertools import product
    import math
    import nw13_film as film
    import nw13_geometry as geometry
    import nw13_scene as scene_api
    from nw13_render import invert_matrix

    require(child in ('the_violet_arcade','after_the_threshold','last_guest','the_register'),
            'expected a child of the corridor itinerary')
    clip = next(c for c in load(path).clips if c.target == child+'.nwgraph')
    doc, root = picture(clip)
    (_, recipes, _, scene, settings, _), _, _ = film.admit_film(doc,root)
    timeline = film.film_timing(scene,settings)[0]
    outsole = recipes[scene.objects['comet_l_outsole'].geometry]
    base, bevel = outsole['children']
    require(outsole['operator']=='nw.geom.intersection' and base['operator']=='nw.geom.box'
            and bevel['operator']=='nw.geom.rotate' and bevel['parameters']['axis']=='z'
            and bevel['children'][0]['operator']=='nw.geom.box', 'outsole witness needs clipped-box geometry')
    ax,ay,az = base['parameters']['half_extents']
    bx,by,bz = bevel['children'][0]['parameters']['half_extents']
    angle = math.radians(bevel['parameters']['degrees'])
    u,v = math.cos(angle),math.sin(angle)
    # Intersect the actual editable box half-planes and extrude their common Z
    # interval. An affine transform reaches its minimum Y at one of these
    # true vertices, not a corner of a larger conservative shoe AABB.
    face = [(-ax,-ay),(ax,-ay),(ax,ay),(-ax,ay)]
    for nx,ny,limit in ((u,v,bx),(-u,-v,bx),(-v,u,by),(v,-u,by)):
        out = []
        for a,b in zip(face,face[1:]+face[:1]):
            l,r = (nx*x+ny*y-limit for x,y in (a,b))
            if l <= 0: out.append(a)
            if l*r < 0: out.append(tuple(x+(y-x)*l/(l-r) for x,y in zip(a,b)))
        face = out
    vertices = [(x,y,z) for (x,y),z in product(face,(-min(az,bz),min(az,bz)))]
    require(len(vertices)>=8 and all(abs(geometry.evaluate_node(outsole,p))<1e-10 for p in vertices),
            'outsole witness is not on the reconstructed solid')

    runner = scene.objects['woven_runner']
    plane = runner.local_matrix(0)
    inverse = invert_matrix(plane)
    carpet = recipes[runner.geometry]
    box = geometry.bounds_node(carpet)
    require(carpet['operator']=='nw.geom.box' and all(plane[i][j]==0 for i in range(3)
            for j in range(3) if i!=j), 'runner must be a static horizontal solid')
    top = scene_api.transform_point(plane,box.maximum)[1]
    require(abs(top-.035)<1e-10, 'the original runner must not be reprofiled to hide footing')
    feet = {k:[scene.objects[f'{k}_{side}_outsole'] for side in ('l','r')]
            for k in ('comet','b') if f'{k}_l_outsole' in scene.objects}
    require(all(recipes[o.geometry]==outsole for shoes in feet.values() for o in shoes), 'expected the actual four outsoles')
    samples = {}
    supports = {k:float('inf') for k in feet}
    stride = RATE//8
    first = clip.end-stride if child=='the_violet_arcade' else clip.start
    # The portal approach only changed in the final stance blend; check that
    # actual shared handoff, rather than treating earlier poses as the corridor.
    ticks = sorted({*range(first,clip.end,stride), clip.end-1, clip.end})
    for tick in ticks:
        action = timeline.at(clip.local_start+tick-clip.start)['action_tick']
        for who,shoes in feet.items():
            spans = []
            for shoe in shoes:
                transform = scene_api.world_matrix(scene,shoe.id,action)
                points = [scene_api.transform_point(transform,p) for p in vertices]
                signed = min(geometry.evaluate_node(carpet,scene_api.transform_point(inverse,p))*runner.scale[1]
                             for p in points)
                lower,upper = min(p[1] for p in points)-top,max(p[1] for p in points)-top
                require(min(signed,lower)>0, f'{shoe.id} enters the actual corridor runner at {tick}')
                supports[who] = min(supports[who], lower)
                spans.append([signed,lower,upper])
            if tick in (clip.start,clip.end-1,clip.end,7584000,7680000,7728000,
                        7770000,7776000,7848000,7968000,8064000,9264000):
                samples.setdefault(str(tick),{})[who] = spans
    if child=='after_the_threshold':
        for tick in (7584000,7680000,7728000,7770000):
            pair = samples[str(tick)]['comet']
            require(max(row[1] for row in pair)<.020, 'both standing outsoles need near support')
    return {'child':child,'runner_top':top,'minimum_clearance':supports,
            'supports_at_score_ticks':samples,'probes_per_second':8,'actual_outsole_vertices':len(vertices)}


def capture(path, output, width, ticks):
    from PIL import Image
    import nw20_composition as comp
    require(width>0 and width%16==0,'16:9 integer witness raster required')
    h=width*9//16
    import nw13_film
    film=load(path)
    oracles={}
    output.mkdir(parents=True,exist_ok=True)
    for tick in ticks:
        require(0<=tick<END,'invalid witness tick')
        clip=next(c for c in film.clips if c.start<=tick<c.end)
        if clip.target not in oracles:
            graph,node=picture(clip)
            production=json.loads(node.params['production'][0])
            production['rendering'].update(width=width,height=h)
            node.params['production']=[json.dumps(production,sort_keys=True,separators=(',',':'))]
            graph.settings.update(nw05_output_width=str(width),nw05_output_height=str(h))
            oracles[clip.target]=nw13_film.FrameOracle(graph,node)
        rgb=oracles[clip.target].render(clip.local_start+tick-clip.start)
        im=Image.frombytes('RGB',(width,h),bytes(max(0,min(255,round(v*255))) for i,v in enumerate(rgb) if i%4!=3))
        # Stock title placement/mask. Software evidence composites white ink over the RGB witness.
        for title in film.titles:
            if title.start<=tick<title.end:
                (x,y,w,hh),mask=comp.title_output_pixels(title,(width,h));u=(tick-title.start)/(title.end-title.start)
                gain=min(1.,u/title.fade_in,(1-u)/(1-title.fade_out))
                alpha=Image.frombytes('L',(w,hh),bytes(mask)).point(lambda v:round(v*gain))
                im.paste((255,255,255),(x,y,x+w,y+hh),alpha)
        im.save(output/f'frame-{width}-{tick}.png')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);cmd=parser.add_subparsers(dest='command',required=True)
    cmd.add_parser('prepare').add_argument('destination',type=Path)
    cmd.add_parser('check').add_argument('graph',type=Path)
    p=cmd.add_parser('capture');p.add_argument('graph',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--width',type=int,default=240);p.add_argument('ticks',type=int,nargs='+')
    a=parser.parse_args()
    if a.command=='prepare':print(prepare(a.destination))
    elif a.command=='check':print(json.dumps(inspect(a.graph),indent=2))
    else:capture(a.graph,a.output,a.width,a.ticks)
