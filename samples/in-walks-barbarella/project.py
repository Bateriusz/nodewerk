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
VISUAL = ('noctilux.nwgraph', 'letterpress.json')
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
    import nw13_film as film_api
    import nw20_composition as composition
    film = composition.read(compiler.load_graph(path))
    clip, = film.clips
    graph, errors = compiler.parse_graph_text(clip.graph, source_name=clip.target)
    require(graph is not None and not errors, 'invalid typed picture graph')
    node, = compiler._reachable_shader_roots(graph)
    return film, graph, node, film_api


def inspect(path):
    import nw13_scene as scene_api
    film, graph, node, film_api = load(path)
    (data, dispatch, _) = film_api.admit_film(graph, node)
    _, _, _, scene, settings, emitter = data
    require((film.rate, film.score_end, film.end, film.credit, len(film.titles)) == (RATE, END, END, None, 3), 'bad score, end card or coda')
    require(SHA(film.score) == SCORE_SHA and len(film.score)==3839628, 'changed selected native score')
    require(dispatch.extent == (1920,1080) and emitter is None, 'wrong raster or stateful emitter')
    timing, _ = film_api.film_timing(scene, settings)
    for label, t in CUES.items():
        require(timing.cue_onsets(label)==(t,), f'{label} is not a single sample-accurate event')
    def state(t):
        a=timing.at(round(t*RATE))['action_tick']
        return tuple(scene_api.world_matrix(scene,n,a) for n in scene.objects)
    # Full-scene state, not just hero position. Fixed lens makes the full picture freeze.
    require(state(101.25)==state(103.5) and state(99.5)==state(105.5)==state(110.5), 'action diverged at matched phase')
    camera=lambda t:scene_api.camera_state(scene,round(t*RATE))
    require(all((camera(t).position,camera(t).target)==(camera(99.5).position,camera(99.5).target)
                for t in (101.25,103.5,105.5,110.5)), 'held-beat camera drift')
    pos=lambda tag,t:scene_api.object_world_position(scene,tag,timing.at(round(t*RATE))['action_tick'])
    xs=[pos('light_comma_3',t)[0] for t in (97.24,98.24,99.24,100.24,101)]
    speeds=[(b-a)/d for a,b,d in zip(xs,xs[1:],(1.,1.,1.,.76))]
    require(all(a>b>0 for a,b in zip(speeds,speeds[1:])), 'lead pulse must decelerate')
    def at_tick(tag, presentation_tick):
        action_tick = timing.at(presentation_tick)['action_tick']
        return scene_api.object_world_position(scene, tag, action_tick)
    exit_tick = CUES['independent_exit']
    arch_x = at_tick('violet_arch_back_0', exit_tick)[0]
    # At 60 Hz one presentation frame is 800 stereo samples; test the actual
    # crest's world-space crossing, not merely the one-shot cue declaration.
    lo, hi = exit_tick - RATE//60, exit_tick + RATE//60
    crest = lambda t: at_tick('comet_comet_crest', t)[0]
    require(all(crest(t) < arch_x for t in range(125*RATE, lo, RATE//60)) and
            crest(lo) < arch_x <= crest(hi), 'physical exit missed the score cue by more than one frame')
    while hi - lo > 1:
        mid = (lo + hi)//2
        if crest(mid) < arch_x:
            lo = mid
        else:
            hi = mid
    crossing = hi
    require(all(crest(t) >= arch_x for t in range(crossing, 144*RATE, RATE//60)) and
            pos('comet_pelvis',135)[0]<arch_x<pos('comet_pelvis',142)[0] and
            pos('b_pelvis',141)[0]<2 and pos('comet_pelvis',146)[0]>5, 'independent exit lost')
    require(pos('b_pelvis',161)[1]>.8 and pos('b_pelvis',166)[1]<.3 and pos('comet_pelvis',166)[1]>.8, 'reversal lost')
    local_scale = lambda name, t: scene.objects[name].tracks['transform.scale'].value_at(
        timing.at(round(t*RATE))['action_tick'])[0]
    require(local_scale('comet_prism', 141) < .01 and local_scale('comet_docked_lens', 141) == 1
            and local_scale('comet_prism', 158) == 1 and local_scale('comet_docked_lens', 158) < .01,
            'the survivor must draw the prism outside the room')
    require(scene.objects['comet_comet_crest'].parent=='comet_head', 'escaping character identity lost')
    require(scene.objects['door_hinge'].tracks['transform.rotation'].value_at(22*RATE)[1]>55, 'door failed to swing')
    return dict(graph=GRAPH, extent=list(dispatch.extent), clock=film.rate, score_end=film.score_end,
        picture_end=film.end, cues=CUES, exit_crossing_tick=crossing,
        exit_arch_x=arch_x, exit_cue_error_samples=crossing-exit_tick, scene_objects=len(scene.objects), shots=len(scene.shots),
        score_sha256=SHA(film.score), pulse_speeds_m_per_second=[round(x,4) for x in speeds],
        freeze_ticks=[4848000,4992000], reverse_ticks=[4992000,5184000], original_titles=len(film.titles))


def capture(path, output, width, ticks):
    from PIL import Image
    import nw20_composition as comp
    require(width>0 and width%16==0,'16:9 integer witness raster required')
    h=width*9//16
    film, graph, node, film_api=load(path)
    production=json.loads(node.params['production'][0]);production['rendering'].update(width=width,height=h)
    node.params['production']=[json.dumps(production,sort_keys=True,separators=(',',':'))]
    graph.settings.update(nw05_output_width=str(width),nw05_output_height=str(h))
    oracle=film_api.FrameOracle(graph,node)
    output.mkdir(parents=True,exist_ok=True)
    for tick in ticks:
        require(0<=tick<END,'invalid witness tick')
        rgb=oracle.render(tick)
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
