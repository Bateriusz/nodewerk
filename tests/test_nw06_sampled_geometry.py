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


def linked_sampled(tmp_path, middle, extent=(1920,1080)):
    from shutil import copyfile
    from test_nw06_retained_film import structural_program
    import debris_retained_geometry_reference as ordinary
    import retained_sampled_recipe_controls as controls

    folder = ROOT / "fixtures/whole_film/projection-translation"
    doc = compiler.load_graph(folder / "neutral-film.nwgraph")
    copyfile(folder / "neutral-clock.song.json", tmp_path / "neutral-clock.song.json")
    template = doc.nodes.pop("plate")
    previous = "clips"
    a = controls.raw_document("neutral")
    if middle == 8:
        b = ordinary.neutral_document()
        b.nodes["render"].version = "8.0.0"
    elif middle == 4:
        b, _ = controls.source("neutral")
    else:
        assert middle == 9
        b = controls.raw_document("neutral-black")
    for name, child, tick, duration, filename in (("first", a, 1000, 2000, "a.nwgraph"),
                                                 ("other", b, 0, 37000, "b.nwgraph"),
                                                 ("again", None, 20000, 1000, "a.nwgraph")):
        if child is not None:
            child.settings.update(nw06_output_width="1920", nw06_output_height="1080")
            (tmp_path / filename).write_bytes(compiler.emit_semantic_graph_text(child).encode())
        clip = deepcopy(template)
        clip.node_id = name
        clip.params = dict(production=[filename], duration=[str(duration)], local_start=[str(tick)], label=[name])
        clip.inputs = {"previous": (previous, "out")}
        doc.nodes[name] = clip
        previous = name
    doc.nodes["sequence"].inputs["clips"] = (previous, "out")
    path = tmp_path / "master.nwgraph"
    path.write_bytes(compiler.emit_semantic_graph_text(doc).encode())
    return structural_program(compiler.load_graph(path), extent)


@pytest.mark.parametrize("middle", [4, 8, 9])
def test_linker_binds_each_sampled_recipe_to_one_bank_and_reuses_reentry(
        middle, tmp_path, retained_public_reader, monkeypatch):
    from production_distribution import _verified_retained_fingerprint
    from release_sample_delivery import raster_program_rows

    doc, film, lowered, model = linked_sampled(tmp_path, middle)
    proof = nwp_retained.parse_ownership(model)
    a,b = proof.banks
    assert (a.version, b.version) == (4, 2 if middle == 8 else 4)
    assert a.resources.isdisjoint(b.resources)
    assert len(proof.body_spans) == 3
    assert [tuple(model.frame[i:j]) for i,j in proof.body_spans] == [a.body, b.body, a.body]
    bound = geometry.fingerprint_entries(model.parameters, model.root_signatures, model.initialization)
    assert bound == _verified_retained_fingerprint(model.parameters, model.initialization, model.root_signatures)
    assert len(bound) == (3 if middle == 4 else 6)
    for row in raster_program_rows(doc, film, model, lowered):
        assert [r[0] for r in row["occurrences"]] == (
            [0,2] if row["slot"] in a.shaders else [1] if row["slot"] in b.shaders else [])
    roundtrip(retained_public_reader, model, tmp_path)

    def reject(bad):
        payload = encode_invalid(bad, monkeypatch)
        assert not wire.validate_package_bytes(payload)[0]
        source = tmp_path / "bad.nwp"
        source.write_bytes(payload)
        result = subprocess.run([str(retained_public_reader), str(source), str(tmp_path / "rejected.nwp"),
                                 "roundtrip"], capture_output=True, timeout=20)
        assert result.returncode == 3 and b"checksum" not in result.stderr.lower()

    for p in model.parameters:
        if p.type == geometry.TYPE and p.parameter_id in a.resources:
            payload = bytearray(p.value)
            struct.pack_into("<I", payload, 16, b.table)
            reject(replace(model, parameters=[replace(q, value=bytes(payload)) if q is p else q
                                              for q in model.parameters]))
    if middle == 9:
        by_id = {r.resource_id:r for r in model.resources}
        for slot in (11, 12, 13, 14):
            def descriptors(bank):
                return [i for i,op in enumerate(model.initialization)
                        if op.opcode == "init.set_descriptor_table"
                        and op.operands[2].value in bank.resources
                        and by_id[op.operands[2].value].binding_slot == slot]
            i, j = descriptors(a)[0], descriptors(b)[0]
            init = list(model.initialization)
            init[i], init[j] = init[j], init[i]
            reject(replace(model, initialization=init))


def test_geometry_only_edit_refreshes_one_recipe_without_recompiling_a_shader():
    source = compiler.load_graph(NEUTRAL)
    before = retained.lower_program(source)
    assembly = json.loads(source.nodes["house_aux"].params["recipe"][0])
    assembly["prototypes"][0]["srt"][6] += .125
    source.nodes["house_aux"].params["recipe"] = [json.dumps(assembly, separators=(",", ":"))]
    after = retained.lower_program(source)
    assert before.initialization == after.initialization
    assert before.shaders == after.shaders
    assert [b.parameter_id for a,b in zip(before.parameters, after.parameters, strict=True) if a != b] == [151]
    def fingerprints(leaf):
        return geometry.fingerprint_entries(leaf.parameters, leaf.roots, leaf.initialization)
    assert [b["resource_id"] for a,b in zip(fingerprints(before), fingerprints(after), strict=True)
            if a != b] == [151]


@pytest.mark.parametrize("extent", [(1920,1080), (2560,1440), (3840,2160)])
def test_fresh_per_profile_replay_authenticates_both_work_programs_and_all_returns(tmp_path, monkeypatch, extent):
    import raster_shader_verify
    import retained_sampling_shader_verify as verifier
    from test_nw06_retained_sampled_recipe_controls import source_blob
    from hashlib import sha256

    class CodecReplay:
        def __init__(self, tooling):
            self.tooling = tooling
            self.keys = set()

        def verify(self, *, hlsl, slot, actual_dxil, entry_point, target, thread_group, family):
            raster_shader_verify.role_contract(entry_point, target, thread_group, family)
            if actual_dxil != source_blob(hlsl, target):
                raise ValueError(f"sealed {entry_point} differs from independently compiled program")
            self.keys.add((hlsl, entry_point, target, tuple(thread_group), family))
            self.tooling.compile_count = len(self.keys)
            self.tooling.checked_slots += 1
            return {"windows_dxil_sha256": sha256(actual_dxil).hexdigest()}

    monkeypatch.setattr(raster_shader_verify, "RasterShaderReplay", CodecReplay)
    source, film, lowered, model = linked_sampled(tmp_path, 9, extent)
    cap = replace(model.capability, toolchain_dxc_version="1.8.2407.7", toolchain_identity="dxc:1.8.2407.7")
    cap = replace(cap, profile_fingerprint=cap.computed_profile_fingerprint())
    shaders = [replace(row, blob=source_blob(code.hlsl, code.target))
               for row, code in zip(model.shaders, lowered[5], strict=True)]
    model = replace(model, capability=cap, shaders=shaders)
    checked = verifier.verify_programs(source, film, model, lowered, extent)
    assert checked["metrics"]["distinct_compiles"] == 69
    assert checked["metrics"]["matched_slots"] == 204
    a,b = [r for r in checked["records"] if r["local_slot"] == 828]
    assert a["entry"] == b["entry"] == "RetainedImageWorkCS"
    assert [i for i,_ in a["occurrences"]] == [0,2] and [i for i,_ in b["occurrences"]] == [1]
    assert a["table"] != b["table"] and a["windows_dxil_sha256"] != b["windows_dxil_sha256"]
    foreign = list(shaders)
    foreign[a["slot"]-1] = replace(foreign[a["slot"]-1], blob=shaders[b["slot"]-1].blob)
    sealed = wire.encode_package(replace(model, shaders=foreign))
    donor = wire.decode_package(sealed, allow_dev=True)
    assert donor.capability == model.capability
    with pytest.raises(ValueError, match="sealed RetainedImageWorkCS differs"):
        verifier.verify_programs(source, film, donor, lowered, extent)
    with pytest.raises(ValueError, match="budget exceeded"):
        verifier.verify_programs(source, film, model, lowered, extent, remaining=0)


@pytest.mark.skipif(sys.platform != "linux", reason="Ubuntu pinned replay tools")
def test_sampled_replay_tool_processes_share_the_remaining_absolute_deadline(tmp_path):
    import time
    from solid_surface_shader_verify import SolidSurfaceReplay

    started = time.monotonic()
    with SolidSurfaceReplay(expires=started + 1.5) as tools:
        tools.root = tools.work = tmp_path
        child = [sys.executable, "-I", "-B", "-c"]
        assert tools._run(child + ["import time; time.sleep(.2); print('first')"]) == b"first\n"
        with pytest.raises(ValueError, match="failed to run") as failure:
            tools._run(child + ["import time; time.sleep(10)"])
        assert isinstance(failure.value.__cause__, subprocess.TimeoutExpired)
        assert 0 < failure.value.__cause__.timeout < 1.35
        assert time.monotonic() - started < 6
        with pytest.raises(ValueError, match="before launch"):
            tools._run(child + ["open('late', 'wb').close()"])
        assert not (tmp_path / "late").exists()
        with pytest.raises(ValueError, match="before launch"):
            tools._setup()
