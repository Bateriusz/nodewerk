"""Event 83: source-verified selected opaque scene and full camera carrier."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import json, math, struct

ROOT = 'references/farbrausch/studies/debris'
def authority(repo, inputs):
    p = repo / ROOT / 'event82-town/event82.py'
    raw = p.read_bytes()
    assert sha256(raw).hexdigest() == '46ca9d231fb28606221f1fff1d83346415a51e3822cafa1dc349af2ee692539a'
    src = raw.decode()
    src = src[:src.index('    active=[(i,r[0])')].replace(
        '    for i,(h,*_) in enumerate(ops):',
        '    camera=None\n    for i,(h,*_) in enumerate(ops):\n        if i==5434: camera=b[pos:pos+h[12]]')
    ns = {}; exec(compile(src+'    return ops,rows,child,camera,live\n', str(p), 'exec'), ns)
    need, f = ns['need'], ns['F']
    routes = [(5461,5452,5434),(5452,5444,5425,5783,5782,5775,5764,5757,19724,19717,19707,19691,19678),
              (5452,5444,5425,5783,5782,5779,5770,13497,13496,13495,13492,13479,13472,13471,13468,13465),
              (5452,5444,5426,5402,5382),(5402,5383),
              (5452,5444,5425,5783,5782,5778,5769,5762,5754,5614,5610)]
    cubes = ns['CUBES']
    routes.extend(x for x in ns['PATHS'] if x[0]==19678)
    ids = set().union(*routes,cubes)
    answers = []
    for name in ns['NAMES']:
        ops,rows,child,camera,live=ns['authority']((inputs/name).read_bytes(),name)
        active=[i for i,(row,_,_) in enumerate(rows) if row[0] in live and not row[10]
                and row[1]<(576<<16) and row[2]>(560<<16)]
        need(active==[83] and rows[83][0][:6]==(5461,560<<16,576<<16,0,0x3f800000,0)
             and rows[83][1:]==('cam.noise.01nn',(0,0x3f000000,0)),'exact sole event and half phase')
        need(sha256(camera).hexdigest()=='f3b7ca5e5d8679cb2e3920c3e819ef09cfdebb262bb55c9b02a3d0a5236c9fcc'
             and struct.unpack_from('<4I',camera)==(7,3,1,0),'seven literal Euler zoom keys')
        for path in routes:
            need(all(y in child(x) and not ops[x][0][10] for x,y in zip(path,path[1:])),str(path))
        need(ops[19707][3]==(0,5) and child(19691)==[19678,19679,19677], 'full source center')
        twins={19632:19663,19623:19645,19624:19646,19625:19647,19626:19648,
           19627:19642,19628:19643,19629:19644}
        need(child(19679)[0]==19663 and child(19677)[0]==19664 and
             set(child(19664))==set(twins.values())-{19663} and
             all(ops[k][3][4:]==ops[v][3][4:] and ops[v][3][:4]==(1,1,1,5)
                 for k,v in twins.items()),'center includes actual overlay twins')
        need(child(19633)==[19623,19624,19625,19626] and child(19634)==[19627,19629,19628],'opaque draw groups')
        need(all(m in child(k) for k,m in ((19651,31512),(19641,12050),(19650,31580),(13468,24162))), 'actual material owners')
        need(all(ops[k][0][0]==0x89 and ops[k][3][-2:]==(5,5) for k in (19665,19667,19666,13471)), 'source UV transforms are not world transforms')
        need(all(ops[k][0][0]==0x81 and ops[k][3][:4]==(1,1,1,15) for k in cubes),'closed source boxes')
        d=lambda k:tuple(map(f,ops[k][3]))
        need(d(5775)==(1,1,1,0,0,0,120,0,-12) and d(5764)==(0,1.25,1.25,1.25,0,0,0,0,0,0),'actual different placement')
        need(d(5778)==(1,1,1,0,0,0,-11.25,0,-12.375) and d(5769)==(1,1,1,0,0,0,12,0,56)
             and child(5610)==[5603,5604,5600,5602], 'distinct Event83 outer cluster transform, same original donor root')
        need(d(5779)==(1,1,1,0,0,0,0,-.125,0) and d(5426)==(1,1,1,0,0,0,-24,0,0)
             and ops[5382][3][6]==2 and ops[5452][3][:2]==(4,3),'actual road/light/viewport')
        need(ops[13465][3]==(2,16,16) and d(13472)==(0,256,256,256,.5,0,0,0,0,0)
             and d(13479)[:9]==(1,1,1,0,0,0,256,0,0) and ops[13479][3][9]==2
             and d(13492)[:9]==(1,1,1,0,0,0,0,0,256) and ops[13492][3][9]==2
             and ops[13495][3]==(0,7),'original road repeat and center')
        answers.append((camera,{k:ops[k][3] for k in ids}))
    need(answers[0]==answers[1],'author twins disagree')
    return answers[0], cubes, f

def make(repo, inputs, include_cluster=True):
    (camera,rows),cubes,F=authority(repo,inputs)
    duration=470064 # carrier, crop only first 235032 ticks
    rgb=lambda v:[(v>>s&255)/255 for s in (16,8,0)]
    chart=lambda p:(-p[0]/32,p[1]/32,p[2]/32)
    keys=[]
    for i in range(7):
        _,t,x,y,z,rx,ry,rz,zoo=struct.unpack_from('<I8f',camera,64+36*i)
        keys.append([t,chart((x,y,z)),[rx,ry,rz],zoo])
    objects=[]; half={}
    raw=[tuple(map(F,rows[i])) for i in cubes]
    cx=.5*(min(m[10]-.5*m[4] for m in raw)+max(m[10]+.5*m[4] for m in raw))
    cz=.5*(min(m[12]-.5*m[6] for m in raw)+max(m[12]+.5*m[6] for m in raw))
    assert (cx,cz)==(-50.,-39.)
    for i,material in cubes.items():
        d=tuple(map(F,rows[i])); sx,sy,sz=d[4:7]; x,y,z=d[10:13]; assert d[7:10]==(0,0,0)
        name=f'box_{i}'; half[name]=[v*1.25/64 for v in (sx,sy,sz)]
        center=chart((120+(x-cx)*1.25,(y+sy/2)*1.25,-12+(z-cz)*1.25))
        objects.append(dict(id=f'house_{i}',geometry=name,material=f'm_{material}',transform=dict(position=center)))
    uv=[]
    for i,x in enumerate((-128,128)):
        for j,z in enumerate((-128,128)):
            name=f'road_{i}_{j}'
            objects.append(dict(id=name,geometry='road_13497',material='m_24162',transform=dict(position=chart((x,-.125,z)))))
            uv.append(dict(object=name,axis='y',front=1,uv_min=[99,0],uv_max=[3,96]))
    half['road_13497']=[4,.001953125,4]
    ambient=rgb(rows[5383][0]); palette={24162:(.32,.32,.32),12050:(.325,.285,.269),31512:(.351,.328,.315),31580:(.395,.369,.346)}
    if include_cluster:
        # Re-derive the admitted common source donor from BOTH pinned projects,
        # not from a frozen graph or another viewport's actual world placement.
        import importlib.util
        spec=importlib.util.spec_from_file_location('event82_source',repo/ROOT/'event82-town/event82.py')
        donor=importlib.util.module_from_spec(spec); spec.loader.exec_module(donor)
        donor_text=donor.entry(repo,inputs)
        donor_scene=donor.read_param(donor_text,'scene')
        cluster=[o for o in donor_scene['objects'] if o['id'].startswith(('ms03_','ms02_','village_'))]
        assert len(cluster)==35
        # The source occurrence uses the same inner (12,0,56) translation
        # plus a different outer (-11.25,0,-12.375) translation; all rotations
        # and repeats are identical before this outer chart.
        delta=chart((-11.25,0,-12.375))
        for obj in cluster:
            assert set(obj)=={'id','geometry','material','transform'}
            name=obj['geometry']
            prefix='node '+name+' '
            size=donor_text.split(prefix,1)[1].splitlines()[1].removeprefix('  param half_extents ')
            h=[float(n) for n in size.split()]
            assert name not in half or half[name]==h
            half[name]=h
            obj['id']='cluster_'+obj['id']
            obj['transform']['position']=[a+b for a,b in zip(obj['transform']['position'],delta,strict=True)]
            objects.append(obj)
        for material in donor_scene['materials']:
            if material['id'] in {o['material'] for o in cluster}:
                key=int(material['id'].removeprefix('m_'))
                palette[key]=tuple(material['base_color'][:3])
    materials=[dict(id=f'm_{k}',base_color=[*v,1],roughness=1.,specular=0.,metallic=0.,emission=[a*c for a,c in zip(ambient,v,strict=True)]) for k,v in palette.items()]
    lamp=tuple(map(F,rows[5382]))
    lamps=[dict(id='point_5382',type='point',color=rgb(rows[5382][8]),range=lamp[10]/32,intensity=lamp[9],position=chart((lamp[3]-24,lamp[4],lamp[5])))]
    pos=keys[0][1]
    scene=dict(format='nw13.scene',version=1,tick_rate_hz=48000,duration_ticks=duration,cuts=[0],
               bounds=dict(minimum=[-9,-1,-9],maximum=[9,4,9]),objects=objects,lights=lamps,materials=materials,
               cameras=[dict(id='camera_5434',shots=[dict(id='noise_83_carrier',start_tick=0,end_tick=duration,position=pos,
                   target=[pos[0],pos[1],pos[2]+1],up=[0,1,0],projection=dict(aspect=2,far=128,near=.125/32,fov_degrees=math.degrees(2*math.atan(.5))))])])
    zero=[0,0,0]
    prod=dict(geometry_budget={},rendering=dict(epsilon=.0005,height=1080,width=1920,max_distance=224,max_steps=96,
                 miss_radiance=rgb(rows[5452][2]),reflection_bounces=0,samples=1,shadows=True,work_profile='production-v1'),
              camera_optics=dict(version=3,mode='layered_zoom',content_aspect=[2,1],phase=[0,1,duration],keys=keys,
                 layers=[dict(mode=35,frequency=zero,amplitude=zero),dict(mode=1,frequency=zero,amplitude=zero)]),
              finite_receivers=dict(version=1,objects=uv),point_shadow_casters=dict(version=2,exclude=[o['object'] for o in uv],lights=['point_5382']))
    param=lambda p:json.dumps(json.dumps(p,sort_keys=True,separators=(',',':'),allow_nan=False))
    text=(repo/ROOT/'bridge-opnv/bridge-opnv.nwgraph').read_text().split('node film ')[0]
    text+=f'node film nw.shader.film@1.0.0 frequency=frame residency=logical\n  param production {param(prod)}\n  param scene {param(scene)}\n  input geometry wire_{len(half)-2:02d}.out\n'
    for k,h in half.items():text+=f'node {k} nw.geom.box@1.0.0 frequency=initialization residency=logical\n  param half_extents '+' '.join(map(str,h))+'\n'
    names=list(half)
    for i,k in enumerate(names[1:]):
        left=names[0] if not i else f'wire_{i-1:02d}'
        text+=f'node wire_{i:02d} nw.geom.library@1.0.0 frequency=initialization residency=logical\n  input a {left}.out\n  input b {k}.out\n'
    return text+'node image nw.render.film@1.0.0 frequency=frame residency=gpu\n  input shader film.out\nnode present nw.render.present@1.0.0 frequency=frame residency=gpu\n  input image image.image\nlayout film 490 170\nlayout image 680 170\nlayout present 890 170\n'

if __name__=='__main__':
    p=ArgumentParser();p.add_argument('--repo',type=Path,required=True);p.add_argument('--inputs',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--original',action='store_true'); a=p.parse_args()
    a.out.write_text(make(a.repo,a.inputs,not a.original))
