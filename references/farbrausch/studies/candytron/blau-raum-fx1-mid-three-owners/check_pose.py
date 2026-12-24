"""Reciprocal stock source lower and interior three-owner CPU rays."""
from dataclasses import replace
import math
import sys
from pathlib import Path

from derive_pose import HERE, BASE, node, require, build
sys.path.insert(0, str(HERE.parent / "blau-raum-fx1-entry-object"))
from check_object import compiler, read_scene, triangles, ray
from nw06_raster_hierarchy_program import lower


def check(source):
    actual, receipt = build(source)
    require(actual == (HERE / "mid-three-owners.nwgraph").read_text(), "source replay")
    require(receipt["translation_q16"] == [35680, 61570, -44481] and
            receipt["discarded_guard_translation_q16"] == [28544, 61570, -35584],
            "retained original out-of-cut tangent guard")
    old = (BASE / "entry.nwgraph").read_text()
    frozen = actual.replace(node(actual, "common"), node(old, "common"))
    a, ae = compiler.parse_graph_text(actual, source_name="mid")
    b, be = compiler.parse_graph_text(frozen, source_name="frozen")
    require(a and b and not ae and not be, "stock graph parse")
    sa, sb = read_scene(a), read_scene(b)
    span, = sa.camera["source_euler"].windows
    require(sa.duration == 1 and span.master_begin == 5943276, "exact midpoint tick")
    require([[n.source_id for n in sa.path(g.scene)] for g in sa.groups] ==
            [["actor_pose", "common"], ["room_motion", "room_outer", "common"],
             ["object_pose", "common"]], "same ordered source owner hierarchy")
    require(all(x.vertex_bytes == y.vertex_bytes and x.index_bytes == y.index_bytes
                for x, y in zip(sa.prototypes, sb.prototypes, strict=True)), "same geometry bytes")
    pa, pb = lower(sa, a, (1920, 1080)), lower(sb, b, (1920, 1080))
    changed = [(i, u.generated.entry_point) for i, (u, v) in
               enumerate(zip(pa.shaders, pb.shaders, strict=True))
               if u.generated.hlsl != v.generated.hlsl]
    require(len(pa.shaders) == 58 and changed == [(i, "RasterVS") for i in range(42, 53, 2)],
            "six changed actual vertex roles, every other role identical")
    def depths(scene, point):
        return tuple(float(ray(triangles(replace(scene, prototypes=(scene.prototypes[g.prototype],),
                                  groups=(g,))), point, scene.camera["projection_scale"])[0])
                     for g in scene.groups)
    p = (400.5, 778.5)
    da, db = depths(sa, p), depths(sb, p)
    require(all(math.isclose(x, y, abs_tol=1e-5, rel_tol=0) for x, y in
                zip(da, (.388555753, 2.179725689, .532755145), strict=True)) and
            math.isinf(db[0]) and db[2] < db[1],
            "actual actor precedes solid, frozen parent loses the actor")
    print("FHD source roles:", len(pa.shaders), "bytes:", sum(len(x.generated.hlsl.encode()) for x in pa.shaders),
          "changed roles:", changed, "mid/frozen front depths:", da, db)


if __name__ == "__main__":
    check(Path(sys.argv[1]))
