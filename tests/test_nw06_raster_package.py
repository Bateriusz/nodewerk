"""Primitive wire and ownership tests; none of these claims native drawing."""
from dataclasses import replace
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import nwp_package as nwp


def op(name, *values):
    return nwp.Instruction(name, tuple(nwp.InstructionOperand(k, v) for k, v in values))


def primitive_model():
    family = "graphics.nw06.instanced"
    resources = (
        nwp.ResourceDescriptor(20, "color", "texture2d", "DXGI_FORMAT_R8G8B8A8_UNORM", "rtv_srv", family,
                               width=64, height=48, size_bytes=64*48*4),
        nwp.ResourceDescriptor(21, "depth", "texture2d", "DXGI_FORMAT_D32_FLOAT", "dsv", family,
                               width=64, height=48, size_bytes=64*48*4),
        nwp.ResourceDescriptor(13, "vertices", "buffer", "DXGI_FORMAT_R32G32B32A32_FLOAT", "uav", "compute.nw06.generate", size_bytes=96),
        nwp.ResourceDescriptor(14, "indices", "buffer", "DXGI_FORMAT_R32_UINT", "uav", "compute.nw06.generate", size_bytes=12),
    )
    shaders = (
        nwp.ShaderRecord(1, "VS", "vs_6_0", b"", 1, family),
        nwp.ShaderRecord(2, "PS", "ps_6_0", b"", 1, family),
    )
    roots = (nwp.RootSignatureRecord(1, family, family+".v1", 0, b""),)
    init = (op("init.create_graphics_pipeline_state", ("shader_ref",1), ("shader_ref",2),
               ("root_signature_ref",1), ("resource_ref",20), ("resource_ref",21), ("u32",0x0d)),)
    frame = (op("frame.set_render_targets", ("resource_ref",20), ("resource_ref",21)),
             op("frame.set_viewport_scissor", ("u32",0), ("u32",0), ("u32",64), ("u32",48)),
             op("frame.set_indexed_mesh", ("resource_ref",13), ("resource_ref",14)))
    return init, frame, resources, shaders, roots


def test_reader_strips_raster_parser_only_when_generated_feature_absent(tmp_path):
    import os
    import shutil
    import subprocess
    import pytest
    cxx=shutil.which("c++") or shutil.which("clang++")
    if os.name=="nt" or not cxx:
        pytest.skip("portable feature closure; the real specialized PE has its existing Windows test")
    root=Path(__file__).resolve().parents[1]
    driver=tmp_path/"reader.cpp"
    driver.write_text('''#include "package/nwp_format.h"
#include <fstream>
#include <iterator>
#include <vector>
int main(int argc,char** argv){
    if(argc!=2)return 2;
    std::ifstream input(argv[1],std::ios::binary);
    std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(input)),{});
    nw::package::Package package;std::vector<nw::package::Diagnostic> diagnostics;
    if(!nw::package::DecodePackage(bytes.data(),bytes.size(),package,diagnostics)){
        for(const auto& d:diagnostics)if(d.code=="package_raster_schedule")return 1;
        return 3;
    }
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
    // Frozen decode intentionally omits CAP string lists; reintroduce the one
    // source-advertised feature to exercise semantic admission in both builds.
    package.capability.required_init_instructions.push_back("init.create_graphics_pipeline_state");
#endif
    diagnostics.clear();nw::package::ValidatePackage(package,diagnostics,true);
    for(const auto& d:diagnostics)if(d.code=="package_raster_schedule")return 1;
    return 0;
}
''',encoding="utf-8")
    sources = []
    for name in ("candytron-opening/bunt.nwgraph", "theta/wormhole.nwgraph"):
        source = tmp_path / (Path(name).stem + ".nwp")
        source.write_bytes(nwp.encode_package(raster_source_model(name)))
        sources.append(source)
    from dataclasses import replace
    import struct
    import nw03_compiler as compiler
    from test_nw06_raster_generated_groups import SOURCE, structural_model
    from nwp_raster_grouped import STENCIL_TYPE
    stencil_model = structural_model(compiler.load_graph(SOURCE))
    valid_stencil = tmp_path / "rpt5-stencils.nwp"
    valid_stencil.write_bytes(nwp.encode_package(stencil_model))
    stencil, = (parameter for parameter in stencil_model.parameters if parameter.type == STENCIL_TYPE)
    mutated = bytearray(stencil.value)
    struct.pack_into("<I", mutated, len(mutated) - 8, 113)  # substitute the destination for the prior position owner
    invalid_stencil = tmp_path / "rpt5-foreign-stencil.nwp"
    invalid_model = replace(stencil_model, parameters=[
        replace(p, value=bytes(mutated)) if p == stencil else p for p in stencil_model.parameters])
    with pytest.MonkeyPatch.context() as monkeypatch:
        invalid_stencil.write_bytes(encode_invalid(invalid_model, monkeypatch))
    import nwp_raster_mesh_topology as topology_wire
    topology_only = compiler.load_graph(SOURCE)
    topology_only.nodes["room_surface"].params["iterations"] = ["0"]
    topology_only.nodes["room_box"].params["tessellation"] = ["11","13","13"]
    topology_only.nodes["room_box"].params["uv_layout"] = ["position"]
    topology_model = structural_model(topology_only)
    assert not any(p.type == STENCIL_TYPE for p in topology_model.parameters)
    topology, = (p for p in topology_model.parameters if p.type == topology_wire.TYPE)
    valid_topology = tmp_path / "rpt5-topology-only.nwp"
    valid_topology.write_bytes(nwp.encode_package(topology_model))
    storage, position, vertex, index, mode = topology_wire.owner(topology.value)
    descriptors = {r.resource_id:r for r in topology_model.resources}
    foreign_position = next(r.resource_id for r in descriptors.values() if
                            r.resource_id not in {storage, position, vertex, index} and
                            r.pass_family == topology_wire.INIT and r.name == descriptors[position].name)
    foreign = bytearray(topology.value)
    struct.pack_into("<I", foreign, len(foreign) - 16, foreign_position)
    assert bytes(foreign) != topology.value and topology_wire.owner(foreign) == (
        storage, foreign_position, vertex, index, mode)
    invalid_topology = tmp_path / "rpt5-foreign-topology.nwp"
    with pytest.MonkeyPatch.context() as monkeypatch:
        invalid_topology.write_bytes(encode_invalid(replace(topology_model, parameters=[
            replace(p,value=bytes(foreign)) if p == topology else p for p in topology_model.parameters]), monkeypatch))
    assert invalid_topology.read_bytes() != valid_topology.read_bytes()
    for frozen,enabled in ((0,0),(0,1),(1,0),(1,1)):
        binary=tmp_path/f"reader-{frozen}-{enabled}"
        result=subprocess.run([cxx,"-std=c++20","-O1",f"-DNW05_FROZEN_EMBEDDED_SPECIALIZATION={frozen}",
            f"-DNW06_COMPILE_INDEXED_INSTANCED_INDIRECT={enabled}","-I",str(root/"src"),
            str(driver),str(root/"src/package/nwp_format.cpp"),"-o",str(binary)],
            capture_output=True,text=True,timeout=120)
        assert result.returncode==0,result.stderr
        assert (b"nw06.params." in binary.read_bytes())==bool(enabled)
        assert (b"RasterArgsCS" in binary.read_bytes())==bool(enabled)
        for source in sources:
            result=subprocess.run([str(binary),str(source)],capture_output=True,text=True,timeout=20)
            # The frozen feature-off decoder keeps its 16-byte scalar payload cap.
            expected = 3 if frozen and not enabled and source.stem == "wormhole" else 1 - enabled
            assert result.returncode == expected, (source.name, result.stderr)
        for source in (valid_stencil, invalid_stencil, valid_topology, invalid_topology):
            result = subprocess.run([str(binary), str(source)], capture_output=True, text=True, timeout=20)
            assert (result.returncode == 0) == bool(enabled and source in (valid_stencil,valid_topology)), (
                source.name, frozen, enabled, result.returncode, result.stderr)


def primitive_diagnostics(init, frame, resources, shaders, roots):
    diagnostics = []
    # This unit tests the instruction layer. Empty shader/root blobs are not
    # release payloads and are never encoded or executed.
    nwp._validate_instructions(init, frame, resources, shaders, roots, (), diagnostics)
    return {d["code"] for d in diagnostics}


def test_raster_state_has_exact_closed_encoding():
    admitted = {blend | depth | cull for blend in (0,1) for depth in (0,4,12) for cull in (0,16,32)}
    assert {s for s in range(256) if nwp.valid_raster_pipeline_state(s)} == admitted
    assert not any(nwp.valid_raster_pipeline_state(s) for s in (-1, 0x10000, 0xffffffff, True, 12.0))


def test_raster_primitive_operand_and_attachment_checks():
    model = primitive_model()
    assert primitive_diagnostics(*model) == set()
    init, frame, resources, shaders, roots = model
    for bad in (2, 8, 48, 64, 0xffffffff):
        changed = (replace(init[0], operands=(*init[0].operands[:5], nwp.InstructionOperand("u32", bad))),)
        assert "package_raster_pipeline_state" in primitive_diagnostics(changed, frame, resources, shaders, roots)
    for changed in (replace(resources[0], format="DXGI_FORMAT_R32G32B32A32_FLOAT"),
                    replace(resources[0], width=63), replace(resources[0], mip_levels=2)):
        assert "package_raster_pipeline_state" in primitive_diagnostics(init, frame, (changed,*resources[1:]), shaders, roots)


def test_raster_viewport_requires_current_target_and_checked_extent():
    init, frame, resources, shaders, roots = primitive_model()
    assert "package_viewport_scissor" in primitive_diagnostics(init, frame[1:], resources, shaders, roots)
    for box in ((0,0,0,48),(1,0,64,48),(0,1,64,48),(0xffffffff,0,1,1),(0,0,0xffffffff,1)):
        changed = (frame[0], op("frame.set_viewport_scissor", *(("u32",v) for v in box)), frame[2])
        assert "package_viewport_scissor" in primitive_diagnostics(init, changed, resources, shaders, roots)


def test_raster_mesh_rejects_bad_stride_and_partial_triangle():
    init, frame, resources, shaders, roots = primitive_model()
    for index, value in ((2,replace(resources[2],size_bytes=95)), (3,replace(resources[3],size_bytes=16)),
                         (2,replace(resources[2],format="DXGI_FORMAT_R32_UINT"))):
        changed = list(resources)
        changed[index] = value
        assert "package_indexed_mesh" in primitive_diagnostics(init, frame, changed, shaders, roots)


def raster_source_model(sample="candytron-opening/bunt.nwgraph"):
    """Use real saved source and lowering with structural container fixtures.

    This is deliberately not a rendering test. Actual development-DXC and
    qualified Windows captures are separate evidence and cannot be substituted
    by these small non-release container fixtures.
    """
    import nw03_compiler as compiler
    import nw06_raster as raster
    from test_nw03_package_contract import make_dxil_container
    source = Path(raster.__file__).resolve().parents[1] / "samples" / sample
    document = compiler.load_graph(source)
    leaf = raster.lower_program(document)
    shaders = [nwp.ShaderRecord(role.shader_id, role.generated.entry_point, role.generated.target,
        make_dxil_container(shader_type={"cs_6_0":5,"vs_6_0":1,"ps_6_0":0}[role.generated.target]),
        role.root_signature_id, role.generated.family, *role.generated.thread_group) for role in leaf.shaders]
    import hashlib
    capability=nwp.CapabilityRecord(compiler_fingerprint="sha256:v1:"+hashlib.sha256(
        source.read_bytes()+b"structural-test-fixture").hexdigest())
    result = nwp.NwpPackage(capability=capability,resources=list(leaf.resources), parameters=list(leaf.parameters),
        root_signatures=list(leaf.roots), initialization=list(leaf.initialization),
        frame=[*leaf.frame_body, op("frame.present", ("resource_ref",2))], shaders=shaders, flags=0)
    return with_capability(result)


def theta_linked_model(source=None):
    """Lower the real mixed master, using only structural shader containers."""
    import hashlib
    import nw03_compiler as compiler
    import nw20_composition as composition
    import nw20_whole_film as whole
    from test_nw03_package_contract import make_dxil_container

    if source is None:
        source = Path(__file__).resolve().parents[1] / "samples/theta/theta.nwgraph"
    document = compiler.load_graph(source)
    film = composition.read(document)
    resources, params, init, frame, selected, generated, _ = whole.lower_program(
        document, film, whole.overlay_atlas(film), (1920, 1080))
    root_ids = whole.shader_root_ids(init)
    stage_types = {"cs_6_0": 5, "vs_6_0": 1, "ps_6_0": 0}
    shaders = [nwp.ShaderRecord(i, s.entry_point, s.target, make_dxil_container(shader_type=stage_types[s.target]),
                                root_ids[i], s.family, *s.thread_group) for i, s in enumerate(generated, 1)]
    fingerprint = "sha256:v1:" + hashlib.sha256(source.read_bytes() + b"structural-test-fixture").hexdigest()
    return with_capability(nwp.NwpPackage(capability=nwp.CapabilityRecord(compiler_fingerprint=fingerprint),
        resources=resources, parameters=params, initialization=init, frame=frame, shaders=shaders,
        root_signatures=whole.program_roots(selected), audio_song=film.score, flags=nwp.AUDIO_EXTENSION_FLAG))


def malformed_part_models(model):
    from nwp_raster_multipart import decode, HEADER, ROW, TYPE

    table = next(p for p in model.parameters if p.type == TYPE)
    _, (band_a, band_b, flash) = decode(table.value)
    capacity = max(p.first_index + p.index_count for p in (band_a, band_b, flash))
    for name, row, field, word in (
        ("overlapping-index-range", 1, 4, band_a.first_index),
        ("index-capacity", 1, 4, capacity - 3),
        ("index-overflow", 1, 4, 0xfffffffc),
        ("overlapping-vertex-range", 1, 6, band_a.first_vertex),
        ("instance-capacity", 2, 10, flash.instance_count + 1),
        ("nonzero-first-instance", 0, 9, 1),
        ("foreign-material-resource", 1, 14, band_a.material),
        ("foreign-argument-resource", 1, 1, band_a.arguments),
        ("stale-graphics-root", 1, 13, band_a.root),
        ("nonzero-reserved", 2, 15, 1),
    ):
        changed = bytearray(table.value)
        struct.pack_into("<I", changed, HEADER.size + row * ROW.size + field * 4, word)
        yield name, replace(model, parameters=[replace(p, value=bytes(changed)) if p == table else p
                                               for p in model.parameters])
    upload = next(i for i, instruction in enumerate(model.initialization) if instruction ==
                  op("init.upload_resource", ("resource_ref", table.parameter_id)))
    init = list(model.initialization)
    init.append(init.pop(upload))
    yield "late-table-upload", replace(model, initialization=init)
    init.pop()
    yield "missing-table-upload", replace(model, initialization=init)
    roots = [replace(root, convention=root.family + ".v1") if root.root_signature_id == band_b.root else root
             for root in model.root_signatures]
    yield "mixed-root-conventions", replace(model, root_signatures=roots)


def with_capability(model):
    derived = nwp.derive_capability_requirements(model.resources, model.initialization, model.frame,
                                                 model.shaders, model.root_signatures)
    capability = replace(model.capability, **derived,
        emitted_shader_targets=tuple(sorted({s.target for s in model.shaders})),
        required_init_instructions=tuple(sorted({i.opcode for i in model.initialization})),
        required_frame_instructions=tuple(sorted({i.opcode for i in model.frame})))
    capability = replace(capability, profile_fingerprint=capability.computed_profile_fingerprint())
    return replace(model, capability=capability)


def malformed_raster_models(model):
    """Mutations preserve correct unrelated IDs, blobs and operand shapes."""
    import nwp_raster as raster
    frame = list(model.frame)
    index = next(i for i, row in enumerate(frame) if row.opcode == "frame.set_graphics_root_constants")
    frame[index] = replace(frame[index], opcode="frame.set_root_constants")
    yield "wrong-stage-time", replace(model, frame=frame)
    frame = list(model.frame)
    del frame[index]
    yield "stale-graphics-time", replace(model, frame=frame)
    root = next(r for r in model.root_signatures if r.family == raster.SURFACE)
    changed = replace(root, dword_cost=root.dword_cost+1,
        blob=nwp.make_root_signature_blob(root.family,root.bindings,{"time":2},flags=1))
    yield "two-word-time", replace(model, root_signatures=[changed if r == root else r for r in model.root_signatures])
    init = list(model.initialization)
    index = next(i for i, row in enumerate(init) if row.opcode == "init.set_root_signature")
    init.insert(index+1, op("init.set_root_constants", ("u32",0), ("resource_ref",1), ("u32",1)))
    yield "stale-init-constants", replace(model, initialization=init)
    init = list(model.initialization)
    del init[index+1]
    yield "missing-init-table", replace(model, initialization=init)
    init = list(model.initialization)
    del init[index:index+3]
    yield "missing-seed-init", replace(model, initialization=init)
    extra = replace(next(r for r in model.resources if r.name == "position0"), resource_id=1000)
    yield "orphan-storage", replace(model, resources=[*model.resources,extra], initialization=[
        op("init.create_resource",("resource_ref",1000)),*model.initialization])
    yield "prefixed-clock-bank", replace(model, parameters=[*model.parameters,
        nwp.ParameterRecord(1000,"nw06.params.1.time","uint","frame",1,bytes(4))])
    yield "shader-record-root", replace(model, shaders=[
        replace(s,root_signature_id=root.root_signature_id) if s.entry_point=="RasterSeedCS" else s for s in model.shaders])
    positions = next(r for r in model.resources if r.name == "position1")
    yield "subdivision-size", replace(model, resources=[
        replace(r,size_bytes=r.size_bytes+12) if r == positions else r for r in model.resources])


def encode_invalid(model, monkeypatch):
    # Re-encode malformed input so public decoders see valid checksums/sections.
    # The bypass exists only inside this negative test's encoder scope.
    with monkeypatch.context() as unsafe:
        unsafe.setattr(nwp,"validate_package_model",lambda *_a,**_k: [])
        return nwp.encode_package(with_capability(model))


def test_actual_raster_source_has_closed_ownership_and_public_roundtrip():
    import nwp_raster as raster
    model = raster_source_model()
    proof = raster.parse_ownership(model)
    assert len(proof.banks) == 1
    assert len(proof.resource_ids) == 11 and len(proof.root_ids) == 9 and len(proof.shader_ids) == 28
    assert proof.body_spans == ((0,19),)
    assert not nwp.validate_package_model(model)
    encoded = nwp.encode_package(model)
    assert nwp.encode_package(nwp.decode_package(encoded)) == encoded


def test_multipart_ranges_linked_relocation_and_plan(monkeypatch):
    import nw05_schedule as schedule
    import nwp_raster as raster
    import nwp_retained as retained
    from nwp_raster_multipart import TYPE, decode

    direct = raster_source_model("theta/wormhole.nwgraph")
    linked = theta_linked_model()
    banks = []
    for model, mixed in ((direct, False), (linked, True)):
        table = next(p for p in model.parameters if p.type == TYPE)
        rid, rows = decode(table.value)
        assert retained.present(model) is mixed
        retained_proof = retained.parse_ownership(model) if mixed else None
        proof = raster.parse_ownership(model, retained_proof)
        if retained_proof is not None:
            assert retained_proof.banks and retained_proof.init_indices.isdisjoint(proof.init_indices)
            assert retained_proof.shader_ids.isdisjoint(proof.shader_ids)
        assert len(proof.banks) == 1 and proof.banks[0].parts == rows
        assert rid == table.parameter_id and table.name == f"nw.buffer.init.{rid}"
        assert proof.part_table_ids == frozenset({rid}) and len(table.value) == 208
        assert [(p.first_index, p.index_count, p.first_vertex, p.vertex_count, p.instance_count) for p in rows] == [
            (0, 6132, 0, 2056, 26), (6132, 6132, 2056, 2056, 26), (12264, 6, 4112, 4, 1)]
        assert rows[0].instance == rows[1].instance != rows[2].instance
        banks.append((rid, rows))

        encoded = nwp.encode_package(model)
        assert nwp.encode_package(nwp.decode_package(encoded)) == encoded
        logical = schedule.build_logical_schedule(model, frames_in_flight=2)
        resources = {resource.resource_id: resource for resource in logical.resources}
        table_resource = resources[rid]
        assert table_resource.lifetime.persistent and not table_resource.alias_eligible
        assert [a.state for a in table_resource.access if a.opcode == "init.dispatch"] == ["NON_PIXEL_SHADER_RESOURCE"] * 3
        assert not any(a.phase == "frame" for a in table_resource.access)
        for row in rows:
            uses = [a for a in resources[row.arguments].access if a.phase == "frame"]
            assert len(uses) == 1 and (uses[0].opcode, uses[0].state) == ("frame.execute_indirect", "INDIRECT_ARGUMENT")
        for name, changed in malformed_part_models(model):
            valid, diagnostics = nwp.validate_package_bytes(encode_invalid(changed, monkeypatch))
            assert not valid and any(d["code"] == "package_raster_schedule" for d in diagnostics), (name, diagnostics)

    (direct_table, direct_rows), (linked_table, linked_rows) = banks
    assert direct_table != linked_table
    for before, after in zip(direct_rows, linked_rows):
        for field in ("arguments", "vertex", "index", "instance", "vs", "ps", "root", "material"):
            assert getattr(before, field) != getattr(after, field), field
    cues = [tuple(o.value for o in instruction.operands) for instruction in linked.frame
            if instruction.opcode == "frame.select_cue"]
    assert cues[:3] == [(0, 333914, 0), (333914, 960000, 0), (960000, 1001740, 960000)]


def test_public_raster_decoders_reject_closed_schedule_mutations(monkeypatch):
    import pytest
    import nwp_raster as raster
    model = raster_source_model()
    for name, changed in malformed_raster_models(model):
        with pytest.raises(raster.RasterError):
            raster.parse_ownership(changed)
        codes = {d["code"] for d in nwp.validate_package_model(with_capability(changed))}
        assert "package_raster_schedule" in codes, name
        valid, diagnostics = nwp.validate_package_bytes(encode_invalid(changed,monkeypatch))
        assert not valid and any(d["code"] == "package_raster_schedule" for d in diagnostics), (name,diagnostics)
    # A capability advert alone must never create contextual admission.
    changed = replace(model, resources=model.resources[:2], root_signatures=[], shaders=[], initialization=[], frame=[])
    with pytest.raises(raster.RasterError,match="CAP-only"):
        raster.parse_ownership(changed)
    assert any(d["code"] == "package_raster_schedule" for d in nwp.validate_package_model(changed))


def two_raster_banks(model):
    """Ownership/planner fixture only; the ordinary film tests supply CFA1/audio.

    Every bank is real source-lowered data. Eight empty suffix slots deliberately
    isolate the raster proof from the independently tested old film predicate.
    """
    def relocate(instruction):
        return replace(instruction, operands=tuple(replace(a,value=a.value+100)
            if a.type in ("shader_ref","root_signature_ref") or (a.type=="resource_ref" and a.value not in (1,2))
            else a for a in instruction.operands))
    first_init = model.initialization
    second_init = [relocate(row) for row in first_init if not (row.opcode=="init.create_resource" and row.operands[0].value in (1,2))]
    first = model.frame[:-1]
    second = [relocate(row) for row in first]
    suffix = [op("frame.global_clock")]*8
    return with_capability(replace(model,
        resources=[*model.resources,*(replace(r,resource_id=r.resource_id+100) for r in model.resources if r.resource_id not in (1,2))],
        root_signatures=[*model.root_signatures,*(replace(r,root_signature_id=r.root_signature_id+100) for r in model.root_signatures)],
        shaders=[*model.shaders,*(replace(s,shader_id=s.shader_id+100,root_signature_id=s.root_signature_id+100) for s in model.shaders)],
        initialization=[*first_init,*second_init],
        frame=[op("frame.select_cue",("u32",0),("u32",10),("u32",0)),*first,*suffix,
               op("frame.select_cue",("u32",10),("u32",20),("u32",40000)),*second,*suffix]))


def test_two_raster_banks_prove_local_ia_and_attachment_lifetimes():
    import pytest
    import nwp_raster as raster
    import nw05_schedule as schedule
    model = two_raster_banks(raster_source_model())
    proof = raster.parse_ownership(model)
    assert len(proof.banks)==2 and len(proof.resource_ids)==22
    logical = schedule.build_logical_schedule(model,frames_in_flight=2)
    resources = {r.resource_id:r for r in logical.resources}
    for bank, span in zip(proof.banks,proof.body_spans):
        for rid in (bank.vertex,bank.index,bank.arguments,*bank.images,bank.instance):
            assert resources[rid].lifetime.persistent and not resources[rid].alias_eligible
        draws = [i for i in range(*span) if model.frame[i].opcode=="frame.execute_indirect"]
        for rid in (bank.vertex,bank.index,bank.color,bank.depth):
            actual = [a.index for a in resources[rid].access if a.phase=="frame" and a.opcode=="frame.execute_indirect"]
            assert actual == draws
        assert resources[bank.depth].lifetime.last_instruction == draws[-1]
    # Equal names and allocation sizes do not make B's IA/image/attachments A's.
    for opcode, operand, foreign in (("frame.set_indexed_mesh",0,113),
                                      ("frame.set_graphics_descriptor_table",2,117),
                                      ("frame.set_render_targets",0,120)):
        frame=list(model.frame)
        at=next(i for i,row in enumerate(frame) if row.opcode==opcode)
        args=list(frame[at].operands);args[operand]=replace(args[operand],value=foreign)
        frame[at]=replace(frame[at],operands=tuple(args))
        with pytest.raises(raster.RasterError): raster.parse_ownership(replace(model,frame=frame))
    # Early RES permits only the new exact duplicate shapes under the advert.
    diagnostics=[]
    nwp._validate_resources(model.resources,diagnostics,defer_raster_bindings=True)
    assert not diagnostics
    diagnostics=[]
    nwp._validate_resources(model.resources,diagnostics)
    assert any(d["code"]=="package_resource_binding_collision" for d in diagnostics)


def test_cpp_raster_reader_and_two_bank_planner_reject_reencoded_mutations(tmp_path,monkeypatch):
    import os
    import shutil
    import subprocess
    import pytest
    import nwp_raster as raster
    cxx=shutil.which("c++") or shutil.which("clang++")
    if os.name=="nt" or not cxx:
        pytest.skip("portable reader parity; Windows native raster uses its own qualified target")
    root=Path(__file__).resolve().parents[1]
    binary=tmp_path/"raster-reader"
    build=subprocess.run([cxx,"-std=c++20","-O1","-I",str(root/"src"),
        str(root/"tests/nw06_raster_package_contract.cpp"),str(root/"src/package/nwp_format.cpp"),
        str(root/"src/player/resource_plan.cpp"),"-o",str(binary)],capture_output=True,text=True,timeout=120)
    assert build.returncode==0,build.stderr
    model=raster_source_model()
    source=tmp_path/"raster.nwp";output=tmp_path/"roundtrip.nwp"
    source.write_bytes(nwp.encode_package(model))
    run=subprocess.run([str(binary),str(source),str(output),"roundtrip"],capture_output=True,text=True,timeout=20)
    assert run.returncode==0,run.stderr
    assert output.read_bytes()==source.read_bytes()
    for name,changed in malformed_raster_models(model):
        source.write_bytes(encode_invalid(changed,monkeypatch))
        run=subprocess.run([str(binary),str(source),str(output),"roundtrip"],capture_output=True,text=True,timeout=20)
        assert run.returncode==3 and "package_raster_schedule" in run.stderr,(name,run.stderr)
    banks=two_raster_banks(model)
    proof=raster.parse_ownership(banks)
    source.write_bytes(encode_invalid(banks,monkeypatch))
    run=subprocess.run([str(binary),str(source),str(output),"ownership-only"],capture_output=True,text=True,timeout=20)
    assert run.returncode==0,run.stderr
    plan={row[0]:row[1:] for row in (list(map(int,line.split())) for line in run.stdout.splitlines())}
    for bank,span in zip(proof.banks,proof.body_spans):
        last=max(i for i in range(*span) if banks.frame[i].opcode=="frame.execute_indirect")
        for rid in (bank.vertex,bank.index,bank.arguments):
            assert plan[rid][1:]==[last,0],(rid,plan[rid])
        assert plan[bank.depth][1]==last
    frame=list(banks.frame)
    at=next(i for i,row in enumerate(frame) if row.opcode=="frame.set_indexed_mesh")
    frame[at]=op("frame.set_indexed_mesh",("resource_ref",113),("resource_ref",14))
    source.write_bytes(encode_invalid(replace(banks,frame=frame),monkeypatch))
    run=subprocess.run([str(binary),str(source),str(output),"ownership-only"],capture_output=True,text=True,timeout=20)
    assert run.returncode==3 and "package_raster_schedule" in run.stderr

    def reject_linked(name,changed,*,preserve_capability=False):
        if preserve_capability:
            # Deliberately inconsistent CAP still has its correct fingerprint,
            # section directory and final checksum; reader admission must fail.
            cap=replace(changed.capability,profile_fingerprint=changed.capability.computed_profile_fingerprint())
            with monkeypatch.context() as unsafe:
                unsafe.setattr(nwp,"validate_package_model",lambda *_a,**_k: [])
                encoded=nwp.encode_package(replace(changed,capability=cap))
        else:
            encoded=encode_invalid(changed,monkeypatch)
        valid,diagnostics=nwp.validate_package_bytes(encoded)
        assert not valid and diagnostics,(name,diagnostics)
        source.write_bytes(encoded)
        run=subprocess.run([str(binary),str(source),str(output),"roundtrip"],capture_output=True,text=True,timeout=20)
        assert run.returncode==3 and "package_" in run.stderr,(name,run.stderr)

    for multipart in (raster_source_model("theta/wormhole.nwgraph"), theta_linked_model(),
                      raster_source_model(str(root / "fixtures/graphs/channels15/neutral-colors.nwgraph"))):
        source.write_bytes(nwp.encode_package(multipart))
        run=subprocess.run([str(binary),str(source),str(output),"roundtrip"],capture_output=True,text=True,timeout=20)
        assert run.returncode==0,run.stderr
        assert output.read_bytes()==source.read_bytes()
        for name,changed in malformed_part_models(multipart):
            source.write_bytes(encode_invalid(changed,monkeypatch))
            run=subprocess.run([str(binary),str(source),str(output),"roundtrip"],capture_output=True,text=True,timeout=20)
            assert run.returncode==3 and "package_raster_schedule" in run.stderr,(name,run.stderr)

    def change_operand(frame,index,operand,value):
        args=list(frame[index].operands)
        args[operand]=replace(args[operand],value=value)
        frame[index]=replace(frame[index],operands=tuple(args))

    # One compiled binary checks the full source-lowered CFA1/audio contracts
    # at each supported extent, including every repeated mixed-film bank.
    from test_nw20_whole_film import _bunt_structural_package
    profiles=((1920,1080),(2560,1440),(3840,2160))
    packages={(mixed,extent):_bunt_structural_package(mixed,render_extent=extent)
              for mixed in (False,True) for extent in profiles}
    for mixed in (False,True):
        for profile_index,(width,height) in enumerate(profiles):
            extent=(width,height)
            label=f"{'mixed' if mixed else 'all-raster'}-{width}x{height}"
            linked=packages[mixed,extent]
            proof=raster.parse_ownership(linked)
            assert all((bank.width,bank.height)==extent for bank in proof.banks)
            assert (7 in {r.resource_id for r in linked.resources})==mixed
            source.write_bytes(nwp.encode_package(linked))
            assert nwp.encode_package(nwp.decode_package(source.read_bytes()))==source.read_bytes()
            run=subprocess.run([str(binary),str(source),str(output),"roundtrip"],capture_output=True,text=True,timeout=20)
            assert run.returncode==0,(label,run.stderr)
            assert output.read_bytes()==source.read_bytes()
            plan={row[0]:row[1:] for row in (list(map(int,line.split())) for line in run.stdout.splitlines())}
            for bank in proof.banks:
                spans=[(start,stop) for start,stop in proof.body_spans
                       if linked.frame[start+1].operands[0].value==bank.color]
                last=max(i for start,stop in spans for i in range(start,stop)
                         if linked.frame[i].opcode=="frame.execute_indirect")
                for rid in (bank.vertex,bank.index,bank.arguments):
                    assert plan[rid][1:]==[last,0],(label,rid,plan[rid])
                assert plan[bank.depth][1]==last,(label,bank.depth,plan[bank.depth])

            first=proof.banks[0]
            start,stop=proof.body_spans[0]
            changes=[]
            changes.append(("mismatched-depth-extent",replace(linked,resources=[
                replace(r,width=width+1,size_bytes=4*(width+1)*height) if r.resource_id==first.depth else r
                for r in linked.resources])))

            # Swapping every bank's dimensions preserves pixel area and output
            # size. Repeated bodies, viewports and output dispatches agree too;
            # this still cannot authorize a transposed, unsupported cue extent.
            surfaces={rid for bank in proof.banks for rid in (bank.color,bank.depth)}
            frame=list(linked.frame)
            for begin,end in proof.body_spans:
                change_operand(frame,begin+2,0,0)
                change_operand(frame,begin+2,1,0)
                change_operand(frame,begin+2,2,height)
                change_operand(frame,begin+2,3,width)
                change_operand(frame,end-1,0,(height+7)//8)
                change_operand(frame,end-1,1,(width+7)//8)
            changes.append(("same-area-transposed-banks",replace(linked,frame=frame,resources=[
                replace(r,width=height,height=width) if r.resource_id in surfaces else r for r in linked.resources])))
            changes.append(("oversized-bank",replace(linked,resources=[
                replace(r,width=8193,size_bytes=4*8193*height) if r.resource_id in (first.color,first.depth) else r
                for r in linked.resources])))

            foreign=packages[mixed,profiles[(profile_index+1)%len(profiles)]]
            atlas=next(p for p in foreign.parameters if p.type=="film_overlay_v1")
            # The substituted CFA1 atlas is itself valid for another supported
            # profile; current banks/output must match the master's exact extent.
            changes.append(("foreign-atlas-extent",replace(linked,
                parameters=[replace(p,value=atlas.value) if p.type=="film_overlay_v1" else p for p in linked.parameters],
                resources=[replace(r,size_bytes=len(atlas.value)) if r.resource_id==8 else r for r in linked.resources])))
            frame=list(linked.frame)
            change_operand(frame,start+2,0,width)
            changes.append(("out-of-bounds-viewport",replace(linked,frame=frame)))
            frame=list(linked.frame)
            change_operand(frame,stop-1,0,frame[stop-1].operands[0].value+1)
            changes.append(("raster-output-dispatch",replace(linked,frame=frame)))
            frame=list(linked.frame)
            composite=next(i for i,row in enumerate(frame) if row.opcode=="frame.global_clock")+6
            assert frame[composite].opcode=="frame.dispatch"
            change_operand(frame,composite,0,frame[composite].operands[0].value+1)
            changes.append(("compositor-dispatch",replace(linked,frame=frame)))
            for rid,alias in ((1,"foreign_clock"),(2,"foreign_output")):
                changes.append((alias,replace(linked,resources=[replace(r,name=alias) if r.resource_id==rid else r
                                                              for r in linked.resources])))
            # CAP is derived again from the forged allocation. A higher claim
            # does not grant an output larger than the exact CFA1 surface.
            changes.append(("forged-output-capacity-grant",replace(linked,resources=[
                replace(r,size_bytes=r.size_bytes+16) if r.resource_id==2 else r for r in linked.resources])))
            for name,changed in changes:
                reject_linked(label+"-"+name,changed)

            if mixed:
                second=proof.banks[1]
                for opcode,operand,value in (("frame.set_indexed_mesh",0,second.vertex),
                                              ("frame.set_graphics_descriptor_table",2,second.images[0]),
                                              ("frame.set_render_targets",0,second.color)):
                    frame=list(linked.frame)
                    at=next(i for i in range(start,stop) if frame[i].opcode==opcode)
                    change_operand(frame,at,operand,value)
                    reject_linked(label+"-foreign-bank-"+opcode,replace(linked,frame=frame))
                cap=replace(linked.capability,required_init_instructions=tuple(
                    name for name in linked.capability.required_init_instructions if name!=raster.NEW_PIPELINE))
                reject_linked(label+"-missing-raster-capability",replace(linked,capability=cap),preserve_capability=True)
                cap=replace(linked.capability,limit_max_buffer_bytes=linked.capability.limit_max_buffer_bytes-1)
                reject_linked(label+"-understated-capacity",replace(linked,capability=cap),preserve_capability=True)
                cap=replace(linked.capability,limit_max_buffer_bytes=nwp.NATIVE_UHD_SURFACE_BYTES,
                    required_frame_instructions=tuple(name for name in linked.capability.required_frame_instructions
                                                     if name not in ("frame.select_cue","frame.global_clock")))
                reject_linked(label+"-native-uhd-capability-over-cue",replace(linked,capability=cap),preserve_capability=True)

    # Keeping the old compositor root does not authorize an arbitrary missing
    # resource binding at any extent. Only untouched, unused prepared/u1/root3
    # is dormant after the full all-raster whole-cue proof has succeeded.
    for extent in profiles:
        opening=packages[False,extent]
        original=opening.root_signatures[0]
        changes=[]
        for field,value in (("name","other_prepared"),("root_parameter",2),("slot",2)):
            bindings=tuple(replace(b,**{field:value}) if b.name=="film_prepared" else b for b in original.bindings)
            changed=replace(original,bindings=bindings,
                            blob=nwp.make_root_signature_blob(original.family,bindings,{"params":4}))
            changes.append((field,replace(opening,root_signatures=[changed,*opening.root_signatures[1:]])))
        prepared=next(r for r in packages[True,extent].resources if r.resource_id==7)
        changes.append(("unused-resource7",replace(opening,resources=[*opening.resources,prepared],
            initialization=[op("init.create_resource",("resource_ref",7)),*opening.initialization])))
        frame=list(opening.frame)
        frame.insert(len(frame)-3,op("frame.set_descriptor_table",("u32",3),("string","cbv_srv_uav"),("resource_ref",2)))
        changes.append(("active-root3",replace(opening,frame=frame)))
        for name,changed in changes:
            reject_linked(f"dormant-{extent}-{name}",changed)

def test_changed_valid_multipart_table_cannot_inherit_source_replay():
    import sys
    import struct
    import pytest
    root=Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(root/"tools/ci"))
    import nw03_compiler as compiler
    import nw20_composition
    import release_sample_delivery
    model=theta_linked_model()
    document=compiler.load_graph(root/"samples/theta/theta.nwgraph")
    film=nw20_composition.read(document)
    release_sample_delivery.check_raster_program(document,film,model)
    parameters=list(model.parameters)
    index=next(i for i,p in enumerate(parameters) if p.type=="raster_parts_v2")
    payload=bytearray(parameters[index].value)
    # A shorter valid instance range keeps every resource, shader and binding.
    struct.pack_into("<I",payload,16+10*4,25)
    parameters[index]=replace(parameters[index],value=bytes(payload))
    changed=nwp.decode_package(nwp.encode_package(replace(model,parameters=parameters)),allow_dev=True)
    with pytest.raises(ValueError,match="disagrees with source"):
        release_sample_delivery.check_raster_program(document,film,changed)


def test_archived_theta_tripod_inverse_cannot_inherit_source_replay(tmp_path):
    import shutil
    import pytest
    import nw03_compiler as compiler
    import nw20_composition
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "tools/ci"))
    import release_sample_delivery as delivery

    # The current Tripod is a retained source16 scene. Replay this historical
    # NFS affine failure using its exact frozen graph and unchanged master peers.
    source = tmp_path / "theta"
    source.mkdir()
    for path in (root / "samples/theta").iterdir():
        if path.is_file() and path.suffix in (".nwgraph", ".json"):
            shutil.copyfile(path, source / path.name)
    shutil.copyfile(root / "fixtures/nw29/theta-tripod-array-legacy.nwgraph", source / "tripod_array.nwgraph")
    doc = compiler.load_graph(source / "theta.nwgraph")
    film = nw20_composition.read(doc)
    package = theta_linked_model(source / "theta.nwgraph")
    delivery.check_raster_program(doc, film, package)

    params = list(package.parameters)
    index = next(i for i, p in enumerate(params) if p.parameter_id == 23)
    payload = bytearray(params[index].value)
    # Archived Windows 519114bf master. These are the six affine [0,2]
    # residues recorded in parameter 23 beneath the rotating tetrahedra.
    for slot, offset in enumerate((344, 484, 1324, 1464, 2304, 2444)):
        assert payload[offset:offset+4] == bytes(4)
        payload[offset:offset+4] = bytes.fromhex("bc08f223" if slot % 2 else "bc08f2a3")
    params[index] = replace(params[index], value=bytes(payload))
    stale = nwp.decode_package(nwp.encode_package(replace(package, parameters=params)), allow_dev=True)
    with pytest.raises(ValueError, match="disagrees with source"):
        delivery.check_raster_program(doc, film, stale)
