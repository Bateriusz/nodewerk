"""Source-derived opening controls; no native/GPU execution is implied."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_raster as raster
import nw06_raster_mesh as mesh
import nw08_editor as editor

SOURCE = ROOT / "samples/candytron-opening/bunt.nwgraph"


@pytest.fixture(scope="module")
def document():
    return compiler.load_graph(SOURCE)


def triangle_digest(level, rotate=False):
    rows=[]
    for face in level.faces:
        if rotate: face=face[1:]+face[:1]
        for indices in ((0,1,2),(0,2,3)):
            t=[tuple(round(v,10) for v in level.positions[face[i]]) for i in indices]
            rows.append(min(tuple(t[i:]+t[:i]) for i in range(3)))
    return hashlib.sha256(json.dumps(sorted(rows),separators=(",",":")).encode()).hexdigest()


def test_source_ordered_geometry_and_quad_diagonal(document):
    scene=raster.read(document)
    assert [(len(x.positions),len(x.faces)) for x in scene.levels]==[(18,16),(66,64),(258,256)]
    # Independent pinned-source face mutation control: full oriented triangle
    # coordinates, rounded to 1e-10 only for ordinary reference sum order.
    expected="aa8d152a1b7f192a3f1c3455c452b2ce278c85a0df5cae2c92b9ce0474eccf0c"
    assert triangle_digest(scene.levels[-1])==expected
    assert triangle_digest(scene.levels[-1],rotate=True)!=expected
    normals,edge2,normal2=scene.levels[-1].normals()
    assert edge2==pytest.approx(.0023638997852347757,abs=1e-14)
    assert normal2**.5==pytest.approx(2.1336698438123167,abs=1e-12)
    assert all(mesh.dot(n,n)==pytest.approx(1,abs=1e-13) for n in normals)


def test_source_clock_framing_and_late_layer(document):
    scene=raster.read(document)
    assert scene.viewport==(240,0,1440,1080)
    assert scene.camera["projection_scale"]==(2.2578125,3.0096638202667236)
    assert scene.source_time(40000)==(36750,15019)
    assert scene.source_time(60000)==(55125,22528)
    assert scene.source_time(174542)==scene.source_time(0xffffffff)==(160360,65536)
    assert len(scene.layers[0].ticks)==1930
    assert [scene.layers[0].codes(t) for t in (30000,40000,60000,100000,140000)]==[
        (171,160,150),(255,255,255),(128,207,255),(0,68,211),(0,200,72)]
    assert len(scene.textures[0]["layers"])==6
    assert len(scene.textures[1]["layers"][0]["edges"])==3


@pytest.mark.parametrize("node,key,value,reason",[
    ("box","scale",["1e-40","-.5","-.7"],"normal binary32"),
    ("glow_material","uv_translation",["1e37","0","0"],"packed value"),
    ("smooth","iterations",["3"],"integer"),
    ("point","attenuation",["1","1","0"],"constant"),
])
def test_unsupported_numeric_inputs_reject_before_lowering(document,node,key,value,reason):
    changed=deepcopy(document);changed.nodes[node].params[key]=value
    with pytest.raises(ValueError,match=reason): raster.read(changed)
    assert any(x["code"]=="invalid_raster_source" for x in compiler.validate_graph_document(changed))


def test_nested_track_glyph_and_unknown_fields_reject(document):
    changed=deepcopy(document)
    raw=json.loads(changed.nodes["scene"].params["transforms"][0])
    raw["stages"][1]["x_scale_track"]["offset_end"]=-7
    changed.nodes["scene"].params["transforms"]=[json.dumps(raw)]
    with pytest.raises(ValueError,match="singular"): raster.read(changed)
    changed=deepcopy(document)
    raw=json.loads(changed.nodes["digits"].params["recipe"][0])
    raw["layers"][0]["placements"][0]["origin_q16"][0]=True
    changed.nodes["digits"].params["recipe"]=[json.dumps(raw)]
    with pytest.raises(ValueError,match="integer"): raster.read(changed)
    raw["layers"][0]["unowned_payload"]="bitmap"
    changed.nodes["digits"].params["recipe"]=[json.dumps(raw)]
    with pytest.raises(ValueError,match="expected fields"): raster.read(changed)


def test_source_roundtrip_and_edit_controls(document):
    assert all(document.nodes[name].residency=="logical" for name in ("box","smooth","glow","digits"))
    text=compiler.emit_semantic_graph_text(document)
    reopened,diagnostics=compiler.parse_graph_text(text)
    assert not diagnostics
    assert raster.read(reopened)==raster.read(document)
    changed=deepcopy(reopened);changed.nodes["smooth"].params["iterations"]=["1"]
    assert len(raster.read(changed).levels[-1].positions)==66
    changed=deepcopy(reopened)
    raw=json.loads(changed.nodes["glow"].params["recipe"][0]);raw["layers"][0]["center"][0]=.625
    changed.nodes["glow"].params["recipe"]=[json.dumps(raw)]
    assert raster.read(changed).textures!=raster.read(document).textures
    changed.nodes["box"].params["scale"][0]="-.875"
    assert raster.read(changed).levels[-1].positions!=raster.read(document).levels[-1].positions


def test_dead_side_closure_rejects(document):
    changed=deepcopy(document);node=deepcopy(changed.nodes["glow"]);node.node_id="unused"
    changed.nodes[node.node_id]=node
    with pytest.raises(ValueError,match="dead side"): raster.read(changed)


def test_glyph_pixel_bounds_cover_clipped_mirrored_and_offscreen_samples(document):
    import nw06_raster_shaders as shaders
    sys.path.insert(0,str(ROOT/"tools/ci"))
    import bunt_raster_reference as reference
    actual=raster.read(document).textures[1]["layers"][0]
    assert [(b[2]-b[0],b[3]-b[1]) for b in actual["pixel_bounds"]]==[(57,65),(58,65),(57,65)]
    changed=deepcopy(document)
    recipe=json.loads(changed.nodes["digits"].params["recipe"][0])
    recipe.update(width=16,height=16,base_rgba8=[200,150,100,255])
    layer=recipe["layers"][0]
    layer["contours_q16"]={"X":[[[0,0],[65536,0],[65536,65536],[0,65536]]]}
    layer["placements"]=[
        {"glyph":"X","origin_q16":[-8192,8192],"scale_q16":[32768,32768]},
        {"glyph":"X","origin_q16":[65536,49152],"scale_q16":[-16384,16384]},
        {"glyph":"X","origin_q16":[131072,131072],"scale_q16":[16384,16384]},
    ]
    changed.nodes["digits"].params["recipe"]=[json.dumps(recipe)]
    scene=raster.read(changed);texture=scene.textures[1];layer=texture["layers"][0]
    assert layer["pixel_bounds"]==((0,2,6,10),(12,12,16,16),(16,16,16,16))
    # Independently walk exact integer crossings without a bounding guard.
    # Any inside subsample must belong to its compiler-derived pixel box.
    for edges,box in zip(layer["edges"],layer["pixel_bounds"],strict=True):
        for y in range(16):
            for x in range(16):
                for sy in range(4):
                    for sx in range(4):
                        px=x*65536+(2*sx+1)*8192;py=y*65536+(2*sy+1)*8192;inside=False
                        for a,b in edges:
                            dy=b[1]-a[1]
                            if dy and ((a[1]>py)!=(b[1]>py)):
                                lhs=(px-a[0])*dy;rhs=(py-a[1])*(b[0]-a[0])
                                if (lhs<rhs if dy>0 else lhs>rhs):inside=not inside
                        if inside:assert box[0]<=x<box[2] and box[1]<=y<box[3]
    assert reference.glyph_coverage(layer,8,8)==0
    assert reference.texture_pixel(texture,8,8)==(199,149,99,254)
    hlsl=shaders.image(scene,1)
    assert "if(any(pixel<bounds.xy)||any(pixel>=bounds.zw))continue;" in hlsl
    # A skipped outline still reaches the layer-level zero-coverage Fade64;
    # its two truncated products decay the background even without coverage.
    assert hlsl.index("continue;")<hlsl.index("for(uint e=")<hlsl.index("color=Fade64(color,")


def test_real_studio_edit_save_reopen_restores_native_source_identity(tmp_path,monkeypatch):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST",raising=False)
    executable=compiler._ensure_nw02_digest_binary()
    if executable is None:
        if compiler._nw02_digest_compiler() is None:pytest.skip("real canonical source test requires C++20")
        pytest.fail("the real NW02 source helper did not build")
    with compiler._verified_nw02_executable(executable.resolve(),executable.parent.resolve()):
        session=editor.GraphEditorSession.open(SOURCE);initial=session.semantic_digest
        assert session.semantic_digest_canonical
        edits=[("smooth","iterations",["1"]),
               ("box","scale",["-.875","-.5102691650390625","-.7701263427734375"])]
        for node,name in (("glow","recipe"),("digits","recipe"),("render","screen_layers")):
            raw=json.loads(session.parameter(node,name)[0])
            if node=="glow":raw["layers"][0]["center"][0]=.625
            elif node=="digits":raw["layers"][0]["placements"][0]["origin_q16"][0]=2500
            else:raw["layers"][0]["base_rgb_q16"][0]=65024
            edits.append((node,name,[json.dumps(raw,separators=(",",":"))]))
        for i,(node,name,value) in enumerate(edits):
            original=session.parameter(node,name)
            result=session.set_parameter(node,name,value)
            assert result.valid and session.semantic_digest_canonical and session.semantic_digest!=initial
            saved=session.save(tmp_path/f"edit-{i}.nwgraph")
            reopened=editor.GraphEditorSession.open(saved)
            assert reopened.semantic_digest_canonical and reopened.semantic_digest==session.semantic_digest
            assert raster.read(reopened.document)==raster.read(session.document)
            assert session.set_parameter(node,name,original).valid
            assert session.semantic_digest_canonical and session.semantic_digest==initial
        rejected=session.set_parameter("box","scale",["1e-40","-.5","-.7"])
        assert not rejected.valid and session.semantic_digest==initial


def test_multipart_source_height_aliases_and_clock_anchors():
    sys.path.insert(0,str(ROOT/"tools/ci"))
    import theta_raster_reference as reference
    import nw06_multipart_surface as surfaces
    import math
    scene=raster.read(compiler.load_graph(ROOT/"samples/theta/wormhole.nwgraph"))
    assert scene.band_counts==(2056,6132)
    assert scene.instances["count"]==26
    height=reference.source_height()
    assert [height[i] for i in [0,1,27,51,512,1023]]==[31523,31351,13291,1358,31523,31630]
    uv=[-32.000004,-32.,-31.999998,31.999998,32.,32.000004]
    assert [reference.periodic(u,1024) for u in uv]==[67108608,0,128,67108736,0,256]
    assert [reference.sampled_height(u) for u in uv]==[31522,31523,31521,31522,31523,31521]
    assert reference.center()==pytest.approx((-103.21747008,-.01333160,0),abs=2e-6)
    assert reference.vertex(0,0)==reference.vertex(0,8)
    assert reference.vertex(0,3)[2]==reference.vertex(1,2055)[2]==1769
    assert reference.vertex(1,128)[0]==pytest.approx((-21.838235,104.921765,-.005),abs=2e-5)
    assert reference.instance(25)==pytest.approx((-.029361,.090364,13.617976),abs=2e-5)
    for keys in (scene.instances["phase"],scene.camera["phase"],*(l["gain"] for l in scene.layers)):
        for t, val in keys:
            assert reference.phase(keys,t)==val
            assert abs(reference.phase(keys,t-1)-val)<.0001 and abs(reference.phase(keys,t+1)-val)<.0001
    assert reference.phase(scene.instances["phase"],333914)==0
    assert scene.instances["scale_keys"][0]==(0,0)
    assert scene.layers[0]["gain"]==((396522,0),(459131,1),(751305,1),(834783,0))
    assert scene.layers[1]["gain"]==((333914,0),(417392,1),(709566,1),(793044,0))
    _,amp,freq,off=scene.motion
    assert amp*math.sin(2*math.pi*(freq*18+off))>0>amp*math.sin(2*math.pi*(freq*20+off))
    assert surfaces.output(scene).count("color=saturate(")==2
