"""Rebuild Gen9's source tower; its inspection graph is not a replacement for Event 36."""
import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
VISUAL = HERE.parent
ROOT = next(p for p in HERE.parents if (p / 'tools/nw03_compiler.py').is_file())
sys.path[:0] = [str(ROOT/'tools'), str(VISUAL), str(VISUAL/'late'), str(VISUAL/'gen9_white_grid')]
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_mesh as mesh
import nw06_retained_motion as movement
import source_camera
import source_pose
import nw06_retained_scalar_curve as curve
from floor_torus import floats, parameters, PIN, require, string
from gen9_white_grid import DURATION, START, pulse_curves

GRAPH = HERE/'gen9-tower-inspection.nwgraph'
IDENTITY = [1.,1.,1.,0.,0.,0.,0.,0.,0.]
SNAP = 525120  # local tick; camera/lighting inspection snapshot, not an animation freeze in the master


def derive(raw):
    require(len(raw)==1276504 and hashlib.sha256(raw).hexdigest()==PIN, 'wrong Theta final 1.01')
    def item(off, op):
        return parameters(raw, off, op)
    def connected(path):
        rows = [struct.unpack_from('<13I',raw,off) for off,op in path]
        require(all(h[0]==op for h,(_,op) in zip(rows,path)), 'wrong source opcode')
        for a,b in zip(rows,rows[1:]):
            require(a[5]==b[5] and a[3]+1==b[3] and max(a[2],b[2]) < min(a[2]+a[4],b[2]+b[4]),
                    'broken source page edge')
    connected(((118380,0x81),(118696,0x96),(119400,0x89),(120112,0x88),(121064,0xc3),
               (121848,0xc1),(121904,0xc3),(123060,0xf0),(124124,0x06)))
    connected(((28528,0x21),(29908,0x39),(31316,0x39),(33468,0x02)))
    require(item(124124,6)[0]=='generation9' and struct.unpack_from('<3I',raw,242440)==(981,320<<16,352<<16),
            'wrong Gen9 event')
    cube=item(118380,0x81)[2]; mask,*place=item(120112,0x88)[2]
    um,*uv,src,dst=item(119400,0x89)[2]; name,maps,mat=item(39872,0xd0)
    require(item(118696,0x96)[1:]==([name],(0,0)) and name=='mat.BWCheckerFB'
            and maps==[item(33468,2)[0]]+['']*6 and maps[0]=='tex.BWChecker'
            and mask==um==0 and src==dst==5 and floats(cube[4:])==[12,256,28]+[0]*6
            and floats(place)==IDENTITY[:6]+[-32,2,-40] and floats(uv)==[.125]*3+[0]*6
            and cube[:4]==(1,1,1,15) and mat[11]==0x10 and mat[28]==0xff000000,
            'unexpected source mesh/placement/UV/material')
    # Editorial IDs belong to this graph only. File offsets above identify source records.
    scaled=floats(cube[4:]);scaled[:3]=[v/16 for v in scaled[:3]]
    geo=dict(version=2,prototypes=[dict(id=1,kind='box',tessellation=list(cube[:3]),flags=cube[3],srt=scaled)],
             placements=[dict(prototype=1,material=1,source_pass=0,steps=[
                 dict(op='uv_srt',mask=um,srt=[16*v for v in floats(uv)[:3]]+floats(uv)[3:]),
                 dict(op='position_srt',mask=mask,srt=floats(place)[:6]+[v/16 for v in floats(place)[6:]])])],
             transform=IDENTITY)
    w,h,bg=item(28528,0x21)[2]
    require((w,h,bg)==(9,9,0xff000000),'wrong source base')
    rects=[]
    for off in (29908,31316):
        w=item(off,0x39)[2]
        require(w[6]==0xffffffff and w[9:]==(0,0),'wrong source brush')
        rects.append(dict(center=floats(w[:2]),radius=floats(w[2:4]),half_size=floats(w[4:6]),
                          rgba8=[255]*4,alpha=floats(w[7:8])[0],power=floats(w[8:9])[0]))
    img=dict(width=512,height=512,branches=[dict(base_rgba8=[0,0,0,255],rectangles=rects,transforms=[])],
             blur=[0,0],transforms=[])
    # Decode the animation graph, including both constants, named spline and the Y-only store.
    at=121156; boxes=[]
    for i in range(9):
        x,y,width,op,arg,kind,a,b=struct.unpack_from('<8I',raw,at); at+=32
        require(not (a or b),'unexpected animation payload')
        data=None
        if kind==3: data,=struct.unpack_from('<f',raw,at);at+=4
        if kind==4: data,at=string(raw,at)
        boxes.append((x,y,width,op,arg,kind,data))
    require(boxes==[(10,3,3,2,15,0,None),(10,4,3,24,0,3,.125),(10,5,3,21,0,0,None),
                    (10,6,3,25,0,4,'towerstomp'),(10,7,3,7,0,0,None),(4,8,3,5,6,0,None),
                    (10,8,3,24,0,3,32.),(4,9,10,11,0,0,None),(4,10,3,0x92,6,5,None)]
            and floats(item(121064,0xc3)[2])==IDENTITY,'unexpected model animation')
    require(struct.unpack_from('<4I',raw,254660)==(0,1,1,0) and string(raw,254676)==('towerstomp',254692)
            and struct.unpack_from('<2I',raw,254692)==(4,0),'wrong spline type/size')
    keys=list(struct.iter_unpack('<2f',raw[254700:254732]))
    motion=dict(version=2,clock=dict(numerator=5888,denominator=1875,remainder=START*5888%1875,
                  offset=START*5888//1875-(320<<16),span=32<<16),
                stages=[dict(scale=[1]*3,rotation_turns=[0]*3,translation=[0]*3,
                        terms=[dict(channel='transform.position',interpolation='linear',gain=2,
                                   phase=dict(multiply=4,add=0,repeat=True),keys=[[t,[0,y,0]] for t,y in keys])])])
    # Original, unreflected retained raster basis; Common's X reflection does not apply here.
    src=source_pose.load(raw); ph=source_pose.phase(SNAP,START); view=item(123060,0xf0)[2]
    eye=[curve.evaluate(v,ph)/16 for v in src[:3]]; eye[1]+=source_camera.shift(pulse_curves(raw),SNAP)
    turns=[curve.evaluate(v,ph) for v in src[3:]]
    return geo,img,motion,keys,dict(position=eye,rotation_turns=turns,zoom=floats(view[13:14])[0])


def graph(raw):
    geo,img,model,keys,cam=derive(raw)
    fixture=ROOT/'fixtures/graphs/channels15/bwsquare-motion-source.nwgraph'
    g,errors=compiler.parse_graph_text(fixture.read_text())
    require(not errors,'cannot read graph type scaffold')
    del g.nodes['common'];render=g.nodes['render'];del render.inputs['scene_translation']
    render.version='6.0.0'  # unshadowed source headlight, no synthetic shadow
    def prop(node,key,v):
        node.params[key]=[json.dumps(v,allow_nan=False,separators=(',',':'))]
    prop(g.nodes['mesh'],'recipe',geo);prop(g.nodes['pattern'],'recipe',img);prop(g.nodes['motion'],'transforms',model)
    render.params['duration_ticks']=[str(DURATION)];render.params['content_aspect']=['2','1']
    prop(render,'camera',dict(near=.0625,far=256,interpolation='hermite_time',time_scale=0,
                              keys=[dict(time=t,**cam) for t in (0,1)]))
    rows=[dict(id=i,kind='point',position=cam['position'],rotation_turns=[0]*3,rgb=[120/255]*3,
               gain=gain,range=2,shadow=False) for i,gain in ((1,1),(2,0))]
    prop(render,'lights',dict(rows=rows,shadow_size=512,shadow_near=.125,shadow_bias=0))
    prop(render,'receiver_materials',dict(version=1,rows=[dict(id=1,ambient=[0]*3,mesh_input='mesh',texture_input='texture')]))
    g.settings['nw06_output_width']='1920';g.settings['nw06_output_height']='1080'
    text=compiler.emit_semantic_graph_text(g)
    return text,keys


def verify(g,keys):
    require(not compiler.validate_graph_document(g),'not a valid stock graph')
    s=retained.read(g); require((s.width,s.height,s.duration)==(1920,1080,DURATION),'wrong bound/extent')
    faces=mesh.assembly_faces(s.assembly);require(len(faces)==6 and len(s.triangles)==12,'bad box')
    for _,_,f in faces:
        xyz=[(16*x+32,16*y-2,16*z+40) for x,y,z in f.positions]
        for side,axis,bound in ((0,0,-6),(1,0,6),(2,1,0),(3,1,256),(4,2,-14),(5,2,14)):
            if all(p[axis]==bound for p in xyz):break
        else: raise ValueError('wrong face')
        for (x,y,z),uv in zip(xyz,f.uv,strict=True):
            require(abs(x)==6 and y in (0,256) and abs(z)==14,'wrong source vertex')
            a,b=((14-z,256-y),(40+14+z,256-y),(6+x,14+z),(6+x,14-z),
                 (28+6+x,256-y),(68+6-x,256-y))[side]
            require(uv==(a/8,b/8,0.),'wrong source seam, winding or UV scale')
    times={0,DURATION-1,*range(0,DURATION,509)}
    for t,_ in keys:
        for i in range(4):
            center=round((320+(i+t)*8)*480000/23)-START
            times.update(k for k in range(center-2,center+3) if 0<=k<DURATION)
    maxerr=0.
    for t in times:
        _,_,stages=movement.evaluate(s.model_transform,t,DURATION)
        globalbeat=source_camera.f32(((START+t)*5888//1875)/65536)
        src=2*source_camera.linear(keys,globalbeat/8%1)
        maxerr=max(maxerr,abs(stages[0][2][1]-src))
    require(maxerr < .00007,'tower disagrees with source jump phase')
    from controls import check
    check(s,SNAP,require)
    plan=retained.lower_program(g)
    roles=[r.generated.entry_point for r in plan.shaders]
    require('RetainedCameraVS' in roles and 'RetainedImageStore15CS' in roles and
            'RetainedImageMip15CS' in roles and 'RetainedImageWorkCS' in roles,'dead mesh or texture')
    return len(times),maxerr,len(roles)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path)
    p.add_argument('--write',type=Path,help='write new graph, refusing overwrite');args=p.parse_args()
    with args.source.open('rb') as f:raw=f.read(1276505)
    text,keys=graph(raw)
    g,err=compiler.parse_graph_text(text);require(not err,'stock graph reopen')
    result=verify(g,keys)
    if args.write:
        with args.write.open('x',encoding='utf-8',newline='\n') as f:f.write(text)
    else:require(text.encode()==GRAPH.read_bytes(),'checked graph differs from original')
    print('PASS: 24 UV corners, 12 triangles, %d pulse samples (max error %.8g), %d stock source roles.' % result)


if __name__=='__main__':main()
