"""Portable checks of the spatial observer; synthetic buffers are not GPU proof."""
from copy import deepcopy
from pathlib import Path
import json
import shutil
import struct
import sys

import pytest
from test_nw06_raster_spatial_package import source_model

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import bunt_raster_spatial as spatial
import bunt_raster_spatial_reference as reference
import nwp_package as nwp


def input_image(width, height, shift=0):
    return reference.Image(width, height, tuple(
        ((3*x + 5*y + shift) % 173, (11*x + 2*y + shift) % 191,
         (7*x + 13*y + shift) % 149) for y in range(height) for x in range(width)))


def capture_file(path, image, rect, late):
    path.parent.mkdir(parents=True, exist_ok=True)
    x0, y0, width, height = rect
    assert (image.width, image.height) == (width, height)
    values = reference.float32(reference.values(image, late))
    rows = [(0., 0., 0., 1.)] * (spatial.WIDTH * spatial.HEIGHT)
    for y in range(height):
        for x in range(width):
            rows[(y+y0)*spatial.WIDTH+x+x0] = (*values.pixels[y*width+x], 1.)
    path.write_bytes(b"".join(struct.pack("<4f", *row) for row in rows))
    return path


def prepare(directory):
    for name in ("neutral-recipe.json", "source-recipe.json"):
        shutil.copyfile(ROOT / spatial.FIXTURES / name, directory / name)
    packages = {}
    for name in spatial.VARIANTS:
        packages[name] = directory / (name + ".nwp")
        packages[name].write_bytes(name.encode())
    # Keep the actual ordinary source/lowering and strict NWP wire path for
    # INIT accounting. Structural DXIL avoids introducing a compiler/GPU
    # prerequisite into this scheduling regression; no opcode is fabricated.
    packages["neutral-filter-b"].write_bytes(nwp.encode_package(source_model("neutral-filter-b")))
    source_off = directory / "source-off.nwp"
    source_off.write_bytes(b"unfiltered-source")
    return packages, source_off


@pytest.mark.parametrize("mutation", ["short", "nan", "alpha", "bars", "off-lattice"])
def test_spatial_input_rejects_missing_pixels_and_invalid_stores(tmp_path, mutation):
    path = capture_file(tmp_path / "off.rgba32f", input_image(48, 48),
                        spatial.NEUTRAL_RECT, spatial.NEUTRAL_LATE)
    raw = bytearray(path.read_bytes())
    if mutation == "short":
        del raw[-4:]
    else:
        index, channel, value = {
            "nan": (8, 0, float("nan")), "alpha": (8, 3, 0.),
            "bars": (0, 0, 1.), "off-lattice": (8, 0, .1234567),
        }[mutation]
        struct.pack_into("<f", raw, index*16+channel*4, value)
    path.write_bytes(raw)
    with pytest.raises(ValueError):
        spatial.input_codes(path, spatial.NEUTRAL_RECT, spatial.NEUTRAL_LATE)


def test_spatial_observer_checks_value_and_lattice_separately(tmp_path):
    base = input_image(48, 48)
    recipe = json.loads((ROOT / spatial.FIXTURES / "neutral-recipe.json").read_bytes())
    codes, trace = reference.render(base, recipe)
    path = capture_file(tmp_path / "correct.rgba32f", codes, spatial.NEUTRAL_RECT, spatial.NEUTRAL_LATE)
    assert spatial.check_output(path, spatial.NEUTRAL_RECT, base, recipe, spatial.NEUTRAL_LATE)[
        "pixels_outside_value_tolerance"] == 0
    # Keep saturation and omit only final Q8. Its value error fits one code;
    # the independent store-lattice predicate must reject it.
    raw = bytearray(path.read_bytes())
    denominator = trace["combine_denominator"]
    for i, rgb in enumerate(trace["combine_numerator"].pixels):
        values = [min(value / denominator, 255) * factor / 65025
                  for value, factor in zip(rgb, spatial.NEUTRAL_LATE, strict=True)]
        struct.pack_into("<3f", raw, ((i//48)*64+i%48+8)*16, *values)
    path.write_bytes(raw)
    actual = spatial.read_capture(path, spatial.NEUTRAL_RECT)
    assert reference.compare(actual, reference.values(codes, spatial.NEUTRAL_LATE),
                             spatial.NEUTRAL_LATE)["pixels_outside_value_tolerance"] == 0
    with pytest.raises(ValueError, match="omitted a nearest-half-up"):
        spatial.check_output(path, spatial.NEUTRAL_RECT, base, recipe, spatial.NEUTRAL_LATE)


def exercise_observer(directory, mutation=None):
    packages, source_off = prepare(directory)
    neutral, edited, source = spatial.recipes(directory)
    bases = {"neutral": input_image(48, 48), 87270: input_image(64, 48),
             40000: input_image(64, 48, 23)}
    unfiltered = capture_file(directory / "existing-source-87270.rgba32f", bases[87270],
                              spatial.SOURCE_RECT, spatial.SOURCE_LATE[87270])
    receipt = {"frames_submitted": 22, "frames_captured": 22, "sessions": [{} for _ in range(14)]}
    calls = []

    def fake_capture(reader, package, ticks, folder, actual_receipt, deadline, **kwargs):
        assert actual_receipt is receipt and deadline == 12345
        assert kwargs["validation"] is True and kwargs["frame_budget"] == 30
        assert "offline_frame_wait_ms" not in kwargs  # Existing default 5000 ms remains.
        if package == packages["neutral-filter-a"]:
            assert kwargs["reload_after_first"] == (packages["neutral-filter-b"], 8)
        calls.append((package.stem, ticks, kwargs.get("reload_after_first")))
        receipt["sessions"].append({})
        for index, tick in enumerate(ticks):
            if package == source_off:
                codes, rect, late = bases[tick], spatial.SOURCE_RECT, spatial.SOURCE_LATE[tick]
            elif package == packages["neutral-off"]:
                codes, rect, late = bases["neutral"], spatial.NEUTRAL_RECT, spatial.NEUTRAL_LATE
            elif package == packages["source-filter"]:
                selected_tick = 87270 if mutation == "stale-middle" and index == 1 else tick
                codes, _ = reference.render(bases[selected_tick], source)
                rect, late = spatial.SOURCE_RECT, spatial.SOURCE_LATE[tick]
            else:
                recipe = neutral if package == packages["neutral-filter-a"] and index == 0 else edited
                codes, _ = reference.render(bases["neutral"], recipe)
                rect, late = spatial.NEUTRAL_RECT, spatial.NEUTRAL_LATE
            name = "before-edit" if index == 0 and kwargs.get("reload_after_first") else f"tick_{tick}"
            path = capture_file(folder / (name + ".rgba32f"), codes, rect, late)
            if mutation == "first-frame" and package == packages["neutral-off"]:
                raw = bytearray(path.read_bytes()); struct.pack_into("<f", raw, 3*4, 0.); path.write_bytes(raw)
            if mutation == "cold" and package == packages["neutral-filter-b"]:
                raw = bytearray(path.read_bytes()); struct.pack_into("<f", raw, 8*16, .7); path.write_bytes(raw)
            if mutation == "return" and package == packages["source-filter"] and index == 2:
                raw = bytearray(path.read_bytes())
                # Remain inside both predicates but differ bytewise from first capture.
                rgb = struct.unpack_from("<f", raw, 0)[0]
                struct.pack_into("<f", raw, 0, rgb + 1e-8); path.write_bytes(raw)
            receipt["frames_submitted"] += 1
            receipt["frames_captured"] += 1
            kwargs["on_frame"](tick, path)

    if mutation:
        with pytest.raises(ValueError):
            spatial.observe("reader", packages, source_off, unfiltered, directory, receipt, 12345, fake_capture)
    else:
        readbacks = spatial.observe("reader", packages, source_off, unfiltered,
                                     directory, receipt, 12345, fake_capture)
        assert readbacks["source-filter-0"].read_bytes() == readbacks["source-filter-2"].read_bytes()
        assert readbacks["source-filter-0"] != readbacks["source-filter-2"]
    return receipt, calls


def test_spatial_observer_preserves_the_eight_frames_five_sessions_and_reload(tmp_path):
    receipt, calls = exercise_observer(tmp_path)
    assert (receipt["frames_submitted"], receipt["frames_captured"], len(receipt["sessions"])) == (30, 30, 19)
    assert [(name, ticks) for name, ticks, _ in calls] == [
        ("neutral-off", (0,)), ("neutral-filter-a", (0, 0)), ("neutral-filter-b", (0,)),
        ("source-off", (40000,)), ("source-filter", (87270, 40000, 87270))]
    assert calls[1][2] == (tmp_path / "neutral-filter-b.nwp", 8)
    assert receipt["spatial"]["pre_late_branch_changed_gt_one_code_pixels"] > 0
    assert receipt["spatial"]["hot_cold_bytes_equal"] and receipt["spatial"]["repeated_87270_bytes_equal"]


@pytest.mark.parametrize("mutation", ["first-frame", "cold", "stale-middle", "return"])
def test_spatial_observer_stops_at_the_first_invalid_capture(tmp_path, mutation):
    receipt, calls = exercise_observer(tmp_path, mutation)
    assert receipt["spatial"]["status"] == "capturing"
    assert len(calls) == {"first-frame": 1, "cold": 3, "stale-middle": 5, "return": 5}[mutation]
    assert receipt["frames_submitted"] == {"first-frame": 23, "cold": 26, "stale-middle": 29, "return": 30}[mutation]


def test_spatial_sources_are_bound_before_ordinary_compilation(tmp_path):
    repo = tmp_path / "source"
    fixtures = repo / spatial.FIXTURES
    shutil.copytree(ROOT / spatial.FIXTURES, fixtures)
    output = tmp_path / "out"; output.mkdir()
    closure = {spatial.FIXTURES + "/" + path.name: spatial.sha(path.read_bytes()) for path in fixtures.iterdir()}
    source = fixtures / "source-filter.nwgraph"
    source.write_bytes(source.read_bytes() + b"\n")
    calls = []
    with pytest.raises(ValueError, match="frozen source/numerical member changed"):
        spatial.compile_packages(repo, output, closure, "dxc", lambda *a, **k: calls.append(a), {})
    assert not calls
