"""Cross-language, checksummed whole-film NWP admission tests (not GPU tests)."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import shutil
import struct
import subprocess

import pytest

from test_nw03_compiler_fixture import make_dxil_container
from test_nw20_composition import make_two_clips

import nw03_compiler as compiler
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp


def _wire_test_packages(tmp_path, monkeypatch):
    # The NFS scene assets, prepared layout, shader program commands, atlas,
    # score, and package encoder are real. No DXIL or GPU execution is claimed
    # by the synthetic container. The Windows build uses real offline DXC.
    path = make_two_clips(tmp_path / "source")
    document = compiler.load_graph(path)
    film = composition.read(document)
    monkeypatch.setattr(compiler, "resolve_dxc", lambda _: Path(__file__))
    monkeypatch.setattr(compiler, "query_dxc_version", lambda _: "portable wire fixture")
    monkeypatch.setattr(compiler, "compile_generated_shader",
                        lambda *args, **kwargs: {"blob": make_dxil_container()})
    def package(candidate):
        return whole.compile_whole(document, candidate, whole.overlay_atlas(candidate),
                                   dxc=None, cache_dir=None, optimization="O2",
                                   allow_unpinned_dxc=True, stage=tmp_path)[0]

    without_coda = replace(film, end=film.score_end, credit=None)
    historic_coda = replace(film, end=film.score_end + 96000, credit="Historical coda")
    one_scene = replace(without_coda, clips=(replace(film.clips[0], end=film.score_end),), titles=())
    return package(historic_coda), package(without_coda), package(one_scene)


def _change_section(data, section, payload):
    """Make same-sized checksummed corruption; don't bypass either decoder."""
    edited = bytearray(data)
    for i in range(struct.unpack_from("<I", data, 40)[0]):
        name, _, _, offset, size, _ = struct.unpack_from(
            "<4sIIQQI", data, nwp.HEADER_SIZE + i * nwp.SECTION_ENTRY_SIZE)
        if name.decode() == section:
            assert len(payload) == size
            edited[offset:offset+size] = payload
            break
    else:
        raise AssertionError(f"missing section {section}")
    edited[-nwp.CHECKSUM_SIZE:] = sha256(edited[:-nwp.CHECKSUM_SIZE]).digest()
    return bytes(edited)


def _with_value(op, index, value):
    args = list(op.operands)
    args[index] = replace(args[index], value=value)
    return replace(op, operands=tuple(args))


def _with_frame(data, frame):
    return _change_section(data, nwp.SECTION_FRAME, nwp._encode_instructions(frame))


def _with_param(data, model, name, mutate):
    params = [replace(p, value=mutate(p.value)) if p.name == name else p for p in model.parameters]
    return _change_section(data, nwp.SECTION_PARAMETERS, nwp._encode_parameters(params))


def _set_u32(blob, offset, number):
    edited = bytearray(blob)
    struct.pack_into("<I", edited, offset, number)
    return bytes(edited)


def _frame_change(data, model, index, transform):
    f = list(model.frame)
    f[index] = transform(f[index])
    return _with_frame(data, f)


def _swapped_frame(data, model, first, second):
    f = list(model.frame)
    f[first], f[second] = f[second], f[first]
    return _with_frame(data, f)


def _exercise_readers(tmp_path, cases):
    for name, data, category in cases:
        path = tmp_path / (name + ".nwp")
        path.write_bytes(data)
        if category:
            with pytest.raises(nwp.PackageValidationError) as error:
                nwp.decode_package(data, allow_dev=True)
            assert category in {d["code"] for d in error.value.diagnostics}, (name, error.value)
        else:
            assert nwp.encode_package(nwp.decode_package(data, allow_dev=True)) == data

    cxx = shutil.which("c++") or shutil.which("clang++") or shutil.which("g++")
    if cxx is None:
        pytest.skip("native package parity requires a portable C++20 compiler")
    root = Path(__file__).resolve().parents[1]
    src = tmp_path / "reader.cpp"
    src.write_text(
        '#include "package/nwp_format.h"\n'
        '#include <fstream>\n#include <iostream>\n#include <iterator>\n'
        'int main(int argc, char** argv) {\n'
        '  for(int i=1; i<argc; i+=2) {\n'
        '    std::ifstream in(argv[i], std::ios::binary);\n'
        '    if (!in) return 2;\n'
        '    std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(in)), {});\n'
        '    nw::package::Package model;\n'
        '    std::vector<nw::package::Diagnostic> diagnostics;\n'
        '    const bool ok = nw::package::DecodePackage(bytes.data(), bytes.size(), model, diagnostics, true);\n'
        '    const std::string expected(argv[i+1]);\n'
        '    if (ok && expected == "-") continue;\n'
        '    for (const auto& d : diagnostics) { if (!ok && d.code == expected) goto next; }\n'
        '    std::cerr << argv[i] << ": expected " << expected << "\\n";\n'
        '    for (const auto& d : diagnostics) std::cerr << d.code << " " << d.message << "\\n";\n'
        '    return 3;\n'
        '  next:;\n'
        '  }\n'
        '}\n', encoding="ascii",
    )
    exe = tmp_path / "reader"
    subprocess.run([cxx, "-std=c++20", "-O0", "-Wno-unused-function", "-I", str(root / "src"),
                    str(src), str(root / "src/package/nwp_format.cpp"), "-o", str(exe)], check=True)
    subprocess.run([str(exe), *(item for name, _, expected in cases
                                for item in (str(tmp_path / (name + ".nwp")), expected or "-"))],
                   check=True)


def test_whole_film_package_rejects_bad_cues_and_atlas_in_both_readers(tmp_path, monkeypatch):
    data, clean, one_scene_data = _wire_test_packages(tmp_path, monkeypatch)
    model = nwp.decode_package(data, allow_dev=True)
    no_coda = nwp.decode_package(clean, allow_dev=True)
    one_scene = nwp.decode_package(one_scene_data, allow_dev=True)
    clean_starts = [i for i, c in enumerate(no_coda.frame) if c.opcode == "frame.select_cue"]
    assert len(clean_starts) == 2 and no_coda.frame[clean_starts[-1]].operands[1].value == 12000
    assert sum(c.opcode == "frame.select_cue" for c in one_scene.frame) == 1
    one_atlas = next(p.value for p in one_scene.parameters if p.name == "nw.buffer.init.8")
    assert struct.unpack("<7I", one_atlas) == (0x31414643, 0, 12000, 12000, 0, 1920, 1080)
    starts = [i for i, c in enumerate(model.frame) if c.opcode == "frame.select_cue"]
    assert starts[0] == 0 and len(starts) == 3
    assert len(model.resources) == 6 and len(model.root_signatures) == 1
    assert [op.operands[0].value for op in model.frame if op.opcode == "frame.present"] == [2, 2, 2]
    category = "package_film_cue_schedule"
    atlas_name = "nw.buffer.init.8"
    end = starts[1]
    audio_bad = _set_u32(model.audio_song, 8, 12001)
    bad_resources = [replace(r, size_bytes=32) if r.resource_id == 1 else r for r in model.resources]
    cases = [
        ("good_legacy_coda", data, None),
        ("good_no_coda", clean, None),
        ("good_no_coda_one_scene_without_titles", one_scene_data, None),
        ("uncovered_score_end", _frame_change(clean, no_coda, clean_starts[-1],
                                               lambda op: _with_value(op, 1, 11999)), category),
        ("scene_after_score_end", _frame_change(clean, no_coda, clean_starts[-1],
                                                lambda op: _with_value(op, 1, 12001)), category),
        ("unexpected_coda_row", _with_param(data, model, atlas_name,
                                            lambda b: _set_u32(b, 12, 12000)), "package_film_overlay"),
        ("missing_coda_row", _with_param(clean, no_coda, atlas_name,
                                         lambda b: _set_u32(b, 12, 108000)), "package_film_overlay"),
        ("title_after_score_end", _with_param(clean, no_coda, atlas_name,
                                              lambda b: _set_u32(b, 28+4, 12001)), "package_film_overlay"),
        ("gap", _frame_change(data, model, end, lambda op: _with_value(op, 0, 6001)), category),
        ("overlap", _frame_change(data, model, end, lambda op: _with_value(op, 0, 5999)), category),
        ("local_range", _frame_change(data, model, 0, lambda op: _with_value(op, 2, 999999)), category),
        ("local_overflow", _frame_change(data, model, 0, lambda op: _with_value(op, 2, 0xFFFFFFFE)), category),
        ("scene_rebound", _frame_change(data, model, end+5, lambda op: _with_value(op, 2, 16)), category),
        ("prepare_refit", _swapped_frame(data, model, 8, 10), category),
        ("clock_present", _swapped_frame(data, model, end-1, end-8), category),
        ("atlas_binding", _frame_change(data, model, end-4, lambda op: _with_value(op, 2, 16)), category),
        ("atlas_overlap", _with_param(data, model, atlas_name, lambda b: _set_u32(b, 28+24, 0)), category),
        ("atlas_invalid_rect", _with_param(data, model, atlas_name, lambda b: _set_u32(b, 28+8, 5000)), category),
        ("atlas_nan_fade", _with_param(data, model, atlas_name, lambda b: _set_u32(b, 28+28, 0x7FC00000)), category),
        ("coda_boundary", _frame_change(data, model, starts[-1], lambda op: _with_value(op, 2, 1)), category),
        ("song_clock", _change_section(data, nwp.SECTION_AUDIO, audio_bad), category),
        ("params_size", _change_section(data, nwp.SECTION_RESOURCES,
                                       nwp._encode_resources(bad_resources)), category),
        ("scene_header", _with_param(data, model, "nw.buffer.init.16",
                                     lambda b: _set_u32(b, 0, 0)), "package_film_scene_table"),
        ("frame_duration", _with_param(data, model, "nw13.film.duration_ticks",
                                       lambda b: _set_u32(b, 0, 12345)), category),
    ]
    _exercise_readers(tmp_path, cases)
