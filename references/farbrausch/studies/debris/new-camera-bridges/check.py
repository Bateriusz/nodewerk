"""Portable controls for the Event 156 scoped study, no shader compiler/device."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from derive import NAMES, construct, need, source

HERE = Path(__file__).resolve().parent
PATH = HERE / 'new-camera-bridges.nwgraph'
START, STOP = 4_935_680, 5_288_229
DURATION = STOP - START
MID, LAST = DURATION // 2, DURATION - 1


def primary(f, t, x, y):
    owners = []
    original = f.renderer.shade

    def watch(hit, *args, **kwargs):
        owners.append(hit.object_id)
        return original(hit, *args, **kwargs)

    with patch.object(f.renderer, 'shade', watch):
        rgb, depth, _ = f.sample(t, (x, y, x + 1, y + 1))
    need(len(owners) == int(math.isfinite(depth[0])), 'single opaque hit')
    return owners[0] if owners else None, depth[0], tuple(rgb[:3])


def witnesses(compiler, oracle):
    def build(change):
        d = compiler.load_graph(PATH)
        n = d.nodes['film']
        s, p = (json.loads(n.params[k][0]) for k in ('scene', 'production'))
        change(s, p)
        for k, v in (('scene', s), ('production', p)):
            n.params[k] = [json.dumps(v)]
        return oracle(d, n)

    f = build(lambda _s, _p: None)
    optics = f.scene.film_camera_optics
    need(optics.rectangle(1920,1080) == (0,60,1920,960), 'content aperture')
    need(optics.duration == DURATION and f.scene.duration_ticks == DURATION, 'shot duration')
    need(optics.pose(0)[2] == 1 and abs(optics.pose(MID)[2] - 1.125) < 1e-6
         and abs(optics.pose(LAST)[2] - 1.25) < 1e-6, 'unreset source lens')
    # Independent pitch at the shot midpoint, where source Shaker is active.
    q = MID / DURATION
    # Only X participates, so the two other fade weights are zero. Use
    # the historical permutation/gradient constants without the optics
    # evaluator, then calculate the 1-D blend and Euler row independently.
    from nw06_retained_geometry_wire import permutation, GRADIENTS
    order = permutation()
    x = 8.75 * q
    cell = math.floor(x)
    u = x - cell
    corners = [GRADIENTS[order[order[order[(cell+j)&255]]]&15][0]
               for j in (0, 1)]
    noise = corners[0] + (corners[1]-corners[0])*u**3*(10+u*(-15+6*u))
    pitch = math.tau * .09 + .008 * noise
    need(abs(optics.pose(MID)[1][2][1]+math.sin(pitch)) < 8e-6 and abs(noise)>.1, 'source pitch shaker')

    def exclude(prefix):
        def do(s, _p):
            s['objects'] = [o for o in s['objects'] if not o['id'].startswith(prefix)]
        return do

    def source_occurrence_control(s, _p):
        for o in s['objects']:
            if o['id'].startswith('deck'):
                z = int(o['id'][-1]) - 1
                o['transform'] = dict(position=[-42.28125/32,21.59375/32,
                                                  (-100+7.03125*z)/32],scale=[1.25]*3)

    def wrong_zoom(_s, p):
        for k in p['camera_optics']['keys']:k[-1] = 1.

    def raw_light(s, _p):
        s['lights'][0]['position'][0] -= .75

    deckless, wrong_deck, two, one, zoom, light = [
        build(v) for v in (exclude('deck'), source_occurrence_control, exclude(('central','second')),
                           exclude('second'), wrong_zoom, raw_light)]
    controls = ((0,1753,216,'deck_32532_1_2',5.945094,deckless,'road_13497_se',8.710400),
                (0,1801,216,'deck_32532_1_1',5.945511,wrong_deck,None,math.inf),
                (MID,1849,168,'deck_32532_1_2',5.943955,zoom,None,math.inf),
                (0,745,216,'second_19936',4.346126,one,'road_13497_ne',8.710399),
                (LAST,697,120,'second_19935',4.638761,one,'road_13497_ne',9.384310),
                (0,841,360,'central_19856',3.736859,two,'road_13497_ne',5.791635))
    def exact(g,t,x,y,name,depth):
        n,d,rgb = primary(g,t,x,y)
        need(n==name and (abs(d-depth)<2e-6 if math.isfinite(depth) else math.isinf(d)),
             str((t,x,y,n,d,name,depth)))
        return rgb
    for t,x,y,n,d,alt,an,ad in controls:
        need(exact(f,t,x,y,n,d) != exact(alt,t,x,y,an,ad),'change visible')
    w = (0,841,360,'central_19856',3.736859)
    need(max(abs(a-b) for a,b in zip(exact(f,*w),exact(light,*w))) > .002,
         'wrong untranslated caster changes surface, not depth')
    need(primary(f,0,553,984)==primary(deckless,0,553,984)==primary(two,0,553,984),
         'independent road control')
    need(primary(f,0,960,59)==(None,math.inf,(0.,0.,0.)), 'letterbox bar')


def main():
    a=argparse.ArgumentParser()
    a.add_argument('source',type=Path);a.add_argument('repo',type=Path)
    p=a.parse_args()
    canonical,control=(source((p.source/n).read_bytes(),n) for n in NAMES)
    need(canonical==control,'author source corroboration')
    need(construct(canonical,p.repo).encode()==PATH.read_bytes(),'exact generated graph')
    # Absolute original sample clock comes only from the verified Buzz file.
    to_tick=lambda b:-(-(b*8*1687*48000)//44100)
    need((to_tick(336),to_tick(360))==(START,STOP),'original source placement')
    def phase(t):return ((((START+t)*44100//48000)*65536//(1687*8))/65536-336)/24
    max_error=max(abs(phase(t)-t/DURATION) for t in range(DURATION))
    need(0 < max_error < 3.685e-6, 'bounded stock clock remapping, not bit-identical Buzz')
    proc=subprocess.run([sys.executable,str(p.repo/'tools/nodewerkc.py'),'validate',str(PATH)],check=True,capture_output=True)
    parsed=json.loads(proc.stdout)
    lowered=parsed['lowering']
    need(parsed['valid'] and not parsed['diagnostics'] and not lowered['diagnostics'] and
         [x['entry_point'] for x in lowered['specializations']]==['CSMain'], 'stock CLI admission and lowering')
    sys.path.insert(0,str(p.repo/'tools'))
    import nw03_compiler as compiler
    from nw13_film import FrameOracle
    witnesses(compiler,FrameOracle)
    print(json.dumps(dict(node_count=parsed['node_count'],semantic_digest=parsed['semantic_digest'],
                          graph_sha256=hashlib.sha256(PATH.read_bytes()).hexdigest(),
                          max_source_phase_delta=max_error,source_ticks=[START,STOP])))
    print('PASS: Event156 exact generation, production stock CLI, six reciprocal FHD first-hit controls, translated light, letterbox.')

if __name__=='__main__':main()
