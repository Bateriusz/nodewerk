"""One opt-in native UHD qualification for the six slow ordinary Cube cues."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import tempfile

import nw03_compiler as compiler
import nw20_composition as composition
import nw20_whole_film as whole
from nw21_partition import one
from nw21_primary_diagnostic import Delta, digest, write_header
from nw21_post_split_probe import EXTENT, ORDINARY_NWP, ORDINARY_HEAD
import nwp_package as nwp

ROOT=Path(__file__).resolve().parents[1]
BASE='six-cue-baseline'
SOURCE_PLAYBACK_WINDOWS={
    'pre-d':(2787296,2828094), 'pre-e':(3392574,3428573), 'break':(5548732,5576096),
    'post-aa':(6862976,6917692), 'post-ab':(7262340,7317055), 'post-c':(7974181,8001534),
}
# Native whole-frame GPU comparisons – never derived from application
# Present-return intervals. Only these same-tick priors are reusable.
RETAINED_GPU={
    'post-aa':{'source_comment':7396100747,'tick':6888904,'frame_ms':58.70592,'primary_ms':49.309152},
    'post-ab':{'source_comment':7396100747,'tick':7273384,'frame_ms':55.650144,'primary_ms':51.426048},
}
# key, cue index, initial/final boundary and selected global tick, frame
# program start, immutable ordinary shader, baked NFS3 and final Present.
CASES=(
    ('pre-d',5,2633149,3291436,2808896,270,71,344,'6180fb3d686b2d4d3abaadd4884357c93e82a28689c446d9c6f048a71dfe3c3d'),
    ('pre-e',6,3291436,3949723,3410332,345,92,419,'20cafe58910d2eecddca2a5a683ebb750e8bcfb3b75cc4c91240f240a2c8cbf6'),
    ('break',8,4608011,6418300,5563132,474,127,548,'02b3ab116255d9d07120624720deb724cabfa363b2a3bb61a03c1a9ca82f77d6'),
    ('post-aa',9,6418300,7076587,6888904,549,148,623,'cc52f17a994f976b3312a4bf8f50e85de8a091a5fb928b2512b1bbb18f32c1f5'),
    ('post-ab',10,7076587,7734875,7273384,624,169,677,'3a369ae3a804b39c1e61cb0bd7e8403a4812ec6c0bc72afa5fc57b7b0a262381'),
    ('post-c',11,7734875,8393162,7988581,678,183,731,'5d8e5da1c8f761c4d812bd3f32f88d71aae310adcdb3a02eaf57d7aed4070cd6'),
)
CANDIDATE_KEYS=frozenset(('pre-d','pre-e','post-aa','post-ab'))


def mode(key):
    return f'six-{key}-stack'


def require(ok, message):
    if not ok:
        raise ValueError('six-cue diagnostic: '+message)


OLD_ROOT="""        todo[0]=0;lows[0]=low;highs[0]=high;uint pending=1u;
        // A validated forward single-parent tree visits each record at
        // most once per tile. The frame budget charges that whole bound.
        [loop] for(uint work=0u;work<PARTITION_COUNT && pending>0u;work++){
            --pending;int node=todo[pending];float a=lows[pending],b=highs[pending];
"""
TAIL_ROOT="""        uint pending=0u;
        int next=0;float nextA=low,nextB=high;
        // Keep the child that the existing LIFO loop would pop next in
        // current state. Only a far sibling still awaiting a near subtree
        // needs a stack slot. The same bounded visit loop is authoritative.
        [loop] for(uint work=0u;work<PARTITION_COUNT && (next>=0 || pending>0u);work++){
            if(next<0){--pending;next=todo[pending];nextA=lows[pending];nextB=highs[pending];}
            int node=next;float a=nextA,b=nextB;next=-1;
"""
OLD_LINK="""            if(links.y>=0){todo[pending]=links.y;lows[pending]=ca;highs[pending]=b;pending++;}
            if(links.x>=0){todo[pending]=links.x;lows[pending]=a;highs[pending]=cb;pending++;}
"""
TAIL_LINK="""            if(links.x>=0){
                if(links.y>=0){todo[pending]=links.y;lows[pending]=ca;highs[pending]=b;pending++;}
                next=links.x;nextA=a;nextB=cb;
            }else if(links.y>=0){
                next=links.y;nextA=ca;nextB=b;
            }
"""

def candidate(source):
    start=source.index('bool tracePartition(')
    end=source.index('bool traceObject(',start)
    body=source[start:end]
    body=one(body,OLD_ROOT,TAIL_ROOT)
    body=one(body,OLD_LINK,TAIL_LINK)
    return source[:start]+body+source[end:]



def prepare(assets,dxc,*,dev=False):
    path=Path(assets)/'the_cube.nwp'
    raw=path.read_bytes()
    nwp_sha=digest(raw)
    require(dev or nwp_sha==ORDINARY_NWP,'not the exact ordinary UHD baseline')
    pkg=nwp.decode_package(raw,allow_dev=dev)
    film=composition.read(compiler.load_graph(ROOT/composition.GRAPH))
    require(pkg.audio_song==film.score,'ordinary accepted score changed')
    records={s.shader_id:s for s in pkg.shaders}
    params={p.name:p.value for p in pkg.parameters}
    require((params['nw05.present.width'],params['nw05.present.height'])==
            tuple(x.to_bytes(4,'little') for x in EXTENT),'not a native UHD program')
    starts=[i for i,op in enumerate(pkg.frame) if op.opcode=='frame.select_cue']
    before={}
    deltas={}
    with tempfile.TemporaryDirectory(prefix='nw21-six-cue-') as tmp:
        for key,index,begin,end,tick,start,slot,present,scene_hash in CASES:
            clip=film.clips[index]
            require((clip.label,clip.start,clip.end,clip.local_start,starts[index])==
                   ('c_'+key.replace('-','_'),begin,end,0,start),'cue clock or layout changed')
            packed,scratch,shaders,frame=whole.scene_program(clip,index,index+16,slot,EXTENT)
            require(digest(packed)==scene_hash and params[f'nw.buffer.init.{index+16}']==packed and
                    tuple(pkg.frame[start:start+len(frame)])==tuple(frame),'ordinary packed scene/frame changed')
            dispatches=[{'instruction':i,'shader':op.operands[-1].value,
                        'entry':records[op.operands[-1].value].entry_point}
                        for i,op in enumerate(pkg.frame[start:starts[index+1]],start)
                        if op.opcode=='frame.dispatch']
            require([i for i,op in enumerate(pkg.frame[start:starts[index+1]],start)
                     if op.opcode=='frame.present']==[present],'ordinary Present changed')
            require([d for d in dispatches if d['entry']=='CSMain']==[
                    {'instruction':start+12,'shader':slot,'entry':'CSMain'}],'ordinary primary changed')
            original=records[slot].blob
            arm={'index':index,'tick':tick,'sequence':[begin-1,begin,tick,end-1,end,tick],
                 'window':list(SOURCE_PLAYBACK_WINDOWS[key]),'primary':{'instruction':start+12,'shader':slot},
                 'ordinary_sha256':digest(original),'dispatches':dispatches,'present':present}
            before[key]=arm
            if key not in CANDIDATE_KEYS:
                continue
            stride,groups=whole.film_scene_table.prepared_layout_from_blob(packed,False)
            require(stride==368 and groups==(1,1,1) and stride+12*EXTENT[0]*EXTENT[1]<=scratch,
                    'primary strip scratch ABI changed')
            main=shaders[0]
            def compile(label,hlsl):
                return compiler.compile_generated_shader(replace(main,hlsl=hlsl),
                    Path(tmp)/f'{key}-{label}.dxil',dxc_executable=str(dxc),optimization='O2',
                    pinned_dxc_version=compiler.load_pinned_dxc_version(ROOT),allow_unpinned_dxc=dev)['blob']
            require(compile('ordinary',main.hlsl)==original,'cannot reproduce exact ordinary CSMain')
            replacement=compile('stack',candidate(main.hlsl))
            require(replacement!=original,'candidate did not change the ordinary container')
            nwp.decode_package(nwp.encode_package(replace(pkg,shaders=[
                replace(s,blob=replacement) if s.shader_id==slot else s for s in pkg.shaders])),allow_dev=dev)
            deltas[key]=Delta(mode(key),slot,digest(original),replacement)
    return nwp_sha,before,deltas


def header(path,nwp_sha,deltas):
    changes=list(deltas.values())
    write_header(Path(path),nwp_sha,(BASE,*(d.mode for d in changes)),changes)


def receipt(nwp_sha,before,qualified,failures,deltas):
    require(set(deltas)==CANDIDATE_KEYS and (set(qualified)|set(failures))==CANDIDATE_KEYS and
            not (set(qualified)&set(failures)),'incomplete or ambiguous WARP disposition')
    cases={}
    for key,*_ in CASES:
        item=before[key].copy()
        if key in qualified:
            d=deltas[key]
            item.update(action='compare',mode=d.mode,warp=qualified[key],
                variant={'slot':d.id,'ordinary':d.original,'replacement':digest(d.blob)})
        elif key in RETAINED_GPU:
            item.update(action='retained',attribution=RETAINED_GPU[key],reason=failures[key])
        else:
            item.update(action='profile',reason=failures.get(key,'missing_stage_attribution_at_this_tick'))
        cases[key]=item
    return {'ordinary_head':ORDINARY_HEAD,'ordinary_package_sha256':nwp_sha,'cases':cases,
            'diagnostic_only':True,'additional_dispatches':0,'additional_uav_barriers':0,
            'additional_working_buffer_bytes':0}
