"""Generate and validate the silent Arrow layer of Theta final on beats [517,518)."""
import argparse
from hashlib import sha256
import json
from math import dist
from pathlib import Path
import sys

LATE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LATE))
import gen12_emitter as em
import gen12_lights as lamps
import nw13_film
import nw20_composition
import nw20_whole_film

BEAT = 517
CUTS = (0, 3943, 20869)
EXTENT = (1920, 1080)
PIXEL = (350, 460)
# A composition with the same clip layout can have this digest even with
# other geometry; also verify the peer bytes AND source-clock poses below.
STRUCTURE = 'cec88294c0c7f360d5a935cd4ce0512379bf49caca974e5cbb80121519fd8913'
PEERS = ('88981b49de36ea361cfaf4822d719e8f3a8f71feff266db6fd882161f937607d',
         '2ff27d1f0e8c982cde50d6d24f1de5aaca638b4f027d30ea4a78dc8cdf0464d3')


def check(ok, message):
    if not ok:
        raise ValueError(message)


def light_sample(oracle, tick):
    x, y = PIXEL
    def ray(mute=None):
        gains = {key: 0 for key in oracle.scene.lights if mute and f'_{mute}_' in key}
        rgba, depths = oracle.renderer.render_region(tick, (x, y, x + 1, y + 1), light_gain=gains)
        return rgba[:3], depths[0]
    rgb, depth = ray()
    warm, depth_w = ray(1797)
    cool, depth_c = ray(1795)
    check(depth == depth_w == depth_c and 1.1476 < depth < 1.1478,
          'sample no longer lands on the expected Arrow surface')
    check(warm[0] > .24 and cool[2] > .066 and
          all(abs(a + b - c) < 1e-10 for a, b, c in zip(warm, cool, rgb, strict=True)),
          'source light groups do not contribute separately at the sample')
    return dict(rgb=rgb, depth=depth, warm=warm, cool=cool)


def run(project, out):
    with project.open('rb') as f:
        raw = f.read(1276505)
    inputs = em.load(raw)  # checks the published hash and original emitter operands
    a, b = map(em.sample, (BEAT, BEAT + 1))
    check((a, b, b - a) == (10789566, 10810435, CUTS[-1]), 'wrong absolute source interval')
    keep = em.STUDY_BEATS
    check(BEAT not in keep and BEAT not in lamps.STUDIES, 'this cut already has an owner')
    try:
        # Same admitted source owner and full-beat camera hull proof as the
        # previous cuts. These entries are local to this standalone invocation.
        em.STUDY_BEATS = (*keep, BEAT)
        lamps.STUDIES[BEAT] = (CUTS, .032, (lamps.LOW_STROBE, lamps.HIGH_STROBE), STRUCTURE)
        lamps.produce(raw, out, BEAT)  # enumerates source palette at every tick
        lamps.check(out, BEAT)  # includes the stock nodewerkc validate entry point
    finally:
        em.STUDY_BEATS = keep
        lamps.STUDIES.pop(BEAT, None)

    samples, boundaries = [], []
    for i, (begin, end) in enumerate(zip(CUTS, CUTS[1:])):
        path = out / f'gen12-light-{i}.nwgraph'
        check(sha256(path.read_bytes()).hexdigest() == PEERS[i], 'editable peer identity changed')
        doc = lamps.compiler.load_graph(path)
        root, = lamps.compiler._reachable_shader_roots(doc)
        scene = json.loads(root.params['scene'][0])
        oracle = nw13_film.FrameOracle(doc, root)
        check(len(oracle.scene.objects) == 178 and tuple(oracle.scene.lights) == tuple(
            f'point_{owner}_{j}' for owner in (1795, 1797) for j in (1, 2, 3)),
            'incomplete source geometry or light roster')
        for t in (begin, (begin + end - 1) // 2, end - 1):
            pos = rot = wrong = 0.
            for k, (obj, (p, r), (old, _)) in enumerate(zip(
                    scene['objects'], em.poses(inputs, a + t),
                    em.poses(inputs, em.sample(BEAT - 1) + t), strict=True)):
                check(obj['id'] == f'arrow_{k:03}', 'wrong source object order')
                xyz, angles = (em.value(track, t - begin) for track in obj['tracks'])
                pos = max(pos, dist(xyz, p))
                rot = max(rot, abs((angles[1] - r[1] + 180) % 360 - 180))
                wrong = max(wrong, dist(xyz, old))
            check(pos < .00026 and rot < .012 and wrong > .39, 'wrong event or copied prior beat')
            samples.append(dict(t=t, max_position=pos, max_yaw_degrees=rot, wrong_beat=wrong))
        boundaries.append(light_sample(oracle, end - begin - 1 if i == 0 else 0))
    before, after = boundaries
    check(.016 < after['rgb'][0] - before['rgb'][0] < .017 and
          abs(before['depth'] - after['depth']) < .000001, 'missing source pulse boundary')
    doc = lamps.compiler.load_graph(out / 'lights.nwgraph')
    film = nw20_composition.read(doc)
    check(film.end == film.score_end == b - a and len(film.clips) == 2 and not film.titles and not film.glare,
          'standalone study contains an unexpected overlay, score or length')
    parts = nw20_whole_film.lower_program(doc, film, nw20_whole_film.overlay_atlas(film, EXTENT), EXTENT)
    check(len(parts[5]) == 7, 'unexpected FHD lowering')
    return dict(source_samples=[a, b], relative_cuts=CUTS, source_clock_controls=samples,
                boundary_pixel=PIXEL, adjacent_cpu_samples=boundaries, fhd_shader_roles=len(parts[5]),
                file_sha256={p.name: sha256(p.read_bytes()).hexdigest() for p in sorted(out.iterdir())})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pinned_final_k', type=Path)
    parser.add_argument('new_output_directory', type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.pinned_final_k, args.new_output_directory), indent=2, allow_nan=False))
