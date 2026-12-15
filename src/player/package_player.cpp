#include "package_player.h"

#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
#include "../../tools/ci/pr_focused/theta_stagec/operand_binding.h"
#endif

#if defined(_WIN32) && defined(NW_ENABLE_DLSS) && NW_ENABLE_DLSS
#define NW_PLAYER_DLSS 1
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include "dlss_render.h"
#else
#define NW_PLAYER_DLSS 0
#endif
#include "diagnostics.h"
#include "package_loader.h"
#include "platform/win32_window.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iterator>
#include <limits>
#include <set>
#include <span>
#include <string>
#include <utility>
#include <vector>

#ifndef NW05_FROZEN_EMBEDDED_SPECIALIZATION
#define NW05_FROZEN_EMBEDDED_SPECIALIZATION 0
#endif
#ifndef NW05_COMPILE_WAVE_OPS_QUERY
#define NW05_COMPILE_WAVE_OPS_QUERY 1
#endif
#ifndef NW05_COMPILE_INT64_SHADER_OPS_QUERY
#define NW05_COMPILE_INT64_SHADER_OPS_QUERY 1
#endif
#ifndef NW05_COMPILE_FP16_SHADER_OPS_QUERY
#define NW05_COMPILE_FP16_SHADER_OPS_QUERY 1
#endif
#ifndef NW05_COMPILE_PROCEDURAL_TEXTURE_UPLOAD
#define NW05_COMPILE_PROCEDURAL_TEXTURE_UPLOAD 1
#endif
#ifndef NW05_COMPILE_PROCEDURAL_TEXTURE_R8
#define NW05_COMPILE_PROCEDURAL_TEXTURE_R8 1
#endif
#ifndef NW05_COMPILE_PROCEDURAL_TEXTURE_RGBA32F
#define NW05_COMPILE_PROCEDURAL_TEXTURE_RGBA32F 1
#endif
#ifndef NW06_COMPILE_GPU_INITIALIZATION
#define NW06_COMPILE_GPU_INITIALIZATION 1
#endif
#ifndef NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
#define NW06_COMPILE_INDEXED_INSTANCED_INDIRECT 1
#endif
#ifndef NW06_COMPILE_ANALYTIC_LIGHTING_TWIST
#define NW06_COMPILE_ANALYTIC_LIGHTING_TWIST 1
#endif
#ifndef NW06_COMPILE_ABSOLUTE_TICK_CAMERA
#define NW06_COMPILE_ABSOLUTE_TICK_CAMERA 1
#endif
#ifndef NW06_COMPILE_HALF_RESOLUTION_BLOOM
#define NW06_COMPILE_HALF_RESOLUTION_BLOOM 1
#endif
#ifndef NW06_COMPILE_TONEMAP
#define NW06_COMPILE_TONEMAP 1
#endif

#if NW06_COMPILE_GPU_INITIALIZATION || \
    NW06_COMPILE_INDEXED_INSTANCED_INDIRECT || \
    NW06_COMPILE_ANALYTIC_LIGHTING_TWIST || \
    NW06_COMPILE_ABSOLUTE_TICK_CAMERA || \
    NW06_COMPILE_HALF_RESOLUTION_BLOOM || NW06_COMPILE_TONEMAP
#define NW06_COMPILE_ANY_RUNTIME 1
#else
#define NW06_COMPILE_ANY_RUNTIME 0
#endif
#if NW06_COMPILE_GPU_INITIALIZATION
#define NW06_IF_GPU_INITIALIZATION(expr) (expr)
#else
#define NW06_IF_GPU_INITIALIZATION(expr) false
#endif
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
#define NW06_IF_RASTER(expr) (expr)
#else
#define NW06_IF_RASTER(expr) false
#endif
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT || \
    NW06_COMPILE_ANALYTIC_LIGHTING_TWIST || \
    NW06_COMPILE_ABSOLUTE_TICK_CAMERA || \
    NW06_COMPILE_HALF_RESOLUTION_BLOOM || NW06_COMPILE_TONEMAP
#define NW06_COMPILE_FRAME_PARAMETER_BINDINGS 1
#else
#define NW06_COMPILE_FRAME_PARAMETER_BINDINGS 0
#endif
#if NW06_COMPILE_ANY_RUNTIME
#define NW06_COMPILE_COMBINED_BINDINGS 1
#else
#define NW06_COMPILE_COMBINED_BINDINGS 0
#endif

#if (defined(NW_ENABLE_D3D12_VALIDATION) && NW_ENABLE_D3D12_VALIDATION) || \
    (defined(NW05_SPECIALIZED_VALIDATION) && NW05_SPECIALIZED_VALIDATION)
#define NW_PACKAGE_PLAYER_D3D12_VALIDATION 1
#else
#define NW_PACKAGE_PLAYER_D3D12_VALIDATION 0
#endif

#if defined(_WIN32)
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <d3d12.h>
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
#include "whole_film_dxr_native.h"
#endif
#include <dxgi1_6.h>
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
#include "gpu_stage_profile.h"
#endif
#if defined(NW13_INLINE_RAY)
#include "nw13/inline_ray.h"
#endif
#if defined(NW11_PRODUCTION_EXPERIMENT) && NW11_PRODUCTION_EXPERIMENT
#include "nw11_production_extension.h"
#endif
#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
#include <d3d12sdklayers.h>
#endif

namespace nw::shaders {
#include "display_fixture_dxil.h"
} // namespace nw::shaders
#endif

// NW-11 launches one player per process. Keep measurement state in this
// experiment builds only; ordinary player builds omit these counters.
#if defined(NW11_PRODUCTION_EXPERIMENT) && NW11_PRODUCTION_EXPERIMENT
namespace nw11 {
std::uint64_t peak_engine_committed_gpu_bytes = 0u;
std::uint64_t first_present_filetime = 0u;
}
#endif
namespace nw::player {
namespace {
#if defined(_WIN32) && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
std::string PipelineFailureDetails(HRESULT hr, ID3D12Device* device) {
    char report[80]{};
    std::snprintf(report, sizeof(report), "HRESULT=0x%08lX device_removed=0x%08lX",
                  static_cast<unsigned long>(hr),
                  static_cast<unsigned long>(device->GetDeviceRemovedReason()));
    return report;
}
#endif

constexpr std::uint32_t kMaxFramesInFlight = 3u;
#if defined(_WIN32)
constexpr DWORD kFenceTimeoutMs = 5000u;
constexpr std::uint32_t kMaxShaderVisibleDescriptorHeapSize = 1000000u;
constexpr std::uint32_t kMaxShaderVisibleSamplerHeapSize = 2048u;
constexpr std::uint32_t kD3d12MaxRootCost = 64u;
constexpr std::uint32_t kD3d12MaxTexture2dDimension = 16384u;
#endif

std::string JsonEscape(const std::string& value) {
    std::string escaped;
    escaped.reserve(value.size() + 8u);
    for (char ch : value) {
        switch (ch) {
            case '"': escaped += "\\\""; break;
            case '\\': escaped += "\\\\"; break;
            case '\n': escaped += "\\n"; break;
            case '\r': escaped += "\\r"; break;
            case '\t': escaped += "\\t"; break;
            default:
                if (static_cast<unsigned char>(ch) < 0x20u) {
                    char buffer[8]{};
                    std::snprintf(buffer, sizeof(buffer), "\\u%04x",
                                  static_cast<unsigned int>(
                                      static_cast<unsigned char>(ch)));
                    escaped += buffer;
                } else {
                    escaped += ch;
                }
                break;
        }
    }
    return escaped;
}

bool ResourceNeedsCbvSrvUavDescriptor(
    const package::Package& pkg,
    const package::ResourceDescriptor& resource) {
#if NW06_COMPILE_ANY_RUNTIME
    if (resource.usage == "srv" || resource.usage == "uav" ||
        resource.usage == "uav_srv" || resource.usage == "rtv_srv" || resource.usage == "dsv_srv") {
        return true;
    }
    if (resource.usage != "cbv") return false;
    const auto is_root_constant = [&resource](
                                      const package::Instruction& instruction) {
        return (instruction.opcode == "frame.set_root_constants" ||
                instruction.opcode == "frame.set_graphics_root_constants" ||
                instruction.opcode == "init.set_root_constants") &&
               instruction.operands.size() == 3u &&
               instruction.operands[1].type ==
                   package::OperandType::ResourceRef &&
               instruction.operands[1].u32 == resource.resource_id;
    };
    for (const auto& instruction : pkg.initialization) {
        if (is_root_constant(instruction)) return false;
    }
    for (const auto& instruction : pkg.frame) {
        if (is_root_constant(instruction)) return false;
    }
    return true;
#else
    if (resource.usage == "srv" || resource.usage == "uav") return true;
    if (resource.usage != "cbv") return false;
    for (const auto& instruction : pkg.frame) {
        if (instruction.opcode == "frame.set_root_constants" &&
            instruction.operands.size() == 3u &&
            instruction.operands[1].type == package::OperandType::ResourceRef &&
            instruction.operands[1].u32 == resource.resource_id) {
            return false;
        }
    }
    return true;
#endif
}

struct PresentSourceGeometry {
    std::uint32_t width = 0u;
    std::uint32_t height = 0u;
    bool explicit_geometry = false;
};

// Resolve the presentation geometry exactly once for every frame-plan
// variant.  The package carries explicit initialization-phase dimensions in
// `nw05.present.width` / `nw05.present.height`; those names are shared with
// the NW-05 exporter.  Pixel-count inference remains a compatibility fallback
// for older packages, but it cannot recover the orientation of a rectangular
// output (256x144 and 144x256 have the same pixel count) and it reports square
// geometry for any rectangle whose area is a perfect square.
PresentSourceGeometry SelectPresentSourceGeometry(
    const package::Package& pkg, std::uint64_t pixel_count) {
    std::uint32_t explicit_width = 0u;
    std::uint32_t explicit_height = 0u;
    for (const auto& parameter : pkg.parameters) {
        if (parameter.value.size() < 4u) continue;
        std::uint32_t value = 0u;
        std::memcpy(&value, parameter.value.data(), sizeof(value));
        if (parameter.name == "nw05.present.width") {
            explicit_width = value;
        } else if (parameter.name == "nw05.present.height") {
            explicit_height = value;
        }
    }
    PresentSourceGeometry geometry{};
    if (explicit_width != 0u && explicit_height != 0u &&
        static_cast<std::uint64_t>(explicit_width) * explicit_height <=
            pixel_count) {
        geometry.width = explicit_width;
        geometry.height = explicit_height;
        geometry.explicit_geometry = true;
        return geometry;
    }
    const std::uint32_t side = static_cast<std::uint32_t>(
        std::sqrt(static_cast<double>(pixel_count)));
    if (static_cast<std::uint64_t>(side) * side == pixel_count) {
        geometry.width = side;
        geometry.height = side;
    } else {
        geometry.width = static_cast<std::uint32_t>(pixel_count);
        geometry.height = 1u;
    }
    return geometry;
}

constexpr std::uint64_t kFrameUploadAlignment = 64u * 1024u;
std::uint64_t RoundUp(std::uint64_t value, std::uint64_t alignment) {
    if (alignment == 0u) return value;
    const std::uint64_t remainder = value % alignment;
    return remainder == 0u ? value : value + (alignment - remainder);
}

std::uint32_t BytesPerElement(const std::string& format) {
    if (format == "DXGI_FORMAT_R8G8B8A8_UNORM") return 4u;
    if (format == "DXGI_FORMAT_R32G32B32A32_FLOAT") return 16u;
    if (format == "DXGI_FORMAT_R32_UINT") return 4u;
    if (format == "DXGI_FORMAT_D32_FLOAT") return 4u;
    return 0u;
}

std::uint64_t InitialUploadBytes(
    const package::ResourceDescriptor& resource) {
    if (resource.kind != "texture2d") return resource.size_bytes;
    const std::uint32_t bytes_per_element = BytesPerElement(resource.format);
    if (bytes_per_element == 0u || resource.width == 0u ||
        resource.height == 0u) {
        return 0u;
    }
    const std::uint64_t row_bytes =
        static_cast<std::uint64_t>(resource.width) * bytes_per_element;
    constexpr std::uint64_t pitch_alignment = 256u;
#if defined(_WIN32)
    static_assert(pitch_alignment == D3D12_TEXTURE_DATA_PITCH_ALIGNMENT);
#endif
    const std::uint64_t row_pitch = RoundUp(row_bytes, pitch_alignment);
    if (row_pitch >
        std::numeric_limits<std::uint64_t>::max() / resource.height) {
        return 0u;
    }
    return row_pitch * resource.height;
}

#if defined(_WIN32) && NW05_COMPILE_PROCEDURAL_TEXTURE_UPLOAD
bool TextureSeedForResource(const package::Package& pkg,
                            std::uint32_t resource_id,
                            std::uint32_t* seed) {
    if (seed == nullptr) return false;
    const std::string name =
        "nw05.texture_seed." + std::to_string(resource_id);
    for (const auto& parameter : pkg.parameters) {
        if (parameter.name != name) continue;
        if (parameter.type != "uint" || parameter.component_count != 1u ||
            parameter.value.size() != sizeof(std::uint32_t)) {
            return false;
        }
        std::memcpy(seed, parameter.value.data(), sizeof(*seed));
        return true;
    }
    return false;
}
#endif

[[maybe_unused]] std::uint64_t MaximumInitialUploadBytes(const package::Package& pkg) {
    std::uint64_t maximum = 0u;
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    std::uint64_t maximum_history_state = 0u;
    for (const auto& history : pkg.history) {
        maximum_history_state =
            std::max<std::uint64_t>(maximum_history_state,
                                    history.initial_state.size());
    }
    if (maximum_history_state != 0u) {
        const std::uint64_t stride =
            RoundUp(maximum_history_state, kFrameUploadAlignment);
        if (stride <=
            std::numeric_limits<std::uint64_t>::max() /
                std::max<std::size_t>(1u, pkg.history.size())) {
            maximum = std::max(
                maximum,
                stride * static_cast<std::uint64_t>(pkg.history.size()));
        }
    }
#endif
    for (const auto& instruction : pkg.initialization) {
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        if (instruction.opcode == "init.upload_history_state" &&
            instruction.operands.size() == 2u &&
            instruction.operands[1].type == package::OperandType::U32) {
            for (const auto& history : pkg.history) {
                if (history.state_id == instruction.operands[1].u32) {
                    maximum = std::max<std::uint64_t>(
                        maximum, history.initial_state.size());
                }
            }
        }
#endif
        if (instruction.opcode != "init.upload_resource" ||
            instruction.operands.empty() ||
            instruction.operands[0].type !=
                package::OperandType::ResourceRef) {
            continue;
        }
        for (const auto& resource : pkg.resources) {
            if (resource.resource_id == instruction.operands[0].u32) {
                maximum = std::max(maximum, InitialUploadBytes(resource));
            }
        }
    }
    return RoundUp(maximum, kFrameUploadAlignment);
}

std::size_t CountCbvSrvUavDescriptors(const package::Package& pkg) {
    std::size_t count = 0u;
    for (const auto& resource : pkg.resources) {
#if NW06_COMPILE_ANY_RUNTIME
        if (resource.usage == "uav_srv") {
            count += 2u;
        } else if (resource.usage == "rtv_srv" || resource.usage == "dsv_srv") {
            ++count;
        } else
#endif
        if (ResourceNeedsCbvSrvUavDescriptor(pkg, resource)) {
            ++count;
        }
    }
    return count;
}

std::size_t CountSamplerDescriptors(const package::Package& pkg) {
    std::size_t count = 0u;
    for (const auto& resource : pkg.resources) {
        if (resource.usage == "sampler") {
            ++count;
        }
    }
    return count;
}

const package::ResourceDescriptor* FindPackageResource(
    const package::Package& pkg, std::uint32_t resource_id) noexcept {
    for (const auto& resource : pkg.resources) {
        if (resource.resource_id == resource_id) return &resource;
    }
    return nullptr;
}

#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
// Platform-neutral validation of the stable `frame.barrier` state codes.  The
// numeric convention is shared with the NW-03 instruction contract; unknown
// codes are rejected instead of silently degenerating to COMMON.
bool IsKnownBarrierStateCode(std::uint32_t code) noexcept {
#if NW06_COMPILE_ANY_RUNTIME
    return code <= 14u;
#else
    return code <= 12u;
#endif
}

bool BarrierStateCodeCompatibleWithUsage(std::uint32_t code,
                                         const std::string& usage,
                                         std::string* reason) {
    const auto incompatible = [reason](const char* detail) {
        if (reason != nullptr) *reason = detail;
        return false;
    };
    if (usage == "readback") {
        return code == 9u
                   ? true
                   : incompatible(
                         "readback-heap resources may only remain COPY_DEST");
    }
    if (code == 11u) {
        return incompatible(
            "PRESENT is reserved for swap-chain back buffers, not package "
            "resources");
    }
    if (code == 4u && usage != "uav"
#if NW06_COMPILE_ANY_RUNTIME
        && usage != "uav_srv"
#endif
    ) {
        return incompatible(
            "UNORDERED_ACCESS requires a UAV-capable package resource");
    }
    if (code == 3u && usage != "rtv"
#if NW06_COMPILE_ANY_RUNTIME
        && usage != "rtv_srv"
#endif
    ) {
        return incompatible(
            "RENDER_TARGET requires an RTV-capable package resource");
    }
    if ((code == 5u || code == 6u) && usage != "dsv" && usage != "dsv_srv") {
        return incompatible(
            "DEPTH_WRITE/DEPTH_READ require a DSV-capable package resource");
    }
    return true;
}
#endif  // !NW05_FROZEN_EMBEDDED_SPECIALIZATION

#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
bool UsesSampledSceneHistory(const package::Package& pkg) noexcept {
    return pkg.history.size() == 1u &&
           pkg.history.front().state_type == package::kSampledSceneHistoryType;
}

std::uint64_t SceneHistoryRenderTick(const package::Package& pkg, std::uint64_t tick) noexcept {
    std::uint32_t limit = 0u;
    for (const auto& parameter : pkg.parameters) {
        if (parameter.name == "nw13.film.duration_ticks" && parameter.type == "uint" &&
            parameter.value.size() == sizeof(limit)) {
            std::memcpy(&limit, parameter.value.data(), sizeof(limit));
            break;
        }
    }
    return (std::min)(tick, static_cast<std::uint64_t>(limit));
}

std::uint64_t SceneHistoryTargetStep(const package::Package& pkg, std::uint64_t tick) noexcept {
    return SceneHistoryRenderTick(pkg, tick) / package::kTimelineTicksPerSimulationTick;
}

// The validated sampled schedule writes the raw current sample to its
// producer after copying the predecessor. Both are persistent History
// resources. Never cache a transient/aliased or unprepared legacy sample.
bool CanReuseSampledHistory(const package::Package& pkg, const ResourcePlan& plan) {
    if (!UsesSampledSceneHistory(pkg) ||
        std::none_of(pkg.resources.begin(), pkg.resources.end(),
            [](const auto& r) { return r.name == "film_prepared"; }))
        return false;
    const auto& history = pkg.history.front();
    for (const auto id : {history.current_resource_id, history.previous_resource_id}) {
        const auto* placement = plan.Find(id);
        if (!placement || placement->aliased ||
            std::count_if(plan.placements.begin(), plan.placements.end(),
                [id](const auto& p) { return p.descriptor.resource_id == id; }) != 1 ||
            std::any_of(plan.alias_barriers.begin(), plan.alias_barriers.end(),
                [id](const auto& b) { return b.resource_id == id || b.before_resource_id == id; }))
            return false;
    }
    return true;
}
#endif

bool TryParameterTickLayout(const package::ParameterRecord& parameter,
                            std::uint8_t* tick_kind,
                            std::uint32_t* parameter_bytes) {
    if (tick_kind == nullptr || parameter_bytes == nullptr) return false;
    std::uint32_t components = 0u;
    if (parameter.type == "float") {
        *tick_kind = 0u;
        components = 1u;
    } else if (parameter.type == "float2") {
        *tick_kind = 0u;
        components = 2u;
    } else if (parameter.type == "float3") {
        *tick_kind = 0u;
        components = 3u;
    } else if (parameter.type == "float4") {
        *tick_kind = 0u;
        components = 4u;
    } else if (parameter.type == "uint") {
        *tick_kind = 1u;
        components = 1u;
    } else if (parameter.type == "int") {
        *tick_kind = 2u;
        components = 1u;
    } else {
        return false;
    }
    *parameter_bytes = components * 4u;
    // The canonical parameter value must match the declared type exactly; a
    // truncated or over-wide value would make a tick update silently partial.
    if (parameter.component_count != components ||
        parameter.value.size() != *parameter_bytes) {
        return false;
    }
    return true;
}

void WriteTimelineTick(std::uint32_t* words,
                       std::uint32_t byte_offset,
                       std::uint32_t parameter_bytes,
                       std::uint8_t tick_kind,
                       std::uint64_t tick) {
    auto* destination =
        reinterpret_cast<std::uint8_t*>(words) + byte_offset;
    if (parameter_bytes == 0u || parameter_bytes % 4u != 0u) return;
    const std::uint32_t component_count = parameter_bytes / 4u;
    for (std::uint32_t component = 0u; component < component_count;
         ++component) {
        std::uint8_t* component_destination =
            destination + static_cast<std::size_t>(component) * 4u;
        if (tick_kind == 0u) {
            const float value = static_cast<float>(tick);
            std::memcpy(component_destination, &value, sizeof(value));
        } else if (tick_kind == 1u) {
            const std::uint32_t value = static_cast<std::uint32_t>(
                (std::min)(tick, static_cast<std::uint64_t>(UINT32_MAX)));
            std::memcpy(component_destination, &value, sizeof(value));
        } else if (tick_kind == 2u) {
            const std::int32_t value = static_cast<std::int32_t>(tick);
            std::memcpy(component_destination, &value, sizeof(value));
        }
    }
}

#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
// Read one serialized D3D12 root parameter out of an RTS0 payload.  The
// package planner needs the *actual* root-constant width of the referenced
// parameter instead of accepting the package-wide 16-DWORD ceiling.
bool ReadRootSignatureParameterType(
    const package::RootSignatureRecord& record,
    std::uint32_t root_parameter,
    std::uint32_t* parameter_type,
    std::uint32_t* constant_dwords) {
    if (parameter_type == nullptr || constant_dwords == nullptr) return false;
    *parameter_type = 0xFFFFFFFFu;
    *constant_dwords = 0u;
    const std::vector<std::uint8_t>& blob = record.blob;
    if (blob.size() < 44u || std::memcmp(blob.data(), "DXBC", 4u) != 0) {
        return false;
    }
    std::uint16_t major = 0u;
    std::uint16_t minor = 0u;
    std::uint32_t total_size = 0u;
    std::uint32_t chunk_count = 0u;
    std::memcpy(&major, blob.data() + 20u, sizeof(major));
    std::memcpy(&minor, blob.data() + 22u, sizeof(minor));
    std::memcpy(&total_size, blob.data() + 24u, sizeof(total_size));
    std::memcpy(&chunk_count, blob.data() + 28u, sizeof(chunk_count));
    if (major != 1u || minor != 0u || total_size != blob.size() ||
        chunk_count == 0u || chunk_count > 64u ||
        32u + chunk_count * 4u > blob.size()) {
        return false;
    }
    for (std::uint32_t index = 0u; index < chunk_count; ++index) {
        std::uint32_t chunk_offset = 0u;
        std::memcpy(&chunk_offset, blob.data() + 32u + index * 4u,
                    sizeof(chunk_offset));
        if (chunk_offset > blob.size() || blob.size() - chunk_offset < 8u) {
            return false;
        }
        std::uint32_t chunk_size = 0u;
        std::memcpy(&chunk_size, blob.data() + chunk_offset + 4u,
                    sizeof(chunk_size));
        if (chunk_size > blob.size() - chunk_offset - 8u) return false;
        if (std::memcmp(blob.data() + chunk_offset, "RTS0", 4u) != 0) {
            continue;
        }
        const std::uint8_t* payload = blob.data() + chunk_offset + 8u;
        const std::size_t payload_size = chunk_size;
        if (payload_size < 24u) return false;
        std::uint32_t version = 0u;
        std::uint32_t parameter_count = 0u;
        std::uint32_t parameter_offset = 0u;
        std::uint32_t static_sampler_count = 0u;
        std::uint32_t flags = 0u;
        std::memcpy(&version, payload, sizeof(version));
        std::memcpy(&parameter_count, payload + 4u, sizeof(parameter_count));
        std::memcpy(&parameter_offset, payload + 8u,
                    sizeof(parameter_offset));
        std::memcpy(&static_sampler_count, payload + 12u,
                    sizeof(static_sampler_count));
        std::memcpy(&flags, payload + 20u, sizeof(flags));
        if ((version != 1u && version != 2u) ||
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            (flags & ~1u) != 0u ||
#else
            flags != 0u ||
#endif
            static_sampler_count != 0u ||
            root_parameter >= parameter_count) {
            return false;
        }
        const std::uint64_t row_offset =
            static_cast<std::uint64_t>(parameter_offset) +
            static_cast<std::uint64_t>(root_parameter) * 12u;
        if (row_offset + 12u > payload_size) return false;
        std::uint32_t type = 0u;
        std::uint32_t data_offset = 0u;
        std::memcpy(&type, payload + row_offset, sizeof(type));
        std::memcpy(&data_offset, payload + row_offset + 8u,
                    sizeof(data_offset));
        *parameter_type = type;
        if (type == 1u) {
            if (static_cast<std::uint64_t>(data_offset) + 12u > payload_size) {
                return false;
            }
            std::uint32_t dwords = 0u;
            std::memcpy(&dwords, payload + data_offset + 8u, sizeof(dwords));
            *constant_dwords = dwords;
        }
        return true;
    }
    return false;
}
#endif  // !NW05_FROZEN_EMBEDDED_SPECIALIZATION

const package::RootSignatureRecord* FindRootSignatureRecord(
    const package::Package& pkg, std::uint32_t root_signature_id) noexcept {
    for (const auto& record : pkg.root_signatures) {
        if (record.root_signature_id == root_signature_id) return &record;
    }
    return nullptr;
}

const package::RootBinding* FindRootBinding(
    const package::RootSignatureRecord& record,
    std::uint32_t root_parameter) noexcept {
    for (const auto& binding : record.bindings) {
        if (binding.root_parameter == root_parameter) return &binding;
    }
    return nullptr;
}

#if NW_PACKAGE_AUDIO && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
struct CubePostWitnessCue {
    std::size_t index;
    std::uint32_t begin, end, tick, primary_instruction, primary_shader, last_dispatch;
};
constexpr CubePostWitnessCue kCubePostWitnessCues[]{
    {9u, 6'418'300u, 7'076'587u, 6'888'904u, 561u, 148u, 622u},
    {10u, 7'076'587u, 7'734'875u, 7'273'384u, 636u, 169u, 676u},
};

constexpr bool CubePostTapProducer(PostSplitWitness mode) noexcept {
    return mode == PostSplitWitness::WarpTapProducer || mode == PostSplitWitness::HardwareTapProducer;
}

constexpr bool CubePostWarpTap(PostSplitWitness mode) noexcept {
    return mode == PostSplitWitness::WarpTapPrimary || mode == PostSplitWitness::WarpTapProducer;
}

constexpr bool CubePostTap(PostSplitWitness mode) noexcept {
    return CubePostWarpTap(mode) || mode == PostSplitWitness::HardwareTapPrimary ||
        mode == PostSplitWitness::HardwareTapProducer;
}

const CubePostWitnessCue* FindCubePostWitnessCue(PostSplitWitness mode,
                                                 std::uint32_t instruction) noexcept {
    // The six-cue probe uses only the unbroken fused primary at these two
    // additional cuts. No split or stage-ladder mode gains access.
    constexpr static CubePostWitnessCue pre_strip[]{
        {5u, 2'633'149u, 3'291'436u, 2'808'896u, 282u, 71u, 343u},
        {6u, 3'291'436u, 3'949'723u, 3'410'332u, 357u, 92u, 418u},
    };
    if (mode == PostSplitWitness::WarpPrimaryStrip) {
        for (const auto& cue : pre_strip)
            if (instruction == cue.primary_instruction) return &cue;
    }
    for (const auto& cue : kCubePostWitnessCues) {
        if (instruction == cue.primary_instruction ||
            (mode == PostSplitWitness::HardwareStagePrefix &&
             instruction > cue.primary_instruction && instruction <= cue.last_dispatch))
            return &cue;
    }
    return nullptr;
}
#endif

#if defined(_WIN32)
// Metadata-only classification for evidence.  This value is never consulted
// by capability eligibility or package selection.
std::string ClassifyAdapterGenerationMetadata(
    const std::string& adapter_description) {
    std::string lower = adapter_description;
    std::transform(lower.begin(), lower.end(), lower.begin(),
                   [](unsigned char ch) {
                       return static_cast<char>(std::tolower(ch));
                   });
    if (lower.find("rtx 50") != std::string::npos ||
        lower.find("blackwell") != std::string::npos) {
        return "blackwell";
    }
    if (lower.find("rtx 40") != std::string::npos ||
        lower.find("ada") != std::string::npos) {
        return "ada";
    }
    return "metadata_only";
}
#endif

} // namespace

struct PlatformState {
    nw::platform::Win32Window window;
    bool swapchain_valid = false;
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    // Operation ranges exclude wire markers. Diagnostics and profiling still
    // use each operation's original wire index. No storage in frozen builds.
    struct CueRange {
        std::uint32_t begin, end, local;
        std::size_t first, past;
        std::uint32_t global_clock_op = UINT32_MAX;
    };
    std::vector<CueRange> cues;
#endif
#if NW_PLAYER_DLSS
    DlssRender reconstruction;
#endif

#if defined(_WIN32)
#if defined(NW13_INLINE_RAY)
    film::Acceleration film_ray;
#endif
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    whole_dxr::Native whole_ray;
#endif
    struct ResourceSlot {
        std::uint32_t resource_id = 0u;
        ID3D12Resource* resource = nullptr;
        ID3D12Resource* upload = nullptr;
        D3D12_RESOURCE_STATES state = D3D12_RESOURCE_STATE_COMMON;
        D3D12_CPU_DESCRIPTOR_HANDLE cpu_handle{};
        D3D12_GPU_DESCRIPTOR_HANDLE gpu_handle{};
        std::uint32_t descriptor_index = 0xFFFFFFFFu;
        bool has_descriptor = false;
#if NW06_COMPILE_COMBINED_BINDINGS
        D3D12_CPU_DESCRIPTOR_HANDLE srv_cpu_handle{};
        D3D12_GPU_DESCRIPTOR_HANDLE srv_gpu_handle{};
        std::uint32_t srv_descriptor_index = 0xFFFFFFFFu;
        bool has_srv_descriptor = false;
#endif
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
        D3D12_CPU_DESCRIPTOR_HANDLE rtv_cpu_handle{};
        std::uint32_t rtv_descriptor_index = 0xFFFFFFFFu;
        bool has_rtv_descriptor = false;
        D3D12_CPU_DESCRIPTOR_HANDLE dsv_cpu_handle{};
        std::uint32_t dsv_descriptor_index = 0xFFFFFFFFu;
        bool has_dsv_descriptor = false;
#endif
        // UAV ordering is explicit: two dependent dispatches that leave the
        // resource in UNORDERED_ACCESS still need a UAV barrier between them.
        bool uav_accessed_in_frame = false;
    };

    struct RootSlot {
        std::uint32_t root_signature_id = 0u;
        ID3D12RootSignature* root_signature = nullptr;
    };

    struct PipelineSlot {
        std::uint32_t shader_id = 0u;
        ID3D12PipelineState* pipeline_state = nullptr;
        bool explicit_indexed_mesh = false;
        std::uint32_t color_resource = 0u;
        std::uint32_t depth_resource = 0u;
    };

    struct FrameSlot {
        ID3D12CommandAllocator* allocator = nullptr;
        ID3D12GraphicsCommandList* command_list = nullptr;
        ID3D12Resource* upload = nullptr;
        std::uint64_t upload_size = 0u;
        std::uint64_t fence_value = 0u;
    };

    IDXGIFactory4* factory = nullptr;
    IDXGIAdapter1* adapter = nullptr;
    ID3D12Device* device = nullptr;
    ID3D12CommandQueue* queue = nullptr;
    IDXGISwapChain3* swapchain = nullptr;

    ID3D12DescriptorHeap* rtv_heap = nullptr;
    std::vector<ID3D12Resource*> backbuffers;
    std::vector<D3D12_RESOURCE_STATES> backbuffer_states;
    std::vector<D3D12_CPU_DESCRIPTOR_HANDLE> rtv_handles;

    // Package-driven fullscreen display.  The display source is the UAV
    // resource referenced by frame.present; the player-owned compute shader
    // blits it into an offscreen texture which is copied to the back buffer.
    ID3D12RootSignature* display_root_signature = nullptr;
    ID3D12PipelineState* display_pipeline = nullptr;
    ID3D12Resource* display_texture = nullptr;
    std::uint64_t display_texture_allocation_bytes = 0u;
    D3D12_RESOURCE_STATES display_texture_state =
        D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    D3D12_CPU_DESCRIPTOR_HANDLE display_uav_cpu{};
    D3D12_GPU_DESCRIPTOR_HANDLE display_uav_gpu{};
    std::uint32_t display_uav_descriptor_index = 0xFFFFFFFFu;

    ID3D12DescriptorHeap* cbv_srv_uav_heap = nullptr;
    ID3D12DescriptorHeap* sampler_heap = nullptr;
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
    // Package-owned RTV/DSV descriptors live in their own non-shader-visible
    // heaps; D3D12 rejects RTV/DSV handles from a CBV/SRV/UAV heap.
    ID3D12DescriptorHeap* package_rtv_heap = nullptr;
    ID3D12DescriptorHeap* package_dsv_heap = nullptr;
#endif
    D3D12_CPU_DESCRIPTOR_HANDLE cbv_srv_uav_cpu_start{};
    D3D12_GPU_DESCRIPTOR_HANDLE cbv_srv_uav_gpu_start{};
    D3D12_CPU_DESCRIPTOR_HANDLE sampler_cpu_start{};
    D3D12_GPU_DESCRIPTOR_HANDLE sampler_gpu_start{};
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
    D3D12_CPU_DESCRIPTOR_HANDLE package_rtv_cpu_start{};
    D3D12_CPU_DESCRIPTOR_HANDLE package_dsv_cpu_start{};
#endif
    std::uint32_t cbv_srv_uav_increment = 0u;
    std::uint32_t sampler_increment = 0u;
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
    std::uint32_t package_rtv_increment = 0u;
    std::uint32_t package_dsv_increment = 0u;
#endif
    std::uint32_t rtv_increment = 0u;

    std::vector<ResourceSlot> resources;
    // Readback destinations whose fence completion could not be proven are
    // released only after shutdown's best-effort GPU drain.
    std::vector<std::pair<ID3D12Resource*, std::uint64_t>> deferred_readbacks;
    // Adapter-specific placed heap proving the alias plan.  Null when the
    // player falls back to committed resources (non-Windows simulation).
    void* package_heap = nullptr;
    std::vector<RootSlot> root_signatures;
    std::vector<PipelineSlot> pipelines;
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
    ID3D12CommandSignature* indirect_signature = nullptr;
    std::uint32_t graphics_pipeline_shader = 0u;
    std::uint32_t indexed_vertices = 0u;
    std::uint32_t indexed_indices = 0u;
    std::uint32_t bound_color = 0u;
    std::uint32_t bound_depth = 0u;
#endif
    std::vector<FrameSlot> frames;

    ID3D12Fence* fence = nullptr;
    HANDLE fence_event = nullptr;
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    std::uint64_t nw23_timed_out_frame_fence = 0u;
#endif

#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
    ID3D12InfoQueue* info_queue = nullptr;
    ID3D12InfoQueue1* info_queue1 = nullptr;
    DWORD info_queue_callback_cookie = 0u;
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    GpuStageProfile stage_profile;
#endif
    ID3D12QueryHeap* timestamp_heap = nullptr;
    ID3D12Resource* timestamp_readback = nullptr;
    std::uint64_t timestamp_frequency = 0u;
    std::uint64_t gpu_local_usage_bytes = 0u;
#if defined(NW11_PRODUCTION_EXPERIMENT) && NW11_PRODUCTION_EXPERIMENT && NW11_VARIANT_RAY
    ::nw11::production::RayState nw11_ray;
#endif
#endif
};

#if defined(_WIN32)
namespace {

#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
struct Nw23WarpFenceTrace {
    const char* outcome = "invalid";
    std::uint64_t before = 0u, elapsed_us = 0u;
    DWORD wait = 0u, win32 = 0u;
    HRESULT event_hr = S_OK;
    bool read_before = false, event_called = false, wait_called = false, timed = false;
};

const char* Nw23NumericDriver(const std::string& version) noexcept {
    // DXGI supplies a dotted four-word version. Never echo a description,
    // free-form driver string or other runtime path from a diagnostic.
    unsigned words = 1u, digits = 0u, value = 0u;
    for (const char ch : version) {
        if (ch == '.' && digits && ++words <= 4u) {
            digits = value = 0u;
        } else if (ch >= '0' && ch <= '9' && ++digits <= 5u) {
            value = value * 10u + static_cast<unsigned>(ch - '0');
            if (value > 65535u) return "na";
        } else {
            return "na";
        }
    }
    return words == 4u && digits ? version.c_str() : "na";
}

void ReportNw23WarpFence(ID3D12Fence* fence, ID3D12Device* device, std::uint64_t requested,
                         DWORD timeout_ms, const Nw23WarpFenceTrace& trace,
                         const QueriedAdapterCapabilities& caps) noexcept {
    char before[21] = "na", after[21] = "na", elapsed[21] = "na";
    char wait[11] = "na", win32[11] = "na", eventHr[11] = "na", removed[11] = "na";
    if (trace.read_before)
        std::snprintf(before, sizeof(before), "%llu", static_cast<unsigned long long>(trace.before));
    if (fence)
        std::snprintf(after, sizeof(after), "%llu", static_cast<unsigned long long>(fence->GetCompletedValue()));
    if (trace.timed)
        std::snprintf(elapsed, sizeof(elapsed), "%llu", static_cast<unsigned long long>(trace.elapsed_us));
    if (trace.event_called)
        std::snprintf(eventHr, sizeof(eventHr), "0x%08X", static_cast<unsigned>(trace.event_hr));
    if (trace.wait_called) {
        std::snprintf(wait, sizeof(wait), "0x%08X", static_cast<unsigned>(trace.wait));
        if (trace.wait == WAIT_FAILED)
            std::snprintf(win32, sizeof(win32), "0x%08X", static_cast<unsigned>(trace.win32));
    }
    if (device)
        std::snprintf(removed, sizeof(removed), "0x%08X", static_cast<unsigned>(device->GetDeviceRemovedReason()));
    std::fprintf(stderr,
                 "NW23_WARP_FENCE=phase:frame outcome:%s requested:%llu before:%s after:%s deadline_ms:%lu "
                 "wait:%s elapsed_us:%s event_hr:%s win32:%s removed:%s vendor:%08X device:%08X build:%u driver:%s\n",
                 trace.outcome, static_cast<unsigned long long>(requested), before, after,
                 static_cast<unsigned long>(timeout_ms), wait, elapsed, eventHr, win32, removed,
                 static_cast<unsigned>(caps.vendor_id), static_cast<unsigned>(caps.device_id),
                 static_cast<unsigned>(caps.windows_build_number), Nw23NumericDriver(caps.driver_version));
    std::fflush(stderr);
}
DWORD Nw23WaitFenceEvent(HANDLE fence_event, DWORD timeout_ms, Nw23WarpFenceTrace* trace) noexcept {
    LARGE_INTEGER start{}, stop{}, frequency{};
    const bool timed = trace && ::QueryPerformanceFrequency(&frequency) && frequency.QuadPart > 0 &&
                       ::QueryPerformanceCounter(&start);
    const DWORD wait_result = WaitForSingleObject(fence_event, timeout_ms);
    if (trace) {
        if (wait_result == WAIT_FAILED) trace->win32 = ::GetLastError();
        trace->wait_called = true;
        trace->wait = wait_result;
        trace->outcome = wait_result == WAIT_TIMEOUT ? "timeout" :
                         wait_result == WAIT_FAILED ? "wait_failed" :
                         wait_result == WAIT_OBJECT_0 ? "signaled" : "unexpected";
        if (timed && ::QueryPerformanceCounter(&stop) && start.QuadPart >= 0 &&
            stop.QuadPart >= start.QuadPart) {
            const double us = 1'000'000.0 * static_cast<double>(stop.QuadPart - start.QuadPart) /
                              static_cast<double>(frequency.QuadPart);
            if (us < 9'007'199'254'740'992.0) { // integer-exact binary64 range
                trace->timed = true;
                trace->elapsed_us = static_cast<std::uint64_t>(us);
            }
        }
    }
    return wait_result;
}

constexpr DWORD kNw23WarpObservationMs = 30000u;
struct Nw23WarpObservation {
    const char* outcome = "device_removed";
    std::uint64_t before{}, after{};
    HRESULT removed = S_OK;
    Nw23WarpFenceTrace trace{};
    bool completed = false;
};

Nw23WarpObservation ObserveNw23RegisteredFence(ID3D12Fence& fence, ID3D12Device& device,
                                              HANDLE event, std::uint64_t target) noexcept {
    Nw23WarpObservation seen;
    seen.before = seen.after = fence.GetCompletedValue();
    seen.removed = device.GetDeviceRemovedReason();
    if (seen.before == UINT64_MAX || FAILED(seen.removed)) return seen;
    // Keep the original successful SetEventOnCompletion registration. The
    // first wait timed out, so the existing auto-reset event was not consumed.
    // Re-registering it would risk a second notification during readback.
    const DWORD wait = Nw23WaitFenceEvent(event, kNw23WarpObservationMs, &seen.trace);
    seen.after = fence.GetCompletedValue();
    seen.removed = device.GetDeviceRemovedReason();
    if (seen.after == UINT64_MAX || FAILED(seen.removed)) return seen;
    if (wait == WAIT_OBJECT_0 && seen.after >= target) {
        seen.outcome = "completed";
        seen.completed = true;
    } else if (wait == WAIT_OBJECT_0) {
        seen.outcome = "early_event";
    } else if (wait == WAIT_TIMEOUT) {
        seen.outcome = seen.after >= target ? "complete_without_event" : "not_completed";
    } else {
        seen.outcome = "wait_failed";
    }
    return seen;
}

void ReportNw23WarpObservation(std::uint64_t target, const Nw23WarpObservation& seen) noexcept {
    char wait[11]="na", win32[11]="na", elapsed[21]="na";
    if (seen.trace.wait_called) {
        std::snprintf(wait, sizeof(wait), "0x%08X", static_cast<unsigned>(seen.trace.wait));
        if (seen.trace.wait == WAIT_FAILED)
            std::snprintf(win32, sizeof(win32), "0x%08X", static_cast<unsigned>(seen.trace.win32));
    }
    if (seen.trace.timed)
        std::snprintf(elapsed, sizeof(elapsed), "%llu", static_cast<unsigned long long>(seen.trace.elapsed_us));
    std::fprintf(stderr,
                 "NW23_WARP_OBSERVATION=outcome:%s requested:%llu before:%llu after:%llu "
                 "deadline_ms:%lu wait:%s elapsed_us:%s win32:%s removed:0x%08X\n",
                 seen.outcome, static_cast<unsigned long long>(target),
                 static_cast<unsigned long long>(seen.before), static_cast<unsigned long long>(seen.after),
                 static_cast<unsigned long>(kNw23WarpObservationMs), wait, elapsed, win32,
                 static_cast<unsigned>(seen.removed));
    std::fflush(stderr);
}

#endif

#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
theta_stagec_proof::FenceDisposition ThetaExactFence(ID3D12Device* device, const char* operation,
                                                     std::uint64_t target, std::uint64_t completed) noexcept {
    const auto retired = theta_stagec_proof::ExactFence(target, completed);
    if (retired != theta_stagec_proof::FenceDisposition::Retired) {
        std::fprintf(stderr, "THETA_FENCE_INCOMPLETE %s %llu %llu\n", operation,
                     static_cast<unsigned long long>(target), static_cast<unsigned long long>(completed));
        return retired;
    }
    const HRESULT reason = device->GetDeviceRemovedReason();
    if (FAILED(reason)) {
        std::fprintf(stderr, "THETA_NATIVE_REMOVED %s %ld\n", operation, static_cast<long>(reason));
        return theta_stagec_proof::FenceDisposition::Removed;
    }
    return retired;
}
#endif

ExitCode WaitForFenceValue(ID3D12Fence* fence,
                           std::uint64_t value,
                           HANDLE fence_event,
                           DWORD timeout_ms
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
                           , Nw23WarpFenceTrace* trace = nullptr
#endif
                           ) noexcept {
    if (fence == nullptr || fence_event == nullptr) {
        return ExitCode::GpuSubmissionFailed;
    }
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
    if (theta_stagec_proof::FenceMilliseconds(timeout_ms) == 0u) return ExitCode::ExecutionFenceTimeout;
#endif
    const std::uint64_t completed = fence->GetCompletedValue();
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    if (trace) {
        trace->read_before = true;
        trace->before = completed;
        if (completed == UINT64_MAX) trace->outcome = "removed_before";
    }
#endif
    if (completed == UINT64_MAX) {
        return ExitCode::DeviceRemoved;
    }
    if (completed >= value) {
        return ExitCode::Success;
    }
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    const HRESULT eventHr = fence->SetEventOnCompletion(value, fence_event);
    if (trace) {
        trace->event_called = true;
        trace->event_hr = eventHr;
        if (FAILED(eventHr)) trace->outcome = "event_failed";
    }
    if (FAILED(eventHr)) {
#elif defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
    const HRESULT event_hr = fence->SetEventOnCompletion(value, fence_event);
    if (FAILED(event_hr)) {
        std::fprintf(stderr, "THETA_NATIVE_FENCE_EVENT %ld\n", static_cast<long>(event_hr));
#else
    if (FAILED(fence->SetEventOnCompletion(value, fence_event))) {
#endif
        return ExitCode::GpuSubmissionFailed;
    }
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
    timeout_ms = static_cast<DWORD>(theta_stagec_proof::FenceMilliseconds(timeout_ms));
    if (timeout_ms == 0u) return ExitCode::ExecutionFenceTimeout;
#endif
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    const DWORD wait_result = Nw23WaitFenceEvent(fence_event, timeout_ms, trace);
#else
    const DWORD wait_result = WaitForSingleObject(fence_event, timeout_ms);
#endif
    if (wait_result == WAIT_TIMEOUT) {
        return ExitCode::ExecutionFenceTimeout;
    }
    if (wait_result != WAIT_OBJECT_0) {
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
        std::fprintf(stderr, "THETA_NATIVE_FENCE_WAIT %lu %lu\n", static_cast<unsigned long>(wait_result),
                     static_cast<unsigned long>(wait_result == WAIT_FAILED ? GetLastError() : 0));
#endif
        return ExitCode::GpuSubmissionFailed;
    }
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
    switch (theta_stagec_proof::ExactFence(value, fence->GetCompletedValue())) {
        case theta_stagec_proof::FenceDisposition::Removed: return ExitCode::DeviceRemoved;
        case theta_stagec_proof::FenceDisposition::Incomplete: return ExitCode::ExecutionFenceTimeout;
        case theta_stagec_proof::FenceDisposition::Retired: break;
    }
#endif
    return ExitCode::Success;
}

#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
void D3D12ImmediateMessageCallback(
    D3D12_MESSAGE_CATEGORY category,
    D3D12_MESSAGE_SEVERITY severity,
    D3D12_MESSAGE_ID id,
    LPCSTR description,
    void*) {
    if (severity != D3D12_MESSAGE_SEVERITY_CORRUPTION &&
        severity != D3D12_MESSAGE_SEVERITY_ERROR &&
        severity != D3D12_MESSAGE_SEVERITY_WARNING) {
        return;
    }
    std::fprintf(
        stderr,
        "NW_D3D12_MESSAGE=category=%d severity=%d id=%d description=%s\n",
        static_cast<int>(category), static_cast<int>(severity),
        static_cast<int>(id), description != nullptr ? description : "");
    std::fflush(stderr);
}

void TraceD3D12ValidationStage(bool enabled, const char* stage) {
    if (!enabled) return;
    std::fprintf(stderr, "NW_D3D12_STAGE=%s\n",
                 stage != nullptr ? stage : "unknown");
    std::fflush(stderr);
}

bool HasValidationError(ID3D12InfoQueue* info_queue) {
    if (info_queue == nullptr) return false;
    bool has_error = false;
    const UINT64 stored = info_queue->GetNumStoredMessages();
    for (UINT64 index = 0u; index < stored; ++index) {
        SIZE_T message_bytes = 0u;
        if (FAILED(info_queue->GetMessage(index, nullptr, &message_bytes)) ||
            message_bytes == 0u) {
            continue;
        }
        if (message_bytes > 16384u) {
            has_error = true;
            continue;
        }
        alignas(D3D12_MESSAGE) char buffer[16384]{};
        auto* message = reinterpret_cast<D3D12_MESSAGE*>(buffer);
        SIZE_T buffer_bytes = sizeof(buffer);
        if (FAILED(info_queue->GetMessage(index, message, &buffer_bytes))) {
            continue;
        }
        const bool error =
            message->Severity == D3D12_MESSAGE_SEVERITY_ERROR ||
            message->Severity == D3D12_MESSAGE_SEVERITY_CORRUPTION;
        if (error) {
            has_error = true;
            std::fprintf(
                stderr,
                "NW_D3D12_VALIDATION_ERROR=severity=%d id=%d description=%s\n",
                static_cast<int>(message->Severity),
                static_cast<int>(message->ID),
                message->pDescription != nullptr ? message->pDescription : "");
        }
    }
    return has_error;
}
#endif

DXGI_FORMAT MapFormat(const std::string& format) {
    if (format == "DXGI_FORMAT_R8G8B8A8_UNORM") {
        return DXGI_FORMAT_R8G8B8A8_UNORM;
    }
    if (format == "DXGI_FORMAT_R32G32B32A32_FLOAT") {
        return DXGI_FORMAT_R32G32B32A32_FLOAT;
    }
    if (format == "DXGI_FORMAT_R32_UINT") return DXGI_FORMAT_R32_UINT;
    if (format == "DXGI_FORMAT_D32_FLOAT") return DXGI_FORMAT_D32_FLOAT;
    return DXGI_FORMAT_UNKNOWN;
}


D3D12_RESOURCE_DESC MakeResourceDesc(
    const package::ResourceDescriptor& resource) {
    D3D12_RESOURCE_DESC desc{};
    if (resource.kind == "buffer") {
        desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
        desc.Width = resource.size_bytes;
        desc.Height = 1u;
        desc.DepthOrArraySize = 1u;
        desc.MipLevels = 1u;
        desc.Format = DXGI_FORMAT_UNKNOWN;
        desc.SampleDesc.Count = 1u;
        desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    } else if (resource.kind == "texture2d") {
        desc.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
        desc.Width = resource.width;
        desc.Height = resource.height;
        desc.DepthOrArraySize = static_cast<UINT16>(resource.array_size);
        desc.MipLevels = static_cast<UINT16>(resource.mip_levels);
        desc.Format = MapFormat(resource.format);
        desc.SampleDesc.Count = 1u;
        desc.Layout = D3D12_TEXTURE_LAYOUT_UNKNOWN;
    } else {
        desc.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE3D;
        desc.Width = resource.width;
        desc.Height = resource.height;
        desc.DepthOrArraySize = static_cast<UINT16>(resource.depth);
        desc.MipLevels = static_cast<UINT16>(resource.mip_levels);
        desc.Format = MapFormat(resource.format);
        desc.SampleDesc.Count = 1u;
        desc.Layout = D3D12_TEXTURE_LAYOUT_UNKNOWN;
    }
    if (resource.usage == "uav"
#if NW06_COMPILE_ANY_RUNTIME
        || resource.usage == "uav_srv"
#endif
    ) {
        desc.Flags = static_cast<D3D12_RESOURCE_FLAGS>(
            desc.Flags | D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    }
    if (resource.usage == "rtv"
#if NW06_COMPILE_ANY_RUNTIME
        || resource.usage == "rtv_srv"
#endif
    ) {
        desc.Flags = static_cast<D3D12_RESOURCE_FLAGS>(
            desc.Flags | D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET);
    }
    if (resource.usage == "dsv_srv") desc.Format = DXGI_FORMAT_R32_TYPELESS;
    if (resource.usage == "dsv" || resource.usage == "dsv_srv") {
        desc.Flags = static_cast<D3D12_RESOURCE_FLAGS>(
            desc.Flags | D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL);
    }
    return desc;
}

ResourceAllocationQuery QueryAdapterAllocationInfo(
    const package::ResourceDescriptor& resource, void* user_data) {
    ResourceAllocationQuery result{};
    auto* state = static_cast<PlatformState*>(user_data);
    if (state == nullptr || state->device == nullptr) {
        result.detail = "device unavailable";
        return result;
    }
    const D3D12_RESOURCE_DESC desc = MakeResourceDesc(resource);
    const D3D12_RESOURCE_ALLOCATION_INFO info =
        state->device->GetResourceAllocationInfo(0u, 1u, &desc);
    if (info.SizeInBytes == 0u || info.Alignment == 0u ||
        info.SizeInBytes == UINT64_MAX) {
        result.detail = "GetResourceAllocationInfo returned an invalid size";
        return result;
    }
    result.valid = true;
    result.size_bytes = info.SizeInBytes;
    result.alignment = info.Alignment;
    result.detail = "GetResourceAllocationInfo";
    return result;
}

std::uint64_t QueryTexture2DAllocationBytes(
    ID3D12Device* device,
    std::uint32_t width,
    std::uint32_t height,
    D3D12_RESOURCE_FLAGS flags) noexcept {
    if (device == nullptr || width == 0u || height == 0u) return 0u;
    D3D12_RESOURCE_DESC desc{};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
    desc.Width = width;
    desc.Height = height;
    desc.DepthOrArraySize = 1u;
    desc.MipLevels = 1u;
    desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    desc.SampleDesc.Count = 1u;
    desc.Layout = D3D12_TEXTURE_LAYOUT_UNKNOWN;
    desc.Flags = flags;
    const D3D12_RESOURCE_ALLOCATION_INFO info =
        device->GetResourceAllocationInfo(0u, 1u, &desc);
    if (info.SizeInBytes == 0u || info.SizeInBytes == UINT64_MAX ||
        info.Alignment == 0u) {
        return UINT64_MAX;
    }
    return info.SizeInBytes;
}

std::uint64_t QuerySwapChainAllocationBytes(
    PlatformState* state,
    std::uint32_t width,
    std::uint32_t height) noexcept {
    if (state == nullptr || state->device == nullptr ||
        state->swapchain == nullptr || width == 0u || height == 0u) {
        return 0u;
    }
    const std::uint64_t one = QueryTexture2DAllocationBytes(
        state->device, width, height, D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET);
    if (one == UINT64_MAX ||
        one > std::numeric_limits<std::uint64_t>::max() /
                  package::kSwapChainBufferCount) {
        return UINT64_MAX;
    }
    return one * package::kSwapChainBufferCount;
}

D3D12_HEAP_TYPE HeapTypeForUsage(const package::ResourceDescriptor& resource) {
    if (resource.usage == "readback") {
        return D3D12_HEAP_TYPE_READBACK;
    }
    if (resource.usage == "upload") {
        return D3D12_HEAP_TYPE_UPLOAD;
    }
    if (resource.usage == "sampler") {
        return D3D12_HEAP_TYPE_DEFAULT;
    }
    return D3D12_HEAP_TYPE_DEFAULT;
}

D3D12_RESOURCE_STATES InitialStateForUsage(
    const package::ResourceDescriptor& resource) {
    if (resource.usage == "readback") {
        return D3D12_RESOURCE_STATE_COPY_DEST;
    }
    return D3D12_RESOURCE_STATE_COMMON;
}

D3D12_RESOURCE_STATES WorkingStateForUsage(
    const package::ResourceDescriptor& resource) {
    if (resource.usage == "uav"
#if NW06_COMPILE_ANY_RUNTIME
        || resource.usage == "uav_srv"
#endif
    ) {
        return D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    }
    if (resource.usage == "cbv") {
        return D3D12_RESOURCE_STATE_VERTEX_AND_CONSTANT_BUFFER;
    }
    if (resource.usage == "srv"
#if NW06_COMPILE_ANY_RUNTIME
        || resource.usage == "uav_srv" || resource.usage == "rtv_srv"
#endif
    ) {
        return D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
    }
    if (resource.usage == "rtv"
#if NW06_COMPILE_ANY_RUNTIME
        || resource.usage == "rtv_srv"
#endif
    ) return D3D12_RESOURCE_STATE_RENDER_TARGET;
    if (resource.usage == "dsv") return D3D12_RESOURCE_STATE_DEPTH_WRITE;
    if (resource.usage == "readback") return D3D12_RESOURCE_STATE_COPY_DEST;
    return D3D12_RESOURCE_STATE_COMMON;
}

bool TryBarrierStateFromCode(std::uint32_t code,
                             D3D12_RESOURCE_STATES* state) noexcept {
    // Stable player convention for `frame.barrier` operand 0.  The NW-03
    // instruction contract records a u32; this mapping keeps it platform-neutral.
    if (state == nullptr) return false;
    switch (code) {
        case 0u: *state = D3D12_RESOURCE_STATE_COMMON; return true;
        case 1u:
            *state = D3D12_RESOURCE_STATE_VERTEX_AND_CONSTANT_BUFFER;
            return true;
        case 2u: *state = D3D12_RESOURCE_STATE_INDEX_BUFFER; return true;
        case 3u: *state = D3D12_RESOURCE_STATE_RENDER_TARGET; return true;
        case 4u: *state = D3D12_RESOURCE_STATE_UNORDERED_ACCESS; return true;
        case 5u: *state = D3D12_RESOURCE_STATE_DEPTH_WRITE; return true;
        case 6u: *state = D3D12_RESOURCE_STATE_DEPTH_READ; return true;
        case 7u:
            *state = D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
            return true;
        case 8u:
            *state = D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE;
            return true;
        case 9u: *state = D3D12_RESOURCE_STATE_COPY_DEST; return true;
        case 10u: *state = D3D12_RESOURCE_STATE_COPY_SOURCE; return true;
        case 11u: *state = D3D12_RESOURCE_STATE_PRESENT; return true;
        case 12u: *state = D3D12_RESOURCE_STATE_GENERIC_READ; return true;
#if NW06_COMPILE_ANY_RUNTIME
        case 13u: *state = D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT; return true;
        case 14u: *state = D3D12_RESOURCE_STATE_ALL_SHADER_RESOURCE; return true;
#endif
        default: return false;
    }
}

std::uint32_t QueryWindowsBuild() noexcept {
    struct RtlOsVersionInfoW {
        ULONG size;
        ULONG major;
        ULONG minor;
        ULONG build;
        ULONG platform;
        WCHAR csd[128];
    };
    using RtlGetVersionFn = LONG(WINAPI*)(RtlOsVersionInfoW*);
    HMODULE ntdll = GetModuleHandleA("ntdll.dll");
    if (ntdll != nullptr) {
        auto rtl_get_version = reinterpret_cast<RtlGetVersionFn>(
            reinterpret_cast<void*>(GetProcAddress(ntdll, "RtlGetVersion")));
        if (rtl_get_version != nullptr) {
            RtlOsVersionInfoW version{};
            version.size = sizeof(version);
            if (rtl_get_version(&version) == 0 && version.major >= 10u) {
                return static_cast<std::uint32_t>(version.build);
            }
        }
    }
    return 0u;
}

std::string QueryAdapterDriverVersion(IDXGIAdapter1* adapter) {
    if (adapter == nullptr) return {};
    LARGE_INTEGER umd_version{};
    if (FAILED(adapter->CheckInterfaceSupport(__uuidof(IDXGIDevice),
                                               &umd_version))) {
        return {};
    }
    const std::uint64_t value =
        static_cast<std::uint64_t>(umd_version.QuadPart);
    const unsigned int major =
        static_cast<unsigned int>((value >> 48u) & 0xFFFFu);
    const unsigned int minor =
        static_cast<unsigned int>((value >> 32u) & 0xFFFFu);
    const unsigned int build =
        static_cast<unsigned int>((value >> 16u) & 0xFFFFu);
    const unsigned int revision = static_cast<unsigned int>(value & 0xFFFFu);
    char text[64]{};
    std::snprintf(text, sizeof(text), "%u.%u.%u.%u", major, minor, build,
                  revision);
    return text;
}



} // namespace
#endif // _WIN32

std::uint32_t PackagePlayer::specialized_implementation_mask() noexcept {
    std::uint32_t mask = 0u;
#if NW05_COMPILE_PROCEDURAL_TEXTURE_UPLOAD
    mask |= 1u;
#endif
#if NW05_COMPILE_PROCEDURAL_TEXTURE_R8
    mask |= 2u;
#endif
#if NW05_COMPILE_PROCEDURAL_TEXTURE_RGBA32F
    mask |= 4u;
#endif
#if NW06_COMPILE_GPU_INITIALIZATION
    mask |= 8u;
#endif
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
    mask |= 16u;
#endif
#if NW06_COMPILE_ANALYTIC_LIGHTING_TWIST
    mask |= 32u;
#endif
#if NW06_COMPILE_ABSOLUTE_TICK_CAMERA
    mask |= 64u;
#endif
#if NW06_COMPILE_HALF_RESOLUTION_BLOOM
    mask |= 128u;
#endif
#if NW06_COMPILE_TONEMAP
    mask |= 256u;
#endif
    return mask;
}

bool PackagePlayer::compiled_with_frozen_specialization() noexcept {
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
    return true;
#else
    return false;
#endif
}

PackagePlayer::PackagePlayer() : PackagePlayer(PlayerConfig{}) {}

PackagePlayer::PackagePlayer(const PlayerConfig& config) : config_(config) {
    frames_in_flight_ = std::clamp(config.frames_in_flight, 1u, kMaxFramesInFlight);
    width_ = config.width;
    height_ = config.height;
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    history_work_cap_ = config.history_work_cap;
#endif
}

PackagePlayer::~PackagePlayer() { shutdown(); }

ExitCode PackagePlayer::Fail(ExitCode code,
                             const char* category,
                             const char* diagnostic_code,
                             const char* requirement,
                             const std::string& required_value,
                             const std::string& observed_value,
                             const char* stage,
                             const std::string& message) {
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
    (void)category;
    (void)diagnostic_code;
    (void)requirement;
    (void)required_value;
    (void)observed_value;
    (void)stage;
    (void)message;
    last_exit_ = code;
    return code;
#else
    // Never trust a cached sample after any failed operation.
    sampled_history_cache_ = {};
    PlayerDiagnostic diagnostic{};
    (void)category;
    diagnostic.category = ExitCodeCategory(code);
    diagnostic.code = diagnostic_code == nullptr ? "player_failure"
                                                 : diagnostic_code;
    diagnostic.requirement = requirement == nullptr ? "" : requirement;
    diagnostic.required_value = required_value;
    diagnostic.observed_value = observed_value;
    diagnostic.profile_id = package_.capability.profile_id;
    diagnostic.requirements_digest = package_.capability.requirements_digest;
    diagnostic.stage = stage == nullptr ? "player" : stage;
    diagnostic.message = message;
    diagnostics_.push_back(std::move(diagnostic));
    last_exit_ = code;
    return code;
#endif
}

#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
// In the frozen release the exact package has already been verified at build
// time and again by SHA-256 at startup. Keep stable failure exit codes while
// compiling out diagnostic arguments entirely. This is intentionally a
// preprocessor substitution so string construction at call sites disappears
// rather than merely being ignored by PackagePlayer::Fail().
#define Fail(code, ...)                                                        \
    ([&]() -> ExitCode {                                                       \
        last_exit_ = (code);                                                   \
        return (code);                                                         \
    }())
#endif

void PackagePlayer::AddFailureDiagnostics(
    const std::vector<CapabilityRequirementFailure>& failures,
    const char* category,
    const char* stage) {
    for (const auto& failure : failures) {
        PlayerDiagnostic diagnostic{};
        diagnostic.category = category == nullptr ? "package_validation"
                                                  : category;
        diagnostic.code = failure.code;
        diagnostic.requirement = failure.requirement;
        diagnostic.required_value = failure.required_value;
        diagnostic.observed_value = failure.observed_value;
        diagnostic.profile_id = failure.profile_id.empty()
                                    ? package_.capability.profile_id
                                    : failure.profile_id;
        diagnostic.requirements_digest =
            failure.requirements_digest.empty()
                ? package_.capability.requirements_digest
                : failure.requirements_digest;
        diagnostic.stage = stage == nullptr ? "package" : stage;
        diagnostic.message = failure.detail;
        diagnostics_.push_back(std::move(diagnostic));
    }
}

ExitCode PackagePlayer::FailEvaluation(
    const PackageCapabilityEvaluation& evaluation,
    const char* stage) {
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
    (void)stage;
#else
    const bool capability_only =
        evaluation.exit_code == ExitCode::CapabilityBaselineUnmet;
    AddFailureDiagnostics(evaluation.failures,
                          capability_only
                              ? ExitCodeCategory(evaluation.exit_code)
                              : "package_validation",
                          stage);
#endif
    last_exit_ = evaluation.exit_code;
    return evaluation.exit_code;
}

ExitCode PackagePlayer::FailPlan(const ResourcePlanResult& plan_result) {
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    AddFailureDiagnostics(plan_result.failures,
                          ExitCodeCategory(plan_result.exit_code),
                          "resource_realization");
#endif
    last_exit_ = plan_result.exit_code;
    return plan_result.exit_code;
}

void PackagePlayer::NoteEngineAllocation(std::uint64_t bytes,
                                         std::uint64_t bytes_upload,
                                         bool descriptor,
                                         bool heap,
                                         bool explicit_path) {
    ++stats_.allocation_calls;
    if (descriptor) {
        ++stats_.descriptor_allocation_calls;
    }
    if (initialized_ && !explicit_path && !resize_in_progress_ &&
        !shutting_down_) {
        stats_.post_initialization_allocation_violation = true;
    }
    stats_.engine_resource_bytes += bytes;
    stats_.engine_cumulative_resource_bytes += bytes;
    stats_.engine_upload_bytes += bytes_upload;
    if (descriptor) ++stats_.engine_descriptor_count;
    if (heap) ++stats_.engine_heap_count;
#if defined(NW11_PRODUCTION_EXPERIMENT) && NW11_PRODUCTION_EXPERIMENT
    (void)CheckMemoryBudget("allocation_high_water");
#endif
}

void PackagePlayer::RemoveEngineResourceAllocation(
    std::uint64_t bytes) noexcept {
    stats_.engine_resource_bytes =
        bytes > stats_.engine_resource_bytes
            ? 0u
            : stats_.engine_resource_bytes - bytes;
}

ExitCode PackagePlayer::CheckMemoryBudget(const char* stage) {
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
    (void)stage;
#endif
    if (config_.memory_budget_bytes == 0u) return ExitCode::Success;
    const std::uint64_t package_descriptors =
        static_cast<std::uint64_t>(CountCbvSrvUavDescriptors(package_)) +
        static_cast<std::uint64_t>(CountSamplerDescriptors(package_));
    const std::uint64_t descriptor_bytes =
        std::max<std::uint64_t>(stats_.engine_descriptor_count,
                                package_descriptors) *
        64u;
    std::uint64_t backbuffer_bytes = 0u;
#if defined(_WIN32)
    PlatformState* state = platform_.get();
    if (state != nullptr && state->swapchain != nullptr &&
        !config_.headless && width_ > 0u && height_ > 0u) {
        backbuffer_bytes =
            QuerySwapChainAllocationBytes(state, width_, height_);
        if (backbuffer_bytes == UINT64_MAX) {
            return Fail(
                ExitCode::ResourceAllocationFailed, "memory",
                "memory_budget_allocation_query_failed",
                "swapchain_allocation", "queryable", "unavailable", stage,
                "could not query adapter-specific swap-chain allocation size");
        }
    }
#endif
    const std::uint64_t accounted =
        stats_.engine_resource_bytes + stats_.engine_upload_bytes +
        descriptor_bytes + backbuffer_bytes;
#if defined(NW11_PRODUCTION_EXPERIMENT) && NW11_PRODUCTION_EXPERIMENT
    nw11::peak_engine_committed_gpu_bytes =
        std::max(nw11::peak_engine_committed_gpu_bytes, accounted);
    if (std::strcmp(stage, "allocation_high_water") == 0) return ExitCode::Success;
#endif
    if (accounted <= config_.memory_budget_bytes) return ExitCode::Success;
    return Fail(
        ExitCode::ResourceAllocationFailed, "memory",
        "memory_budget_exceeded", "peak_bytes",
        std::to_string(config_.memory_budget_bytes),
        std::to_string(accounted), stage,
        "accounted peak memory exceeds the generated artifact budget");
}

#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
ExitCode PackagePlayer::VerifyWholeFilmDxrRoot(const package::Package& selectedPackage) {
#if defined(_WIN32)
    const auto root=std::find_if(selectedPackage.root_signatures.begin(),selectedPackage.root_signatures.end(),
        [](const auto& candidate){return candidate.root_signature_id==whole_dxr::kWholeCommonRootId;});
    whole_dxr::ComPtr<ID3DBlob> serialized;
    const auto call=root!=selectedPackage.root_signatures.end()?whole_dxr::SerializeRoot(*root,serialized):
        whole_dxr::StartupCheck("root","layout",whole_dxr::kWholeCommonRootId);
    if(!call){
        constexpr auto code=ExitCode::RootSignatureCreationFailed;
        whole_dxr::ReportStartupCall(call,static_cast<int>(code),nullptr);
        return code;
    }
    std::printf("NW23_ROOT_SERIALIZER=verified parameters:%zu cost:%u hardware:not_run\n",
                whole_dxr::kWholeDxrBindings.size(),whole_dxr::WholeDxrRootCost(whole_dxr::kWholeDxrBindings.size()));
    return ExitCode::Success;
#else
    (void)selectedPackage;
    return ExitCode::OptionalFeatureUnsupported;
#endif
}

bool PackagePlayer::ObserveNw23TimedOutWarpFrame() {
#if defined(_WIN32)
    auto* const state = platform_.get();
    if (state && initialized_ && last_exit_ == ExitCode::ExecutionFenceTimeout && frames_rendered_ == 0u &&
        config_.disable_whole_film_dxr_for_testing && config_.headless && config_.allow_software_adapter &&
        config_.diagnostic_software_adapter_only && !whole_dxr_requested_) {
        const auto target = std::exchange(state->nw23_timed_out_frame_fence, 0u);
        if (target && !state->frames.empty() && state->frames.front().fence_value == target &&
            state->fence && state->device && state->fence_event) {
            const auto seen = ObserveNw23RegisteredFence(*state->fence, *state->device, state->fence_event, target);
            ReportNw23WarpObservation(target, seen);
            if (seen.completed) state->frames.front().fence_value = 0u;
            return seen.completed;
        }
    }
    std::fputs("NW23_WARP_OBSERVATION=skipped reason:no_failed_frame_fence\n", stderr);
    std::fflush(stderr);
#endif
    return false;
}

bool PackagePlayer::SetWholeFilmDxr(const WholeFilmDxrPlan& plan) noexcept {
    if(initialized_ || initialization_count_ || whole_dxr_requested_) return false;
    whole_dxr_requested_=true;
    whole_dxr_valid_=whole_dxr::ValidPlan(plan);
    if(whole_dxr_valid_) whole_dxr_plan_=plan;
    return whole_dxr_valid_;
}

bool PackagePlayer::BindWholeFilmDxrOps() {
    const auto& cues=platform_->cues;
    if(cues.size()!=whole_dxr_plan_.cues.size()) return false;
    std::size_t matched=0;
    for(std::size_t c=0;c<cues.size();++c) {
        const auto& range=cues[c];
        bool primary=false, depth=false;
        if(range.first>range.past || range.past>frame_ops_.size()) return false;
        for(std::size_t j=range.first;j<range.past;++j) {
            auto& op=frame_ops_[j];
            if(op.type!=FrameOp::Type::Dispatch) continue;
            const auto shader=std::find_if(package_.shaders.begin(),package_.shaders.end(),
                [&](const auto& entry){return entry.shader_id==op.shader_id;});
            if(shader==package_.shaders.end()) return false;
            const auto* variant=whole_dxr::Find(whole_dxr_plan_,op.shader_id);
            const bool is_primary=shader->entry_point=="CSMain", is_depth=shader->entry_point=="FilmSurfaceDofDepth";
            if(!is_primary && !is_depth){ if(variant) return false; continue; }
            if(!variant || variant->cue_index!=c || shader->target!="cs_6_0" || shader->root_signature_id!=1u ||
               shader->thread_group_x!=8u || shader->thread_group_y!=8u || shader->thread_group_z!=1u ||
               (is_primary ? primary : depth)) return false;
            (is_primary ? primary : depth)=true;
            op.dxr_cue=static_cast<std::uint32_t>(c);++matched;
        }
        if(!primary) return false;
    }
    return matched==whole_dxr_plan_.shaders.size();
}

#endif
bool PackagePlayer::BuildFrameInstructionPlan() {
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
    const auto raster_arguments = package::RasterArgumentBindings(package_);
    if (!raster_arguments) return false;
    std::uint32_t graphics_shader = 0u, indexed_vertices = 0u, indexed_indices = 0u;
    auto bind_raster_part = [&](FrameOp& draw) {
        const auto part = std::find_if(raster_arguments->begin(), raster_arguments->end(),
            [&](const auto& entry) { return entry.vertex_shader == graphics_shader; });
        if (part == raster_arguments->end()) return true; // legacy indirect draw
        if (draw.resource_a != part->argument_resource || draw.max_draw_count != 1u ||
            indexed_vertices != part->vertex_resource || indexed_indices != part->index_resource) return false;
        draw.draw_vertices = part->vertex_resource;
        draw.draw_indices = part->index_resource;
        draw.resource_a = part->argument_resource;
        draw.shader_id = part->vertex_shader;
        return true;
    };
    const auto retained_draws = package::ReadRetainedDrawBindings(package_);
    if (!retained_draws) return false;
    auto bind_retained_draw = [&](FrameOp& op) {
        const auto row = std::find_if(retained_draws->begin(), retained_draws->end(),
            [&](const auto& draw) { return draw.shader == graphics_shader; });
        if (row == retained_draws->end()) return true;
        if (row->phase != 1u || row->arguments != op.resource_a || op.max_draw_count != 1u) return false;
        op.shader_id = row->shader;
        op.resource_a = row->arguments;
        return true;
    };
#endif
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
    // The generated NW-07 release has already verified the exact embedded
    // package SHA-256 and the exporter ran the full semantic validator over
    // those same bytes. Build only the executable frame representation here;
    // do not relink the generic diagnostic validator into the 256 KiB proof.
    frame_ops_.clear();
    frame_ops_.reserve(package_.frame.size());
    timeline_duration_ticks_ = 0u;
    for (const auto& parameter : package_.parameters) {
#if NW09_FORCE_STATEFUL_PACKAGE_MODEL
        if (parameter.type == "film_scene_v1") continue;
#endif
        if (parameter.name == "nw06.timeline.duration_ticks" &&
            parameter.value.size() == sizeof(std::uint32_t)) {
            std::memcpy(&timeline_duration_ticks_, parameter.value.data(),
                        sizeof(timeline_duration_ticks_));
            break;
        }
    }

    bool has_active_root_signature = false;
    std::uint32_t active_root_signature_id = 0u;
    std::uint32_t active_descriptor_resource = 0u;
    std::array<std::uint32_t, package::kMaxRootSignatureDwordCost>
        active_descriptor_resources{};
    std::array<bool, package::kMaxRootSignatureDwordCost>
        active_descriptor_valid{};
    std::array<bool, package::kMaxRootSignatureDwordCost>
        active_descriptor_is_srv{};
    present_resource_id_ = 0u;
    present_source_width_ = 0u;
    present_source_height_ = 0u;
    present_source_geometry_explicit_ = false;

    for (const auto& instruction : package_.frame) {
        FrameOp op{};
        const auto& operands = instruction.operands;
        if (instruction.opcode == "frame.set_root_signature" ||
            instruction.opcode == "frame.set_graphics_root_signature") {
            op.type = instruction.opcode == "frame.set_root_signature"
                          ? FrameOp::Type::SetRootSignature
                          : FrameOp::Type::SetGraphicsRootSignature;
            op.root_parameter = operands[0].u32;
            if (!has_active_root_signature ||
                active_root_signature_id != op.root_parameter) {
                active_descriptor_valid.fill(false);
                active_descriptor_is_srv.fill(false);
                active_descriptor_resource = 0u;
            }
            has_active_root_signature = true;
            active_root_signature_id = op.root_parameter;
        } else if (instruction.opcode == "frame.set_root_constants" ||
                   instruction.opcode == "frame.set_graphics_root_constants") {
            op.type = instruction.opcode == "frame.set_root_constants"
                          ? FrameOp::Type::SetRootConstants
                          : FrameOp::Type::SetGraphicsRootConstants;
            op.root_parameter = operands[0].u32;
            op.resource_a = operands[1].u32;
            op.constant_count = operands[2].u32;
            std::size_t byte_offset = 0u;
#if NW06_COMPILE_FRAME_PARAMETER_BINDINGS
            const std::string parameter_prefix =
                "nw06.params." + std::to_string(op.resource_a) + ".";
            const bool use_prefixed_parameters = std::any_of(
                package_.parameters.begin(), package_.parameters.end(),
                [&](const package::ParameterRecord& parameter) {
                    return parameter.name.rfind(parameter_prefix, 0u) == 0u;
                });
#endif
            for (const auto& parameter : package_.parameters) {
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
                if (package::IsRasterInitializationType(parameter.type) ||
                    package::IsRetainedDrawsType(parameter.type) ||
                    (package::IsRetainedGeometryRecipeType(parameter.type) ||
                     parameter.type == package::kRetainedPrototypeRecipeType || package::IsRetainedShellImageType(parameter.type) || parameter.type == package::kRetainedSpatialType)) continue;
#endif
#if NW09_FORCE_STATEFUL_PACKAGE_MODEL
                if (parameter.type == "film_scene_v1") continue;
#endif
#if NW06_COMPILE_FRAME_PARAMETER_BINDINGS
                if (use_prefixed_parameters &&
                    parameter.name.rfind(parameter_prefix, 0u) != 0u) {
                    continue;
                }
#endif
                std::uint8_t tick_kind = 0u;
                std::uint32_t declared_bytes = 0u;
                if (!TryParameterTickLayout(parameter, &tick_kind,
                                            &declared_bytes)) {
                    last_exit_ = ExitCode::PackageValidationFailed;
                    return false;
                }
                const std::size_t capacity =
                    static_cast<std::size_t>(op.constant_count) * 4u;
                if (byte_offset >= capacity) break;
                const std::size_t parameter_bytes =
                    std::min<std::size_t>(parameter.value.size(),
                                          capacity - byte_offset);
                if (parameter_bytes == 0u) break;
                if (parameter.name == "time" && parameter_bytes >= 4u &&
                    op.time_byte_offset < 0) {
                    op.time_byte_offset =
                        static_cast<std::int32_t>(byte_offset);
                    op.time_tick_kind = tick_kind;
                }
                if (parameter.name == "nw09.simulation_tick" &&
                    parameter_bytes >= 4u &&
                    op.simulation_tick_byte_offset < 0) {
                    op.simulation_tick_byte_offset =
                        static_cast<std::int32_t>(byte_offset);
                }
                if (parameter_bytes == declared_bytes &&
                    op.parameter_count <
                        package::kMaxRootSignatureDwordCost) {
                    const std::uint32_t entry = op.parameter_count++;
                    op.parameter_ids[entry] = parameter.parameter_id;
                    op.parameter_offsets[entry] =
                        static_cast<std::int32_t>(byte_offset);
                    op.parameter_tick_kinds[entry] = tick_kind;
                    op.parameter_sizes[entry] = declared_bytes;
                }
                std::memcpy(
                    reinterpret_cast<std::uint8_t*>(op.constants.data()) +
                        byte_offset,
                    parameter.value.data(), parameter_bytes);
                byte_offset += parameter_bytes;
            }
        } else if (instruction.opcode == "frame.set_descriptor_table" ||
                   instruction.opcode == "frame.set_graphics_descriptor_table") {
            op.type = instruction.opcode == "frame.set_descriptor_table"
                          ? FrameOp::Type::SetDescriptorTable
                          : FrameOp::Type::SetGraphicsDescriptorTable;
            op.root_parameter = operands[0].u32;
            op.resource_a = operands[2].u32;
            active_descriptor_resource = op.resource_a;
            if (op.root_parameter < active_descriptor_resources.size()) {
                active_descriptor_resources[op.root_parameter] = op.resource_a;
                active_descriptor_valid[op.root_parameter] = true;
            }
            const auto* root_record =
                has_active_root_signature
                    ? FindRootSignatureRecord(package_, active_root_signature_id)
                    : nullptr;
            const auto* binding =
                root_record == nullptr
                    ? nullptr
                    : FindRootBinding(*root_record, op.root_parameter);
            op.descriptor_is_srv =
                binding != nullptr && binding->usage == "srv";
            if (op.root_parameter < active_descriptor_is_srv.size()) {
                active_descriptor_is_srv[op.root_parameter] =
                    op.descriptor_is_srv;
            }
        } else if (instruction.opcode == "frame.barrier") {
            op.type = FrameOp::Type::Barrier;
            op.barrier_state = operands[0].u32;
            op.resource_a = operands[1].u32;
        } else if (instruction.opcode == "frame.dispatch") {
            op.type = FrameOp::Type::Dispatch;
            op.group_x = operands[0].u32;
            op.group_y = operands[1].u32;
            op.group_z = operands[2].u32;
            op.shader_id = operands[3].u32;
            op.descriptor_resource = active_descriptor_resource;
            for (std::size_t root = 0u;
                 root < active_descriptor_resources.size(); ++root) {
                if (!active_descriptor_valid[root]) continue;
                const std::uint32_t resource_id =
                    active_descriptor_resources[root];
                bool duplicate = false;
                for (std::uint32_t index = 0u;
                     index < op.descriptor_resource_count; ++index) {
                    if (op.descriptor_resources[index] == resource_id) {
                        duplicate = true;
                        break;
                    }
                }
                if (!duplicate &&
                    op.descriptor_resource_count <
                        op.descriptor_resources.size()) {
                    const std::uint32_t entry =
                        op.descriptor_resource_count++;
                    op.descriptor_resources[entry] = resource_id;
                    op.descriptor_resource_is_srv[entry] =
                        active_descriptor_is_srv[root];
                }
            }
        } else if (instruction.opcode == "frame.set_graphics_pipeline") {
            op.type = FrameOp::Type::SetGraphicsPipeline;
            op.shader_id = operands[0].u32;
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            graphics_shader = op.shader_id;
#endif
        } else if (instruction.opcode == "frame.set_indexed_mesh") {
            if (operands.size() != 2u || operands[0].type != package::OperandType::ResourceRef ||
                operands[1].type != package::OperandType::ResourceRef) return false;
            op.type = FrameOp::Type::SetIndexedMesh;
            op.resource_a = operands[0].u32;
            op.resource_b = operands[1].u32;
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            indexed_vertices = op.resource_a;
            indexed_indices = op.resource_b;
#endif
        } else if (instruction.opcode == "frame.set_viewport_scissor") {
            op.type = FrameOp::Type::SetViewportScissor;
            op.viewport_x = operands[0].u32;
            op.viewport_y = operands[1].u32;
            op.viewport_width = operands[2].u32;
            op.viewport_height = operands[3].u32;
        } else if (instruction.opcode == "frame.set_render_targets") {
            op.type = FrameOp::Type::SetRenderTargets;
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            indexed_vertices = indexed_indices = 0u;
#endif
            op.color_resource = operands[0].u32;
            op.depth_resource = operands[1].u32;
        } else if (instruction.opcode == "frame.execute_indirect") {
            op.type = FrameOp::Type::ExecuteIndirect;
            op.resource_a = operands[0].u32;
            op.max_draw_count = operands[1].u32;
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            if (!bind_raster_part(op) || !bind_retained_draw(op)) return false;
#endif
        } else if (instruction.opcode == "frame.copy_buffer") {
            op.type = FrameOp::Type::CopyBuffer;
            op.resource_a = operands[0].u32;
            op.resource_b = operands[1].u32;
            op.byte_count = operands[2].u64;
        } else if (instruction.opcode == "frame.set_timeline") {
            op.type = FrameOp::Type::SetTimeline;
            op.parameter_id = operands[0].u32;
            op.tick_value = operands[1].u64;
        } else if (instruction.opcode == "frame.present") {
            op.type = FrameOp::Type::Present;
            op.resource_a = operands[0].u32;
            const package::ResourceDescriptor* present_resource =
                FindPackageResource(package_, op.resource_a);
            if (present_resource == nullptr) {
                last_exit_ = ExitCode::PackageValidationFailed;
                return false;
            }
            const std::uint64_t pixel_count =
                present_resource->size_bytes / 16u;
            const PresentSourceGeometry geometry =
                SelectPresentSourceGeometry(package_, pixel_count);
            present_source_width_ = geometry.width;
            present_source_height_ = geometry.height;
            present_source_geometry_explicit_ = geometry.explicit_geometry;
            present_resource_id_ = op.resource_a;
        } else {
            last_exit_ = ExitCode::PackageValidationFailed;
            return false;
        }
        op.instruction_index =
            static_cast<std::uint32_t>(frame_ops_.size());
        frame_ops_.push_back(std::move(op));
    }
    return true;
#else
    auto& cues = platform_->cues;
    cues.clear();
    auto invalid_cue = [&](const char* reason) {
        Fail(ExitCode::PackageValidationFailed, "package_validation",
             "invalid_frame_cue_schedule", "frame.select_cue", "complete independent cue ranges",
             reason, "frame_plan", "invalid composition frame schedule");
        return false;
    };
    bool cue_present = false;
    frame_ops_.clear();
    last_frame_order_.clear();
    frame_ops_.reserve(package_.frame.size());
    last_frame_order_.reserve(package_.frame.size());
    timeline_duration_ticks_ = 0u;
    for (const auto& parameter : package_.parameters) {
                if (parameter.type == "film_scene_v1") continue;
        if (parameter.name == "nw06.timeline.duration_ticks" &&
            parameter.type == "uint" && parameter.component_count == 1u &&
            parameter.value.size() == sizeof(std::uint32_t)) {
            std::uint32_t duration_ticks = 0u;
            std::memcpy(&duration_ticks, parameter.value.data(),
                        sizeof(duration_ticks));
            timeline_duration_ticks_ = duration_ticks;
            break;
        }
    }
    // A timeline selection is only effective if a later root-constant
    // instruction can consume it. Track unresolved selections in frame order.
    std::set<std::uint32_t> pending_timeline_parameters;
    bool has_active_root_signature = false;
    std::uint32_t active_root_signature_id = 0u;
    std::uint32_t active_descriptor_resource = 0u;
    std::array<std::uint32_t, package::kMaxRootSignatureDwordCost>
        active_descriptor_resources{};
    std::array<bool, package::kMaxRootSignatureDwordCost>
        active_descriptor_valid{};
    std::array<bool, package::kMaxRootSignatureDwordCost>
        active_descriptor_is_srv{};
    present_resource_id_ = 0u;
    present_source_width_ = 0u;
    present_source_height_ = 0u;
    present_source_geometry_explicit_ = false;
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    history_loop_ticks_ = 0u;
    for (const auto& parameter : package_.parameters) {
                if (parameter.type == "film_scene_v1") continue;
        if ((parameter.name == "nw09.loop_ticks" ||
             parameter.name == "nw09_loop_ticks") &&
            parameter.type == "uint" &&
            parameter.value.size() == sizeof(std::uint32_t)) {
            std::uint32_t loop_ticks = 0u;
            std::memcpy(&loop_ticks, parameter.value.data(),
                        sizeof(loop_ticks));
            history_loop_ticks_ = loop_ticks;
            break;
        }
    }
#endif
    for (const auto& instruction : package_.frame) {
        const auto wire_index = static_cast<std::uint32_t>(&instruction - package_.frame.data());
        if (instruction.opcode == "frame.select_cue") {
            const auto& args = instruction.operands;
            if (args.size() != 3u || !std::all_of(args.begin(), args.end(),
                    [](const auto& arg){ return arg.type == package::OperandType::U32; }))
                return invalid_cue("expected three uint32 bounds");
            const auto begin = args[0].u32, end = args[1].u32, local = args[2].u32;
            if ((cues.empty() ? (wire_index != 0u || begin != 0u)
                              : (!cue_present || begin != cues.back().end)) ||
                !pending_timeline_parameters.empty() || !package_.history.empty() ||
                begin >= end || end - begin - 1u > UINT32_MAX - local)
                return invalid_cue("invalid boundary, previous block, History or local clock range");
            if (!cues.empty()) cues.back().past = frame_ops_.size();
            cues.push_back({begin, end, local, frame_ops_.size(), frame_ops_.size()});
            has_active_root_signature = false;
            active_descriptor_resource = 0u;
            active_descriptor_valid.fill(false);
            active_descriptor_is_srv.fill(false);
            cue_present = false;
            last_frame_order_.push_back(instruction.opcode);
            continue;
        }
        if (!cues.empty() && cue_present) return invalid_cue("commands after cue presentation");
        if (instruction.opcode == "frame.global_clock") {
            if (cues.empty() || !instruction.operands.empty() || cues.back().global_clock_op != UINT32_MAX ||
                package_.frame.size() - wire_index <= 2u ||
                package_.frame[wire_index + 1u].opcode != "frame.set_root_signature" ||
                package_.frame[wire_index + 2u].opcode != "frame.set_root_constants")
                return invalid_cue("global clock must precede the compositor root and constants once");
            cues.back().global_clock_op = wire_index + 1u;
            last_frame_order_.push_back(instruction.opcode);
            continue;
        }
        bool known = true;
        FrameOp::Type type = FrameOp::Type::Present;
        if (instruction.opcode == "frame.set_root_signature") {
            type = FrameOp::Type::SetRootSignature;
        } else if (instruction.opcode == "frame.set_root_constants") {
            type = FrameOp::Type::SetRootConstants;
        } else if (instruction.opcode == "frame.set_descriptor_table") {
            type = FrameOp::Type::SetDescriptorTable;
        } else if (NW06_IF_RASTER(instruction.opcode == "frame.set_graphics_root_signature")) {
            type = FrameOp::Type::SetGraphicsRootSignature;
        } else if (NW06_IF_RASTER(instruction.opcode == "frame.set_graphics_root_constants")) {
            type = FrameOp::Type::SetGraphicsRootConstants;
        } else if (NW06_IF_RASTER(instruction.opcode == "frame.set_graphics_descriptor_table")) {
            type = FrameOp::Type::SetGraphicsDescriptorTable;
        } else if (NW06_IF_RASTER(instruction.opcode == "frame.set_graphics_pipeline")) {
            type = FrameOp::Type::SetGraphicsPipeline;
        } else if (NW06_IF_RASTER(instruction.opcode == "frame.set_indexed_mesh")) {
            type = FrameOp::Type::SetIndexedMesh;
        } else if (NW06_IF_RASTER(instruction.opcode == "frame.set_viewport_scissor")) {
            type = FrameOp::Type::SetViewportScissor;
        } else if (NW06_IF_RASTER(instruction.opcode == "frame.set_render_targets")) {
            type = FrameOp::Type::SetRenderTargets;
        } else if (NW06_IF_RASTER(instruction.opcode == "frame.execute_indirect")) {
            type = FrameOp::Type::ExecuteIndirect;
        } else if (instruction.opcode == "frame.barrier") {
            type = FrameOp::Type::Barrier;
        } else if (instruction.opcode == "frame.dispatch") {
            type = FrameOp::Type::Dispatch;
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        } else if (instruction.opcode == "frame.simulation_step") {
            type = FrameOp::Type::SimulationStep;
#endif
        } else if (instruction.opcode == "frame.draw") {
            type = FrameOp::Type::Draw;
        } else if (instruction.opcode == "frame.copy_buffer") {
            type = FrameOp::Type::CopyBuffer;
        } else if (instruction.opcode == "frame.set_timeline") {
            type = FrameOp::Type::SetTimeline;
        } else if (instruction.opcode == "frame.present") {
            type = FrameOp::Type::Present;
        } else {
            known = false;
        }
        if (!known) {
            Fail(ExitCode::PackageValidationFailed, "package_validation",
                 "package_instruction_unsupported_by_player", "opcode",
                 "documented frame opcode", instruction.opcode, "frame_plan",
                 "frame instruction is not supported by the minimal player");
            return false;
        }
        FrameOp op{};
        op.type = type;
        op.opcode = instruction.opcode;
        if (type == FrameOp::Type::SetRootSignature ||
            NW06_IF_RASTER(type == FrameOp::Type::SetGraphicsRootSignature)) {
            if (instruction.operands.size() != 1u) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_operand_count", "operand_count", "1",
                     std::to_string(instruction.operands.size()), "frame_plan",
                     "frame.set_root_signature operand count is invalid");
                return false;
            }
            op.root_parameter = instruction.operands[0].u32;
            if (instruction.operands[0].type !=
                package::OperandType::RootSignatureRef) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_operand", "operand_type",
                     "root_signature_ref",
                     std::string(
                         package::ToString(instruction.operands[0].type)),
                     "frame_plan",
                     "frame.set_root_signature operand type is invalid");
                return false;
            }
            if (FindRootSignatureRecord(package_, op.root_parameter) ==
                nullptr) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_reference", "root_signature_id",
                     std::to_string(op.root_parameter), "missing",
                     "frame_plan",
                     "frame.set_root_signature references a missing root "
                     "signature");
                return false;
            }
            if (!has_active_root_signature ||
                active_root_signature_id != op.root_parameter) {
                active_descriptor_valid.fill(false);
                active_descriptor_is_srv.fill(false);
                active_descriptor_resource = 0u;
            }
            has_active_root_signature = true;
            active_root_signature_id = op.root_parameter;
        } else if (type == FrameOp::Type::SetRootConstants ||
                   NW06_IF_RASTER(type == FrameOp::Type::SetGraphicsRootConstants)) {
            if (instruction.operands.size() != 3u) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_operand_count", "operand_count", "3",
                     std::to_string(instruction.operands.size()), "frame_plan",
                     "frame.set_root_constants operand count is invalid");
                return false;
            }
            op.root_parameter = instruction.operands[0].u32;
            op.resource_a = instruction.operands[1].u32;
            op.constant_count = instruction.operands[2].u32;
            if (instruction.operands[0].type != package::OperandType::U32 ||
                instruction.operands[1].type !=
                    package::OperandType::ResourceRef ||
                instruction.operands[2].type != package::OperandType::U32) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_operand", "operand_types",
                     "u32,resource_ref,u32", "invalid", "frame_plan",
                     "frame.set_root_constants operand types are invalid");
                return false;
            }
            const package::RootSignatureRecord* root_record =
                has_active_root_signature
                    ? FindRootSignatureRecord(package_,
                                              active_root_signature_id)
                    : nullptr;
            const package::RootBinding* binding =
                root_record == nullptr
                    ? nullptr
                    : FindRootBinding(*root_record, op.root_parameter);
            if (binding == nullptr || binding->usage != "cbv") {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_root_constant_target",
                     "root_parameter", std::to_string(op.root_parameter),
                     binding == nullptr ? "not a root-constant parameter"
                                        : binding->usage,
                     "frame_plan",
                     "frame.set_root_constants must target the active root "
                     "signature's root-constant parameter");
                return false;
            }
            const package::ResourceDescriptor* constants_resource =
                FindPackageResource(package_, op.resource_a);
            if (constants_resource == nullptr ||
                constants_resource->usage != "cbv" ||
                constants_resource->binding_slot != binding->slot ||
                constants_resource->binding_space != binding->space) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_root_constant_resource", "resource_ref",
                     std::to_string(op.resource_a),
                     constants_resource == nullptr
                         ? "missing"
                         : constants_resource->name,
                     "frame_plan",
                     "frame.set_root_constants references a resource that "
                     "does not match the active root signature binding");
                return false;
            }
            std::uint32_t parameter_type = 0xFFFFFFFFu;
            std::uint32_t allowed_dwords = 0u;
            if (!ReadRootSignatureParameterType(*root_record, op.root_parameter,
                                                &parameter_type,
                                                &allowed_dwords) ||
                parameter_type != 1u) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_root_constant_signature", "root_parameter",
                     std::to_string(op.root_parameter),
                     "not a 32-bit constants root parameter", "frame_plan",
                     "active root signature does not declare a 32-bit "
                     "constants parameter at this index");
                return false;
            }
            if (op.constant_count > allowed_dwords ||
                op.constant_count > package::kMaxRootSignatureDwordCost) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_root_constant_bound", "constant_count",
                     std::to_string(allowed_dwords),
                     std::to_string(op.constant_count), "frame_plan",
                     "frame.set_root_constants exceeds the active root "
                     "signature's 32-bit constants width");
                return false;
            }
            // Pack immutable parameter values into the bounded root-constant
            // block.  This is done once during initialization, never per frame.
            std::size_t byte_offset = 0u;
#if NW06_COMPILE_FRAME_PARAMETER_BINDINGS
            const std::string parameter_prefix =
                "nw06.params." + std::to_string(op.resource_a) + ".";
            const bool use_prefixed_parameters = std::any_of(
                package_.parameters.begin(), package_.parameters.end(),
                [&](const package::ParameterRecord& parameter) {
                    return parameter.name.rfind(parameter_prefix, 0u) == 0u;
                });
#endif
            for (const auto& parameter : package_.parameters) {
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
                if (package::IsRasterInitializationType(parameter.type) ||
                    package::IsRetainedDrawsType(parameter.type) ||
                    (package::IsRetainedGeometryRecipeType(parameter.type) ||
                     parameter.type == package::kRetainedPrototypeRecipeType || package::IsRetainedShellImageType(parameter.type) || parameter.type == package::kRetainedSpatialType)) continue;
#endif
                if (parameter.type == "film_scene_v1" || parameter.type == "film_overlay_v1") continue;
#if NW06_COMPILE_FRAME_PARAMETER_BINDINGS
                if (use_prefixed_parameters &&
                    parameter.name.rfind(parameter_prefix, 0u) != 0u) {
                    continue;
                }
#endif
                std::uint8_t tick_kind = 0u;
                std::uint32_t declared_bytes = 0u;
                if (!TryParameterTickLayout(parameter, &tick_kind,
                                            &declared_bytes)) {
                    Fail(ExitCode::PackageValidationFailed,
                         "package_validation",
                         "package_parameter_type_unsupported", "parameter_type",
                         "float|float2|float3|float4|uint|int",
                         parameter.type.empty() ? "unavailable"
                                                : parameter.type,
                         "frame_plan",
                         "parameter type/width is not representable by the "
                         "bounded root-constant timeline update");
                    return false;
                }
                const std::size_t parameter_bytes =
                    std::min<std::size_t>(
                        parameter.value.size(),
                        static_cast<std::size_t>(op.constant_count) * 4u -
                            byte_offset);
                if (parameter_bytes == 0u) break;
                if (parameter.name == "time" && parameter_bytes >= 4u &&
                    op.time_byte_offset < 0) {
                    op.time_byte_offset =
                        static_cast<std::int32_t>(byte_offset);
                    op.time_tick_kind = tick_kind;
                }
                if (parameter.name == "nw09.simulation_tick" &&
                    parameter_bytes >= 4u &&
                    op.simulation_tick_byte_offset < 0) {
                    op.simulation_tick_byte_offset =
                        static_cast<std::int32_t>(byte_offset);
                }
                const bool full_parameter_fits =
                    parameter_bytes == declared_bytes;
                if (full_parameter_fits &&
                    op.parameter_count <
                        package::kMaxRootSignatureDwordCost) {
                    const std::uint32_t entry = op.parameter_count++;
                    op.parameter_ids[entry] = parameter.parameter_id;
                    op.parameter_offsets[entry] =
                        static_cast<std::int32_t>(byte_offset);
                    op.parameter_tick_kinds[entry] = tick_kind;
                    op.parameter_sizes[entry] = declared_bytes;
                    pending_timeline_parameters.erase(
                        parameter.parameter_id);
                }
                std::memcpy(
                    reinterpret_cast<std::uint8_t*>(op.constants.data()) +
                        byte_offset,
                    parameter.value.data(), parameter_bytes);
                byte_offset += parameter_bytes;
                if (byte_offset >=
                    static_cast<std::size_t>(op.constant_count) * 4u) {
                    break;
                }
            }
        } else if (type == FrameOp::Type::SetDescriptorTable ||
                   NW06_IF_RASTER(type == FrameOp::Type::SetGraphicsDescriptorTable)) {
            if (instruction.operands.size() != 3u) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_operand_count", "operand_count", "3",
                     std::to_string(instruction.operands.size()), "frame_plan",
                     "frame.set_descriptor_table operand count is invalid");
                return false;
            }
            op.root_parameter = instruction.operands[0].u32;
            op.heap_name = instruction.operands[1].string_value;
            op.resource_a = instruction.operands[2].u32;
            active_descriptor_resource = op.resource_a;
            if (op.root_parameter < active_descriptor_resources.size()) {
                active_descriptor_resources[op.root_parameter] = op.resource_a;
                active_descriptor_valid[op.root_parameter] = true;
            }
            const package::ResourceDescriptor* resource =
                FindPackageResource(package_, op.resource_a);
            if (resource == nullptr) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_reference",
                     "descriptor_table_resource",
                     std::to_string(op.resource_a), "missing", "frame_plan",
                     "frame.set_descriptor_table references a missing resource");
                return false;
            }
            const bool sampler_table = op.heap_name == "sampler";
            if (!sampler_table && op.heap_name != "cbv_srv_uav") {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_descriptor_heap", "heap_name",
                     "cbv_srv_uav|sampler",
                     op.heap_name.empty() ? "unavailable" : op.heap_name,
                     "frame_plan",
                     "frame.set_descriptor_table names an unsupported heap");
                return false;
            }
            const bool descriptor_available =
                sampler_table
                    ? resource->usage == "sampler"
                    : ResourceNeedsCbvSrvUavDescriptor(package_, *resource);
            if (!descriptor_available) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_descriptor_target",
                     "descriptor_table_resource", resource->name,
                     "no descriptor in " + op.heap_name, "frame_plan",
                     "frame.set_descriptor_table targets a resource without a "
                     "compatible descriptor");
                return false;
            }
            const package::RootSignatureRecord* root_record =
                has_active_root_signature
                    ? FindRootSignatureRecord(package_,
                                              active_root_signature_id)
                    : nullptr;
            const package::RootBinding* binding =
                root_record == nullptr
                    ? nullptr
                    : FindRootBinding(*root_record, op.root_parameter);
            const bool binding_usage_matches =
                binding != nullptr &&
                (sampler_table ? binding->usage == "sampler"
                               : binding->usage == "uav" ||
                                     binding->usage == "srv");
            if (!binding_usage_matches || binding->slot != resource->binding_slot ||
                binding->space != resource->binding_space) {
                bool allow_nw06_combined_binding = false;
#if NW06_COMPILE_COMBINED_BINDINGS
                const bool nw06_family =
                    root_record != nullptr &&
                    (root_record->family.rfind("compute.nw06.", 0u) == 0u ||
                     root_record->family.rfind("graphics.nw06.", 0u) == 0u);
                const bool combined_compatible =
                    binding != nullptr &&
                    ((resource->usage == "uav_srv" &&
                      (binding->usage == "uav" ||
                       binding->usage == "srv")) ||
                     (resource->usage == "rtv_srv" &&
                      (binding->usage == "rtv" || binding->usage == "srv")) ||
                     (resource->usage == "dsv_srv" && binding->usage == "srv"));
                allow_nw06_combined_binding = nw06_family && combined_compatible;
#endif
                if (!allow_nw06_combined_binding) {
                    Fail(ExitCode::PackageValidationFailed, "package_validation",
                         "package_descriptor_table_binding", "root_parameter",
                         std::to_string(op.root_parameter),
                         binding == nullptr ? "missing root binding"
                                            : binding->usage + ":" +
                                                  std::to_string(binding->slot) +
                                                  ":" +
                                                  std::to_string(binding->space),
                         "frame_plan",
                         "frame.set_descriptor_table does not match the active "
                         "root signature binding");
                    return false;
                }
            }
            op.descriptor_is_srv =
                binding != nullptr && binding->usage == "srv";
            if (op.root_parameter < active_descriptor_is_srv.size()) {
                active_descriptor_is_srv[op.root_parameter] =
                    op.descriptor_is_srv;
            }
        } else if (type == FrameOp::Type::Barrier) {
            if (instruction.operands.size() != 2u) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_operand_count", "operand_count", "2",
                     std::to_string(instruction.operands.size()), "frame_plan",
                     "frame.barrier operand count is invalid");
                return false;
            }
            op.barrier_state = instruction.operands[0].u32;
            op.resource_a = instruction.operands[1].u32;
            if (!IsKnownBarrierStateCode(op.barrier_state)) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_barrier_state", "barrier_state",
                     "0..12", std::to_string(op.barrier_state), "frame_plan",
                     "frame.barrier uses an unknown resource-state code");
                return false;
            }
            const package::ResourceDescriptor* resource =
                FindPackageResource(package_, op.resource_a);
            if (resource == nullptr) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_reference", "barrier_resource",
                     std::to_string(op.resource_a), "missing", "frame_plan",
                     "frame.barrier references a missing resource");
                return false;
            }
            std::string compatibility_detail;
            if (!BarrierStateCodeCompatibleWithUsage(
                    op.barrier_state, resource->usage,
                    &compatibility_detail)) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_barrier_usage", "resource_usage",
                     resource->usage, compatibility_detail, "frame_plan",
                     "frame.barrier state is incompatible with the target "
                     "resource heap/usage");
                return false;
            }
        } else if (type == FrameOp::Type::Dispatch) {
            if (instruction.operands.size() != 4u) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_operand_count", "operand_count", "4",
                     std::to_string(instruction.operands.size()), "frame_plan",
                     "frame.dispatch operand count is invalid");
                return false;
            }
            op.group_x = instruction.operands[0].u32;
            op.group_y = instruction.operands[1].u32;
            op.group_z = instruction.operands[2].u32;
            op.shader_id = instruction.operands[3].u32;
            op.descriptor_resource = active_descriptor_resource;
            for (std::size_t root = 0u;
                 root < active_descriptor_resources.size(); ++root) {
                if (!active_descriptor_valid[root]) continue;
                const std::uint32_t resource_id =
                    active_descriptor_resources[root];
                bool duplicate = false;
                for (std::uint32_t index = 0u;
                     index < op.descriptor_resource_count; ++index) {
                    if (op.descriptor_resources[index] == resource_id) {
                        duplicate = true;
                        break;
                    }
                }
                if (!duplicate && op.descriptor_resource_count <
                                      op.descriptor_resources.size()) {
                    const std::uint32_t entry =
                        op.descriptor_resource_count++;
                    op.descriptor_resources[entry] = resource_id;
                    op.descriptor_resource_is_srv[entry] =
                        active_descriptor_valid[root] &&
                        active_descriptor_is_srv[root];
                }
            }
            if (instruction.operands[0].type != package::OperandType::U32 ||
                instruction.operands[1].type != package::OperandType::U32 ||
                instruction.operands[2].type != package::OperandType::U32 ||
                instruction.operands[3].type !=
                    package::OperandType::ShaderRef) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_operand", "operand_types",
                     "u32,u32,u32,shader_ref", "invalid", "frame_plan",
                     "frame.dispatch operand types are invalid");
                return false;
            }
            if (op.group_x == 0u || op.group_y == 0u || op.group_z == 0u ||
                op.group_x > 65535u || op.group_y > 65535u ||
                op.group_z > 65535u) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_dispatch_bounds", "dispatch_groups",
                     "1..65535",
                     std::to_string(op.group_x) + "x" +
                         std::to_string(op.group_y) + "x" +
                         std::to_string(op.group_z),
                     "frame_plan",
                     "frame.dispatch group dimensions are out of bounds");
                return false;
            }
            const package::ShaderRecord* dispatch_shader = nullptr;
            for (const auto& candidate : package_.shaders) {
                if (candidate.shader_id == op.shader_id) {
                    dispatch_shader = &candidate;
                    break;
                }
            }
            if (dispatch_shader == nullptr) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_reference", "shader_id",
                     std::to_string(op.shader_id), "missing", "frame_plan",
                     "frame.dispatch references a missing shader");
                return false;
            }
            if (!has_active_root_signature ||
                dispatch_shader->root_signature_id !=
                    active_root_signature_id) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_root_signature", "root_signature_id",
                     std::to_string(dispatch_shader->root_signature_id),
                     has_active_root_signature
                         ? std::to_string(active_root_signature_id)
                         : "no active frame.set_root_signature",
                     "frame_plan",
                     "frame.dispatch shader does not match the active root "
                     "signature");
                return false;
            }
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        } else if (type == FrameOp::Type::SimulationStep) {
            if (instruction.operands.size() != 5u) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_operand_count", "operand_count", "5",
                     std::to_string(instruction.operands.size()), "frame_plan",
                     "frame.simulation_step operand count is invalid");
                return false;
            }
            if (instruction.operands[0].type != package::OperandType::U32 ||
                instruction.operands[1].type != package::OperandType::U32 ||
                instruction.operands[2].type != package::OperandType::U32 ||
                instruction.operands[3].type !=
                    package::OperandType::ShaderRef ||
                instruction.operands[4].type != package::OperandType::U32) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_operand", "operand_types",
                     "u32,u32,u32,shader_ref,u32", "invalid", "frame_plan",
                     "frame.simulation_step operand types are invalid");
                return false;
            }
            op.group_x = instruction.operands[0].u32;
            op.group_y = instruction.operands[1].u32;
            op.group_z = instruction.operands[2].u32;
            op.shader_id = instruction.operands[3].u32;
            op.history_state_id = instruction.operands[4].u32;
            if (op.group_x == 0u || op.group_y == 0u || op.group_z == 0u ||
                op.group_x > 65535u || op.group_y > 65535u ||
                op.group_z > 65535u) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_dispatch_bounds", "dispatch_groups",
                     "1..65535",
                     std::to_string(op.group_x) + "x" +
                         std::to_string(op.group_y) + "x" +
                         std::to_string(op.group_z),
                     "frame_plan",
                     "frame.simulation_step group dimensions are out of "
                     "bounds");
                return false;
            }
            bool state_found = false;
            for (const auto& history : package_.history) {
                if (history.state_id == op.history_state_id) {
                    state_found = true;
                    break;
                }
            }
            if (!state_found) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_reference", "history_state_id",
                     std::to_string(op.history_state_id), "missing",
                     "frame_plan",
                     "frame.simulation_step references a missing History "
                     "state");
                return false;
            }
            const package::ShaderRecord* step_shader = nullptr;
            for (const auto& candidate : package_.shaders) {
                if (candidate.shader_id == op.shader_id) {
                    step_shader = &candidate;
                    break;
                }
            }
            if (step_shader == nullptr || !has_active_root_signature ||
                step_shader->root_signature_id != active_root_signature_id) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_root_signature", "shader_id",
                     std::to_string(op.shader_id), "matching active root",
                     "frame_plan",
                     "frame.simulation_step shader does not match the active "
                     "root signature");
                return false;
            }
            op.descriptor_resource = active_descriptor_resource;
            for (std::size_t root = 0u;
                 root < active_descriptor_resources.size(); ++root) {
                if (!active_descriptor_valid[root]) continue;
                const std::uint32_t resource_id =
                    active_descriptor_resources[root];
                bool duplicate = false;
                for (std::uint32_t index = 0u;
                     index < op.descriptor_resource_count; ++index) {
                    if (op.descriptor_resources[index] == resource_id) {
                        duplicate = true;
                        break;
                    }
                }
                if (!duplicate && op.descriptor_resource_count <
                                      op.descriptor_resources.size()) {
                    const std::uint32_t entry =
                        op.descriptor_resource_count++;
                    op.descriptor_resources[entry] = resource_id;
                    op.descriptor_resource_is_srv[entry] =
                        active_descriptor_is_srv[root];
                }
            }
#endif
        } else if (NW06_IF_RASTER(type == FrameOp::Type::SetGraphicsPipeline)) {
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            if (instruction.operands.size() != 1u ||
                instruction.operands[0].type !=
                    package::OperandType::ShaderRef) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_operand", "operand_type",
                     "shader_ref", "invalid", "frame_plan",
                     "frame.set_graphics_pipeline operand is invalid");
                return false;
            }
            op.shader_id = instruction.operands[0].u32;
            graphics_shader = op.shader_id;
            const package::ShaderRecord* shader = nullptr;
            for (const auto& candidate : package_.shaders) {
                if (candidate.shader_id == op.shader_id) {
                    shader = &candidate;
                    break;
                }
            }
            if (shader == nullptr || shader->target != "vs_6_0") {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_graphics_pipeline_target", "shader",
                     "vs_6_0 vertex shader",
                     shader == nullptr ? "missing" : shader->target,
                     "frame_plan",
                     "frame.set_graphics_pipeline requires a vertex shader");
                return false;
            }
#endif
        } else if (NW06_IF_RASTER(type == FrameOp::Type::SetIndexedMesh)) {
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            if (instruction.operands.size() != 2u ||
                instruction.operands[0].type != package::OperandType::ResourceRef ||
                instruction.operands[1].type != package::OperandType::ResourceRef) return false;
            op.resource_a = instruction.operands[0].u32;
            op.resource_b = instruction.operands[1].u32;
            indexed_vertices = op.resource_a;
            indexed_indices = op.resource_b;
            const auto* vertices = FindPackageResource(package_, op.resource_a);
            const auto* indices = FindPackageResource(package_, op.resource_b);
            if (vertices == nullptr || indices == nullptr || vertices == indices ||
                vertices->kind != "buffer" || indices->kind != "buffer" ||
                vertices->format != "DXGI_FORMAT_R32G32B32A32_FLOAT" ||
                indices->format != "DXGI_FORMAT_R32_UINT" ||
                vertices->size_bytes < 96u || vertices->size_bytes % 32u != 0u ||
                indices->size_bytes < 12u || indices->size_bytes % 12u != 0u) {
                Fail(ExitCode::PackageValidationFailed, "package_validation", "package_indexed_mesh",
                     "mesh", "32-byte vertices and uint32 triangles", "invalid", "frame_plan",
                     "explicit indexed mesh violates its checked ABI");
                return false;
            }
#endif
        } else if (NW06_IF_RASTER(type == FrameOp::Type::SetViewportScissor)) {
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            if (instruction.operands.size() != 4u || !std::all_of(
                    instruction.operands.begin(), instruction.operands.end(),
                    [](const auto& operand) { return operand.type == package::OperandType::U32; })) return false;
            op.viewport_x = instruction.operands[0].u32;
            op.viewport_y = instruction.operands[1].u32;
            op.viewport_width = instruction.operands[2].u32;
            op.viewport_height = instruction.operands[3].u32;
#endif
        } else if (NW06_IF_RASTER(type == FrameOp::Type::SetRenderTargets)) {
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            indexed_vertices = indexed_indices = 0u;
            if (instruction.operands.size() != 2u ||
                instruction.operands[0].type !=
                    package::OperandType::ResourceRef ||
                instruction.operands[1].type !=
                    package::OperandType::ResourceRef) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_operand", "operands",
                     "resource_ref,resource_ref", "invalid", "frame_plan",
                     "frame.set_render_targets operands are invalid");
                return false;
            }
            op.color_resource = instruction.operands[0].u32;
            op.depth_resource = instruction.operands[1].u32;
            const package::ResourceDescriptor* color =
                FindPackageResource(package_, op.color_resource);
            const package::ResourceDescriptor* depth =
                FindPackageResource(package_, op.depth_resource);
            if (color == nullptr || depth == nullptr ||
                (color->usage != "rtv" && color->usage != "rtv_srv") ||
                (depth->usage != "dsv" && depth->usage != "dsv_srv")) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_render_targets", "render_targets",
                     "RTV texture and DSV texture", "invalid", "frame_plan",
                     "frame.set_render_targets targets are invalid");
                return false;
            }
#endif
        } else if (NW06_IF_RASTER(type == FrameOp::Type::ExecuteIndirect)) {
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            if (instruction.operands.size() != 2u ||
                instruction.operands[0].type !=
                    package::OperandType::ResourceRef ||
                instruction.operands[1].type != package::OperandType::U32) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_operand", "operands",
                     "resource_ref,u32", "invalid", "frame_plan",
                     "frame.execute_indirect operands are invalid");
                return false;
            }
            op.resource_a = instruction.operands[0].u32;
            op.max_draw_count = instruction.operands[1].u32;
            if (!bind_raster_part(op) || !bind_retained_draw(op)) return false;
            const package::ResourceDescriptor* args =
                FindPackageResource(package_, op.resource_a);
            if (args == nullptr || args->kind != "buffer" ||
                args->size_bytes < 20u || op.max_draw_count == 0u) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_indirect_draw", "arguments",
                     "DRAW_INDEXED_INSTANCED buffer", "invalid", "frame_plan",
                     "frame.execute_indirect has no valid argument buffer");
                return false;
            }
#endif
        } else if (type == FrameOp::Type::Draw) {
            Fail(ExitCode::PipelineStateCreationFailed, "pipeline",
                 "frame_draw_requires_raster_pipeline", "pipeline",
                 "no package raster pipeline", "frame.draw", "frame_plan",
                 "the minimal NW-04 player only realizes package compute "
                 "pipelines; frame.draw requires a later raster task");
            return false;
        } else if (type == FrameOp::Type::CopyBuffer) {
            if (instruction.operands.size() != 3u) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_operand_count", "operand_count", "3",
                     std::to_string(instruction.operands.size()), "frame_plan",
                     "frame.copy_buffer operand count is invalid");
                return false;
            }
            op.resource_a = instruction.operands[0].u32;
            op.resource_b = instruction.operands[1].u32;
            op.byte_count = instruction.operands[2].u64;
            if (instruction.operands[0].type !=
                    package::OperandType::ResourceRef ||
                instruction.operands[1].type !=
                    package::OperandType::ResourceRef ||
                instruction.operands[2].type != package::OperandType::U64) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_operand", "operand_types",
                     "resource_ref,resource_ref,u64", "invalid", "frame_plan",
                     "frame.copy_buffer operand types are invalid");
                return false;
            }
            const package::ResourceDescriptor* copy_source =
                FindPackageResource(package_, op.resource_a);
            const package::ResourceDescriptor* copy_destination =
                FindPackageResource(package_, op.resource_b);
            if (copy_source == nullptr || copy_destination == nullptr) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_reference", "copy_resource",
                     std::to_string(op.resource_a) + "->" +
                         std::to_string(op.resource_b),
                     copy_source == nullptr ? "source missing"
                                            : "destination missing",
                     "frame_plan",
                     "frame.copy_buffer references a missing resource");
                return false;
            }
            if (copy_source == copy_destination) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_copy_self", "copy_resources",
                     "distinct source and destination",
                     std::to_string(op.resource_a), "frame_plan",
                     "frame.copy_buffer must not copy a resource onto itself");
                return false;
            }
            if (copy_source->kind != "buffer" ||
                copy_destination->kind != "buffer") {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_copy_kind", "resource_kind", "buffer",
                     "source=" + copy_source->kind +
                         " destination=" + copy_destination->kind,
                     "frame_plan",
                     "frame.copy_buffer only supports buffer resources");
                return false;
            }
            if (copy_source->usage == "readback") {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_copy_readback_source",
                     "source_usage", "writable or shader-visible resource",
                     "readback", "frame_plan",
                     "readback-heap resources may only be copy destinations");
                return false;
            }
            const std::uint64_t maximum_copy =
                std::min(copy_source->size_bytes,
                         copy_destination->size_bytes);
            if (op.byte_count == 0u || op.byte_count % 4u != 0u ||
                op.byte_count > maximum_copy) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_copy_bounds", "byte_count",
                     "1.." + std::to_string(maximum_copy) + " (multiple of 4)",
                     std::to_string(op.byte_count), "frame_plan",
                     "frame.copy_buffer byte count exceeds the smaller "
                     "resource or is not DWORD aligned");
                return false;
            }
        } else if (type == FrameOp::Type::SetTimeline) {
            if (instruction.operands.size() != 2u) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_operand_count", "operand_count", "2",
                     std::to_string(instruction.operands.size()), "frame_plan",
                     "frame.set_timeline operand count is invalid");
                return false;
            }
            op.parameter_id = instruction.operands[0].u32;
            op.tick_value = instruction.operands[1].u64;
            bool parameter_known = false;
            for (const auto& parameter : package_.parameters) {
                if (parameter.type == "film_scene_v1") continue;
                if (parameter.parameter_id == op.parameter_id) {
                    parameter_known = true;
                    break;
                }
            }
            if (!parameter_known) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_reference", "parameter_id",
                     std::to_string(op.parameter_id), "missing", "frame_plan",
                     "frame.set_timeline references a missing parameter");
                return false;
            }
            pending_timeline_parameters.insert(op.parameter_id);
        } else if (type == FrameOp::Type::Present) {
            if (instruction.operands.size() != 1u) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_operand_count", "operand_count", "1",
                     std::to_string(instruction.operands.size()), "frame_plan",
                     "frame.present operand count is invalid");
                return false;
            }
            op.resource_a = instruction.operands[0].u32;
            if (instruction.operands[0].type !=
                package::OperandType::ResourceRef) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_instruction_operand", "operand_type",
                     "resource_ref", "invalid", "frame_plan",
                     "frame.present operand type is invalid");
                return false;
            }
            const package::ResourceDescriptor* present_resource =
                FindPackageResource(package_, op.resource_a);
            if (present_resource == nullptr ||
                present_resource->kind != "buffer" ||
                present_resource->usage != "uav") {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_present_target", "present_resource",
                     "UAV buffer package output",
                     present_resource == nullptr
                         ? "missing"
                         : present_resource->kind + ":" +
                               present_resource->usage,
                     "frame_plan",
                     "frame.present must reference a package UAV buffer that "
                     "the fullscreen display pass can read");
                return false;
            }
            if (present_resource->size_bytes < 16u ||
                present_resource->size_bytes % 16u != 0u) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_present_target_size", "size_bytes",
                     "non-zero multiple of 16",
                     std::to_string(present_resource->size_bytes),
                     "frame_plan",
                     "fullscreen display output must contain complete "
                     "RGBA32F pixels");
                return false;
            }
            const std::uint64_t pixel_count =
                present_resource->size_bytes / 16u;
            const PresentSourceGeometry geometry =
                SelectPresentSourceGeometry(package_, pixel_count);
            present_source_width_ = geometry.width;
            present_source_height_ = geometry.height;
            present_source_geometry_explicit_ = geometry.explicit_geometry;
            if (present_resource_id_ != 0u &&
                present_resource_id_ != op.resource_a) {
                Fail(ExitCode::PackageValidationFailed, "package_validation",
                     "package_present_multiple_targets", "present_resource",
                     std::to_string(present_resource_id_),
                     std::to_string(op.resource_a), "frame_plan",
                     "all frame.present instructions must reference the same "
                     "package display output");
                return false;
            }
            present_resource_id_ = op.resource_a;
        }
        if (!cues.empty() && type == FrameOp::Type::Present) cue_present = true;
        op.instruction_index = wire_index;
        frame_ops_.push_back(std::move(op));
        last_frame_order_.push_back(instruction.opcode);
    }
    if (!cues.empty()) {
        if (!cue_present) return invalid_cue("last cue did not present");
        cues.back().past = frame_ops_.size();
        const auto duration = std::find_if(package_.parameters.begin(), package_.parameters.end(),
            [](const auto& p){return p.name == "nw13.film.duration_ticks";});
        std::uint32_t end = 0u;
        if (duration != package_.parameters.end() && duration->type == "uint" &&
            duration->value.size() == sizeof(end))
            std::memcpy(&end, duration->value.data(), sizeof(end));
        if (end != cues.back().end) return invalid_cue("last cue does not cover the declared duration");
    }
    if (!pending_timeline_parameters.empty()) {
        const std::uint32_t parameter_id =
            *pending_timeline_parameters.begin();
        Fail(ExitCode::PackageValidationFailed, "package_validation",
             "frame_timeline_parameter_not_bound", "parameter_id",
             std::to_string(parameter_id),
             "not present in a subsequent full root-constant block",
             "frame_plan",
             "frame.set_timeline selects a parameter that no later bounded "
             "root-constant upload can update");
        return false;
    }
    return true;
#endif  // NW05_FROZEN_EMBEDDED_SPECIALIZATION
}

ExitCode PackagePlayer::OpenDeviceAndWindow() {
    platform_ = std::unique_ptr<PlatformState>(new PlatformState());
    if (platform_ == nullptr) {
        return Fail(ExitCode::WindowCreationFailed, "platform",
                    "platform_state_allocation_failed", "state", "allocated",
                    "unavailable", "platform_init",
                    "could not allocate platform state");
    }
    width_ = config_.width;
    height_ = config_.height;
    if (config_.create_window && !config_.headless) {
        nw::platform::WindowConfig window_config{};
        window_config.borrowed_handle = config_.presentation_window;
        window_config.title = config_.window_title;
        window_config.width = config_.width;
        window_config.height = config_.height;
        window_config.visible = config_.visible_window;
        window_config.borderless = config_.borderless_window;
        window_config.maximized = config_.maximized_window;
        if (!platform_->window.Create(window_config)) {
            return Fail(ExitCode::WindowCreationFailed, "platform",
                        "window_creation_failed", "window", "created",
                        "CreateWindowEx failed", "window",
                        "Win32 window creation failed");
        }
        platform_->window.GetClientSize(&width_, &height_);
    }

#if defined(_WIN32)
#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
    if (config_.enable_validation) {
        ID3D12Debug* debug = nullptr;
        if (FAILED(D3D12GetDebugInterface(IID_PPV_ARGS(&debug))) ||
            debug == nullptr) {
            return Fail(ExitCode::DebugLayerUnavailable, "device",
                        "debug_layer_unavailable", "d3d12sdklayers",
                        "available", "unavailable", "validation",
                        "D3D12 debug layer was requested but is unavailable");
        }
        debug->EnableDebugLayer();
        debug->Release();
    }
#else
    if (config_.enable_validation) {
        return Fail(ExitCode::DebugLayerUnavailable, "device",
                    "diagnostic_tooling_excluded_from_release",
                    "validation build", "diagnostic profile", "release profile",
                    "validation",
                    "release linkage excludes D3D12 diagnostic tooling");
    }
#endif

    if (FAILED(CreateDXGIFactory2(0u, IID_PPV_ARGS(&platform_->factory))) ||
        platform_->factory == nullptr) {
        return Fail(ExitCode::DxgiFactoryCreationFailed, "device",
                    "dxgi_factory_failed", "factory", "created", "failed",
                    "dxgi", "CreateDXGIFactory2 failed");
    }

    ID3D12Device* device = nullptr;
    // Explicit adapter selection is shared by ordinary and experimental players.
    // Unset means the ordinary first-compatible-adapter policy.
    char adapter_luid[32]{};
    const DWORD luid_length = GetEnvironmentVariableA("NODEWERK_ADAPTER_LUID", adapter_luid, sizeof(adapter_luid));
    unsigned long luid_high = 0, luid_low = 0;
    const auto parse_hex8 = [](const char* text, unsigned long& result) {
        for (int i = 0; i < 8; ++i) {
            const char c = text[i];
            unsigned long digit;
            if (c >= '0' && c <= '9') digit = c - '0';
            else if (c >= 'a' && c <= 'f') digit = c - 'a' + 10;
            else if (c >= 'A' && c <= 'F') digit = c - 'A' + 10;
            else return false;
            result = (result << 4) | digit;
        }
        return true;
    };
    if (luid_length != 0 && (luid_length != 17 || adapter_luid[8] != ':' ||
        !parse_hex8(adapter_luid, luid_high) || !parse_hex8(adapter_luid + 9, luid_low))) {
        return Fail(ExitCode::InvalidArguments, "device", "invalid_adapter_luid",
                    "adapter_luid", "high:low", "invalid", "adapter", "Malformed selected LUID");
    }
    for (UINT index = 0u;; ++index) {
        IDXGIAdapter1* candidate = nullptr;
        const HRESULT enum_hr =
            platform_->factory->EnumAdapters1(index, &candidate);
        if (enum_hr == DXGI_ERROR_NOT_FOUND) {
            break;
        }
        if (FAILED(enum_hr) || candidate == nullptr) {
            if (candidate != nullptr) candidate->Release();
            return Fail(ExitCode::AdapterEnumerationFailed, "device",
                        "adapter_enumeration_failed", "adapter", "enumerated",
                        "failed", "adapter",
                        "DXGI adapter enumeration failed");
        }
        DXGI_ADAPTER_DESC1 adapter_desc{};
        if (FAILED(candidate->GetDesc1(&adapter_desc))) {
            candidate->Release();
            continue;
        }
        if (luid_length != 0 &&
            (static_cast<unsigned long>(adapter_desc.AdapterLuid.HighPart) != luid_high ||
             adapter_desc.AdapterLuid.LowPart != luid_low)) {
            candidate->Release();
            continue;
        }
        if ((adapter_desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) != 0u &&
            !config_.allow_software_adapter) {
            candidate->Release();
            continue;
        }
#if NW_PACKAGE_AUDIO
        if (config_.headless && config_.diagnostic_software_adapter_only &&
            (adapter_desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) == 0u) {
            candidate->Release();
            continue;
        }
#endif
        ID3D12Device* created = nullptr;
        const HRESULT create_hr = D3D12CreateDevice(
            candidate, D3D_FEATURE_LEVEL_12_0, IID_PPV_ARGS(&created));
        if (FAILED(create_hr) || created == nullptr) {
            if (created != nullptr) created->Release();
            candidate->Release();
            continue;
        }
        device = created;
        platform_->adapter = candidate;
        if (luid_length != 0) {
            // Emit the actual DXGI selection, not the requested string.
            std::fprintf(stderr, "NODEWERK_SELECTED_ADAPTER_LUID=%08lX:%08lX\n",
                         static_cast<unsigned long>(adapter_desc.AdapterLuid.HighPart),
                         static_cast<unsigned long>(adapter_desc.AdapterLuid.LowPart));
            std::fflush(stderr);
        }
        capabilities_.adapter_description.clear();
        if (adapter_desc.Description[0] != L'\0') {
            char narrow[256]{};
            const int converted = WideCharToMultiByte(
                CP_UTF8, 0u, adapter_desc.Description, -1, narrow,
                static_cast<int>(sizeof(narrow)), nullptr, nullptr);
            if (converted > 0) {
                capabilities_.adapter_description.assign(
                    narrow, static_cast<std::size_t>(converted - 1));
            }
        }
        capabilities_.vendor_id = adapter_desc.VendorId;
        capabilities_.device_id = adapter_desc.DeviceId;
        capabilities_.dedicated_video_memory_bytes =
            adapter_desc.DedicatedVideoMemory;
        break;
    }
    if (device == nullptr) {
        return Fail(ExitCode::AdapterEnumerationFailed, "device",
                    "no_d3d12_adapter", "adapter", "D3D_FEATURE_LEVEL_12_0",
                    "none", "adapter",
                    "no hardware adapter supports D3D_FEATURE_LEVEL_12_0");
    }
    platform_->device = device;
#if defined(NW13_INLINE_RAY)
    if (!film::Supported(device)) {
        return Fail(ExitCode::OptionalFeatureUnsupported, "device", "nw13_inline_ray_capability",
                    "shader_model_and_raytracing", "SM 6.5 and DXR 1.1", "unsupported_or_unavailable",
                    "capability_validation", "NW-13 inline ray film requires SM 6.5 and DXR 1.1");
    }
#endif
#if defined(NW11_PRODUCTION_EXPERIMENT) && NW11_PRODUCTION_EXPERIMENT
    const int nw11_capability = ::nw11::production::Capability(device);
    if (nw11_capability != 0) {
        return Fail(nw11_capability == 3 ? ExitCode::OptionalFeatureUnsupported : ExitCode::D3D12DeviceCreationFailed,
                    "device", "nw11_optional_capability", "optional_profile",
                    "eligible", nw11_capability == 3 ? "unsupported" : "query_failed",
                    "capability_validation", "Exact optional D3D12 requirements are not satisfied");
    }
#endif
#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
    if (config_.enable_validation) {
        if (FAILED(device->QueryInterface(
                __uuidof(ID3D12InfoQueue),
                reinterpret_cast<void**>(&platform_->info_queue))) ||
            platform_->info_queue == nullptr) {
            return Fail(ExitCode::DebugLayerUnavailable, "device",
                        "info_queue_unavailable", "ID3D12InfoQueue",
                        "available", "unavailable", "validation",
                        "D3D12 debug layer enabled without an info queue");
        }
        // Validation is a CI gate, not an interactive debugger.  Do not let
        // the debug layer raise an unhandled 0x87D break exception before the
        // stored message can be converted into D3D12ValidationError (61).
        (void)platform_->info_queue->SetBreakOnSeverity(
            D3D12_MESSAGE_SEVERITY_CORRUPTION, FALSE);
        (void)platform_->info_queue->SetBreakOnSeverity(
            D3D12_MESSAGE_SEVERITY_ERROR, FALSE);

        // Polling InfoQueue after Present is too late for debug-layer failures
        // that terminate the process inside a D3D12 call. Register a callback
        // so warning/error text is flushed to stderr at the point it is
        // produced. The callback never calls back into D3D12.
        if (SUCCEEDED(device->QueryInterface(
                IID_PPV_ARGS(&platform_->info_queue1))) &&
            platform_->info_queue1 != nullptr) {
            const HRESULT callback_hr =
                platform_->info_queue1->RegisterMessageCallback(
                    D3D12ImmediateMessageCallback,
                    D3D12_MESSAGE_CALLBACK_FLAG_NONE, nullptr,
                    &platform_->info_queue_callback_cookie);
            if (FAILED(callback_hr)) {
                platform_->info_queue_callback_cookie = 0u;
                platform_->info_queue1->Release();
                platform_->info_queue1 = nullptr;
            }
        }
    }
#endif

    QueriedAdapterCapabilities queried{};
    queried.queried = true;
    queried.windows_build_number = QueryWindowsBuild();
    queried.windows_build_queried = queried.windows_build_number != 0u;
    queried.adapter_description = capabilities_.adapter_description;
    queried.adapter_generation =
        ClassifyAdapterGenerationMetadata(queried.adapter_description);
    queried.driver_version =
        QueryAdapterDriverVersion(platform_->adapter);
    // WDDM metadata is evidence-host information, not a runtime capability
    // predicate. The external evidence collector obtains it without expanding
    // the release player's dependency closure.
    queried.vendor_id = capabilities_.vendor_id;
    queried.device_id = capabilities_.device_id;
    queried.dedicated_video_memory_bytes =
        capabilities_.dedicated_video_memory_bytes;

    static constexpr D3D_FEATURE_LEVEL kRequestedLevels[] = {
        D3D_FEATURE_LEVEL_12_2, D3D_FEATURE_LEVEL_12_1,
        D3D_FEATURE_LEVEL_12_0, D3D_FEATURE_LEVEL_11_1,
        D3D_FEATURE_LEVEL_11_0,
    };
    D3D12_FEATURE_DATA_FEATURE_LEVELS feature_levels{};
    feature_levels.NumFeatureLevels =
        static_cast<UINT>(sizeof(kRequestedLevels) / sizeof(kRequestedLevels[0]));
    feature_levels.pFeatureLevelsRequested = kRequestedLevels;
    if (SUCCEEDED(device->CheckFeatureSupport(
            D3D12_FEATURE_FEATURE_LEVELS, &feature_levels,
            sizeof(feature_levels)))) {
        queried.feature_level_queried = true;
        queried.max_feature_level =
            static_cast<std::uint32_t>(feature_levels.MaxSupportedFeatureLevel);
    }

    for (unsigned int shader_model = 0x68u; shader_model >= 0x60u;
         --shader_model) {
        D3D12_FEATURE_DATA_SHADER_MODEL candidate{
            static_cast<D3D_SHADER_MODEL>(shader_model)};
        if (SUCCEEDED(device->CheckFeatureSupport(
                D3D12_FEATURE_SHADER_MODEL, &candidate,
                sizeof(candidate))) &&
            static_cast<unsigned int>(candidate.HighestShaderModel) >=
                shader_model) {
            queried.shader_model_queried = true;
            queried.max_shader_model = shader_model;
            break;
        }
        if (shader_model == 0x60u) break;
    }

    D3D12_FEATURE_DATA_D3D12_OPTIONS options{};
    std::uint32_t max_gpu_va_bits = 0u;
    if (SUCCEEDED(device->CheckFeatureSupport(
            D3D12_FEATURE_D3D12_OPTIONS, &options, sizeof(options)))) {
        queried.binding_tier_queried = true;
        queried.heap_tier_queried = true;
        queried.resource_binding_tier =
            static_cast<std::uint32_t>(options.ResourceBindingTier);
        queried.resource_heap_tier =
            static_cast<std::uint32_t>(options.ResourceHeapTier);
        queried.typed_uav_additional_formats_supported =
            options.TypedUAVLoadAdditionalFormats != FALSE;
        max_gpu_va_bits =
            static_cast<std::uint32_t>(options.MaxGPUVirtualAddressBitsPerResource);
    }

#if NW05_COMPILE_WAVE_OPS_QUERY || NW05_COMPILE_INT64_SHADER_OPS_QUERY
    if (
#if NW05_COMPILE_WAVE_OPS_QUERY
        config_.query_optional_wave_ops ||
#endif
#if NW05_COMPILE_INT64_SHADER_OPS_QUERY
        config_.query_optional_int64_shader_ops ||
#endif
        false) {
        D3D12_FEATURE_DATA_D3D12_OPTIONS1 options1{};
        if (SUCCEEDED(device->CheckFeatureSupport(
                D3D12_FEATURE_D3D12_OPTIONS1, &options1, sizeof(options1)))) {
            queried.optional_features_queried = true;
#if NW05_COMPILE_WAVE_OPS_QUERY
            queried.wave_ops_queried = config_.query_optional_wave_ops;
            queried.wave_ops_supported =
                config_.query_optional_wave_ops && options1.WaveOps != FALSE;
#endif
#if NW05_COMPILE_INT64_SHADER_OPS_QUERY
            queried.int64_shader_ops_queried =
                config_.query_optional_int64_shader_ops;
            queried.int64_shader_ops_supported =
                config_.query_optional_int64_shader_ops &&
                options1.Int64ShaderOps != FALSE;
#endif
        }
    }
#endif
#if NW05_COMPILE_FP16_SHADER_OPS_QUERY
    if (config_.query_optional_fp16_shader_ops) {
        D3D12_FEATURE_DATA_D3D12_OPTIONS4 options4{};
        if (SUCCEEDED(device->CheckFeatureSupport(
                D3D12_FEATURE_D3D12_OPTIONS4, &options4, sizeof(options4)))) {
            queried.optional_features_queried = true;
            queried.fp16_shader_ops_queried = true;
            queried.fp16_shader_ops_supported =
                options4.Native16BitShaderOpsSupported != FALSE;
        }
    }
#endif

    if (max_gpu_va_bits != 0u) {
        const std::uint32_t bits = max_gpu_va_bits;
        if (bits >= 63u) {
            queried.max_buffer_bytes =
                std::numeric_limits<std::uint64_t>::max();
        } else if (bits != 0u) {
            queried.max_buffer_bytes = (1ull << bits) - 1ull;
        }
    }
    queried.limits_queried =
        queried.max_buffer_bytes != 0u && queried.feature_level_queried;
    queried.direct_queue_count = 1u;
    queried.max_cbv_srv_uav_descriptors_per_heap =
        queried.resource_binding_tier >= package::kResourceBindingTier2
            ? kMaxShaderVisibleDescriptorHeapSize
            : kMaxShaderVisibleDescriptorHeapSize / 2u;
    queried.max_sampler_descriptors_per_heap =
        kMaxShaderVisibleSamplerHeapSize;
    queried.max_root_signature_dword_cost = kD3d12MaxRootCost;
    queried.max_texture_2d_dimension =
        queried.max_feature_level >= package::kFeatureLevel12_0
            ? kD3d12MaxTexture2dDimension
            : package::kMaxTexture2dDimension;
    queried.max_compute_threads_per_group =
        queried.max_feature_level >= package::kFeatureLevel12_0
            ? package::kMaxComputeThreadsPerGroup
            : 0u;
    queried.max_swap_chain_buffer_count = 3u;
    queried.supports_cs_6_0 =
        queried.shader_model_queried &&
        queried.max_shader_model >= package::kShaderModel6_0;
    queried.supports_vs_6_0 = queried.supports_cs_6_0;
    queried.supports_ps_6_0 = queried.supports_cs_6_0;

    static constexpr const char* kRequiredFormats[] = {
        "DXGI_FORMAT_R8G8B8A8_UNORM",
        "DXGI_FORMAT_R32G32B32A32_FLOAT",
        "DXGI_FORMAT_R32_UINT",
        "DXGI_FORMAT_D32_FLOAT",
    };
    for (const char* format_name : kRequiredFormats) {
        QueriedFormatCapability format{};
        format.format = format_name;
        D3D12_FEATURE_DATA_FORMAT_SUPPORT support{};
        support.Format = MapFormat(format_name);
        if (SUCCEEDED(device->CheckFeatureSupport(
                D3D12_FEATURE_FORMAT_SUPPORT, &support,
                sizeof(support)))) {
            // D3D12_FEATURE_DATA_FORMAT_SUPPORT is { DXGI_FORMAT, UINT, UINT }.
            // Read the two support masks through their ABI-stable offsets so
            // this remains compatible with SDK headers that name the members
            // Support1/Support2 or OutFormatSupport1/OutFormatSupport2.
            static_assert(sizeof(support) == 3u * sizeof(UINT),
                          "unexpected D3D12 format-support layout");
            UINT support_masks[2]{};
            std::memcpy(support_masks,
                        reinterpret_cast<const std::uint8_t*>(&support) +
                            sizeof(DXGI_FORMAT),
                        sizeof(support_masks));
            const UINT flags1 = support_masks[0];
            const UINT flags2 = support_masks[1];
            format.supported = flags1 != 0u;
            format.buffer =
                (flags1 & D3D12_FORMAT_SUPPORT1_BUFFER) != 0u &&
                (support.Format != DXGI_FORMAT_R32_UINT ||
                 (flags1 & D3D12_FORMAT_SUPPORT1_IA_INDEX_BUFFER) != 0u);
            format.texture2d =
                (flags1 & D3D12_FORMAT_SUPPORT1_TEXTURE2D) != 0u;
            format.shader_resource =
                (flags1 & D3D12_FORMAT_SUPPORT1_SHADER_LOAD) != 0u;
            format.unordered_access =
                (flags1 & D3D12_FORMAT_SUPPORT1_TYPED_UNORDERED_ACCESS_VIEW) !=
                    0u &&
                (flags2 & D3D12_FORMAT_SUPPORT2_UAV_TYPED_STORE) != 0u;
            format.render_target =
                (flags1 & D3D12_FORMAT_SUPPORT1_RENDER_TARGET) != 0u;
            format.depth_stencil =
                (flags1 & D3D12_FORMAT_SUPPORT1_DEPTH_STENCIL) != 0u;
            format.max_texture_2d_dimension = queried.max_texture_2d_dimension;
        }
        queried.formats.push_back(std::move(format));
    }
    if (!config_.enable_validation) {
        queried.runtime_dxc_available = false;
        queried.runtime_slang_available = false;
    }

    if (platform_->adapter != nullptr) {
        IDXGIAdapter3* adapter3 = nullptr;
        if (SUCCEEDED(platform_->adapter->QueryInterface(
                IID_PPV_ARGS(&adapter3))) &&
            adapter3 != nullptr) {
            DXGI_QUERY_VIDEO_MEMORY_INFO memory_info{};
            if (SUCCEEDED(adapter3->QueryVideoMemoryInfo(
                    0u, DXGI_MEMORY_SEGMENT_GROUP_LOCAL, &memory_info))) {
                platform_->gpu_local_usage_bytes = memory_info.CurrentUsage;
            }
            adapter3->Release();
        }
    }

    if (!capabilities_overridden_) {
        capabilities_ = std::move(queried);
    }
#else
    if (!capabilities_overridden_) {
        capabilities_ = MakeBaselineQueriedCapabilities(
            package::kMinWindowsBuild);
        capabilities_.adapter_description = "host_simulation";
        capabilities_.adapter_generation = "metadata_only";
    }
#endif
    return ExitCode::Success;
}

ExitCode PackagePlayer::CreateSwapChainAndFrames() {
#if defined(_WIN32)
    PlatformState* state = platform_.get();
    if (state == nullptr || state->device == nullptr) {
        return Fail(ExitCode::D3D12DeviceCreationFailed, "device",
                    "device_unavailable", "device", "created", "unavailable",
                    "frame_ring",
                    "swap-chain creation requires an initialized D3D12 device");
    }
    if (using_aliased_plan_ && plan_.total_engine_bytes > 0u) {
        std::string detail;
        state->package_heap = CreateAliasedResourceHeap(
            state->device, plan_.total_engine_bytes,
            static_cast<std::uint32_t>(D3D12_HEAP_TYPE_DEFAULT), &detail);
        if (state->package_heap == nullptr) {
            return Fail(ExitCode::ResourceAllocationFailed, "resource",
                        "alias_heap_creation_failed", "alias_heap",
                        "created", detail.empty() ? "failed" : detail,
                        "alias_realization",
                        "adapter-specific alias heap creation failed");
        }
        NoteEngineAllocation(plan_.total_engine_bytes, 0u, false, true, false);
    }
    D3D12_COMMAND_QUEUE_DESC queue_desc{};
    queue_desc.Type = D3D12_COMMAND_LIST_TYPE_DIRECT;
    queue_desc.Priority = D3D12_COMMAND_QUEUE_PRIORITY_NORMAL;
    queue_desc.Flags = D3D12_COMMAND_QUEUE_FLAG_NONE;
    if (FAILED(state->device->CreateCommandQueue(
            &queue_desc, IID_PPV_ARGS(&state->queue))) ||
        state->queue == nullptr) {
        return Fail(ExitCode::CommandQueueCreationFailed, "queue",
                    "command_queue_failed", "direct_queue", "1", "0", "queue",
                    "ID3D12CommandQueue creation failed");
    }

#if NW_PLAYER_DLSS
    auto& dlss = state->reconstruction;
    if (dlss.active()) {
        if (!dlss.open(state->device,{present_source_width_,present_source_height_}) ||
            ((config_.headless || !config_.create_window) &&
             !dlss.vendor.prepareHeadless(state->factory,state->queue))) {
            return Fail(ExitCode::OptionalFeatureUnsupported,"reconstruction",dlss.stage,
                "Streamline/DLSS",dlss.vendor.stage(),std::to_string(dlss.vendor.result()),"initialize",
                "DLSS variant is unavailable; choose the independent Common artifact");
        }
        // The package still dispatches the authored input grid; after open()
        // the display/readback ABI describes the real SDK output instead.
        present_source_width_=dlss.target().width;
        present_source_height_=dlss.target().height;
    }
#endif
    if (!config_.headless && config_.create_window &&
        state->window.NativeHandle() != nullptr) {
        DXGI_SWAP_CHAIN_DESC1 swap_desc{};
        swap_desc.Width = width_;
        swap_desc.Height = height_;
        swap_desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        swap_desc.Stereo = FALSE;
        swap_desc.SampleDesc.Count = 1u;
        swap_desc.SampleDesc.Quality = 0u;
        swap_desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
        swap_desc.BufferCount = package::kSwapChainBufferCount;
        swap_desc.Scaling = DXGI_SCALING_STRETCH;
        swap_desc.SwapEffect = DXGI_SWAP_EFFECT_FLIP_DISCARD;
        swap_desc.AlphaMode = DXGI_ALPHA_MODE_IGNORE;
        swap_desc.Flags = 0u;
#if NW_PLAYER_DLSS
        if (dlss.active()) {
            if (!dlss.vendor.createSwapchain(state->factory,state->queue,
                    static_cast<HWND>(state->window.NativeHandle()),swap_desc,&state->swapchain)) {
                return Fail(ExitCode::SwapChainCreationFailed,"reconstruction","vendor_swapchain_create",
                    "Streamline",dlss.vendor.stage(),std::to_string(dlss.vendor.result()),"initialize",
                    "The optional variant requires a manually registered swapchain");
            }
        } else
#endif
        {
        IDXGISwapChain1* swapchain1 = nullptr;
        const HRESULT swap_hr = state->factory->CreateSwapChainForHwnd(
            state->queue, static_cast<HWND>(state->window.NativeHandle()),
            &swap_desc, nullptr, nullptr, &swapchain1);
        if (FAILED(swap_hr) || swapchain1 == nullptr) {
            return Fail(ExitCode::SwapChainCreationFailed, "swapchain",
                        "swapchain_creation_failed", "buffers", "2", "0",
                        "swapchain",
                        "CreateSwapChainForHwnd(FLIP_DISCARD) failed");
        }
        if (FAILED(swapchain1->QueryInterface(
                IID_PPV_ARGS(&state->swapchain))) ||
            state->swapchain == nullptr) {
            swapchain1->Release();
            return Fail(ExitCode::SwapChainCreationFailed, "swapchain",
                        "swapchain3_unavailable", "IDXGISwapChain3",
                        "available", "unavailable", "swapchain",
                        "IDXGISwapChain1::QueryInterface(IDXGISwapChain3) failed");
        }
        swapchain1->Release();
        }
        state->swapchain_valid = true;
        state->factory->MakeWindowAssociation(
            static_cast<HWND>(state->window.NativeHandle()),
            DXGI_MWA_NO_ALT_ENTER);

        D3D12_DESCRIPTOR_HEAP_DESC rtv_heap_desc{};
        rtv_heap_desc.NumDescriptors = package::kSwapChainBufferCount;
        rtv_heap_desc.Type = D3D12_DESCRIPTOR_HEAP_TYPE_RTV;
        rtv_heap_desc.Flags = D3D12_DESCRIPTOR_HEAP_FLAG_NONE;
        if (FAILED(state->device->CreateDescriptorHeap(
                &rtv_heap_desc, IID_PPV_ARGS(&state->rtv_heap))) ||
            state->rtv_heap == nullptr) {
            return Fail(ExitCode::DescriptorHeapCreationFailed, "descriptor",
                        "rtv_heap_failed", "rtv_descriptors", "2", "0",
                        "swapchain", "RTV descriptor heap creation failed");
        }
        state->rtv_increment = state->device->GetDescriptorHandleIncrementSize(
            D3D12_DESCRIPTOR_HEAP_TYPE_RTV);
        stats_.engine_descriptor_count += package::kSwapChainBufferCount;
        ++stats_.descriptor_allocation_calls;
        ++stats_.engine_heap_count;
    }

    const bool has_present_output = present_resource_id_ != 0u;
    const std::size_t cbv_count =
        CountCbvSrvUavDescriptors(package_) + (has_present_output ? 1u : 0u);
    const std::size_t sampler_count = CountSamplerDescriptors(package_);
    if (cbv_count > 0u) {
        D3D12_DESCRIPTOR_HEAP_DESC heap_desc{};
        heap_desc.NumDescriptors = static_cast<UINT>(cbv_count);
        heap_desc.Type = D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;
        heap_desc.Flags = D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
        if (FAILED(state->device->CreateDescriptorHeap(
                &heap_desc, IID_PPV_ARGS(&state->cbv_srv_uav_heap))) ||
            state->cbv_srv_uav_heap == nullptr) {
            return Fail(ExitCode::DescriptorHeapCreationFailed, "descriptor",
                        "cbv_srv_uav_heap_failed", "cbv_srv_uav_descriptors",
                        std::to_string(cbv_count), "0", "descriptor",
                        "CBV/SRV/UAV descriptor heap creation failed");
        }
        state->cbv_srv_uav_cpu_start =
            state->cbv_srv_uav_heap->GetCPUDescriptorHandleForHeapStart();
        state->cbv_srv_uav_gpu_start =
            state->cbv_srv_uav_heap->GetGPUDescriptorHandleForHeapStart();
        state->cbv_srv_uav_increment =
            state->device->GetDescriptorHandleIncrementSize(
                D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
        stats_.engine_descriptor_count += cbv_count;
        stats_.descriptor_allocation_calls += cbv_count;
        ++stats_.engine_heap_count;
        if (has_present_output) {
            state->display_uav_descriptor_index =
                static_cast<std::uint32_t>(
                    CountCbvSrvUavDescriptors(package_));
            state->display_uav_cpu = state->cbv_srv_uav_cpu_start;
            state->display_uav_cpu.ptr +=
                static_cast<SIZE_T>(state->display_uav_descriptor_index) *
                state->cbv_srv_uav_increment;
            state->display_uav_gpu = state->cbv_srv_uav_gpu_start;
            state->display_uav_gpu.ptr +=
                static_cast<UINT64>(state->display_uav_descriptor_index) *
                state->cbv_srv_uav_increment;
        }
    }

    // RecreateRenderTargets() creates the engine-owned fullscreen display
    // texture when frame.present is present, so the reserved display UAV
    // descriptor must exist before this first render-target creation.
    if (RecreateRenderTargets() != ExitCode::Success) {
        return last_exit_;
    }

    if (sampler_count > 0u) {
        D3D12_DESCRIPTOR_HEAP_DESC heap_desc{};
        heap_desc.NumDescriptors = static_cast<UINT>(sampler_count);
        heap_desc.Type = D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER;
        heap_desc.Flags = D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
        if (FAILED(state->device->CreateDescriptorHeap(
                &heap_desc, IID_PPV_ARGS(&state->sampler_heap))) ||
            state->sampler_heap == nullptr) {
            return Fail(ExitCode::DescriptorHeapCreationFailed, "descriptor",
                        "sampler_heap_failed", "sampler_descriptors",
                        std::to_string(sampler_count), "0", "descriptor",
                        "SAMPLER descriptor heap creation failed");
        }
        state->sampler_cpu_start =
            state->sampler_heap->GetCPUDescriptorHandleForHeapStart();
        state->sampler_gpu_start =
            state->sampler_heap->GetGPUDescriptorHandleForHeapStart();
        state->sampler_increment =
            state->device->GetDescriptorHandleIncrementSize(
                D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER);
        stats_.engine_descriptor_count += sampler_count;
        stats_.descriptor_allocation_calls += sampler_count;
        ++stats_.engine_heap_count;
    }

#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
    std::size_t package_rtv_count = 0u;
    std::size_t package_dsv_count = 0u;
    for (const auto& resource : package_.resources) {
        if (resource.usage == "rtv" || resource.usage == "rtv_srv") {
            ++package_rtv_count;
        } else if (resource.usage == "dsv" || resource.usage == "dsv_srv") {
            ++package_dsv_count;
        }
    }
    if (package_rtv_count > 0u) {
        D3D12_DESCRIPTOR_HEAP_DESC heap_desc{};
        heap_desc.NumDescriptors = static_cast<UINT>(package_rtv_count);
        heap_desc.Type = D3D12_DESCRIPTOR_HEAP_TYPE_RTV;
        heap_desc.Flags = D3D12_DESCRIPTOR_HEAP_FLAG_NONE;
        if (FAILED(state->device->CreateDescriptorHeap(
                &heap_desc, IID_PPV_ARGS(&state->package_rtv_heap))) ||
            state->package_rtv_heap == nullptr) {
            return Fail(ExitCode::DescriptorHeapCreationFailed, "descriptor",
                        "package_rtv_heap_failed", "rtv_descriptors",
                        std::to_string(package_rtv_count), "0", "descriptor",
                        "package RTV descriptor heap creation failed");
        }
        state->package_rtv_cpu_start =
            state->package_rtv_heap->GetCPUDescriptorHandleForHeapStart();
        state->package_rtv_increment =
            state->device->GetDescriptorHandleIncrementSize(
                D3D12_DESCRIPTOR_HEAP_TYPE_RTV);
        stats_.engine_descriptor_count += package_rtv_count;
        stats_.descriptor_allocation_calls += package_rtv_count;
        ++stats_.engine_heap_count;
    }
    if (package_dsv_count > 0u) {
        D3D12_DESCRIPTOR_HEAP_DESC heap_desc{};
        heap_desc.NumDescriptors = static_cast<UINT>(package_dsv_count);
        heap_desc.Type = D3D12_DESCRIPTOR_HEAP_TYPE_DSV;
        heap_desc.Flags = D3D12_DESCRIPTOR_HEAP_FLAG_NONE;
        if (FAILED(state->device->CreateDescriptorHeap(
                &heap_desc, IID_PPV_ARGS(&state->package_dsv_heap))) ||
            state->package_dsv_heap == nullptr) {
            return Fail(ExitCode::DescriptorHeapCreationFailed, "descriptor",
                        "package_dsv_heap_failed", "dsv_descriptors",
                        std::to_string(package_dsv_count), "0", "descriptor",
                        "package DSV descriptor heap creation failed");
        }
        state->package_dsv_cpu_start =
            state->package_dsv_heap->GetCPUDescriptorHandleForHeapStart();
        state->package_dsv_increment =
            state->device->GetDescriptorHandleIncrementSize(
                D3D12_DESCRIPTOR_HEAP_TYPE_DSV);
        stats_.engine_descriptor_count += package_dsv_count;
        stats_.descriptor_allocation_calls += package_dsv_count;
        ++stats_.engine_heap_count;
    }
#endif

    state->resources.resize(package_.resources.size());
    std::uint32_t cbv_index = 0u;
    std::uint32_t sampler_index = 0u;
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
    std::uint32_t package_rtv_index = 0u;
    std::uint32_t package_dsv_index = 0u;
#endif
    for (std::size_t index = 0u; index < package_.resources.size(); ++index) {
        const auto& descriptor = package_.resources[index];
        auto& slot = state->resources[index];
        slot.resource_id = descriptor.resource_id;
        slot.state = InitialStateForUsage(descriptor);
        if (descriptor.usage == "sampler") {
            slot.descriptor_index = sampler_index++;
            slot.has_descriptor = true;
        } else if (ResourceNeedsCbvSrvUavDescriptor(package_, descriptor)) {
            slot.descriptor_index = cbv_index++;
            slot.has_descriptor = true;
#if NW06_COMPILE_COMBINED_BINDINGS
            if (descriptor.usage == "uav_srv") {
                slot.srv_descriptor_index = cbv_index++;
                slot.has_srv_descriptor = true;
            }
#endif
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            if (descriptor.usage == "rtv_srv") {
                // The CBV/SRV/UAV-heap descriptor for an RTV+SRV resource is
                // its SRV; the RTV lives in the package RTV heap.
                slot.srv_descriptor_index = slot.descriptor_index;
                slot.has_srv_descriptor = true;
                slot.rtv_descriptor_index = package_rtv_index++;
                slot.has_rtv_descriptor = true;
            } else if (descriptor.usage == "dsv_srv") {
                slot.srv_descriptor_index = slot.descriptor_index;
                slot.has_srv_descriptor = true;
                slot.dsv_descriptor_index = package_dsv_index++;
                slot.has_dsv_descriptor = true;
            }
        } else if (descriptor.usage == "rtv") {
            slot.rtv_descriptor_index = package_rtv_index++;
            slot.has_rtv_descriptor = true;
        } else if (descriptor.usage == "dsv") {
            slot.dsv_descriptor_index = package_dsv_index++;
            slot.has_dsv_descriptor = true;
#endif
        }
    }
    state->root_signatures.reserve(package_.root_signatures.size());
    state->pipelines.reserve(package_.shaders.size());

    if (has_present_output) {
        // Fixed, engine-owned fullscreen display root signature.  It consumes
        // the package's raw UAV output and writes the player display texture.
        const std::vector<package::RootBinding> display_bindings = {
            package::RootBinding{"display_params", "cbv", 0u, 0u, 0u},
            package::RootBinding{"display_source", "uav", 0u, 0u, 1u},
            package::RootBinding{"display_target", "uav", 1u, 0u, 2u},
        };
        const std::vector<std::uint8_t> display_root_blob =
            package::MakeRootSignatureBlob("nw04.display.fullscreen",
                                           display_bindings);
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
        const HRESULT displayRootHr=display_root_blob.empty()?E_INVALIDARG:state->device->CreateRootSignature(
            0u,display_root_blob.data(),display_root_blob.size(),IID_PPV_ARGS(&state->display_root_signature));
        if(FAILED(displayRootHr) || state->display_root_signature==nullptr) {
            if(whole_dxr_requested_) {
                const auto call=display_root_blob.empty()?whole_dxr::StartupCheck("display_root","layout"):
                    whole_dxr::StartupApi("display_root","create",displayRootHr);
                whole_dxr::ReportStartupCall(call,static_cast<int>(ExitCode::RootSignatureCreationFailed),state->device);
            }
#else
        if (display_root_blob.empty() ||
            FAILED(state->device->CreateRootSignature(
                0u, display_root_blob.data(), display_root_blob.size(),
                IID_PPV_ARGS(&state->display_root_signature))) ||
            state->display_root_signature == nullptr) {
#endif
            return Fail(ExitCode::RootSignatureCreationFailed, "pipeline",
                        "display_root_signature_failed", "root_signature",
                        "fullscreen display", "creation failed", "swapchain",
                        "could not create the fullscreen display root "
                        "signature");
        }
        D3D12_COMPUTE_PIPELINE_STATE_DESC display_pso{};
        display_pso.pRootSignature = state->display_root_signature;
        display_pso.CS.pShaderBytecode = nw::shaders::kDisplayFixtureDxil;
        display_pso.CS.BytecodeLength =
            sizeof(nw::shaders::kDisplayFixtureDxil);
        const HRESULT display_hr = state->device->CreateComputePipelineState(
                &display_pso, IID_PPV_ARGS(&state->display_pipeline));
        if (FAILED(display_hr) || state->display_pipeline == nullptr) {
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
            if(whole_dxr_requested_)
                whole_dxr::ReportStartupCall(whole_dxr::StartupApi("display_pso","create_compute_pipeline",display_hr),
                    static_cast<int>(ExitCode::PipelineStateCreationFailed),state->device);
#endif
            return Fail(ExitCode::PipelineStateCreationFailed, "pipeline",
                        "display_pipeline_failed", "pipeline",
                        "fullscreen display", PipelineFailureDetails(display_hr, state->device), "swapchain",
                        "could not create the fullscreen display pipeline");
        }
    }

    if (FAILED(state->device->CreateFence(
            0u, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&state->fence))) ||
        state->fence == nullptr) {
        return Fail(ExitCode::GpuSubmissionFailed, "synchronization",
                    "fence_creation_failed", "fence", "created", "failed",
                    "frame_ring", "ID3D12Fence creation failed");
    }
    state->fence_event = CreateEventA(nullptr, FALSE, FALSE, nullptr);
    if (state->fence_event == nullptr) {
        return Fail(ExitCode::GpuSubmissionFailed, "synchronization",
                    "fence_event_failed", "event", "created", "failed",
                    "frame_ring", "CreateEventA failed");
    }

    state->frames.resize(frames_in_flight_);
    const std::uint64_t upload_size = MaximumInitialUploadBytes(package_);
    for (std::size_t index = 0u; index < state->frames.size(); ++index) {
        auto& frame = state->frames[index];
        if (FAILED(state->device->CreateCommandAllocator(
                D3D12_COMMAND_LIST_TYPE_DIRECT,
                IID_PPV_ARGS(&frame.allocator))) ||
            frame.allocator == nullptr) {
            return Fail(ExitCode::CommandListRecordingFailed, "command_list",
                        "command_allocator_failed", "allocator", "created",
                        "failed", "frame_ring",
                        "CreateCommandAllocator failed");
        }
        if (FAILED(state->device->CreateCommandList(
                0u, D3D12_COMMAND_LIST_TYPE_DIRECT, frame.allocator, nullptr,
                IID_PPV_ARGS(&frame.command_list))) ||
            frame.command_list == nullptr) {
            return Fail(ExitCode::CommandListRecordingFailed, "command_list",
                        "command_list_failed", "command_list", "created",
                        "failed", "frame_ring",
                        "CreateCommandList failed");
        }
        if (FAILED(frame.command_list->Close())) {
            return Fail(ExitCode::CommandListRecordingFailed, "command_list",
                        "command_list_close_failed", "closed", "closed",
                        "failed", "frame_ring",
                        "initial ID3D12GraphicsCommandList::Close failed");
        }
        if (upload_size > 0u) {
            D3D12_HEAP_PROPERTIES upload_heap{};
            upload_heap.Type = D3D12_HEAP_TYPE_UPLOAD;
            D3D12_RESOURCE_DESC upload_desc{};
            upload_desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
            upload_desc.Width = upload_size;
            upload_desc.Height = 1u;
            upload_desc.DepthOrArraySize = 1u;
            upload_desc.MipLevels = 1u;
            upload_desc.Format = DXGI_FORMAT_UNKNOWN;
            upload_desc.SampleDesc.Count = 1u;
            upload_desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
            if (FAILED(state->device->CreateCommittedResource(
                    &upload_heap, D3D12_HEAP_FLAG_NONE, &upload_desc,
                    D3D12_RESOURCE_STATE_GENERIC_READ, nullptr,
                    IID_PPV_ARGS(&frame.upload))) ||
                frame.upload == nullptr) {
                return Fail(ExitCode::ResourceAllocationFailed,
                            "resource", "frame_upload_failed", "upload_bytes",
                            std::to_string(upload_size), "0", "frame_ring",
                            "per-frame upload ring allocation failed");
            }
            frame.upload_size = upload_size;
            NoteEngineAllocation(0u, upload_size, false, false, false);
        }
    }

#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (config_.profile_gpu_stages) {
        // Sampled History executes at most one predecessor step. Recursive
        // catch-up has an unbounded number of dispatches per submitted frame
        // and is deliberately not admitted by this fixed-tick diagnostic.
        if (!package_.history.empty() && !UsesSampledSceneHistory(package_))
            return Fail(ExitCode::InvalidArguments, "profiling",
                        "recursive_history_profile_unsupported", "history",
                        "sampled or none", "recursive", "frame_ring",
                        "GPU stage profiling requires a sampled or stateless film");
        std::uint64_t spans = 1u;
#if NW_PACKAGE_AUDIO
        if (config_.diagnostic_post_split_instruction != UINT32_MAX)
            spans += 2u; // UAV handoff and shading, beyond the primary query.
#endif
        for (const auto& op : frame_ops_) {
            switch (op.type) {
                case FrameOp::Type::SimulationStep: spans += 2u; break;
                case FrameOp::Type::Dispatch:
                case FrameOp::Type::CopyBuffer: ++spans; break;
                case FrameOp::Type::Present:
                    spans += 2u;
#if NW_PLAYER_DLSS
                    if(state->reconstruction.active())spans+=4u;
#endif
                    break;
                case FrameOp::Type::Draw:
                case FrameOp::Type::ExecuteIndirect:
                    return Fail(ExitCode::InvalidArguments, "profiling",
                                "graphics_stage_profile_unsupported", "frame_op",
                                "compute film", op.opcode, "frame_ring",
                                "GPU stage profiling supports compute film schedules");
                default: break;
            }
        }
        if (!state->stage_profile.Initialize(state->device, state->queue, spans))
            return Fail(ExitCode::ResourceAllocationFailed, "profiling",
                        "gpu_stage_queries_unavailable", "timestamp",
                        "query heap and readback", "unavailable", "frame_ring",
                        "could not initialize GPU stage timestamp queries");
        NoteEngineAllocation(state->stage_profile.allocation_bytes(), 0u, false, false, false);
    }
#endif
#if NW_PLAYER_DIAGNOSTICS
    D3D12_QUERY_HEAP_DESC query_heap_desc{};
    query_heap_desc.Type = D3D12_QUERY_HEAP_TYPE_TIMESTAMP;
    query_heap_desc.Count = 2u;
    if (SUCCEEDED(state->device->CreateQueryHeap(
            &query_heap_desc, IID_PPV_ARGS(&state->timestamp_heap))) &&
        state->timestamp_heap != nullptr) {
        D3D12_HEAP_PROPERTIES readback_heap{};
        readback_heap.Type = D3D12_HEAP_TYPE_READBACK;
        D3D12_RESOURCE_DESC readback_desc{};
        readback_desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
        readback_desc.Width = 2u * sizeof(UINT64);
        readback_desc.Height = 1u;
        readback_desc.DepthOrArraySize = 1u;
        readback_desc.MipLevels = 1u;
        readback_desc.Format = DXGI_FORMAT_UNKNOWN;
        readback_desc.SampleDesc.Count = 1u;
        readback_desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        if (FAILED(state->device->CreateCommittedResource(
                &readback_heap, D3D12_HEAP_FLAG_NONE, &readback_desc,
                D3D12_RESOURCE_STATE_COPY_DEST, nullptr,
                IID_PPV_ARGS(&state->timestamp_readback)))) {
            state->timestamp_readback = nullptr;
        }
        if (FAILED(state->queue->GetTimestampFrequency(
                &state->timestamp_frequency))) {
            state->timestamp_frequency = 0u;
        }
    }
#endif
#endif
    return ExitCode::Success;
}

ExitCode PackagePlayer::RecreateRenderTargets() {
#if defined(_WIN32)
    PlatformState* state = platform_.get();
    if (state == nullptr || state->swapchain == nullptr ||
        state->rtv_heap == nullptr) {
        return ExitCode::Success;
    }
    for (ID3D12Resource* backbuffer : state->backbuffers) {
        if (backbuffer != nullptr) backbuffer->Release();
    }
    state->backbuffers.assign(package::kSwapChainBufferCount, nullptr);
    state->backbuffer_states.assign(package::kSwapChainBufferCount,
                                    D3D12_RESOURCE_STATE_PRESENT);
    state->rtv_handles.assign(package::kSwapChainBufferCount,
                              D3D12_CPU_DESCRIPTOR_HANDLE{});
    const D3D12_CPU_DESCRIPTOR_HANDLE rtv_start =
        state->rtv_heap->GetCPUDescriptorHandleForHeapStart();
    for (UINT index = 0u; index < package::kSwapChainBufferCount; ++index) {
        ID3D12Resource* buffer = nullptr;
        if (FAILED(state->swapchain->GetBuffer(index, IID_PPV_ARGS(&buffer))) ||
            buffer == nullptr) {
            return Fail(ExitCode::SwapChainCreationFailed, "swapchain",
                        "swapchain_buffer_unavailable", "buffer",
                        std::to_string(index), "unavailable", "swapchain",
                        "IDXGISwapChain3::GetBuffer failed");
        }
        D3D12_CPU_DESCRIPTOR_HANDLE handle = rtv_start;
        handle.ptr += static_cast<SIZE_T>(index) * state->rtv_increment;
        state->device->CreateRenderTargetView(buffer, nullptr, handle);
        state->backbuffers[index] = buffer;
        state->rtv_handles[index] = handle;
    }
    state->swapchain_valid = true;

    if (state->display_texture != nullptr) {
        RemoveEngineResourceAllocation(
            state->display_texture_allocation_bytes);
        state->display_texture_allocation_bytes = 0u;
        state->display_texture->Release();
        state->display_texture = nullptr;
    }
    if (present_resource_id_ != 0u && width_ > 0u && height_ > 0u) {
        if (state->display_uav_cpu.ptr == 0u) {
            return Fail(ExitCode::DescriptorHeapCreationFailed, "descriptor",
                        "display_descriptor_unavailable", "display_uav",
                        "reserved", "unavailable", "swapchain",
                        "fullscreen display descriptor was not reserved");
        }
        D3D12_HEAP_PROPERTIES heap{};
        heap.Type = D3D12_HEAP_TYPE_DEFAULT;
        D3D12_RESOURCE_DESC desc{};
        desc.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
        desc.Width = width_;
        desc.Height = height_;
        desc.DepthOrArraySize = 1u;
        desc.MipLevels = 1u;
        desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        desc.SampleDesc.Count = 1u;
        desc.Layout = D3D12_TEXTURE_LAYOUT_UNKNOWN;
        desc.Flags = D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
        const D3D12_RESOURCE_ALLOCATION_INFO allocation =
            state->device->GetResourceAllocationInfo(0u, 1u, &desc);
        if (allocation.SizeInBytes == 0u ||
            allocation.SizeInBytes == UINT64_MAX ||
            allocation.Alignment == 0u) {
            return Fail(ExitCode::ResourceAllocationFailed, "resource",
                        "display_texture_allocation_info",
                        "display_texture_allocation_info",
                        "valid size/alignment", "unavailable", "swapchain",
                        "GetResourceAllocationInfo rejected the display "
                        "texture");
        }
        if (FAILED(state->device->CreateCommittedResource(
                &heap, D3D12_HEAP_FLAG_NONE, &desc,
                D3D12_RESOURCE_STATE_COMMON, nullptr,
                IID_PPV_ARGS(&state->display_texture))) ||
            state->display_texture == nullptr) {
            state->display_texture = nullptr;
            return Fail(ExitCode::ResourceAllocationFailed, "resource",
                        "display_texture_failed", "display_texture",
                        "allocated", "allocation failed", "swapchain",
                        "could not allocate the fullscreen display texture");
        }
        state->display_texture_allocation_bytes =
            allocation.SizeInBytes;
        state->display_texture_state = D3D12_RESOURCE_STATE_COMMON;
        NoteEngineAllocation(allocation.SizeInBytes, 0u, false, false,
                             resize_in_progress_);
        D3D12_UNORDERED_ACCESS_VIEW_DESC uav{};
        uav.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        uav.ViewDimension = D3D12_UAV_DIMENSION_TEXTURE2D;
        uav.Texture2D.MipSlice = 0u;
        uav.Texture2D.PlaneSlice = 0u;
        state->device->CreateUnorderedAccessView(
            state->display_texture, nullptr, &uav,
            state->display_uav_cpu);
    }
#endif
    return ExitCode::Success;
}

ExitCode PackagePlayer::WaitForAllFrames(const char* stage) {
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
    (void)stage;
#endif
#if defined(_WIN32)
    PlatformState* state = platform_.get();
    if (state == nullptr || state->fence == nullptr ||
        state->fence_event == nullptr) {
        return ExitCode::Success;
    }
    for (auto& frame : state->frames) {
        if (frame.fence_value == 0u) continue;
        const ExitCode wait = WaitForFenceValue(
            state->fence, frame.fence_value, state->fence_event,
            kFenceTimeoutMs);
        if (wait != ExitCode::Success) {
            return Fail(wait, "gpu_execution", "fence_wait_failed", "fence",
                        "completed", "timeout_or_failure",
                        stage == nullptr ? "fence_wait" : stage,
                        "waiting for affected frame work failed");
        }
        frame.fence_value = 0u;
    }
#if NW_PLAYER_DLSS
    for(UINT i=0;i<state->frames.size();++i){
        if(!state->reconstruction.checkRetired(i))
            return Fail(ExitCode::ComputeVerificationFailed,"reconstruction",state->reconstruction.stage,
                "DLSS output","completely evaluated","invalid or incomplete",stage,
                "The GPU receipt did not confirm a complete reconstructed output");
    }
#endif
#else
    (void)stage;
#endif
    return ExitCode::Success;
}

bool PackagePlayer::CheckDeviceRemoved(const char* stage) {
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
    (void)stage;
#endif
    if (force_device_removed_) {
        Fail(ExitCode::DeviceRemoved, "device", "device_removed", "device",
             "available", "removed", stage,
             "device removal was reported; automatic recovery/replay is "
             "forbidden");
        return true;
    }
#if defined(_WIN32)
    PlatformState* state = platform_.get();
    if (state != nullptr && state->device != nullptr) {
        const HRESULT reason = state->device->GetDeviceRemovedReason();
        if (FAILED(reason)) {
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
            char message[112]{};
            std::snprintf(message, sizeof(message),
                          "ID3D12Device::GetDeviceRemovedReason reported removal (HRESULT 0x%08X)",
                          static_cast<unsigned>(reason));
#endif
            Fail(ExitCode::DeviceRemoved, "device", "device_removed", "device",
                 "available", "removed", stage, message);
            return true;
        }
    }
#endif
    return false;
}

bool PackagePlayer::CheckD3D12Validation(const char* stage) {
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
    (void)stage;
#endif
#if defined(_WIN32) && NW_PACKAGE_PLAYER_D3D12_VALIDATION
    PlatformState* state = platform_.get();
    if (state != nullptr && state->info_queue != nullptr &&
        HasValidationError(state->info_queue)) {
        Fail(ExitCode::D3D12ValidationError, "validation",
             "d3d12_validation_error", "validation_clean", "clean", "error",
             stage == nullptr ? "validation" : stage,
             "D3D12 debug layer reported an error or corruption message");
        return true;
    }
#else
    (void)stage;
#endif
    return false;
}

ExitCode PackagePlayer::RunInitializationInstructions() {
    // A bounded frame upload buffer is only needed for init.upload_resource.
#if defined(_WIN32)
    PlatformState* state = platform_.get();
    if (state == nullptr) {
        return Fail(ExitCode::PackageValidationFailed, "package_validation",
                    "platform_state_unavailable", "platform", "initialized",
                    "unavailable", "init.execute",
                    "initialization requires an initialized platform/device");
    }
    const auto require_operands =
        [this](const package::Instruction& instruction,
               std::size_t expected) -> bool {
        if (instruction.operands.size() == expected) return true;
        Fail(ExitCode::PackageValidationFailed, "package_validation",
             "package_instruction_operand_count", "operand_count",
             std::to_string(expected),
             std::to_string(instruction.operands.size()), "init.execute",
             "initialization instruction operand count is invalid");
        return false;
    };
#if NW06_COMPILE_GPU_INITIALIZATION
    ID3D12RootSignature* init_root_signature = nullptr;
    const package::RootSignatureRecord* init_root_record = nullptr;
    bool init_raster = false;
    std::array<std::uint32_t, package::kMaxRootSignatureDwordCost>
        init_constants{};
    std::uint32_t init_constant_count = 0u;
    std::vector<std::pair<std::uint32_t, D3D12_GPU_DESCRIPTOR_HANDLE>>
        init_tables;
    std::vector<std::pair<std::uint32_t, D3D12_RESOURCE_STATES>> init_bound_resources;
#endif
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
#include "package_player_retained_init.inl"
#endif
    for (const auto& instruction : package_.initialization) {
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
        if (package::IsRetainedInitGraphics(instruction.opcode)) {
            if (!record_retained_draw(instruction)) {
                if (last_exit_ != ExitCode::Success) return last_exit_;
                return Fail(ExitCode::CommandListRecordingFailed, "command_list", "retained_init_draw_failed",
                            "record", "owned graphics command", instruction.opcode, "init.execute",
                            "could not record the declared retained producer draw");
            }
            continue;
        }
        const ExitCode draw_status = submit_retained_draws();
        if (draw_status != ExitCode::Success) return draw_status;
#endif
        if (instruction.opcode == "init.create_resource") {
            if (!require_operands(instruction, 1u)) {
                return last_exit_;
            }
            if (instruction.operands[0].type !=
                package::OperandType::ResourceRef) {
                return Fail(ExitCode::PackageValidationFailed,
                            "package_validation",
                            "package_instruction_operand", "operand_type",
                            "resource_ref", "invalid", "init.execute",
                            "init.create_resource operand type is invalid");
            }
            const std::uint32_t resource_id = instruction.operands[0].u32;
            const ResourcePlacement* placement = plan_.Find(resource_id);
            if (placement == nullptr) {
                return Fail(ExitCode::ResourceAllocationFailed, "resource",
                            "resource_placement_missing", "resource_id",
                            std::to_string(resource_id), "missing",
                            "init.create_resource",
                            "resource has no validated non-aliased placement");
            }
            PlatformState::ResourceSlot* slot = nullptr;
            for (auto& candidate : state->resources) {
                if (candidate.resource_id == resource_id) {
                    slot = &candidate;
                    break;
                }
            }
            if (slot == nullptr) {
                return Fail(ExitCode::ResourceAllocationFailed, "resource",
                            "resource_slot_missing", "resource_id",
                            std::to_string(resource_id), "missing",
                            "init.create_resource",
                            "resource slot was not registered during swap-chain "
                            "and frame creation");
            }
            if (slot->resource != nullptr) {
                continue;
            }
            if (placement->descriptor.usage != "sampler") {
                const D3D12_RESOURCE_DESC desc =
                    MakeResourceDesc(placement->descriptor);
                D3D12_HEAP_PROPERTIES heap{};
                heap.Type = HeapTypeForUsage(placement->descriptor);
                const D3D12_RESOURCE_STATES initial =
                    InitialStateForUsage(placement->descriptor);
                const bool heap_resident =
                    state->package_heap != nullptr &&
                    placement->descriptor.usage != "readback" &&
                    placement->descriptor.usage != "sampler" &&
                    HeapTypeForUsage(placement->descriptor) ==
                        D3D12_HEAP_TYPE_DEFAULT;
                if (heap_resident) {
                    void* placed = nullptr;
                    std::string detail;
                    if (!CreateAliasedPlacedResource(
                            state->package_heap, *placement, &placed,
                            &detail) ||
                        placed == nullptr) {
                        return Fail(
                            ExitCode::ResourceAllocationFailed, "resource",
                            "placed_resource_failed", "resource",
                            placement->descriptor.name,
                            detail.empty() ? "placement failed" : detail,
                            "init.create_resource",
                            "placed-resource creation failed for the proven alias "
                            "offset");
                    }
                    slot->resource = static_cast<ID3D12Resource*>(placed);
                    slot->state = D3D12_RESOURCE_STATE_COMMON;
                } else {
                    if (FAILED(state->device->CreateCommittedResource(
                            &heap, D3D12_HEAP_FLAG_NONE, &desc, initial,
                            nullptr, IID_PPV_ARGS(&slot->resource))) ||
                        slot->resource == nullptr) {
                        return Fail(
                            ExitCode::ResourceAllocationFailed, "resource",
                            "committed_resource_failed", "resource",
                            placement->descriptor.name, "allocation failed",
                            "init.create_resource",
                            "CreateCommittedResource failed");
                    }
                    NoteEngineAllocation(placement->allocation_size_bytes, 0u,
                                         false, false, false);
                    slot->state = initial;
                }
            }
            if (slot->has_descriptor) {
                if (placement->descriptor.usage == "sampler") {
                    D3D12_SAMPLER_DESC sampler{};
                    sampler.Filter = D3D12_FILTER_MIN_MAG_MIP_LINEAR;
                    sampler.AddressU = D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
                    sampler.AddressV = D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
                    sampler.AddressW = D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
                    sampler.ComparisonFunc = D3D12_COMPARISON_FUNC_NEVER;
                    sampler.MaxLOD = D3D12_FLOAT32_MAX;
                    D3D12_CPU_DESCRIPTOR_HANDLE handle =
                        state->sampler_cpu_start;
                    handle.ptr += static_cast<SIZE_T>(slot->descriptor_index) *
                                  state->sampler_increment;
                    state->device->CreateSampler(&sampler, handle);
                    slot->cpu_handle = handle;
                    slot->gpu_handle = state->sampler_gpu_start;
                    slot->gpu_handle.ptr +=
                        static_cast<UINT64>(slot->descriptor_index) *
                        state->sampler_increment;
                } else if (slot->resource != nullptr) {
                    D3D12_CPU_DESCRIPTOR_HANDLE handle =
                        state->cbv_srv_uav_cpu_start;
                    handle.ptr += static_cast<SIZE_T>(slot->descriptor_index) *
                                  state->cbv_srv_uav_increment;
                    if (placement->descriptor.usage == "cbv") {
                        D3D12_CONSTANT_BUFFER_VIEW_DESC view{};
                        view.BufferLocation =
                            slot->resource->GetGPUVirtualAddress();
                        view.SizeInBytes = static_cast<UINT>(
                            std::max<std::uint64_t>(
                                256u,
                                (placement->descriptor.size_bytes + 255u) &
                                    ~255ull));
                        state->device->CreateConstantBufferView(&view, handle);
                    } else if (placement->descriptor.usage == "uav"
#if NW06_COMPILE_COMBINED_BINDINGS
                               || placement->descriptor.usage == "uav_srv"
#endif
                    ) {
                        D3D12_UNORDERED_ACCESS_VIEW_DESC view{};
                        if (placement->descriptor.kind == "buffer") {
                            // NW-03's compute output is a RWByteAddressBuffer.
                            // D3D12 requires a raw UAV: R32_TYPELESS with the
                            // RAW flag and a zero structure stride.  A typed or
                            // UNKNOWN-format structured view is invalid.
                            const bool raster_uint = (placement->descriptor.pass_family == "compute.nw06.raster_init" ||
                                package::IsRetainedInitFamily(placement->descriptor.pass_family) ||
                                package::IsRetainedOutputFamily(placement->descriptor.pass_family)) &&
                                placement->descriptor.format == "DXGI_FORMAT_R32_UINT";
                            view.Format = raster_uint ? DXGI_FORMAT_R32_UINT : DXGI_FORMAT_R32_TYPELESS;
                            view.ViewDimension = D3D12_UAV_DIMENSION_BUFFER;
                            view.Buffer.FirstElement = 0u;
                            view.Buffer.NumElements = static_cast<UINT>(
                                placement->descriptor.size_bytes /
                                sizeof(std::uint32_t));
                            view.Buffer.StructureByteStride = 0u;
                            view.Buffer.CounterOffsetInBytes = 0u;
                            view.Buffer.Flags = raster_uint ? D3D12_BUFFER_UAV_FLAG_NONE : D3D12_BUFFER_UAV_FLAG_RAW;
                        } else if (placement->descriptor.kind == "texture2d") {
                            view.Format = MapFormat(placement->descriptor.format);
                            if (placement->descriptor.array_size > 1u) {
                                view.ViewDimension =
                                    D3D12_UAV_DIMENSION_TEXTURE2DARRAY;
                                view.Texture2DArray.MipSlice = 0u;
                                view.Texture2DArray.FirstArraySlice = 0u;
                                view.Texture2DArray.ArraySize =
                                    placement->descriptor.array_size;
                                view.Texture2DArray.PlaneSlice = 0u;
                            } else {
                                view.ViewDimension =
                                    D3D12_UAV_DIMENSION_TEXTURE2D;
                                view.Texture2D.MipSlice = 0u;
                                view.Texture2D.PlaneSlice = 0u;
                            }
                        } else {
                            view.Format =
                                MapFormat(placement->descriptor.format);
                            view.ViewDimension =
                                D3D12_UAV_DIMENSION_TEXTURE3D;
                            view.Texture3D.MipSlice = 0u;
                            view.Texture3D.FirstWSlice = 0u;
                            view.Texture3D.WSize =
                                placement->descriptor.depth;
                        }
                        state->device->CreateUnorderedAccessView(
                            slot->resource, nullptr, &view, handle);
                    } else if (placement->descriptor.usage == "srv"
#if NW06_COMPILE_COMBINED_BINDINGS
                               || placement->descriptor.usage == "rtv_srv"
                               || placement->descriptor.usage == "dsv_srv"
#endif
                    ) {
                        D3D12_SHADER_RESOURCE_VIEW_DESC view{};
                        view.Shader4ComponentMapping =
                            D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
                        if (placement->descriptor.kind == "buffer") {
                            view.Format =
                                MapFormat(placement->descriptor.format);
                            view.ViewDimension = D3D12_SRV_DIMENSION_BUFFER;
                            view.Buffer.FirstElement = 0u;
                            view.Buffer.NumElements = static_cast<UINT>(
                                placement->descriptor.size_bytes /
                                std::max<std::uint32_t>(
                                    1u, BytesPerElement(
                                            placement->descriptor.format)));
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
                            if (package::IsRetainedGeometryRecipeResource(placement->descriptor) ||
                                package::IsRetainedPrototypeRecipeResource(placement->descriptor)) {
                                view.Format = DXGI_FORMAT_R32_TYPELESS;
                                view.Buffer.NumElements = static_cast<UINT>(placement->descriptor.size_bytes / 4u);
                                view.Buffer.StructureByteStride = 0u;
                                view.Buffer.Flags = D3D12_BUFFER_SRV_FLAG_RAW;
                            }
#endif
                        } else if (placement->descriptor.kind == "texture2d") {
                            view.Format = placement->descriptor.usage == "dsv_srv"
                                ? DXGI_FORMAT_R32_FLOAT : MapFormat(placement->descriptor.format);
                            if (placement->descriptor.array_size > 1u) {
                                view.ViewDimension =
                                    D3D12_SRV_DIMENSION_TEXTURE2DARRAY;
                                view.Texture2DArray.MostDetailedMip = 0u;
                                view.Texture2DArray.MipLevels =
                                    placement->descriptor.mip_levels;
                                view.Texture2DArray.FirstArraySlice = 0u;
                                view.Texture2DArray.ArraySize =
                                    placement->descriptor.array_size;
                                view.Texture2DArray.PlaneSlice = 0u;
                                view.Texture2DArray.ResourceMinLODClamp = 0.0f;
                            } else {
                                view.ViewDimension =
                                    D3D12_SRV_DIMENSION_TEXTURE2D;
                                view.Texture2D.MostDetailedMip = 0u;
                                view.Texture2D.MipLevels =
                                    placement->descriptor.mip_levels;
                                view.Texture2D.PlaneSlice = 0u;
                                view.Texture2D.ResourceMinLODClamp = 0.0f;
                            }
                        } else {
                            view.Format =
                                MapFormat(placement->descriptor.format);
                            view.ViewDimension =
                                D3D12_SRV_DIMENSION_TEXTURE3D;
                            view.Texture3D.MostDetailedMip = 0u;
                            view.Texture3D.MipLevels =
                                placement->descriptor.mip_levels;
                            view.Texture3D.ResourceMinLODClamp = 0.0f;
                        }
                        state->device->CreateShaderResourceView(
                            slot->resource, &view, handle);
                    }
                    slot->cpu_handle = handle;
                    slot->gpu_handle = state->cbv_srv_uav_gpu_start;
                    slot->gpu_handle.ptr +=
                        static_cast<UINT64>(slot->descriptor_index) *
                        state->cbv_srv_uav_increment;
#if NW06_COMPILE_COMBINED_BINDINGS
                    if ((placement->descriptor.usage == "rtv_srv" || placement->descriptor.usage == "dsv_srv") &&
                        slot->has_srv_descriptor) {
                        slot->srv_cpu_handle = handle;
                        slot->srv_gpu_handle = slot->gpu_handle;
                    }
                    if (placement->descriptor.usage == "uav_srv" &&
                        slot->has_srv_descriptor) {
                        D3D12_SHADER_RESOURCE_VIEW_DESC srv{};
                        srv.Shader4ComponentMapping =
                            D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
                        if (placement->descriptor.kind == "buffer") {
                            srv.Format =
                                MapFormat(placement->descriptor.format);
                            srv.ViewDimension = D3D12_SRV_DIMENSION_BUFFER;
                            srv.Buffer.FirstElement = 0u;
                            srv.Buffer.NumElements = static_cast<UINT>(
                                placement->descriptor.size_bytes /
                                std::max<std::uint32_t>(
                                    1u, BytesPerElement(
                                            placement->descriptor.format)));
                        } else if (placement->descriptor.kind == "texture2d") {
                            srv.Format =
                                MapFormat(placement->descriptor.format);
                            srv.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE2D;
                            srv.Texture2D.MostDetailedMip = 0u;
                            srv.Texture2D.MipLevels =
                                placement->descriptor.mip_levels;
                            srv.Texture2D.PlaneSlice = 0u;
                            srv.Texture2D.ResourceMinLODClamp = 0.0f;
                        } else {
                            srv.Format =
                                MapFormat(placement->descriptor.format);
                            srv.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE3D;
                            srv.Texture3D.MostDetailedMip = 0u;
                            srv.Texture3D.MipLevels =
                                placement->descriptor.mip_levels;
                            srv.Texture3D.ResourceMinLODClamp = 0.0f;
                        }
                        D3D12_CPU_DESCRIPTOR_HANDLE srv_handle =
                            state->cbv_srv_uav_cpu_start;
                        srv_handle.ptr +=
                            static_cast<SIZE_T>(slot->srv_descriptor_index) *
                            state->cbv_srv_uav_increment;
                        state->device->CreateShaderResourceView(
                            slot->resource, &srv, srv_handle);
                        slot->srv_cpu_handle = srv_handle;
                        slot->srv_gpu_handle =
                            state->cbv_srv_uav_gpu_start;
                        slot->srv_gpu_handle.ptr +=
                            static_cast<UINT64>(slot->srv_descriptor_index) *
                            state->cbv_srv_uav_increment;
                    }
#endif
                }
            }
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            if (slot->resource != nullptr && slot->has_rtv_descriptor) {
                D3D12_CPU_DESCRIPTOR_HANDLE handle =
                    state->package_rtv_cpu_start;
                handle.ptr +=
                    static_cast<SIZE_T>(slot->rtv_descriptor_index) *
                    state->package_rtv_increment;
                state->device->CreateRenderTargetView(slot->resource, nullptr,
                                                      handle);
                slot->rtv_cpu_handle = handle;
                slot->cpu_handle = handle;
            }
            if (slot->resource != nullptr && slot->has_dsv_descriptor) {
                D3D12_CPU_DESCRIPTOR_HANDLE handle =
                    state->package_dsv_cpu_start;
                handle.ptr +=
                    static_cast<SIZE_T>(slot->dsv_descriptor_index) *
                    state->package_dsv_increment;
                D3D12_DEPTH_STENCIL_VIEW_DESC view{};
                view.Format = DXGI_FORMAT_D32_FLOAT;
                view.ViewDimension = D3D12_DSV_DIMENSION_TEXTURE2D;
                state->device->CreateDepthStencilView(slot->resource,
                    placement->descriptor.usage == "dsv_srv" ? &view : nullptr, handle);
                slot->dsv_cpu_handle = handle;
                slot->cpu_handle = handle;
            }
#endif
        } else if (instruction.opcode == "init.create_root_signature") {
            if (!require_operands(instruction, 1u)) {
                return last_exit_;
            }
            if (instruction.operands[0].type !=
                package::OperandType::RootSignatureRef) {
                return Fail(ExitCode::PackageValidationFailed,
                            "package_validation",
                            "package_instruction_operand", "operand_type",
                            "root_signature_ref", "invalid", "init.execute",
                            "init.create_root_signature operand type is invalid");
            }
            const std::uint32_t root_id = instruction.operands[0].u32;
            const package::RootSignatureRecord* record = nullptr;
            for (const auto& candidate : package_.root_signatures) {
                if (candidate.root_signature_id == root_id) {
                    record = &candidate;
                    break;
                }
            }
            if (record == nullptr) {
                return Fail(ExitCode::RootSignatureCreationFailed, "pipeline",
                            "root_signature_record_missing", "root_signature",
                            std::to_string(root_id), "missing",
                            "init.create_root_signature",
                            "package carries no root-signature record");
            }
            if (force_root_signature_creation_failure_) {
                return Fail(ExitCode::RootSignatureCreationFailed, "pipeline",
                            "simulated_root_signature_failure",
                            "root_signature", std::to_string(root_id),
                            "simulated failure",
                            "init.create_root_signature",
                            "deterministic root-signature failure seam");
            }
            PlatformState::RootSlot root_slot{};
            root_slot.root_signature_id = root_id;
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
            const bool optionalRoot=whole_dxr_requested_ && root_id==whole_dxr::kWholeCommonRootId;
            if(optionalRoot){
                const auto call=whole_dxr::ExtendRoot(state->device,*record,&root_slot.root_signature);
                if(!call){
                    constexpr auto code=ExitCode::RootSignatureCreationFailed;
                    whole_dxr::ReportStartupCall(call,static_cast<int>(code),state->device);
                    return Fail(code,"pipeline","nw23_root_signature_failed","root_signature",std::to_string(root_id),
                                call.api?PipelineFailureDetails(call.hr,state->device):call.operation,
                                "init.create_root_signature","Whole-film DXR root layout, serialization or creation failed");
                }
            }
            const HRESULT root_hr=optionalRoot?S_OK:
                (record->blob.empty()?E_INVALIDARG:state->device->CreateRootSignature(
                    0u,record->blob.data(),record->blob.size(),IID_PPV_ARGS(&root_slot.root_signature)));
            if(FAILED(root_hr) || !root_slot.root_signature) {
                if(whole_dxr_requested_)
                    whole_dxr::ReportStartupCall(whole_dxr::StartupApi("root","create",root_hr,root_id),
                        static_cast<int>(ExitCode::RootSignatureCreationFailed),state->device);
#elif defined(NW13_INLINE_RAY)
            const HRESULT root_hr = root_id == film::kSampleRootId
                ? (record->family == "compute.math_noise" ? film::Root(state->device, &root_slot.root_signature) : E_INVALIDARG)
                : (record->blob.empty() ? E_INVALIDARG : state->device->CreateRootSignature(
                       0u, record->blob.data(), record->blob.size(), IID_PPV_ARGS(&root_slot.root_signature)));
            if (FAILED(root_hr) || root_slot.root_signature == nullptr) {
#elif defined(NW11_PRODUCTION_EXPERIMENT) && NW11_PRODUCTION_EXPERIMENT && (NW11_VARIANT_MESH || NW11_VARIANT_RAY)
            const HRESULT root_hr = record->family == "graphics.nw06.instanced"
                ? ::nw11::production::GraphicsRoot(state->device, &root_slot.root_signature)
                : (record->blob.empty() ? E_INVALIDARG : state->device->CreateRootSignature(
                    0u, record->blob.data(), record->blob.size(),
                    IID_PPV_ARGS(&root_slot.root_signature)));
            if (FAILED(root_hr) || root_slot.root_signature == nullptr) {
#else
            if (record->blob.empty() ||
                FAILED(state->device->CreateRootSignature(
                    0u, record->blob.data(), record->blob.size(),
                    IID_PPV_ARGS(&root_slot.root_signature))) ||
                root_slot.root_signature == nullptr) {
#endif
                return Fail(ExitCode::RootSignatureCreationFailed,
                            "pipeline", "root_signature_failed",
                            "root_signature", std::to_string(root_id),
                            "creation failed", "init.create_root_signature",
                            "ID3D12Device::CreateRootSignature failed");
            }
            state->root_signatures.push_back(root_slot);
        } else if (instruction.opcode == "init.create_pipeline") {
            if (!require_operands(instruction, 2u)) {
                return last_exit_;
            }
            if (instruction.operands[0].type !=
                    package::OperandType::ShaderRef ||
                instruction.operands[1].type !=
                    package::OperandType::RootSignatureRef) {
                return Fail(ExitCode::PackageValidationFailed,
                            "package_validation",
                            "package_instruction_operand", "operand_type",
                            "shader_ref,root_signature_ref", "invalid",
                            "init.execute",
                            "init.create_pipeline operand types are invalid");
            }
            const std::uint32_t shader_id = instruction.operands[0].u32;
            const std::uint32_t root_id = instruction.operands[1].u32;
            const package::ShaderRecord* shader = nullptr;
            for (const auto& candidate : package_.shaders) {
                if (candidate.shader_id == shader_id) {
                    shader = &candidate;
                    break;
                }
            }
            ID3D12RootSignature* root = nullptr;
            for (const auto& candidate : state->root_signatures) {
                if (candidate.root_signature_id == root_id) {
                    root = candidate.root_signature;
                    break;
                }
            }
            if (shader == nullptr || root == nullptr) {
                return Fail(ExitCode::PipelineStateCreationFailed, "pipeline",
                            "pipeline_dependency_missing", "pipeline",
                            std::to_string(shader_id),
                            shader == nullptr ? "shader missing"
                                              : "root signature missing",
                            "init.create_pipeline",
                            "compute pipeline dependencies are unavailable");
            }
            if (force_pipeline_creation_failure_) {
                return Fail(ExitCode::PipelineStateCreationFailed, "pipeline",
                            "simulated_pipeline_failure", "pipeline",
                            std::to_string(shader_id), "simulated failure",
                            "init.create_pipeline",
                            "deterministic pipeline creation failure seam");
            }
            if (shader->target != "cs_6_0") {
                return Fail(ExitCode::PipelineStateCreationFailed, "pipeline",
                            "unsupported_shader_target", "shader_target",
                            "cs_6_0", shader->target, "init.create_pipeline",
                            "minimal NW-04 player realizes compute pipelines");
            }
            D3D12_COMPUTE_PIPELINE_STATE_DESC pso_desc{};
            pso_desc.pRootSignature = root;
            pso_desc.CS.pShaderBytecode = shader->blob.data();
            pso_desc.CS.BytecodeLength = shader->blob.size();
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
            const auto* ray_variant=whole_dxr_requested_ ? whole_dxr::Find(whole_dxr_plan_,shader_id) : nullptr;
            if(ray_variant) pso_desc.CS={ray_variant->dxil.data(),ray_variant->dxil.size()};
#endif
#if defined(NW13_INLINE_RAY)
            if (shader_id == film::kSampleShaderId) pso_desc.CS = film::kShader;
#endif
            PlatformState::PipelineSlot pipeline{};
            pipeline.shader_id = shader_id;
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
            if (config_.profile_gpu_stages && config_.headless) {
                std::fprintf(stderr,"NW_GPU_STAGE_TRACE=pso_begin,%u\n",shader_id);
                std::fflush(stderr);
            }
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION && !defined(NW13_INLINE_RAY)
            // Logical stage IDs stay independent even when multiple cues use
            // the same Common executable. One COM reference belongs to each
            // registered ID, including across selective Studio reload/release.
            if (!state->cues.empty()) {
                for (const auto& other : state->pipelines) {
                    const auto previous = std::find_if(package_.shaders.begin(), package_.shaders.end(),
                        [&](const auto& sh) { return sh.shader_id == other.shader_id; });
                    if (other.pipeline_state && previous != package_.shaders.end() &&
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
                        // Equal Common payloads are not necessarily equal ray variants.
                        !ray_variant && (!whole_dxr_requested_ || !whole_dxr::Find(whole_dxr_plan_,other.shader_id)) &&
#endif
                        previous->root_signature_id == root_id && previous->target == shader->target &&
                        previous->blob == shader->blob) {
                        pipeline.pipeline_state = other.pipeline_state;
                        pipeline.pipeline_state->AddRef();
                        break;
                    }
                }
            }
#endif
            const HRESULT compute_hr =
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION && !defined(NW13_INLINE_RAY)
                pipeline.pipeline_state ? S_OK :
#endif
                state->device->CreateComputePipelineState(
                    &pso_desc, IID_PPV_ARGS(&pipeline.pipeline_state));
            if (FAILED(compute_hr) || pipeline.pipeline_state == nullptr) {
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
                if(whole_dxr_requested_)
                    whole_dxr::ReportStartupCall(whole_dxr::StartupApi("pso","create_compute_pipeline",compute_hr,shader_id),
                        static_cast<int>(ExitCode::PipelineStateCreationFailed),state->device);
#endif
                return Fail(ExitCode::PipelineStateCreationFailed, "pipeline",
                            "compute_pso_failed", "pipeline",
                            std::to_string(shader_id), PipelineFailureDetails(compute_hr, state->device),
                            "init.create_pipeline",
                            "CreateComputePipelineState failed for offline DXIL entry " +
                                shader->entry_point + " (" +
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
                                (ray_variant ? "cs_6_5" : shader->target) +
#else
                                shader->target +
#endif
                                ")");
            }
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
            if (config_.profile_gpu_stages && config_.headless) {
                std::fprintf(stderr,"NW_GPU_STAGE_TRACE=pso_end,%u\n",shader_id);
                std::fflush(stderr);
            }
#endif
            state->pipelines.push_back(pipeline);
        } else if (NW06_IF_RASTER(instruction.opcode == "init.create_graphics_pipeline" ||
                                 instruction.opcode == "init.create_graphics_pipeline_state")) {
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            const bool explicit_state = instruction.opcode == "init.create_graphics_pipeline_state";
            if (!require_operands(instruction, explicit_state ? 6u : 3u)) {
                return last_exit_;
            }
            if (instruction.operands[0].type !=
                    package::OperandType::ShaderRef ||
                instruction.operands[1].type !=
                    package::OperandType::ShaderRef ||
                instruction.operands[2].type !=
                    package::OperandType::RootSignatureRef) {
                return Fail(ExitCode::PackageValidationFailed,
                            "package_validation",
                            "package_instruction_operand", "operand_type",
                            "shader_ref,shader_ref,root_signature_ref",
                            "invalid", "init.execute",
                            "init.create_graphics_pipeline operand types are invalid");
            }
            const package::ResourceDescriptor* color_descriptor = nullptr;
            const package::ResourceDescriptor* depth_descriptor = nullptr;
            std::uint32_t raster_state = 0x0cu;
            const bool grouped_raster = explicit_state && std::any_of(package_.root_signatures.begin(), package_.root_signatures.end(),
                [&](const auto& record) {
                    return record.root_signature_id == instruction.operands[2].u32 &&
                        (record.convention == "graphics.nw06.raster_surface.v3" ||
                         record.convention == package::kRasterSourceSurface);
                });
            if (explicit_state) {
                if (instruction.operands[3].type != package::OperandType::ResourceRef ||
                    instruction.operands[4].type != package::OperandType::ResourceRef ||
                    instruction.operands[5].type != package::OperandType::U32) return ExitCode::PackageValidationFailed;
                raster_state = instruction.operands[5].u32;
                color_descriptor = FindPackageResource(package_, instruction.operands[3].u32);
                depth_descriptor = FindPackageResource(package_, instruction.operands[4].u32);
                const bool retained = color_descriptor != nullptr && package::IsRetainedSurfaceFamily(color_descriptor->pass_family);
                const bool valid_state = retained ? package::ValidRetainedStateForFamily(raster_state, color_descriptor->pass_family)
                                                  : package::ValidRasterPipelineState(raster_state, grouped_raster);
                if (!valid_state || color_descriptor == nullptr || depth_descriptor == nullptr ||
                    color_descriptor->kind != "texture2d" || (color_descriptor->usage != "rtv_srv" &&
                        !(retained && color_descriptor->usage == "rtv")) ||
                    color_descriptor->format != "DXGI_FORMAT_R8G8B8A8_UNORM" || depth_descriptor->kind != "texture2d" ||
                    (depth_descriptor->usage != "dsv" && !(retained && depth_descriptor->usage == "dsv_srv")) ||
                    depth_descriptor->format != "DXGI_FORMAT_D32_FLOAT" ||
                    color_descriptor->width != depth_descriptor->width || color_descriptor->height != depth_descriptor->height) {
                    return Fail(ExitCode::PackageValidationFailed, "package_validation", "package_raster_pipeline_state",
                                "pipeline", "legal LDR state and RGBA8/D32 pair", "invalid", "init.execute",
                                "explicit raster pipeline has unsupported state or attachments");
                }
            }
            const std::uint32_t vertex_id = instruction.operands[0].u32;
            const std::uint32_t pixel_id = instruction.operands[1].u32;
            const std::uint32_t root_id = instruction.operands[2].u32;
            const package::ShaderRecord* vertex = nullptr;
            const package::ShaderRecord* pixel = nullptr;
            for (const auto& candidate : package_.shaders) {
                if (candidate.shader_id == vertex_id) vertex = &candidate;
                if (candidate.shader_id == pixel_id) pixel = &candidate;
            }
            ID3D12RootSignature* root = nullptr;
            for (const auto& candidate : state->root_signatures) {
                if (candidate.root_signature_id == root_id) {
                    root = candidate.root_signature;
                    break;
                }
            }
            if (vertex == nullptr || pixel == nullptr || root == nullptr ||
                vertex->target != "vs_6_0" || pixel->target != "ps_6_0") {
                return Fail(ExitCode::PipelineStateCreationFailed, "pipeline",
                            "graphics_pipeline_dependency_missing", "pipeline",
                            std::to_string(vertex_id),
                            "missing or wrong shader/root", "init.create_graphics_pipeline",
                            "graphics pipeline dependencies are unavailable");
            }
#if defined(NW11_PRODUCTION_EXPERIMENT) && NW11_PRODUCTION_EXPERIMENT
            // A specialized package retains the pipeline ID for a displaced
            // stage but carries no bytecode in that slot.
            if (vertex->blob.empty() != bool(NW11_VARIANT_MESH) ||
                pixel->blob.empty() != bool(NW11_VARIANT_RAY || NW11_BASELINE_ANALYTIC)) {
                return Fail(ExitCode::PackageValidationFailed, "package_validation",
                            "nw11_shader_slots", "graphics bytecode", "specialized", "unexpected",
                            "init.create_graphics_pipeline", "Displaced shader slots do not match the linked specialization");
            }
#endif
            const D3D12_INPUT_ELEMENT_DESC input_layout[] = {
                {"POSITION", 0u, DXGI_FORMAT_R32G32B32_FLOAT, 0u, 0u,
                 D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0u},
                {"NORMAL", 0u, DXGI_FORMAT_R32G32B32_FLOAT, 0u, 12u,
                 D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0u},
                {"TEXCOORD", 0u, DXGI_FORMAT_R32G32_FLOAT, 0u, 24u,
                 D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0u},
            };
            D3D12_GRAPHICS_PIPELINE_STATE_DESC desc{};
            desc.pRootSignature = root;
            desc.VS.pShaderBytecode = vertex->blob.data();
            desc.VS.BytecodeLength = vertex->blob.size();
            desc.PS.pShaderBytecode = pixel->blob.data();
            desc.PS.BytecodeLength = pixel->blob.size();
            desc.InputLayout.pInputElementDescs = input_layout;
            desc.InputLayout.NumElements =
                static_cast<UINT>(std::size(input_layout));
            desc.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
            desc.RasterizerState.CullMode = (raster_state & 0x30u) == 0x10u ? D3D12_CULL_MODE_FRONT :
                (raster_state & 0x30u) == 0x20u ? D3D12_CULL_MODE_NONE : D3D12_CULL_MODE_BACK;
            desc.RasterizerState.FrontCounterClockwise = FALSE;
            desc.RasterizerState.DepthClipEnable = TRUE;
            desc.DepthStencilState.DepthEnable = (raster_state & 4u) != 0u;
            desc.DepthStencilState.DepthWriteMask = (raster_state & 8u) != 0u ?
                D3D12_DEPTH_WRITE_MASK_ALL : D3D12_DEPTH_WRITE_MASK_ZERO;
            desc.DepthStencilState.DepthFunc = D3D12_COMPARISON_FUNC_LESS_EQUAL;
            desc.DepthStencilState.StencilEnable = FALSE;
            auto& blend = desc.BlendState.RenderTarget[0];
            blend.RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
            const bool sampled_retained = explicit_state && color_descriptor != nullptr &&
                color_descriptor->pass_family == package::kRetainedSurfaceV4 &&
                raster_state == static_cast<std::uint32_t>(package::RetainedState::SampledMultiply2);
            const bool additive_retained = explicit_state && color_descriptor != nullptr &&
                color_descriptor->pass_family == package::kRetainedSurfaceV7 &&
                raster_state == static_cast<std::uint32_t>(package::RetainedState::Additive);
            const bool composition_retained = explicit_state && color_descriptor != nullptr &&
                (color_descriptor->pass_family == package::kRetainedSurfaceV8 || color_descriptor->pass_family == package::kRetainedSurfaceV9 || color_descriptor->pass_family == package::kRetainedSurfaceV10) &&
                package::ValidRetainedStateForFamily(raster_state, color_descriptor->pass_family);
            if (composition_retained) {
                using State = package::RetainedState;
                const auto kind = static_cast<State>(raster_state);
                const bool light = kind == State::LightBackV8;
                const bool post = kind == State::PostBackV8 || kind == State::PostFrontV8;
                const bool front = kind == State::BaseFrontV8 || kind == State::PostFrontV8;
                desc.RasterizerState.CullMode = front ? D3D12_CULL_MODE_FRONT : D3D12_CULL_MODE_BACK;
                desc.DepthStencilState.DepthEnable = TRUE;
                desc.DepthStencilState.DepthWriteMask = light || post ? D3D12_DEPTH_WRITE_MASK_ZERO : D3D12_DEPTH_WRITE_MASK_ALL;
                desc.DepthStencilState.DepthFunc = light || post ? D3D12_COMPARISON_FUNC_EQUAL : D3D12_COMPARISON_FUNC_LESS_EQUAL;
                if (kind == State::ShadowBackV8) blend.RenderTargetWriteMask = 0u;
                if (light || post) {
                    blend.BlendEnable = TRUE;
                    blend.SrcBlend = post ? D3D12_BLEND_DEST_COLOR : D3D12_BLEND_ONE;
                    blend.DestBlend = post ? D3D12_BLEND_SRC_COLOR : D3D12_BLEND_ONE;
                    blend.BlendOp = D3D12_BLEND_OP_ADD;
                    blend.SrcBlendAlpha = D3D12_BLEND_ZERO;
                    blend.DestBlendAlpha = D3D12_BLEND_ONE;
                    blend.BlendOpAlpha = D3D12_BLEND_OP_ADD;
                }
            } else if (package::ValidRetainedState(raster_state) || sampled_retained || additive_retained) {
                using State = package::RetainedState;
                const auto kind = static_cast<State>(raster_state);
                const bool equal = kind == State::Light || kind == State::Postlight;
                const bool darken = kind == State::Darken;
                desc.RasterizerState.CullMode = additive_retained ? D3D12_CULL_MODE_NONE : D3D12_CULL_MODE_BACK;
                desc.DepthStencilState.DepthEnable = TRUE;
                desc.DepthStencilState.DepthWriteMask = equal || darken || sampled_retained || additive_retained ? D3D12_DEPTH_WRITE_MASK_ZERO : D3D12_DEPTH_WRITE_MASK_ALL;
                desc.DepthStencilState.DepthFunc = equal ? D3D12_COMPARISON_FUNC_EQUAL : D3D12_COMPARISON_FUNC_LESS_EQUAL;
                if (kind == State::Shadow) blend.RenderTargetWriteMask = 0u;
                if (equal || darken || sampled_retained || additive_retained) {
                    blend.BlendEnable = TRUE;
                    blend.SrcBlend = darken ? D3D12_BLEND_ZERO : (kind == State::Postlight || sampled_retained ? D3D12_BLEND_DEST_COLOR : D3D12_BLEND_ONE);
                    blend.DestBlend = darken || kind == State::Postlight || sampled_retained ? D3D12_BLEND_SRC_COLOR : D3D12_BLEND_ONE;
                    blend.BlendOp = D3D12_BLEND_OP_ADD;
                    blend.SrcBlendAlpha = D3D12_BLEND_ZERO;
                    blend.DestBlendAlpha = D3D12_BLEND_ONE;
                    blend.BlendOpAlpha = D3D12_BLEND_OP_ADD;
                }
            } else if (explicit_state && (raster_state & 3u) == 1u) {
                blend.BlendEnable = TRUE;
                blend.SrcBlend = D3D12_BLEND_ONE;
                blend.DestBlend = D3D12_BLEND_ONE;
                blend.BlendOp = D3D12_BLEND_OP_ADD;
                blend.SrcBlendAlpha = D3D12_BLEND_ONE;
                blend.DestBlendAlpha = D3D12_BLEND_ONE;
                blend.BlendOpAlpha = D3D12_BLEND_OP_ADD;
            } else if (grouped_raster && (raster_state & 3u) == 2u) {
                blend.BlendEnable = TRUE;
                blend.SrcBlend = D3D12_BLEND_ONE;
                blend.DestBlend = D3D12_BLEND_INV_SRC_COLOR;
                blend.BlendOp = D3D12_BLEND_OP_ADD;
                blend.SrcBlendAlpha = D3D12_BLEND_ONE;
                blend.DestBlendAlpha = D3D12_BLEND_ZERO;
                blend.BlendOpAlpha = D3D12_BLEND_OP_ADD;
            }
            desc.SampleMask = UINT_MAX;
            desc.PrimitiveTopologyType =
                D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
            desc.NumRenderTargets = 1u;
            desc.RTVFormats[0] = explicit_state ? MapFormat(color_descriptor->format) : DXGI_FORMAT_R32G32B32A32_FLOAT;
            desc.DSVFormat = DXGI_FORMAT_D32_FLOAT;
            desc.SampleDesc.Count = 1u;
            PlatformState::PipelineSlot pipeline{};
            pipeline.shader_id = vertex_id;
            pipeline.explicit_indexed_mesh = explicit_state;
            if (explicit_state) {
                pipeline.color_resource = color_descriptor->resource_id;
                pipeline.depth_resource = depth_descriptor->resource_id;
            }
#if defined(NW11_PRODUCTION_EXPERIMENT) && NW11_PRODUCTION_EXPERIMENT
#if NW11_VARIANT_RAY
            desc.PS = ::nw11::production::Code(::kNw11SceneRayQueryDxil);
#elif NW11_BASELINE_ANALYTIC
            desc.PS = ::nw11::production::Code(::kNw11AnalyticReflectionDxil);
#endif
#endif
#if defined(NW11_PRODUCTION_EXPERIMENT) && NW11_PRODUCTION_EXPERIMENT && NW11_VARIANT_MESH
            if (FAILED(::nw11::production::MeshPipeline(state->device, desc, &pipeline.pipeline_state)) ||
                pipeline.pipeline_state == nullptr) {
#else
            if (FAILED(state->device->CreateGraphicsPipelineState(
                    &desc, IID_PPV_ARGS(&pipeline.pipeline_state))) ||
                pipeline.pipeline_state == nullptr) {
#endif
                return Fail(ExitCode::PipelineStateCreationFailed, "pipeline",
                            "graphics_pso_failed", "pipeline",
                            std::to_string(vertex_id), "creation failed",
                            "init.create_graphics_pipeline",
                            "CreateGraphicsPipelineState failed for offline DXIL");
            }
            state->pipelines.push_back(pipeline);
            if (state->indirect_signature == nullptr) {
                D3D12_INDIRECT_ARGUMENT_DESC argument{};
                argument.Type =
                    D3D12_INDIRECT_ARGUMENT_TYPE_DRAW_INDEXED;
                D3D12_COMMAND_SIGNATURE_DESC signature{};
                signature.ByteStride = static_cast<UINT>(
                    sizeof(D3D12_DRAW_INDEXED_ARGUMENTS));
                signature.NumArgumentDescs = 1u;
                signature.pArgumentDescs = &argument;
                if (FAILED(state->device->CreateCommandSignature(
                        &signature, nullptr,
                        IID_PPV_ARGS(&state->indirect_signature))) ||
                    state->indirect_signature == nullptr) {
                    return Fail(
                        ExitCode::PipelineStateCreationFailed, "pipeline",
                        "indirect_signature_failed", "command_signature",
                        "created", "failed", "init.create_graphics_pipeline",
                        "CreateCommandSignature(DRAW_INDEXED) failed");
                }
            }
#endif
        } else if (NW06_IF_GPU_INITIALIZATION(instruction.opcode == "init.set_root_signature")) {
#if NW06_COMPILE_GPU_INITIALIZATION
            if (!require_operands(instruction, 1u)) {
                return last_exit_;
            }
            if (instruction.operands[0].type !=
                package::OperandType::RootSignatureRef) {
                return Fail(ExitCode::PackageValidationFailed,
                            "package_validation",
                            "package_instruction_operand", "operand_type",
                            "root_signature_ref", "invalid",
                            "init.set_root_signature",
                            "init.set_root_signature operand is invalid");
            }
            init_root_signature = nullptr;
            for (const auto& candidate : state->root_signatures) {
                if (candidate.root_signature_id ==
                    instruction.operands[0].u32) {
                    init_root_signature = candidate.root_signature;
                    break;
                }
            }
            init_tables.clear();
            init_bound_resources.clear();
            init_root_record = FindRootSignatureRecord(package_, instruction.operands[0].u32);
            init_raster = init_root_record != nullptr && (init_root_record->family == "compute.nw06.raster_init" ||
                          package::IsRetainedInitFamily(init_root_record->family));
            if (init_raster) init_constant_count = 0u;
            if (init_root_signature == nullptr) {
                return Fail(ExitCode::RootSignatureCreationFailed, "pipeline",
                            "root_signature_missing", "root_signature",
                            std::to_string(instruction.operands[0].u32),
                            "missing", "init.set_root_signature",
                            "initialization root signature was not created");
            }
#endif
        } else if (NW06_IF_GPU_INITIALIZATION(
                       instruction.opcode == "init.set_root_constants")) {
#if NW06_COMPILE_GPU_INITIALIZATION
            if (!require_operands(instruction, 3u)) {
                return last_exit_;
            }
            if (instruction.operands[0].type != package::OperandType::U32 ||
                instruction.operands[1].type !=
                    package::OperandType::ResourceRef ||
                instruction.operands[2].type != package::OperandType::U32) {
                return Fail(ExitCode::PackageValidationFailed,
                            "package_validation",
                            "package_instruction_operand", "operand_types",
                            "u32,resource_ref,u32", "invalid",
                            "init.set_root_constants",
                            "initialization root constants operands are invalid");
            }
            init_constants.fill(0u);
            init_constant_count = std::min<std::uint32_t>(
                instruction.operands[2].u32,
                package::kMaxRootSignatureDwordCost);
            const std::uint32_t resource_id = instruction.operands[1].u32;
            const std::string prefix =
                "nw06.params." + std::to_string(resource_id) + ".";
            const bool prefixed = std::any_of(
                package_.parameters.begin(), package_.parameters.end(),
                [&](const package::ParameterRecord& parameter) {
                    return parameter.name.rfind(prefix, 0u) == 0u;
                });
            std::size_t offset = 0u;
            const std::size_t byte_limit =
                static_cast<std::size_t>(init_constant_count) * 4u;
            for (const auto& parameter : package_.parameters) {
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
                if (package::IsRasterInitializationType(parameter.type) ||
                    package::IsRetainedDrawsType(parameter.type) ||
                    (package::IsRetainedGeometryRecipeType(parameter.type) ||
                     parameter.type == package::kRetainedPrototypeRecipeType || package::IsRetainedShellImageType(parameter.type) || parameter.type == package::kRetainedSpatialType)) continue;
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
                if (parameter.type == "film_overlay_v1") continue;
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION || NW09_FORCE_STATEFUL_PACKAGE_MODEL
                if (parameter.type == "film_scene_v1") continue;
#endif
                if (prefixed && parameter.name.rfind(prefix, 0u) != 0u) {
                    continue;
                }
                if (offset >= byte_limit) break;
                const std::size_t copy_bytes = std::min(
                    parameter.value.size(), byte_limit - offset);
                std::memcpy(
                    reinterpret_cast<std::uint8_t*>(init_constants.data()) +
                        offset,
                    parameter.value.data(), copy_bytes);
                offset += copy_bytes;
            }
#endif
        } else if (NW06_IF_GPU_INITIALIZATION(instruction.opcode == "init.set_descriptor_table")) {
#if NW06_COMPILE_GPU_INITIALIZATION
            if (!require_operands(instruction, 3u)) {
                return last_exit_;
            }
            if (instruction.operands[0].type != package::OperandType::U32 ||
                instruction.operands[1].type != package::OperandType::String ||
                instruction.operands[2].type !=
                    package::OperandType::ResourceRef) {
                return Fail(ExitCode::PackageValidationFailed,
                            "package_validation",
                            "package_instruction_operand", "operand_types",
                            "u32,string,resource_ref", "invalid",
                            "init.set_descriptor_table",
                            "initialization descriptor table operands are invalid");
            }
            D3D12_GPU_DESCRIPTOR_HANDLE handle{};
            const std::uint32_t resource_id = instruction.operands[2].u32;
            const auto parameter = instruction.operands[0].u32;
            const auto* binding = init_raster ? FindRootBinding(*init_root_record, parameter) : nullptr;
            const bool read_srv = binding != nullptr && binding->usage == "srv";
            for (const auto& candidate : state->resources) {
                if (candidate.resource_id != resource_id ||
                    !candidate.has_descriptor) {
                    continue;
                }
                handle = candidate.gpu_handle;
#if NW06_COMPILE_COMBINED_BINDINGS
                if (read_srv && candidate.has_srv_descriptor) handle = candidate.srv_gpu_handle;
#endif
                break;
            }
            if (handle.ptr == 0u) {
                return Fail(ExitCode::ResourceAllocationFailed, "resource",
                            "descriptor_table_target_missing",
                            "descriptor_table_resource",
                            std::to_string(resource_id), "missing",
                            "init.set_descriptor_table",
                            "initialization descriptor target has no descriptor");
            }
            const auto usage_state = read_srv
                ? D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE : D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
            init_tables.emplace_back(parameter, handle);
            init_bound_resources.emplace_back(resource_id, usage_state);
#endif
        } else if (NW06_IF_GPU_INITIALIZATION(instruction.opcode == "init.dispatch")) {
#if NW06_COMPILE_GPU_INITIALIZATION
            if (!require_operands(instruction, 4u)) {
                return last_exit_;
            }
            if (instruction.operands[0].type != package::OperandType::U32 ||
                instruction.operands[1].type != package::OperandType::U32 ||
                instruction.operands[2].type != package::OperandType::U32 ||
                instruction.operands[3].type !=
                    package::OperandType::ShaderRef) {
                return Fail(ExitCode::PackageValidationFailed,
                            "package_validation",
                            "package_instruction_operand", "operand_types",
                            "u32,u32,u32,shader_ref", "invalid",
                            "init.dispatch",
                            "init.dispatch operands are invalid");
            }
            if (init_root_signature == nullptr || state->frames.empty() ||
                state->frames[0].command_list == nullptr) {
                return Fail(ExitCode::CommandListRecordingFailed,
                            "command_list", "init_dispatch_unavailable",
                            "command_list", "created", "unavailable",
                            "init.dispatch",
                            "initialization dispatch requires a root signature "
                            "and command list");
            }
            ID3D12PipelineState* pipeline = nullptr;
            for (const auto& candidate : state->pipelines) {
                if (candidate.shader_id == instruction.operands[3].u32) {
                    pipeline = candidate.pipeline_state;
                    break;
                }
            }
            if (pipeline == nullptr) {
                return Fail(ExitCode::PipelineStateCreationFailed, "pipeline",
                            "pipeline_missing", "shader_id",
                            std::to_string(instruction.operands[3].u32),
                            "missing", "init.dispatch",
                            "initialization pipeline was not created");
            }
            auto& frame = state->frames[0];
            if (frame.fence_value != 0u) {
                const ExitCode wait = WaitForFenceValue(
                    state->fence, frame.fence_value, state->fence_event,
                    kFenceTimeoutMs);
                if (wait != ExitCode::Success) return wait;
                frame.fence_value = 0u;
            }
            if (FAILED(frame.allocator->Reset()) ||
                FAILED(frame.command_list->Reset(frame.allocator, nullptr))) {
                return Fail(ExitCode::CommandListRecordingFailed,
                            "command_list", "command_list_reset_failed",
                            "reset", "succeeded", "failed", "init.dispatch",
                            "initialization command list reset failed");
            }
            ID3D12GraphicsCommandList* list = frame.command_list;
            ID3D12DescriptorHeap* heaps[1] = {state->cbv_srv_uav_heap};
            list->SetDescriptorHeaps(1u, heaps);
            for (const auto& [resource_id, usage_state] : init_bound_resources) {
                for (auto& slot : state->resources) {
                    if (slot.resource_id != resource_id ||
                        slot.resource == nullptr) {
                        continue;
                    }
                    if (slot.state != usage_state) {
                        D3D12_RESOURCE_BARRIER barrier{};
                        barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                        barrier.Transition.pResource = slot.resource;
                        barrier.Transition.StateBefore = slot.state;
                        barrier.Transition.StateAfter = usage_state;
                        barrier.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
                        list->ResourceBarrier(1u, &barrier);
                        slot.state = usage_state;
                    }
                }
            }
            list->SetComputeRootSignature(init_root_signature);
            if (init_constant_count > 0u) {
                list->SetComputeRoot32BitConstants(
                    0u, init_constant_count, init_constants.data(), 0u);
            }
            for (const auto& [root, handle] : init_tables) {
                list->SetComputeRootDescriptorTable(root, handle);
            }
            list->SetPipelineState(pipeline);
            list->Dispatch(instruction.operands[0].u32,
                           instruction.operands[1].u32,
                           instruction.operands[2].u32);
            if (init_raster) {
                for (const auto& [resource_id, usage_state] : init_bound_resources) {
                    if (usage_state != D3D12_RESOURCE_STATE_UNORDERED_ACCESS) continue;
                    for (const auto& slot : state->resources) {
                        if (slot.resource_id != resource_id || slot.resource == nullptr) continue;
                        D3D12_RESOURCE_BARRIER barrier{};
                        barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
                        barrier.UAV.pResource = slot.resource;
                        list->ResourceBarrier(1u, &barrier);
                    }
                }
            }
            if (FAILED(list->Close())) {
                return Fail(ExitCode::CommandListRecordingFailed,
                            "command_list", "command_list_close_failed",
                            "closed", "closed", "failed", "init.dispatch",
                            "initialization dispatch close failed");
            }
            ID3D12CommandList* lists[] = {list};
            state->queue->ExecuteCommandLists(1u, lists);
            const std::uint64_t fence_value = next_fence_value_++;
            if (FAILED(state->queue->Signal(state->fence, fence_value))) {
                return Fail(ExitCode::GpuSubmissionFailed,
                            "gpu_execution", "queue_signal_failed", "signal",
                            "succeeded", "failed", "init.dispatch",
                            "initialization dispatch queue Signal failed");
            }
            const ExitCode wait = WaitForFenceValue(
                state->fence, fence_value, state->fence_event,
                kFenceTimeoutMs);
            if (wait != ExitCode::Success) return wait;
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        } else if (instruction.opcode == "init.upload_history_state") {
            if (!require_operands(instruction, 2u) ||
                instruction.operands[0].type !=
                    package::OperandType::ResourceRef ||
                instruction.operands[1].type != package::OperandType::U32) {
                return last_exit_;
            }
            const std::uint32_t resource_id = instruction.operands[0].u32;
            const package::HistoryRecord* history = nullptr;
            for (const auto& candidate : package_.history) {
                if (candidate.state_id == instruction.operands[1].u32) {
                    history = &candidate;
                    break;
                }
            }
            if (history == nullptr) {
                return Fail(ExitCode::PackageValidationFailed,
                            "package_validation", "history_state_missing",
                            "state_id", std::to_string(instruction.operands[1].u32),
                            "missing", "init.upload_history_state",
                            "initial-state upload references an unknown History "
                            "state");
            }
            PlatformState::ResourceSlot* slot = nullptr;
            for (auto& candidate : state->resources) {
                if (candidate.resource_id == resource_id) {
                    slot = &candidate;
                    break;
                }
            }
            if (slot == nullptr || slot->resource == nullptr ||
                history->initial_state.empty()) {
                return Fail(ExitCode::ResourceAllocationFailed, "resource",
                            "history_upload_missing", "resource_id",
                            std::to_string(resource_id), "missing",
                            "init.upload_history_state",
                            "history state resource or initial bytes are missing");
            }
            const std::uint64_t upload_bytes = history->initial_state.size();
            if (state->frames.empty() || state->frames[0].upload == nullptr ||
                state->frames[0].upload_size < upload_bytes) {
                return Fail(ExitCode::ResourceAllocationFailed, "resource",
                            "frame_upload_ring_unavailable", "upload_bytes",
                            std::to_string(upload_bytes),
                            state->frames.empty() ||
                                    state->frames[0].upload == nullptr
                                ? "unavailable"
                                : std::to_string(
                                      state->frames[0].upload_size),
                            "init.upload_history_state",
                            "per-frame upload ring is too small for the "
                            "history initial state");
            }
            auto& frame = state->frames[0];
            if (frame.fence_value != 0u) {
                const ExitCode wait = WaitForFenceValue(
                    state->fence, frame.fence_value, state->fence_event,
                    kFenceTimeoutMs);
                if (wait != ExitCode::Success) return wait;
                frame.fence_value = 0u;
                ++stats_.upload_reuse_waits;
            }
            void* mapped = nullptr;
            D3D12_RANGE read_range{0u, 0u};
            if (FAILED(frame.upload->Map(0u, &read_range, &mapped)) ||
                mapped == nullptr) {
                return Fail(ExitCode::ResourceAllocationFailed, "resource",
                            "history_upload_map_failed", "mapped", "available",
                            "unavailable", "init.upload_history_state",
                            "history initial-state Map failed");
            }
            std::memcpy(mapped, history->initial_state.data(),
                        history->initial_state.size());
            D3D12_RANGE write_range{0u,
                                    static_cast<SIZE_T>(upload_bytes)};
            frame.upload->Unmap(0u, &write_range);
            if (frame.command_list == nullptr || frame.allocator == nullptr) {
                return Fail(ExitCode::CommandListRecordingFailed,
                            "command_list", "upload_command_list_unavailable",
                            "command_list", "created", "unavailable",
                            "init.upload_history_state",
                            "frame command list/allocator is unavailable");
            }
            if (FAILED(frame.allocator->Reset()) ||
                FAILED(frame.command_list->Reset(frame.allocator, nullptr))) {
                return Fail(ExitCode::CommandListRecordingFailed,
                            "command_list", "command_list_reset_failed",
                            "reset", "succeeded", "failed",
                            "init.upload_history_state",
                            "command list reset failed for history upload");
            }
            D3D12_RESOURCE_BARRIER to_copy{};
            to_copy.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            to_copy.Transition.pResource = slot->resource;
            to_copy.Transition.StateBefore = slot->state;
            to_copy.Transition.StateAfter = D3D12_RESOURCE_STATE_COPY_DEST;
            to_copy.Transition.Subresource =
                D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
            frame.command_list->ResourceBarrier(1u, &to_copy);
            frame.command_list->CopyBufferRegion(
                slot->resource, 0u, frame.upload, 0u, upload_bytes);
            const package::ResourceDescriptor* uploaded =
                FindPackageResource(package_, resource_id);
            if (uploaded == nullptr) {
                return Fail(ExitCode::PackageValidationFailed,
                            "package_validation", "history_upload_resource",
                            "resource_id", std::to_string(resource_id),
                            "missing", "init.upload_history_state",
                            "history state resource descriptor is missing");
            }
            const D3D12_RESOURCE_STATES final_state =
                WorkingStateForUsage(*uploaded);
            D3D12_RESOURCE_BARRIER to_work = to_copy;
            to_work.Transition.StateBefore = D3D12_RESOURCE_STATE_COPY_DEST;
            to_work.Transition.StateAfter = final_state;
            frame.command_list->ResourceBarrier(1u, &to_work);
            slot->state = final_state;
            if (FAILED(frame.command_list->Close())) {
                return Fail(ExitCode::CommandListRecordingFailed,
                            "command_list", "command_list_close_failed",
                            "closed", "closed", "failed",
                            "init.upload_history_state",
                            "history upload command list close failed");
            }
            ID3D12CommandList* lists[] = {frame.command_list};
            state->queue->ExecuteCommandLists(1u, lists);
            const std::uint64_t fence_value = next_fence_value_++;
            if (FAILED(state->queue->Signal(state->fence, fence_value))) {
                return Fail(ExitCode::GpuSubmissionFailed, "gpu_execution",
                            "queue_signal_failed", "signal", "succeeded",
                            "failed", "init.upload_history_state",
                            "history upload queue Signal failed");
            }
            frame.fence_value = fence_value;
#endif
        } else if (instruction.opcode == "init.upload_resource") {
            if (!require_operands(instruction, 1u)) {
                return last_exit_;
            }
            if (instruction.operands[0].type !=
                package::OperandType::ResourceRef) {
                return Fail(ExitCode::PackageValidationFailed,
                            "package_validation",
                            "package_instruction_operand", "operand_type",
                            "resource_ref", "invalid", "init.execute",
                            "init.upload_resource operand type is invalid");
            }
            const std::uint32_t resource_id = instruction.operands[0].u32;
            PlatformState::ResourceSlot* slot = nullptr;
            for (auto& candidate : state->resources) {
                if (candidate.resource_id == resource_id) {
                    slot = &candidate;
                    break;
                }
            }
            if (slot == nullptr || slot->resource == nullptr) {
                return Fail(ExitCode::ResourceAllocationFailed, "resource",
                            "upload_resource_missing", "resource_id",
                            std::to_string(resource_id), "missing",
                            "init.upload_resource",
                            "upload target resource was not created");
            }
            const ResourcePlacement* placement = plan_.Find(resource_id);
            if (placement == nullptr) {
                return Fail(ExitCode::ResourceAllocationFailed, "resource",
                            "upload_placement_missing", "resource_id",
                            std::to_string(resource_id), "missing",
                            "init.upload_resource",
                            "upload target has no validated placement");
            }
            if (placement->descriptor.kind != "buffer" &&
                placement->descriptor.kind != "texture2d") {
                return Fail(ExitCode::ResourceAllocationFailed, "resource",
                            "upload_kind_unsupported", "resource_kind",
                            "buffer|texture2d", placement->descriptor.kind,
                            "init.upload_resource",
                            "the minimal player uploads buffers and 2D textures");
            }
#if !NW05_COMPILE_PROCEDURAL_TEXTURE_UPLOAD
            if (placement->descriptor.kind == "texture2d") {
                return Fail(
                    ExitCode::PackageValidationFailed, "package_validation",
                    "specialized_texture_upload_not_retained",
                    "runtime_implementation", "procedural_texture_upload",
                    "not compiled", "init.upload_resource",
                    "the specialized player did not retain procedural "
                    "texture upload support");
            }
#endif
            const std::uint64_t upload_bytes =
                InitialUploadBytes(placement->descriptor);
            std::uint32_t row_pitch = 0u;
#if NW05_COMPILE_PROCEDURAL_TEXTURE_UPLOAD
            std::uint32_t texture_bytes_per_element = 0u;
            if (placement->descriptor.kind == "texture2d") {
                texture_bytes_per_element =
                    BytesPerElement(placement->descriptor.format);
                if (upload_bytes == 0u ||
                    texture_bytes_per_element == 0u) {
                    return Fail(ExitCode::ResourceAllocationFailed, "resource",
                                "upload_texture_format", "format",
                                "supported", placement->descriptor.format,
                                "init.upload_resource",
                                "texture upload format is unsupported");
                }
                row_pitch = static_cast<std::uint32_t>(RoundUp(
                    static_cast<std::uint64_t>(placement->descriptor.width) *
                        texture_bytes_per_element,
                    D3D12_TEXTURE_DATA_PITCH_ALIGNMENT));
            }
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION || NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            const package::ParameterRecord* immutable_payload = nullptr;
            const auto& upload_target = placement->descriptor;
            const bool raster_table = upload_target.pass_family == "compute.nw06.raster_init" &&
                upload_target.binding_slot == 8u && upload_target.usage == "srv";
            const bool retained_table = package::IsRetainedInitFamily(upload_target.pass_family) && upload_target.usage == "srv";
            const bool geometry_recipe = package::IsRetainedGeometryRecipeResource(upload_target);
            const bool prototype_recipe = package::IsRetainedPrototypeRecipeResource(upload_target);
            const auto shell_image_type=package::RetainedShellImagePayloadType(upload_target);
            const bool spatial_recipe = package::IsRetainedSpatialResource(upload_target);
            const auto cage_type = package::RasterCagePayloadType(upload_target);
            if (raster_table || !cage_type.empty() || retained_table
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
                || (!state->cues.empty() && upload_target.usage == "srv")
#endif
            ) {
                const auto name = "nw.buffer.init." + std::to_string(resource_id);
                const auto found = std::find_if(package_.parameters.begin(), package_.parameters.end(),
                    [&](const auto& p) {
                        if (p.name != name) return false;
                        if (spatial_recipe) return p.type == package::kRetainedSpatialType && p.parameter_id == resource_id &&
                            p.phase == "initialization" && p.component_count == upload_bytes / 4u;
                        if(!shell_image_type.empty())return p.type==shell_image_type && p.parameter_id==resource_id &&
                            p.phase=="initialization" && p.component_count==upload_bytes/4u;
                        if (prototype_recipe) return p.type == package::kRetainedPrototypeRecipeType && p.parameter_id == resource_id;
                        if (geometry_recipe) return package::IsRetainedGeometryRecipeType(p.type) &&
                            p.parameter_id == resource_id;
                        if (!cage_type.empty()) return p.type == cage_type && p.parameter_id == resource_id &&
                            p.phase == "initialization" && p.component_count == upload_bytes / 4u;
                        if (raster_table) return package::IsRasterPartsType(p.type);
                        if (retained_table && upload_target.pass_family == package::kRetainedInitV10)
                            return p.type == package::kRetainedDrawsTypeV10 || p.type == package::kRetainedDrawsTypeV11;
                        if (retained_table) return p.type == (upload_target.pass_family == package::kRetainedInitV9
                            ? package::kRetainedDrawsTypeV9 : upload_target.pass_family == package::kRetainedInitV8
                            ? package::kRetainedDrawsTypeV8 : upload_target.pass_family == package::kRetainedInitV7
                            ? package::kRetainedDrawsTypeV7 : upload_target.pass_family == package::kRetainedInitV6
                            ? package::kRetainedDrawsTypeV6 : upload_target.pass_family == package::kRetainedInitV5
                            ? package::kRetainedDrawsTypeV5 : upload_target.pass_family == package::kRetainedInitV4
                            ? package::kRetainedDrawsTypeV4 : upload_target.pass_family == package::kRetainedInitV3
                            ? package::kRetainedDrawsTypeV3 : upload_target.pass_family == package::kRetainedInitV2
                            ? package::kRetainedDrawsTypeV2 : package::kRetainedDrawsType);
                        return p.type == "film_scene_v1" || p.type == "film_overlay_v1";
                    });
                if (found == package_.parameters.end() || found->value.size() != upload_bytes)
                    return Fail(ExitCode::PackageValidationFailed, "package_validation",
                                "invalid_immutable_payload", "resource", name, "missing or wrong size",
                                "init.upload_resource", "immutable initialization payload does not match the SRV");
                immutable_payload = &*found;
            }
#endif
            if (state->frames.empty() || state->frames[0].upload == nullptr ||
                state->frames[0].upload_size <
                    upload_bytes) {
                return Fail(ExitCode::ResourceAllocationFailed, "resource",
                            "frame_upload_ring_unavailable", "upload_bytes",
                            std::to_string(upload_bytes),
                            state->frames.empty() || state->frames[0].upload ==
                                    nullptr
                                ? "unavailable"
                                : std::to_string(
                                      state->frames[0].upload_size),
                            "init.upload_resource",
                            "per-frame upload ring is missing or too small");
            }
            // The ring is owned by frame slot 0 during initialization.  If a
            // previous initialization upload is still in flight, wait on that
            // slot's fence before rewriting the mapped region.
            auto& frame = state->frames[0];
            if (frame.fence_value != 0u) {
                const ExitCode wait = WaitForFenceValue(
                    state->fence, frame.fence_value, state->fence_event,
                    kFenceTimeoutMs);
                if (wait != ExitCode::Success) {
                    return Fail(wait, "gpu_execution", "fence_wait_failed",
                                "fence", "completed", "timeout_or_failure",
                                "init.upload_resource",
                                "waiting for upload-ring ownership failed");
                }
                frame.fence_value = 0u;
                ++stats_.upload_reuse_waits;
            }
            void* mapped = nullptr;
            D3D12_RANGE read_range{0u, 0u};
            if (FAILED(frame.upload->Map(0u, &read_range, &mapped)) ||
                mapped == nullptr) {
                return Fail(ExitCode::ResourceAllocationFailed, "resource",
                            "upload_map_failed", "mapped", "available",
                            "unavailable", "init.upload_resource",
                            "per-frame upload ring Map failed");
            }
            std::memset(mapped, 0, static_cast<std::size_t>(upload_bytes));
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION || NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            if (immutable_payload != nullptr) {
                std::memcpy(mapped, immutable_payload->value.data(), immutable_payload->value.size());
            } else
#endif
#if NW05_COMPILE_PROCEDURAL_TEXTURE_UPLOAD
            if (placement->descriptor.kind == "texture2d") {
                std::uint32_t seed = 0u;
                if (!TextureSeedForResource(package_, resource_id, &seed)) {
                    frame.upload->Unmap(0u, nullptr);
                    return Fail(
                        ExitCode::PackageValidationFailed,
                        "package_validation", "texture_seed_missing",
                        "texture_seed", "present", "missing",
                        "init.upload_resource",
                        "procedural texture upload has no resource-bound seed");
                }
                auto hash_pixel = [seed](std::uint32_t x,
                                         std::uint32_t y) {
                    std::uint32_t value =
                        seed ^ (x * 0x9e3779b9u) ^
                        (y * 0x85ebca6bu);
                    value ^= value >> 16u;
                    value *= 0x7feb352du;
                    value ^= value >> 15u;
                    value *= 0x846ca68bu;
                    value ^= value >> 16u;
                    return value;
                };
                auto* bytes = static_cast<std::uint8_t*>(mapped);
                for (std::uint32_t y = 0u;
                     y < placement->descriptor.height; ++y) {
                    std::uint8_t* row =
                        bytes + static_cast<std::size_t>(y) * row_pitch;
                    for (std::uint32_t x = 0u;
                         x < placement->descriptor.width; ++x) {
                        const std::uint32_t value = hash_pixel(x, y);
                        bool pixel_written = false;
#if NW05_COMPILE_PROCEDURAL_TEXTURE_R8
                        if (placement->descriptor.format ==
                            "DXGI_FORMAT_R8G8B8A8_UNORM") {
                            std::uint8_t* pixel =
                                row + static_cast<std::size_t>(x) * 4u;
                            pixel[0] =
                                static_cast<std::uint8_t>(value & 0xFFu);
                            pixel[1] = static_cast<std::uint8_t>(
                                (value >> 8u) & 0xFFu);
                            pixel[2] = static_cast<std::uint8_t>(
                                (value >> 16u) & 0xFFu);
                            pixel[3] = 0xFFu;
                            pixel_written = true;
                        }
#endif
#if NW05_COMPILE_PROCEDURAL_TEXTURE_RGBA32F
                        if (!pixel_written &&
                            placement->descriptor.format ==
                                "DXGI_FORMAT_R32G32B32A32_FLOAT") {
                            const float channels[4] = {
                                static_cast<float>(value & 0xFFu) / 255.0f,
                                static_cast<float>((value >> 8u) & 0xFFu) /
                                    255.0f,
                                static_cast<float>((value >> 16u) & 0xFFu) /
                                    255.0f,
                                1.0f,
                            };
                            std::memcpy(
                                row + static_cast<std::size_t>(x) *
                                          sizeof(channels),
                                channels, sizeof(channels));
                            pixel_written = true;
                        }
#endif
                        if (!pixel_written) {
                            frame.upload->Unmap(0u, nullptr);
                            return Fail(
                                ExitCode::PackageValidationFailed,
                                "package_validation",
                                "texture_format_unsupported", "format",
                                "format retained by specialized player",
                                placement->descriptor.format,
                                "init.upload_resource",
                                "procedural texture format was not retained "
                                "by the specialized build");
                        }
                    }
                }
            } else
#endif
            {
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION || NW09_FORCE_STATEFUL_PACKAGE_MODEL
                const auto table = std::find_if(package_.parameters.begin(),package_.parameters.end(),
                    [](const package::ParameterRecord& p){ return p.type=="film_scene_v1"; });
                if (resource_id==6u && table!=package_.parameters.end()) {
                    std::memcpy(mapped,table->value.data(),table->value.size());
                } else
#endif
                {
                    std::size_t offset = 0u;
                    for (const auto& parameter : package_.parameters) {
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
                        if (package::IsRasterInitializationType(parameter.type) ||
                            package::IsRetainedDrawsType(parameter.type) ||
                            (package::IsRetainedGeometryRecipeType(parameter.type) ||
                     parameter.type == package::kRetainedPrototypeRecipeType || package::IsRetainedShellImageType(parameter.type) || parameter.type == package::kRetainedSpatialType)) continue;
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
                        if (parameter.type == "film_overlay_v1") continue;
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION || NW09_FORCE_STATEFUL_PACKAGE_MODEL
                        if (parameter.type == "film_scene_v1") continue;
#endif
                        if (offset + parameter.value.size() > upload_bytes) break;
                        std::memcpy(
                            static_cast<std::uint8_t*>(mapped) + offset,
                            parameter.value.data(), parameter.value.size());
                        offset += parameter.value.size();
                    }
                }
            }
            D3D12_RANGE write_range{0u,
                                    static_cast<SIZE_T>(upload_bytes)};
            frame.upload->Unmap(0u, &write_range);

            if (frame.command_list == nullptr || frame.allocator == nullptr) {
                return Fail(ExitCode::CommandListRecordingFailed,
                            "command_list", "upload_command_list_unavailable",
                            "command_list", "created", "unavailable",
                            "init.upload_resource",
                            "frame command list/allocator is unavailable");
            }
            if (FAILED(frame.allocator->Reset()) ||
                FAILED(frame.command_list->Reset(frame.allocator, nullptr))) {
                return Fail(ExitCode::CommandListRecordingFailed,
                            "command_list", "command_list_reset_failed",
                            "reset", "succeeded", "failed",
                            "init.upload_resource",
                            "command list reset failed for initialization upload");
            }
            D3D12_RESOURCE_BARRIER to_copy{};
            to_copy.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            to_copy.Transition.pResource = slot->resource;
            to_copy.Transition.StateBefore = slot->state;
            to_copy.Transition.StateAfter = D3D12_RESOURCE_STATE_COPY_DEST;
            to_copy.Transition.Subresource =
                D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
            frame.command_list->ResourceBarrier(1u, &to_copy);
            if (placement->descriptor.kind == "buffer") {
                frame.command_list->CopyBufferRegion(
                    slot->resource, 0u, frame.upload, 0u,
                    placement->descriptor.size_bytes);
            } else {
                D3D12_TEXTURE_COPY_LOCATION source{};
                source.pResource = frame.upload;
                source.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
                source.PlacedFootprint.Offset = 0u;
                source.PlacedFootprint.Footprint.Format =
                    MapFormat(placement->descriptor.format);
                source.PlacedFootprint.Footprint.Width =
                    placement->descriptor.width;
                source.PlacedFootprint.Footprint.Height =
                    placement->descriptor.height;
                source.PlacedFootprint.Footprint.Depth = 1u;
                source.PlacedFootprint.Footprint.RowPitch = row_pitch;
                D3D12_TEXTURE_COPY_LOCATION destination{};
                destination.pResource = slot->resource;
                destination.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
                destination.SubresourceIndex = 0u;
                frame.command_list->CopyTextureRegion(
                    &destination, 0u, 0u, 0u, &source, nullptr);
            }
            const D3D12_RESOURCE_STATES final_state =
                WorkingStateForUsage(placement->descriptor);
            D3D12_RESOURCE_BARRIER to_work = to_copy;
            to_work.Transition.StateBefore = D3D12_RESOURCE_STATE_COPY_DEST;
            to_work.Transition.StateAfter = final_state;
            frame.command_list->ResourceBarrier(1u, &to_work);
            slot->state = final_state;
            if (FAILED(frame.command_list->Close())) {
                return Fail(ExitCode::CommandListRecordingFailed,
                            "command_list", "command_list_close_failed",
                            "closed", "closed", "failed",
                            "init.upload_resource",
                            "command list close failed");
            }
            ID3D12CommandList* lists[] = {frame.command_list};
            state->queue->ExecuteCommandLists(1u, lists);
            const std::uint64_t fence_value = next_fence_value_++;
            if (FAILED(state->queue->Signal(state->fence, fence_value))) {
                return Fail(ExitCode::GpuSubmissionFailed,
                            "gpu_execution", "queue_signal_failed", "signal",
                            "succeeded", "failed", "init.upload_resource",
                            "queue Signal failed");
            }
            frame.fence_value = fence_value;
        }
    }
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
    const ExitCode draw_status = submit_retained_draws();
    if (draw_status != ExitCode::Success) return draw_status;
#endif
    // Initialization is complete only when the ordered upload/copy submissions
    // have retired.  This also releases upload-ring ownership to the frame
    // ring before the first render tick.
    {
        const ExitCode wait = WaitForAllFrames("initialization_complete");
        if (wait != ExitCode::Success) return wait;
    }
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    if(whole_dxr_requested_) {
        auto& frame=state->frames.front();
        whole_dxr::ComPtr<ID3D12GraphicsCommandList4> list4;
        const HRESULT list_hr=frame.command_list->QueryInterface(IID_PPV_ARGS(&list4));
        if(FAILED(list_hr)){
            const auto code=list_hr==E_NOINTERFACE?ExitCode::OptionalFeatureUnsupported:ExitCode::CommandListRecordingFailed;
            whole_dxr::ReportStartupCall(whole_dxr::StartupApi("as_submit","query_list4",list_hr),static_cast<int>(code),state->device);
            return Fail(code,"capability","nw23_command_list4_unavailable","DXR","ID3D12GraphicsCommandList4",
                        PipelineFailureDetails(list_hr,state->device),"init.nw23","Inline ray command interface unavailable");
        }
        const HRESULT allocatorHr=frame.allocator->Reset();
        const HRESULT resetHr=FAILED(allocatorHr)?allocatorHr:frame.command_list->Reset(frame.allocator,nullptr);
        if(FAILED(resetHr)){
            constexpr auto code=ExitCode::CommandListRecordingFailed;
            whole_dxr::ReportStartupCall(whole_dxr::StartupApi("as_submit",FAILED(allocatorHr)?"reset_allocator":"reset_list",resetHr),
                                        static_cast<int>(code),state->device);
            return Fail(code,"command_list","nw23_as_reset_failed","DXR",
                        "reset",PipelineFailureDetails(resetHr,state->device),"init.nw23","Acceleration build command list could not reset");
        }
        auto& native=state->whole_ray;
        if(!native.Record(state->device,list4.Get(),state->queue,whole_dxr_plan_)){
            constexpr auto code=ExitCode::ResourceAllocationFailed;
            whole_dxr::ReportStartupCall(native.failure,static_cast<int>(code),state->device);
            return Fail(code,"resource","nw23_as_setup_failed","DXR",
                        "static acceleration structures and timestamp query",native.failure.operation,"init.nw23","Acceleration setup failed");
        }
        NoteEngineAllocation(native.peak,0,false,false,false);
        const auto budget=CheckMemoryBudget("nw23_as_peak");
        if(budget!=ExitCode::Success) return budget;
        const HRESULT closeHr=frame.command_list->Close();
        if(FAILED(closeHr)){
            constexpr auto code=ExitCode::CommandListRecordingFailed;
            whole_dxr::ReportStartupCall(whole_dxr::StartupApi("as_submit","close_list",closeHr),static_cast<int>(code),state->device);
            return Fail(code,"command_list","nw23_as_close_failed","DXR",
                        "closed",PipelineFailureDetails(closeHr,state->device),"init.nw23","Acceleration build recording could not close");
        }
        ID3D12CommandList* commands[]={frame.command_list};
        state->queue->ExecuteCommandLists(1,commands);
        frame.fence_value=next_fence_value_++;
        const HRESULT signalHr=state->queue->Signal(state->fence,frame.fence_value);
        if(FAILED(signalHr)){
            constexpr auto code=ExitCode::GpuSubmissionFailed;
            whole_dxr::ReportStartupCall(whole_dxr::StartupApi("as_submit","signal",signalHr),static_cast<int>(code),state->device);
            return Fail(code,"gpu_execution","nw23_as_signal_failed","DXR",
                        "signaled",PipelineFailureDetails(signalHr,state->device),"init.nw23","Acceleration submission did not signal");
        }
        const auto wait=WaitForAllFrames("nw23_as_build");
        if(wait!=ExitCode::Success){
            whole_dxr::ReportStartupCall(whole_dxr::StartupCheck("as_submit","retire"),static_cast<int>(wait),state->device);
            return wait;
        }
        if(!native.Finish()){
            constexpr auto code=ExitCode::ComputeVerificationFailed;
            whole_dxr::ReportStartupCall(native.failure,static_cast<int>(code),state->device);
            return Fail(code,"gpu_execution","nw23_as_timing_failed","DXR",
                        "valid GPU timestamps",native.failure.operation,"init.nw23","Acceleration build timestamp readback failed");
        }
        RemoveEngineResourceAllocation(native.peak-native.retained);
        whole_dxr_ready_=true;
    }
#endif
#if defined(NW13_INLINE_RAY)
    {
        auto& frame = state->frames.front();
        if (FAILED(frame.allocator->Reset()) ||
            FAILED(frame.command_list->Reset(frame.allocator, nullptr)) ||
            !state->film_ray.Record(state->device, frame.command_list) ||
            FAILED(frame.command_list->Close())) {
            return Fail(ExitCode::ResourceAllocationFailed, "resource", "nw13_acceleration_setup",
                        "inline_ray", "recorded within budget", "failed", "initialization_complete",
                        "NW-13 swept acceleration structure setup failed");
        }
        ID3D12CommandList* commands[] = {frame.command_list};
        state->queue->ExecuteCommandLists(1, commands);
        frame.fence_value = next_fence_value_++;
        if (FAILED(state->queue->Signal(state->fence, frame.fence_value))) {
            return Fail(ExitCode::GpuSubmissionFailed, "gpu_execution", "nw13_acceleration_signal",
                        "inline_ray", "submitted", "failed", "initialization_complete",
                        "NW-13 acceleration structure submission failed");
        }
        const auto wait = WaitForAllFrames("nw13_acceleration_build");
        if (wait != ExitCode::Success) return wait;
        NoteEngineAllocation(state->film_ray.bytes, state->film_ray.upload, false, false, false);
        std::printf("NW13_AS_COMMITTED_BYTES=%llu\n",
                    static_cast<unsigned long long>(state->film_ray.bytes + state->film_ray.upload));
    }
#endif
#if defined(NW11_PRODUCTION_EXPERIMENT) && NW11_PRODUCTION_EXPERIMENT && NW11_VARIANT_RAY
    // Reuse the production queue and retirement path for the one-time
    // graph-generated instance readback. All optional allocations use the
    // same adapter allocation-info accounting as the common package.
    const auto note = [this](std::uint64_t bytes, bool upload) {
        NoteEngineAllocation(upload ? 0u : bytes, upload ? bytes : 0u, false, false, false);
    };
    if (FAILED(::nw11::production::PrepareRay(*state, note)) || state->frames.empty()) {
        return Fail(ExitCode::ResourceAllocationFailed, "resource", "nw11_ray_allocation_failed",
                    "ray_resources", "created", "failed", "initialization_complete",
                    "Could not prepare graph-derived acceleration-structure resources");
    }
    {
        auto& frame = state->frames.front();
        if (FAILED(frame.allocator->Reset()) ||
            FAILED(frame.command_list->Reset(frame.allocator, nullptr)) ||
            FAILED(::nw11::production::CopyInstances(*state, frame.command_list)) ||
            FAILED(frame.command_list->Close())) {
            return Fail(ExitCode::CommandListRecordingFailed, "command_list", "nw11_instance_copy_failed",
                        "instance_copy", "recorded", "failed", "initialization_complete",
                        "Could not record graph instance readback");
        }
        ID3D12CommandList* lists[] = {frame.command_list};
        state->queue->ExecuteCommandLists(1u, lists);
        const std::uint64_t fence_value = next_fence_value_++;
        if (FAILED(state->queue->Signal(state->fence, fence_value))) {
            return Fail(ExitCode::GpuSubmissionFailed, "gpu_execution", "nw11_instance_signal_failed",
                        "fence", "signaled", "failed", "initialization_complete", "Instance copy signal failed");
        }
        frame.fence_value = fence_value;
        const ExitCode wait = WaitForAllFrames("nw11_instance_copy");
        if (wait != ExitCode::Success) return wait;
        if (FAILED(::nw11::production::PopulateInstances(state->nw11_ray))) {
            return Fail(ExitCode::ResourceAllocationFailed, "resource", "nw11_instances_failed",
                        "instance_descriptors", "populated", "failed", "initialization_complete",
                        "Could not populate TLAS instance descriptors from generated instance data");
        }
    }
#endif
#else
    // Host simulation still executes the same ordered initialization contract.
    std::array<bool, kMaxFramesInFlight> upload_slots_used{};
    for (const auto& instruction : package_.initialization) {
        if (instruction.opcode == "init.create_resource") {
            const ResourcePlacement* placement =
                plan_.Find(instruction.operands[0].u32);
            if (placement == nullptr) {
                return Fail(ExitCode::ResourceAllocationFailed, "resource",
                            "resource_placement_missing", "resource_id",
                            std::to_string(instruction.operands[0].u32),
                            "missing", "init.create_resource",
                            "resource has no validated non-aliased placement");
            }
            NoteEngineAllocation(placement->allocation_size_bytes, 0u, false,
                                 false, false);
            if (placement->descriptor.usage == "sampler") {
                NoteEngineAllocation(0u, 0u, true, false, false);
            } else if (ResourceNeedsCbvSrvUavDescriptor(
                           package_, placement->descriptor)) {
                NoteEngineAllocation(0u, 0u, true, false, false);
            }
        } else if (instruction.opcode == "init.create_root_signature" &&
                   force_root_signature_creation_failure_) {
            return Fail(ExitCode::RootSignatureCreationFailed, "pipeline",
                        "simulated_root_signature_failure", "root_signature",
                        std::to_string(instruction.operands[0].u32),
                        "simulated failure", "init.create_root_signature",
                        "deterministic root-signature failure seam");
        } else if (instruction.opcode == "init.create_pipeline" &&
                   force_pipeline_creation_failure_) {
            return Fail(ExitCode::PipelineStateCreationFailed, "pipeline",
                        "simulated_pipeline_failure", "pipeline",
                        std::to_string(instruction.operands[0].u32),
                        "simulated failure", "init.create_pipeline",
                        "deterministic pipeline creation failure seam");
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        } else if (instruction.opcode == "init.upload_history_state") {
            if (instruction.operands.size() != 2u ||
                instruction.operands[0].type != package::OperandType::ResourceRef ||
                instruction.operands[1].type != package::OperandType::U32) {
                return Fail(ExitCode::PackageValidationFailed, "package_validation",
                            "history_upload_operands", "operands", "resource_ref,u32",
                            "invalid", "init.upload_history_state", "invalid History upload operands");
            }
            const package::HistoryRecord* history = nullptr;
            for (const auto& candidate : package_.history) {
                if (candidate.state_id == instruction.operands[1].u32) {
                    history = &candidate;
                    break;
                }
            }
            if (history == nullptr || history->initial_state.empty() ||
                FindPackageResource(package_, instruction.operands[0].u32) ==
                    nullptr) {
                return Fail(ExitCode::PackageValidationFailed,
                            "package_validation", "history_upload_missing",
                            "state_id",
                            std::to_string(instruction.operands[1].u32),
                            "missing", "init.upload_history_state",
                            "history initial-state upload is incomplete");
            }
#endif
        } else if (instruction.opcode == "init.upload_resource") {
            // Initialization owns frame slot 0's upload ring, matching the
            // native path.
            const std::size_t slot = 0u;
            if (upload_slots_used[slot]) {
                ++stats_.upload_reuse_waits;
            }
            upload_slots_used[slot] = true;
        }
    }
    NoteEngineAllocation(0u, 0u, false, true, false);
#endif
    // Initialization (including the NW-08 authoring hot-reload path) is the
    // authoritative reset boundary for temporal state.  The initial-state
    // bytes were just re-uploaded into both ping-pong resources, so the
    // simulation counter must be rewound with them.  Leaving it at a previous
    // preview's tick makes the next render execute zero steps and present the
    // new package's initial state.
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    sampled_history_cache_ = {};
    history_simulation_tick_ = 0u;
    history_pending_ticks_ = 0u;
    history_steps_executed_ = 0u;
    history_loop_resets_ = 0u;
#endif
    return ExitCode::Success;
}

std::uint64_t PackagePlayer::EffectiveTimelineTick(
    std::uint64_t tick) const noexcept {
    if (timeline_duration_ticks_ == 0u) {
        return tick;
    }
    return tick % timeline_duration_ticks_;
}

#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
bool PackagePlayer::SelectFrameRange(std::uint64_t tick, FrameSelection& out) {
    out.count = frame_ops_.size();
    out.tick = EffectiveTimelineTick(tick);
    if (platform_ != nullptr && !platform_->cues.empty()) {
        const auto& cues = platform_->cues;
        const auto active = std::partition_point(cues.begin(), cues.end(),
            [tick](const auto& cue) { return cue.end <= tick; });
        if (active == cues.end() || tick < active->begin) {
            Fail(ExitCode::InvalidArguments, "timeline", "tick_outside_cue_schedule",
                 "tick", "[0," + std::to_string(cues.back().end) + ")", std::to_string(tick),
                 "renderAtTick", "there is no scene or credit at this absolute tick");
            return false;
        }
        out.first = active->first;
        out.count = active->past - active->first;
        out.tick = active->local + (tick - active->begin);
        out.global_clock_op = active->global_clock_op;
        out.composed = true;
    }
    return true;
}
#endif

ExitCode PackagePlayer::ExecuteFrameInstructions(std::uint64_t tick) {
#if defined(_WIN32) && defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    std::array<std::uint32_t,2> ray_ids{}; std::uint32_t ray_count=0;
#endif
    // Frame planning was completed during initialization.  This loop performs
    // no graph traversal, reflection, readback, or engine-owned heap allocation.
#if defined(_WIN32)
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
    const auto frame_tick = EffectiveTimelineTick(tick);
    const auto& operations = frame_ops_;
    constexpr bool composed = false;
#else
    FrameSelection selected;
    if (!SelectFrameRange(tick, selected)) return last_exit_;
    auto frame_tick = selected.tick;
    const auto operations = std::span<const FrameOp>(frame_ops_).subspan(selected.first, selected.count);
    const bool composed = selected.composed;
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    // Previous successful submission owns both tags. Clear the published
    // state while recording; only a successfully retired/submitted frame
    // publishes new tags. GPU commands use the same ordered direct queue.
    const auto cached_samples = sampled_history_cache_;
    sampled_history_cache_ = {};
    std::uint64_t sample_tick = SampledHistoryCache::invalid;
    std::uint64_t predecessor_tick_to_publish = SampledHistoryCache::invalid;
#endif
    PlatformState* state = platform_.get();
    if (state == nullptr || state->queue == nullptr) {
        return Fail(ExitCode::CommandListRecordingFailed, "command_list",
                    "command_queue_unavailable", "command_queue", "created",
                    "unavailable", "renderAtTick",
                    "frame execution requires an initialized direct queue");
    }
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    state->nw23_timed_out_frame_fence = 0u;
#endif
    const std::size_t slot_index =
        static_cast<std::size_t>(frames_rendered_ % frames_in_flight_);
    auto& frame = state->frames[slot_index];
    if (frame.fence_value != 0u) {
        const ExitCode wait = WaitForFenceValue(
            state->fence, frame.fence_value, state->fence_event,
            kFenceTimeoutMs);
        if (wait != ExitCode::Success) {
            return Fail(wait, "gpu_execution", "frame_fence_wait_failed",
                        "fence", "completed", "timeout_or_failure",
                        "renderAtTick",
                        "waiting for frame-slot ownership failed");
        }
        frame.fence_value = 0u;
    }
#if NW_PLAYER_DLSS
    if(!state->reconstruction.checkRetired(static_cast<UINT>(slot_index)))
        return Fail(ExitCode::ComputeVerificationFailed,"reconstruction",state->reconstruction.stage,
            "DLSS output","completely evaluated","invalid or incomplete","renderAtTick",
            "The previous GPU slot reported an incomplete reconstructed image; reopen or select Common");
#endif
#if NW_PLAYER_DIAGNOSTICS
    instrumentation_.BeginFrame(composed ? tick : frame_tick);
#endif
    if (FAILED(frame.allocator->Reset()) ||
        FAILED(frame.command_list->Reset(frame.allocator, nullptr))) {
        return Fail(ExitCode::CommandListRecordingFailed, "command_list",
                    "command_list_reset_failed", "reset", "succeeded",
                    "failed", "renderAtTick",
                    "ID3D12CommandAllocator/List reset failed");
    }
    ID3D12GraphicsCommandList* list = frame.command_list;
    ID3D12DescriptorHeap* heaps[2]{};
    UINT heap_count = 0u;
    if (state->cbv_srv_uav_heap != nullptr) {
        heaps[heap_count++] = state->cbv_srv_uav_heap;
    }
    if (state->sampler_heap != nullptr) {
        heaps[heap_count++] = state->sampler_heap;
    }
    if (heap_count > 0u) {
        list->SetDescriptorHeaps(heap_count, heaps);
    }
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    // The following frame may jump to any cue but still writes the very same
    // output and scratch. Preserve last access across lists on the same queue:
    // first use emits a UAV barrier even when there is no state transition.
    if (!selected.composed)
#endif
    {
        for (auto& slot : state->resources) slot.uav_accessed_in_frame = false;
    }

#if NW_PLAYER_DIAGNOSTICS
#if defined(NW11_PRODUCTION_EXPERIMENT) && NW11_PRODUCTION_EXPERIMENT
    const bool timestamping = config_.wait_for_gpu_each_frame &&
                              state->timestamp_heap != nullptr &&
                              state->timestamp_readback != nullptr &&
                              state->timestamp_frequency != 0u;
#else
    const bool timestamping = state->timestamp_heap != nullptr &&
                              state->timestamp_readback != nullptr &&
                              state->timestamp_frequency != 0u;
#endif
    if (timestamping) {
        list->EndQuery(state->timestamp_heap, D3D12_QUERY_TYPE_TIMESTAMP, 0u);
    }
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    auto& stage_profile = state->stage_profile;
    stage_profile.Start(list, frames_rendered_, composed ? tick : frame_tick);
#endif
    bool present_requested = false;
#if NW_PLAYER_DLSS
    bool dlss_evaluated = false;
#endif
    // frame.set_timeline updates this bounded state in emitted instruction
    // order.  The supplied render tick advances the selected parameter without
    // allocating, reflecting, or re-planning anything.
    bool timeline_override = !composed && timeline_override_active_;
    std::uint32_t timeline_parameter = timeline_parameter_id_;
    std::uint64_t timeline_value = timeline_tick_;
    // Latest package binding state.  frame.present temporarily switches to the
    // player display root signature/pipeline and must restore this state for a
    // following package dispatch.
    ID3D12RootSignature* package_root_signature = nullptr;
#if defined(NW13_INLINE_RAY)
    std::uint32_t package_root_id = 0u;
    auto bind_sample_tlas = [&]() {
        film::BindSampleRootTlas(list, package_root_id, state->film_ray.top->GetGPUVirtualAddress());
    };
#endif
    bool package_has_constants = false;
    std::uint32_t package_constant_root = 0u;
    std::uint32_t package_constant_count = 0u;
    std::int32_t package_time_byte_offset = -1;
    std::uint8_t package_time_tick_kind = 0u;
    std::int32_t package_simulation_tick_byte_offset = -1;
    std::array<std::uint32_t, package::kMaxRootSignatureDwordCost>
        package_constant_values{};
    std::array<D3D12_GPU_DESCRIPTOR_HANDLE,
               package::kMaxRootSignatureDwordCost>
        package_tables{};
    std::array<bool, package::kMaxRootSignatureDwordCost>
        package_table_valid{};
    std::vector<bool> alias_barrier_emitted(plan_.alias_barriers.size(), false);
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    bool history_schedule_done = false;
    auto record_history_schedule = [&]() -> ExitCode {
        if (package_.history.empty()) return ExitCode::Success;
        const bool sampled = UsesSampledSceneHistory(package_);
        const std::uint64_t render_sample_tick = sampled
            ? SceneHistoryRenderTick(package_, frame_tick) : 0u;
        const std::uint64_t target_sim = sampled
            ? render_sample_tick / package::kTimelineTicksPerSimulationTick
            : tick / package::kTimelineTicksPerSimulationTick;
        if (sampled && sampled_history_reuse_enabled_) {
            sample_tick = render_sample_tick;
            predecessor_tick_to_publish = (target_sim ? target_sim - 1u : 0u) *
                package::kTimelineTicksPerSimulationTick;
        }
        if (!sampled && target_sim < history_simulation_tick_) {
            return Fail(ExitCode::InvalidArguments, "history",
                        "history_backward_seek_requires_reinitialization",
                        "simulation_tick",
                        std::to_string(history_simulation_tick_),
                        std::to_string(target_sim), "renderAtTick",
                        "device playback cannot rewind History state without "
                        "an explicit reinitialization/checkpoint restore");
        }
        const std::uint64_t required = sampled ? 1u : target_sim - history_simulation_tick_;
        const std::uint64_t processed = sampled || history_work_cap_ == 0u
                ? required : (std::min<std::uint64_t>)(required, history_work_cap_);
        auto find_slot = [&](std::uint32_t resource_id)
            -> PlatformState::ResourceSlot* {
            for (auto& slot : state->resources) {
                if (slot.resource_id == resource_id) return &slot;
            }
            return nullptr;
        };
        auto transition = [&](PlatformState::ResourceSlot* slot,
                              D3D12_RESOURCE_STATES after) -> bool {
            if (slot == nullptr || slot->resource == nullptr) return false;
            if (slot->state != after) {
                D3D12_RESOURCE_BARRIER barrier{};
                barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                barrier.Transition.pResource = slot->resource;
                barrier.Transition.StateBefore = slot->state;
                barrier.Transition.StateAfter = after;
                barrier.Transition.Subresource =
                    D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
                list->ResourceBarrier(1u, &barrier);
                slot->state = after;
            }
            return true;
        };
        const std::uint64_t loop_sim_ticks =
            history_loop_ticks_ != 0u &&
                    history_loop_ticks_ %
                            package::kTimelineTicksPerSimulationTick ==
                        0u
                ? history_loop_ticks_ /
                      package::kTimelineTicksPerSimulationTick
                : 0u;
        auto reset_history_state =
            [&](const package::HistoryRecord* history,
                PlatformState::ResourceSlot* current,
                PlatformState::ResourceSlot* previous) -> ExitCode {
            const std::size_t state_bytes = history->initial_state.size();
            std::uint64_t reset_stride = 0u;
            for (const auto& candidate : package_.history) {
                reset_stride = std::max<std::uint64_t>(
                    reset_stride, candidate.initial_state.size());
            }
            reset_stride = RoundUp(reset_stride, kFrameUploadAlignment);
            const std::uint64_t reset_offset =
                reset_stride * static_cast<std::uint64_t>(
                                   history->state_id == 0u
                                       ? 0u
                                       : history->state_id - 1u);
            if (frame.upload == nullptr ||
                reset_offset > frame.upload_size ||
                state_bytes > frame.upload_size - reset_offset) {
                return Fail(ExitCode::ResourceAllocationFailed, "resource",
                            "history_reset_upload_unavailable", "state_bytes",
                            std::to_string(state_bytes),
                            frame.upload == nullptr
                                ? "unavailable"
                                : std::to_string(frame.upload_size),
                            "renderAtTick",
                            "loop reset requires the history upload ring");
            }
            if (frame.fence_value != 0u) {
                const ExitCode wait = WaitForFenceValue(
                    state->fence, frame.fence_value, state->fence_event,
                    kFenceTimeoutMs);
                if (wait != ExitCode::Success) return wait;
                frame.fence_value = 0u;
                ++stats_.upload_reuse_waits;
            }
            void* mapped = nullptr;
            D3D12_RANGE read_range{0u, 0u};
            if (FAILED(frame.upload->Map(0u, &read_range, &mapped)) ||
                mapped == nullptr) {
                return Fail(ExitCode::ResourceAllocationFailed, "resource",
                            "history_reset_map_failed", "mapped", "available",
                            "unavailable", "renderAtTick",
                            "loop-reset upload Map failed");
            }
            std::memcpy(
                static_cast<std::uint8_t*>(mapped) +
                    static_cast<std::size_t>(reset_offset),
                history->initial_state.data(), state_bytes);
            D3D12_RANGE write_range{
                static_cast<SIZE_T>(reset_offset),
                static_cast<SIZE_T>(reset_offset + state_bytes)};
            frame.upload->Unmap(0u, &write_range);
            if (!transition(current, D3D12_RESOURCE_STATE_COPY_DEST) ||
                !transition(previous, D3D12_RESOURCE_STATE_COPY_DEST)) {
                return Fail(ExitCode::ResourceAllocationFailed, "resource",
                            "history_reset_transition_failed", "resources",
                            "available", "missing", "renderAtTick",
                            "loop-reset transition failed");
            }
            list->CopyBufferRegion(current->resource, 0u, frame.upload,
                                   reset_offset,
                                   static_cast<UINT>(state_bytes));
            list->CopyBufferRegion(previous->resource, 0u, frame.upload,
                                   reset_offset,
                                   static_cast<UINT>(state_bytes));
            if (!transition(current,
                            D3D12_RESOURCE_STATE_UNORDERED_ACCESS) ||
                !transition(previous,
                            D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE)) {
                return Fail(ExitCode::ResourceAllocationFailed, "resource",
                            "history_reset_restore_failed", "resources",
                            "available", "missing", "renderAtTick",
                            "loop-reset restore failed");
            }
            return ExitCode::Success;
        };
        for (std::uint64_t iteration = 0u; iteration < processed; ++iteration) {
            // Sampled History doesn't replay from the prior physical frame:
            // it reconstructs exactly one absolute predecessor into owned
            // state. Tick zero seeds the buffer even when feedback is gated.
            const std::uint64_t next_tick = sampled ? (target_sim ? target_sim - 1u : 0u)
                : history_simulation_tick_ + iteration + 1u;
            const bool loop_boundary = !sampled &&
                loop_sim_ticks > 0u && next_tick % loop_sim_ticks == 0u;
            for (const auto& operation : frame_ops_) {
                if (operation.type != FrameOp::Type::SimulationStep) continue;
                const auto* step = &operation;
                const package::HistoryRecord* history = nullptr;
                for (const auto& candidate : package_.history) {
                    if (candidate.state_id == step->history_state_id) {
                        history = &candidate;
                        break;
                    }
                }
                if (history == nullptr) {
                    return Fail(ExitCode::PackageValidationFailed,
                                "package_validation", "history_state_missing",
                                "history_state_id",
                                std::to_string(step->history_state_id),
                                "missing", "renderAtTick",
                                "History simulation step has no state record");
                }
                PlatformState::ResourceSlot* current =
                    find_slot(history->current_resource_id);
                PlatformState::ResourceSlot* previous =
                    find_slot(history->previous_resource_id);
                if (current == nullptr || previous == nullptr) {
                    return Fail(ExitCode::ResourceAllocationFailed, "resource",
                                "history_state_resource_missing",
                                "history_state_id",
                                std::to_string(history->state_id), "missing",
                                "renderAtTick",
                                "History ping-pong resources are unavailable");
                }
                if (loop_boundary &&
                    history->reset_policy == "on-loop") {
                    const ExitCode reset_code = reset_history_state(
                        history, current, previous);
                    if (reset_code != ExitCode::Success) return reset_code;
                    ++history_loop_resets_;
                    continue;
                }
                const auto predecessor_tick = next_tick * package::kTimelineTicksPerSimulationTick;
                using Reuse = SampledHistoryCache::Reuse;
                const Reuse reuse = sampled && sampled_history_reuse_enabled_
                    ? cached_samples.Select(predecessor_tick) : Reuse::Rebuild;
                if (reuse == Reuse::Previous) {
                    if (!transition(previous, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE))
                        return Fail(ExitCode::ResourceAllocationFailed, "resource",
                            "history_reuse_transition_failed", "previous", "available",
                            "missing", "renderAtTick", "cached predecessor unavailable");
                    const auto query = stage_profile.Begin(list, "history_reuse_previous",
                        step->instruction_index, 0u, predecessor_tick);
                    stage_profile.End(list, query);
                    continue;
                }
                if (reuse == Reuse::Rebuild) {
                    if (!transition(current,
                                    D3D12_RESOURCE_STATE_UNORDERED_ACCESS) ||
                        !transition(previous,
                                    D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE)) {
                        return Fail(ExitCode::ResourceAllocationFailed, "resource",
                                    "history_transition_failed", "resources",
                                    "available", "missing", "renderAtTick",
                                    "History state transition failed");
                    }
                    if (package_root_signature != nullptr) {
                        list->SetComputeRootSignature(package_root_signature);
                        if (sampled) {
                            // Preserve immutable scene and globally prepared UAV
                            // bindings when restoring the sample root. The current
                            // output is then explicitly rebound below.
                            for (std::size_t root_parameter=0;root_parameter<package_tables.size();++root_parameter)
                                if (package_table_valid[root_parameter])
                                    list->SetComputeRootDescriptorTable(static_cast<UINT>(root_parameter),package_tables[root_parameter]);
                        }
                    }
#if NW06_COMPILE_COMBINED_BINDINGS
                    const D3D12_GPU_DESCRIPTOR_HANDLE previous_handle =
                        previous->has_srv_descriptor
                            ? previous->srv_gpu_handle
                            : previous->gpu_handle;
#else
                    const D3D12_GPU_DESCRIPTOR_HANDLE previous_handle =
                        previous->gpu_handle;
#endif
                    if (!sampled) list->SetComputeRootDescriptorTable(2u, previous_handle);
#if defined(NW13_INLINE_RAY)
                    if (sampled) bind_sample_tlas();
#endif
                    list->SetComputeRootDescriptorTable(1u, current->gpu_handle);
                    if (package_has_constants &&
                        package_constant_count > 0u) {
                        std::array<std::uint32_t,
                                   package::kMaxRootSignatureDwordCost>
                            tick_values = package_constant_values;
                        const std::uint64_t simulation_tick = next_tick;
                        bool updated = false;
                        if (package_time_byte_offset >= 0 &&
                            static_cast<std::uint32_t>(
                                package_time_byte_offset) + 4u <=
                                package_constant_count * 4u) {
                            WriteTimelineTick(
                                tick_values.data(),
                                static_cast<std::uint32_t>(package_time_byte_offset),
                                4u, package_time_tick_kind,
                                simulation_tick * package::kTimelineTicksPerSimulationTick);
                            updated = true;
                        }
                        if (package_simulation_tick_byte_offset >= 0 &&
                            static_cast<std::uint32_t>(
                                package_simulation_tick_byte_offset) + 4u <=
                                package_constant_count * 4u) {
                            // Publish the exact integer tick as raw 32-bit bits.
                            // Consumers must read it with asuint instead of
                            // dividing a float32 timeline value (which loses
                            // low bits above 2^24).
                            const std::uint32_t simulation_tick_bits =
                                static_cast<std::uint32_t>(simulation_tick);
                            std::memcpy(
                                reinterpret_cast<std::uint8_t*>(
                                    tick_values.data()) +
                                    package_simulation_tick_byte_offset,
                                &simulation_tick_bits,
                                sizeof(simulation_tick_bits));
                            updated = true;
                        }
                        if (updated) {
                            list->SetComputeRoot32BitConstants(
                                package_constant_root, package_constant_count,
                                tick_values.data(), 0u);
                        }
                    }
                    ID3D12PipelineState* pipeline = nullptr;
                    for (const auto& candidate : state->pipelines) {
                        if (candidate.shader_id == step->shader_id) {
                            pipeline = candidate.pipeline_state;
                            break;
                        }
                    }
                    if (pipeline == nullptr) {
                        return Fail(ExitCode::PipelineStateCreationFailed,
                                    "pipeline", "history_pipeline_missing",
                                    "shader_id", std::to_string(step->shader_id),
                                    "missing", "renderAtTick",
                                    "History simulation pipeline was not created");
                    }
                    list->SetPipelineState(pipeline);
                    const auto sample_query = stage_profile.Begin(list, "history_sample",
                        step->instruction_index, step->shader_id, predecessor_tick);
                    list->Dispatch(step->group_x, step->group_y, step->group_z);
                    stage_profile.End(list, sample_query);
                    ++history_steps_executed_;
                    D3D12_RESOURCE_BARRIER uav{};
                    uav.Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
                    uav.UAV.pResource = current->resource;
                    list->ResourceBarrier(1u, &uav);
                    ++stats_.uav_barrier_count;
                } else {
                    // The preceding frame left its raw current sample in
                    // this persistent producer, before feedback. The copy
                    // below promotes it without another raster dispatch.
                    const auto query = stage_profile.Begin(list, "history_reuse_current",
                        step->instruction_index, 0u, predecessor_tick);
                    stage_profile.End(list, query);
                }
                if (!transition(current, D3D12_RESOURCE_STATE_COPY_SOURCE) ||
                    !transition(previous, D3D12_RESOURCE_STATE_COPY_DEST)) {
                    return Fail(ExitCode::ResourceAllocationFailed, "resource",
                                "history_copy_transition_failed", "resources",
                                "available", "missing", "renderAtTick",
                                "History ping-pong copy transition failed");
                }
                const auto history_bytes = sampled
                    ? static_cast<std::uint64_t>(history->values_per_element) * history->element_count * sizeof(float)
                    : history->initial_state.size();
                const auto history_copy_query = stage_profile.Begin(list, "history_copy",
                    step->instruction_index, 0u, predecessor_tick);
                list->CopyBufferRegion(previous->resource, 0u, current->resource, 0u, history_bytes);
                stage_profile.End(list, history_copy_query);
                if (!transition(previous,
                                D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE) ||
                    !transition(current,
                                D3D12_RESOURCE_STATE_UNORDERED_ACCESS)) {
                    return Fail(ExitCode::ResourceAllocationFailed, "resource",
                                "history_copy_restore_failed", "resources",
                                "available", "missing", "renderAtTick",
                                "History ping-pong copy restore failed");
                }
            }
        }
        history_simulation_tick_ = sampled ? target_sim : history_simulation_tick_ + processed;
        history_pending_ticks_ = target_sim - history_simulation_tick_;
        return ExitCode::Success;
    };
#endif
    // NW08 overlay insertion point: per-frame pass timing begins here.
    for (const auto& op : operations) {
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        if (op.instruction_index == selected.global_clock_op) {
            frame_tick = tick;
            timeline_override = false;
        }
#endif
        if (state->package_heap != nullptr) {
            for (std::size_t alias_index = 0u;
                 alias_index < plan_.alias_barriers.size(); ++alias_index) {
                if (alias_barrier_emitted[alias_index]) continue;
                const auto& alias = plan_.alias_barriers[alias_index];
                if (alias.activation_instruction != op.instruction_index) {
                    continue;
                }
                bool references_incoming =
                    op.resource_a == alias.resource_id ||
                    op.resource_b == alias.resource_id ||
                    op.descriptor_resource == alias.resource_id;
                for (std::uint32_t descriptor_index = 0u;
                     !references_incoming &&
                     descriptor_index < op.descriptor_resource_count;
                     ++descriptor_index) {
                    references_incoming =
                        op.descriptor_resources[descriptor_index] ==
                        alias.resource_id;
                }
                if (!references_incoming) continue;
                PlatformState::ResourceSlot* before = nullptr;
                PlatformState::ResourceSlot* after = nullptr;
                for (auto& candidate : state->resources) {
                    if (candidate.resource_id == alias.before_resource_id) {
                        before = &candidate;
                    }
                    if (candidate.resource_id == alias.resource_id) {
                        after = &candidate;
                    }
                }
                EmitAliasingBarrier(
                    list, alias, before == nullptr ? nullptr : before->resource,
                    after == nullptr ? nullptr : after->resource);
                ++stats_.alias_barrier_count;
                // Aliasing changes memory ownership, not D3D12 resource state.
                // Preserve the incoming resource's last real state so a later
                // transition emits the correct StateBefore value.
                if (alias.uav_barrier) ++stats_.uav_barrier_count;
                alias_barrier_emitted[alias_index] = true;
            }
        }
        switch (op.type) {
            case FrameOp::Type::SetRootSignature:
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            case FrameOp::Type::SetGraphicsRootSignature:
#endif
            {
                ID3D12RootSignature* root = nullptr;
                for (const auto& candidate : state->root_signatures) {
                    if (candidate.root_signature_id == op.root_parameter) {
                        root = candidate.root_signature;
                        break;
                    }
                }
                if (root == nullptr) {
                    return Fail(ExitCode::RootSignatureCreationFailed,
                                "pipeline", "root_signature_missing",
                                "root_signature", std::to_string(op.root_parameter),
                                "missing", "renderAtTick",
                                "frame root signature was not created");
                }
                // Re-selecting the already active signature preserves root
                // arguments in D3D12.  Only an actual signature change
                // invalidates the cached parameter layout.
                if (package_root_signature != root) {
                    package_has_constants = false;
                    package_constant_root = 0u;
                    package_constant_count = 0u;
                    package_time_byte_offset = -1;
                    package_simulation_tick_byte_offset = -1;
                    package_table_valid.fill(false);
                }
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
                if (op.type == FrameOp::Type::SetGraphicsRootSignature) {
                    list->SetGraphicsRootSignature(root);
                } else {
                    list->SetComputeRootSignature(root);
                }
#else
                list->SetComputeRootSignature(root);
#endif
                package_root_signature = root;
#if defined(NW13_INLINE_RAY)
                package_root_id = op.root_parameter;
                bind_sample_tlas();
#endif
                break;
            }
            case FrameOp::Type::SetRootConstants:
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            case FrameOp::Type::SetGraphicsRootConstants:
#endif
                if (op.constant_count > 0u) {
                    // A `time` parameter is advanced from the supplied tick
                    // without allocating or rebuilding the frame plan.
                    std::array<std::uint32_t,
                               package::kMaxRootSignatureDwordCost>
                        values = op.constants;
                    bool timeline_applied = false;
                    if (timeline_override) {
                        for (std::uint32_t entry = 0u;
                             entry < op.parameter_count; ++entry) {
                            if (op.parameter_ids[entry] !=
                                timeline_parameter) {
                                continue;
                            }
                            WriteTimelineTick(
                                values.data(),
                                static_cast<std::uint32_t>(
                                    op.parameter_offsets[entry]),
                                op.parameter_sizes[entry],
                                op.parameter_tick_kinds[entry],
                                timeline_value);
                            timeline_applied = true;
                            package_time_byte_offset =
                                op.parameter_offsets[entry];
                            package_time_tick_kind = op.parameter_tick_kinds[entry];
                            break;
                        }
                    }
                    if (!timeline_applied && op.time_byte_offset >= 0 &&
                        static_cast<std::uint32_t>(op.time_byte_offset) + 4u <=
                            op.constant_count * 4u) {
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
                        if (selected.composed) {
                            WriteTimelineTick(values.data(), static_cast<std::uint32_t>(op.time_byte_offset),
                                              4u, op.time_tick_kind, frame_tick);
                            package_time_tick_kind = op.time_tick_kind;
                        } else
#endif
                        {
                            const float time_value = static_cast<float>(frame_tick);
                            std::memcpy(reinterpret_cast<std::uint8_t*>(values.data()) +
                                            op.time_byte_offset, &time_value, sizeof(time_value));
                        }
                        package_time_byte_offset = op.time_byte_offset;
                    }
                    if (op.simulation_tick_byte_offset >= 0 &&
                        static_cast<std::uint32_t>(
                            op.simulation_tick_byte_offset) + 4u <=
                            op.constant_count * 4u) {
                        package_simulation_tick_byte_offset =
                            op.simulation_tick_byte_offset;
                    }
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
                    if (op.type == FrameOp::Type::SetGraphicsRootConstants) {
                        list->SetGraphicsRoot32BitConstants(
                            op.root_parameter, op.constant_count,
                            values.data(), 0u);
                    } else {
                        list->SetComputeRoot32BitConstants(
                            op.root_parameter, op.constant_count,
                            values.data(), 0u);
                    }
#else
                    list->SetComputeRoot32BitConstants(
                        op.root_parameter, op.constant_count,
                        values.data(), 0u);
#endif
                    if (op.root_parameter < package_constant_values.size()) {
                        package_has_constants = true;
                        package_constant_root = op.root_parameter;
                        package_constant_count = op.constant_count;
                        package_constant_values = values;
                    }
                    last_root_constants_ = values;
                    last_root_constant_count_ = op.constant_count;
                }
                break;
            case FrameOp::Type::SetDescriptorTable:
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            case FrameOp::Type::SetGraphicsDescriptorTable:
#endif
            {
                D3D12_GPU_DESCRIPTOR_HANDLE handle{};
                for (const auto& candidate : state->resources) {
                    if (candidate.resource_id != op.resource_a ||
                        !candidate.has_descriptor) {
                        continue;
                    }
#if NW06_COMPILE_COMBINED_BINDINGS
                    handle =
                        op.descriptor_is_srv &&
                                candidate.has_srv_descriptor
                            ? candidate.srv_gpu_handle
                            : candidate.gpu_handle;
#else
                    handle = candidate.gpu_handle;
#endif
                    break;
                }
                if (handle.ptr == 0u) {
                    return Fail(ExitCode::CommandListRecordingFailed,
                                "command_list",
                                "descriptor_table_target_missing",
                                "descriptor_table_resource",
                                std::to_string(op.resource_a),
                                "no GPU descriptor", "renderAtTick",
                                "frame.set_descriptor_table has no descriptor "
                                "for the referenced resource");
                }
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
                if (op.type == FrameOp::Type::SetGraphicsDescriptorTable) {
                    list->SetGraphicsRootDescriptorTable(
                        op.root_parameter, handle);
                } else {
                    list->SetComputeRootDescriptorTable(
                        op.root_parameter, handle);
                }
#else
                list->SetComputeRootDescriptorTable(
                    op.root_parameter, handle);
#endif
                if (op.root_parameter < package_tables.size()) {
                    package_tables[op.root_parameter] = handle;
                    package_table_valid[op.root_parameter] = true;
                }
                break;
            }
            case FrameOp::Type::Barrier: {
                PlatformState::ResourceSlot* slot = nullptr;
                for (auto& candidate : state->resources) {
                    if (candidate.resource_id == op.resource_a) {
                        slot = &candidate;
                        break;
                    }
                }
                if (slot == nullptr || slot->resource == nullptr) {
                    return Fail(ExitCode::ResourceAllocationFailed,
                                "resource", "barrier_resource_missing",
                                "resource_id", std::to_string(op.resource_a),
                                "missing", "renderAtTick",
                                "frame.barrier references an uncreated resource");
                }
                D3D12_RESOURCE_STATES after =
                    D3D12_RESOURCE_STATE_COMMON;
                if (!TryBarrierStateFromCode(op.barrier_state, &after)) {
                    return Fail(ExitCode::PackageValidationFailed,
                                "package_validation",
                                "package_instruction_barrier_state",
                                "barrier_state", "0..12",
                                std::to_string(op.barrier_state),
                                "renderAtTick",
                                "frame.barrier uses an unknown resource-state "
                                "code");
                }
                if (after != slot->state) {
                    D3D12_RESOURCE_BARRIER barrier{};
                    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                    barrier.Transition.pResource = slot->resource;
                    barrier.Transition.StateBefore = slot->state;
                    barrier.Transition.StateAfter = after;
                    barrier.Transition.Subresource =
                        D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
                    list->ResourceBarrier(1u, &barrier);
                    slot->state = after;
                }
                if (after == D3D12_RESOURCE_STATE_UNORDERED_ACCESS) {
                    // A requested UAV state is also an ordering request for
                    // dependent dispatches that remain in UAV state.
                    D3D12_RESOURCE_BARRIER uav_barrier{};
                    uav_barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
                    uav_barrier.UAV.pResource = slot->resource;
                    list->ResourceBarrier(1u, &uav_barrier);
                    ++stats_.uav_barrier_count;
                    slot->uav_accessed_in_frame = true;
                }
                break;
            }
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            case FrameOp::Type::SetGraphicsPipeline: {
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
                ID3D12PipelineState* pipeline = nullptr;
                bool explicit_mesh = false;
                for (const auto& candidate : state->pipelines) {
                    if (candidate.shader_id == op.shader_id) {
                        pipeline = candidate.pipeline_state;
                        explicit_mesh = candidate.explicit_indexed_mesh;
                        break;
                    }
                }
                if (pipeline == nullptr) {
                    return Fail(ExitCode::PipelineStateCreationFailed,
                                "pipeline", "graphics_pipeline_missing",
                                "shader_id", std::to_string(op.shader_id),
                                "missing", "renderAtTick",
                                "graphics pipeline was not created");
                }
                list->SetPipelineState(pipeline);
#if !(defined(NW11_PRODUCTION_EXPERIMENT) && NW11_PRODUCTION_EXPERIMENT && NW11_VARIANT_MESH)
                list->IASetPrimitiveTopology(
                    D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
                if (!explicit_mesh) for (auto& slot : state->resources) {
                    const package::ResourceDescriptor* descriptor =
                        FindPackageResource(package_, slot.resource_id);
                    if (descriptor == nullptr || slot.resource == nullptr) {
                        continue;
                    }
                    if (descriptor->name == "vertices") {
                        D3D12_VERTEX_BUFFER_VIEW view{};
                        view.BufferLocation =
                            slot.resource->GetGPUVirtualAddress();
                        view.SizeInBytes =
                            static_cast<UINT>(descriptor->size_bytes);
                        view.StrideInBytes = 32u;
                        list->IASetVertexBuffers(0u, 1u, &view);
                    } else if (descriptor->name == "indices") {
                        D3D12_INDEX_BUFFER_VIEW view{};
                        view.BufferLocation =
                            slot.resource->GetGPUVirtualAddress();
                        view.SizeInBytes =
                            static_cast<UINT>(descriptor->size_bytes);
                        view.Format = DXGI_FORMAT_R32_UINT;
                        list->IASetIndexBuffer(&view);
                    }
                }
#endif
                state->graphics_pipeline_shader = op.shader_id;
                break;
#endif
            }
            case FrameOp::Type::SetIndexedMesh: {
                PlatformState::ResourceSlot* vertices = nullptr;
                PlatformState::ResourceSlot* indices = nullptr;
                for (auto& slot : state->resources) {
                    if (slot.resource_id == op.resource_a) vertices = &slot;
                    if (slot.resource_id == op.resource_b) indices = &slot;
                }
                const auto* vertex_desc = FindPackageResource(package_, op.resource_a);
                const auto* index_desc = FindPackageResource(package_, op.resource_b);
                if (vertices == nullptr || indices == nullptr || vertices->resource == nullptr ||
                    indices->resource == nullptr || vertex_desc == nullptr || index_desc == nullptr) {
                    return Fail(ExitCode::ResourceAllocationFailed, "resource", "indexed_mesh_missing",
                                "mesh", "created", "missing", "renderAtTick", "explicit indexed mesh is unavailable");
                }
                auto transition = [&](PlatformState::ResourceSlot* slot, D3D12_RESOURCE_STATES after) {
                    if (slot->state == after) return;
                    D3D12_RESOURCE_BARRIER barrier{};
                    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                    barrier.Transition.pResource = slot->resource;
                    barrier.Transition.StateBefore = slot->state;
                    barrier.Transition.StateAfter = after;
                    barrier.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
                    list->ResourceBarrier(1u, &barrier);
                    slot->state = after;
                };
                transition(vertices, D3D12_RESOURCE_STATE_VERTEX_AND_CONSTANT_BUFFER);
                transition(indices, D3D12_RESOURCE_STATE_INDEX_BUFFER);
                D3D12_VERTEX_BUFFER_VIEW vb{};
                vb.BufferLocation = vertices->resource->GetGPUVirtualAddress();
                vb.SizeInBytes = static_cast<UINT>(vertex_desc->size_bytes);
                vb.StrideInBytes = 32u;
                D3D12_INDEX_BUFFER_VIEW ib{};
                ib.BufferLocation = indices->resource->GetGPUVirtualAddress();
                ib.SizeInBytes = static_cast<UINT>(index_desc->size_bytes);
                ib.Format = DXGI_FORMAT_R32_UINT;
                list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
                list->IASetVertexBuffers(0u, 1u, &vb);
                list->IASetIndexBuffer(&ib);
                state->indexed_vertices = op.resource_a;
                state->indexed_indices = op.resource_b;
                break;
            }
            case FrameOp::Type::SetViewportScissor: {
                const auto* color = FindPackageResource(package_, state->bound_color);
                if (color == nullptr || op.viewport_width == 0u || op.viewport_height == 0u ||
                    op.viewport_x > color->width || op.viewport_y > color->height ||
                    op.viewport_width > color->width - op.viewport_x ||
                    op.viewport_height > color->height - op.viewport_y) {
                    return Fail(ExitCode::PackageValidationFailed, "package_validation", "package_viewport_scissor",
                                "viewport", "inside bound attachment", "invalid", "renderAtTick",
                                "viewport/scissor exceeds the bound color attachment");
                }
                const D3D12_VIEWPORT viewport{static_cast<float>(op.viewport_x), static_cast<float>(op.viewport_y),
                    static_cast<float>(op.viewport_width), static_cast<float>(op.viewport_height), 0.0f, 1.0f};
                const D3D12_RECT scissor{static_cast<LONG>(op.viewport_x), static_cast<LONG>(op.viewport_y),
                    static_cast<LONG>(op.viewport_x + op.viewport_width), static_cast<LONG>(op.viewport_y + op.viewport_height)};
                list->RSSetViewports(1u, &viewport);
                list->RSSetScissorRects(1u, &scissor);
                break;
            }
            case FrameOp::Type::SetRenderTargets: {
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
                PlatformState::ResourceSlot* color = nullptr;
                PlatformState::ResourceSlot* depth = nullptr;
                for (auto& slot : state->resources) {
                    if (slot.resource_id == op.color_resource) color = &slot;
                    if (slot.resource_id == op.depth_resource) depth = &slot;
                }
                if (color == nullptr || depth == nullptr ||
                    color->resource == nullptr || depth->resource == nullptr) {
                    return Fail(ExitCode::ResourceAllocationFailed, "resource",
                                "render_target_missing", "render_targets",
                                "created", "missing", "renderAtTick",
                                "frame.set_render_targets references an "
                                "uncreated resource");
                }
                if (color->state != D3D12_RESOURCE_STATE_RENDER_TARGET) {
                    D3D12_RESOURCE_BARRIER barrier{};
                    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                    barrier.Transition.pResource = color->resource;
                    barrier.Transition.StateBefore = color->state;
                    barrier.Transition.StateAfter =
                        D3D12_RESOURCE_STATE_RENDER_TARGET;
                    barrier.Transition.Subresource =
                        D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
                    list->ResourceBarrier(1u, &barrier);
                    color->state = D3D12_RESOURCE_STATE_RENDER_TARGET;
                }
                if (depth->state != D3D12_RESOURCE_STATE_DEPTH_WRITE) {
                    D3D12_RESOURCE_BARRIER barrier{};
                    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                    barrier.Transition.pResource = depth->resource;
                    barrier.Transition.StateBefore = depth->state;
                    barrier.Transition.StateAfter =
                        D3D12_RESOURCE_STATE_DEPTH_WRITE;
                    barrier.Transition.Subresource =
                        D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
                    list->ResourceBarrier(1u, &barrier);
                    depth->state = D3D12_RESOURCE_STATE_DEPTH_WRITE;
                }
                D3D12_CPU_DESCRIPTOR_HANDLE rtv = color->cpu_handle;
                D3D12_CPU_DESCRIPTOR_HANDLE dsv = depth->cpu_handle;
                list->OMSetRenderTargets(1u, &rtv, FALSE, &dsv);
                state->bound_color = op.color_resource;
                state->bound_depth = op.depth_resource;
                state->indexed_vertices = 0u;
                state->indexed_indices = 0u;
                // D3D12 does not initialize render targets.  Clear both
                // targets when the render pass is bound so captures are
                // deterministic and the LESS_EQUAL depth test starts from a
                // defined far value rather than undefined/zero memory.
                const float clear_color[4] = {0.0f, 0.0f, 0.0f, 1.0f};
                list->ClearRenderTargetView(rtv, clear_color, 0u, nullptr);
                list->ClearDepthStencilView(
                    dsv, D3D12_CLEAR_FLAG_DEPTH, 1.0f, 0u, 0u, nullptr);
                const package::ResourceDescriptor* color_descriptor =
                    FindPackageResource(package_, op.color_resource);
                const float target_width =
                    color_descriptor == nullptr || color_descriptor->width == 0u
                        ? static_cast<float>(width_)
                        : static_cast<float>(color_descriptor->width);
                const float target_height =
                    color_descriptor == nullptr || color_descriptor->height == 0u
                        ? static_cast<float>(height_)
                        : static_cast<float>(color_descriptor->height);
                const D3D12_VIEWPORT viewport{
                    0.0f, 0.0f,
                    target_width, target_height, 0.0f, 1.0f};
                const D3D12_RECT scissor{
                    0, 0, static_cast<LONG>(target_width),
                    static_cast<LONG>(target_height)};
                list->RSSetViewports(1u, &viewport);
                list->RSSetScissorRects(1u, &scissor);
                break;
#endif
            }
            case FrameOp::Type::ExecuteIndirect: {
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
                if (state->graphics_pipeline_shader == 0u) {
                    return Fail(ExitCode::PipelineStateCreationFailed,
                                "pipeline", "graphics_pipeline_not_set",
                                "graphics_pipeline", "selected", "missing",
                                "renderAtTick",
                                "frame.execute_indirect requires an active "
                                "graphics pipeline");
                }
                if (op.shader_id && op.shader_id != state->graphics_pipeline_shader) {
                    return Fail(ExitCode::PackageValidationFailed, "package_validation", "indirect_draw_pipeline",
                                "draw", "declared draw pipeline", "foreign", "renderAtTick",
                                "typed indirect arguments require their declared graphics pipeline");
                }
                for (const auto& pipeline : state->pipelines) {
                    if (pipeline.shader_id != state->graphics_pipeline_shader || !pipeline.explicit_indexed_mesh) continue;
                    if (state->indexed_vertices == 0u || state->indexed_indices == 0u ||
                        (op.draw_vertices && (op.draw_vertices != state->indexed_vertices || op.draw_indices != state->indexed_indices)) ||
                        pipeline.color_resource != state->bound_color || pipeline.depth_resource != state->bound_depth) {
                        return Fail(ExitCode::PackageValidationFailed, "package_validation", "raster_draw_binding",
                                    "draw", "explicit mesh and matching attachments", "missing or foreign", "renderAtTick",
                                    "new-state draw requires its explicit mesh and declared attachments");
                    }
                }
                if (state->indirect_signature == nullptr) {
                    return Fail(ExitCode::PipelineStateCreationFailed,
                                "pipeline", "indirect_signature_missing",
                                "command_signature", "created", "missing",
                                "renderAtTick",
                                "frame.execute_indirect has no command "
                                "signature");
                }
                PlatformState::ResourceSlot* arguments = nullptr;
                for (auto& slot : state->resources) {
                    if (slot.resource_id == op.resource_a) {
                        arguments = &slot;
                        break;
                    }
                }
                if (arguments == nullptr || arguments->resource == nullptr) {
                    return Fail(ExitCode::ResourceAllocationFailed, "resource",
                                "indirect_arguments_missing",
                                "arguments", std::to_string(op.resource_a),
                                "missing", "renderAtTick",
                                "frame.execute_indirect argument buffer is "
                                "unavailable");
                }
                if (arguments->state !=
                    D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT) {
                    D3D12_RESOURCE_BARRIER barrier{};
                    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                    barrier.Transition.pResource = arguments->resource;
                    barrier.Transition.StateBefore = arguments->state;
                    barrier.Transition.StateAfter =
                        D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT;
                    barrier.Transition.Subresource =
                        D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
                    list->ResourceBarrier(1u, &barrier);
                    arguments->state =
                        D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT;
                }
#if defined(NW11_PRODUCTION_EXPERIMENT) && NW11_PRODUCTION_EXPERIMENT && NW11_VARIANT_MESH
                if (FAILED(::nw11::production::DispatchMesh(*state, list))) {
                    return Fail(ExitCode::CommandListRecordingFailed, "command_list", "nw11_mesh_dispatch_failed",
                                "mesh_dispatch", "recorded", "failed", "renderAtTick", "Mesh dispatch failed");
                }
#else
#if defined(NW11_PRODUCTION_EXPERIMENT) && NW11_PRODUCTION_EXPERIMENT && NW11_VARIANT_RAY
                ID3D12PipelineState* graphics = nullptr;
                for (const auto& candidate : state->pipelines)
                    if (candidate.shader_id == state->graphics_pipeline_shader) graphics = candidate.pipeline_state;
                if (FAILED(::nw11::production::BuildRayFrame(*state, list, static_cast<std::uint32_t>(frame_tick), graphics))) {
                    return Fail(ExitCode::CommandListRecordingFailed, "command_list", "nw11_ray_build_failed",
                                "ray_build", "recorded", "failed", "renderAtTick", "Ray acceleration-structure build failed");
                }
#endif
                list->ExecuteIndirect(
                    state->indirect_signature, op.max_draw_count,
                    arguments->resource, 0u, nullptr, 0u);
#endif
                break;
#endif
            }
#endif
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
            case FrameOp::Type::SimulationStep:
                return Fail(ExitCode::PackageValidationFailed,
                            "package_validation",
                            "stateful_package_requires_full_player",
                            "frame.simulation_step", "unsupported",
                            "present", "renderAtTick",
                            "the frozen release player has no History/checkpoint "
                            "execution support");
#else
            case FrameOp::Type::SimulationStep: {
                if (!history_schedule_done) {
                    const ExitCode history_code = record_history_schedule();
                    if (history_code != ExitCode::Success) {
                        return history_code;
                    }
                    history_schedule_done = true;
                }
                break;
            }
#endif
            case FrameOp::Type::Dispatch: {
#if NW_PACKAGE_AUDIO
                if (config_.headless && op.instruction_index>config_.diagnostic_dispatch_cutoff)
                    break;
#endif
#if NW_PACKAGE_AUDIO && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
                const bool post_split_enabled =
                    config_.diagnostic_post_split_instruction != UINT32_MAX;
                if (post_split_enabled && op.shader_id == 1u)
                    return Fail(ExitCode::InvalidArguments, "profiling",
                                "post_split_spare_shader_in_frame", "shader_id",
                                "inactive diagnostic slot 1", "active", "renderAtTick",
                                "the diagnostic shade slot must not execute in another cue");
                const bool post_split = post_split_enabled &&
                    op.instruction_index == config_.diagnostic_post_split_instruction;
                auto dispatch_groups_y = op.group_y;
                if (op.instruction_index == config_.diagnostic_dispatch_cutoff) {
                    const auto mode = config_.diagnostic_post_split_witness;
                    if (mode == PostSplitWitness::WarpPrimaryStrip)
                        dispatch_groups_y = PlayerConfig::post_primary_witness_group_rows;
                    else if (CubePostWarpTap(mode))
                        dispatch_groups_y = PlayerConfig::post_primary_tap_group_rows;
                }
                D3D12_RESOURCE_BARRIER split_handoff[2]{};
#else
                const auto dispatch_groups_y = op.group_y;
#endif
                ID3D12PipelineState* pipeline = nullptr;
                for (const auto& candidate : state->pipelines) {
                    if (candidate.shader_id == op.shader_id) {
                        pipeline = candidate.pipeline_state;
                        break;
                    }
                }
                if (pipeline == nullptr) {
                    return Fail(ExitCode::PipelineStateCreationFailed,
                                "pipeline", "pipeline_missing", "shader_id",
                                std::to_string(op.shader_id), "missing",
                                "renderAtTick",
                                "frame.dispatch pipeline was not created");
                }
                for (std::uint32_t descriptor_index = 0u;
                     descriptor_index < op.descriptor_resource_count;
                     ++descriptor_index) {
                    const std::uint32_t resource_id =
                        op.descriptor_resources[descriptor_index];
                    PlatformState::ResourceSlot* candidate = nullptr;
                    for (auto& slot : state->resources) {
                        if (slot.resource_id == resource_id) {
                            candidate = &slot;
                            break;
                        }
                    }
                    const package::ResourceDescriptor* descriptor =
                        FindPackageResource(package_, resource_id);
                    if (candidate == nullptr || descriptor == nullptr) {
                        return Fail(
                            ExitCode::ResourceAllocationFailed, "resource",
                            "dispatch_bound_resource_missing", "resource_id",
                            std::to_string(resource_id), "missing",
                            "renderAtTick",
                            "dispatch references a bound resource that is not "
                            "known to the package/player state");
                    }
                    if (descriptor->usage == "sampler") {
                        // Samplers have no ID3D12Resource.  They own only a
                        // descriptor created by CreateSampler, and binding one
                        // must not emit a resource-state transition.
                        if (!candidate->has_descriptor ||
                            candidate->gpu_handle.ptr == 0u) {
                            return Fail(
                                ExitCode::ResourceAllocationFailed, "resource",
                                "dispatch_bound_sampler_missing", "resource_id",
                                std::to_string(resource_id), "missing",
                                "renderAtTick",
                                "dispatch references a bound sampler whose "
                                "descriptor was not created");
                        }
                        continue;
                    }
                    if (candidate->resource == nullptr) {
                        return Fail(
                            ExitCode::ResourceAllocationFailed, "resource",
                            "dispatch_bound_resource_missing", "resource_id",
                            std::to_string(resource_id), "missing",
                            "renderAtTick",
                            "dispatch references a bound resource that was not "
                            "created");
                    }
#if NW06_COMPILE_COMBINED_BINDINGS
                    const bool bound_as_srv =
                        descriptor_index <
                            op.descriptor_resource_is_srv.size() &&
                        op.descriptor_resource_is_srv[descriptor_index];
                    const D3D12_RESOURCE_STATES working =
                        bound_as_srv
                            ? D3D12_RESOURCE_STATE_ALL_SHADER_RESOURCE
                            : WorkingStateForUsage(*descriptor);
#else
                    const D3D12_RESOURCE_STATES working =
                        WorkingStateForUsage(*descriptor);
#endif
                    if (working == D3D12_RESOURCE_STATE_UNORDERED_ACCESS &&
                        candidate->state ==
                            D3D12_RESOURCE_STATE_UNORDERED_ACCESS &&
                        candidate->uav_accessed_in_frame) {
                        D3D12_RESOURCE_BARRIER uav_barrier{};
                        uav_barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
                        uav_barrier.UAV.pResource = candidate->resource;
                        list->ResourceBarrier(1u, &uav_barrier);
                        ++stats_.uav_barrier_count;
                    }
                    if (candidate->state != working) {
                        D3D12_RESOURCE_BARRIER barrier{};
                        barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                        barrier.Transition.pResource = candidate->resource;
                        barrier.Transition.StateBefore = candidate->state;
                        barrier.Transition.StateAfter = working;
                        barrier.Transition.Subresource =
                            D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
                        list->ResourceBarrier(1u, &barrier);
                        candidate->state = working;
                    }
                    if (working == D3D12_RESOURCE_STATE_UNORDERED_ACCESS) {
                        candidate->uav_accessed_in_frame = true;
#if NW_PACKAGE_AUDIO && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
                        if (post_split && (resource_id == 2u || resource_id == 7u)) {
                            auto& barrier = split_handoff[resource_id == 2u ? 0u : 1u];
                            barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
                            barrier.UAV.pResource = candidate->resource;
                        }
#endif
                    }
                }
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
                if(op.dxr_cue!=UINT32_MAX) {
                    const auto tlas=state->whole_ray.Address(op.dxr_cue,false);
                    const auto parents=state->whole_ray.Address(op.dxr_cue,true);
                    if(!whole_dxr_ready_ || !tlas || !parents || ray_count>=ray_ids.size())
                        return Fail(ExitCode::CommandListRecordingFailed,"command_list","nw23_as_not_bound","DXR",
                                    "active cue acceleration structure","unavailable","frame.dispatch","Invalid ray dispatch binding");
                    list->SetComputeRootShaderResourceView(whole_dxr::kTlasRootParameter,tlas);
                    list->SetComputeRootShaderResourceView(whole_dxr::kParentsRootParameter,parents);
                    ray_ids[ray_count++]=op.shader_id;
                }
#endif
                list->SetPipelineState(pipeline);
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
                if (config_.profile_gpu_stages && config_.headless) {
                    std::fprintf(stderr,"NW_GPU_STAGE_TRACE=dispatch,%u,%u,%u,%u\n",
                        op.shader_id,op.group_x,op.group_y,op.group_z);
                    std::fflush(stderr);
                }
#if NW_PACKAGE_AUDIO
                const char* dispatch_stage = post_split ? "post_trace" : "dispatch";
#else
                const char* dispatch_stage = "dispatch";
#endif
                const auto dispatch_query = stage_profile.Begin(list, dispatch_stage,
                    op.instruction_index, op.shader_id, composed ? tick : frame_tick);
#endif
                list->Dispatch(op.group_x, dispatch_groups_y, op.group_z);
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
                stage_profile.End(list, dispatch_query);
#if NW_PACKAGE_AUDIO
                if (post_split) {
                    const auto shade = std::find_if(state->pipelines.begin(), state->pipelines.end(),
                        [](const auto& slot) { return slot.shader_id == 1u; });
                    if (shade == state->pipelines.end() || !shade->pipeline_state ||
                        !split_handoff[0].UAV.pResource || !split_handoff[1].UAV.pResource)
                        return Fail(ExitCode::CommandListRecordingFailed, "profiling",
                                    "post_split_not_bound", "pipeline_and_uavs",
                                    "shade shader and both bound UAVs", "missing", "renderAtTick",
                                    "cannot record the split primary without its exact resources");
                    const auto handoff_query = stage_profile.Begin(list, "post_handoff",
                        op.instruction_index, 0u, tick);
                    list->ResourceBarrier(2u, split_handoff);
                    stats_.uav_barrier_count += 2u;
                    stage_profile.End(list, handoff_query);
                    if (!CubePostTapProducer(config_.diagnostic_post_split_witness)) {
                        list->SetPipelineState(shade->pipeline_state);
                        const auto shade_query = stage_profile.Begin(list, "post_shade",
                            op.instruction_index, shade->shader_id, tick);
                        list->Dispatch(op.group_x, dispatch_groups_y, op.group_z);
                        stage_profile.End(list, shade_query);
                    }
                }
#endif
#endif
                break;
            }
            case FrameOp::Type::CopyBuffer: {
                PlatformState::ResourceSlot* source = nullptr;
                PlatformState::ResourceSlot* destination = nullptr;
                for (auto& candidate : state->resources) {
                    if (candidate.resource_id == op.resource_a) source = &candidate;
                    if (candidate.resource_id == op.resource_b)
                        destination = &candidate;
                }
                if (source == nullptr || destination == nullptr ||
                    source->resource == nullptr ||
                    destination->resource == nullptr) {
                    return Fail(ExitCode::ResourceAllocationFailed,
                                "resource", "copy_resource_missing",
                                "resource_ref", "created", "missing",
                                "renderAtTick",
                                "frame.copy_buffer references a missing resource");
                }
                D3D12_RESOURCE_BARRIER barriers[2]{};
                UINT barrier_count = 0u;
                if (source->state != D3D12_RESOURCE_STATE_COPY_SOURCE) {
                    barriers[barrier_count].Type =
                        D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                    barriers[barrier_count].Transition.pResource =
                        source->resource;
                    barriers[barrier_count].Transition.StateBefore =
                        source->state;
                    barriers[barrier_count].Transition.StateAfter =
                        D3D12_RESOURCE_STATE_COPY_SOURCE;
                    barriers[barrier_count].Transition.Subresource =
                        D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
                    source->state = D3D12_RESOURCE_STATE_COPY_SOURCE;
                    ++barrier_count;
                }
                if (destination->state != D3D12_RESOURCE_STATE_COPY_DEST) {
                    barriers[barrier_count].Type =
                        D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                    barriers[barrier_count].Transition.pResource =
                        destination->resource;
                    barriers[barrier_count].Transition.StateBefore =
                        destination->state;
                    barriers[barrier_count].Transition.StateAfter =
                        D3D12_RESOURCE_STATE_COPY_DEST;
                    barriers[barrier_count].Transition.Subresource =
                        D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
                    destination->state = D3D12_RESOURCE_STATE_COPY_DEST;
                    ++barrier_count;
                }
                if (barrier_count > 0u) {
                    list->ResourceBarrier(barrier_count, barriers);
                }
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
                const auto copy_query = stage_profile.Begin(list, "copy_buffer",
                    op.instruction_index, 0u, composed ? tick : frame_tick);
#endif
                list->CopyBufferRegion(destination->resource, 0u,
                                       source->resource, 0u, op.byte_count);
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
                stage_profile.End(list, copy_query);
#endif
                break;
            }
            case FrameOp::Type::SetTimeline:
                // Package data selects the parameter; the externally supplied
                // render tick advances it from the emitted tick base.  No
                // runtime graph, reflection, or allocation is involved.
                timeline_override = true;
                timeline_parameter = op.parameter_id;
                timeline_value =
                    op.tick_value >
                            std::numeric_limits<std::uint64_t>::max() -
                                frame_tick
                        ? std::numeric_limits<std::uint64_t>::max()
                        : op.tick_value + frame_tick;
                timeline_parameter_id_ = timeline_parameter;
                timeline_tick_ = timeline_value;
                timeline_override_active_ = true;
                break;
            case FrameOp::Type::Draw:
                return Fail(ExitCode::PipelineStateCreationFailed,
                            "pipeline", "frame_draw_requires_raster_pipeline",
                            "pipeline", "package raster pipeline",
                            "unsupported", "renderAtTick",
                            "frame.draw is outside the minimal NW-04 player");
            case FrameOp::Type::Present: {
                present_requested = true;
#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
                TraceD3D12ValidationStage(config_.enable_validation,
                                          "frame.present.begin");
#endif
                const bool display = state->swapchain && state->swapchain_valid;
                if (!display
#if NW_PLAYER_DLSS
                    && !state->reconstruction.active()
#endif
                ) break;
                if (op.resource_a != present_resource_id_) {
                    return Fail(ExitCode::PackageValidationFailed,
                                "package_validation",
                                "package_present_target_mismatch",
                                "present_resource",
                                std::to_string(present_resource_id_),
                                std::to_string(op.resource_a), "renderAtTick",
                                "frame.present operand does not match the "
                                "validated display output");
                }
                PlatformState::ResourceSlot* source_slot = nullptr;
                for (auto& candidate : state->resources) {
                    if (candidate.resource_id == op.resource_a) {
                        source_slot = &candidate;
                        break;
                    }
                }
                if (source_slot == nullptr ||
                    source_slot->resource == nullptr ||
                    !source_slot->has_descriptor) {
                    return Fail(ExitCode::ResourceAllocationFailed,
                                "resource", "present_source_missing",
                                "present_resource",
                                std::to_string(op.resource_a), "missing",
                                "renderAtTick",
                                "frame.present source has no realized UAV");
                }
                if (source_slot->state !=
                    D3D12_RESOURCE_STATE_UNORDERED_ACCESS) {
                    D3D12_RESOURCE_BARRIER to_uav{};
                    to_uav.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                    to_uav.Transition.pResource = source_slot->resource;
                    to_uav.Transition.StateBefore = source_slot->state;
                    to_uav.Transition.StateAfter =
                        D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
                    to_uav.Transition.Subresource =
                        D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
                    list->ResourceBarrier(1u, &to_uav);
                    source_slot->state =
                        D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
                }
#if NW_PLAYER_DLSS
                if (state->reconstruction.active()) {
                    // NFS1 is immutable and the prepared BVH is persistent.
                    // Qualify their states even if a preceding authored pass
                    // changed a binding; don't guess from the last dispatch.
                    struct SavedBinding {
                        PlatformState::ResourceSlot* slot{};
                        D3D12_RESOURCE_STATES before{};
                    };
                    SavedBinding saved[2]{};
                    UINT bindingCount = 0;
                    const auto transition = [&](PlatformState::ResourceSlot& slot,
                                                D3D12_RESOURCE_STATES after) {
                        if (slot.state == after) return;
                        D3D12_RESOURCE_BARRIER barrier{};
                        barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                        barrier.Transition = {slot.resource, D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,
                                              slot.state, after};
                        list->ResourceBarrier(1, &barrier);
                        slot.state = after;
                    };
                    for (auto& slot : state->resources) {
                        if (slot.resource_id != 6u && slot.resource_id != 7u) continue;
                        saved[bindingCount++] = {&slot, slot.state};
                        transition(slot, slot.resource_id == 6u ? D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE :
                                                                 D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
                    }
                    if (!state->reconstruction.record(list,frame_tick,stage_profile,op.instruction_index,static_cast<UINT>(slot_index))) {
                        // This list has not been submitted. Retrying this session
                        // could reuse speculative D3D state from the abandoned list.
                        (void)list->Close();
                        return Fail(ExitCode::OptionalFeatureUnsupported,"reconstruction",state->reconstruction.stage,
                            "DLSS evaluation",state->reconstruction.vendor.stage(),
                            std::to_string(state->reconstruction.vendor.result()),"renderAtTick",
                            "No reconstructed frame was produced; use the independent Common artifact");
                    }
                    for (UINT i = 0; i < bindingCount; ++i)
                        transition(*saved[i].slot, saved[i].before);
                    dlss_evaluated = true;
                }
#endif
                if (display) {
                if (state->display_pipeline == nullptr ||
                    state->display_root_signature == nullptr ||
                    state->display_texture == nullptr) {
                    return Fail(ExitCode::PipelineStateCreationFailed,
                                "pipeline", "display_resources_unavailable",
                                "fullscreen display", "initialized",
                                "unavailable", "renderAtTick",
                                "frame.present requires the fullscreen display "
                                "pipeline and target texture");
                }
                if (state->display_texture_state !=
                    D3D12_RESOURCE_STATE_UNORDERED_ACCESS) {
                    D3D12_RESOURCE_BARRIER to_uav{};
                    to_uav.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                    to_uav.Transition.pResource = state->display_texture;
                    to_uav.Transition.StateBefore =
                        state->display_texture_state;
                    to_uav.Transition.StateAfter =
                        D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
                    to_uav.Transition.Subresource =
                        D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
                    list->ResourceBarrier(1u, &to_uav);
                    state->display_texture_state =
                        D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
                }
                if (source_slot->uav_accessed_in_frame) {
                    // The display pass reads the exact UAV the compute
                    // dispatches wrote; remaining in UAV state still requires
                    // explicit UAV ordering before the dependent read.
                    D3D12_RESOURCE_BARRIER uav_barrier{};
                    uav_barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
                    uav_barrier.UAV.pResource = source_slot->resource;
                    list->ResourceBarrier(1u, &uav_barrier);
                    ++stats_.uav_barrier_count;
                    // The following display dispatch is itself a UAV reader.
                    source_slot->uav_accessed_in_frame = composed;
                }
#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
                TraceD3D12ValidationStage(config_.enable_validation,
                                          "frame.display.bind.before");
#endif
                list->SetComputeRootSignature(state->display_root_signature);
                const std::array<std::uint32_t, 4> display_constants = {
                    present_source_width(), present_source_height(), width_,
                    height_};
                list->SetComputeRoot32BitConstants(
                    0u, static_cast<UINT>(display_constants.size()),
                    display_constants.data(), 0u);
                list->SetComputeRootDescriptorTable(
                    1u,
#if NW_PLAYER_DLSS
                    state->reconstruction.active() ? state->reconstruction.packedHandle() :
#endif
                    source_slot->gpu_handle);
                list->SetComputeRootDescriptorTable(
                    2u,
#if NW_PLAYER_DLSS
                    state->reconstruction.active() ? state->reconstruction.displayHandle() :
#endif
                    state->display_uav_gpu);
                list->SetPipelineState(state->display_pipeline);
#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
                TraceD3D12ValidationStage(config_.enable_validation,
                                          "frame.display.dispatch.before");
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
                const auto display_query = stage_profile.Begin(list, "display_dispatch",
                    op.instruction_index, 0u, composed ? tick : frame_tick);
#endif
                list->Dispatch((width_ + 7u) / 8u, (height_ + 7u) / 8u, 1u);
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
                stage_profile.End(list, display_query);
#endif
#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
                TraceD3D12ValidationStage(config_.enable_validation,
                                          "frame.display.dispatch.after");
#endif

                const UINT backbuffer_index =
                    state->swapchain->GetCurrentBackBufferIndex();
                if (backbuffer_index >= state->backbuffers.size()) {
                    return Fail(ExitCode::PresentationFailed, "presentation",
                                "backbuffer_index_invalid",
                                "backbuffer_index", "< buffer_count",
                                std::to_string(backbuffer_index),
                                "renderAtTick",
                                "swap-chain reported an out-of-range back-buffer "
                                "index");
                }
                D3D12_RESOURCE_BARRIER to_copy_source{};
                to_copy_source.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                to_copy_source.Transition.pResource = state->display_texture;
                to_copy_source.Transition.StateBefore =
                    D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
                to_copy_source.Transition.StateAfter =
                    D3D12_RESOURCE_STATE_COPY_SOURCE;
                to_copy_source.Transition.Subresource =
                    D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
                list->ResourceBarrier(1u, &to_copy_source);
                state->display_texture_state =
                    D3D12_RESOURCE_STATE_COPY_SOURCE;
                if (state->backbuffer_states[backbuffer_index] !=
                    D3D12_RESOURCE_STATE_COPY_DEST) {
                    D3D12_RESOURCE_BARRIER to_copy_dest{};
                    to_copy_dest.Type =
                        D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
                    to_copy_dest.Transition.pResource =
                        state->backbuffers[backbuffer_index];
                    to_copy_dest.Transition.StateBefore =
                        state->backbuffer_states[backbuffer_index];
                    to_copy_dest.Transition.StateAfter =
                        D3D12_RESOURCE_STATE_COPY_DEST;
                    to_copy_dest.Transition.Subresource =
                        D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
                    list->ResourceBarrier(1u, &to_copy_dest);
                    state->backbuffer_states[backbuffer_index] =
                        D3D12_RESOURCE_STATE_COPY_DEST;
                }
#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
                TraceD3D12ValidationStage(config_.enable_validation,
                                          "frame.display.copy.before");
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
                const auto display_copy_query = stage_profile.Begin(list, "display_copy",
                    op.instruction_index, 0u, composed ? tick : frame_tick);
#endif
                list->CopyResource(state->backbuffers[backbuffer_index],
                                   state->display_texture);
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
                stage_profile.End(list, display_copy_query);
#endif
#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
                TraceD3D12ValidationStage(config_.enable_validation,
                                          "frame.display.copy.after");
#endif
                }
#if NW_PLAYER_DLSS
                if (dlss_evaluated)list->SetDescriptorHeaps(heap_count,heaps);
#endif
                if (package_root_signature != nullptr) {
                    list->SetComputeRootSignature(package_root_signature);
#if defined(NW13_INLINE_RAY)
                    bind_sample_tlas();
#endif
                    if (package_has_constants &&
                        package_constant_count > 0u) {
                        list->SetComputeRoot32BitConstants(
                            package_constant_root, package_constant_count,
                            package_constant_values.data(), 0u);
                    }
                    for (std::size_t root_parameter = 0u;
                         root_parameter < package_tables.size();
                         ++root_parameter) {
                        if (package_table_valid[root_parameter]) {
                            list->SetComputeRootDescriptorTable(
                                static_cast<UINT>(root_parameter),
                                package_tables[root_parameter]);
                        }
                    }
                }
                break;
            }
            default:
                // A specialized NW-05 player can compile out NW-06 graphics
                // operations while the FrameOp enum still contains them.
                // Reject any unexpected operation rather than silently
                // omitting it or suppressing -Wswitch diagnostics.
                return Fail(ExitCode::CommandListRecordingFailed,
                            "command_list", "unsupported_frame_operation",
                            "frame_op", "supported by this player build",
                            std::to_string(static_cast<unsigned>(op.type)),
                            "renderAtTick",
                            "frame operation is unavailable in this build");
        }
    }
    if (present_requested && state->swapchain != nullptr) {
        const UINT index = state->swapchain->GetCurrentBackBufferIndex();
        if (index < state->backbuffer_states.size() &&
            state->backbuffer_states[index] !=
                D3D12_RESOURCE_STATE_PRESENT) {
            D3D12_RESOURCE_BARRIER to_present{};
            to_present.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            to_present.Transition.pResource = state->backbuffers[index];
            to_present.Transition.StateBefore =
                state->backbuffer_states[index];
            to_present.Transition.StateAfter = D3D12_RESOURCE_STATE_PRESENT;
            to_present.Transition.Subresource =
                D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
            list->ResourceBarrier(1u, &to_present);
            state->backbuffer_states[index] = D3D12_RESOURCE_STATE_PRESENT;
        }
    }
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (!stage_profile.Resolve(list))
        return Fail(ExitCode::CommandListRecordingFailed, "profiling",
                    "gpu_stage_query_recording_failed", "queries",
                    "complete spans", "invalid", "renderAtTick",
                    "GPU stage query recording exceeded or contradicted the frame plan");
#endif
#if NW_PLAYER_DIAGNOSTICS
    if (timestamping) {
        list->EndQuery(state->timestamp_heap, D3D12_QUERY_TYPE_TIMESTAMP, 1u);
        list->ResolveQueryData(state->timestamp_heap,
                               D3D12_QUERY_TYPE_TIMESTAMP, 0u, 2u,
                               state->timestamp_readback, 0u);
    }
#endif

    if (simulate_post_initialization_allocation_) {
        // Diagnostic seam: this follows exactly the same engine allocation
        // tracking path as a real post-init heap/descriptor allocation, so the
        // violation counter is exercised rather than assumed.
        NoteEngineAllocation(64u, 0u, true, true, false);
    }
#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
    TraceD3D12ValidationStage(config_.enable_validation,
                              "frame.command_list.close.before");
#endif
    if (FAILED(list->Close())) {
        return Fail(ExitCode::CommandListRecordingFailed, "command_list",
                    "command_list_close_failed", "closed", "closed", "failed",
                    "renderAtTick", "ID3D12GraphicsCommandList::Close failed");
    }
#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
    TraceD3D12ValidationStage(config_.enable_validation,
                              "frame.command_list.close.after");
#endif
    ID3D12CommandList* lists[] = {list};
#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
    TraceD3D12ValidationStage(config_.enable_validation,
                              "frame.queue.execute.before");
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (config_.profile_gpu_stages && config_.headless) {
        std::fprintf(stderr,"NW_GPU_STAGE_TRACE=submit_begin\n");
        std::fflush(stderr);
    }
#endif
    state->queue->ExecuteCommandLists(1u, lists);
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (config_.profile_gpu_stages && config_.headless) {
        std::fprintf(stderr,"NW_GPU_STAGE_TRACE=submit_end\n");
        std::fflush(stderr);
    }
#endif
#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
    TraceD3D12ValidationStage(config_.enable_validation,
                              "frame.queue.execute.after");
#endif
#if !(defined(NW11_PRODUCTION_EXPERIMENT) && NW11_PRODUCTION_EXPERIMENT)
#if NW_PLAYER_DIAGNOSTICS
    // CPU submission timing intentionally stops before Present/VSync. The
    // lifetime fence below is separate: it retires the complete frame,
    // including presentation when a swap chain is active.
    instrumentation_.EndFrame();
#endif
#endif

    const auto retire_submitted_work = [&]() -> ExitCode {
        const std::uint64_t fence_value = next_fence_value_++;
#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
        TraceD3D12ValidationStage(config_.enable_validation,
                                  "frame.queue.retire_signal.before");
#endif
        if (FAILED(state->queue->Signal(state->fence, fence_value))) {
            return Fail(ExitCode::GpuSubmissionFailed, "gpu_execution",
                        "queue_signal_failed", "signal", "succeeded", "failed",
                        "renderAtTick",
                        "ID3D12CommandQueue::Signal failed");
        }
#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
        TraceD3D12ValidationStage(config_.enable_validation,
                                  "frame.queue.retire_signal.after");
#endif
        frame.fence_value = fence_value;
        return ExitCode::Success;
    };

#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
    theta_stagec_proof::QuarantineIfRemoved(CheckDeviceRemoved("renderAtTick"), [this] {
        ThetaStageCQuarantine("render_device_removed", ExitCode::DeviceRemoved, &diagnostics_.back());
    });
#else
    if (CheckDeviceRemoved("renderAtTick")) {
        // The deterministic test seam can report removal while the real device
        // is still operational; retire submitted work in that case so cleanup
        // never releases in-flight resources. A genuinely removed device
        // cannot signal a usable fence and is skipped.
        if (state->device != nullptr &&
            SUCCEEDED(state->device->GetDeviceRemovedReason())) {
            (void)retire_submitted_work();
        }
        return ExitCode::DeviceRemoved;
    }
#endif
    if (present_requested && state->swapchain != nullptr) {
#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
        TraceD3D12ValidationStage(config_.enable_validation,
                                  "frame.swapchain.present.before");
#endif
        LARGE_INTEGER present_before{}, present_after{};
        if (config_.record_present_qpc) ::QueryPerformanceCounter(&present_before);
        const HRESULT present_hr =
            config_.simulate_presentation_failure
                ? static_cast<HRESULT>(E_FAIL)
                : state->swapchain->Present(config_.present_sync_interval, 0u);
        if (config_.record_present_qpc) {
            ::QueryPerformanceCounter(&present_after);
            stats_.present_qpc_before = static_cast<std::uint64_t>(present_before.QuadPart);
            stats_.present_qpc_after = static_cast<std::uint64_t>(present_after.QuadPart);
        }
#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
        TraceD3D12ValidationStage(config_.enable_validation,
                                  "frame.swapchain.present.after");
#endif
        if (present_hr == DXGI_STATUS_OCCLUDED) {
            const ExitCode retirement = retire_submitted_work();
            if (retirement != ExitCode::Success) return retirement;
            ++stats_.present_failure_retirements;
            return Fail(ExitCode::PresentationOccluded, "presentation",
                        "present_occluded", "visible_present", "available",
                        "occluded", "renderAtTick",
                        "DXGI_STATUS_OCCLUDED cannot certify a visible frame");
        }
        if (FAILED(present_hr)) {
            if (FAILED(state->device->GetDeviceRemovedReason())) {
                return Fail(ExitCode::DeviceRemoved, "device",
                            "device_removed", "device", "available", "removed",
                            "renderAtTick",
                            "Present failed after device removal");
            }
            const ExitCode retirement = retire_submitted_work();
            if (retirement != ExitCode::Success) return retirement;
            ++stats_.present_failure_retirements;
            return Fail(ExitCode::PresentationFailed, "presentation",
                        "present_failed", "present", "succeeded", "failed",
                        "renderAtTick", "IDXGISwapChain3::Present failed");
        }
#if defined(NW11_PRODUCTION_EXPERIMENT) && NW11_PRODUCTION_EXPERIMENT
        if (frames_presented_ == 0u) {
            FILETIME now{};
            GetSystemTimePreciseAsFileTime(&now);
            nw11::first_present_filetime =
                (std::uint64_t(now.dwHighDateTime) << 32u) | now.dwLowDateTime;
        }
#endif
        ++frames_presented_;
        stats_.frames_presented = frames_presented_;
    }

#if defined(NW11_PRODUCTION_EXPERIMENT) && NW11_PRODUCTION_EXPERIMENT
#if NW_PLAYER_DIAGNOSTICS
    // Include DXGI submission and stop before retirement or a fence wait.
    instrumentation_.EndFrame();
#endif

#endif
    // Present operations are ordered on the D3D12 queue used to create the
    // swap chain. Signal only after Present so frame retirement also covers
    // presentation's use of the back buffer. A pre-Present signal can complete
    // while DXGI still owns the resource, making resize/shutdown final-release
    // it while presentation is in flight (D3D12 debug-layer message ID 921).
#if NW_PLAYER_DLSS
    if (dlss_evaluated && !state->swapchain && !state->reconstruction.vendor.presentHeadless()) {
        const auto retirementCode=retire_submitted_work();
        if(retirementCode!=ExitCode::Success)return retirementCode;
        return Fail(ExitCode::PresentationFailed,"reconstruction","vendor_headless_frame_retire",
            "Streamline",state->reconstruction.vendor.stage(),std::to_string(state->reconstruction.vendor.result()),
            "renderAtTick","Headless SDK frame housekeeping failed; no qualified output");
    }
#endif
    const ExitCode retirement = retire_submitted_work();
    if (retirement != ExitCode::Success) return retirement;
#if NW_PLAYER_DLSS
    if(dlss_evaluated)state->reconstruction.commit();
#endif
    const std::uint64_t fence_value = frame.fence_value;

    if (config_.wait_for_gpu_each_frame || config_.profile_gpu_stages) {
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        if (config_.profile_gpu_stages && config_.headless) {
            std::fprintf(stderr,"NW_GPU_STAGE_TRACE=retire_begin\n");
            std::fflush(stderr);
        }
#endif
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
        // Only the explicit hosted WARP Common fallback control observes this
        // fence. A timed-out frame still fails, even if it later retires.
        const bool warp_control = config_.disable_whole_film_dxr_for_testing && config_.headless &&
                                  config_.allow_software_adapter && config_.diagnostic_software_adapter_only &&
                                  !whole_dxr_requested_;
        Nw23WarpFenceTrace warp_trace{};
#endif
        const ExitCode wait = WaitForFenceValue(
            state->fence, fence_value, state->fence_event, kFenceTimeoutMs
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
            , warp_control ? &warp_trace : nullptr
#endif
        );
        if (wait != ExitCode::Success) {
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
            if (warp_control) {
                if (wait == ExitCode::ExecutionFenceTimeout && warp_trace.wait_called &&
                    warp_trace.wait == WAIT_TIMEOUT && warp_trace.event_called &&
                    SUCCEEDED(warp_trace.event_hr) && slot_index == 0u && frames_rendered_ == 0u)
                    state->nw23_timed_out_frame_fence = fence_value;
                ReportNw23WarpFence(state->fence, state->device, fence_value, kFenceTimeoutMs, warp_trace, capabilities_);
            }
#endif
            return Fail(wait, "gpu_execution", "fence_wait_failed", "fence",
                        "completed", "timeout_or_failure", "renderAtTick",
                        "frame fence wait failed");
        }
        frame.fence_value = 0u;
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        if (config_.profile_gpu_stages && config_.headless) {
            std::fprintf(stderr,"NW_GPU_STAGE_TRACE=retire_end\n");
            std::fflush(stderr);
        }
        if (!stage_profile.Report())
            return Fail(ExitCode::ComputeVerificationFailed, "profiling",
                        "gpu_stage_readback_invalid", "timestamp",
                        "ordered completed spans", "unavailable_or_invalid", "renderAtTick",
                        "GPU timestamp readback failed or returned invalid intervals");
#endif
#if NW_PLAYER_DIAGNOSTICS
        if (timestamping) {
            void* timestamps = nullptr;
            D3D12_RANGE range{0u, 2u * sizeof(UINT64)};
            if (SUCCEEDED(state->timestamp_readback->Map(0u, &range,
                                                         &timestamps)) &&
                timestamps != nullptr) {
                const auto* values =
                    static_cast<const UINT64*>(timestamps);
                if (values[1] > values[0]) {
                    instrumentation_.SetGpuTiming(
                        (1000.0 * static_cast<double>(values[1] - values[0])) /
                        static_cast<double>(state->timestamp_frequency));
                }
                D3D12_RANGE empty{0u, 0u};
                state->timestamp_readback->Unmap(0u, &empty);
            }
        }
#endif
    }
    if (CheckD3D12Validation("renderAtTick_present")) {
        return last_exit_;
    }
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    whole_dxr_dispatched_=ray_ids;whole_dxr_count_=ray_count;
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (history_schedule_done && sample_tick != SampledHistoryCache::invalid)
        sampled_history_cache_.Commit(predecessor_tick_to_publish, sample_tick);
#endif
#else
    // Host simulation executes the same ordered frame contract without a GPU.
#if NW_PLAYER_DIAGNOSTICS
    instrumentation_.BeginFrame(EffectiveTimelineTick(tick));
#endif
    if (!ApplyFramePlanForTesting(tick)) {
        return last_exit_;
    }
#if NW_PLAYER_DIAGNOSTICS
    instrumentation_.EndFrame();
#endif
    if (simulate_post_initialization_allocation_) {
        NoteEngineAllocation(64u, 0u, true, true, false);
    }
    if (force_device_removed_) {
        return Fail(ExitCode::DeviceRemoved, "device", "device_removed",
                    "device", "available", "removed", "renderAtTick",
                    "device removal was reported; automatic recovery/replay is "
                    "forbidden");
    }
#endif
    return ExitCode::Success;
}

ExitCode PackagePlayer::readbackPresentedOutput(
    std::vector<std::uint8_t>* bytes) {
    return ReadbackOutputBuffer(present_resource_id_, 0u, 0u, bytes);
}

#if NW_PACKAGE_AUDIO
ExitCode PackagePlayer::readbackDiagnosticBuffer(std::uint32_t id, std::uint64_t offset,
                                               std::uint64_t length, std::vector<std::uint8_t>* bytes) {
    if (!config_.headless || config_.diagnostic_dispatch_cutoff == UINT32_MAX ||
        length == 0u || offset % 4u != 0u || length % 4u != 0u)
        return ExitCode::InvalidArguments;
    return ReadbackOutputBuffer(id, offset, length, bytes);
}
#endif

ExitCode PackagePlayer::ReadbackOutputBuffer(std::uint32_t id, std::uint64_t offset,
                                           std::uint64_t length, std::vector<std::uint8_t>* bytes) {
    if (bytes == nullptr) {
        return Fail(ExitCode::InvalidArguments, "readback",
                    "readback_buffer_missing", "destination", "available",
                    "null", "readback", "readback destination is null");
    }
    bytes->clear();
    if (!initialized_ || id == 0u) {
        return Fail(ExitCode::InvalidArguments, "readback",
                    "readback_before_initialize", "initialized", "true",
                    "false", "readback",
                    "image readback requires an initialized presented output");
    }
#if defined(_WIN32)
    PlatformState* state = platform_.get();
    if (state == nullptr || state->device == nullptr ||
        state->queue == nullptr || state->frames.empty()) {
        return Fail(ExitCode::ResourceAllocationFailed, "readback",
                    "readback_platform_unavailable", "device/queue",
                    "available", "unavailable", "readback",
                    "image readback requires the native D3D12 device");
    }
    const ExitCode drained = WaitForAllFrames("readback_image");
    if (drained != ExitCode::Success) return drained;
    PlatformState::ResourceSlot* source = nullptr;
    for (auto& candidate : state->resources) {
        if (candidate.resource_id == id) {
            source = &candidate;
            break;
        }
    }
    const ResourcePlacement* placement = plan_.Find(id);
    if (source == nullptr || source->resource == nullptr ||
        placement == nullptr || placement->descriptor.kind != "buffer" ||
        placement->descriptor.size_bytes == 0u) {
        return Fail(ExitCode::ResourceAllocationFailed, "readback",
                    "readback_source_missing", "present_resource",
                    std::to_string(id), "unavailable",
                    "readback",
                    "presented output is not a readable buffer resource");
    }
    std::uint64_t readback_bytes = placement->descriptor.size_bytes;
    if (length != 0u) {
        if (offset > readback_bytes || length > readback_bytes - offset)
            return ExitCode::InvalidArguments;
        readback_bytes = length;
    } else if (present_source_width_ != 0u && present_source_height_ != 0u) {
        const std::uint64_t image_bytes =
            static_cast<std::uint64_t>(present_source_width_) *
            present_source_height_ * 16u;
        if (image_bytes != 0u &&
            image_bytes <= placement->descriptor.size_bytes) {
            // Unfused execution may reserve additional UAV regions after the
            // canonical image. Presentation/readback always expose region 0.
            readback_bytes = image_bytes;
        }
    }
    ID3D12Resource* image=source->resource;
    auto image_state=source->state;
#if NW_PLAYER_DLSS
    if (length == 0u && state->reconstruction.active()){
        if(!state->reconstruction.ready())
            return Fail(ExitCode::InvalidArguments,"readback","reconstructed_image_not_ready",
                "DLSS evaluation","successfully submitted","none","readback","No current vendor output to read back");
        image=state->reconstruction.packedImage();
        image_state=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
        readback_bytes=static_cast<UINT64>(present_source_width())*present_source_height()*16u;
    }
#endif
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = D3D12_HEAP_TYPE_READBACK;
    D3D12_RESOURCE_DESC desc{};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    desc.Width = readback_bytes;
    desc.Height = 1u;
    desc.DepthOrArraySize = 1u;
    desc.MipLevels = 1u;
    desc.Format = DXGI_FORMAT_UNKNOWN;
    desc.SampleDesc.Count = 1u;
    desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    const D3D12_RESOURCE_ALLOCATION_INFO readback_allocation =
        state->device->GetResourceAllocationInfo(0u, 1u, &desc);
    if (readback_allocation.SizeInBytes == 0u ||
        readback_allocation.SizeInBytes == UINT64_MAX ||
        readback_allocation.Alignment == 0u) {
        return Fail(
            ExitCode::ResourceAllocationFailed, "memory",
            "readback_allocation_query_failed", "readback_allocation",
            "valid size/alignment", "unavailable", "readback",
            "GetResourceAllocationInfo rejected the readback buffer");
    }
    if (config_.memory_budget_bytes != 0u) {
        const std::uint64_t package_descriptors =
            static_cast<std::uint64_t>(
                CountCbvSrvUavDescriptors(package_)) +
            static_cast<std::uint64_t>(
                CountSamplerDescriptors(package_));
        const std::uint64_t descriptor_bytes =
            std::max<std::uint64_t>(
                stats_.engine_descriptor_count, package_descriptors) *
            64u;
        const std::uint64_t backbuffer_bytes =
            QuerySwapChainAllocationBytes(state, width_, height_);
        if (backbuffer_bytes == UINT64_MAX) {
            return Fail(
                ExitCode::ResourceAllocationFailed, "memory",
                "memory_budget_allocation_query_failed",
                "swapchain_allocation", "queryable", "unavailable",
                "readback",
                "could not query adapter-specific swap-chain allocation size");
        }
        const std::uint64_t projected =
            stats_.engine_resource_bytes + stats_.engine_upload_bytes +
            descriptor_bytes + backbuffer_bytes +
            readback_allocation.SizeInBytes;
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
        if (state->swapchain || !theta_stagec_proof::Fits(config_.memory_budget_bytes, stats_.engine_resource_bytes,
                stats_.engine_upload_bytes, descriptor_bytes / 64u, readback_allocation.SizeInBytes))
            ThetaStageCQuarantine("present_readback_budget", ExitCode::ResourceAllocationFailed);
#endif
        if (projected > config_.memory_budget_bytes) {
            return Fail(
                ExitCode::ResourceAllocationFailed, "memory",
                "memory_budget_exceeded", "peak_bytes",
                std::to_string(config_.memory_budget_bytes),
                std::to_string(projected), "readback",
                "readback allocation would exceed the generated artifact "
                "budget");
        }
    }
    ID3D12Resource* readback = nullptr;
    if (FAILED(state->device->CreateCommittedResource(
            &heap, D3D12_HEAP_FLAG_NONE, &desc,
            D3D12_RESOURCE_STATE_COPY_DEST, nullptr,
            IID_PPV_ARGS(&readback))) ||
        readback == nullptr) {
        return Fail(ExitCode::ResourceAllocationFailed, "readback",
                    "readback_allocation_failed", "readback", "created",
                    "failed", "readback",
                    "readback buffer allocation failed");
    }
    NoteEngineAllocation(readback_allocation.SizeInBytes, 0u, false, false,
                         true);
    auto& frame = state->frames[0];
    const D3D12_RESOURCE_STATES previous_state = image_state;
    auto release_now = [&]() {
        if (readback != nullptr) readback->Release();
        RemoveEngineResourceAllocation(readback_allocation.SizeInBytes);
    };
    auto defer_release = [&]() {
        if (readback != nullptr) {
            state->deferred_readbacks.emplace_back(
                readback, readback_allocation.SizeInBytes);
            readback = nullptr;
        }
        // Keep accounting live until the deferred release actually happens.
    };
    if (frame.allocator == nullptr || frame.command_list == nullptr) {
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
        ThetaStageCQuarantine("present_allocator_owner", ExitCode::CommandListRecordingFailed);
#endif
        release_now();
        return Fail(ExitCode::CommandListRecordingFailed, "readback",
                    "readback_command_list_unavailable", "command_list",
                    "available", "unavailable", "readback",
                    "readback command list is unavailable");
    }
    if (FAILED(frame.allocator->Reset()) ||
        FAILED(frame.command_list->Reset(frame.allocator, nullptr))) {
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
        ThetaStageCQuarantine("present_allocator_reset", ExitCode::CommandListRecordingFailed);
#endif
        release_now();
        return Fail(ExitCode::CommandListRecordingFailed, "readback",
                    "readback_reset_failed", "reset", "succeeded", "failed",
                    "readback", "readback command list reset failed");
    }
    D3D12_RESOURCE_BARRIER to_copy{};
    to_copy.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    to_copy.Transition.pResource = image;
    to_copy.Transition.StateBefore = previous_state;
    to_copy.Transition.StateAfter = D3D12_RESOURCE_STATE_COPY_SOURCE;
    to_copy.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    frame.command_list->ResourceBarrier(1u, &to_copy);
    frame.command_list->CopyBufferRegion(
        readback, 0u, image, offset, readback_bytes);
    D3D12_RESOURCE_BARRIER restore = to_copy;
    restore.Transition.StateBefore = D3D12_RESOURCE_STATE_COPY_SOURCE;
    restore.Transition.StateAfter = previous_state;
    frame.command_list->ResourceBarrier(1u, &restore);
    if (FAILED(frame.command_list->Close())) {
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
        ThetaStageCQuarantine("present_list_close", ExitCode::CommandListRecordingFailed);
#endif
        release_now();
        return Fail(ExitCode::CommandListRecordingFailed, "readback",
                    "readback_close_failed", "closed", "closed", "failed",
                    "readback", "readback command list close failed");
    }
    ID3D12CommandList* lists[] = {frame.command_list};
    state->queue->ExecuteCommandLists(1u, lists);
    const std::uint64_t fence_value = next_fence_value_++;
    const HRESULT signal = state->queue->Signal(state->fence, fence_value);
    if (FAILED(signal)) {
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
        std::fprintf(stderr, "THETA_NATIVE_SIGNAL %s %ld\n", "present", static_cast<long>(signal));
        ThetaStageCQuarantine("present_signal", ExitCode::GpuSubmissionFailed);
#endif
        defer_release();
        return Fail(ExitCode::GpuSubmissionFailed, "readback",
                    "readback_signal_failed", "signal", "succeeded", "failed",
                    "readback", "readback queue signal failed");
    }
    frame.fence_value = fence_value;
    const ExitCode wait = WaitForFenceValue(
        state->fence, fence_value, state->fence_event, kFenceTimeoutMs);
    if (wait != ExitCode::Success) {
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
        ThetaStageCQuarantine("present_wait", wait);
#endif
        defer_release();
        return wait;
    }
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
    const auto completed = state->fence->GetCompletedValue();
    if (ThetaExactFence(state->device, "present_pre_map", fence_value, completed) !=
        theta_stagec_proof::FenceDisposition::Retired)
        ThetaStageCQuarantine("present_pre_map", ExitCode::GpuSubmissionFailed);
    std::printf("THETA_COPY %u 0 0 %llu %llu %llu %llu %llu %llu %u %u 0 %llu %llu %llu %llu 1\n", id,
        static_cast<unsigned long long>(readback_bytes), static_cast<unsigned long long>(readback_allocation.SizeInBytes),
        static_cast<unsigned long long>(readback_allocation.Alignment), static_cast<unsigned long long>(previous_state),
        static_cast<unsigned long long>(fence_value), static_cast<unsigned long long>(completed),
        width_, height_, static_cast<unsigned long long>(stats_.engine_resource_bytes),
        static_cast<unsigned long long>(stats_.engine_upload_bytes), static_cast<unsigned long long>(stats_.engine_descriptor_count),
        static_cast<unsigned long long>(stats_.engine_heap_count));
    std::fflush(stdout);
#endif
    void* mapped = nullptr;
    D3D12_RANGE range{0u, static_cast<SIZE_T>(readback_bytes)};
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
    HRESULT map_result = E_FAIL;
    const auto observed = state->fence->GetCompletedValue();
    if (ThetaExactFence(state->device, "present_map", fence_value, observed) !=
        theta_stagec_proof::FenceDisposition::Retired)
        ThetaStageCQuarantine("present_map", ExitCode::GpuSubmissionFailed);
    const auto can_map = theta_stagec_proof::OnRetired(fence_value, observed, false,
        [&] { map_result = readback->Map(0u, &range, &mapped); });
    if (can_map != theta_stagec_proof::FenceDisposition::Retired)
        ThetaStageCQuarantine("present_pre_map", ExitCode::GpuSubmissionFailed);
    if (FAILED(map_result) || mapped == nullptr) {
        std::fprintf(stderr, "THETA_NATIVE_MAP %s %ld\n", "present", static_cast<long>(map_result));
        ThetaStageCQuarantine("present_map", ExitCode::ResourceAllocationFailed);
#else
    if (FAILED(readback->Map(0u, &range, &mapped)) || mapped == nullptr) {
#endif
        release_now();
        return Fail(ExitCode::ResourceAllocationFailed, "readback",
                    "readback_map_failed", "mapped", "available", "failed",
                    "readback", "readback buffer Map failed");
    }
    bytes->assign(
        static_cast<const std::uint8_t*>(mapped),
        static_cast<const std::uint8_t*>(mapped) +
            readback_bytes);
    D3D12_RANGE empty{0u, 0u};
    readback->Unmap(0u, &empty);
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
    if (ThetaExactFence(state->device, "present_pre_release", fence_value, state->fence->GetCompletedValue()) !=
        theta_stagec_proof::FenceDisposition::Retired)
        ThetaStageCQuarantine("present_pre_release", ExitCode::GpuSubmissionFailed);
    frame.fence_value = 0u;
#endif
    release_now();
    return ExitCode::Success;
#else
    static_cast<void>(offset);
    static_cast<void>(length);
    return Fail(ExitCode::InvalidArguments, "readback",
                "readback_requires_native_device", "device", "D3D12",
                "unavailable", "readback",
                "image readback is a native Windows qualification path");
#endif
}


#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
[[noreturn]] void PackagePlayer::ThetaStageCQuarantine(const char* operation, ExitCode code,
                                                        const PlayerDiagnostic* diagnostic) const noexcept {
    if (!diagnostic && !diagnostics_.empty()) diagnostic = &diagnostics_.front();
    if (diagnostic) {
        std::fprintf(stderr, "THETA_STOCK_DIAGNOSTIC %.64s %.64s %.192s\n",
                     diagnostic->stage.c_str(), diagnostic->code.c_str(), diagnostic->message.c_str());
    }
    const auto* detail = diagnostic ? diagnostic->code.c_str() : "no_stock_diagnostic";
    std::fprintf(stderr, "THETA_QUARANTINE %s %d %s\n", operation, static_cast<int>(code), detail);
    std::fflush(stderr);
#if defined(_WIN32)
    // The parent owns the Job. Neither this stack nor the player unwinds.
    for (;;) Sleep(INFINITE);
#else
    std::abort();
#endif
}

ExitCode PackagePlayer::retireThetaStageCWitness() {
#if defined(_WIN32)
    auto* state = platform_.get();
    if (!initialized_ || !state || !state->queue || !state->fence || !state->fence_event ||
        !state->deferred_readbacks.empty() || stats_.frames_rendered != 1u)
        ThetaStageCQuarantine("final_marker_owner", ExitCode::InvalidArguments);
    const auto drained = WaitForAllFrames("theta_stagec_final_marker");
    if (drained != ExitCode::Success) ThetaStageCQuarantine("final_marker_drain", drained);
    const auto value = next_fence_value_++;
    const HRESULT signal = state->queue->Signal(state->fence, value);
    if (FAILED(signal)) {
        std::fprintf(stderr, "THETA_NATIVE_SIGNAL final_marker %ld\n", static_cast<long>(signal));
        ThetaStageCQuarantine("final_marker_signal", ExitCode::GpuSubmissionFailed);
    }
    const auto wait = WaitForFenceValue(state->fence, value, state->fence_event, kFenceTimeoutMs);
    if (wait != ExitCode::Success) ThetaStageCQuarantine("final_marker_wait", wait);
    const auto completed = state->fence->GetCompletedValue();
    const auto disposition = ThetaExactFence(state->device, "final_marker", value, completed);
    if (disposition != theta_stagec_proof::FenceDisposition::Retired)
        ThetaStageCQuarantine("final_marker_not_retired", ExitCode::GpuSubmissionFailed);
    theta_stagec_cleanup_.final_marker(disposition, state->deferred_readbacks.empty());
    std::printf("THETA_FINAL_FENCE %llu %llu\n", static_cast<unsigned long long>(value), static_cast<unsigned long long>(completed));
    std::fflush(stdout);
    return ExitCode::Success;
#else
    return ExitCode::InvalidArguments;
#endif
}

ExitCode PackagePlayer::readbackDisplayOutput(std::vector<std::uint8_t>* bytes) {
    return ReadbackRgba8ForThetaProof(nullptr, bytes);
}

ExitCode PackagePlayer::readbackRetainedAttachment(RetainedAttachmentRole role, std::vector<std::uint8_t>* bytes) {
    return ReadbackRgba8ForThetaProof(&role, bytes);
}

ExitCode PackagePlayer::ReadbackRgba8ForThetaProof(const RetainedAttachmentRole* role, std::vector<std::uint8_t>* bytes) {
#else
ExitCode PackagePlayer::readbackDisplayOutput(
    std::vector<std::uint8_t>* bytes) {
#endif
    if (bytes == nullptr) {
        return Fail(ExitCode::InvalidArguments, "readback",
                    "display_readback_buffer_missing", "destination",
                    "available", "null", "readback",
                    "display readback destination is null");
    }
    bytes->clear();
    if (!initialized_) {
        return Fail(ExitCode::InvalidArguments, "readback",
                    "display_readback_before_initialize", "initialized",
                    "true", "false", "readback",
                    "display readback requires an initialized player");
    }
#if defined(_WIN32)
    PlatformState* state = platform_.get();
    if (state == nullptr || state->device == nullptr ||
        state->queue == nullptr || state->frames.empty() ||
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
        (!role && state->display_texture == nullptr))
#else
        state->display_texture == nullptr)
#endif
    {
        return Fail(ExitCode::ResourceAllocationFailed, "readback",
                    "display_readback_platform_unavailable",
                    "display_texture", "available", "unavailable",
                    "readback",
                    "display readback requires the native display texture");
    }
    const ExitCode drained = WaitForAllFrames("readback_display_image");
    if (drained != ExitCode::Success) return drained;

    auto* image = state->display_texture;
    auto previous_state = state->display_texture_state;
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
    std::uint32_t attachment_id = 0u;
    if (role) {
        using Type = package::OperandType;
        const bool merge = *role == RetainedAttachmentRole::Merged;
        const auto has_table = [&](std::string_view type) {
            return std::count_if(package_.parameters.begin(), package_.parameters.end(),
                                 [&](const auto& parameter) { return parameter.type == type; }) == 1;
        };
        if (!config_.headless || config_.diagnostic_dispatch_cutoff != UINT32_MAX ||
            config_.memory_budget_bytes != theta_stagec_proof::kMemoryBudget || !state->cues.empty() ||
            stats_.frames_rendered != 1u || !state->deferred_readbacks.empty() || present_resource_id_ != 2u ||
            !(has_table(package::kRetainedDrawsTypeV10) || has_table(package::kRetainedDrawsTypeV11)))
            return ExitCode::InvalidArguments;
        const bool spatial = has_table(package::kRetainedDrawsTypeV11);
        if (package_.frame.size() < 7u ||
            (spatial && (!has_table(package::kRetainedSpatialType) ||
                std::count_if(package_.resources.begin(), package_.resources.end(),
                              package::IsRetainedSpatialResource) != 1)) ||
            (merge && !spatial))
            return ExitCode::InvalidArguments;
        const auto& binding = package_.frame[package_.frame.size() - 5u];
        const auto& operation = package_.frame[package_.frame.size() - 2u];
        const auto terminal_source = spatial ? 24u : 20u;
        if (binding.opcode != "frame.set_descriptor_table" || binding.operands.size() != 3u ||
            binding.operands[0].type != Type::U32 || binding.operands[0].u32 != 1u ||
            binding.operands[2].type != Type::ResourceRef || binding.operands[2].u32 != terminal_source ||
            operation.opcode != "frame.dispatch" || operation.operands.size() != 4u ||
            operation.operands[3].type != Type::ShaderRef)
            return ExitCode::InvalidArguments;
        const auto terminal = std::find_if(package_.shaders.begin(), package_.shaders.end(), [&](const auto& shader) {
            return shader.shader_id == operation.operands[3].u32 && shader.root_signature_id == 99u &&
                shader.entry_point == (spatial ? "RetainedSpatialOutputCS" : "RetainedV10OutputCS");
        });
        if (terminal == package_.shaders.end()) return ExitCode::InvalidArguments;
        attachment_id = merge ? terminal_source : 20u;
        const auto* placement = plan_.Find(attachment_id);
        if (!placement || placement->aliased || placement->frame_slot_instance != 0u ||
            placement->descriptor.pass_family != package::kRetainedSurfaceV10 ||
            placement->descriptor.kind != "texture2d" ||
            placement->descriptor.name != (merge ? "retained_spatial_b" : "color") ||
            placement->descriptor.usage != (merge ? "uav_srv" : "rtv_srv"))
            return ExitCode::InvalidArguments;
        const auto source = std::find_if(state->resources.begin(), state->resources.end(), [&](const auto& current) {
            return current.resource_id == attachment_id;
        });
        if (source == state->resources.end() || !source->resource) return ExitCode::InvalidArguments;
        image = source->resource;
        previous_state = source->state;
    }
#endif
    const D3D12_RESOURCE_DESC texture_desc = image->GetDesc();
    if (texture_desc.Dimension != D3D12_RESOURCE_DIMENSION_TEXTURE2D ||
        texture_desc.Format != DXGI_FORMAT_R8G8B8A8_UNORM ||
        texture_desc.Width == 0u || texture_desc.Height == 0u ||
        texture_desc.DepthOrArraySize != 1u || texture_desc.MipLevels != 1u) {
        return Fail(ExitCode::ResourceAllocationFailed, "readback",
                    "display_readback_texture_invalid", "display_texture",
                    "R8G8B8A8_UNORM 2D texture", "unexpected",
                    "readback",
                    "display readback requires the canonical player texture");
    }

#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
    if (role && (texture_desc.Width != 1024u || texture_desc.Height != 512u || texture_desc.SampleDesc.Count != 1u))
        return ExitCode::InvalidArguments;
#endif
    D3D12_PLACED_SUBRESOURCE_FOOTPRINT footprint{};
    UINT row_count = 0u;
    UINT64 row_size = 0u;
    UINT64 total_bytes = 0u;
    state->device->GetCopyableFootprints(
        &texture_desc, 0u, 1u, 0u, &footprint, &row_count, &row_size,
        &total_bytes);
    const std::uint64_t packed_row_bytes = texture_desc.Width * 4u;
    if (total_bytes == 0u || row_count < texture_desc.Height ||
        row_size < packed_row_bytes ||
        footprint.Footprint.RowPitch < packed_row_bytes) {
        return Fail(ExitCode::ResourceAllocationFailed, "readback",
                    "display_readback_footprint_invalid", "copy_footprint",
                    "valid", "invalid", "readback",
                    "display texture has an invalid copyable footprint");
    }

#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
    if (role && (row_count != texture_desc.Height || row_size != packed_row_bytes ||
                 footprint.Footprint.Width != texture_desc.Width || footprint.Footprint.Height != texture_desc.Height ||
                 footprint.Footprint.Format != DXGI_FORMAT_R8G8B8A8_UNORM || footprint.Footprint.Depth != 1u ||
                 footprint.Footprint.RowPitch % D3D12_TEXTURE_DATA_PITCH_ALIGNMENT != 0u ||
                 footprint.Offset % D3D12_TEXTURE_DATA_PLACEMENT_ALIGNMENT != 0u ||
                 footprint.Offset > total_bytes ||
                 (row_count - 1ull) * footprint.Footprint.RowPitch + row_size > total_bytes - footprint.Offset))
        return ExitCode::InvalidArguments;
#endif
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = D3D12_HEAP_TYPE_READBACK;
    D3D12_RESOURCE_DESC readback_desc{};
    readback_desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    readback_desc.Width = total_bytes;
    readback_desc.Height = 1u;
    readback_desc.DepthOrArraySize = 1u;
    readback_desc.MipLevels = 1u;
    readback_desc.Format = DXGI_FORMAT_UNKNOWN;
    readback_desc.SampleDesc.Count = 1u;
    readback_desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    const D3D12_RESOURCE_ALLOCATION_INFO readback_allocation =
        state->device->GetResourceAllocationInfo(
            0u, 1u, &readback_desc);
    if (readback_allocation.SizeInBytes == 0u ||
        readback_allocation.SizeInBytes == UINT64_MAX ||
        readback_allocation.Alignment == 0u) {
        return Fail(ExitCode::ResourceAllocationFailed, "memory",
                    "display_readback_allocation_query_failed",
                    "readback_allocation", "valid size/alignment",
                    "unavailable", "readback",
                    "could not query display readback allocation");
    }

#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
    const auto package_descriptors = static_cast<std::uint64_t>(CountCbvSrvUavDescriptors(package_)) +
        static_cast<std::uint64_t>(CountSamplerDescriptors(package_));
    if (role && (!theta_stagec_proof::Fits(config_.memory_budget_bytes, stats_.engine_resource_bytes,
            stats_.engine_upload_bytes, std::max(stats_.engine_descriptor_count, package_descriptors),
            readback_allocation.SizeInBytes) ||
            state->swapchain != nullptr))
        return ExitCode::ResourceAllocationFailed;
#endif
    ID3D12Resource* readback = nullptr;
    if (FAILED(state->device->CreateCommittedResource(
            &heap, D3D12_HEAP_FLAG_NONE, &readback_desc,
            D3D12_RESOURCE_STATE_COPY_DEST, nullptr,
            IID_PPV_ARGS(&readback))) ||
        readback == nullptr) {
        return Fail(ExitCode::ResourceAllocationFailed, "readback",
                    "display_readback_allocation_failed", "readback",
                    "created", "failed", "readback",
                    "display readback buffer allocation failed");
    }
    NoteEngineAllocation(readback_allocation.SizeInBytes, 0u, false, false,
                         true);
    auto release_now = [&]() {
        if (readback != nullptr) readback->Release();
        RemoveEngineResourceAllocation(readback_allocation.SizeInBytes);
    };
    auto defer_release = [&]() {
        if (readback != nullptr) {
            state->deferred_readbacks.emplace_back(
                readback, readback_allocation.SizeInBytes);
            readback = nullptr;
        }
        // Accounting remains live until the deferred release is retired.
    };

    auto& frame = state->frames[0];
    if (frame.allocator == nullptr || frame.command_list == nullptr) {
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
        ThetaStageCQuarantine("rgba8_allocator_owner", ExitCode::CommandListRecordingFailed);
#endif
        release_now();
        return Fail(ExitCode::CommandListRecordingFailed, "readback",
                    "display_readback_command_list_unavailable",
                    "command_list", "available", "unavailable", "readback",
                    "display readback command list is unavailable");
    }
    if (FAILED(frame.allocator->Reset()) ||
        FAILED(frame.command_list->Reset(frame.allocator, nullptr))) {
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
        ThetaStageCQuarantine("rgba8_allocator_reset", ExitCode::CommandListRecordingFailed);
#endif
        release_now();
        return Fail(ExitCode::CommandListRecordingFailed, "readback",
                    "display_readback_reset_failed", "reset", "succeeded",
                    "failed", "readback",
                    "display readback command list reset failed");
    }

    if (previous_state != D3D12_RESOURCE_STATE_COPY_SOURCE) {
        D3D12_RESOURCE_BARRIER to_copy{};
        to_copy.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        to_copy.Transition.pResource = image;
        to_copy.Transition.StateBefore = previous_state;
        to_copy.Transition.StateAfter = D3D12_RESOURCE_STATE_COPY_SOURCE;
        to_copy.Transition.Subresource =
            D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
        frame.command_list->ResourceBarrier(1u, &to_copy);
    }

    D3D12_TEXTURE_COPY_LOCATION destination{};
    destination.pResource = readback;
    destination.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
    destination.PlacedFootprint = footprint;
    D3D12_TEXTURE_COPY_LOCATION source{};
    source.pResource = image;
    source.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
    source.SubresourceIndex = 0u;
    frame.command_list->CopyTextureRegion(
        &destination, 0u, 0u, 0u, &source, nullptr);

    if (previous_state != D3D12_RESOURCE_STATE_COPY_SOURCE) {
        D3D12_RESOURCE_BARRIER restore{};
        restore.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        restore.Transition.pResource = image;
        restore.Transition.StateBefore = D3D12_RESOURCE_STATE_COPY_SOURCE;
        restore.Transition.StateAfter = previous_state;
        restore.Transition.Subresource =
            D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
        frame.command_list->ResourceBarrier(1u, &restore);
    }
    if (FAILED(frame.command_list->Close())) {
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
        ThetaStageCQuarantine("rgba8_list_close", ExitCode::CommandListRecordingFailed);
#endif
        release_now();
        return Fail(ExitCode::CommandListRecordingFailed, "readback",
                    "display_readback_close_failed", "closed", "closed",
                    "failed", "readback",
                    "display readback command list close failed");
    }

    ID3D12CommandList* lists[] = {frame.command_list};
    state->queue->ExecuteCommandLists(1u, lists);
    const std::uint64_t fence_value = next_fence_value_++;
    const HRESULT signal = state->queue->Signal(state->fence, fence_value);
    if (FAILED(signal)) {
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
        std::fprintf(stderr, "THETA_NATIVE_SIGNAL %s %ld\n", "rgba8", static_cast<long>(signal));
        ThetaStageCQuarantine("rgba8_signal", ExitCode::GpuSubmissionFailed);
#endif
        defer_release();
        return Fail(ExitCode::GpuSubmissionFailed, "readback",
                    "display_readback_signal_failed", "signal",
                    "succeeded", "failed", "readback",
                    "display readback queue signal failed");
    }
    frame.fence_value = fence_value;
    const ExitCode wait = WaitForFenceValue(
        state->fence, fence_value, state->fence_event, kFenceTimeoutMs);
    if (wait != ExitCode::Success) {
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
        ThetaStageCQuarantine("rgba8_wait", wait);
#endif
        defer_release();
        return wait;
    }
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
    const auto completed = state->fence->GetCompletedValue();
    if (ThetaExactFence(state->device, "rgba8_pre_map", fence_value, completed) !=
        theta_stagec_proof::FenceDisposition::Retired)
        ThetaStageCQuarantine("rgba8_pre_map", ExitCode::GpuSubmissionFailed);
    if (role) {
        std::printf("THETA_COPY %u %u %llu %llu %llu %llu %llu %llu %llu %llu %u %llu %llu %llu %llu %llu 1\n", attachment_id,
            footprint.Footprint.RowPitch, static_cast<unsigned long long>(footprint.Offset),
            static_cast<unsigned long long>(total_bytes), static_cast<unsigned long long>(readback_allocation.SizeInBytes),
            static_cast<unsigned long long>(readback_allocation.Alignment), static_cast<unsigned long long>(previous_state),
            static_cast<unsigned long long>(fence_value), static_cast<unsigned long long>(completed),
        static_cast<unsigned long long>(texture_desc.Width), row_count, static_cast<unsigned long long>(row_size), static_cast<unsigned long long>(stats_.engine_resource_bytes),
        static_cast<unsigned long long>(stats_.engine_upload_bytes), static_cast<unsigned long long>(stats_.engine_descriptor_count),
        static_cast<unsigned long long>(stats_.engine_heap_count));
        std::fflush(stdout);
    }
#endif
    frame.fence_value = 0u;

    void* mapped = nullptr;
    D3D12_RANGE range{0u, static_cast<SIZE_T>(total_bytes)};
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
    HRESULT map_result = E_FAIL;
    const auto observed = state->fence->GetCompletedValue();
    if (ThetaExactFence(state->device, "rgba8_map", fence_value, observed) !=
        theta_stagec_proof::FenceDisposition::Retired)
        ThetaStageCQuarantine("rgba8_map", ExitCode::GpuSubmissionFailed);
    const auto can_map = theta_stagec_proof::OnRetired(fence_value, observed, false,
        [&] { map_result = readback->Map(0u, &range, &mapped); });
    if (can_map != theta_stagec_proof::FenceDisposition::Retired)
        ThetaStageCQuarantine("rgba8_pre_map", ExitCode::GpuSubmissionFailed);
    if (FAILED(map_result) || mapped == nullptr) {
        std::fprintf(stderr, "THETA_NATIVE_MAP %s %ld\n", "rgba8", static_cast<long>(map_result));
        ThetaStageCQuarantine("rgba8_map", ExitCode::ResourceAllocationFailed);
#else
    if (FAILED(readback->Map(0u, &range, &mapped)) || mapped == nullptr) {
#endif
        release_now();
        return Fail(ExitCode::ResourceAllocationFailed, "readback",
                    "display_readback_map_failed", "mapped", "available",
                    "failed", "readback",
                    "display readback buffer Map failed");
    }

    const std::size_t width =
        static_cast<std::size_t>(texture_desc.Width);
    const std::size_t height =
        static_cast<std::size_t>(texture_desc.Height);
    bytes->resize(width * height * 4u);
    const auto* source_bytes =
        static_cast<const std::uint8_t*>(mapped) + footprint.Offset;
    for (std::size_t row = 0u; row < height; ++row) {
        std::memcpy(
            bytes->data() + row * width * 4u,
            source_bytes + row * footprint.Footprint.RowPitch,
            width * 4u);
    }
    D3D12_RANGE empty{0u, 0u};
    readback->Unmap(0u, &empty);
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
    if (ThetaExactFence(state->device, "rgba8_pre_release", fence_value, state->fence->GetCompletedValue()) !=
        theta_stagec_proof::FenceDisposition::Retired)
        ThetaStageCQuarantine("rgba8_pre_release", ExitCode::GpuSubmissionFailed);
#endif
    release_now();
    return ExitCode::Success;
#else
    return Fail(ExitCode::InvalidArguments, "readback",
                "display_readback_requires_native_device", "device",
                "D3D12", "unavailable", "readback",
                "display readback is a native Windows qualification path");
#endif
}

#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
ExitCode PackagePlayer::initializeThetaStageCWitness(int version, const std::uint8_t* bytes, std::size_t size) {
    if (initialized_ || initialization_count_ != 0u || !config_.headless || config_.create_window ||
        config_.presentation_window || !config_.allow_software_adapter || !config_.diagnostic_software_adapter_only ||
        !config_.wait_for_gpu_each_frame || !config_.enable_validation || config_.diagnostic_dispatch_cutoff != UINT32_MAX ||
        config_.memory_budget_bytes != theta_stagec_proof::kMemoryBudget || config_.width != 1920u || config_.height != 1080u) {
        return Fail(ExitCode::InvalidArguments, "package_validation", "theta_operand_route", "capture_config",
                    "fresh ordinary headless WARP witness", "invalid", "package_load", "invalid Theta proof route");
    }
    package::Package decoded;
    std::vector<package::Diagnostic> diagnostics;
    if (!theta_stagec_proof::DecodeOperand(version, bytes, size, decoded, diagnostics)) {
        const auto* first = diagnostics.empty() ? nullptr : &diagnostics.front();
        return Fail(ExitCode::PackageValidationFailed, "package_validation",
                    first ? first->code.c_str() : "theta_operand_invalid", "operand",
                    "exact bounded ordinary Grid package", "invalid", "package_load",
                    first ? first->message : "Theta operand rejected");
    }
    const auto* operand = theta_stagec_proof::FindOperand(version);
    const ExitCode code = InitializePackage(decoded, operand);
    if (code == ExitCode::Success) package_sha256_ = operand->sha256;
    return code;
}

ExitCode PackagePlayer::initialize(const package::Package& pkg) {
    return InitializePackage(pkg, nullptr);
}

ExitCode PackagePlayer::InitializePackage(const package::Package& pkg,
                                          const theta_stagec_proof::OperandIdentity* bound_operand) {
#else
ExitCode PackagePlayer::initialize(const package::Package& pkg) {
#endif
    if (initialized_ || initialization_count_ != 0u) {
        return Fail(ExitCode::InvalidArguments, "lifecycle",
                    "initialization_already_performed", "initialization",
                    "exactly once", "already performed", "initialize",
                    "initialize(package) may run only once per player instance");
    }
    diagnostics_.clear();
    last_exit_ = ExitCode::Success;
    package_ = pkg;
    package_sha256_.clear();
    stats_ = PlayerAllocationStats{};
    plan_ = ResourcePlan{};
    if (!capabilities_overridden_) {
        capabilities_ = QueriedAdapterCapabilities{};
    }
    frame_ops_.clear();
    last_frame_order_.clear();
    initialization_count_ = 0u;
    frames_rendered_ = 0u;
    last_tick_ = 0u;
    next_fence_value_ = 1u;
    timeline_parameter_id_ = 0u;
    timeline_tick_ = 0u;
    timeline_override_active_ = false;
    present_resource_id_ = 0u;
    present_source_width_ = 0u;
    present_source_height_ = 0u;
    present_source_geometry_explicit_ = false;
    frames_presented_ = 0u;
    using_aliased_plan_ = false;
    width_ = config_.width;
    height_ = config_.height;
    minimized_ = false;
    suspended_ = false;
    window_closed_ = false;
    resize_in_progress_ = false;
    shutting_down_ = false;
    frames_in_flight_ =
        std::clamp(config_.frames_in_flight, 1u, kMaxFramesInFlight);

#if NW_PACKAGE_AUDIO
    if (package_.audio_song.has_value() && !config_.allow_audio_package) {
        return Fail(ExitCode::PackageValidationFailed, "package_validation",
                    "audio_transport_required", "AUDI", "explicit audio consumer",
                    "not enabled", "package_contract",
                    "audio packages require an audio transport or offline capture");
    }
#endif
// Only the full player exposes stage profiling. Keep explicit diagnostics
    // on unsupported host/fixture routes; the historical generated proof
    // does not expose the switch or need its diagnostic branch.
#if !defined(_WIN32) || NW09_FORCE_STATEFUL_PACKAGE_MODEL
    if (config_.profile_gpu_stages)
        return Fail(ExitCode::InvalidArguments, "profiling",
                    "gpu_stage_profile_requires_native_full_player", "device",
                    "native D3D12 full player", "unavailable", "initialize",
                    "GPU stage profiling cannot run in the portable or frozen player");
#endif
#if NW_PACKAGE_AUDIO
    const auto post_witness = config_.diagnostic_post_split_witness;
    const auto split_instruction = config_.diagnostic_post_split_instruction;
#if !defined(_WIN32) || NW05_FROZEN_EMBEDDED_SPECIALIZATION || NW09_FORCE_STATEFUL_PACKAGE_MODEL
    if (split_instruction != UINT32_MAX || post_witness != PostSplitWitness::None)
        return Fail(ExitCode::InvalidArguments, "profiling",
                    "post_split_requires_native_full_player", "device",
                    "native D3D12 full player", "unavailable", "initialize",
                    "the Cube split diagnostic cannot run in the portable or frozen player");
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    const auto cutoff = config_.diagnostic_dispatch_cutoff;
    const bool headless_post_witness = post_witness != PostSplitWitness::None;
    const auto* post_cue = FindCubePostWitnessCue(post_witness,
        headless_post_witness ? cutoff : split_instruction);
    if (headless_post_witness) {
        const bool warp = post_witness == PostSplitWitness::WarpPrimaryStrip ||
            CubePostWarpTap(post_witness);
        const bool hardware = post_witness == PostSplitWitness::HardwareStagePrefix ||
            post_witness == PostSplitWitness::HardwareTapPrimary ||
            post_witness == PostSplitWitness::HardwareTapProducer;
        if ((!warp && !hardware) || !post_cue ||
            (split_instruction != UINT32_MAX &&
             split_instruction != post_cue->primary_instruction) ||
            (post_cue->index < 9u && split_instruction != UINT32_MAX) ||
            (CubePostTapProducer(post_witness) && split_instruction == UINT32_MAX) ||
            !config_.headless || config_.presentation_window || config_.create_window ||
            config_.allow_software_adapter != warp ||
            config_.diagnostic_software_adapter_only != warp ||
            config_.profile_gpu_stages || !config_.wait_for_gpu_each_frame ||
            width_ != 3840u || height_ != 2160u) {
            return Fail(ExitCode::InvalidArguments, "profiling",
                        "post_witness_config_invalid", "diagnostic_post_split_witness",
                        "exact synchronous headless UHD dispatch prefix and adapter policy",
                        std::to_string(cutoff), "initialize",
                        "invalid Cube diagnostic witness configuration");
        }
    }
#endif
#endif
    if ((package_.flags & 1u) == 0u
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
        && !(bound_operand && package_.flags == 0u)
#endif
    ) {
        return Fail(ExitCode::PackageValidationFailed, "package_validation",
                    "package_release_flag_required", "release_flag", "1",
                    std::to_string(package_.flags), "package_contract",
                    "the player executes release .nwp v1 packages only");
    }
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    std::vector<package::Diagnostic> package_diagnostics;
    if (!package::ValidatePackage(package_, package_diagnostics,
                                  /*allow_dev=*/false)) {
        for (const auto& package_diagnostic : package_diagnostics) {
            PlayerDiagnostic diagnostic{};
            diagnostic.category = "package_validation";
            diagnostic.code = package_diagnostic.code.empty()
                                  ? "package_validation"
                                  : package_diagnostic.code;
            diagnostic.requirement = package_diagnostic.section.empty()
                                         ? "package"
                                         : package_diagnostic.section;
            diagnostic.required_value = "valid release .nwp v1 package";
            diagnostic.observed_value =
                package_diagnostic.has_offset
                    ? "offset=" + std::to_string(package_diagnostic.offset)
                    : "invalid";
            diagnostic.profile_id = package_.capability.profile_id;
            diagnostic.requirements_digest =
                package_.capability.requirements_digest;
            diagnostic.stage = "package_contract";
            diagnostic.message = package_diagnostic.message;
            diagnostics_.push_back(std::move(diagnostic));
        }
        if (package_diagnostics.empty()) {
            PlayerDiagnostic diagnostic{};
            diagnostic.category = "package_validation";
            diagnostic.code = "package_validation";
            diagnostic.requirement = "package";
            diagnostic.required_value = "valid release .nwp v1 package";
            diagnostic.observed_value = "invalid";
            diagnostic.profile_id = package_.capability.profile_id;
            diagnostic.requirements_digest =
                package_.capability.requirements_digest;
            diagnostic.stage = "package_contract";
            diagnostic.message =
                "package model validation failed without diagnostics";
            diagnostics_.push_back(std::move(diagnostic));
        }
        last_exit_ = ExitCode::PackageValidationFailed;
        return ExitCode::PackageValidationFailed;
    }

    const PackageCapabilityEvaluation exact =
        ValidateEmittedRequirementsAgainstPackage(package_
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
                                                  , bound_operand
#endif
        );
    if (!exact.ok()) {
        return FailEvaluation(exact, "package_contract");
    }
#endif

#if !NW_PLAYER_DLSS && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (std::any_of(package_.parameters.begin(),package_.parameters.end(),
        [](const auto& p){return p.name.rfind("nw17.reconstruction.",0)==0;}))
        return Fail(ExitCode::OptionalFeatureUnsupported,"reconstruction","dlss_backend_not_linked",
            "backend","optional DLSS build","Common","initialize",
            "Use the optional DLSS player for this package, or open the independent Common package");
#endif
    ExitCode code = OpenDeviceAndWindow();
    if (code != ExitCode::Success) {
        ReleasePlatform();
        return code;
    }
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    if(whole_dxr_requested_){
        bool supported=false;
        const bool mask=config_.disable_whole_film_dxr_for_testing;
#if defined(_WIN32)
        const auto cap=whole_dxr::QueryCapability(platform_->device);
        if(FAILED(cap.error)){
            whole_dxr::ReportStartupCall(whole_dxr::StartupApi("capability",cap.operation,cap.error),
                                        static_cast<int>(ExitCode::D3D12DeviceCreationFailed),platform_->device);
            code=Fail(ExitCode::D3D12DeviceCreationFailed,"capability","nw23_capability_query_failed","DXR",
                      "feature query completed",PipelineFailureDetails(cap.error,platform_->device),"initialize","DXR support query failed");
            ReleasePlatform();return code;
        }
        supported=cap.supported();
        std::printf("NW23_DXR_CAPABILITY=sm65:%d tier11:%d device5:%d actual:%d forced_mask:%d\n",
                    cap.sm65,cap.tier11,cap.device5,supported,mask);
#endif
        if(!whole_dxr_valid_ || (mask && !(config_.headless && config_.allow_software_adapter && config_.diagnostic_software_adapter_only))) {
            code=Fail(ExitCode::InvalidArguments,"capability","nw23_bad_plan_or_test_mode","DXR",
                      "validated sidecar; headless WARP only for forced absence","invalid","initialize","Invalid optional request");
        } else if(!supported || mask) {
            code=Fail(ExitCode::OptionalFeatureUnsupported,"capability","nw23_dxr_unsupported","DXR",
                      "shader model 6.5 and inline RayQuery tier 1.1",mask?"explicit WARP-only capability mask":"unsupported",
                      "initialize","Requested DXR path is not active; reopen Common without a DXR plan");
        }
        if(code!=ExitCode::Success){ReleasePlatform();return code;}
    }
#endif
    const PackageCapabilityEvaluation capability_result =
        EvaluatePackageCapabilities(package_, capabilities_
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
                                    , bound_operand
#endif
        );
    if (!capability_result.ok()) {
        code = FailEvaluation(capability_result, "capability_validation");
        ReleasePlatform();
        return code;
    }

    const ResourceAllocationQueryFn default_query =
#if defined(_WIN32)
        QueryAdapterAllocationInfo;
    void* const default_user_data = platform_.get();
#else
        SimulateResourceAllocation;
    void* const default_user_data = nullptr;
#endif
    const ResourceAllocationQueryFn query =
        allocation_query_ != nullptr ? allocation_query_ : default_query;
    void* const query_user_data = allocation_query_ != nullptr
                                      ? allocation_user_data_
                                      : default_user_data;
    ResourcePlanResult plan_result =
#if defined(_WIN32)
        // Realize the compiler's logical alias plan against the actual
        // adapter.  Overlapping frames are serialized here (one frame slot) so
        // every transient instance has a fence-safe lifetime without
        // unproven cross-slot reuse.
        BuildAliasedResourcePlan(package_, query, query_user_data, 1u);
#else
        BuildNonAliasedResourcePlan(package_, query, query_user_data);
#endif
#if defined(_WIN32)
    // Preserve the established NW-04 contract for packages with no proven
    // alias group: use ordinary committed resources and the non-aliased plan.
    // The placed heap path is only entered when the adapter-query proof
    // actually found a fence-safe transient reuse.
    // Linear alias barriers cannot prove random-access activation between
    // cue branches. Keep their immutable inputs and shared scratch committed.
    if (config_.force_non_aliased_plan
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        || (!package_.frame.empty() && package_.frame.front().opcode == "frame.select_cue")
#endif
    ) {
        plan_result =
            BuildNonAliasedResourcePlan(package_, query, query_user_data);
        using_aliased_plan_ = false;
    } else if (plan_result.exit_code == ExitCode::Success &&
        (std::none_of(plan_result.plan.placements.begin(),
                      plan_result.plan.placements.end(),
                      [](const ResourcePlacement& placement) {
                          return placement.aliased;
                      }) ||
         std::any_of(plan_result.plan.placements.begin(),
                     plan_result.plan.placements.end(),
                     [](const ResourcePlacement& placement) {
                         return !IsPlaceableAliasResource(
                             placement.descriptor);
                     }))) {
        plan_result =
            BuildNonAliasedResourcePlan(package_, query, query_user_data);
        using_aliased_plan_ = false;
    } else if (plan_result.exit_code == ExitCode::Success) {
        using_aliased_plan_ = true;
        frames_in_flight_ = 1u;
    }
#endif
    if (plan_result.exit_code != ExitCode::Success) {
        code = FailPlan(plan_result);
        ReleasePlatform();
        return code;
    }
    plan_ = plan_result.plan;
    stats_.package_plan_bytes = plan_.total_engine_bytes;

    // Budget is enforced after adapter allocation requirements were queried and
    // before any bulk GPU allocation.  It includes the alias/committed engine
    // range plus PackagePlayer-owned swap-chain, display, upload, descriptor,
    // and readback storage.
    if (config_.memory_budget_bytes != 0u) {
        const std::uint64_t pixels =
            static_cast<std::uint64_t>(width_) * height_;
        std::uint64_t upload_ring = kFrameUploadAlignment;
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
        if (std::any_of(package_.parameters.begin(), package_.parameters.end(),
                        [](const auto& p) { return p.type == package::kRasterCagePartsType ||
                            p.type == package::kRasterGeneratedPartsType || p.type == package::kRasterSourcePartsType ||
                            p.type == package::kRetainedDrawsTypeV7 || p.type == package::kRetainedDrawsTypeV8 ||
                            p.type == package::kRetainedDrawsTypeV9 || p.type == package::kRetainedDrawsTypeV10 ||
                            p.type == package::kRetainedDrawsTypeV11; })) {
            // Charge the actual aligned ring in every frame slot. A linked
            // peer or a history reset may be larger than either IA upload.
            upload_ring = MaximumInitialUploadBytes(package_);
        } else
#endif
        {
            for (const auto& instruction : package_.initialization) {
                if (instruction.opcode != "init.upload_resource" ||
                    instruction.operands.empty() ||
                    instruction.operands[0].type !=
                        package::OperandType::ResourceRef) {
                    continue;
                }
                for (const auto& resource : package_.resources) {
                    if (resource.resource_id == instruction.operands[0].u32) {
                        const std::uint64_t required_upload =
#if defined(_WIN32)
                            InitialUploadBytes(resource);
#else
                            resource.size_bytes;
#endif
                        upload_ring = std::max(
                            upload_ring,
                            required_upload != 0u
                                ? required_upload
                                : resource.size_bytes);
                    }
                }
            }
        }
        const std::uint64_t player_owned =
            3u * pixels * 4u +
            static_cast<std::uint64_t>(frames_in_flight_) * upload_ring +
            512u * 1024u + 64u * 1024u;
        const std::uint64_t accounted =
            plan_.total_engine_bytes + player_owned;
        if (accounted > config_.memory_budget_bytes) {
            return Fail(
                ExitCode::ResourceAllocationFailed, "memory",
                "memory_budget_exceeded", "peak_bytes",
                std::to_string(config_.memory_budget_bytes),
                std::to_string(accounted), "initialize",
                "accounted peak memory exceeds the generated artifact budget");
        }
    }

    if (!BuildFrameInstructionPlan()) {
        code = last_exit_;
        ReleasePlatform();
        return code;
    }
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    if(whole_dxr_requested_ && !BindWholeFilmDxrOps()){
        code=Fail(ExitCode::PackageValidationFailed,"package_validation","nw23_ray_schedule_mismatch","DXR",
                  "exact ray shader/entry/cue bindings","mismatch","initialize","Optional variant is not the package schedule");
        ReleasePlatform();return code;
    }
#endif
#if NW_PACKAGE_AUDIO && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (split_instruction != UINT32_MAX || headless_post_witness) {
        const auto find_op = [this](std::uint32_t instruction) {
            return std::find_if(frame_ops_.begin(), frame_ops_.end(),
                [instruction](const auto& item) { return item.instruction_index == instruction; });
        };
        const auto op = post_cue ? find_op(post_cue->primary_instruction) : frame_ops_.end();
        const auto cutoff_op = headless_post_witness ? find_op(cutoff) : op;
        const auto shader_matches = [this](std::uint32_t id) {
            return std::any_of(package_.shaders.begin(), package_.shaders.end(),
                [id](const auto& shader) {
                    return shader.shader_id == id && shader.root_signature_id == 1u &&
                        shader.entry_point == "CSMain" && shader.target == "cs_6_0" &&
                        shader.thread_group_x == 8u && shader.thread_group_y == 8u &&
                        shader.thread_group_z == 1u;
                });
        };
        const auto bound_uav = [this, op](std::uint32_t id) {
            if (op == frame_ops_.end()) return false;
            const auto* resource = FindPackageResource(package_, id);
            if (!resource || resource->kind != "buffer" || resource->usage != "uav")
                return false;
            for (std::uint32_t i = 0; i < op->descriptor_resource_count; ++i)
                if (op->descriptor_resources[i] == id && !op->descriptor_resource_is_srv[i])
                    return true;
            return false;
        };
        const auto cued = [this](auto candidate, const PlatformState::CueRange& range) {
            const auto index = static_cast<std::size_t>(candidate - frame_ops_.begin());
            return index >= range.first && index < range.past;
        };
        constexpr std::uint64_t tap_image_bytes=16ull*3840u*2160u;
        constexpr std::uint64_t tap_scratch_end=368u+tap_image_bytes+2u*3u*384u;
        const auto* tap_image=CubePostTap(post_witness)?FindPackageResource(package_,2u):nullptr;
        const auto* tap_scratch=CubePostTap(post_witness)?FindPackageResource(package_,7u):nullptr;
        const bool tap_bounds=!CubePostTap(post_witness) ||
            (tap_image && tap_scratch && tap_image->size_bytes>=tap_image_bytes &&
             tap_scratch->size_bytes>=tap_scratch_end);
        const bool windowed_split = !config_.headless && config_.presentation_window;
        if (!post_cue || (!headless_post_witness && !windowed_split) ||
            !tap_bounds ||
            !config_.wait_for_gpu_each_frame ||
            present_source_width_ != 3840u || present_source_height_ != 2160u ||
            width_ != 3840u || height_ != 2160u || present_resource_id_ != 2u ||
            !present_source_geometry_explicit_ || !package_.history.empty() ||
            platform_->cues.size() != 15u || op == frame_ops_.end() ||
            cutoff_op == frame_ops_.end() || cutoff_op->type != FrameOp::Type::Dispatch ||
            op->type != FrameOp::Type::Dispatch || op->shader_id != post_cue->primary_shader ||
            op->group_x != 480u || op->group_y != 270u || op->group_z != 1u ||
            !shader_matches(post_cue->primary_shader) || !shader_matches(1u) ||
            !bound_uav(2u) || !bound_uav(7u) ||
            platform_->cues[post_cue->index].begin != post_cue->begin ||
            platform_->cues[post_cue->index].end != post_cue->end ||
            platform_->cues[post_cue->index].local != 0u ||
            !cued(op, platform_->cues[post_cue->index]) ||
            !cued(cutoff_op, platform_->cues[post_cue->index])) {
            code = Fail(ExitCode::InvalidArguments, "profiling",
                        "post_split_schedule_invalid", "diagnostic_post_split_instruction",
                        "exact UHD Cube primary, cutoff dispatch and bound UAVs",
                        std::to_string(headless_post_witness ? cutoff : split_instruction),
                        "initialize", "invalid Cube diagnostic split schedule");
            ReleasePlatform();
            return code;
        }
    }
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    sampled_history_cache_ = {};
    sampled_history_reuse_enabled_ =
        (!config_.profile_gpu_stages || config_.profile_history_reuse) &&
        CanReuseSampledHistory(package_, plan_);
#endif

#if NW_PLAYER_DLSS
    if (!platform_->reconstruction.inspect(package_)) {
        code=Fail(ExitCode::PackageValidationFailed,"reconstruction","invalid_dlss_contract",
                  "nw17.reconstruction","complete typed settings","invalid","initialize",
                  "Reconstruction package has an incomplete or invalid contract");
        ReleasePlatform();
        return code;
    }
#endif
    code = CreateSwapChainAndFrames();
    if (code != ExitCode::Success) {
        ReleasePlatform();
        return code;
    }
    code = RunInitializationInstructions();
    if (code != ExitCode::Success) {
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
        ThetaStageCQuarantine("initialize_instructions", code);
#endif
        ReleasePlatform();
        return code;
    }
#if NW_PLAYER_DLSS
    if (platform_->reconstruction.active()) {
        auto& state=*platform_;
        const auto shader=std::find_if(package_.shaders.begin(),package_.shaders.end(),
            [](const auto& sh){return sh.entry_point=="FilmGuides";});
        auto resource=[&](UINT id) -> ID3D12Resource* {
            for(const auto& r:state.resources)if(r.resource_id==id)return r.resource;
            return nullptr;
        };
        ID3D12RootSignature* root=nullptr;
        if(shader!=package_.shaders.end()){
            for(const auto& r:state.root_signatures)if(r.root_signature_id==shader->root_signature_id)root=r.root_signature;
        }
        std::uint64_t remaining=UINT64_MAX;
        if(config_.memory_budget_bytes){
            const auto backbuffers=state.swapchain ? QuerySwapChainAllocationBytes(&state,width_,height_) : 0u;
            const auto owned=stats_.engine_resource_bytes+stats_.engine_upload_bytes+
                (stats_.engine_descriptor_count+DlssRender::descriptors)*64u;
            remaining=(backbuffers==UINT64_MAX || backbuffers>config_.memory_budget_bytes ||
                owned>config_.memory_budget_bytes-backbuffers)?0u:config_.memory_budget_bytes-owned-backbuffers;
        }
        if(!state.reconstruction.allocate(state.device,root,shader==package_.shaders.end()?nullptr:&*shader,
                resource(present_resource_id_),resource(6u),resource(7u),remaining)){
            code=Fail(ExitCode::ResourceAllocationFailed,"reconstruction",state.reconstruction.stage,
                "DLSS preparation","complete","failed","initialize","Could not realize the authored Guide pass and SDK resources");
            ReleasePlatform();return code;
        }
        state.reconstruction.updateDisplay(state.device,state.display_texture);
        NoteEngineAllocation(state.reconstruction.allocationBytes(),0,false,true,false);
        stats_.engine_descriptor_count+=DlssRender::descriptors;
    }
#endif
    if (CheckD3D12Validation("initialize")) {
        const ExitCode validation_code = last_exit_;
        ReleasePlatform();
        return validation_code;
    }
    const ExitCode budget_code = CheckMemoryBudget("initialize_complete");
    if (budget_code != ExitCode::Success) {
        ReleasePlatform();
        return budget_code;
    }
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    whole_dxr_plan_={}; // All DXIL and AABB CPU inputs consumed; PSOs/AS are player-owned.
#endif
    initialized_ = true;
    initialization_count_ = 1u;
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    history_simulation_tick_ = 0u;
    history_pending_ticks_ = 0u;
    history_steps_executed_ = 0u;
    history_loop_resets_ = 0u;
#endif
    last_exit_ = ExitCode::Success;
    return ExitCode::Success;
}

ExitCode PackagePlayer::initialize(const std::uint8_t* package_bytes,
                                   std::size_t size_bytes) {
    if (initialized_ || initialization_count_ != 0u) {
        return Fail(ExitCode::InvalidArguments, "lifecycle",
                    "initialization_already_performed", "initialization",
                    "exactly once", "already performed", "initialize",
                    "initialize(package) may run only once per player instance");
    }
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
    package::Package decoded;
    std::vector<package::Diagnostic> package_diagnostics;
    if (package_bytes == nullptr || size_bytes == 0u ||
        size_bytes > package::kMaxPackageBytes ||
        !package::DecodePackage(
            package_bytes, size_bytes, decoded, package_diagnostics,
            /*allow_dev=*/false, package::kMaxPackageBytes,
            package::kMaxSectionBytes, /*verify_integrity=*/true)) {
        package_ = std::move(decoded);
        last_exit_ = ExitCode::PackageValidationFailed;
        return last_exit_;
    }
    const ExitCode code = initialize(decoded);
    if (code == ExitCode::Success) {
        package_sha256_ = package::Sha256Hex(package_bytes, size_bytes);
    }
    return code;
#else
    const PackageLoadResult loaded =
        LoadPackageFromBytes(package_bytes, size_bytes);
    if (loaded.exit_code != ExitCode::Success) {
        diagnostics_.clear();
        package_ = loaded.package;
        AddFailureDiagnostics(loaded.failures, "package_validation",
                              "package_load");
        last_exit_ = loaded.exit_code;
        return loaded.exit_code;
    }
    const ExitCode code = initialize(loaded.package);
    if (code == ExitCode::Success) {
        package_sha256_ = loaded.package_sha256;
    }
    return code;
#endif
}

ExitCode PackagePlayer::initializeFromFile(const char* package_path) {
    if (initialized_ || initialization_count_ != 0u) {
        return Fail(ExitCode::InvalidArguments, "lifecycle",
                    "initialization_already_performed", "initialization",
                    "exactly once", "already performed", "initialize",
                    "initialize(package) may run only once per player instance");
    }
    const PackageLoadResult loaded = LoadPackageFromFile(package_path);
    if (loaded.exit_code != ExitCode::Success) {
        diagnostics_.clear();
        package_ = loaded.package;
        AddFailureDiagnostics(loaded.failures, "package_validation",
                              "package_load");
        last_exit_ = loaded.exit_code;
        return loaded.exit_code;
    }
    const ExitCode code = initialize(loaded.package);
    if (code == ExitCode::Success) {
        package_sha256_ = loaded.package_sha256;
    }
    return code;
}

#if NW_PACKAGE_AUDIO
void* PackagePlayer::playback_window_handle() const noexcept {
    return platform_ ? platform_->window.NativeHandle() : nullptr;
}

bool PackagePlayer::queryNativePresentation(NativePresentationSnapshot& out) const noexcept {
    out = {};
#if defined(_WIN32)
    const auto* state = platform_.get();
    if (!initialized_ || !state || !state->display_texture || !state->adapter ||
        !state->swapchain || !state->swapchain_valid ||
        state->backbuffers.size() != package::kSwapChainBufferCount) return false;
    const auto source = std::find_if(state->resources.begin(), state->resources.end(),
        [this](const auto& slot) { return slot.resource_id == present_resource_id_; });
    if (source == state->resources.end() || !source->resource) return false;
    const auto buffer = source->resource->GetDesc(), display = state->display_texture->GetDesc();
    if (buffer.Dimension != D3D12_RESOURCE_DIMENSION_BUFFER ||
        display.Dimension != D3D12_RESOURCE_DIMENSION_TEXTURE2D ||
        display.Format != DXGI_FORMAT_R8G8B8A8_UNORM) return false;
    out.output_buffer_bytes = buffer.Width;
    out.display_width = display.Width;
    out.display_height = display.Height;
    for (auto* backbuffer : state->backbuffers) {
        if (!backbuffer) return false;
        // These are the resources returned by IDXGISwapChain::GetBuffer,
        // not the DXGI_SWAP_CHAIN_DESC1 supplied at creation.
        const auto desc = backbuffer->GetDesc();
        if (desc.Dimension != D3D12_RESOURCE_DIMENSION_TEXTURE2D ||
            desc.Format != DXGI_FORMAT_R8G8B8A8_UNORM ||
            (out.buffer_count && (desc.Width != out.backbuffer_width ||
                                  desc.Height != out.backbuffer_height))) return false;
        out.backbuffer_width = desc.Width;
        out.backbuffer_height = desc.Height;
        ++out.buffer_count;
    }
    if (FAILED(state->swapchain->GetSourceSize(&out.source_width, &out.source_height))) return false;
    DXGI_ADAPTER_DESC1 desc{};
    if (FAILED(state->adapter->GetDesc1(&desc))) return false;
    out.software_adapter = (desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) != 0;
    IDXGIAdapter3* adapter3 = nullptr;
    if (SUCCEEDED(state->adapter->QueryInterface(IID_PPV_ARGS(&adapter3))) && adapter3) {
        DXGI_QUERY_VIDEO_MEMORY_INFO info{};
        if (SUCCEEDED(adapter3->QueryVideoMemoryInfo(0u, DXGI_MEMORY_SEGMENT_GROUP_LOCAL, &info))) {
            out.local_usage = info.CurrentUsage;
            out.local_budget = info.Budget;
            out.local_memory_queried = true;
        }
        adapter3->Release();
    }
    return true;
#else
    return false; // Host simulation is not an observation of a presentation path.
#endif
}

#endif

void PackagePlayer::resetReconstructionHistory() noexcept {
#if NW_PLAYER_DLSS
    if (platform_)platform_->reconstruction.invalidate();
#endif
}

ExitCode PackagePlayer::renderAtTick(std::uint64_t tick) {
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    whole_dxr_count_=0;
#endif
    if (!initialized_) {
        return Fail(ExitCode::InvalidArguments, "lifecycle",
                    "render_before_initialize", "initialized", "true", "false",
                    "renderAtTick",
                    "renderAtTick requires initialize(package) first");
    }
#if NW_PACKAGE_AUDIO && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (config_.diagnostic_post_split_witness != PostSplitWitness::None) {
        const auto* cue = FindCubePostWitnessCue(config_.diagnostic_post_split_witness,
                                                config_.diagnostic_dispatch_cutoff);
        if (!cue || tick != cue->tick)
            return Fail(ExitCode::InvalidArguments, "profiling",
                        "post_witness_tick_invalid", "tick",
                        cue ? std::to_string(cue->tick) : "registered Cube witness tick",
                        std::to_string(tick), "renderAtTick",
                        "headless Cube diagnostic can only sample its registered tick");
    }
#endif
#if NW_PLAYER_DLSS
    if(platform_ && platform_->reconstruction.terminal())
        return Fail(ExitCode::OptionalFeatureUnsupported,"reconstruction","vendor_player_failed",
            "backend","fresh session","failed optional frame","renderAtTick",
            "Reopen the package or use Common; the failed GPU recording is not replayable");
#endif
    if (window_closed_) {
        resetReconstructionHistory();
        return ExitCode::Success;
    }
    if (config_.create_window && !config_.headless) {
        if (!platform_->window.PumpMessages()) {
            window_closed_ = true;
            resetReconstructionHistory();
            return ExitCode::Success;
        }
        if (platform_->window.IsMinimized()) {
            minimized_ = true;
            resetReconstructionHistory();
            suspended_ = true;
            return ExitCode::Success;
        }
        // An explicit zero-sized resize represents a suspended presentation
        // state even though Win32 may clamp the real client rect to its minimum
        // tracking size.  Do not let that clamped rect auto-resume rendering;
        // only a later non-zero resize or a real restore may do so.
        if (width_ == 0u || height_ == 0u) {
            minimized_ = true;
            resetReconstructionHistory();
            suspended_ = true;
            return ExitCode::Success;
        }
        std::uint32_t client_width = 0u;
        std::uint32_t client_height = 0u;
        platform_->window.GetClientSize(&client_width, &client_height);
        if ((client_width != width_ || client_height != height_) &&
            client_width > 0u && client_height > 0u) {
            const ExitCode resize_code = resize(client_width, client_height);
            if (resize_code != ExitCode::Success) return resize_code;
        }
        // An ordinary minimize/restore can return to the exact same client
        // size, so resize() is not called.  Clear suspension on the restore
        // transition itself rather than waiting for a ResizeBuffers path.
        if (minimized_ || suspended_) {
            minimized_ = false;
            suspended_ = false;
        }
    }
    if (minimized_ || suspended_ || width_ == 0u || height_ == 0u) {
        resetReconstructionHistory();
        suspended_ = true;
        return ExitCode::Success;
    }
    if (CheckDeviceRemoved("renderAtTick")) {
        return ExitCode::DeviceRemoved;
    }
    const std::uint64_t allocation_calls_before_frame = stats_.allocation_calls;
    const ExitCode code = ExecuteFrameInstructions(tick);
    if (stats_.allocation_calls != allocation_calls_before_frame) {
        // Any engine allocation tracked while rendering is a violation; the
        // render path must not grow heap or descriptor state.
        stats_.post_initialization_allocation_violation = true;
    }
    if (code != ExitCode::Success) {
#if NW_PLAYER_DLSS
        if(platform_->reconstruction.active())platform_->reconstruction.abandon();
#endif
        resetReconstructionHistory();
        if (last_exit_ != code) {
            (void)Fail(code, ExitCodeCategory(code),
                       "frame_execution_failure_without_diagnostic", "stage",
                       "success", ExitCodeName(code), "renderAtTick",
                       "frame execution failed without a structured diagnostic");
        }
        last_exit_ = code;
        return code;
    }
    if (CheckD3D12Validation("renderAtTick")) {
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
        whole_dxr_count_=0;
#endif
        return last_exit_;
    }
#if NW_PLAYER_DIAGNOSTICS
    EngineMemoryAccounting accounting{};
    accounting.engine_resource_bytes = stats_.engine_resource_bytes;
    accounting.engine_cumulative_resource_bytes =
        stats_.engine_cumulative_resource_bytes;
    accounting.engine_upload_bytes = stats_.engine_upload_bytes;
    accounting.engine_descriptor_count = stats_.engine_descriptor_count;
    accounting.engine_heap_count = stats_.engine_heap_count;
    instrumentation_.SetEngineAccounting(accounting);
    std::uint64_t gpu_local_usage = 0u;
#if defined(_WIN32)
    if (platform_ != nullptr) {
        gpu_local_usage = platform_->gpu_local_usage_bytes;
    }
#endif
    instrumentation_.SetProcessTotals(QueryProcessPrivateBytes(),
                                      gpu_local_usage);
    instrumentation_.Capture(tick);
#endif
    last_tick_ = tick;
    ++frames_rendered_;
    stats_.frames_rendered = frames_rendered_;
    last_exit_ = ExitCode::Success;
    return ExitCode::Success;
}

ExitCode PackagePlayer::resize(std::uint32_t width, std::uint32_t height) {
    resetReconstructionHistory();
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    sampled_history_cache_ = {};
#endif
    if (!initialized_) {
        return Fail(ExitCode::InvalidArguments, "lifecycle",
                    "resize_before_initialize", "initialized", "true", "false",
                    "resize", "resize requires initialize(package) first");
    }
    if (width == 0u || height == 0u) {
        width_ = 0u;
        height_ = 0u;
        minimized_ = true;
        suspended_ = true;
        if (platform_ != nullptr) {
            platform_->window.RequestClientSize(0u, 0u);
        }
        return ExitCode::Success;
    }
    resize_in_progress_ = true;
    const ExitCode wait = WaitForAllFrames("resize_wait");
    if (wait != ExitCode::Success) {
        resize_in_progress_ = false;
        return wait;
    }
#if defined(_WIN32)
    PlatformState* state = platform_.get();
    if (state != nullptr && state->swapchain != nullptr && !config_.headless) {
        if (config_.memory_budget_bytes != 0u) {
            const std::uint64_t backbuffers =
                QuerySwapChainAllocationBytes(state, width, height);
            const std::uint64_t display =
                present_resource_id_ == 0u
                    ? 0u
                    : QueryTexture2DAllocationBytes(
                          state->device, width, height,
                          D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
            if (backbuffers == UINT64_MAX || display == UINT64_MAX) {
                resize_in_progress_ = false;
                return Fail(
                    ExitCode::ResourceAllocationFailed, "memory",
                    "memory_budget_allocation_query_failed",
                    "resize_allocations", "queryable", "unavailable",
                    "resize",
                    "could not query adapter-specific resize allocation sizes");
            }
            const std::uint64_t package_descriptors =
                static_cast<std::uint64_t>(
                    CountCbvSrvUavDescriptors(package_)) +
                static_cast<std::uint64_t>(
                    CountSamplerDescriptors(package_));
            const std::uint64_t descriptor_bytes =
                std::max<std::uint64_t>(
                    stats_.engine_descriptor_count, package_descriptors) *
                64u;
            const std::uint64_t old_display =
                state->display_texture_allocation_bytes;
            const std::uint64_t base_resources =
                old_display > stats_.engine_resource_bytes
                    ? 0u
                    : stats_.engine_resource_bytes - old_display;
            // During resize the new swap-chain buffers can coexist with the
            // old display texture until render targets are rebuilt. Account
            // for the larger of old/new display allocations at that peak.
            const std::uint64_t projected =
                base_resources + backbuffers +
                std::max(old_display, display) +
                stats_.engine_upload_bytes + descriptor_bytes;
            if (projected > config_.memory_budget_bytes) {
                resize_in_progress_ = false;
                return Fail(
                    ExitCode::ResourceAllocationFailed, "memory",
                    "memory_budget_exceeded", "peak_bytes",
                    std::to_string(config_.memory_budget_bytes),
                    std::to_string(projected), "resize",
                    "resize would exceed the generated artifact budget");
            }
        }
        for (ID3D12Resource* backbuffer : state->backbuffers) {
            if (backbuffer != nullptr) backbuffer->Release();
        }
        state->backbuffers.clear();
        const HRESULT resize_hr = state->swapchain->ResizeBuffers(
            package::kSwapChainBufferCount, width, height,
            DXGI_FORMAT_R8G8B8A8_UNORM, 0u);
        if (FAILED(resize_hr)) {
            resize_in_progress_ = false;
            if (FAILED(state->device->GetDeviceRemovedReason())) {
                return Fail(ExitCode::DeviceRemoved, "device",
                            "device_removed_during_resize", "device",
                            "available", "removed", "resize",
                            "ResizeBuffers failed after device removal");
            }
            return Fail(ExitCode::SwapChainCreationFailed, "swapchain",
                        "resize_buffers_failed", "swapchain", "resized",
                        "failed", "resize", "IDXGISwapChain3::ResizeBuffers failed");
        }
        // The display texture is recreated at the new client size, so apply
        // the validated dimensions before rebuilding render targets.
        width_ = width;
        height_ = height;
        const ExitCode recreate = RecreateRenderTargets();
        if (recreate != ExitCode::Success) {
            resize_in_progress_ = false;
            return recreate;
        }
#if NW_PLAYER_DLSS
        if(state->reconstruction.active())state->reconstruction.updateDisplay(state->device,state->display_texture);
#endif
        if (CheckD3D12Validation("resize")) {
            resize_in_progress_ = false;
            return last_exit_;
        }
        const ExitCode budget = CheckMemoryBudget("resize_complete");
        if (budget != ExitCode::Success) {
            resize_in_progress_ = false;
            return budget;
        }
    }
#endif
    width_ = width;
    height_ = height;
    minimized_ = false;
    suspended_ = false;
    if (platform_ != nullptr) {
        platform_->window.RequestClientSize(width, height);
    }
    ++stats_.resize_count;
    NoteEngineAllocation(0u, 0u, false, false, true);
    resize_in_progress_ = false;
    last_exit_ = ExitCode::Success;
    return ExitCode::Success;
}

ExitCode PackagePlayer::shutdown() {
    if (shutting_down_) {
        return ExitCode::Success;
    }
    shutting_down_ = true;
    ExitCode result = ExitCode::Success;
    if (initialized_) {
        result = WaitForAllFrames("shutdown");
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
        if (result != ExitCode::Success) ThetaStageCQuarantine("shutdown_drain", result);
#endif
        // Drain validation messages before the info queue and every other
        // device object are released.  A fence/device/validation failure must
        // remain the observable shutdown result even though cleanup continues.
        if (CheckD3D12Validation("shutdown") &&
            result == ExitCode::Success) {
            result = last_exit_;
        }
    }
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
#if defined(_WIN32)
    if (platform_ != nullptr) {
        if (result != ExitCode::Success) ThetaStageCQuarantine("shutdown_validation", result);
        const bool idle = platform_->deferred_readbacks.empty() &&
            std::none_of(platform_->frames.begin(), platform_->frames.end(),
                         [](const auto& frame) { return frame.fence_value != 0u; });
        theta_stagec_cleanup_.authorize(true, true, idle);
    }
#endif
#endif
    ReleasePlatform();
    initialized_ = false;
    minimized_ = false;
    suspended_ = false;
    ++shutdown_count_;
    shutting_down_ = false;
    if (result != ExitCode::Success) {
        last_exit_ = result;
    }
    return result;
}

void PackagePlayer::ReleasePlatform() noexcept {
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
    if (platform_ != nullptr && !theta_stagec_cleanup_.consume())
        ThetaStageCQuarantine("release_interlock", last_exit_ == ExitCode::Success ? ExitCode::GpuSubmissionFailed : last_exit_);
#endif
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    whole_dxr_ready_=false;whole_dxr_count_=0;
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    sampled_history_cache_ = {};
    sampled_history_reuse_enabled_ = false;
#endif
    if (platform_ == nullptr) {
        return;
    }
#if defined(_WIN32)
    PlatformState* state = platform_.get();
    if (state->fence != nullptr && state->fence_event != nullptr) {
        for (auto& frame : state->frames) {
            if (frame.fence_value != 0u) {
                (void)WaitForFenceValue(state->fence, frame.fence_value,
                                        state->fence_event, kFenceTimeoutMs);
                frame.fence_value = 0u;
            }
        }
    }
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    state->whole_ray={};
#endif
    for (auto& deferred : state->deferred_readbacks) {
        if (deferred.first != nullptr) deferred.first->Release();
        RemoveEngineResourceAllocation(deferred.second);
    }
    state->deferred_readbacks.clear();
    for (auto& frame : state->frames) {
        if (frame.upload != nullptr) frame.upload->Release();
        if (frame.command_list != nullptr) frame.command_list->Release();
        if (frame.allocator != nullptr) frame.allocator->Release();
    }
    state->frames.clear();
    for (auto& slot : state->resources) {
        if (slot.upload != nullptr) slot.upload->Release();
        if (slot.resource != nullptr) slot.resource->Release();
    }
    state->resources.clear();
    if (state->package_heap != nullptr) {
        ReleaseAliasedResourceHeap(state->package_heap);
        state->package_heap = nullptr;
    }
    for (auto& pipeline : state->pipelines) {
        if (pipeline.pipeline_state != nullptr) {
            pipeline.pipeline_state->Release();
        }
    }
    state->pipelines.clear();
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
    if (state->indirect_signature != nullptr) {
        state->indirect_signature->Release();
        state->indirect_signature = nullptr;
    }
#endif
    for (auto& root : state->root_signatures) {
        if (root.root_signature != nullptr) root.root_signature->Release();
    }
    state->root_signatures.clear();
    for (ID3D12Resource* backbuffer : state->backbuffers) {
        if (backbuffer != nullptr) backbuffer->Release();
    }
    state->backbuffers.clear();
    if (state->display_texture != nullptr) {
        RemoveEngineResourceAllocation(
            state->display_texture_allocation_bytes);
        state->display_texture_allocation_bytes = 0u;
        state->display_texture->Release();
        state->display_texture = nullptr;
    }
    if (state->display_pipeline != nullptr) {
        state->display_pipeline->Release();
        state->display_pipeline = nullptr;
    }
    if (state->display_root_signature != nullptr) {
        state->display_root_signature->Release();
        state->display_root_signature = nullptr;
    }
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    RemoveEngineResourceAllocation(state->stage_profile.allocation_bytes());
    state->stage_profile.Reset();
#endif
    if (state->timestamp_readback != nullptr) {
        state->timestamp_readback->Release();
    }
    if (state->timestamp_heap != nullptr) state->timestamp_heap->Release();
    if (state->rtv_heap != nullptr) state->rtv_heap->Release();
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
    if (state->package_rtv_heap != nullptr) {
        state->package_rtv_heap->Release();
    }
    if (state->package_dsv_heap != nullptr) {
        state->package_dsv_heap->Release();
    }
#endif
    if (state->cbv_srv_uav_heap != nullptr) {
        state->cbv_srv_uav_heap->Release();
    }
    if (state->sampler_heap != nullptr) state->sampler_heap->Release();
    if (state->swapchain != nullptr) state->swapchain->Release();
#if NW_PLAYER_DLSS
    state->reconstruction.close();
#endif
#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
    if (state->info_queue1 != nullptr) {
        if (state->info_queue_callback_cookie != 0u) {
            (void)state->info_queue1->UnregisterMessageCallback(
                state->info_queue_callback_cookie);
            state->info_queue_callback_cookie = 0u;
        }
        state->info_queue1->Release();
        state->info_queue1 = nullptr;
    }
    if (state->info_queue != nullptr) state->info_queue->Release();
#endif
    if (state->fence_event != nullptr) CloseHandle(state->fence_event);
    if (state->fence != nullptr) state->fence->Release();
    if (state->queue != nullptr) state->queue->Release();
#if defined(NW13_INLINE_RAY)
    state->film_ray = {};
#endif
    if (state->device != nullptr) state->device->Release();
    if (state->adapter != nullptr) state->adapter->Release();
    if (state->factory != nullptr) state->factory->Release();
#endif
    platform_->window.Destroy();
    platform_.reset();
}

std::string PackagePlayer::diagnostics_json() const {
    std::string json = "[";
    for (std::size_t index = 0u; index < diagnostics_.size(); ++index) {
        const PlayerDiagnostic& diagnostic = diagnostics_[index];
        if (index != 0u) json += ",";
        json += "{\"category\":\"" + JsonEscape(diagnostic.category) + "\"";
        json += ",\"code\":\"" + JsonEscape(diagnostic.code) + "\"";
        json += ",\"requirement\":\"" + JsonEscape(diagnostic.requirement) +
                "\"";
        json += ",\"required_value\":\"" +
                JsonEscape(diagnostic.required_value) + "\"";
        json += ",\"observed_value\":\"" +
                JsonEscape(diagnostic.observed_value) + "\"";
        json += ",\"profile_id\":\"" + JsonEscape(diagnostic.profile_id) +
                "\"";
        json += ",\"requirements_digest\":\"" +
                JsonEscape(diagnostic.requirements_digest) + "\"";
        json += ",\"stage\":\"" + JsonEscape(diagnostic.stage) + "\"";
        json += ",\"message\":\"" + JsonEscape(diagnostic.message) + "\"}";
    }
    json += "]";
    return json;
}

int PackagePlayer::Report(bool force_diagnostic_output) const noexcept {
#if defined(NW_PROFILE_DEV) && NW_PROFILE_DEV
    constexpr bool kProfileDev = true;
#else
    constexpr bool kProfileDev = false;
#endif
    const int exit_code = static_cast<int>(last_exit_);
    if ((kProfileDev || force_diagnostic_output) &&
        last_exit_ != ExitCode::Success) {
        std::fprintf(stderr, "NW_PLAYER_DIAGNOSTICS=%s\n",
                     diagnostics_json().c_str());
        for (const auto& diagnostic : diagnostics_) {
            std::fprintf(
                stderr,
                "[NW-DIAG][category=%s][code=%s][stage=%s][profile_id=%s]"
                "[requirements_digest=%s][requirement=%s][required=%s]"
                "[observed=%s] detail=\"%s\" recovery=\"%s\"\n",
                diagnostic.category.c_str(), diagnostic.code.c_str(),
                diagnostic.stage.c_str(), diagnostic.profile_id.c_str(),
                diagnostic.requirements_digest.c_str(),
                diagnostic.requirement.c_str(),
                diagnostic.required_value.c_str(),
                diagnostic.observed_value.c_str(),
                diagnostic.message.c_str(),
                ExitCodeRecoverySemantics(last_exit_));
        }
        std::fflush(stderr);
        if (!diagnostics_.empty()) {
            DiagnosticRecord record{};
            record.exit_code = last_exit_;
            record.stage = diagnostics_.front().stage.c_str();
            record.detail = diagnostics_.front().message.c_str();
            (void)ReportAndConvertExitCode(record,
                                           force_diagnostic_output);
        }
    }
    return exit_code;
}

void PackagePlayer::SetQueriedCapabilitiesForTesting(
    const QueriedAdapterCapabilities& capabilities) {
    capabilities_ = capabilities;
    capabilities_overridden_ = true;
}

void PackagePlayer::SetResourceAllocationQueryForTesting(
    ResourceAllocationQueryFn query, void* user_data) {
    allocation_query_ = query;
    allocation_user_data_ = user_data;
}

void PackagePlayer::SetForceDeviceRemovedForTesting(bool removed) noexcept {
    force_device_removed_ = removed;
}

void PackagePlayer::SetForceRootSignatureCreationFailureForTesting(
    bool fail) noexcept {
    force_root_signature_creation_failure_ = fail;
}

void PackagePlayer::SetForcePipelineCreationFailureForTesting(
    bool fail) noexcept {
    force_pipeline_creation_failure_ = fail;
}

void PackagePlayer::SetSimulatePostInitializationAllocationForTesting(
    bool allocate) noexcept {
    simulate_post_initialization_allocation_ = allocate;
}

bool PackagePlayer::SetWindowMinimizedForTesting(bool minimized) noexcept {
    if (platform_ == nullptr) {
        return false;
    }
    platform_->window.SetSimulatedMinimized(minimized);
    return true;
}

bool PackagePlayer::BuildFramePlanForTesting(const package::Package& pkg) {
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (!platform_) platform_ = std::make_unique<PlatformState>();
#endif
    diagnostics_.clear();
    last_exit_ = ExitCode::Success;
    package_ = pkg;
    last_root_constants_.fill(0u);
    last_root_constant_count_ = 0u;
    timeline_parameter_id_ = 0u;
    timeline_tick_ = 0u;
    timeline_override_active_ = false;
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    return BuildFrameInstructionPlan() && (!whole_dxr_requested_ || (whole_dxr_valid_ && BindWholeFilmDxrOps()));
#else
    return BuildFrameInstructionPlan();
#endif
}

bool PackagePlayer::ApplyFramePlanForTesting(std::uint64_t tick) {
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
    const auto frame_tick = EffectiveTimelineTick(tick);
    const auto& operations = frame_ops_;
    constexpr bool composed = false;
#else
    FrameSelection selected;
    if (!SelectFrameRange(tick, selected)) return false;
    auto frame_tick = selected.tick;
    const auto operations = std::span<const FrameOp>(frame_ops_).subspan(selected.first, selected.count);
    const bool composed = selected.composed;
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (UsesSampledSceneHistory(package_)) {
        history_simulation_tick_ = SceneHistoryTargetStep(package_, frame_tick);
        history_pending_ticks_ = 0u;
        ++history_steps_executed_;
    } else if (!package_.history.empty()) {
        const std::uint64_t target_sim =
            tick / package::kTimelineTicksPerSimulationTick;
        if (target_sim < history_simulation_tick_) {
            Fail(ExitCode::InvalidArguments, "history",
                 "history_backward_seek_requires_reinitialization",
                 "simulation_tick",
                 std::to_string(history_simulation_tick_),
                 std::to_string(target_sim), "renderAtTick",
                 "device playback cannot rewind History state without "
                 "an explicit reinitialization/checkpoint restore");
            return false;
        }
        const std::uint64_t required = target_sim - history_simulation_tick_;
        const std::uint64_t processed =
            history_work_cap_ == 0u
                ? required
                : std::min<std::uint64_t>(required, history_work_cap_);
        const std::uint64_t loop_sim_ticks =
            history_loop_ticks_ != 0u &&
                    history_loop_ticks_ %
                            package::kTimelineTicksPerSimulationTick ==
                        0u
                ? history_loop_ticks_ /
                      package::kTimelineTicksPerSimulationTick
                : 0u;
        for (std::uint64_t iteration = 0u; iteration < processed;
             ++iteration) {
            const std::uint64_t next_tick =
                history_simulation_tick_ + iteration + 1u;
            const bool boundary =
                loop_sim_ticks > 0u && next_tick % loop_sim_ticks == 0u;
            for (const auto& record : package_.history) {
                if (boundary && record.reset_policy == "on-loop") {
                    ++history_loop_resets_;
                } else {
                    ++history_steps_executed_;
                }
            }
        }
        history_simulation_tick_ += processed;
        history_pending_ticks_ = target_sim - history_simulation_tick_;
    }
#endif
    bool timeline_override = !composed && timeline_override_active_;
    std::uint32_t timeline_parameter = timeline_parameter_id_;
    std::uint64_t timeline_value = timeline_tick_;
    last_root_constants_.fill(0u);
    last_root_constant_count_ = 0u;
    for (const auto& op : operations) {
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        if (op.instruction_index == selected.global_clock_op) {
            frame_tick = tick;
            timeline_override = false;
        }
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        if (op.type == FrameOp::Type::SimulationStep) {
            continue;
        }
#endif
        if (op.type == FrameOp::Type::SetTimeline) {
            timeline_override = true;
            timeline_parameter = op.parameter_id;
            timeline_value =
                op.tick_value >
                        std::numeric_limits<std::uint64_t>::max() -
                            frame_tick
                    ? std::numeric_limits<std::uint64_t>::max()
                    : op.tick_value + frame_tick;
            timeline_parameter_id_ = timeline_parameter;
            timeline_tick_ = timeline_value;
            timeline_override_active_ = true;
        } else if ((op.type == FrameOp::Type::SetRootConstants ||
                    op.type == FrameOp::Type::SetGraphicsRootConstants) &&
                   op.constant_count > 0u) {
            std::array<std::uint32_t,
                       package::kMaxRootSignatureDwordCost>
                values = op.constants;
            bool timeline_applied = false;
            if (timeline_override) {
                for (std::uint32_t entry = 0u; entry < op.parameter_count;
                     ++entry) {
                    if (op.parameter_ids[entry] != timeline_parameter) {
                        continue;
                    }
                    WriteTimelineTick(
                        values.data(),
                        static_cast<std::uint32_t>(
                            op.parameter_offsets[entry]),
                        op.parameter_sizes[entry],
                        op.parameter_tick_kinds[entry], timeline_value);
                    timeline_applied = true;
                    break;
                }
            }
            if (!timeline_applied && op.time_byte_offset >= 0 &&
                static_cast<std::uint32_t>(op.time_byte_offset) + 4u <=
                    op.constant_count * 4u) {
                WriteTimelineTick(
                    values.data(), static_cast<std::uint32_t>(op.time_byte_offset),
                    4u, op.time_tick_kind, frame_tick);
            }
            last_root_constants_ = values;
            last_root_constant_count_ = op.constant_count;
        }
    }
    return true;
}

#if NW_PLAYER_DIAGNOSTICS
void PackagePlayer::SetCaptureHook(CaptureHook hook,
                                   void* user_data) noexcept {
    instrumentation_.SetCaptureHook(hook, user_data);
}
#endif

#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
#undef Fail
#endif

} // namespace nw::player
