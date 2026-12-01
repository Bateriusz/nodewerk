"""Run real NW-17 transfer shader math on CPU, never Streamline or a physical GPU.

Usage: python tests/nw17_transfer_software.py --dxc PATH
"""
from __future__ import annotations

import argparse
import ctypes as C
from pathlib import Path
import struct
import subprocess
import tempfile

from nw17_film_software import I, P, SSBO, U, UBO, Z, LlvmPipe

SOURCE = Path(__file__).resolve().parents[1] / "shaders/nw17/reconstruction_io.hlsl"
TEXTURE_2D, RGBA, RED, RG, FLOAT = 0x0DE1, 0x1908, 0x1903, 0x8227, 0x1406
RGBA32F, RG32F, R32F = 0x8814, 0x8230, 0x822E


def run(dxc: str, work: Path) -> None:
    context = LlvmPipe()  # rejects non-software renderers before any dispatch
    gl = context.gl
    programs = {}
    for entry in ("DlssInputs", "DlssOutput"):
        common = [dxc, "-Ges", "-WX", "-O3", "-T", "cs_6_0", "-E", entry]
        subprocess.run([*common, "-Fo", str(work / (entry + ".dxil")), str(SOURCE)], check=True)
        spv = work / (entry + ".spv")
        # SPIR-V has no D3D root signature; DXC reports the ignored D3D-only
        # attribute as an optional warning when compiling the software arm.
        subprocess.run([dxc, "-O3", "-T", "cs_6_0", "-E", entry, "-spirv",
                        "-fspv-target-env=vulkan1.1", "-Fo", str(spv), str(SOURCE)], check=True)
        programs[entry] = context.shader(spv, entry)

    def texture(slot, fmt, size):
        obj = U()
        gl("glGenTextures", None, I, P)(1, C.byref(obj))
        gl("glBindTexture", None, U, U)(TEXTURE_2D, obj)
        gl("glTexStorage2D", None, U, I, U, I, I)(TEXTURE_2D, 1, fmt, *size)
        gl("glBindImageTexture", None, U, U, I, C.c_bool, I, U, U)(slot, obj, 0, False, 0, 0x88BA, fmt)
        return obj

    def pixels(obj, fmt, count):
        gl("glBindTexture", None, U, U)(TEXTURE_2D, obj)
        out = (C.c_float * count)()
        gl("glGetTexImage", None, U, I, U, U, P)(TEXTURE_2D, 0, fmt, FLOAT, out)
        return list(out)

    small, large = (4, 2), (8, 4)
    constants = context.buffer(UBO, 0, bytes(32))
    source = context.buffer(SSBO, 0, struct.pack("<4f", .5, .2, .7, 1) * 8)
    context.buffer(SSBO, 1, struct.pack("<4f", .25, -2, .5, .6) * 8)
    packed = context.buffer(SSBO, 6, bytes(32 * 16 + 8))
    hdr_in, depth, motion, hdr_out, bias = [
        texture(slot, fmt, extent) for slot, fmt, extent in
        [(2, RGBA32F, small), (3, R32F, small), (4, RG32F, small),
         (5, RGBA32F, large), (7, R32F, small)]
    ]

    def dispatch(entry, size, mode):
        data = struct.pack("<IIIff", *size, mode, 2, 2)
        gl("glBindBuffer", None, U, U)(UBO, constants)
        gl("glBufferSubData", None, U, Z, Z, P)(UBO, 0, len(data), C.create_string_buffer(data))
        context.dispatch(programs[entry], (1, 1, 1))

    def image():
        data = C.create_string_buffer(32 * 16 + 8)
        gl("glBindBuffer", None, U, U)(SSBO, packed)
        gl("glGetBufferSubData", None, U, Z, Z, P)(SSBO, 0, len(data), data)
        return data.raw

    dispatch("DlssOutput", large, 2)
    dispatch("DlssInputs", small, 32 * 16)
    assert abs(pixels(hdr_in, RGBA, 32)[1] - .2) < 1e-5
    assert pixels(depth, RED, 8) == [.25] * 8
    assert pixels(motion, RG, 16) == [-.5, .25] * 8
    assert abs(pixels(bias, RED, 8)[0] - .6) < 1e-5

    for written_rows in (0, 3, 4):
        dispatch("DlssOutput", large, 2)  # prime fresh output; never reuse an old SDK image
        assert pixels(hdr_out, RGBA, 128)[:4] == [-65504.0] * 3 + [1.0]
        if written_rows:
            # Inject a known HDR rectangle instead of running (or faking proof of) inference.
            data = struct.pack("<4f", .5, 0, 1.5, 0) * (8 * written_rows)
            gl("glBindTexture", None, U, U)(TEXTURE_2D, hdr_out)
            gl("glTexSubImage2D", None, U, I, I, I, I, I, U, U, P)(
                TEXTURE_2D, 0, 0, 0, 8, written_rows, RGBA, FLOAT, C.create_string_buffer(data))
            gl("glMemoryBarrier", None, U)(0xFFFFFFFF)
        dispatch("DlssOutput", large, 1)
        result = image()
        assert struct.unpack_from("<2I", result, 32 * 16) == (0, int(written_rows < 4))
        if written_rows:
            first = struct.unpack_from("<4f", result)
            assert all(abs(a - b) < 1e-5 for a, b in zip(first, (.5 ** .5, 0, .75 ** .5, 1)))
        if written_rows < 4:
            assert struct.unpack_from("<4f", result, 31 * 16) == (1, 0, 1, -1)

    dispatch("DlssOutput", large, 2)
    data = struct.pack("<4f", 100000, 65504, .7, 1)
    gl("glBindBuffer", None, U, U)(SSBO, source)
    gl("glBufferSubData", None, U, Z, Z, P)(SSBO, 0, len(data), C.create_string_buffer(data))
    dispatch("DlssInputs", small, 32 * 16)
    assert pixels(hdr_in, RGBA, 32)[:4] == [0, 0, 0, 1]
    assert struct.unpack_from("<2I", image(), 32 * 16) == (1, 0)
    dispatch("DlssOutput", large, 1)
    assert struct.unpack_from("<4f", image()) == (1, 0, 1, -1)

    print("LLVMPipe transfer PASS: HDR, depth, UV motion and bias; absent/partial/full output, tone and FP16 range failure. No vendor eval.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dxc", required=True, type=Path)
    with tempfile.TemporaryDirectory(prefix="nw17-transfer-") as workdir:
        run(str(parser.parse_args().dxc.resolve()), Path(workdir))
