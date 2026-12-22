"""One standalone Theta Gen12 Arrow composition built from 15 reviewed leaves."""
from argparse import ArgumentParser
from copy import deepcopy
from hashlib import sha256
import json
from math import dist
from pathlib import Path
import subprocess
import sys

LATE = Path(__file__).resolve().parents[1]
REPO = LATE.parents[5]
sys.path.insert(0, str(LATE))
import gen12_emitter as em
import gen12_lights as light
import nw20_composition as compose
import nw20_whole_film as whole

ORIGIN = 10685218
END = 10810435
TITLE = 'gen12-arrow-512-518.nwgraph'
CLOCK = 'arrow-clock.song.json'
# Three beats really do include a single-sample low tail; do not make a
# uniform beat-length or clamp light interpolation at neighboring beats.
DURATIONS = ((3943,16926), (3943,16926,1), (3943,16926,1),
             (3943,16926), (3943,16926,1), (3943,16926))
PEERS = (
    "f33e29dfdcf9209124494707163007fe069e93da71ffc11051e0ded267096716",
    "7d77f9cd1fc2d71a22edcc2fa1e7a3ea2e7c090f67361af4b4e57896712c1d0f",
    "4d0909843acaf53c44286c73864718f68c156790fa76d11ca326f547604885dd",
    "f2298a6cc25361d829b7a854264c47ff9efa8d57981b058d08d62128423bf034",
    "56a391f0cdca57d221c211c89f8583f030c182010b634956d28445287bffc708",
    "7f6710ff955685e88aa3614a9677846042fedeae4765e00d80ea5b423d9b9463",
    "116b58fc6eb647b371bb51af4ad984a7c01f7c69c12278ce55400160ccfb922c",
    "534a43ac328bb3728b3ef8ff285dd3b731521c3c73afb482202d063a26c734a0",
    "e1ae47d0ff0efcaedb0b6addd52ad9ab564ecc486778a6cbf99b637142b876ba",
    "496c209d8eaad3d0c7aae29eb2f2f99edd2a322e6359cd2b216d3581bf560abc",
    "8ec2f0b2e5943d7c29f006415e6a2e84391c0fec58e631f2f5e7cd561119a26d",
    "bcec2a9ab6576e91da6fa695a35cb9f65e0bbeb819a25982f27bcc25633763b7",
    "14fd8e85c71906c14719285dde94974ba7a414d75f6b0c7b9bec918d1f51e2b6",
    "88981b49de36ea361cfaf4822d719e8f3a8f71feff266db6fd882161f937607d",
    "2ff27d1f0e8c982cde50d6d24f1de5aaca638b4f027d30ea4a78dc8cdf0464d3",
)


def need(ok, explanation):
    if not ok:
        raise ValueError(explanation)


def phases():
    for beat, durations in enumerate(DURATIONS, start=512):
        cursor = light.sample(beat)
        for i, duration in enumerate(durations):
            yield beat, i, cursor, cursor + duration
            cursor += duration
        need(cursor == light.sample(beat + 1), f'wrong source seam after beat {beat}')


def write_project(prefix, beat515, beat516, out):
    base = light.compiler.load_graph(LATE / 'gen12-arrow-512-515.nwgraph')
    attached = []
    cursor = 'arrow_514_2'
    folders = {515: beat515, 516: beat516, 517: LATE / 'arrow517' / 'study'}
    for (beat, i, start, end), digest in zip(phases(), PEERS, strict=True):
        name = f'arrow-{beat}-{i}.nwgraph'
        source = prefix / name if beat <= 514 else folders[beat] / f'gen12-light-{i}.nwgraph'
        with source.open('rb') as stream:
            payload = stream.read(641000)
        need(sha256(payload).hexdigest() == digest, f'not the exact reviewed child {name}')
        attached.append((name, payload))
        if beat > 514:
            node = deepcopy(base.nodes[cursor])
            node.node_id = f'arrow_{beat}_{i}'
            node.params.update(production=[name], duration=[str(end-start)], label=[f'Arrow {beat} phase {i}'])
            node.inputs['previous'] = (cursor, 'out')
            base.nodes[node.node_id] = node
            cursor = node.node_id
    base.nodes['sequence'].inputs['clips'] = (cursor, 'out')
    song = json.loads((LATE / 'terminal' / 'terminal-clock.song.json').read_bytes())
    need(all(i['gain'] == 0 for i in song['instruments']) and
         all(n['velocity'] == 0 for t in song['tracks'] for n in t['notes']), 'clock would produce sound')
    song['duration_ticks'] = END - ORIGIN
    base.nodes['score'].params['sha256'] = [sha256(light.nw13_audio.compile_to_nwas(song)).hexdigest()]
    out.mkdir()
    for name, payload in attached:
        (out / name).write_bytes(payload)
    (out / CLOCK).write_bytes(json.dumps(song).encode())
    target = out / TITLE
    target.write_text(light.compiler.emit_semantic_graph_text(base), encoding='utf-8')
    return target


def check_project(target, raw, inputs):
    result = json.loads(subprocess.check_output(
        [sys.executable, '-B', str(REPO / 'tools' / 'nodewerkc.py'), 'validate', str(target)], text=True))
    need(result['valid'] and not result['diagnostics'] and result['composition'] ==
         dict(clips=15, titles=0, presentation_end=END-ORIGIN, score_end=END-ORIGIN),
         'ordinary CLI refused the complete standalone composition')
    doc = light.compiler.load_graph(target)
    film = compose.read(doc)
    need(film.rate == 48000 and film.end == film.score_end == END-ORIGIN and not film.titles and not film.glare,
         'wrong detached film horizon or extra layers')
    lamps, strobo, pulse = light.light_inputs(raw)
    samples = []
    tails = []
    for clip, (beat, i, start, end), digest in zip(film.clips, phases(), PEERS, strict=True):
        need((clip.node, ORIGIN+clip.start, ORIGIN+clip.end, clip.local_start) ==
             (f'arrow_{beat}_{i}', start, end, 0), 'clip shifted or reordered')
        need(sha256(clip.graph.encode()).hexdigest() == digest, 'linked graph changed')
        d, diagnostics = light.compiler.parse_graph_text(clip.graph)
        need(d is not None and not diagnostics, 'linked peer became invalid')
        obj, = light.compiler._reachable_shader_roots(d)
        scene = json.loads(obj.params['scene'][0])
        roster = [f'point_{owner}_{j}' for owner in (1795,1797) for j in (1,2,3)]
        need([r['id'] for r in scene['lights']] == roster and len(scene['objects']) == 178,
             'wrong source light arrays or Arrow roster')
        palette = tuple(round(v*255) for k in (1,4) for v in scene['lights'][k]['color'])
        for t in range(start, end):
            expected = tuple(v for r in (lamps[0], lamps[6])
                             for v in light.color(r, strobo, pulse, t-ORIGIN))
            need(palette == expected, f'lighting mismatch on absolute source sample {t}')
        if end-start == 1:
            wrong = tuple(v for r in (lamps[0], lamps[6])
                          for v in light.color(r, strobo, pulse, start-ORIGIN-1))
            need(wrong != palette and palette == light.LOW_STROBE, 'missed drop-tail negative control')
            tails.append(start)
        pos = rot = 0.0
        for t in {start, end-1}:
            for n, (arrow,(p,r)) in enumerate(zip(scene['objects'],em.poses(inputs,t),strict=True)):
                need(arrow['id'] == f'arrow_{n:03}', 'changed source Arrow identity')
                xyz, angles = (em.value(track,t-start) for track in arrow['tracks'])
                pos = max(pos,dist(xyz,p))
                rot = max(rot,abs((angles[1]-r[1]+180)%360-180))
        need(pos < .00029 and rot < .13, 'the clip endpoint no longer matches absolute source motion')
        samples.append(dict(beat=beat, clip=clip.node, start=start, end=end, palette=palette,
                            max_endpoint_position_error=pos, max_endpoint_yaw_error=rot))
    roles = {}
    for w,h in ((1920,1080),(2560,1440),(3840,2160)):
        extent = (w,h)
        parts = whole.lower_program(doc,film,whole.overlay_atlas(film,extent),extent)
        roles[f'{w}x{h}'] = len(parts[5])
        need(len(parts[5]) == 46, 'wrong number of generated source roles')
    return dict(stock_validate=result, source_interval=[ORIGIN,END], clip_receipts=samples,
                dropped_tail_wrong_absolute_samples=tails, lowered_shader_roles=roles,
                file_sha256={p.name:sha256(p.read_bytes()).hexdigest() for p in sorted(target.parent.iterdir())})


def run(project, prefix, beat515, beat516, out):
    with project.open('rb') as stream:
        raw = stream.read(1276505)
    inputs = em.load(raw)
    need(light.sample(512) == ORIGIN and light.sample(518) == END, 'source interval authority changed')
    return check_project(write_project(prefix, beat515, beat516, out), raw, inputs)


if __name__ == '__main__':
    cli = ArgumentParser(description=__doc__)
    for name in ('pinned_final_k','beats_512_to_515_peers','beat_515_peers','beat_516_peers','new_output_directory'):
        cli.add_argument(name, type=Path)
    print(json.dumps(run(*vars(cli.parse_args()).values()),indent=2,allow_nan=False))
