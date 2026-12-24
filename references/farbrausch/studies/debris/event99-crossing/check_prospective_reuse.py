"""Private temporary prospective Event99 partial source reuse; active master untouched."""
from pathlib import Path
from argparse import ArgumentParser
import tempfile,shutil,json,hashlib,time,copy
import nw08_editor as studio
import nw03_compiler as c,nw20_composition as comp,nw20_whole_film as whole,nw13_audio as a,nwp_package as nwp
parser=ArgumentParser();parser.add_argument('--repo',type=Path,required=True);parser.add_argument('--workdir',type=Path);args=parser.parse_args()
repo=args.repo.resolve();p=repo/'samples/debris-village-study';study=repo/'references/farbrausch/studies/debris/event99-crossing';D=235032
prior=json.loads((p/'event31-master-admission.json').read_text());start=time.monotonic()
sha=lambda path:hashlib.sha256(path.read_bytes()).hexdigest()
historical={'crossing.nwgraph':'181aeb8f56fd6325c9b3729494608ab9500a56a6164647e2bd0676663fb0ac7a','perimeter.nwgraph':'a5296e39663e15c9bd5686a2d4e07d9f123c9fa7ea243aeb5b1be25a1a674398','side-shell.nwgraph':'a41590a0e3f996a24517ebfae9990c323032654b7f219ab5d12b671cdb060b64','receipt.json':'77317d96ac0a93ffe9e440e53294e52622d80adc30a78c919517ed1aa49df7f9','perimeter-receipt.json':'6c869efb70631aca8a02b2bab7a90d7cc9252459668630e55db3df7bc0b502d8','side-shell-receipt.json':'426705fbf3edf5b2658d45db17860fee2aa35993bedbf455d08bc6dc4919a054'}
assert all(sha(study/name)==digest for name,digest in historical.items())
leaf=study/'side-shell.nwgraph'
raw_leaf=leaf.read_text()
scene=json.loads(json.loads(next(x for x in raw_leaf.splitlines() if x.startswith('  param scene '))[len('  param scene '):]))
edited=copy.deepcopy(scene)
next(o for o in edited['objects'] if o['id']=='side_shell_15205_0')['transform']['position'][1]+=.125
session=studio.GraphEditorSession.open(leaf);original=session.semantic_digest
result=session.set_parameter('film','scene',[json.dumps(edited)]);assert result.valid and session.semantic_digest!=original
with tempfile.TemporaryDirectory(dir=args.workdir) as td:
 digest=session.semantic_digest;saved=session.save(Path(td)/'event99-edit.nwgraph')
 session.undo();assert session.semantic_digest==original
 reopened=studio.GraphEditorSession.open(saved);assert reopened.semantic_digest==digest and json.loads(json.loads(next(x for x in reopened.source_text.splitlines() if x.startswith('  param scene '))[len('  param scene '):]))==edited
 editor=dict(edit_undo_save_reopen=True,original=original,edited=digest)
with tempfile.TemporaryDirectory(dir=args.workdir) as work:
 q=Path(work)/'sample';shutil.copytree(p,q);master=q/'debris-village-study.nwgraph';raw=master.read_text()
 assert hashlib.sha256(raw.encode()).hexdigest()==prior['current_master']
 expected=prior['existing_clips'][:7]+[dict(cue='event31_supports',new=prior['proposed_presentation'],local=prior['proposed_local'][0],sources={'graph':prior['linked_child_sha256']})]+prior['existing_clips'][7:]
 assert len(expected)==33 and expected[7]['cue']=='event31_supports' and expected[8]['cue']=='event82'
 olddoc=c.load_graph(master);labels={row['cue']:olddoc.nodes[row['cue']].params['label'][0] for row in expected}
 source=q/'event99-side-shell.nwgraph';source.write_bytes((study/'side-shell.nwgraph').read_bytes());assert sha(source)==historical['side-shell.nwgraph']
 # Source leaf itself has no global post; the original separate one-cue
 # effect receipt is preserved. Proposed partial master omits Post134
 # because the v1 active late roster cannot also span this disjoint cut.
 marker=q/'silent-clock.song.json';m=json.loads(marker.read_text());oldmarker=json.loads(marker.read_text())
 assert m['instruments'][0]['gain']==0 and m['tracks'][0]['notes'][0]['velocity']==0 and m['duration_ticks']==11399073
 m['duration_ticks']+=D;oldmarker['duration_ticks']+=D;assert m==oldmarker
 marker.write_text(json.dumps(m,sort_keys=True));digest=hashlib.sha256(a.compile_to_nwas(m,max_encoded_bytes=nwp.MAX_SECTION_BYTES)).hexdigest()
 raw=raw.replace(prior['current_score'],digest).replace('[10929008,12339202]','[11164040,12574234]')
 node='node event99_side_shell nw.film.clip@1.0.0 frequency=initialization residency=logical\n  param duration 235032\n  param label "Source Crossing 01 [224,240), partial Brown House and road"\n  param local_start 0\n  param production event99-side-shell.nwgraph\n  input previous event31_supports.out\n'
 raw=raw.replace('  input previous event31_supports.out\nnode event83','  input previous event99_side_shell.out\nnode event83')
 raw=raw.replace('node event82 ',node+'node event82 ',1);master.write_text(raw)
 doc=c.load_graph(master);film=comp.read(doc)
 assert len(film.clips)==34 and film.end==11634105 and not film.titles and hashlib.sha256(film.score).hexdigest()==digest
 new=film.clips[8];assert (new.node,new.start,new.end,new.local_start)==('event99_side_shell',3055422,3290454,0)
 assert new.sources['graph']==sha(source) and not film.glare.active_in(new.start,new.end)
 actual=[]
 for i,row in enumerate(expected):
    cue=film.clips[i if i<8 else i+1];assert cue.sources==row['sources'] and cue.local_start==row['local'] and cue.label==labels[row['cue']]
    shift=0 if i<8 else D;assert (cue.start,cue.end)==tuple(x+shift for x in row['new'])
    actual.append(dict(cue=cue.node,label=cue.label,old=row['new'],new=[cue.start,cue.end],local=cue.local_start,sources=cue.sources))
 assert [x.label for x in film.clips if film.glare.active_in(x.start,x.end)]==prior['glare_labels']
 roles={}
 for w,h in [(1920,1080),(2560,1440),(3840,2160)]:
    _,scratch,generated,frame=whole.scene_program(new,8,24,1,render_extent=(w,h),portable_scene=True)
    select=[o for o in frame if o.opcode=='frame.select_cue'];assert len(select)==1 and [v.value for v in select[0].operands]==[3055422,3290454,0]
    assert tuple(s.entry_point for s in generated)==('CSMain','FilmPrepare','FilmRefit')
    roles[str(w)]=dict(scratch=scratch,frame_operations=len(frame),roles={s.entry_point:s.hlsl_sha256 for s in generated})
 detached=json.loads((study/'side-shell-receipt.json').read_text());assert roles['1920']['roles']==detached['role_source'] and roles['1920']['scratch']==detached['scratch']
 assert all(sha(study/name)==digest0 for name,digest0 in historical.items())
 print(json.dumps(dict(gate='private prospective connected composition only; production master remains unmodified; no whole link or time credit',source_parent='724f61231237a9ebbf8b2982e6dcb4c42df88d5b',prior_master=prior['current_master'],prospective_master=hashlib.sha256(master.read_bytes()).hexdigest(),prior_score=prior['current_score'],prospective_score=digest,source_window=[3290454,3525486],proposed_local=[0,D],proposed_presentation=[new.start,new.end],prior_clips=33,prospective_clips=34,prior_source_axis=776,prospective_source_axis=792,prior_end=11399073,prospective_end=film.end,linked_child_sha256=new.sources['graph'],other_children_unchanged=33,existing_clips=actual,glare_labels=prior['glare_labels'],proposed_glare_interval=[11164040,12574234],event99_post134_omitted=True,historical_source_and_effect_sha256=historical,studio=editor,linked_profiles=roles,seconds=time.monotonic()-start),indent=2))
