#!/usr/bin/env python3
"""Build a standalone CPU-only companion; cross-check real Python-encoded NWP bytes.

Usage: python3 fixtures/nwp-frame-color-resolve/cross_reader.py [--cxx c++]
No production guard, Windows/player, Windows runtime, or shader execution.
"""
import argparse
from dataclasses import replace
import hashlib
from pathlib import Path
import runpy
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def cases():
    fixture = runpy.run_path(str(ROOT / "tests/test_nwp_frame_color_resolve.py"))
    nwp = fixture["nwp"]
    resolve = fixture["resolve"]
    package = fixture["neutral_package"]()
    selector = next(p for p in package.parameters if p.type == resolve.SELECTOR)
    blob = nwp.encode_package(package)
    def wire(name, values, serialize):
        return fixture["changed_section"](blob, name, serialize(values))

    def parameter(**changes):
        return wire(b"PARM", [replace(row, **changes) if row is selector else row
                              for row in package.parameters], nwp._encode_parameters)

    def inst(section, opname, ordinal, which, value):
        operations = list(package.initialization if section == b"INIT" else package.frame)
        selected = [i for i, op in enumerate(operations) if op.opcode == opname]
        fixture["mutate_operand"](operations, selected[ordinal], which, value)
        return wire(section, operations, nwp._encode_instructions)

    def row_change(shift, value):
        changed = bytearray(selector.value)
        struct.pack_into("<I", changed, shift, value)
        return parameter(value=bytes(changed))

    def resource(rid, **changes):
        rows = [replace(row, **changes) if row.resource_id == rid else row for row in package.resources]
        return wire(b"RES ", rows, nwp._encode_resources)

    def shader(sid, **changes):
        rows = [replace(row, **changes) if row.shader_id == sid else row for row in package.shaders]
        return wire(b"SHDR", rows, nwp._encode_shaders)

    def root(rid, **changes):
        rows = [replace(row, **changes) if row.root_signature_id == rid else row for row in package.root_signatures]
        return wire(b"RSIG", rows, nwp._encode_root_signatures)

    model = nwp.decode_package(blob)
    records = resolve.decode_selector(selector.value)
    first, second = records
    verified = {
        "neutral": ("neutral", blob),
        # ID space matters: arbitrary metadata parameter ID 2 must not steal
        # resource 2 or its terminal Present reference after structural proof.
        "same-number-resource": ("neutral", parameter(parameter_id=2)),
        "legacy-same-names": ("legacy", nwp.encode_package(fixture["legacy_same_names"]())),
    }
    wave = nwp.OPTIONAL_PROFILE_WAVE_OPS
    digest = nwp.OPTIONAL_PROFILE_WAVE_OPS_DIGEST
    primary = dict(profile_id=wave, requirements_digest=digest)
    secondary = dict(optional_profile_id=wave, optional_requirements_digest=digest)
    legacy_optional = fixture["legacy_same_names"](nwp.CapabilityRecord(
        compiler_fingerprint=model.capability.compiler_fingerprint, **primary))
    verified["legacy-optional-primary"] = ("legacy", nwp.encode_package(legacy_optional))
    for title, changes in (("primary", primary), ("secondary", secondary)):
        cap = fixture["reprofile"](model.capability, **changes)
        verified["optional-" + title] = ("invalid", wire(b"CAP ", cap, nwp._encode_capability))
    bad_fingerprint = replace(model.capability, profile_fingerprint="sha256:v1:" + "0" * 64)
    vs = next(s for s in package.shaders if s.shader_id == first.vs)
    # A same-count byte mutation to a valid upload operation targets a known
    # resource. The closed neutral INIT never has a metadata/native constant
    # upload route, and must not silently accept the new operation.
    init = list(package.initialization)
    init[-1] = fixture["instruction"]("init.upload_resource", ("resource_ref", 1))
    negatives = {
        "selector-missing-type": parameter(type="uint"),
        "selector-wrong-flags": parameter(timeline_step=1),
        "selector-wrong-version": row_change(4, 2),
        "selector-duplicate-vs": row_change(16 + 56 + 8*4, first.vs),
        "selector-swapped-format-role": row_change(16 + 4*4, first.depth),
        "metadata-timeline": inst(b"FRAM", "frame.set_timeline", 0, 0, selector.parameter_id),
        "foreign-producer": inst(b"FRAM", "frame.set_graphics_descriptor_table", 0, 2, 12),
        "cascade-view": inst(b"FRAM", "frame.set_graphics_descriptor_table", 1, 2, first.color),
        "second-material-reuses-first": inst(b"FRAM", "frame.set_graphics_descriptor_table", 3, 2, first.color),
        "wrong-present": inst(b"FRAM", "frame.present", 0, 0, first.producer),
        "resolve-depth-state": inst(b"INIT", "init.create_graphics_pipeline_state", 1, 5, 0x2c),
        "legacy-resolve-state": inst(b"INIT", "init.create_graphics_pipeline_state", 0, 5, 0x20),
        "wrong-init-argument-owner": inst(b"INIT", "init.set_descriptor_table", 3, 2, second.args),
        "bad-attachment-format": resource(first.depth, format=resolve.RGBA8),
        "legacy-attachment": resource(first.color, pass_family="graphics.nw06.raster_surface"),
        "wrong-root-convention": root(first.root, convention="graphics.nw06.raster_surface.v1"),
        "wrong-root-bind-bytes": root(first.root, blob=b"XXXX" + next(
            row.blob[4:] for row in package.root_signatures if row.root_signature_id == first.root)),
        "malformed-selector-name": parameter(name="scalar_clock"),
        "bare-shader-name-not-family": shader(first.vs, family="graphics.nw06.raster_surface"),
        "shader-wrong-stage": shader(first.vs, blob=fixture["_structural_dxil"]("ps_6_0")),
        "shader-malformed": shader(first.vs, blob=b"XXXX" + vs.blob[4:]),
        "extra-upload-route": wire(b"INIT", init, nwp._encode_instructions),
    }
    verified.update({name: ("invalid", data) for name, data in negatives.items()})
    for name, (valid, payload) in fixture["shader_structure_cases"](vs.blob).items():
        verified[name] = ("neutral" if valid else "invalid", shader(first.vs, blob=payload))
    for name, (valid, payload) in fixture["shader_plain_digest_cases"](vs.blob).items():
        verified[name] = ("neutral" if valid else "invalid", shader(first.vs, blob=payload))
    for name, payload in fixture["shader_range_cases"](vs.blob).items():
        verified[name] = ("overlap", shader(first.vs, blob=payload))
    legacy_overlap = fixture["legacy_same_names"]()
    stock_cs = legacy_overlap.shaders[0]
    for name, payload in fixture["shader_range_cases"](stock_cs.blob).items():
        legacy_overlap.shaders[0] = replace(stock_cs, blob=payload)
        verified["legacy-" + name] = ("legacy", nwp.encode_package(legacy_overlap))
    legacy_duplicate = fixture["legacy_same_names"]()
    stock_cs = legacy_duplicate.shaders[0]
    _, duplicate = fixture["shader_structure_cases"](stock_cs.blob)["shader-duplicate-dxil"]
    legacy_duplicate.shaders[0] = replace(stock_cs, blob=duplicate)
    verified["legacy-duplicate-dxil"] = ("legacy", nwp.encode_package(legacy_duplicate))
    verified["bad-cap-fingerprint"] = ("early-cap", wire(b"CAP ", bad_fingerprint, nwp._encode_capability))
    verified["invalid-envelope-checksum"] = ("checksum", blob[:-1] + bytes([blob[-1] ^ 1]))
    for name, (expected, data) in verified.items():
        try:
            decoded = nwp.decode_package(data)
        except nwp.PackageValidationError:
            if expected not in ("invalid", "checksum", "early-cap", "overlap"):
                raise
        else:
            assert expected in ("legacy", "neutral"), name
            assert resolve.present(decoded) == (expected == "neutral"), name
            assert nwp.encode_package(decoded) == data, name
    return verified


def fixture_translation_unit():
    """Expose the stock record decoder past its pre-ownership RES family gate.

    Keep the real DecodePackage in the same TU for the non-registration check.
    The fixture clone permits only the known unregistered resource-family
    diagnostic on ingress; everything else, including final semantic validation,
    stays stock. No decoded records or product files are changed.
    """
    source = (ROOT / "src/package/nwp_format.cpp").read_text()
    begin = source.index("bool DecodePackage(const std::uint8_t* data")
    end = source.index("#undef NW_NWP_DECODE_DIAGNOSTIC", begin)
    original = source[begin:end]
    gate = """    if (!ValidateResources(package.resources, diagnostics, AdvertisesCueBuffers(package.capability),
                           AdvertisesNativeUhdBuffers(package.capability), nullptr,
                           AdvertisesRaster(package.capability))) {
        return false;
    }"""
    assert original.count(gate) == 1, "stock early RES gate changed"
    fixture_gate = """    const auto probe_begin = diagnostics.size();
    if (!ValidateResources(package.resources, diagnostics, AdvertisesCueBuffers(package.capability),
                           AdvertisesNativeUhdBuffers(package.capability), nullptr,
                           AdvertisesRaster(package.capability))) {
        using frame_color_resolve::kFamily;
        auto known_candidate = [](const auto& resource) { return resource.pass_family == kFamily; };
        const auto expected = std::count_if(package.resources.begin(), package.resources.end(), known_candidate);
        if (!expected || diagnostics.size() - probe_begin != static_cast<std::size_t>(expected) ||
            !std::all_of(package.resources.begin(), package.resources.end(),
                [&](const auto& resource) {
                    return known_candidate(resource) || IsKnownPassFamily(resource.pass_family);
                }) ||
            !std::all_of(diagnostics.begin() + probe_begin, diagnostics.end(),
                [](const auto& diag) { return diag.code == "package_pass_family_unknown"; }))
            return false;
        diagnostics.resize(probe_begin);
    }"""
    adapter = original.replace("bool DecodePackage(", "bool DecodeResolveFixtureRecords(", 1)
    adapter = adapter.replace(gate, fixture_gate, 1)
    return '#include "nwp_frame_color_resolve.h"\n' + source[:end] + adapter + source[end:]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="c++")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nw-frame-color-resolve-") as work:
        work = Path(work)
        suite = cases()
        executable = work / "package-reader"
        fixture_decoder = work / "fixture_decoder.cpp"
        fixture_decoder.write_text(fixture_translation_unit())
        subprocess.run(
            [args.cxx, "-std=c++20", "-O1", "-I", ROOT / "src/package",
             ROOT / "fixtures/nwp-frame-color-resolve/package_reader.cpp",
             ROOT / "src/package/nwp_frame_color_resolve.cpp",
             fixture_decoder, "-o", executable],
            check=True, timeout=180, cwd=ROOT,
        )
        command = [executable]
        for name, (classification, data) in suite.items():
            path = work / (name + ".nwp")
            path.write_bytes(data)
            command += [classification, path]
        subprocess.run(command, check=True, timeout=20)
        blob = suite["neutral"][1]
        print(f"Cross-reader {len(suite)} cases; neutral bytes={len(blob)} sha256={hashlib.sha256(blob).hexdigest()}")


if __name__ == "__main__":
    main()
