#pragma once

// Included by the generated authoring PackagePlayer after WaitForFenceValue.
// Direct3D and Win32 declarations come from the surrounding translation unit.

void EnableStudioRemovalDiagnostics() noexcept {
    ID3D12DeviceRemovedExtendedDataSettings* settings = nullptr;
    const HRESULT result = D3D12GetDebugInterface(IID_PPV_ARGS(&settings));
    if (SUCCEEDED(result) && settings != nullptr) {
        settings->SetAutoBreadcrumbsEnablement(D3D12_DRED_ENABLEMENT_FORCED_ON);
        settings->SetPageFaultEnablement(D3D12_DRED_ENABLEMENT_FORCED_ON);
        settings->Release();
    }
    std::fprintf(stderr, "NW_NATIVE_DRED_SETUP=hr:0x%08X\n", static_cast<unsigned>(result));
    std::fflush(stderr);
}

void ObserveStudioRemoval(ID3D12Device* device, const char* stage, HRESULT reason,
                          bool& reported) noexcept {
    if (reported) return;
    std::fprintf(stderr, "NW_NATIVE_DEVICE_REMOVAL=stage:%s reason:0x%08X\n",
                 stage, static_cast<unsigned>(reason));
    std::fflush(stderr);
    if (device == nullptr || SUCCEEDED(reason)) return;
    reported = true;
    ID3D12DeviceRemovedExtendedData* dred = nullptr;
    const HRESULT query = device->QueryInterface(IID_PPV_ARGS(&dred));
    if (FAILED(query) || dred == nullptr) {
        std::fprintf(stderr, "NW_NATIVE_DRED_QUERY=hr:0x%08X\n", static_cast<unsigned>(query));
        std::fflush(stderr);
        return;
    }

    D3D12_DRED_AUTO_BREADCRUMBS_OUTPUT breadcrumbs{};
    const HRESULT breadcrumb_result = dred->GetAutoBreadcrumbsOutput(&breadcrumbs);
    const auto* node = SUCCEEDED(breadcrumb_result) ? breadcrumbs.pHeadAutoBreadcrumbNode : nullptr;
    std::fprintf(stderr, "NW_NATIVE_DRED_BREADCRUMBS=hr:0x%08X nonempty:%u\n",
                 static_cast<unsigned>(breadcrumb_result), node != nullptr ? 1u : 0u);
    // Dump at most sixteen lists and eight nearby operation codes per list.
    // The DRED progress counter can outgrow its 64K operation history.
    for (unsigned list = 0; node != nullptr && list < 16u; ++list, node = node->pNext) {
        const auto* progress = node->pLastBreadcrumbValue;
        const UINT recorded = progress != nullptr ? *progress : 0u;
        const UINT total = node->BreadcrumbCount;
        std::fprintf(stderr, "NW_NATIVE_DRED_LIST=index:%u total:%u completed:%u known:%u ops:",
                     list, total, recorded, progress != nullptr ? 1u : 0u);
        constexpr UINT history_capacity = 65536u;
        const UINT oldest = total > history_capacity ? total - history_capacity : 0u;
        const UINT cursor = std::clamp(recorded, oldest, total);
        const UINT begin = std::max(oldest, cursor >= 4u ? cursor - 4u : 0u);
        const UINT end = cursor + std::min(total - cursor, 4u);
        if (node->pCommandHistory != nullptr) {
            for (UINT i = begin; i < end; ++i) {
                std::fprintf(stderr, "%s%u:%u", i == begin ? "" : ",", i,
                             static_cast<unsigned>(node->pCommandHistory[i % history_capacity]));
            }
        }
        std::fputc('\n', stderr);
    }
    if (node != nullptr) std::fputs("NW_NATIVE_DRED_LISTS_TRUNCATED=1\n", stderr);

    D3D12_DRED_PAGE_FAULT_OUTPUT fault{};
    const HRESULT fault_result = dred->GetPageFaultAllocationOutput(&fault);
    std::fprintf(stderr, "NW_NATIVE_DRED_PAGE_FAULT=hr:0x%08X address:0x%016llX\n",
                 static_cast<unsigned>(fault_result), static_cast<unsigned long long>(fault.PageFaultVA));
    if (SUCCEEDED(fault_result)) {
        const auto report_allocations = [](const char* lifetime, const D3D12_DRED_ALLOCATION_NODE* allocation) {
            unsigned index = 0u;
            for (; allocation != nullptr && index < 8u; ++index, allocation = allocation->pNext) {
                std::fprintf(stderr, "NW_NATIVE_DRED_ALLOCATION=lifetime:%s index:%u type:%u\n",
                             lifetime, index, static_cast<unsigned>(allocation->AllocationType));
            }
            if (allocation != nullptr) std::fprintf(stderr, "NW_NATIVE_DRED_ALLOCATIONS_TRUNCATED=%s\n", lifetime);
        };
        report_allocations("existing", fault.pHeadExistingAllocationNode);
        report_allocations("recently_freed", fault.pHeadRecentFreedAllocationNode);
    }
    dred->Release();
    std::fflush(stderr);
}

ExitCode ObserveStudioFenceWait(const char* stage, ID3D12Device* device, ID3D12Fence* fence,
                                std::uint64_t target, HANDLE event, DWORD timeout_ms,
                                bool& removal_observed
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
                                , Nw23WarpFenceTrace* warp_trace = nullptr
#endif
                                ) noexcept {
    LARGE_INTEGER before{}, after{}, frequency{};
    const BOOL frequency_valid = QueryPerformanceFrequency(&frequency);
    const BOOL have_before = QueryPerformanceCounter(&before);
    // The collector's shared deadline can expire before this wait returns.
    // Preserve entry into this exact invocation without claiming completion.
    std::fprintf(stderr,
                 "NW_NATIVE_FENCE_BEGIN=stage:%s target:%llu timeout_ms:%lu qpc:%lld "
                 "qpc_known:%u qpc_frequency:%lld frequency_known:%u\n",
                 stage, static_cast<unsigned long long>(target),
                 static_cast<unsigned long>(timeout_ms),
                 static_cast<long long>(have_before ? before.QuadPart : 0), have_before ? 1u : 0u,
                 static_cast<long long>(frequency_valid ? frequency.QuadPart : 0), frequency_valid ? 1u : 0u);
    std::fflush(stderr);
    StudioFenceTrace trace{};
    const ExitCode result = WaitForFenceValue(fence, target, event, timeout_ms,
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
                                             warp_trace,
#endif
                                             &trace);
    const BOOL have_after = QueryPerformanceCounter(&after);
    const auto completed = fence != nullptr ? fence->GetCompletedValue() : 0u;
    const HRESULT reason = device != nullptr ? device->GetDeviceRemovedReason() : S_OK;
    std::fprintf(stderr,
                 "NW_NATIVE_FENCE=stage:%s target:%llu exit:%d timeout_ms:%lu pre:%llu pre_known:%u "
                 "post:%llu post_known:%u event_called:%u event_hr:0x%08X wait_called:%u "
                 "wait:0x%08lX wait_error:%lu qpc_before:%lld qpc_after:%lld qpc_frequency:%lld reason:0x%08X\n",
                 stage, static_cast<unsigned long long>(target), static_cast<int>(result),
                 static_cast<unsigned long>(timeout_ms), static_cast<unsigned long long>(trace.before),
                 trace.read_before ? 1u : 0u, static_cast<unsigned long long>(completed), fence != nullptr ? 1u : 0u,
                 trace.registered_event ? 1u : 0u, static_cast<unsigned>(trace.event_result), trace.waited ? 1u : 0u,
                 static_cast<unsigned long>(trace.wait_result), static_cast<unsigned long>(trace.wait_error),
                 static_cast<long long>(have_before ? before.QuadPart : 0),
                 static_cast<long long>(have_after ? after.QuadPart : 0),
                 static_cast<long long>(frequency_valid ? frequency.QuadPart : 0), static_cast<unsigned>(reason));
    std::fflush(stderr);
    if (result == ExitCode::DeviceRemoved || FAILED(reason) || completed == UINT64_MAX) {
        ObserveStudioRemoval(device, stage, reason, removal_observed);
    }
    return result;
}
