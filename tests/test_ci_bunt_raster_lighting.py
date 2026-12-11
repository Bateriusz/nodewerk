"""Finite lighting predicates with synthetic buffers; no GPU evidence here."""
from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/ci"))
import bunt_raster_lighting as lighting


def controls(folder):
    files = {}
    for name, _ in lighting.CASES:
        pixels = [(0., 0., 0., 1.)] * (64 * 48)
        if name.startswith("source-room"):
            value = .5 if name.endswith("mixed") else .25
            pixels[:64] = [(value, 0., 0., 1.)] * 64
        else:
            for x, y, red in lighting.PROBES:
                # Deliberately use RGBA8-rounded inputs as actual presented
                # readback does, while the independent expected math is float.
                rgb = {"neutral-stock-point": (red, 0, 0), "neutral-directional": (0, .125, .5),
                       "neutral-mixed": (red, .125, .5), "neutral-reversed": (red, .125, 0)}[name]
                pixels[y * 64 + x] = (*[round(v * 255) / 255 for v in rgb], 1.)
        path = folder / (name + ".rgba32f")
        path.write_bytes(b"".join(struct.pack("<4f", *row) for row in pixels))
        files[name] = path
    return files


def test_fixed_controls_accept_quantization_and_require_the_source_room_pair(tmp_path):
    files = controls(tmp_path)
    result = lighting.verify(files)
    assert result["ordinary_source_frames"] == 6 and result["source_room_changed_pixels"] == 64
    assert result["source_room_maximum_rgb_difference"] == .25
    files["source-room-mixed"].write_bytes(files["source-room-point"].read_bytes())
    with pytest.raises(ValueError, match="does not show the directional term"):
        lighting.verify(files)


@pytest.mark.parametrize("name,channel,value", [
    ("neutral-mixed", 0, 0), ("neutral-mixed", 1, 0), ("neutral-mixed", 2, 0),
    ("neutral-reversed", 2, .5), ("neutral-directional", 0, .25),
    ("neutral-directional", 3, 0), ("source-room-point", 0, float("nan")),
])
def test_missing_point_ambient_direction_sign_and_invalid_pixels_fail(tmp_path, name, channel, value):
    files = controls(tmp_path)
    raw = bytearray(files[name].read_bytes())
    x, y, _ = lighting.PROBES[0]
    struct.pack_into("<f", raw, (y * 64 + x) * 16 + channel * 4, value)
    files[name].write_bytes(raw)
    with pytest.raises(ValueError):
        lighting.verify(files)


def test_incomplete_or_extra_frames_cannot_qualify(tmp_path):
    files = controls(tmp_path)
    with pytest.raises(ValueError, match="incomplete ordinary frame set"):
        lighting.verify({**files, "extra": files["neutral-mixed"]})
    path = files["neutral-mixed"]
    path.write_bytes(path.read_bytes()[:-1])
    with pytest.raises(ValueError, match="incomplete RGBA32F frame"):
        lighting.verify(files)
