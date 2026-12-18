"""Native graph and capability admission for the frame-local raster filter.

Capability cases use the real native/Python evaluators with isolated resource
descriptors from the existing consumer classes. No GPU or native image result
is claimed by these portable model controls.
"""
from dataclasses import replace
from pathlib import Path
import subprocess
import sys

import pytest

from test_nw02_graph_semantics import _find_cxx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw04_player_contract as capability
import nwp_package as nwp


@pytest.fixture(scope="module")
def native_capability(tmp_path_factory):
    compiler = _find_cxx()
    if compiler is None:
        pytest.skip("raster spatial capability admission requires a C++20 compiler")
    directory = tmp_path_factory.mktemp("raster-spatial-capability")
    source = directory / "capability.cpp"
    source.write_text(r'''
#include "package/nwp_format.h"
#include "player/capability_requirements.h"
#include <iostream>
#include <string>

int main(int argc, char** argv) {
    if (argc != 5) return 2;
    const std::string format_name(argv[1]), kind(argv[2]), usage(argv[3]), missing(argv[4]);
    nw::package::ResourceDescriptor resource{};
    resource.resource_id = 1u;
    resource.name = "consumer";
    resource.kind = kind;
    resource.format = format_name;
    resource.usage = usage;
    resource.pass_family = "compute.nw06.generate";
    resource.width = kind == "texture2d" ? 16u : 0u;
    resource.height = kind == "texture2d" ? 16u : 0u;
    resource.size_bytes = kind == "buffer" ? 256u :
        (format_name == "DXGI_FORMAT_R32G32B32A32_FLOAT" ? 4096u : 1024u);
    nw::package::Package model{};
    model.resources.push_back(resource);
    auto& requirement = model.capability;
    requirement.required_dxgi_formats = {format_name};
    requirement.required_init_instructions.clear();
    requirement.required_frame_instructions.clear();
    requirement.emitted_shader_targets.clear();
    requirement.max_cbv_srv_uav_descriptors_per_frame = usage == "uav_srv" ? 2u : 1u;
    requirement.max_sampler_descriptors_per_frame = 0u;
    requirement.max_root_signature_dword_cost = 0u;
    requirement.limit_max_texture_2d_dimension = resource.width;
    requirement.limit_max_compute_threads_per_group = 0u;
    requirement.limit_max_buffer_bytes = kind == "buffer" ? resource.size_bytes : 0u;
    requirement.limit_swap_chain_buffer_count = 0u;
    requirement.compiler_fingerprint = "sha256:v1:" + std::string(64u, '0');
    requirement.profile_fingerprint = nw::package::ComputeProfileFingerprint(requirement);
    auto adapter = nw::player::MakeBaselineQueriedCapabilities(nw::package::kMinWindowsBuild);
    for (auto& format : adapter.formats) {
        if (format.format != format_name) continue;
        if (missing == "shader_resource") format.shader_resource = false;
        if (missing == "unordered_access") format.unordered_access = false;
        if (missing == "dimension") { format.buffer = false; format.texture2d = false; }
        if (missing == "supported") format.supported = false;
    }
    const auto result = nw::player::EvaluatePackageCapabilities(model, adapter);
    for (const auto& failure : result.failures) std::cout << failure.code << '\n';
    return 0;
}
''', encoding="ascii")
    executable = directory / "capability"
    sources = [source, ROOT / "src/package/nwp_format.cpp",
               ROOT / "src/player/capability_requirements.cpp"]
    if Path(compiler).name.lower() in {"cl", "cl.exe"}:
        executable = executable.with_suffix(".exe")
        command = [compiler, "/nologo", "/std:c++20", "/EHsc", "/Od", "/I", str(ROOT / "src"),
                   *map(str, sources), f"/Fe:{executable}"]
    else:
        command = [compiler, "-std=c++20", "-O0", "-I", str(ROOT / "src"),
                   *map(str, sources), "-o", str(executable)]
    result = subprocess.run(command, cwd=directory, capture_output=True, text=True,
                            timeout=180, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    return executable


def evaluate_both(executable, format_name, kind, usage, missing="none"):
    resource = nwp.ResourceDescriptor(
        1, "consumer", kind, format_name, usage, "compute.nw06.generate",
        width=16 if kind == "texture2d" else 0,
        height=16 if kind == "texture2d" else 0,
        size_bytes=256 if kind == "buffer" else
        (4096 if format_name == "DXGI_FORMAT_R32G32B32A32_FLOAT" else 1024),
    )
    derived = nwp.derive_capability_requirements([resource], [], [], [], [])
    requirement = nwp.CapabilityRecord(
        **derived, required_init_instructions=(), required_frame_instructions=(),
        emitted_shader_targets=(), compiler_fingerprint="sha256:v1:" + "0" * 64,
    )
    requirement = replace(requirement, profile_fingerprint=requirement.computed_profile_fingerprint())
    model = nwp.NwpPackage(capability=requirement, resources=[resource])
    assert capability.validate_package_requirements(model) == []
    adapter = capability.baseline_adapter()
    support = adapter["formats"][format_name]
    if missing == "dimension":
        support.update(buffer=False, texture2d=False)
    elif missing != "none":
        support[missing] = False
    python_codes = [failure.code for failure in capability.evaluate_package_against_adapter(model, adapter)]
    native = subprocess.run([str(executable), format_name, kind, usage, missing],
                            capture_output=True, text=True, timeout=10, check=False)
    assert native.returncode == 0, native.stdout + native.stderr
    return python_codes, native.stdout.splitlines()


@pytest.mark.parametrize("format_name,kind", [
    pytest.param("DXGI_FORMAT_R8G8B8A8_UNORM", "texture2d", id="rgba8-material-and-spatial"),
    pytest.param("DXGI_FORMAT_R32G32B32A32_FLOAT", "texture2d", id="rgba32f-material-and-bloom"),
    pytest.param("DXGI_FORMAT_R32_UINT", "buffer", id="raster-multipart-retained-storage"),
])
@pytest.mark.parametrize("missing", ["none", "shader_resource", "unordered_access", "dimension", "supported"])
def test_combined_views_require_both_format_capabilities(native_capability, format_name, kind, missing):
    expected = [] if missing == "none" else ["package_capability_format_usage"]
    assert evaluate_both(native_capability, format_name, kind, "uav_srv", missing) == (expected, expected)


@pytest.mark.parametrize("usage,missing,accepted", [
    ("srv", "unordered_access", True), ("srv", "shader_resource", False),
    ("uav", "shader_resource", True), ("uav", "unordered_access", False),
])
def test_plain_views_keep_their_separate_requirements(native_capability, usage, missing, accepted):
    expected = [] if accepted else ["package_capability_format_usage"]
    assert evaluate_both(native_capability, "DXGI_FORMAT_R32_UINT", "buffer", usage, missing) == (expected, expected)


def test_depth_srv_keeps_its_typed_depth_view_admission(native_capability):
    # D32's combined view is created as R32_TYPELESS, with an R32_FLOAT SRV.
    # Its existing admission must not require a D32 shader-resource flag.
    assert evaluate_both(native_capability, "DXGI_FORMAT_D32_FLOAT", "texture2d", "dsv_srv",
                         "shader_resource") == ([], [])
