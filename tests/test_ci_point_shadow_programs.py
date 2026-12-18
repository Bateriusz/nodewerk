"""Source/slot and resealed-codec controls; real Windows DXIL remains a native gate."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import nw03_compiler as compiler
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp
import point_shadow_shader_verify as proof
import production_distribution as shipping
import solid_surface_shader_verify as replay_module
from test_ci_production_distribution import codec_dxc
from test_nw03_package_contract import make_dxil_container
from test_nw13_point_shadow_casters import casters, document, production
from test_nw20_cube_delivery import pe


def film_control(folder, *, selected=True):
    folder.mkdir(parents=True, exist_ok=True)
    for name, enabled in (("selected", selected), ("stock", False), ("wrong", True)):
        child = document(enabled)
        if name == "wrong":
            production(child, lambda p: p[casters.KEY].update(exclude=["remaining"]))
        production(child, lambda p: p["rendering"].update(width=1920, height=1080))
        child.settings.update(nw05_output_width="1920", nw05_output_height="1080")
        (folder / (name + ".nwgraph")).write_text(compiler.emit_semantic_graph_text(child), encoding="utf-8")
    fixture = ROOT / "fixtures/release-samples/solid-surface"
    master = (fixture / "solid-surface.nwgraph").read_text(encoding="utf-8")
    children = iter(("selected", "stock", "selected", "stock", "selected"))
    master = re.sub(r'  param production "[^"\n]+"',
                    lambda _: '  param production "' + next(children) + '.nwgraph"', master)
    path = folder / "neutral-film.nwgraph"
    path.write_text(master, encoding="utf-8")
    shutil.copyfile(fixture / "step.song.json", folder / "step.song.json")
    graph = compiler.load_graph(path)
    return graph, composition.read(graph)


def lowered(graph, film, extent):
    return whole.lower_program(graph, film, whole.overlay_atlas(film, extent), extent)


def codec_blob(hlsl, entry):
    # Explicit portable parser fixture, not a native DXIL compiler or proof.
    raw = make_dxil_container()
    return raw[:4] + sha256((hlsl + entry).encode()).digest()[:16] + raw[20:]


class CodecReplay:
    instances = []

    def __init__(self, *, archive=None):
        self.archive = archive
        self.compiled = set()
        self.checked = []
        self.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def verify(self, *, hlsl, slot, actual_dxil, entry_point="CSMain"):
        self.compiled.add((slot, hlsl, entry_point))
        if actual_dxil != codec_blob(hlsl, entry_point):
            raise ValueError("codec receiving control: actual program differs from expected source")
        self.checked.append((slot, entry_point))
        return {"windows_dxil_sha256": sha256(actual_dxil).hexdigest(),
                "linux_dxil_sha256": "0" * 64, "canonical_ir_sha256": "1" * 64}

    def verify_layered_compositor(self, **args):
        return self.verify(**args, entry_point="FilmCompose")

    def metrics(self):
        return {"distinct_compiles": len(self.compiled), "matched_slots": len(self.checked)}


def codec_model(shaders):
    return nwp.NwpPackage(capability=nwp.CapabilityRecord(toolchain_dxc_version="1.8.2407.7",
        toolchain_identity="dxc:1.8.2407.7"), shaders=[nwp.ShaderRecord(
        i, shader.entry_point, shader.target, codec_blob(shader.hlsl, shader.entry_point),
        1, shader.family, *shader.thread_group) for i, shader in enumerate(shaders, 1)])


def test_each_extent_owns_a_cache_but_every_repeated_actual_slot_is_checked(tmp_path, monkeypatch):
    graph, film = film_control(tmp_path)
    CodecReplay.instances = []
    monkeypatch.setattr(replay_module, "SolidSurfaceReplay", CodecReplay)
    for extent in ((1920, 1080), (2560, 1440), (3840, 2160)):
        _, _, _, frame, _, shaders, _ = lowered(graph, film, extent)
        result = proof.verify_programs(film, frame, shaders, codec_model(shaders), extent)
        assert result["metrics"] == {"distinct_compiles": 4, "matched_slots": 10}
        assert result["primary_compiles"] == 1 and result["primary_comparisons"] == 3
        primary = [row for row in result["programs"] if row["entry"] == "CSMain"]
        assert [row["slot"] for row in primary] == [1, 7, 13]
        assert [row["binding"]["cue"] for row in primary] == [0, 2, 4]
        assert [row["binding"]["scene_resource"] for row in primary] == [16, 18, 20]
        assert len({row["binding"]["child_digest"] for row in primary}) == 1
    assert len(CodecReplay.instances) == 3
    assert all(instance.archive is None for instance in CodecReplay.instances)
    assert len({id(instance.compiled) for instance in CodecReplay.instances}) == 3


@pytest.mark.parametrize("mutation", ["wrong-cue", "missing-primary", "prepare-marker", "unselected-marker"])
def test_source_and_schedule_select_roles_before_any_replay(tmp_path, mutation):
    graph, film = film_control(tmp_path)
    _, _, _, frame, _, shaders, _ = lowered(graph, film, (1920, 1080))
    frame, shaders = list(frame), list(shaders)
    if mutation == "wrong-cue":
        index = next(i for i, op in enumerate(frame) if op.opcode == "frame.set_descriptor_table"
                     and tuple(o.value for o in op.operands) == (2, "cbv_srv_uav", 18))
        op = frame[index]
        frame[index] = replace(op, operands=(*op.operands[:-1], replace(op.operands[-1], value=17)))
    elif mutation == "missing-primary":
        frame = [op for op in frame if not (op.opcode == "frame.dispatch" and op.operands[3].value == 7)]
    else:
        index = 1 if mutation == "prepare-marker" else 3
        shaders[index] = replace(shaders[index], hlsl=shaders[index].hlsl + "\n" + casters.MARKER + "\n")
    with pytest.raises(ValueError):
        proof.source_demands(film, frame, shaders)


def test_omitted_feature_provisions_no_program_replay(tmp_path, monkeypatch):
    graph, film = film_control(tmp_path, selected=False)
    _, _, _, frame, _, shaders, _ = lowered(graph, film, (1920, 1080))
    def forbidden():
        raise AssertionError("omitted feature provisioned a replay tool")
    monkeypatch.setattr(replay_module, "SolidSurfaceReplay", forbidden)
    assert proof.verify_programs(film, frame, shaders, codec_model(shaders), (1920, 1080)) is None


def test_linked_delivery_keeps_both_program_receipts_and_archive(tmp_path, monkeypatch):
    import quad_fracture_shader_verify as fracture_replay
    import retained_sampling_shader_verify as sampled_replay

    archive = tmp_path / "pinned.tar.gz"
    extent = (1920, 1080)
    document, film = object(), object()
    # Peer receipts are mocked, but the independent stencil check still sees an
    # actual empty package and the corresponding empty lowered collections.
    model = nwp.NwpPackage()
    data = (model.resources, model.parameters, model.initialization, model.frame,
            tuple(model.root_signatures), (), 0)
    point_receipt = {"format": "nodewerk.point-shadow-program-replay", "primary_comparisons": 3}
    fracture_receipt = {"records": ["fracture slot"], "seconds": 1.0}
    sampled_receipt = {"records": ["retained slot"], "seconds": 2.0}
    calls = []
    shared_owners = []

    def point(expected_film, frame, shaders, actual, size, *, archive, shared, **options):
        shared_owners.append(shared)
        calls.append(("point", expected_film, frame, shaders, actual, size, archive, options))
        return point_result

    def fracture(expected_film, frame, shaders, actual, size, *, archive, expires, shared):
        assert shared_owners.pop() is shared
        calls.append(("fracture", expected_film, frame, shaders, actual, size, archive, expires))
        return fracture_result

    def sampled(expected_doc, expected_film, actual, lowered, size, *, archive, remaining):
        calls.append(("sampled", expected_doc, expected_film, actual, lowered, size, archive, remaining))
        return sampled_result

    monkeypatch.setattr(proof, "verify_programs", point)
    monkeypatch.setattr(fracture_replay, "verify_programs", fracture)
    monkeypatch.setattr(sampled_replay, "verify_programs", sampled)
    monkeypatch.setattr(shipping, "time", SimpleNamespace(monotonic=lambda: 1000))
    for point_result, sampled_result, expected in (
        (point_receipt, sampled_receipt, {shipping.POINT_SHADOW_PROGRAMS: point_receipt,
                                         shipping.RETAINED_SAMPLING_PROGRAMS: sampled_receipt}),
        (point_receipt, None, point_receipt), (None, sampled_receipt, sampled_receipt), (None, None, None),
    ):
        fracture_result = None
        calls.clear()
        assert shipping.verify_linked_programs(document, film, model, data, extent, archive=archive,
                                               sampled_remaining=800) == expected
        assert calls == [("point", film, data[3], data[5], model, extent, archive, {}),
                         ("fracture", film, data[3], data[5], model, extent, archive, None),
                         ("sampled", document, film, model, data, extent, archive, 800)]

        fracture_result = fracture_receipt
        expected = {shipping.QUAD_FRACTURE_PROGRAMS: fracture_receipt}
        if point_result is not None:
            expected[shipping.POINT_SHADOW_PROGRAMS] = point_receipt
        if sampled_result is not None:
            expected[shipping.RETAINED_SAMPLING_PROGRAMS] = sampled_receipt
        calls.clear()
        assert shipping.verify_linked_programs(document, film, model, data, extent, archive=archive,
                                               sampled_remaining=800, expires=1700) == expected
        assert calls == [("point", film, data[3], data[5], model, extent, archive, {"expires": 1700}),
                         ("fracture", film, data[3], data[5], model, extent, archive, 1700),
                         ("sampled", document, film, model, data, extent, archive, 700)]

    calls.clear()
    with pytest.raises(ValueError, match="film replay exceeded its verification deadline"):
        shipping.verify_linked_programs(document, film, model, data, extent, archive=archive,
                                        sampled_remaining=800, expires=1000)
    assert calls == [("point", film, data[3], data[5], model, extent, archive, {"expires": 1000}),
                     ("fracture", film, data[3], data[5], model, extent, archive, 1000)]


def test_combined_common_roles_replay_each_actual_slot_once_and_reject_same_entry_donors(tmp_path, monkeypatch):
    from test_nw13_film_quad_fracture import finite_document, edit

    graph, reference = film_control(tmp_path,selected=False)
    extent = (1920,1080)
    def candidate(change):
        child = finite_document()
        edit(child,lambda p:p["rendering"].update(width=1920,height=1080))
        edit(child,change)
        child.settings.update(nw05_output_width="1920",nw05_output_height="1080")
        text=compiler.emit_semantic_graph_text(child)
        cue=replace(reference.clips[0],graph=text,target="neutral-common.nwgraph",end=2400,
                    sources={"graph":sha256(text.encode()).hexdigest()})
        return replace(reference,clips=(cue,))
    film=candidate(lambda p:None)
    program=lowered(graph,film,extent)
    resources,parameters,initialization,frame,roots,shaders,_ = program
    model=replace(codec_model(shaders),resources=resources,parameters=parameters,initialization=initialization,
                  frame=frame,root_signatures=whole.program_roots(roots))
    CodecReplay.instances=[]
    monkeypatch.setattr(replay_module,"SolidSurfaceReplay",CodecReplay)
    result=shipping.verify_linked_programs(graph,film,model,program,extent,archive=None,sampled_remaining=800)
    common=result[shipping.POINT_SHADOW_PROGRAMS]
    fracture=result[shipping.QUAD_FRACTURE_PROGRAMS]
    assert len(CodecReplay.instances)==1
    assert common["metrics"]=={"distinct_compiles":4,"matched_slots":4}
    assert fracture["metrics"]=={"distinct_compiles":0,"matched_slots":3,"reused_slots":3,"reused_compile_keys":3}
    binding=next(row["binding"] for row in common["programs"] if row["entry"]=="CSMain")
    assert [feature[:2] for feature in binding["features"]]==[
        ["point_shadow_casters",2],["finite_receivers",1],["camera_optics",1]]

    mutations=(("CSMain",lambda p:p["point_shadow_casters"].update(lights=["fill"])),
               ("CSMain",lambda p:p.pop("finite_receivers")),
               ("FilmPrepare",lambda p:p["camera_optics"].update(phase=[0,.8,2400])))
    for entry,change in mutations:
        donor=next(row for row in lowered(graph,candidate(change),extent)[5] if row.entry_point==entry)
        substituted=[replace(shader,blob=codec_blob(donor.hlsl,entry)) if shader.entry_point==entry else shader
                     for shader in model.shaders]
        with pytest.raises(ValueError,match="actual program differs from expected source"):
            shipping.verify_linked_programs(graph,film,replace(model,shaders=substituted),
                program,extent,archive=None,sampled_remaining=800)


@pytest.mark.parametrize("slot", [1, 7, 13, 2, 3, 16])
def test_actual_primary_nonconsumer_and_compositor_donors_are_compared(tmp_path, monkeypatch, slot):
    graph, film = film_control(tmp_path)
    _, _, _, frame, _, shaders, _ = lowered(graph, film, (1920, 1080))
    model = codec_model(shaders)
    actual = model.shaders[slot - 1]
    model.shaders[slot - 1] = replace(actual, blob=codec_blob("foreign source", actual.entry_point))
    monkeypatch.setattr(replay_module, "SolidSurfaceReplay", CodecReplay)
    with pytest.raises(ValueError, match="actual program differs"):
        proof.verify_programs(film, frame, shaders, model, (1920, 1080))


def test_shipping_receives_resealed_wrong_program_after_all_descriptor_checks(tmp_path, codec_dxc, monkeypatch):
    out = tmp_path / "delivery"
    graph, film = film_control(out / "source/fixtures/point-proof")
    target = {"id": "fixture.point-proof", "kind": "film", "graph": "fixtures/point-proof/neutral-film.nwgraph"}
    def compile_codec(shader, destination, **_):
        raw = codec_blob(shader.hlsl, shader.entry_point)
        Path(destination).parent.mkdir(parents=True, exist_ok=True)
        Path(destination).write_bytes(raw)
        return {"blob": raw, "is_test_container": False, "hlsl_sha256": shader.hlsl_sha256}
    monkeypatch.setattr(compiler, "compile_generated_shader", compile_codec)
    monkeypatch.setattr(replay_module, "SolidSurfaceReplay", CodecReplay)
    stage = tmp_path / "exported"
    report = whole.export(graph, stage, dxc="synthetic-codec-test", generic_assets=True, render_profile="1080p")
    raw = (stage / "film.nwp").read_bytes()
    model = nwp.decode_package(raw, allow_dev=False)
    directory = out / "FHD"
    directory.mkdir()
    row = {"role": shipping.FILM_ROLE, "extent": [1920, 1080], "inbox_imports": [],
           "shared_build": "shared-film-build"}
    def install(payload):
        image = pe(payload)
        report.update(delivery_state="whole-film-executable", native_assets_verified=True,
                      package_bytes=len(payload), package_sha256=sha256(payload).hexdigest(),
                      executable_bytes=len(image), executable_sha256=sha256(image).hexdigest())
        for name, value in (("film.nwp", payload), ("nodewerk-player.exe", image),
                            ("composition.json", shipping.encode(report))):
            (directory / name).write_bytes(value)
    install(raw)
    # Transport-only control: the actual installer independently authenticates
    # a supplied archive. Both receiving arms must pass the caller's choice.
    archive = tmp_path / "supplied-toolchain.tar.gz"
    assert shipping.verify_film(target, out, shipping.PROFILES[0], row,
                                archive=archive)["primary_comparisons"] == 3
    assert CodecReplay.instances[-1].archive == archive
    # Same-count donor into the third repeated primary. Container/PE/report
    # hashes are all freshly sealed; the source fingerprint stays intact.
    donor = model.shaders[3].blob
    rows = [replace(shader, blob=donor) if shader.shader_id == 13 else shader for shader in model.shaders]
    changed = nwp.encode_package(replace(model, shaders=rows))
    assert nwp.decode_package(changed, allow_dev=False).capability == model.capability
    install(changed)
    with pytest.raises(ValueError, match="actual program differs"):
        shipping.verify_film(target, out, shipping.PROFILES[0], row, archive=archive)
    assert CodecReplay.instances[-1].archive == archive


def test_linked_radial_grid_binds_three_roles_to_child_clock_and_source(tmp_path):
    from test_nw13_film_quad_fracture import radial_document, edit
    import film_quad_fracture as quad
    import quad_fracture_shader_verify as replay

    graph, reference = film_control(tmp_path, selected=False)
    extent = (1920,1080)
    child = radial_document()
    edit(child, lambda p: p["rendering"].update(width=1920, height=1080))
    child.settings.update(nw05_output_width="1920", nw05_output_height="1080")

    def master():
        text = compiler.emit_semantic_graph_text(child)
        cue = replace(reference.clips[0], graph=text, target="neutral-radial.nwgraph",
                      end=2400, local_start=512, sources={"graph":sha256(text.encode()).hexdigest()})
        return replace(reference, clips=(cue,))

    film = master()
    program = lowered(graph, film, extent)
    frame, shaders = program[3], program[5]
    model = codec_model(shaders)
    CodecReplay.instances = []
    receipt = replay.verify_programs(film, frame, shaders, model, extent,
                                     shared=replay.SharedCommonReplay(CodecReplay()))
    rows = receipt["programs"]
    assert [r["entry"] for r in rows] == ["FilmPrepare", "FilmRefit", "CSMain"]
    assert len({r["slot"] for r in rows}) == 3

    def digest(value):
        return sha256(json.dumps(value, sort_keys=True, separators=(",",":")).encode()).hexdigest()

    recipe = json.loads(child.nodes["film"].params["production"][0])[quad.KEY]
    for row in rows:
        assert row["binding"] == dict(cue=0, begin=0, end=2400, local_start=512, scene_resource=16,
                                      child_digest=digest(film.clips[0].sources), root="film",
                                      recipe_sha256=digest(recipe))
    prepare = rows[0]["slot"] - 1
    compose = next(i for i,s in enumerate(shaders) if s.entry_point == "FilmCompose")
    for slot, text in ((prepare, shaders[prepare].hlsl.replace(quad.RADIAL_MARKER, "")),
                       (compose, shaders[compose].hlsl+"\n"+quad.RADIAL_MARKER+"\n")):
        changed = list(shaders)
        changed[slot] = replace(changed[slot], hlsl=text)
        with pytest.raises(ValueError, match="radial marker"):
            replay.source_demands(film, frame, changed)

    def wrong_operand(index, value):
        changed = list(frame)
        op = changed[index]
        changed[index] = replace(op, operands=(*op.operands[:-1], replace(op.operands[-1],value=value)))
        with pytest.raises(ValueError):
            replay.source_demands(film, changed, shaders)

    binding = next(i for i,op in enumerate(frame) if op.opcode=="frame.set_descriptor_table"
                   and op.operands[0].value==2 and op.operands[-1].value==16)
    dispatches = [i for i,op in enumerate(frame) if op.opcode=="frame.dispatch"]
    wrong_operand(0, 0)
    wrong_operand(binding, 17)
    wrong_operand(dispatches[1], rows[0]["slot"])
    # Both markers are present exactly once in a fourth, distinct scene slot.
    # It has no matching authored role even though the required three survive.
    extra = replace(shaders[prepare], entry_point="ExtraScene")
    source = frame[dispatches[0]]
    injected = replace(source, operands=(*source.operands[:-1],
                                         replace(source.operands[-1], value=len(shaders)+1)))
    at = dispatches[3]
    assert frame[at].operands[-1].value == compose+1
    with pytest.raises(ValueError, match="exactly the three scheduled scene roles"):
        replay.source_demands(film, [*frame[:at], injected, *frame[at:]], [*shaders, extra])
    changed = list(frame)
    a, b = dispatches[:2]
    changed[a], changed[b] = changed[b], changed[a]
    with pytest.raises(ValueError, match="reordered"):
        replay.source_demands(film, changed, shaders)
    edit(child, lambda p: p[quad.KEY].update(version=4))
    with pytest.raises(ValueError):
        replay.source_demands(master(), frame, shaders)


def test_layered_zoom_pairs_preparation_and_primary_across_local_cues(tmp_path, monkeypatch):
    import film_camera_optics as optics
    import nw13_film as film
    from nw13_scene import camera_state
    from test_nw13_film_quad_fracture import zoom_document, edit

    graph, reference = film_control(tmp_path, selected=False)
    extent = (1920, 1080)
    child = zoom_document()
    edit(child, lambda p:p["rendering"].update(width=1920, height=1080))
    child.settings.update(nw05_output_width="1920", nw05_output_height="1080")
    text = compiler.emit_semantic_graph_text(child)
    cue = replace(reference.clips[0], graph=text, start=0, end=1400, local_start=0,
                  target="neutral-zoom.nwgraph", sources={"graph": sha256(text.encode()).hexdigest()})
    linked = replace(reference, clips=(cue, replace(cue, start=1400, end=2400, local_start=1400)))
    _, _, _, frame, _, shaders, _ = lowered(graph, linked, extent)
    # Compare identical direct and linked role inputs. Only the paired
    # primary and prepare entries exchange the private lens convention.
    root = child.nodes["film"]
    (_, _, _, scene, _, _), _, _ = film.admit_film(child, root, portable_scene=True)
    source = film.emit(child, root, entry_point="CSMain", point_shadow_primary=False, portable_scene=True)
    for i, role in enumerate(("CSMain", "FilmPrepare", "FilmRefit")):
        direct = film.specialize_common_role(source, scene, role, extent)
        assert direct == shaders[i].hlsl == shaders[i+3].hlsl
        assert (optics.ZOOM_MARKER in direct) == (i != 2)
        assert optics.MARKER not in direct
        casters.require_common_shader(shaders[i], "O2")
    prepare = shaders[1].hlsl
    assert "bool active=i>0u && i<duration;" in prepare
    assert "phase=clamp(ratio,0.000000059604644775390625,0.999999940395355224609375)" in prepare
    assert "camera.lens.x=tangent;" in prepare and "cam.lens.x*float2(cam.lens.y,-1)" in shaders[0].hlsl
    assert "sin(reduced)" in prepare and "nwOpticsZoomOutgoing" in prepare

    monkeypatch.setattr(replay_module, "SolidSurfaceReplay", CodecReplay)
    model = codec_model(shaders)
    receipt = proof.verify_programs(linked, frame, shaders, model, extent)
    assert receipt["metrics"] == {"distinct_compiles": 4, "matched_slots": 7}
    rows = [r for r in receipt["programs"] if r["binding"] is not None]
    assert sorted(row["slot"] for row in rows) == list(range(1, 7))
    assert len({row["binding"]["child_digest"] for row in rows}) == 1
    for row in rows:
        binding = row["binding"]
        assert binding["features"][0][:2] == ["camera_optics", 3]
        assert binding["scene_resource"] == 16+binding["cue"]
        assert binding["local_start"] == binding["begin"] == 1400*binding["cue"]
    cuts = [tuple(o.value for o in cmd.operands) for cmd in frame if cmd.opcode == "frame.select_cue"]
    assert cuts[:2] == [(0, 1400, 0), (1400, 2400, 1400)]
    for tick in (1399, 1400, 1401):
        begin, _, offset = next(row for row in cuts if row[0] <= tick < row[1])
        assert camera_state(scene, tick-begin+offset) == camera_state(scene, tick)
    assert camera_state(scene, 1400).vertical_tangent != camera_state(scene, 0).vertical_tangent

    wrong = list(shaders)
    wrong[4] = replace(wrong[4], hlsl=wrong[4].hlsl.replace(optics.ZOOM_MARKER, optics.MARKER))
    with pytest.raises(ValueError, match="feature markers"):
        proof.source_demands(linked, frame, wrong)
    broken = list(frame)
    at = next(i for i, cmd in enumerate(frame) if cmd.opcode == "frame.barrier")
    broken[at] = replace(broken[at], operands=(*broken[at].operands[:1], replace(broken[at].operands[1], value=8)))
    with pytest.raises(ValueError, match="broken prepared zoom binding"):
        proof.source_demands(linked, broken, shaders)
    for i in (3, 4):
        # Same entry and descriptor, wrong slope convention on the second use.
        stale = codec_model(shaders)
        stale.shaders[i] = replace(stale.shaders[i], blob=codec_blob(source, shaders[i].entry_point))
        with pytest.raises(ValueError, match="actual program differs from expected source"):
            proof.verify_programs(linked, frame, shaders, stale, extent)
