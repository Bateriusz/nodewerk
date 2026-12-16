"""Versioned procedural colors and ordinary export; no GPU result is implied."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_multipart as multipart
import nw06_multipart_images as images
import nw06_raster as raster
import nwp_package as nwp

FIXTURES = ROOT / "fixtures/graphs/channels15"
SPEC = json.loads((FIXTURES / "source-spec.json").read_text())


def test_operator_schema_admits_v2_only_for_channels15():
    from schema_validator import SchemaValidationError, validate_instance
    contracts = json.loads((ROOT / "schemas/nw06-operator-contracts.v1.json").read_text())
    schema = json.loads((ROOT / "schemas/nw06-operator-contracts.schema.json").read_text())
    validate_instance(contracts, schema)
    colored = [row for row in contracts["operators"] if row["operator_id"] == "nw.texture.channels15"]
    assert {row["operator_version"] for row in colored} == {"1.0.0", "2.0.0", "3.0.0", "4.0.0"}
    changed = deepcopy(contracts)
    other = next(row for row in changed["operators"] if row["operator_id"] == "nw.render.multipart")
    other["operator_version"] = "2.0.0"
    with pytest.raises(SchemaValidationError, match="1.0.0"):
        validate_instance(changed, schema)
    # Generated and ordered source raster use distinct directional and render versions.
    for operator, versions, rejected in (
        ("nw.light.directional", ["2.0.0", "3.0.0", "4.0.0"], ("5.0.0", "6.0.0")),
        ("nw.render.raster_passes", ["1.0.0", "2.0.0", "4.0.0", "5.0.0", "6.0.0", "7.0.0", "8.0.0", "9.0.0", "10.0.0"],
         ("3.0.0", "11.0.0")),
    ):
        declared = [row for row in contracts["operators"] if row["operator_id"] == operator]
        assert sorted((row["operator_version"] for row in declared), key=lambda v: int(v.split(".")[0])) == versions
        if operator == "nw.render.raster_passes":
            v6 = next(row for row in declared if row["operator_version"] == "6.0.0")
            assert {row["port"]: row.get("optional", False) for row in v6["inputs"] if row["logical_type"] == "light"} == {
                "light": False, "light_aux": False}
            v7 = next(row for row in declared if row["operator_version"] == "7.0.0")
            v8 = next(row for row in declared if row["operator_version"] == "8.0.0")
            v9 = next(row for row in declared if row["operator_version"] == "9.0.0")
            assert v7["inputs"] == v6["inputs"]
            assert v8["inputs"] == v6["inputs"] and v8["parameters"] == v6["parameters"]
            assert {row["port"]: row.get("optional", False) for row in v9["inputs"] if row["logical_type"] == "light"} == {
                "light": False, "light_aux": True, "light_extra": True}
            assert v9["parameters"] == v6["parameters"]
            assert next(row for row in v7["parameters"] if row["name"] == "rgb_filter")["required"] is True
            assert next(row for row in v6["parameters"] if row["name"] == "rgb_filter")["required"] is False
        for version in rejected:
            changed = deepcopy(contracts)
            other = next(row for row in changed["operators"] if row["operator_id"] == operator)
            other["operator_version"] = version
            with pytest.raises(SchemaValidationError):
                validate_instance(changed, schema)
    document = compiler.load_graph(FIXTURES / "neutral-colors.nwgraph")
    document.nodes["raster"].version = "2.0.0"
    assert any(d["code"] == "unknown_operator_version" for d in compiler.validate_graph_document(document))


@pytest.mark.parametrize("name", ["neutral-colors", "neutral-colors-edited", "bwsquare-producer-source"])
def test_colored_source_roundtrip_selects_explicit_version(name):
    document = compiler.load_graph(FIXTURES / (name + ".nwgraph"))
    assert not compiler.validate_graph_document(document)
    reopened, diagnostics = compiler.parse_graph_text(compiler.emit_semantic_graph_text(document))
    assert not diagnostics and raster.read(reopened) == raster.read(document)
    assert document.nodes["pattern"].version == "2.0.0"
    assert raster.read(document).textures[3]["version"] == "2.0.0"
    assert document.nodes["raster"].version == "1.0.0"
    assert "version" not in raster.read(document).height_image


@pytest.mark.parametrize("version,code", [
    ("1.0.0", "invalid_raster_source"),
    ("2.0.1", "unknown_operator_version"),
    ("3.0.0", "invalid_retained_source"),
    ("999.0.0", "unknown_operator_version"),
], ids=["1.0.0", "2.0.1", "3.0.0", "999.0.0"])
def test_colored_grammar_is_never_inferred_from_fields(version, code):
    document = compiler.load_graph(FIXTURES / "neutral-colors.nwgraph")
    document.nodes["pattern"].version = version
    diagnostics = compiler.validate_graph_document(document)
    assert any(d["code"] == code for d in diagnostics)
    with pytest.raises(ValueError):
        raster.read(document)
    legacy = compiler.load_graph(FIXTURES / "legacy-route-control.nwgraph")
    legacy.nodes["pattern"].version = "2.0.0"
    with pytest.raises(ValueError, match="base_rgba8"):
        raster.read(legacy)


@pytest.mark.parametrize("field,value", [
    ("base_rgba8", [0, 0, 0]), ("base_rgba8", [0, 0, 0, 256]),
    ("base_rgba8", [0, 0, 0, True]), ("rgba8", [1.0, 2, 3, 4]),
    ("rgba8", [-1, 0, 0, 255]), ("center", [float("inf"), 0]),
    ("radius", [0, -1]), ("half_size", [0, 3]),
    ("alpha", 1.1), ("power", float("nan")),
])
def test_colored_values_reject_before_lowering(field, value):
    document = compiler.load_graph(FIXTURES / "neutral-colors.nwgraph")
    recipe = deepcopy(SPEC["neutral"]["recipe"])
    branch = recipe["branches"][0]
    (branch if field == "base_rgba8" else branch["rectangles"][0])[field] = value
    document.nodes["pattern"].params["recipe"] = [json.dumps(recipe)]
    assert any(d["code"] == "invalid_raster_source" for d in compiler.validate_graph_document(document))
    with pytest.raises(ValueError):
        raster.lower_program(document)


def test_colored_unknown_missing_duplicate_and_scratch_limits_reject():
    original = SPEC["neutral"]["recipe"]
    invalid = []
    recipe = deepcopy(original); del recipe["branches"][0]["base_rgba8"]; invalid.append(recipe)
    recipe = deepcopy(original); del recipe["branches"][0]["rectangles"][0]["rgba8"]; invalid.append(recipe)
    recipe = deepcopy(original); recipe["branches"][0]["rectangles"][0]["gain"] = 1; invalid.append(recipe)
    recipe = deepcopy(original); recipe["branches"][0]["rectangles"] *= 5; invalid.append(recipe)
    recipe = deepcopy(original); recipe["branches"][0]["rectangles"] = []; invalid.append(recipe)
    recipe = deepcopy(original); recipe["transforms"] = [[0, 1, 1, .5, .5, 0]] * 5; invalid.append(recipe)
    recipe = deepcopy(original); recipe["branches"] *= 3; invalid.append(recipe)
    recipe = deepcopy(original); recipe.update(width=1024, height=1024); recipe["branches"] *= 2; invalid.append(recipe)
    recipe = deepcopy(original); recipe["branches"].append(deepcopy(recipe["branches"][0]))
    recipe["branches"][1]["transforms"] = [[0, 1, 1, .5, .5, 0]]; invalid.append(recipe)
    for recipe in invalid:
        with pytest.raises(ValueError):
            multipart.image_recipe(recipe, "2.0.0")
    document = compiler.load_graph(FIXTURES / "neutral-colors.nwgraph")
    document.nodes["pattern"].params["recipe"] = [json.dumps(original).replace('"width": 64', '"width": 64, "width": 64')]
    with pytest.raises(ValueError, match="duplicate key width"):
        raster.read(document)


def test_v1_hlsl_and_structural_package_bytes_are_unchanged():
    from test_nw06_raster_package import raster_source_model
    # Frozen on main a0460d00 before this extension. Structural DXIL containers
    # are wire fixtures; the separate HLSL digest covers every producer body.
    controls = [
        (ROOT / "samples/theta/wormhole.nwgraph", "015b2be648e39f287050d76c61870623e1afcb2bc5217e191d5b7297a78f944e",
         "ef79037a33b90b7e74ab5f21246f60e29e93700d66c213e19ab4687cac9bb058"),
        (FIXTURES / "legacy-route-control.nwgraph", "8e9c14fa1b9224886d85d4671df5f8fd878ea3bc43dca43833b6c6b9832fceab",
         "95c8ab1f78639cb21ffe0aba70e0bf33dabbf9abfb3a9bfc0849620d6cfff6c7"),
    ]
    for path, hlsl_digest, package_digest in controls:
        leaf = raster.lower_program(compiler.load_graph(path))
        source = json.dumps([s.generated.hlsl for s in leaf.shaders], separators=(",", ":")).encode()
        assert hashlib.sha256(source).hexdigest() == hlsl_digest
        assert hashlib.sha256(nwp.encode_package(raster_source_model(str(path)))).hexdigest() == package_digest


def test_color_edit_changes_only_work_shader_and_preserves_bank_and_mips():
    before, after = [raster.lower_program(compiler.load_graph(FIXTURES / name))
                     for name in ("neutral-colors.nwgraph", "neutral-colors-edited.nwgraph")]
    for field in ("resources", "parameters", "roots", "initialization", "frame_body"):
        assert getattr(before, field) == getattr(after, field)
    changes = [(a, b) for a, b in zip(before.shaders, after.shaders, strict=True)
               if a.generated.hlsl != b.generated.hlsl]
    assert len(changes) == 1 and changes[0][0].generated.entry_point == "RasterWorkCS"
    source = changes[0][0].generated.hlsl
    assert "uint4 c=uint4(2056u,4112u,6168u,32767u)" in source
    assert "GlowColor(c,uint4(28784u,4112u,8224u,32767u)" in source
    assert "(target*t>>16)" in source and "lerp(" not in source
    assert "if(pixel.y!=0)return;" not in source
    assert all(".v2" == root.convention[-3:] for root in before.roots)
    assert [p.type for p in before.parameters if p.name.startswith("nw.buffer.init.")] == ["raster_parts_v2"]
    assert all("(Decode8(Image[" in role.generated.hlsl and "&252u)>>2" in role.generated.hlsl
               for role in before.shaders if role.generated.entry_point == "RasterMipCS")


def test_source_bwsquare_preserves_primary_recipe_and_q16_affine():
    document = compiler.load_graph(FIXTURES / "bwsquare-producer-source.nwgraph")
    assert json.loads(document.nodes["pattern"].params["recipe"][0]) == SPEC["bitmap"]["recipe"]
    stages = list(images.stages(raster.read(document).textures[3], 12))
    assert stages[0].source.count("c=GlowColor(") == 10
    assert "uint4(32767u,32767u,32767u,32767u)" in stages[0].source
    assert "uint4(0u,0u,0u,32767u)" in stages[0].source
    assert "int2(62714,0)*pixel.x+int2(0,62714)*pixel.y+int2(1444864,1444864)" in stages[1].source
    assert "Interpolate15(top,bottom,frac.y)" in stages[1].source
    assert [s.entry for s in stages] == ["RasterWorkCS", "RasterFilterCS", "RasterStoreCS"] + ["RasterMipCS"] * 10


def test_colored_native_registry_edit_save_and_ordinary_package(tmp_path, monkeypatch):
    import nw08_editor as editor
    from test_nw06_export import _export_graph
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    executable = compiler._ensure_nw02_digest_binary()
    if executable is None:
        if compiler._nw02_digest_compiler() is None:
            pytest.skip("real canonical source test requires C++20")
        pytest.fail("the real NW02 source helper did not build")
    with compiler._verified_nw02_executable(executable.resolve(), executable.parent.resolve()):
        session = editor.GraphEditorSession.open(FIXTURES / "neutral-colors.nwgraph")
        assert session.semantic_digest_canonical
        initial = session.semantic_digest
        recipe = deepcopy(SPEC["neutral"]["recipe"])
        recipe["branches"][0]["rectangles"][0]["rgba8"] = SPEC["neutral"]["edited_first_rgba8"]
        assert session.set_parameter("pattern", "recipe", [json.dumps(recipe, separators=(",", ":"))]).valid
        assert session.semantic_digest_canonical and session.semantic_digest != initial
        saved = session.save(tmp_path / "colored.nwgraph")
        reopened = editor.GraphEditorSession.open(saved)
        assert reopened.semantic_digest == session.semantic_digest and reopened.semantic_digest_canonical
        result = _export_graph(tmp_path, saved, "colored")
        artifact = result.artifacts[nwp.COMMON_PROFILE_ID]
        model = nwp.decode_package(nwp.encode_package(artifact.package), allow_dev=True)
        leaf = raster.lower_program(reopened.document)
        assert model.resources == list(leaf.resources)
        assert model.initialization == list(leaf.initialization)
        assert model.frame[:-1] == list(leaf.frame_body)
        assert model.flags == 0  # Test PE/DXIL; actual Windows witness is separate.


def test_source_fade64_low_bits_preserve_color_and_alpha_lane_order():
    sys.path.insert(0, str(ROOT / "tools/ci"))
    import channels15_reference as reference
    assert reference.expand((1, 2, 127, 255)) == (128, 257, 16319, 32767)
    before, target = reference.expand((0, 1, 2, 3)), reference.expand((4, 5, 6, 7))
    assert reference.fade64(before, target, 0) == (0, 126, 256, 384)
    assert reference.fade64(before, target, 65534) == (512, 640, 770, 898)
    half = reference.fade64(reference.expand((16, 32, 48, 255)),
                            reference.expand((208, 176, 32, 255)), 32768)
    assert half == (14392, 13364, 5140, 32764)
    assert tuple(value >> 7 for value in half) == (112, 104, 40, 255)
    assert reference.fade64((0,) * 4, (32767,) * 4, 65534) == (32766,) * 4
    assert reference.fade64((32767,) * 4, (0,) * 4, 65534) == (0,) * 4
    assert reference.interpolate((32766, 0, 257, 385), (0, 32766, 128, 899), 32768) == (16382, 16382, 191, 641)


def test_independent_source_level0_controls_match_frozen_low_bits():
    sys.path.insert(0, str(ROOT / "tools/ci"))
    import channels15_reference as reference
    bitmap = SPEC["bitmap"]
    for row in bitmap["native_level0_controls"]:
        measured = reference.level0(bitmap["recipe"], (row["x"], row["y"]), bitmap["q16_inverse"])
        assert measured == tuple(row["rgba15"])
        assert tuple(value >> 7 for value in measured) == tuple(row["rgba8"])
    for row in SPEC["neutral"]["interior_rois"]:
        x0, y0, x1, y1 = row["bounds"]
        for x, y in ((x0, y0), (x1 - 1, y1 - 1)):
            measured = reference.hard_pixel(SPEC["neutral"]["recipe"], x, y)
            assert tuple(value >> 7 for value in measured) == tuple(row["rgba8"])
    assert reference.hard_pixel(SPEC["neutral"]["recipe"], *SPEC["neutral"]["base_pixel"]) == (2056, 4112, 6168, 32767)


@pytest.mark.parametrize("rotated", [False, True])
def test_colored_merge_blur_affine_and_invariance_reuse_unchanged_filters(rotated):
    # Both colors use the identical geometric program and scratch parity as
    # a v1 source. Only Work may change; every filter/store/mip remains exact.
    colored = deepcopy(SPEC["neutral"]["recipe"])
    colored.update(width=16, height=16, blur=[.0625, .0625])
    branch = colored["branches"][0]
    branch["rectangles"] = [dict(center=[.25, .5], radius=[0, 0], half_size=[.125, .5],
                                  alpha=.5, power=.25, rgba8=[19, 133, 241, 73])]
    branch["transforms"] = [[.125 if rotated else 0, 1, 1, .5, .5, 0]]
    peer = deepcopy(branch)
    peer["base_rgba8"] = [31, 1, 3, 5]
    colored["branches"].append(peer)
    colored["transforms"] = [[0, 1.25, .75, .125, .25, 3]]
    legacy = deepcopy(colored)
    for row in legacy["branches"]:
        del row["base_rgba8"]
        row["rectangles"] = [[*r["center"], *r["radius"], *r["half_size"], r["alpha"], r["power"]]
                             for r in row["rectangles"]]
    before = list(images.stages(multipart.image_recipe(legacy), 25))
    after = list(images.stages(multipart.image_recipe(colored, "2.0.0"), 25))
    assert [(s.entry, s.slots, s.threads) for s in before] == [(s.entry, s.slots, s.threads) for s in after]
    assert sum(a.entry == "RasterWorkCS" for a in after) == 2
    assert sum(a.entry == "RasterFilterCS" for a in after) == 8
    for a, b in zip(before, after, strict=True):
        if a.entry == "RasterWorkCS":
            assert a.source != b.source
            assert ("if(pixel.y!=0)return;" in b.source) is not rotated
        else:
            assert a.source == b.source
    sys.path.insert(0, str(ROOT / "tools/ci"))
    import channels15_reference as reference
    assert reference.merge((32766, 0, 257, 385), (128, 32766, 128, 899)) == (32767, 32766, 385, 1284)
    row = tuple(reference.expand((i, 10, 200, 64)) for i in range(16))
    blurred = reference.blur_row(reference.blur_row(row, .0625), .0625)
    blurred = reference.blur_row(reference.blur_row(blurred, .0625, vertical=True), .0625, vertical=True)
    # Red's periodic border goes 684 -> 684 -> 683 -> 682; its interior
    # goes 1027 -> 1027 -> 1026 -> 1025 through the four source passes.
    assert blurred[0] == (682, 1281, 25696, 8220)
    assert blurred[8] == (1025, 1281, 25696, 8220)


@pytest.mark.parametrize("width,height,levels,texels", [(128, 128, 8, 21845), (1024, 1024, 11, 1398101), (1024, 2, 2, 2560), (2, 1024, 2, 2560)])
def test_source15_mips_stop_at_first_unit_axis(width, height, levels, texels):
    recipe = deepcopy(SPEC["neutral"]["recipe"])
    recipe.update(width=width, height=height)
    admitted = multipart.image_recipe(recipe, "2.0.0")
    layout = images.source15_layout(admitted)
    assert len(layout) == levels and min(layout[-1][1:]) == 1
    assert layout[-1][0] + layout[-1][1]*layout[-1][2] == texels
    stages = list(images.source15_stages(admitted))
    mips = [stage for stage in stages if stage.entry == "RetainedImageMip15CS"]
    assert len(mips) == levels-1
    assert [stage.threads for stage in mips] == [w*h for _, w, h in layout[1:]]
    for stage in mips:
        assert "uint4 c=(sum+2u)>>2;" in stage.source
        assert "Image[" in stage.source and "Pack8(c>>7)" in stage.source
        assert "Decode8(Image[" not in stage.source
        assert stage.slots == (6, 7, 8)


@pytest.mark.parametrize("branches,transforms", [(1, 0), (1, 1), (2, 0), (2, 1)])
def test_source15_store_materializes_every_invariant_row_into_opposite_bank(branches, transforms):
    recipe = deepcopy(SPEC["neutral"]["recipe"])
    recipe.update(width=16, height=16)
    branch = recipe["branches"][0]
    for rectangle in branch["rectangles"]:
        rectangle["center"][1] = .5
        rectangle["half_size"][1] = .5
    branch["transforms"] = [[0, 1, 1, .5, .5, 0]] * transforms
    recipe["branches"] = [deepcopy(branch) for _ in range(branches)]
    admitted = multipart.image_recipe(recipe, "2.0.0")
    old = list(images.stages(admitted, 8))
    stages = list(images.source15_stages(admitted))
    prefix = old[:next(i for i, row in enumerate(old) if row.entry == "RasterStoreCS")]
    assert len(stages) == len(prefix) + 5
    for previous, current in zip(prefix, stages):
        assert previous.source == current.source.replace(current.entry, previous.entry)
    store = next(row for row in stages if row.entry == "RetainedImageStore15CS")
    assert store.threads == 256 and "if(pixel.y!=0)return;" not in store.source
    assert "uint j=2u*uint(pixel.x);" in store.source
    assert "Dst[2u*i]=packed.x;Dst[2u*i+1u]=packed.y;" in store.source
    old_slot = next(row for row in old if row.entry == "RasterStoreCS").slots[0]
    assert f"Src:register(u{old_slot})" in store.source
    assert f"Dst:register(u{13-old_slot})" in store.source
    for mip_index, stage in enumerate(row for row in stages if row.entry == "RetainedImageMip15CS"):
        source_slot = (13-old_slot) if mip_index % 2 == 0 else old_slot
        assert f"Src:register(u{source_slot})" in stage.source
        assert f"Dst:register(u{13-source_slot})" in stage.source


def test_source15_stage_grammar_distinguishes_merge_axis_and_affine_roles():
    recipe = deepcopy(SPEC["neutral"]["recipe"])
    recipe.update(width=16, height=16, blur=[.0625, .0625])
    recipe["branches"][0]["transforms"] = [[0, 1, 1, .5, .5, 0]]
    recipe["branches"] *= 2
    recipe["transforms"] = [[.125, 1, 1, .5, .5, 0]]
    stages = list(images.source15_stages(multipart.image_recipe(recipe, "2.0.0")))
    assert [stage.entry for stage in stages] == [
        "RetainedImageWorkCS", "RetainedImageBranchAffineCS",
        "RetainedImageWorkCS", "RetainedImageBranchAffineCS", "RetainedImageMergeCS",
        "RetainedImageBlurXCS", "RetainedImageBlurXCS",
        "RetainedImageBlurYCS", "RetainedImageBlurYCS", "RetainedImageTransformCS",
        "RetainedImageStore15CS", *(["RetainedImageMip15CS"]*4)]
    assert all(stage.slots == (6, 7, 8) for stage in stages)
    with pytest.raises(ValueError, match="channels15@2"):
        list(images.source15_stages({"width": 16, "height": 16}))


def test_static_native_registry_edit_save_and_ordinary_package(tmp_path, monkeypatch):
    import nw08_editor as editor
    import nw06_retained as retained
    from test_nw06_export import _export_graph
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST",raising=False)
    executable=compiler._ensure_nw02_digest_binary()
    if executable is None:
        if compiler._nw02_digest_compiler() is None:
            pytest.skip("real canonical source test requires C++20")
        pytest.fail("the real NW02 source helper did not build")
    with compiler._verified_nw02_executable(executable.resolve(),executable.parent.resolve()):
        session=editor.GraphEditorSession.open(FIXTURES/"neutral-static-lit.nwgraph")
        assert session.semantic_digest_canonical
        initial=session.semantic_digest
        recipe=json.loads(session.document.nodes["pattern"].params["recipe"][0])
        recipe["branches"][0]["rectangles"][0]["rgba8"]=[49,97,17,255]
        assert session.set_parameter("pattern","recipe",[json.dumps(recipe,separators=(",",":"))]).valid
        assert session.semantic_digest_canonical and session.semantic_digest!=initial
        saved=session.save(tmp_path/"static.nwgraph")
        reopened=editor.GraphEditorSession.open(saved)
        assert reopened.semantic_digest==session.semantic_digest and reopened.semantic_digest_canonical
        result=_export_graph(tmp_path,saved,"static")
        model=result.artifacts[nwp.COMMON_PROFILE_ID].package
        decoded=nwp.decode_package(nwp.encode_package(model),allow_dev=True)
        leaf=retained.lower_program(reopened.document)
        assert decoded.resources==list(leaf.resources) and decoded.initialization==list(leaf.initialization)
        assert decoded.frame[:-1]==list(leaf.frame_body)
        assert model.flags==0  # Synthetic export DXIL/PE, real source registry only.


@pytest.mark.parametrize("before,after,port", [
    ("nw.mesh.assembly@2.0.0", "nw.mesh.fragments@2.0.0", "mesh"),
    ("nw.mesh.assembly@2.0.0", "nw.mesh.assembly@1.0.0", "mesh"),
    ("nw.texture.channels15@2.0.0", "nw.texture.channels15@1.0.0", "texture"),
])
def test_static_native_registry_rejects_wrong_producer_version(tmp_path, before, after, port):
    executable=compiler._ensure_nw02_digest_binary()
    if executable is None:
        if compiler._nw02_digest_compiler() is None:
            pytest.skip("real source admission test requires C++20")
        pytest.fail("the real NW02 source helper did not build")
    source=(FIXTURES/"neutral-static-lit.nwgraph").read_text()
    assert before in source
    path=tmp_path/"wrong-producer.nwgraph"
    path.write_text(source.replace(before,after))
    for command in ("validate", "digest", "canonical"):
        result=subprocess.run([str(executable),command,str(path)],capture_output=True,text=True,timeout=30)
        assert result.returncode != 0, (command,result.stdout,result.stderr)
        assert "requires " in result.stdout+result.stderr
        assert "render."+port in result.stdout+result.stderr
