"""Join pinned checksummed Gen12 Arrow peers in one detached silent [512,516)."""
from copy import deepcopy
from hashlib import sha256
import json
from math import dist
from pathlib import Path
from subprocess import check_output
import sys
import tempfile

SOURCE = 'abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48'
OLD_MASTER = 'fa39b2823d8f70e06f20e9c015e0b77f1de3bc0b0180c2b0d834fca497367a93'
OLD_GENERATOR = '34882f4d6652de916b4ab1000fadf7b43df98d0d1799ad976e8df0795076c1b9'
NEW_PEERS = ('e1ae47d0ff0efcaedb0b6addd52ad9ab564ecc486778a6cbf99b637142b876ba',
             '496c209d8eaad3d0c7aae29eb2f2f99edd2a322e6359cd2b216d3581bf560abc')
PHASES = ((512, 0, 3943), (512, 1, 16926), (513, 0, 3943), (513, 1, 16926), (513, 2, 1),
          (514, 0, 3943), (514, 1, 16926), (514, 2, 1), (515, 0, 3943), (515, 1, 16926))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read_exact(path, digest, cap):
    with path.open('rb') as f:
        raw = f.read(cap + 1)
    require(len(raw) <= cap and sha256(raw).hexdigest() == digest, f'wrong pinned input: {path.name}')
    return raw


def execute(repo, project, validated_515_peers, out):
    src = repo / 'references/farbrausch/studies/theta/visual/late'
    read_exact(src/'gen12-arrow-512-515.nwgraph', OLD_MASTER, 4000)
    read_exact(src/'gen12_arrow_sequence.py', OLD_GENERATOR, 4000)
    raw = read_exact(project, SOURCE, 1276504)
    new = [read_exact(validated_515_peers/f'gen12-light-{i}.nwgraph', s, cap)
           for i,(s,cap) in enumerate(zip(NEW_PEERS, (177793,623129), strict=True))]
    sys.path.insert(0,str(src.resolve()))
    import gen12_arrow_sequence as stock
    import gen12_emitter as em
    import gen12_lights as light
    import nw13_film
    import nw20_composition as compose
    import nw20_whole_film as whole

    origin, seam, finish = (light.sample(b) for b in (512,515,516))
    with tempfile.TemporaryDirectory() as scratch:
        previous = Path(scratch)/'prefix'
        stock.main(project,previous)
        out.mkdir()  # Do not overwrite or edit a study/master, even inadvertently.
        master = light.compiler.load_graph(previous/'gen12-arrow-512-515.nwgraph')
        for b,i,_ in PHASES[:-2]:
            name=f'arrow-{b}-{i}.nwgraph'
            (out/name).write_bytes((previous/name).read_bytes())
        score = json.loads((previous/'arrow-clock.song.json').read_bytes())
    require(all(i['gain']==0 for i in score['instruments']) and
            all(n['velocity']==0 for t in score['tracks'] for n in t['notes']), 'non-silent clock')
    score['duration_ticks'] = finish-origin
    (out/'arrow-clock.song.json').write_text(json.dumps(score),encoding='utf-8')
    master.nodes['score'].params['sha256'] = [sha256(light.nw13_audio.compile_to_nwas(score)).hexdigest()]

    cursor='arrow_514_2'
    for (b,i,duration), payload in zip(PHASES[-2:],new,strict=True):
        name=f'arrow-{b}-{i}.nwgraph'
        (out/name).write_bytes(payload)
        nxt=deepcopy(master.nodes[cursor]);nxt.node_id=f'arrow_{b}_{i}'
        nxt.params.update(duration=[str(duration)],production=[name],label=[f'Arrow {b} phase {i}'])
        nxt.inputs['previous']=(cursor,'out')
        master.nodes[nxt.node_id]=nxt;cursor=nxt.node_id
    master.nodes['sequence'].inputs['clips']=(cursor,'out')
    main=out/'gen12-arrow-512-516.nwgraph'
    main.write_text(light.compiler.emit_semantic_graph_text(master),encoding='utf-8')

    program = light.compiler.load_graph(main)
    film = compose.read(program)
    actual = [(c.node, c.end-c.start, c.local_start) for c in film.clips]
    require(actual == [(f'arrow_{b}_{i}',d,0) for b,i,d in PHASES], 'phase chain changed')
    require(film.rate==48000 and film.score_end==film.end==finish-origin and not film.titles and not film.glare,
            'incorrect silent composition rate/horizon')
    layout=[]
    for b in range(512,516):
        items = [c for c,(beat,*_) in zip(film.clips, PHASES, strict=True) if beat==b]
        require((origin+items[0].start, origin+items[-1].end)==(light.sample(b),light.sample(b+1)),
                f'wrong absolute beat {b} window')
        layout.append([b, [origin+c.start for c in items]+[origin+items[-1].end]])

    inputs=em.load(raw)
    rows,strobo,pulse=light.light_inputs(raw)
    samples=[]
    for absolute in [seam-2,seam-1,seam,seam+1]:
        relative=absolute-origin
        clip,=[c for c in film.clips if c.start<=relative<c.end]
        local=relative-clip.start+clip.local_start
        d,errors=light.compiler.parse_graph_text(clip.graph)
        require(d is not None and not errors,'invalid selected seam peer')
        root,=light.compiler._reachable_shader_roots(d)
        scene=json.loads(root.params['scene'][0]);objs=scene['objects']
        require(len(objs)==178,'incomplete seam roster')
        palettes=tuple(round(255*c) for n in ('point_1795_2','point_1797_2')
                       for i in scene['lights'] if i['id']==n for c in i['color'])
        expected=tuple(c for r in (rows[0],rows[6]) for c in light.color(r,strobo,pulse,relative))
        require(palettes==expected,'seam palette source mismatch')
        source=list(em.poses(inputs,absolute))
        epos=erot=0.0
        for i,(o,(p,r)) in enumerate(zip(objs,source,strict=True)):
            require(o['id']==f'arrow_{i:03d}','seam object identity changed')
            a,w=(em.value(t,local) for t in o['tracks'])
            epos=max(epos,dist(a,p))
            erot=max(erot,abs((w[1]-r[1]+180)%360-180))
        require(epos<.00028 and erot<.13,'seam pose source mismatch')
        oracle=nw13_film.FrameOracle(d,root)
        rgb,depth=oracle.renderer.render_region(local,(400,460,401,461))
        samples.append(dict(absolute=absolute,clip=clip.node,local=local,palette=palettes,
                            pose_error_chart=epos,pose_error_degrees=erot,rgb=list(rgb[:3]),depth=depth[0]))
    a,b,c,d=samples
    require([(r['clip'],r['local']) for r in samples] ==
            [('arrow_514_1',16925),('arrow_514_2',0),('arrow_515_0',0),('arrow_515_0',1)],
            'last one-sample clip or continuous 515 phase lost')
    require(a['palette']==light.HIGH_STROBE and b['palette']==c['palette']==d['palette']==light.LOW_STROBE,
            'wrong seam-clamping or duplicated light edge')
    require(.012<a['rgb'][0]-b['rgb'][0]<.023 and abs(b['rgb'][0]-c['rgb'][0])<.0001 and
            abs(b['depth']-c['depth'])<.0001, 'seam pixel did not distinguish omitted tail / preserve low phase')
    wrong=list(em.poses(inputs,origin));correct=list(em.poses(inputs,seam))
    phase_reset=max(dist(p[0],q[0]) for p,q in zip(wrong,correct,strict=True))
    require(phase_reset>.001,'seam control insufficient to distinguish rewind')

    validated=json.loads(check_output([sys.executable,'-B',str(repo/'tools/nodewerkc.py'), 'validate',str(main)],text=True))
    require(validated['valid'] and validated['composition']==dict(clips=10,titles=0,score_end=finish-origin,
               presentation_end=finish-origin),'stock CLI rejected detached composition')
    extent=(1920,1080)
    atlas=whole.overlay_atlas(film,extent)
    roles=whole.lower_program(program,film,atlas,extent)[5]
    return dict(beat_cuts_absolute=layout, absolute=[origin,finish], clip_count=len(film.clips),
                rate=film.rate, score_end=film.score_end, silent=True, fhd_roles=len(roles),
                seam_absolute=seam, seam_pixel_xy=[400,460], seam=samples, phase_reset_distance=phase_reset,
                semantic_digest=validated['semantic_digest'], files={p.name:sha256(p.read_bytes()).hexdigest()
                    for p in sorted(out.iterdir())})


if __name__=='__main__':
    print(json.dumps(execute(*(Path(p).resolve() for p in sys.argv[1:])),sort_keys=True,indent=2))
