"""Generate one isolated editable Theta Gen9 white grid from exact source peers."""
from copy import deepcopy
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import sys

HEAD='bd79493862efe178a82a7d3c206a35ce7485254b'
SOURCE='abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48'
EVENT='e4a782ba4d82063378bcbb55830366574446890a1453d11c63dc01e462ee836d'
PINS={
    'generation9.nwgraph':'c745acb119a3f9e4269d76ed73453390c20fb01ed429c0ab5c5907dbddf75f44',
    'source_camera.py':'4af1f644661a037d0b20552d2f884316083b595590c10b4b766347c45c566e70',
    'source_pose.py':'cd976f479f8856dc5600031d39457c5765676a536fa124ad4ae5cbdc6dc604a9',
    'late/terminal/terminal-clear.nwgraph':'520823efc70fc00f49da9e622991dd5793f22e538f0af9ddd3811d2e55a985dd',
    'late/terminal/terminal.nwgraph':'03bf1f5d93cde00763015a03179ef8d711cc484e11fa6578cba309ae0a4c2fa1',
    'late/terminal/terminal-clock.song.json':'760e946f6448b5c18f6cfc87db3b7f6655516eb10b6cb83b2d5bfee11022d025',
}
PATHS=((956,119504,0x9d),(963,120208,0x96),(973,121468,0x88),
       (977,121848,0xc1),(978,121904,0xc3),(980,123060,0xf0),(981,124124,0x06))
START=(320*480000+22)//23
STOP=(352*480000+22)//23
DURATION=STOP-START
EXTENT=(1920,1080)


def need(ok,message):
    if not ok:
        raise ValueError(message)


def digest(b):
    return sha256(b).hexdigest()


def read(path,maximum,expected):
    # This generator is for trusted local source/checkout names, not an
    # authority service. Cap each file and use its pinned preimage.
    with path.open('rb') as f:
        raw=f.read(maximum+1)
    need(len(raw)<=maximum and digest(raw)==expected,f'wrong pinned input: {path.name}')
    return raw


def floats(words):
    return struct.unpack(f'<{len(words)}f',struct.pack(f'<{len(words)}I',*words))


def source(raw):
    def item(at,opcode):
        h=struct.unpack_from('<13I',raw,at)
        need(h[0]==opcode and not any(h[7:10]),f'wrong original operator at {at}')
        names=[];p=at+52
        for _ in range(1+((h[6]>>12)&15)):
            n,=struct.unpack_from('<I',raw,p); need(n<=32,'oversize source name')
            names.append(raw[p+4:p+4+n].decode('ascii'));p+=4+(n+3&~3)
        return h,names,struct.unpack_from(f'<{h[6]&255}I',raw,p)
    rows=[item(off,op) for _,off,op in PATHS]
    for x,y in zip(rows,rows[1:]):
        a,b,w,q=x[0][2:6];c,d,v,r=y[0][2:6]
        need(q==r and d==b+1 and max(a,c)<min(a+w,c+v),'source adjacency changed')
    event=raw[242440:242552]
    need(digest(event)==EVENT and struct.unpack_from('<3I',event)==(981,320<<16,352<<16)
         and struct.unpack_from('<2f',event,len(event)-8)==(0.,1.)
         and rows[-1][1]==['generation9'],'wrong half-open original phase')
    grid,bind,scale,add,root,view,gate=rows
    material=item(18304,0xd0)
    w=material[2]
    need(grid[2]==(3,1,1) and bind[1]==['','mat.White'] and bind[2]==(0,0)
         and material[1]==['mat.White']+['']*7 and material[0][10]==0
         and w[:3]==(0x300,0,0) and w[8:21]==(0,0x10,*[0]*11)
         and w[28]==0xffffffff and w[48:50]==(1,0),'wrong double Grid/white draw contract')
    need(scale[2][0]==0 and floats(scale[2][4:7])==(0,0,0)
         and root[2]==(0x3f800000,)*3+(0,)*6 and len(view[2])==18
         and view[2][:3]==(3,3,0xff808080) and view[2][11:13]==(0,0)
         and view[2][13]==view[2][14],'wrong render/transform family')
    return floats(scale[2][1:4]),floats(scale[2][7:10]),floats(view[2][13:14])[0]


def pulse_curves(raw):
    # Decode Y lanes once from the same controlled project bytes. The other
    # lanes are structural peers and never feed the authored camera lift.
    spans=((251388,251584,'echo2'),(254732,254964,'stompecho'))
    result={}
    for begin,end,name in spans:
        header=struct.unpack_from('<5I',raw,begin)
        n=header[-1]; p=begin+20
        need(header[:4]==(0,3,1,0) and raw[p:p+n]==name.encode(),'wrong camera pulse')
        p+=(n+3)&~3
        for axis in range(3):
            count,zero=struct.unpack_from('<2I',raw,p); p+=8
            need(2<=count<=32 and not zero and p+8*count<=end,'wrong camera pulse keys')
            rows=tuple(struct.iter_unpack('<2f',raw[p:p+8*count]));p+=8*count
            need(all(a[0]<b[0] for a,b in zip(rows,rows[1:])),'nonmonotone camera pulse')
            if axis==1:result[name]=rows
        need(p==end,'wrong camera pulse byte extent')
    return result


def norm(a):
    d=math.hypot(*a)
    return tuple(x/d for x in a)


def cross(a,b):
    return tuple(a[j]*b[k]-a[k]*b[j] for j,k in ((1,2),(2,0),(0,1)))


def projected(eye,forward,x,y,plane,zoom):
    # Independent equation intersects the original world plane in view-Z
    # units; unlike the shader this does not use a normalized world ray,
    # packed dual basis, carrier AABB, or the renderer's hit result.
    f=norm(forward);r=norm(cross(f,(0,1,0)));v=cross(r,f)
    nx=(2*(x+.5)/1920-1)/zoom
    ny=(1-2*(y+.5)/1080)/(zoom*2*960/1080)
    d=tuple(a+nx*b+ny*c for a,b,c in zip(f,r,v,strict=True))
    t=(plane-eye[1])/d[1]
    return t,eye[0]+t*d[0],eye[2]+t*d[2]


def run(repo,project,out):
    base=repo/'references/farbrausch/studies/theta/visual'
    data={name:read(base/name,320000,h) for name,h in PINS.items()}
    raw=read(project,1276504,SOURCE); scale,offset,zoom=source(raw)
    sys.path.insert(0,str(base))
    sys.path.insert(0,str(repo/'tools'))
    import source_camera
    import source_pose
    import nw03_compiler as c
    import nw13_audio as audio
    import nw13_film as film
    import nw13_scene
    import nw20_composition as comp
    import nw20_whole_film as whole
    def load(name):
        g,e=c.parse_graph_text(data[name].decode('utf-8'))
        need(g is not None and not e,f'wrong stock template {name}')
        return g
    canvas=load('late/terminal/terminal-clear.nwgraph')
    source_graph=load('generation9.nwgraph')
    holder=canvas.nodes['film'];enclosure=canvas.nodes.pop('unseen_stock_owner')
    enclosure.node_id='grid_956_enclosure'
    enclosure.params['half_extents']=['0.4','0.125','0.9']
    canvas.nodes[enclosure.node_id]=enclosure
    holder.inputs['geometry']=(enclosure.node_id,'out')
    src=json.loads(source_graph.nodes['film'].params['scene'][0])
    scene=json.loads(holder.params['scene'][0]);production=json.loads(holder.params['production'][0])
    shot,=src['cameras'][0]['shots']
    need(src['duration_ticks']==DURATION and shot['start_tick']==0 and shot['end_tick']==DURATION
         and shot['projection']['near']==.125/16 and abs(shot['projection']['fov_degrees']-
         math.degrees(2*math.atan(1080/(zoom*2*960))))<1e-10
         and len(shot['position_track']['keys'])==len(shot['target_track']['keys'])==792,
         'published camera phase or slopes changed')
    ox,oy,oz=(-offset[0]/16,offset[1]/16,offset[2]/16)
    sx,sz=(scale[0]/16,scale[2]/16)
    support={'origin':[-sx/2,0,-sz/2],'u':[sx,0,0],'v':[0,0,sz],'corners':4,
             'corner2':[1,1],'sides':'both'}
    production['finite_patches']={'version':1,'prototypes':[{'geometry':enclosure.node_id,'faces':[support]}]}
    production['rendering']['max_distance']=24
    # Exact white in the stock CPU model, not an archived rendered pixel.
    # Common always adds a .025 pedestal, even with no lights and base RGB 0.
    scene.update(duration_ticks=DURATION,cameras=src['cameras'],
                 materials=[dict(id='mat_white',base_color=[0,0,0,1],
                                 emission=[1-.025]*3,roughness=1,metallic=0)],
                 objects=[dict(id='grid_956',geometry=enclosure.node_id,material='mat_white',
                               transform=dict(position=[ox,oy,oz],rotation=[0,0,0],scale=[1]*3))])
    def configure(g,s,p):
        for k,v in (('scene',s),('production',p)):
            g.nodes['film'].params[k]=[json.dumps(v,allow_nan=False,separators=(',',':'))]
        return film.FrameOracle(g,g.nodes['film'])
    oracle=configure(canvas,scene,production)
    eye_curve=source_pose.load(raw);pulses=pulse_curves(raw)
    probes=((0,960,540,False),(145000,840,540,True),(145000,990,540,False),
            (505000,1200,612,True),(505000,1500,612,False),(600000,240,684,True),
            (667825,960,540,True))
    controls=[]
    for t,x,y,wanted in probes:
        rgba,z=oracle.renderer.render_region(t,(x,y,x+1,y+1));z=z[0]
        cam=nw13_scene.camera_state(oracle.scene,t)
        phase=source_pose.phase(t,START)
        (ex,ey,ez),ef=source_pose.exact(eye_curve,phase)
        eye=ex,ey+source_camera.shift(pulses,t),ez
        angles=math.degrees(source_pose.angle(cam.forward,ef))
        need(math.dist(cam.position,eye)<.001 and angles<.022,'wrong source phase, eye or look')
        dx=[]; physical=[]
        for pos,fw in ((cam.position,cam.forward),(eye,ef)):
            even,a,b=projected(pos,fw,x,y,oy,zoom)
            hit=.0078125<even<20 and abs(a-ox)<sx/2 and abs(b-oz)<sz/2
            need(hit==wanted,'original plane and authored ray visibility disagree')
            dx.append(even);physical.append([a,b])
        need(math.isfinite(z)==wanted and (not wanted or
             abs(z-dx[0])<2e-6 and all(abs(v-1)<1e-7 for v in rgba)),
             'stock frame hit/depth/material differs from editable source support')
        controls.append(dict(local_tick=t,master_tick=t+START,phase=phase,xy=[x,y],
                            stock_rgba=rgba,view_z=z if wanted else None,
                            source_pose_plane_sample=physical[1]))
    changed=deepcopy(production)
    changed['finite_patches']['prototypes'][0]['faces'][0]['sides']='front'
    reversed_side=configure(deepcopy(canvas),scene,changed)
    original=oracle.renderer.render_region(505000,(1200,612,1201,613))
    wrong=reversed_side.renderer.render_region(505000,(1200,612,1201,613))
    need(math.isfinite(original[1][0]) and math.isinf(wrong[1][0]),'surface got replaced by one face or enclosure')
    material=deepcopy(scene);material['materials'][0]['emission']=[0,0,0]
    no_colour=configure(deepcopy(canvas),material,production).renderer.render_region(505000,(1200,612,1201,613))
    need(no_colour[1]==original[1] and no_colour[0]==[.025,.025,.025,1.],
         'white must belong to material, not background or fixed overlay')

    shell=load('late/terminal/terminal.nwgraph');song=json.loads(data['late/terminal/terminal-clock.song.json'])
    song['duration_ticks']=DURATION
    need(len(song['instruments'])==len(song['tracks'])==len(song['tracks'][0]['notes'])==1
         and song['instruments'][0]['gain']==song['tracks'][0]['notes'][0]['velocity']==0,
         'clock must not introduce audible content')
    clock=digest(audio.compile_to_nwas(song))
    shell.nodes['plate'].params.update(duration=[str(DURATION)],production=['gen9-white-grid.nwgraph'],
                                      label=['Theta source Grid 956 / Event 36 (isolated)'])
    shell.nodes['score'].params.update(source=['white-grid-clock.song.json'],sha256=[clock])
    # New detached output only. No raw source, compiled assets or baked pixels.
    out.mkdir()
    files={'gen9-white-grid.nwgraph':c.emit_semantic_graph_text(canvas),
           'white-grid-preview.nwgraph':c.emit_semantic_graph_text(shell),
           'white-grid-clock.song.json':json.dumps(song,separators=(',',':'),sort_keys=True)+'\n'}
    for n,v in files.items():
        with (out/n).open('x',encoding='utf-8',newline='\n') as f:f.write(v)
    checked=c.load_graph(out/'white-grid-preview.nwgraph');composition=comp.read(checked)
    need(composition.end==composition.score_end==DURATION and len(composition.clips)==1
         and composition.clips[0].local_start==0 and not composition.titles and not composition.glare,
         'detached original clock bind failed')
    roles=whole.lower_program(checked,composition,whole.overlay_atlas(composition,EXTENT),EXTENT)[5]
    need(roles,'empty stock FHD source lowering')
    return {'parent':HEAD,'source_event':36,'operator_route':[p[0] for p in PATHS],
            'source_material':{'name':'mat.White','byte_offset':18304,'textures':0},
            'absolute_half_open':[START,STOP],'finite_plane_world':{'center':[ox,oy,oz],'size_xz':[sx,sz]},
            'roles_fhd_source_only':len(roles),'clock_only_silent':clock,'sampled_ray_controls':controls,
            'single_wrong_winding_refused':True,'mute_material_keeps_depth':True,
            'sha256':{n:digest((out/n).read_bytes()) for n in files}}


if __name__=='__main__':
    print(json.dumps(run(*(Path(s).resolve() for s in sys.argv[1:])),
                     indent=2,sort_keys=True,allow_nan=False))
