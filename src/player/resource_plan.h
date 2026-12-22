#pragma once

// NW-04/NW-05: bounded resource realization plan.
//
// Offline logical lifetimes and permitted alias groups describe *when* a
// resource is live, not a portable physical memory offset.  NW-04 therefore
// realizes every resource as an independent non-aliased allocation and queries
// the current adapter with GetResourceAllocationInfo for its real size and
// alignment.  NW-05 adds an explicit aliased realization that proves
// compatibility against those queried sizes/alignments, duplicates transient
// resources across overlapping frames, and records the required aliasing/UAV
// barriers.  Physical offsets remain adapter-specific evidence and are never a
// portable plan.

#include "capability_requirements.h"
#include "exit_codes.h"
#include "package/nwp_format.h"

#include <cstdint>
#include <string>
#include <vector>

namespace nw::player {

struct ResourceAllocationQuery {
    bool valid = false;
    std::uint64_t size_bytes = 0u;
    std::uint64_t alignment = 0u;
    std::string detail;
};

// Platform hook implemented with ID3D12Device::GetResourceAllocationInfo on
// Windows.  A deterministic host-simulation hook is used by GPU-less tests.
using ResourceAllocationQueryFn = ResourceAllocationQuery (*)(
    const package::ResourceDescriptor& resource, void* user_data);

enum class ResourcePlacementKind : std::uint8_t {
    NonAliasedCommitted = 0,
    AliasedTransient = 1,
};

struct ResourceLogicalLifetime {
    std::uint32_t resource_id = 0u;
    std::uint64_t first_use_frame = 0u;
    std::uint64_t last_use_frame = 0u;
    bool referenced_by_frame = false;
    // Compiler-derived alias candidate identity.  It is evidence only in NW-04;
    // no physical offset is inferred from it.
    std::string permitted_alias_group;
};

struct ResourcePlacement {
    package::ResourceDescriptor descriptor{};
    ResourcePlacementKind kind = ResourcePlacementKind::NonAliasedCommitted;
    std::uint64_t allocation_size_bytes = 0u;
    std::uint64_t allocation_alignment = 0u;
    std::uint64_t heap_offset_bytes = 0u;
    bool aliased = false;
    std::uint32_t frame_slot_instance = 0u;
    ResourceLogicalLifetime lifetime{};
};

struct ResourceAliasBarrier {
    std::uint32_t resource_id = 0u;
    std::uint32_t before_resource_id = 0u;
    std::string group;
    bool uav_barrier = false;
    std::string reason;
    // Activation point in the emitted frame instruction stream.  Alias
    // barriers are emitted in execution order, including the frame-boundary
    // transition that reactivates the first user of a reused region.
    std::uint32_t activation_instruction = 0u;
    bool frame_boundary = false;
};

struct ResourceAliasGroup {
    std::string group;
    std::vector<std::uint32_t> resource_ids;
    std::uint32_t frame_slot_instances = 1u;
    bool aliased = false;
};

struct ResourcePlan {
    std::vector<ResourcePlacement> placements;
    std::vector<ResourceAliasGroup> alias_groups;
    std::vector<ResourceAliasBarrier> alias_barriers;
    std::uint64_t total_engine_bytes = 0u;
    std::uint64_t max_alignment = 0u;

    const ResourcePlacement* Find(std::uint32_t resource_id) const noexcept;
    bool UsesOnlyNonAliasedPlacements() const noexcept;
};

struct ResourcePlanResult {
    ExitCode exit_code = ExitCode::Success;
    ResourcePlan plan{};
    std::vector<CapabilityRequirementFailure> failures;
};

// Builds a conservative, non-aliased plan after capability validation and
// before any bulk GPU allocation.  Every placement queries the current adapter.
ResourcePlanResult BuildNonAliasedResourcePlan(
    const package::Package& package,
    ResourceAllocationQueryFn query,
    void* user_data);

// Proves compatible alias groups against queried adapter allocation sizes and
// alignments.  Transient resources are duplicated once per overlapping frame
// slot; resources whose lifetimes intersect are never aliased.  The resulting
// offsets are adapter-specific evidence, not a portable package layout.
ResourcePlanResult BuildAliasedResourcePlan(
    const package::Package& package,
    ResourceAllocationQueryFn query,
    void* user_data,
    std::uint32_t frames_in_flight = 2u);

// Opt-in verifier for already authenticated portable roles and device evidence.
// The current player does not invoke it. Alias lifetime facts must come from
// the admitted frame instructions, not from externally asserted plan metadata.
// An untrusted package cannot prove its own role, allocation, or budget.
enum class AdmissionRole : std::uint8_t {
    NoAllocation, DeviceBuffer, DeviceTexture, Upload, Readback, DescriptorStorage
};
enum class AdmissionBacking : std::uint8_t {
    None, Committed, Placed, Ancillary
};
// Actual heap/storage class from the platform allocation proof, not a package
// role that is permitted to change how the allocation will be realized.
enum class AdmissionAllocationClass : std::uint8_t {
    DeviceDefault, CpuUpload, CpuReadback, DescriptorStorage
};
enum class AdmissionSegment : std::uint8_t { Local, NonLocal };
enum class AdmissionEvidenceSource : std::uint8_t { HostSimulation, Adapter };

struct ResourceAdmissionRoleProof {
    package::ResourceDescriptor descriptor;
    std::uint32_t slot = 0u;
    AdmissionRole role = AdmissionRole::NoAllocation;
    AdmissionBacking backing = AdmissionBacking::None;
    std::uint64_t commitment_id = 0u;
    std::uint32_t node = 0u;
    AdmissionSegment segment = AdmissionSegment::Local;
    std::uint64_t minimum_bytes = 0u;
    std::uint64_t allowed_alignment = 0u;
    // Independently proved on the same wire index domain as placement.first_use_frame.
    std::uint32_t activation_instruction = 0u;
};

struct ResourceAdmissionAllocation {
    std::uint32_t resource_id = 0u;
    std::uint32_t slot = 0u;
    AdmissionRole role = AdmissionRole::NoAllocation;
    std::uint64_t commitment_id = 0u;
    ResourceAllocationQuery allocation;
    AdmissionAllocationClass allocation_class = AdmissionAllocationClass::DeviceDefault;
};

struct ResourceAdmissionCommitment {
    std::uint64_t id = 0u;
    AdmissionBacking backing = AdmissionBacking::None;
    std::uint32_t node = 0u;
    AdmissionSegment segment = AdmissionSegment::Local;
    std::uint64_t bytes = 0u;         // Exact physical commitment.
    std::uint64_t placed_width = 0u;  // Unrounded placed-heap width.
    std::uint64_t alignment = 0u;    // Zero for non-placed commitments.
    bool already_in_usage = false;  // Included in this sample's CurrentUsage.
    AdmissionAllocationClass allocation_class = AdmissionAllocationClass::DeviceDefault;
};

struct ResourceAdmissionBudget {
    std::uint32_t node = 0u;
    AdmissionSegment segment = AdmissionSegment::Local;
    std::uint64_t generation = 0u;
    std::uint64_t budget = 0u;
    std::uint64_t current_usage = 0u;
    bool uma = false;  // Canonical accounting uses Local only on this node.
};

struct ResourceAdmissionInput {
    std::vector<ResourceAdmissionRoleProof> roles;
    std::vector<ResourceAdmissionAllocation> allocations;
    std::vector<ResourceAdmissionCommitment> commitments;
    std::vector<ResourceAdmissionBudget> budgets;
    std::uint64_t required_generation = 0u;
    std::uint64_t application_budget = 0u;
    // Already-live application bytes not listed in commitments, including any
    // old resize backing. They are charged to the application, not to DXGI again.
    std::uint64_t other_live_application_bytes = 0u;
    AdmissionEvidenceSource source = AdmissionEvidenceSource::HostSimulation;
};

struct ResourceAdmissionResult {
    bool admitted = false;
    AdmissionEvidenceSource source = AdmissionEvidenceSource::HostSimulation;
    std::string code;
    std::uint32_t resource_id = 0u;
    AdmissionRole role = AdmissionRole::NoAllocation;
    std::uint32_t node = 0u;
    AdmissionSegment segment = AdmissionSegment::Local;
    std::uint64_t required = 0u;
    std::uint64_t available = 0u;
    std::uint64_t application_peak = 0u;  // Reported only on success.
};

ResourceAdmissionResult VerifyResourceAdmission(
    const ResourcePlan& plan, const ResourceAdmissionInput& input);

// Deterministic fallback for GPU-less host verification.  It applies D3D12's
// documented 64 KiB placement alignment and checked byte arithmetic; it never
// claims to be an adapter query.
ResourceAllocationQuery SimulateResourceAllocation(
    const package::ResourceDescriptor& resource, void* user_data);

// Platform bridge used by PackagePlayer to realize an already-proven alias
// plan.  Pointers are opaque here so host builds do not need D3D12 headers.
// On Windows the returned heap is an ID3D12Heap and resources are created with
// CreatePlacedResource at the adapter-specific offsets in the plan.  The
// returned offsets remain runtime evidence, never portable package content.
void* CreateAliasedResourceHeap(void* device,
                                std::uint64_t heap_size_bytes,
                                std::uint32_t heap_type,
                                std::string* detail);
bool CreateAliasedPlacedResource(void* heap,
                                 const ResourcePlacement& placement,
                                 void** resource,
                                 std::string* detail);
void ReleaseAliasedResourceHeap(void* heap);
// True when the resource either needs no placed allocation (sampler/readback)
// or can be placed in the default heap with a supported format.
bool IsPlaceableAliasResource(const package::ResourceDescriptor& resource);
void EmitAliasingBarrier(void* command_list,
                         const ResourceAliasBarrier& barrier,
                         void* before_resource,
                         void* after_resource);

} // namespace nw::player
