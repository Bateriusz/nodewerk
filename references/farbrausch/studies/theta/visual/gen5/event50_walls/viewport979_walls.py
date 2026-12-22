"""One exact source-reachable wall family; detached retained-v2 authoring sidecar."""
import importlib.util
import json
import math
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
import struct
import sys

from framecolor_contract import need, pinned, source_functions

IDENTITY=[1,1,1,0,0,0,0,0,0]
OPCODES={
    57868:0xd0,118876:0x81,118984:0x81,119232:0x96,119316:0x96,
    120368:0x92,121660:0x95,121848:0xc1,121904:0xc3,121996:0xf0,
    124196:0xe6,124268:0xeb,
}


def source(inp):
    raw=pinned(inp/'theta_final.k','abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48')
    gen5=pinned(inp/'gen5_source_inputs.py','0a10a8721ddc1495ea6e7299bc17fad33e0f0705dad12faef259a963bc4a0666')
    read=source_functions('stock_gen5_walls',gen5,{'string'},struct=struct).string
    def op(at):
        h=struct.unpack_from('<13I',raw,at)
        need(h[0]==OPCODES[at] and h[7]==h[8]==0,'unexpected source operator')
        name,p=read(raw,at+52); links=[]
        for _ in range((h[6]>>12)&15):
            token,p=read(raw,p); links.append(token)
        return h,name,links,struct.unpack_from(f'<{h[6]&255}I',raw,p)
    rows={at:op(at) for at in OPCODES}
    def edge(a,b):
        x,y=rows[a][0],rows[b][0]
        need(x[5]==y[5] and x[3]+1==y[3] and max(x[2],y[2])<min(x[2]+x[4],y[2]+y[4]),
             f'not an adjacent connected source edge: {a}→{b}')
    edges=((118876,119316),(118984,119232),(119316,120368),(119232,120368),
           (120368,121660),(121660,121848),(121848,121904),(121904,121996),
           (121996,124196),(124196,124268))
    for a,b in edges: edge(a,b)
    need(rows[119316][0][2]<rows[119232][0][2],'source Mesh_Add order')
    _,material,texture_links,matwords=rows[57868]
    need(material=='mat.BWCityRectFB','wrong material owner')
    for at in (119316,119232):
        need(rows[at][2:] == ([material],(0,0)),'material must own every box face, pass 0')
    step=rows[121660][3]
    need(step[:9]==(0x3f800000,0x3f800000,0x3f800000,0,0x3f000000,0,0,0,0)
         and step[9:]==(2,0,0,0,0,0,0,0),'not the two-copy half-turn Mesh_Multiply')
    need(rows[121904][3]==(0x3f800000,)*3+(0,)*6,'unexpected parent transform')
    need(struct.unpack_from('<3I',raw,243992)==(991,288<<16,320<<16),'unexpected Event50')
    full=[]
    for at in (118876,118984):
        words=rows[at][3]
        need(words[:4]==(1,1,1,15),'unexpected primitive fields')
        full.append({'id':at-118876,'kind':'box','tessellation':list(words[:3]),'flags':words[3],
                     'srt':list(struct.unpack('<9f',struct.pack('<9I',*words[4:])))})
    normalized=[]
    for p in full:
        q=dict(p)
        q['srt']=[*map(lambda n:n/16,p['srt'][:3]),*p['srt'][3:6],*map(lambda n:n/16,p['srt'][6:])]
        normalized.append(q)
    uv=dict(op='uv_srt',mask=0,srt=[16,16,16,0,0,0,0,0,0])
    flip=dict(op='position_srt',mask=0,srt=[-1,1,-1,0,0,0,0,0,0])
    # Deliberately use local material ID 0, with explicit non-renderable binding below.
    recipe={'version':2,'prototypes':normalized,
            'placements':[{'prototype':p['id'],'material':0,'source_pass':0,
                           'steps':[uv]+([flip] if turn else [])}
                          for turn in (0,1) for p in full],
            'transform':IDENTITY}
    return {'event':50,'viewport':979,'source_unit_divisor':16,
            'handedness':'source (bind the one X reflection later with winding)',
            'source_material':{'local_id':0,'record':57868,'name':material,'declared_inputs':texture_links,
                               'flags':matwords[0],'editable_render_binding':'unresolved; no fallback'},
            'reachable_edges':edges,'assembly':recipe},full


def stock(inp):
    hashes={
        'nw06_raster.py':'4bcbaece3d74353617ff04a2ea56320211be1b68182ef33cce08f252735dfea0',
        'nw06_raster_mesh.py':'ac0064df77acab420cef3e031e86eb876a3b3e2f5c0226b6a33014a43406a316',
        'nw06_retained.py':'7c505bfd9a5ec2fd519daa3bffbc930e57a48caf4c2ce3ed38b55282ff5ad0eb',
        'nw06_retained_mesh.py':'c38a621bb896fc69ceefae75006d29a356e83e08dfe3001a9d7715b9b56db002',
        'nw06_retained_contract.py':'3ac9773ca87e393d70916048885deffd2fb5abf82bbdc9882f32c13e291189b0',
    }
    raw={n:pinned(inp/n,h) for n,h in hashes.items()}
    raster=source_functions('stock_raster_subset',raw['nw06_raster.py'],
                            {'object_exact','integer','f32','vector','rotation','fail'},math=math,struct=struct)
    raster_mesh_spec=importlib.util.spec_from_file_location('stock_raster_mesh_scope',inp/'nw06_raster_mesh.py')
    rm=importlib.util.module_from_spec(raster_mesh_spec)
    sys.modules[rm.__name__]=rm
    raster_mesh_spec.loader.exec_module(rm)
    contract=source_functions('stock_retained_contract_subset',raw['nw06_retained_contract.py'],
                              {'MAX_V2_PLACEMENTS','MAX_PLACEMENTS','MAX_PROTOTYPES'})
    fn=source_functions('stock_retained_subset',raw['nw06_retained.py'],
                         {'assembly','primitive','steps','_srt','_list','fail'},contract=contract,
                         **{n:getattr(raster,n) for n in ('object_exact','integer','f32','vector')})
    mesh=source_functions('stock_retained_mesh_subset',raw['nw06_retained_mesh.py'],
                           {'assembly_faces','assembly_ranges','apply_steps','primitive_faces','Face','srt','_cube_uv'},
                           dataclass=dataclass,math=math,rotation=raster.rotation,defaultdict=defaultdict,
                           **{n:getattr(rm,n) for n in ('box','grid','add','sub','mul','dot','cross')})
    return fn,mesh


def verify(asset,full,fn,mesh):
    recipe=fn.assembly(asset['assembly'],version=2)
    faces=mesh.assembly_faces(recipe,triangle_limit=48)
    grouped=defaultdict(dict)
    for mat, inst, face in faces:
        need(mat==0 and len(face.positions)==4 and face.source_face not in grouped[inst],
             'wrong source material, face, or order')
        grouped[inst][face.source_face]=face
    need(sorted(grouped)==[0,1,2,3],'missing placement')
    for inst,sub in grouped.items():
        reference=mesh.primitive_faces(full[inst%2])
        for f in reference:
            a=sub[f.source_face]
            mx=-1 if inst>=2 else 1
            points=tuple((mx*x/16,y/16,mx*z/16) for x,y,z in f.positions)
            need(a.positions==points,'normalized position or half-turn mismatch')
            need(a.uv==f.uv,'source wrapped UV continuity changed')
    ranges, triangles=mesh.assembly_ranges(recipe,[0],faces)
    need(len(ranges)==1 and ranges[0]['index_count']==144 and len(triangles)==48,
         'wrong retained range')
    uvmax=[max(p[0] for f in group.values() for p in f.uv) for group in grouped.values()]
    need(uvmax==[400.,496.,400.,496.],'wrapped UV dimensions changed')
    return {'placements':4,'faces':24,'triangles':48,'vertices_before_triangulation':96,
            'source_uv_max_u':uvmax,'indices':144,'named_material':'mat.BWCityRectFB'}

def negative(asset,full,fn,mesh):
    cases=('missing_repeat','uv_divide_wrong','wrong_half_turn','foreign_material')
    for what in cases:
        a=deepcopy(asset); p=a['assembly']['placements']
        if what=='missing_repeat': p.pop()
        if what=='uv_divide_wrong': p[0]['steps'].pop(0)
        if what=='wrong_half_turn': p[2]['steps'].pop(1)
        if what=='foreign_material': p[0]['material']=1
        refused=False
        try:
            verify(a,full,fn,mesh)
        except ValueError:
            refused=True
        need(refused,'did not refuse '+what)
    return cases


if __name__=='__main__':
    directory=Path(sys.argv[1])
    asset,full=source(directory)
    fn,mesh=stock(directory)
    outcome=verify(asset,full,fn,mesh)
    outcome['rejected']=negative(asset,full,fn,mesh)
    print(json.dumps(outcome,sort_keys=True))
    with Path(sys.argv[2]).open('x') as out:
        json.dump(asset,out,sort_keys=True,separators=(',',':'),allow_nan=False);out.write('\n')
