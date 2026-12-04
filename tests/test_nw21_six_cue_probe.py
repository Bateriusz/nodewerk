"""Exact case/asset gates and independent stack-sequence controls."""
from pathlib import Path
from random import Random
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'tools'),str(ROOT/'tools/ci')]
import nw21_probe_delivery as delivery
import nw21_six_cue_probe as batch


@pytest.mark.parametrize('key,tick,slot,index,count', [
    ('pre-d',2808896,71,5,22),('pre-e',3410332,92,6,22),('break',5563132,127,8,22),
    ('post-aa',6888904,148,9,22),('post-ab',7273384,169,10,15),('post-c',7988581,183,11,15),
],ids=['pre-d','pre-e','break','post-aa','post-ab','post-c'])
def test_six_cases_bind_ordinary_timeline_and_dispatches(key,tick,slot,index,count):
    tuple_,=[x for x in batch.CASES if x[0]==key]
    _,i,begin,end,t,op,sid,present,scene=tuple_
    assert (i,t,sid)==(index,tick,slot)
    assert begin<tick<end and len(scene)==64
    assert batch.SOURCE_PLAYBACK_WINDOWS[key][0]<tick<batch.SOURCE_PLAYBACK_WINDOWS[key][1]
    # Reconstruct the emitted cue. It must have the one expected primary,
    # exact number and order of operations, and the correct technical family.
    film=batch.composition.read(batch.compiler.load_graph(batch.ROOT/batch.composition.GRAPH))
    clip=film.clips[index]
    raw,_,shaders,frame=batch.whole.scene_program(clip,index,index+16,slot,batch.EXTENT)
    assert batch.digest(raw)==scene and clip.start==begin and clip.end==end
    assert frame[12].opcode=='frame.dispatch' and frame[12].operands[-1].value==slot
    assert len(shaders)+1==count and present>op+len(frame)
    ordinary=shaders[0].hlsl
    if key in batch.CANDIDATE_KEYS:
        candidate=batch.candidate(ordinary)
        a=ordinary.index('bool tracePartition(')
        z=ordinary.index('bool traceObject(',a)
        assert ordinary[:a]==candidate[:a] and ordinary[z:]==candidate[candidate.index('bool traceObject(',a):]
        cut=ordinary[ordinary.index('if(a>b || a>hit.distance)continue;',a):ordinary.index(batch.OLD_LINK,a)]
        assert cut in candidate
    else:
        assert 'bool tracePartition(' not in ordinary


def test_tail_and_lifo_visit_identical_links_and_intervals_in_bounded_order():
    rng=Random(7408486728)
    def visits(nodes,tail,cap):
        saved=[] if tail else [(0,0.,1.)]
        current=(0,0.,1.) if tail else None
        out=[]
        while len(out)<cap and (saved or current is not None):
            node,lo,hi=(saved.pop() if current is None else current)
            current=None
            out.append((node,lo,hi))
            near,far,t=nodes[node]
            if lo>hi or lo>.8:
                continue
            ca,cb=lo,hi
            if t>hi: far=-1
            elif t<lo: near=-1
            else: ca=cb=t
            if tail:
                if near>=0:
                    if far>=0: saved.append((far,ca,hi))
                    current=(near,lo,cb)
                elif far>=0:
                    current=(far,ca,hi)
            else:
                if far>=0: saved.append((far,ca,hi))
                if near>=0: saved.append((near,lo,cb))
        return out
    for _ in range(500):
        n=rng.randrange(1,120)
        values=(-float('inf'),-.0,0.,.2,.5,.8,1.,float('inf'))
        slots={}
        for i in range(n):
            slots[i]=[i*2+1 if i*2+1<n else -1,i*2+2 if i*2+2<n else -1,rng.choice(values)]
            if rng.randrange(2): slots[i][0:2]=slots[i][0:2][::-1]
            if rng.randrange(4)==0: slots[i][rng.randrange(2)]=-1
        limit=rng.randrange(1,n+1)
        assert visits(slots,False,limit)==visits(slots,True,limit)


@pytest.mark.parametrize('mutation',('none','wrong-tick','diff','empty','wrong-mode','refused','different-hash'))
def test_one_cue_warp_requires_exact_nonempty_original_and_candidate(mutation):
    arms=[f'NW21_POST_PRIMARY_ARM=mode:{m} tick:7273384 vendor:1414 device:008c driver:fixture '
          f'fp32_image_sha256:{"a"*64} fp32_normals_sha256:{"b"*64}'
          for m in (batch.BASE,batch.mode('post-ab'))]
    arms.append('NW21_SIX_WARP=cue:post-ab tick:7273384 strip:3840x128 ordinary_hits:491520 candidate_hits:491520 exact:1')
    if mutation=='wrong-tick': arms[1]=arms[1].replace('7273384','7273385')
    if mutation=='diff': arms.append('NW21_SIX_WARP_DIFF=cue:post-ab channel:r differences:1')
    if mutation=='empty': arms[-1]=arms[-1].replace('491520','0')
    if mutation=='wrong-mode': arms[1]=arms[1].replace('post-ab','post-aa')
    if mutation=='refused': arms[-1]=arms[-1].replace('exact:1','exact:0')
    if mutation=='different-hash': arms[1]=arms[1][:-1]+'0'
    if mutation=='none':
        result=delivery.six_cue_warp_result('\n'.join(arms),'post-ab',7273384)
        assert result['exact'] and result['ordinary_hits']==491520
    else:
        with pytest.raises(ValueError):
            delivery.six_cue_warp_result('\n'.join(arms),'post-ab',7273384)


def test_refused_warp_deltas_cannot_leak_into_final_candidate_header(tmp_path):
    from nw21_primary_diagnostic import Delta
    deltas={k:Delta(batch.mode(k),s,'a'*64,bytes([s])) for k,_,_,_,_,_,s,*_ in batch.CASES if k in batch.CANDIDATE_KEYS}
    proposed={k:{'primary':d.id} for k,d in deltas.items()}
    before={k:proposed.get(k,{}) for k,*_ in batch.CASES}
    accepted={'pre-d':{'exact':True}}
    refused={'pre-e':'warp_refused','post-aa':'warp_refused','post-ab':'warp_refused'}
    r=batch.receipt(batch.ORDINARY_NWP,before,accepted,refused,deltas)
    actual={k:v['action'] for k,v in r['cases'].items()}
    assert actual=={'pre-d':'compare','pre-e':'profile','break':'profile',
                    'post-aa':'retained','post-ab':'retained','post-c':'profile'}
    for k in refused:
        assert 'variant' not in r['cases'][k]
    f=tmp_path/'header.h'
    batch.header(f,batch.ORDINARY_NWP,{k:v for k,v in deltas.items() if k in accepted})
    text=f.read_text()
    assert 'six-pre-d-stack' in text and all(batch.mode(k) not in text for k in refused)


def test_only_one_pr70_batch_archive_after_qualifications():
    ci=(ROOT/'.github/workflows/ci.yml').read_text()
    start=ci.index('Validate and stage the one optional NW-21 six-cue native UHD batch')
    end=ci.index('Export targeted native ray diagnostic',start)
    block=ci[start:end]
    assert block.count('github.event.pull_request.number == 70')==2
    assert block.count("github.event.pull_request.head.repo.full_name == github.repository")==2
    assert block.count('--six-cue --dxc')==1 and block.count('the-cube-nw21-six-cue-')==1
    build=Path(delivery.__file__).read_text().split('def build_six_cue(',1)[1].split('def post_primary_warp_result(',1)[0]
    assert build.index('--probe-six-cue-warp')<build.index("link('qualified-only',kept)")<build.index('publish_delivery(')
    assert 'profile-six-cue' not in build
