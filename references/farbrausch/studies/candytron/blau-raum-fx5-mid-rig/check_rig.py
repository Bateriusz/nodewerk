"""Stock FHD source emission and frozen-entry light negative, without playback."""
import sys

from derive_rig import HERE, BASE, ROOT, node, require
sys.path.insert(0, str(HERE.parent / "blau-raum-fx1-entry-object"))
from check_object import compiler, read_scene, triangles, ray
from nw06_raster_hierarchy_program import lower


def check():
    actual = (HERE / "mid-rig.nwgraph").read_text()
    entry = (BASE / "room.nwgraph").read_text()
    frozen = actual
    for name in ("light_0", "light_1"):
        frozen = frozen.replace(node(frozen, name), node(entry, name))
    a, ae = compiler.parse_graph_text(actual, source_name="mid")
    b, be = compiler.parse_graph_text(frozen, source_name="frozen")
    require(a and b and not ae and not be, "stock graph parse")
    sa, sb = read_scene(a), read_scene(b)
    span, = sa.camera["source_euler"].windows
    require(sa.duration == 1 and span.master_begin == 6807119, "exact midpoint tick")
    require([kind for kind, _ in sa.lights] == ["point", "directional"], "source order")
    require(sa.lights[0][1]["position"] != sb.lights[0][1]["position"] and
            sa.lights[1][1]["direction"] != sb.lights[1][1]["direction"], "both independently animated lights")
    require(sa.prototypes[0].vertex_bytes == sb.prototypes[0].vertex_bytes and
            sa.prototypes[0].index_bytes == sb.prototypes[0].index_bytes, "independent geometry control")
    pa, pb = lower(sa, a, (1920, 1080)), lower(sb, b, (1920, 1080))
    changed = [(i, u.generated.entry_point) for i, (u, v) in
               enumerate(zip(pa.shaders, pb.shaders, strict=True))
               if u.generated.hlsl != v.generated.hlsl]
    require(len(pa.shaders) == 28 and changed == [(20, "RasterVS"), (22, "RasterVS")],
            "both actual vertex roles must change; all others must match")
    p = (512.5, 512.5)
    da, db = (ray(triangles(s), p, s.camera["projection_scale"]) for s in (sa, sb))
    require(abs(da[0] - 7.131940405982402) < 1e-5 and da == db,
            "same interior nearest depth on unchanged geometry")
    print("FHD source roles:", len(pa.shaders), "bytes:", sum(len(x.generated.hlsl.encode()) for x in pa.shaders),
          "changed roles:", changed, "same front depth:", float(da[0]))


if __name__ == "__main__":
    check()
