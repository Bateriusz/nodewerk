"""Regression checks for canonical whole-Cube export and its exact shipping pin."""
from dataclasses import replace
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))

import nw03_compiler as compiler
import nw20_composition as composition
import nw20_whole_film as whole
import nw21_whole_uhd_promotion as promotion


def test_ordinary_export_promotes_only_the_admitted_canonical_uhd_package(tmp_path,monkeypatch):
    # Actual graph admission, generated source, frame program and records;
    # only offline DXC/container encoding are doubles in this portable test.
    measured=promotion.specialize
    recorded=[]
    model=[]
    monkeypatch.setattr(compiler,"resolve_dxc",lambda _: "portable-source-only")
    monkeypatch.setattr(compiler,"query_dxc_version",lambda _: "portable-source-only")
    monkeypatch.setattr(compiler,"compile_generated_shader",
        lambda shader,*a,**k: {"blob":bytes.fromhex(shader.hlsl_sha256)})
    def encode(package):
        model.append(package)
        return b"portable source assertions only"
    monkeypatch.setattr(whole.nwp,"encode_package",encode)
    monkeypatch.setattr(whole.nwp,"decode_package",lambda *a,**k: None)
    def export(doc,extent,opts="O2"):
        film=composition.read(doc)
        whole.compile_whole(doc,film,whole.overlay_atlas(film,extent),dxc=None,
            cache_dir=None,optimization=opts,allow_unpinned_dxc=True,stage=tmp_path,render_extent=extent)
        return model[-1]
    variants=whole.RENDER_PROFILES
    graph=compiler.load_graph(ROOT/composition.GRAPH)
    def old(shaders,*_):
        return shaders,False
    with monkeypatch.context() as patch:
        patch.setattr(promotion,"specialize",old)
        baseline=export(graph,variants["2160p"])
    def capture(shaders,context,*shape):
        got,ready=measured(shaders,context,*shape)
        recorded.append((shaders,context,shape,ready))
        return got,ready
    monkeypatch.setattr(promotion,"specialize",capture)
    final=export(graph,variants["2160p"])
    original,context,shape,ready=recorded[-1]
    assert ready is True
    assert {old.shader_id for old,new in zip(baseline.shaders,final.shaders,strict=True)
            if old.blob!=new.blob}==set(promotion.QUALIFIED)
    for field in ("frame","initialization","resources","parameters","audio_song","root_signatures"):
        assert getattr(baseline,field)==getattr(final,field)
    frame, resources, params=shape
    scratch=next(i for i,r in enumerate(resources) if r.resource_id==7)
    larger=list(resources)
    larger[scratch]=replace(larger[scratch],size_bytes=larger[scratch].size_bytes+8)
    assert measured(original,context,frame,larger,params)==(original,False)
    altered=list(frame)
    altered[550]=altered[549]
    assert measured(original,context,altered,resources,params)==(original,False)

    for profile in ("1080p","1440p"):
        export(graph,variants[profile])
    export(graph,variants["2160p"],"O0")
    assert len(recorded)==1
    # A legal source substitution under the same editable c_pre_d label
    # does not cause partial promotion on any of the other cues.
    graph.nodes["clip_5"].params["production"]=["c_intro.production.json"]
    export(graph,variants["2160p"])
    assert [x[-1] for x in recorded]==[True,False]
