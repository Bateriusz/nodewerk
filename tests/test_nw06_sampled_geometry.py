"""One sampled map on a typed RDL4 bank with immutable raw geometry."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import struct
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_layout as abi
import nw06_retained_geometry_recipe as geometry
import nw08_editor as editor
import nwp_package as wire
import nwp_retained
from test_nw06_raster_package import encode_invalid
from test_nw06_retained_recipe_native_source import native_helper, native
from test_nw06_retained_two_light_wire import roundtrip
from test_nw06_retained_wire import retained_public_reader, standalone

NEUTRAL = ROOT / "fixtures/nw06/retained-sampled-recipe/neutral-raw.nwgraph"


def test_authoring_selects_the_exact_map_and_raw_shader_roles(tmp_path, native_helper):
    doc = compiler.load_graph(NEUTRAL)
    assert not compiler.validate_graph_document(doc)
    assert native(native_helper, "validate", NEUTRAL).returncode == 0
    scene = retained.read(doc)
    assert scene.version == 4 and scene.geometry_recipes
    a = retained.lower_program(doc)
    assert len(a.shaders) == 102
    assert len({s.generated.hlsl_sha256 for s in a.shaders if s.generated.entry_point == "RetainedProducerCS"}) == 1
    assert {s.shader_id for s in a.shaders if "ByteAddressBuffer Recipe:register(t0)" in s.generated.hlsl} == {100,116,601}
    assert [(e["role"], e["ordinal"], e["shader_id"]) for e in
            geometry.fingerprint_entries(a.parameters, a.roots, a.initialization)] == [(1,0,100),(1,1,116),(2,0,601)]
    session = editor.GraphEditorSession.open(NEUTRAL)
    pattern = json.loads(session.node("pattern").params["recipe"][0])
    branch, = pattern["branches"]
    branch["base_rgba8"][:3] = [0]*3
    branch["rectangles"][0]["rgba8"][:3] = [0]*3
    edited = session.set_parameter("pattern", "recipe", [json.dumps(pattern, separators=(",", ":"))])
    assert edited.valid
    path = tmp_path / "edited.nwgraph"
    session.save(path)
    assert editor.GraphEditorSession.open(path).semantic_digest == edited.semantic_digest
    b = retained.lower_program(compiler.load_graph(path))
    assert a.parameters == b.parameters and a.initialization == b.initialization
    assert [(x.shader_id, x.generated.entry_point) for x,y in zip(a.shaders, b.shaders, strict=True)
            if x.generated.hlsl != y.generated.hlsl] == [(828, "RetainedImageWorkCS")]
    doc.nodes["render"].version = "4.0.0"
    with pytest.raises(ValueError, match="explicit retained renderer"):
        retained._lower_assembled(doc, scene)
    assert not retained.read(doc).geometry_recipes
    doc.nodes["render"].version = "8.0.0"
    with pytest.raises(ValueError):
        retained.read(doc)


def test_only_renderer9_binds_one_mapped_producer_to_raw_geometry(tmp_path, native_helper):
    first = compiler.load_graph(NEUTRAL)
    render = first.nodes["render"]
    for a,b in (("mesh","mesh_aux"), ("texture","texture_aux")):
        render.inputs[a], render.inputs[b] = render.inputs[b], render.inputs[a]
    render.params["observed_image"] = ["0"]
    single = deepcopy(first)
    for name in ("retained", "fragments", "house"):
        del single.nodes[name]
    render = single.nodes["render"]
    del render.inputs["mesh_aux"], render.inputs["texture_aux"]
    materials = json.loads(render.params["receiver_materials"][0])
    materials["rows"] = materials["rows"][:1]
    render.params["receiver_materials"] = [json.dumps(materials)]
    two = compiler.load_graph(NEUTRAL)
    for source,target in (("house_aux","house"), ("retained_aux","retained"), ("pattern","second_map")):
        two.nodes[target] = deepcopy(two.nodes[source])
        two.nodes[target].node_id = target
    two.nodes["retained"].inputs = {"mesh": ("house","out"), "material_texture": ("second_map","out")}
    for name, doc in (("first", first), ("single", single), ("two", two)):
        doc.nodes["render"].version = "4.0.0"
        assert not retained.read(doc).geometry_recipes
        doc.nodes["render"].version = "9.0.0"
        path = tmp_path / (name + ".nwgraph")
        path.write_text(compiler.emit_semantic_graph_text(doc), encoding="utf-8")
        assert (native(native_helper, "validate", path).returncode == 0) == (name != "two")
        if name == "two":
            with pytest.raises(ValueError, match="exactly one sampled producer"):
                retained.read(doc)
        else:
            model = standalone(document=doc)
            assert len([p for p in model.parameters if p.type == geometry.TYPE]) == (2 if name == "single" else 3)
            assert nwp_retained.parse_ownership(model).banks[0].version == 4


def test_both_readers_bind_raw_descriptors_and_reject_resealed_swaps(retained_public_reader, tmp_path, monkeypatch):
    model = standalone(document=compiler.load_graph(NEUTRAL))
    roundtrip(retained_public_reader, model, tmp_path)
    raw = [p for p in model.parameters if p.type == geometry.TYPE]
    assert [p.parameter_id for p in raw] == [150,151,152]
    by_id = {r.resource_id:r for r in model.resources}
    for p in raw:
        r = by_id[p.parameter_id]
        assert (r.pass_family, r.binding_slot, r.size_bytes) == (abi.V4_INIT, 14, len(p.value))

    def reject(label, bad):
        encoded = encode_invalid(bad, monkeypatch)
        assert not wire.validate_package_bytes(encoded)[0], label
        path = tmp_path / "rejected.nwp"
        path.write_bytes(encoded)
        check = subprocess.run([str(retained_public_reader), str(path), str(tmp_path / "bad.nwp"), "roundtrip"],
                               capture_output=True, timeout=20)
        assert check.returncode == 3, (label, check.stderr)

    for p in raw:
        r = by_id[p.parameter_id]
        reject("missing", replace(model, parameters=[q for q in model.parameters if q is not p]))
        for changes in (dict(pass_family=abi.V2_INIT), dict(binding_slot=11), dict(size_bytes=r.size_bytes+4)):
            reject(changes, replace(model, resources=[replace(q, **changes) if q is r else q for q in model.resources]))
        for offset, value in ((8, 3), (12, 2), (16, 999)):
            body = bytearray(p.value)
            struct.pack_into("<I", body, offset, value)
            reject((offset, value), replace(model, parameters=[
                replace(q, value=bytes(body)) if q is p else q for q in model.parameters]))
        init = list(model.initialization)
        upload = next(i for i in init if i.opcode == "init.upload_resource" and i.operands[0].value == p.parameter_id)
        reject("duplicate upload", replace(model, initialization=init+[upload]))
        init.remove(upload)
        reject("late upload", replace(model, initialization=init+[upload]))
    init = list(model.initialization)
    i,j = [k for k,op in enumerate(init) if op.opcode == "init.set_descriptor_table" and op.operands[2].value in (150,151)]
    init[i], init[j] = init[j], init[i]
    reject("swapped producer recipes", replace(model, initialization=init))
