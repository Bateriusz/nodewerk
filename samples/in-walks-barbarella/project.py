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
