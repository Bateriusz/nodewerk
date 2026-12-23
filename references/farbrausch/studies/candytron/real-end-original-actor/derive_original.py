"""Reproduce the original finale occurrence (no donor positions or UVs)."""
import argparse
from hashlib import sha256
import struct
from pathlib import Path
import sys
import numpy as np

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'real-end-performer'))
from derive_scene import build as donor_graph, encode, matrix, node, parameter, parameters, recipe, require, source_bytes, transform
from compact import decode, rng_seed, rnd

PAC="9993154e2f07d49efde3d7815d003f6dca05050036d39705446c37283bdc0228"
MESH="c3c4a29cec3938e1b7e06d21c40b44651fdae5c9f8cd9f3c3fce4626442aa803"


def read_exact(path,count,digest):
    require(path.stat().st_size==count,f'different original asset length: {path.name}')
    data=path.read_bytes()
    require(len(data)==count and sha256(data).hexdigest()==digest,f'different original asset: {path.name}')
    return data


def seed_at_finale(pac):
    pc, table, im, _, _, _, var = struct.unpack_from('<7I',pac)
    rows=[]
    while pc<=11608:
        p,op=pc,pac[pc];pc+=1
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
        rows.append((p,op,val))
    offsets={row[0]:row[1:] for row in rows}
    require([offsets[k] for k in range(10307,10312)]==[(0,39<<16),(0,66<<16),(0,256),(0,0),(32,31)],'actual SelectRandom reset')
    require([offsets[k] for k in range(11603,11609)]==[(0,3<<16)]*3+[(0,585),(0,0),(32,27)],
            'actual finale Babe([3,3],0x249,recording)')
    # Exact intervening registered and script call families. None is a
    # PRNG consumer on this release-intro initialization path. In particular
    # the FX calls prepare a chain and do not play it, the two Text calls
    # request GDI masks, and no Perlin/random painting or other Babe occurs.
    roster=[row for row in rows if 10311<row[0]<11608 and row[1] in (0x20,0x21,0x22)]
    wire=b''.join(struct.pack('<IBI',*row) for row in roster)
    require(len(roster)==108 and
            sha256(wire).hexdigest()=='b4c81470159ba5d08bf8b9264edb5ac686701af5abfbf041c6ee4a586fa9e03e',
            'changed ordered packed call roster after seed66')
    state=rng_seed(66)
    # Source Cube(2,2,2,0): 26 vertices, 48 edges and 24 faces.
    for _ in range(26+48+24):
        state,_=rnd(state)
    require(state==0x6de2bacc,'unexpected finale RNG state')
    return state


def srt(v):
    a=np.eye(4)
    a[:3,:3]=np.array(matrix(v[3:6]))*v[:3,None]
    a[3,:3]=v[6:]
    return a


def cage(asset,seed,scale,shift,reference):
    raw,first,faces,base,trans,parent,bidx,w=decode(asset,seed)
    t=[]; skin=[]
    for i in range(len(base)):
        a=srt(trans[i])
        if i:
            require(0<=parent[i]<i,'original ordered parent')
            a=a@t[parent[i]]
        t.append(a)
        inverse=np.eye(4)
        inverse[:3,:3]=np.array(matrix(base[i,3:6])).T/base[i,:3]
        inverse[3,:3]=-base[i,6:]@inverse[:3,:3]
        r=inverse@a
        r[:,2]*=-1
        skin.append(r)
    reps=sorted(set(first))
    remap={v:i for i,v in enumerate(reps)}
    pos=[]; uv=[]
    for j in reps:
        p=np.append(raw[j],1.0)
        v=sum((row/255)*(p@skin[k])[:3] for k,row in zip(bidx[j],w[j],strict=True))
        pos.append((v*scale+shift).tolist())
        uv.append([raw[j][0]*.1,raw[j][1]*.1])
    halfedges=[h for _,r in faces for h in r]
    ix={h:i for i,h in enumerate(halfedges)}
    value=dict(version=2, subdivisions=2,positions=pos,uv0=uv,
               faces=[[[remap[first[v]]]*2 for v in f] for f,_ in faces],
               twins=[ix[h^1] for h in halfedges],creases=[0]*len(halfedges),source_halfedges=halfedges)
    for k in ('faces','twins','creases','source_halfedges'):
        require(value[k]==reference[k],f'independent original topology mismatch in {k}')
    return value


def build(csl,native,pac,mesh):
    base=donor_graph(csl,native)
    owner=node(base,'actor_cage')
    ref=recipe(owner,'recipe')
    asset=read_exact(mesh,12738,MESH)
    state=seed_at_finale(read_exact(pac,74281,PAC))
    # Original finale Transform: uniform 0x19ba, translation (0,0xffff3d8c,0).
    csl_text=source_bytes(csl,'CSL').decode('latin1')
    cue=csl_text.split('  store bunt;',1)[1].split('  store _temp0013;',1)[0]
    placement,=parameters('Transform',cue)
    pose=transform(placement.split(',',1)[1])
    scale=pose['scale'][0]
    shift=np.array(pose['translation'])
    require(pose['scale']==[0x19ba/65536]*3 and
            pose['rotation_turns']==[0,0,0] and
            np.array_equal(shift,np.array([0,-49780,0])/65536),'original actor placement drift')
    real=cage(asset,state,scale,shift,ref)
    # Independent old occurrence: use already accepted start003 bytes only as
    # a numeric negative/control, never as the source of the new vertices.
    ctrl=cage(asset,0x2e35d604,scale,shift,ref)
    euv=float(np.max(np.abs(np.array(ctrl['uv0'])-ref['uv0'])))
    epos=float(np.max(np.abs(np.array(ctrl['positions'])-ref['positions'])))
    delta=float(np.max(np.abs(np.array(real['positions'])-ctrl['positions'])))
    require(euv<6e-7 and epos<9e-5 and delta>5e-3,'occurrence and rounding discrimination')
    return base.replace(owner,parameter(owner,'recipe',encode(real))),dict(seed=f'{state:08x}',old_uv_error=euv,old_pose_error=epos,new_pose_difference=delta)


def check_geometry(graph):
    # Reuse the stock scene decoder and the existing independent sparse CPU
    # projector, not a second render or another whole-master lower.
    from check_scene import compiler, depths_at, project, stock

    fallback=(HERE.parent/'real-end-performer'/'scene.nwgraph').read_text()
    actor_field=lambda txt: parameter(node(txt,'actor_cage'),'recipe','OCCURRENCE')
    require(graph.count(node(graph,'actor_cage'))==1 and
            fallback.count(node(fallback,'actor_cage'))==1 and
            graph.replace(node(graph,'actor_cage'),actor_field(graph))==
            fallback.replace(node(fallback,'actor_cage'),actor_field(fallback)),
            'the occurrence changed a non-actor field')

    def scene(text):
        doc,errors=compiler.parse_graph_text(text,source_name='real-end actor comparison')
        require(doc and not errors,'unreadable stock actor graph')
        return stock.read_scene(doc)

    current,old=scene(graph),scene(fallback)
    phase=32768
    live=project(current,0,phase)
    stale=project(old,0,phase)
    beam=project(current,1,phase)
    require(np.array_equal(beam,project(old,1,phase)),'unmodified beam projected differently')
    require(min(t[:,:,2].min() for t in (live,stale,beam))>current.camera['near'],
            'a sampled actor/beam triangle needs clipping')
    max_xy=float(np.max(np.abs(live[:,:,:2]-stale[:,:,:2])))
    probes=[]
    for winding,ray in ((1,(259.5,292.5)),(-1,(258.5,243.5)),(-1,(251.5,255.5))):
        good,bad=depths_at(live,ray,winding=winding),depths_at(stale,ray,winding=winding)
        require(len(good)==len(bad)>0 and not depths_at(beam,ray,winding=winding),
                'ambiguous interior actor ray or intervening beam')
        probes.append(dict(winding=winding,ray=ray,original=float(good[0]),donor=float(bad[0])))
    require(max_xy>.9 and abs(probes[-1]['original']-probes[-1]['donor'])>.0004,
            'known actor-only ray cannot separate the occurrences')
    return dict(max_projected_delta=max_xy,interior_rays=probes,beam_identical=True)


if __name__=='__main__':
    args=argparse.ArgumentParser(description=__doc__)
    for name in ('csl','genmesh','pac','mesh'):
        args.add_argument(name,type=Path)
    modes=args.add_mutually_exclusive_group()
    modes.add_argument('--emit',action='store_true')
    modes.add_argument('--check-geometry',action='store_true')
    a=args.parse_args()
    graph,controls=build(a.csl,a.genmesh,a.pac,a.mesh)
    if a.emit:
        print(graph,end='')
    else:
        require(graph==(HERE/'scene.nwgraph').read_text(),'original finale graph drift')
        print(controls)
        if a.check_geometry:
            print(check_geometry(graph))
