"""Cross-language admission of the bounded role-3 wire before package integration."""
from hashlib import sha256
from pathlib import Path
import shutil
import struct
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from nw06_retained_geometry_recipe import pack, topology
import nw06_retained_geometry_wire as wire
import nwp_retained_geometry_recipe as reader
from nwp_package import ParameterRecord


ONE = 0x3f800000
ROTATION = (ONE, 0, 0, 0, ONE, 0, 0, 0, ONE)
FROZEN_RING_SHA256 = "83c27bd011d3b7bf4dbe59ba3916249c9a5cef6e0e30c5a1f8576007186531ce"


def cylinder_faces(sides):
    for i in range(sides):
        j = (i + 1) % sides
        yield ((j, 1, 0, 0), (j, 0, 0, 0), (i, 0, 0, 0), (i, 1, 0, 0)), 4
    for top in (True, False):
        y, cap = (1, 1) if top else (0, 2)
        center = (0, y, 1, cap)
        for i in range(sides):
            j = (i + 1) % sides
            a, b = (j, i) if top else (i, j)
            yield (center, (a, y, 0, cap), (b, y, 0, cap), center), 3


def payload(sides, *, ordinal=0):
    # Exercise both primitives, the complete fan, and a UV-only transform
    # whose authored zero and tiny scale are illegal for geometric use.
    tables = {name: [] for name, _, _ in wire.SECTIONS[wire.STATIC_GROUP]}
    box_size = (2, 1, 3)
    for i, (kind, tessellation, flags, faces, rings) in enumerate((
        (0, box_size, 0, topology({"kind": "box", "tessellation": box_size}), ()),
        (3, (sides, 1, 1), 2 * ordinal, cylinder_faces(sides), wire.cylinder_ring(sides)),
    )):
        tables["Primitive"].append((kind, len(tables["FaceIndex"]), flags, 0))
        tables["Tessellation"].append(tessellation)
        tables["Placement"].append((i, 0, 0) if i == 0 else (i, 0, 1))
        tables["RingIndex"].append((len(tables["Ring"]), len(rings)))
        tables["Ring"].extend(rings)
        for face, (keys, count) in enumerate(faces):
            absolute_face = len(tables["FaceIndex"])
            tables["FaceIndex"].append((len(tables["Corner"]), count, face))
            tables["Corner"].extend(keys)
            for lane in range(2, count):
                tables["TriangleFace"].append((i, absolute_face))
                tables["TriangleCorners"].append((0, lane - 1, lane))
    tables.update(Extra=[(0, 0, 0)], Step=[(5, 0, 1, 0)],
                  Scale=[(ONE, ONE, ONE), (0x80000000, 0x32c00000, ONE)],
                  Rotation=[ROTATION, ROTATION], Translation=[(0x80000000, 0, 0), (0, 0, 0)],
                  Assembly=[(ONE, ONE, ONE) + ROTATION + (0, 0, 0)])
    return pack(wire.STATIC_GROUP, ordinal, 10, tables)


def parameter(raw):
    return ParameterRecord(150, "nw.buffer.init.150", wire.TYPE, "initialization", len(raw) // 4, raw)


def mutated(raw, section, offset, word):
    result = bytearray(raw)
    start, = struct.unpack_from("<I", raw, 32 + 8 * section)
    struct.pack_into("<I", result, start + 4 * offset, word)
    return bytes(result)


def invalid_payloads():
    raw = payload(8)
    for sections in (
        (14, 0, 1),          # one ring bit
        (13, 3, 7),          # short cylinder ring
        (4, 4, 2),           # legacy cylinder even at eight sides
        (7, 0, 0),           # invalid box lattice corner
        (6, 2, 1),           # wrong face ordinal
        (11, 1, 0),          # degenerate triangle
        (10, 0, 1),          # foreign placement
        (8, 0, 0),           # UV-only SRT becomes geometric
        (8, 1, 1),           # retained step mask
        (8, 0, 3),           # drop sentinel used as an actual step
        (1, 2, 0x80000000),  # generated negative zero
        (12, 4, 0x80000000), # generated negative zero in Assembly
        (0, 3, 1),           # authored UV subnormal
        (2, 0, 0x7f800000),  # authored translation infinity
    ):
        yield mutated(raw, *sections)
    for index, value in ((3, 2), (4, 0), (6, 14), (8, 148), (9, 0xffffffff)):
        changed = bytearray(raw)
        struct.pack_into("<I", changed, 4 * index, value)
        yield bytes(changed)
    yield raw[:-4]


def test_static_group_wire_checks_frozen_rings_and_closed_role_context():
    frozen = bytearray()
    for sides in range(3, 33):
        raw = payload(sides, ordinal=sides % 2)
        parsed = reader.decode(parameter(raw), static_group=True)
        assert (parsed.role, parsed.ordinal, parsed.owner) == (3, sides % 2, 10)
        assert parsed.tables["Scale"][1] == (0x80000000, 0x32c00000, ONE)
        assert parsed.tables["Translation"][0][0] == 0x80000000
        assert len(parsed.tables["TriangleFace"]) == 44 + 4 * sides
        for pair in parsed.tables["Ring"]:
            frozen.extend(struct.pack("<2I", *pair))
        with pytest.raises(ValueError, match="header"):
            reader.decode(parameter(raw))
    assert len(frozen) == 525 * 8 and sha256(frozen).hexdigest() == FROZEN_RING_SHA256
    for bad in invalid_payloads():
        with pytest.raises(ValueError, match="geometry recipe|static-group"):
            reader.decode(parameter(bad), static_group=True)


def test_native_static_group_wire_matches_python_admission_and_frozen_ring_bits(tmp_path):
    cxx = shutil.which("c++") or shutil.which("clang++")
    if cxx is None or sys.platform == "win32":
        pytest.skip("portable C++20 ring reader requires a non-Windows compiler")
    driver = tmp_path / "read_recipe.cpp"
    driver.write_text(r'''
#include <fstream>
#include <iostream>
#include "package/nwp_format.cpp"
int main(int argc, char** argv) {
    for (const auto& pair : nw::package::kRetainedCylinderRingWords) {
        for (auto word : pair) {
            for (auto shift = 0u; shift < 32u; shift += 8u)
                std::cout.put(static_cast<char>((word >> shift) & 255u));
        }
    }
    for (int i = 1; i < argc; ++i) {
        std::ifstream input(argv[i], std::ios::binary);
        nw::package::ParameterRecord parameter;
        parameter.value.assign(std::istreambuf_iterator<char>(input), {});
        parameter.parameter_id = 150u;
        parameter.type = std::string_view(argv[i]).ends_with(".rgr2")
            ? nw::package::kRetainedDeformedRecipeType : nw::package::kRetainedGeometryRecipeType;
        parameter.name = "nw.buffer.init.150";
        parameter.phase = "initialization";
        parameter.timeline_interpolation = "none";
        parameter.component_count = static_cast<std::uint32_t>(parameter.value.size() / 4u);
        nw::package::RetainedRecipe recipe;
        const bool legacy = nw::package::ReadRetainedRecipe(parameter, recipe);
        const bool group = nw::package::ReadRetainedRecipe(parameter, recipe, true);
        std::cout.put(static_cast<char>((legacy ? 1u : 0u) | (group ? 2u : 0u)));
    }
}
''', encoding="utf-8")
    executable = tmp_path / "read_recipe"
    subprocess.run([cxx, "-std=c++20", "-O1", "-Werror=shadow", "-I", str(ROOT / "src"),
                    str(driver), "-o", str(executable)], check=True, timeout=120)
    approved = [payload(n, ordinal=n % 2) for n in range(3, 33)]
    rejected = list(invalid_payloads())
    paths = []
    _, new = deformed_payloads()
    deformed = [row.value for row in new]
    # Check reciprocal type/header mismatch alongside corrupted RGR2 data.
    corpus = [(raw, "rgr1", 2) for raw in approved] + [(raw, "rgr1", 0) for raw in rejected]
    corpus += [(raw, "rgr2", 2) for raw in deformed]
    corpus += [(raw, "rgr1", 0) for raw in deformed] + [(approved[0], "rgr2", 0)]
    corpus += [(raw, "rgr2", 0) for _, raw in deformed_negatives(new)]
    for i, (raw, suffix, _) in enumerate(corpus):
        path = tmp_path / f"{i}.{suffix}"
        path.write_bytes(raw)
        paths.append(path)
    observed = subprocess.check_output([executable, *paths], timeout=20)
    ring, results = observed[:525 * 8], observed[525 * 8:]
    assert sha256(ring).hexdigest() == FROZEN_RING_SHA256
    assert results == bytes(code for _, _, code in corpus)


def deformed_payloads():
    import nw03_compiler as compiler
    import nw06_retained as retained

    document = compiler.load_graph(ROOT / "fixtures/graphs/channels15/neutral-group-deformation.nwgraph")
    leaf = retained.lower_program(document)
    return leaf, [row for row in leaf.parameters if row.type == wire.DEFORMED_TYPE]


def deformed_negatives(parameters):
    bend, noise = parameters
    # Both tests alter only the indicated u32. Source/shape, message sizes
    # and unrelated step data stay valid.
    yield bend, mutated(bend.value, 3, 3, 0)             # stale measured lower Y
    yield bend, mutated(bend.value, 8, 7, 0)             # range cannot use sentinel
    yield noise, mutated(noise.value, 3, 3, 0x3e000000)  # scale < 1/4
    yield noise, mutated(noise.value, 3, 6, 0x3d000000)  # amplitude > 1/64
    yield noise, mutated(noise.value, 4, 2, 0)            # smooth box
    yield noise, mutated(noise.value, 8, 8, 5)            # foreign step ordering
    yield bend, bend.value[:-4]


def test_deformed_groups_emit_only_bound_rgr2_inits_and_execute_the_source_edit():
    from dataclasses import replace
    import json
    import math

    import nw03_compiler as compiler
    import nw06_retained as retained

    leaf, parameters = deformed_payloads()
    assert len(parameters) == 2
    decoded = [reader.decode(row, static_group=True) for row in parameters]
    assert [(r.role, r.ordinal, r.owner) for r in decoded] == [(3, 0, 10), (3, 1, 10)]
    assert [len(r.tables["TriangleFace"]) for r in decoded] == [100, 328]
    assert [role.generated.entry_point for role in leaf.shaders].count(wire.DEFORMED_ENTRY) == 2
    assert wire.DEFORMED_ENTRY not in [role.generated.entry_point for role in retained.lower_program(
        compiler.load_graph(ROOT / "fixtures/graphs/channels15/neutral-two-group.nwgraph")).shaders]

    for row in parameters:
        with pytest.raises(ValueError, match="deformed recipe requires a grouped owner"):
            reader.decode(row)
        with pytest.raises(ValueError, match="geometry recipe|static-group"):
            reader.decode(replace(row, type=wire.TYPE), static_group=True)
    for original, changed in deformed_negatives(parameters):
        with pytest.raises(ValueError, match="geometry recipe|static-group|assembly5|deformed groups"):
            reader.decode(replace(original, value=changed, component_count=len(changed)//4), static_group=True)

    doc = compiler.load_graph(ROOT / "fixtures/graphs/channels15/neutral-group-deformation.nwgraph")
    baseline = retained.read(doc)
    a = json.loads(doc.nodes["mesh"].params["recipe"][0])
    a["placements"][0]["steps"][0]["srt"][0] = 9/8
    wrong_order = a["placements"][0]["steps"]
    a["placements"][0]["steps"] = list(reversed(wrong_order))
    doc.nodes["mesh"].params["recipe"] = [json.dumps(a)]
    wrong = retained.read(doc)
    a["placements"][0]["steps"] = wrong_order
    doc.nodes["mesh"].params["recipe"] = [json.dumps(a)]
    b = json.loads(doc.nodes["mesh_aux"].params["recipe"][0])
    for row in b["placements"]:
        row["steps"][2]["amplitude"] = [0, 0, 0]
    doc.nodes["mesh_aux"].params["recipe"] = [json.dumps(b)]
    edited = retained.read(doc)
    from nw06_static_group import tables_for_group
    evaluated = [[reader.evaluate_deformed_group(tables_for_group(group), measure=True)[1] for group in scene.assembly]
                 for scene in (baseline, wrong, edited)]
    for i, group in enumerate(evaluated[0]):
        for (points, uv, normals), (edited_points, edited_uv, edited_normals) in zip(group, evaluated[2][i], strict=True):
            assert points.keys() == edited_points.keys() == uv.keys() == normals.keys()
            assert points != edited_points and normals != edited_normals
            assert uv == edited_uv
            assert max(abs(math.hypot(*n)-1) for n in normals.values()) < 2e-6
    assert evaluated[1][0] != evaluated[2][0]
