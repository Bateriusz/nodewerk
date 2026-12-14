"""Exercise the stock entry points for the source-ordered raster branch."""

from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import struct

import pytest

from test_nw06_raster_package import encode_invalid
from test_nw06_raster_spatial_package import native_reader, reject, roundtrip

import nw03_compiler as compiler
import nw05_optimizer as optimizer
import nw06_export as export
import nw06_raster as raster
import nwp_package as nwp
import nwp_raster as parser
import nwp_raster_grouped as grouped
import nwp_raster_source as source

GRAPH = Path(__file__).resolve().parents[1] / "samples/candytron/rotate_josie_fx.nwgraph"


def test_source_scene_editable_owners_and_versioned_ordinary_roles():
    document = compiler.load_graph(GRAPH)
    scene = raster.read(document)
    assert scene.duration == 598623 and scene.viewport == (240, 0, 1440, 1080)
    assert [bank.count for bank in scene.banks] == [3, 72, 1]
    assert [(o.mesh, o.bank) for o in scene.owners] == [(0, 0), (1, 0), (2, 1), (2, 1), (3, 2)]
    assert scene.owners[2].materials is scene.owners[3].materials
    assert scene.owners[2].transform.translation != scene.owners[3].transform.translation
    assert [row["normal_mode"] for row in scene.owners[0].materials] == ["unit", "source"]
    assert [row["normal_mode"] for row in scene.owners[1].materials] == ["unit", "unit"]
    assert scene.post.spatial.passes[-1].offsets_q2 == ((-16, 0), (16, 0), (0, -16), (0, 16))
    assert (scene.post.spatial.input_gain_code, scene.post.tint_rgb8, scene.post.tint_alpha) == (256, (50, 69, 55), 225)
    # The ordered directional nodes remain distinct typed data even when a
    # Studio edit gives the two local rows identical values.
    edited = deepcopy(document)
    edited.nodes["light1"].params = deepcopy(edited.nodes["light0"].params)
    materialized = optimizer.optimize_graph(edited).materialize_document(apply_accepted_fusions=False)
    assert raster.read(materialized).lights[0] == raster.read(materialized).lights[1]
    assert materialized.nodes["light1"].params["mask"] == ["1"]
    normal = raster.lower_program(document)
    edited_leaf = raster.lower_program(materialized)
    assert len(normal.shaders) == len(edited_leaf.shaders) == 119
    assert [i.generated.entry_point for i in normal.shaders[-6:]] == [
        "RasterSpatialSeedCS", "RasterSpatialTapCS", "RasterSpatialTapCS", "RasterSpatialTapCS",
        "RasterSpatialTintCS", "RasterOutputCS"]
    changed = [a for a, b in zip(normal.shaders, edited_leaf.shaders, strict=True)
               if a.generated.hlsl_sha256 != b.generated.hlsl_sha256]
    assert len(changed) == 14 and all(i.generated.entry_point == "RasterVS" for i in changed)


def _structural_model():
    document = compiler.load_graph(GRAPH)
    leaf = raster.lower_program(document)
    stage = {"cs_6_0": 5, "vs_6_0": 1, "ps_6_0": 0}
    rows = [dict(shader_id=row.shader_id, entry_point=g.entry_point, target=g.target,
                  family=g.family, hlsl_sha256=g.hlsl_sha256, blob=export._test_dxil_container(stage[g.target]))
            for row in leaf.shaders for g in (row.generated,)]
    return raster.build_package(document, rows, None, semantic_digest="structure-only", allow_test_payloads=True)


def test_ordered_source_scene_both_readers_and_codec_negatives(native_reader, tmp_path, monkeypatch):


    model = _structural_model()
    roundtrip(native_reader, tmp_path, model)
    table = next(p for p in model.parameters if p.type == source.TYPE)
    table_id, draws = grouped.decode(table.value, table.type)
    bank, = parser.parse_ownership(model).banks
    assert (bank.width, bank.height) == (1920, 1080)
    c = next(r for r in model.resources if r.resource_id == bank.color)
    assert (c.width, c.height) == (1024, 1024)
    assert table_id == table.parameter_id
    assert [(row.group, row.first_instance, row.instance_count) for row in draws] == [
        (owner, first, count) for owner, _, _, first, count in source.DRAW_LAYOUT]
    assert len({row.arguments for row in draws}) == 9
    assert len({row.instance for row in draws}) == 3
    assert len({(row.vertex, row.index) for row in draws}) == 4
    assert len({row.material for row in draws}) == 7

    def corrupt_table(draw, column, value):
        changed = bytearray(table.value)
        struct.pack_into("<I", changed, 16 + 64*draw + 4*column, value)
        return replace(model, parameters=[replace(p, value=bytes(changed)) if p == table else p for p in model.parameters])

    cases = (
        corrupt_table(2, 15, 0),                         # reordered owner
        corrupt_table(8, 9, 3),                          # valid bank, out-of-range slice
        corrupt_table(13, 1, draws[12].arguments),       # shared mutable carrier arguments
        corrupt_table(13, 14, draws[14].material),       # foreign immutable carrier material
        replace(model, root_signatures=[replace(r, convention="compute.nw06.raster_output.v2")
                if r.root_signature_id == bank.output_root else r for r in model.root_signatures]),
    )
    for number, changed in enumerate(cases):
        with pytest.raises(nwp.PackageValidationError):
            nwp.decode_package(encode_invalid(changed, monkeypatch), allow_dev=True)
        reject(native_reader, tmp_path, changed, monkeypatch, number)
