"""Frozen motion predicates and first-failure protocol; no simulated GPU claim."""
from copy import deepcopy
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
import nwp_package as nwp
from test_ci_channels15_native import structural_program

SPEC = json.loads((native.FIXTURES / "motion-lit-spec.json").read_bytes())


def control_frame(source, tick):
    """Populate only published selected pixels for the comparator protocol."""
    row = next(r for r in SPEC["pixel_controls"] if (r["source"], r["tick"]) == (source, tick))
    width, height = row["extent"]
    raw = bytearray(struct.pack("<4f", 0., 0., 0., 1.) * (width*height))
    for pixel in [*row["pixels"], row["base_pixel"]]:
        x, y = pixel["pixel"]
        struct.pack_into("<4f", raw, 16*(x+width*y), *(c/255 for c in pixel["rgba8"]))
    return bytes(raw)


def test_frozen_motion_pixels_keep_two_codes_and_directional_attenuation_repair():
    assert sum(len(row["pixels"]) for row in SPEC["pixel_controls"]) == 41
    for row in SPEC["pixel_controls"]:
        actual = native.check_motion(control_frame(row["source"], row["tick"]), SPEC, row["source"], row["tick"])
        assert len(actual) == len(row["pixels"])
    raw = bytearray(control_frame("neutral", 6000))
    assert SPEC["directional_attenuation_repair"]["correct_rgba8"] == [95, 178, 249, 255]
    for red in (93, 97):
        struct.pack_into("<f", raw, 16*(44+96*44), red/255)
        native.check_motion(bytes(raw), SPEC, "neutral", 6000)
    struct.pack_into("<f", raw, 16*(44+96*44), 98/255)
    with pytest.raises(ValueError, match="control 44,44 differs"):
        native.check_motion(bytes(raw), SPEC, "neutral", 6000)
    struct.pack_into("<4f", raw, 16*(44+96*44), *(c/255 for c in (82, 154, 216, 255)))
    with pytest.raises(ValueError, match="control 44,44 differs"):
        native.check_motion(bytes(raw), SPEC, "neutral", 6000)
    changed = deepcopy(SPEC)
    changed["pixel_controls"][0]["tolerance_codes"] = 3
    with pytest.raises(ValueError, match="two-code tolerance"):
        native.check_motion(control_frame("neutral", 6000), changed, "neutral", 6000)


@pytest.mark.parametrize("control", ["nan", "inf", "negative", "greater-one", "alpha", "nonunorm", "base", "truncated"])
def test_motion_comparator_checks_every_pixel_outside_the_selected_controls(control):
    raw = bytearray(control_frame("neutral", 6000))
    if control == "truncated": raw = raw[:-4]
    else:
        offset = 12 if control == "alpha" else 16*(2+96*2) if control == "base" else 0
        value = {"nan": float("nan"), "inf": float("inf"), "negative": -.1,
                 "greater-one": 1.1, "alpha": 0., "nonunorm": .5, "base": 1/255}[control]
        struct.pack_into("<f", raw, offset, value)
    with pytest.raises(ValueError):
        native.check_motion(bytes(raw), SPEC, "neutral", 6000)


@pytest.mark.parametrize("failure", ["none", "first-a", "stale-b", "seek", "source", "deadline"])
def test_motion_caller_preserves_first_a_and_stops_before_the_next_request(tmp_path, monkeypatch, failure):
    receipt = {"sessions": [{"old_prefix": i} for i in range(6)], "frames_submitted": 8, "frames_captured": 8}
    deadline = native.time.monotonic() + 30
    neutral, source = tmp_path / "neutral.nwp", tmp_path / "source.nwp"
    a = control_frame("neutral", 6000)
    calls = []
    def capture(reader, package, ticks, folder, observed, shared_deadline, **options):
        assert observed is receipt and shared_deadline == deadline
        assert options["frame_budget"] == 13 and options["reload_after_first"] is None
        assert options["validation"] and options["observe_native_failure"]
        label = "neutral" if package == neutral else "source"
        assert options["extent"] == ((96, 96) if label == "neutral" else (256, 192))
        calls.append((package, ticks))
        body = {"events": [], "unit_protocol_only": True}
        receipt["sessions"].append(body)
        folder.mkdir()
        for index, tick in enumerate(ticks):
            data = control_frame(label, tick)
            if label == "neutral" and index == 0 and failure == "first-a": data = b"\0" * len(data)
            if label == "neutral" and index == 1 and failure == "stale-b": data = a
            if label == "neutral" and index == 2 and failure == "seek":
                # Valid UNORM outside selected pixels. The selected predicates
                # still pass, but exact A/B/A must reject this real difference.
                changed = bytearray(data); struct.pack_into("<f", changed, 0, 1/255); data = bytes(changed)
            if label == "source" and failure == "source": data = b"\0" * len(data)
            if label == "neutral" and index == 1:
                assert (folder / "first-6000.rgba32f").read_bytes() == a
                if failure == "deadline":
                    native.remaining(native.time.monotonic()-1)
            path = folder / f"tick_{tick}.rgba32f"
            path.write_bytes(data)  # Deliberately overwrites A on the third request.
            receipt["frames_submitted"] += 1
            receipt["frames_captured"] += 1
            body["events"].append({"event": "rendered", "tick": tick})
            options["on_frame"](tick, path)
        return body
    monkeypatch.setattr(native.host, "capture_session", capture)
    def run(): native.observe_motion(tmp_path / "reader", neutral, source, tmp_path, receipt, deadline, SPEC)
    if failure == "none":
        run()
        assert calls == [(neutral, (6000, 21000, 6000)), (source, (85434, 114782))]
        assert receipt["frames_submitted"] == receipt["frames_captured"] == 13
        assert len(receipt["sessions"]) == 8 and len(receipt["semantic_controls"]) == 5
        comparison = receipt["motion_seek_comparison"]
        assert comparison["first_sha256"] == comparison["seek_sha256"] != comparison["middle_sha256"]
        assert comparison["bytes_compared"] == 147456
        assert sum(p.stat().st_size for p in tmp_path.glob("*/*.rgba32f")) == 2015232
    else:
        with pytest.raises(ValueError): run()
        frames = {"first-a": 9, "stale-b": 10, "seek": 11, "source": 12, "deadline": 9}
        assert receipt["frames_submitted"] == receipt["frames_captured"] == frames[failure]
        assert len(calls) == (2 if failure == "source" else 1)
        if failure != "first-a":
            assert (tmp_path / "motion-neutral/first-6000.rgba32f").read_bytes() == a


def test_motion_stage_uses_ordinary_source_reconstruction_with_the_existing_deadline(tmp_path, monkeypatch):
    deadline = native.time.monotonic() + 30
    receipt = {"ordinary_sources": []}
    calls = []
    def command(argv, *, cwd, log, timeout):
        assert cwd == ROOT and 0 < timeout <= 30
        assert argv[2] == "compile-package" and "--allow-test-payloads" not in argv and "--allow-unpinned-dxc" not in argv
        source, package = argv[3:5]
        report = argv[-1]
        document = compiler.load_graph(source)
        extent = (96, 96) if source.stem == "neutral-motion-lit" else (256, 192)
        model, _, build = structural_program(document, static=True, extent=extent)
        package.write_bytes(nwp.encode_package(model))
        report.write_text(json.dumps(build))
        calls.append(source.stem)
    def observe(reader, neutral, source, out, actual, shared_deadline, spec):
        assert actual is receipt and shared_deadline == deadline and spec == SPEC
        assert (neutral.name, source.name) == ("neutral-motion-lit.nwp", "bwsquare-motion-source.nwp")
    monkeypatch.setattr(native.host, "command", command)
    monkeypatch.setattr(native, "observe_motion", observe)
    native.run_motion(SimpleNamespace(out=tmp_path, dxc=tmp_path / "dxc.exe"), tmp_path / "reader.exe", receipt, deadline)
    assert calls == list(native.MOTION_SOURCES)
    assert all(row["retained_version"] == 5 and row["resources"] == 40 and row["roots"] == 10
               for row in receipt["ordinary_sources"])
    assert receipt["motion_spec_sha256"] == native.MOTION_HASHES["motion-lit-spec.json"]
