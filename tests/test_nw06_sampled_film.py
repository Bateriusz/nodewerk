"""Ordinary RDL4 export and v4/v3/v2 film linking with source replay.

Structural fixtures cover portable ownership; the optional real-DXC test
separately compiles ordinary source-selected shaders without native drawing.
"""
from copy import deepcopy
from dataclasses import astuple
from hashlib import sha256
import json
from pathlib import Path
import shutil
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"tools"), str(ROOT/"tools/ci")]
import nw03_compiler as compiler
import nw05_optimizer as optimizer
import nw05_schedule as schedule
import nw06_export as export
import nw06_retained
import nw06_retained_layout as abi
import nw13_audio
import nwp_package as wire
import nwp_retained
import release_sample_delivery as delivery
from test_nw06_raster_package import encode_invalid
from test_nw06_retained_film import FOLDER, structural_program
from test_nw06_retained_wire import static_document
from test_nw06_retained_sampled_wire import (
    alter_table, json_parameter, rdl4_mutations, sampled_document, set_json,
)


def sampled_mixed_program(tmp_path):
    source = compiler.load_graph(FOLDER/"debris-village-study.nwgraph")
    children = {"sampled.nwgraph":sampled_document(), "static.nwgraph":static_document(),
                "clothing.nwgraph":compiler.load_graph(ROOT/"fixtures/nw06/retained-clothing/dual-receiver-fhd.nwgraph")}
    for name,child in children.items():
        child.nodes["render"].params["duration_ticks"] = ["5000"]
        child.nodes["render"].params["output_view"] = ["receiver"]
        child.settings.update(nw06_output_width="1920",nw06_output_height="1080")
        (tmp_path/name).write_text(compiler.emit_semantic_graph_text(child),encoding="utf-8")
    template = source.nodes["shot"]
    source.nodes = {key:node for key,node in source.nodes.items() if node.operator_id != "nw.film.clip"}
    previous = "clips"
    for name,target,local in (("sampled","sampled.nwgraph",0),("static","static.nwgraph",300),
                              ("clothing","clothing.nwgraph",400),("return","sampled.nwgraph",700)):
        clip = deepcopy(template); clip.node_id = name
        clip.params = {"duration":["1000"],"local_start":[str(local)],"label":[name],"production":[target]}
        clip.inputs = {"previous":(previous,"out")}; source.nodes[name] = clip; previous = name
    source.nodes["sequence"].inputs["clips"] = (previous,"out")
    song = json.loads((FOLDER/"silent-clock.song.json").read_bytes()); song["duration_ticks"] = 4000
    score = nw13_audio.compile_to_nwas(song)
    (tmp_path/"silent-clock.song.json").write_text(json.dumps(song),encoding="utf-8")
    source.nodes["score"].params["sha256"] = [sha256(score).hexdigest()]
    path = tmp_path/"mixed.nwgraph"
    path.write_text(compiler.emit_semantic_graph_text(source),encoding="utf-8")
    return structural_program(compiler.load_graph(path))


def test_v4_v3_v2_v4_link_reuses_owned_bank_and_relocates_only_typed_words(tmp_path,monkeypatch):
    document,film,lowered,model = sampled_mixed_program(tmp_path)
    proof = nwp_retained.parse_ownership(model)
    assert [bank.version for bank in proof.banks] == [4,3,2]
    assert len(proof.body_spans) == 4
    first,static,clothing,last = (tuple(model.frame[a:b]) for a,b in proof.body_spans)
    assert first == last and len({first,static,clothing}) == 3
    for index,bank in enumerate(proof.banks):
        for other in proof.banks[index+1:]:
            assert bank.resources.isdisjoint(other.resources)
            assert bank.roots.isdisjoint(other.roots)
            assert bank.shaders.isdisjoint(other.shaders)
    raw = wire.encode_package(model)
    assert wire.encode_package(wire.decode_package(raw,allow_dev=True)) == raw
    source = compiler.load_graph(tmp_path/"sampled.nwgraph")
    leaf = nw06_retained.lower_program(source)
    before = next(p for p in leaf.parameters if p.type == abi.V4_TABLE_TYPE)
    after = next(p for p in model.parameters if p.type == abi.V4_TABLE_TYPE)
    old_table,old_rows = nwp_retained.decode(before.value)
    new_table,new_rows = nwp_retained.decode(after.value)
    assert old_table != new_table == proof.banks[0].table
    old_header,new_header = struct.unpack_from("<16I",before.value),struct.unpack_from("<16I",after.value)
    assert old_header[:3]+old_header[4:] == new_header[:3]+new_header[4:]
    references = {*abi.RESOURCE_WORDS,*abi.SHADER_WORDS,*abi.ROOT_WORDS}
    for old,new in zip(old_rows,new_rows,strict=True):
        previous,current = astuple(old)[:27]+old.reserved,astuple(new)[:27]+new.reserved
        assert all(previous[i] == current[i] for i in range(32) if i not in references)
    planned = schedule.build_logical_schedule(model,frames_in_flight=2)
    assert all(not any(access.phase == "frame" for access in resource.access)
               for resource in planned.resources if resource.name.startswith("sampled_"))
    rows = delivery.raster_program_rows(document,film,model,lowered)
    for bank,expected in zip(proof.banks,([0,3],[1],[2]),strict=True):
        assert all([o[0] for o in row["occurrences"]] == expected for row in rows if row["slot"] in bank.shaders)
    assert rows[-1]["entry"] == "FilmCompose" and rows[-1]["occurrences"] == []
    for name,changed in rdl4_mutations(model):
        with pytest.raises(ValueError):
            nwp_retained.parse_ownership(changed)
        valid,diagnostics = wire.validate_package_bytes(encode_invalid(changed,monkeypatch))
        assert not valid and diagnostics, (name,diagnostics)
    # A new source-pass scalar remains a valid wire bank. It cannot inherit
    # replay authority from the unchanged saved source.
    sampled = next(i for i,row in enumerate(new_rows) if row.state == abi.SAMPLED_MULTIPLY2)
    forged = alter_table(model,64+128*sampled+4*abi.SOURCE_PASS,17)
    wire.encode_package(forged)
    with pytest.raises(ValueError,match="schedule disagrees with source"):
        delivery.check_raster_program(document,film,forged,lowered)


def test_ordinary_export_rejects_stale_sampled_source_roles(tmp_path):
    optimized = optimizer.optimize_graph(sampled_document())
    document = optimized.materialize_document(apply_accepted_fusions=False)
    rows = export._compile_raster_shaders(document,(512,512),dxc_executable=None,optimization="O2",
        allow_unpinned_dxc=False,allow_test_payloads=True,working_directory=tmp_path)
    model = export.build_package(optimized,document=document,shader_rows=rows,width=512,height=512,allow_test_payloads=True)
    assert {row["family"] for row in rows} == abi.V4_FAMILIES and not model.flags
    nwp_retained.parse_ownership(wire.decode_package(wire.encode_package(model),allow_dev=True))
    image_edit = deepcopy(document)
    recipe = json_parameter(image_edit,"pattern","recipe"); recipe["branches"][0]["base_rgba8"][0] += 1
    set_json(image_edit,"pattern","recipe",recipe)
    geometry_edit = deepcopy(document)
    recipe = json_parameter(geometry_edit,"house_aux","recipe"); recipe["transform"][6] += .125
    set_json(geometry_edit,"house_aux","recipe",recipe)
    for changed in (image_edit,geometry_edit):
        with pytest.raises(ValueError,match="compiled role does not match the saved graph"):
            export.build_package(optimized,document=changed,shader_rows=rows,width=512,height=512,allow_test_payloads=True)
    pixel = next(i for i,row in enumerate(rows) if row["entry_point"] == "RetainedSampledProducerPS")
    for field,value in (("family",abi.V2_SURFACE),("target","vs_6_0"),("entry_point","RetainedProducerPS"),
                        ("hlsl_sha256","0"*64)):
        forged = deepcopy(rows); forged[pixel][field] = value
        with pytest.raises(ValueError,match="compiled role does not match the saved graph"):
            export.build_package(optimized,document=document,shader_rows=forged,width=512,height=512,allow_test_payloads=True)


def test_real_dxc_ordinary_sampled_export(tmp_path):
    dxc = shutil.which("dxc") or shutil.which("dxc.exe")
    if not dxc:
        pytest.skip("real offline DXC is required for this export observation")
    from offline_shader_pack import validate_dxil_container
    optimized = optimizer.optimize_graph(sampled_document())
    document = optimized.materialize_document(apply_accepted_fusions=False)
    # The authenticated Linux replay build reports its git version, while the
    # Windows compiler reports the production version. Neither is a mock; the
    # ordinary exporter still chooses its release flag from the actual version.
    raw,model,report = export.compile_profile_package(optimized,document,tmp_path/"sampled.nwp",
        dxc_executable=dxc,optimization="O2",allow_unpinned_dxc=True,allow_test_payloads=False,width=512,height=512)
    assert raw == wire.encode_package(model) and report["fixture"]["specializations"] == len(model.shaders)
    assert nwp_retained.parse_ownership(model).banks[0].version == 4
    assert all(validate_dxil_container(shader.blob,allow_test_container=False)["shader_model"] == shader.target
               for shader in model.shaders)
    assert compiler.PINNED_DXC_VERSION in model.capability.toolchain_dxc_version or not model.flags
