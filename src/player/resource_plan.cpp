#include "resource_plan.h"

#include <algorithm>
#include <limits>
#include <map>
#include <set>
#include <string>
#include <utility>
#include <vector>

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

#if defined(_WIN32)
#include <d3d12.h>
#include <dxgi.h>
#endif

namespace nw::player {
namespace {

constexpr std::uint64_t kDefaultHeapAlignment = 64u * 1024u;
#if defined(_WIN32)
static_assert(kDefaultHeapAlignment == D3D12_DEFAULT_RESOURCE_PLACEMENT_ALIGNMENT);
#endif

#if defined(_WIN32)
DXGI_FORMAT PlacedFormat(const std::string& format) {
    if (format == "DXGI_FORMAT_R8G8B8A8_UNORM") {
        return DXGI_FORMAT_R8G8B8A8_UNORM;
    }
    if (format == "DXGI_FORMAT_B8G8R8A8_UNORM") {
        return DXGI_FORMAT_B8G8R8A8_UNORM;
    }
    if (format == "DXGI_FORMAT_R8_UNORM") return DXGI_FORMAT_R8_UNORM;
    if (format == "DXGI_FORMAT_R16_FLOAT") return DXGI_FORMAT_R16_FLOAT;
    if (format == "DXGI_FORMAT_R16G16_FLOAT") {
        return DXGI_FORMAT_R16G16_FLOAT;
    }
    if (format == "DXGI_FORMAT_R16G16B16A16_FLOAT") {
        return DXGI_FORMAT_R16G16B16A16_FLOAT;
    }
    if (format == "DXGI_FORMAT_R32_FLOAT") return DXGI_FORMAT_R32_FLOAT;
    if (format == "DXGI_FORMAT_R32G32_FLOAT") {
        return DXGI_FORMAT_R32G32_FLOAT;
    }
    if (format == "DXGI_FORMAT_R32G32B32_FLOAT") {
        return DXGI_FORMAT_R32G32B32_FLOAT;
    }
    if (format == "DXGI_FORMAT_R32G32B32A32_FLOAT") {
        return DXGI_FORMAT_R32G32B32A32_FLOAT;
    }
    if (format == "DXGI_FORMAT_R32_UINT") return DXGI_FORMAT_R32_UINT;
    if (format == "DXGI_FORMAT_R10G10B10A2_UNORM") {
        return DXGI_FORMAT_R10G10B10A2_UNORM;
    }
    if (format == "DXGI_FORMAT_R11G11B10_FLOAT") {
        return DXGI_FORMAT_R11G11B10_FLOAT;
    }
    if (format == "DXGI_FORMAT_D32_FLOAT") return DXGI_FORMAT_D32_FLOAT;
    if (format == "DXGI_FORMAT_D24_UNORM_S8_UINT") {
        return DXGI_FORMAT_D24_UNORM_S8_UINT;
    }
    return DXGI_FORMAT_UNKNOWN;
}

D3D12_RESOURCE_DESC PlacedResourceDesc(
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
        desc.Format = PlacedFormat(resource.format);
        desc.SampleDesc.Count = 1u;
        desc.Layout = D3D12_TEXTURE_LAYOUT_UNKNOWN;
    } else {
        desc.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE3D;
        desc.Width = resource.width;
        desc.Height = resource.height;
        desc.DepthOrArraySize = static_cast<UINT16>(resource.depth);
        desc.MipLevels = static_cast<UINT16>(resource.mip_levels);
        desc.Format = PlacedFormat(resource.format);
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
#endif

std::uint32_t BytesPerElement(const std::string& format) {
    if (format == "DXGI_FORMAT_R8G8B8A8_UNORM") return 4u;
    if (format == "DXGI_FORMAT_R32G32B32A32_FLOAT") return 16u;
    if (format == "DXGI_FORMAT_R32_UINT") return 4u;
    if (format == "DXGI_FORMAT_D32_FLOAT") return 4u;
    return 0u;
}

std::uint64_t CheckedAdd(std::uint64_t a, std::uint64_t b, bool* ok) {
    if (b > std::numeric_limits<std::uint64_t>::max() - a) {
        *ok = false;
        return 0u;
    }
    return a + b;
}

std::uint64_t CheckedRoundUp(std::uint64_t value, std::uint64_t alignment,
                             bool* ok) {
    if (!*ok || alignment == 0u) {
        *ok = false;
        return 0u;
    }
    const std::uint64_t remainder = value % alignment;
    return CheckedAdd(value, remainder == 0u ? 0u : alignment - remainder, ok);
}

bool ValidPhysicalAllocation(const ResourceAllocationQuery& q) {
    return q.valid && q.size_bytes != 0u &&
           q.size_bytes != std::numeric_limits<std::uint64_t>::max() &&
           q.alignment != 0u;
}

std::uint64_t CheckedMul(std::uint64_t a, std::uint64_t b, bool* ok) {
    if (a != 0u && b > std::numeric_limits<std::uint64_t>::max() / a) {
        *ok = false;
        return 0u;
    }
    return a * b;
}

void AddPlanFailure(ResourcePlanResult* result,
                    std::string code,
                    std::string requirement,
                    std::string required_value,
                    std::string observed_value,
                    std::string detail,
                    const package::Package& pkg) {
    CapabilityRequirementFailure failure{};
    failure.code = std::move(code);
    failure.requirement = std::move(requirement);
    failure.required_value = std::move(required_value);
    failure.observed_value = std::move(observed_value);
    failure.profile_id = pkg.capability.profile_id;
    failure.requirements_digest = pkg.capability.requirements_digest;
    failure.detail = std::move(detail);
    result->failures.push_back(std::move(failure));
}

#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
// Preserve fail-closed planning while removing diagnostic payload construction
// from the exact, build-time-validated NW-07 release.
#define AddPlanFailure(result, ...)                                            \
    do {                                                                       \
        (result)->failures.emplace_back();                                     \
    } while (false)
#endif

std::string AliasCandidateGroup(const package::ResourceDescriptor& resource) {
    if (resource.kind == "buffer") {
        return "buffer:" + resource.format + ":" + resource.usage;
    }
    return resource.kind + ":" + resource.format + ":" + resource.usage + ":" +
           std::to_string(resource.width) + "x" +
           std::to_string(resource.height) + "x" +
           std::to_string(resource.depth);
}

bool UsageRequiresUavOrdering(const std::string& usage) {
    return usage == "uav" || usage == "uav_srv";
}

#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
bool IsHistoryStateResource(const package::Package& pkg,
                            std::uint32_t resource_id) {
    for (const auto& record : pkg.history) {
        if (record.current_resource_id == resource_id ||
            record.previous_resource_id == resource_id) {
            return true;
        }
    }
    return false;
}
#endif

struct DerivedResourceUse {
    std::uint64_t first_frame = std::numeric_limits<std::uint64_t>::max();
    std::uint64_t last_frame = 0u;
    std::uint64_t activation_frame = std::numeric_limits<std::uint64_t>::max();
    bool frame_access = false;
    bool read = false;
    bool write = false;
    bool initialized = false;
    bool persistent = false;
    std::string alias_group;
};

bool BarrierStateWrites(std::uint32_t state) {
    switch (state) {
        case 3u:  // RENDER_TARGET
        case 4u:  // UNORDERED_ACCESS
        case 5u:  // DEPTH_WRITE
        case 9u:  // COPY_DEST
            return true;
        default:
            return false;
    }
}

#if NW06_COMPILE_ANY_RUNTIME
std::map<std::uint32_t, DerivedResourceUse> DeriveResourceUses(
    const package::Package& pkg) {
    std::map<std::uint32_t, DerivedResourceUse> uses;
    std::map<std::uint32_t, const package::ResourceDescriptor*> by_id;
    for (const auto& resource : pkg.resources) {
        DerivedResourceUse use{};
        use.alias_group = AliasCandidateGroup(resource);
        uses[resource.resource_id] = use;
        by_id[resource.resource_id] = &resource;
    }

    std::map<std::uint32_t, const package::RootSignatureRecord*> roots_by_id;
    for (const auto& root : pkg.root_signatures) {
        roots_by_id[root.root_signature_id] = &root;
    }
    const auto binding_usage_for = [&roots_by_id](std::uint32_t root_id,
                                                  std::uint32_t root_parameter)
        -> std::string {
        const auto root_it = roots_by_id.find(root_id);
        if (root_it == roots_by_id.end() || root_it->second == nullptr) {
            return {};
        }
        for (const auto& binding : root_it->second->bindings) {
            if (binding.root_parameter == root_parameter) {
                return binding.usage;
            }
        }
        return {};
    };
    const auto effective_usage =
        [&by_id](std::uint32_t resource_id,
                 const std::string& binding) -> std::string {
        if (!binding.empty()) return binding;
        const auto it = by_id.find(resource_id);
        return it == by_id.end() ? std::string{} : it->second->usage;
    };

    // Initialization-produced contents are lifetime roots: resources uploaded
    // or written by GPU initialization may not be aliased over by frame
    // scratch that is still expected to preserve those contents.
    std::map<std::uint32_t, std::map<std::uint32_t, std::string>>
        init_bound_by_root;
    std::uint32_t init_root_signature_id = 0u;
    for (const auto& instruction : pkg.initialization) {
        std::vector<std::uint32_t> refs;
        for (const auto& operand : instruction.operands) {
            if (operand.type == package::OperandType::ResourceRef) {
                refs.push_back(operand.u32);
            }
        }
        if (instruction.opcode == "init.set_root_signature") {
            const std::uint32_t root_id =
                instruction.operands.empty() ? 0u
                                             : instruction.operands[0].u32;
            if (root_id != init_root_signature_id) {
                init_root_signature_id = root_id;
                init_bound_by_root.clear();
            }
        } else if (instruction.opcode == "init.set_descriptor_table" ||
                   instruction.opcode == "init.set_root_constants") {
            const std::uint32_t root_parameter =
                instruction.operands.empty() ? 0u
                                             : instruction.operands[0].u32;
            const std::string binding =
                instruction.opcode == "init.set_root_constants"
                    ? std::string("cbv")
                    : binding_usage_for(init_root_signature_id,
                                        root_parameter);
            auto& root_bindings = init_bound_by_root[root_parameter];
            root_bindings.clear();
            for (const std::uint32_t resource_id : refs) {
                root_bindings[resource_id] =
                    effective_usage(resource_id, binding);
            }
        } else if (instruction.opcode == "init.dispatch") {
            for (const auto& root_binding : init_bound_by_root) {
                for (const auto& resource_binding : root_binding.second) {
                    const auto it = uses.find(resource_binding.first);
                    if (it == uses.end()) continue;
                    if (resource_binding.second == "uav" ||
                        resource_binding.second == "uav_srv") {
                        it->second.initialized = true;
                        it->second.write = true;
                    } else if (resource_binding.second == "srv" ||
                               resource_binding.second == "cbv") {
                        it->second.read = true;
                    }
                }
            }
        } else if (instruction.opcode == "init.upload_resource") {
            for (const std::uint32_t resource_id : refs) {
                auto it = uses.find(resource_id);
                if (it == uses.end()) continue;
                it->second.initialized = true;
                it->second.write = true;
            }
        } else if (instruction.opcode == "init.set_render_targets") {
            for (const auto id : refs) {
                auto found = uses.find(id);
                if (found == uses.end()) continue;
                found->second.initialized = true;
                found->second.write = true;
            }
        } else if (instruction.opcode == "init.set_indexed_mesh" || instruction.opcode == "init.execute_indirect" ||
                   instruction.opcode == "init.set_graphics_descriptor_table") {
            for (const auto id : refs) {
                auto found = uses.find(id);
                if (found != uses.end()) found->second.read = true;
            }
        }
    }

    // Descriptor bindings remain live for every subsequent frame.dispatch even
    // though those dispatches carry no ResourceRef operand.  Track the active
    // binding set, and derive read/write access from the active root binding's
    // usage rather than a combined uav_srv resource usage.
    std::map<std::uint32_t, std::map<std::uint32_t, std::string>>
        bound_by_root;
    std::uint32_t active_root_signature_id = 0u;
    std::uint64_t frame_index = 0u;
    std::set<std::uint32_t> explicit_pipelines;
    for (const auto& instruction : pkg.initialization)
        if (instruction.opcode == "init.create_graphics_pipeline_state" && instruction.operands.size() == 6u)
            explicit_pipelines.insert(instruction.operands[0].u32);
    bool explicit_pipeline = false;
    std::vector<std::uint32_t> indexed_mesh;
    std::vector<std::uint32_t> attachments;
    auto mark = [&](std::uint32_t resource_id, bool read, bool write) {
        auto it = uses.find(resource_id);
        if (it == uses.end()) return;
        it->second.read = it->second.read || read;
        it->second.write = it->second.write || write;
        it->second.frame_access = true;
        it->second.first_frame =
            std::min(it->second.first_frame, frame_index);
        it->second.activation_frame =
            std::min(it->second.activation_frame, frame_index);
        it->second.last_frame =
            std::max(it->second.last_frame, frame_index);
    };
    for (const auto& instruction : pkg.frame) {
        const auto refs = [&instruction]() {
            std::vector<std::uint32_t> values;
            for (const auto& operand : instruction.operands) {
                if (operand.type == package::OperandType::ResourceRef) {
                    values.push_back(operand.u32);
                }
            }
            return values;
        };
        if (instruction.opcode == "frame.select_cue") {
            active_root_signature_id = 0u;
            bound_by_root.clear();
            indexed_mesh.clear();
            attachments.clear();
            explicit_pipeline = false;
        } else if (instruction.opcode == "frame.set_graphics_pipeline") {
            explicit_pipeline = !instruction.operands.empty() &&
                explicit_pipelines.count(instruction.operands[0].u32) != 0u;
        } else if (instruction.opcode == "frame.set_indexed_mesh") {
            indexed_mesh = refs();
        } else if (instruction.opcode == "frame.set_root_signature" ||
            instruction.opcode == "frame.set_graphics_root_signature") {
            const std::uint32_t root_id =
                instruction.operands.empty() ? 0u
                                             : instruction.operands[0].u32;
            if (root_id != active_root_signature_id) {
                active_root_signature_id = root_id;
                bound_by_root.clear();
            }
        } else if (instruction.opcode == "frame.set_descriptor_table" ||
            instruction.opcode == "frame.set_root_constants" ||
            instruction.opcode == "frame.set_graphics_descriptor_table" ||
            instruction.opcode == "frame.set_graphics_root_constants") {
            const std::uint32_t root_parameter =
                instruction.operands.empty()
                    ? 0u
                    : instruction.operands[0].u32;
            const bool root_constants =
                instruction.opcode == "frame.set_root_constants" ||
                instruction.opcode == "frame.set_graphics_root_constants";
            const std::string binding =
                root_constants
                    ? std::string("cbv")
                    : binding_usage_for(active_root_signature_id,
                                        root_parameter);
            auto& root_bindings = bound_by_root[root_parameter];
            root_bindings.clear();
            for (const std::uint32_t resource_id : refs()) {
                root_bindings[resource_id] =
                    effective_usage(resource_id, binding);
                mark(resource_id, true, false);
            }
        } else if (instruction.opcode == "frame.dispatch") {
            for (const auto& binding : bound_by_root) {
                for (const auto& resource_binding : binding.second) {
                    if (resource_binding.second == "uav" ||
                        resource_binding.second == "uav_srv") {
                        mark(resource_binding.first, true, true);
                    } else if (resource_binding.second == "srv" ||
                               resource_binding.second == "cbv") {
                        mark(resource_binding.first, true, false);
                    }
                }
            }
        } else if (instruction.opcode == "frame.set_render_targets") {
            std::vector<std::uint32_t> ids = refs();
            attachments = ids;
            indexed_mesh.clear();
            if (!ids.empty()) mark(ids[0], false, true);
            if (ids.size() > 1u) mark(ids[1], false, true);
        } else if (instruction.opcode == "frame.execute_indirect") {
            for (const auto resource_id : refs()) {
                mark(resource_id, true, false);
            }
            for (const auto& binding : bound_by_root) {
                for (const auto& resource_binding : binding.second) {
                    mark(resource_binding.first, true, false);
                }
            }
            if (explicit_pipeline) {
                for (const auto id : indexed_mesh) mark(id, true, false);
                for (const auto id : attachments) mark(id, true, true);
            }
            for (const auto& resource : pkg.resources) {
                if (!explicit_pipeline && (resource.name == "vertices" ||
                    resource.name == "indices")) {
                    mark(resource.resource_id, true, false);
                }
            }
        } else if (instruction.opcode == "frame.copy_buffer") {
            std::vector<std::uint32_t> ids = refs();
            if (!ids.empty()) mark(ids[0], true, false);
            if (ids.size() > 1u) mark(ids[1], false, true);
        } else if (instruction.opcode == "frame.barrier") {
            if (!instruction.operands.empty()) {
                const bool writes =
                    BarrierStateWrites(instruction.operands[0].u32);
                for (const auto resource_id : refs()) {
                    mark(resource_id, true, writes);
                }
            }
        } else if (instruction.opcode == "frame.present") {
            for (const auto resource_id : refs()) {
                mark(resource_id, true, false);
            }
        } else {
            for (const auto resource_id : refs()) {
                mark(resource_id, true, false);
            }
        }
        ++frame_index;
    }

    for (auto& entry : uses) {
        DerivedResourceUse& use = entry.second;
        const auto resource_it = by_id.find(entry.first);
        if (resource_it == by_id.end()) continue;
        const std::string& usage = resource_it->second->usage;
        // Constant/uniform inputs, samples, readback targets, and any resource
        // whose contents originate in initialization persist across frames.
        use.persistent = usage == "cbv" || usage == "sampler" ||
                         usage == "readback" || use.initialized ||
                         (use.read && !use.write);
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        if (IsHistoryStateResource(pkg, entry.first)) {
            // NW-09 current/previous history state is live across every tick
            // and frame and must never enter the transient alias pool.
            use.persistent = true;
        }
#endif
        if (!use.frame_access) {
            use.first_frame = 0u;
            use.last_frame = 0u;
        }
    }
    return uses;
}

#else
std::map<std::uint32_t, DerivedResourceUse> DeriveResourceUses(
    const package::Package& pkg) {
    std::map<std::uint32_t, DerivedResourceUse> uses;
    std::map<std::uint32_t, const package::ResourceDescriptor*> by_id;
    for (const auto& resource : pkg.resources) {
        DerivedResourceUse use{};
        use.alias_group = AliasCandidateGroup(resource);
        uses[resource.resource_id] = use;
        by_id[resource.resource_id] = &resource;
    }

    // Initialization-produced contents are lifetime roots: a resource uploaded
    // during initialization may not be aliased over by frame scratch that is
    // still expected to preserve those contents.
    for (const auto& instruction : pkg.initialization) {
        for (const auto& operand : instruction.operands) {
            if (operand.type != package::OperandType::ResourceRef) continue;
            auto it = uses.find(operand.u32);
            if (it == uses.end()) continue;
            if (instruction.opcode == "init.upload_resource") {
                it->second.initialized = true;
                it->second.write = true;
            }
        }
    }

    // Descriptor bindings remain live for every subsequent frame.dispatch even
    // though those dispatches carry no ResourceRef operand.  Track the active
    // binding set, and derive read/write access from each resource's usage.
    std::map<std::uint32_t, std::set<std::uint32_t>> bound_by_root;
    std::uint32_t active_root_signature_id = 0u;
    std::uint64_t frame_index = 0u;
    auto mark = [&](std::uint32_t resource_id, bool read, bool write) {
        auto it = uses.find(resource_id);
        if (it == uses.end()) return;
        it->second.read = it->second.read || read;
        it->second.write = it->second.write || write;
        it->second.frame_access = true;
        it->second.first_frame =
            std::min(it->second.first_frame, frame_index);
        it->second.activation_frame =
            std::min(it->second.activation_frame, frame_index);
        it->second.last_frame =
            std::max(it->second.last_frame, frame_index);
    };
    for (const auto& instruction : pkg.frame) {
        const auto refs = [&instruction]() {
            std::vector<std::uint32_t> values;
            for (const auto& operand : instruction.operands) {
                if (operand.type == package::OperandType::ResourceRef) {
                    values.push_back(operand.u32);
                }
            }
            return values;
        };
        if (instruction.opcode == "frame.set_root_signature" ||
            instruction.opcode == "frame.set_graphics_root_signature") {
            const std::uint32_t root_id =
                instruction.operands.empty() ? 0u
                                             : instruction.operands[0].u32;
            if (root_id != active_root_signature_id) {
                active_root_signature_id = root_id;
                bound_by_root.clear();
            }
        } else if (instruction.opcode == "frame.set_descriptor_table" ||
            instruction.opcode == "frame.set_root_constants") {
            const std::uint32_t root_parameter =
                instruction.operands.empty()
                    ? 0u
                    : instruction.operands[0].u32;
            bound_by_root[root_parameter] = std::set<std::uint32_t>{};
            for (const auto resource_id : refs()) {
                bound_by_root[root_parameter].insert(resource_id);
                if (instruction.opcode == "frame.set_root_constants") {
                    mark(resource_id, true, false);
                }
            }
        } else if (instruction.opcode == "frame.dispatch") {
            for (const auto& binding : bound_by_root) {
                for (const auto resource_id : binding.second) {
                    const auto resource_it = by_id.find(resource_id);
                    if (resource_it == by_id.end()) continue;
                    const std::string& usage = resource_it->second->usage;
                    if (usage == "uav") {
                        mark(resource_id, true, true);
                    } else if (usage == "srv" || usage == "cbv") {
                        mark(resource_id, true, false);
                    }
                }
            }
        } else if (instruction.opcode == "frame.copy_buffer") {
            std::vector<std::uint32_t> ids = refs();
            if (!ids.empty()) mark(ids[0], true, false);
            if (ids.size() > 1u) mark(ids[1], false, true);
        } else if (instruction.opcode == "frame.barrier") {
            if (!instruction.operands.empty()) {
                const bool writes =
                    BarrierStateWrites(instruction.operands[0].u32);
                for (const auto resource_id : refs()) {
                    mark(resource_id, true, writes);
                }
            }
        } else if (instruction.opcode == "frame.present") {
            for (const auto resource_id : refs()) {
                mark(resource_id, true, false);
            }
        } else {
            for (const auto resource_id : refs()) {
                mark(resource_id, true, false);
            }
        }
        ++frame_index;
    }

    for (auto& entry : uses) {
        DerivedResourceUse& use = entry.second;
        const auto resource_it = by_id.find(entry.first);
        if (resource_it == by_id.end()) continue;
        const std::string& usage = resource_it->second->usage;
        // Constant/uniform inputs, samples, readback targets, and any resource
        // whose contents originate in initialization persist across frames.
        use.persistent = usage == "cbv" || usage == "sampler" ||
                         usage == "readback" || use.initialized ||
                         (use.read && !use.write);
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        if (IsHistoryStateResource(pkg, entry.first)) {
            use.persistent = true;
        }
#endif
        if (!use.frame_access) {
            use.first_frame = 0u;
            use.last_frame = 0u;
        }
    }
    return uses;
}

#endif

void DeriveLifetimes(const package::Package& pkg, ResourcePlan* plan) {
    const auto uses = DeriveResourceUses(pkg);
    for (auto& placement : plan->placements) {
        const auto it = uses.find(placement.descriptor.resource_id);
        placement.lifetime.resource_id = placement.descriptor.resource_id;
        placement.lifetime.permitted_alias_group =
            AliasCandidateGroup(placement.descriptor);
        if (it == uses.end()) {
            placement.lifetime.first_use_frame =
                std::numeric_limits<std::uint64_t>::max();
            placement.lifetime.last_use_frame = 0u;
            continue;
        }
        placement.lifetime.referenced_by_frame = it->second.frame_access;
        placement.lifetime.first_use_frame = it->second.first_frame;
        placement.lifetime.last_use_frame = it->second.last_frame;
    }
}

bool LifetimesOverlap(const ResourceLogicalLifetime& left,
                      const ResourceLogicalLifetime& right) {
    return !(left.last_use_frame < right.first_use_frame ||
             right.last_use_frame < left.first_use_frame);
}

} // namespace

const ResourcePlacement* ResourcePlan::Find(
    std::uint32_t resource_id) const noexcept {
    for (const auto& placement : placements) {
        if (placement.descriptor.resource_id == resource_id) {
            return &placement;
        }
    }
    return nullptr;
}

bool ResourcePlan::UsesOnlyNonAliasedPlacements() const noexcept {
    for (const auto& placement : placements) {
        if (placement.aliased ||
            placement.kind != ResourcePlacementKind::NonAliasedCommitted ||
            placement.heap_offset_bytes != 0u) {
            return false;
        }
    }
    return true;
}

ResourcePlanResult BuildAliasedResourcePlan(
    const package::Package& pkg,
    ResourceAllocationQueryFn query,
    void* user_data,
    std::uint32_t frames_in_flight) {
    ResourcePlanResult result{};
    if (query == nullptr) {
        AddPlanFailure(
            &result, "resource_allocation_info_unavailable",
            "GetResourceAllocationInfo", "adapter allocation query",
            "unavailable",
            "physical alias realization requires a real adapter allocation "
            "query; simulated placement is never a silent fallback", pkg);
        result.exit_code = ExitCode::ResourceAllocationFailed;
        return result;
    }
    frames_in_flight = std::max<std::uint32_t>(1u, std::min<std::uint32_t>(3u, frames_in_flight));
    std::set<std::uint32_t> seen_ids;
    bool arithmetic_ok = true;
    std::map<std::uint32_t, ResourceAllocationQuery> allocations;
    std::map<std::uint32_t, bool> persistent;
    std::map<std::uint32_t, ResourceLogicalLifetime> lifetimes;
    std::map<std::string, std::vector<std::uint32_t>> groups;
    const auto derived_uses = DeriveResourceUses(pkg);

    for (const auto& resource : pkg.resources) {
        if (!seen_ids.insert(resource.resource_id).second) {
            AddPlanFailure(&result, "package_resource_id", "resource_id",
                           "unique", "duplicate",
                           "duplicate resource id in aliased realization plan",
                           pkg);
            continue;
        }
        const ResourceAllocationQuery allocation = query(resource, user_data);
        if (!ValidPhysicalAllocation(allocation)) {
            AddPlanFailure(
                &result, "resource_allocation_info_unavailable",
                "GetResourceAllocationInfo", "valid size/alignment",
                allocation.detail.empty() ? "unavailable" : allocation.detail,
                "adapter-specific allocation query failed", pkg);
            continue;
        }
        allocations[resource.resource_id] = allocation;
        const auto use_it = derived_uses.find(resource.resource_id);
        persistent[resource.resource_id] =
            use_it != derived_uses.end() && use_it->second.persistent;
        if (!persistent[resource.resource_id]) {
            groups[AliasCandidateGroup(resource)].push_back(resource.resource_id);
        }
    }

    // Derive complete binding-aware lifetimes.  A descriptor-table binding
    // makes its resource live for every following dispatch until rebinding,
    // even though frame.dispatch itself contains no ResourceRef operand.
    for (const auto& resource : pkg.resources) {
        ResourceLogicalLifetime lifetime{};
        lifetime.resource_id = resource.resource_id;
        lifetime.permitted_alias_group = AliasCandidateGroup(resource);
        const auto use_it = derived_uses.find(resource.resource_id);
        if (use_it != derived_uses.end()) {
            lifetime.referenced_by_frame = use_it->second.frame_access;
            lifetime.first_use_frame = use_it->second.first_frame;
            lifetime.last_use_frame = use_it->second.last_frame;
        } else {
            lifetime.first_use_frame =
                std::numeric_limits<std::uint64_t>::max();
            lifetime.last_use_frame = 0u;
        }
        lifetimes[resource.resource_id] = lifetime;
    }

    std::uint64_t cursor = 0u;
    for (const auto& resource : pkg.resources) {
        const auto allocation_it = allocations.find(resource.resource_id);
        if (allocation_it == allocations.end()) continue;
        const bool is_persistent = persistent[resource.resource_id];
        const std::uint32_t instances = is_persistent ? 1u : frames_in_flight;
        std::uint32_t aliased_count = 0u;
        for (std::uint32_t instance = 0u; instance < instances; ++instance) {
            const auto rounded_cursor =
                CheckedRoundUp(cursor, allocation_it->second.alignment, &arithmetic_ok);
            if (!arithmetic_ok) break;
            cursor = rounded_cursor;
            ResourcePlacement placement{};
            placement.descriptor = resource;
            placement.kind = ResourcePlacementKind::NonAliasedCommitted;
            placement.allocation_size_bytes = allocation_it->second.size_bytes;
            placement.allocation_alignment = allocation_it->second.alignment;
            placement.heap_offset_bytes = cursor;
            placement.aliased = false;
            placement.frame_slot_instance = instance;
            placement.lifetime = lifetimes[resource.resource_id];

            // Reuse an earlier placement in the same compatible group when the
            // logical lifetimes do not intersect.  Resources that are persistent
            // or that overlap in time always receive independent storage.
            for (const auto& candidate : result.plan.placements) {
                if (is_persistent) continue;
                if (candidate.frame_slot_instance != instance) continue;
                if (persistent[candidate.descriptor.resource_id]) continue;
                if (candidate.lifetime.permitted_alias_group !=
                    placement.lifetime.permitted_alias_group) {
                    continue;
                }
                if (LifetimesOverlap(candidate.lifetime, placement.lifetime)) {
                    continue;
                }
                if (candidate.descriptor.format != resource.format ||
                    candidate.descriptor.usage != resource.usage ||
                    candidate.descriptor.kind != resource.kind) {
                    continue;
                }
                // A candidate's storage must be large enough for the incoming
                // allocation; otherwise aliasing would spill beyond the
                // proven region and under-size the aggregate heap.
                if (candidate.allocation_size_bytes <
                    allocation_it->second.size_bytes) {
                    continue;
                }
                if (candidate.heap_offset_bytes %
                        allocation_it->second.alignment != 0u) {
                    continue;
                }
                if (candidate.heap_offset_bytes > cursor ||
                    candidate.allocation_size_bytes >
                        cursor - candidate.heap_offset_bytes) {
                    continue;
                }
                // Every placement already sharing this region must also be
                // dead for the incoming lifetime.  Checking only the first
                // candidate would miss another transient aliased into the same
                // bytes.
                bool region_busy = false;
                for (const auto& occupant : result.plan.placements) {
                    if (occupant.frame_slot_instance != instance) continue;
                    if (occupant.heap_offset_bytes !=
                        candidate.heap_offset_bytes) {
                        continue;
                    }
                    if (LifetimesOverlap(occupant.lifetime,
                                         placement.lifetime)) {
                        region_busy = true;
                        break;
                    }
                }
                if (region_busy) {
                    continue;
                }
                placement.heap_offset_bytes = candidate.heap_offset_bytes;
                placement.aliased = true;
                ++aliased_count;
                ResourceAliasBarrier barrier{};
                barrier.resource_id = resource.resource_id;
                barrier.before_resource_id = candidate.descriptor.resource_id;
                barrier.group = placement.lifetime.permitted_alias_group;
                barrier.uav_barrier =
                    UsageRequiresUavOrdering(resource.usage) ||
                    UsageRequiresUavOrdering(candidate.descriptor.usage);
                barrier.reason =
                    "fence-safe transient alias reuse after prior lifetime";
                const auto use_it =
                    derived_uses.find(resource.resource_id);
                barrier.activation_instruction =
                    static_cast<std::uint32_t>(
                        std::min<std::uint64_t>(
                            use_it == derived_uses.end()
                                ? placement.lifetime.first_use_frame
                                : use_it->second.activation_frame,
                            std::numeric_limits<std::uint32_t>::max()));
                result.plan.alias_barriers.push_back(std::move(barrier));
                break;
            }
            if (!placement.aliased) {
                cursor = CheckedAdd(cursor, allocation_it->second.size_bytes,
                                    &arithmetic_ok);
            } else {
                const std::uint64_t alias_end =
                    CheckedAdd(placement.heap_offset_bytes,
                               allocation_it->second.size_bytes,
                               &arithmetic_ok);
                cursor = std::max(cursor, alias_end);
            }
            if (!arithmetic_ok) break;
            if (placement.aliased) {
                placement.kind = ResourcePlacementKind::AliasedTransient;
            }
            result.plan.max_alignment =
                std::max(result.plan.max_alignment, allocation_it->second.alignment);
            result.plan.placements.push_back(std::move(placement));
        }
        const std::string group_name = is_persistent
            ? "committed:" + std::to_string(resource.resource_id)
            : AliasCandidateGroup(resource);
        auto existing = std::find_if(
            result.plan.alias_groups.begin(), result.plan.alias_groups.end(),
            [&group_name](const ResourceAliasGroup& group) {
                return group.group == group_name;
            });
        if (existing == result.plan.alias_groups.end()) {
            ResourceAliasGroup group{};
            group.group = group_name;
            group.resource_ids.push_back(resource.resource_id);
            group.frame_slot_instances = instances;
            group.aliased = aliased_count > 0u;
            result.plan.alias_groups.push_back(std::move(group));
        } else {
            existing->resource_ids.push_back(resource.resource_id);
            existing->aliased = existing->aliased || aliased_count > 0u;
        }
    }

    // Complete alias activation order.  A region reused by A then B needs
    // A->B before B and B->A at the next frame boundary before A.  The
    // activation index is the first frame instruction that uses the incoming
    // resource, so descriptor/execution order (not package resource order)
    // drives emission.
    std::map<std::pair<std::uint32_t, std::uint64_t>, std::set<std::uint32_t>>
        regions;
    for (const auto& placement : result.plan.placements) {
        regions[{placement.frame_slot_instance,
                 placement.heap_offset_bytes}]
            .insert(placement.descriptor.resource_id);
    }
    std::set<std::pair<std::uint32_t, std::uint32_t>> barrier_keys;
    for (const auto& barrier : result.plan.alias_barriers) {
        barrier_keys.insert(
            {barrier.before_resource_id, barrier.resource_id});
    }
    for (const auto& region : regions) {
        if (region.second.size() < 2u) continue;
        std::vector<std::uint32_t> ordered(region.second.begin(),
                                           region.second.end());
        std::sort(
            ordered.begin(), ordered.end(),
            [&derived_uses](std::uint32_t left, std::uint32_t right) {
                const auto left_it = derived_uses.find(left);
                const auto right_it = derived_uses.find(right);
                const std::uint64_t left_frame =
                    left_it == derived_uses.end()
                        ? 0u
                        : left_it->second.activation_frame;
                const std::uint64_t right_frame =
                    right_it == derived_uses.end()
                        ? 0u
                        : right_it->second.activation_frame;
                return left_frame == right_frame
                           ? left < right
                           : left_frame < right_frame;
            });
        for (std::size_t index = 0u; index < ordered.size(); ++index) {
            const std::uint32_t resource_id = ordered[index];
            const std::uint32_t previous =
                ordered[(index + ordered.size() - 1u) % ordered.size()];
            if (!barrier_keys
                     .insert({previous, resource_id})
                     .second) {
                continue;
            }
            ResourceAliasBarrier activation{};
            activation.resource_id = resource_id;
            activation.before_resource_id = previous;
            activation.group = lifetimes[resource_id].permitted_alias_group;
            const ResourcePlacement* incoming =
                result.plan.Find(resource_id);
            const ResourcePlacement* outgoing =
                result.plan.Find(previous);
            activation.uav_barrier =
                (incoming != nullptr &&
                 UsageRequiresUavOrdering(incoming->descriptor.usage)) ||
                (outgoing != nullptr &&
                 UsageRequiresUavOrdering(outgoing->descriptor.usage));
            activation.reason =
                index == 0u
                    ? "frame-boundary alias activation before reuse"
                    : "execution-order alias activation";
            activation.activation_instruction =
                static_cast<std::uint32_t>(
                    std::min<std::uint64_t>(
                        derived_uses.count(resource_id) != 0u
                            ? derived_uses.at(resource_id).activation_frame
                            : lifetimes[resource_id].first_use_frame,
                        std::numeric_limits<std::uint32_t>::max()));
            activation.frame_boundary = index == 0u;
            result.plan.alias_barriers.push_back(std::move(activation));
        }
    }

    if (!arithmetic_ok) {
        AddPlanFailure(&result, "resource_allocation_size_overflow",
                       "total_engine_bytes", "no overflow", "overflow",
                       "checked arithmetic rejected aggregate allocation size",
                       pkg);
    }
    result.plan.total_engine_bytes = cursor;
    if (result.plan.placements.size() !=
        static_cast<std::size_t>(pkg.resources.size()) * frames_in_flight) {
        // Persistent resources intentionally have one instance, so the exact
        // count depends on the package; only report missing placements.
        std::set<std::uint32_t> placed;
        for (const auto& placement : result.plan.placements) {
            placed.insert(placement.descriptor.resource_id);
        }
        if (placed.size() != pkg.resources.size()) {
            AddPlanFailure(&result, "resource_allocation_incomplete",
                           "placements", std::to_string(pkg.resources.size()),
                           std::to_string(placed.size()),
                           "not every resource received an aliased/committed placement",
                           pkg);
        }
    }
    result.exit_code = result.failures.empty()
                           ? ExitCode::Success
                           : ExitCode::ResourceAllocationFailed;
    return result;
}

ResourcePlanResult BuildNonAliasedResourcePlan(
    const package::Package& pkg,
    ResourceAllocationQueryFn query,
    void* user_data) {
    ResourcePlanResult result{};
    if (query == nullptr) {
        query = SimulateResourceAllocation;
    }
    std::set<std::uint32_t> seen_ids;
    bool arithmetic_ok = true;
    for (const auto& resource : pkg.resources) {
        if (!seen_ids.insert(resource.resource_id).second) {
            AddPlanFailure(&result, "package_resource_id",
                           "resource_id", "unique", "duplicate", 
                           "duplicate resource id in realization plan", pkg);
            continue;
        }
        const ResourceAllocationQuery allocation = query(resource, user_data);
        if (!ValidPhysicalAllocation(allocation)) {
            AddPlanFailure(
                &result, "resource_allocation_info_unavailable",
                "GetResourceAllocationInfo", "valid size/alignment",
                allocation.detail.empty() ? "unavailable" : allocation.detail,
                "adapter-specific allocation query failed", pkg);
            continue;
        }

        ResourcePlacement placement{};
        placement.descriptor = resource;
        placement.kind = ResourcePlacementKind::NonAliasedCommitted;
        placement.allocation_size_bytes = allocation.size_bytes;
        placement.allocation_alignment = allocation.alignment;
        // Non-aliased committed realizations do not share a heap offset.
        placement.heap_offset_bytes = 0u;
        placement.aliased = false;
        result.plan.placements.push_back(std::move(placement));
        result.plan.total_engine_bytes = CheckedAdd(
            result.plan.total_engine_bytes, allocation.size_bytes,
            &arithmetic_ok);
        result.plan.max_alignment =
            std::max(result.plan.max_alignment, allocation.alignment);
    }
    if (!arithmetic_ok) {
        AddPlanFailure(&result, "resource_allocation_size_overflow",
                       "total_engine_bytes", "no overflow", "overflow",
                       "checked arithmetic rejected aggregate allocation size",
                       pkg);
    }
    DeriveLifetimes(pkg, &result.plan);
    if (result.plan.placements.size() != pkg.resources.size()) {
        AddPlanFailure(&result, "resource_allocation_incomplete",
                       "placements", std::to_string(pkg.resources.size()),
                       std::to_string(result.plan.placements.size()),
                       "not every resource received a non-aliased placement",
                       pkg);
    }
    result.exit_code = result.failures.empty()
                           ? ExitCode::Success
                           : ExitCode::ResourceAllocationFailed;
    return result;
}

ResourceAdmissionResult VerifyResourceAdmission(
    const ResourcePlan& plan, const ResourceAdmissionInput& input) {
    using Key = std::pair<std::uint32_t, std::uint32_t>;
    using Domain = std::pair<std::uint32_t, AdmissionSegment>;
    using Role = AdmissionRole;
    using Backing = AdmissionBacking;
    using Segment = AdmissionSegment;
    using AllocationClass = AdmissionAllocationClass;
    const auto fail = [&](const char* code, std::uint32_t id = 0u,
                          Role role = Role::NoAllocation, Domain domain = {},
                          std::uint64_t required = 0u,
                          std::uint64_t available = 0u) {
        ResourceAdmissionResult result{};
        result.source = input.source;
        result.code = code;
        result.resource_id = id;
        result.role = role;
        result.node = domain.first;
        result.segment = domain.second;
        result.required = required;
        result.available = available;
        return result;
    };
    if (input.required_generation == 0u ||
        (input.source != AdmissionEvidenceSource::HostSimulation &&
         input.source != AdmissionEvidenceSource::Adapter))
        return fail("admission_evidence_missing");

    std::map<Domain, const ResourceAdmissionBudget*> budgets;
    std::map<std::uint32_t, bool> topology;
    for (const auto& budget : input.budgets) {
        const Domain domain{budget.node, budget.segment};
        const auto node = topology.emplace(budget.node, budget.uma);
        if (budget.generation != input.required_generation ||
            !budgets.emplace(domain, &budget).second ||
            (budget.segment != Segment::Local && budget.segment != Segment::NonLocal) ||
            (!node.second && node.first->second != budget.uma) ||
            (budget.uma && budget.segment != Segment::Local))
            return fail("admission_budget_sample_invalid", 0u, Role::NoAllocation, domain);
    }

    std::map<Key, const ResourceAdmissionRoleProof*> roles;
    for (const auto& role : input.roles) {
        if (!roles.emplace(Key{role.descriptor.resource_id, role.slot}, &role).second)
            return fail("admission_role_duplicate", role.descriptor.resource_id);
    }
    std::map<Key, const ResourceAdmissionAllocation*> allocations;
    for (const auto& allocation : input.allocations) {
        if (!allocations.emplace(Key{allocation.resource_id, allocation.slot},
                                 &allocation).second)
            return fail("admission_allocation_duplicate", allocation.resource_id);
    }
    std::map<std::uint64_t, const ResourceAdmissionCommitment*> commitments;
    std::map<Domain, std::uint64_t> increments;
    std::map<Domain, std::uint64_t> resident;
    std::uint64_t peak = input.other_live_application_bytes;
    bool ok = true;
    for (const auto& c : input.commitments) {
        const Domain domain{c.node, c.segment};
        if (c.id == 0u || c.bytes == 0u ||
            c.bytes == std::numeric_limits<std::uint64_t>::max() ||
            !commitments.emplace(c.id, &c).second)
            return fail("admission_commitment_invalid", 0u, Role::NoAllocation, domain);
        if (c.backing == Backing::Placed) {
            // Alias realization below uses the D3D12 default heap alignment.
            if (c.allocation_class != AllocationClass::DeviceDefault)
                return fail("admission_commitment_kind_invalid", 0u, Role::NoAllocation, domain);
            if (c.placed_width == 0u || c.alignment != kDefaultHeapAlignment ||
                CheckedRoundUp(c.placed_width, c.alignment, &ok) != c.bytes || !ok)
                return fail("admission_heap_width_invalid", 0u, Role::NoAllocation, domain,
                            c.placed_width, c.bytes);
        } else if ((c.backing != Backing::Committed && c.backing != Backing::Ancillary) ||
                   c.placed_width != 0u || c.alignment != 0u) {
            return fail("admission_commitment_kind_invalid", 0u, Role::NoAllocation, domain);
        }
        if (budgets.count(domain) == 0u)
            return fail("admission_budget_missing", 0u, Role::NoAllocation, domain);
        peak = CheckedAdd(peak, c.bytes, &ok);
        auto& bytes = c.already_in_usage ? resident[domain] : increments[domain];
        bytes = CheckedAdd(bytes, c.bytes, &ok);
        if (!ok) return fail("admission_peak_overflow", 0u, Role::NoAllocation, domain);
    }

    struct Span {
        const ResourcePlacement* placement;
        const ResourceAdmissionRoleProof* proof;
        Role role;
        std::uint64_t end;
    };
    std::map<std::uint64_t, std::vector<Span>> spans;
    std::set<Key> seen;
    std::map<std::uint32_t, std::set<std::uint32_t>> resource_slots;
    const auto same_descriptor = [](const package::ResourceDescriptor& a,
                                    const package::ResourceDescriptor& b) {
        return a.resource_id == b.resource_id && a.name == b.name &&
               a.kind == b.kind && a.format == b.format && a.usage == b.usage &&
               a.pass_family == b.pass_family && a.binding_slot == b.binding_slot &&
               a.binding_space == b.binding_space && a.width == b.width &&
               a.height == b.height && a.depth == b.depth &&
               a.array_size == b.array_size && a.mip_levels == b.mip_levels &&
               a.size_bytes == b.size_bytes && a.flags == b.flags;
    };
    std::size_t proven_allocations = 0u;
    for (const auto& p : plan.placements) {
        const auto& d = p.descriptor;
        const Key key{d.resource_id, p.frame_slot_instance};
        const auto found = roles.find(key);
        if (!seen.insert(key).second || found == roles.end() ||
            !same_descriptor(d, found->second->descriptor))
            return fail("admission_role_join_failed", d.resource_id);
        resource_slots[d.resource_id].insert(p.frame_slot_instance);
        const auto& r = *found->second;
        const Domain domain{r.node, r.segment};
        const auto expected_kind = p.aliased ? ResourcePlacementKind::AliasedTransient :
                                               ResourcePlacementKind::NonAliasedCommitted;
        if (p.kind != expected_kind)
            return fail("admission_placement_kind_invalid", d.resource_id, r.role, domain);
        const auto a = allocations.find(key);
        if (r.role == Role::NoAllocation) {
            if (r.backing != Backing::None || r.commitment_id != 0u ||
                r.minimum_bytes != 0u || r.allowed_alignment != 0u ||
                (d.kind != "buffer" || d.usage != "sampler") ||
                a != allocations.end() ||
                p.allocation_size_bytes != 0u || p.allocation_alignment != 0u ||
                p.heap_offset_bytes != 0u || p.aliased)
                return fail("admission_no_allocation_role_invalid", d.resource_id, r.role, domain);
            continue;
        }
        // Read the same kind/usage distinction as the native heap selection
        // and the portable resource contract. Internal upload and descriptor
        // storage are explicitly typed synthetic entries, not package roles.
        const bool buffer = d.kind == "buffer";
        const bool texture2d = d.kind == "texture2d";
        const bool texture3d = d.kind == "texture3d";
        const bool plain_shader_access = d.usage == "srv" || d.usage == "uav";
        bool role_valid = false;
        AllocationClass expected_class = AllocationClass::DeviceDefault;
        switch (r.role) {
            case Role::DeviceBuffer:
                role_valid = buffer && (plain_shader_access || d.usage == "uav_srv" ||
                                        d.usage == "cbv");
                break;
            case Role::DeviceTexture:
                role_valid = (texture3d && plain_shader_access) ||
                    (texture2d && (plain_shader_access || d.usage == "uav_srv" ||
                                   d.usage == "rtv" || d.usage == "rtv_srv" ||
                                   d.usage == "dsv" || d.usage == "dsv_srv"));
                break;
            case Role::Upload:
                role_valid = buffer && d.usage == "upload";
                expected_class = AllocationClass::CpuUpload;
                break;
            case Role::Readback:
                role_valid = buffer && d.usage == "readback";
                expected_class = AllocationClass::CpuReadback;
                break;
            case Role::DescriptorStorage:
                role_valid = d.kind == "descriptor_storage" && d.usage == "descriptor_storage";
                expected_class = AllocationClass::DescriptorStorage;
                break;
            case Role::NoAllocation:
                break;
        }
        const bool compatible_role = role_valid &&
            (expected_class == AllocationClass::DeviceDefault ?
                 (r.backing == Backing::Committed || r.backing == Backing::Placed) :
                 r.backing == Backing::Ancillary);
        const auto c = commitments.find(r.commitment_id);
        if (!compatible_role || c == commitments.end() || c->second->backing != r.backing ||
            c->second->allocation_class != expected_class ||
            c->second->node != r.node || c->second->segment != r.segment ||
            a == allocations.end() || a->second->role != r.role ||
            a->second->allocation_class != expected_class ||
            a->second->commitment_id != r.commitment_id)
            return fail("admission_backing_role_join_failed", d.resource_id, r.role, domain);
        ++proven_allocations;
        const auto& q = a->second->allocation;
        if (!ValidPhysicalAllocation(q) || (q.alignment & (q.alignment - 1u)) != 0u ||
            q.alignment != r.allowed_alignment || r.minimum_bytes == 0u ||
            q.size_bytes % q.alignment != 0u ||
            q.size_bytes != p.allocation_size_bytes || q.alignment != p.allocation_alignment ||
            q.size_bytes < r.minimum_bytes ||
            (d.kind == "buffer" && q.size_bytes < d.size_bytes) ||
            p.heap_offset_bytes % q.alignment != 0u)
            return fail("admission_allocation_info_invalid", d.resource_id, r.role, domain,
                        r.minimum_bytes, q.size_bytes);
        const auto end = CheckedAdd(p.heap_offset_bytes, q.size_bytes, &ok);
        if (!ok || end > c->second->bytes ||
            (r.backing == Backing::Placed && end > c->second->placed_width) ||
            (r.backing != Backing::Placed && (p.heap_offset_bytes != 0u || p.aliased ||
                                             q.size_bytes != c->second->bytes)))
            return fail("admission_backing_span_invalid", d.resource_id, r.role, domain,
                        end, c->second->bytes);
        spans[r.commitment_id].push_back({&p, &r, r.role, end});
    }
    if (seen.size() != roles.size() || proven_allocations != allocations.size() ||
        spans.size() != commitments.size())
        return fail("admission_evidence_extra");

    using BarrierKey = std::pair<std::uint32_t, std::uint32_t>;
    struct ExpectedBarrier {
        std::string group;
        std::uint32_t activation = 0u;
        bool frame_boundary = false;
        bool uav = false;
        std::set<std::uint32_t> slots;
    };
    std::map<BarrierKey, ExpectedBarrier> expected;
    for (auto& [id, views] : spans) {
        const auto& c = *commitments.at(id);
        const Domain domain{c.node, c.segment};
        if (c.backing != Backing::Placed && views.size() != 1u)
            return fail("admission_commitment_reused", 0u, Role::NoAllocation, domain);
        std::sort(views.begin(), views.end(), [](const Span& a, const Span& b) {
            if (a.placement->heap_offset_bytes != b.placement->heap_offset_bytes)
                return a.placement->heap_offset_bytes < b.placement->heap_offset_bytes;
            return a.placement->lifetime.first_use_frame < b.placement->lifetime.first_use_frame;
        });
        std::uint64_t previous_region_end = 0u;
        for (std::size_t i = 0u; i < views.size();) {
            const auto& first = *views[i].placement;
            const auto offset = first.heap_offset_bytes;
            auto reject_alias = [&] {
                return fail("admission_alias_region_invalid", first.descriptor.resource_id,
                            views[i].role, domain);
            };
            if (offset < previous_region_end) return reject_alias();
            std::size_t next = i + 1u;
            previous_region_end = views[i].end;
            while (next < views.size() && views[next].placement->heap_offset_bytes == offset) {
                const auto& view = *views[next].placement;
                const auto& prior = *views[next - 1u].placement;
                if (views[i].role != views[next].role ||
                    first.frame_slot_instance != view.frame_slot_instance ||
                    first.descriptor.kind != view.descriptor.kind ||
                    first.descriptor.format != view.descriptor.format ||
                    first.descriptor.usage != view.descriptor.usage ||
                    first.descriptor.flags != view.descriptor.flags ||
                    first.lifetime.permitted_alias_group.empty() ||
                    first.lifetime.permitted_alias_group != view.lifetime.permitted_alias_group ||
                    prior.lifetime.last_use_frame >= view.lifetime.first_use_frame)
                    return reject_alias();
                previous_region_end = std::max(previous_region_end, views[next].end);
                ++next;
            }
            if (next != i + 1u) {
                std::size_t base_count = 0u;
                for (std::size_t j = i; j < next; ++j) {
                    if (!views[j].placement->aliased) ++base_count;
                }
                if (base_count != 1u) return reject_alias();
                for (std::size_t j = i; j < next; ++j) {
                    const auto& incoming = *views[j].placement;
                    const auto& outgoing = *views[j == i ? next - 1u : j - 1u].placement;
                    if (!incoming.lifetime.referenced_by_frame ||
                        incoming.lifetime.resource_id != incoming.descriptor.resource_id ||
                        incoming.lifetime.first_use_frame > incoming.lifetime.last_use_frame)
                        return reject_alias();
                    // DeriveResourceUses records first_frame and activation_frame
                    // from the same wire frame_index. The unversioned player
                    // selects alias barriers by that instruction index, so a
                    // separately agreeing proof and barrier cannot move activation.
                    const auto first_use = incoming.lifetime.first_use_frame;
                    if (first_use > std::numeric_limits<std::uint32_t>::max() ||
                        first_use != views[j].proof->activation_instruction)
                        return fail("admission_alias_activation_not_first_use",
                                    incoming.descriptor.resource_id, views[j].role, domain,
                                    first_use, views[j].proof->activation_instruction);
                    const auto activation = static_cast<std::uint32_t>(first_use);
                    const auto uav = UsageRequiresUavOrdering(incoming.descriptor.usage) ||
                                     UsageRequiresUavOrdering(outgoing.descriptor.usage);
                    const BarrierKey key{outgoing.descriptor.resource_id,
                                         incoming.descriptor.resource_id};
                    auto [it, inserted] = expected.try_emplace(
                        key, ExpectedBarrier{first.lifetime.permitted_alias_group, activation,
                                             j == i, uav, {}});
                    auto& edge = it->second;
                    if ((!inserted && (edge.group != first.lifetime.permitted_alias_group ||
                                       edge.activation != activation ||
                                       edge.frame_boundary != (j == i) || edge.uav != uav)) ||
                        !edge.slots.insert(incoming.frame_slot_instance).second)
                        return reject_alias();
                }
            } else if (first.aliased) {
                return reject_alias();
            }
            i = next;
        }
    }

    // Executable barrier rows contain logical resource IDs, not heap/offset/slot
    // IDs. Each expected edge has been derived from one proved reuse region
    // per slot; it can be represented once only if both logical endpoints
    // have that exact slot coverage. Never emit an edge in a non-reusing slot.
    for (const auto& [key, edge] : expected) {
        if (edge.slots != resource_slots.at(key.first) ||
            edge.slots != resource_slots.at(key.second))
            return fail("admission_alias_schedule_slot_conflict", key.second);
    }
    std::set<BarrierKey> matched;
    for (const auto& barrier : plan.alias_barriers) {
        const BarrierKey key{barrier.before_resource_id, barrier.resource_id};
        const auto edge = expected.find(key);
        if (edge == expected.end() || !matched.insert(key).second ||
            barrier.group != edge->second.group ||
            barrier.activation_instruction != edge->second.activation ||
            barrier.frame_boundary != edge->second.frame_boundary ||
            barrier.uav_barrier != edge->second.uav)
            return fail("admission_alias_schedule_invalid", barrier.resource_id);
    }
    if (matched.size() != expected.size())
        return fail("admission_alias_schedule_incomplete");

    for (const auto& [domain, accounted] : resident) {
        const auto usage = budgets.at(domain)->current_usage;
        if (accounted > usage)
            return fail("admission_resident_usage_inconsistent", 0u, Role::NoAllocation,
                        domain, accounted, usage);
    }
    if (peak > input.application_budget)
        return fail("admission_application_budget_exceeded", 0u, Role::NoAllocation, {},
                    peak, input.application_budget);
    for (const auto& [domain, required] : increments) {
        const auto& s = *budgets.at(domain);
        const std::uint64_t headroom =
            s.budget > s.current_usage ? s.budget - s.current_usage : 0u;
        if (required > headroom)
            return fail("admission_segment_budget_exceeded", 0u, Role::NoAllocation, domain,
                        required, headroom);
    }
    ResourceAdmissionResult result{};
    result.admitted = true;
    result.source = input.source;
    result.application_peak = peak;
    return result;
}

ResourceAllocationQuery SimulateResourceAllocation(
    const package::ResourceDescriptor& resource, void* user_data) {
    (void)user_data;
    ResourceAllocationQuery result{};
    std::uint64_t bytes = 0u;
    if (resource.kind == "buffer") {
        bytes = resource.size_bytes;
    } else {
        const std::uint32_t bpe = BytesPerElement(resource.format);
        if (bpe == 0u) {
            result.detail = "unknown format";
            return result;
        }
        bool arithmetic_ok = true;
        if (resource.mip_levels > std::numeric_limits<decltype(resource.width)>::digits) {
            result.detail = "mip shift outside descriptor width";
            return result;
        }
        for (std::uint32_t mip = 0u; mip < resource.mip_levels; ++mip) {
            const std::uint64_t width =
                std::max<std::uint64_t>(1u, resource.width >> mip);
            const std::uint64_t height =
                std::max<std::uint64_t>(1u, resource.height >> mip);
            const std::uint64_t depth =
                resource.kind == "texture3d"
                    ? std::max<std::uint64_t>(1u, resource.depth >> mip)
                    : 1u;
            const std::uint64_t arrays =
                resource.kind == "texture2d" ? resource.array_size : 1u;
            std::uint64_t level = width;
            level = CheckedMul(level, height, &arithmetic_ok);
            level = CheckedMul(level, depth, &arithmetic_ok);
            level = CheckedMul(level, arrays, &arithmetic_ok);
            level = CheckedMul(level, bpe, &arithmetic_ok);
            bytes = CheckedAdd(bytes, level, &arithmetic_ok);
            if (!arithmetic_ok) {
                result.detail = "size overflow";
                return result;
            }
        }
    }
    if (bytes == 0u) {
        result.detail = "zero-sized resource";
        return result;
    }
    bool arithmetic_ok = true;
    result.alignment = kDefaultHeapAlignment;
    result.size_bytes = CheckedRoundUp(bytes, result.alignment, &arithmetic_ok);
    result.valid = arithmetic_ok;
    result.detail = arithmetic_ok ? "simulated" : "alignment overflow";
    return result;
}

void* CreateAliasedResourceHeap(void* device,
                                std::uint64_t heap_size_bytes,
                                std::uint32_t heap_type,
                                std::string* detail) {
#if defined(_WIN32)
    if (device == nullptr || heap_size_bytes == 0u) {
        if (detail != nullptr) *detail = "device or heap size unavailable";
        return nullptr;
    }
    auto* d3d_device = static_cast<ID3D12Device*>(device);
    D3D12_HEAP_DESC desc{};
    bool arithmetic_ok = true;
    desc.SizeInBytes = CheckedRoundUp(
        heap_size_bytes, D3D12_DEFAULT_RESOURCE_PLACEMENT_ALIGNMENT, &arithmetic_ok);
    if (!arithmetic_ok || desc.SizeInBytes == 0u) {
        if (detail != nullptr) *detail = "alias heap alignment overflow";
        return nullptr;
    }
    desc.Properties.Type = static_cast<D3D12_HEAP_TYPE>(heap_type);
    desc.Properties.CreationNodeMask = 1u;
    desc.Properties.VisibleNodeMask = 1u;
    desc.Alignment = D3D12_DEFAULT_RESOURCE_PLACEMENT_ALIGNMENT;
    desc.Flags = D3D12_HEAP_FLAG_NONE;
    ID3D12Heap* heap = nullptr;
    const HRESULT hr = d3d_device->CreateHeap(&desc, IID_PPV_ARGS(&heap));
    if (FAILED(hr) || heap == nullptr) {
        if (detail != nullptr) {
            *detail = "ID3D12Device::CreateHeap failed for the alias plan";
        }
        return nullptr;
    }
    if (detail != nullptr) {
        *detail = "ID3D12Device::CreateHeap";
    }
    return heap;
#else
    (void)device;
    (void)heap_size_bytes;
    (void)heap_type;
    if (detail != nullptr) *detail = "D3D12 unavailable on this host";
    return nullptr;
#endif
}

bool CreateAliasedPlacedResource(void* heap,
                                 const ResourcePlacement& placement,
                                 void** resource,
                                 std::string* detail) {
    if (resource != nullptr) *resource = nullptr;
#if defined(_WIN32)
    if (heap == nullptr || resource == nullptr ||
        placement.descriptor.usage == "sampler" ||
        placement.descriptor.usage == "readback") {
        if (detail != nullptr) *detail = "placement is not heap-resident";
        return false;
    }
    const D3D12_RESOURCE_DESC desc =
        PlacedResourceDesc(placement.descriptor);
    const D3D12_RESOURCE_STATES initial =
        placement.descriptor.usage == "readback"
            ? D3D12_RESOURCE_STATE_COPY_DEST
            : D3D12_RESOURCE_STATE_COMMON;
    ID3D12Device* device = nullptr;
    if (FAILED(static_cast<ID3D12Heap*>(heap)->GetDevice(
            IID_PPV_ARGS(&device))) ||
        device == nullptr) {
        if (detail != nullptr) *detail = "alias heap device query failed";
        return false;
    }
    ID3D12Resource* created = nullptr;
    const HRESULT create_hr = device->CreatePlacedResource(
        static_cast<ID3D12Heap*>(heap), placement.heap_offset_bytes, &desc,
        initial, nullptr, IID_PPV_ARGS(&created));
    device->Release();
    if (FAILED(create_hr) || created == nullptr) {
        if (detail != nullptr) {
            *detail = "CreatePlacedResource failed at the proven alias offset";
        }
        return false;
    }
    *resource = created;
    if (detail != nullptr) *detail = "CreatePlacedResource";
    return true;
#else
    (void)heap;
    (void)placement;
    if (detail != nullptr) *detail = "D3D12 unavailable on this host";
    return false;
#endif
}

void ReleaseAliasedResourceHeap(void* heap) {
#if defined(_WIN32)
    if (heap != nullptr) {
        static_cast<ID3D12Heap*>(heap)->Release();
    }
#else
    (void)heap;
#endif
}

bool IsPlaceableAliasResource(
    const package::ResourceDescriptor& resource) {
#if defined(_WIN32)
    if (resource.usage == "sampler" || resource.usage == "readback") {
        return true;
    }
    if (resource.usage == "upload") return false;
    if (resource.kind == "buffer") return true;
    if (resource.kind != "texture2d" && resource.kind != "texture3d") {
        return false;
    }
    return PlacedFormat(resource.format) != DXGI_FORMAT_UNKNOWN;
#else
    (void)resource;
    return true;
#endif
}

void EmitAliasingBarrier(void* command_list,
                         const ResourceAliasBarrier& barrier,
                         void* before_resource,
                         void* after_resource) {
#if defined(_WIN32)
    if (command_list == nullptr) return;
    if (before_resource == nullptr && after_resource == nullptr) return;
    auto* list = static_cast<ID3D12GraphicsCommandList*>(command_list);
    D3D12_RESOURCE_BARRIER alias{};
    alias.Type = D3D12_RESOURCE_BARRIER_TYPE_ALIASING;
    alias.Aliasing.pResourceBefore =
        static_cast<ID3D12Resource*>(before_resource);
    alias.Aliasing.pResourceAfter =
        static_cast<ID3D12Resource*>(after_resource);
    list->ResourceBarrier(1u, &alias);
    if (barrier.uav_barrier && after_resource != nullptr) {
        D3D12_RESOURCE_BARRIER uav{};
        uav.Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
        uav.UAV.pResource = static_cast<ID3D12Resource*>(after_resource);
        list->ResourceBarrier(1u, &uav);
    }
#else
    (void)command_list;
    (void)barrier;
    (void)before_resource;
    (void)after_resource;
#endif
}

#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
#undef AddPlanFailure
#endif

} // namespace nw::player
