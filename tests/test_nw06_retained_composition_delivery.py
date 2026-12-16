"""Ordinary source/linked/Production provenance and independent replay demands."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import struct
import sys
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"tools"), str(ROOT/"tools/ci")]
import nw06_retained as retained
import nw06_retained_geometry_recipe as recipe
import nw06_retained_composition_program as composition
import nw05_schedule as schedule
import nwp_package as wire
import nwp_retained
import production_distribution as distribution
import raster_shader_verify as replay_roles
import retained_sampling_shader_verify as replay
from retained_composition_cases import moving_composition_document, linked_composition
from test_nw06_retained_wire import standalone, assert_public_roundtrip, retained_public_reader


@pytest.fixture(scope="module")
def linked(tmp_path_factory):
    return linked_composition(tmp_path_factory.mktemp("composition-linked"))


def test_actual_source_lowering_passes_both_readers_and_preserves_live_lifetimes(retained_public_reader, tmp_path):
    model = standalone(document=moving_composition_document())
    raw = wire.encode_package(model)
    assert wire.encode_package(wire.decode_package(raw, allow_dev=True)) == raw
    assert_public_roundtrip(retained_public_reader, tmp_path/"source.nwp", tmp_path/"roundtrip.nwp", "source12", raw)
    bank, = nwp_retained.parse_ownership(model).banks
    assert bank.version == 8 and len(bank.rows) == 36
    plan = schedule.build_logical_schedule(model)
    # All initialized data and immutable directories stay live across frames;
    # private image construction work has no frame alias to those resources.
    for ident in (10,12,13,100,103,106):
        resource = plan.resource(ident)
        assert resource is not None and resource.lifetime.persistent and not resource.alias_eligible
        assert any(a.phase == "initialization" for a in resource.access)
        assert any(a.phase == "frame" for a in resource.access)


def test_linker_relocates_all_directories_and_reuses_exact_return_bank(linked, retained_public_reader, tmp_path):
    _, _, _, model = linked
    raw = wire.encode_package(model)
    assert wire.decode_package(raw, allow_dev=True) == model
    assert_public_roundtrip(retained_public_reader, tmp_path/"linked.nwp", tmp_path/"roundtrip.nwp", "source12-linked", raw)
    proof = nwp_retained.parse_ownership(model)
    assert [bank.version for bank in proof.banks] == [8,8]
    assert not proof.banks[0].resources & proof.banks[1].resources
    bodies = [model.frame[a:b] for a,b in proof.body_spans]
    assert len(bodies) == 3 and bodies[0] == bodies[2] and bodies[0] != bodies[1]
    for bank in proof.banks:
        table = next(p for p in model.parameters if p.parameter_id == bank.table)
        assert struct.unpack_from("<I", table.value, 12) == (bank.table,)
        assert len([op for op in model.initialization if op.opcode == "init.upload_resource"
                    and op.operands[0].value == bank.table]) == 1


@pytest.mark.parametrize("owner", ["nw11", "nw13"])
def test_extracted_reader_has_only_source_free_composition_dependencies(tmp_path, owner):
    from nw11_build_bundle import TOOL_FILES
    from nw13_physical_film import HELPERS
    from test_nw06_groups_delivery import isolated
    model = standalone(document=moving_composition_document())
    with zipfile.ZipFile(tmp_path/"reader.zip", "w") as archive:
        for name in TOOL_FILES if owner == "nw11" else HELPERS:
            archive.write(ROOT/"tools"/name, "tools/"+name)
        archive.writestr("composition.nwp", wire.encode_package(model))
    extracted = tmp_path/"separate"
    with zipfile.ZipFile(tmp_path/"reader.zip") as archive:
        archive.extractall(extracted)
    script = """import importlib.util, pathlib, sys
root = pathlib.Path.cwd()
sys.path.insert(0, str(root / "tools"))
for name in ("nw03_compiler", "nw06_retained_composition", "nw06_retained_composition_program", "nw06_static_deform"):
    assert importlib.util.find_spec(name) is None
import nwp_package, nwp_retained
raw = (root / "composition.nwp").read_bytes()
model = nwp_package.decode_package(raw, allow_dev=True)
assert nwp_package.encode_package(model) == raw
assert [bank.version for bank in nwp_retained.parse_ownership(model).banks] == [8]
"""
    result = isolated(extracted, script)
    assert result.returncode == 0, result.stderr
    for name in ("nwp_retained_v8", "nw06_retained_composition_layout"):
        path = extracted/"tools"/(name+".py")
        saved = path.read_bytes(); path.unlink()
        rejected = isolated(extracted, script)
        assert rejected.returncode and name in rejected.stderr, rejected.stderr
        path.write_bytes(saved)


def test_independent_production_matches_typed_table_recipe_and_init_fingerprints(linked):
    _, _, _, model = linked
    groups, prototypes = distribution._verified_retained_fingerprints(
        model.parameters, model.initialization, model.root_signatures)
    assert not prototypes and len(groups) == 6
    assert groups == recipe.fingerprint_entries(model.parameters, model.root_signatures, model.initialization)
    tables = distribution._verified_composition_fingerprints(model.parameters)
    assert tables == composition.fingerprint_entries(model.parameters) and len(tables) == 2
    assert all(entry["root_bindings"][2] == ["draw_table","srv",8,0,2] for entry in groups)
    assert {p.type for p in model.parameters if p.type in recipe.TYPES} == set(recipe.TYPES)


@pytest.mark.parametrize("case", ["wrong-table-id","wrong-table-type","wrong-recipe-type","wrong-owner",
                                  "wrong-root-slot","wrong-init-owner","duplicate-dispatch"])
def test_production_rejects_resealed_owner_and_init_confusion(linked, case):
    _, _, _, model = linked
    params, roots, init = list(model.parameters), list(model.root_signatures), list(model.initialization)
    table = next(p for p in params if p.type == "retained_draws_v8")
    packet = next(p for p in params if p.type == "retained_geometry_recipe_v2")
    if case == "wrong-table-id":
        params[params.index(table)] = replace(table, parameter_id=table.parameter_id+1000)
    elif case == "wrong-table-type":
        params[params.index(table)] = replace(table, type="retained_draws_v7")
    elif case == "wrong-recipe-type":
        params[params.index(packet)] = replace(packet, type="retained_geometry_recipe_v1")
    elif case == "wrong-owner":
        raw = bytearray(packet.value); struct.pack_into("<I",raw,16,table.parameter_id+1000)
        params[params.index(packet)] = replace(packet,value=bytes(raw))
    else:
        entry = next(e for e in recipe.fingerprint_entries(params,roots,init) if e["resource_id"] == packet.parameter_id)
        root = next(r for r in roots if r.root_signature_id == entry["root_id"])
        at = next(i for i,op in enumerate(init) if op.opcode == "init.dispatch" and op.operands[-1].value == entry["shader_id"])
        if case == "wrong-root-slot":
            roots[roots.index(root)] = replace(root,bindings=tuple(replace(b,slot=1) if b.name == "draw_table" else b for b in root.bindings))
        elif case == "wrong-init-owner":
            op = init[at-2]
            init[at-2] = replace(op,operands=(*op.operands[:2],replace(op.operands[2],value=table.parameter_id+1000)))
        else: init.insert(at+1,init[at])
    with pytest.raises(ValueError):
        distribution._verified_retained_fingerprints(params,init,roots)


def test_new_program_roles_are_exactly_family_scoped():
    leaf = retained.lower_program(moving_composition_document())
    for shader in leaf.shaders:
        code = shader.generated
        replay_roles.role_contract(code.entry_point,code.target,code.thread_group,code.family)
        if "V8" in code.entry_point:
            with pytest.raises(ValueError,match="unsupported"):
                replay_roles.role_contract(code.entry_point,code.target,code.thread_group,code.family.replace(".v8",".v7"))


def test_source_replay_demands_every_actual_v8_slot_including_cache_hits(linked, monkeypatch):
    from test_nw06_retained_sampled_recipe_controls import source_blob
    import solid_surface_shader_verify
    document, film, lowered, model = linked
    demands = replay.demands(document,film,model,lowered,(1920,1080))
    assert len(demands) == 256
    assert sorted({tuple(c for c,_ in row[1]) for row in demands}) == [(0,2),(1,)]

    class CodecTooling:
        """No DXC or native claim: isolate orchestration from the shader codec."""
        def __init__(self, **_): self.compile_count = self.checked_slots = 0
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def metrics(self):
            return {"distinct_compiles": self.compile_count, "matched_slots": self.checked_slots}

    class CodecReplay:
        def __init__(self,tooling): self.tooling,self.keys = tooling,set()
        def verify(self, *, hlsl, slot, actual_dxil, entry_point, target, thread_group, family):
            replay_roles.role_contract(entry_point,target,thread_group,family)
            if actual_dxil != source_blob(hlsl,target):
                raise ValueError("actual source program differs")
            self.keys.add((hlsl,entry_point,target,tuple(thread_group),family))
            self.tooling.compile_count = len(self.keys); self.tooling.checked_slots += 1
            return {"windows_dxil_sha256": sha256(actual_dxil).hexdigest()}

    monkeypatch.setattr(solid_surface_shader_verify,"SolidSurfaceReplay",CodecTooling)
    monkeypatch.setattr(replay_roles,"RasterShaderReplay",CodecReplay)
    cap = replace(model.capability,toolchain_dxc_version="1.8.2407.7",toolchain_identity="dxc:1.8.2407.7")
    cap = replace(cap,profile_fingerprint=cap.computed_profile_fingerprint())
    actual = [replace(row,blob=source_blob(code.hlsl,code.target)) for row,code in zip(model.shaders,lowered[5],strict=True)]
    model = replace(model,capability=cap,shaders=actual)
    result = replay.verify_programs(document,film,model,lowered,(1920,1080))
    assert result["metrics"]["matched_slots"] == 256
    assert result["metrics"]["distinct_compiles"] < 256
    first = next(row for row in result["records"] if row["entry"] == "RetainedV8CameraVS")
    donor = next(row for row in result["records"] if row["entry"] == first["entry"] and
                 row["windows_dxil_sha256"] != first["windows_dxil_sha256"])
    actual[first["slot"]-1] = replace(actual[first["slot"]-1],blob=actual[donor["slot"]-1].blob)
    with pytest.raises(ValueError,match="actual source program differs"):
        replay.verify_programs(document,film,replace(model,shaders=actual),lowered,(1920,1080))
