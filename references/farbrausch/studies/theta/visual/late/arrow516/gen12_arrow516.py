"""One editable source continuation of Theta / direct Gen12 Arrow [516,517).
Run with an exact stock #414 checkout, pinned final .k, and new output dir.
Preserves the unaltered source clock, active lamps and source geometry; no audio.
"""
from hashlib import sha256
import json
from math import dist
from pathlib import Path
import sys

SOURCE = 'abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48'
HEAD = 'be3c9d955a3b810dddd9d7305d02458fe4140034'
PIN = {
    'gen12_emitter.py':'1f879f9a799ae92ae51366a2bd11723f9b1b7aad893032c3c2b1e27d2ad66210',
    'gen12_lights.py':'83121830d4db40e41b22f970f9f7dbc2f631a26e87137d49e6d2a36429bebafa',
    'gen12-cameras.json':'540920c89ce8a43d509eb5fbecd196ad4194b2e2261753703ce132e85ff027be',
    'arrow.assembly.json':'084f8fff3a36298d4525617d97d9425b6fd59c3bdd17146427c9baac3730a197',
    'terminal/terminal-clear.nwgraph':'520823efc70fc00f49da9e622991dd5793f22e538f0af9ddd3811d2e55a985dd',
    'terminal/terminal.nwgraph':'03bf1f5d93cde00763015a03179ef8d711cc484e11fa6578cba309ae0a4c2fa1',
    'terminal/terminal-clock.song.json':'760e946f6448b5c18f6cfc87db3b7f6655516eb10b6cb83b2d5bfee11022d025',
}
DIGEST = '2ce32850ca2800b746ed4463c0132121774c0e5f1d8c36db839c75ed110b2dc2'
BEAT = 516
CUTS = (0,3943,20869,20870)


def need(ok,msg):
    if not ok: raise ValueError(msg)


def run(repo,project,out):
    late=repo/'references/farbrausch/studies/theta/visual/late'
    for name,digest in PIN.items():
        need(sha256((late/name).read_bytes()).hexdigest()==digest,f'wrong pinned helper: {name}')
    with project.open('rb') as f:raw=f.read(1276505)
    need(len(raw)==1276504 and sha256(raw).hexdigest()==SOURCE,'wrong exact Theta source')
    sys.path.insert(0,str(late))
    import gen12_emitter as em
    import gen12_lights as light
    import nw13_film
    import nw20_composition as compose
    import nw20_whole_film as whole

    start,stop=(light.sample(i) for i in (BEAT,BEAT+1))
    need((start,stop)==(10768696,10789566) and stop-start==CUTS[-1], 'wrong authored source clock')
    need(BEAT not in em.STUDY_BEATS and BEAT not in light.STUDIES,'cut already implemented')
    parent=em.STUDY_BEATS
    try:
        em.STUDY_BEATS=(*parent,BEAT)
        light.STUDIES[BEAT]=(CUTS,.027,(light.LOW_STROBE,light.HIGH_STROBE,light.LOW_STROBE),DIGEST)
        light.produce(raw,out,BEAT)
        light.check(out,BEAT)
    finally:
        em.STUDY_BEATS=parent
        del light.STUDIES[BEAT]

    inp=em.load(raw); fixtures=[]; outputs=[];keys={}
    for i,(begin,end) in enumerate(zip(CUTS,CUTS[1:])):
        p=out/f'gen12-light-{i}.nwgraph';keys[p.name]=sha256(p.read_bytes()).hexdigest()
        g=light.compiler.load_graph(p);root,=light.compiler._reachable_shader_roots(g)
        graph=json.loads(root.params['scene'][0]);oracle=nw13_film.FrameOracle(g,root)
        need(len(oracle.scene.objects)==178 and tuple(oracle.scene.lights)==tuple(
            f'point_{owner}_{j}' for owner in (1795,1797) for j in (1,2,3)), 'wrong six source lamp owners')
        # Prior proof fit is not re-run. Check actual retained editable
        # per-child poses at each source cut and one local interior offset.
        for t in sorted({begin,(begin+end-1)//2,end-1}):
            max_p=max_r=0.
            for k,(o,(p,r)) in enumerate(zip(graph['objects'],em.poses(inp,start+t),strict=True)):
                need(o['id']==f'arrow_{k:03d}','wrong ordered original Arrow instance')
                pos,ang=(em.value(v,t-begin) for v in o['tracks'])
                max_p=max(max_p,dist(pos,p))
                max_r=max(max_r,abs((ang[1]-r[1]+180)%360-180))
            need(max_p<.00028 and max_r<.13,'wrong absolute source motion at child phase')
            fixtures.append([t,max_p,max_r])
        # Actual source layer hit just before the final high->low boundary
        # and at the one-tick lower palette; no synthetic image for the cue.
        if i>=1:
            x,y=350,460
            t=end-begin-1
            def probe(disable=None):
                weights={k:0 for k in oracle.scene.lights if disable and f'_{disable}_' in k}
                p,z=oracle.renderer.render_region(t,(x,y,x+1,y+1),light_gain=weights)
                return p[:3],z[0]
            normal,z=probe(); warm,z0=probe(1797); cool,z1=probe(1795)
            need(z==z0==z1 and all(abs(v-a-b)<1e-12 for v,a,b in zip(normal,warm,cool,strict=True))
                 and warm[0]>0 and cool[2]>0,'both actual light arrays must drive the same surface hit')
            outputs.append([end-1,normal,z,warm,cool])
    a,b=outputs
    need(.005<a[1][0]-b[1][0]<.025 and abs(a[2]-b[2])<.0001,'one-tick tail has wrong strobe effect')
    doc=light.compiler.load_graph(out/'lights.nwgraph'); film=compose.read(doc)
    need(film.end==film.score_end==20870 and len(film.clips)==3 and not film.titles and not film.glare,
         'whole-film study lost silent extent/clip identity')
    extent=(1920,1080)
    roles=whole.lower_program(doc,film,whole.overlay_atlas(film,extent),extent)[5]
    need(len(roles)==10,'unexpected stock FHD roles')
    for n in ('lights.nwgraph','terminal-clock.song.json'):
        keys[n]=sha256((out/n).read_bytes()).hexdigest()
    return {'parent':HEAD,'source_event':47,'absolute':[start,stop],'relative_cuts':CUTS,
            'stock_fhd_source_roles':len(roles),'clock_only_silent':True,'poses':fixtures,
            'probe_xy':[350,460],'probe':outputs,'graph_sha256':keys}


if __name__=='__main__':
    print(json.dumps(run(*(Path(s).resolve() for s in sys.argv[1:])),indent=2,sort_keys=True,allow_nan=False))
