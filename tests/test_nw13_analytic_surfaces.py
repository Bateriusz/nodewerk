"""Exercise authored analytic surfaces through the normal Nodewerk film graph."""
from __future__ import annotations
import copy
import json
import math
from pathlib import Path
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import nw03_compiler
import nw13_film
import nw13_render
import film_surfaces

BASE=ROOT/"productions/nw20/c_pre_ab"


def documents():
    return [json.loads(BASE.with_suffix("."+suffix+".json").read_text(encoding="utf-8"))
            for suffix in ("geometry","scene","production")]


def graph(tmp_path, docs):
    g,s,p=docs
    path=tmp_path/"pilot.nwgraph"
    path.write_text(nw13_film.import_graph(g,s,p,source_name=str(path)),encoding="utf-8")
    return nw03_compiler.load_graph(path)


def test_analytic_pilot_graph_and_exact_visibility(tmp_path):
    doc=graph(tmp_path,documents())
    root=nw03_compiler._reachable_shader_roots(doc)[0]
    oracle=nw13_film.FrameOracle(doc,root)
    assert oracle.scene.film_surfaces is not None
    assert len(oracle.scene.objects)==5
    cfg=oracle.scene.film_surfaces
    assert sum(s["count"] for s in cfg["objects"].values())==108
    # Positive X in Nodewerk is negative X in the original; grid/field symmetric.
    hit=oracle.renderer.trace((0.,0.,0.),(1.,0.,0.))
    assert hit.object_id=="grid-x"
    assert hit.distance==pytest.approx(9.5)
    assert hit.normal==pytest.approx((-1,0,0))
    assert not film_surfaces.coverage(cfg,0,(.5,0,0))[0]
    assert film_surfaces.coverage(cfg,0,(9.5,0,0))[0]
    assert not film_surfaces.coverage(cfg,0,(0,0,0))[0]
    sky=oracle.renderer.trace((0.,0.,0.),(0.,0.,1.),ignore="grid-z")
    assert sky is not None
    # A full camera-derived crop must have geometry, not just a solid placeholder.
    pixels=oracle.render_crop(0,(950,530,954,534))
    assert len(pixels)==4*4*4
    assert all(math.isfinite(x) for x in pixels)
    shader=nw13_film.emit(doc,root,entry_point="Pilot")
    assert "surfaceCoverage" in shader and "RaytracingAccelerationStructure" in shader
    assert "precise float distance=(coordinate-localOrigin[axis])/component" in shader
    assert "return saturate(base*response)" in shader


def test_surface_admission_rejects_bad_envelope_and_silent_unsupported_composition(tmp_path):
    for change in ("spacing","solid-effect","missing-object"):
        docs=documents()
        settings=docs[2]
        if change=="spacing":
            settings["analytic_surfaces"]["objects"]["grid-x"]["spacing"]=100
        elif change=="solid-effect":
            settings["rendering"]["shadows"]=True
        else:
            del settings["analytic_surfaces"]["objects"]["grid-x"]
        doc=graph(tmp_path,docs)
        with pytest.raises(ValueError,match="analytic|plane stack"):
            nw13_film.admit_film(doc,nw03_compiler._reachable_shader_roots(doc)[0])


def test_analytic_shell_and_light_contract():
    docs=documents()
    import nw13_scene
    from types import SimpleNamespace
    scene=nw13_scene.compile_scene(docs[1])
    recipes={}
    def walk(node):
        recipes[node["id"]]=node
        for child in node.get("children",[]):walk(child)
    walk(docs[0]["root"])
    cfg=film_surfaces.compile_surfaces(scene,recipes,docs[2],SimpleNamespace(profile="production-v1"),None,None)
    sky=cfg["objects"]["sky-shell"]
    hit=film_surfaces.intersect(cfg,sky,0,(0,0,0),(1,0,0),(0,0,0),(1,0,0),0,1024)
    assert hit==(512.,(512.,0.,0.),(-1.,0.,0.))
    # Inward faces must not be visible from outside looking into the cube
    # until the far-side front face. A grazing/coplanar ray has no crossing.
    assert film_surfaces.intersect(cfg,sky,0,(600,0,0),(-1,0,0),(600,0,0),(-1,0,0),0,100) is None
    lighting=dict(cfg,ambient=(0,0,0),lights=[dict(kind="directional",toward=(1,0,0),
                     front=(.8,0,0),middle=(0,.7,0),back=(0,0,.6))])
    s=cfg["objects"]["outer-shell"]|{"masked":False}
    assert film_surfaces.shade(lighting,s,0,(1,1,1),(1,0,0),(1,0,0))==(.8,0,0)
    assert film_surfaces.shade(lighting,s,0,(1,1,1),(1,0,0),(0,1,0))==(0,.7,0)
    assert film_surfaces.shade(lighting,s,0,(1,1,1),(1,0,0),(-1,0,0))==(0,0,.6)
