"""Re-author the independent canal meshes in Gen10b without sampling the target."""
import argparse
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from unittest.mock import patch

from source_inputs import IDENTITY, PIN, derive as base_operands, floats, parameters, require
from travel_camera import ASSET as CAMERA, DURATION, left_controls, literal_spline, phase

HERE=Path(__file__).resolve().parent
REPO=HERE.parents[5]
sys.path.insert(0,str(REPO/"tools"))
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_mesh as mesh
import nw13_film as film
import nw13_scene as common

ASSET=HERE/"travel-geometry.json"
POSE_SHA="5acd4d8e9f3523e3761f5ac291337cae4e80858276960c6149823c1466b2995c"
ANIM="4a1cadaef736b415b23830eb062b529c47e4d5ec4073d44c76d79460356e4064"
OWNERS={
    1161:(140600,0x9d),1162:(140668,0x96),1165:(141192,0xd0),1166:(141560,0x88),
    1167:(141656,0xc3),1168:(142076,0x01),1171:(142316,0x01),1173:(142484,0xc1),
    1179:(143208,0xc3),1180:(143300,0xc3),1183:(143532,0xc1),1186:(143744,0xf0),
    1349:(160948,0x81),1358:(161784,0x96),1361:(162276,0xa5),1363:(162472,0xb0),
    1366:(162704,0xc1),1367:(162760,0x02),
}


def ensure_input(raw, child, parent):
    ax,ay,aw,ap=struct.unpack_from("<4I",raw,OWNERS[child][0]+8)
    bx,by,bw,bp=struct.unpack_from("<4I",raw,OWNERS[parent][0]+8)
    require(ap==bp and ay+1==by and max(ax,bx)<min(ax+aw,bx+bw),
            f"unexpected source connection {child} -> {parent}")
    return ax


def source(project):
    raw=project.read_bytes()
    require(hashlib.sha256(raw).hexdigest()==PIN and struct.unpack_from("<3I",raw,242880)==
            (1176,416<<16,448<<16),"wrong source or event")
    controls,_,_=left_controls(raw)
    o={i:parameters(raw,*where) for i,where in OWNERS.items()}
    for child,parent in ((1161,1162),(1162,1166),(1166,1167),(1167,1173),(1168,1173),
            (1173,1179),(1171,1180),(1180,1183),(1179,1183),(1183,1186),
            (1363,1366),(1366,1367)):
        ensure_input(raw,child,parent)
    require(ensure_input(raw,1180,1183)<ensure_input(raw,1179,1183)
            and ensure_input(raw,1168,1173)<ensure_input(raw,1167,1173),"original scene order changed")
    require(o[1168][1]==o[1171][1]==[o[1367][0]]==["scene.generationcanal"],
            "the two source instances must share the same canal Store")
    require(o[1161][2]==(3,1,1) and o[1162][1]==[o[1165][0]]==["mat.rtg10roehre2"]
            and o[1162][2]==(0,0) and o[1165][1]==["rt.g10roehre"]+[""]*6
            and o[1165][2][0]==0x300,"unexpected panel owner or target")
    require(hashlib.sha256(raw[141656:142076]).hexdigest()==ANIM and floats(o[1167][2])==IDENTITY,
            "unexpected panel transform or ordered animation")
    # Gen10b has a second source grid, not the Gen10a placement inherited by
    # changing a name. The original C++ LOAD/SPLINE initializes the absent W
    # lane to zero. The stored boxes write pos.z from the spline Z, then
    # pos.x = -W + 2.5. Parent -1/4 roll maps local X into world -Y.
    start=141656+52+4+36
    for cmd,store,param,v in ((2,0,0,None),(2,0,0,None),(25,0,4,b"campos10r"),(25,0,4,b"campos10r"),
            (8,0,0,None),(0x94,6,5,None),(24,0,3,0xbf800000),(24,0,3,0x40200000),(0x91,6,5,None)):
        h=struct.unpack_from("<8I",raw,start);start+=32
        require(h[3:6]==(cmd,store,param),"wrong panel animation lane or operation")
        if isinstance(v,bytes):
            n,=struct.unpack_from("<I",raw,start)
            require(n==len(v) and raw[start+4:start+4+n]==v,"wrong panel spline")
            start+=4+((n+3)&~3)
        elif v is not None:
            require(struct.unpack_from("<I",raw,start)==(v,),"wrong panel transform constant")
            start+=4
    require(start==142076,"wrong panel animation extent")
    transforms=[floats(o[i][2]) for i in (1180,1179)]
    require(transforms==[[1,1,1,0,0,-.25,-160,5,0],[1,1,1,0,0,-.25,-192,5,0]],
            "unexpected outer canal transforms")
    require(o[1358][1]==["mat.BWSquareChecker"] and o[1363][2]==(0,),
            "canal wall texture owner or source shadow flag changed")
    base=base_operands(project)["canal_wall"]  # existing true source/UV input
    require(base["transform"]==transforms[0] and base["prototypes"][0]["id"]==1349,
            "source wall reused from wrong space")
    # Use one rigid origin: stock v6 rejects unrebased vertices beyond its
    # finite domain. The origin is restored before combining with R13's camera.
    origin=[-160,0,0]
    wall=dict(base,transform=IDENTITY,placements=[])
    for outer in transforms:
        p=deepcopy(base["placements"][0])
        rebased=outer[:6]+[x-o for x,o in zip(outer[6:],origin,strict=True)]
        p["steps"].append(dict(op="position_srt",mask=0,srt=rebased))
        wall["placements"].append(p)
    mask,*srt=o[1166][2]
    panel=dict(version=2,prototypes=[dict(id=1161,kind="grid",tessellation=[1,1,1],flags=3,srt=IDENTITY)],
               placements=[dict(prototype=1161,material=1165,source_pass=0,
                                steps=[dict(op="position_srt",mask=mask,srt=floats(srt))])],
               transform=[1,1,1,0,0,-.25,-192-origin[0],2.5,0])
    # The moving translation is not a stock wire in this JSON wrapper: it
    # consumes the shared, separately editable Common Z lane by explicit reference.
    return dict(source_origin=origin,walls=wall,panel=panel,panel_z_from=dict(camera=CAMERA.name,track="position_track",axis=2)),controls


def triangles(recipe, origin):
    a=retained.assembly(recipe,version=2)
    faces=mesh.assembly_faces(a)
    ready=[]
    for material,instance,f in faces:
        pts=[mesh.srt(p,a["transform"]) for p in f.positions]
        for j in range(2,len(pts)):
            ready.append((material,instance,tuple(
                ((-(x+origin[0])/16,(y+origin[1])/16,(z+origin[2])/16)
                 for x,y,z in (pts[0],pts[j-1],pts[j])))))
    return a,faces,ready


def verify_geometry(authored):
    o=authored["source_origin"]
    require(o==[-160,0,0],"bad source origin")
    wall, faces, w=triangles(authored["walls"],o)
    panel, pf, p=triangles(authored["panel"],o)
    require(len(w)==104 and len(faces)==52 and len(p)==4 and len(pf)==2,"wrong source triangle count")
    for instance,bounds in ((0,(8.25,10.25)),(1,(10.25,12.25))):
        verts=[v for _,i,tri in w if i==instance for v in tri]
        limits=tuple((min(xs),max(xs)) for xs in zip(*verts))
        require(all(abs(a-b)<1e-6 for actual,ref in zip(limits,(bounds,(-.0625,0),(-.125,.125)))
                    for a,b in zip(actual,ref)),"wall motion, scale or origin lost")
    u=[f.uv for _,i,f in faces if i==0]
    v=[f.uv for _,i,f in faces if i==1]
    require(u==v and all(material==433 for material,_,_ in w),"world tile placement changed local UV or owner")
    bounds=tuple((min(xs),max(xs)) for xs in zip(*(x for _,_,tri in p for x in tri)))
    require(all(abs(a-b)<1e-6 for actual,ref in zip(bounds,((12.,12.),(-1.5234375,1.5234375),(-2.03125,2.03125)))
                for a,b in zip(actual,ref)) and all(material==1165 for material,_,_ in p),
            "panel composed source space, material or extent lost")
    return (wall,panel),(w,p)


def stock_check(authored,cooked):
    # Existing v6 is only a geometry-admission fixture. Its one static
    # texture role and continuous camera are not Gen10b's live material
    # bindings. No fixture frame is rendered; no fixture file is modified.
    fixture=REPO/"fixtures/graphs/channels15/neutral-two-point.nwgraph"
    original=fixture.read_bytes()
    digests=[]
    with tempfile.TemporaryDirectory() as tmp:
        for tag,mat,expected in zip(("walls","panel"),(433,1165),cooked,strict=True):
            doc=compiler.load_graph(fixture)
            doc.nodes["mesh"].params["recipe"]=[json.dumps(authored[tag],separators=(",",":"))]
            program=json.loads(doc.nodes["render"].params["receiver_materials"][0])
            require(len(program["rows"])==1,"unexpected stock validation fixture")
            program["rows"][0]["id"]=mat
            doc.nodes["render"].params["receiver_materials"]=[json.dumps(program,separators=(",",":"))]
            graph=Path(tmp)/(tag+"-admission.nwgraph")
            graph.write_text(compiler.emit_semantic_graph_text(doc),encoding="utf-8")
            result=subprocess.run([sys.executable,"-B",str(REPO/"tools/nodewerkc.py"),"validate",str(graph)],
                                  capture_output=True,text=True,check=False)
            status=json.loads(result.stdout)
            require(result.returncode==0 and status["valid"] and not status["diagnostics"],
                    f"stock admission lost {tag}: {status['diagnostics']}")
            admitted=retained.read(compiler.load_graph(graph))
            count={"walls":104,"panel":4}[tag]
            geo,=admitted.ranges
            require(admitted.assembly==expected and len(admitted.triangles)==count
                    and (geo["material"],geo["source_pass"],geo["index_count"])==(mat,0,3*count),
                    "stock reader changed the exact geometry and range binding")
            digests.append(status["semantic_digest"])
    require(fixture.read_bytes()==original,"stock source was modified")
    return digests


def sub(a,b):
    return tuple(x-y for x,y in zip(a,b,strict=True))


def cross(a,b):
    x,y,z=a; u,v,w=b
    return y*w-z*v,z*u-x*w,x*v-y*u


def dot(a,b):
    return sum(x*y for x,y in zip(a,b,strict=True))


def intersection(origin,d,a,b,c):
    e,f=sub(b,a),sub(c,a)
    p=cross(d,f); det=dot(e,p)
    if abs(det)<1e-10:
        return None
    r=sub(origin,a); q=cross(r,e)
    u=dot(r,p)/det; v=dot(d,q)/det
    depth=dot(f,q)/det
    return depth if depth>0 and u>=0 and v>=0 and u+v<=1 else None


def witness(cooked,controls):
    raw=CAMERA.read_bytes()
    require(hashlib.sha256(raw).hexdigest()==POSE_SHA,"expected the exact R13 camera")
    bank=json.loads(raw)
    shot=bank["cameras"][0]["shots"][0]
    labels=("wall_1180","wall_1179")
    # Capture the actual stock Common primary rays, not a second local
    # camera handedness convention. Intercept trace before testing geometry;
    # neither the fixture's objects nor its returned colors are evidence.
    fixture=REPO/"samples/theta/generation5.nwgraph"
    original=fixture.read_bytes()
    doc=compiler.load_graph(fixture)
    scene=json.loads(doc.nodes["film"].params["scene"][0])
    require(scene["duration_ticks"]==DURATION and len(scene["cameras"])==1,"wrong camera-admission shell")
    scene["cameras"]=[dict(bank["cameras"][0],id=scene["cameras"][0]["id"])]
    doc.nodes["film"].params["scene"]=[json.dumps(scene,separators=(",",":"))]
    root,=compiler._reachable_shader_roots(doc)
    oracle=film.FrameOracle(doc,root,width=1920,height=1080)
    renderer=oracle.renderer
    camera,=oracle.scene.shots
    require(camera.id==shot["id"] and renderer.samples==1 and oracle.scene.film_camera_optics is None,
            "expected stock single-sample full-frame camera")
    eye=camera.position_track
    # Copy only the common world Z into a stock editable object track.
    move=common._parse_track("transform.position",dict(keys=[
        dict(tick=k.tick,value=[0,0,k.value[2]],interpolation=k.interpolation) for k in eye.keys]),DURATION)
    ref=literal_spline(controls[2])
    for t in (0,54123,187112,225041,225042,DURATION//2,530021,DURATION):
        require(abs(move.value_at(t)[2]-ref(phase(t))/16)<1/1024,"original shared Z mismatch")

    w,panel=cooked
    def cast(t,x,y,*,static_panel=False,omit=None,mirror=False):
        if mirror:
            # At full-frame pixel centers this is exactly the old sign on
            # screen X. Keep stock Y, near clipping and lens unchanged.
            x=renderer.width-1-x
        rays=[]
        def record(origin,direction,*,max_distance):
            rays.append((origin,direction,max_distance))
            return None
        with patch.object(renderer,"trace",side_effect=record):
            renderer.render_region(t,(x,y,x+1,y+1))
        (origin,d,limit),=rays
        z=0. if static_panel else move.value_at(t)[2]
        hits=[]
        for label,tri in [(labels[i],tri) for _,i,tri in w]+[
                ("panel_1167",tuple((a,b,c+z) for a,b,c in tri)) for _,_,tri in panel]:
            if label==omit:
                continue
            depth=intersection(origin,d,*tri)
            if depth is not None and depth <= limit:
                hits.append((depth,label))
        if not hits:
            return None
        depth,label=min(hits)
        # Compare to the independent source wall-top or vertical panel
        # plane, rather than counting a hit on any triangle as a match.
        expected=((12-origin[0])/d[0] if label=="panel_1167" else -origin[1]/d[1])
        if abs(depth-expected)<1e-6:
            return label,tuple(a+depth*b for a,b in zip(origin,d,strict=True))
        return label,None

    pane="panel_1167"
    for x,y,label,remaining in ((959,650,labels[0],pane),(959,607,labels[1],pane),(859,580,pane,None)):
        result=cast(0,x,y)
        omitted=cast(0,x,y,omit=label)
        require(result and result[0]==label and result[1] is not None
                and (omitted[0] if omitted else None)==remaining,
                f"unproven camera/world witness or omission for {label}")
        print("geometric witness at tick 0:",x,y,result)
    correct=cast(0,859,580)
    wrong=cast(0,859,580,mirror=True)
    require(correct[1][2]<-.4 and wrong and wrong[0]==pane and wrong[1] is not None and wrong[1][2]>.4,
            "the wrong-handed ray must reach the opposite side of the panel")
    t,x,y=180000,379,540
    result=cast(t,x,y)
    require(result and result[0]==pane and result[1] is not None
            and result[1][2]<-2.03125 and cast(t,x,y,static_panel=True) is None
            and cast(t,x,y,omit=pane) is None,
            "true panel motion does not distinguish the frozen or omitted control")
    mirrored,mirrored_frozen=cast(t,x,y,mirror=True),cast(t,x,y,mirror=True,static_panel=True)
    require(mirrored and mirrored_frozen and mirrored[0]==mirrored_frozen[0]==pane
            and mirrored[1] is not None and mirrored_frozen[1] is not None and mirrored[1][2]>1.16
            and math.dist(mirrored[1],mirrored_frozen[1])<1e-9,
            "the wrong-handed former witness must not distinguish the moving and frozen panel")
    require(fixture.read_bytes()==original,"stock camera shell was modified")
    print("moving-panel geometric witness:",t,x,y,result,"wrong-hand control:",mirrored)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project",type=Path)
    parser.add_argument("--write",type=Path,help="write an independent editable geometry copy")
    parser.add_argument("--engine",type=Path,help="verify the pinned original werkkzeug3 source bytes")
    args=parser.parse_args()
    authored,controls=source(args.project)
    if args.engine:
        for name,seal in (
            ("kdoc.cpp","753909ae33e15cf1065bdc5496c5a202e53d0d64722a1b11f63bc9351938a30f"),
            ("_types.hpp","2b85dc13279451748e209ff1c99a7f9405fc55ce4a80e57f56bca45065ddead3"),
        ):
            require(hashlib.sha256((args.engine/name).read_bytes()).hexdigest()==seal,
                    f"mismatched original implementation: {name}")
    if args.write:
        with args.write.open("x",encoding="utf-8",newline="\n") as out:
            out.write(json.dumps(authored,indent=2)+"\n")
    else:
        require(json.loads(ASSET.read_bytes())==authored,"checked-in geometry differs from source")
    operands,display=verify_geometry(authored)
    digests=stock_check(authored,operands)
    witness(display,controls)
    print("104 canal-wall triangles, 4 panel triangles; stock source admission",*digests)


if __name__=="__main__":
    main()
