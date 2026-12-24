"""Reconstruct Gen10b's moving producer operands, without executing its target."""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

import travel_camera as travel
from source_inputs import ASSET as GEN10A, IDENTITY, derive, floats, parameters, require
from travel_geometry import REPO, triangles
import nw03_compiler as compiler
import nw06_frame_color_source as frame_color
import nw06_retained_mesh as mesh
import nw06_retained_motion as affine
import nw06_retained_pose_bank as poses
import nw13_audio

HERE = Path(__file__).resolve().parent
ASSET = HERE / "travel-writer.json"
ORIGIN = [-160,0,0]
ROOTS = {
    1155:(139820,0xf0),1156:(139948,0xf0),1158:(140392,0xeb),1159:(140464,0xea),
    1160:(140520,0x26),1163:(140752,0x02),1164:(140824,0xd0),1165:(141192,0xd0),
    1167:(141656,0xc3),1169:(142160,0x01),1170:(142240,0x01),1175:(142624,0x06),1176:(142696,0x06),
    1178:(143140,0x9d),1182:(143448,0x96),1185:(143664,0x26),1186:(143744,0xf0),
    1187:(144464,0xf0),1188:(145184,0x88),1189:(145280,0x01),1190:(145356,0xc3),
    1191:(145776,0x01),1192:(145860,0xe4),1193:(146272,0xe4),1194:(146684,0xc1),
    1195:(146740,0xeb),1196:(146812,0xea),1197:(146868,0x01),1199:(147016,0xc3),
    1200:(147108,0xea),1201:(147332,0x02),1203:(147484,0x06),1204:(147556,0xf0),
    1209:(148108,0xeb),1215:(148580,0x02),1367:(162760,0x02),
}


def connection(raw, child, parent):
    ax,ay,aw,ap=struct.unpack_from("<4I",raw,ROOTS[child][0]+8)
    bx,by,bw,bp=struct.unpack_from("<4I",raw,ROOTS[parent][0]+8)
    require(ap==bp and ay+1==by and max(ax,bx)<min(ax+aw,bx+bw),
            f"unexpected writer route {child} -> {parent}")
    return ax


def program(raw, records, ident, end, rows):
    at=ROOTS[ident][0]
    require(struct.unpack_from("<I",raw,at+40)==(len(rows),),f"changed animation count {ident}")
    at+=52+4+4*len(records[ident][2])
    for command,slot,typ,value in rows:
        h=travel.PARAM.unpack_from(raw,at); at+=travel.PARAM.size
        require(h[3:7]==(command,slot,typ,int(value==0x40200000)),f"changed animation order/mask {ident}")
        if isinstance(value,bytes):
            n,=struct.unpack_from("<I",raw,at)
            require(n==len(value) and raw[at+4:at+4+n]==value,"wrong writer spline owner")
            at+=4+((n+3)&~3)
        elif value is not None:
            require(struct.unpack_from("<I",raw,at)==(value,),"wrong writer operand")
            at+=4
    require(at==end,f"wrong writer animation extent {ident}")


def source(project):
    raw=project.read_bytes()
    curves,_,_=travel.left_controls(raw)
    records={ident:parameters(raw,*where) for ident,where in ROOTS.items()}
    for a,b in ((1155,1158),(1159,1163),(1170,1175),(1169,1176),(1196,1201),(1209,1215),(1204,1209),(1199,1204),
                (1194,1199),(1188,1190),(1182,1188),(1178,1182),(1186,1192),
                (1193,1195),(1187,1193),(1200,1203)):
        connection(raw,a,b)
    for a,b,c in ((1158,1156,1159),(1189,1192,1196),(1191,1190,1194),(1197,1195,1200)):
        require(connection(raw,a,c)<connection(raw,b,c),"changed source sibling order")
    for a,b in ((1170,1163),(1169,1201),(1189,1215),(1197,1215),(1191,1367),(1182,1164)):
        require(records[a][1]==[records[b][0]],f"source link mismatch {a} -> {b}")
    require(struct.unpack_from("<I",raw,ROOTS[1155][0]+40)==(0,),"earlier writer is not fixed")
    require(records[1158][1]==records[1209][1]==["rt.g10roehre"]
            and records[1195][1]==["rt.g10finale"]
            and records[1160]==("rt.g10roehre",[],(9,9,1))
            and records[1185]==("rt.g10finale",[],(10,10,1)),"changed target identities or sizes")
    # Checked-in Event records. The 1024-square writer is not a second output
    # of event 40. It is a separately timed event that reuses the 512 writer.
    for at,root,begin,end in ((238476,1175,352,416),(242880,1176,416,448),(243880,1203,448,449)):
        require(struct.unpack_from("<5I",raw,at)==(root,begin<<16,end<<16,0,0x3f800000),"changed event/phase")
    for ident,combiner,color in ((1164,(0,0,16),0xffffffff),(1165,(16,0,64),0xffc8c8c8)):
        _,links,mat=records[ident]
        require(links==["rt.g10roehre"]+[""]*6 and mat[0]==0x300 and mat[4]==0
                and mat[9:12]==combiner and mat[28]==color,"wrong original panel material")

    program(raw,records,1204,147796,((2,0,0,None),(25,0,4,b"campos10r"),(0x96,6,5,None)))
    panel_ops=((2,0,0,None),(2,0,0,None),(25,0,4,b"campos10r"),(25,0,4,b"campos10r"),
               (8,0,0,None),(0x94,6,5,None),(24,0,3,0xbf800000),(24,0,3,0x40200000),(0x91,6,5,None))
    program(raw,records,1190,145776,panel_ops)
    program(raw,records,1167,142076,panel_ops)
    require(floats(records[1190][2])==floats(records[1167][2])==IDENTITY
            and floats(records[1199][2])==[1,1,1,0,0,-.25,-160,5,0],"wrong writer panel frame")
    require(records[1178][2]==(3,1,1) and records[1182][2]==(0,0),"wrong writer grid or material pass")
    mask,*srt=records[1188][2]
    panel=dict(version=2,prototypes=[dict(id=1178,kind="grid",tessellation=[1,1,1],flags=3,srt=IDENTITY)],
               placements=[dict(prototype=1178,material=1164,source_pass=0,
                                steps=[dict(op="position_srt",mask=mask,srt=floats(srt))])],
               transform=[1,1,1,0,0,-.25,0,2.5,0])
    # Original units, rigid X rebase to match the canal wall; no Common-axis
    # conversion. Program stores only Y/Z from the spline in the eye.
    view=records[1204][2]
    require(view[:3]==(0,3,0xff000000) and view[11:13]==(0,0),"wrong writer viewport")
    camera=dict(position_x=floats(view[6:7])[0]-ORIGIN[0],rotation_turns=floats(view[3:6]),
                projection_scale=[floats(view[13:14])[0],2*floats(view[14:15])[0]],
                near=floats(view[10:11])[0],far=floats(view[9:10])[0],
                position_y=[list(row) for row in curves[1].keys],position_z=[list(row) for row in curves[2].keys])
    q,rem=divmod(travel.START*5888,1875)
    clock=dict(numerator=5888,denominator=1875,remainder=rem,
               offset=q-travel.WINDOW[0]*65536,span=32*65536)
    peer=derive(project)
    require(peer==json.loads(GEN10A.read_bytes()),"exact canal peer changed")
    light=deepcopy(peer["writer_camera"]["default_light"])
    light["position"][0]-=ORIGIN[0]
    return dict(source_origin=ORIGIN,duration_ticks=travel.DURATION,clock=clock,camera=camera,canal_light=light,
                panel_grid=panel,panel_z_from="camera.position_z"),curves,peer


def verify(authored,curves,peer):
    n=authored["duration_ticks"]
    camera=authored["camera"]
    clock=authored["clock"]
    require(authored["panel_z_from"]=="camera.position_z","writer panel lost its shared source Z")
    move=affine.recipe(dict(version=4,clock=clock,stages=[dict(scale=[1,1,1],rotation_turns=[0,0,0],
        translation=[0,0,0],terms=[dict(channel="transform.position",axis="z",interpolation="cubic",gain=1,
        phase=dict(multiply=1,add=0,repeat=False),keys=camera["position_z"])])]),n,version=4)
    def fixed(x):
        return [[0,x],[1,x]]
    neutral_pose=dict(parent=IDENTITY,parent_gain=[0,0,0],step=IDENTITY,step_gain=[0,0,0],
                      count=1,inner=IDENTITY,translation_term=None)
    shape=dict(clock=clock,position=dict(x=fixed(camera["position_x"]),y=camera["position_y"],z=camera["position_z"]),
               rotation_turns=dict(zip("xyz",map(fixed,camera["rotation_turns"]),strict=True)),
               position_term=None,models=[neutral_pose])
    bank=poses.read(shape,n,(camera["near"],camera["projection_scale"],(0,0)))
    record=poses.payload(bank,1,2)
    require(poses.decode(record)==(1,2,bank),"writer camera wire roundtrip")
    # Stock arithmetic compared with independent source polynomial and the
    # absolute (not restarted) beat clock. Include the terminal guard key.
    y,z=map(travel.literal_spline,curves[1:3])
    worst=panel_error=0
    for tick in range(n+1):
        q,p=affine.phase_value(clock,tick,n)
        require(p==travel.phase(tick) and q==int(p*clock["span"]),"source clock changed")
        got=tuple(poses.scalar(lane,p) for lane in bank.positions)
        expected=(62.,y(p),z(p))
        worst=max(worst,abs(got[1]-expected[1]),abs(got[2]-expected[2]))
        require(got[0]==expected[0],"writer must not use the wrapped direct X")
        pz=affine.scalar_curve.evaluate(move["stages"][0]["terms"][0]["curve"],p)
        panel_error=max(panel_error,abs(pz-expected[2]),abs(pz-got[2]))
        if tick in (0,180000,225041,225042,n-1,n):
            _,_,((_,_,position),)=affine.evaluate(move,tick,n)
            model=next(poses.evaluate(bank,tick))
            require(model.translation==got and position==(0.,0.,pz),"wrong writer pose/affine row")
    require(max(worst,panel_error)<1/8192,"writer motion exceeds sub-source-unit tolerance")
    require(abs(z(travel.phase(180000)))>5 and abs(y(travel.phase(180000))-2.5)>3,
            "fixed Gen10a view or panel would pass motion witness")
    # Compare independently owned Gen10b grid against the known source
    # equivalent geometry of Gen10a, not against one renamed graph node.
    grid,faces,_=triangles(authored["panel_grid"],ORIGIN)
    prior=deepcopy(peer["writer_panel"])
    prior["transform"][6]-=ORIGIN[0]
    _,earlier,_=triangles(prior,ORIGIN)
    require(faces==earlier and grid["prototypes"][0]["id"]==1178,"writer grid changed geometric equivalence")
    ranges,triangles_count=mesh.assembly_ranges(grid,(1164,),faces)
    require(len(triangles_count)==4 and len(ranges)==1 and
            (ranges[0]["material"],ranges[0]["source_pass"],ranges[0]["index_count"])==(1164,0,12),
            "writer grid lost its stock source pass or two-sided topology")
    print(f"Writer pose: {len(record)}B, exact clock at {n+1} ticks, max Y/Z error {worst:.9g}, panel Z {panel_error:.9g} source units")
    print("Separate writer/direct panel operators; writer grid 4 triangles / 12 indices; no rt value")


def check_link():
    """Probe the real stock master-reader gate using existing admitted peers only."""
    base=REPO/"fixtures/whole_film/projection-translation/neutral-film.nwgraph"
    fixture=REPO/"fixtures/nwp-frame-color-resolve/authoring-source.nwgraph"
    fresh=HERE.parent/"generation9.nwgraph"
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        song=json.loads((HERE.parent/"visual_clock.song.json").read_bytes())
        song["duration_ticks"]=travel.DURATION
        (tmp/"clock.song.json").write_text(json.dumps(song))
        (tmp/"generation9.nwgraph").write_bytes(fresh.read_bytes())
        authoring=compiler.load_graph(fixture)
        authoring.nodes["producer"].params["duration_ticks"]=[str(travel.DURATION)]
        (tmp/"frame-color.nwgraph").write_text(compiler.emit_semantic_graph_text(authoring))
        master=compiler.load_graph(base)
        master.nodes["score"].params.update(source=["clock.song.json"],sha256=[sha256(nw13_audio.compile_to_nwas(song)).hexdigest()])
        clip=master.nodes["plate"]
        clip.params["duration"]=[str(travel.DURATION)]
        path=tmp/"probe.nwgraph"
        def command(candidate):
            run=subprocess.run([sys.executable,"-B",str(REPO/"tools/nodewerkc.py"),"validate",str(candidate)],
                               text=True,capture_output=True,check=False)
            return run.returncode,json.loads(run.stdout)
        def run_link(name):
            clip.params["production"]=[name]
            path.write_text(compiler.emit_semantic_graph_text(master))
            return command(path)
        status,result=run_link("generation9.nwgraph")
        require(status==0 and result["composition"]["clips"]==1
                and result["composition"]["presentation_end"]==travel.DURATION,"real linked control refused")
        status,result=command(tmp/"frame-color.nwgraph")
        require(status==0 and result["lowering"]["source_only"],"standalone authoring control invalid")
        status,result=run_link("frame-color.nwgraph")
        expected=f"invalid linked film graph frame-color.nwgraph: {frame_color.DIAGNOSTIC}"
        require(status==1 and result["error"]==expected,"unexpected real stock linked boundary")
        print(expected)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project",type=Path)
    parser.add_argument("--write",type=Path)
    args=parser.parse_args()
    authored,curves,peer=source(args.project)
    if args.write:
        with args.write.open("x",encoding="utf-8",newline="\n") as f:
            f.write(json.dumps(authored,indent=2)+"\n")
    else:
        require(authored==json.loads(ASSET.read_bytes()),"editable writer file differs from source")
    verify(authored,curves,peer)
    check_link()


if __name__=="__main__":
    main()
