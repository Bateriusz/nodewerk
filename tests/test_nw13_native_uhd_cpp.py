"""Real C++ NWP readers against source-derived native UHD wire fixtures.

DXIL is synthetic in these portable codec tests. Neither rendering nor Windows
linking is claimed; the native export workflow supplies that separate evidence.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import shutil
import struct
import subprocess

import pytest

from test_ci_production_distribution import ROOT, codec_dxc, lower_native
from test_nw03_compiler_fixture import make_dxil_container
import nw03_compiler as compiler
from nw08_editor import emit_graph_text
import nwp_package as nwp
import production_distribution as shipping


@pytest.fixture(scope="module")
def native_readers(tmp_path_factory):
    cxx = shutil.which("c++") or shutil.which("clang++") or shutil.which("g++")
    if cxx is None:
        pytest.skip("native package parity requires a portable C++20 compiler")
    directory = tmp_path_factory.mktemp("native-uhd-readers")
    source = directory / "reader.cpp"
    source.write_text(r'''
#include "package/nwp_format.h"
#include "player/capability_requirements.h"
#include <fstream>
#include <iostream>
#include <iterator>

int main(int argc, char** argv) {
    for (int i = 1; i < argc; i += 2) {
        std::ifstream input(argv[i], std::ios::binary);
        if (!input || i + 1 == argc) return 2;
        std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(input)), {});
        nw::package::Package model;
        std::vector<nw::package::Diagnostic> diagnostics;
        const auto ok = nw::package::DecodePackage(bytes.data(), bytes.size(), model, diagnostics, false);
        const std::string expected(argv[i + 1]);
        if (ok != (expected != "reject")) {
            std::cerr << argv[i] << ": expected " << expected << ", accepted=" << ok << '\n';
            for (const auto& issue : diagnostics) std::cerr << issue.code << ": " << issue.message << '\n';
            return 3;
        }
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION && !NW10_COMPACT_PACKAGE && NW13_NATIVE_UHD_READER
        if (expected == "capacity") {
            const auto static_check = nw::player::ValidateEmittedRequirementsAgainstPackage(model);
            if (!static_check.ok()) {
                for (const auto& issue : static_check.failures) std::cerr << issue.code << ": " << issue.detail << '\n';
                return 4;
            }
            const auto required = model.capability.limit_max_buffer_bytes;
            for (int mode = 0; mode < 3; ++mode) {
                auto gpu = nw::player::MakeBaselineQueriedCapabilities(nw::package::kMinWindowsBuild);
                gpu.max_buffer_bytes = mode == 1 ? required - 1u : required;
                gpu.limits_queried = mode != 2;
                const auto checked = nw::player::EvaluatePackageCapabilities(model, gpu);
                if (checked.failures.size() != (mode ? 1u : 0u)) return 5;
                if (mode && checked.failures.front().code != (mode == 1 ?
                    "package_capability_buffer_limit" : "package_capability_query_unavailable")) return 6;
            }
        }
#endif
    }
    return 0;
}
''', encoding="ascii")
    # Omit the new definition on the normal reader to prove its default stays
    # enabled. Explicit ON must not override compact/frozen hard rejection.
    variants = {
        "normal": (0, 0, None),
        "native-uhd-off": (0, 0, 0),
        "frozen": (1, 0, 1),
        "compact": (0, 1, 1),
        "combined": (1, 1, 1),
    }

    def build(item):
        name, (frozen, compact, native_uhd) = item
        executable = directory / name
        command = [cxx, "-std=c++20", "-O0", "-Wno-unused-function", "-I", str(ROOT / "src"),
                   f"-DNW05_FROZEN_EMBEDDED_SPECIALIZATION={frozen}", f"-DNW10_COMPACT_PACKAGE={compact}",
                   str(source), str(ROOT / "src/package/nwp_format.cpp")]
        if native_uhd is not None:
            command.append(f"-DNW13_NATIVE_UHD_READER={native_uhd}")
        if name == "normal":
            command.append(str(ROOT / "src/player/capability_requirements.cpp"))
        subprocess.run([*command, "-o", str(executable)], check=True, capture_output=True, text=True)
        return name, executable

    # Bounded parallel compile; each binary has genuinely different definitions.
    with ThreadPoolExecutor(max_workers=2) as pool:
        return dict(pool.map(build, variants.items()))


@pytest.fixture
def native_models(tmp_path, codec_dxc):
    targets = {t["id"]: t for t in shipping.catalog(ROOT, "HEAD")}
    models = {}
    for label, identifier in (("stateless", "nw15.latchkey"), ("sampled", "nw14.hotel_corridor.native")):
        for particles in (False, True):
            name = label + ("-particles" if particles else "-clear")
            work = tmp_path / name
            work.mkdir()
            graph, audio, _ = shipping.project_native(ROOT, {"source": "HEAD"}, targets[identifier],
                                                       shipping.PROFILES[2], work)
            if not particles:
                document = compiler.load_graph(graph)
                root, = compiler._reachable_shader_roots(document)
                production = json.loads(root.params["production"][0])
                production["particles"] = {}
                root.params["production"] = [json.dumps(production, sort_keys=True, separators=(",", ":"))]
                graph.write_text(emit_graph_text(document), encoding="utf-8")
            model = lower_native(graph, audio, work)
            assert bool(model.history) == (label == "sampled")
            assert any(s.entry_point == "FilmParticles" for s in model.shaders) == particles
            models[name] = model
    return models


def _read(executable, directory, cases):
    args = [str(executable)]
    for name, raw, expected in cases:
        path = directory / (name + ".nwp")
        path.write_bytes(raw)
        args += [str(path), expected]
    subprocess.run(args, check=True, capture_output=True, text=True)


def _silent(model):
    return replace(model, audio_song=None, flags=model.flags & ~nwp.AUDIO_EXTENSION_FLAG)


def _requirements(model):
    cap = replace(model.capability, **nwp.derive_capability_requirements(
        model.resources, model.initialization, model.frame, model.shaders, model.root_signatures),
        required_init_instructions=tuple(sorted({op.opcode for op in model.initialization})),
        required_frame_instructions=tuple(sorted({op.opcode for op in model.frame})))
    return replace(model, capability=replace(cap, profile_fingerprint=cap.computed_profile_fingerprint()))


def _reseal(original, changed, *, derive=True):
    """Rebuild adversarial wire bytes without weakening either reader.

    The encoder correctly refuses invalid models. This test instead replaces
    binary sections, their directory counts/offsets and SHA256. CAP is derived
    afresh too, so corruption tests do not merely trip stale checksums or limits.
    """
    if derive:
        changed = _requirements(changed)
    raw = nwp.encode_package(original)
    replacements = {
        nwp.SECTION_CAPABILITY: (nwp._encode_capability(changed.capability), 1),
        nwp.SECTION_RESOURCES: (nwp._encode_resources(changed.resources), len(changed.resources)),
        nwp.SECTION_INITIALIZATION: (nwp._encode_instructions(changed.initialization), len(changed.initialization)),
        nwp.SECTION_FRAME: (nwp._encode_instructions(changed.frame), len(changed.frame)),
        nwp.SECTION_PARAMETERS: (nwp._encode_parameters(changed.parameters), len(changed.parameters)),
        nwp.SECTION_ROOT_SIGNATURES: (nwp._encode_root_signatures(changed.root_signatures), len(changed.root_signatures)),
        nwp.SECTION_SHADERS: (nwp._encode_shaders(changed.shaders), len(changed.shaders)),
    }
    if changed.history:
        replacements[nwp.SECTION_HISTORY] = (nwp._encode_history(changed.history), len(changed.history))
    sections = []
    for i in range(struct.unpack_from("<I", raw, 40)[0]):
        tag, flags, count, offset, length, reserved = struct.unpack_from("<4sIIQQI", raw, 64 + i * 32)
        payload, count = replacements.get(tag.decode(), (raw[offset:offset+length], count))
        sections.append((tag, flags, count, payload, reserved))
    cursor = 64 + len(sections) * 32
    directory, body = bytearray(), bytearray()
    for tag, flags, count, payload, reserved in sections:
        directory += struct.pack("<4sIIQQI", tag, flags, count, cursor, len(payload), reserved)
        body += payload
        cursor += len(payload)
    header = bytearray(raw[:64])
    struct.pack_into("<Q", header, 32, cursor + 32)
    struct.pack_into("<Q", header, 48, cursor)
    wire = header + directory + body
    return bytes(wire + sha256(wire).digest())


def _operand(op, index, value):
    args = list(op.operands)
    args[index] = replace(args[index], value=value)
    return replace(op, operands=tuple(args))


def _resource(model, identifier, **fields):
    return replace(model, resources=[replace(r, **fields) if r.resource_id == identifier else r for r in model.resources])


def _parameter(model, name, **fields):
    return replace(model, parameters=[replace(p, **fields) if p.name == name else p for p in model.parameters])


def test_native_uhd_source_variants_capacity_and_specialized_readers(native_readers, native_models, tmp_path):
    baseline = nwp.make_test_package(shader_blob=make_dxil_container())
    ordinary = ("ordinary-small", nwp.encode_package(baseline), "accept")
    positive = []
    for name, model in native_models.items():
        for suffix, candidate in (("-score", model), ("-silent", _silent(model))):
            raw = nwp.encode_package(candidate)
            reopened = nwp.decode_package(raw, allow_dev=False)
            assert reopened.capability.limit_max_buffer_bytes == 16 * 3840 * 2160
            assert nwp.encode_package(reopened) == raw
            positive.append((name + suffix, raw, "capacity"))
    _read(native_readers["normal"], tmp_path, [ordinary, *positive])
    # Silent stateless data has minor 0: a frozen rejection must not merely be
    # an unsupported audio/History extension hiding a large-resource admission.
    assert _silent(native_models["stateless-clear"]).version_minor == 0
    for name in ("native-uhd-off", "frozen", "compact", "combined"):
        _read(native_readers[name], tmp_path, [ordinary, *((key, raw, "reject") for key, raw, _ in positive)])
    assert nwp.MAX_BUFFER_BYTES == 64 * 1024 * 1024
    for size in (nwp.MAX_BUFFER_BYTES + 16, nwp.NATIVE_UHD_SURFACE_BYTES):
        foreign = _reseal(baseline, _resource(baseline, 2, size_bytes=size))
        with pytest.raises(nwp.PackageValidationError):
            nwp.decode_package(foreign, allow_dev=False)
        for reader in native_readers.values():
            _read(reader, tmp_path, [("ordinary-oversized-" + str(size), foreign, "reject")])


def test_native_uhd_exact_program_rejects_resealed_mutations(native_readers, native_models, tmp_path):
    cases = []
    for name in ("stateless-particles", "sampled-particles"):
        model = _silent(native_models[name])
        next_parameter = max(p.parameter_id for p in model.parameters) + 1
        mutations = {
            "foreign-output": _resource(model, 2, name="foreign"),
            "oversized-output": _resource(model, 2, size_bytes=nwp.NATIVE_UHD_SURFACE_BYTES + 16),
            "prepared-exceeds-old-bound": _resource(model, 7, size_bytes=nwp.MAX_BUFFER_BYTES + 16),
            "resource-order": replace(model, resources=[model.resources[1], model.resources[0], *model.resources[2:]]),
            "wrong-extent": _parameter(model, "nw05.present.width", value=struct.pack("<I", 3839)),
            "nonzero-clock": _parameter(model, "time", value=struct.pack("<I", 1)),
            "timeline-width": _parameter(model, "nw05.present.width", timeline_end_frame=1),
            "duplicate-upload-name": replace(model, parameters=[*model.parameters,
                nwp.ParameterRecord(next_parameter, "nw.buffer.init.6", "uint", "initialization", 1, bytes(4))]),
            "foreign-optional-profile": replace(model, capability=replace(model.capability,
                optional_profile_id=nwp.OPTIONAL_PROFILE_WAVE_OPS,
                optional_requirements_digest=nwp.OPTIONAL_PROFILE_WAVE_OPS_DIGEST,
                optional_profile_separate_artifact=True)),
            "foreign-init-upload": replace(model, initialization=[*model.initialization,
                nwp.Instruction("init.upload_resource", (nwp.InstructionOperand("resource_ref", 2),))]),
            "init-dispatch": replace(model, initialization=[*model.initialization,
                nwp.Instruction("init.dispatch", tuple(nwp.InstructionOperand(kind, value) for kind, value in
                    (("u32", 480), ("u32", 270), ("u32", 1), ("shader_ref", 1))))]),
            "duplicate-create": replace(model, initialization=[model.initialization[0], *model.initialization]),
            "reordered-init": replace(model, initialization=[model.initialization[1], model.initialization[0], *model.initialization[2:]]),
            "shader-group": replace(model, shaders=[replace(model.shaders[0], thread_group_x=4, thread_group_y=16), *model.shaders[1:]]),
            "root-cost": replace(model, root_signatures=[replace(model.root_signatures[0], dword_cost=8), *model.root_signatures[1:]]),
        }
        raster = next(i for i, op in enumerate(model.frame) if op.opcode == "frame.dispatch" and op.operands[3].value == 1)
        frame = list(model.frame)
        frame[raster] = _operand(frame[raster], 0, 479)
        mutations["raster-dispatch"] = replace(model, frame=frame)
        barrier = next(i for i, op in enumerate(model.frame) if op.opcode == "frame.barrier" and op.operands[1].value == 7)
        mutations["missing-prepared-barrier"] = replace(model, frame=[*model.frame[:barrier], *model.frame[barrier+1:]])
        scene = next(p for p in model.parameters if p.type == "film_scene_v1")
        mutations["invalid-nfs"] = _parameter(model, scene.name, value=b"NOPE" + scene.value[4:])
        if model.history:
            h = model.history[0]
            mutations["wrong-history-elements"] = replace(model, history=[replace(h, element_count=h.element_count-1)])
            mutations["foreign-history-view"] = replace(model, history=[replace(h, previous_resource_id=4)])
            mutations["history-third-frame"] = replace(model, history=[replace(h, frames_in_flight=3)])
            mutations["empty-history-node"] = replace(model, history=[replace(h, node_id="")])
            duration = next(p for p in model.parameters if p.name == "nw13.film.duration_ticks")
            mutations["foreign-duration"] = _parameter(model, duration.name,
                value=struct.pack("<I", struct.unpack("<I", duration.value)[0] + 1))
        else:
            mutations["shader-only-intermediate-cb"] = _resource(model, 1, size_bytes=64)
            output = next(i for i, op in enumerate(model.frame) if op.opcode == "frame.barrier" and op.operands[1].value == 2)
            mutations["shader-only-intermediate-frame"] = replace(model, frame=[*model.frame[:output], *model.frame[output+1:]])
        for label, changed in mutations.items():
            raw = _reseal(model, changed)
            with pytest.raises(nwp.PackageValidationError):
                nwp.decode_package(raw, allow_dev=False)
            cases.append((name + "-" + label, raw, "reject"))
        cap = replace(model.capability, limit_max_buffer_bytes=nwp.MAX_BUFFER_BYTES)
        cap = replace(cap, profile_fingerprint=cap.computed_profile_fingerprint())
        understated = _reseal(model, replace(model, capability=cap), derive=False)
        with pytest.raises(nwp.PackageValidationError):
            nwp.decode_package(understated, allow_dev=False)
        cases.append((name + "-understated-capacity", understated, "reject"))
    for reader in native_readers.values():
        _read(reader, tmp_path, cases)


def test_native_uhd_disabled_reader_preserves_source_derived_fhd(native_readers, tmp_path, codec_dxc):
    targets = {target["id"]: target for target in shipping.catalog(ROOT, "HEAD")}
    cases = []
    for identifier in ("nw15.latchkey", "nw14.hotel_corridor.native"):
        work = tmp_path / identifier
        work.mkdir()
        graph, audio, _ = shipping.project_native(ROOT, {"source": "HEAD"}, targets[identifier],
                                                   shipping.PROFILES[0], work)
        model = lower_native(graph, audio, work)
        assert model.capability.limit_max_buffer_bytes <= nwp.MAX_BUFFER_BYTES
        cases.append((identifier, nwp.encode_package(model), "accept"))
    for name in ("normal", "native-uhd-off", "compact"):
        _read(native_readers[name], tmp_path, cases)
