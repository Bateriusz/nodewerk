"""One real Water key-7 sample, old/new geometry and scope controls, no playback."""
import json,math,re,sys
from pathlib import Path
import numpy as np


def need(x,message):
    if not x: raise ValueError(message)


def verify(project,old_path,new_path):
    study=project/'references/farbrausch/studies/candytron/blau-raum-fx1-entry-object'
    sys.path.insert(0,str(study));sys.path.insert(1,str(project/'tools'))
    from check_object import compiler,read_scene,ray,geo
    from nw06_source_tcb import read_curve,evaluate_q16
    before=old_path.read_text();after=new_path.read_text()
    nodes=r'(?m)(^node (?:actor_cage|camera) [^\n]+\n  param recipe )[^\n]*'
    frozen=lambda text: re.sub(nodes,r'\1<REVIEWED FIELD>',text)
    need(frozen(before)==frozen(after),'non-actor and non-camera product graph bytes changed')
    cam=lambda text: json.loads(json.loads(re.search(r'(?m)^node camera [^\n]+\n  param recipe (.*)$',text)[1]))
    a,b=cam(before),cam(after)
    old_eye=a['position']['base_q16']
    true_eye=b['position']['base_q16']
    a['position']['base_q16']=true_eye
    need(a==b and old_eye==[0,0,-155264] and true_eye==[0,0,-621057],
         'only removal of the extra coordinate normalization is admitted')
    old,new=(read_scene(compiler.load_graph(p)) for p in (old_path,new_path))
    need(old.forecast==new.forecast and old.materials==new.materials and
         new.forecast['roles']==55 and new.forecast['source_bytes']==1630208,'changed stock role/source envelope or material')
    window,=new.camera['source_euler'].windows
    tick=4865856
    q=(tick*147//160)*65536//20045
    phase=(q-window.cut_begin_q16)*65536//(window.cut_end_q16-window.cut_begin_q16)
    keys=dict(version=1,keys=[[0,[0x4900,0,0]],[0x8eb8,[0x8800,0,0]],[65536,[0xf900,0,0]]],
              base_q16=[0,0,0],tension_q16=0xf000,continuity_q16=0)
    need(phase==28768 and evaluate_q16(read_curve(keys,'Water Spline59'),phase)[0]==32768,
         'known exact historical key-seven time')
    def triangles(sc,g):
        m=sc.prototypes[g.prototype]
        v=np.frombuffer(m.vertex_bytes,'<f4').reshape(-1,8)[:,:3].astype(float)
        for part in sc.path(g.scene):
            t=part.transform
            for i,base in enumerate(t.stages):
                s=dict(base)
                if i+1==len(t.stages):
                    for key,val in (('rotation_turns',t.rotation),('translation',t.translation)):
                        if val:s[key]=np.array(evaluate_q16(val,phase))/65536
                tr=np.array(geo.matrix(s));v=v@tr[:3,:3]+tr[3,:3]
        camera=sc.camera['source_euler']
        ang=np.array(evaluate_q16(camera.angles,phase))/65536
        v=(v-np.array(evaluate_q16(camera.position,phase))/65536)@np.array(geo.rotation(ang,turns=False)).T/4
        return v[np.frombuffer(m.index_bytes,'<u4').reshape((-1,3))]
    actual,room=[triangles(new,g) for g in new.groups]
    old_actor=triangles(old,old.groups[0])
    lo=float(actual[:,:,2].min()); hi=float(actual[:,:,2].max())
    need(.03125<lo<hi and float(old_actor[:,:,2].max())<0,
         'the sourced eye must place this previously hidden actor in front of the camera')
    source_vector=np.array([0,-41920,621057],dtype=float)
    source_vector/=np.linalg.norm(source_vector)
    basis=np.array(geo.rotation([4417/65536,0,0],turns=False))[2]
    need(float(np.max(np.abs(basis-source_vector)))<3e-6,'Q16 look-at basis differs from source mode4')
    point=(429.5,365.5); projection=new.camera['projection_scale']
    front,destination,hidden=[float(ray(t,point,projection)[0]) for t in (actual,room,old_actor)]
    need(abs(front-1.50958100869158)<1e-6 and abs(destination-18.234985343937797)<1e-6 and math.isinf(hidden),
         'expected interior actor-first depth and negative eye control')
    from nw06_raster_hierarchy_program import lower
    def emitted(doc,sc):
        out=lower(sc,doc,(1920,1080))
        return len(out.shaders),sum(len(s.generated.hlsl.encode()) for s in out.shaders)
    old_doc=compiler.load_graph(old_path); new_doc=compiler.load_graph(new_path)
    print('FHD direct lowered HLSL role and bytes:',emitted(old_doc,old),emitted(new_doc,new))
    print('exact source key7 tick:',tick,'camera-space z span:',lo,hi,'depths at',point,
          'actor',front,'room',destination,'old hidden',hidden)
    print('unchanged linked ABI forecast',new.forecast['roles'],new.forecast['source_bytes'])


if __name__=='__main__':
    verify(*(Path(x).resolve() for x in sys.argv[1:]))
