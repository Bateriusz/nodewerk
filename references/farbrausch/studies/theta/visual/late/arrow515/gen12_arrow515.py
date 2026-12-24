"""One detached same-source Gen12 Arrow continuation [515,516), not master integration."""
from hashlib import sha256
import json
import math
from pathlib import Path
import sys

BEAT=515
SOURCE='abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48'
PARENT='0fec2a9c4dfdd2b6e08be9b0524c429b0e78d754'
DIGEST='cec88294c0c7f360d5a935cd4ce0512379bf49caca974e5cbb80121519fd8913'


def execute(repo,original,out):
    inputs=repo/'references/farbrausch/studies/theta/visual/late'
    for name,digest in {
        'gen12_emitter.py':'1f879f9a799ae92ae51366a2bd11723f9b1b7aad893032c3c2b1e27d2ad66210',
        'gen12_lights.py':'83121830d4db40e41b22f970f9f7dbc2f631a26e87137d49e6d2a36429bebafa',
        'gen12-cameras.json':'540920c89ce8a43d509eb5fbecd196ad4194b2e2261753703ce132e85ff027be',
        'arrow.assembly.json':'084f8fff3a36298d4525617d97d9425b6fd59c3bdd17146427c9baac3730a197',
        'terminal/terminal-clear.nwgraph':'520823efc70fc00f49da9e622991dd5793f22e538f0af9ddd3811d2e55a985dd',
        'terminal/terminal.nwgraph':'03bf1f5d93cde00763015a03179ef8d711cc484e11fa6578cba309ae0a4c2fa1',
        'terminal/terminal-clock.song.json':'760e946f6448b5c18f6cfc87db3b7f6655516eb10b6cb83b2d5bfee11022d025',
    }.items():
        if sha256((inputs/name).read_bytes()).hexdigest()!=digest:
            raise ValueError(f'not the exact known stock Gen12 source: {name}')
    sys.path.insert(0,str(inputs.resolve()))
    import gen12_emitter as em
    import gen12_lights as l
    import nw13_film
    import nw20_composition
    import nw20_whole_film

    # This script uses the already reviewed local source owner for sibling
    # beats; no source files are rewritten and any temporary scope is restored.
    l.require(BEAT not in em.STUDY_BEATS and BEAT not in l.STUDIES,'cut already implemented')
    with original.open('rb') as f:raw=f.read(1276505)
    l.require(len(raw)==1276504 and sha256(raw).hexdigest()==SOURCE,'wrong exact Theta source')
    a,b=l.sample(BEAT),l.sample(BEAT+1)
    cuts=(0,3943,20869)
    colors=(l.LOW_STROBE,l.HIGH_STROBE)
    allowed=em.STUDY_BEATS
    try:
        em.STUDY_BEATS=(*allowed,BEAT)
        l.STUDIES[BEAT]=(cuts,.021,colors,DIGEST)
        l.produce(raw,out,BEAT)
        l.check(out,BEAT)
    finally:
        em.STUDY_BEATS=allowed
        del l.STUDIES[BEAT]

    oracles=[];subhash=[]
    for i in range(2):
        p=out/f'gen12-light-{i}.nwgraph'
        subhash.append(sha256(p.read_bytes()).hexdigest())
        d=l.compiler.load_graph(p)
        root,=l.compiler._reachable_shader_roots(d)
        o=nw13_film.FrameOracle(d,root)
        l.require(len(o.scene.objects)==178 and len(o.scene.lights)==6,'incomplete Arrow source roster')
        oracles.append(o)
    x,y=400,460
    pairs=[]
    for o,t in zip(oracles,(3942,0),strict=True):
        muted=lambda src:{k:0 for k in o.scene.lights if f'_{src}_' in k}
        def sample(g):
            rgb,d=o.renderer.render_region(t,(x,y,x+1,y+1),light_gain=g)
            return list(rgb[:3]),d[0]
        all_rgb,z=sample({})
        warm,z_warm=sample(muted(1797))
        cool,z_cool=sample(muted(1795))
        l.require(z==z_warm==z_cool and 1.349<z<1.351 and warm[0]>.15 and cool[2]>.13,
            'lost source lights or probe geometry')
        pairs.append((all_rgb,z,warm,cool))
    l.require(.016<pairs[1][0][0]-pairs[0][0][0]<.018 and abs(pairs[1][1]-pairs[0][1])<.00001,
              'wrong preserved source light transition')

    l.require(subhash==['e1ae47d0ff0efcaedb0b6addd52ad9ab564ecc486778a6cbf99b637142b876ba',
                        '496c209d8eaad3d0c7aae29eb2f2f99edd2a322e6359cd2b216d3581bf560abc'],
            'exact detached ordered source peers drifted')
    d=l.compiler.load_graph(out/'lights.nwgraph')
    f=nw20_composition.read(d)
    extent=(1920,1080)
    atlas=nw20_whole_film.overlay_atlas(f,extent)
    parts=nw20_whole_film.lower_program(d,f,atlas,extent)
    roles=parts[5]
    l.require(len(f.clips)==2 and len(roles)==7,'unexpected source linked roles')
    return {'parent':PARENT,'original_extent':'FHD source lowering; no DXIL or device',
            'absolute_samples':[a,b],'cuts':cuts,'colors':colors,'light_probe_xy':[x,y],
            'probe_results':pairs,'peers_sha256':subhash,'fhd_shader_roles':len(roles),
            'arrow_instances':178,'compose_sha256':sha256((out/'lights.nwgraph').read_bytes()).hexdigest(),
            'semantic_digest':DIGEST}


if __name__=='__main__':
    repo,source,out=map(Path,sys.argv[1:])
    print(json.dumps(execute(repo,source,out),sort_keys=True,indent=2))
