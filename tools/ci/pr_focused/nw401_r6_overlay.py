"""Private R6 build slice. Never used by production, Studio or ordinary CI."""
from pathlib import Path

from nw08_authoring_runtime_overlay import generate, replace_once


def add_typed_retained_init_observation(header: str, cpp: str) -> tuple[str, str]:
    """One-shot RDL12 readback is private to the authoring build."""
    header = replace_once(header, "    bool observe_retained_geometry = false;\n",
        "    bool observe_retained_geometry = false;\n"
        "    bool observe_typed_retained_init = false;\n"
        "    bool (*typed_init_gate)(void*, const char*) noexcept = nullptr;\n"
        "    void* typed_init_gate_context = nullptr;\n"
        "    std::string typed_init_packet_sha256;\n"
        "    void (*typed_init_failure)(void*, const char*) noexcept = nullptr;\n"
        "    void* typed_init_failure_context = nullptr;\n",
        "typed retained INIT authoring config")
    header = replace_once(header, "    const package::Package& package() const noexcept",
        """    struct TypedInitCopyAllocation {
        std::uint64_t resources = 0u, upload = 0u, descriptor_bytes = 0u;
        std::uint64_t swapchain = 0u, readback = 0u, projected = 0u;
    };
    ExitCode readbackTypedRetainedInit(bool indices, std::vector<std::uint8_t>* bytes,
                                      TypedInitCopyAllocation* allocation);

    const package::Package& package() const noexcept""", "typed retained INIT observation API")
    header = replace_once(header, "    ExitCode ReadbackOutputBuffer(",
        "    bool PrepareTypedRetainedInit() const;\n"
        "    TypedInitCopyAllocation typed_init_copy_allocation_{};\n"
        "    ExitCode ReadbackOutputBuffer(",
        "typed retained INIT admission API")
    cpp = replace_once(cpp, r"""                             const char* stage,
                             const std::string& message) {
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
    (void)category;""",
        r"""                             const char* stage,
                             const std::string& message) {
    // The one-shot observer latches before any caller cleanup (notably the
    // stock shutdown release). Never forward the unrestricted diagnostic.
    if (config_.observe_typed_retained_init && config_.typed_init_failure != nullptr)
        config_.typed_init_failure(config_.typed_init_failure_context, diagnostic_code);
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
    (void)category;""", "typed retained INIT fail observer before cleanup")
    cpp = replace_once(cpp, "    ExitCode code = OpenDeviceAndWindow();\n",
        """    if (config_.observe_typed_retained_init && !PrepareTypedRetainedInit()) {
        return Fail(ExitCode::PackageValidationFailed, "authoring", "typed_retained_init_contract",
                    "package", "bounded neutral RDL12 typed INIT", "not admitted",
                    "initialize", "typed retained INIT observation requires the exact neutral role roster");
    }
    if (config_.observe_typed_retained_init && (!config_.typed_init_gate ||
        config_.typed_init_packet_sha256.size() != 64u ||
        !config_.typed_init_gate(config_.typed_init_gate_context, config_.typed_init_packet_sha256.c_str())))
        return ExitCode::InvalidArguments;
    ExitCode code = OpenDeviceAndWindow();
""", "typed retained INIT pre-device admission")
    cpp = replace_once(cpp, "ExitCode PackagePlayer::readbackPresentedOutput(",
        r"""bool PackagePlayer::PrepareTypedRetainedInit() const {
    if (!config_.headless || !config_.enable_validation || !config_.allow_software_adapter ||
        !config_.diagnostic_software_adapter_only || !config_.force_non_aliased_plan ||
        config_.observe_retained_geometry || config_.allow_audio_package || package_.audio_song.has_value() ||
        config_.diagnostic_dispatch_cutoff != UINT32_MAX || config_.width != 64u || config_.height != 64u ||
        config_.memory_budget_bytes != 128u * 1024u * 1024u) return false;

    constexpr std::uint64_t limit = 32u * 1024u * 1024u;
    std::uint64_t remaining = limit;
    for (const auto& resource : package_.resources) {
        if (resource.size_bytes > remaining) return false;
        remaining -= resource.size_bytes;
    }
    if (std::any_of(package_.frame.begin(), package_.frame.end(), [](const auto& op) {
            return op.opcode == "frame.select_cue";
        })) return false;

    std::size_t draw_tables = 0u, typed_tables = 0u;
    for (const auto& parameter : package_.parameters) {
        if (package::IsRetainedDrawsType(parameter.type)) {
            if (parameter.type != package::kRetainedDrawsTypeV12 || parameter.parameter_id != 10u)
                return false;
            ++draw_tables;
        }
        if (parameter.type == "retained_procedural_tables_v1") {
            if (parameter.parameter_id != 180u && parameter.parameter_id != 183u) return false;
            ++typed_tables;
        }
        if (parameter.name.rfind("nw17.reconstruction.", 0u) == 0u) return false;
    }
    if (draw_tables != 1u || typed_tables != 2u) return false;

    const auto* vertices = FindPackageResource(package_, 12u);
    const auto* indices = FindPackageResource(package_, 13u);
    if (vertices == nullptr || indices == nullptr || vertices->kind != "buffer" ||
        indices->kind != "buffer" || vertices->pass_family != package::kRetainedInitV12 ||
        indices->pass_family != package::kRetainedInitV12 || vertices->binding_slot != 2u ||
        indices->binding_slot != 3u || vertices->size_bytes < 60u * 32u ||
        indices->size_bytes < 60u * 4u) return false;

    // Package validation already established the canonical RDL12 schedule.
    // Check these closed capture handles again from ordered actual INIT.
    std::array<std::uint32_t, 6u> descriptors{};
    std::uint32_t root = 0u;
    constexpr std::array<std::uint32_t, 8u> expected{601u,604u,1108u,1109u,1112u,1116u,1117u,1120u};
    std::array<bool, expected.size()> seen{};
    for (const auto& op : package_.initialization) {
        if (op.opcode == "init.set_root_signature") {
            root = op.operands[0].u32;
            descriptors.fill(0u);
        } else if (op.opcode == "init.set_descriptor_table") {
            const auto i = op.operands[0].u32;
            if (i < descriptors.size()) descriptors[i] = op.operands[2].u32;
        } else if (op.opcode == "init.dispatch") {
            const auto id = op.operands[3].u32;
            const auto writer = std::find(expected.begin(), expected.end(), id);
            if (writer == expected.end()) {
                if (std::find(descriptors.begin(), descriptors.end(), 12u) != descriptors.end() ||
                    std::find(descriptors.begin(), descriptors.end(), 13u) != descriptors.end()) return false;
                continue;
            }
            const auto i = static_cast<std::size_t>(writer - expected.begin());
            if (seen[i] || descriptors[0] != 12u || descriptors[1] != 13u) return false;
            seen[i] = true;
            if (id == 601u && (root != 53u || descriptors !=
                    std::array<std::uint32_t, 6u>{12u, 13u, 14u, 10u, 150u, 180u} ||
                    op.operands[0].u32 != 1u || op.operands[1].u32 != 1u || op.operands[2].u32 != 1u))
                return false;
        } else if (op.opcode == "init.upload_resource" &&
                   (op.operands[0].u32 == 12u || op.operands[0].u32 == 13u)) {
            return false;
        }
    }
    return std::all_of(seen.begin(), seen.end(), [](bool matched) { return matched; });
}

ExitCode PackagePlayer::readbackTypedRetainedInit(bool indices, std::vector<std::uint8_t>* bytes,
                                                  TypedInitCopyAllocation* allocation) {
    if (!config_.observe_typed_retained_init || frames_rendered_ != 0u || allocation == nullptr)
        return ExitCode::InvalidArguments;
    *allocation = {};
    typed_init_copy_allocation_ = {};
    const auto status = ReadbackOutputBuffer(indices ? 13u : 12u, 0u,
                                             indices ? 60u * 4u : 60u * 32u, bytes);
    if (status != ExitCode::Success) return status;
    if (typed_init_copy_allocation_.readback == 0u) return ExitCode::ResourceAllocationFailed;
    *allocation = typed_init_copy_allocation_;
    return ExitCode::Success;
}

ExitCode PackagePlayer::readbackPresentedOutput(""", "fixed typed retained INIT output")
    cpp = replace_once(cpp, r"""            readback_allocation.SizeInBytes;
        if (projected > config_.memory_budget_bytes) {
""",
        r"""            readback_allocation.SizeInBytes;
        if (config_.observe_typed_retained_init && (id == 12u || id == 13u)) {
            // This is the stock concurrent allocation accounting immediately
            // before creating this specific staging allocation. A receipt is
            // returned only if the subsequent allocation, copy and wait pass.
            typed_init_copy_allocation_ = {
                stats_.engine_resource_bytes, stats_.engine_upload_bytes,
                descriptor_bytes, backbuffer_bytes, readback_allocation.SizeInBytes, projected};
        }
        if (projected > config_.memory_budget_bytes) {
""", "typed retained INIT concurrent readback budget observation")
    # These stock branches release or transfer the staging allocation before
    # calling Fail(). Latch at detection for this observer alone; keep the
    # stock cleanup and return ordering, and let the latch ignore the later Fail.
    for diagnostic, cleanup, exit_name in (
        ("readback_command_list_unavailable", "release_now", "CommandListRecordingFailed"),
        ("readback_reset_failed", "release_now", "CommandListRecordingFailed"),
        ("readback_close_failed", "release_now", "CommandListRecordingFailed"),
        ("readback_signal_failed", "defer_release", "GpuSubmissionFailed"),
        ("readback_map_failed", "release_now", "ResourceAllocationFailed"),
    ):
        anchor = (f'        {cleanup}();\n'
                  f'        return Fail(ExitCode::{exit_name}, "readback",\n'
                  f'                    "{diagnostic}",')
        cpp = replace_once(cpp, anchor,
            "        if (config_.observe_typed_retained_init && config_.typed_init_failure != nullptr)\n"
            f'            config_.typed_init_failure(config_.typed_init_failure_context, "{diagnostic}");\n'
            + anchor, "typed retained INIT readback failure before staging cleanup: " + diagnostic)
    cpp = replace_once(cpp, "        ID3D12Device* created = nullptr;\n",
        """        if (config_.observe_typed_retained_init &&
            (!require_warp || (adapter_desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) == 0u ||
             adapter_desc.VendorId != 0x1414u || adapter_desc.DeviceId != 0x008cu)) {
            candidate->Release();
            return ExitCode::InvalidArguments;
        }
        ID3D12Device* created = nullptr;
""", "R6 must verify Microsoft WARP before device creation")
    return header, cpp



def generate_private(repo_root: Path, output_dir: Path):
    """Emit the existing authoring overlay with a private INIT-only extension."""
    output_dir.mkdir(parents=True, exist_ok=False)
    generate(repo_root, output_dir)
    paths = [output_dir / name for name in ("package_player.h", "package_player.cpp")]
    updated = add_typed_retained_init_observation(*(path.read_text(encoding="utf-8") for path in paths))
    for path, text in zip(paths, updated, strict=True):
        path.write_text(text, encoding="utf-8", newline="\n")
