"""Disposable receiver controls and the exact opt-in Windows INIT singleton."""
from dataclasses import replace
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci"), str(ROOT / "tools/ci/pr_focused"), str(ROOT / "tests")]
import ordered_surfaces_native as witness
import nw06_retained_prototype as prototype
from test_nw06_retained_wire import standalone


@pytest.mark.skipif(sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true",
                    reason="requires the explicit exact-source Windows focused runner")
def test_ordered_surfaces_init_windows():
    witness.produce()


@pytest.fixture()
def synthetic_init(tmp_path):
    """CPU-generated transport controls; these are never native evidence."""
    document = witness.source_document()
    model = standalone(document=document)
    witness.bind_program(document, model, release=False)
    owner, expected = witness.expected_buffers(document, model)
    rows = []
    for role, (resource, raw) in expected.items():
        filename = f"surface_{owner}_{role}.bin"
        (tmp_path / filename).write_bytes(raw)
        rows.append(dict(owner=owner, resource=resource, bytes=len(raw), role=role, file=filename))
    manifest = dict(package_sha256="a"*64, all_readbacks_completed=True, buffers=rows)
    witness.native.save(tmp_path / "surface-init.json", manifest)
    return tmp_path, document, model, manifest, expected


def check(control):
    folder, document, model, _, _ = control
    return witness.check_init(folder, document, model, "a"*64)


def test_complete_neutral_init_mapping_is_order_independent_and_numerically_bounded(synthetic_init):
    folder, document, model, manifest, expected = synthetic_init
    observed = check(synthetic_init)
    assert observed["numeric"]["status"] == witness.NUMERIC_STATUS
    assert observed["numeric"]["absolute_limits"] == {"normal": 2e-5, "uv": 2e-5}
    assert observed["numeric"]["normal"]["different_words"] == 0
    assert observed["numeric"]["uv"]["different_words"] == 0
    assert len(observed["buffers"]) == len(expected) == 23
    assert {expected[f"image_{i}"][0] for i in range(4)} == {14, 17, 23, 26}
    manifest["buffers"].reverse()
    witness.native.save(folder / "surface-init.json", manifest)
    reordered = check(synthetic_init)
    assert reordered["buffers"] == observed["buffers"]
    assert reordered["manifest_sha256"] != observed["manifest_sha256"]


@pytest.mark.parametrize("mutation", ["duplicate", "missing", "foreign_owner", "swapped_resource", "path_escape",
                                    "package", "incomplete", "wrong_bytes"])
def test_init_report_rejects_foreign_or_incomplete_custody(synthetic_init, mutation):
    folder, _, _, manifest, _ = synthetic_init
    rows = manifest["buffers"]
    if mutation == "duplicate":
        rows[-1] = dict(rows[0])
    elif mutation == "missing":
        rows.pop()
    elif mutation == "foreign_owner":
        rows[0]["owner"] += 1
    elif mutation == "swapped_resource":
        rows[-1]["resource"] = rows[-2]["resource"]
    elif mutation == "path_escape":
        rows[0]["file"] = "../" + rows[0]["file"]
    elif mutation == "package":
        manifest["package_sha256"] = "b"*64
    elif mutation == "incomplete":
        manifest["all_readbacks_completed"] = False
    else:
        rows[0]["bytes"] -= 4
    witness.native.save(folder / "surface-init.json", manifest)
    with pytest.raises(ValueError):
        check(synthetic_init)


@pytest.mark.parametrize("role,offset", [("vertices", 0), ("indices", 4), ("arguments_16", 4), ("image_0", 0),
                                        ("image_1", 4*64), ("image_2", 4*80), ("image_3", 4*84)])
def test_exact_init_positions_indices_arguments_and_every_mip_are_checked(synthetic_init, role, offset):
    folder, _, _, manifest, _ = synthetic_init
    row, = (r for r in manifest["buffers"] if r["role"] == role)
    path = folder / row["file"]
    raw = bytearray(path.read_bytes())
    raw[offset] ^= 1
    path.write_bytes(raw)
    with pytest.raises(ValueError, match="canonical INIT position|exact INIT bytes"):
        check(synthetic_init)


@pytest.mark.parametrize("offset,name", ((12, "normal"), (24, "uv")))
def test_normals_and_uv_enforce_approved_local_bounds(synthetic_init, offset, name):
    folder, _, _, manifest, _ = synthetic_init
    row, = (r for r in manifest["buffers"] if r["role"] == "vertices")
    path = folder / row["file"]
    raw = bytearray(path.read_bytes())
    original, = struct.unpack_from("<f", raw, offset)
    struct.pack_into("<f", raw, offset, original+1e-5)
    path.write_bytes(raw)
    measured = check(synthetic_init)["numeric"]
    assert measured["status"] == witness.NUMERIC_STATUS
    assert 0 < measured[name]["max_absolute_difference"] <= 2e-5
    struct.pack_into("<f", raw, offset, original+3e-5)
    path.write_bytes(raw)
    with pytest.raises(ValueError, match=name + " exceeds the approved"):
        check(synthetic_init)
    struct.pack_into("<f", raw, offset, math.nan)
    path.write_bytes(raw)
    with pytest.raises(ValueError, match="nonfinite initialized vertex"):
        check(synthetic_init)


def test_native_neutral_source_retains_cap_cancellation_countermodel():
    document = witness.source_document()
    spec = json.loads(document.nodes["shell"].params["recipe"][0])
    assert (spec["sectors"], spec["stacks"], spec["uv_scale"]) == (27, 20, 4)
    assert spec["uv_offset"][0] == -4.423782229423523e-9
    scene = witness.retained.read(document)
    sphere = prototype.evaluate(scene.prototypes[1])
    assert sphere[0][6] == 0


def test_four_distinct_image_chains_reject_same_size_donors(synthetic_init):
    folder, _, _, manifest, expected = synthetic_init
    assert all(len(expected[f"image_{i}"][1]) == 4*(64+16+4+1) for i in range(4))
    assert len({sha256(expected[f"image_{i}"][1]).digest() for i in range(4)}) == 4
    images = {r["role"]: folder / r["file"] for r in manifest["buffers"] if r["role"].startswith("image_")}
    images["image_0"].write_bytes(images["image_1"].read_bytes())
    with pytest.raises(ValueError, match="exact INIT bytes differ: image_0"):
        check(synthetic_init)


def test_image_mips_preserve_15_bit_values_until_each_packing_step():
    recipe = json.loads(witness.source_document().nodes["image0"].params["recipe"][0])
    # A flat chain is a separate small closed-form control for the shared
    # hard-rectangle oracle and every complete packed mip's byte ordering.
    recipe["branches"][0]["rectangles"] = []
    color = recipe["branches"][0]["base_rgba8"]
    assert witness.image_bytes(recipe) == bytes(color) * (64+16+4+1)


def test_reconstructed_source_rejects_canonical_same_size_uv_packet_donor(synthetic_init):
    _, document, model, _, _ = synthetic_init
    old, = (p for p in model.parameters if p.type == prototype.TYPE and prototype.decode(p.value).spec.kind == "sphere")
    packet = prototype.decode(old.value)
    changed = prototype.payload(replace(packet.spec, uv_scale=2.), packet.owner, packet.ordinal)
    assert len(changed) == len(old.value)
    altered = replace(model, parameters=[replace(p, value=changed) if p == old else p for p in model.parameters])
    # Valid canonical typed data still needs its independently selected source.
    assert prototype.decode(changed).spec.uv_scale == 2.
    with pytest.raises(ValueError, match="independently lowered source: parameters"):
        witness.bind_program(document, altered, release=False)


def test_replay_coalesces_only_identical_source_and_byte_pairs(synthetic_init, monkeypatch):
    _, document, model, _, _ = synthetic_init
    calls = []
    class Replay:
        def __init__(self, _):
            pass
        def verify(self, **values):
            calls.append(values)
            return {"verified": sha256(values["actual_dxil"]).hexdigest()}
    class Tooling:
        def metrics(self):
            return {"observed": False}
    monkeypatch.setattr(witness, "RasterShaderReplay", Replay)
    original = witness.bind_program
    monkeypatch.setattr(witness, "bind_program", lambda doc, package, **kw: original(doc, package, release=False, **kw))
    result = witness.replay_program(document, model, Tooling())
    assert set(result["roles"]) == {str(shader.shader_id) for shader in model.shaders}
    assert len(calls) == result["distinct_program_byte_pairs"] <= len(model.shaders)
    # Change one duplicate-role blob. A distinct byte donor must be replayed.
    leaf = witness.retained.lower_program(document)
    pairs = {}
    duplicate = None
    for index, role in enumerate(leaf.shaders):
        generated = role.generated
        key = generated.hlsl, generated.entry_point, generated.target, generated.family, generated.thread_group
        if key in pairs:
            duplicate = index
            break
        pairs[key] = index
    assert duplicate is not None
    records = list(model.shaders)
    records[duplicate] = replace(records[duplicate], blob=records[duplicate].blob + b"donor")
    # Metadata reconstruction deliberately does not validate executable bytes;
    # the real RasterShaderReplay performs that independent receiving step.
    monkeypatch.setattr(witness, "bind_program", lambda doc, package, **kw: (leaf, None))
    before = len(calls)
    donor = witness.replay_program(document, replace(model, shaders=records), Tooling())
    assert donor["distinct_program_byte_pairs"] == result["distinct_program_byte_pairs"] + 1
    assert len(calls) - before == donor["distinct_program_byte_pairs"]
