"""Reconstruct the original pair of mesh.citybridge arches in one Gen9 city block."""
import argparse
import cmath
import hashlib
import json
import math
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
VISUAL = HERE.parent
ROOT = next(p for p in HERE.parents if (p/'tools/nw03_compiler.py').is_file())
sys.path[:0] = [str(ROOT/'tools'),str(VISUAL/'late'),str(VISUAL/'gen5')]
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_mesh as mesh
import source_inputs as bwrect
from floor_torus import floats, parameters, PIN, require

GRAPH = HERE/'gen9-citybridge-inspection.nwgraph'
IDENT = [1.,1.,1.,0.,0.,0.,0.,0.,0.]
START = (320*480000+22)//23
DURATION = (352*480000+22)//23 - START


def source(raw):
    require(len(raw)==1276504 and hashlib.sha256(raw).hexdigest()==PIN,'wrong editable project')
    def owner(o,op):
        return parameters(raw,o,op)
    def edge(*rows):
        headers=[struct.unpack_from('<13I',raw,o) for o,op in rows]
        require(all(h[0]==op and not h[8] for h,(_,op) in zip(headers,rows)) and
                all(a[5]==b[5] and a[3]+1==b[3] and max(a[2],b[2])<min(a[2]+a[4],b[2]+b[4])
                    for a,b in zip(headers,headers[1:])),'broken editable page edge')
    def connection(store,load):
        n=owner(store,2)[0]
        require(n and owner(load,1)[1]==[n],'broken named source edge')
    edge((125104,0x81),(125456,0x96),(125928,0x95),(126472,2))
    t=[]
    for load,transform in ((127664,128364),(127588,128268)):
        connection(126472,load)
        edge((load,1),(transform,0x88),(129104,0x92),(129364,2))
        w=owner(transform,0x88)[2]
        require(w[0]==0,'unexpected mask')
        t.append(floats(w[1:]))
    connection(129364,132836);edge((132836,1),(133672,0x95),(134296,0x92),(134440,2))
    connection(134440,119092);edge((119092,1),(119640,0x95),(120424,0x95),(121784,0xa6),
            (121848,0xc1),(121904,0xc3),(123060,0xf0),(124124,6))
    require(owner(126472,2)[0]=='mesh.citybridge' and owner(124124,6)[0]=='generation9'
            and struct.unpack_from('<3I',raw,242440)==(981,320<<16,352<<16),'wrong source receiver')
    cube=owner(125104,0x81)[2]; mul=owner(125928,0x95)[2]; step=floats(mul[:9])
    require(cube[:4]==(1,1,1,15) and floats(cube[4:])==IDENT and
            mul[9:]==(9,0,0,0,0,0,0,0) and step==[1,1,1,.0625,0,0,0,1.196000099182129,.03800000250339508]
            and t==[[1,1,1,0,0,0,-3,1,5],[1,1,1,0,.25,0,-19,1,21]],'unexpected arch parameters')
    material,links,mat=owner(47168,0xd0)
    require(owner(125456,0x96)[1:]==([material],(0,0)) and material=='mat.BWRectFB' and
            links==[owner(44500,2)[0]]+['']*6 and links[0]=='tex.BWRect' and
            mat[:21]==(768,0,0,0,3,0,0,0,0,0,0,16,0,0,0,0,0,0,0,0,0) and mat[48]==1,'wrong material')
    original=bwrect.derive(raw)
    require(json.loads(bwrect.ASSET.read_text())==original,'checked source texture is stale')
    bwrect.validate(original)
    img=dict(width=original['width'],height=original['height'],
             branches=[dict(base_rgba8=original['base_rgba8'],rectangles=[
                 {k:v for k,v in glow.items() if k!='wrap'} for glow in original['glows']],
                 transforms=[])],blur=[0,0],transforms=[original['final_affine']])
    def pos(s): return dict(op='position_srt',mask=0,srt=s)
    geo=dict(version=2,prototypes=[dict(id=1,kind='box',tessellation=list(cube[:3]),flags=cube[3],srt=IDENT)],
             placements=[dict(prototype=1,material=1,source_pass=0,steps=[pos(step)]*i+[pos(anchor)])
                         for anchor in t for i in range(mul[9])],transform=IDENT)
    return geo,img


def graph(raw):
    geo,img=source(raw)
    g=compiler.load_graph(ROOT/'fixtures/graphs/channels15/bwsquare-two-point-source.nwgraph')
    render=g.nodes['render']; del g.nodes['common'],render.inputs['scene_translation']
    def prop(node,k,v): node.params[k]=[json.dumps(v,allow_nan=False,separators=(',',':'))]
    prop(g.nodes['mesh'],'recipe',geo);prop(g.nodes['pattern'],'recipe',img)
    prop(g.nodes['motion'],'transforms',dict(version=2,clock=dict(numerator=5888,denominator=1875,
         remainder=START*5888%1875,offset=START*5888//1875-(320<<16),span=32<<16),stages=[dict(scale=[1]*3,rotation_turns=[0]*3,
         translation=[0]*3,terms=[])]))
    rows=[dict(id=i,kind='point',rotation_turns=[0]*3,position=[0,0,0],rgb=[0]*3,
               gain=0,range=1,shadow=False) for i in (1,2)]
    prop(render,'lights',dict(rows=rows,shadow_size=512,shadow_near=.125,shadow_bias=0))
    prop(render,'receiver_materials',dict(version=1,rows=[dict(id=1,ambient=[.5]*3,
         mesh_input='mesh',texture_input='texture')]))
    cam=dict(position=[-11,4,-13],rotation_turns=[0,0,0],zoom=1.5)
    prop(render,'camera',dict(near=.125,far=256,interpolation='hermite_time',time_scale=0,
                              keys=[dict(time=t,**cam) for t in (0,1)]))
    render.params['duration_ticks']=[str(DURATION)];render.params['content_aspect']=['2','1']
    g.settings['nw06_output_width']='1920';g.settings['nw06_output_height']='1080'
    return compiler.emit_semantic_graph_text(g)


def verify(text):
    g,issues=compiler.parse_graph_text(text);require(not issues and not compiler.validate_graph_document(g),'graph')
    s=retained.read(g); faces=mesh.assembly_faces(s.assembly);require(len(faces)==108 and len(s.triangles)==216,'mesh size')
    # Independent complex closed-form of the original affine powers, no stock SRT calls.
    # X is unaffected, y+iz rotates by a positive sixteenth turn; the world Y quarter-turn
    # maps local +Z to +X and +X to -Z in the second arch.
    q=cmath.exp(2j*math.pi/16);delta=complex(1.196000099182129,.03800000250339508)
    proto=mesh.primitive_faces(s.assembly['prototypes'][0])
    maxerr=0.
    for mat,i,f in faces:
        ref=proto[f.source_face]; k=i%9; d=delta*(1-q**k)/(1-q)
        require(f.uv==ref.uv and mat==1,'transformed/lost UV or material')
        for (x,y,z),got in zip(ref.positions,f.positions,strict=True):
            yz=(y+1j*z)*(q**k)+d
            want=(x-3,1+yz.real,5+yz.imag) if i<9 else (-19+yz.imag,1+yz.real,21-x)
            maxerr=max(maxerr,math.dist(want,got))
    require(maxerr<.000008,'wrong repeat power, orientation, anchor or translation')
    # Distinct experimental checks for the two real arches: moving only one load or
    # replacing the rotation/translation sequence with a straight stack makes these fail.
    for i in (0,8,9,17):
        unique={p for _,instance,f in faces if instance==i for p in f.positions}
        c=tuple(sum(v[a] for v in unique)/len(unique) for a in range(3))
        if i==0: require(math.dist(c,(-3,1.5,5))<1e-6,'first start')
        if i==9: require(math.dist(c,(-19,1.5,21))<1e-6,'second start')
        if i==8: require(c[2]>10 and c[1]<2,'first arch did not turn over')
        if i==17: require(c[0]>-14 and abs(c[2]-21)<1e-6,'second arch did not turn sideways')
        eye=s.camera['keys'][0]['position']; zoom=s.camera['keys'][0]['zoom']
        nx=(c[0]-eye[0])*zoom/(c[2]-eye[2]); ny=(c[1]-eye[1])*2*zoom/(c[2]-eye[2])
        require(abs(nx)<.95 and abs(ny)<.95 and c[2]>eye[2], 'inspection camera clips a tested arch end')
    require(all(row['gain']==0 and not row['shadow'] for row in s.lights['rows'])
            and s.receivers[0].ambient==(.5,)*3,'unwanted directional shading')
    from landmarks import check
    check(s,faces,bwrect.texture.read(json.loads(bwrect.ASSET.read_text())),bwrect.saturated_probe,require)
    roles=[r.generated.entry_point for r in retained.lower_program(g).shaders]
    require(set(('RetainedCameraVS','RetainedPostPS','RetainedImageStore15CS','RetainedImageMip15CS'))<=set(roles),'dead input')
    return maxerr,len(roles)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path)
    p.add_argument('--write',type=Path,help='write new graph, refusing overwrite');args=p.parse_args()
    with args.source.open('rb') as f:raw=f.read(1276505)
    text=graph(raw);err,n=verify(text)
    if args.write:
        with args.write.open('x',encoding='utf-8',newline='\n') as f:f.write(text)
    else:require(text.encode()==GRAPH.read_bytes(),'checked graph differs')
    print(f'PASS: 18 arc segments; 108 faces/216 triangles; max source corner delta {err:.9g}; {n} stock FHD source roles')
