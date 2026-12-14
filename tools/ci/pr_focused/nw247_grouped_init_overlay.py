"""Generate a disposable RDL6 grouped INIT observer from the ordinary Studio sources."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError("grouped INIT splice has drifted: " + old[:110])
    return text.replace(old, new, 1)


PUBLIC = r"""
    struct GroupedObservation {
        std::uint32_t owner, resource, ordinal;
        std::uint64_t bytes;
        std::string role;
    };
    const std::vector<GroupedObservation>& groupedObservations() const noexcept {
        return grouped_observations_;
    }
    ExitCode readbackGroupedInit(std::size_t index, std::vector<std::uint8_t>* bytes,
                                 std::uint64_t* submitted, std::uint64_t* completed);
"""

METHODS = r"""
bool PackagePlayer::PrepareGroupedObservation() {
    if (!config_.headless || !config_.enable_validation ||
        !config_.allow_software_adapter || !config_.diagnostic_software_adapter_only ||
        config_.diagnostic_dispatch_cutoff != UINT32_MAX || config_.observe_retained_geometry ||
        config_.width != 1920u || config_.height != 1080u || !grouped_authenticated_file_) return false;
    const bool linked = package_.audio_song.has_value();
    if (package_.flags != (1u | (linked ? package::kAudioExtensionFlag : 0u))) return false;
    const auto cues = std::count_if(package_.frame.begin(), package_.frame.end(),
        [](const auto& op) { return op.opcode == "frame.select_cue"; });
    if (cues != (linked ? 3 : 0)) return false;
    grouped_observations_.clear();
    auto add = [&](std::uint32_t owner, std::uint32_t id, std::uint32_t ordinal, std::uint32_t slot,
                   std::uint64_t length, const char* name, const char* format, const char* role) {
        const auto* resource = FindPackageResource(package_, id);
        if (!resource || resource->kind != "buffer" || resource->usage != "uav" ||
            resource->name != name || resource->format != format || resource->pass_family != package::kRetainedInitV6 ||
            resource->binding_slot != slot || resource->binding_space != 0u || resource->size_bytes != length ||
            std::any_of(grouped_observations_.begin(), grouped_observations_.end(),
                        [&](const auto& item) { return item.resource == id; })) return false;
        grouped_observations_.push_back({owner, id, ordinal, length, role});
        return true;
    };
    auto word = [](const std::vector<std::uint8_t>& bytes, std::size_t i) {
        const auto* p = bytes.data()+4u*i;
        return std::uint32_t(p[0]) | (std::uint32_t(p[1]) << 8u) |
               (std::uint32_t(p[2]) << 16u) | (std::uint32_t(p[3]) << 24u);
    };
    std::size_t owners = 0u, sidecars = 0u;
    for (const auto& p : package_.parameters) {
        if (package::IsRetainedGeometryRecipeType(p.type)) ++sidecars;
        if (!package::IsRetainedDrawsType(p.type)) continue;
        if (p.type != package::kRetainedDrawsTypeV6 || ++owners > (linked ? 2u : 1u)) return false;
        const auto& bytes = p.value;
        const auto owner = p.parameter_id;
        if (bytes.size() != 64u+8u*128u || word(bytes, 0u) != 0x364c4452u ||
            word(bytes, 1u) != 6u || word(bytes, 2u) != 8u || word(bytes, 3u) != owner ||
            word(bytes, 4u) != 2u || word(bytes, 11u) != 0u) return false;
        std::uint32_t ordinals = 0u;
        for (const auto& recipe : package_.parameters) {
            if (recipe.type != package::kRetainedDeformedRecipeType || recipe.value.size() < 32u ||
                word(recipe.value, 4u) != owner) continue;
            const auto ordinal = word(recipe.value, 3u);
            if (word(recipe.value, 0u) != 0x32524752u || word(recipe.value, 1u) != 2u ||
                word(recipe.value, 2u) != 3u || ordinal > 1u || (ordinals & (1u << ordinal))) return false;
            ordinals |= (1u << ordinal);
        }
        const auto vb = word(bytes, 22u), ib = word(bytes, 23u);
        if (ordinals != 3u ||
            !add(owner, vb, 0u, 2u, 41088u, "receiver_vertices", "DXGI_FORMAT_R32G32B32A32_FLOAT", "vertices") ||
            !add(owner, ib, 0u, 3u, 5136u, "receiver_indices", "DXGI_FORMAT_R32_UINT", "indices")) return false;
        for (std::uint32_t ordinal = 0u; ordinal < 8u; ++ordinal) {
            const std::size_t row = 16u+32u*ordinal;
            const bool auxiliary = (ordinal & 1u) != 0u;
            if (word(bytes, row+6u) != vb || word(bytes, row+7u) != ib ||
                word(bytes, row+8u) != (auxiliary ? 300u : 0u) ||
                word(bytes, row+9u) != (auxiliary ? 984u : 300u) || word(bytes, row+11u) != 1284u ||
                word(bytes, row+27u) != std::uint32_t(auxiliary) ||
                !add(owner, word(bytes, row+5u), ordinal, 7u, 20u, "arguments", "DXGI_FORMAT_R32_UINT", "arguments"))
                return false;
        }
    }
    return owners == (linked ? 2u : 1u) && sidecars == 2u*owners;
}

ExitCode PackagePlayer::readbackGroupedInit(std::size_t index, std::vector<std::uint8_t>* bytes,
                                             std::uint64_t* submitted, std::uint64_t* completed) {
    if (config_.grouped_package.empty() || frames_rendered_ != 0u || index >= grouped_observations_.size() ||
        submitted == nullptr || completed == nullptr) return ExitCode::InvalidArguments;
#if defined(_WIN32)
    auto* state = platform_.get();
    if (!state || !state->fence || state->frames.empty() || !state->deferred_readbacks.empty()) return ExitCode::InvalidArguments;
    const auto fence = next_fence_value_;
    const auto& item = grouped_observations_[index];
    const auto result = ReadbackOutputBuffer(item.resource, 0u, item.bytes, bytes);
    if (result != ExitCode::Success) return result;
    const auto retired = state->fence->GetCompletedValue();
    if (next_fence_value_ != fence+1u || state->frames[0].fence_value != fence ||
        retired == UINT64_MAX || retired < fence || !state->deferred_readbacks.empty()) return ExitCode::GpuSubmissionFailed;
    *submitted = fence;
    *completed = retired;
    return ExitCode::Success;
#else
    static_cast<void>(bytes);
    return ExitCode::InvalidArguments;
#endif
}
"""

CAPTURE = r"""
bool CaptureGroupedInit(nw::player::PackagePlayer* player, const std::string& directory) {
    const auto& items = player->groupedObservations();
    if (items.size() != 10u && items.size() != 20u) return false;
    std::string manifest = "{\"package_sha256\":\"" + player->package_sha256() +
        "\",\"all_readbacks_completed\":true,\"buffers\":[";
    std::uint64_t prior = 0u;
    for (std::size_t i = 0; i < items.size(); ++i) {
        const auto& item = items[i];
        const auto filename = "grouped_" + std::to_string(item.owner) + "_" + item.role + "_" +
            std::to_string(item.ordinal) + ".bin";
        std::vector<std::uint8_t> bytes;
        std::uint64_t submitted = 0u, completed = 0u;
        if (player->readbackGroupedInit(i, &bytes, &submitted, &completed) != nw::player::ExitCode::Success ||
            submitted <= prior || bytes.size() != item.bytes || !WriteReadback(directory + "/" + filename, bytes)) return false;
        prior = submitted;
        if (i != 0u) manifest += ",";
        manifest += "{\"owner\":" + std::to_string(item.owner) + ",\"resource\":" + std::to_string(item.resource) +
            ",\"ordinal\":" + std::to_string(item.ordinal) + ",\"bytes\":" + std::to_string(item.bytes) +
            ",\"role\":\"" + item.role + "\",\"file\":\"" + filename + "\",\"sha256\":\"" +
            nw::package::Sha256Hex(bytes) + "\",\"submitted_fence\":" + std::to_string(submitted) +
            ",\"completed_fence\":" + std::to_string(completed) + "}";
    }
    manifest += "]}\n";
    return WriteReadback(directory + "/grouped-init.json",
                         std::vector<std::uint8_t>(manifest.begin(), manifest.end()));
}
"""


def generate(repo: Path, directory: Path):
    sys.path.insert(0, str(repo / "tools"))
    import nw08_authoring_runtime_overlay as ordinary

    ordinary.generate(repo, directory)
    header = directory / "package_player.h"
    text = header.read_text(encoding="utf-8")
    text = replace(text, "    bool observe_retained_geometry = false;\n",
                   "    bool observe_retained_geometry = false;\n    std::string grouped_package;\n")
    text = replace(text, "    const package::Package& package() const noexcept",
                   PUBLIC + "    const package::Package& package() const noexcept")
    text = replace(text, "    bool PrepareRetainedObservation();\n", """    bool PrepareRetainedObservation();
    bool PrepareGroupedObservation();
    bool grouped_authenticated_file_ = false;
    std::vector<GroupedObservation> grouped_observations_;
""")
    header.write_text(text, encoding="utf-8", newline="\n")

    cpp = directory / "package_player.cpp"
    text = cpp.read_text(encoding="utf-8")
    text = replace(text, "    ExitCode code = OpenDeviceAndWindow();\n",
                   """    if (!config_.grouped_package.empty() && !PrepareGroupedObservation())
        return Fail(ExitCode::PackageValidationFailed, "authoring", "grouped_observation_contract",
                    "RDL6 INIT", "bound grouped deformation package", "wrong package", "initialize",
                    "grouped INIT requires the closed neutral grouped deformation witness");
    ExitCode code = OpenDeviceAndWindow();
""")
    text = replace(text, "ExitCode PackagePlayer::readbackPresentedOutput(",
                   METHODS + "\nExitCode PackagePlayer::readbackPresentedOutput(")
    # The stock model initializer clears its published digest, and the file
    # initializer installs it only after successful model initialization.
    # Bind the digest of the ordinary validated file load before either step.
    file_anchor = "ExitCode PackagePlayer::initializeFromFile(const char* package_path) {"
    if text.count(file_anchor) != 1:
        raise ValueError("grouped INIT file initializer anchor changed")
    prefix, _, file_initializer = text.partition(file_anchor)
    file_initializer = replace(file_initializer, "    const ExitCode code = initialize(loaded.package);\n", r"""    if (!config_.grouped_package.empty()) {
        if (loaded.package_sha256 != config_.grouped_package)
            return Fail(ExitCode::PackageValidationFailed, "authoring", "grouped_observation_file_digest",
                        "exact release NWP", "reviewed package digest", "different loaded file", "initialize",
                        "grouped INIT package digest differs from the validated file");
        grouped_authenticated_file_ = true;
    }
    const ExitCode code = initialize(loaded.package);
    grouped_authenticated_file_ = false;
""")
    text = prefix + file_anchor + file_initializer
    cpp.write_text(text, encoding="utf-8", newline="\n")

    name = "nw_studio_preview_host.cpp"
    host = (repo / "src/studio" / name).read_text(encoding="utf-8")
    host = replace(host, "    bool observe_retained_geometry = false;\n",
                   "    bool observe_retained_geometry = false;\n    std::string grouped_package;\n")
    host = replace(host, '        } else if (arg == "--observe-retained-geometry") {',
                   '''        } else if (arg == "--grouped-package-sha256" && next(&value)) {
            if (!options->grouped_package.empty()) return false;
            options->grouped_package = value;
            if (options->grouped_package.size() != 64u ||
                options->grouped_package.find_first_not_of("0123456789abcdef") != std::string::npos) return false;
        } else if (arg == "--observe-retained-geometry") {''')
    host = replace(host, "           (!options->observe_retained_geometry ||",
                   """           (options->grouped_package.empty() ||
            (options->headless && options->session && options->validation && options->software_adapter_only &&
             options->allow_software_adapter && options->width == 1920u && options->height == 1080u && options->tick == 0u &&
             !options->capture_dir.empty() && !options->stats_path.empty() && !options->observe_retained_geometry &&
             !options->profile_gpu_stages && !options->observe_native_failure && options->offline_frame_wait_ms == 0u)) &&
           (!options->observe_retained_geometry ||""")
    host = replace(host, "int RunSession(const Options& options, nw::player::PackagePlayer* player) {",
                   CAPTURE + "\nint RunSession(const Options& options, nw::player::PackagePlayer* player) {\n"
                   "    bool grouped_init_captured = false;")
    host = replace(host, "        if (options.observe_retained_geometry) {",
                   r"""        if (!options.grouped_package.empty()) {
            if (command == "grouped-init" && !grouped_init_captured && session_renders == 0u) {
                grouped_init_captured = CaptureGroupedInit(player, options.capture_dir);
                std::printf("{\"event\":\"grouped-init\",\"ok\":%s}\n", grouped_init_captured ? "true" : "false");
                std::fflush(stdout);
                if (!grouped_init_captured) break;
                continue;
            }
            if (command != "quit" && (!grouped_init_captured || command.rfind("render ", 0u) != 0u)) {
                std::printf("{\"event\":\"error\",\"message\":\"invalid grouped INIT command\"}\n");
                std::fflush(stdout);
                continue;
            }
        }
        if (options.observe_retained_geometry) {""")
    host = replace(host, "    config.observe_retained_geometry = options.observe_retained_geometry;\n",
                   "    config.observe_retained_geometry = options.observe_retained_geometry;\n"
                   "    config.grouped_package = options.grouped_package;\n")
    (directory / name).write_text(host, encoding="utf-8", newline="\n")


def stage_cmake(repo: Path, directory: Path):
    text = (repo / "src/studio/CMakeLists.txt").read_text(encoding="utf-8")
    text = replace(text, '"${NW_STUDIO_ROOT}/tools/nw08_authoring_runtime_overlay.py"',
                   '"${NW_STUDIO_ROOT}/tools/ci/pr_focused/nw247_grouped_init_overlay.py"')
    text = replace(text, "add_executable(nodewerk-studio-preview nw_studio_preview_host.cpp",
                   'add_executable(nodewerk-studio-preview "${_nw08_generated_runtime_dir}/nw_studio_preview_host.cpp"')
    directory.mkdir()
    (directory / "CMakeLists.txt").write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    generate(args.repo_root.resolve(), args.output_dir)
