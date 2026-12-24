"""One editable FHD Gen12 primary-surface inspection at the original 1815 cut.
This is a material/mesh/camera witness, not a reconstruction of every lighting pass.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
import sys

HERE=Path(__file__).resolve().parent
ROOT=next(p for p in HERE.parents if (p/'tools/nw03_compiler.py').is_file())
sys.path[:0]=[str(ROOT/'tools'),str(HERE.parent),str(HERE.parents[1])]
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_mesh as mesh
import grid_ring
from floor_torus import floats,parameters,require
import gen12_camera
import gen12_lights

BASE=177944
RECTS=(178068,179200,179464,179732,179932,180132,180332,180532,180732,181032)
WARP=181232
STORE=181388
SOURCE_IMAGE=ROOT/'samples/theta/tripod_array.nwgraph'
FIXTURE=ROOT/'fixtures/graphs/channels15/bwsquare-two-point-source.nwgraph'
LAMPS=('point_1795_2','point_1797_2')

def primary(raw):
    chain=((BASE,0x21),*((o,0x39) for o in RECTS),(WARP,0x2c),(STORE,2))
    h=[struct.unpack_from('<13I',raw,o) for o,_ in chain]
    require(all(v[0]==op and v[5]==20 and not v[8] for v,(_,op) in zip(h,chain)) and
            all(a[3]+1==b[3] and max(a[2],b[2])<min(a[2]+a[4],b[2]+b[4]) for a,b in zip(h,h[1:])),
            'grid texture must follow its original connected brush chain')
    require(parameters(raw,BASE,0x21)[2]==(10,10,0xff000000) and parameters(raw,STORE,2)[0]=='tex.grid',
            'changed primary image store')
    glows=[]
    for j,o in enumerate(RECTS):
        w=parameters(raw,o,0x39)[2]
        require(w[6]==(0xffffffff if j%2==0 else 0xff000000) and w[9:]==(0,0),'changed brush role')
        f=floats(w[:6]); a,p=floats(w[7:9])
        glows.append(dict(center=f[:2],radius=f[2:4],half_size=f[4:6],rgba8=[(w[6]>>i)&255 for i in (16,8,0,24)],
                          alpha=a,power=p,wrap=0))
    w=parameters(raw,WARP,0x2c)[2];require(w[5:]==(0,0,0),'not the unchanged extent and wrap')
    canonical=dict(width=1024,height=1024,base_rgba8=[0,0,0,255],glows=glows,transform_mul=None,
                   final_affine=[*floats(w[:5]),w[5]])
    # Reuse the existing authored grid rather than publishing a parallel texture program.
    recipe=json.loads(compiler.load_graph(SOURCE_IMAGE).nodes['image_grid'].params['recipe'][0])
    require(recipe==canonical,'the existing editable primary does not match the pinned original')
    return recipe

def native(v):return [-16*v[0],16*v[1],16*v[2]]

def graph(source):
    raw=source.read_bytes(); rig=grid_ring.source(raw);require(rig==json.loads(grid_ring.RIG.read_bytes()),'ring rig')
    r=primary(raw); t=gen12_camera.sample(512)
    geo=grid_ring.assembly(rig,t)
    for row in geo['placements']:
        row['steps'].append(dict(op='position_srt',mask=0,srt=[16,16,16,0,0,0,0,0,0]))
        row['material']=1553
    # Compute the point at the first displayed sample, not the editor spline start guessed from its first key.
    co=gen12_camera.source(source); keys,y,pitch,yaw,(far,near),zoom,span=co
    F=gen12_camera.F; q=t*5888//1875
    phase=F(span[1]*F((q-(512<<16))/(80<<16)))
    def linear(v):return F(v[0][1]+F(phase*F(v[1][1]-v[0][1])))
    spline=gen12_camera.curves.read(keys,-1,1,'camera')
    f=F(gen12_camera.curves.evaluate(spline,phase)+F(.013))*math.tau
    cam=dict(position=[F(F(-94.495)*F(math.cos(f))),linear(y),F(F(94.945)*F(math.sin(f)))],
             rotation_turns=[linear(pitch),linear(yaw),0],zoom=zoom)
    all_lamps,strobo,pulse=gen12_lights.light_inputs(raw); lamps=[]
    for lamp in all_lamps:
        if lamp['id'] not in LAMPS: continue
        _,ident,copy=lamp['id'].split('_')
        lamps.append(dict(id=int(ident)*10+int(copy),kind='point',rotation_turns=[0]*3,position=native(lamp['position']),
                          rgb=[c/255 for c in gen12_lights.color(lamp,strobo,pulse,0)],gain=lamp['intensity'],
                          range=lamp['range']*16,shadow=lamp['shadow']))
    require(len(lamps)==2,'missing selected real lamp')
    doc=compiler.load_graph(FIXTURE); render=doc.nodes['render']
    del doc.nodes['common'],render.inputs['scene_translation']
    def setp(n,k,v):n.params[k]=[json.dumps(v,allow_nan=False,separators=(',',':'))]
    setp(doc.nodes['mesh'],'recipe',geo)
    setp(doc.nodes['pattern'],'recipe',dict(width=r['width'],height=r['height'],branches=[dict(base_rgba8=r['base_rgba8'],
         rectangles=[{k:v for k,v in x.items() if k!='wrap'} for x in r['glows']],transforms=[])],
         blur=[0,0],transforms=[r['final_affine']]))
    setp(doc.nodes['motion'],'transforms',dict(version=2,clock=dict(numerator=1,denominator=1,remainder=0,offset=0,span=1),
         stages=[dict(scale=[1]*3,rotation_turns=[0]*3,translation=[0]*3,terms=[])]))
    setp(render,'lights',dict(rows=lamps,shadow_size=512,shadow_near=.125,shadow_bias=0))
    setp(render,'receiver_materials',dict(version=1,rows=[dict(id=1553,ambient=[0]*3,mesh_input='mesh',texture_input='texture')]))
    setp(render,'camera',dict(near=near,far=far,interpolation='hermite_time',time_scale=0,keys=[dict(time=k,**cam) for k in (0,1)]))
    render.params['duration_ticks']=['1'];render.params['content_aspect']=['16','9']
    doc.settings.update(nw06_output_width='1920',nw06_output_height='1080')
    return compiler.emit_semantic_graph_text(doc)

def validate(text):
    doc,errors=compiler.parse_graph_text(text);require(not errors and not compiler.validate_graph_document(doc),'stock graph')
    s=retained.read(doc);f=mesh.assembly_faces(s.assembly);require(len(f)==510 and len(s.triangles)==1020,'ring mesh count')
    require({mat for mat,_,_ in f}=={1553} and set(i for _,i,_ in f)==set(range(85)),'incomplete primary binding')
    roles=[r.generated.entry_point for r in retained.lower_program(doc).shaders]
    require({'RetainedCameraVS','RetainedPostPS','RetainedImageStore15CS','RetainedImageMip15CS'}<=set(roles),'dead primary')
    return len(roles)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('--out',type=Path)
    a=p.parse_args();text=graph(a.source);n=validate(text)
    from controls import check
    check(retained.read(compiler.parse_graph_text(text)[0]),primary(a.source.read_bytes()))
    if a.out:
        with a.out.open('x',encoding='utf-8',newline='\n') as f:f.write(text)
    print(f'PASS: 85 instances; 510 quads; 1020 triangles; 10 exact source brushes; {n} stock FHD source roles; '+hashlib.sha256(text.encode()).hexdigest())
