"""Global42 authentic static actor, same source room, solid and entry viewport."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import struct
import sys
import numpy as np

def load_project(root):
    lib = root/'references/farbrausch/studies/candytron'
    sys.path.insert(0,str(lib/'real-end-original-actor'))
    import derive_original as core
    from nw06_raster_mesh import box
    return lib,core,box

def source_seed(pac, code, box, c):
    pc,table,im,_,_,_,var=struct.unpack_from('<7I',pac)
    rows=[]
    while pc<=19380:
        at,op=pc,pac[pc];pc+=1
        val=None
        if not op:
            val=struct.unpack_from('<i',pac,im)[0];im+=4
        elif op==0x20:
            val=struct.unpack_from('<I',pac,table+8*pac[pc])[0];pc+=1
        elif op in (0x21,0x22,0x23):
            val=int.from_bytes(pac[pc:pc+2],'big');pc+=2
        elif 0x30<=op<0x40:
            val=struct.unpack_from('<H',pac,var)[0];var+=2
        elif 0x40<op<0x80:
            val=struct.unpack_from('<I',pac,table+4*(op-0x40))[0];op=0x20
        rows.append((at,op,val))
    mapping={at:(op,val) for at,op,val in rows}
    c.require(tuple(mapping[k] for k in range(18819,18824))==
              ((0,245<<16),(0,160<<16),(0,0),(0,256),(32,31)),'original Water RNG reset')
    c.require(tuple(mapping[k] for k in range(19375,19381))==
              ((0,19<<16),(0,39<<16),(0,39<<16),(0,0),(0,65536),(32,27)),'exact Global42 Babel occurrence')
    roster=[row for row in rows if 18823<row[0]<19380 and row[1] in (0x20,0x21,0x22)]
    sig=sha256(b''.join(struct.pack('<IBI',*row) for row in roster)).hexdigest()
    c.require(len(roster)==49 and sig=='c5a0d4ac0eebaf24a46322501c0dc95c0e4826779763b677f900e338026b379c',
              'packed initialization roster changed after last reset')
    prior=code.split('  Cube(3,1,3,0);',1)[1].split('  store waterface;',1)[0]
    c.require(prior.count('Subdivide(0x0000.0001,0x0001.0000,2);')==2,'source subdivision on same half slab')
    xform=c.parameters('Transform',prior)[0]
    m=np.array(c.matrix(c.transform(xform.split(',',1)[1])['rotation_turns']))
    select,=c.parameters('SelectCube',prior)
    c.require(select.startswith('[0x0000.0000,0x0000.fff0,0x0000.0000],[0x0001.0000,0x0001.0000,0x0001.0000]'),
              'actual source select plane and volume')
    cube=box((3,1,3)); pts=np.array(cube.positions)@m
    signed=pts[:,1]+1-0xfff0/65536
    c.require(np.min(np.abs(signed))>.16,'half slab classification too close to old floating point')
    inside=np.all(np.abs(pts-[0,0xfff0/65536,0])<=1.,axis=1)
    faces=[i for i in range(len(cube.faces)) if all(inside[v] for v in cube.corners(i))]
    es=[h for i in faces for h in cube.loop(cube.faces[i]['e'])]
    edges=len(set(h//2 for h in es))
    boundary=sum(h^1 not in set(es) for h in es)
    live=len({cube.get(h,'v') for h in es})
    c.require(len(faces)==11 and boundary==8 and edges==26 and live==16,'source selected disk witness')
    nv,ne,nf=len(cube.positions),len(cube.edges),len(cube.faces)
    f,b=len(faces),boundary
    counts=[]
    for _ in range(4):
        e=(4*f+b)//2;v=e-f+1
        nv+=v+e+f  # retained previous rows, plus even copies, edge centers, face centers
        ne+=e+4*f;nf+=3*f;f*=4;b*=2
        counts.append((nv,ne,nf))
    c.require(counts==[(85,130,63),(278,402,195),(1015,1474,723),(3896,5730,2835)],
              'source masks preserved across four partial subdivisions')
    seed=c.rng_seed(160)
    for _ in range(nv+ne+nf): seed,_=c.rnd(seed)
    c.require(seed==0x698ede7a,'water allocation count changed this occurrence entry state')
    return seed,sig,len(roster),counts

def construct(args):
    lib,c,box=load_project(args.root)
    old=(lib/'blau-raum-fx1-entry-ensemble'/'entry.nwgraph').read_text()
    code=c.source_bytes(args.csl,'CSL').decode('latin1')
    pac=c.read_exact(args.pac,74281,c.PAC)
    seed,sig,count,counts=source_seed(pac,code,box,c)
    original=c.read_exact(args.mesh,12738,c.MESH)
    compact=c.read_exact(lib/'real-end-original-actor'/'compact.py',9330,
        '7786ddd3d6821618bb0429a615d7c79f630fd401af8423dfc388d1807bf96e55').decode()
    c.require(compact.count('trans[own,axis]=keys[3]')==1,'fixed key-3 decoder changed')
    scope={}
    exec(compile(compact.replace('trans[own,axis]=keys[3]','trans[own,axis]=keys[39]'),'<fixed-key-39>','exec'),scope)
    prior=c.decode
    try:
        # Keep identical source-canonical topology/halfedge order, adapting
        # only the original source key and this occurrence's RNG entry state.
        c.decode=scope['decode']
        shot=code.split('  store water;',1)[1].split('  store blau_raum_fx1;',1)[0]
        rep=shot.split('  store _temp0058;',1)[0]
        transform,=c.parameters('Transform',rep)
        t=c.transform(transform.split(',',1)[1])
        c.require(t['rotation_turns']==[0,0,0] and t['scale']==[0x3afd/65536]*3,'authentic pre-subdivision transform')
        fallback=(lib/'real-end-original-actor'/'scene.nwgraph').read_text()
        exact_shape=c.recipe(c.node(fallback,'actor_cage'),'recipe')
        cage=c.cage(original,seed,t['scale'][0],np.array(t['translation']),exact_shape)
    finally:
        c.decode=prior
    placed=shot.split('  load _temp0058;',1)[1].split('  LightScene(',1)[0]
    stage,=map(c.transform,c.parameters('TransScene',placed))
    c.require('load blue_room_babe_mat_static;' in rep and 'Subdivide(0x0000.0000,0x0001.0000,2);' in rep,'pass owner and actual subdivisions')
    holder='\n\n'.join([
        'node actor_cage nw.mesh.indexed_cage@2.0.0 frequency=initialization residency=logical\n'
            +'  param recipe '+c.encode(cage),
        'node actor_mesh nw.residency.generate_mesh@1.0.0 frequency=initialization residency=gpu\n  input mesh actor_cage.out',
        'node actor_pose nw.scene.affine@7.0.0 frequency=initialization residency=cpu\n'
            +'  param transforms '+c.encode(dict(stages=[stage]))+'\n  input parent common.out',
        'node actor_scene nw.residency.generate_instances@1.0.0 frequency=initialization residency=gpu\n  input scene actor_pose.out',
    ])
    view=c.node(old,'viewport')
    new=c.parameter(view,'draw_groups',c.encode(dict(version=1,prototype_ids=[0,1,2])))
    new=re.sub(r'(?m)^  input (mesh|material|scene)_([01]) ',lambda q:'  input '+q[1]+'_'+str(int(q[2])+1)+' ',new)
    new=new.replace('  input mesh_1 ', '  input mesh_0 actor_mesh.out\n  input material_0 object_smooth.out\n  input scene_0 actor_scene.out\n  input mesh_1 ',1)
    graph=old.replace(view,holder+'\n\n'+new)
    graph+='layout actor_cage 20 1100\nlayout actor_mesh 300 1100\nlayout actor_pose 580 1100\nlayout actor_scene 860 1100\n'
    return graph,dict(state=f'{seed:08x}',roster_sha256=sig,roster_count=count,water_rows=counts,pose=39)

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    for x in ('root','csl','pac','mesh'):a.add_argument(x,type=Path)
    a.add_argument('--emit',action='store_true')
    a=a.parse_args()
    graph,controls=construct(a)
    if a.emit:print(graph,end='')
    else:
        if graph!=Path(__file__).with_name('entry.nwgraph').read_text():raise ValueError('editable actor differs from source reconstruction')
        print(json.dumps(controls))
