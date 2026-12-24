"""Private temporary prospective Event31 partial source composition; no active master edit."""
from pathlib import Path
from argparse import ArgumentParser
import tempfile,shutil,json,hashlib,time
import nw03_compiler as c,nw20_composition as comp,nw20_whole_film as whole,nw13_audio as a,nwp_package as nwp
parser=ArgumentParser();parser.add_argument('--repo',type=Path,required=True);parser.add_argument('--workdir',type=Path);args=parser.parse_args()
repo=args.repo.resolve();p=repo/'samples/debris-village-study';study=repo/'references/farbrausch/studies/debris/bridge-opnv/supports';D=235033
prior=json.loads((p/'event72-master-admission.json').read_text());start=time.monotonic()
with tempfile.TemporaryDirectory(dir=args.workdir) as work:
 q=Path(work)/'sample';shutil.copytree(p,q);master=q/'debris-village-study.nwgraph';raw=master.read_text()
 assert hashlib.sha256(raw.encode()).hexdigest()==prior['current_master']
 expected=prior['existing_clips'][:5]+[dict(cue='event72_stock',new=prior['proposed_presentation'],local=prior['proposed_local'][0],sources={'graph':prior['linked_child_sha256']})]+prior['existing_clips'][5:]
 assert len(expected)==32 and expected[6]['cue']=='event37' and expected[7]['cue']=='event82'
 olddoc=c.load_graph(master)
 labels={row['cue']:olddoc.nodes[row['cue']].params['label'][0] for row in expected}
 source=q/'event31-supports.nwgraph';source.write_bytes((study/'bridge-opnv-supports.nwgraph').read_bytes())
 assert hashlib.sha256(source.read_bytes()).hexdigest()=='dd9668dfedb00555681e7bb283bc3887eea530c78fcfd693c4daa97feca3b0e5'
 # Only existing zero-gain/velocity timing-length marker changes in temp.
 marker=q/'silent-clock.song.json';m=json.loads(marker.read_text());oldmarker=json.loads(marker.read_text())
 assert m['instruments'][0]['gain']==0 and m['tracks'][0]['notes'][0]['velocity']==0 and m['duration_ticks']==11164040
 m['duration_ticks']+=D;oldmarker['duration_ticks']+=D;assert m==oldmarker
 marker.write_text(json.dumps(m,sort_keys=True));digest=hashlib.sha256(a.compile_to_nwas(m,max_encoded_bytes=nwp.MAX_SECTION_BYTES)).hexdigest()
 raw=raw.replace(prior['current_score'],digest).replace('[10693975,12104169]','[10929008,12339202]')
 node='node event31_supports nw.film.clip@1.0.0 frequency=initialization residency=logical\n  param duration 235033\n  param label "Source Bridge Particles 01n [208,224), partial opaque bridge and road"\n  param local_start 0\n  param production event31-supports.nwgraph\n  input previous event37.out\n'
 raw=raw.replace('  input previous event37.out\nnode event83','  input previous event31_supports.out\nnode event83')
 raw=raw.replace('node event82 ',node+'node event82 ',1);master.write_text(raw)
 doc=c.load_graph(master);film=comp.read(doc)
 assert len(film.clips)==33 and film.end==11399073 and not film.titles and hashlib.sha256(film.score).hexdigest()==digest
 new=film.clips[7];assert (new.node,new.start,new.end,new.local_start)==('event31_supports',2820389,3055422,0)
 assert new.sources['graph']==hashlib.sha256(source.read_bytes()).hexdigest()
 actual=[]
 for i,row in enumerate(expected):
    cue=film.clips[i if i<7 else i+1];assert cue.sources==row['sources'] and cue.local_start==row['local'] and cue.label==labels[row['cue']]
    shift=0 if i<7 else D;assert (cue.start,cue.end)==tuple(x+shift for x in row['new'])
    actual.append(dict(cue=cue.node,label=cue.label,old=row['new'],new=[cue.start,cue.end],local=cue.local_start,sources=cue.sources))
 assert [x.label for x in film.clips if film.glare.active_in(x.start,x.end)]==prior['glare_labels']
 roles={}
 for w,h in [(1920,1080),(2560,1440),(3840,2160)]:
    _,scratch,generated,frame=whole.scene_program(new,7,23,1,render_extent=(w,h),portable_scene=True)
    select=[o for o in frame if o.opcode=='frame.select_cue'];assert len(select)==1 and [v.value for v in select[0].operands]==[2820389,3055422,0]
    assert tuple(s.entry_point for s in generated)==('CSMain','FilmPrepare','FilmRefit') and '#define NW_FINITE_PATCHES_V1 1' in generated[0].hlsl
    roles[str(w)]=dict(scratch=scratch,frame_operations=len(frame),roles={s.entry_point:s.hlsl_sha256 for s in generated})
 assert roles==json.loads((study/'receipt.json').read_text())['linked_source_profiles']
 print(json.dumps(dict(gate='private prospective connected composition only; production master remains unmodified; no whole link or time credit',source_parent='9bd431867f38ac5538c96c0ffb8c97fe17e5a3ad',prior_master=prior['current_master'],prospective_master=hashlib.sha256(master.read_bytes()).hexdigest(),prior_score=prior['current_score'],prospective_score=digest,source_window=[3055421,3290454],proposed_local=[0,D],proposed_presentation=[new.start,new.end],prior_clips=32,prospective_clips=33,prior_source_axis=760,prospective_source_axis=776,prior_end=11164040,prospective_end=film.end,linked_child_sha256=new.sources['graph'],other_children_unchanged=32,existing_clips=actual,glare_labels=prior['glare_labels'],proposed_glare_interval=[10929008,12339202],linked_profiles=roles,seconds=time.monotonic()-start),indent=2))
