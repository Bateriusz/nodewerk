"""Cross-language, checksummed whole-film NWP admission tests (not GPU tests)."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import json
import shutil
import struct
import subprocess

import pytest

from test_nw03_compiler_fixture import make_dxil_container
from test_nw20_composition import make_two_clips

import nw04_player_contract as contract
import nw03_compiler as compiler
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp


def _wire_test_packages(tmp_path, monkeypatch, *, high_profiles=False):
    # The NFS scene assets, prepared layout, shader program commands, atlas,
    # score, and package encoder are real. No DXIL or GPU execution is claimed
    # by the synthetic container. The Windows build uses real offline DXC.
    path = make_two_clips(tmp_path / "source")
    if high_profiles:
        # Keep the first AO/Bloom cue while using a real depth-aware screen
        # on the second, so half/quarter dispatch and maximum overlap matter.
        source = path.with_name("c_pre_c.production.json")
        production = json.loads(source.read_bytes())
        depth = Path(__file__).resolve().parents[1] / "productions/nw20/c_pre_d.production.json"
        production["analytic_surfaces"]["screen"] = json.loads(depth.read_bytes())["analytic_surfaces"]["screen"]
        source.write_text(json.dumps(production), encoding="utf-8")
    document = compiler.load_graph(path)
    film = composition.read(document)
    monkeypatch.setattr(compiler, "resolve_dxc", lambda _: Path(__file__))
    monkeypatch.setattr(compiler, "query_dxc_version", lambda _: "portable wire fixture")
    monkeypatch.setattr(compiler, "compile_generated_shader",
                        lambda *args, **kwargs: {"blob": make_dxil_container()})
    def package(candidate, **options):
        return whole.compile_whole(document, candidate, whole.overlay_atlas(candidate, **options),
                                   dxc=None, cache_dir=None, optimization="O2",
                                   allow_unpinned_dxc=True, stage=tmp_path, **options)[0]

    without_coda = replace(film, end=film.score_end, credit=None)
    if high_profiles:
        return [package(without_coda, render_extent=extent) for extent in ((2560, 1440), (3840, 2160))]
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


def _exercise_readers(tmp_path, cases, *, check_adapter=False):
    for name, data, category in cases:
        path = tmp_path / (name + ".nwp")
        path.write_bytes(data)
        if category:
            code,_,limit=category.partition("@")
            options={"max_section_bytes":int(limit)} if limit else {}
            with pytest.raises(nwp.PackageValidationError) as error:
                nwp.decode_package(data, allow_dev=True, **options)
            assert code in {d["code"] for d in error.value.diagnostics}, (name, error.value)
        else:
            assert nwp.encode_package(nwp.decode_package(data, allow_dev=True)) == data

    cxx = shutil.which("c++") or shutil.which("clang++") or shutil.which("g++")
    if cxx is None:
        pytest.skip("native package parity requires a portable C++20 compiler")
    root = Path(__file__).resolve().parents[1]
    src = tmp_path / "reader.cpp"
    # Exercise the identical high-resolution model at the *separate* adapter
    # gate. Only the development compiler identity is expected to differ from
    # release; never call a synthetic DXIL container a release artifact.
    adapter_check = r"""
        const auto cap = model.capability.limit_max_buffer_bytes;
        auto gpu = nw::player::MakeBaselineQueriedCapabilities(nw::package::kMinWindowsBuild);
        for (auto limit : {cap, cap-1u}) {
            gpu.max_buffer_bytes = limit;
            const auto checked = nw::player::EvaluatePackageCapabilities(model, gpu);
            bool insufficient = false;
            for (const auto& issue : checked.failures) {
                if (issue.code == "package_toolchain_identity") continue;
                if (issue.code == "package_capability_buffer_limit") insufficient = true;
                else { std::cerr << issue.code << " " << issue.detail; return 5; }
            }
            if (insufficient != (limit < cap)) return 6;
        }
    """ if check_adapter else ""
    ring_check = r"""
    // The reader uses immutable words. Independently derive both components
    // in the test only, without introducing libm into package reconstruction.
    using namespace nw::package::filmwire::radial;
    for (const auto& words : kRingWords) {
        const double angle = std::bit_cast<float>(words[0]);
        const float x = static_cast<float>(std::sin(angle) * kRingRadius);
        const float y = static_cast<float>(-std::cos(angle) * kRingRadius);
        if (std::bit_cast<std::uint32_t>(x) != words[1] ||
            std::bit_cast<std::uint32_t>(y) != words[2]) return 7;
    }
    """ if any(name == "radial" for name, _, _ in cases) else ""
    extent_check = r"""
        if (std::string(argv[i]).ends_with("radial.nwp")) {
            const auto scene = std::find_if(model.parameters.begin(), model.parameters.end(),
                [](const auto& p) { return p.type == "film_scene_v1"; });
            if (scene == model.parameters.end() ||
                nw::package::filmwire::Prepared(scene->value, false, true).bytes != 11408u) return 8;
            const auto size = scene->value.size();
            for (const auto length : {size - 4u, size + 4u}) {
                auto damaged = scene->value;
                damaged.resize(length);
                if (nw::package::filmwire::Valid(damaged) ||
                    nw::package::filmwire::Prepared(damaged, false, true).bytes) return 9;
            }
        }
    """ if ring_check else ""
    ribbon_check = r"""
        if (std::string(argv[i]).ends_with("radial-ribbon.nwp")) {
            // DecodePackage retains parsed parameters after semantic refusal.
            // Prove the actual resealed bank reaches both NQF3 prefix guards;
            // an invalid NRB1 layout must not make this negative pass.
            using namespace nw::package::filmwire;
            const auto scene = std::find_if(model.parameters.begin(), model.parameters.end(),
                [](const auto& p) { return p.type == "film_scene_v1"; });
            if (ok || scene == model.parameters.end() || scene->value.size() < 120u) return 10;
            const auto& blob = scene->value;
            const std::uint64_t start = FractureWord(blob, 112u) + 4ull * FractureWord(blob, 116u);
            const auto ribbon = ReadRibbonLayout(blob, start);
            if (ribbon.count != 1u || !ValidRibbonContent(blob, ribbon)) return 11;
            const auto first = static_cast<std::size_t>(start) + kRibbonHeaderBytes;
            if (ribbon.fracture_end <= first) return 12;
            const auto fracture = ReadFractureLayout(
                std::span(blob).subspan(first, ribbon.fracture_end - first), FractureWord(blob, 8u));
            if (fracture.ranks != 12u || fracture.radial_binds != 24u || fracture.ordered_source ||
                !ValidFractureContent(std::span(blob).first(ribbon.fracture_end), first, fracture)) return 13;
            if (Valid(blob) || Prepared(blob, false, true).bytes) return 14;
        }
    """ if ring_check else ""
    src.write_text(
        '#include "package/film_scene_wire.h"\n'
        '#include "package/nwp_format.h"\n#include "player/capability_requirements.h"\n'
        '#include <fstream>\n#include <iostream>\n#include <iterator>\n'
        'int main(int argc, char** argv) {\n' + ring_check +
        '  for(int i=1; i<argc; i+=2) {\n'
        '    std::ifstream in(argv[i], std::ios::binary);\n'
        '    if (!in) return 2;\n'
        '    std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(in)), {});\n'
        '    nw::package::Package model;\n'
        '    std::vector<nw::package::Diagnostic> diagnostics;\n'
        '    std::string expected(argv[i+1]);\n'
        '    const auto at = expected.find(\'@\');\n'
        '    const auto limit = at == std::string::npos ? nw::package::kMaxSupportedSectionBytes : std::stoull(expected.substr(at+1));\n'
        '    if (at != std::string::npos) expected.resize(at);\n'
        '    const bool ok = nw::package::DecodePackage(bytes.data(), bytes.size(), model, diagnostics, true, nw::package::kMaxPackageBytes, limit);\n'
        + ribbon_check + '    if (ok && expected == "-") {\n'
        '      const auto encoded = nw::package::EncodePackage(model, diagnostics);\n'
        '      if (encoded != bytes) { std::cerr << "noncanonical roundtrip"; return 4; }\n'
        + extent_check + adapter_check + ' continue; }\n'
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
                    str(src), str(root / "src/package/nwp_format.cpp"),
                    *([str(root / "src/player/capability_requirements.cpp")] if check_adapter else []),
                    "-o", str(exe)], check=True)
    subprocess.run([str(exe), *(item for name, _, expected in cases
                                for item in (str(tmp_path / (name + ".nwp")), expected or "-"))],
                   check=True)



def _fracture_wire_cases(tmp_path):
    import film_quad_fracture as quad
    import film_scene_table as table
    import nw08_editor as editor
    from test_nw13_film_quad_fracture import FIXTURE, admit, collapse_fracture_leaf

    child=compiler.load_graph(FIXTURE)
    film=child.nodes["film"]
    options=json.loads(film.params["production"][0])
    placements=options[quad.KEY]["groups"][0]["placements"]
    placements[0]["tessellation"]=[3,1,2]
    placements.append(dict(kind="box",tessellation=[2,3,2],inverted=1,material="solid"))
    film.params["production"]=[json.dumps(options)]
    generated,_=compiler.lower_to_fused_hlsl(child)
    roles=tuple(replace(generated[0],entry_point=role) for role in ("CSMain","FilmPrepare","FilmRefit"))
    _,dispatch,_=admit(child)
    # Share the C++ decoder build with the ordinary cue ownership controls.
    # Shader containers are synthetic, tables and schedules use normal lowering.
    compiled={role.specialization_key:{"blob":make_dxil_container()} for role in roles}
    direct=nwp.encode_package(compiler._build_package(
        child,roles,compiled,semantic_digest=child.semantic_identity().digest,
        dxc_identity="dxc:portable wire fixture",dxc_version="portable wire fixture",
        optimization="O2",release=False,film_dispatch=dispatch))
    path=make_two_clips(tmp_path/"fracture-source")
    doc=compiler.load_graph(path)
    scene=json.loads(film.params["scene"][0])
    scene["duration_ticks"]=6000
    shot=scene["cameras"][0]["shots"][0]
    shot["end_tick"]=6000
    shot["projection"]["aspect"]=16/9
    film.params["scene"]=[json.dumps(scene)]
    options["rendering"].update(width=1920,height=1080)
    film.params["production"]=[json.dumps(options)]
    child.settings.update(nw05_output_width="1920",nw05_output_height="1080")
    selected=path.with_name("fracture.nwgraph")
    selected.write_text(editor.emit_graph_text(child),encoding="utf-8")
    doc.nodes["clip_4"].params["production"]=[selected.name]
    path.write_text(editor.emit_graph_text(doc),encoding="utf-8")
    doc=compiler.load_graph(path)
    film=composition.read(doc)
    linked=whole.compile_whole(doc,film,whole.overlay_atlas(film),dxc=None,cache_dir=None,
                               optimization="O2",allow_unpinned_dxc=True,stage=tmp_path)[0]

    for route, data, resource in (("direct",direct,6),("linked",linked,17)):
        model=nwp.decode_package(data,allow_dev=True)
        scene,=(p for p in model.parameters if p.type=="film_scene_v1" and p.value[4]==quad.SCENE_VERSION)
        assert scene.parameter_id==resource
        header=table.HEADER.unpack_from(scene.value)
        tail=header[28]+4*header[29]
        _,_,_,first,groups,placements,_,_=quad.HEADER.unpack_from(scene.value,tail)
        place=tail+quad.HEADER.size+groups*quad.GROUP.size
        rank=place+placements*quad.PLACEMENT.size
        def reorder_ring(value, order):
            src=quad.RANK.unpack_from(value,rank)
            changed=bytearray(value)
            quad.RANK.pack_into(changed,rank,*src[:4],*(src[4+i] for i in order),
                                *(x for i in order for x in src[8+4*i:12+4*i]))
            return bytes(changed)
        yield f"fracture-{route}",data,None
        for label, change in (
                ("collapsed",lambda b:collapse_fracture_leaf(b,first)),
                ("reversed",lambda b:reorder_ring(b,(0,3,2,1))),
                ("rotated-start",lambda b:reorder_ring(b,(1,2,3,0))),
                ("noise-domain",lambda b:_set_u32(b,place+168,struct.unpack("<I",struct.pack("<f",65.))[0])),
                ("composed-uv",lambda b:_set_u32(b,place+192,0x48800000))):
            yield (f"fracture-{route}-{label}",_with_param(data,model,scene.name,change),
                   "package_film_scene_table")

def _radial_ribbon_package(data, model, scene):
    import film_ribbon_wire as ribbon
    import film_scene_table as table
    from linked_film_wire_cases import replace_section
    from test_nw13_film_quad_fracture import radial_ribbon_bank

    # Resize both buffers and PARM so neither a mismatched SRV nor a malformed
    # ribbon header can stand in for the required NQF2-only refusal.
    bank = radial_ribbon_bank(scene.value)
    sizes = {r.resource_id: r.size_bytes for r in model.resources}
    assert sizes[table.RESOURCE_ID] == len(scene.value)
    sizes[table.RESOURCE_ID] = len(bank)
    sizes[table.PREPARED_RESOURCE_ID] += ribbon.PREPARED_LINE_BYTES
    resources = [replace(r, size_bytes=sizes[r.resource_id]) for r in model.resources]
    params = [replace(p, value=bank, component_count=len(bank)//4) if p.name == scene.name else p
              for p in model.parameters]
    resized = _change_section(data, nwp.SECTION_RESOURCES, nwp._encode_resources(resources))
    return replace_section(resized, nwp.SECTION_PARAMETERS, nwp._encode_parameters(params))


def _radial_wire_cases():
    import film_quad_fracture as quad
    import film_scene_table as table
    from test_nw13_film_quad_fracture import radial_document, admit, collapse_fracture_leaf

    child = radial_document()
    generated, _ = compiler.lower_to_fused_hlsl(child)
    roles = tuple(replace(generated[0],entry_point=role) for role in ("CSMain","FilmPrepare","FilmRefit"))
    compiled = {role.specialization_key: {"blob": make_dxil_container()} for role in roles}
    _, dispatch, _ = admit(child)
    data = nwp.encode_package(compiler._build_package(
        child, roles, compiled, semantic_digest=child.semantic_identity().digest,
        dxc_identity="dxc:portable wire fixture",dxc_version="portable wire fixture",
        optimization="O2",release=False,film_dispatch=dispatch))
    yield "radial", data, None
    model = nwp.decode_package(data, allow_dev=True)
    scene, = (p for p in model.parameters if p.type == "film_scene_v1")
    header = table.HEADER.unpack_from(scene.value)
    tail = header[28]+4*header[29]
    assert quad.HEADER.unpack_from(scene.value, tail) == (0x3346514e, 3, 1, 1, 2, 2, 12, 24)
    group = tail+32
    place = group+2*96
    rank = place+2*552
    release = rank+12*96
    bind = release+12*8
    assert bind+24*32 == len(scene.value)

    def word(at):
        return struct.unpack_from("<I", scene.value, at)[0]

    for label, offset, value in (
            ("magic", tail, quad.MAGIC), ("version", tail+4, 4), ("ribbon", None, None),
            ("vertices", tail+28, 0xffffffff), ("bind-start", place+44, 1),
            ("placement-owner", rank, 1), ("source-order", rank+12, 1),
            ("compact-index", rank+16, 24), ("fan-order", rank+32, 1),
            ("vertex", bind, word(bind)^1), ("first", bind+4, word(bind+4)^1),
            ("uv", bind+20, word(bind+20)^1), ("fan-y", bind+28, word(bind+28)^1),
            ("enabled", release, 0), ("offset", release+4, word(release+4)^1),
            ("bias", group+48, 0x3f800000), ("gravity", group+88, 0x42c20000),
            ("chart", place+480, 0), ("ancestor", header[10]+16, word(header[10]))):
        if label == "ribbon":
            damaged = _radial_ribbon_package(data, model, scene)
        else:
            assert word(offset) != value
            damaged = _with_param(data, model, scene.name, lambda b: _set_u32(b, offset, value))
        yield "radial-"+label, damaged, "package_film_scene_table"
    yield ("radial-leaf", _with_param(data, model, scene.name, lambda b: collapse_fracture_leaf(b, 1)),
           "package_film_scene_table")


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
    cases.extend(_fracture_wire_cases(tmp_path))
    cases.extend(_radial_wire_cases())
    from test_nw20_film_glare import wire_cases
    cases.extend(wire_cases(tmp_path/"glare"))
    from linked_film_wire_cases import wire_cases as section_cases
    cases.extend(section_cases())
    from finite_patch_cases import wire_cases as finite_cases
    cases.extend(finite_cases(tmp_path/"finite"))
    _exercise_readers(tmp_path, cases)


def test_native_profiles_are_bounded_by_exact_cue_layout_in_both_readers(tmp_path, monkeypatch):
    cases = []
    for (width, height), data in zip(((2560,1440),(3840,2160)),
                                     _wire_test_packages(tmp_path, monkeypatch, high_profiles=True), strict=True):
        model = nwp.decode_package(data, allow_dev=True)
        resource = {r.resource_id:r for r in model.resources}
        entries = {s.shader_id:s.entry_point for s in model.shaders}
        scene = next(p.value for p in model.parameters if p.name == "nw.buffer.init.17")
        objects, lights = (struct.unpack_from("<I", scene, offset)[0] for offset in (8,52))
        prepared = 64 + 96*objects + 32*lights + 32*(2*objects-1) + (4*objects+15)//16*16
        screen = 16*width*height + 40*(width//2)*(height//2) + 40*(width//4)*(height//4)
        assert resource[2].size_bytes == 16*width*height
        assert resource[7].size_bytes == prepared+screen == model.capability.limit_max_buffer_bytes
        maximum = model.capability.limit_max_buffer_bytes
        for limit in (maximum, maximum-1):
            adapter = contract.baseline_adapter(max_buffer_bytes=limit)
            assert {f.code for f in contract.evaluate_package_against_adapter(model, adapter)} == (
                {"package_toolchain_identity"} | ({"package_capability_buffer_limit"} if limit < maximum else set()))

        def res(rid, size):
            altered = [replace(r,size_bytes=size) if r.resource_id == rid else r for r in model.resources]
            return _change_section(data, nwp.SECTION_RESOURCES, nwp._encode_resources(altered))

        def group(entry, div):
            i, dispatch = next((i,op) for i,op in enumerate(model.frame)
                               if op.opcode == "frame.dispatch" and entries[op.operands[-1].value] == entry)
            assert tuple(a.value for a in dispatch.operands[:3]) == ((width+div-1)//div,(height+div-1)//div,1)
            return _frame_change(data, model, i, lambda op: _with_value(op, 0, op.operands[0].value-1))

        def cap(**changes):
            modified = replace(model.capability, **changes)
            modified = replace(modified, profile_fingerprint=modified.computed_profile_fingerprint())
            return _change_section(data, nwp.SECTION_CAPABILITY, nwp._encode_capability(modified))

        no_selects = [replace(op, opcode="frame.not_a_cue!") if op.opcode == "frame.select_cue"
                      else op for op in model.frame]
        category = "package_film_cue_schedule"
        for name, blob, expected in [
            ("valid", data, None),
            ("unproven_cue_advertisement", _with_frame(data, no_selects), "package_resource_dimensions"),
            ("unknown_profile", cap(profile_id="X"+model.capability.profile_id[1:]), "package_profile_unknown"),
            ("unbounded_cap", cap(limit_max_buffer_bytes=(1<<64)-1), "package_capability_contradictory"),
            ("wrong_peak", res(7, maximum-4), category),
            ("wrong_output", res(2, 16*width*height-4), category),
            ("untrusted_word_count", res(7, (1<<64)-4), "package_resource_dimensions"),
            ("extra_large_immutable", res(16, 1+nwp.MAX_BUFFER_BYTES), "package_resource_dimensions"),
            ("atlas_pair_mismatch", _with_param(data, model, "nw.buffer.init.8", lambda b:_set_u32(b,20,1920)), "package_film_overlay"),
            ("present_mismatch", _with_param(data, model, "nw05.present.height", lambda b:_set_u32(b,0,1080)), category),
            ("mesh_groups", group("CSMain",8), category),
            ("half_groups", group("FilmSurfaceDofMedium",16), category),
            ("quarter_groups", group("FilmSurfaceDofDepth",32), category),
            ("compose_groups", group("FilmCompose",8), category),
        ]:
            cases.append((f"{width}_{name}",blob,expected))
    _exercise_readers(tmp_path, cases, check_adapter=True)
