"""Interior source-ray lighting control against a frozen-entry rig; no device run."""
import sys
import numpy as np
from derive_rig import HERE, BASE, require

sys.path.insert(0,str(HERE.parent/'blau-raum-fx1-entry-object'))
from check_object import compiler, read_scene, triangles, geo


def check():
    actual=read_scene(compiler.load_graph(HERE/'late-rig.nwgraph'))
    entry=read_scene(compiler.load_graph(BASE/'room.nwgraph'))
    span,=actual.camera["source_euler"].windows
    require((actual.duration,span.master_begin,span.cut_begin_q16,span.cut_end_q16)==(1,8911503,26768384,26768385),
            'single exact source tick')
    require([a[0] for a in actual.lights]==['directional','directional','point','point'],'source light order')
    pr=actual.camera['projection_scale']
    x,y=840.5,390.5
    d=np.array([(2*x/1024-1)/pr[0],(1-2*y/1024)/pr[1],1])
    v0,v1,v2=np.moveaxis(triangles(actual),1,0)
    ab,ac=v1-v0,v2-v0
    cross=np.cross(d,ac); det=np.einsum('ij,ij->i',ab,cross)
    ids=np.flatnonzero(det>1e-10)
    ab,ac,det,cross,t=ab[ids],ac[ids],det[ids],cross[ids],-v0[ids]
    u=np.einsum('ij,ij->i',t,cross)/det; q=np.cross(t,ab)
    v=(q@d)/det; z=np.einsum('ij,ij->i',ac,q)/det
    inside=np.flatnonzero((u>1e-5)&(v>1e-5)&(u+v<1-1e-5)&(z>=.03125)&(z<=64))
    i=inside[np.argmin(z[inside])]
    require(ids[i]==1753 and abs(z[i]-2.765138)<1e-5,'nearest legal triangle, not a projected-box hit')

    proto=actual.prototypes[0]
    corners=np.frombuffer(proto.index_bytes,'<u4').reshape(-1,3)[ids[i]]
    packed=np.frombuffer(proto.vertex_bytes,'<f4').reshape(-1,8).astype(float)[corners]
    p,n=packed[:,:3].copy(),packed[:,3:6].copy()
    for path in actual.path(actual.groups[0].scene):
        for stage in path.transform.stages:
            M=np.array(geo.matrix(stage))
            p=p@M[:3,:3]+M[3,:3]; n=n@np.linalg.inv(M[:3,:3]).T
    n/=np.linalg.norm(n,axis=1,keepdims=True)
    bary=np.array([1-u[i]-v[i],u[i],v[i]])

    def last_point(scene):
        _,light=scene.lights[3]
        toward=np.array(light['position'])-p
        dist=np.linalg.norm(toward,axis=1)
        require(all((dist>=2**-8)&(dist<=light['range'])),'all stations inside actual point-light range')
        lambert=np.maximum(0,(n*toward/dist[:,None]).sum(axis=1))
        return float(bary@lambert)*light['amplitude']

    v,wrong=last_point(actual),last_point(entry)
    require(abs(v-.018560066)<1e-5 and abs(wrong-.833884443)<1e-5,
            'late point light materially changes Lambert weight vs frozen owner')
    print(f'PASS triangle {ids[i]}, depth {z[i]:.6f}, gain-weighted Lambert {v:.6f} vs frozen-entry {wrong:.6f}')


if __name__=='__main__':
    check()
