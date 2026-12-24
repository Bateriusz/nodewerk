"""Reproduce the original Global42 third object on the stock editable entry viewport."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
sys.path[:0] = [str(HERE.parent/'zusammenbruch1'), str(HERE.parent/'blau-raum-fx9-room-cage'), str(ROOT/'tools')]
from check_collapsed_room import Q, encode, matrix, mul, node, parameter, parameters, recipe, require, source_bytes, transform, words
from check import face_draws
import nw06_raster_mesh as mesh


def pin(path, expected):
    b = path.read_bytes()
    require(sha256(b).hexdigest() == expected, str(path) + ': wrong source')
    return b.decode()


class Individual(mesh.QuadMesh):
    def _border(self, h):
        return self.faces[self.get(h, 'f')]['selected']

    def _bridge(self, a, d, va):
        # GenMesh::Extrude copies the entire vertex, UV included, before splitting.
        self.uv.append(self.uv[self.get(d, 'v')])
        super()._bridge(a, d, va)


def surface(tess, seed, ratio, count, distance, scale, turns):
    cube = mesh.box(tess)
    m = Individual()
    m.positions, m.faces, m.edges = cube.positions, cube.faces, cube.edges
    m.uv = [p[:2] for p in m.positions]  # Cube crease=0 copies position into UV0
    skip = len(m.positions) + len(m.edges)
    active = [i for i, v in enumerate(face_draws(seed, skip, len(m.faces))) if v <= ratio]
    for i, f in enumerate(m.faces):
        f['selected'] = i in active
    rot = matrix([t/count for t in turns])
    for _ in range(count):
        created = m.extrude()
        seen = set()
        for fi in active:
            vs = m.corners(fi)
            require(not (set(vs) & seen), 'mode 3 never shares a cap vertex')
            seen.update(vs)
            shifted = []
            for j, v in enumerate(vs):
                before, p, after = (m.positions[vs[k % 4]] for k in (j-1,j,j+1))
                n = mesh.cross(mesh.sub(p,before), mesh.sub(after,before))
                shifted.append(mesh.add(p, mesh.mul(n, distance / (count*math.sqrt(mesh.dot(n,n))))))
            center = tuple(sum(p[k] for p in shifted)/4 for k in range(3))
            for v, p in zip(vs, shifted, strict=True):
                # RecEWKInner: local scale about *displaced* center, then rotate
                # around the global origin. Do not rotate about the cap center.
                q = [c+(x-c)*s for x,c,s in zip(p,center,scale,strict=True)]
                m.positions[v] = tuple(mul(q,rot))
        require(seen == set(created), 'each new vertex belongs to exactly one selected source face')
    m.verify()
    ranks = [h for f in m.faces for h in m.loop(f['e'])]
    flat = {h:i for i,h in enumerate(ranks)}
    return dict(version=2, subdivisions=1, positions=m.positions, uv0=m.uv,
                faces=[[[v,v] for v in m.corners(i)] for i in range(len(m.faces))],
                twins=[flat[h^1] for h in ranks], creases=[0]*len(ranks), source_halfedges=ranks), active, skip


def build(path):
    src = source_bytes(path,'CSL').decode('latin1')
    shot = src.split('  store water;',1)[1].split('  store blau_raum_fx1;',1)[0].split('  FXResetAlloc();',1)[1]
    require('load walk_scene_room;' in shot and shot.count('store _temp0061;') == 1, 'source occurrence')
    obj = shot.split('  load walk_scene_room;',1)[1].split('  NewMesh(',1)[1].split('  store _temp0061;',1)[0]
    ops = re.findall(r'(?m)^  (\w+)\(', obj)
    require(ops == ['Cube','SelectRandom','ExtrudeWK','CalcNormals','CalcNormals','Subdivide','CalcNormals','MeshMaterial'] and
            'load blue_room_babe_mat_static;' in obj and 'Cube(9,6,14,0);' in obj and
            'Subdivide(0x0000.0000,0x0001.0000,1);' in obj,'exact third mesh, not a performer or older room')
    tex = re.search(r'SelectRandom\((\d+),(\d+),0x0000.0100,0x0000.0000\);', obj)
    ext = parameters('ExtrudeWK',obj)[0]
    require(ext.startswith('0x0000.0001,3,4,') and ext.endswith('],0'), 'local four-step mode 3')
    k=words(ext)
    geom, active, skip = surface((9,6,14),int(tex[2]),int(tex[1]),4,k[1]/Q,
                                [v/Q for v in k[2:5]],[v/Q for v in k[5:8]])
    tail = shot.split('  store _temp0061;',1)[1]
    require(tail.startswith('\n  load _temp0061;\n  Scene(') and '  LabelScene(39);\n  Viewport(' in tail,
            'third object attached before the source common parent')
    attach = transform(parameters('TransScene',tail)[0])
    room = pin(HERE.parent/'blau-raum-fx1-entry-room/room.nwgraph','224eaf4b661945e33f92ec95e6f76caca481a77d736ab8a698f80dc68b4343c4')
    donor = pin(ROOT/'samples/candytron/start003.nwgraph','edc6e3dfaa58a04ca4769ff00384192d952971d16521b3c853f27d6e3ba243e6')
    # The source of start003 actually loads this same static material object.
    start=src.split('  store start004;',1)[1].split('  store start003;',1)[0]
    require('load blue_room_babe_mat_static;' in start and 'store blue_room_babe_mat_static;' in shot,'the donor binds the same material')
    owner=shot.split('  NewMaterial();',1)[1].split('  store blue_room_babe_mat_static;',1)[0]
    require(parameters('MatTexture',owner)==['0,0,2311','1,0,7'] and
            parameters('MatBase',owner)==['0,774,2,0,#ffff8080','1,17158,2,0,#ffff8080'] and
            '0x0005.8400,1,0x0000.0001' in parameters('MatLight',owner)[-1],
            'original camera-reflection/UV0, depth, unit normals, smooth blend, last pass-zero light')
    n={key:node(room,key) for key in ('camera','common','light_0','light_1','viewport','screen')}
    for new, old in [('object_cage','room_cage'),('object_mesh','room_mesh'),('object_pose','room_motion'),('object_scene','room_scene')]:
        n[new]=node(room,old).replace(old,new).replace('room_cage.out','object_cage.out').replace('room_motion.out','object_pose.out')
    n['object_cage']=parameter(n['object_cage'],'recipe',encode(geom))
    n['object_pose']=parameter(n['object_pose'],'transforms',encode(dict(stages=[attach]))).replace('room_outer.out','common.out')
    renames={'actor_reflect_image_gpu':'reflection_gpu','actor_reflect_image':'reflection','actor_replace':'object_replace',
             'actor_uv_image_gpu':'uv_gpu','actor_uv_image':'uv_image','actor_smooth':'object_smooth'}
    for key,new in renames.items():
        txt=node(donor,key)
        for old,name in renames.items():txt=txt.replace(old,name)
        if key in ('actor_replace','actor_smooth'):
            txt=txt.replace('nw.material.raster_pass@2','nw.material.raster_pass@3')
            # MatBase(0,774) and MatBase(1,17158) both set renormalize.
            # Only pass 0 has explicit MatLight; pass 1 retains default mask.
            txt=txt.replace('  param blend ',f'  param normal_mode unit\n  param light_mask {1 if key=="actor_replace" else 65535}\n  param blend ')
            if key=='actor_smooth':
                txt=parameter(parameter(txt,'specular','1 1 1'),'specular_power','1')
        n[new]=txt
    n['viewport']=n['viewport'].replace('room_mesh.out','object_mesh.out').replace('room_pass1.out','object_smooth.out').replace('room_scene.out','object_scene.out')
    order=sorted(n)
    out=room.split('node camera ',1)[0]+'\n\n'.join(n[k] for k in order)+'\n\n'+'\n'.join(
        f'layout {key} {20+(i%4)*280} {80+(i//4)*170}' for i,key in enumerate(order))+'\n'
    return out,active,skip


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('source',type=Path);cli.add_argument('--emit',action='store_true')
    ns=cli.parse_args();out,selected,skip=build(ns.source)
    if ns.emit: print(out,end='')
    else:
        require(out==(HERE/'object.nwgraph').read_text(),'graph differs from source reconstruction')
        print('selected',selected,'skip',skip)
