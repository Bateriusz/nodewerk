#pragma once

// Compile-only receiver for the linked Common three-tick diagnostic prefix.
// No entry point, sink implementation, allocator, readback mapping, result or
// cleanup policy is supplied. This object must not be linked or launched.
#if !defined(_WIN32) || !defined(_WIN64) || !defined(NW08_AUTHORING_RUNTIME) || !NW08_AUTHORING_RUNTIME
#error "The D4 tap requires the Windows x64 authoring translation unit"
#endif

#include <cstdint>
#include <d3d12.h>

namespace nw::d4tap {
enum class Role { render, output_copy };
enum class Edge { before_execute, after_execute, signal_failed, signaled, wait_failed, waited };
struct LastDispatch {
    std::uint32_t instruction;
    std::uint32_t shader;
    ID3D12PipelineState* pipeline;
};
// Intentionally undefined: there is no runnable submission/lifetime owner.
void queue_edge(Role, Edge, ID3D12CommandQueue*, ID3D12GraphicsCommandList*,
                ID3D12Fence*, std::uint64_t target, std::uint64_t observed) noexcept;
ID3D12Resource* stage_destination(ID3D12GraphicsCommandList*, ID3D12Resource*,
                                 const LastDispatch&) noexcept;

inline void after_uav_barrier(ID3D12GraphicsCommandList* list, ID3D12Resource* source,
                             std::uint32_t resource_id, std::uint32_t instruction,
                             std::uint64_t tick, std::uint64_t local,
                             const LastDispatch& last) noexcept {
    if (resource_id != 7u || last.pipeline == nullptr || instruction != last.instruction + 1u) return;
    const bool stock_prepare = tick == 1999 && local == 2199 && last.instruction == 8 && last.shader == 2;
    const bool donor_prepare = tick == 2000 && local == 200 && last.instruction == 29 && last.shader == 5;
    const bool donor_refit = tick == 2000 && local == 200 && last.instruction == 31 && last.shader == 6;
    if (!stock_prepare && !donor_prepare && !donor_refit) return;
    // The future owner would supply the matching committed 32-byte COPY_DEST;
    // these selectors do not attest the loaded fixture, PSO, bytes or retirement.
    ID3D12Resource* dest = stage_destination(list, source, last);
    D3D12_RESOURCE_BARRIER b{};
    b.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    b.Transition.pResource = source;
    b.Transition.Subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
    b.Transition.StateBefore = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    b.Transition.StateAfter = D3D12_RESOURCE_STATE_COPY_SOURCE;
    list->ResourceBarrier(1, &b);
    if (stock_prepare) list->CopyBufferRegion(dest, 16, source, 52, 8);
    if (donor_prepare) {
        list->CopyBufferRegion(dest, 0, source, 416, 8);
        list->CopyBufferRegion(dest, 24, source, 52, 8);
    }
    if (donor_refit) list->CopyBufferRegion(dest, 8, source, 416, 8);
    b.Transition.StateBefore = D3D12_RESOURCE_STATE_COPY_SOURCE;
    b.Transition.StateAfter = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
    list->ResourceBarrier(1, &b);
}
} // namespace nw::d4tap
