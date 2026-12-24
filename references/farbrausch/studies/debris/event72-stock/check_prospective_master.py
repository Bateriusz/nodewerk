"""Prospective connected stock cut check in temporary copy; public master untouched."""
from pathlib import Path
from argparse import ArgumentParser
import tempfile,shutil,json,hashlib,time
import nw03_compiler as c,nw20_composition as comp,nw20_whole_film as whole,nw13_audio as a,nwp_package as nwp
parser=ArgumentParser();parser.add_argument('--repo',type=Path,required=True);parser.add_argument('--workdir',type=Path);args=parser.parse_args()
repo=args.repo.resolve();p=repo/'samples/debris-village-study';study=repo/'references/farbrausch/studies/debris/event72-stock';D=235033;S=19057
prior=json.loads((p/'event88-sheared-houses-admission.json').read_text());start=time.monotonic()
with tempfile.TemporaryDirectory(dir=args.workdir) as work:
 q=Path(work)/'sample';shutil.copytree(p,q);master=q/'debris-village-study.nwgraph';raw=master.read_text()
 assert hashlib.sha256(raw.encode()).hexdigest()==prior['master']
 source=q/'event72-stock.nwgraph';source.write_bytes((study/source.name).read_bytes())
 # Existing technical zero-gain/velocity marker, only length change.
 marker=q/'silent-clock.song.json';m=json.loads(marker.read_text());oldmarker=json.loads(marker.read_text())
 assert m['instruments'][0]['gain']==0 and m['tracks'][0]['notes'][0]['velocity']==0 and m['duration_ticks']==10929007
 m['duration_ticks']+=D;oldmarker['duration_ticks']+=D;assert m==oldmarker
 marker.write_text(json.dumps(m,sort_keys=True));digest=hashlib.sha256(a.compile_to_nwas(m,max_encoded_bytes=nwp.MAX_SECTION_BYTES)).hexdigest()
 raw=raw.replace(prior['score'],digest).replace('[10458942,11869136]','[10693975,12104169]')
 node='node event72_stock nw.film.clip@1.0.0 frequency=initialization residency=logical\n  param duration 235033\n  param label "Source Cube 01 [160,176), selected stock crop"\n  param local_start 19057\n  param production event72-stock.nwgraph\n  input previous event86.out\n'
 raw=raw.replace('  input previous event86.out\nnode fade_black','  input previous event72_stock.out\nnode fade_black')
 raw=raw.replace('node event37 ',node+'node event37 ',1);master.write_text(raw)
 film=comp.read(c.load_graph(master));assert len(film.clips)==32 and film.end==11164040 and not film.titles and hashlib.sha256(film.score).hexdigest()==digest
 new=film.clips[5];assert (new.node,new.start,new.end,new.local_start)==('event72_stock',2350324,2585357,19057)
 assert new.sources['graph']==hashlib.sha256(source.read_bytes()).hexdigest()
 actual=[]
 for i,row in enumerate(prior['clip_receipts']):
    cue=film.clips[i if i<5 else i+1];assert cue.sources==row['new_sources'] and cue.local_start==row['local']
    shift=0 if i<5 else D;assert (cue.start,cue.end)==tuple(x+shift for x in row['interval'])
    actual.append(dict(cue=cue.node,old=row['interval'],new=[cue.start,cue.end],local=cue.local_start,sources=cue.sources))
 assert [x.label for x in film.clips if film.glare.active_in(x.start,x.end)]==prior['glare_labels']
 roles={}
 for w,h in [(1920,1080),(2560,1440),(3840,2160)]:
    _,scratch,generated,frame=whole.scene_program(new,5,21,1,render_extent=(w,h),portable_scene=True)
    select=[o for o in frame if o.opcode=='frame.select_cue'];assert len(select)==1 and [v.value for v in select[0].operands]==[2350324,2585357,19057]
    assert tuple(s.entry_point for s in generated)==('CSMain','FilmPrepare','FilmRefit') and '#define NW_FINITE_PATCHES_V1 1' in generated[0].hlsl
    roles[str(w)]=dict(scratch=scratch,frame_operations=len(frame),roles={s.entry_point:s.hlsl_sha256 for s in generated})
 print(json.dumps(dict(gate='private prospective connected composition only; production master remains unmodified; no whole link or time credit',source_parent='83825cc3e03baf53642650c29e8b63865e069cdf',prior_master=prior['master'],prospective_master=hashlib.sha256(master.read_bytes()).hexdigest(),prior_score=prior['score'],prospective_score=digest,source_window=[2350324,2585357],proposed_local=[S,S+D],proposed_presentation=[new.start,new.end],prior_clips=31,prospective_clips=32,prior_source_axis=744,prospective_source_axis=760,prior_end=10929007,prospective_end=film.end,linked_child_sha256=new.sources['graph'],other_children_unchanged=31,existing_clips=actual,glare_labels=prior['glare_labels'],linked_profiles=roles,seconds=time.monotonic()-start),indent=2))
