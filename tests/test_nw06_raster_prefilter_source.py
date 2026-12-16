"""Ordinary source, Studio and reader coverage for grouped filter v2."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import nw03_compiler as compiler
import nw06_raster as raster
import nw08_editor as editor
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as wire
import nwp_raster as ownership
from test_nw03_package_contract import make_dxil_container
from test_nw06_raster_lighting import native, native_helper
from test_nw06_raster_package import op, with_capability
from test_nw06_raster_prefilter import document, recipe
from test_nw06_raster_spatial_package import native_reader, reject, roundtrip, STAGES
from test_nw06_raster_spatial_source import compile_source, real_dxc


def write_graph(path, graph):
    path.write_text(compiler.emit_semantic_graph_text(graph), encoding="utf-8")
    return path


def test_native_v7_string_tokens_and_producer_closure(native_helper, tmp_path):
    baseline = write_graph(tmp_path / "ordinary.nwgraph", document())
    source_text = baseline.read_text()
    line = next(row for row in source_text.splitlines() if row.startswith("  param rgb_filter "))
    expected = native(native_helper, "digest", baseline)
    assert expected.returncode == 0, expected.stdout + expected.stderr
    for mutation, replacement, valid in (
            ("ordinary", line, True),
            ("adjacent", line.replace("param rgb_filter", 'pa"ram" rgb"_filter"'), True),
            ("hex", line.replace("{", r"\x7b", 1), True),
            ("empty-adjacent", line+'""', True),
            ("missing", "  param rgb_filter", False),
            ("extra", line+' "extra"', False),
            ("nbsp", line.replace("param rgb_filter", "param\u00a0rgb_filter"), False),
            ("unterminated", line[:-1], False)):
        source = tmp_path / (mutation + ".nwgraph")
        source.write_text(source_text.replace(line, replacement), encoding="utf-8")
        parsed, diagnostics = compiler.parse_graph_text(source.read_text())
        assert (parsed is not None and not diagnostics) is valid
        for action in ("validate", "digest"):
            result = native(native_helper, action, source)
            assert result.returncode == (0 if valid else 1), (mutation, result.stdout, result.stderr)
            if valid and action == "digest":
                assert result.stdout.strip() == expected.stdout.strip()
    for mutation in ("same-point", "missing-point", "unowned-point", "room-as-primary", "missing-filter"):
        graph = document()
        render = graph.nodes["render"]
        if mutation == "same-point":
            render.inputs["light_aux"] = render.inputs["light"]
        elif mutation == "missing-point":
            del render.inputs["light_aux"]
        elif mutation == "unowned-point":
            extra = deepcopy(graph.nodes[render.inputs["light_aux"][0]])
            extra.node_id = "unowned"
            graph.nodes[extra.node_id] = extra
        elif mutation == "room-as-primary":
            render.inputs["mesh"] = render.inputs["mesh_aux"]
        else:
            del render.params["rgb_filter"]
        source = write_graph(tmp_path / (mutation + ".nwgraph"), graph)
        assert compiler.validate_graph_document(graph)
        assert native(native_helper, "validate", source).returncode == 1, mutation


def test_v7_native_opaque_json_is_rejected_by_ordinary_source_before_dxc(native_helper, tmp_path, monkeypatch):
    monkeypatch.setattr(compiler, "resolve_dxc", lambda *a: pytest.fail("invalid recipe reached DXC"))
    for mutation in ("legacy-version", "boolean", "missing-addition", "extra", "duplicate", "nonfinite"):
        raw = recipe()
        if mutation == "legacy-version":
            raw["version"] = 1
        elif mutation == "boolean":
            raw["input_add_rgb8"][0] = True
        elif mutation == "missing-addition":
            del raw["input_add_rgb8"]
        elif mutation == "extra":
            raw["history"] = 1
        text = json.dumps(raw)
        if mutation == "duplicate":
            text = text[:-1] + ',"input_add_rgb8":[0,0,0]}'
        elif mutation == "nonfinite":
            text = text.replace('[128, 17, 61]', '[Infinity, 17, 61]')
        graph = document()
        graph.nodes["render"].params["rgb_filter"] = [text]
        source = write_graph(tmp_path / (mutation + ".nwgraph"), graph)
        assert native(native_helper, "validate", source).returncode == 0
        for action in (lambda: compiler.load_graph(source), lambda: editor.GraphEditorSession.open(source),
                       lambda: compiler.compile_package(source, tmp_path / "invalid.nwp")):
            with pytest.raises(compiler.CompilerError):
                action()
        assert not (tmp_path / "invalid.nwp").exists()


def test_real_v7_studio_addition_edit_reopen_compile_and_restore(real_dxc, tmp_path, monkeypatch):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    source = write_graph(tmp_path / "original.nwgraph", document((0, 0, 0)))
    helper = compiler._ensure_nw02_digest_binary()
    assert helper is not None
    with compiler._verified_nw02_executable(helper.resolve(), helper.parent.resolve()):
        session = editor.GraphEditorSession.open(source)
        original = session.parameter("render", "rgb_filter")
        edited = json.loads(original[0]); edited["input_add_rgb8"] = [128, 17, 61]
        snapshots = []
        for index, value in enumerate((original, [json.dumps(edited)], original)):
            assert session.set_parameter("render", "rgb_filter", value).valid
            saved = session.save(tmp_path / f"saved-{index}.nwgraph")
            reopened = editor.GraphEditorSession.open(saved)
            assert reopened.semantic_digest_canonical and reopened.semantic_digest == session.semantic_digest
            model, report = compile_source(saved, tmp_path / f"compiled-{index}.nwp", real_dxc)
            snapshots.append((session.semantic_digest, wire.encode_package(model), raster.lower_program(reopened.document), model))
        a, b, restored = snapshots
        assert a == restored and a[0] != b[0] and a[1] != b[1]
        assert replace(a[2], shaders=()) == replace(b[2], shaders=())
        changed = [(x.shader_id, x.entry_point) for x, y in zip(a[3].shaders, b[3].shaders, strict=True) if x != y]
        assert len(changed) == 1 and changed[0][1] == "RasterSpatialSeedCS"
        assert sum(row.opcode == "init.dispatch" for row in a[3].initialization) == 8
        assert a[3].initialization == b[3].initialization
        for key in ("resources", "parameters", "root_signatures", "frame"):
            assert getattr(a[3], key) == getattr(b[3], key)
        baseline = session.semantic_digest
        invalid = dict(edited, input_add_rgb8=[True, 0, 0])
        assert not session.set_parameter("render", "rgb_filter", [json.dumps(invalid)]).valid
        assert session.semantic_digest == baseline
        saved = session.save(tmp_path / "last-valid.nwgraph")
        assert editor.GraphEditorSession.open(saved).semantic_digest == baseline


def structural_model(graph):
    leaf = raster.lower_program(graph)
    shaders = [wire.ShaderRecord(row.shader_id, row.generated.entry_point, row.generated.target,
               make_dxil_container(shader_type=STAGES[row.generated.target]), row.root_signature_id,
               row.generated.family, *row.generated.thread_group) for row in leaf.shaders]
    fingerprint = "sha256:v1:" + sha256(compiler.emit_semantic_graph_text(graph).encode() + b"structural-test-fixture").hexdigest()
    return with_capability(wire.NwpPackage(capability=wire.CapabilityRecord(compiler_fingerprint=fingerprint),
        resources=list(leaf.resources), parameters=list(leaf.parameters), root_signatures=list(leaf.roots),
        initialization=list(leaf.initialization), frame=[*leaf.frame_body, op("frame.present", ("resource_ref", 2))],
        shaders=shaders, flags=0))


def test_v7_public_readers_keep_the_existing_cage_and_spatial_wire_contract(native_reader, tmp_path, monkeypatch):
    model = structural_model(document())
    roundtrip(native_reader, tmp_path, model)
    proof = ownership.parse_ownership(model)
    assert len(proof.banks) == 1 and len(model.shaders) == 16
    scratch = [r for r in model.resources if r.pass_family == ownership.SPATIAL]
    assert len(scratch) == 2
    for index, edit in enumerate(({"format": "DXGI_FORMAT_R32_FLOAT"}, {"width": 18}, {"binding_slot": 0}, {"usage": "srv"})):
        changed = deepcopy(model)
        at = next(i for i, r in enumerate(changed.resources) if r.resource_id == scratch[1].resource_id)
        changed.resources[at] = replace(changed.resources[at], **edit)
        reject(native_reader, tmp_path, changed, monkeypatch, f"invalid-{index}",
               codes=("package_resource_binding_contract", "package_resource_dimensions", "package_raster_schedule",
                      "package_capability_contradictory", "package_capability_format_set"))


def linked_model(directory):
    for name, version in (("smooth", 6), ("creased", 7)):
        graph = document()
        graph.settings.update(nw06_output_width="1920", nw06_output_height="1080")
        if version == 6:
            graph.nodes["render"].version = "6.0.0"
            raw = recipe(); raw["version"] = 1; del raw["input_add_rgb8"]
            graph.nodes["render"].params["rgb_filter"] = [json.dumps(raw)]
        write_graph(directory / (name+".nwgraph"), graph)
    for name in ("cage-film.nwgraph", "clock.song.json"):
        shutil.copyfile(ROOT / "fixtures/nw06/indexed-cage" / name, directory / name)
    graph = compiler.load_graph(directory / "cage-film.nwgraph")
    film = composition.read(graph)
    extent = (1920, 1080)
    resources, parameters, init, frame, selected, generated, _ = whole.lower_program(
        graph, film, whole.overlay_atlas(film, extent), extent)
    roots = whole.shader_root_ids(init)
    shaders = [wire.ShaderRecord(index, row.entry_point, row.target,
               make_dxil_container(shader_type=STAGES[row.target]), roots[index], row.family,
               *row.thread_group) for index, row in enumerate(generated, 1)]
    fingerprint = "sha256:v1:" + sha256((directory/"cage-film.nwgraph").read_bytes()+b"structural-test-fixture").hexdigest()
    return with_capability(wire.NwpPackage(capability=wire.CapabilityRecord(compiler_fingerprint=fingerprint),
        resources=resources, parameters=parameters, root_signatures=whole.program_roots(selected),
        initialization=init, frame=frame, shaders=shaders, audio_song=film.score, flags=wire.AUDIO_EXTENSION_FLAG))


def test_v7_and_legacy_linked_banks_keep_scratch_and_reentry_ownership(native_reader, tmp_path, monkeypatch):
    model = linked_model(tmp_path)
    roundtrip(native_reader, tmp_path, model)
    proof = ownership.parse_ownership(model)
    assert len(proof.banks) == 2 and len(proof.body_spans) == 3
    first_start, first_end = proof.body_spans[0]
    again_start, again_end = proof.body_spans[2]
    assert model.frame[first_start:first_end] == model.frame[again_start:again_end]
    assert proof.banks[0].resources.isdisjoint(proof.banks[1].resources)
    pools = [r for r in model.resources if r.pass_family == ownership.SPATIAL]
    assert len(pools) == 4 and all((r.width, r.height) == (17, 13) for r in pools)
    first = {r.resource_id for r in pools} & proof.banks[0].resources
    second = {r.resource_id for r in pools} & proof.banks[1].resources
    assert len(first) == len(second) == 2 and first.isdisjoint(second)
    changed = deepcopy(model)
    start, end = proof.body_spans[1]
    for index in range(start, end):
        instruction = changed.frame[index]
        if instruction.opcode == "frame.set_descriptor_table" and instruction.operands[-1].value in second:
            operands = list(instruction.operands)
            operands[-1] = replace(operands[-1], value=min(first))
            changed.frame[index] = replace(instruction, operands=tuple(operands))
            break
    else:
        pytest.fail("linked bank has no scratch binding")
    reject(native_reader, tmp_path, changed, monkeypatch, "foreign-spatial-bank")


@pytest.mark.parametrize("owner", ["nw11", "nw13"])
def test_v7_isolated_shipping_reader_closure(tmp_path, owner):
    from nw11_build_bundle import TOOL_FILES
    from nw13_physical_film import HELPERS
    helpers = TOOL_FILES if owner == "nw11" else HELPERS
    model = structural_model(document())
    archive = tmp_path / "shipping.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as output:
        for name in helpers:
            output.write(ROOT/"tools"/name, "tools/"+name)
        output.writestr("ordinary.nwp", wire.encode_package(model))
    extracted = tmp_path/"extracted"
    with zipfile.ZipFile(archive) as source:
        source.extractall(extracted)
    script = '''import importlib.util,pathlib,sys
root=pathlib.Path.cwd();sys.path.insert(0,str(root/'tools'))
assert importlib.util.find_spec('nw03_compiler') is None
import nwp_package,nwp_raster,nw06_raster_spatial
for module in (nwp_package,nwp_raster,nw06_raster_spatial):
 assert pathlib.Path(module.__file__).resolve().is_relative_to(root)
raw=(root/'ordinary.nwp').read_bytes();model=nwp_package.decode_package(raw,allow_dev=True)
assert nwp_package.encode_package(model)==raw
assert len(nwp_raster.parse_ownership(model).banks)==1
assert sum(r.pass_family==nwp_raster.SPATIAL for r in model.resources)==2
'''
    args=[sys.executable,"-I","-B","-S","-c",script]
    result=subprocess.run(args,cwd=extracted,capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stdout+result.stderr
    (extracted/"tools/nw06_raster_spatial.py").unlink()
    missing=subprocess.run(args,cwd=extracted,capture_output=True,text=True,timeout=30)
    assert missing.returncode!=0 and "nw06_raster_spatial" in missing.stderr


def test_v7_isolated_source_sdk_compiles_saved_addition(real_dxc,tmp_path):
    sdk=tmp_path/"sdk"
    for folder in ("tools","schemas","src/graph","shaders"):
        shutil.copytree(ROOT/folder,sdk/folder,ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
    for name in ("benchmarks/toolchain-manifest.v1.json","fixtures/graphs/golden-field-digests.json"):
        (sdk/name).parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,sdk/name)
    write_graph(sdk/"saved.nwgraph",document())
    env=os.environ.copy()
    for key in ("NODEWERK_NW03_TEST_DIGEST","PYTHONPATH","NW_CI_SHARED_DIGEST_HELPER","NW_CI_SHARED_DIGEST_SHA256","NW_CI_SHARED_DIGEST_SOURCE"):
        env.pop(key,None)
    script='''import pathlib,sys
root=pathlib.Path.cwd();sys.path.insert(0,str(root/'tools'))
import nw03_compiler,nw06_raster,nw06_raster_spatial,nwp_package,nwp_raster
for module in (nw03_compiler,nw06_raster,nw06_raster_spatial,nwp_package,nwp_raster):
 assert pathlib.Path(module.__file__).resolve().is_relative_to(root)
report=nw03_compiler.compile_package(root/'saved.nwgraph',root/'compiled.nwp',dxc_executable=sys.argv[1],allow_unpinned_dxc=sys.platform!='win32')
assert report['source_graph']['semantic_digest_test_identity'] is False
raw=(root/'compiled.nwp').read_bytes();model=nwp_package.decode_package(raw,allow_dev=True)
assert nwp_package.encode_package(model)==raw
assert len(nwp_raster.parse_ownership(model).banks)==1
assert sum(r.pass_family==nwp_raster.SPATIAL for r in model.resources)==2
for shader in model.shaders:
 checked=nw03_compiler.validate_dxil_container(shader.blob,allow_test_container=False,reject_debug_reflection=True)
 assert checked['shader_model']==shader.target and checked['feature_flags']==0
'''
    args=[sys.executable,"-I","-B","-S","-c",script,real_dxc]
    result=subprocess.run(args,cwd=sdk,env=env,capture_output=True,text=True,timeout=180)
    assert result.returncode==0,result.stdout+result.stderr
    (sdk/"tools/nw06_raster_spatial.py").unlink();(sdk/"compiled.nwp").unlink()
    missing=subprocess.run(args,cwd=sdk,env=env,capture_output=True,text=True,timeout=30)
    assert missing.returncode!=0 and "nw06_raster_spatial" in missing.stderr and not (sdk/"compiled.nwp").exists()
