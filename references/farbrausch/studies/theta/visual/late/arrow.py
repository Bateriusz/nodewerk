"""Rebuild the editable Gen12 Arrow particle *prototype*, not its emitter."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from floor_torus import PIN, floats, geometry, parameters, require, wire

HERE = Path(__file__).resolve().parent
ASSET = HERE / "arrow.assembly.json"

# Original project operator -> [byte offset, class]. The numbers also name
# the operands in the adjacent study note.
OPS = {
    1788:(210396,1), 1793:(210892,0x88), 1801:(212956,0xc3), 1811:(213724,0xc5),
    1813:(214364,0xc1), 1814:(214420,0xc3), 1815:(215036,0xf0), 1816:(216080,0xf0),
    1823:(218336,0xea), 1824:(218392,0xea), 1819:(217284,0xe3),
    1829:(218784,6), 1830:(218856,6), 1826:(218516,0x82), 1831:(218932,0x86),
    1837:(219448,0x88), 1838:(219544,0x82), 1839:(219616,0xd0),
    1841:(220036,0x88), 1842:(220132,0x88), 1843:(220228,0x92), 1847:(220532,0xa6),
    1849:(220656,0x96), 1851:(221104,0xac), 1852:(221164,2),
}


def derive(project: Path):
    raw = project.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN, "expected the pinned Theta final project")
    rows = {k:parameters(raw, *v) for k,v in OPS.items()}

    def x(i):
        return struct.unpack_from("<4I",raw,OPS[i][0]+8)

    def edge(c,p):
        a,b,w,q = x(c); X,Y,W,Q = x(p)
        require(q == Q and b+1 == Y and max(a,X) < min(a+w,X+W), f"unexpected source edge {c}->{p}")

    for chain in ((1826,1831,1837,1842,1843,1847,1849,1851,1852),
                  (1838,1841,1843),(1788,1793,1801,1811,1813,1814,1816,1823,1829),
                  (1813,1815,1819,1824,1830)):
        for c,p in zip(chain,chain[1:]):
            edge(c,p)
    require(x(1841)[0] < x(1842)[0] and rows[1788][1] == [rows[1852][0]] == ["mesh.Arrow"],
            "wrong mesh order or named Store")
    require(rows[1829][0] == "generation12" and rows[1830][0] == "generation12ende"
            and struct.unpack_from("<3I",raw,247612) == (1829,448<<16,512<<16)
            and struct.unpack_from("<3I",raw,243652) == (1830,512<<16,592<<16), "wrong source events")
    for number in (1826,1831,1837,1842,1838,1841,1843,1847,1849,1851,1852,1788,1793,1801,1839):
        require(struct.unpack_from("<I",raw,OPS[number][0]+40)[0] == 0, "unexpected animated prototype")

    w = lambda i: rows[i][2]
    require(w(1826) == w(1838) == (3,1,0,1), "expected two closed triangular prisms")
    require(w(1831)[:2] == (0x10100,2) and w(1847) == (0,7) and w(1851) == (0,),
            "unexpected selection, center axes or smooth angle")
    require(rows[1849][1] == [rows[1839][0]] == ["mat.Arrow"] and w(1849) == (0,0)
            and rows[1839][1] == [""]*7 and w(1839)[28] == 0xff000000, "wrong material")
    require(w(1811)[:3] == (49,178,0), "wrong consuming emitter")

    def srt(i):
        return dict(op="position_srt",mask=w(i)[0],srt=floats(w(i)[1:]))
    selector = floats(w(1831)[2:])
    # All-face box after the Add: shaft Y [-.25,.25], head Y [.25,1.25],
    # full head base ring Z [-.5,.25]; opposite X extrema cancel.
    center = dict(op="position_srt",mask=0,srt=[1,1,1,0,0,0,0,-.5,.125])
    common = [center,dict(op="crease_angle",angle=floats(w(1851))[0]),srt(1793),
              dict(op="position_srt",mask=0,srt=floats(w(1801)))]
    def part(steps):
        return dict(kind="capped_cylinder",primitive=dict(segments=3,bottom_origin=False),steps=steps+common)
    return dict(version=6,material=1839,source_pass=w(1849)[1],
                parts=[part([srt(1841)]),
                       part([dict(op="cube_select",center=selector[:3],extent=selector[3:]),
                             srt(1837),srt(1842)])])


def check(asset):
    assembly = geometry.read(asset)
    require(geometry.verify(assembly) == 16 and (assembly.material,assembly.source_pass) == (1839,0),
            "prototype must stay two closed 8-triangle inputs")
    count = 0
    for part_no,part in enumerate(assembly.parts):
        mesh,repeat = geometry.prepare_part(part)
        require(not repeat and len(mesh.points)==6 and len(mesh.faces)==5, "unexpected topology")
        for i,point in enumerate(mesh.points):
            ring = math.tau*(i%3)/3
            # Closed-form, independent of the assembly interpreter and its trig table.
            y= -.5 if i<3 else .5
            width=.5 if part_no==0 else (1 if i<3 else .001)
            y=y*.5 if part_no==0 else y+.75
            x=width*.5*math.sin(ring)
            z=-width*.5*math.cos(ring)
            target=(x*2.19,-(z+.125)*2.19,(y-.5)*2.19)
            require(math.dist(point,target) < .000001, "unexpected source arrow vertex or instance transform")
            count+=1
        expected=[(k,k+3,(k+1)%3+3,(k+1)%3) for k in range(3)]+[(0,1,2),(5,4,3)]
        require([f.corners for f in mesh.faces]==expected, "incorrect winding or caps")
    require(count==12,"incomplete arrow")
    # Use the normal package linker's typed resource relocation; no GPU or arbitrary draw rig.
    packed=wire.payload(assembly,1,0)
    require(wire.decode(packed)==(1,0,assembly) and wire.decode(wire.relocate(packed,{1:17}))==(17,0,assembly),
            "RPG1 reader or linked resource relocation changed the prototype")
    return len(packed)



def check_link(asset):
    """Graph admission only; the temporary carrier's draw program is not Gen12."""
    import nw03_compiler as compiler
    repo = HERE.parents[5]
    fixture = repo / "samples/theta/tripod_array.nwgraph"
    terminal = HERE / "terminal"
    doc = compiler.load_graph(fixture)
    mesh = doc.nodes["geometry_grid"]
    require((mesh.operator_id,mesh.version)==("nw.mesh.assembly","6.0.0"),"wrong test mesh port")
    mesh.params["recipe"]=[json.dumps(asset,separators=(",",":"))]
    render = doc.nodes["render"]
    require(render.inputs["geometry_2"]==("geometry_grid","out"),"unexpected stock batch owner")
    draw=json.loads(render.params["surface_program"][0])
    mat,=(m for m in draw["materials"] if m["id"]==1553)
    batch,=(b for b in draw["batches"] if b["geometry"]==2)
    require(batch["material"]==1553,"unexpected stock validation fixture")
    mat["id"]=batch["material"]=asset["material"]
    render.params["surface_program"]=[json.dumps(draw,separators=(",",":"))]
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        (folder/"admission.nwgraph").write_text(compiler.emit_semantic_graph_text(doc),encoding="utf-8")
        master=(terminal/"terminal.nwgraph").read_text(encoding="utf-8").replace(
            "terminal-clear.nwgraph","admission.nwgraph").replace("Theta source end clear","Arrow structural test")
        graph=folder/"terminal.nwgraph"
        graph.write_text(master,encoding="utf-8")
        clock="terminal-clock.song.json"
        (folder/clock).write_bytes((terminal/clock).read_bytes())
        run=subprocess.run([sys.executable,"-B",str(repo/"tools/nodewerkc.py"),"validate",str(graph)],
                           check=False,capture_output=True,text=True)
        status=json.loads(run.stdout)
        require(run.returncode==0 and status["valid"] and status["diagnostics"]==[] and
                status["composition"]["clips"]==1,"stock composition did not admit structural carrier")
        return status["semantic_digest"]


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("project",type=Path)
    p.add_argument("--write",type=Path,help="write to a new file only")
    p.add_argument("--check-link",action="store_true",help="also validate one isolated stock composition")
    args=p.parse_args()
    asset=derive(args.project)
    size=check(asset)
    if args.write:
        with args.write.open("x",encoding="utf-8",newline="\n") as out:
            out.write(json.dumps(asset,indent=2)+"\n")
    else:
        require(json.loads(ASSET.read_text(encoding="utf-8"))==asset,"source/asset mismatch")
    if args.check_link:
        print("Isolated composition admission:",check_link(asset))
    print(f"OK: Gen12 arrow prototype; two parts, 12 positions, 16 triangles; {size}-byte RPG1 and relocation.")
