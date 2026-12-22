"""Generate and validate the silent Global39 room + original post, without the actor."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import sys


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("csl", type=Path)
    cli.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[5])
    cli.add_argument("--emit", action="store_true", help="print the derived editable graph")
    args = cli.parse_args()
    base = args.repo / "references/farbrausch/studies/candytron"
    sys.path[:0] = [str(base / "zusammenbruch1"), str(args.repo / "tools")]
    from check_collapsed_room import Q, encode, parameter, parameters, require, source_bytes, words
    from nw06_source_tcb import evaluate_q16
    from nw06_raster_hierarchy_post import read_layers
    import nw03_compiler as compiler
    import nw06_raster_hierarchy_scene as stock
    import nw06_raster_hierarchy_program as lowering

    source = source_bytes(args.csl, "CSL").decode("latin1")
    shot = source.split("  store zusammenbruch2;", 1)[1].split("  store zusammenbruch3;", 1)[0]
    before, after = shot.split("  store _temp0050;", 1)
    require(before.count("Viewport(") == 1 and after.count("load _temp0050;") == 2, "wrong branch owner")
    calls = re.findall(r"^  (FX\w+|Layer2D|LabelChain)\(([^;]*)\);", after, re.M)
    require([n for n,_ in calls] == ["FXNop","FXNop","FXWideBlur","FXColor","FXMerge","Layer2D","LabelChain"],
            "wrong source post order")
    wide, tint, merge, layer, label = [a for _,a in calls[2:]]
    radius, minimum, amp = words(wide)
    require(wide.split(",")[2:4] == ["3","1"] and wide.endswith(",0"), "not small diamond")
    r = radius
    while r >= minimum:
        r //= 2
    taps = []
    while r < radius:
        grid = Q//8 if taps else Q//16
        require(r % grid == 0, "unsupported source offset")
        p = r//grid
        tap = {"weight_code": ((amp//2 if 2*r >= radius else Q) >> 10)}
        tap["offsets_q3" if taps else "offsets_q4"] = [[-p,0],[p,0],[0,-p],[0,p]]
        if taps:
            tap["kind"] = "xy_eighth"
        taps.append(tap)
        r *= 2
    require(len(taps) == 3 and tint.startswith("3,#") and merge.startswith("0,") and merge.endswith(",0,-1")
            and words(tint)[:-1] == [Q,Q,0,Q//2,Q//2] and words(merge)[1:] == [Q,Q,0,Q//2,Q//2],
            "non-identity sampling or wrong merge")
    argb = re.search(r"#([0-9a-f]{8})", tint)[1]
    post = dict(version=7, pool_extent=[128,64], direct_seed=taps[0], passes=taps[1:],
                subtract_rgb8=[int(argb[i:i+2],16) for i in (2,4,6)],
                tint_gain_code=4*min(255,max(0,(words(tint)[-1]+Q)>>10)), merge="add")
    require("load blender;\n  Layer2D(" in after and label == "9,-1" and layer.startswith("#ff000000,"),
            "wrong layer/material")
    mat = source.split("  store blender;",1)[0].rsplit("  NewMaterial();",1)[1]
    require("MatBase(0,12290,2,0,#ffff8080);\n  Flat(#00ffffff);" in mat, "not white multiply")
    cut = re.search(r"t0=0x00fe\.0000;t1=0x0108\.d000;[^}]+}", source)[0]
    owner = "zusammenbruch3_blend"
    require("load zusammenbruch3; FindLabel(9); store "+owner+";" in source
            and "load Spline_98; "+owner+".color = "+owner+".color + SplineCalc4(time);" in cut
            and "load zusammenbruch3; RenderChain();" in cut, "wrong spline owner")
    rect = words(layer)
    require(rect == [18,18,Q,Q,0,0,Q,Q,Q,Q,Q,0,Q//2,Q//2], "unexpected clipping/UV transform")
    basecolor = words(re.search(r"^  zusammenbruch3_blend\.color = (.*);$", source, re.M)[1])
    spline = re.search(r"Spline\(4,([^;]*);\s*((?:SplineKey4\([^;]+;\s*)+)store Spline_98;",source)
    keys = [words(row) for row in parameters("SplineKey4",spline[2])]
    t,c = words(spline[1])
    # Original MUL uses ZERO/SRCCOLOR: diffuse alpha does not participate in RGB.
    color = dict(version=1,keys=[[row[0],row[1:4]] for row in keys],base_q16=basecolor[:3],
                 tension_q16=t,continuity_q16=c)
    layers = dict(version=3,layers=[dict(blend="multiply",rect_q16=rect[:4],color=color)])
    template = (base / "zusammenbruch3/collapsed-room.nwgraph").read_bytes()
    require(sha256(template).hexdigest()=="c19d4e0207e6154ba87098d3db728eaf40509af7fad9b74afdfe8b0efbb4ef20",
            "expected original Global39 four-light room")
    graph = parameter(parameter(template.decode(),"rgb_filter",encode(post)),"screen_layers",encode(layers))
    if args.emit:
        print(graph,end="")
        return
    path = Path(__file__).with_name("room.nwgraph")
    require(path.read_text() == graph, "editable graph diverged from source")
    doc, errors = compiler.parse_graph_text(graph, source_name=str(path))
    require(doc and not errors,"stock authoring")
    program = lowering.lower(stock.read_scene(doc),doc,(1920,1080))
    require(len(program.projection_windows) == 1 and (program.projection_windows[0].master_begin,program.duration)
            == (5541693,235904), "source cut changed")
    generated = [s.generated for s in program.shaders if "Spatial" in s.generated.entry_point or
                 s.generated.entry_point == "RasterOutputCS"]
    require([s.entry_point for s in generated] == ["RasterSpatialSeedCS","RasterSpatialTapCS","RasterSpatialTapCS",
                                                   "RasterSpatialTintCS","RasterOutputCS"],"ordinary stock pass order")
    final = generated[-1].hlsl
    require("RptAdd(uint2(main.lo[c],main.hi[c]),uint2(branch.lo[c],branch.hi[c]))" in final
            and "code=(code*layer+127u)/255u" in final and "code=min(255u,code+layer)" not in final
            and "255u,255u,6u" in generated[-2].hlsl and "256u" in generated[-2].hlsl, "emitted RGB operations")
    cv, = read_layers(layers)
    def rgb(phase):
        return tuple(max(0,min(255,n>>8)) for n in evaluate_q16(cv.color,phase))
    require([rgb(p) for p in (0,0x2800,0xffff)] == [(0,0,0),(255,255,255),(0,0,0)],"animated envelope")
    mid = rgb(0x8000)
    pixel = (96,160,220)
    product = tuple((x*y+127)//255 for x,y in zip(pixel,mid))
    wrong = tuple(min(255,x+y) for x,y in zip(pixel,mid))
    require(product != wrong and product != pixel and product != (0,0,0), "negative blend and omission controls")
    print("FHD stock roles",len(program.shaders),"post roles",len(generated),"shader bytes",
          sum(len(s.generated.hlsl.encode()) for s in program.shaders),"phase 0x8000",mid,"result",product,
          "wrong ADD",wrong,"omission",pixel)


if __name__ == "__main__":
    main()
