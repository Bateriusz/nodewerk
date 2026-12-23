"""Recheck the shared-depth entry study without playing it or dispatching CI."""
from dataclasses import replace
from pathlib import Path
import math
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/"blau-raum-fx1-entry-object"))
from check_object import compiler, read_scene, triangles, ray
import nw08_studio as studio
import nw08_editor as editor


def require(condition, text):
    if not condition:
        raise ValueError(text)


def check():
    graph = HERE/"entry.nwgraph"
    sc = read_scene(compiler.load_graph(graph))
    require(len(sc.groups) == len(sc.materials) == len(sc.lights) == 2, "two scene groups, two material chains, two lights")
    require([[item.source_id for item in sc.path(g.scene)] for g in sc.groups] ==
            [["room_motion", "room_outer", "common"], ["object_pose", "common"]], "same common parent")
    require([[(p["depth"], p["cull"], p["blend"]) for p in chain] for chain in sc.materials] == [
           [("read_write","back","replace"), ("read_write","back","add")],
           [("read_write","back","replace"), ("read_write","back","smooth")]], "original material chains")
    # Recover both meshes from the combined graph, using its one camera and group paths.
    # Do not import numerical witnesses from separate, single-object graphs.
    geom = [triangles(replace(sc, prototypes=(sc.prototypes[g.prototype],), groups=(g,))) for g in sc.groups]
    eye = sc.camera["projection_scale"]
    for xy, expected in (((161.5,778.5),(2.105758,.631881)), ((511.5,511.5),(3.553196,math.inf))):
        front = tuple(float(ray(t,xy,eye)[0]) for t in geom)
        require(all(math.isclose(a,b,abs_tol=1e-5,rel_tol=0) for a,b in zip(front,expected,strict=True)), "entry depth")
        print("room/solid entry depths:", xy, front)
    with tempfile.TemporaryDirectory() as d:
        path = Path(d)/"roundtrip.nwgraph"
        app = studio.StudioApplication.create(graph)
        try:
            before = app.session.semantic_digest
            update = app.set_parameter("object_replace","specular_power","5")
            require(update.valid and update.semantic_digest != before, "Studio parameter does not alter graph")
            require(app.session.undo().semantic_digest == before, "Studio Undo")
            require(app.session.redo().semantic_digest == update.semantic_digest, "Studio Redo")
            app.session.save(path)
            reopened = editor.GraphEditorSession.open(path)
            require(reopened.semantic_digest == update.semantic_digest, "Studio reopen")
        finally:
            app.close()
    print("PASS: common viewport, two geometry controls and Studio edit/Undo/Redo/save/reopen")


if __name__ == "__main__":
    check()
