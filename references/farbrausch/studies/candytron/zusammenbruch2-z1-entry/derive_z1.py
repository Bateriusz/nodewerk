"""One original Global38 actor at beat 248, retaining room/pillow/post owners."""
from hashlib import sha256
from pathlib import Path
import json, re, struct, sys
import numpy as np

Q=65536


def need(ok,msg):
    if not ok: raise ValueError(msg)


def packed_seed(pac,core):
    pc,tab,im,_,_,_,var=struct.unpack_from('<7I',pac)
    rows={}
    while pc<=17266:
        at,op=pc,pac[pc];pc+=1
        v=None
        if not op:v=struct.unpack_from('<i',pac,im)[0];im+=4
        elif op==32:v=struct.unpack_from('<I',pac,tab+8*pac[pc])[0];pc+=1
        elif op in (33,34,35):v=int.from_bytes(pac[pc:pc+2],'big');pc+=2
        elif 48<=op<64:v=struct.unpack_from('<H',pac,var)[0];var+=2
        elif 64<op<128:v=struct.unpack_from('<I',pac,tab+4*(op-64))[0];op=32
        rows[at]=op,v
    for a,z,fields in ((17015,17019,(24<<16,123<<16,512,0,31)),(17261,17266,(19<<16,11<<16,15<<16,0,0,27))):
        need(tuple(rows[i] for i in range(a,z+1))==tuple((0,q) for q in fields[:-1])+((32,fields[-1]),), 'packed Bday reset and z1 original start')
    roster=[(at,*r) for at,r in rows.items() if 17019<at<17266 and r[0] in (32,33,34)]
    digest=sha256(b''.join(struct.pack('<IBI',*r) for r in roster)).hexdigest()
    need(len(roster)==22 and digest=='b1927eef8aedfb98a9f051cf85ef21c7ae62709972f97c918eb8004d7752e8ad',
         'intervening deterministic source Bday calls changed')
    st=core.rng_seed(123)
    for _ in range(606+1172+586): st,_=core.rnd(st)
    need(st==0x7d5cf4d0,'exact original 29-step Bday topology RNG skip')
    return st,dict(calls=roster,sha256=digest)


def build(root,csl,pac,mesh):
    study=root/'references/farbrausch/studies/candytron'
    sys.path[:0]=[str(root/'tools'),str(study/'real-end-original-actor')]
    import derive_original as c
    original=c.source_bytes(csl,'CSL').decode('latin1')
    source=original.split('  store bday;',1)[1].split('  store z1;',1)[0]
    owner=original.split('  store zusammenbruch;',1)[1].split('  store zusammenbruch2;',1)[0]
    phase=0x2a00
    need('Babe("babe.mesh",19,[11,15],0x0000.0000,0);' in source and
         '  load blue_room_babe_mat;\n  MeshMaterial(1,0x0000.0000);' in source and
         'Subdivide(0x0000.0000,0x0001.0000,1);' in source and
         'load z1;\n  TransScene' in owner and
         '  load Spline_77; zusammenbruch2_babe_walk.parameter = zusammenbruch2_babe_walk.parameter + SplineCalc1(time);' in original and
         'SplineKey1(0x0000.0000,0x0000.2a00);' in original.split('  store Spline_76;',1)[1].split('  store Spline_77;',1)[0],
         'exact z1 source pose, material and separately reused scene')
    initial,=map(c.transform,c.parameters('TransScene',source))
    attached=c.transform(c.parameters('TransScene',owner)[0])
    xform,=c.parameters('Transform',source); xform=c.transform(xform.split(',',1)[1]);need(xform['rotation_turns']==[0,0,0] and xform['scale']==[0x3afd/Q]*3,'exact source z1 model transform')
    seed,roster=packed_seed(c.read_exact(pac,74281,c.PAC),c)
    data=c.read_exact(mesh,12738,c.MESH)
    ref=(study/'real-end-original-actor'/'scene.nwgraph').read_text(); topo=c.recipe(c.node(ref,'actor_cage'),'recipe')
    compact=c.read_exact(study/'real-end-original-actor'/'compact.py',9330,'7786ddd3d6821618bb0429a615d7c79f630fd401af8423dfc388d1807bf96e55').decode()
    needle='trans[own,axis]=keys[3]';need(compact.count(needle)==1,'fixed key source reader changed')
    scope={}; value=(11*1024)+(15-11)*phase//64
    need((value//1024,value%1024)==(11,672),'actual original callback key phase')
    exec(compile(compact.replace(needle,'trans[own,axis]=keys[11]+(keys[12]-keys[11])*(672/1024)'),'<true-z1-entry>', 'exec'),scope)
    olddecode=c.decode
    try:
        c.decode=scope['decode']; pose=c.cage(data,seed,xform['scale'][0],np.array(xform['translation']),topo)
    finally: c.decode=olddecode
    pose['subdivisions']=1
    baseline=(study/'zusammenbruch2'/'room-and-pillow.nwgraph').read_text()
    need(sha256(baseline.encode()).hexdigest()=='117f868243f7ef15c7451a523e5328ebdc83d516447186ca8651252afd7732d3','original admitted room and pillow evidence changed')
    donor=(root/'samples/candytron/water.nwgraph').read_text()
    need(sha256(donor.encode()).hexdigest()=='dcfa6801409c6275c0a4526c271ca2fd32770488e87cc29adc9451f701db8cbe',
         'same original Water material source graph changed; verify historical pinned base')
    water=original.split('  Babe("babe.mesh",3,[6,8],0x0000.0000,0);',1)[1].split('  store _temp0052;',1)[0]
    need('  load blue_room_babe_mat;\n  MeshMaterial(1,0x0000.0000);' in water,'the donor binds the exact same original material global, not an approximation substitute')
    camera=c.recipe(c.node(baseline,'camera'),'recipe'); win,=camera['windows']
    tick=win['master_begin']; beat=(tick*147//160)*Q//20045
    need(tick==5410787 and beat==win['cut_begin_q16']==248*Q and ((((beat+1)*20045+Q-1)//Q)*160+146)//147==tick+1,
         'one actual tick using original beat-clock threshold, not a held placement across the cut')
    camera['windows']=[{**win,'local_end':1,'cut_end_q16':beat+1}]
    text=baseline.replace(c.node(baseline,'camera'),c.parameter(c.node(baseline,'camera'),'recipe',c.encode(camera)))
    holder=[
        'node z1_cage nw.mesh.indexed_cage@2.0.0 frequency=initialization residency=logical\n  param recipe '+c.encode(pose),
        'node z1_mesh nw.residency.generate_mesh@1.0.0 frequency=initialization residency=gpu\n  input mesh z1_cage.out',
        'node z1_scene_source nw.scene.affine@7.0.0 frequency=initialization residency=cpu\n  param transforms '+c.encode(dict(stages=[initial,attached]))+'\n  input parent common.out',
        'node z1_scene nw.residency.generate_instances@1.0.0 frequency=initialization residency=gpu\n  input scene z1_scene_source.out',
    ]
    names=('actor_pass0','actor_pass1','actor_pass0_image','actor_pass1_image','actor_pass0_texture','actor_pass1_texture')
    holder.extend(c.node(donor,name).replace('actor_pass','z1_pass').strip() for name in names)
    view=c.node(baseline,'viewport'); new=c.parameter(view,'draw_groups',c.encode(dict(version=1,prototype_ids=[0,1,2])))
    new=c.parameter(new,'duration_ticks','1')
    new=re.sub(r'(?m)^  input (mesh|material|scene)_([01]) ',lambda m:'  input '+m[1]+'_'+str(int(m[2])+1)+' ',new)
    new=new.replace('  input mesh_1 ', '  input mesh_0 z1_mesh.out\n  input material_0 z1_pass1.out\n  input scene_0 z1_scene.out\n  input mesh_1 ',1)
    text=text.replace(view,'\n\n'.join(holder)+'\n\n'+new)
    text+='\n'+'\n'.join(f'layout {key} {20+(i%4)*290} {2360+(i//4)*170}' for i,key in enumerate(
             ('z1_cage','z1_mesh','z1_scene_source','z1_scene',*(s.replace('actor_pass','z1_pass') for s in names))))+'\n'
    return text,dict(rng_entry=f'{seed:08x}',pose=[11,12,672,1024],clock_start=tick,clock_length=1,
                     status='detached entry only',source_roster=roster)


if __name__=='__main__':
    root,csl,pac,mesh,out=(Path(p).resolve() for p in sys.argv[1:]);s,m=build(root,csl,pac,mesh)
    (out/'z1-ensemble-entry.nwgraph').write_text(s);(out/'source.json').write_text(json.dumps(m,indent=2,sort_keys=True)+'\n')
    print(len(s),sha256(s.encode()).hexdigest(),m['rng_entry'],m['pose'],m['source_roster']['sha256'])
