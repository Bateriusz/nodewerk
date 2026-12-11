"""Source6 observer controls; synthetic comparator bytes are not native proof."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import struct
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import channels15_native as native
import nw03_compiler as compiler
import nwp_package as wire
from test_ci_channels15_native import structural_program

SPEC = json.loads((native.FIXTURES / "two-light-spec.json").read_bytes())


def control_frame(source):
    """Place the frozen predicate values in artificial bytes, not a render."""
    group, = [row for row in SPEC["pixel_controls"] if row["source"] == source]
    raw = bytearray(struct.pack("<4f", 0., 0., 0., 1.) * (96 * 96))
    for row in group["pixels"]:
        x, y = row["pixel"]
        struct.pack_into("<4f", raw, 16 * (x + 96 * y), *(c / 255 for c in row["rgba8"]))
    return bytes(raw)


def test_two_light_frozen_controls_retained_prefix_and_exact_total_budget():
    for name, expected in native.TWO_LIGHT_HASHES.items():
        assert native.sha((native.FIXTURES / name).read_bytes()) == expected
    assert native.FRAME_BUDGET == 13 and native.CAPTURE_BYTES == 3506176
    assert native.TOTAL_FRAME_BUDGET == 16 and native.TOTAL_CAPTURE_BYTES == 3948544
    assert native.COMMAND_SECONDS == 360 and native.CLEANUP_SECONDS == 20
    for name in native.TWO_LIGHT_SOURCES:
        assert len(native.check_two_light(control_frame(name), SPEC, name)) == 12
    before, edited = (control_frame(name) for name in native.TWO_LIGHT_SOURCES)
    assert native.check_reload(before, edited, edited, frame_bytes=147456)["bytes_compared"] == 147456
    with pytest.raises(ValueError, match="missing or duplicate"):
        native.check_two_light(edited, SPEC, "bwsquare-two-point-source")


@pytest.mark.parametrize("failure", ["wrong-policy", "nonfinite", "nonunorm", "alpha", "extent", "background"])
def test_two_light_comparator_rejects_bad_output_without_refitting_controls(failure):
    raw = bytearray(control_frame(native.TWO_LIGHT_SOURCES[0]))
    if failure == "wrong-policy": raw = control_frame(native.TWO_LIGHT_SOURCES[1])
    elif failure == "nonfinite": struct.pack_into("<f", raw, 0, float("nan"))
    elif failure == "nonunorm": struct.pack_into("<f", raw, 0, .5)
    elif failure == "alpha": struct.pack_into("<f", raw, 12, 0.)
    elif failure == "extent": raw = raw[:-16]
    else: struct.pack_into("<f", raw, 16 * (2 + 96 * 2), 1 / 255)
    with pytest.raises(ValueError):
        native.check_two_light(raw, SPEC, native.TWO_LIGHT_SOURCES[0])


def test_shadow_edit_reconstruction_requires_both_ps_roles_and_full25_dispatches():
    docs = [compiler.load_graph(native.FIXTURES / (name + ".nwgraph")) for name in native.TWO_LIGHT_SOURCES]
    (before, first, report), (edited, second, _) = [structural_program(d, static=True, extent=(96, 96)) for d in docs]
    assert native.check_source_package(docs[0], before, report, static=True, extent=(96, 96)) == first
    assert native.check_two_light_edit(before, edited, first, second) == 25
    with pytest.raises(ValueError, match="both light pixel"):
        native.check_two_light_edit(before, replace(edited, shaders=before.shaders), first, second)
    changed = list(edited.shaders)
    index = next(i for i, row in enumerate(changed) if row.shader_id == 2027)
    changed[index] = before.shaders[index]
    with pytest.raises(ValueError, match="both light pixel"):
        native.check_two_light_edit(before, replace(edited, shaders=changed), first, second)
    with pytest.raises(ValueError, match="fixed program"):
        native.check_two_light_edit(before, replace(edited, initialization=edited.initialization[:-1]), first, second)
    with pytest.raises(ValueError, match="compiled role does not match"):
        native.check_source_package(docs[1], before, report, static=True, extent=(96, 96))


@pytest.mark.parametrize("failure", ["none", "first", "hot", "cold-bytes", "bad-prefix", "skipped-init"])
def test_two_light_append_preserves13_prefix_and_stops_at_first_new_failure(tmp_path, monkeypatch, failure):
    before, edited = (control_frame(name) for name in native.TWO_LIGHT_SOURCES)
    prefix = [{"existing_session": i} for i in range(8)]
    receipt = {"sessions": deepcopy(prefix), "frames_submitted": 13, "frames_captured": 13,
               "motion_first_a": {"sha256": "preserved"}, "semantic_controls": {"existing": "preserved"}}
    if failure == "bad-prefix": receipt["frames_captured"] = 12
    original, changed = tmp_path / "original.nwp", tmp_path / "edited.nwp"
    deadline = native.time.monotonic() + 20
    calls = []
    def capture(reader, package, ticks, folder, observed, shared_deadline, **options):
        assert observed is receipt and shared_deadline == deadline
        assert options["frame_budget"] == 16 and options["extent"] == (96, 96)
        assert options["validation"] and options["observe_native_failure"]
        assert options["reload_after_first"] == ((changed, 25) if package == original else None)
        calls.append((package, ticks)); folder.mkdir()
        receipt["sessions"].append({"synthetic_protocol_only": True})
        for i, tick in enumerate(ticks):
            assert tick == 6000
            data = before if package == original and i == 0 else edited
            if failure == "first" and package == original and i == 0: data = edited
            if failure == "hot" and package == original and i == 1: data = before
            if failure == "cold-bytes" and package == changed:
                data = bytearray(data); struct.pack_into("<f", data, 0, 1 / 255)
            path = folder / ("before-edit.rgba32f" if package == original and i == 0 else "tick_6000.rgba32f")
            path.write_bytes(data)
            receipt["frames_submitted"] += 1; receipt["frames_captured"] += 1
            options["on_frame"](tick, path)
    monkeypatch.setattr(native.host, "capture_session", capture)
    def observe():
        native.observe_two_light(tmp_path / "reader", original, changed,
                                 24 if failure == "skipped-init" else 25,
                                 tmp_path, receipt, deadline, SPEC)
    if failure == "none":
        observe()
        assert calls == [(original, (6000, 6000)), (changed, (6000,))]
        assert receipt["frames_submitted"] == receipt["frames_captured"] == 16
        assert len(receipt["sessions"]) == 10
        assert receipt["two_light_edited_comparison"]["bytes_compared"] == 147456
    else:
        with pytest.raises(ValueError): observe()
        assert len(calls) == (0 if failure in ("bad-prefix", "skipped-init") else 2 if failure == "cold-bytes" else 1)
        assert receipt["frames_submitted"] == {"first": 14, "hot": 15, "cold-bytes": 16,
                                                "bad-prefix": 13, "skipped-init": 13}[failure]
    assert receipt["sessions"][:8] == prefix
    assert receipt["motion_first_a"] == {"sha256": "preserved"}
    assert receipt["semantic_controls"]["existing"] == "preserved"


def test_two_light_preparation_compiles_only_two_neutral_packages_and_reuses_one_deadline(tmp_path, monkeypatch):
    out = tmp_path / "out"; out.mkdir()
    args = SimpleNamespace(out=out, dxc=tmp_path / "dxc")
    deadline = native.time.monotonic() + 30
    commands = []
    receipt = {"ordinary_sources": []}
    def command(argv, *, cwd, log, timeout):
        assert 0 < timeout <= 30 and cwd == ROOT
        source, package = Path(argv[3]), Path(argv[4])
        assert source.stem in native.TWO_LIGHT_SOURCES
        commands.append(source.stem)
        document = compiler.load_graph(source)
        model, _, report = structural_program(document, static=True, extent=(96, 96))
        package.write_bytes(wire.encode_package(model))
        Path(argv[-1]).write_text(json.dumps(report))
    observed = []
    def observe(reader, original, edited, dispatches, folder, same_receipt, shared_deadline, spec):
        assert dispatches == 25 and folder == out and same_receipt is receipt and shared_deadline == deadline
        observed.append((original.name, edited.name))
    monkeypatch.setattr(native.host, "command", command)
    monkeypatch.setattr(native, "observe_two_light", observe)
    native.run_two_light(args, tmp_path / "reader", receipt, deadline)
    assert commands == list(native.TWO_LIGHT_SOURCES)
    assert len(observed) == 1 and len(receipt["ordinary_sources"]) == 2
    assert all(r["source_renderer_version"] == 6 and r["retained_version"] == 5 for r in receipt["ordinary_sources"])
    assert "deferred-to-source-adoption" in receipt["two_light_source_native"]
    assert (out / "bwsquare-two-point-source.nwgraph").is_file()
    assert not (out / "bwsquare-two-point-source.nwp").exists()
