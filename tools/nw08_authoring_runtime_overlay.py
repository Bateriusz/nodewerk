#!/usr/bin/env python3
"""Generate the NW-08 authoring-only PackagePlayer overlay.

The NW-07 release PackagePlayer sources are pinned inputs and must remain
byte-for-byte unchanged.  NW-08 needs an authoring hot-reload seam, so this
script deterministically derives a private build copy from those frozen inputs.
Every replacement is exact and fail-closed: if the frozen source shape changes,
configuration stops instead of silently producing a different runtime.
"""

from __future__ import annotations

import argparse
from pathlib import Path


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f"{label}: expected exactly one source marker, found {count}")
    return text.replace(old, new)


def add_native_observation(header: str, cpp: str) -> tuple[str, str]:
    """Instrument the existing Studio waits in the build-only source copy."""
    header = replace_once(header,
        "    bool headless = false;\n",
        "    bool headless = false;\n    bool observe_native_failure = false;\n"
        "    std::uint32_t offline_frame_wait_ms = 5000u;\n",
        "authoring native observation config")
    cpp = replace_once(cpp,
        "    frames_in_flight_ =\n        std::clamp(config_.frames_in_flight, 1u, kMaxFramesInFlight);\n",
        """    frames_in_flight_ =
        std::clamp(config_.frames_in_flight, 1u, kMaxFramesInFlight);
    if (config_.offline_frame_wait_ms == 0u || config_.offline_frame_wait_ms > 360000u ||
        (config_.offline_frame_wait_ms != 5000u &&
         (!config_.headless || !config_.wait_for_gpu_each_frame))) {
        return Fail(ExitCode::InvalidArguments, "authoring", "invalid_offline_frame_wait",
                    "frame_wait_ms", "1..360000; nondefault requires headless synchronous capture",
                    std::to_string(config_.offline_frame_wait_ms), "initialize",
                    "invalid explicit authoring frame wait policy");
    }
""",
        "authoring offline frame wait admission")
    cpp = replace_once(cpp,
        r"""namespace nw::shaders {
#include "display_fixture_dxil.h"
} // namespace nw::shaders
#endif

// NW-11 launches one player per process. Keep measurement state in this
""",
        r"""namespace nw::shaders {
#include "display_fixture_dxil.h"
} // namespace nw::shaders
#endif

#if defined(_WIN32) && defined(NW08_AUTHORING_RUNTIME) && NW08_AUTHORING_RUNTIME
#define NW_STUDIO_NATIVE_OBSERVATION 1
#else
#define NW_STUDIO_NATIVE_OBSERVATION 0
#endif

// NW-11 launches one player per process. Keep measurement state in this
""",
        "authoring observation build guard")
    cpp = replace_once(cpp,
        r"""
    ID3D12Fence* fence = nullptr;
    HANDLE fence_event = nullptr;
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    std::uint64_t nw23_timed_out_frame_fence = 0u;
#endif
""",
        r"""
    ID3D12Fence* fence = nullptr;
    HANDLE fence_event = nullptr;
#if NW_STUDIO_NATIVE_OBSERVATION
    bool device_removal_observed = false;
#endif
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    std::uint64_t nw23_timed_out_frame_fence = 0u;
#endif
""",
        "authoring device removal report state")
    cpp = replace_once(cpp,
        r"""
#if defined(_WIN32)
namespace {

#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
struct Nw23WarpFenceTrace {
""",
        r"""
#if defined(_WIN32)
namespace {

#if NW_STUDIO_NATIVE_OBSERVATION
struct StudioFenceTrace {
    std::uint64_t before = 0;
    HRESULT event_result = S_OK;
    DWORD wait_result = 0;
    DWORD wait_error = 0;
    bool read_before = false;
    bool registered_event = false;
    bool waited = false;
};

#endif

#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
struct Nw23WarpFenceTrace {
""",
        "authoring fence observation state")
    cpp = replace_once(cpp,
        r"""#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
                           , Nw23WarpFenceTrace* trace = nullptr
#endif
                           ) noexcept {
    if (fence == nullptr || fence_event == nullptr) {
        return ExitCode::GpuSubmissionFailed;
    }
    const std::uint64_t completed = fence->GetCompletedValue();
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    if (trace) {
        trace->read_before = true;
""",
        r"""#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
                           , Nw23WarpFenceTrace* trace = nullptr
#endif
#if NW_STUDIO_NATIVE_OBSERVATION
                           , StudioFenceTrace* studio_trace = nullptr
#endif
                           ) noexcept {
    if (fence == nullptr || fence_event == nullptr) {
        return ExitCode::GpuSubmissionFailed;
    }
    const std::uint64_t completed = fence->GetCompletedValue();
#if NW_STUDIO_NATIVE_OBSERVATION
    if (studio_trace != nullptr) {
        studio_trace->read_before = true;
        studio_trace->before = completed;
    }
#endif
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    if (trace) {
        trace->read_before = true;
""",
        "authoring pre-wait completion sample")
    cpp = replace_once(cpp,
        r"""    if (completed >= value) {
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
#else
    if (FAILED(fence->SetEventOnCompletion(value, fence_event))) {
""",
        r"""    if (completed >= value) {
        return ExitCode::Success;
    }
#if NW_STUDIO_NATIVE_OBSERVATION || (defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR)
    const HRESULT eventHr = fence->SetEventOnCompletion(value, fence_event);
#if NW_STUDIO_NATIVE_OBSERVATION
    if (studio_trace != nullptr) {
        studio_trace->registered_event = true;
        studio_trace->event_result = eventHr;
    }
#endif
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    if (trace) {
        trace->event_called = true;
        trace->event_hr = eventHr;
        if (FAILED(eventHr)) trace->outcome = "event_failed";
    }
#endif
    if (FAILED(eventHr)) {
#else
    if (FAILED(fence->SetEventOnCompletion(value, fence_event))) {
""",
        "authoring fence registration result")
    cpp = replace_once(cpp,
        r"""#else
    const DWORD wait_result = WaitForSingleObject(fence_event, timeout_ms);
#endif
    if (wait_result == WAIT_TIMEOUT) {
        return ExitCode::ExecutionFenceTimeout;
    }
""",
        r"""#else
    const DWORD wait_result = WaitForSingleObject(fence_event, timeout_ms);
#endif
#if NW_STUDIO_NATIVE_OBSERVATION
    if (studio_trace != nullptr) {
        if (wait_result == WAIT_FAILED) {
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
            studio_trace->wait_error = trace != nullptr ? trace->win32 : GetLastError();
#else
            studio_trace->wait_error = GetLastError();
#endif
        }
        studio_trace->waited = true;
        studio_trace->wait_result = wait_result;
    }
#endif
    if (wait_result == WAIT_TIMEOUT) {
        return ExitCode::ExecutionFenceTimeout;
    }
""",
        "authoring fence wait result")
    cpp = replace_once(cpp,
        r"""    }
    return ExitCode::Success;
}

#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
void D3D12ImmediateMessageCallback(
""",
        r"""    }
    return ExitCode::Success;
}

#if NW_STUDIO_NATIVE_OBSERVATION
#include "studio/nw_studio_native_observation.h"
#endif

#if NW_PACKAGE_PLAYER_D3D12_VALIDATION
void D3D12ImmediateMessageCallback(
""",
        "authoring observation helpers")
    cpp = replace_once(cpp,
        r"""    }
#endif

    if (FAILED(CreateDXGIFactory2(0u, IID_PPV_ARGS(&platform_->factory))) ||
        platform_->factory == nullptr) {
        return Fail(ExitCode::DxgiFactoryCreationFailed, "device",
""",
        r"""    }
#endif

#if NW_STUDIO_NATIVE_OBSERVATION
    if (config_.observe_native_failure) EnableStudioRemovalDiagnostics();
#endif
    if (FAILED(CreateDXGIFactory2(0u, IID_PPV_ARGS(&platform_->factory))) ||
        platform_->factory == nullptr) {
        return Fail(ExitCode::DxgiFactoryCreationFailed, "device",
""",
        "authoring DRED before device creation")
    cpp = replace_once(cpp,
        r"""        if (SUCCEEDED(device->QueryInterface(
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

    QueriedAdapterCapabilities queried{};""",
        r"""#if NW_STUDIO_NATIVE_OBSERVATION
        bool native_validation_callback = false;
#endif
        if (SUCCEEDED(device->QueryInterface(
                IID_PPV_ARGS(&platform_->info_queue1))) &&
            platform_->info_queue1 != nullptr) {
            const HRESULT callback_hr =
                platform_->info_queue1->RegisterMessageCallback(
                    D3D12ImmediateMessageCallback,
                    D3D12_MESSAGE_CALLBACK_FLAG_NONE, nullptr,
                    &platform_->info_queue_callback_cookie);
#if NW_STUDIO_NATIVE_OBSERVATION
            native_validation_callback = SUCCEEDED(callback_hr);
#endif
            if (FAILED(callback_hr)) {
                platform_->info_queue_callback_cookie = 0u;
                platform_->info_queue1->Release();
                platform_->info_queue1 = nullptr;
            }
        }
#if NW_STUDIO_NATIVE_OBSERVATION
        if (config_.observe_native_failure) {
            std::fprintf(stderr, "NW_NATIVE_VALIDATION=enabled:1 callback:%u\n",
                         native_validation_callback ? 1u : 0u);
            std::fflush(stderr);
        }
#endif
    }
#endif

    QueriedAdapterCapabilities queried{};""",
        "authoring validation callback observation")
    cpp = replace_once(cpp,
        r"""    };

    if (CheckDeviceRemoved("renderAtTick")) {
        // The deterministic test seam can report removal while the real device
        // is still operational; retire submitted work in that case so cleanup
        // never releases in-flight resources. A genuinely removed device
""",
        r"""    };

    if (CheckDeviceRemoved("renderAtTick")) {
#if NW_STUDIO_NATIVE_OBSERVATION
        if (config_.observe_native_failure) {
            const HRESULT reason = state->device != nullptr ? state->device->GetDeviceRemovedReason() : S_OK;
            ObserveStudioRemoval(state->device, "after_queue_submit", reason, state->device_removal_observed);
        }
#endif
        // The deterministic test seam can report removal while the real device
        // is still operational; retire submitted work in that case so cleanup
        // never releases in-flight resources. A genuinely removed device
""",
        "authoring removal after submit")
    cpp = replace_once(cpp,
        r"""                                  !whole_dxr_requested_;
        Nw23WarpFenceTrace warp_trace{};
#endif
        const ExitCode wait = WaitForFenceValue(
            state->fence, fence_value, state->fence_event, kFenceTimeoutMs
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
            , warp_control ? &warp_trace : nullptr
""",
        r"""                                  !whole_dxr_requested_;
        Nw23WarpFenceTrace warp_trace{};
#endif
        const ExitCode wait =
#if NW_STUDIO_NATIVE_OBSERVATION
            config_.observe_native_failure
            ? ObserveStudioFenceWait("frame_wait", state->device, state->fence, fence_value,
                                    state->fence_event, config_.offline_frame_wait_ms, state->device_removal_observed
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
                                    , warp_control ? &warp_trace : nullptr
#endif
                                    )
            :
#endif
            WaitForFenceValue(
            state->fence, fence_value, state->fence_event, config_.offline_frame_wait_ms
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
            , warp_control ? &warp_trace : nullptr
""",
        "authoring original frame fence observation")
    cpp = replace_once(cpp,
        r"""        return ExitCode::Success;
    }
    if (CheckDeviceRemoved("renderAtTick")) {
        return ExitCode::DeviceRemoved;
    }
    const std::uint64_t allocation_calls_before_frame = stats_.allocation_calls;
""",
        r"""        return ExitCode::Success;
    }
    if (CheckDeviceRemoved("renderAtTick")) {
#if NW_STUDIO_NATIVE_OBSERVATION
        if (config_.observe_native_failure && platform_ != nullptr) {
            const HRESULT reason = platform_->device != nullptr ? platform_->device->GetDeviceRemovedReason() : S_OK;
            ObserveStudioRemoval(platform_->device, "pre_render", reason, platform_->device_removal_observed);
        }
#endif
        return ExitCode::DeviceRemoved;
    }
    const std::uint64_t allocation_calls_before_frame = stats_.allocation_calls;
""",
        "authoring removal at render entry")
    cpp = replace_once(cpp,
        r"""    for (auto& frame : state->frames) {
        if (frame.fence_value == 0u) continue;
        const ExitCode wait = WaitForFenceValue(
            state->fence, frame.fence_value, state->fence_event,
            kFenceTimeoutMs);
        if (wait != ExitCode::Success) {
            return Fail(wait, "gpu_execution", "fence_wait_failed", "fence",
                        "completed", "timeout_or_failure",
                        stage == nullptr ? "fence_wait" : stage,""",
        r"""    for (auto& frame : state->frames) {
        if (frame.fence_value == 0u) continue;
        const ExitCode wait =
#if NW_STUDIO_NATIVE_OBSERVATION
            config_.observe_native_failure && stage != nullptr && std::strcmp(stage, "shutdown") == 0
            ? ObserveStudioFenceWait("shutdown_wait", state->device, state->fence, frame.fence_value,
                                    state->fence_event, kFenceTimeoutMs, state->device_removal_observed)
            :
#endif
            WaitForFenceValue(state->fence, frame.fence_value, state->fence_event, kFenceTimeoutMs);
        if (wait != ExitCode::Success) {
            return Fail(wait, "gpu_execution", "fence_wait_failed", "fence",
                        "completed", "timeout_or_failure",
                        stage == nullptr ? "fence_wait" : stage,""",
        "authoring initialized shutdown fence observation")
    cpp = replace_once(cpp,
        r"""    if (state->fence != nullptr && state->fence_event != nullptr) {
        for (auto& frame : state->frames) {
            if (frame.fence_value != 0u) {
                (void)WaitForFenceValue(state->fence, frame.fence_value,
                                        state->fence_event, kFenceTimeoutMs);
                frame.fence_value = 0u;
""",
        r"""    if (state->fence != nullptr && state->fence_event != nullptr) {
        for (auto& frame : state->frames) {
            if (frame.fence_value != 0u) {
#if NW_STUDIO_NATIVE_OBSERVATION
                if (config_.observe_native_failure) {
                    (void)ObserveStudioFenceWait("release_platform_wait", state->device, state->fence, frame.fence_value,
                                                state->fence_event, kFenceTimeoutMs, state->device_removal_observed);
                } else
#endif
                (void)WaitForFenceValue(state->fence, frame.fence_value,
                                        state->fence_event, kFenceTimeoutMs);
                frame.fence_value = 0u;
""",
        "authoring original shutdown fence observation")
    return header, cpp


def add_retained_geometry_observation(header: str, cpp: str) -> tuple[str, str]:
    """Expose the closed neutral readback only in the Studio authoring build."""
    header = replace_once(header, "    bool observe_native_failure = false;\n",
        "    bool observe_native_failure = false;\n    bool observe_retained_geometry = false;\n",
        "authoring retained observation config")
    header = replace_once(header, "    const package::Package& package() const noexcept",
        """    enum class RetainedObservationRole : std::size_t {
        Producer0Vertices, Producer0Indices, Producer1Vertices, Producer1Indices,
        ReceiverVertices, ReceiverIndices, Attributes, Poses, Count
    };
    ExitCode readbackRetainedObservation(RetainedObservationRole role,
                                         std::vector<std::uint8_t>* bytes);

    const package::Package& package() const noexcept""", "authoring retained observation API")
    header = replace_once(header, "    ExitCode ReadbackOutputBuffer(",
        """    bool PrepareRetainedObservation();
    std::array<std::uint32_t, static_cast<std::size_t>(RetainedObservationRole::Count)>
        retained_observation_resources_{};
    ExitCode ReadbackOutputBuffer(""", "authoring retained observation private roles")
    cpp = replace_once(cpp,
        '    const DWORD luid_length = GetEnvironmentVariableA("NODEWERK_ADAPTER_LUID", adapter_luid, sizeof(adapter_luid));',
        """    const bool require_warp = config_.headless && config_.diagnostic_software_adapter_only;
    const DWORD luid_length = require_warp ? 0u :
        GetEnvironmentVariableA("NODEWERK_ADAPTER_LUID", adapter_luid, sizeof(adapter_luid));""",
        "authoring WARP has explicit adapter selection")
    cpp = replace_once(cpp,
        """        const HRESULT enum_hr =
            platform_->factory->EnumAdapters1(index, &candidate);""",
        """        if (require_warp && index != 0u) break;
        const HRESULT enum_hr = require_warp
            ? platform_->factory->EnumWarpAdapter(IID_PPV_ARGS(&candidate))
            : platform_->factory->EnumAdapters1(index, &candidate);""",
        "authoring WARP enumerates the explicit device")
    cpp = replace_once(cpp, "    ExitCode code = OpenDeviceAndWindow();\n",
        """    if (config_.observe_retained_geometry && !PrepareRetainedObservation()) {
        return Fail(ExitCode::PackageValidationFailed, "authoring",
                    "retained_observation_contract", "retained geometry",
                    "one neutral 48x27 standalone RDL2 bank", "different roles or capacities",
                    "initialize", "retained observation requires the closed neutral bank");
    }
    ExitCode code = OpenDeviceAndWindow();
""", "authoring retained observation pre-device admission")
    cpp = replace_once(cpp, "ExitCode PackagePlayer::readbackPresentedOutput(",
        r"""namespace {
constexpr std::array<std::uint64_t,
                     static_cast<std::size_t>(PackagePlayer::RetainedObservationRole::Count)>
    kRetainedObservationSizes{
    1152u, 144u, 9216u, 1152u, 1536u, 288u, 64u, 128u
};
}

bool PackagePlayer::PrepareRetainedObservation() {
    if (!config_.headless || !config_.enable_validation ||
        !config_.allow_software_adapter || !config_.diagnostic_software_adapter_only ||
        config_.diagnostic_dispatch_cutoff != UINT32_MAX ||
        config_.width != 48u || config_.height != 27u || package_.audio_song.has_value()) return false;
    const auto tables = std::count_if(package_.parameters.begin(), package_.parameters.end(),
        [](const auto& parameter) { return package::IsRetainedDrawsType(parameter.type); });
    const auto rdl2 = std::count_if(package_.parameters.begin(), package_.parameters.end(),
        [](const auto& parameter) { return parameter.type == package::kRetainedDrawsTypeV2; });
    if (tables != 1 || rdl2 != 1 || std::any_of(package_.frame.begin(), package_.frame.end(),
        [](const auto& instruction) { return instruction.opcode == "frame.select_cue"; })) return false;

    // ValidatePackage has already closed the draw, binding and ownership
    // transcript. Derive the fixed capture roles from its actual dispatches.
    retained_observation_resources_.fill(0u);
    auto read_dispatches = [&](const std::vector<package::Instruction>& ops, bool init) {
        std::array<std::uint32_t, 4> bound{};
        std::size_t producer = 0u;
        bool receiver = false, pose = false, output = false;
        auto assign = [&](std::size_t role, std::size_t binding, std::uint32_t slot) {
            const auto* resource = FindPackageResource(package_, bound[binding]);
            if (resource == nullptr || resource->kind != "buffer" ||
                resource->pass_family != package::kRetainedInitV2 ||
                resource->binding_slot != slot ||
                resource->size_bytes != kRetainedObservationSizes[role]) return false;
            retained_observation_resources_[role] = resource->resource_id;
            return true;
        };
        for (const auto& op : ops) {
            if (op.opcode == (init ? "init.set_root_signature" : "frame.set_root_signature")) {
                bound.fill(0u);
            } else if (op.opcode == (init ? "init.set_descriptor_table" : "frame.set_descriptor_table")) {
                const auto parameter = op.operands[0].u32;
                if (parameter < bound.size()) bound[parameter] = op.operands[2].u32;
            } else if (op.opcode == (init ? "init.dispatch" : "frame.dispatch")) {
                const auto shader = std::find_if(package_.shaders.begin(), package_.shaders.end(),
                    [&](const auto& item) { return item.shader_id == op.operands[3].u32; });
                if (shader == package_.shaders.end()) return false;
                const auto& entry = shader->entry_point;
                const auto dimensions = [&](std::uint32_t x, std::uint32_t y) {
                    return op.operands[0].u32 == x && op.operands[1].u32 == y &&
                        op.operands[2].u32 == 1u;
                };
                if (init && entry == "RetainedProducerCS") {
                    if (producer == 2u || !dimensions(producer == 0u ? 1u : 5u, 1u) ||
                        !assign(2u * producer, 0u, 6u) ||
                        !assign(2u * producer + 1u, 1u, 7u)) return false;
                    ++producer;
                } else if (init && entry == "RetainedReceiverCS") {
                    if (receiver || !dimensions(2u, 1u) || !assign(4u, 0u, 2u) ||
                        !assign(5u, 1u, 3u) || !assign(6u, 2u, 4u)) return false;
                    receiver = true;
                } else if (!init && entry == "RetainedPoseCS") {
                    if (pose || !dimensions(1u, 1u) ||
                        bound[1] != retained_observation_resources_[6] || !assign(7u, 2u, 5u)) return false;
                    pose = true;
                } else if (!init && entry == "RetainedOutputCS") {
                    if (output || !dimensions(6u, 4u)) return false;
                    output = true;
                }
            }
        }
        return init ? producer == 2u && receiver : pose && output;
    };
    return read_dispatches(package_.initialization, true) && read_dispatches(package_.frame, false);
}

ExitCode PackagePlayer::readbackRetainedObservation(RetainedObservationRole role,
                                                     std::vector<std::uint8_t>* bytes) {
    const auto index = static_cast<std::size_t>(role);
    if (!config_.observe_retained_geometry || index >= retained_observation_resources_.size() ||
        (role == RetainedObservationRole::Poses && frames_rendered_ == 0u) ||
        (role != RetainedObservationRole::Poses && frames_rendered_ != 0u)) return ExitCode::InvalidArguments;
    return ReadbackOutputBuffer(retained_observation_resources_[index], 0u,
                                kRetainedObservationSizes[index], bytes);
}

ExitCode PackagePlayer::readbackPresentedOutput(""", "authoring fixed retained geometry readback")
    return header, cpp


def add_retained_composition_proof(header: str, cpp: str) -> tuple[str, str]:
    """Disposable FHD witness. Admit only the fixed neutral RDL8 owner shapes."""
    header = replace_once(header, '    const package::Package& package() const noexcept', r'''    enum class CompositionProofResource : std::size_t { Table, Vertices, Indices, Count };
    struct CompositionProofTimings {
        std::uint32_t compute_creations = 0u;
        std::uint32_t graphics_creations = 0u;
        std::uint32_t retired_init_dispatches = 0u;
        double compute_creation_ms = 0.0;
        double graphics_creation_ms = 0.0;
        double initialization_ms = 0.0;
    };
    std::size_t compositionProofOwners() const noexcept { return composition_proof_owners_; }
    const CompositionProofTimings& compositionProofTimings() const noexcept { return composition_proof_timings_; }
    ExitCode readbackCompositionProofInit(std::size_t owner, CompositionProofResource role,
                                         std::vector<std::uint8_t>* bytes);
    ExitCode readbackCompositionProofAlpha(std::vector<std::uint8_t>* bytes);

    const package::Package& package() const noexcept''', 'composition proof declarations')
    header = replace_once(header, '    bool PrepareRetainedObservation();\n', r'''    bool PrepareRetainedObservation();
    bool PrepareCompositionProof();
    ExitCode ReadbackAuthoringTexture(std::vector<std::uint8_t>* bytes, bool composition_alpha);
    std::size_t composition_proof_owners_ = 0u;
    CompositionProofTimings composition_proof_timings_{};
''', 'composition proof internal state')
    cpp = replace_once(cpp, 'bool PackagePlayer::PrepareRetainedObservation() {\n', r'''bool PackagePlayer::PrepareRetainedObservation() {
    if (config_.width == 1920u && config_.height == 1080u) return PrepareCompositionProof();
''', 'composition proof exact extent')
    cpp = replace_once(cpp, 'ExitCode PackagePlayer::readbackDisplayOutput(\n', r'''namespace {
struct CompositionProofOwner {
    std::array<std::uint32_t, 3> resources;
    std::uint32_t color;
    const char* table_sha256;
};
constexpr std::array<CompositionProofOwner, 3> kCompositionProofOwners = {{
    {{10u, 12u, 13u}, 20u, "f8c7ed7f59feff4137b5efb2d084f5fb43d604031ee39f769c1e6354bd9de5da"},
    {{19u, 21u, 22u}, 39u, "f26cfaf642bf248df7e8392997de342614e80f8e3658e6bce776b9a1d5a6a8f8"},
    {{107u, 109u, 110u}, 127u, "a91cc47c2ec0fd5113f2ac1b97355251efed8971a3831c86745fd10aff61b33b"},
}};
constexpr std::array<std::uint64_t, 3> kCompositionProofSizes{7648u, 43392u, 5424u};
constexpr std::array<std::uint32_t, 3> kCompositionProofSlots{8u, 2u, 3u};
constexpr std::array<std::string_view, 3> kCompositionProofNames{"draw_table", "receiver_vertices", "receiver_indices"};
constexpr std::array<std::string_view, 3> kCompositionProofUses{"srv", "uav", "uav"};
}

bool PackagePlayer::PrepareCompositionProof() {
    if (!config_.headless || !config_.enable_validation || !config_.allow_software_adapter ||
        !config_.diagnostic_software_adapter_only || config_.observe_native_failure ||
        config_.diagnostic_dispatch_cutoff != UINT32_MAX) return false;
    const bool linked = package_.audio_song.has_value();
    const auto tables = std::count_if(package_.parameters.begin(), package_.parameters.end(),
        [](const auto& p) { return package::IsRetainedDrawsType(p.type); });
    const auto cues = std::count_if(package_.frame.begin(), package_.frame.end(),
        [](const auto& op) { return op.opcode == "frame.select_cue"; });
    if (tables != (linked ? 2 : 1) || cues != (linked ? 3 : 0)) return false;
    const std::size_t begin = linked ? 1u : 0u;
    const std::size_t end = linked ? 3u : 1u;
    for (std::size_t i = begin; i < end; ++i) {
        const auto& owner = kCompositionProofOwners[i];
        const auto table = std::find_if(package_.parameters.begin(), package_.parameters.end(),
            [&](const auto& p) { return p.parameter_id == owner.resources[0]; });
        if (table == package_.parameters.end() || table->type != package::kRetainedDrawsTypeV8 ||
            table->value.size() != kCompositionProofSizes[0] ||
            package::Sha256Hex(table->value) != owner.table_sha256) return false;
        for (std::size_t role = 0u; role < owner.resources.size(); ++role) {
            const auto* r = FindPackageResource(package_, owner.resources[role]);
            if (r == nullptr || r->kind != "buffer" || r->pass_family != package::kRetainedInitV8 ||
                r->name != kCompositionProofNames[role] || r->usage != kCompositionProofUses[role] ||
                r->binding_space != 0u || r->binding_slot != kCompositionProofSlots[role] ||
                r->size_bytes != kCompositionProofSizes[role]) return false;
        }
        const auto* color = FindPackageResource(package_, owner.color);
        if (color == nullptr || color->kind != "texture2d" || color->name != "color" ||
            color->pass_family != package::kRetainedSurfaceV8 || color->usage != "rtv_srv" ||
            color->format != "DXGI_FORMAT_R8G8B8A8_UNORM" || color->binding_slot != 0u ||
            color->binding_space != 0u || color->width != 1920u || color->height != 1080u)
            return false;
    }
    composition_proof_owners_ = end - begin;
    return true;
}

ExitCode PackagePlayer::readbackCompositionProofInit(std::size_t owner, CompositionProofResource role,
                                                     std::vector<std::uint8_t>* bytes) {
    const auto index = static_cast<std::size_t>(role);
    if (owner >= composition_proof_owners_ || index >= kCompositionProofSizes.size() || frames_rendered_ != 0u)
        return ExitCode::InvalidArguments;
    const auto& roles = kCompositionProofOwners[owner + (composition_proof_owners_ == 2u ? 1u : 0u)];
    return ReadbackOutputBuffer(roles.resources[index], 0u, kCompositionProofSizes[index], bytes);
}

ExitCode PackagePlayer::readbackCompositionProofAlpha(std::vector<std::uint8_t>* bytes) {
    const bool tick_ok = composition_proof_owners_ == 2u
        ? (last_tick_ == 800u || last_tick_ == 2400u || last_tick_ == 4000u)
        : (last_tick_ == 0u || last_tick_ == 800u);
    if (composition_proof_owners_ == 0u || frames_rendered_ == 0u || !tick_ok)
        return ExitCode::InvalidArguments;
    return ReadbackAuthoringTexture(bytes, true);
}

ExitCode PackagePlayer::readbackDisplayOutput(std::vector<std::uint8_t>* bytes) {
    return ReadbackAuthoringTexture(bytes, false);
}

ExitCode PackagePlayer::ReadbackAuthoringTexture(std::vector<std::uint8_t>* bytes, bool composition_alpha) {
    (void)composition_alpha;
''', 'composition proof fixed readback methods')
    cpp = replace_once(cpp, '''    (void)composition_alpha;
    std::vector<std::uint8_t>* bytes) {
''', '    (void)composition_alpha;\n', 'composition proof texture method signature')
    cpp = replace_once(cpp, '''        state->queue == nullptr || state->frames.empty() ||
        state->display_texture == nullptr) {''', '''        state->queue == nullptr || state->frames.empty() ||
        (!composition_alpha && state->display_texture == nullptr)) {''', 'composition proof texture availability')
    cpp = replace_once(cpp, '''    const D3D12_RESOURCE_DESC texture_desc =
        state->display_texture->GetDesc();
''', r'''    auto* texture = state->display_texture;
    auto texture_state = state->display_texture_state;
    if (composition_alpha) {
        const std::size_t owner = composition_proof_owners_ == 1u ? 0u : (last_tick_ == 2400u ? 2u : 1u);
        const auto resource = std::find_if(state->resources.begin(), state->resources.end(),
            [&](const auto& r) { return r.resource_id == kCompositionProofOwners[owner].color; });
        if (resource == state->resources.end() || resource->resource == nullptr) return ExitCode::ResourceAllocationFailed;
        texture = resource->resource;
        texture_state = resource->state;
    }
    D3D12_RESOURCE_DESC texture_desc = texture->GetDesc();
    if (composition_alpha && (texture_desc.Width != 1920u || texture_desc.Height != 1080u))
        return ExitCode::ResourceAllocationFailed;
    // The full-size tracked source texture is never replaced. Ask D3D12 only
    // for the placed footprint of the fixed one-pixel destination subregion.
    if (composition_alpha) {
        texture_desc.Width = 1u;
        texture_desc.Height = 1u;
    }
''', 'composition proof single pixel footprint')
    cpp = replace_once(cpp, '''    const D3D12_RESOURCE_STATES previous_state =
        state->display_texture_state;
''', '    const D3D12_RESOURCE_STATES previous_state = texture_state;\n', 'composition proof tracked texture state')
    begin = cpp.index('ExitCode PackagePlayer::ReadbackAuthoringTexture(')
    end = cpp.index('\nExitCode PackagePlayer::', begin+1)
    method = cpp[begin:end]
    method = replace_once(method, 'to_copy.Transition.pResource = state->display_texture;',
        'to_copy.Transition.pResource = texture;', 'composition proof source transition')
    method = replace_once(method, 'restore.Transition.pResource = state->display_texture;',
        'restore.Transition.pResource = texture;', 'composition proof state restoration')
    method = replace_once(method, 'source.pResource = state->display_texture;',
        'source.pResource = texture;', 'composition proof actual source texture')
    method = replace_once(method, '''    frame.command_list->CopyTextureRegion(
        &destination, 0u, 0u, 0u, &source, nullptr);
''', r'''    const UINT y = last_tick_ == 0u ? 395u : 371u;
    const D3D12_BOX composition_roi{677u, y, 0u, 678u, y+1u, 1u};
    frame.command_list->CopyTextureRegion(
        &destination, 0u, 0u, 0u, &source, composition_alpha ? &composition_roi : nullptr);
''', 'composition proof fixed lit pixel')
    method = replace_once(method, "    release_now();\n    return ExitCode::Success;\n#else", r"""    release_now();
    if (composition_alpha && CheckD3D12Validation("retained_composition_alpha")) return last_exit_;
    return ExitCode::Success;
#else""", 'composition proof retired diagnostic fence')
    cpp = cpp[:begin] + method + cpp[end:]
    cpp = replace_once(cpp, '#include "package_player.h"\n',
        '#include "package_player.h"\n#include <chrono>\n', 'composition proof steady clock')
    cpp = replace_once(cpp, "            const HRESULT compute_hr =\n", r"""            const bool measure_compute = composition_proof_owners_ != 0u && pipeline.pipeline_state == nullptr;
            const auto compute_begin = measure_compute ? std::chrono::steady_clock::now() : std::chrono::steady_clock::time_point{};
            const HRESULT compute_hr =
""", 'composition proof actual compute PSO call admission')
    cpp = replace_once(cpp, "            if (FAILED(compute_hr) || pipeline.pipeline_state == nullptr) {\n", r"""            if (measure_compute) {
                ++composition_proof_timings_.compute_creations;
                composition_proof_timings_.compute_creation_ms += std::chrono::duration<double, std::milli>(
                    std::chrono::steady_clock::now() - compute_begin).count();
            }
            if (FAILED(compute_hr) || pipeline.pipeline_state == nullptr) {
""", 'composition proof actual compute PSO timings')
    cpp = replace_once(cpp, "            if (FAILED(state->device->CreateGraphicsPipelineState(\n                    &desc, IID_PPV_ARGS(&pipeline.pipeline_state))) ||\n                pipeline.pipeline_state == nullptr) {\n", r"""            const bool measure_graphics = composition_proof_owners_ != 0u;
            const auto graphics_begin = measure_graphics ? std::chrono::steady_clock::now() : std::chrono::steady_clock::time_point{};
            const HRESULT graphics_hr = state->device->CreateGraphicsPipelineState(
                &desc, IID_PPV_ARGS(&pipeline.pipeline_state));
            if (measure_graphics) {
                ++composition_proof_timings_.graphics_creations;
                composition_proof_timings_.graphics_creation_ms += std::chrono::duration<double, std::milli>(
                    std::chrono::steady_clock::now() - graphics_begin).count();
            }
            if (FAILED(graphics_hr) || pipeline.pipeline_state == nullptr) {
""", 'composition proof actual graphics PSO call and timings')
    cpp = replace_once(cpp, "    code = RunInitializationInstructions();\n", r"""    const bool measure_init = composition_proof_owners_ != 0u;
    const auto init_begin = measure_init ? std::chrono::steady_clock::now() : std::chrono::steady_clock::time_point{};
    code = RunInitializationInstructions();
    if (measure_init) {
        composition_proof_timings_.initialization_ms = std::chrono::duration<double, std::milli>(
            std::chrono::steady_clock::now() - init_begin).count();
#if NW08_AUTHORING_RUNTIME
        composition_proof_timings_.retired_init_dispatches = authoring_executed_init_dispatches_;
#endif
    }
""", 'composition proof INIT phase elapsed')
    return header, cpp


def generate(repo_root: Path, output_dir: Path) -> None:
    source_dir = repo_root / "src" / "player"
    header = (source_dir / "package_player.h").read_text(encoding="utf-8")
    cpp = (source_dir / "package_player.cpp").read_text(encoding="utf-8")
    header, cpp = add_native_observation(header, cpp)
    header, cpp = add_retained_geometry_observation(header, cpp)
    header, cpp = add_retained_composition_proof(header, cpp)

    header = replace_once(
        header,
        "#pragma once\n",
        """#pragma once

#ifndef NW08_AUTHORING_RUNTIME
#define NW08_AUTHORING_RUNTIME 0
#endif
""",
        "header macro",
    )
    header = replace_once(
        header,
        "struct PlatformState;\n",
        r"""struct PlatformState;

#if NW08_AUTHORING_RUNTIME
struct AuthoringAdapterIdentity {
    std::uint32_t vendor_id = 0u;
    std::uint32_t device_id = 0u;
    std::uint32_t subsystem_id = 0u;
    std::uint32_t luid_low = 0u;
    std::int32_t luid_high = 0;
    bool available = false;
    bool software = false;
};

struct AuthoringReloadResult {
    ExitCode exit_code = ExitCode::Success;
    bool requires_device_recreation = false;
    std::uint32_t reused_resources = 0u;
    std::uint32_t recreated_resources = 0u;
    std::uint32_t reused_root_signatures = 0u;
    std::uint32_t recreated_root_signatures = 0u;
    std::uint32_t reused_pipelines = 0u;
    std::uint32_t recreated_pipelines = 0u;
    std::uint32_t executed_init_dispatches = 0u;
    std::uint32_t skipped_init_dispatches = 0u;
};

struct AuthoringPassTiming {
    std::string name;
    double milliseconds = 0.0;
};
#endif
""",
        "authoring declarations",
    )
    header = replace_once(
        header,
        "    ExitCode shutdown();\n",
        r"""    ExitCode shutdown();
#if NW08_AUTHORING_RUNTIME
    AuthoringReloadResult reloadForAuthoringFromFile(const char* package_path);
    // Recursive states must replay; sampled states own an absolute bounded
    // predecessor and do not need a device or initialization reset on seek.
    bool requiresHistoryReplayForAuthoring() const noexcept;
    ExitCode rewindHistoryForAuthoring();
    AuthoringAdapterIdentity authoringAdapterIdentity() const noexcept;
    std::uint32_t offlineFrameWaitMs() const noexcept {
        return config_.offline_frame_wait_ms;
    }
    const AuthoringReloadResult& authoring_reload_stats() const noexcept {
        return authoring_reload_stats_;
    }
    const std::vector<AuthoringPassTiming>& authoring_pass_timings() const noexcept {
        return authoring_pass_timings_;
    }
#endif
""",
        "authoring public methods",
    )
    header = replace_once(
        header,
        "    ExitCode CheckMemoryBudget(const char* stage);\n",
        r"""    ExitCode CheckMemoryBudget(const char* stage);
#if NW08_AUTHORING_RUNTIME
    bool IsAuthoringRetainedResource(std::uint32_t resource_id) const noexcept;
#endif
""",
        "authoring private helper",
    )
    header = replace_once(
        header,
        "    std::vector<std::string> last_frame_order_;\n",
        r"""    std::vector<std::string> last_frame_order_;
#if NW08_AUTHORING_RUNTIME
    std::vector<std::uint32_t> authoring_retained_resource_ids_;
    std::vector<std::uint32_t> authoring_dirty_resource_ids_;
    std::vector<std::uint32_t> authoring_reused_root_signature_ids_;
    std::vector<std::uint32_t> authoring_reused_pipeline_ids_;
    std::vector<std::string> authoring_init_dispatch_signatures_;
    std::uint32_t authoring_executed_init_dispatches_ = 0u;
    std::uint32_t authoring_skipped_init_dispatches_ = 0u;
    std::vector<AuthoringPassTiming> authoring_pass_timings_;
    AuthoringReloadResult authoring_reload_stats_{};
    bool authoring_reload_in_progress_ = false;
#endif
""",
        "authoring private state",
    )

    cpp = replace_once(
        cpp,
        "#include <cmath>\n",
        "#include <chrono>\n#include <cmath>\n",
        "authoring timing chrono include",
    )

    methods = r"""
#if NW08_AUTHORING_RUNTIME
bool PackagePlayer::IsAuthoringRetainedResource(
    std::uint32_t resource_id) const noexcept {
    return std::find(authoring_retained_resource_ids_.begin(),
                     authoring_retained_resource_ids_.end(),
                     resource_id) != authoring_retained_resource_ids_.end();
}

bool PackagePlayer::requiresHistoryReplayForAuthoring() const noexcept {
    return !package_.history.empty() && !UsesSampledSceneHistory(package_);
}

ExitCode PackagePlayer::rewindHistoryForAuthoring() {
    if (!requiresHistoryReplayForAuthoring()) {
        return ExitCode::Success;
    }
    if (!initialized_ || platform_ == nullptr) {
        return Fail(ExitCode::InvalidArguments, "history",
                    "history_rewind_requires_initialization", "initialized",
                    "true", "false", "rewindHistoryForAuthoring",
                    "authoring History rewind requires a live initialized "
                    "device");
    }
    // Seek replay through the same persistent authoring device: retire every
    // submitted frame first, then rerun initialization.  Rerunning
    // initialization re-uploads both ping-pong resources with the declared
    // initial bytes and (in RunInitializationInstructions) rewinds the
    // simulation counter as one atomic logical operation.  The subsequent
    // render then replays tick 0..target in order through the ordinary frame
    // schedule.
    const ExitCode wait = WaitForAllFrames("authoring_history_rewind");
    if (wait != ExitCode::Success) {
        return wait;
    }
    authoring_reload_in_progress_ = true;
    const ExitCode init = RunInitializationInstructions();
    authoring_reload_in_progress_ = false;
    if (init != ExitCode::Success) {
        return init;
    }
    timeline_override_active_ = false;
    return ExitCode::Success;
}

AuthoringAdapterIdentity PackagePlayer::authoringAdapterIdentity() const noexcept {
    AuthoringAdapterIdentity identity{};
#if defined(_WIN32)
    const PlatformState* state = platform_.get();
    if (state == nullptr || state->adapter == nullptr) {
        return identity;
    }
    DXGI_ADAPTER_DESC1 desc{};
    if (FAILED(state->adapter->GetDesc1(&desc))) {
        return identity;
    }
    identity.vendor_id = desc.VendorId;
    identity.device_id = desc.DeviceId;
    identity.subsystem_id = desc.SubSysId;
    identity.luid_low = desc.AdapterLuid.LowPart;
    identity.luid_high = desc.AdapterLuid.HighPart;
    identity.available = true;
    identity.software = (desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) != 0u;
#endif
    return identity;
}

AuthoringReloadResult PackagePlayer::reloadForAuthoringFromFile(
    const char* package_path) {
    AuthoringReloadResult result{};
    auto finish = [&](ExitCode code, bool recreate) {
        result.exit_code = code;
        result.requires_device_recreation = recreate;
        authoring_reload_stats_ = result;
        authoring_retained_resource_ids_.clear();
        authoring_reload_in_progress_ = false;
        if (recreate) {
            // A failed in-place reload has no coherent initialization graph.
            // The caller will recreate the device and replay the package in a
            // fresh process, so never reuse partially recorded dispatch state.
            authoring_dirty_resource_ids_.clear();
            authoring_reused_root_signature_ids_.clear();
            authoring_reused_pipeline_ids_.clear();
            authoring_init_dispatch_signatures_.clear();
            authoring_executed_init_dispatches_ = 0u;
            authoring_skipped_init_dispatches_ = 0u;
        }
        return result;
    };
    if (package_path == nullptr || *package_path == '\0' || !initialized_ ||
        platform_ == nullptr) {
        return finish(ExitCode::InvalidArguments, true);
    }

    const PackageLoadResult loaded = LoadPackageFromFile(package_path);
    if (loaded.exit_code != ExitCode::Success) {
        return finish(loaded.exit_code, false);
    }

    // The vendor remembers resources and the previous submitted frame. A
    // package edit cannot reuse pointers into the old package or SDK history.
    const auto uses_reconstruction = [](const package::Package& package) {
        return std::any_of(package.parameters.begin(), package.parameters.end(),
            [](const auto& parameter) {
                return parameter.name.rfind("nw17.reconstruction.", 0) == 0;
            });
    };
    if (uses_reconstruction(package_) || uses_reconstruction(loaded.package)) {
        return finish(ExitCode::Success, true);
    }

    auto resource_equal = [](const package::ResourceDescriptor& a,
                             const package::ResourceDescriptor& b) {
        return a.resource_id == b.resource_id && a.name == b.name &&
               a.kind == b.kind && a.format == b.format &&
               a.usage == b.usage && a.pass_family == b.pass_family &&
               a.binding_slot == b.binding_slot &&
               a.binding_space == b.binding_space && a.width == b.width &&
               a.height == b.height && a.depth == b.depth &&
               a.array_size == b.array_size && a.mip_levels == b.mip_levels &&
               a.size_bytes == b.size_bytes && a.flags == b.flags;
    };
    if (package_.resources.size() != loaded.package.resources.size()) {
        return finish(ExitCode::Success, true);
    }
    for (std::size_t index = 0u; index < package_.resources.size(); ++index) {
        if (!resource_equal(package_.resources[index],
                            loaded.package.resources[index])) {
            return finish(ExitCode::Success, true);
        }
    }

    const ExitCode wait = WaitForAllFrames("authoring_reload");
    if (wait != ExitCode::Success) {
        return finish(wait, true);
    }

    const PackageCapabilityEvaluation capability =
        EvaluatePackageCapabilities(loaded.package, capabilities_);
    if (!capability.ok()) {
        return finish(capability.exit_code, false);
    }

    const ResourceAllocationQueryFn query =
#if defined(_WIN32)
        allocation_query_ != nullptr ? allocation_query_ : QueryAdapterAllocationInfo;
    void* const query_user_data =
        allocation_query_ != nullptr ? allocation_user_data_ : platform_.get();
#else
        allocation_query_ != nullptr ? allocation_query_ : SimulateResourceAllocation;
    void* const query_user_data =
        allocation_query_ != nullptr ? allocation_user_data_ : nullptr;
#endif
    ResourcePlanResult plan_result =
        BuildNonAliasedResourcePlan(loaded.package, query, query_user_data);
    if (plan_result.exit_code != ExitCode::Success) {
        return finish(plan_result.exit_code, false);
    }

    const package::Package old_package = package_;
    const ResourcePlan old_plan = plan_;
    PlatformState* state = platform_.get();
    const bool capability_same =
        old_package.capability.profile_id == loaded.package.capability.profile_id &&
        old_package.capability.requirements_digest ==
            loaded.package.capability.requirements_digest;

    auto parameter_equal = [](const package::ParameterRecord& a,
                              const package::ParameterRecord& b) {
        return a.parameter_id == b.parameter_id && a.name == b.name &&
               a.type == b.type && a.phase == b.phase &&
               a.component_count == b.component_count && a.value == b.value &&
               a.timeline_start_frame == b.timeline_start_frame &&
               a.timeline_end_frame == b.timeline_end_frame &&
               a.timeline_step == b.timeline_step &&
               a.timeline_interpolation == b.timeline_interpolation;
    };
    auto all_parameters_equal = [&](const package::Package& a,
                                    const package::Package& b) {
        if (a.parameters.size() != b.parameters.size()) return false;
        for (std::size_t index = 0u; index < a.parameters.size(); ++index) {
            if (!parameter_equal(a.parameters[index], b.parameters[index])) {
                return false;
            }
        }
        return true;
    };
    auto uploaded = [](const package::Package& pkg, std::uint32_t id) {
        for (const auto& instruction : pkg.initialization) {
            if (instruction.opcode == "init.upload_resource" &&
                !instruction.operands.empty() &&
                instruction.operands[0].type ==
                    package::OperandType::ResourceRef &&
                instruction.operands[0].u32 == id) {
                return true;
            }
        }
        return false;
    };
    auto texture_seed_equal = [](const package::Package& a,
                                 const package::Package& b,
                                 std::uint32_t id) {
        std::uint32_t old_seed = 0u;
        std::uint32_t new_seed = 0u;
        const bool old_ok = TextureSeedForResource(a, id, &old_seed);
        const bool new_ok = TextureSeedForResource(b, id, &new_seed);
        return old_ok && new_ok && old_seed == new_seed;
    };
    auto root_equal = [](const package::RootSignatureRecord& a,
                         const package::RootSignatureRecord& b) {
        if (a.root_signature_id != b.root_signature_id ||
            a.family != b.family || a.convention != b.convention ||
            a.dword_cost != b.dword_cost || a.blob != b.blob ||
            a.bindings.size() != b.bindings.size()) {
            return false;
        }
        for (std::size_t i = 0u; i < a.bindings.size(); ++i) {
            const auto& x = a.bindings[i];
            const auto& y = b.bindings[i];
            if (x.name != y.name || x.usage != y.usage ||
                x.slot != y.slot || x.space != y.space ||
                x.root_parameter != y.root_parameter) {
                return false;
            }
        }
        return true;
    };
    auto shader_equal = [](const package::ShaderRecord& a,
                           const package::ShaderRecord& b) {
        return a.shader_id == b.shader_id &&
               a.entry_point == b.entry_point && a.target == b.target &&
               a.blob == b.blob &&
               a.root_signature_id == b.root_signature_id &&
               a.family == b.family &&
               a.thread_group_x == b.thread_group_x &&
               a.thread_group_y == b.thread_group_y &&
               a.thread_group_z == b.thread_group_z &&
               a.flags == b.flags;
    };
    auto find_root = [](const package::Package& pkg, std::uint32_t id)
        -> const package::RootSignatureRecord* {
        for (const auto& item : pkg.root_signatures) {
            if (item.root_signature_id == id) return &item;
        }
        return nullptr;
    };
    auto find_shader = [](const package::Package& pkg, std::uint32_t id)
        -> const package::ShaderRecord* {
        for (const auto& item : pkg.shaders) {
            if (item.shader_id == id) return &item;
        }
        return nullptr;
    };

    authoring_reused_pipeline_ids_.clear();
    authoring_reused_root_signature_ids_.clear();
    for (auto it = state->pipelines.begin(); it != state->pipelines.end();) {
        const auto* old_shader = find_shader(old_package, it->shader_id);
        const auto* new_shader = find_shader(loaded.package, it->shader_id);
        // PipelineSlot stores one shader id.  That is a complete identity for
        // compute PSOs, but not for a graphics PSO (which also depends on the
        // pixel shader and fixed-function state).  Reuse unchanged compute PSOs
        // even when the package also contains raster passes; graphics PSOs are
        // conservatively rebuilt until the slot carries their full dependency
        // identity.
        bool keep = capability_same &&
                    old_shader != nullptr && new_shader != nullptr &&
                    old_shader->target == "cs_6_0" &&
                    new_shader->target == "cs_6_0" &&
                    shader_equal(*old_shader, *new_shader);
        if (keep) {
            const auto* old_root =
                find_root(old_package, old_shader->root_signature_id);
            const auto* new_root =
                find_root(loaded.package, new_shader->root_signature_id);
            keep = old_root != nullptr && new_root != nullptr &&
                   root_equal(*old_root, *new_root);
        }
        if (keep) {
            authoring_reused_pipeline_ids_.push_back(it->shader_id);
            ++result.reused_pipelines;
            ++it;
        } else {
            if (it->pipeline_state != nullptr) it->pipeline_state->Release();
            it = state->pipelines.erase(it);
        }
    }

    for (auto it = state->root_signatures.begin();
         it != state->root_signatures.end();) {
        const auto* old_root = find_root(old_package, it->root_signature_id);
        const auto* new_root =
            find_root(loaded.package, it->root_signature_id);
        const bool keep = capability_same && old_root != nullptr &&
                          new_root != nullptr &&
                          root_equal(*old_root, *new_root);
        if (keep) {
            authoring_reused_root_signature_ids_.push_back(
                it->root_signature_id);
            ++result.reused_root_signatures;
            ++it;
        } else {
            if (it->root_signature != nullptr) it->root_signature->Release();
            it = state->root_signatures.erase(it);
        }
    }

    const bool parameters_unchanged =
        all_parameters_equal(old_package, loaded.package);
    authoring_retained_resource_ids_.clear();
    for (auto& slot : state->resources) {
        bool keep = capability_same;
        const bool is_uploaded =
            uploaded(old_package, slot.resource_id) ||
            uploaded(loaded.package, slot.resource_id);
        if (keep && is_uploaded) {
            if (slot.resource_id == 1u) {
                keep = parameters_unchanged;
            } else if (const auto* placement = old_plan.Find(slot.resource_id);
                       placement != nullptr &&
                       package::IsRetainedGeometryRecipeResource(placement->descriptor)) {
                // Replay the retained INIT bank with its current uploaded bytes,
                // even when geometry DXIL and the root remain identical.
                keep = false;
            } else {
                keep = texture_seed_equal(old_package, loaded.package,
                                          slot.resource_id);
            }
        }
        if (keep) {
            authoring_retained_resource_ids_.push_back(slot.resource_id);
            ++result.reused_resources;
            continue;
        }
        const ResourcePlacement* old_placement = old_plan.Find(slot.resource_id);
        if (slot.upload != nullptr) {
            slot.upload->Release();
            slot.upload = nullptr;
        }
        if (slot.resource != nullptr) {
            slot.resource->Release();
            slot.resource = nullptr;
            if (old_placement != nullptr &&
                old_placement->descriptor.usage != "sampler") {
                RemoveEngineResourceAllocation(
                    old_placement->allocation_size_bytes);
            }
        }
        slot.state = D3D12_RESOURCE_STATE_COMMON;
    }

    package_ = loaded.package;
    package_sha256_ = loaded.package_sha256;
    plan_ = plan_result.plan;
    using_aliased_plan_ = false;
    stats_.package_plan_bytes = plan_.total_engine_bytes;
    diagnostics_.clear();
    last_exit_ = ExitCode::Success;
    frame_ops_.clear();
    last_frame_order_.clear();
    timeline_parameter_id_ = 0u;
    timeline_tick_ = 0u;
    timeline_override_active_ = false;
    present_resource_id_ = 0u;
    present_source_width_ = 0u;
    present_source_height_ = 0u;

    if (!BuildFrameInstructionPlan()) {
        return finish(last_exit_, true);
    }
    authoring_dirty_resource_ids_.clear();
    for (const auto& slot : state->resources) {
        if (!IsAuthoringRetainedResource(slot.resource_id)) {
            authoring_dirty_resource_ids_.push_back(slot.resource_id);
        }
    }
    authoring_executed_init_dispatches_ = 0u;
    authoring_skipped_init_dispatches_ = 0u;
    authoring_reload_in_progress_ = true;
    const ExitCode init = RunInitializationInstructions();
    authoring_reload_in_progress_ = false;
    if (init != ExitCode::Success) {
        return finish(init, true);
    }
    authoring_retained_resource_ids_.clear();

    result.executed_init_dispatches = authoring_executed_init_dispatches_;
    result.skipped_init_dispatches = authoring_skipped_init_dispatches_;
    result.recreated_resources =
        static_cast<std::uint32_t>(state->resources.size()) -
        result.reused_resources;
    result.recreated_root_signatures =
        static_cast<std::uint32_t>(state->root_signatures.size()) -
        result.reused_root_signatures;
    result.recreated_pipelines =
        static_cast<std::uint32_t>(state->pipelines.size()) -
        result.reused_pipelines;

    if (CheckD3D12Validation("authoring_reload")) {
        return finish(last_exit_, true);
    }
    const ExitCode budget = CheckMemoryBudget("authoring_reload");
    if (budget != ExitCode::Success) {
        return finish(budget, true);
    }
    last_exit_ = ExitCode::Success;
    authoring_reload_stats_ = result;
    return result;
}
#endif

"""
    cpp = replace_once(
        cpp,
        "ExitCode PackagePlayer::initialize(const package::Package& pkg) {",
        methods + "ExitCode PackagePlayer::initialize(const package::Package& pkg) {",
        "authoring implementation",
    )
    cpp = replace_once(
        cpp,
        "ExitCode PackagePlayer::RunInitializationInstructions() {",
        r"""#if NW08_AUTHORING_RUNTIME
void AuthoringAppendU32(std::string* signature, std::uint32_t value) {
    signature->push_back(static_cast<char>(value & 0xFFu));
    signature->push_back(static_cast<char>((value >> 8u) & 0xFFu));
    signature->push_back(static_cast<char>((value >> 16u) & 0xFFu));
    signature->push_back(static_cast<char>((value >> 24u) & 0xFFu));
}

std::string AuthoringInitDispatchSignature(
    std::uint32_t groups_x, std::uint32_t groups_y, std::uint32_t groups_z,
    std::uint32_t shader_id, std::uint32_t root_signature_id,
    const std::uint32_t* constants, std::uint32_t constant_count,
    const std::string& binding_signature) {
    std::string signature;
    AuthoringAppendU32(&signature, groups_x);
    AuthoringAppendU32(&signature, groups_y);
    AuthoringAppendU32(&signature, groups_z);
    AuthoringAppendU32(&signature, shader_id);
    AuthoringAppendU32(&signature, root_signature_id);
    AuthoringAppendU32(&signature, constant_count);
    for (std::uint32_t index = 0u; index < constant_count; ++index) {
        AuthoringAppendU32(&signature, constants[index]);
    }
    // The ordered binding signature includes each root slot, heap name,
    // resource id and read/write usage, plus root-constant bindings.
    AuthoringAppendU32(
        &signature, static_cast<std::uint32_t>(binding_signature.size()));
    signature.append(binding_signature);
    return signature;
}
#endif

ExitCode PackagePlayer::RunInitializationInstructions() {""",
        "authoring dispatch signature helper",
    )
    cpp = replace_once(
        cpp,
        """    if (initialized_ && !explicit_path && !resize_in_progress_ &&
        !shutting_down_) {""",
        """    if (initialized_ && !explicit_path && !resize_in_progress_ &&
        !shutting_down_
#if NW08_AUTHORING_RUNTIME
        && !authoring_reload_in_progress_
#endif
    ) {""",
        "allocation accounting",
    )
    cpp = replace_once(
        cpp,
        r"""            if (record == nullptr) {
                return Fail(ExitCode::RootSignatureCreationFailed, "pipeline",
                            "root_signature_record_missing", "root_signature",
                            std::to_string(root_id), "missing",
                            "init.create_root_signature",
                            "package carries no root-signature record");
            }
            if (force_root_signature_creation_failure_) {""",
        r"""            if (record == nullptr) {
                return Fail(ExitCode::RootSignatureCreationFailed, "pipeline",
                            "root_signature_record_missing", "root_signature",
                            std::to_string(root_id), "missing",
                            "init.create_root_signature",
                            "package carries no root-signature record");
            }
#if NW08_AUTHORING_RUNTIME
            if (std::any_of(
                    state->root_signatures.begin(),
                    state->root_signatures.end(),
                    [root_id](const PlatformState::RootSlot& existing) {
                        return existing.root_signature_id == root_id &&
                               existing.root_signature != nullptr;
                    })) {
                continue;
            }
#endif
            if (force_root_signature_creation_failure_) {""",
        "root-signature reuse",
    )
    cpp = replace_once(
        cpp,
        r"""#if NW06_COMPILE_GPU_INITIALIZATION
    ID3D12RootSignature* init_root_signature = nullptr;""",
        r"""#if NW06_COMPILE_GPU_INITIALIZATION
    ID3D12RootSignature* init_root_signature = nullptr;
#if NW08_AUTHORING_RUNTIME
    std::uint32_t init_root_signature_id = 0u;
    std::size_t authoring_dispatch_index = 0u;
    std::string init_binding_signature;
#endif""",
        "authoring initialization dispatch state",
    )
    cpp = replace_once(
        cpp,
        r"""            init_root_signature = nullptr;
            for (const auto& candidate : state->root_signatures) {
                if (candidate.root_signature_id ==
                    instruction.operands[0].u32) {
                    init_root_signature = candidate.root_signature;
                    break;
                }
            }""",
        r"""            init_root_signature = nullptr;
#if NW08_AUTHORING_RUNTIME
            init_root_signature_id = instruction.operands[0].u32;
#endif
            for (const auto& candidate : state->root_signatures) {
                if (candidate.root_signature_id ==
                    instruction.operands[0].u32) {
                    init_root_signature = candidate.root_signature;
                    break;
                }
            }""",
        "authoring init root-signature identity",
    )
    cpp = replace_once(
        cpp,
        r"""            init_tables.clear();
            init_bound_resources.clear();""",
        r"""            init_tables.clear();
            init_bound_resources.clear();
#if NW08_AUTHORING_RUNTIME
            init_binding_signature.clear();
#endif""",
        "authoring init table-signature reset",
    )
    cpp = replace_once(
        cpp,
        r"""            init_constants.fill(0u);
            init_constant_count = std::min<std::uint32_t>(
                instruction.operands[2].u32,
                package::kMaxRootSignatureDwordCost);
            const std::uint32_t resource_id = instruction.operands[1].u32;""",
        r"""            init_constants.fill(0u);
            init_constant_count = std::min<std::uint32_t>(
                instruction.operands[2].u32,
                package::kMaxRootSignatureDwordCost);
            const std::uint32_t resource_id = instruction.operands[1].u32;
#if NW08_AUTHORING_RUNTIME
            // Root-constant binding identity is distinct from the packed
            // values: the root parameter slot and source group must also match
            // before an initialization dispatch can be skipped.
            AuthoringAppendU32(&init_binding_signature,
                               instruction.operands[0].u32);
            AuthoringAppendU32(&init_binding_signature,
                               instruction.operands[1].u32);
            AuthoringAppendU32(&init_binding_signature,
                               instruction.operands[2].u32);
#endif""",
        "authoring init root-constants binding identity",
    )
    cpp = replace_once(
        cpp,
        r"""            init_tables.emplace_back(parameter, handle);
            init_bound_resources.emplace_back(resource_id, usage_state);
#endif""",
        r"""            init_tables.emplace_back(parameter, handle);
            init_bound_resources.emplace_back(resource_id, usage_state);
#if NW08_AUTHORING_RUNTIME
            AuthoringAppendU32(&init_binding_signature,
                               instruction.operands[0].u32);
            AuthoringAppendU32(
                &init_binding_signature,
                static_cast<std::uint32_t>(
                    instruction.operands[1].string_value.size()));
            init_binding_signature.append(instruction.operands[1].string_value);
            AuthoringAppendU32(&init_binding_signature, resource_id);
            AuthoringAppendU32(&init_binding_signature, static_cast<std::uint32_t>(usage_state));
#endif
#endif""",
        "authoring init table-signature binding",
    )
    cpp = replace_once(
        cpp,
        r"""            if (pipeline == nullptr) {
                return Fail(ExitCode::PipelineStateCreationFailed, "pipeline",
                            "pipeline_missing", "shader_id",
                            std::to_string(instruction.operands[3].u32),
                            "missing", "init.dispatch",
                            "initialization pipeline was not created");
            }
            auto& frame = state->frames[0];""",
        r"""            if (pipeline == nullptr) {
                return Fail(ExitCode::PipelineStateCreationFailed, "pipeline",
                            "pipeline_missing", "shader_id",
                            std::to_string(instruction.operands[3].u32),
                            "missing", "init.dispatch",
                            "initialization pipeline was not created");
            }
#if NW08_AUTHORING_RUNTIME
            const std::uint32_t dispatch_shader_id =
                instruction.operands[3].u32;
            const std::string dispatch_signature =
                AuthoringInitDispatchSignature(
                    instruction.operands[0].u32,
                    instruction.operands[1].u32,
                    instruction.operands[2].u32, dispatch_shader_id,
                    init_root_signature_id, init_constants.data(),
                    init_constant_count, init_binding_signature);
            bool authoring_resources_clean = true;
            for (const auto& bound : init_bound_resources) {
                const std::uint32_t bound_resource_id = bound.first;
                if (std::find(authoring_dirty_resource_ids_.begin(),
                              authoring_dirty_resource_ids_.end(),
                              bound_resource_id) !=
                    authoring_dirty_resource_ids_.end()) {
                    authoring_resources_clean = false;
                    break;
                }
            }
            const bool authoring_root_reused =
                std::find(authoring_reused_root_signature_ids_.begin(),
                          authoring_reused_root_signature_ids_.end(),
                          init_root_signature_id) !=
                authoring_reused_root_signature_ids_.end();
            const bool authoring_pipeline_reused =
                std::find(authoring_reused_pipeline_ids_.begin(),
                          authoring_reused_pipeline_ids_.end(),
                          dispatch_shader_id) !=
                authoring_reused_pipeline_ids_.end();
            const bool authoring_signature_unchanged =
                authoring_dispatch_index <
                    authoring_init_dispatch_signatures_.size() &&
                authoring_init_dispatch_signatures_[authoring_dispatch_index] ==
                    dispatch_signature;
            // Multipart image stages reuse scratch UAVs. Grouped mesh stages
            // write two ranges in one shared bank. Replay each complete INIT
            // bank on explicit reload even with unchanged individual PSOs.
            const bool complete_raster_init = init_root_record != nullptr &&
                (init_root_record->convention == "compute.nw06.raster_init.v2" ||
                 init_root_record->convention == "compute.nw06.raster_init.v3");
            // Retained INIT interleaves graphics writes with compute. Its
            // packed work and image data are one initialization dependency
            // chain, so a hot reload always replays that chain in order.
            const bool authoring_retained_dispatch = init_root_record != nullptr &&
                package::IsRetainedInitFamily(init_root_record->family);
            if (authoring_reload_in_progress_ && !complete_raster_init && !authoring_retained_dispatch &&
                authoring_signature_unchanged && authoring_root_reused &&
                authoring_pipeline_reused && authoring_resources_clean) {
                // Dependency-based native invalidation: identical dispatch
                // inputs, unchanged bound resources, and retained root
                // signature/pipeline state mean this initialization pass would
                // produce exactly the same resource contents.  Do not submit
                // the dispatch again.
                ++authoring_skipped_init_dispatches_;
                ++authoring_dispatch_index;
                continue;
            }
#endif
            auto& frame = state->frames[0];""",
        "authoring init dispatch invalidation",
    )
    cpp = replace_once(
        cpp,
        r"""            const ExitCode wait = WaitForFenceValue(
                state->fence, fence_value, state->fence_event,
                kFenceTimeoutMs);
            if (wait != ExitCode::Success) return wait;
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        } else if (instruction.opcode == "init.upload_history_state") {""",
        r"""            const ExitCode wait = WaitForFenceValue(
                state->fence, fence_value, state->fence_event,
                kFenceTimeoutMs);
            if (wait != ExitCode::Success) return wait;
#if NW08_AUTHORING_RUNTIME
            if (authoring_dispatch_index <
                authoring_init_dispatch_signatures_.size()) {
                authoring_init_dispatch_signatures_[authoring_dispatch_index] =
                    dispatch_signature;
            } else {
                authoring_init_dispatch_signatures_.push_back(
                    dispatch_signature);
            }
            // All bound resources participate in the dispatch dependency
            // check. Only UAVs may have been rewritten by this dispatch.
            for (const auto& bound : init_bound_resources) {
                if (bound.second != D3D12_RESOURCE_STATE_UNORDERED_ACCESS) continue;
                const std::uint32_t bound_resource_id = bound.first;
                if (std::find(authoring_dirty_resource_ids_.begin(),
                              authoring_dirty_resource_ids_.end(),
                              bound_resource_id) ==
                    authoring_dirty_resource_ids_.end()) {
                    authoring_dirty_resource_ids_.push_back(
                        bound_resource_id);
                }
            }
            ++authoring_executed_init_dispatches_;
            ++authoring_dispatch_index;
#endif
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        } else if (instruction.opcode == "init.upload_history_state") {""",
        "authoring init dispatch execution accounting",
    )
    cpp = replace_once(
        cpp,
        r"""            if (shader == nullptr || root == nullptr) {
                return Fail(ExitCode::PipelineStateCreationFailed, "pipeline",
                            "pipeline_dependency_missing", "pipeline",
                            std::to_string(shader_id),
                            shader == nullptr ? "shader missing"
                                              : "root signature missing",
                            "init.create_pipeline",
                            "compute pipeline dependencies are unavailable");
            }
            if (force_pipeline_creation_failure_) {""",
        r"""            if (shader == nullptr || root == nullptr) {
                return Fail(ExitCode::PipelineStateCreationFailed, "pipeline",
                            "pipeline_dependency_missing", "pipeline",
                            std::to_string(shader_id),
                            shader == nullptr ? "shader missing"
                                              : "root signature missing",
                            "init.create_pipeline",
                            "compute pipeline dependencies are unavailable");
            }
#if NW08_AUTHORING_RUNTIME
            if (std::any_of(
                    state->pipelines.begin(), state->pipelines.end(),
                    [shader_id](const PlatformState::PipelineSlot& existing) {
                        return existing.shader_id == shader_id &&
                               existing.pipeline_state != nullptr;
                    })) {
                continue;
            }
#endif
            if (force_pipeline_creation_failure_) {""",
        "pipeline reuse",
    )
    cpp = replace_once(
        cpp,
        r"""            const std::uint32_t resource_id = instruction.operands[0].u32;
            PlatformState::ResourceSlot* slot = nullptr;""",
        r"""            const std::uint32_t resource_id = instruction.operands[0].u32;
#if NW08_AUTHORING_RUNTIME
            if (IsAuthoringRetainedResource(resource_id)) {
                continue;
            }
#endif
            PlatformState::ResourceSlot* slot = nullptr;""",
        "upload reuse",
    )
    cpp = replace_once(
        cpp,
        r"""    // NW08 overlay insertion point: per-frame pass timing begins here.
    for (const auto& op : operations) {""",
        r"""#if NW08_AUTHORING_RUNTIME
    authoring_pass_timings_.clear();
#endif
    // NW08 overlay insertion point: per-frame pass timing begins here.
    for (const auto& op : operations) {
#if NW08_AUTHORING_RUNTIME
        const auto authoring_pass_begin = std::chrono::steady_clock::now();
#endif""",
        "authoring pass timing begin",
    )
    cpp = replace_once(
        cpp,
        r"""                            "frame operation is unavailable in this build");
        }
    }
    if (present_requested && state->swapchain != nullptr) {""",
        r"""                            "frame operation is unavailable in this build");
        }
#if NW08_AUTHORING_RUNTIME
        const auto authoring_pass_end = std::chrono::steady_clock::now();
        authoring_pass_timings_.push_back(AuthoringPassTiming{
            op.opcode,
            std::chrono::duration<double, std::milli>(
                authoring_pass_end - authoring_pass_begin).count(),
        });
#endif
    }
    if (present_requested && state->swapchain != nullptr) {""",
        "authoring pass timing end",
    )
    cpp = replace_once(
        cpp,
        r"""    frame_ops_.clear();
    last_frame_order_.clear();
    initialization_count_ = 0u;""",
        r"""    frame_ops_.clear();
    last_frame_order_.clear();
#if NW08_AUTHORING_RUNTIME
    authoring_retained_resource_ids_.clear();
    authoring_dirty_resource_ids_.clear();
    authoring_reused_root_signature_ids_.clear();
    authoring_reused_pipeline_ids_.clear();
    authoring_init_dispatch_signatures_.clear();
    authoring_executed_init_dispatches_ = 0u;
    authoring_skipped_init_dispatches_ = 0u;
    authoring_pass_timings_.clear();
    authoring_reload_stats_ = AuthoringReloadResult{};
    authoring_reload_in_progress_ = false;
#endif
    initialization_count_ = 0u;""",
        "authoring reset",
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "package_player.h").write_text(header, encoding="utf-8", newline="\n")
    (output_dir / "package_player.cpp").write_text(cpp, encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    generate(args.repo_root.resolve(), args.output_dir.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
