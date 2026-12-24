"""Reproduce the existing Water key-7 leaf with its original occurrence's cage."""
import argparse,hashlib,json,math,struct,sys
from pathlib import Path
import numpy as np


def derive(root,baseline,csl,pac,mesh):
    sys.path.insert(0,str(root/'references/farbrausch/studies/candytron/real-end-original-actor'))
    import derive_original as core
    from nw06_indexed_cage import _subdivide as subdivide,read as read_cage
    from nw06_raster_mesh import box
    before=core.read_exact(baseline,194604,'2a2e40cd1c439850b4c8d0129011360912a4343b4545f5705d9e412f0e873e8a').decode()
    source=core.source_bytes(csl,'CSL').decode('latin1')
    pac=core.read_exact(pac,74281,core.PAC)
    # Calculate native face order using already trusted source-ordered
    # subdivision. Separately count logical/native allocations, not vertices
    # reachable from connectivity after the source stores duplicate even rows.
    model=box((1,2,2))
    rays=[h for f in model.faces for h in model.loop(f['e'])]
    index={h:i for i,h in enumerate(rays)}
    recipe=dict(version=2,subdivisions=1,positions=model.positions,uv0=[p[:2] for p in model.positions],
                faces=[[[v,v] for v in model.corners(i)] for i in range(len(model.faces))],
                twins=[index[h^1] for h in rays],creases=[0]*len(rays),source_halfedges=rays)
    subdivided=subdivide(read_cage(json.dumps(recipe),version=2))
    seed=core.rng_seed(74)
    for _ in range(84+128):seed,_=core.rnd(seed)
    selected=set()
    for f in range(64):
        seed,w=core.rnd(seed)
        if w>>24<=18:selected.add(f)
    c=subdivided.topology; order=subdivided.source_order.faces
    boundary=sum(order[c.face_of[h]] in selected and order[c.face_of[t]] not in selected for h,t in enumerate(c.twin))
    core.require(selected=={12,14,16,35,52} and boundary==18,'original cap selection from independent source ranks')
    old=(84+29*boundary,128+58*boundary,64+29*boundary)
    core.require(old==(606,1172,586),'native mode0 boundary ring does not change number of caps')
    packed_r,tab,im,_,_,_,var=struct.unpack_from('<7I',pac)
    rows=[]
    while packed_r<=18423:
        at,op=packed_r,pac[packed_r];packed_r+=1
        val=None
        if not op:
            val=struct.unpack_from('<i',pac,im)[0];im+=4
        elif op==32:
            val=struct.unpack_from('<I',pac,tab+8*pac[packed_r])[0];packed_r+=1
        elif op in (33,34,35):
            val=int.from_bytes(pac[packed_r:packed_r+2],'big');packed_r+=2
        elif 48<=op<64:
            val=struct.unpack_from('<H',pac,var)[0];var+=2
        elif 64<op<128:
            val=struct.unpack_from('<I',pac,tab+4*(op-64))[0];op=32
        rows.append((at,op,val))
    mapping={at:(op,val) for at,op,val in rows}
    for lo,hi,values in ((16983,16987,(18<<16,74<<16,256,0,31)),
                         (17015,17019,(24<<16,123<<16,512,0,31)),
                         (17261,17266,(19<<16,11<<16,15<<16,0,0,27)),
                         (18418,18423,(3<<16,6<<16,8<<16,0,0,27))):
        core.require(tuple(mapping[i] for i in range(lo,hi+1))==tuple((0,q) for q in values[:-1])+((32,values[-1]),),
                     'original packed Water initialization or intervening Bday changed')
    roster=[row for row in rows if 17019<row[0]<18423 and row[1] in (32,33,34)]
    sig=hashlib.sha256(b''.join(struct.pack('<IBI',*row) for row in roster)).hexdigest()
    core.require(len(roster)==97 and sig=='3f19321cd008ffeb443d1a35b80e91f9f6f7144ed9b97b82b9ab20f48b24285b',
                 'exact packed call order after seed123')
    seed=core.rng_seed(123)
    for _ in range(sum(old)):seed,_=core.rnd(seed)
    core.require(seed==0x7d5cf4d0,'pre-Bday decode')
    for _ in range(1593):seed,_=core.rnd(seed)
    core.require(seed==0x7600b73a,'authentic Water Babe entry')
    wanted=source.split('  Babe("babe.mesh",3,[6,8],0x0000.0000,0);',1)[1].split('  store _temp0052;',1)[0]
    transform,=core.parameters('Transform',wanted)
    actor=core.transform(transform.split(',',1)[1])
    s=actor['scale'][0]
    core.require(actor['scale']==[0x3afd/65536]*3 and 'Subdivide(0x0000.0000,0x0001.0000,1);' in wanted,
                 'preserve source Water cage subdivision and actual preplacement')
    geo=core.read_exact(mesh,12738,core.MESH)
    key3=core.read_exact(Path(core.__file__).with_name('compact.py'),9330,
                         '7786ddd3d6821618bb0429a615d7c79f630fd401af8423dfc388d1807bf96e55').decode()
    core.require(key3.count('trans[own,axis]=keys[3]')==1,'fixed reviewed original decoder changed')
    adapted={}
    exec(compile(key3.replace('trans[own,axis]=keys[3]','trans[own,axis]=keys[7]'),'<authentic-middle-key>','exec'),adapted)
    line=core.node(before,'actor_cage')
    old_shape=core.recipe(line,'recipe')
    native=core.decode
    try:
        core.decode=adapted['decode']
        cage=core.cage(geo,seed,s,np.zeros(3),old_shape)
    finally:
        core.decode=native
    cage['subdivisions']=1
    cage['positions']=(np.array(cage['positions'])@np.array(core.matrix(actor['rotation_turns']))+actor['translation']).tolist()
    shape_delta=float(np.max(np.abs(np.array(cage['positions'])-old_shape['positions'])))
    uv_delta=float(np.max(np.abs(np.array(cage['uv0'])-old_shape['uv0'])))
    core.require(shape_delta>1e-4 and uv_delta>1e-4,'the true occurrence is not the previous Rotate Josie donor')
    result=before.replace(line,core.parameter(line,'recipe',core.encode(cage)))
    water=source.split('  Babe("babe.mesh",3,[6,8],0x0000.0000,0);',1)[1].split('  store water;',1)[0]
    view,=core.parameters('Viewport',water)
    from check_room import words
    fields=words(view)
    core.require(fields[:6]==[0,0,-621057,0,-41920,0] and ',4,2,' in view,
                 'must preserve the actual fixed look-at Viewport')
    camera=core.node(before,'camera')
    values=core.recipe(camera,'recipe')
    need=-round(math.atan2(fields[4]-fields[1],fields[5]-fields[2])*65536)
    core.require(values['euler_radians']['base_q16']==[need,0,0] and
                 values['position']['base_q16']==[0,0,-155264] and need==4417,
                 'unexpected legacy extra quartering or look-at basis')
    values['position']['base_q16']=fields[:3]
    result=result.replace(camera,core.parameter(camera,'recipe',core.encode(values)))
    return result,dict(eye_q16=fields[:3],target_q16=fields[3:6],euler_pitch_q16=need,state=f'{seed:08x}',draw_count=sum(old)+1593,border=boundary,
                       native_rows=old, packed_roster=sig,pose_position_delta=shape_delta,uv_delta=uv_delta)


if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    for x in ('root','baseline','csl','pac','mesh'):a.add_argument(x,type=Path)
    a.add_argument('--emit',action='store_true')
    a=a.parse_args(); graph,result=derive(a.root,a.baseline,a.csl,a.pac,a.mesh)
    print(graph if a.emit else json.dumps(result),end='' if a.emit else '\n')
