"""Offline Global42 presentation-layer receiver, not a reconstruction of its scene."""
import argparse
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "zusammenbruch1"))
from check_collapsed_room import Q, parameters, require, source_bytes, tick, words
from nw06_raster_hierarchy_post import read_layers
from nw06_source_tcb import evaluate_q16


def original(csl):
    source = source_bytes(csl, "CSL").decode("latin1")
    body = source.split("  store blau_raum_fx1;", 1)[0].rsplit("  FXResetAlloc();", 1)[1]
    materials = (("blend_black", 13058, "add", 9, 106, "blend"),
                 ("blender", 12290, "multiply", 40, 109, "blend_white"))
    cut = re.search(r"t0=(0x0108.d000);t1=(0x0118.0000);[^\n]*\n  \{([^}]+)}", source)
    require(cut and "load blau_raum_fx1; RenderChain();" in cut[3], "original callback")
    lo, hi = words(cut[1]+","+cut[2])
    require((tick(lo), tick(hi)) == (5777597, 6108953), "unshifted half-open window")
    after = body.split("FXMerge(", 1)[1]
    rows = re.findall(r"load (\w+);\s*Layer2D\(([^;]+)\);\s*LabelChain\((\d+),-1\);", after)
    require(len(rows) == 2, "two labels after original image merge")
    result = []
    for (mat, mode, blend, label, spline, prop), (actual_mat, layer, lbl) in zip(materials, rows, strict=True):
        require((actual_mat, int(lbl)) == (mat, label), "source layer order")
        definition = source.split(f"  store {mat};", 1)[0].rsplit("  NewMaterial();", 1)[1]
        require(f"MatBase(0,{mode},2,0,#ffff8080);" in definition and "Flat(#00ffffff);" in definition,
                "source blend state and constant white texture")
        owner = "blau_raum_fx1_"+prop
        require(f"load blau_raum_fx1; FindLabel({label}); store {owner};" in source and
                f"load Spline_{spline}; {owner}.color = {owner}.color + SplineCalc4(time);" in cut[3],
                "original label and callback owner")
        rect = words(layer)
        require(rect == [18,18,Q,Q,0,0,Q,Q,Q,Q,Q,0,Q//2,Q//2], "source rectangle and identity sampling")
        base = words(re.search(rf"^  {owner}\.color = (.*);$", source, re.M)[1])
        curve = re.search(r"Spline\(4,([^;]*);\s*((?:SplineKey4\([^;]+;\s*)+)store Spline_"+str(spline)+";", source)
        tc = words(curve[1])
        keys = [words(row) for row in parameters("SplineKey4", curve[2])]
        result.append(dict(blend=blend,rect_q16=rect[:4],
                           color=dict(version=1, base_q16=base[:3], tension_q16=tc[0], continuity_q16=tc[1],
                                      keys=[[v[0], v[1:4]] for v in keys])))
    return dict(version=3, layers=result)


def evaluate(layers, phase, pixel):
    for layer in layers:
        rgb = tuple(max(0, min(255, v >> 8)) for v in evaluate_q16(layer.color, phase))
        if layer.blend == "add":
            pixel = tuple(min(255, x+y) for x,y in zip(pixel, rgb, strict=True))
        else:
            pixel = tuple((x*y+127)//255 for x,y in zip(pixel, rgb, strict=True))
    return pixel


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("csl", type=Path)
    cli.add_argument("--emit", action="store_true", help="print the stock screen_layers parameter")
    args = cli.parse_args()
    expected = original(args.csl)
    if args.emit:
        print(json.dumps(expected, indent=2))
    else:
        actual = json.loads((HERE / "screen-layers.json").read_bytes())
        require(actual == expected, "editable recipe differs from the original layer order/identity")
        layers = read_layers(actual)  # Actual version-3 stock reader; no substitute scene.
        pixel = (40,90,160)
        require(evaluate(layers, 0, pixel) == pixel, "first pixel should be preserved")
        phase = 0xc300
        mid = evaluate(layers, phase, pixel)
        require(mid != evaluate(layers[::-1], phase, pixel), "layer order must be observable")
        require(mid != evaluate(layers[:1], phase, pixel) and mid != evaluate(layers[1:], phase, pixel),
                "both layers must contribute at this phase")
        print("two source labels and independent stock curves; 0xc300:", pixel, "->", mid,
              "; 0xffff:", evaluate(layers, 65535, pixel))
