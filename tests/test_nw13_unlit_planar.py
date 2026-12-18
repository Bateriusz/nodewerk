"""Neutral UV/material, primary ownership and paired planar controls."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"tools"), str(ROOT/"tools/ci")]
import film_ordered_planar as planar
import film_unlit_uv as unlit
import nw03_compiler as compiler
import nw08_editor as editor
import nw08_studio as studio
import nw13_film as film

STOCK = ROOT/"fixtures/release-samples/point-shadow/neutral-stock.nwgraph"


def texture(color=(.2, .4, .6), *, octaves=2):
    return dict(seed=29, frequency=4, octaves=octaves, persistence=.5, amplitude=1,
                contrast=1, low=list(color), high=list(color))


def binding():
    return dict(owner=101, objects=["wall"], kind="box_noise",
                uv=dict(units_per_local=1, wraparound=True, transform=[[.5, .25, 0], [-.25, .5, 0]]),
                phase=dict(kind="frozen", value=[.125, .375]), texture=texture())


def document(*, layers=True, animated=False):
    text = STOCK.read_text()
    if layers:
        text = text.replace("input geometry panel.out", "input geometry shapes.out")+"""
node sky_inner nw.geom.sphere@1.0.0 frequency=initialization residency=logical
  param radius 8
node sky_outer nw.geom.sphere@1.0.0 frequency=initialization residency=logical
  param radius 8.125
node sky_shell nw.geom.subtract@1.0.0 frequency=initialization residency=logical
  input a sky_outer.out
  input b sky_inner.out
node shapes nw.geom.library@1.0.0 frequency=initialization residency=logical
  input a panel.out
  input b sky_shell.out
"""
    doc, errors = compiler.parse_graph_text(text)
    assert doc is not None and not errors
    root = doc.nodes["film"]
    scene = json.loads(root.params["scene"][0])
    scene["materials"][0].update(specular=0, metallic=0)
    options = json.loads(root.params["production"][0])
    options["rendering"].update(max_distance=32, shadows=False)
    box = binding()
    if animated:
        box["phase"] = dict(kind="source_noise16", viewport=[.25, .75, 2400], scene_scale=1.5, offsets=[.125, .375])
    options[unlit.KEY] = dict(version=1, materials={"receiver": box})
    if layers:
        scene["materials"].append(dict(id="sky", base_color=[0, 0, 0, 1], specular=0, metallic=0))
        scene["objects"].append(dict(id="sky", geometry="sky_shell", material="sky"))
        options[unlit.KEY]["materials"]["sky"] = dict(owner=202, objects=["sky"], kind="latitude_sky",
            latitude=dict(bottom=[.25, .375, .5], top=[.03125, .0625, .125]),
            horizon=dict(center=.5, width=.125, color=[.25, .25, .25], gain=.5), detail=texture((0, 0, 0), octaves=1))
        options[planar.KEY] = dict(version=1, sky_material="sky", planes=[
            dict(owner=303, instance=0, rank=0, material=404, origin=[-2, -2, 2], u=[4, 0, 0], v=[.125, 4, 0],
                 front=1, blend="add", texture=texture((.125, .25, .375)),
                 glow=dict(center=[.5, .5], radius=[1, 1], plateau=[1, 1], alpha=1, power=1))])
    root.params["scene"] = [json.dumps(scene)]
    root.params["production"] = [json.dumps(options, sort_keys=True, separators=(",", ":"))]
    return doc


def edit(doc, change):
    root = doc.nodes["film"]
    raw = json.loads(root.params["production"][0])
    change(raw)
    root.params["production"] = [json.dumps(raw, sort_keys=True, separators=(",", ":"))]


def admit(doc):
    return film.admit_film(doc, doc.nodes["film"])


def packed(doc):
    (_, recipes, bounds, scene, settings, _), dispatch, report = admit(doc)
    return scene, film.packed_scene(scene, recipes, bounds, settings["rendering"]["epsilon"]), dispatch, report


def combined_document():
    from test_nw13_film_quad_fracture import FIXTURE, ribbon_controls
    doc = document(animated=True)
    original = compiler.load_graph(FIXTURE)
    quad = json.loads(original.nodes["film"].params["production"][0])["quad_fracture"]
    quad["version"] = 2
    group = quad["groups"][0]
    group["motion"].pop("delay")
    group["motion"].update(center=[0, 0, 1], clock=[.25, .75, 2400], clock_stages=[[1.5, 0], [2, .25]])
    group["release"] = dict(kind="towards", target=[0, 0, -1], distance=.125, radius=.25)
    group["placements"] = [dict(kind="grid", tessellation=[2, 1, 2], sides=2, material="solid",
                                uv_position=1, uv=[[1, 1, 1, 0, 0, 0, 0, 0, 0]])]
    root = doc.nodes["film"]
    scene = json.loads(root.params["scene"][0])
    scene["lights"][0].update(intensity=1, range=4)
    root.params["scene"] = [json.dumps(scene)]
    def select(raw):
        raw["rendering"]["shadows"] = True
        raw.update(quad_fracture=quad, ordered_ribbons=ribbon_controls(),
            point_shadow_casters=dict(version=2, exclude=["wall", "sky"], lights=["lamp"]),
            source_point_lights=dict(version=1, viewport=[.25, .75, 2400], scene_scale=1.5,
                                     ambient=[.1, .1, .1], receivers={"solid": ["lamp"]}, movement={}),
            camera_optics=dict(version=2, mode="layered_source", content_aspect=[4, 3], phase=[.25, .75, 2400],
                keys=[[0, [0, 0, 4], [0, .5, 0]], [.5, [.25, 0, 4], [0, .5, .125]], [1, [0, .25, 4], [0, .5, 0]]],
                layers=[dict(mode=2, amplitude=[.125, .125, 0], frequency=[5, 7, 0]),
                        dict(mode=34, amplitude=[.25, .125, .125], frequency=[1.5, 2.5, 3.5])]))
    edit(doc, select)
    return doc


def test_unlit_six_face_mapping_phase_and_periodic_field():
    half = (8., .25, 4.)
    centers = ((-8, 0, 0), (8, 0, 0), (0, -.25, 0), (0, .25, 0), (0, 0, -4), (0, 0, 4))
    expected = ((4, .25), (28, .25), (8, 4), (8, 4), (16, .25), (40, .25))
    for point, want in zip(centers, expected, strict=True):
        assert unlit.box_uv(point, half, 1, True) == want
    assert unlit.box_uv((-8, -.25, -4), half, 1, True) == (8, .5)  # smallest face ordinal
    matrix = ((.5, .25, 0), (-.25, .5, 0))
    assert unlit.affine_uv((28, .25), matrix) == (14.0625, -6.875)
    assert unlit.affine_uv(unlit.box_uv((8, 0, 0), half, 1, False), matrix) != (14.0625, -6.875)
    doc = document(layers=False, animated=True)
    profile = admit(doc)[0][3].film_unlit_uv
    phase = profile.materials["receiver"].phase
    assert phase.at(0) != phase.at(1200)
    assert phase.at(2400) != replace(phase, scale=1).at(2400)
    assert replace(phase, value=(.125, .375)).at(1200) == (.125, .375)
    field = unlit.texture(dict(texture(), low=[0, 0, 0], high=[1, .5, .25]))
    assert field.at((.125, .375)) == field.at((7.125, -2.625))
    assert field.at((.125, .375)) != field.at((.25, .5))
    assert all(0 <= x <= 1 for x in field.at((4096., -4096.)))


def test_unlit_owns_color_without_lighting_and_preserves_wire_and_omission():
    doc = document(layers=False)
    scene, blob, dispatch, report = packed(doc)
    assert film.scene_table.validate(blob)
    oracle = film.FrameOracle(doc, doc.nodes["film"])
    hit = oracle.renderer.trace((0, 0, 4), (0, 0, -1))
    assert hit.object_id == "wall"
    assert oracle.renderer.shade(hit, (0, 0, -1)) == pytest.approx((.2, .4, .6), abs=1e-7)
    base = film.emit(doc, doc.nodes["film"], entry_point="CSMain", point_shadow_primary=False)
    primary = film.specialize_common_role(base, scene, "CSMain", dispatch.extent)
    assert primary.count(unlit.MARKER) == 1 and "unlitResponse(hit,unlit)" in primary
    assert "unlitPhase[" not in primary
    for role in ("FilmPrepare", "FilmRefit"):
        assert film.specialize_common_role(base, scene, role, dispatch.extent) == base
    edit(doc, lambda raw: raw.pop(unlit.KEY))
    plain, plain_blob, _, plain_report = packed(doc)
    assert blob == plain_blob
    assert film.emit(doc, doc.nodes["film"], entry_point="CSMain") == base
    assert report["work_units"]-plain_report["work_units"] == scene.film_unlit_uv.work
    assert film.specialize_common_role(base, plain, "CSMain", dispatch.extent) == base


def test_planar_gram_sides_depth_parallel_boundaries_and_order():
    scene = admit(document())[0][3]
    profile = scene.film_ordered_planar
    plane = profile.planes[0]
    assert plane.gram[2] != 0  # an affine parallelogram, not an orthogonal shortcut
    eye = (-.96875, -1., 4.)  # q=(.25,.25) on the skew support
    assert planar.intersect(plane, eye, (0, 0, -1), .1, 10, 1, 3) == (.25, .25)
    assert planar.intersect(plane, (*eye[:2], 0), (0, 0, 1), .1, 10, 1, 3) == (.75, .25)
    assert planar.intersect(plane, eye, (0, 0, -1), .1, 10, 1, 2) == (.25, .25)
    assert planar.intersect(plane, eye, (0, 0, -1), .1, 10, 1, 1.99) is None
    assert planar.intersect(plane, eye, (0, 0, -1), 2.01, 10, 1, 3) is None
    assert planar.intersect(plane, eye, (0, 0, -1), .1, 2, 1, 3) is None
    assert planar.intersect(plane, eye, (1, 0, 0), .1, 10, 1, 3) is None
    assert planar.intersect(plane, eye, (1, 0, 2**-120), .1, 10, 1, 3) is None
    assert planar.intersect(plane, (-2, -2, 4), (0, 0, -1), .1, 10, 1, 3) == (0, 0)
    assert planar.intersect(plane, (-2.01, -2, 4), (0, 0, -1), .1, 10, 1, 3) is None
    add = replace(plane, field=unlit.texture(texture((.5,)*3)))
    subtract = replace(plane, blend="subtract", field=unlit.texture(texture((60/255,)*3)))
    forward = replace(profile, planes=(add, add, subtract))
    reverse = replace(profile, planes=(subtract, add, add))
    args = ((1.,)*3, 1, eye, (0, 0, -1), .1, 10, 1, 3)
    assert planar.fold(forward, *args) == (unlit.fp32(195/255),)*3
    assert planar.fold(reverse, *args) == (1.,)*3
    for tag in (0, 2):
        assert planar.fold(forward, (.1, .2, .3), tag, *args[2:]) == (.1, .2, .3)
    # A previous Q8 store must re-enter the next layer as a binary32 lane.
    # After code 3, subtracting this admitted constant lands just above the
    # half-code boundary in the shader. Binary64 3/255 instead lands below it.
    zero = replace(plane, field=unlit.texture(texture((0.,)*3)))
    half_boundary = replace(plane, blend="subtract",
                            field=unlit.texture(texture((0.009803921915590763,)*3)))
    chained = replace(profile, planes=(zero, half_boundary))
    assert planar.fold(chained, (3/255,)*3, *args[1:]) == (unlit.fp32(1/255),)*3


def test_planar_primary_tags_sky_exclusion_clocks_and_resource_accounting():
    doc = document(animated=True)
    scene, wire, dispatch, report = packed(doc)
    assert report["unlit_uv_phase_shared_bytes"] == 8
    assert report["unlit_uv_phase_group_work"] == unlit.PHASE_WORK
    assert report["ordered_planar_tag_shared_bytes"] == 4*8*8
    assert report["ordered_planar_count"] == 1
    assert report["ordered_planar_proof"]["planes"][0]["camera_clearance_lower"] > 1.99
    assert report["unlit_sky_proof"]["sky"]["camera_clearance_lower"] > 3.99
    primary = film.emit(doc, doc.nodes["film"], entry_point="CSMain")
    assert primary.count(unlit.MARKER) == primary.count(planar.MARKER) == 1
    assert primary.count("groupshared float2 unlitPhase[1]") == 1
    assert "if(lane==0u){precise float progress=" in primary
    main = primary.split("void CSMain(", 1)[1]
    assert main.index("unlitPhase[0]=") < main.index("GroupMemoryBarrierWithGroupSync();")
    assert "primaryTag=(hit.objectId==3u)?2u:1u;" in primary
    assert "tilePrimaryTag[slot]=primaryTag" in primary and "primaryTag!=1u" in primary
    oracle = film.FrameOracle(doc, doc.nodes["film"])
    tags = []
    _, depth = oracle.renderer.render_region(0, (31, 23, 33, 25), primary_tags=tags)
    assert tags == [1]*4 and all(value < 4 for value in depth)
    sky_tags = []
    oracle.renderer.render_region(0, (0, 0, 1, 1), primary_tags=sky_tags)
    assert sky_tags == [2]
    crop, _, _ = oracle.sample(0, (31, 23, 33, 25))
    assert all(0 <= value <= 1 for value in crop)
    old = deepcopy(doc)
    edit(old, lambda raw: raw.pop(planar.KEY))
    assert packed(old)[1] == wire
    _, _, _, plain = packed(old)
    assert report["work_units"]-plain["work_units"] == scene.film_ordered_planar.work
    edit(doc, lambda raw: raw["rendering"].update(resource_budget={"max_pixel_iterations": report["work_units"]}))
    assert admit(doc)[2]["work_units"] == report["work_units"]
    edit(doc, lambda raw: raw["rendering"]["resource_budget"].update(max_pixel_iterations=report["work_units"]-1))
    with pytest.raises(ValueError, match="worst pixel traversal"):
        admit(doc)


def test_unlit_and_planar_reject_wrong_ownership_domains_and_ambiguous_json():
    original = document(animated=True)
    mutations = (
        lambda p: p[unlit.KEY].update(version=True),
        lambda p: p[unlit.KEY]["materials"]["receiver"].update(objects=["wall", "wall"]),
        lambda p: p[unlit.KEY]["materials"]["receiver"].update(objects=["remaining"]),
        lambda p: p[unlit.KEY]["materials"]["receiver"].update(extra=1),
        lambda p: p[unlit.KEY]["materials"]["receiver"]["uv"].update(wraparound=1),
        lambda p: p[unlit.KEY]["materials"]["receiver"]["uv"].update(units_per_local=0),
        lambda p: p[unlit.KEY]["materials"]["receiver"]["uv"].update(transform=[[1024, 0, 1024], [1024, 0, 1024]]),
        lambda p: p[unlit.KEY]["materials"]["receiver"]["phase"].update(viewport=[.25, .75, 2399]),
        lambda p: p[unlit.KEY]["materials"]["receiver"]["texture"].update(octaves=5),
        lambda p: p[unlit.KEY]["materials"]["receiver"]["texture"].update(frequency=3),
        lambda p: p[unlit.KEY]["materials"]["receiver"]["texture"].update(seed=True),
        lambda p: p[unlit.KEY]["materials"]["sky"]["detail"].update(octaves=3),
        lambda p: p[planar.KEY].update(sky_material="receiver"),
        lambda p: p[planar.KEY].update(planes=[]),
        lambda p: p[planar.KEY]["planes"][0].update(v=[4, 0, 0]),
        lambda p: p[planar.KEY]["planes"][0].update(origin=[0, 0, 4]),
        lambda p: p[planar.KEY]["planes"][0].update(origin=[512, 0, 0]),
        lambda p: p[planar.KEY]["planes"][0].update(front=True),
        lambda p: p[planar.KEY]["planes"].append(deepcopy(p[planar.KEY]["planes"][0])),
        lambda p: p[planar.KEY]["planes"][0]["glow"].update(radius=[0, 1]),
        lambda p: p["rendering"].update(samples=2),
        lambda p: p["rendering"].update(shadows=True),
    )
    for mutate in mutations:
        doc = deepcopy(original)
        edit(doc, mutate)
        with pytest.raises(ValueError):
            admit(doc)
    token = original.nodes["film"].params["production"][0]
    for bad in (token.replace('"owner":101', '"owner":101,"owner":102'),
                token.replace('"persistence":0.5', '"persistence":1e-400'),
                token.replace('"persistence":0.5', '"persistence":NaN')):
        with pytest.raises(ValueError):
            film.parse_production(bad)
    wrong = deepcopy(original)
    scene = json.loads(wrong.nodes["film"].params["scene"][0])
    scene["objects"][-1]["transform"] = dict(position=[0, 0, -6])
    wrong.nodes["film"].params["scene"] = [json.dumps(scene)]
    with pytest.raises(ValueError, match="inside the shell air"):
        admit(wrong)
    standalone = document(layers=False)
    standalone.settings["optimization"] = "O3"
    assert admit(standalone)[0][3].film_unlit_uv
    standalone.settings["optimization"] = "O1"
    with pytest.raises(ValueError, match="O2/O3"):
        admit(standalone)


def test_unlit_planar_studio_save_reopen_undo_and_rollback(tmp_path):
    for layers in (False, True):
        doc = document(layers=layers)
        path = tmp_path/f"neutral-{layers}.nwgraph"
        path.write_text(compiler.emit_semantic_graph_text(doc))
        session = editor.GraphEditorSession.open(path)
        application = studio.StudioApplication(session=session, pipeline=SimpleNamespace(apply_edit=lambda value: value))
        prior = session.semantic_digest
        original = session.parameter("film", "production")[0]
        for mutate in (
            lambda p: p[unlit.KEY]["materials"]["receiver"]["texture"].update(frequency=7),
            lambda p: p[unlit.KEY]["materials"]["receiver"].update(objects=[]),
            *((lambda p: p[planar.KEY]["planes"][0].update(front=0),) if layers else ()),
        ):
            options = json.loads(original)
            mutate(options)
            with pytest.raises(editor.EditorError):
                application.set_parameter("film", "production", [json.dumps(options)])
            assert session.parameter("film", "production")[0] == original
            assert session.semantic_digest == prior and not session.undo_available
        options = json.loads(original)
        options[unlit.KEY]["materials"]["receiver"]["phase"]["value"] = [.25, .5]
        assert application.set_parameter("film", "production", [json.dumps(options)]).valid
        saved = session.save(tmp_path/f"edited-{layers}.nwgraph")
        assert editor.GraphEditorSession.open(saved).semantic_digest == session.semantic_digest
        assert session.undo().valid and session.semantic_digest == prior


def test_combined_source_roles_keep_primary_ownership_and_glare_order(tmp_path):
    import film_glare_wire as glare
    import nw20_composition as composition
    import nw20_whole_film as whole
    import point_shadow_shader_verify as proof
    from ci.film_role_demand import authored_cues, known_material_markers, resolve
    from test_nw20_film_glare import document as linked, structural_package
    import nwp_package as nwp

    child = combined_document()
    scene, wire, dispatch, report = packed(child)
    assert len(scene.film_quad_fracture.ranks) == 4 and len(scene.film_ordered_ribbons.lines) == 2
    assert film.scene_table.validate(wire)
    base = film.emit(child, child.nodes["film"], entry_point="CSMain", point_shadow_primary=False)
    primary = film.specialize_common_role(base, scene, "CSMain", dispatch.extent)
    assert primary.index("color=planeComposite(") < primary.index("color=ribbonComposite(")
    for role in ("FilmPrepare", "FilmRefit"):
        source = film.specialize_common_role(base, scene, role, dispatch.extent)
        assert unlit.MARKER not in source and planar.MARKER not in source and "unlitPhase[" not in source
    wrong = deepcopy(child)
    edit(wrong, lambda raw: raw[unlit.KEY]["materials"]["receiver"]["phase"].update(scene_scale=1))
    with pytest.raises(ValueError, match="point-light scene clock"):
        admit(wrong)
    path = tmp_path/"combined"
    master, _ = linked(path)
    edit(child, lambda raw: raw["rendering"].update(width=1920, height=1080))
    child.settings.update(nw05_output_width="1920", nw05_output_height="1080")
    (path/"selected.nwgraph").write_text(compiler.emit_semantic_graph_text(child))
    master = compiler.load_graph(path/"neutral-film.nwgraph")
    film_data = composition.read(master)
    program = whole.lower_program(master, film_data, whole.overlay_atlas(film_data), (1920, 1080))
    _, _, _, frame, _, shaders, _ = program
    demands = resolve(frame, shaders, tuple(authored_cues(film_data)), known_markers=known_material_markers())
    assert {row.entry for row in demands} >= {"CSMain", "FilmPrepare", "FilmRefit", *glare.STAGES}
    rows, _ = proof.source_demands(film_data, frame, shaders)
    assert {row.entry for row in rows} == {"CSMain", "FilmPrepare", "FilmRefit"}
    model = structural_package(master, film_data, program_data=program)
    data = nwp.encode_package(model)
    nwp.decode_package(data, allow_dev=True)
    (tmp_path/"combined.nwp").write_bytes(data)
    # This codec fixture proves source/slot custody and source-free package
    # admission only. Actual DXIL and GPU interpretation have separate exits.
    absent = next(i for i, shader in enumerate(shaders) if unlit.MARKER in shader.hlsl)
    damaged = list(shaders)
    damaged[absent] = replace(damaged[absent], hlsl=damaged[absent].hlsl.replace(unlit.MARKER, ""))
    with pytest.raises(ValueError, match="feature markers"):
        proof.source_demands(film_data, frame, damaged)
    orphan = next(i for i, shader in enumerate(shaders) if shader.entry_point == "FilmPrepare")
    damaged = list(shaders)
    damaged[orphan] = replace(damaged[orphan], hlsl=damaged[orphan].hlsl+"\n"+planar.MARKER+"\n")
    with pytest.raises(ValueError, match="feature markers"):
        proof.source_demands(film_data, frame, damaged)
