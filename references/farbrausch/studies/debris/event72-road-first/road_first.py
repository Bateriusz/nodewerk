"""One exact source exposure of the Event72 upper road surface, not an animated master."""
import argparse
from hashlib import sha1,sha256
import json
import math
from pathlib import Path
import struct
import sys

NAMES={'debris_9241.k':('c325456c7fd64acc471aae210107ad9aaa168f01',1),
       'debris_9241_c.k':('8d1b57b9aa7469464fd70a02102df126871fd39a',0)}
BEG='references/farbrausch/studies/debris'
FIRST='0e2b11943b3f7d0b0f1a95e866fa29b1ab8a184e9c65597ebbe5ac20c826b849'
BRANCH=(7713,7704,7694,7654,7747,7743,7737,7732,7723,7797,7790,7785,7771,
        13497,13496,13495,13492,13479,13472,13471,13468,13465)
RANGE=(2350324,2585357)
ACTIVE=(160,176,0x3d99999a,0x3f800000)

def need(x,reason):
    if not x:
        raise ValueError(reason)

def f32(n):
    return struct.unpack('<f',struct.pack('<f',n))[0]

def from_bits(i):
    return struct.unpack('<f',struct.pack('<I',i))[0]

def read_road(data,name,exposure):
    b=data
    tag,buzz=NAMES[name]
    need(sha1(f'blob {len(b)}\0'.encode()+b).hexdigest()==tag,'wrong official project')
    # Reuse the published, source-exact narrow check for the true event,
    # primary Buzz clock, camera scope and authored two moving/one fixed lamp.
    rows,_,w=exposure.inspect(data,name)
    need(rows[72]==ACTIVE,'not Event 72 actual exposure')
    i=24
    def read(n):
        nonlocal i
        q=struct.unpack_from('<'+'I'*n,b,i)
        i+=4*n
        return q
    def string():
        nonlocal i
        n,=read(1)
        need(n<=16384 and i+n<=len(b),'invalid source string')
        s=b[i:i+n].decode('latin1')
        i+=4*((n+3)//4)
        return s
    _,pc,total,_=read(4)
    read(4)
    for _ in range(pc):
        read(8)
        string();string();string()
    # Highest selected road ops and the lighting control. The mate named
    # stores are globally occurrence-unique in the two content-pinned projects.
    same,stores,out={}, {},[]
    for z in range(total):
        h=read(13)
        n=string()
        vm=h[6]
        links=[string() for _ in range(vm>>12&15)]
        raw=read(vm&255)
        for _ in range(h[9]+(vm>>20&7)):
            string()
        anim=[]
        for _ in range(h[10]):
            a=read(8)
            k=a[5]
            v=string() if k==4 else read({0:0,1:4,2:1,3:1,5:0,6:2,7:2}[k])
            anim.append((a,v))
        out.append((h,n,links,raw,anim))
        if not h[11]:
            same.setdefault((h[5],h[7],h[3]),[]).append(z)
            if n:
                stores.setdefault(n,[]).append(z)
    def children(z):
        h,_,links,*_=out[z]
        res=[]
        for j in same.get((h[5],h[7],h[3]-1),()):
            a=out[j][0]
            if a[2]>=h[2]+h[4] or a[2]+a[4]<=h[2]:
                continue
            if a[8]:
                c=children(j)
                if not c:
                    continue
                j=c[0]
            res.append(j)
        return sorted(res,key=lambda j:out[j][0][2])+[x for k in links if k for x in stores.get(k,())]
    for a,c in zip(BRANCH,BRANCH[1:]):
        need(c in children(a),'road source edge '+str((a,c)))
    for n,z in (('wadsvdfsvcxxcv',7747),('wyfcbcbcvv',7797),('o.street.00',13497),
                ('m.concrete.darkspots03',24162)):
        need(stores[n]==[z],'duplicate actual named store '+n)
    need(24162 in children(13468),'road material is not assigned in source')
    fl=lambda z:tuple(map(from_bits,out[z][3]))
    neutral=(1,1,1,0,0,0,0,0,0)
    need(fl(7785)==neutral[:6]+(-260,0,0) and fl(7743)==fl(7737)==neutral,'road scene placement')
    need(all(not out[z][4] for z in BRANCH if z!=7743),'unexpected additional road animation')
    anim=[(a[3],a[4],from_bits(v[0]) if v else None) for a,v in out[7743][4]]
    need(anim==[(2,0,None),(24,0,64.0),(148,6,None)],'source parent phase translation')
    # Grid geometry, UV scale/translation, X×2/Z×2 copies, XYZ center,
    # normal recompute and exact top-side road material.
    need(out[13465][3]==(2,16,16) and out[13468][3]==(0,8)
         and fl(13471)[:10]==(0,96,96,96,0,0,0,3,0,-5)
         and fl(13472)==(0,256,256,256,.5,0,0,0,0,0)
         and fl(13479)[:9]==neutral[:6]+(256,0,0) and out[13479][3][9]==2
         and fl(13492)[:9]==neutral[:6]+(0,0,256) and out[13492][3][9]==2
         and out[13495][3]==(0,7) and out[13496][3]==(0,),
         'exact four-square grid/UV/centering recipe')
    # Original three lights have no shadow flag. Existing Common exact finite
    # receiver contract requires policy v2; no light is allowed to cast.
    need([w[n][6] for n in (7653,7706,7707)]==[0,0,0],'source shadow behavior changed')
    return dict(raw={z:out[z][3] for z in (7743,7737,7785,13465,13468,13471,13472,13479,13492,13495,13496)},
                ambient=w[7671][0],phase_bits=rows[72][2],confirmed_ops=list(BRANCH))

def param(text,key):
    p='  param '+key+' '
    return json.loads(json.loads(next(v[len(p):] for v in text.splitlines() if v.startswith(p))))

def set_param(text,key,value):
    p='  param '+key+' '
    token=json.dumps(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False))
    return '\n'.join(p+token if v.startswith(p) else v for v in text.split('\n'))

def construct(repo,info,*,source_exposure=None):
    leaf=repo/BEG/'event72-first-exposure'/'event72-first.nwgraph'
    raw=leaf.read_bytes()
    need(sha256(raw).hexdigest()==FIRST,'one tick base owner')
    text=raw.decode() if source_exposure is None else source_exposure
    scene,prod=param(text,'scene'),param(text,'production')
    scene['bounds']['maximum'][0]=17
    donor=(repo/BEG/'visuals-02'/'visuals-02.nwgraph').read_text()
    dr_scene,dr_prod=param(donor,'scene'),param(donor,'production')
    obj0=[p for p in dr_scene['objects'] if p['id'].startswith('street_13497_')]
    rs0=dr_prod['finite_receivers']['objects']
    old_mat,=(m for m in dr_scene['materials'] if m['id']=='road_24162')
    material={**old_mat}
    rgb=lambda packed:[((packed>>s)&255)/255 for s in (16,8,0)]
    material['emission']=[a*c for a,c in zip(rgb(info['ambient']),material['base_color'][:3],strict=True)]
    scene['materials'].append(material)
    phase=from_bits(info['phase_bits'])
    q_shift=f32(64*phase)
    uv=[]
    positions={}
    for o in obj0:
        ident=o['id']
        a,z=map(int,ident.rsplit('_',2)[-2:])
        # Center op bitmask7 normalizes the source 2×2 repeats to ±128.
        # Independently corroborate removing donor Event52 chart/placement.
        dx,dy,dz=o['transform']['position']
        x,y,Z=(-128+256*a,0,-128+256*z)
        need((-(x+174)/32,(y-.25-3)/32,(Z-42)/32)==(dx,dy,dz),'upstream donor is not this same source road')
        center=(-(x-260)/32,0,f32(Z+q_shift)/32)
        new='event72_'+ident
        scene['objects'].append(dict(id=new,material='road_24162',geometry='event72_road_carrier',
                                     transform=dict(position=center)))
        rule,=(r for r in rs0 if r['object']==ident)
        need(rule==dict(object=ident,axis='y',front=1,uv_min=[99,0],uv_max=[3,96]),'source UV/front rule')
        uv.append({**rule,'object':new})
        positions[new]=center
    need(len(positions)==4,'road placements')
    prod.update(finite_receivers=dict(version=1,objects=uv),
                point_shadow_casters=dict(version=2,exclude=list(positions),lights=[]))
    prod['rendering']['shadows']=True  # receiver machinery only, empty light set casts none
    text=set_param(set_param(text,'scene',scene),'production',prod)
    text=text.replace('  input geometry cube_7676_geom.out\n','  input geometry event72_exposure_bank.out\n',1)
    extra='''node event72_road_carrier nw.geom.box@1.0.0 frequency=initialization residency=logical
  param half_extents 4 0.001953125 4
node event72_exposure_bank nw.geom.library@1.0.0 frequency=initialization residency=logical
  input a cube_7676_geom.out
  input b event72_road_carrier.out
'''
    text=text.replace('node image ',extra+'node image ',1)
    text+='layout event72_road_carrier 40 280\nlayout event72_exposure_bank 175 175\n'
    return text,positions

def probe(repo,text,positions):
    import nw03_compiler as compiler
    import nw13_film as film
    import nw13_scene as ns
    import nw20_composition as comp
    import nw20_whole_film as whole
    import film_finite_receivers as receiver

    raw=(repo/BEG/'event72-first-exposure'/'event72-first.nwgraph').read_text()
    orig,full=param(raw,'scene'),param(text,'scene')
    need(orig['cameras']==full['cameras'] and orig['lights']==full['lights']
         and orig['objects']==full['objects'][:1]
         and param(raw,'production')['camera_optics']==param(text,'production')['camera_optics'],
         'base view/cube/lights changed')
    def oracle(source,label):
        doc,errors=compiler.parse_graph_text(source,source_name=label)
        need(doc is not None and not errors,'invalid study graph '+label)
        roots=compiler._reachable_shader_roots(doc)
        need(len(roots)==1 and roots[0].operator_id==film.OPERATOR,'not the intended graph')
        return film.FrameOracle(doc,roots[0])
    tested=oracle(text,'event72-road-first.nwgraph')
    isolated=oracle(raw,'event72-first.nwgraph')
    renderer=tested.renderer
    top=[]
    for name,(x,y,z) in positions.items():
        hit=renderer.trace((x+1,1,z-1),(0,-1,0))
        need(hit is not None and hit.object_id==name and hit.normal==(0.,1.,0.)
             and hit.distance==1 and hit.uv==(39.0,36.0),'finite top road geometry/UV '+name)
        below=renderer.trace((x+1,-1,z-1),(0,1,0))
        shadow=renderer.trace((x+1,1,z-1),(0,-1,0),point_occlusion=True)
        need(below is None and shadow is None,'invalid reverse/occlusion road response')
        top.append(dict(id=name,point=hit.position,uv=hit.uv))
    need(renderer.trace((-0.125,1,-1),(0,-1,0)) is None,'finite actual world edge became infinite')
    detector=(4.125,1,0.075)
    real=renderer.trace(detector,(0,-1,0))
    need(real is not None and real.object_id=='event72_street_13497_1_0','real shifted Z seam')
    reset=param(text,'scene')
    for o in reset['objects'][1:]:
        p=o['transform']['position']
        p[2]+= -0.15000009536743164
    bad=oracle(set_param(text,'scene',reset),'reset-phase-negative.nwgraph').renderer
    wrong=bad.trace(detector,(0,-1,0))
    need(wrong is not None and wrong.object_id=='event72_street_13497_1_1' and wrong.uv!=real.uv,
         'phase reset is not distinguished')
    ray_samples=[]
    camera=ns.camera_state(tested.scene,0)
    forward=ns._normalize(camera.forward)
    right=ns._normalize(ns._cross(forward,camera.up))
    up=ns._normalize(ns._cross(right,forward))
    tan=math.tan(math.radians(camera.fov_degrees)*0.5)
    L,T,W,H=tested.scene.film_camera_optics.rectangle(*((1920,1080)))
    for y in (660,780,900):
        for x in (480,960,1440):
            box=(x,y,x+1,y+1)
            _,z,_=tested.sample(0,box)
            _,negative,_=isolated.sample(0,box)
            ny=(1-2*(y-T+.5)/H)*tan
            nx=(2*(x-L+.5)/W-1)*tan*camera.aspect
            ray=ns._normalize(tuple(f+r*nx+v*ny for f,r,v in zip(forward,right,up,strict=True)))
            distance=-camera.position[1]/ray[1] if ray[1]<0 else -1
            q=tuple(a+d*distance for a,d in zip(camera.position,ray,strict=True))
            if distance>0 and any(abs(q[0]-p[0])<4 and abs(q[2]-p[2])<4 for p in positions.values()):
                expected=distance*ns._dot(ray,forward)
                if math.isinf(negative[0]):
                    need(abs(z[0]-expected)<2e-7,'real viewport road position is wrong')
                    ray_samples.append(dict(pixel=[x,y],depth=z[0],source_without_road='sky'))
    need(len(ray_samples)>=3,'insufficient positive/no-road viewport controls')
    pixels,z,_=tested.sample(0,(960,22,961,23))
    need(pixels[:3]==[0,0,0] and math.isinf(z[0]),'base aperture changed')
    target='event72-road-first.nwgraph'
    identity=sha256(text.encode()).hexdigest()
    _,_,duration,source=comp._linked_graph(lambda *unused:text.encode(),target,1920,1080)
    need(duration==1 and source=={'graph':identity},'ordinary linked source failed')
    clip=comp.Clip('shot','Four road faces only',target,0,1,0,text,source)
    _,scratch,shaders,_=whole.scene_program(clip,0,16,1)
    need([sh.entry_point for sh in shaders]==['CSMain','FilmPrepare','FilmRefit']
        and shaders[0].hlsl.count(receiver.MARKER)==1
        and not any(receiver.MARKER in sh.hlsl for sh in shaders[1:]),'wrong actual finite-road shader role')
    return dict(graph=identity,extent=[1920,1080],event72_only_local_tick0=True,
                retained_same_camera_cube_and_lights=True,positions=positions,geometry_top_face=top,
                analytic_vs_renderer_viewport=ray_samples,phase_seam_control=dict(correct=real.object_id,
                reset=wrong.object_id,uv=real.uv,reset_uv=wrong.uv),lowered_roles={
                   sh.entry_point:dict(sha256=sh.hlsl_sha256,bytes=len(sh.hlsl.encode())) for sh in shaders},
                linked_prepared_bytes=scratch,closed_holds=['full Buzz road motion','original concrete texture','CZ4 combination',
                   'full shot and master','DXIL and device'])

if __name__=='__main__':
    a=argparse.ArgumentParser()
    for arg in ('repo','inputs'):
        a.add_argument('--'+arg,type=Path,required=True)
    a.add_argument('--out',type=Path)
    opt=a.parse_args()
    base=opt.repo/BEG/'event72-first-exposure'
    sys.path[:0]=[str(base),str(opt.repo/'tools')]
    import derive
    left,right=[read_road((opt.inputs/n).read_bytes(),n,derive) for n in NAMES]
    need(left==right,'actual selected source occurrences differ')
    text,positions=construct(opt.repo,left)
    record=probe(opt.repo,text,positions)
    if opt.out:
        (opt.out/'event72-road-first.nwgraph').write_text(text)
        (opt.out/'receipt.json').write_text(json.dumps(record,indent=2)+'\n')
    print(json.dumps(record,indent=2))
