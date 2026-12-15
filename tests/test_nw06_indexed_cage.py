"""Neutral topology and deterministic wire arithmetic for indexed cages."""

from decimal import Decimal
from fractions import Fraction
import json
from math import sqrt
import struct
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/ci"))

import pytest

import nw06_indexed_cage as cage
from test_nw06_raster_spatial_package import native_reader


def recipe(faces, positions, *, subdivisions=0, splits=()):
    edges, twins, creases = {}, [], []
    for face in faces:
        for a, b in zip(face, face[1:] + face[:1], strict=True):
            at = len(twins)
            opposite = edges.get((b, a))
            twins.append(opposite)
            if opposite is not None:
                twins[opposite] = at
            edges[a, b] = at
            creases.append(cage.NORMAL_CREASE if frozenset((a, b)) in splits else 0)
    assert all(twin is not None for twin in twins)
    return {"version": 1, "subdivisions": subdivisions, "positions": positions,
            "uv0": [list(p[:2]) for p in positions], "faces": [[[i, i] for i in ring] for ring in faces],
            "twins": twins, "creases": creases}


def neutral(subdivisions=0, *, hard=False):
    # The pyramid and three-face shell share coordinate ID zero, but use separate fans.
    positions = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [.5, .5, 1],
                 [-1, 0, 0], [-1, -1, 0], [0, -.5, .5]]
    faces = [[0, 3, 2, 1], [0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 0, 4],
             [0, 5, 6], [5, 0, 7, 6], [0, 6, 7]]
    splits = {frozenset((0, 1)), frozenset((0, 4))} if hard else set()
    return recipe(faces, positions, subdivisions=subdivisions, splits=splits)


def baked(raw):
    return cage.bake(json.dumps(raw, separators=(",", ":")))


def test_exact_rounding_and_normal_branches():
    assert [cage.round_ratio(i, 2) for i in range(-5, 6, 2)] == [-2, -2, 0, 0, 2, 2]
    assert cage.fixed(Decimal("-0"), 64) == cage.binary32(0) == 0
    assert cage.binary32(cage.Q + (1 << 16)) == 0x3f800000
    assert cage.binary32(cage.Q + (1 << 16) + 1) == 0x3f800001
    assert cage.binary32(-(cage.Q + (3 << 16))) == 0xbf800002
    origin = (0, 0, 0)
    assert cage._turn(origin, (1, 0, 0), (0, 1, 0)) == origin
    assert cage._turn(origin, (111, 0, 0), (0, 111, 0)) == (0, 0, cage.Q)
    threshold = cage.Q // 1000
    assert cage._normal([(0, threshold, 0)]) == (cage.Q, 0, 0)
    assert cage._normal([(0, threshold + 1, 0)]) == (0, cage.Q, 0)
    assert cage._normal([(0, cage.Q, 0), (0, -cage.Q, 0)]) == (cage.Q, 0, 0)


def test_closed_fans_crease_sector_and_ordered_winding():
    soft, hard = neutral(), neutral(hard=True)
    topology = cage.read(json.dumps(hard)).topology
    fans, membership = topology.fans()
    alias_fans = {membership[h] for h, row in enumerate(topology.corners) if row[0] == 0}
    assert len(alias_fans) == 2
    assert any(len(corners) == 2 and closed for corners, closed in fans)
    assert any(len(corners) == 1 and not closed for corners, closed in topology.fans(cage.NORMAL_CREASE)[0])
    # A bent side with a one-corner normal sector has the sign and direction of its ordered face.
    geometry = baked(hard)
    data = tuple(struct.iter_unpack("<8f", geometry.vertex_bytes))
    warm = [v for v in data if v[:3] == (0, 0, 0) and v[4] < -.8]
    assert len(warm) == 1
    assert warm[0][3:6] == pytest.approx((0, -2 / sqrt(5), 1 / sqrt(5)))
    assert geometry.vertices > baked(soft).vertices
    assert geometry.index_count == baked(soft).index_count
    assert tuple(struct.iter_unpack("<I", geometry.index_bytes))[:6] == ((0,), (1,), (2,), (0,), (2,), (3,))

    # An equal-position incoming/outgoing twin closes a one-corner cycle.
    invalid = {"version": 1, "subdivisions": 0, "positions": [[0, 0, 0], [1, 0, 0]], "uv0": [[0, 0]],
               "faces": [[[0, 0], [1, 0], [0, 0]], [[0, 0], [0, 0], [0, 0]]],
               "twins": [1, 0, 3, 2, 5, 4], "creases": [0] * 6}
    with pytest.raises(ValueError, match="valence 2"):
        baked(invalid)


def test_bounded_subdivision_preserves_explicit_twins_and_rational_face_center():
    raw = neutral(1)
    first = cage.read(json.dumps(raw))
    refined = cage._subdivide(first)
    assert refined.positions[0] == (cage.Q // 2, cage.Q // 2, 0)
    # Side 0,1,4 is triangular. Its exact mean rounds once to Q40.
    assert tuple(Fraction(value, cage.Q) for value in refined.positions[1]) == (
        Fraction(1, 2), Fraction(round(Fraction(cage.Q, 6)), cage.Q), Fraction(round(Fraction(cage.Q, 3)), cage.Q))
    for h, twin in enumerate(refined.topology.twin):
        assert refined.topology.twin[twin] == h
        assert refined.topology.corners[h][0] == refined.topology.corners[refined.topology.next[twin]][0]
    first_count = sum(map(len, raw["faces"]))
    assert baked(raw).index_count == first_count * 6
    raw["subdivisions"] = 2
    assert baked(raw).index_count == first_count * 24
    raw["subdivisions"] = 3
    with pytest.raises(ValueError, match="integer outside"):
        baked(raw)


def test_uv_crease_preserves_geometry_and_stencil_sides():
    soft = neutral(1)
    split = neutral(1)
    face = split["faces"][1]
    h = len(split["faces"][0])
    incoming, outgoing = h + len(face) - 1, h
    for edge in (incoming, outgoing):
        split["creases"][edge] |= cage.UV_CREASE
        split["creases"][split["twins"][edge]] |= cage.UV_CREASE
    face[0][1] = len(split["uv0"])
    split["uv0"].append([.25, .75])

    def expanded(model):
        vertices = tuple(struct.iter_unpack("<8f", model.vertex_bytes))
        return [vertices[index] for (index,) in struct.iter_unpack("<I", model.index_bytes)]

    expected, actual = map(expanded, (baked(soft), baked(split)))
    assert [row[:6] for row in expected] == [row[:6] for row in actual]
    assert any(a[6:] != b[6:] for a, b in zip(expected, actual, strict=True))
    assert any(row[6:] == (.25, .75) for row in actual)
    split["creases"][outgoing] = split["creases"][split["twins"][outgoing]] = 0
    with pytest.raises(ValueError, match="uncreased edge changes UV identity"):
        baked(split)


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/nw06/indexed-cage"


def ordered_recipe(raw):
    ranks = [None] * len(raw["twins"])
    next_rank = 0
    for corner, twin in enumerate(raw["twins"]):
        if ranks[corner] is None:
            ranks[corner], ranks[twin] = next_rank, next_rank + 1
            next_rank += 2
    return {**raw, "version": 2, "source_halfedges": ranks}


def test_source_ordered_fans_preserve_vertices_and_change_only_triangle_order():
    from hashlib import sha256

    index_digests = (
        "0846a8f2130a48caeee089c57b8c377d1713b91fca74bcdaac143284e991e3e2",
        "78e24ebd4726711f4bf0550c335588271de89e224fdf29ca3ce3d576eaaedaff",
    )
    for passes, digest in enumerate(index_digests, 1):
        legacy = neutral(passes)
        raw = ordered_recipe(legacy)
        exact = cage.bake(json.dumps(raw), version=2)
        reference = baked(legacy)
        assert exact.vertex_bytes == reference.vertex_bytes
        assert exact.index_bytes != reference.index_bytes
        assert sha256(exact.index_bytes).hexdigest() == digest
        rotated = [(rank + 2) % len(raw["twins"]) for rank in raw["source_halfedges"]]
        wrong = cage.bake(json.dumps({**raw, "source_halfedges": rotated}), version=2)
        assert wrong.vertex_bytes == exact.vertex_bytes and wrong.index_bytes != exact.index_bytes
    scrambled = raw["source_halfedges"].copy()
    scrambled[0], scrambled[1] = scrambled[1], scrambled[0]
    with pytest.raises(ValueError, match="ranks disagree with the reciprocal cage twins"):
        cage.bake(json.dumps({**raw, "source_halfedges": scrambled}), version=2)
    with pytest.raises(ValueError, match="unexpected recipe fields"):
        baked(raw)


def test_post_position_scale_preserves_normal_uv_and_ordered_index_words():
    source = ordered_recipe(neutral(1, hard=True))
    before = cage.bake(json.dumps(source), version=2)
    identity = {**source, "version": 3, "post_scale_q16": [65536] * 3}
    assert cage.bake(json.dumps(identity), version=3) == before
    # One negative axis reverses handedness; no winding or normal repair is allowed.
    scale = [-98303, 32769, 65537]
    after = cage.bake(json.dumps({**identity, "post_scale_q16": scale}), version=3)
    assert after.index_bytes == before.index_bytes and after.uv_radius == before.uv_radius
    assert after.vertices == before.vertices and after.index_count == before.index_count
    for offset in range(0, len(before.vertex_bytes), 32):
        assert after.vertex_bytes[offset + 12:offset + 32] == before.vertex_bytes[offset + 12:offset + 32]
        old = struct.unpack_from("<3f", before.vertex_bytes, offset)
        # 24-bit significand × <=23-bit scale is exact in binary64; division is a
        # power of two. Packing independently supplies the single binary32 RNE.
        expected = struct.pack("<3f", *(x * s / 65536 for x, s in zip(old, scale, strict=True)))
        assert after.vertex_bytes[offset:offset + 12] == expected
        stored = struct.unpack("<3f", expected)
        square = sum(Fraction(x)**2 for x in stored)
        assert Fraction(after.radius**2, cage.Q**2) >= square


def test_post_position_scale_rounds_final_bits_without_q40_requantization():
    scale = cage._scale_position_word
    assert scale(0x3f800001, 98304) == 0x3fc00002  # tie goes to the even upper code
    assert scale(0x3f800003, 98304) == 0x3fc00004  # tie goes to the even lower code
    assert scale(0x3f800001, -98304) == 0xbfc00002
    assert scale(0x80000000, -1) == 0
    tiny = cage.binary32(1)
    actual = scale(tiny, 32769)
    assert actual == struct.unpack("<I", struct.pack("<f", 2**-40 * 32769 / 65536))[0]
    assert actual != cage.binary32(cage.round_ratio(32769, 65536))
    assert cage._position_upper_fixed(struct.unpack("<f", struct.pack("<I", actual))[0]) == 1
    for word, amount, error in (
            (0x42800000, 65537, "signed 64-unit"),
            (0x00800000, 1, "finite normal"),
            (0x7f7fffff, 64 * 65536, "finite normal"),
            (0x7f800000, 65536, "finite normal"),
            (1, 65536, "finite normal")):
        with pytest.raises(ValueError, match=error):
            scale(word, amount)


def test_post_position_scale_has_closed_versioned_recipe_domain():
    raw = {**ordered_recipe(neutral(1)), "version": 3, "post_scale_q16": [65536] * 3}
    for scale in ([0, 65536, 65536], [1, 2], [1, 2, 3, 4], [True, 1, 1],
                  [1.0, 1, 1], [64 * 65536 + 1, 1, 1], [-64 * 65536 - 1, 1, 1]):
        with pytest.raises(ValueError):
            cage.read(json.dumps({**raw, "post_scale_q16": scale}), version=3)
    for edit in ({"subdivisions": 0}, {"normal_mode": "zero"}, {"version": 2}):
        with pytest.raises(ValueError):
            cage.read(json.dumps({**raw, **edit}), version=3)
    missing = {key: value for key, value in raw.items() if key != "post_scale_q16"}
    with pytest.raises(ValueError, match="unexpected recipe fields"):
        cage.read(json.dumps(missing), version=3)
    with pytest.raises(ValueError, match="unexpected recipe fields"):
        cage.read(json.dumps(raw), version=2)


def paired_face_recipe(positions, rings, twins, subdivisions):
    return {"version": 1, "subdivisions": subdivisions, "positions": positions, "uv0": [[0, 0]],
            "faces": [[[position, 0] for position in face] for face in rings],
            "twins": twins, "creases": [0] * len(twins)}


def test_cyclic_fan_runs_keep_paired_collapses_and_distinct_cycles():
    raw = paired_face_recipe(
        [[0, 0, 0], [1, 0, 0], [0, 2, 1]],
        [[0, 1, 1, 0], [1, 1, 0, 0], [2, 2, 1, 0], [0, 1, 2, 2]],
        [2, 4, 0, 6, 1, 12, 3, 10, 14, 13, 7, 15, 5, 9, 8, 11],
        subdivisions=1)
    topology = cage.read(json.dumps(raw)).topology
    _, fans = topology.fans()
    assert tuple(tuple(fans[corner] for corner in face) for face in topology.faces) == (
        (0, 1, 1, 0), (1, 1, 0, 0), (2, 3, 1, 0), (0, 1, 3, 2))
    for passes, vertices, indices in ((1, 16, 96), (2, 64, 384)):
        raw["subdivisions"] = passes
        geometry = baked(raw)
        assert (geometry.vertices, geometry.index_count) == (vertices, indices)
    raw["subdivisions"] = 0
    with pytest.raises(ValueError, match="repeated topological corner in an emitted triangle"):
        baked(raw)

    single = paired_face_recipe([[0, 0, 0]], [[0, 0, 0, 0]], [2, 3, 0, 1], subdivisions=1)
    _, membership = cage.read(json.dumps(single)).topology.fans()
    assert membership == (0, 0, 0, 0)
    assert baked(single).index_count == 24


def test_indexed_cage_rejects_face_with_disjoint_runs_before_subdivision():
    import nw03_compiler as compiler
    import nw06_raster as raster

    raw = paired_face_recipe(
        [[0, 0, 0], [1, 0, 0], [2, 1, 0], [2, 2, 1], [0, 2, 0]],
        [[0, 1, 2, 3, 1, 4], [4, 1, 3, 2, 1, 0], [0, 1, 3], [3, 1, 0], [4, 1, 2], [2, 1, 4]],
        [10, 21, 8, 7, 18, 11, 22, 3, 2, 19, 0, 5, 16, 15, 17, 13, 12, 14, 4, 9, 23, 1, 6, 20],
        subdivisions=0)
    graph = compiler.load_graph(FIXTURE / "smooth.nwgraph")
    for passes in (0, 1, 2):
        raw["subdivisions"] = passes
        graph.nodes["cage"].params["recipe"] = [json.dumps(raw)]
        with pytest.raises(ValueError, match="face 0 repeats a topological fan in disjoint cyclic runs"):
            raster.lower_program(graph, (96, 96))


def test_linked_cage_record_budget_counts_reentry_before_dxc(tmp_path, monkeypatch):
    from shutil import copytree
    import nw03_compiler as compiler
    import nw06_raster as raster
    import nw20_composition as composition
    import nw20_whole_film as whole
    import nwp_package as nwp

    folder = tmp_path / "cage"
    copytree(FIXTURE, folder)
    graph = compiler.load_graph(folder / "smooth.nwgraph")
    spatial = compiler.load_graph(FIXTURE.parent / "raster-spatial/neutral-filter-a.nwgraph")
    recipe = json.loads(spatial.nodes["render"].params["rgb_filter"][0])
    tap = recipe["passes"][0]

    def author_filter(count):
        recipe["passes"] = [dict(tap, weight_code=i % 256) for i in range(count)]
        graph.nodes["render"].params["rgb_filter"] = [json.dumps(recipe)]
        (folder / "smooth.nwgraph").write_text(compiler.emit_semantic_graph_text(graph), encoding="utf-8")
        master = compiler.load_graph(folder / "cage-film.nwgraph")
        film = composition.read(master)
        return master, film, whole.overlay_atlas(film)

    class ReachedDxc(Exception):
        pass

    def stop_at_dxc(*args, **kwargs):
        raise ReachedDxc

    monkeypatch.setattr(compiler, "resolve_dxc", stop_at_dxc)
    options = dict(dxc=None, cache_dir=None, optimization="O2", allow_unpinned_dxc=False, stage=tmp_path)
    overloaded = author_filter(400)
    assert len(raster.lower_program(graph).frame_body) + 1 == 2036
    with pytest.raises(ValueError, match=r"linked indexed bank section FRAM has 4126 records, exceeding 4096"):
        whole.compile_whole(*overloaded, **options)

    legal = author_filter(397)
    assert len(whole.lower_program(*legal, (1920, 1080))[3]) == nwp.MAX_RECORD_COUNT
    with pytest.raises(ReachedDxc):
        whole.compile_whole(*legal, **options)


def structural_model(name, *, graph=None):
    """Use ordinary source lowering; synthetic DXIL only exercises the package readers."""
    from hashlib import sha256
    import nw03_compiler as compiler
    import nw06_raster
    import nw20_composition as composition
    import nw20_whole_film as whole
    import nwp_package as nwp
    from test_nw06_raster_spatial_package import with_capability, STAGES, op
    from test_nw03_package_contract import make_dxil_container

    if name == "two-directionals":
        from test_nw06_raster_lighting import two_directional_document
        graph = two_directional_document()
    elif graph is None:
        graph = compiler.load_graph(FIXTURE / (name + ".nwgraph"))
    kwargs = {}
    if name == "cage-film":
        film = composition.read(graph)
        extent = (1920, 1080)
        lowered = whole.lower_program(graph, film, whole.overlay_atlas(film, extent), extent)
        resources, params, init, frame, selected, generated, _ = lowered
        roots, shader_roots = whole.program_roots(selected), whole.shader_root_ids(init)
        kwargs = {"audio_song": film.score, "flags": nwp.AUDIO_EXTENSION_FLAG}
    else:
        film = lowered = None
        leaf = nw06_raster.lower_program(graph, (96, 96))
        params, resources, init, roots = leaf.parameters, leaf.resources, leaf.initialization, leaf.roots
        frame = [*leaf.frame_body, op("frame.present", ("resource_ref", 2))]
        generated = [role.generated for role in leaf.shaders]
        shader_roots = {role.shader_id: role.root_signature_id for role in leaf.shaders}
    shaders = [nwp.ShaderRecord(i, s.entry_point, s.target, make_dxil_container(shader_type=STAGES[s.target]),
                                shader_roots[i], s.family, *s.thread_group) for i, s in enumerate(generated, 1)]
    model = nwp.NwpPackage(capability=nwp.CapabilityRecord(compiler_fingerprint="sha256:v1:" + sha256(name.encode()).hexdigest()),
                           resources=list(resources), parameters=list(params), initialization=list(init), frame=list(frame),
                           root_signatures=list(roots), shaders=shaders, **kwargs)
    return with_capability(model), graph, film, lowered


def test_source_ordered_cage_normal_entrypoint_and_reader_roundtrip(native_reader, tmp_path):
    import subprocess

    import nw03_compiler as compiler
    import nwp_package as nwp
    from nw08_editor import GraphEditorSession
    from nwp_raster_cage import INDEX_TYPE

    graph = compiler.load_graph(FIXTURE / "smooth.nwgraph")
    node = graph.nodes["cage"]
    raw = ordered_recipe(json.loads(node.params["recipe"][0]))
    raw["subdivisions"] = 1
    node.version = "2.0.0"
    node.params["recipe"] = [json.dumps(raw, separators=(",", ":"))]
    graph_file = tmp_path / "ordered-cage.nwgraph"
    graph_file.write_text(compiler.emit_semantic_graph_text(graph))
    session = GraphEditorSession.open(graph_file)
    model, _, _, _ = structural_model("ordered-cage", graph=session.document)
    index, = (parameter.value for parameter in model.parameters if parameter.type == INDEX_TYPE)
    assert index == cage.bake(node.params["recipe"][0], version=2).index_bytes
    original = nwp.encode_package(model)
    source, result = tmp_path / "ordered.nwp", tmp_path / "roundtrip.nwp"
    source.write_bytes(original)
    assert nwp.encode_package(nwp.decode_package(original, allow_dev=True)) == original
    subprocess.run([native_reader, source, result, "roundtrip"], check=True, capture_output=True, timeout=10)
    assert result.read_bytes() == original


def test_ordinary_direct_and_linked_cage_bank_roundtrip(native_reader, tmp_path):
    import nwp_raster
    import nwp_raster_cage as wire
    from release_sample_delivery import raster_program_rows
    from test_nw06_raster_spatial_package import roundtrip

    direct, _, _, _ = structural_model("smooth")
    linked, graph, film, lowered = structural_model("cage-film")
    directional, _, _, _ = structural_model("two-directionals")
    for model in (direct, linked, directional):
        roundtrip(native_reader, tmp_path, model)
    proof = nwp_raster.parse_ownership(linked)
    assert len(proof.banks) == 2 and len(proof.body_spans) == 3
    rows = raster_program_rows(graph, film, linked, lowered)
    owners = sorted({tuple(index for index, _ in rows[slot - 1]["occurrences"])
                     for bank in proof.banks for slot in bank.shaders})
    assert owners == [(0, 2), (1,)]
    expected = {p.type: p.value for p in direct.parameters if p.type in wire.TYPES}
    for kind, raw in expected.items():
        records = [p for p in linked.parameters if p.type == kind]
        assert len(records) == 2 and records[0].value == raw
        assert records[0].parameter_id != records[1].parameter_id
    assert not any(shader.entry_point == "RasterSectionCS" for shader in linked.shaders)


def test_typed_bank_and_source_reject_independent_donors(native_reader, tmp_path, monkeypatch):
    from dataclasses import replace
    import nwp_package as nwp
    import nwp_raster_cage as wire
    import nwp_raster_grouped as grouped
    from release_sample_delivery import raster_program_rows
    from test_nw06_raster_spatial_package import operand, reject

    direct, _, _, _ = structural_model("smooth")
    linked, graph, film, lowered = structural_model("cage-film")
    vertex = next(p for p in direct.parameters if p.type == wire.VERTEX_TYPE)
    index = next(p for p in direct.parameters if p.type == wire.INDEX_TYPE)
    table = next(p for p in direct.parameters if p.type == grouped.CAGE_TYPE)

    def parameter(model, old, updated):
        return replace(model, parameters=[updated if p == old else p for p in model.parameters])

    tests = []
    for bits, offset in ((0x7f800000, 0), (0x80000000, 4), (0x00000001, 8), (0x42a00000, 0),
                         (0x42400000, 24), (0x40000000, 12)):
        changed = bytearray(vertex.value)
        struct.pack_into("<I", changed, offset, bits)
        tests.append(parameter(direct, vertex, replace(vertex, value=bytes(changed))))
    changed = bytearray(index.value)
    struct.pack_into("<I", changed, 0, len(vertex.value)//32)
    tests.append(parameter(direct, index, replace(index, value=bytes(changed))))
    tests.append(parameter(direct, table, replace(table, type=grouped.TYPE)))
    uploaded = next(i for i, op in enumerate(direct.initialization) if op.opcode == "init.upload_resource"
                    and op.operands[0].value == vertex.parameter_id)
    init = direct.initialization.copy()
    del init[uploaded]
    tests.append(replace(direct, initialization=init))
    init = direct.initialization.copy()
    init.insert(uploaded, init[uploaded])
    tests.append(replace(direct, initialization=init))
    render = direct.frame.copy()
    binds = [i for i, op in enumerate(render) if op.opcode == "frame.set_indexed_mesh"]
    render[binds[1]] = render[binds[0]]
    tests.append(replace(direct, frame=render))
    uploads = [i for i, op in enumerate(linked.initialization) if op.opcode == "init.upload_resource"]
    vertices = [p.parameter_id for p in linked.parameters if p.type == wire.VERTEX_TYPE]
    init = linked.initialization.copy()
    at = next(i for i in uploads if init[i].operands[0].value == vertices[0])
    init[at] = operand(init[at], 0, vertices[1])
    tests.append(replace(linked, initialization=init))
    for number, changed_model in enumerate(tests):
        reject(native_reader, tmp_path, changed_model, monkeypatch, number)

    # These bytes still describe valid geometry. Only source regeneration can reject them.
    for p in [next(p for p in linked.parameters if p.type == kind) for kind in (wire.VERTEX_TYPE, wire.INDEX_TYPE)]:
        donor = bytearray(p.value)
        if p.type == wire.VERTEX_TYPE:
            index_of_lane = next(i for i, (word,) in enumerate(struct.iter_unpack("<I", donor))
                                 if i % 8 < 3 and word & 0x7fffffff)
            bits, = struct.unpack_from("<I", donor, 4 * index_of_lane)
            struct.pack_into("<I", donor, 4 * index_of_lane, bits - 1)
        else:
            donor[:4], donor[4:8] = donor[4:8], donor[:4]
        changed_model = parameter(linked, p, replace(p, value=bytes(donor)))
        assert nwp.encode_package(changed_model)
        with pytest.raises(ValueError, match="disagrees with source"):
            raster_program_rows(graph, film, changed_model, lowered)


def test_cage_recipe_edit_save_reopen_changes_only_authored_mesh(tmp_path):
    import nw06_raster
    from nw08_editor import GraphEditorSession
    import nwp_raster_cage as wire

    session = GraphEditorSession.open(FIXTURE / "smooth.nwgraph")
    original = session.semantic_digest
    before = nw06_raster.lower_program(session.document)
    authored = json.loads(session.node("cage").params["recipe"][0])
    authored["positions"][4][2] = -.75
    changed = session.set_parameter("cage", "recipe", [json.dumps(authored)])
    assert changed.valid and changed.semantic_digest != original
    reopened = GraphEditorSession.open(session.save(tmp_path / "cage.nwgraph"))
    after = nw06_raster.lower_program(reopened.document)
    assert reopened.semantic_digest == changed.semantic_digest
    assert (before.resources, before.shaders, before.frame_body, before.initialization) == (
        after.resources, after.shaders, after.frame_body, after.initialization)
    assert [a.type for a, b in zip(before.parameters, after.parameters, strict=True) if a.value != b.value] == [wire.VERTEX_TYPE]
    assert session.undo().semantic_digest == original
