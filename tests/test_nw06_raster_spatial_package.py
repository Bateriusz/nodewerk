"""Portable spatial package closure; these controls do not render GPU pixels.

Ordinary source lowering supplies all records. Small structural DXIL containers
isolate public Python/native readers and the native resource planner; real DXC
source replay and qualified native captures have separate acceptance owners.
"""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

import pytest

from test_nw02_graph_semantics import _find_cxx
from test_nw03_package_contract import make_dxil_container
from test_nw06_raster_package import encode_invalid, op, with_capability

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_raster as lowerer
import nwp_package as nwp
import nwp_raster as raster

FIXTURES = ROOT / "fixtures/nw06/raster-spatial"
STAGES = {"cs_6_0": 5, "vs_6_0": 1, "ps_6_0": 0}


@pytest.fixture(scope="module")
def native_reader(tmp_path_factory):
    cxx = _find_cxx()
    if cxx is None:
        pytest.skip("spatial package closure requires a C++20 compiler")
    directory = tmp_path_factory.mktemp("spatial-package-reader")
    binary = directory / "reader"
    sources = [ROOT / "tests/nw06_raster_package_contract.cpp",
               ROOT / "src/package/nwp_format.cpp", ROOT / "src/player/resource_plan.cpp"]
    if Path(cxx).name.lower() in {"cl", "cl.exe", "clang-cl", "clang-cl.exe"}:
        binary = binary.with_suffix(".exe")
        command = [cxx, "/nologo", "/std:c++20", "/EHs-c-", "/GR-", "/D_HAS_EXCEPTIONS=0",
                   "/O1", "/I", str(ROOT / "src"), *map(str, sources), f"/Fe:{binary}"]
    else:
        command = [cxx, "-std=c++20", "-O1", "-fno-exceptions", "-fno-rtti",
                   "-I", str(ROOT / "src"), *map(str, sources), "-o", str(binary)]
    build = subprocess.run(command, cwd=directory, capture_output=True, text=True,
                           timeout=180, check=False)
    assert build.returncode == 0, build.stdout + build.stderr
    return binary


def source_model(name="neutral-filter-a", *, pool=None):
    source = FIXTURES / f"{name}.nwgraph"
    document = compiler.load_graph(source)
    if pool is not None:
        recipe = json.loads(document.nodes["render"].params["rgb_filter"][0])
        recipe.update(pool_extent=pool, passes=[recipe["passes"][0]])
        document.nodes["render"].params["rgb_filter"] = [json.dumps(recipe)]
    leaf = lowerer.lower_program(document)
    shaders = [nwp.ShaderRecord(role.shader_id, role.generated.entry_point, role.generated.target,
        make_dxil_container(shader_type=STAGES[role.generated.target]), role.root_signature_id,
        role.generated.family, *role.generated.thread_group) for role in leaf.shaders]
    fingerprint = "sha256:v1:" + sha256(compiler.emit_semantic_graph_text(document).encode()
                                       + b"structural-test-fixture").hexdigest()
    return with_capability(nwp.NwpPackage(
        capability=nwp.CapabilityRecord(compiler_fingerprint=fingerprint),
        resources=list(leaf.resources), parameters=list(leaf.parameters),
        root_signatures=list(leaf.roots), initialization=list(leaf.initialization),
        frame=[*leaf.frame_body, op("frame.present", ("resource_ref", 2))], shaders=shaders, flags=0))


def linked_model(directory, extent, *, children=None, local_starts=(0, 0, 0), lower=None):
    """Author a complete temporary A/B/A film, including its score and CFA1 tail."""
    import nw13_audio
    import nw20_composition as composition
    import nw20_whole_film as whole

    if children is None:
        children = tuple(compiler.load_graph(FIXTURES / f"neutral-filter-{letter}.nwgraph") for letter in ("a", "b"))
    labels = ("a", "b", "c") if len(children) == 3 else ("a", "b")
    final = "c" if len(labels) == 3 else "a"
    for letter, child in zip(labels, children, strict=True):
        child.settings.update(nw06_output_width="1920", nw06_output_height="1080")
        (directory / f"{letter}.nwgraph").write_text(compiler.emit_semantic_graph_text(child), encoding="utf-8")
    song = json.loads((ROOT / "fixtures/nw06/raster-lighting/room-clock.song.json").read_bytes())
    song["duration_ticks"] = 14400
    score = nw13_audio.compile_to_nwas(song, max_encoded_bytes=nwp.MAX_SECTION_BYTES)
    (directory / "clock.song.json").write_text(json.dumps(song), encoding="utf-8")
    source = directory / "master.nwgraph"
    source.write_text(f'''nwgraph 1
profile {nwp.COMMON_PROFILE_ID} {nwp.COMMON_REQUIREMENTS_DIGEST}
node clock nw.film.clock@1.0.0 frequency=initialization residency=logical
node clips nw.film.clip_begin@1.0.0 frequency=initialization residency=logical
node first nw.film.clip@1.0.0 frequency=initialization residency=logical
  param production "a.nwgraph"
  param label "First spatial bank"
  param local_start {local_starts[0]}
  param duration 4800
  input previous clips.out
node second nw.film.clip@1.0.0 frequency=initialization residency=logical
  param production "b.nwgraph"
  param label "Second spatial bank"
  param local_start {local_starts[1]}
  param duration 4800
  input previous first.out
node again nw.film.clip@1.0.0 frequency=initialization residency=logical
  param production "{final}.nwgraph"
  param label "Original spatial bank again"
  param local_start {local_starts[2]}
  param duration 4800
  input previous second.out
node titles nw.film.title_begin@1.0.0 frequency=initialization residency=logical
node score nw.film.score@1.0.0 frequency=initialization residency=logical
  param source "clock.song.json"
  param sha256 "{sha256(score).hexdigest()}"
node sequence nw.film.compose@1.0.0 frequency=initialization residency=logical
  input clips again.out
  input titles titles.out
  input clock clock.out
  input score score.out
''', encoding="utf-8")
    document = compiler.load_graph(source)
    film = composition.read(document)
    resources, parameters, init, frame, selected, generated, _ = (lower or whole.lower_program)(
        document, film, whole.overlay_atlas(film, extent), extent)
    roots = whole.shader_root_ids(init)
    shaders = [nwp.ShaderRecord(i, shader.entry_point, shader.target,
        make_dxil_container(shader_type=STAGES[shader.target]), roots[i], shader.family,
        *shader.thread_group) for i, shader in enumerate(generated, 1)]
    fingerprint = "sha256:v1:" + sha256(source.read_bytes() + b"structural-test-fixture").hexdigest()
    return with_capability(nwp.NwpPackage(
        capability=nwp.CapabilityRecord(compiler_fingerprint=fingerprint), resources=resources,
        parameters=parameters, initialization=init, frame=frame, shaders=shaders,
        root_signatures=whole.program_roots(selected), audio_song=film.score, flags=nwp.AUDIO_EXTENSION_FLAG))


def roundtrip(binary, directory, model):
    assert not nwp.validate_package_model(model)
    encoded = nwp.encode_package(model)
    assert nwp.encode_package(nwp.decode_package(encoded)) == encoded
    source, output = directory / "input.nwp", directory / "output.nwp"
    source.write_bytes(encoded)
    run = subprocess.run([str(binary), str(source), str(output), "roundtrip"],
                         capture_output=True, text=True, timeout=20, check=False)
    assert run.returncode == 0, run.stdout + run.stderr
    assert output.read_bytes() == encoded
    return {row[0]: row[1:] for row in (list(map(int, line.split())) for line in run.stdout.splitlines())}


def reject(binary, directory, model, monkeypatch, name, *, codes=("package_raster_schedule",)):
    with pytest.raises(raster.RasterError):
        raster.parse_ownership(model)
    encoded = encode_invalid(model, monkeypatch)
    valid, diagnostics = nwp.validate_package_bytes(encoded)
    assert not valid and any(d["code"] in codes for d in diagnostics), (name, diagnostics)
    source, output = directory / "invalid.nwp", directory / "invalid-output.nwp"
    source.write_bytes(encoded)
    run = subprocess.run([str(binary), str(source), str(output), "roundtrip"],
                         capture_output=True, text=True, timeout=20, check=False)
    assert run.returncode == 3 and any(code in run.stderr for code in codes), (name, run.stdout, run.stderr)


def operand(instruction, index, value):
    values = list(instruction.operands)
    values[index] = replace(values[index], value=value)
    return replace(instruction, operands=tuple(values))


def spatial_start(model):
    root = next(r.root_signature_id for r in model.root_signatures if r.family == raster.SPATIAL)
    return next(i for i, row in enumerate(model.frame)
                if row == op("frame.set_root_signature", ("root_signature_ref", root)))


@pytest.mark.parametrize("name,stages", [
    ("neutral-filter-a", 3), ("neutral-filter-b", 3), ("source-filter", 6),
])
def test_native_spatial_sources_roundtrip_and_plan(native_reader, tmp_path, name, stages):
    model = source_model(name)
    proof = raster.parse_ownership(model)
    assert len(proof.banks) == 1 and proof.body_spans == ((0, len(model.frame) - 1),)
    shaders = [s for s in model.shaders if s.family == raster.SPATIAL]
    scratch = [r for r in model.resources if r.pass_family == raster.SPATIAL]
    assert len(shaders) == stages and len(scratch) == 2
    assert shaders[0].entry_point == "RasterSpatialSeedCS"
    assert all(s.entry_point == "RasterSpatialTapCS" for s in shaders[1:])
    plan = roundtrip(native_reader, tmp_path, model)
    assert all(r.resource_id in proof.resource_ids and r.resource_id in plan for r in scratch)
    first = spatial_start(model)
    last_tap = first + 5 * stages - 1
    output = len(model.frame) - 2
    for resource in scratch:
        expected_last = output if resource.binding_slot == (stages - 1) % 2 else last_tap
        # Binding the table is the planner's first access; the final read/write
        # dispatch is the last access. Both scratch resources stay live then.
        assert plan[resource.resource_id][:2] == [first + 2 + 5 * resource.binding_slot, expected_last]


@pytest.mark.parametrize("pool", [(1, 1), (4096, 4096), (8192, 2048), (2048, 8192)])
def test_native_spatial_pool_dimension_and_existing_allocation_edges(native_reader, tmp_path, pool):
    model = source_model(pool=pool)
    assert [(r.width, r.height, r.size_bytes) for r in model.resources if r.pass_family == raster.SPATIAL] == [
        (*pool, 4 * pool[0] * pool[1]), (*pool, 4 * pool[0] * pool[1])]
    roundtrip(native_reader, tmp_path, model)


def schedule_mutations(model):
    start = spatial_start(model)
    frame = list(model.frame)
    source = frame[start + 1].operands[2].value
    a = frame[start + 2].operands[2].value
    b = frame[start + 7].operands[2].value
    output = len(frame) - 8
    for name, index, argument, value in (
        ("seed-foreign-input", start + 1, 2, b),
        ("seed-source-destination-alias", start + 2, 2, source),
        ("tap-stale-input", start + 6, 2, source),
        ("tap-in-place", start + 7, 2, a),
        ("tap-wrong-parity", start + 12, 2, b),
        ("wrong-table-parameter", start + 2, 0, 0),
        ("wrong-barrier-kind", start + 3, 0, 0),
        ("wrong-barrier-resource", start + 3, 1, b),
        ("partial-width-overwrite", start + 4, 0, 1),
        ("partial-height-overwrite", start + 4, 1, 1),
        ("depth-dispatch", start + 4, 2, 2),
        ("reused-tap-shader", start + 14, 3, frame[start + 9].operands[3].value),
        ("wrong-output-filter-parity", output + 3, 2, b),
        ("output-reads-unfiltered-color", output + 3, 2, source),
    ):
        changed = frame.copy()
        changed[index] = operand(changed[index], argument, value)
        yield name, replace(model, frame=changed)
    for name, begin, end in (("missing-seed", start, start + 5),
                              ("missing-taps", start + 5, output),
                              ("missing-barrier", start + 3, start + 4)):
        yield name, replace(model, frame=frame[:begin] + frame[end:])
    yield "duplicate-stage", replace(model, frame=frame[:start] + frame[start:start + 5] + frame[start:])
    yield "extra-tail", replace(model, frame=frame[:-1] + [frame[-2], frame[-1]])
    for name, entry, changes in (
        ("middle-seed-entry", "RasterSpatialTapCS", {"entry_point": "RasterSpatialSeedCS"}),
        ("seed-is-tap", "RasterSpatialSeedCS", {"entry_point": "RasterSpatialTapCS"}),
        ("wrong-thread-group", "RasterSpatialSeedCS", {"thread_group_x": 4}),
    ):
        target = next(s.shader_id for s in model.shaders if s.entry_point == entry)
        yield name, replace(model, shaders=[replace(s, **changes) if s.shader_id == target else s
                                           for s in model.shaders])


def test_native_spatial_schedule_rejects_reencoded_mutations(native_reader, tmp_path, monkeypatch):
    model = source_model()
    for name, changed in schedule_mutations(model):
        reject(native_reader, tmp_path, changed, monkeypatch, name)


def test_native_spatial_descriptors_and_roots_are_closed(native_reader, tmp_path, monkeypatch):
    model = source_model()
    scratch = next(r for r in model.resources if r.pass_family == raster.SPATIAL)
    for field, value in (
        ("format", "DXGI_FORMAT_R32G32B32A32_FLOAT"), ("kind", "buffer"), ("usage", "uav"),
        ("width", 0), ("width", 8193), ("height", 0), ("height", 8193),
        ("depth", 1), ("array_size", 2), ("mip_levels", 2), ("size_bytes", scratch.size_bytes - 4),
        ("binding_slot", 1), ("binding_space", 1), ("flags", 1), ("name", "undeclared_scratch"),
    ):
        changed = replace(model, resources=[replace(r, **{field: value}) if r == scratch else r
                                           for r in model.resources])
        reject(native_reader, tmp_path, changed, monkeypatch, f"scratch-{field}-{value}",
               codes=("package_resource_binding_contract", "package_resource_dimensions", "package_raster_schedule",
                      "package_capability_contradictory"))
    other = next(r for r in model.resources if r.pass_family == raster.SPATIAL and r != scratch)
    changed = replace(model, resources=[replace(r, width=r.width + 1, size_bytes=4 * (r.width + 1) * r.height)
                                       if r == other else r for r in model.resources])
    reject(native_reader, tmp_path, changed, monkeypatch, "unequal-pool-extents")
    for family, convention in ((raster.SPATIAL, ".v2"), (raster.OUTPUT, ".v1")):
        changed = replace(model, root_signatures=[replace(r, convention=r.family + convention)
            if r.family == family else r for r in model.root_signatures])
        reject(native_reader, tmp_path, changed, monkeypatch, family + convention)
    root = next(r for r in model.root_signatures if r.family == raster.SPATIAL)
    for name, bindings in (
        ("missing-spatial-binding", root.bindings[:1]),
        ("wrong-spatial-register", (root.bindings[0], replace(root.bindings[1], slot=1))),
        ("wrong-spatial-role", (replace(root.bindings[0], usage="uav"), root.bindings[1])),
    ):
        updated = replace(root, bindings=bindings, dword_cost=len(bindings),
                          blob=nwp.make_root_signature_blob(root.family, bindings))
        changed = replace(model, root_signatures=[updated if r == root else r for r in model.root_signatures])
        reject(native_reader, tmp_path, changed, monkeypatch, name)


def test_native_spatial_records_require_unique_reachable_ownership(native_reader, tmp_path, monkeypatch):
    model = source_model()
    scratch = next(r for r in model.resources if r.pass_family == raster.SPATIAL)
    root = next(r for r in model.root_signatures if r.family == raster.SPATIAL)
    shader = next(s for s in model.shaders if s.family == raster.SPATIAL)
    for name, changed in (
        ("orphan-scratch", replace(model, resources=[*model.resources, replace(scratch, resource_id=100)],
            initialization=[*model.initialization, op("init.create_resource", ("resource_ref", 100))])),
        ("orphan-root", replace(model, root_signatures=[*model.root_signatures, replace(root, root_signature_id=100)],
            initialization=[*model.initialization, op("init.create_root_signature", ("root_signature_ref", 100))])),
        ("orphan-shader", replace(model, shaders=[*model.shaders, replace(shader, shader_id=100)],
            initialization=[*model.initialization, op("init.create_pipeline", ("shader_ref", 100),
                                                      ("root_signature_ref", root.root_signature_id))])),
        ("missing-scratch-create", replace(model, initialization=[row for row in model.initialization
            if row != op("init.create_resource", ("resource_ref", scratch.resource_id))])),
        ("hidden-init-spatial-execution", replace(model, initialization=[*model.initialization,
            op("init.set_root_signature", ("root_signature_ref", root.root_signature_id)),
            op("init.dispatch", ("u32", 1), ("u32", 1), ("u32", 1), ("shader_ref", shader.shader_id))])),
    ):
        reject(native_reader, tmp_path, changed, monkeypatch, name)


@pytest.mark.parametrize("extent", [(1920, 1080), (2560, 1440), (3840, 2160)])
def test_native_spatial_master_roundtrip_reentry_and_bank_isolation(native_reader, tmp_path, monkeypatch, extent):
    model = linked_model(tmp_path, extent)
    proof = raster.parse_ownership(model)
    assert model.flags == nwp.AUDIO_EXTENSION_FLAG and model.audio_song
    assert len(proof.banks) == 2 and len(proof.body_spans) == 3
    first, second, again = proof.body_spans
    assert model.frame[first[0]:first[1]] == model.frame[again[0]:again[1]]
    assert proof.banks[0].resources.isdisjoint(proof.banks[1].resources)
    assert all((bank.width, bank.height) == extent for bank in proof.banks)
    assert sum(row.opcode == "frame.global_clock" for row in model.frame) == 3
    assert sum(row.opcode == "frame.present" for row in model.frame) == 3
    plan = roundtrip(native_reader, tmp_path, model)
    start = spatial_start(model)
    offset = start - first[0]
    for bank, spans in ((proof.banks[0], (first, again)), (proof.banks[1], (second,))):
        scratch_ids = {r.resource_id for r in model.resources
                       if r.pass_family == raster.SPATIAL and r.resource_id in bank.resources}
        assert len(scratch_ids) == 2 and scratch_ids <= plan.keys()
        for rid in scratch_ids:
            assert spans[0][0] <= plan[rid][0] <= plan[rid][1] < spans[-1][1]
    first_a = model.frame[start + 2].operands[2].value
    second_a = model.frame[second[0] + offset + 2].operands[2].value
    for name, index, argument, value in (
        ("foreign-bank-seed-input", start + 1, 2, second_a),
        ("foreign-bank-scratch", start + 2, 2, second_a),
        ("reentry-stale-input", again[0] + offset + 1, 2, first_a),
    ):
        frame = list(model.frame)
        frame[index] = operand(frame[index], argument, value)
        reject(native_reader, tmp_path, replace(model, frame=frame), monkeypatch, name)
