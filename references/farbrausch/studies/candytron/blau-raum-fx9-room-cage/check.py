"""Derive FX9's own room pre-subdivision cage; no material, renderer or bake outputs."""
import argparse
from fractions import Fraction
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys
import struct

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[4]
sys.path[:0]=[str(HERE.parent/'zusammenbruch1'),str(ROOT/'tools')]
from check_collapsed_room import parameters, require, source_bytes, tick, transform, words
import nw06_indexed_cage as cage
import nw06_raster_mesh as mesh

WORD=(1<<32)-1
Q=65536


def signed(v):
    v &= WORD
    return v if v < 1<<31 else v-(1<<32)


def face_draws(seed, skip, count):
    """Fixed-width release-intro RNG. One call outputs parts of two LCG steps."""
    def step(v): return (v*0x343FD+0x269EC3)&WORD
    init=(seed*31744)^((seed<<23)&WORD)
    product=signed(init*121)
    quotient=(abs(product)//17)*(-1 if product<0 else 1)
    mix=(init+init*17+product+quotient)&WORD
    v=mix
    for i in range(4):
        if i: v^=mix
        v=step(step(v))
    for _ in range(skip): v=step(step(v))
    top=[]
    for _ in range(count):
        left=step(v);v=step(left)
        top.append((((left<<6)&0xffff0000)|((signed(v)>>10)&65535))>>24)
    return top


def side_normal(m,index):
    a,b,c,*_=tuple(m.positions[i] for i in m.corners(index))
    n=mesh.cross(mesh.sub(b,a),mesh.sub(c,a))
    axis,=[j for j,x in enumerate(n) if x]
    return tuple((1 if n[axis]>0 else -1) if i==axis else 0 for i in range(3))


def make_room():
    original=mesh.box((2,2,2))
    N=(len(original.positions),len(original.edges),len(original.faces))
    require(N==(26,48,24),'source cube topology before seeded operation')
    samples=face_draws(66,N[0]+N[1],N[2])
    require(samples==[172,235,53,131,196,161,197,148,210,208,64,224,190,236,0,208,123,188,55,111,165,246,146,7],
            'fixed original 24 face decisions')
    active=[j for j,u in enumerate(samples) if u<=39]
    require(active==[14,23] and [i for i,x in enumerate(face_draws(123,20,6)) if x<=8]==[5],
            'FX9 source occurrence and independent adjacent source pillow control')
    require([i for i,x in enumerate(face_draws(65,74,24)) if x<=39]!=active and
            [i for i,x in enumerate(face_draws(66,73,24)) if x<=39]!=active,'wrong seed/skip controls')
    require(len(set(original.corners(14)) & set(original.corners(23)))==2,'selected source faces share an edge')
    # The stock halfedge editor matches the GenThree SplitBridge/SplitFace
    # topology. Mode 3 differs only in the neighbour rule: all four directed
    # sides of a selected cap are borders, even with its selected neighbour.
    class Individual(mesh.QuadMesh):
        def _border(self,h): return self.faces[self.get(h,'f')]['selected']
    m=Individual();m.positions=[tuple(Fraction(v) for v in p) for p in original.positions]
    m.edges=original.edges;m.faces=original.faces
    for i,row in enumerate(m.faces): row['selected']=i in active
    shifts=Fraction(0x0A60,2*Q); scale=Fraction(0x18C00,Q)
    original_normals=[side_normal(m,i) for i in active]
    # Independent cap-position recurrence from the original unextruded faces.
    expected=[{m.positions[v] for v in m.corners(i)} for i in active]
    for stage in range(1,3):
        created=m.extrude()
        require(len(created)==8,'both selected caps use disjoint copies; no group-edge fusion')
        seen=set()
        for k,face in enumerate(active):
            face_vertices=m.corners(face)
            require(len(face_vertices)==4 and not seen.intersection(face_vertices) and
                    all(v in created for v in face_vertices), 'mode 3 independent cap ownership')
            seen.update(face_vertices)
            n=side_normal(m,face)
            require(n==original_normals[k],'zero authored rotation preserves cap direction')
            def apply(v): return tuple((x+shift*shifts)*scale for x,shift in zip(v,n,strict=True))
            for v in face_vertices: m.positions[v]=apply(m.positions[v])
            expected[k]={apply(p) for p in expected[k]}
            require({m.positions[v] for v in face_vertices}==expected[k], 'global EWK source cap position')
        m.verify()
        require((len(m.positions),len(m.edges),len(m.faces))==(26+8*stage,48+16*stage,24+8*stage),
                'closed staged source topology')
        require([i for i,f in enumerate(m.faces) if f['selected']]==active,'sideband must never become selected caps')
    ranks=[h for f in m.faces for h in m.loop(f['e'])]
    flat_index={h:i for i,h in enumerate(ranks)}
    require(sorted(ranks)==list(range(160)), 'every original halfedge uniquely owned after extrusion')
    recipe=dict(version=2,subdivisions=2,positions=[[float(v) for v in r] for r in m.positions],uv0=[[0,0]],
                faces=[[[v,0] for v in m.corners(i)] for i in range(len(m.faces))],
                twins=[flat_index[h^1] for h in ranks],creases=[0]*len(ranks),source_halfedges=ranks)
    return recipe, active, original_normals, expected


def source_route(src):
    block=src.split('    #ff000000,#ffd6d6d6);\n  AddScene();',1)[1].split('  store blau_raum2;',1)[0]
    require(''.join(block.split()).startswith('NewMesh(1,19);Cube(2,2,2,0);'
             'SelectRandom(39,66,0x0000.0100,0x0000.0000);ExtrudeWK(0x0000.0001,3,2,0x0000.0a60,'
             '[0x0001.8c00,0x0001.8c00,0x0001.8c00],[0x0000.0000,0x0000.0000,0x0000.0000],1);'
             'Subdivide(0x0000.0000,0x0001.0000,2);CalcNormals(0,0x0000.0000,1);'), 'exact signed source room prelude')
    require('MatBase(0,774,5,0,#ffff8080);' in block and parameters('Text',block)[0].endswith('"030"')
            and 'MatBase(1,17158,2,0,#ffff8080);' in block and 'LabelScene(3);' in block, 'same source room and material ownership')
    child=src.split('  store blau_raum2;',1)[1].split('  store blau_raum_fx9;',1)[0]
    require(child.count('load blau_raum2;')==1 and child.startswith('\n  load blau_raum2;\n'), 'explicit source room reference')
    cut=re.search(r't0=(0x00b3\.7000);t1=(0x00b8\.0000);[^\n]*\n  \{([^}]+)}',src)
    require(cut and 'load blau_raum_fx9; RenderChain();' in cut[3] and 'blau_raum2' not in cut[3], 'fixed room on its original callback and phase')
    lo,hi=words(cut[1]+','+cut[2]);clock=(tick(lo),tick(hi))
    require(clock==(3914912,4014455), 'original half-open source clock')
    # Stage transforms are recorded only, not applied before subdivision.
    local=transform(parameters('TransScene',block)[0]);outer=transform(parameters('TransScene',child)[0]);common=transform(re.search(r'TransScene\(([^;]+)\);\s*Viewport',child)[1])
    signed_mesh=words(parameters('Transform',block)[0])[1:4]
    require(signed_mesh==[-65281,-41943,-65281], 'later original signed post-subdivision scale')
    return clock,(local,outer,common),signed_mesh


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('csl',type=Path);p.add_argument('--emit',action='store_true'); a=p.parse_args()
    clock,parents,signed_mesh=source_route(source_bytes(a.csl,'CSL').decode('latin1'))
    recipe,selected,normals,caps=make_room()
    text=json.dumps(recipe,separators=(',',':'))
    if a.emit: print(text); return
    got=(HERE/'room-cage.json').read_text();require(got==text+'\n','editable input must reproduce the source-derived cage')
    model=cage.read(text,version=2)
    require(len(model.positions)==42 and len(model.topology.faces)==40 and len(model.topology.corners)==160 and
            model.source_order.halfedges==tuple(recipe['source_halfedges']), 'stock cage accepts exact topology and original edge ranks')
    baked=cage.bake(text,version=2)
    require(baked.index_count==3840,'stock two-round geometry-only index count')
    print('Stock cage geometry-only bake',baked.vertices,'vertices;',baked.index_count,'indices')
    # Same geometry-only check witnesses why the authored whole placement is
    # not production-ready under the old chart. Do not recenter implicitly.
    from nw06_raster_generated import matrix, transform as apply
    axes=tuple(matrix(s) for s in parents)
    radii=[]
    for i,vertex in enumerate(struct.iter_unpack('<8f',baked.vertex_bytes)):
        v=tuple(x*k/Q for x,k in zip(vertex[:3],signed_mesh,strict=True))
        for step in axes: v=apply(v,step)
        radii.append((math.hypot(*v),i))
    radial,i=max(radii)
    require(i==286 and 204.91<radial<204.92 and sum(v>128 for v,_ in radii)==150,
            'unrecentered original-chart blocker')
    print('Stock local-bake / source original-chart maximum',round(radial,6),'at vertex',i,
          'with',sum(v>128 for v,_ in radii),'vertices above 128')
    print('FX9',clock,'source caps',selected,normals,'parents',parents)
    print('Stock accepted source-control cage 42 vertices/80 edges/40 quads, with paired ranks; digest',sha256(got.encode()).hexdigest())
    cap_planes=[set(point[next(k for k,v in enumerate(n) if v)] for point in caps[j]) for j,n in enumerate(normals)]
    require(cap_planes==[{Fraction(21411819,16777216)}]*2,'exact pre-subdivision cap planes')
    print('Global EWK cap planes',cap_planes)


if __name__=='__main__':main()
