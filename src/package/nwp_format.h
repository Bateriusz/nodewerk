#pragma once

// NW-03: `.nwp` version 1 compiler-to-player container.
//
// The package is an execution contract, not an authoring document.  It stores
// capability requirements, resource descriptors, primitive initialization/frame
// instructions, parameter/timeline data, raw shader payloads, raw root-signature
// payloads, and an integrity checksum.  Source maps, reflection tables, editor
// layout, source paths, and source text live in development sidecars.
//
// The integrity checksum detects corruption.  It is not an authenticity
// signature, and parsing is not a sandbox for hostile shader payloads.

#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#ifndef NW05_FROZEN_EMBEDDED_SPECIALIZATION
#define NW05_FROZEN_EMBEDDED_SPECIALIZATION 0
#endif

#ifndef NW09_FORCE_STATEFUL_PACKAGE_MODEL
#define NW09_FORCE_STATEFUL_PACKAGE_MODEL 0
#endif

#ifndef NW13_NATIVE_UHD_READER
#define NW13_NATIVE_UHD_READER 1
#endif

#ifndef NW_PACKAGE_AUDIO
#define NW_PACKAGE_AUDIO (!NW05_FROZEN_EMBEDDED_SPECIALIZATION || NW09_FORCE_STATEFUL_PACKAGE_MODEL)
#endif

namespace nw::package {

inline constexpr std::array<std::uint8_t, 8> kMagic = {
    'N', 'W', 'P', 'K', 'G', '1', '\n', '\0'};
inline constexpr std::uint16_t kVersionMajor = 1;
inline constexpr std::uint16_t kVersionMinor = 0;
// NW-09 explicit stateful-content extension.  Stateless packages continue to
// emit kVersionMinor bytes exactly.
inline constexpr std::uint16_t kVersionMinorStateful = 1;
inline constexpr std::uint16_t kVersionMinorAudio = 2;
inline constexpr std::uint16_t kVersionMinorLinkedFilm = 3;
inline constexpr std::uint32_t kAudioExtensionFlag = 4u;
inline constexpr std::uint32_t kLinkedFilmExtensionFlag = 8u;
inline constexpr std::string_view kSectionAudio = "AUDI";
// HIST record layout version (the package minor remains 1).
inline constexpr std::uint16_t kHistoryRecordVersion = 2;
inline constexpr std::uint32_t kStatefulExtensionFlag = 2u;
inline constexpr std::uint64_t kTimelineTicksPerSimulationTick = 400u;
inline constexpr std::uint32_t kHeaderSize = 64;
inline constexpr std::uint32_t kSectionEntrySize = 32;
inline constexpr std::uint32_t kChecksumSize = 32;

inline constexpr std::string_view kSectionCapability = "CAP ";
inline constexpr std::string_view kSectionResources = "RES ";
inline constexpr std::string_view kSectionInitialization = "INIT";
inline constexpr std::string_view kSectionFrame = "FRAM";
inline constexpr std::string_view kSectionParameters = "PARM";
inline constexpr std::string_view kSectionShaders = "SHDR";
inline constexpr std::string_view kSectionRootSignatures = "RSIG";
inline constexpr std::string_view kSectionDev = "DEVC";
inline constexpr std::string_view kSectionHistory = "HIST";
inline constexpr std::string_view kSectionCheckpoints = "CKPT";

inline constexpr std::string_view kCommonProfileId =
    "nw.common.d3d12.fl12_0.sm6_0.v1";
inline constexpr std::string_view kCommonRequirementsDigest =
    "sha256:v1:d2c53aeaebb76024b3ec89f59814a00e84aaa5131e190a802ede0a956302e17a";
inline constexpr std::string_view kPinnedDxcVersion = "1.8.2407";
inline constexpr std::string_view kOptionalWaveOpsProfileId =
    "nw.optional.d3d12.wave_ops.v1";
inline constexpr std::string_view kOptionalWaveOpsRequirementsDigest =
    "sha256:v1:4a95a94d96d66eaccc3127a0b84d57b6e28d7a5f53a80b2d1ad2030e35e9d3a7";

inline constexpr std::uint32_t kFeatureLevel12_0 = 0xC000u;
inline constexpr std::uint32_t kShaderModel6_0 = 0x0060u;
inline constexpr std::string_view kShaderModelText6_0 = "6_0";
inline constexpr std::uint32_t kResourceBindingTier2 = 2u;
inline constexpr std::uint32_t kResourceHeapTier2 = 2u;
inline constexpr std::uint32_t kMinWindowsBuild = 22631u;
inline constexpr std::uint32_t kMaxCbvSrvUavDescriptorsPerFrame = 4096u;
inline constexpr std::uint32_t kMaxSamplerDescriptorsPerFrame = 64u;
inline constexpr std::uint32_t kMaxRootSignatureDwordCost = 16u;
inline constexpr std::uint32_t kMaxComputeThreadsPerGroup = 1024u;
inline constexpr std::uint32_t kMaxTexture2dDimension = 8192u;
inline constexpr std::uint32_t kMaxTextureArraySize = 2048u;
inline constexpr std::uint32_t kMaxMipLevels = 15u;
inline constexpr std::uint64_t kMaxBufferBytes = 64ull * 1024ull * 1024ull;
inline constexpr std::uint32_t kSwapChainBufferCount = 2u;

// Additive raster-state instruction. Existing graphics-pipeline state is unchanged.
constexpr bool ValidRasterPipelineState(std::uint32_t state, bool grouped = false) noexcept {
    return (state & ~0x3fu) == 0u && (state & 3u) <= (grouped ? 2u : 1u) &&
           ((state >> 4u) & 3u) != 3u &&
           ((state & 8u) == 0u || (state & 4u) != 0u);
}

inline constexpr std::size_t kMaxPackageBytes = 64u * 1024u * 1024u;
inline constexpr std::size_t kMaxSectionBytes = 16u * 1024u * 1024u;
inline constexpr std::size_t kMaxLinkedFilmParameterBytes = 24u * 1024u * 1024u;
inline constexpr std::size_t kMaxSupportedSectionBytes = kMaxLinkedFilmParameterBytes;
constexpr std::size_t SectionByteLimit(std::string_view name, std::uint16_t minor) noexcept {
    return name == kSectionParameters && minor == kVersionMinorLinkedFilm
        ? kMaxLinkedFilmParameterBytes : kMaxSectionBytes;
}
// Aggregate cap for decoded payload copies.  Blob tables are deduplicated, so
// a valid package normally stays far below this; the cap prevents a malicious
// table from multiplying one large blob by thousands of references.
inline constexpr std::size_t kMaxDecodedBytes = 4u * kMaxPackageBytes;
inline constexpr std::uint32_t kMaxSectionCount = 64u;
inline constexpr std::uint32_t kMaxRecordCount = 4096u;
inline constexpr std::uint32_t kMaxFieldCount = 64u;
inline constexpr std::uint16_t kMaxStringBytes = 4096u;
inline constexpr std::uint32_t kMaxBlobBytes = 8u * 1024u * 1024u;
inline constexpr std::uint32_t kMaxInstructionOperands = 32u;

struct Diagnostic {
    std::string code;
    std::string message;
    std::string section;
    std::uint64_t offset = 0;
    bool has_offset = false;
};

std::string DiagnosticToJson(const Diagnostic& diagnostic);

struct CapabilityRecord {
    std::string profile_id =
        std::string(kCommonProfileId.data(), kCommonProfileId.size());
    std::string requirements_digest = std::string(
        kCommonRequirementsDigest.data(), kCommonRequirementsDigest.size());
    std::string optional_profile_id;
    std::string optional_requirements_digest;
    bool optional_profile_separate_artifact = true;
    std::uint32_t feature_level = kFeatureLevel12_0;
    std::uint32_t shader_model = kShaderModel6_0;
    std::string shader_model_text = std::string(kShaderModelText6_0.data(),
                                                kShaderModelText6_0.size());
    std::uint32_t resource_binding_tier = kResourceBindingTier2;
    std::uint32_t resource_heap_tier = kResourceHeapTier2;
    std::uint32_t direct_queue_count = 1u;
    std::uint32_t max_cbv_srv_uav_descriptors_per_frame =
        kMaxCbvSrvUavDescriptorsPerFrame;
    std::uint32_t max_sampler_descriptors_per_frame =
        kMaxSamplerDescriptorsPerFrame;
    std::uint32_t max_root_signature_dword_cost = kMaxRootSignatureDwordCost;
    std::uint32_t min_windows_build = kMinWindowsBuild;
    std::vector<std::string> required_dxgi_formats = {
        "DXGI_FORMAT_R8G8B8A8_UNORM",
        "DXGI_FORMAT_R32G32B32A32_FLOAT",
        "DXGI_FORMAT_R32_UINT",
        "DXGI_FORMAT_D32_FLOAT"};
    std::uint32_t limit_max_texture_2d_dimension = kMaxTexture2dDimension;
    std::uint32_t limit_max_compute_threads_per_group =
        kMaxComputeThreadsPerGroup;
    std::uint64_t limit_max_buffer_bytes = kMaxBufferBytes;
    std::uint32_t limit_swap_chain_buffer_count = kSwapChainBufferCount;
    std::vector<std::string> emitted_shader_targets = {"cs_6_0"};
    bool runtime_dxc_dependency = false;
    bool runtime_slang_dependency = false;
    bool agility_sdk_required = false;
    std::string toolchain_dxc_version = "1.8.2407";
    std::string toolchain_identity = "dxc:1.8.2407";
    std::string compiler_fingerprint;
    std::string profile_fingerprint;
    std::vector<std::string> required_init_instructions = {
        "init.create_pipeline", "init.create_resource",
        "init.create_root_signature"};
    std::vector<std::string> required_frame_instructions = {
        "frame.dispatch", "frame.set_descriptor_table",
        "frame.set_root_signature"};
};

std::string ComputeProfileFingerprint(const CapabilityRecord& capability);

inline constexpr std::string_view kRetainedInit = "compute.nw06.retained_init";
inline constexpr std::string_view kRetainedSurface = "graphics.nw06.retained_surface";
inline constexpr std::string_view kRetainedOutput = "compute.nw06.retained_output";
inline constexpr std::string_view kRetainedDrawsType = "retained_draws_v1";
inline constexpr std::string_view kRetainedInitV2 = "compute.nw06.retained_init.v2";
inline constexpr std::string_view kRetainedSurfaceV2 = "graphics.nw06.retained_surface.v2";
inline constexpr std::string_view kRetainedOutputV2 = "compute.nw06.retained_output.v2";
inline constexpr std::string_view kRetainedDrawsTypeV2 = "retained_draws_v2";
inline constexpr std::string_view kRetainedGeometryRecipeType = "retained_geometry_recipe_v1";
inline constexpr std::string_view kRetainedDeformedRecipeType = "retained_geometry_recipe_v2";
inline constexpr std::string_view kRetainedDeformedEntry = "RetainedStaticGroupDeformedCS";
inline constexpr bool IsRetainedGeometryRecipeType(std::string_view type) {
    return type == kRetainedGeometryRecipeType || type == kRetainedDeformedRecipeType;
}
inline constexpr std::uint32_t kRetainedGeometryRecipeSlot = 14u;
inline constexpr std::string_view kRetainedInitV3 = "compute.nw06.retained_init.v3";
inline constexpr std::string_view kRetainedSurfaceV3 = "graphics.nw06.retained_surface.v3";
inline constexpr std::string_view kRetainedOutputV3 = "compute.nw06.retained_output.v3";
inline constexpr std::string_view kRetainedDrawsTypeV3 = "retained_draws_v3";
inline constexpr std::string_view kRetainedInitV4 = "compute.nw06.retained_init.v4";
inline constexpr std::string_view kRetainedSurfaceV4 = "graphics.nw06.retained_surface.v4";
inline constexpr std::string_view kRetainedOutputV4 = "compute.nw06.retained_output.v4";
inline constexpr std::string_view kRetainedDrawsTypeV4 = "retained_draws_v4";
inline constexpr std::string_view kRetainedInitV5 = "compute.nw06.retained_init.v5";
inline constexpr std::string_view kRetainedSurfaceV5 = "graphics.nw06.retained_surface.v5";
inline constexpr std::string_view kRetainedOutputV5 = "compute.nw06.retained_output.v5";
inline constexpr std::string_view kRetainedDrawsTypeV5 = "retained_draws_v5";
inline constexpr std::string_view kRetainedInitV6 = "compute.nw06.retained_init.v6";
inline constexpr std::string_view kRetainedSurfaceV6 = "graphics.nw06.retained_surface.v6";
inline constexpr std::string_view kRetainedOutputV6 = "compute.nw06.retained_output.v6";
inline constexpr std::string_view kRetainedDrawsTypeV6 = "retained_draws_v6";
inline constexpr std::string_view kRetainedInitV7 = "compute.nw06.retained_init.v7";
inline constexpr std::string_view kRetainedSurfaceV7 = "graphics.nw06.retained_surface.v7";
inline constexpr std::string_view kRetainedOutputV7 = "compute.nw06.retained_output.v7";
inline constexpr std::string_view kRetainedDrawsTypeV7 = "retained_draws_v7";
inline constexpr std::string_view kRetainedInitV8 = "compute.nw06.retained_init.v8";
inline constexpr std::string_view kRetainedSurfaceV8 = "graphics.nw06.retained_surface.v8";
inline constexpr std::string_view kRetainedOutputV8 = "compute.nw06.retained_output.v8";
inline constexpr std::string_view kRetainedDrawsTypeV8 = "retained_draws_v8";
inline constexpr std::string_view kRetainedInitV9 = "compute.nw06.retained_init.v9";
inline constexpr std::string_view kRetainedSurfaceV9 = "graphics.nw06.retained_surface.v9";
inline constexpr std::string_view kRetainedOutputV9 = "compute.nw06.retained_output.v9";
inline constexpr std::string_view kRetainedDrawsTypeV9 = "retained_draws_v9";
inline constexpr std::string_view kRetainedInitV10 = "compute.nw06.retained_init.v10";
inline constexpr std::string_view kRetainedSurfaceV10 = "graphics.nw06.retained_surface.v10";
inline constexpr std::string_view kRetainedOutputV10 = "compute.nw06.retained_output.v10";
inline constexpr std::string_view kRetainedDrawsTypeV10 = "retained_draws_v10";
inline constexpr std::string_view kRetainedDrawsTypeV11 = "retained_draws_v11";
inline constexpr std::string_view kRetainedInitV12 = "compute.nw06.retained_init.v12";
inline constexpr std::string_view kRetainedSurfaceV12 = "graphics.nw06.retained_surface.v12";
inline constexpr std::string_view kRetainedOutputV12 = "compute.nw06.retained_output.v12";
inline constexpr std::string_view kRetainedDrawsTypeV12 = "retained_draws_v12";
inline constexpr std::string_view kRetainedProceduralTypeV12 = "retained_procedural_geometry_v1";
inline constexpr std::string_view kRetainedProceduralTablesTypeV12 = "retained_procedural_tables_v1";
inline constexpr std::uint32_t kMaxRetainedProceduralTableBytesV12 = 7348288u;
inline constexpr std::string_view kRetainedOutwardTypeV12 = "retained_outward_shell_v1";
inline constexpr std::string_view kRetainedImageTypeV12 = "retained_image_program_v1";
inline constexpr std::string_view kRetainedPoseTypeV12 = "retained_frame_pose_v1";
inline constexpr std::uint32_t kMaxRetainedDrawBytesV12 = 3328u * 4u;
inline constexpr std::uint32_t RetainedV12PayloadLimit(std::string_view type) noexcept {
    if (type == kRetainedProceduralTypeV12) return 128u * 1024u;
    if (type == kRetainedProceduralTablesTypeV12) return kMaxRetainedProceduralTableBytesV12;
    if (type == kRetainedOutwardTypeV12) return 160u * 1024u + 36u;
    if (type == kRetainedImageTypeV12) return 48u + 16u * 44u + 36u + 24u;
    if (type == kRetainedPoseTypeV12) return 16u * 1024u;
    return 0u;
}

inline constexpr std::string_view kRetainedSpatialType = "retained_spatial_post_v1";
inline constexpr std::uint32_t kMaxRetainedSpatialBytes = 393408u;
inline constexpr std::uint32_t kRetainedSpatialSlot = 9u;
inline constexpr std::string_view kRetainedShellRecipeType = "retained_subdivided_shell_v1";
inline constexpr std::string_view kRetainedDotsRecipeType = "retained_ordered_dots_v1";
inline constexpr bool IsRetainedShellImageType(std::string_view type) noexcept {
    return type==kRetainedShellRecipeType || type==kRetainedDotsRecipeType;
}
inline constexpr std::string_view kRetainedPrototypeRecipeType = "retained_prototype_v1";
inline constexpr std::uint32_t kRetainedPrototypeRecipeSlot = 15u;

inline constexpr bool IsRetainedInitFamily(std::string_view family) noexcept {
    return family == kRetainedInit || family == kRetainedInitV2 || family == kRetainedInitV3 || family == kRetainedInitV4 || family == kRetainedInitV5 || family == kRetainedInitV6 || family == kRetainedInitV7 || family == kRetainedInitV8 || family == kRetainedInitV9 || family == kRetainedInitV10 || family == kRetainedInitV12;
}

inline constexpr bool IsRetainedSurfaceFamily(std::string_view family) noexcept {
    return family == kRetainedSurface || family == kRetainedSurfaceV2 || family == kRetainedSurfaceV3 || family == kRetainedSurfaceV4 || family == kRetainedSurfaceV5 || family == kRetainedSurfaceV6 || family == kRetainedSurfaceV7 || family == kRetainedSurfaceV8 || family == kRetainedSurfaceV9 || family == kRetainedSurfaceV10 || family == kRetainedSurfaceV12;
}

inline constexpr bool IsRetainedOutputFamily(std::string_view family) noexcept {
    return family == kRetainedOutput || family == kRetainedOutputV2 || family == kRetainedOutputV3 || family == kRetainedOutputV4 || family == kRetainedOutputV5 || family == kRetainedOutputV6 || family == kRetainedOutputV7 || family == kRetainedOutputV8 || family == kRetainedOutputV9 || family == kRetainedOutputV10 || family == kRetainedOutputV12;
}

inline constexpr bool IsRetainedFamily(std::string_view family) noexcept {
    return IsRetainedInitFamily(family) || IsRetainedSurfaceFamily(family) || IsRetainedOutputFamily(family);
}

inline constexpr bool IsRetainedDrawsType(std::string_view type) noexcept {
    return type == kRetainedDrawsType || type == kRetainedDrawsTypeV2 || type == kRetainedDrawsTypeV3 || type == kRetainedDrawsTypeV4 || type == kRetainedDrawsTypeV5 || type == kRetainedDrawsTypeV6 || type == kRetainedDrawsTypeV7 || type == kRetainedDrawsTypeV8 || type == kRetainedDrawsTypeV9 || type == kRetainedDrawsTypeV10 || type == kRetainedDrawsTypeV11 || type == kRetainedDrawsTypeV12;
}

inline constexpr std::array<std::string_view, 7u> kRetainedInitGraphics = {
    "init.set_render_targets", "init.set_viewport_scissor", "init.set_indexed_mesh",
    "init.set_graphics_root_signature", "init.set_graphics_descriptor_table",
    "init.set_graphics_pipeline", "init.execute_indirect",
};

inline constexpr bool IsRetainedInitGraphics(std::string_view opcode) noexcept {
    for (const auto allowed : kRetainedInitGraphics) if (opcode == allowed) return true;
    return false;
}

inline constexpr std::uint32_t kMaxRetainedDraws = 80u;
inline constexpr std::uint32_t kMaxRetainedDrawBytes = 16u + 128u * kMaxRetainedDraws;
inline constexpr std::uint32_t kMaxRetainedDrawBytesV4 = 64u + 128u * kMaxRetainedDraws;
inline constexpr std::uint32_t kMaxRetainedDrawBytesV7 = 128u + 128u * kMaxRetainedDraws;
inline constexpr std::uint32_t kMaxRetainedDrawBytesV8 = 12864u;

enum class RetainedState : std::uint32_t {
    Opaque = 0x100u,
    Cutout = 0x101u,
    Darken = 0x102u,
    Shadow = 0x103u,
    Ambient = 0x104u,
    Light = 0x105u,
    Postlight = 0x106u,
    SampledMultiply2 = 0x107u,
    Additive = 0x108u,
    BaseBackV8 = 0x180u,
    LightBackV8 = 0x181u,
    PostBackV8 = 0x182u,
    ShadowBackV8 = 0x183u,
    BaseFrontV8 = 0x184u,
    PostFrontV8 = 0x185u,
    AddBackV12 = 0x186u,
    SpecularBackV12 = 0x187u,
};

inline constexpr bool ValidRetainedState(std::uint32_t state) noexcept {
    return state >= static_cast<std::uint32_t>(RetainedState::Opaque) &&
           state <= static_cast<std::uint32_t>(RetainedState::Postlight);
}

inline constexpr bool ValidRetainedStateForFamily(std::uint32_t state, std::string_view family) noexcept {
    if (family == kRetainedSurfaceV12)
        return state >= static_cast<std::uint32_t>(RetainedState::BaseBackV8) &&
               state <= static_cast<std::uint32_t>(RetainedState::SpecularBackV12);
    if (family == kRetainedSurfaceV8 || family == kRetainedSurfaceV9 || family == kRetainedSurfaceV10)
        return state >= static_cast<std::uint32_t>(RetainedState::BaseBackV8) &&
               state <= static_cast<std::uint32_t>(RetainedState::PostFrontV8);
    return ValidRetainedState(state) || (family == kRetainedSurfaceV4 &&
        state == static_cast<std::uint32_t>(RetainedState::SampledMultiply2)) ||
        (family == kRetainedSurfaceV7 && state == static_cast<std::uint32_t>(RetainedState::Additive));
}


struct ResourceDescriptor {
    std::uint32_t resource_id = 0;
    std::string name;
    std::string kind;
    std::string format;
    std::string usage;
    std::string pass_family;
    std::uint32_t binding_slot = 0;
    std::uint32_t binding_space = 0;
    std::uint32_t width = 0;
    std::uint32_t height = 0;
    std::uint32_t depth = 0;
    std::uint32_t array_size = 1;
    std::uint32_t mip_levels = 1;
    std::uint64_t size_bytes = 0;
    std::uint32_t flags = 0;
};

inline bool IsRetainedRawFrameBank(const ResourceDescriptor& r) noexcept {
    return r.pass_family == kRetainedInitV12 && r.kind == "buffer" && r.usage == "uav_srv" &&
        ((r.binding_slot == 21u && r.name == "attributes") ||
         (r.binding_slot == 22u && r.name == "poses"));
}

inline std::string_view RetainedV12PayloadType(const ResourceDescriptor& r) noexcept {
    if (r.pass_family != kRetainedInitV12 || r.kind != "buffer" || r.usage != "srv" ||
        r.format != "DXGI_FORMAT_R32_UINT" || r.flags || r.binding_space || r.width || r.height ||
        r.depth || r.array_size != 1u || r.mip_levels != 1u || !r.size_bytes || r.size_bytes % 4u) return {};
    if (r.binding_slot == 14u && r.name == "procedural_geometry_recipe" &&
        r.size_bytes <= RetainedV12PayloadLimit(kRetainedProceduralTypeV12)) return kRetainedProceduralTypeV12;
    if (r.binding_slot == 23u && r.name == "procedural_geometry_tables" &&
        r.size_bytes <= kMaxRetainedProceduralTableBytesV12) return kRetainedProceduralTablesTypeV12;
    if (r.binding_slot == 15u && r.name == "subdivided_shell_recipe") {
        for (const auto bytes : {10848u, 40832u, 138784u}) {
            if (r.size_bytes == bytes) return kRetainedShellRecipeType;
            if (r.size_bytes == bytes + 36u) return kRetainedOutwardTypeV12;
        }
    }
    if (r.binding_slot == 18u && r.name == "ordered_dots_recipe" && r.size_bytes == 64u) return kRetainedDotsRecipeType;
    if (r.binding_slot == 18u && r.name == "retained_image_recipe" &&
        r.size_bytes <= RetainedV12PayloadLimit(kRetainedImageTypeV12)) return kRetainedImageTypeV12;
    if (r.binding_slot == 20u && r.name == "frame_pose_recipe" &&
        r.size_bytes <= RetainedV12PayloadLimit(kRetainedPoseTypeV12)) return kRetainedPoseTypeV12;
    return {};
}

// Used after package validation to select the raw geometry recipe SRV.
inline bool IsRetainedGeometryRecipeResource(const ResourceDescriptor& r) noexcept {
    return (r.pass_family == kRetainedInitV2 || r.pass_family == kRetainedInitV4 || r.pass_family == kRetainedInitV6 || r.pass_family == kRetainedInitV7 || r.pass_family == kRetainedInitV8 || r.pass_family == kRetainedInitV9 || r.pass_family == kRetainedInitV10) &&
        r.binding_slot == kRetainedGeometryRecipeSlot &&
        r.name == "geometry_recipe" && r.kind == "buffer" && r.usage == "srv" &&
        r.format == "DXGI_FORMAT_R32_UINT" && !r.binding_space && !r.flags &&
        !r.width && !r.height && !r.depth && r.array_size == 1u && r.mip_levels == 1u &&
        r.size_bytes >= 136u && r.size_bytes <= kMaxBlobBytes && r.size_bytes % 4u == 0u;
}

// RSH1/RDI1 use typed uint SRVs. They must not acquire the raw RGR1 view.
inline std::string_view RetainedShellImagePayloadType(const ResourceDescriptor& r) noexcept {
    if (r.pass_family!=kRetainedInitV10 || r.kind!="buffer" || r.usage!="srv" ||
        r.format!="DXGI_FORMAT_R32_UINT" || r.binding_space || r.flags || r.width || r.height || r.depth ||
        r.array_size!=1u || r.mip_levels!=1u) return {};
    if (r.binding_slot==15u && r.name=="subdivided_shell_recipe" &&
        (r.size_bytes==10848u || r.size_bytes==40832u || r.size_bytes==138784u)) return kRetainedShellRecipeType;
    if (r.binding_slot==18u && r.name=="ordered_dots_recipe" && r.size_bytes==64u) return kRetainedDotsRecipeType;
    return {};
}

inline bool IsRetainedSpatialResource(const ResourceDescriptor& r) noexcept {
    return (r.pass_family == kRetainedInitV10 || r.pass_family == kRetainedInitV12) && r.binding_slot == kRetainedSpatialSlot &&
        r.name == "retained_spatial_post" && r.kind == "buffer" && r.usage == "srv" &&
        r.format == "DXGI_FORMAT_R32_UINT" && !r.binding_space && !r.flags &&
        !r.width && !r.height && !r.depth && r.array_size == 1u && r.mip_levels == 1u &&
        r.size_bytes >= 80u && r.size_bytes <= kMaxRetainedSpatialBytes && r.size_bytes % 16u == 0u;
}

// RDL7 prototypes are immutable raw SRVs; only a closed owner admits them.
inline bool IsRetainedPrototypeRecipeResource(const ResourceDescriptor& r) noexcept {
    return r.pass_family == kRetainedInitV7 && r.binding_slot == kRetainedPrototypeRecipeSlot &&
        r.name == "retained_prototype" && r.kind == "buffer" && r.usage == "srv" &&
        r.format == "DXGI_FORMAT_R32_UINT" && !r.binding_space && !r.flags &&
        !r.width && !r.height && !r.depth && r.array_size == 1u && r.mip_levels == 1u &&
        r.size_bytes >= 168u && r.size_bytes <= kMaxBlobBytes && r.size_bytes % 4u == 0u;
}

enum class OperandType : std::uint8_t {
    U32 = 1,
    U64 = 2,
    I64 = 3,
    Bool = 4,
    String = 5,
    F32 = 6,
    ResourceRef = 7,
    ShaderRef = 8,
    RootSignatureRef = 9,
};

std::string_view ToString(OperandType type) noexcept;
std::optional<OperandType> ParseOperandType(std::string_view text) noexcept;

struct InstructionOperand {
    OperandType type = OperandType::U32;
    std::uint32_t u32 = 0;
    std::uint64_t u64 = 0;
    std::int64_t i64 = 0;
    bool boolean = false;
    double f32 = 0.0;
    std::string string_value;
};

struct Instruction {
    std::string opcode;
    std::vector<InstructionOperand> operands;
};

struct ParameterRecord {
    std::uint32_t parameter_id = 0;
    std::string name;
    std::string type;
    std::string phase;
    std::uint32_t component_count = 0;
    std::vector<std::uint8_t> value;
    std::uint64_t timeline_start_frame = 0;
    std::uint64_t timeline_end_frame = 0;
    std::uint32_t timeline_step = 0;
    std::string timeline_interpolation = "none";
};

struct RootBinding {
    std::string name;
    std::string usage;
    std::uint32_t slot = 0;
    std::uint32_t space = 0;
    std::uint32_t root_parameter = 0;
};

struct RootSignatureRecord {
    std::uint32_t root_signature_id = 0;
    std::string family;
    std::string convention;
    std::uint32_t dword_cost = 0;
    std::vector<std::uint8_t> blob;
    std::vector<RootBinding> bindings;
};

struct ShaderRecord {
    std::uint32_t shader_id = 0;
    std::string entry_point;
    std::string target;
    std::vector<std::uint8_t> blob;
    std::uint32_t root_signature_id = 0;
    std::string family;
    std::uint32_t thread_group_x = 64;
    std::uint32_t thread_group_y = 1;
    std::uint32_t thread_group_z = 1;
    std::uint32_t flags = 0;
};

// The size-specialized release omits NW-09 stateful model storage. Diagnostic
// frozen fixtures explicitly force the full model so every translation unit on
// that fixture boundary uses the same Package ABI as the full decoder.
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION || NW09_FORCE_STATEFUL_PACKAGE_MODEL
inline constexpr std::string_view kSampledSceneHistoryType = "nw.feedback.scene_image.v1";

struct HistoryRecord {
    std::uint32_t state_id = 0;
    std::string node_id;
    std::string operator_id;
    std::string state_type;
    std::string initial_value;
    std::string reset_policy;
    std::uint32_t step_rate_hz = 120u;
    std::string state_layout_hash;
    std::uint32_t values_per_element = 0;
    std::uint64_t element_count = 0;
    std::uint32_t current_resource_id = 0;
    std::uint32_t previous_resource_id = 0;
    std::uint32_t frames_in_flight = 2u;
    // Exact packed little-endian float32 initial state.  The declared
    // values_per_element/element_count layout and the state resource byte
    // size both equal initial_state.size().
    std::vector<std::uint8_t> initial_state;
    std::uint32_t flags = 0;
};

struct ReleaseCheckpointRecord {
    std::uint32_t checkpoint_id = 0;
    std::string label;
    std::uint64_t tick = 0;
    std::uint64_t simulation_tick = 0;
    std::string semantic_digest;
    std::string state_layout_hash;
    std::string capability_profile_id;
    std::string capability_requirements_digest;
    std::uint32_t state_count = 0;
    std::uint32_t flags = 0;
    std::vector<std::uint8_t> payload;
};
#endif

struct Package {
    CapabilityRecord capability;
    std::vector<ResourceDescriptor> resources;
    std::vector<Instruction> initialization;
    std::vector<Instruction> frame;
    std::vector<ParameterRecord> parameters;
    std::vector<ShaderRecord> shaders;
    std::vector<RootSignatureRecord> root_signatures;
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION || NW09_FORCE_STATEFUL_PACKAGE_MODEL
    std::vector<HistoryRecord> history;
    std::vector<ReleaseCheckpointRecord> release_checkpoints;
#endif
    std::optional<std::vector<std::uint8_t>> dev_metadata;
#if NW_PACKAGE_AUDIO
    std::optional<std::vector<std::uint8_t>> audio_song;
#endif
    std::uint32_t flags = 1u;
};

inline constexpr std::string_view kRasterPartsType = "raster_parts_v2";
inline constexpr std::string_view kRasterGroupedPartsType = "raster_parts_v3";
inline constexpr std::string_view kRasterCagePartsType = "raster_parts_v4";
inline constexpr std::string_view kRasterGeneratedPartsType = "raster_parts_v5";
inline constexpr std::string_view kRasterSourcePartsType = "raster_parts_v6";
inline constexpr std::string_view kRasterSourceSurface = "graphics.nw06.raster_surface.v4";
inline constexpr std::string_view kRasterHierarchyPartsType = "raster_parts_v7";
inline constexpr std::string_view kRasterSkinPartsType = "raster_parts_v8";
inline constexpr std::string_view kRasterSkinRecipeType = "raster_skin_v1";
inline constexpr std::string_view kRasterSkinIndicesType = "raster_skin_indices_v1";
inline constexpr std::string_view kRasterSkinFamily = "compute.nw06.raster_skin";
inline constexpr std::string_view kRasterHierarchySurface = "graphics.nw06.raster_surface.v5";
inline constexpr std::string_view kRasterCageVerticesType = "raster_cage_vertices_v1";
inline constexpr std::string_view kRasterCageIndicesType = "raster_cage_indices_v1";
constexpr bool IsRasterCagePayload(std::string_view type) noexcept {
    return type == kRasterCageVerticesType || type == kRasterCageIndicesType;
}
constexpr bool IsRasterHierarchyPartsType(std::string_view type) noexcept {
    return type == kRasterHierarchyPartsType || type == kRasterSkinPartsType;
}
constexpr bool IsRasterSkinPayload(std::string_view type) noexcept {
    return type == kRasterSkinRecipeType || type == kRasterSkinIndicesType;
}
constexpr bool IsRasterPartsType(std::string_view type) noexcept {
    return type == kRasterPartsType || type == kRasterGroupedPartsType || type == kRasterCagePartsType ||
           type == kRasterGeneratedPartsType || type == kRasterSourcePartsType || IsRasterHierarchyPartsType(type);
}
inline constexpr std::string_view kRasterSubdivisionStencilType = "raster_subdivision_stencils_v1";
inline constexpr std::uint32_t kMaxRasterSubdivisionStencilBytes = 376u * 1024u + 44u;
inline constexpr std::string_view kRasterMeshTopologyType = "raster_mesh_topology_v1";
inline constexpr std::string_view kRasterMeshTopologyName = "mesh_topology";
inline constexpr std::uint32_t kMaxRasterMeshTopologyBytes = 108u * 4096u + 12u + 24u;
constexpr bool IsRasterInitializationType(std::string_view type) noexcept {
    return IsRasterPartsType(type) || IsRasterCagePayload(type) || IsRasterSkinPayload(type) ||
        type == kRasterSubdivisionStencilType ||
        type == kRasterMeshTopologyType;
}
inline bool IsRasterMeshTopologyResource(const ResourceDescriptor& r) noexcept {
    return r.name == kRasterMeshTopologyName && r.pass_family == "compute.nw06.raster_init" &&
        r.usage == "srv" && r.kind == "buffer" && r.format == "DXGI_FORMAT_R32_UINT" &&
        !r.binding_slot && !r.binding_space && !r.width && !r.height && !r.depth && !r.flags &&
        r.array_size == 1u && r.mip_levels == 1u && r.size_bytes > 65536u + 24u &&
        r.size_bytes <= kMaxRasterMeshTopologyBytes && !(r.size_bytes % 4u);
}
inline bool IsRasterSubdivisionStencilResource(const ResourceDescriptor& r) noexcept {
    return r.name == "subdivision_stencils3" && r.pass_family == "compute.nw06.raster_init" &&
        r.usage == "srv" && r.kind == "buffer" && r.format == "DXGI_FORMAT_R32_UINT" &&
        !r.binding_slot && !r.binding_space && !r.width && !r.height && !r.depth && !r.flags &&
        r.array_size == 1u && r.mip_levels == 1u && r.size_bytes > 44u &&
        r.size_bytes <= kMaxRasterSubdivisionStencilBytes && !(r.size_bytes % 4u);
}
inline std::string_view RasterCagePayloadType(const ResourceDescriptor& r) noexcept {
    if (r.pass_family != "compute.nw06.raster_init" || r.usage != "srv") return {};
    if (r.binding_slot == 29u && r.name == "cage_vertices") return kRasterCageVerticesType;
    if (r.binding_slot == 30u && r.name == "cage_indices") return kRasterCageIndicesType;
    return {};
}

inline std::string_view RasterSkinPayloadType(const ResourceDescriptor& r) noexcept {
    if (r.pass_family != "compute.nw06.raster_init" || r.usage != "srv") return {};
    if (r.binding_slot == 25u && r.name == "skin_recipe") return kRasterSkinRecipeType;
    if (r.binding_slot == 26u && r.name == "skin_indices") return kRasterSkinIndicesType;
    return {};
}

struct RasterDrawArguments {
    std::uint32_t vertex_shader, argument_resource, vertex_resource, index_resource;
};

// Draw binding projection of immutable part tables. Callers must already
// have validated the package or authenticated its generated embedded bytes.
std::optional<std::vector<RasterDrawArguments>> RasterArgumentBindings(const Package& package);
struct RetainedDrawBinding {
    std::uint32_t phase, shader, arguments, vertex, index, root, color, depth;
};

// Draw binding projection from a validated package or its authenticated frozen copy.
std::optional<std::vector<RetainedDrawBinding>> ReadRetainedDrawBindings(const Package& package);

// Encoding validates the model first.  On failure no package bytes are
// returned and diagnostics describe every detected defect.
std::vector<std::uint8_t> EncodePackage(const Package& package,
                                        std::vector<Diagnostic>& diagnostics);

// Bounded decode.  Checks the magic/version/header sizes, section count,
// directory ranges/overlaps/checked arithmetic, every decoded record count and
// length against fixed limits, resource dimensions, instruction operands and
// references, shader/root-signature payload structure, and the integrity
// checksum before accepting the package for GPU submission.
bool DecodePackage(const std::uint8_t* data, std::size_t size_bytes,
                   Package& package, std::vector<Diagnostic>& diagnostics,
                   bool allow_dev = false,
                   std::size_t max_total_bytes = kMaxPackageBytes,
                   std::size_t max_section_bytes = kMaxSupportedSectionBytes,
                   bool verify_integrity = true);

bool ValidatePackage(const Package& package,
                     std::vector<Diagnostic>& diagnostics,
                     bool allow_dev = false);

std::string InspectJson(const Package& package, bool valid,
                        const std::vector<Diagnostic>& diagnostics,
                        std::size_t package_size_bytes,
                        std::string_view checksum_hex,
                        const std::vector<std::string>& leakage =
                            std::vector<std::string>());

std::vector<std::string> CheckReleaseLeakage(
    const std::vector<std::uint8_t>& package_bytes);

// Structural DXIL checks used before packaging (same rules as package decode).
bool ValidateDxilPayload(const std::vector<std::uint8_t>& blob,
                         std::string& reason);

std::vector<std::uint8_t> MakeRootSignatureBlob(
    std::string_view family, const std::vector<RootBinding>& bindings,
    std::uint32_t flags = 0u);

std::string Sha256Hex(const std::uint8_t* data, std::size_t size);
std::string Sha256Hex(std::string_view text);
std::string Sha256Hex(const std::vector<std::uint8_t>& bytes);
std::string BytesToHex(const std::uint8_t* data, std::size_t size);

} // namespace nw::package
