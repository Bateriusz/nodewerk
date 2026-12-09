"""D4.1 direct source/schedule controls; fixture DXIL is not native evidence."""
import copy
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from nw13 import direct_stock_schedule as check
import nw03_compiler as compiler
from nw08_editor import GraphEditorSession, emit_graph_text
import nw09_export
import nw13_film as film
import nwp_package as nwp


def stock_source(directory):
    # Independently authored ordinary input, with the frozen finite second
    # proxy. No directional row or private compiler override is inserted.
    geometry = {"format": "nw13.geometry", "schema_version": 1,
                "root": {"id": "receiver", "operator": "nw.geom.box", "version": "1.0.0",
                         "parameters": {"half_extents": [2, 2, .8]}},
                "budget": {"max_depth": 8, "max_evaluation_steps": 65536,
                           "max_generated_primitives": 16, "max_memory_bytes": 1048576,
                           "max_nodes": 32, "max_repetition_instances": 16}}
    scene = {
        "format": "nw13.scene", "version": 1, "tick_rate_hz": 48000, "duration_ticks": 4800,
        "bounds": {"minimum": [-30] * 3, "maximum": [30] * 3},
        "materials": [{"id": "sample", "base_color": [1] * 4, "emission": [0] * 3,
                       "metallic": 0, "roughness": 1, "specular": 1}],
        "lights": [
            {"id": "witness_point", "type": "point", "range": 16., "intensity": 12.,
             "color": [1., .75, .5], "position": [.19507719576358795, 0., 5.2669830322265625]},
            {"id": "role_proxy", "type": "point", "range": 32., "intensity": 400.,
             "color": [.5, .75, 1.], "position": [.019769061375291205, .019750136900575036, 21.33014786193432]}],
        "objects": [{"id": "receiver", "geometry": "receiver", "material": "sample", "parent": None,
                     "transform": {"position": [0] * 3, "rotation": [0, 53.13010235415598, 0],
                                   "scale": [1] * 3}}],
        "cameras": [{"id": "main", "shots": [{"id": "inside", "start_tick": 0, "end_tick": 4800,
                     "position": [0, 0, 0], "target": [0, 0, 1], "up": [0, 1, 0],
                     "projection": {"aspect": 16 / 9, "fov_degrees": 90, "near": .01, "far": 8}}]}],
        "cuts": [], "cues": [{"id": name, "tick": tick}
                             for name, tick in (("point_only", 0), ("role_only", 1200), ("mixed", 2400))],
    }
    production = {
        "rendering": {"work_profile": "production-v1", "width": 48, "height": 27,
                      "max_steps": 192, "max_distance": 8., "epsilon": .001, "samples": 1,
                      "shadows": False, "reflection_bounces": 0, "miss_radiance": [.01] * 3},
        "effects": {"bloom": {"radius": 0, "threshold": 1., "intensity": 0.}},
        "flashes": [{"cue": cue, "light": light, "duration_ticks": 1200}
                    for cue, light in (("point_only", "witness_point"), ("role_only", "role_proxy"),
                                       ("mixed", "witness_point"), ("mixed", "role_proxy"))],
    }
    source = directory / "stock.nwgraph"
    source.write_text(film.import_graph(geometry, scene, production, source_name=str(source)),
                      encoding="utf-8", newline="\n")
    saved = directory / "saved.nwgraph"
    GraphEditorSession.open(source).save(saved)
    reopened = directory / "reopened.nwgraph"
    GraphEditorSession.open(saved).save(reopened)
    assert saved.read_bytes() == reopened.read_bytes()
    assert sha256(saved.read_bytes()).hexdigest() == check.GRAPH_SHA256
    return saved


@pytest.fixture(scope="module")
def control(tmp_path_factory):
    directory = tmp_path_factory.mktemp("direct-stock-schedule")
    source = stock_source(directory)
    path = directory / "stock.nwp"
    compiler.compile_package(source, path, allow_test_payloads=True,
                             dxc_executable=nw09_export._test_dxc(directory / "fixture-dxc"),
                             semantic_digest_override="sha256:v1:" + "1" * 64,
                             # Exercise the ordinary release record layout,
                             # using explicitly synthetic compile identities.
                             semantic_digest_test_identity=False)
    return source.read_bytes(), path.read_bytes()


@pytest.fixture
def model(control):
    source, raw = control
    return check.source_demand(source), nwp.decode_package(raw)


def test_actual_compiler_schedule_and_scoped_receipt(control, model):
    source, raw = control
    demand, package = model
    result = check.verify_package(source, raw)
    assert sha256(demand.scene).hexdigest() == check.SCENE_SHA256
    assert result["scene_bytes"] == 656 and result["prepared_bytes"] == 272
    assert result["dispatch_slots"] == [2, 3, 1] and result["present_resource"] == 2
    assert result["extent"] == [48, 27] and result["pixels"] == [[23, 13], [24, 13]]
    assert len(result["observed_shader_sha256"]) == 3
    assert result["dxil_source_equivalence_verified"] is False
    assert result["native_execution_verified"] is False
    # This result cannot be reused as a claim about a shader's implementation.
    changed = copy.deepcopy(package)
    changed.shaders[0] = replace(changed.shaders[0], blob=b"different payload")
    inventory = check._verify_model(demand, changed)
    assert inventory["observed_shader_sha256"] != result["observed_shader_sha256"]
    assert inventory["dxil_source_equivalence_verified"] is False


def test_source_pin_is_checked_before_candidate_decode(control, monkeypatch):
    source, _ = control
    def forbidden(*args, **kwargs):
        pytest.fail("candidate was decoded before source authentication")
    monkeypatch.setattr(nwp, "decode_package", forbidden)
    with pytest.raises(ValueError, match="wrong frozen source bytes"):
        check.verify_package(source + b"\n", b"not an NWP")


def test_same_packed_scene_does_not_replace_raw_source_pin(control):
    source, raw = control
    document, errors = compiler.parse_graph_text(source.decode(), source_name="changed.nwgraph")
    assert not errors
    root = document.nodes["film"]
    scene = json.loads(root.params["scene"][0])
    scene["lights"][0]["position"][1] = 0
    root.params["scene"] = [json.dumps(scene, sort_keys=True, separators=(",", ":"))]
    changed = emit_graph_text(document).encode()
    (_, recipes, bounds, parsed, settings, _), _, _ = film.admit_film(document, root)
    packed = film.packed_scene(parsed, recipes, bounds, settings["rendering"]["epsilon"])
    assert sha256(packed).hexdigest() == check.SCENE_SHA256
    assert sha256(changed).hexdigest() != check.GRAPH_SHA256
    with pytest.raises(ValueError, match="wrong frozen source"):
        check.verify_package(changed, raw)


@pytest.mark.parametrize("field", ["resources", "parameters", "root_signatures", "shaders",
                                  "initialization", "frame"])
def test_missing_duplicate_and_reordered_records_reject(model, field):
    demand, good = model
    for mode in ("missing", "duplicate", "reordered"):
        package = copy.deepcopy(good)
        records = getattr(package, field)
        if mode == "missing":
            records.pop()
        elif mode == "duplicate":
            records.append(records[0])
        elif len(records) > 1:
            records[0], records[-1] = records[-1], records[0]
        else:
            records[0] = replace(records[0], root_signature_id=2)
        with pytest.raises(ValueError):
            check._verify_model(demand, package)


@pytest.mark.parametrize("index", range(13))
def test_every_frame_operation_is_required_in_its_actual_position(model, index):
    demand, good = model
    for mode in ("remove", "duplicate", "operand", "type"):
        package = copy.deepcopy(good)
        if mode == "remove":
            package.frame.pop(index)
        elif mode == "duplicate":
            package.frame.insert(index, package.frame[index])
        else:
            instruction = package.frame[index]
            operands = list(instruction.operands)
            if mode == "operand":
                old = operands[-1]
                operands[-1] = replace(old, value=old.value + 1 if type(old.value) is int else "wrong-kind")
            else:
                operands[0] = replace(operands[0], type="string")
            package.frame[index] = replace(instruction, operands=tuple(operands))
        with pytest.raises(ValueError, match="ordered frame"):
            check._verify_model(demand, package)


@pytest.mark.parametrize("slot", [0, 1, 2])
def test_wrong_entry_target_root_group_and_slot_reject(model, slot):
    demand, good = model
    for mutation in ({"entry_point": "CSMainWrong"}, {"target": "cs_6_5"}, {"root_signature_id": 2},
                     {"thread_group_x": 64}, {"shader_id": 4}, {"flags": 1}, {"blob": b""}):
        package = copy.deepcopy(good)
        package.shaders[slot] = replace(package.shaders[slot], **mutation)
        with pytest.raises(ValueError):
            check._verify_model(demand, package)


@pytest.mark.parametrize("field,index,mutation", [
    ("resources", 1, {"size_bytes": 48 * 27 * 4}),
    ("resources", 2, {"usage": "uav"}), ("resources", 3, {"binding_slot": 0}),
    ("resources", 3, {"size_bytes": 276}), ("parameters", 0, {"type": "float"}),
    ("parameters", 1, {"value": (49).to_bytes(4, "little")}),
    ("parameters", 3, {"parameter_id": 7}),
    ("root_signatures", 0, {"blob": b"wrong root"}),
])
def test_source_resource_parameter_and_root_mismatches_reject(model, field, index, mutation):
    demand, package = model
    records = getattr(package, field)
    records[index] = replace(records[index], **mutation)
    with pytest.raises(ValueError):
        check._verify_model(demand, package)


def test_swapped_authored_rows_and_altered_packed_light_reject(control, model):
    source, raw = control
    document, _ = compiler.parse_graph_text(source.decode(), source_name="swapped.nwgraph")
    root = document.nodes["film"]
    scene = json.loads(root.params["scene"][0])
    scene["lights"].reverse()
    root.params["scene"] = [json.dumps(scene, sort_keys=True, separators=(",", ":"))]
    with pytest.raises(ValueError, match="wrong frozen source"):
        check.verify_package(emit_graph_text(document).encode(), raw)
    demand, package = model
    scene = bytearray(package.parameters[-1].value)
    scene[-1] ^= 1
    package.parameters[-1] = replace(package.parameters[-1], value=bytes(scene))
    with pytest.raises(ValueError, match="source payload"):
        check._verify_model(demand, package)


@pytest.mark.parametrize("change", [{"flags": 0}, {"dev_metadata": b"debug"}, {"audio_song": b"audio"},
                                   {"history": (object(),)}, {"release_checkpoints": (object(),)}])
def test_non_stock_extensions_reject(model, change):
    demand, package = model
    for key, value in change.items():
        setattr(package, key, value)
    with pytest.raises(ValueError, match="non-stock package extension"):
        check._verify_model(demand, package)


def test_wrong_package_and_integrity_reject(control):
    source, raw = control
    bad = bytearray(raw)
    bad[-1] ^= 1
    for candidate in (b"", b"not an NWP", bytes(bad)):
        with pytest.raises(ValueError):
            check.verify_package(source, candidate)


@pytest.mark.parametrize("optional_offer", [False, True])
def test_valid_optional_profile_envelopes_reject_through_public_api(control, optional_offer):
    source, raw = control
    package = nwp.decode_package(raw)
    changes = ({"optional_profile_id": nwp.OPTIONAL_PROFILE_WAVE_OPS,
                "optional_requirements_digest": nwp.OPTIONAL_PROFILE_WAVE_OPS_DIGEST}
               if optional_offer else
               {"profile_id": nwp.OPTIONAL_PROFILE_WAVE_OPS,
                "requirements_digest": nwp.OPTIONAL_PROFILE_WAVE_OPS_DIGEST})
    capability = replace(package.capability, **changes)
    package.capability = replace(capability, profile_fingerprint=capability.computed_profile_fingerprint())
    candidate = nwp.encode_package(package)
    # These are valid general NWP profiles. This direct stock scope must
    # reject them even when resources, raw shader bytes and schedule agree.
    assert nwp.decode_package(candidate).capability == package.capability
    with pytest.raises(ValueError, match="ordinary Common profile required"):
        check.verify_package(source, candidate)


def test_frozen_two_pixel_roles_windows_and_fresh_reentry(control):
    source, _ = control
    document, errors = compiler.parse_graph_text(source.decode(), source_name="stock.nwgraph")
    assert not errors
    root = document.nodes["film"]
    oracle = film.FrameOracle(document, root)
    assert [light.type for light in oracle.scene.lights.values()] == ["point", "point"]
    red = ((.37479574, .10633421, .41612995, .065), (.41238971, .11980521, .46719493, .065))
    depth = (1.269724, 1.401350)
    for pixel, expected_red, expected_depth in zip(check.PIXELS, red, depth, strict=True):
        x, y = pixel
        observations = {}
        for tick in check.TICKS:
            rgba, depths, _ = oracle.sample(tick, (x, y, x + 1, y + 1))
            assert rgba[0] == pytest.approx(expected_red[tick // 1200], abs=1e-8, rel=0)
            assert depths[0] == pytest.approx(expected_depth, abs=1e-6, rel=0)
            assert rgba[3] == 2.0  # CPU-only raw bloom behavior, never a native alpha oracle.
            record = (tuple(rgba), tuple(depths))
            assert record == observations.setdefault(tick // 1200, record)
        for tick in (2400, 0):
            fresh = film.FrameOracle(document, root)
            rgba, depths, _ = fresh.sample(tick, (x, y, x + 1, y + 1))
            assert (tuple(rgba), tuple(depths)) == observations[tick // 1200]
