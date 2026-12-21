"""Neutral Render11 ownership, source operations and logical-store controls."""

from copy import deepcopy
from dataclasses import replace
import json
import struct
from types import SimpleNamespace

import pytest

from test_nw06_raster_ordered_source import _source_document
from test_nw06_raster_package import encode_invalid
from test_nw06_raster_spatial_package import linked_model, native_reader, reject, roundtrip

import nw03_compiler as compiler
import nw06_export as export
import nw06_raster as raster
import nw06_raster_hierarchy_post as post
import nw06_raster_hierarchy_catalog as catalog
import nwp_package as nwp
import nwp_raster as parser
import nwp_raster_hierarchy as wire


def curve(base=(0, 0, 0), end=(0, 0, 0), tension=0, continuity=0):
    return dict(version=1, tension_q16=tension, continuity_q16=continuity,
                base_q16=list(base), keys=[[0, [0, 0, 0]], [65536, list(end)]])


def hierarchy_document():
    document = _source_document()
    keep = {"cage0", "cage1", "cage_gpu0", "cage_gpu1", "light0", "light1", "camera", "render", "screen"}
    keep.update(name for name in document.nodes if name.startswith(("material0_", "material1_", "material3_")))
    document.nodes = {name: node for name, node in document.nodes.items() if name in keep}

    def add(name, operator, version, *, residency, params=None, inputs=None, frequency="initialization"):
        params = {name: list(map(str, value)) if isinstance(value, tuple) else [str(value)] for name, value in (params or {}).items()}
        document.nodes[name] = compiler.GraphNode(name, operator, version, frequency, residency, params, inputs or {})
        return name, "out"

    stage = dict(scale=[1, 1, 1], rotation_turns=[0, 0, 0], translation=[0, 0, 0])
    common = add("common", "nw.scene.affine", "7.0.0", residency="cpu", params={"transforms": json.dumps(dict(stages=[stage]))})
    rotor = add("rotor", "nw.scene.affine", "7.0.0", residency="cpu", inputs={"parent": common},
                params={"transforms": json.dumps(dict(stages=[stage], rotation_curve=curve(end=(0, 4096, 0), tension=-8192, continuity=2048)))})
    bank = add("repeat", "nw.scene.repeated_affine", "2.0.0", residency="cpu", params={"recipe": json.dumps(dict(
        steps=[dict(copies=4, stage={**stage, "translation": [.25, 0, 0]})]))})
    ports = {}
    for i in range(4):
        inputs = {"parent": rotor if i < 3 else common}
        if i == 1: inputs["bank"] = bank
        owner = add(f"local{i}", "nw.scene.affine", "7.0.0", residency="cpu", inputs=inputs,
                    params={"transforms": json.dumps(dict(stages=[stage]))})
        ports[f"scene_{i}"] = add(f"instances{i}", "nw.residency.generate_instances", "1.0.0", residency="gpu", inputs={"scene": owner})
    recipe = json.loads(document.nodes["cage1"].params["recipe"][0])
    recipe.update(version=3, post_scale_q16=[-65536, 32768, 65536])
    owner = add("cage2", "nw.mesh.indexed_cage", "3.0.0", residency="logical", params={"recipe": json.dumps(recipe)})
    mesh2 = add("cage_gpu2", "nw.residency.generate_mesh", "1.0.0", residency="gpu", inputs={"mesh": owner})
    # One explicit immutable owner is used by two material records.
    document.nodes["material1_pass0"].inputs["texture"] = document.nodes["material0_pass0"].inputs["texture"]
    del document.nodes["material1_pass0_texture"], document.nodes["material1_pass0_image"]
    texture = document.nodes["material3_pass1_texture"]
    raw = json.loads(texture.params["recipe"][0])
    raw.update(version=4, base=dict(type="gradient_noise2d", algorithm="genthree_absolute_gamma1_v1", frequency=1,
               octaves=2, fadeoff_q16=32768, seed=7, amplitude_q16=98304, low_rgba8=[0, 4, 8, 255], high_rgba8=[220, 100, 40, 255]))
    texture.version = "4.0.0"; texture.params["recipe"] = [json.dumps(raw)]
    camera = document.nodes["camera"]
    raw = json.loads(camera.params["recipe"][0])
    raw.pop("position_base"); raw.pop("euler_base")
    raw.update(position=curve(base=(0, 0, -6*65536)), euler_radians=curve())
    camera.version = "4.0.0"; camera.params["recipe"] = [json.dumps(raw)]
    point = add("point", "nw.light.point", "3.0.0", residency="cpu", frequency="frame", params=dict(
        position=(6, 4, 3), range=32, diffuse=(.75, .125, .25), ambient=(0, 0, 0), specular=(1, 1, 1),
        amplitude=.5, attenuation=(1, 0, 0), mask=1))
    document.nodes["light0"].params["color"] = ["0.625", "0.09375", "0.265625"]
    document.nodes["light1"].params["color"] = ["0.625", "0.5625", "0.49609375"]
    settings = dict(version=4, pool_extent=[8, 4], seed_gain_code=256,
                    passes=[dict(kind="quarter", axis="x", offsets_q2=[-10, -2, 6, 14], weight_code=64)],
                    subtract_rgb8=[17, 7, 29], tint_gain_code=340, merge="smooth")
    layers = dict(version=3, layers=[dict(blend="add", rect_q16=[18, 18, 65536, 65536], color=curve(end=(256, 128, -128))),
                                   dict(blend="multiply", rect_q16=[18, 18, 65536, 65536], color=curve(base=(32768,)*3))])
    render = document.nodes["render"]
    render.version = "11.0.0"
    render.params.update(rgb_filter=[json.dumps(settings)], screen_layers=[json.dumps(layers)],
                         draw_groups=[json.dumps(dict(version=1, prototype_ids=[0, 1, 1, 2]))])
    render.inputs = {"camera": ("camera", "out"), "mesh_0": ("cage_gpu0", "out"), "mesh_1": ("cage_gpu1", "out"), "mesh_2": mesh2,
                     "material_0": ("material0_pass1", "out"), "material_1": ("material1_pass1", "out"), "material_2": ("material3_pass1", "out"),
                     "light_0": ("light0", "out"), "light_1": ("light1", "out"), "light_2": point, **ports}
    return document


def structural_model(document=None):
    document = hierarchy_document() if document is None else document
    leaf = raster.lower_program(document)
    stage = {"cs_6_0": 5, "vs_6_0": 1, "ps_6_0": 0}
    rows = [dict(shader_id=row.shader_id, entry_point=g.entry_point, target=g.target, family=g.family,
                 hlsl_sha256=g.hlsl_sha256, blob=export._test_dxil_container(stage[g.target]))
            for row in leaf.shaders for g in (row.generated,)]
    return raster.build_package(document, rows, None, semantic_digest="structure-only", allow_test_payloads=True)


@pytest.mark.parametrize(("copies", "message"), [
    pytest.param(32, "expanded hierarchy scene/stage/placement capacity", id="placement-limit"),
    pytest.param(29, "hierarchy role/root/resource/binding capacity", id="binding-limit"),
])
def test_hierarchy_public_parser_refuses_aggregate_counts_before_bake(monkeypatch, copies, message):
    import nw06_indexed_cage as cage
    document = hierarchy_document()
    raw = json.loads(document.nodes["repeat"].params["recipe"][0])
    raw["steps"][0]["copies"] = copies
    document.nodes["repeat"].params["recipe"] = [json.dumps(raw)]
    def forbidden(*args, **kwargs):
        raise AssertionError("public standalone admission must reject aggregate counts before cage refinement")
    monkeypatch.setattr(cage, "bake", forbidden)
    parsed, issues = compiler.parse_graph_text(compiler.emit_semantic_graph_text(document))
    assert parsed is not None and len(issues) == 1
    assert issues[0]["code"] == "invalid_raster_source" and message in issues[0]["message"]


def test_hierarchy_public_parser_keeps_single_geometry_and_full_path_admission(monkeypatch):
    import nw06_indexed_cage as cage
    original, baked = cage.bake, []
    def observed(recipe, *, version):
        mesh = original(recipe, version=version)
        baked.append((recipe, version, mesh))
        return mesh
    monkeypatch.setattr(cage, "bake", observed)
    document = hierarchy_document()
    parsed, issues = compiler.parse_graph_text(compiler.emit_semantic_graph_text(document))
    assert parsed is not None and not issues
    assert [(recipe, version) for recipe, version, _ in baked] == [
        (document.nodes[f"cage{i}"].params["recipe"][0], version)
        for i, version in enumerate((2, 2, 3))]
    # Acceptance still needs real geometry/path admission. A lamp coincident
    # with a received vertex must fail even though all prospective counts fit.
    vertex = struct.unpack_from("<3f", baked[0][2].vertex_bytes)
    parsed.nodes["point"].params["position"] = [str(x) for x in vertex]
    baked.clear()
    _, issues = compiler.parse_graph_text(compiler.emit_semantic_graph_text(parsed))
    assert len(baked) == 3 and len(issues) == 1
    assert issues[0]["code"] == "invalid_raster_source" and "point light" in issues[0]["message"]
    assert "outward cover" in issues[0]["message"]
    # Render10 retains ordinary full admission and its two cage owners.
    baked.clear()
    legacy, issues = compiler.parse_graph_text(compiler.emit_semantic_graph_text(_source_document()))
    assert legacy is not None and not issues and len(baked) == 2


def test_hierarchy_catalog_reserves_all_roles_and_unique_banks_before_preparation(monkeypatch):
    import nw06_indexed_cage as cage
    first, second, legacy = hierarchy_document(), hierarchy_document(), _source_document()
    settings = json.loads(second.nodes["render"].params["rgb_filter"][0])
    settings["merge"] = "add"
    second.nodes["render"].params["rgb_filter"] = [json.dumps(settings)]
    texts = [compiler.emit_semantic_graph_text(doc) for doc in (first, second, first, legacy)]
    film = SimpleNamespace(clips=[SimpleNamespace(graph=text) for text in texts])
    def forbidden(*args, **kwargs):
        raise AssertionError("prospective catalog must not bake geometry")
    monkeypatch.setattr(cage, "bake", forbidden)
    plan = catalog.make_plan(film, {0: first, 1: second, 2: first, 3: legacy}, (1920,1080))
    assert [row.family for row in plan.rows] == ["hierarchy_rpt7", "hierarchy_rpt7", "legacy_raster", "master_compositor"]
    assert plan.rows[0].occurrences == (0,2)
    assert plan.owners[0] == plan.owners[2]
    assert plan.reserved_roles == 2*63 + catalog.LEGACY_RASTER_QUOTA[1] + 1
    assert plan.reserved_bytes < catalog.MASTER_SOURCE_LIMIT
    assert catalog.make_plan(SimpleNamespace(clips=[]), {0:legacy}, (1920,1080)) is None


def test_hierarchy_catalog_refuses_complete_overbooking_before_any_bake(monkeypatch):
    import nw06_indexed_cage as cage
    first, legacy = hierarchy_document(), _source_document()
    text = compiler.emit_semantic_graph_text(legacy)
    clips = [SimpleNamespace(graph=compiler.emit_semantic_graph_text(first))]
    clips += [SimpleNamespace(graph=text+f"# distinct authored owner {i}\n") for i in range(17)]
    def forbidden(*args, **kwargs):
        raise AssertionError("no child may prepare before the complete catalog fits")
    monkeypatch.setattr(cage, "bake", forbidden)
    with pytest.raises(compiler.CompilerError, match="prospective source reservation exceeds"):
        catalog.make_plan(SimpleNamespace(clips=clips), {0:first, **{i:legacy for i in range(1,18)}}, (3840,2160))


def test_hierarchy_catalog_counts_duplicate_and_nonprimary_roles_before_append():
    def planned(limit, roles):
        return catalog.CatalogPlan((1920,1080), (catalog.Reservation(0,"legacy_sdf","",limit,roles,(0,)),), {0:0})
    make = lambda name, text: compiler.GeneratedShader(name,name,"cs_6_0","neutral",text,(),name,())
    # Three ordinary entry points all own the same source string. Counting only
    # CSMain or discounting shared text would incorrectly admit this catalog.
    plan = planned(256*1024, 32)
    with plan.preparing(0):
        rows = [make(name,"x"*(100*1024)) for name in ("CSMain","FilmPrepare","FilmRefit")]
    with pytest.raises(compiler.CompilerError, match="source bytes above"):
        plan.accept(0,rows)
    assert not plan.accepted and plan.actual_bytes == 0
    limit = catalog.LEGACY_RASTER_QUOTA[0]
    plan = planned(limit,2)
    with plan.preparing(0): rows = [make("RasterVS","x"*limit)]
    plan.accept(0,rows)
    assert plan.actual_bytes == limit
    rejected = planned(limit,2)
    with rejected.preparing(0): rows = [make("RasterVS","x"*(limit+1))]
    with pytest.raises(compiler.CompilerError, match="source bytes above"):
        rejected.accept(0,rows)
    assert not rejected.accepted
    count = planned(limit,2)
    with count.preparing(0): rows = [make(name,"x") for name in ("VS","PS","post")]
    with pytest.raises(compiler.CompilerError, match="roles above"):
        count.accept(0,rows)


def test_hierarchy_transient_source_budget_counts_intermediate_copies_and_resets():
    make = lambda text: compiler.GeneratedShader("role","entry","cs_6_0","neutral",text,(),"node",())
    with compiler.generated_source_budget(64,"neutral active leaf") as receipt:
        first = make("é"*16)
        second = replace(first,entry_point="second")
        assert receipt["bytes"] == 64 and receipt["roles"] == 2
        with pytest.raises(compiler.CompilerError, match="transient source construction"):
            replace(second,entry_point="third")
    assert make("x"*65).hlsl == "x"*65  # Legacy callers outside the opt-in scope.


def _catalog_master(directory, texts):
    directory.mkdir()
    lines = ["nwgraph 1", f"profile {nwp.COMMON_PROFILE_ID} {nwp.COMMON_REQUIREMENTS_DIGEST}",
             "node clock nw.film.clock@1.0.0 frequency=initialization residency=logical",
             "node clips nw.film.clip_begin@1.0.0 frequency=initialization residency=logical"]
    previous = "clips"
    for i, text in enumerate(texts):
        (directory/f"child{i}.nwgraph").write_text(text)
        lines += [f"node clip{i} nw.film.clip@1.0.0 frequency=initialization residency=logical",
                  f'  param production "child{i}.nwgraph"', f'  param label "neutral source {i}"',
                  "  param local_start 0", "  param duration 4800", f"  input previous {previous}.out"]
        previous = f"clip{i}"
    # Both controls stop at/before the first child reader. An absent score is
    # intentional: it must never be reached to reject catalog overbooking.
    lines += ["node titles nw.film.title_begin@1.0.0 frequency=initialization residency=logical",
              "node score nw.film.score@1.0.0 frequency=initialization residency=logical",
              '  param source "unread.song.json"', '  param sha256 "'+'0'*64+'"',
              "node sequence nw.film.compose@1.0.0 frequency=initialization residency=logical",
              f"  input clips {previous}.out", "  input titles titles.out", "  input clock clock.out", "  input score score.out"]
    path = directory/"master.nwgraph"
    path.write_text("\n".join(lines)+"\n")
    return compiler.load_graph(path)


def test_hierarchy_composition_reserves_later_rpt7_before_first_legacy_reader(monkeypatch, tmp_path):
    import nw20_composition as composition
    first, later = _source_document(), hierarchy_document()
    for document in (first,later):
        document.settings.update(nw06_output_width="1920",nw06_output_height="1080")
    a,b = map(compiler.emit_semantic_graph_text,(first,later))
    receipts = []
    class FirstReaderReached(RuntimeError): pass
    def receiver(document):
        assert receipts and receipts[0]["actual_roles"] == 0
        assert receipts[0]["banks"][0]["occurrences"] == [0,2]
        assert [row["family"] for row in receipts[0]["banks"]] == ["legacy_raster","hierarchy_rpt7","master_compositor"]
        raise FirstReaderReached
    monkeypatch.setattr(raster,"read",receiver)
    document = _catalog_master(tmp_path/"mixed",(a,b,a))
    with pytest.raises(FirstReaderReached): composition.read(document,observe_budget=receipts.append)
    receipts.clear()
    def legacy_receiver(document):
        assert not receipts
        raise FirstReaderReached
    monkeypatch.setattr(raster,"read",legacy_receiver)
    document = _catalog_master(tmp_path/"legacy",(a,))
    with pytest.raises(FirstReaderReached): composition.read(document,observe_budget=receipts.append)


def test_hierarchy_composition_refuses_overbooking_before_any_child_reader(monkeypatch, tmp_path):
    import nw20_composition as composition
    first, later = _source_document(), hierarchy_document()
    for document in (first,later):
        document.settings.update(nw06_output_width="1920",nw06_output_height="1080")
    a,b = map(compiler.emit_semantic_graph_text,(first,later))
    document = _catalog_master(tmp_path/"overbooked",tuple(a+f"# unique owner {i}\n" for i in range(17))+(b,))
    def forbidden(*args, **kwargs):
        raise AssertionError("public composition preflight must precede every raster reader")
    monkeypatch.setattr(raster,"read",forbidden)
    with pytest.raises(compiler.CompilerError, match="prospective role reservation exceeds"):
        composition.read(document)


def test_hierarchy_scene_has_fourteen_ordered_draws_and_private_placement_owners():
    document = hierarchy_document()
    scene = raster.read(document)
    assert not compiler.validate_graph_document(document)
    assert [b.count for b in scene.banks] == [1, 4, 1, 1]
    assert scene.prototype_versions == (2, 2, 3)
    assert scene.images == ((0, 1), (0, 2), (3, 4))
    assert [kind for kind, _ in scene.lights] == ["directional", "directional", "point"]
    assert scene.forecast["resources"] == 29 and scene.forecast["draws"] == 14
    leaf = raster.lower_program(document)
    table = wire.decode(next(p.value for p in leaf.parameters if p.type == wire.TYPE))
    assert len(table.header) == 36 and table.header[32:] == (4, 3, 0, 0)
    assert len(table.draws) == 14 and len({d.arguments for d in table.draws}) == 7
    assert [(d.first_instance, d.instance_count) for d in table.draws[2:10:2]] == [(i, 1) for i in range(4)]
    vs = [r.generated.hlsl for r in leaf.shaders if r.generated.entry_point == "RasterVS"]
    assert "normal=FiniteUnit(normal);" in vs[0] and "normal=FiniteUnit(normal);" not in vs[1]
    assert vs[0].index("Local0(viewPhase,world,normal);") < vs[0].index("ApplyBank(input.instanceID,world,normal);") < vs[0].index("Local1(viewPhase,world,normal);")
    output = leaf.shaders[-1].generated.hlsl
    assert "RptNormalizedCode[code.x]" in output and "code=(code*layer+127u)/255u;" in output
    assert len(leaf.shaders) == scene.forecast["roles"]


def test_hierarchy_rejects_noncanonical_dense_ports_cycles_and_unbounded_operands():
    cases = []
    bad = hierarchy_document(); bad.nodes["render"].inputs["mesh_3"] = bad.nodes["render"].inputs.pop("mesh_2"); cases.append((bad, "dense canonical"))
    bad = hierarchy_document(); bad.nodes["common"].inputs["parent"] = ("rotor", "out"); cases.append((bad, "cycle"))
    bad = hierarchy_document(); bad.nodes["render"].inputs["light_2"] = ("light0", "out"); cases.append((bad, "distinct"))
    bad = hierarchy_document(); raw = json.loads(bad.nodes["repeat"].params["recipe"][0]); raw["steps"][0]["copies"] = 33
    bad.nodes["repeat"].params["recipe"] = [json.dumps(raw)]; cases.append((bad, "integer"))
    bad = hierarchy_document(); raw = json.loads(bad.nodes["rotor"].params["transforms"][0]); raw["rotation_curve"]["base_q16"][0] = 1
    bad.nodes["rotor"].params["transforms"] = [json.dumps(raw)]; cases.append((bad, "curve base"))
    for document, reason in cases:
        with pytest.raises(ValueError, match=reason): raster.read(document)


def test_hierarchy_presentation_domain_and_layer_stores_keep_quantized_boundaries():
    for extent, expected in (((1920, 1080), 24300), ((2560, 1440), 2700), ((3840, 2160), 24300)):
        viewport, denominator = wire.output_domain(*extent, (4, 3), (128, 64))
        assert denominator[2] == expected
        assert post.layer_edges((18, 18, 65536, 65536), *viewport[2:])[:2] == {
            (1920, 1080): (0, 0), (2560, 1440): (1, 0), (3840, 2160): (1, 1)}[extent]
    with pytest.raises(parser.RasterError, match="denominator"):
        wire.output_domain(3839, 2159, (3839, 2159), (128, 64))
    # A logical RGB8 multiply rounds each covered layer before any downstream
    # float compositor: code 1 * code 128 remains code 1, normalized to 1/255.
    assert (1*128+127)//255 == 1
    assert post.layer_edges((18, 18, 65536, 65536), 1920, 1440) == (1, 0, 1920, 1440)
    source = post.output(raster.read(hierarchy_document()))
    assert source.index("code[c]=RptQ8(") < source.index("code=min(255u,code+layer)") < source.index("code=(code*layer+127u)/255u")


def test_hierarchy_point_cover_uses_curved_vertex_paths_and_rejects_a_coincident_lamp():
    document = hierarchy_document()
    document.nodes["point"].params["position"] = ["0", "0", "0"]
    scene = raster.read(document)
    assert all(row[3] is not None and row[3] >= 2**-8 for row in scene.admission)
    assert any(row[4] == 64 for row in scene.admission)
    vertex = struct.unpack_from("<3f", scene.prototypes[0].vertex_bytes)
    document.nodes["point"].params["position"] = [str(x) for x in vertex]
    with pytest.raises(ValueError, match="point light.*outward cover"):
        raster.read(document)


def test_hierarchy_both_readers_require_revision_two_aspect_and_complete_owned_banks(native_reader, tmp_path, monkeypatch):
    model = structural_model()
    roundtrip(native_reader, tmp_path, model)
    table = next(p for p in model.parameters if p.type == wire.TYPE)
    decoded = wire.decode(table.value)
    bank, = parser.parse_ownership(model).banks
    assert (bank.width, bank.height) == (96, 64)
    cases = []
    for offset, value in ((4, 1), (33*4, 6), (34*4, 1), (decoded.header[31]+4, decoded.draws[2].arguments)):
        payload = bytearray(table.value); struct.pack_into("<I", payload, offset, value)
        cases.append(replace(model, parameters=[replace(p, value=bytes(payload)) if p == table else p for p in model.parameters]))
    for i, changed in enumerate(cases):
        with pytest.raises(nwp.PackageValidationError): nwp.decode_package(encode_invalid(changed, monkeypatch), allow_dev=True)
        reject(native_reader, tmp_path, changed, monkeypatch, i)


def test_hierarchy_linker_preserves_reentry_and_standard_profile_admission(native_reader, tmp_path):
    for width, height in ((1920, 1080), (2560, 1440), (3840, 2160)):
        directory = tmp_path / f"{width}x{height}"
        directory.mkdir()
        first, second = hierarchy_document(), hierarchy_document()
        # A is one source-clock leaf reentered at a later effective local Tick.
        # Its absolute source origin stays zero; B starts at master tick 4800.
        first.nodes["render"].params["duration_ticks"] = ["14400"]
        camera = json.loads(first.nodes["camera"].params["recipe"][0])
        camera["windows"][0].update(local_end=14400, cut_end_q16=3*65536)
        first.nodes["camera"].params["recipe"] = [json.dumps(camera)]
        camera = json.loads(second.nodes["camera"].params["recipe"][0])
        camera["windows"][0].update(master_begin=4800, cut_begin_q16=65536, cut_end_q16=2*65536)
        second.nodes["camera"].params["recipe"] = [json.dumps(camera)]
        value = json.loads(second.nodes["render"].params["rgb_filter"][0]); value["merge"] = "add"
        second.nodes["render"].params["rgb_filter"] = [json.dumps(value)]
        model = linked_model(directory, (width, height), children=(first, second), local_starts=(0, 0, 9600))
        roundtrip(native_reader, directory, model)
        tables = [wire.decode(p.value) for p in model.parameters if p.type == wire.TYPE]
        assert len(tables) == 2
        assert all(t.header[13:15] == (width, height) and t.header[32:34] == (4, 3) for t in tables)
        assert not tables[0].resource_ids.intersection(tables[1].resource_ids)-set(tables[0].header[19:21])
        proof = parser.parse_ownership(model)
        assert len(proof.banks) == 2 and len(proof.body_spans) == 3


def test_hierarchy_skinned_package_reader_and_resource_plan(native_reader, tmp_path, monkeypatch):
    from test_nw06_raster_skin import bad_models, chain_model, structural_models, with_scalar

    for i, model in enumerate((*structural_models(tmp_path), chain_model())):
        roundtrip(native_reader, tmp_path, model)
        if i == 0:
            roundtrip(native_reader, tmp_path, with_scalar(model))
        for name, bad in bad_models(model):
            code = "package_resource_binding_contract" if name == "wrong_slot" else "package_raster_schedule"
            reject(native_reader, tmp_path, bad, monkeypatch, name, codes=(code,))


@pytest.mark.parametrize("glare", [None, True])
def test_mixed_plain_v1_compaction_only_on_complete_overflow(monkeypatch, glare):
    import nw06_indexed_cage as cage
    monkeypatch.setattr(cage, "bake", lambda *a, **kw: pytest.fail("unexpected bake"))
    plain = SimpleNamespace(operator_id="nw.render.raster_passes", version="1.0.0")
    legacy = SimpleNamespace(nodes={"render": plain})
    docs = {0: legacy, 1: hierarchy_document(), 2: legacy, 3: _source_document()}
    film = SimpleNamespace(clips=[SimpleNamespace(graph=s) for s in "ABAC"], glare=glare)
    profiles = [(1920, 1080), (2560, 1440), (3840, 2160)]
    normal = catalog.make_plan(film, docs, profiles[0])
    full = normal.reserved_bytes
    compact_total = full - (catalog.MIB - catalog.PLAIN_V1_LIMIT)
    prefix = full - catalog.COMPOSITOR_QUOTA[0]
    if glare:
        prefix -= normal.rows[-2].source_bytes
    for limit in (full, full - 1, prefix, compact_total):
        monkeypatch.setattr(catalog, "MASTER_SOURCE_LIMIT", limit)
        plans = [catalog.make_plan(film, docs, extent) for extent in profiles]
        for plan in plans:
            assert plan.rows == plans[0].rows and plan.owners == normal.owners
            assert plan.rows[0].occurrences == (0, 2)
            assert plan.rows[1:] == normal.rows[1:]
            assert plan.reserved_bytes == (full if limit == full else compact_total)
            assert plan.rows[0].source_bytes == (catalog.MIB if limit == full else catalog.PLAIN_V1_LIMIT)
    with plan.preparing(0):
        role = compiler.GeneratedShader("VS", "VS", "vs_6_0", "neutral",
                                        "x" * (catalog.PLAIN_V1_LIMIT + 1), (), "VS", ())
    with pytest.raises(compiler.CompilerError, match="source bytes above"):
        plan.accept(0, [role])
    assert not plan.accepted
    monkeypatch.setattr(catalog, "MASTER_SOURCE_LIMIT", compact_total - 1)
    reduced = catalog.make_plan(film, docs, profiles[0])
    assert reduced.rows[0].source_bytes == catalog.PLAIN_V1_LIMIT - 1
    assert reduced.rows[1:] == normal.rows[1:]

    # A and D are independent plain owners. Repeated A, the fixed raster
    # peer C and two occurrences of the same SDF must not dilute their shares.
    mixed = SimpleNamespace(clips=[SimpleNamespace(graph=s) for s in "ABACDSS"], glare=glare)
    peers = {**docs, 4: legacy}
    fixed = full - catalog.MIB + 2 * catalog.LEGACY_SDF_QUOTA[0]
    for remaining in (2, 129):
        monkeypatch.setattr(catalog, "MASTER_SOURCE_LIMIT", fixed + remaining)
        plans = [catalog.make_plan(mixed, peers, extent) for extent in profiles]
        share = remaining // 2
        for plan in plans:
            assert plan.rows == plans[0].rows and plan.owners == plans[0].owners
            assert plan.reserved_bytes == fixed + 2 * share
            assert plan.reservation(0).occurrences == (0, 2)
            assert plan.reservation(0).source_bytes == plan.reservation(4).source_bytes == share
            assert plan.reservation(3) == normal.reservation(3)
            assert plan.owners[5] != plan.owners[6]
    for extra in (0, 1):
        plan = catalog.make_plan(mixed, peers, profiles[0])
        for owner, size in ((0, 1), (4, share + extra)):
            with plan.preparing(owner):
                role = compiler.GeneratedShader("VS", "VS", "vs_6_0", "neutral",
                                                "x" * size, (), "VS", ())
            if owner == 4 and extra:
                with pytest.raises(compiler.CompilerError, match="source bytes above"):
                    plan.accept(owner, [role])
                assert plan.owners[owner] not in plan.accepted and plan.actual_bytes == 1
            else:
                plan.accept(owner, [role])
                assert plan.accepted[plan.owners[owner]]["source_bytes"] == size
    monkeypatch.setattr(catalog, "MASTER_SOURCE_LIMIT", fixed + 1)
    with pytest.raises(compiler.CompilerError, match="source reservation exceeds"):
        catalog.make_plan(mixed, peers, profiles[0])
    monkeypatch.setattr(catalog, "MASTER_SOURCE_LIMIT", full - 1)
    legacy.nodes["other"] = SimpleNamespace(operator_id=next(iter(export.retained_contract.RENDER_OPERATORS)))
    with pytest.raises(compiler.CompilerError, match="source reservation exceeds"):
        catalog.make_plan(film, docs, profiles[0])


def test_mixed_rgt1_skin_rgt1_ownership(native_reader, tmp_path, monkeypatch):
    """Use a single neutral designated typed leaf, not a retained-only blanket selector."""
    import subprocess
    from dataclasses import replace
    import nwp_retained
    import nwp_raster
    import nwp_raster_skin as skin
    import nw20_whole_film as whole
    from test_nw06_procedural_delivery import document
    from test_nw06_raster_skin import skin_document
    from test_nw06_raster_spatial_package import linked_model, roundtrip
    from test_nw06_raster_package import encode_invalid

    def first_typed(doc, film, atlas, extent):
        assert [c.local_start for c in film.clips] == [0, 4800, 0]
        return whole._lower_raster_program(doc, film, atlas, extent, whole.raster_inputs(film), tripod=0)
    model = linked_model(tmp_path, (1920,1080), children=(document(unit_box=True), skin_document()),
                         local_starts=(0,4800,0), lower=first_typed)
    roundtrip(native_reader, tmp_path, model)
    retained = nwp_retained.parse_ownership(model)
    raster = nwp_raster.parse_ownership(model, retained)
    a, = retained.banks
    b, = raster.banks
    assert a.resources.isdisjoint(b.resources) and a.shaders.isdisjoint(b.shaders)
    assert a.roots.isdisjoint(b.roots)
    first, again = retained.body_spans
    middle, = raster.body_spans
    assert first[1] < middle[0] < middle[1] < again[0]
    assert model.frame[slice(*first)] == model.frame[slice(*again)]
    def referenced(span):
        return {operand.value for cmd in model.frame[slice(*span)] for operand in cmd.operands
                if operand.type == "resource_ref"}
    assert referenced(first) & referenced(middle) == {1, whole.OUTPUT}
    cuts = [model.frame[lo-1] for lo, _ in (first, middle, again)]
    assert all(c.opcode == "frame.select_cue" for c in cuts)
    assert [tuple(x.value for x in c.operands) for c in cuts] == [
        (0,4800,0), (4800,9600,4800), (9600,14400,0)]
    assert [s.entry_point for s in model.shaders if s.family == nwp_raster.SKIN] == list(skin.ENTRIES)
    foreign = next(p for p in model.parameters if p.type == 'retained_procedural_tables_v1')
    actor = next(p for p in model.parameters if p.type == skin.RECIPE)
    # The optional RGT1 semantic decoder is not in legacy curated rosters.
    # Dropping it must not change SKIN admission or copy an RGT1 PARM first.
    import sys
    read_blob = nwp._Reader.bytes
    seen = []
    rgt_limit = nwp_retained.V12_RECIPE_LIMITS[foreign.type]
    def trace_blob(reader, limit=nwp.MAX_BLOB_BYTES):
        if reader.section == nwp.SECTION_PARAMETERS:
            seen.append(limit)
        return read_blob(reader, limit)
    raw = nwp.encode_package(model)
    with monkeypatch.context() as trace:
        trace.setitem(sys.modules, 'nw06_retained_procedural_tables', None)
        trace.setattr(nwp._Reader, 'bytes', trace_blob)
        ds = []
        assert nwp._decode_parameters(nwp._encode_parameters((actor,)), ds) == [actor]
        assert not ds and skin.LIMITS[actor.type] in seen
        accepted, ds = nwp.validate_package_bytes(raw)
        assert not accepted
        assert rgt_limit not in seen
        assert any('typed geometry table decoder is not installed' in d['message'] for d in ds)

    for param, wrong in ((foreign, actor), (actor, foreign)):
        # Change only the claimed type; preserve ID, descriptor, phase, bytes, and package integrity.
        bad = replace(model, parameters=[replace(p, type=wrong.type) if p is param else p
                                         for p in model.parameters])
        crossed = encode_invalid(bad, monkeypatch)
        assert not nwp.validate_package_bytes(crossed)[0]
        path = tmp_path / 'wrong-type.nwp'
        path.write_bytes(crossed)
        output = tmp_path / 'wrong-type-out.nwp'
        run = subprocess.run([str(native_reader), str(path), str(output), 'roundtrip'],
                             capture_output=True, timeout=20)
        assert run.returncode == 3 and not output.exists(), run.stderr

    # Distinguish the wire-size refusal from a later semantic owner refusal.
    # Mutate only the length prefix: no oversized allocation in this control.
    from hashlib import sha256
    from nwp_retained_v12 import recipe_limits
    take = nwp._Reader._take
    for p, limit in ((foreign, recipe_limits()[foreign.type]), (actor, skin.LIMITS[actor.type])):
        record = nwp._encode_parameters((p,))[6:]
        assert raw.count(record) == 1
        length_at = raw.index(record) + len(record) - len(p.value) - 4 - 22 - len(p.timeline_interpolation)
        assert struct.unpack_from('<I', raw, length_at)[0] == len(p.value)
        bad = bytearray(raw)
        struct.pack_into('<I', bad, length_at, limit + 1)
        bad[-nwp.CHECKSUM_SIZE:] = sha256(bad[:-nwp.CHECKSUM_SIZE]).digest()
        def checked_take(reader, size):
            if reader.section == nwp.SECTION_PARAMETERS:
                assert size != limit+1, "attempted PARM payload access before rejecting its size"
            return take(reader, size)
        # The independent neutral-marker prescan takes zero-copy memoryviews;
        # instrument the actual PARM materializer, not that preliminary scan.
        parm = bytearray(nwp._encode_parameters((p,)))
        struct.pack_into('<I', parm, 6 + length_at - raw.index(record), limit + 1)
        diagnostics = []
        with monkeypatch.context() as trace:
            trace.setattr(nwp._Reader, '_take', checked_take)
            assert nwp._decode_parameters(bytes(parm), diagnostics) is None
        assert any(d['code'] == 'package_decode_limit' for d in diagnostics)
        assert not nwp.validate_package_bytes(bytes(bad))[0]
        path.write_bytes(bad)
        run = subprocess.run([str(native_reader), str(path), str(output), 'roundtrip'],
                             capture_output=True, timeout=20)
        assert run.returncode == 3 and b'package_decode_limit' in run.stderr and not output.exists()
