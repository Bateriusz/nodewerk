"""One stock Render11 lower and sparse independent CPU geometry controls, not playback."""
import argparse
from hashlib import sha256
from pathlib import Path
import math
import struct
import sys

import numpy as np

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[4]/"tools"))
import nw03_compiler as compiler
import nw06_raster_generated as geo
import nw06_raster_hierarchy_scene as stock
import nw06_raster_hierarchy_program as lowering
from nw06_source_tcb import evaluate_q16

def require(ok,why):
    if not ok:
        raise ValueError(why)

def project(scene, group_id, phase, *, wrong=None):
    camera=scene.camera["source_euler"]
    camera_position=np.array(evaluate_q16(camera.position,phase))/65536
    radians=np.array(evaluate_q16(camera.angles,phase))/65536
    camera_axes=np.array(geo.rotation(radians/(2*math.pi)))
    group=scene.groups[group_id]
    mesh=scene.prototypes[group.prototype]
    pts=np.frombuffer(mesh.vertex_bytes,"<f4").reshape((-1,8))[:,:3].astype(float)
    if wrong=="pretransform":
        # Misusing the geometry previously baked for the other shot.
        old=0x3afd/65536
        new=0x19ba/65536
        pts=(pts-np.array([0,-49780/65536,0]))*old/new+np.array([30785/65536,-184577/65536,68096/65536])
    path=list(scene.path(group.scene))
    if wrong=="order":
        path[0],path[1]=path[1],path[0]
    if wrong=="parent":
        path=path[:-1]
    for node in path:
        for i,stage in enumerate(node.transform.stages):
            values=dict(stage)
            if i==len(node.transform.stages)-1 and node.transform.rotation:
                values["rotation_turns"]=np.array(evaluate_q16(node.transform.rotation,0 if wrong=="frozen" else phase))/65536
            affine=np.array(geo.matrix(values))
            pts=pts@affine[:3,:3]+affine[3,:3]
    view=(pts-camera_position)@camera_axes.T/4
    projected=np.column_stack(((view[:,0]*scene.camera["projection_scale"][0]/view[:,2]+1)*512,
                               (1-view[:,1]*scene.camera["projection_scale"][1]/view[:,2])*512,view[:,2]))
    ix=np.frombuffer(mesh.index_bytes,"<u4").reshape((-1,3))
    return projected[ix]

def depths_at(tris, point, *, winding=1):
    a,b,c=np.moveaxis(tris,1,0); p=np.array(point)
    ab=b[:,:2]-a[:,:2]; ac=c[:,:2]-a[:,:2]; ap=p-a[:,:2]
    area=ab[:,0]*ac[:,1]-ab[:,1]*ac[:,0]
    hit=(winding*area>1e-8) & np.all(tris[:,:,2]>.03125,axis=1)
    ticks=np.flatnonzero(hit)
    l=(ap[ticks,0]*ac[ticks,1]-ap[ticks,1]*ac[ticks,0])/area[ticks]
    r=(ab[ticks,0]*ap[ticks,1]-ab[ticks,1]*ap[ticks,0])/area[ticks]
    # Do not use any exact edge (top-left rule isn't modeled here).
    interior=(l>1e-5)&(r>1e-5)&(1-l-r>1e-5)
    if not np.any(interior):
        return ()
    ids=ticks[interior]; l=l[interior]; r=r[interior]
    return tuple(sorted(1/((1-l-r)/a[ids,2] + l/b[ids,2] + r/c[ids,2])))

def controls(scene):
    require([g.prototype for g in scene.groups]==[0,1] and [len(p) for p in scene.materials]==[2,1],"original ordered group and pass ownership")
    require([(mat["blend"],mat["depth"],mat["cull"]) for passes in scene.materials for mat in passes]
            ==[("replace","read_write","back"),("smooth","read_write","back"),("replace","read_write","back")],
            "stock pass and occlusion policy")
    phase=32768
    actor,beam=project(scene,0,phase),project(scene,1,phase)
    require(min(t[:,:,2].min() for t in (actor,beam))>scene.camera["near"],"chosen controls do not model clipping")
    candidates=np.unique(np.round(actor[:,:,:2].mean(axis=1)[::47]-.5).astype(int),axis=0)+.5
    results=[]
    for winding in (1,-1):
        for p in candidates:
            if not all(0<=v<1024 for v in p):
                continue
            depths=depths_at(actor,p,winding=winding)
            # Original bar and actor need not overlap. This is actual
            # self-occlusion, with ray/triangle hits separated in depth.
            if len(depths)>=2 and depths[-1]-depths[0]>.015 and not depths_at(beam,p,winding=winding):
                results.append((winding,tuple(map(float,p)),round(float(depths[0]),6),round(float(depths[-1]),6)))
                break
        else:
            raise ValueError("need a robust actual self-occlusion witness")
    alternatives={mode:float(np.max(np.abs(actor-project(scene,0,phase,wrong=mode))))
                  for mode in ("frozen","order","parent","pretransform")}
    require(all(v>5 for v in alternatives.values()),"wrong baked pose/order/parent indistinguishable")
    # Grouped-raster mode 2 uses ONE, INV_SRC_COLOR, not source alpha.
    rgb=(48,120,190); overlay=(200,40,87)
    actual=tuple(round(w+v*(255-w)/255) for v,w in zip(rgb,overlay,strict=True))
    require(actual!=(48,120,190) and actual!=(200,40,87),"layering control did not distinguish replace/smooth")
    return results,alternatives,actual

def main():
    cli=argparse.ArgumentParser(description=__doc__); cli.add_argument("graph",type=Path)
    p=cli.parse_args().graph
    doc,errors=compiler.parse_graph_text(p.read_text(),source_name=str(p))
    require(doc and not errors,"unreadable stock graph")
    scene=stock.read_scene(doc)
    extent=1920,1080
    program=lowering.lower(scene,doc,extent)
    pipeline=[op.operands[-1].value for op in program.initialization if op.opcode=="init.create_graphics_pipeline_state"]
    require(pipeline==[12,14,12],"emitted draw-state order differs")
    require(program.duration==728166 and len(program.projection_windows)==1
            and program.projection_windows[0].master_begin==8945252,"ending timeline changed")
    print("counts",[(p.vertices,p.index_count) for p in scene.prototypes],scene.forecast)
    print("lowered",len(program.shaders),sum(len(s.generated.hlsl.encode()) for s in program.shaders),pipeline)
    print("sparse independent geometry controls",controls(scene))

if __name__=="__main__":
    main()
