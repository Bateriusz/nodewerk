"""Derive the two original Global blau_raum_fx9 carriers (silence, stock Render11)."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import struct
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[4]
BASE=HERE.parent
sys.path[:0]=[str(BASE/'zusammenbruch1'),str(BASE/'sprung-room'),str(BASE/'real-end-beam-post'),str(ROOT/'tools')]
from check_collapsed_room import (Q, encode, matrix, node, parameter, parameters, require, source_bytes, tick, transform, words)
from check_room import field
from derive_post import crash_rects
import nw06_raster_generated as gen
import nw06_raster_mesh as mesh

DONOR='2979bbdd4822af0ec02661d13f4097d5c4cfb54bd7e9e352c641f1ac5bece91b'


def compact_boxes(tess, scale, repeats):
    box=mesh.box(tess)
    frames=list(gen.read_bank(dict(steps=list(reversed(repeats))), 'pinned source repeats').matrices())
    counter=len(box.positions)
    faces=[box.corners(f) for f in range(len(box.faces))]
    require(len(frames)==72 and len(faces)==10 and counter==12, 'original authored carrier topology')
    positions, rings, twins, halfedges=[],[],[],[]
    # The repeat tree is static. Consolidate only its prototype geometry: each
    # owner keeps its own editable source transform and exact phase curve.
    for frame in frames:
        base=len(positions)
        positions.extend([list(gen.transform(tuple(a*b for a,b in zip(p,scale,strict=True)),frame)) for p in box.positions])
        corners=[]
        # Preserve F order and winding. QuadMesh's rank seam gives each paired
        # halfedge its original consecutive even/odd identity inside the box.
        for f, verts in enumerate(faces):
            cycle=list(box.loop(box.faces[f]['e']))
            require(len(cycle)==4 and tuple(box.get(h,'v') for h in cycle)==verts, 'source face walk')
            rings.append([[base+i,0] for i in verts]); corners.extend(cycle)
        rows={h:i for i,h in enumerate(corners)}
        require(set(rows)==set(range(40)), 'ordered reciprocal edge bank')
        offset=len(halfedges)
        twins.extend(offset+rows[h^1] for h in corners)
        halfedges.extend(offset+h for h in corners)
    return dict(version=2, subdivisions=1, positions=positions, uv0=[[.5,.5]], faces=rings,
                twins=twins, creases=[7]*len(twins), source_halfedges=halfedges),frames,box


def derive(src):
    cut=re.search(r't0=(0x00b3\.7000);t1=(0x00b8\.0000);[^\n]*\n  \{([^}]+)}',src)
    lo,hi=words(cut[1]+','+cut[2]); start,stop=tick(lo),tick(hi)
    require('load blau_raum_fx9; RenderChain();' in cut[3], 'source half-open route')
    clock=dict(clock=dict(numerator=147,denominator=160,samples_per_beat=20045),
              windows=[dict(local_begin=0,local_end=stop-start,master_begin=start,cut_begin_q16=lo,cut_end_q16=hi)])
    original=(ROOT/'samples/candytron/rotate_josie_fx.nwgraph').read_bytes()
    require(sha256(original).hexdigest()==DONOR,'reviewed same-owner carrier donor')
    donor=original.decode()
    branch=src.split('  store blau_raum2;',1)[1].split('  store daten;',1)[0]
    require('Cube(1,2,1,0);' in branch and 'Subdivide(0x0000.0000,0x0000.c7b6,0);' in branch
            and 'MatBase(1,17152,5,0,#ffff8080);' in branch and 'MatTexture(1,0,2055);' in branch,
            'source cube topology, zero normals and unlit smooth material')
    base=words(parameters('Transform',branch)[0]); require(base[:1]+base[4:]==[0]*7,'source mesh scale only')
    scale=[q/Q for q in base[1:4]]
    source_repeat=parameters('Multiply',branch)
    repeats=[dict(copies=int(q.rsplit(',',1)[1]),stage=transform(q.rsplit(',',1)[0])) for q in source_repeat]
    check=json.loads(json.loads(re.search(r'^  param recipe (.+)$',node(donor,'carrier_repeat'),re.M)[1]))
    require(check==dict(steps=list(reversed(repeats))), 'same exact source repeat transforms as donor')
    cage,frames,box=compact_boxes((1,2,1),scale,repeats)
    n={'cage':f'node cage nw.mesh.indexed_cage@2.0.0 frequency=initialization residency=logical\n  param recipe {encode(cage)}',
       'carrier_mesh':'node carrier_mesh nw.residency.generate_mesh@1.0.0 frequency=initialization residency=gpu\n  input mesh cage.out',
       **{k:node(donor,k) for k in ('carrier_pass1','carrier_pass1_image','carrier_pass1_texture')}}
    # Original generated box normals are zero; unit-normal cage normals are
    # unused by mask 0, and fixed UV (.5,.5) preserves original texgen basis.
    for k,v in (('coordinates','uv0'),('uv_scale','1 1 1'),('uv_translation','0 0 0')):
        n['carrier_pass1']=parameter(n['carrier_pass1'],k,v)
    owner=src.split('  store daten;',1)[1].split('  store blau_raum_fx9;',1)[0]
    loc=re.findall(r'load daten;\s*TransScene\(([^;]+)\);\s*LabelScene\(([45])\);',owner)
    require([x[1] for x in loc]==['4','5'],'actual two independently ordered data groups')
    parent=transform(re.search(r'AddScene\(\);\s*TransScene\(([^;]+)\);\s*AddScene\(\);\s*TransScene\([^;]+\);\s*Viewport',owner)[1])
    common=transform(re.search(r'TransScene\(([^;]+)\);\s*Viewport',owner)[1])
    require(common['scale']==[1,1,1] and common['rotation_turns']==[0,0,0], 'source common only translates')
    def affine(name,stages,extra,input_port=''):
        return f'node {name} nw.scene.affine@7.0.0 frequency=initialization residency=cpu\n  param transforms {encode(dict(stages=stages,**extra))}'+input_port
    n['parents']=affine('parents',[parent,common],{})
    curves=[]
    for i,((fields,label),spline) in enumerate(zip(loc,(73,74),strict=True)):
        prop=f'blau_raum_fx9_daten{i+1}'
        stmt=f'load Spline_{spline}; {prop}.translate = {prop}.translate + SplineCalc3(time);'
        require(f'load blau_raum_fx9; FindLabel({label}); store {prop};' in src and stmt in cut[3], 'same owner and callback')
        stage=transform(fields)
        entry=words(re.search(rf'^  {prop}\.translate = (.*);$',src,re.M)[1])
        require([value/Q for value in entry]==stage['translation'],'callback resets to authored owner translation')
        curves.append(field(src,spline,3,entry))
        path=f'carrier_{i}'; n[path]=affine(path,[stage],dict(position_curve=curves[-1]),'\n  input parent parents.out')
        n[f'group_{i}']=f'node group_{i} nw.residency.generate_instances@1.0.0 frequency=initialization residency=gpu\n  input scene {path}.out'
    cam,=parameters('Viewport',owner); eye=words(cam)
    require(len(eye)==8 and ',0,1,#ff000000,' in cam,'original one 4:3 fixed Euler camera')
    def constant(base):return dict(version=1,keys=[[0,[0,0,0]]],base_q16=base,tension_q16=0,continuity_q16=0)
    n['camera']=f'node camera nw.camera.tracked@4.0.0 frequency=frame residency=cpu\n  param recipe {encode(dict(**clock,position=constant(eye[:3]),euler_radians=constant(eye[3:6]),projection_scale=[eye[-1]/Q,eye[-1]/eye[6]*struct.unpack("<f",struct.pack("<f",1.333))[0]],near=.03125,far=64))}'
    # One genuine static source directional satisfies Render11's light port.
    # It is present but has no material influence (source carrier is unlit).
    others=src.split('  store blau_raum_fx9;',1)[0].rsplit('  store kissen_mat;',1)[1].split('  store blau_raum2;',1)[0]
    _,fixed,_=parameters('LightScene',others)
    turns=words(re.findall(r'\[([^]]+)\]',fixed)[1]); tail=fixed.split('],')[-1]; need=words(tail)
    require(tail.split(',')[0]=='2' and len(need)==6, 'second genuine static directional')
    rgb=lambda k:[int(k[y:y+2],16)/256 for y in (7,5,3)]
    color,ambient,specular=map(rgb,re.findall(r'#[\da-f]{8}',tail))
    lamp=dict(direction=matrix([p/Q for p in turns])[2],color=color,ambient=ambient,amplitude=need[2]/Q,specular=specular,mask=1)
    n['light']='node light nw.light.directional@4.0.0 frequency=frame residency=cpu\n'+'\n'.join('  param '+k+' '+(' '.join(map(str,v)) if isinstance(v,(list,tuple)) else str(v)) for k,v in sorted(lamp.items()))
    post=''.join(owner.split('  store _temp0000;',1)[1].split())
    ident='[0x0001.0000,0x0001.0000],0x0000.0000,[0x0000.8000,0x0000.8000]'
    expected=(f'load_temp0000;FXNop();FXNop();FXNop();FXNop();load_temp0000;'
              f'FXColor(2,#ff00002c,3,1,{ident},0x0000.0000);FXBlur8(3,1,0x0001.8500);'
              f'Crashzoom(4,0x0001.9d00,3,1,0x0001.7100);FXColor(3,#ff215f70,3,1,{ident},0x0001.4900);'
              f'FXMerge(4,0x0000.91d7,{ident},0,-1);')
    require(post==expected,'single common source viewport and full original RGB-chain order')
    passes=[dict(kind='quarter',axis=axis,offsets_q2=[-10,-2,6,14],weight_code=w) for axis,w in zip(('x','y'),(64,0x18500>>10),strict=True)]
    passes.extend(dict(kind='rects',rects_q16=r,weight_code=(0x17100>>10 if i==3 else 64)) for i,r in enumerate(crash_rects(0x19d00,4)))
    filt=dict(version=6,pool_extent=[128,64],seed_blend=dict(rgb8=[0,0,44],alpha8=64),passes=passes,
              subtract_rgb8=[33,95,112],tint_gain_code=4*((0x14900+Q)>>10),merge='smooth')
    n['viewport']='\n'.join(['node viewport nw.render.raster_passes@11.0.0 frequency=frame residency=gpu',
        '  param content_aspect 4 3',f'  param duration_ticks {stop-start}',f'  param rgb_filter {encode(filt)}',
        f'  param draw_groups {encode(dict(version=1,prototype_ids=[0,0]))}',f'  param screen_layers {encode(dict(version=3,layers=[]))}',
        '  input camera camera.out','  input mesh_0 carrier_mesh.out','  input material_0 carrier_pass1.out',
        '  input scene_0 group_0.out','  input scene_1 group_1.out','  input light_0 light.out'])
    n['screen']='node screen nw.render.present@1.0.0 frequency=frame residency=gpu\n  input image viewport.image'
    order=sorted(n)
    graph=donor.split('node actor_cage ',1)[0]+'\n\n'.join(n[k] for k in order)+'\n\n'+'\n'.join(f'layout {k} {40+(i%4)*280} {80+(i//4)*170}' for i,k in enumerate(order))+'\n'
    return graph,(start,stop),cage,frames,scale,curves


def witness(scene, frames, scale):
    """Use box slabs and separately emitted triangles; no images or renderer."""
    import numpy as np
    from nw06_source_tcb import evaluate_q16
    camera=scene.camera['source_euler']
    eye=np.array(evaluate_q16(camera.position,0))/Q
    basis=np.array(gen.rotation(np.array(evaluate_q16(camera.angles,0))/(Q*math.tau)))
    zoom=np.array(scene.camera['projection_scale']); near,far=scene.camera['near'],scene.camera['far']
    proto=scene.prototypes[0]
    vertices=np.frombuffer(proto.vertex_bytes,'<f4').reshape(-1,8).astype(float)
    indices=np.frombuffer(proto.index_bytes,'<u4').reshape(-1,3)
    require(len(indices)==5760 and np.all(vertices[:,6:]==.5),'planar stock refinement and fixed original UV')
    require([g.prototype for g in scene.groups]==[0,0] and [b.count for b in scene.banks]==[1,1]
            and len(scene.materials)==1 and len(scene.materials[0])==1,'one editable shared prototype, distinct owner placements')
    # Independently map all refined triangle coordinates back to their
    # unmodified 10 source quads in each of the 72 repeat-local charts.
    source=mesh.box((1,2,1))
    local=np.array(source.positions)*np.array(scale)
    stock_quads=vertices[indices,:3].reshape(-1,2,3,3)
    bank=np.array(frames); inv=np.linalg.inv(bank[:,:3,:3])
    max_plane=max_area=0.
    for ordinal in range(720):
        clone,face=divmod(ordinal,10)
        corners=local[list(source.corners(face))]
        lo=corners.min(axis=0); hi=corners.max(axis=0); ext=hi-lo
        axis,=np.flatnonzero(ext==0)
        first=720+3*ordinal
        emitted=np.concatenate((stock_quads[ordinal:ordinal+1],stock_quads[first:first+3])).reshape(8,3,3)
        local_tri=(emitted-bank[clone,3,:3])@inv[clone]
        plane=np.max(np.abs(local_tri[:,:,axis]-lo[axis]))
        cover=np.max(np.abs(np.stack((local_tri.min(axis=(0,1))-lo,local_tri.max(axis=(0,1))-hi))))
        signed=np.cross(local_tri[:,1]-local_tri[:,0],local_tri[:,2]-local_tri[:,0])[:,axis]
        original=np.cross(corners[1]-corners[0],corners[2]-corners[0])[axis]
        area=abs(float(np.sum(signed))/2-original)
        require(np.all(signed*original>0) and cover<8e-6 and plane<8e-6 and area<8e-6,
                'no source quad displacement, winding reversal, loss or extra area')
        max_plane=max(max_plane,float(plane));max_area=max(max_area,area)
    chosen=scene.materials[0][0]
    require((chosen['coordinates'],chosen['light_mask'],chosen['blend'],chosen['depth'],chosen['cull'])==
            ('uv0',0,'smooth','read_write','back'),'original unlit material, smooth ordered depth state')
    def outer(index,phase):
        M=np.eye(4)
        for entry in scene.path(scene.groups[index].scene):
            for i,stage in enumerate(entry.transform.stages):
                values=dict(stage)
                if i==len(entry.transform.stages)-1 and entry.transform.translation:
                    values['translation']=np.array(evaluate_q16(entry.transform.translation,phase))/Q
                M=M@np.array(gen.matrix(values))
        return M
    def slab(M,ray):
        bank=np.array(frames)@M
        inv=np.linalg.inv(bank[:,:3,:3])
        start=np.einsum('bi,bij->bj',eye-bank[:,3,:3],inv)
        delta=np.einsum('i,bij->bj',ray,inv)
        require(np.min(np.abs(delta))>1e-10,'pinned rays avoid parallel slabs')
        half=np.array(scale)*.5
        lo=(-half-start)/delta;hi=(half-start)/delta
        entry=np.minimum(lo,hi).max(axis=1);exit=np.maximum(lo,hi).min(axis=1)
        matched=np.flatnonzero((exit>np.maximum(entry,near))&(entry<far))
        return [(int(k),float(entry[k]),float(exit[k])) for k in matched]
    def packed(M,ray):
        pts=vertices[:,:3]@M[:3,:3]+M[3,:3]
        # Ray/triangle in source chart, no projected near-plane drops. Depth
        # parameter uses the eye's quarter-world view and source projection.
        a,b,c=np.moveaxis(pts[indices],1,0);ab=b-a;ac=c-a
        h=np.cross(np.broadcast_to(ray,ac.shape),ac)
        denominator=np.einsum('ij,ij->i',ab,h);nz=np.flatnonzero(np.abs(denominator)>1e-12)
        distance=eye-a[nz]; q=np.cross(distance,ab[nz]); d=denominator[nz]
        u=np.einsum('ij,ij->i',distance,h[nz])/d; v=q@ray/d
        depth=np.einsum('ij,ij->i',ac[nz],q)/d
        return sorted(depth[(u>.002)&(v>.002)&(1-u-v>.002)&(depth>near)&(depth<far)])
    checks=[]
    for i,phase,p,ordinal in ((0,0,(592.5,124.5),53),(0,Q//2,(475.5,20.5),29),
                             (1,Q//2,(501.5,137.5),37),(1,Q-1,(475.5,20.5),68)):
        ray=np.array(((p[0]/512-1)/zoom[0],(1-p[1]/512)/zoom[1],1.))@basis*4
        M=outer(i,phase);hits=slab(M,ray);mesh_hits=packed(M,ray)
        require(len(hits)==1 and hits[0][0]==ordinal and len(mesh_hits)==2 and
                max(abs(a-b) for a,b in zip(hits[0][1:],mesh_hits,strict=True))<2e-6,
                'same sole source clone and emitted interior front/back shell')
        require(not slab(outer(1-i,phase),ray),'wrong owner must miss at this witness')
        if phase==Q//2:
            require(not slab(outer(i,0),ray),'frozen owner at first phase must miss instead')
        checks.append((i,phase,p,ordinal,round(hits[0][1],6),round(hits[0][2],6)))
    print(f'prototype 720 original quads / {len(indices)} stock triangles; max plane {max_plane:.3g}, area {max_area:.3g}')
    return checks


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('csl',type=Path);p.add_argument('--emit',action='store_true'); a=p.parse_args()
    src=source_bytes(a.csl,'CSL').decode('latin1')
    graph,clock,cage,frames,scale,curves=derive(src)
    if a.emit: print(graph,end='');return
    g=HERE/'carriers.nwgraph'; require(g.read_text()==graph,'editable source drift')
    import nw03_compiler as c
    import nw06_raster_hierarchy_scene as stock
    from nw06_raster_hierarchy_program import lower
    doc,errors=c.parse_graph_text(graph,source_name=str(g));require(doc and not errors,repr(errors))
    scene=stock.read_scene(doc,_extent=(1920,1080))
    program=lower(scene,doc,(1920,1080))
    require(clock==(3914912,4014455) and program.duration==99543 and len(program.projection_windows)==1
            and program.projection_windows[0].master_begin==clock[0], 'source absolute clock')
    stages=[r.generated for r in program.shaders if 'Spatial' in r.generated.entry_point or r.generated.entry_point=='RasterOutputCS']
    require([r.entry_point for r in stages]==['RasterSpatialSeedCS',*['RasterSpatialTapCS']*6,
            'RasterSpatialTintCS','RasterOutputCS'], 'stock actual emitted post order')
    require('-branch.lo[c]),RptMul(branch.lo[c]' in stages[-1].hlsl and '33u,95u,112u' in stages[-2].hlsl, 'source tint/smooth output')
    require(sum(len(r.generated.hlsl.encode()) for r in program.shaders)==59958 and len(program.shaders)==26,
            'unchanged exact source proof roster')
    for extent in ((1920,1080),(2560,1440),(3840,2160)):
        # Structural admission only, not a native UHD package path.
        forecast=stock.read_scene(doc,_extent=extent,_plan_only=True)
        require(forecast['roles']==26,'same stock topology at each planning extent')
    print('clock:',clock,'FHD 26 roles/59,958 source bytes; world bounds:', [round(v[1],6) for v in scene.admission])
    print('owner/phase/chart/clone/front/back:', witness(scene,frames,scale))


if __name__=='__main__': main()
