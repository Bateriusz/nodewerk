"""Build-time generator for an unlinked Windows object; never runs a player."""
from __future__ import annotations

import argparse
import ctypes
from hashlib import sha256
import json
import os
import stat
import subprocess
from pathlib import Path
import re
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
import nw08_authoring_runtime_overlay as stock

PINS = {
    "package_player.h": "72b539d478b1372f91fc069554267196202f1393470bb72270c387bd881b6e65",
    "package_player.cpp": "6ff9a6810aa7b591ab246737b3e4e7bb67de3d5fd682202be56c6dceb3597e9f",
}
BEGIN, END = "// NW154_N1_BEGIN ", "// NW154_N1_END "


def require(condition, message):
    if not condition:
        raise ValueError(message)


# Frozen two-sided insertion contexts for the exact ordinary generated source.
# Every insertion reverses to PINS; no stock runtime file is edited.
HEADER = [('header',
  '',
  '\n'
  '#ifndef NW08_AUTHORING_RUNTIME\n'
  '#define NW08_AUTHORING_RUNTIME 0\n'
  '#endif\n'
  '\n'
  '// Minimal package-driven Windows 11 x64 D3D12 player.\n',
  '#define NW154_N1_PRIVATE_HEADER 1\nnamespace nw::d4tap { class NativeSession; }\n'),
 ('owner_member',
  '',
  '    ExitCode Fail(ExitCode code,\n'
  '                  const char* category,\n'
  '                  const char* diagnostic_code,\n',
  '    std::unique_ptr<d4tap::NativeSession> nw154_owner_;\n')]

CPP = [('tap',
  '',
  '#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR\n#include "whole_film_dxr_native.h"\n',
  '#ifndef NW154_N1_PRIVATE_HEADER\n'
  '#error "Mismatched N3-L1 object header"\n'
  '#endif\n'
  '#if defined(NW13_INLINE_RAY) || defined(NW23_WHOLE_FILM_DXR) || defined(NW11_PRODUCTION_EXPERIMENT) '
  '|| NW_PLAYER_DLSS || NW05_FROZEN_EMBEDDED_SPECIALIZATION\n'
  '#error "N3-L1 admits only the stock nonfrozen Common authoring object"\n'
  '#endif\n'
  '#include "stage_tap.h"\n'),
 ('ring_capacity',
  '',
  '#if defined(_WIN32)\n'
  'constexpr DWORD kFenceTimeoutMs = 5000u;\n'
  'constexpr std::uint64_t kFrameUploadAlignment = 64u * 1024u;\n',
  'static_assert(kMaxFramesInFlight == 3u, "review N3-L1 ledger capacity after stock ring change");\n'),
 ('stock_wait_owner_parameter',
  '',
  '                           std::uint64_t value,\n                           HANDLE fence_event,\n',
  '                           d4tap::NativeSession* nw154_wait_owner,\n'),
 ('stock_wait_observation',
  '',
  '#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR\n'
  '    if (trace) {\n'
  '        trace->read_before = true;\n',
  '    if (!nw154_wait_owner || !nw154_wait_owner->observe_wait_start(fence, value, completed))\n'
  '        return completed == UINT64_MAX ? ExitCode::DeviceRemoved : ExitCode::GpuSubmissionFailed;\n'),
 ('checked_wait',
  '',
  '\n'
  '#if NW_PACKAGE_PLAYER_D3D12_VALIDATION\n'
  'void D3D12ImmediateMessageCallback(\n'
  '    D3D12_MESSAGE_CATEGORY category,\n',
  '\n'
  'ExitCode Nw154CheckedWait(d4tap::NativeSession* owner, ID3D12Fence* fence,\n'
  '                        std::uint64_t target, HANDLE event, DWORD timeout) noexcept {\n'
  '    if (!owner || !owner->wait_admitted(fence, target, event, timeout)) {\n'
  '        if (owner) owner->failure_boundary("invalid_wait_binding");\n'
  '        return ExitCode::GpuSubmissionFailed;\n'
  '    }\n'
  '    const ExitCode result = (WaitForFenceValue)(fence, owner, target, event, timeout);\n'
  '    // Preserve a typed removal even if a later read is numerically complete.\n'
  '    if (result == ExitCode::DeviceRemoved) owner->real_removal();\n'
  '    if (!owner->after_wait(fence, target, result == ExitCode::Success)) {\n'
  '        owner->failure_boundary("wait_did_not_qualify_retirement");\n'
  '        return result == ExitCode::Success ? ExitCode::GpuSubmissionFailed : result;\n'
  '    }\n'
  '    return result;\n'
  '}\n'
  '#define WaitForFenceValue(...) Nw154CheckedWait(nw154_owner_.get(), __VA_ARGS__)\n'),
 ('failure_no_unwind',
  '',
  '#if NW05_FROZEN_EMBEDDED_SPECIALIZATION\n'
  '    (void)category;\n'
  '    (void)diagnostic_code;\n'
  '    (void)requirement;\n',
  '    if (nw154_owner_ && code != ExitCode::Success)\n'
  '        nw154_owner_->failure_boundary("player_failure_before_diagnostic_allocation");\n'),
 ('failure_argument_boundary',
  '',
  'void PackagePlayer::AddFailureDiagnostics(\n'
  '    const std::vector<CapabilityRequirementFailure>& failures,\n',
  '// Fail arguments can allocate strings. The private boundary runs first, even\n'
  '// when an older initialization slot is still outstanding.\n'
  '#define Fail(code, ...) ([&](ExitCode nw154_failure_code) { \\\n'
  '    if (nw154_owner_ && nw154_failure_code != ExitCode::Success) \\\n'
  '        nw154_owner_->failure_boundary("player_failure_before_arguments"); \\\n'
  '    return (this->Fail)(nw154_failure_code, __VA_ARGS__); \\\n'
  '}(code))\n'),
 ('owner_before_initialize',
  '',
  '    if (initialized_ || initialization_count_ != 0u) {\n'
  '        return Fail(ExitCode::InvalidArguments, "lifecycle",\n'
  '                    "initialization_already_performed", "initialization",\n'
  '                    "exactly once", "already performed", "initialize",\n'
  '                    "initialize(package) may run only once per player instance");\n'
  '    }\n'
  '    diagnostics_.clear();\n'
  '    last_exit_ = ExitCode::Success;\n',
  '    if (nw154_owner_ || !config_.headless || config_.create_window || config_.presentation_window ||\n'
  '        !config_.wait_for_gpu_each_frame || config_.profile_gpu_stages || capabilities_overridden_ || '
  'allocation_query_ ||\n'
  '        pkg.capability.profile_id != package::kCommonProfileId ||\n'
  '        pkg.capability.requirements_digest != package::kCommonRequirementsDigest ||\n'
  '        !pkg.capability.optional_profile_id.empty() || '
  '!pkg.capability.optional_requirements_digest.empty())\n'
  '        return Fail(ExitCode::InvalidArguments, "nw154_lifetime", "private_profile_not_admitted",\n'
  '                    "profile", "fixed Common headless owner", "unadmitted", "N3-L1", "private native '
  'profile refused");\n'
  '    nw154_owner_.reset(new (std::nothrow) d4tap::NativeSession());\n'
  '    if (!nw154_owner_ || !nw154_owner_->begin(this, pkg.resources.size(), pkg.root_signatures.size(), '
  'pkg.shaders.size()))\n'
  '        return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", "missing_session_custody",\n'
  '                    "owner", "registered before initialize", "unavailable", "N3-L1", "native owner '
  'binding missing");\n'),
 ('bind_native_before_init',
  '',
  '    const auto require_operands =\n'
  '        [this](const package::Instruction& instruction,\n'
  '               std::size_t expected) -> bool {\n',
  '    if (!nw154_owner_ || !(nw154_owner_->bind(*state)))\n'
  '        return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", "native_binding_refused",\n'
  '                    "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('render_admission',
  '',
  '#if defined(_WIN32) && defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR\n'
  '    std::array<std::uint32_t,2> ray_ids{}; std::uint32_t ray_count=0;\n',
  '    if (!nw154_owner_ || !(nw154_owner_->allow_work()))\n'
  '        return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", "prior_session_failure",\n'
  '                    "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('copy_admission',
  '',
  '    if (bytes == nullptr) {\n'
  '        return Fail(ExitCode::InvalidArguments, "readback",\n'
  '                    "readback_buffer_missing", "destination", "available",\n',
  '    if (!nw154_owner_ || !(nw154_owner_->allow_work()))\n'
  '        return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", "prior_copy_session_failure",\n'
  '                    "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('copy_range_failure',
  '',
  '        if (offset > readback_bytes || length > readback_bytes - offset)\n'
  '            return ExitCode::InvalidArguments;\n',
  '        if (offset > readback_bytes || length > readback_bytes - offset)\n'
  '            nw154_owner_->failure_boundary("invalid_copy_range");\n'),
 ('display_refusal',
  '',
  '    if (bytes == nullptr) {\n'
  '        return Fail(ExitCode::InvalidArguments, "readback",\n'
  '                    "display_readback_buffer_missing", "destination",\n',
  '    (void)bytes;\n'
  '    return Fail(ExitCode::InvalidArguments, "nw154_lifetime", "display_copy_not_admitted",\n'
  '                "operation", "Common output copy", "display copy", "N3-L1", "private display copy '
  'refused");\n'
  '#if 0 // This unadmitted operation has no preprocessed Execute site.\n'),
 ('display_exclusion_end',
  '',
  '}\n'
  '\n'
  '\n'
  '#if NW08_AUTHORING_RUNTIME\n'
  'bool PackagePlayer::IsAuthoringRetainedResource(\n'
  '    std::uint32_t resource_id) const noexcept {\n',
  '#endif // N3-L1 display exclusion\n'),
 ('init_dispatch_execute',
  '',
  '            state->queue->ExecuteCommandLists(1u, lists);\n'
  '            const std::uint64_t fence_value = next_fence_value_++;\n'
  '            if (FAILED(state->queue->Signal(state->fence, fence_value))) {\n'
  '                return Fail(ExitCode::GpuSubmissionFailed,\n'
  '                            "gpu_execution", "queue_signal_failed", "signal",\n'
  '                            "succeeded", "failed", "init.dispatch",\n',
  '            if (!nw154_owner_ || !(nw154_owner_->before_execute(*state, frame, '
  'd4tap::lifetime::Site::init_dispatch, next_fence_value_)))\n'
  '                return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", "submission_admission",\n'
  '                            "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('init_dispatch_signal_failure',
  '',
  '                return Fail(ExitCode::GpuSubmissionFailed,\n'
  '                            "gpu_execution", "queue_signal_failed", "signal",\n'
  '                            "succeeded", "failed", "init.dispatch",\n',
  '                (void)nw154_owner_->signal(*state, frame, fence_value, false);\n'
  '                nw154_owner_->failure_boundary("failed_init_signal");\n'),
 ('init_dispatch_signal_success',
  '',
  '            const ExitCode wait = WaitForFenceValue(\n'
  '                state->fence, fence_value, state->fence_event,\n',
  '            if (!nw154_owner_ || !(nw154_owner_->signal(*state, frame, fence_value, true)))\n'
  '                return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"signal_binding_refused",\n'
  '                            "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('init_history_execute',
  '',
  '            state->queue->ExecuteCommandLists(1u, lists);\n'
  '            const std::uint64_t fence_value = next_fence_value_++;\n'
  '            if (FAILED(state->queue->Signal(state->fence, fence_value))) {\n'
  '                return Fail(ExitCode::GpuSubmissionFailed, "gpu_execution",\n',
  '            if (!nw154_owner_ || !(nw154_owner_->before_execute(*state, frame, '
  'd4tap::lifetime::Site::init_history, next_fence_value_)))\n'
  '                return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", "submission_admission",\n'
  '                            "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('init_history_signal_failure',
  '',
  '                return Fail(ExitCode::GpuSubmissionFailed, "gpu_execution",\n'
  '                            "queue_signal_failed", "signal", "succeeded",\n',
  '                (void)nw154_owner_->signal(*state, frame, fence_value, false);\n'
  '                nw154_owner_->failure_boundary("failed_init_signal");\n'),
 ('init_history_signal_success',
  '',
  '            frame.fence_value = fence_value;\n'
  '#endif\n'
  '        } else if (instruction.opcode == "init.upload_resource") {\n',
  '            if (!nw154_owner_ || !(nw154_owner_->signal(*state, frame, fence_value, true)))\n'
  '                return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"signal_binding_refused",\n'
  '                            "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('init_upload_execute',
  '',
  '            state->queue->ExecuteCommandLists(1u, lists);\n'
  '            const std::uint64_t fence_value = next_fence_value_++;\n'
  '            if (FAILED(state->queue->Signal(state->fence, fence_value))) {\n'
  '                return Fail(ExitCode::GpuSubmissionFailed,\n'
  '                            "gpu_execution", "queue_signal_failed", "signal",\n'
  '                            "succeeded", "failed", "init.upload_resource",\n',
  '            if (!nw154_owner_ || !(nw154_owner_->before_execute(*state, frame, '
  'd4tap::lifetime::Site::init_upload, next_fence_value_)))\n'
  '                return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", "submission_admission",\n'
  '                            "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('init_upload_signal_failure',
  '',
  '                return Fail(ExitCode::GpuSubmissionFailed,\n'
  '                            "gpu_execution", "queue_signal_failed", "signal",\n'
  '                            "succeeded", "failed", "init.upload_resource",\n',
  '                (void)nw154_owner_->signal(*state, frame, fence_value, false);\n'
  '                nw154_owner_->failure_boundary("failed_init_signal");\n'),
 ('init_upload_signal_success',
  '',
  '            frame.fence_value = fence_value;\n'
  '        }\n'
  '    }\n'
  '    // Initialization is complete only when the ordered upload/copy submissions\n',
  '            if (!nw154_owner_ || !(nw154_owner_->signal(*state, frame, fence_value, true)))\n'
  '                return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"signal_binding_refused",\n'
  '                            "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('render_execute',
  '',
  '    state->queue->ExecuteCommandLists(1u, lists);\n#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION\n',
  '    if (!nw154_owner_ || !(nw154_owner_->before_execute(*state, frame, d4tap::lifetime::Site::render, '
  'next_fence_value_)))\n'
  '        return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", "render_submission_admission",\n'
  '                    "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('render_signal_failure',
  '',
  '            return Fail(ExitCode::GpuSubmissionFailed, "gpu_execution",\n'
  '                        "queue_signal_failed", "signal", "succeeded", "failed",\n',
  '            (void)nw154_owner_->signal(*state, frame, fence_value, false);\n'
  '            nw154_owner_->failure_boundary("failed_render_signal");\n'),
 ('render_signal_success',
  '',
  '        frame.fence_value = fence_value;\n'
  '        return ExitCode::Success;\n'
  '    };\n'
  '\n'
  '    if (CheckDeviceRemoved("renderAtTick")) {\n',
  '        if (!nw154_owner_ || !(nw154_owner_->signal(*state, frame, fence_value, true)))\n'
  '            return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", "signal_binding_refused",\n'
  '                        "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('copy_execute',
  '',
  '    state->queue->ExecuteCommandLists(1u, lists);\n'
  '    const std::uint64_t fence_value = next_fence_value_++;\n'
  '    if (FAILED(state->queue->Signal(state->fence, fence_value))) {\n'
  '        defer_release();\n'
  '        return Fail(ExitCode::GpuSubmissionFailed, "readback",\n'
  '                    "readback_signal_failed", "signal", "succeeded", "failed",\n',
  '    if (!nw154_owner_ || !(nw154_owner_->before_execute(*state, frame, '
  'd4tap::lifetime::Site::output_copy, next_fence_value_, readback))) {\n'
  '        release_now(); // its fault boundary precedes this local release\n'
  '        return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", "copy_submission_admission",\n'
  '                    "ownership", "admitted", "refused", "N3-L1", "native ownership guard refused");\n'
  '    }\n'),
 ('copy_signal_failure',
  '',
  '        defer_release();\n'
  '        return Fail(ExitCode::GpuSubmissionFailed, "readback",\n'
  '                    "readback_signal_failed", "signal", "succeeded", "failed",\n',
  '        (void)nw154_owner_->signal(*state, frame, fence_value, false);\n'
  '        nw154_owner_->failure_boundary("failed_copy_signal");\n'),
 ('copy_signal_success',
  '',
  '    frame.fence_value = fence_value;\n'
  '    const ExitCode wait = WaitForFenceValue(\n'
  '        state->fence, fence_value, state->fence_event, kFenceTimeoutMs);\n'
  '    if (wait != ExitCode::Success) {\n'
  '        defer_release();\n'
  '        return wait;\n'
  '    }\n'
  '    void* mapped = nullptr;\n',
  '    if (!nw154_owner_ || !(nw154_owner_->signal(*state, frame, fence_value, true))) {\n'
  '        release_now(); // its fault boundary precedes this local release\n'
  '        return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", "signal_binding_refused",\n'
  '                    "ownership", "admitted", "refused", "N3-L1", "native ownership guard refused");\n'
  '    }\n'),
 ('whole_ray_refusal',
  '',
  '        state->queue->ExecuteCommandLists(1,commands);\n'
  '        frame.fence_value=next_fence_value_++;\n',
  '        if (!nw154_owner_ || !(nw154_owner_->refused_operation()))\n'
  '            return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"optional_init_not_admitted",\n'
  '                        "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('inline_ray_refusal',
  '',
  '        state->queue->ExecuteCommandLists(1, commands);\n'
  '        frame.fence_value = next_fence_value_++;\n',
  '        if (!nw154_owner_ || !(nw154_owner_->refused_operation()))\n'
  '            return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"optional_init_not_admitted",\n'
  '                        "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('instance_copy_refusal',
  '',
  '        state->queue->ExecuteCommandLists(1u, lists);\n'
  '        const std::uint64_t fence_value = next_fence_value_++;\n',
  '        if (!nw154_owner_ || !(nw154_owner_->refused_operation()))\n'
  '            return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"optional_init_not_admitted",\n'
  '                        "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('initialization_reset_a',
  '',
  '            if (FAILED(frame.allocator->Reset()) ||\n'
  '                FAILED(frame.command_list->Reset(frame.allocator, nullptr))) {\n'
  '                return Fail(ExitCode::CommandListRecordingFailed,\n'
  '                            "command_list", "command_list_reset_failed",\n'
  '                            "reset", "succeeded", "failed", "init.dispatch",\n',
  '            if (!nw154_owner_ || !(nw154_owner_->recording(*state, frame)))\n'
  '                return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"reset_generation_not_retired",\n'
  '                            "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('initialization_reset_b',
  '',
  '            if (FAILED(frame.allocator->Reset()) ||\n'
  '                FAILED(frame.command_list->Reset(frame.allocator, nullptr))) {\n'
  '                return Fail(ExitCode::CommandListRecordingFailed,\n'
  '                            "command_list", "command_list_reset_failed",\n'
  '                            "reset", "succeeded", "failed",\n'
  '                            "init.upload_history_state",\n',
  '            if (!nw154_owner_ || !(nw154_owner_->recording(*state, frame)))\n'
  '                return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"reset_generation_not_retired",\n'
  '                            "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('initialization_reset_c',
  '',
  '            if (FAILED(frame.allocator->Reset()) ||\n'
  '                FAILED(frame.command_list->Reset(frame.allocator, nullptr))) {\n'
  '                return Fail(ExitCode::CommandListRecordingFailed,\n'
  '                            "command_list", "command_list_reset_failed",\n'
  '                            "reset", "succeeded", "failed",\n'
  '                            "init.upload_resource",\n',
  '            if (!nw154_owner_ || !(nw154_owner_->recording(*state, frame)))\n'
  '                return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"reset_generation_not_retired",\n'
  '                            "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('initialization_upload_a',
  '',
  '            if (FAILED(frame.upload->Map(0u, &read_range, &mapped)) ||\n'
  '                mapped == nullptr) {\n'
  '                return Fail(ExitCode::ResourceAllocationFailed, "resource",\n'
  '                            "history_upload_map_failed", "mapped", "available",\n',
  '            if (!nw154_owner_ || !(nw154_owner_->writable(*state, frame)))\n'
  '                return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"upload_generation_not_retired",\n'
  '                            "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('initialization_upload_b',
  '',
  '            if (FAILED(frame.upload->Map(0u, &read_range, &mapped)) ||\n'
  '                mapped == nullptr) {\n'
  '                return Fail(ExitCode::ResourceAllocationFailed, "resource",\n'
  '                            "upload_map_failed", "mapped", "available",\n',
  '            if (!nw154_owner_ || !(nw154_owner_->writable(*state, frame)))\n'
  '                return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"upload_generation_not_retired",\n'
  '                            "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('render_reset_a',
  '',
  '    if (FAILED(frame.allocator->Reset()) ||\n'
  '        FAILED(frame.command_list->Reset(frame.allocator, nullptr))) {\n'
  '        return Fail(ExitCode::CommandListRecordingFailed, "command_list",\n',
  '    if (!nw154_owner_ || !(nw154_owner_->recording(*state, frame)))\n'
  '        return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", "reset_generation_not_retired",\n'
  '                    "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('render_upload_a',
  '',
  '            if (FAILED(frame.upload->Map(0u, &read_range, &mapped)) ||\n'
  '                mapped == nullptr) {\n'
  '                return Fail(ExitCode::ResourceAllocationFailed, "resource",\n'
  '                            "history_reset_map_failed", "mapped", "available",\n',
  '            if (!nw154_owner_ || !(nw154_owner_->writable(*state, frame)))\n'
  '                return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"upload_generation_not_retired",\n'
  '                            "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('output_reset_a',
  '',
  '    if (FAILED(frame.allocator->Reset()) ||\n'
  '        FAILED(frame.command_list->Reset(frame.allocator, nullptr))) {\n'
  '        release_now();\n'
  '        return Fail(ExitCode::CommandListRecordingFailed, "readback",\n'
  '                    "readback_reset_failed", "reset", "succeeded", "failed",\n',
  '    if (!nw154_owner_ || !(nw154_owner_->recording(*state, frame))) {\n'
  '        release_now(); // its fault boundary precedes this local release\n'
  '        return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", "reset_generation_not_retired",\n'
  '                    "ownership", "admitted", "refused", "N3-L1", "native ownership guard refused");\n'
  '    }\n'),
 ('descriptor_a_a',
  '',
  '                    state->device->CreateSampler(&sampler, handle);\n'
  '                    slot->cpu_handle = handle;\n',
  '                    if (!nw154_owner_ || !(nw154_owner_->descriptor_write(handle)))\n'
  '                        return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"descriptor_is_live",\n'
  '                                    "ownership", "admitted", "refused", "N3-L1", "native ownership '
  'guard refused");\n'),
 ('descriptor_b_a',
  '',
  '                        state->device->CreateConstantBufferView(&view, handle);\n'
  '                    } else if (placement->descriptor.usage == "uav"\n',
  '                        if (!nw154_owner_ || !(nw154_owner_->descriptor_write(handle)))\n'
  '                            return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"descriptor_is_live",\n'
  '                                        "ownership", "admitted", "refused", "N3-L1", "native '
  'ownership guard refused");\n'),
 ('descriptor_c_a',
  '',
  '                        state->device->CreateUnorderedAccessView(\n'
  '                            slot->resource, nullptr, &view, handle);\n',
  '                        if (!nw154_owner_ || !(nw154_owner_->descriptor_write(handle)))\n'
  '                            return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"descriptor_is_live",\n'
  '                                        "ownership", "admitted", "refused", "N3-L1", "native '
  'ownership guard refused");\n'),
 ('descriptor_d_a',
  '',
  '                        state->device->CreateShaderResourceView(\n'
  '                            slot->resource, &view, handle);\n',
  '                        if (!nw154_owner_ || !(nw154_owner_->descriptor_write(handle)))\n'
  '                            return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"descriptor_is_live",\n'
  '                                        "ownership", "admitted", "refused", "N3-L1", "native '
  'ownership guard refused");\n'),
 ('descriptor_d_b',
  '',
  '                        state->device->CreateShaderResourceView(\n'
  '                            slot->resource, &srv, srv_handle);\n',
  '                        if (!nw154_owner_ || !(nw154_owner_->descriptor_write(srv_handle)))\n'
  '                            return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"descriptor_is_live",\n'
  '                                        "ownership", "admitted", "refused", "N3-L1", "native '
  'ownership guard refused");\n'),
 ('descriptor_e_a',
  '',
  '                state->device->CreateRenderTargetView(slot->resource, nullptr,\n'
  '                                                      handle);\n',
  '                if (!nw154_owner_ || !(nw154_owner_->descriptor_write(handle)))\n'
  '                    return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"descriptor_is_live",\n'
  '                                "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('descriptor_f_a',
  '',
  '                state->device->CreateDepthStencilView(slot->resource, nullptr,\n'
  '                                                      handle);\n',
  '                if (!nw154_owner_ || !(nw154_owner_->descriptor_write(handle)))\n'
  '                    return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"descriptor_is_live",\n'
  '                                "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('resource_creation_guard',
  '',
  '                const D3D12_RESOURCE_DESC desc =\n'
  '                    MakeResourceDesc(placement->descriptor);\n',
  '                if (slot->resource)\n'
  '                    return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"resource_generation_replacement",\n'
  '                                "resource", "first creation", "replacement", "N3-L1", "live source '
  'replacement refused");\n'),
 ('copy_no_deferred_allocation',
  '',
  '        if (readback != nullptr) {\n'
  '            state->deferred_readbacks.emplace_back(\n'
  '                readback, readback_allocation.SizeInBytes);\n'
  '            readback = nullptr;\n'
  '        }\n'
  '        // Keep accounting live until the deferred release actually happens.\n',
  '        nw154_owner_->failure_boundary("copy_failure_before_deferred_allocation");\n'
  '        release_now();\n'
  '#if 0 // The legacy post-submit allocation is outside the private route.\n'),
 ('copy_end_legacy_defer',
  '',
  '    };\n'
  '    if (frame.allocator == nullptr || frame.command_list == nullptr) {\n'
  '        release_now();\n',
  '#endif\n'),
 ('copy_release_guard',
  '',
  '        if (readback != nullptr) readback->Release();\n'
  '        RemoveEngineResourceAllocation(readback_allocation.SizeInBytes);\n'
  '    };\n'
  '    auto defer_release = [&]() {\n'
  '        if (readback != nullptr) {\n'
  '            state->deferred_readbacks.emplace_back(\n'
  '                readback, readback_allocation.SizeInBytes);\n'
  '            readback = nullptr;\n'
  '        }\n'
  '        // Keep accounting live until the deferred release actually happens.\n',
  '        if (nw154_owner_ && nw154_owner_->failed()) '
  'nw154_owner_->failure_boundary("copy_local_owner_release");\n'),
 ('remember',
  '',
  '    // NW08 overlay insertion point: per-frame pass timing begins here.\n'
  '    for (const auto& op : operations) {\n',
  '    d4tap::LastDispatch nw154_last{};\n'),
 ('dispatch',
  '',
  '#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION\n                stage_profile.End(list, dispatch_query);\n',
  '                nw154_last = {op.instruction_index, op.shader_id, pipeline};\n'),
 ('barrier',
  '',
  '                }\n'
  '                break;\n'
  '            }\n'
  '#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT\n',
  '                    if (!nw154_owner_ || !(d4tap::after_uav_barrier(*nw154_owner_, *state, list, '
  'slot->resource, slot->resource_id,\n'
  '                            op.instruction_index, tick, frame_tick, nw154_last)))\n'
  '                        return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"stage_destination_not_admitted",\n'
  '                                    "ownership", "admitted", "refused", "N3-L1", "native ownership '
  'guard refused");\n'),
 ('all_frames_admission',
  '',
  '#if NW05_FROZEN_EMBEDDED_SPECIALIZATION\n'
  '    (void)stage;\n'
  '#endif\n'
  '#if defined(_WIN32)\n'
  '    PlatformState* state = platform_.get();\n',
  '    if (nw154_owner_ && nw154_owner_->failed()) {\n'
  '        nw154_owner_->failure_boundary("failed_session_wait_all");\n'
  '        return ExitCode::GpuSubmissionFailed;\n'
  '    }\n'),
 ('simulated_removal',
  '',
  '        Fail(ExitCode::DeviceRemoved, "device", "device_removed", "device",\n'
  '             "available", "removed", stage,\n',
  '        if (nw154_owner_) nw154_owner_->failure_boundary("simulated_removal_is_not_retirement");\n'),
 ('real_removal',
  '',
  '            Fail(ExitCode::DeviceRemoved, "device", "device_removed", "device",\n'
  '                 "available", "removed", stage,\n',
  '            if (nw154_owner_) { nw154_owner_->real_removal();\n'
  '                nw154_owner_->failure_boundary("real_removal_has_no_teardown_proof"); }\n'),
 ('teardown_no_unwind',
  '',
  '#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR\n'
  '    whole_dxr_ready_=false;whole_dxr_count_=0;\n',
  '    if (nw154_owner_) nw154_owner_->teardown_entry();\n'),
 ('release_after_checked_drain',
  '',
  '    for (auto& deferred : state->deferred_readbacks) {\n'
  '        if (deferred.first != nullptr) deferred.first->Release();\n',
  '    if (nw154_owner_) nw154_owner_->release();\n'),
 ('rewind_refusal',
  '',
  '    if (!requiresHistoryReplayForAuthoring()) {\n'
  '        return ExitCode::Success;\n'
  '    }\n'
  '    if (!initialized_ || platform_ == nullptr) {\n',
  '    if (!nw154_owner_ || !(nw154_owner_->refused_operation()))\n'
  '        return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", '
  '"authoring_rewind_not_admitted",\n'
  '                    "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('reload_refusal',
  '',
  '    auto finish = [&](ExitCode code, bool recreate) {\n'
  '        result.exit_code = code;\n'
  '        result.requires_device_recreation = recreate;\n',
  '    if (!nw154_owner_ || !nw154_owner_->refused_operation()) {\n'
  '        if (nw154_owner_) nw154_owner_->failure_boundary("authoring_reload_not_admitted");\n'
  '        result.exit_code = ExitCode::InvalidArguments;\n'
  '        result.requires_device_recreation = true;\n'
  '        return result;\n'
  '    }\n'),
 ('resize_refusal',
  '',
  '    resetReconstructionHistory();\n'
  '#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION\n'
  '    sampled_history_cache_ = {};\n',
  '    if (!nw154_owner_ || !(nw154_owner_->refused_operation()))\n'
  '        return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", "resize_not_admitted",\n'
  '                    "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('render_public_admission',
  '',
  '#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR\n'
  '    whole_dxr_count_=0;\n'
  '#endif\n'
  '    if (!initialized_) {\n',
  '    if (!nw154_owner_ || !(nw154_owner_->allow_work()))\n'
  '        return Fail(ExitCode::GpuSubmissionFailed, "nw154_lifetime", "prior_public_render_failure",\n'
  '                    "ownership", "admitted", "refused", "N3-L1", "native ownership guard '
  'refused");\n'),
 ('capabilities_refusal',
  '',
  '    capabilities_ = capabilities;\n'
  '    capabilities_overridden_ = true;\n'
  '}\n'
  '\n'
  'void PackagePlayer::SetResourceAllocationQueryForTesting(\n',
  '    if (nw154_owner_) { nw154_owner_->failure_boundary("private_mutator_not_admitted"); return; }\n'),
 ('allocation_query_refusal',
  '',
  '    allocation_query_ = query;\n'
  '    allocation_user_data_ = user_data;\n'
  '}\n'
  '\n'
  'void PackagePlayer::SetForceDeviceRemovedForTesting(bool removed) noexcept {\n',
  '    if (nw154_owner_) { nw154_owner_->failure_boundary("private_mutator_not_admitted"); return; }\n'),
 ('capture_callback_refusal',
  '',
  '    instrumentation_.SetCaptureHook(hook, user_data);\n'
  '}\n'
  '#endif\n'
  '\n'
  '#if NW05_FROZEN_EMBEDDED_SPECIALIZATION\n',
  '    if (!nw154_owner_ || !nw154_owner_->refused_operation()) {\n'
  '        if (nw154_owner_) nw154_owner_->failure_boundary("capture_consumer_not_admitted");\n'
  '        return;\n'
  '    }\n'),
 ('reinitialize_bytes',
  '',
  '    if (initialized_ || initialization_count_ != 0u) {\n'
  '        return Fail(ExitCode::InvalidArguments, "lifecycle",\n'
  '                    "initialization_already_performed", "initialization",\n'
  '                    "exactly once", "already performed", "initialize",\n'
  '                    "initialize(package) may run only once per player instance");\n'
  '    }\n'
  '#if NW05_FROZEN_EMBEDDED_SPECIALIZATION\n'
  '    package::Package decoded;\n',
  '    if (nw154_owner_)\n'
  '        return Fail(ExitCode::InvalidArguments, "nw154_lifetime", "reinitialize_not_admitted",\n'
  '                    "session", "one initialization", "repeat", "N3-L1", "private reinitialization '
  'refused");\n'),
 ('reinitialize_file',
  '',
  '    if (initialized_ || initialization_count_ != 0u) {\n'
  '        return Fail(ExitCode::InvalidArguments, "lifecycle",\n'
  '                    "initialization_already_performed", "initialization",\n'
  '                    "exactly once", "already performed", "initialize",\n'
  '                    "initialize(package) may run only once per player instance");\n'
  '    }\n'
  '    const PackageLoadResult loaded = LoadPackageFromFile(package_path);\n',
  '    if (nw154_owner_)\n'
  '        return Fail(ExitCode::InvalidArguments, "nw154_lifetime", "reinitialize_not_admitted",\n'
  '                    "session", "one initialization", "repeat", "N3-L1", "private reinitialization '
  'refused");\n'),
 ('diagnostic_argument_failure',
  '',
  '    if (!config_.headless || config_.diagnostic_dispatch_cutoff == UINT32_MAX ||\n'
  '        length == 0u || offset % 4u != 0u || length % 4u != 0u)\n',
  '    if (nw154_owner_ && (!config_.headless || config_.diagnostic_dispatch_cutoff == UINT32_MAX ||\n'
  '        length == 0u || offset % 4u != 0u || length % 4u != 0u))\n'
  '        nw154_owner_->failure_boundary("invalid_diagnostic_arguments");\n'),
 ('test_plan_refusal',
  '',
  '#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION\n'
  '    if (!platform_) platform_ = std::make_unique<PlatformState>();\n',
  '    if (!nw154_owner_ || !nw154_owner_->refused_operation()) {\n'
  '        if (nw154_owner_) nw154_owner_->failure_boundary("test_mutator_not_admitted");\n'
  '        return false;\n'
  '    }\n'),
 ('test_apply_refusal',
  '',
  '#if NW05_FROZEN_EMBEDDED_SPECIALIZATION\n'
  '    const auto frame_tick = EffectiveTimelineTick(tick);\n'
  '    const auto& operations = frame_ops_;\n'
  '    constexpr bool composed = false;\n'
  '#else\n'
  '    FrameSelection selected;\n'
  '    if (!SelectFrameRange(tick, selected)) return false;\n',
  '    if (!nw154_owner_ || !nw154_owner_->refused_operation()) {\n'
  '        if (nw154_owner_) nw154_owner_->failure_boundary("test_mutator_not_admitted");\n'
  '        return false;\n'
  '    }\n'),
 ('shutdown_failure_sticky',
  '',
  '    if (result != ExitCode::Success) {\n        last_exit_ = result;\n    }\n    return result;\n',
  '    if (nw154_owner_ && nw154_owner_->failed() && result == ExitCode::Success)\n'
  '        result = ExitCode::GpuSubmissionFailed;\n')]


def instrument(data, cuts):
    text = data.decode("utf-8")
    require(BEGIN not in text and END not in text, "unexpected observer markers")
    points = {}
    for name, left, right, added in cuts:
        anchor = left + right
        require(text.count(anchor) == 1, f"{name}: context missing or duplicated")
        pos = text.index(anchor) + len(left)
        require(pos not in points, "ambiguous insertion")
        points[pos] = f"{BEGIN}{name}\n{added}{END}{name}\n"
    cooked = text
    for pos, span in sorted(points.items(), reverse=True):
        cooked = cooked[:pos] + span + cooked[pos:]
    ordinary, count = re.subn(r"^// NW154_N1_BEGIN ([a-z_]+)\n.*?^// NW154_N1_END \1\n", "",
                              cooked, flags=re.MULTILINE | re.DOTALL)
    require(count == len(cuts) and ordinary.encode() == data, "ordinary byte reconstruction failed")
    return cooked.encode()


def derived(ordinary):
    require(set(ordinary) == set(PINS), "wrong ordinary file inventory")
    for path, digest in PINS.items():
        require(sha256(ordinary[path]).hexdigest() == digest, f"ordinary overlay drift: {path}")
    return {name: instrument(ordinary[name], HEADER if name.endswith(".h") else CPP) for name in PINS}


def inventory(folder, names, complete):
    # Quoted MSVC includes search beside the TU first. Do not repair a stale
    # include root by deleting its contents or following a Windows junction.
    def regular(path, kind):
        info = path.lstat()
        return kind(info.st_mode) and not (getattr(info, "st_file_attributes", 0)
                                            & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    require(regular(folder, stat.S_ISDIR), "linked or non-directory overlay root")
    records = list(folder.iterdir())
    actual = {p.name for p in records}
    require((actual == set(names) if complete else actual <= set(names))
            and all(regular(p, stat.S_ISREG) for p in records), "unexpected overlay include inventory")


def generate(out, ordinary_dir=None, *, check_only=False):
    with tempfile.TemporaryDirectory() as temp:
        t = Path(temp)
        stock.generate(ROOT, t)
        ordinary = {name: (t / name).read_bytes() for name in PINS}
    if ordinary_dir is not None:
        require(not out.resolve().is_relative_to(ordinary_dir.resolve())
                and not ordinary_dir.resolve().is_relative_to(out.resolve()),
                "generated output must be disjoint from the stock input directory")
        inventory(ordinary_dir, PINS, complete=True)
        require(all((ordinary_dir/name).read_bytes() == data for name, data in ordinary.items()),
                "stock configured TU or header does not match pinned authoring generator")
    files = derived(ordinary)
    files["stage_tap.h"] = Path(__file__).with_name("stage_tap.h").read_bytes()
    if not check_only:
        out.mkdir(parents=True, exist_ok=True)
    inventory(out, files, complete=check_only)
    for name, data in files.items():
        dest = out / name
        require(not dest.is_symlink(), "linked output")
        if dest.exists():
            # Never truncate or overwrite an alias (including hard links) of
            # any external file. An already identical generation is reusable.
            require(dest.is_file() and dest.read_bytes() == data, "foreign existing generated output")
        else:
            require(not check_only, "missing admitted source input")
            with dest.open("xb") as fresh:
                fresh.write(data)


def db_command(folder, source):
    rows = json.loads((folder/"compile_commands.json").read_text(encoding="utf-8"))
    rows = [r for r in rows if Path(r["directory"]).resolve() == folder.resolve()
            and (folder / r["file"]).resolve() == source.resolve()]
    require(len(rows) == 1, "expected exactly one matching compile database row")
    row = rows[0]
    if "arguments" in row:
        args = row["arguments"]
        require(type(args) is list and all(type(x) is str for x in args), "invalid arguments")
        return args
    # Native Windows quoting only; never execute the compile database command.
    require(sys.platform == "win32", "actual command decoding requires Windows")
    import ctypes.wintypes as wt
    decode = ctypes.windll.shell32.CommandLineToArgvW
    decode.argtypes = [wt.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    decode.restype = ctypes.POINTER(wt.LPWSTR)
    release = ctypes.windll.kernel32.LocalFree
    release.argtypes, release.restype = [ctypes.c_void_p], ctypes.c_void_p
    count = ctypes.c_int()
    ptr = decode(row["command"], ctypes.byref(count))
    require(bool(ptr), "cannot decode compile command")
    try:
        return [ptr[i] for i in range(count.value)]
    finally:
        release(ptr)


def normalize(args, folder, source_dir, target):
    """Only substitute the known source, overlay include and private build outputs."""
    canonical, seen = [], set()
    for arg in args:
        require(not arg.startswith("@"), "uninspected compiler response file")
        tag = None
        if arg[:2] in ("-I", "/I") and (folder / arg[2:]).resolve() == source_dir.resolve():
            tag = "overlay-include"
        elif arg.endswith("package_player.cpp") and (folder / arg).resolve() == (source_dir/"package_player.cpp").resolve():
            tag = "overlay-source"
        elif arg[:3] in ("-Fo", "/Fo", "-Fd", "/Fd"):
            relative = Path(arg[3:].replace("\\", "/"))
            target_dir = folder / "CMakeFiles" / (target+".dir")
            dest = (folder / relative).resolve()
            require(dest.is_relative_to(target_dir.resolve()),
                    "foreign compiler output")
            tag = "obj" if arg[2] == "o" else "pdb"
            require(dest.name == ("package_player.cpp.obj" if tag == "obj" else "vc140.pdb")
                    or (tag == "pdb" and (dest == target_dir.resolve() or dest.name == target + ".pdb")), "unexpected output type")
        if tag:
            require(tag not in seen, "repeated compiler path role")
            seen.add(tag)
        canonical.append(("role", tag) if tag else ("argument", arg))
    require({"overlay-source","overlay-include","obj"} <= seen, "missing expected compile role")
    return canonical


def verify_stock_build(stock_build, runtime):
    # Compare against a stock Studio configure from this checkout, not a
    # foreign Ninja project with a lookalike row in its compilation database.
    expected = {"CMAKE_GENERATOR": "Ninja", "CMAKE_BUILD_TYPE": "MinSizeRel",
                "NW_BUILD_PROFILE": "release", "NW_USE_INBOX_UCRT": "ON",
                "NW_ENFORCE_PINNED_TOOLCHAIN": "ON", "NW_ENABLE_DLSS": "OFF",
                "NW_ACTIVE_TOOLCHAIN_ID": "msvc-ltcg"}
    paths = {"CMAKE_HOME_DIRECTORY": ROOT/"src/studio", "CMAKE_CACHEFILE_DIR": stock_build,
             "CMAKE_TOOLCHAIN_FILE": ROOT/"cmake/toolchains/msvc-x64.cmake",
             "NW_STUDIO_ROOT": ROOT, "NW_STUDIO_RUNTIME_BUILD_DIR": runtime}
    found = {}
    for line in (stock_build/"CMakeCache.txt").read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"(\w+):\w+=(.*)", line)
        if match and (match[1] in expected or match[1] in paths):
            require(match[1] not in found, "duplicate stock configure binding")
            found[match[1]] = match[2]
    require(all(found.get(k) == v for k,v in expected.items()), "stock configure options differ")
    require(all(k in found and Path(found[k]).is_absolute()
                and Path(found[k]).resolve() == v.resolve() for k,v in paths.items()),
            "stock configure input location differs")


DXIL_SHA = {"compute_fixture_dxil.h":"dd2020d6b7422d91f55f1d48e77b50c2ec65631b0efee3f7457634b8d663dc13",
            "display_fixture_dxil.h":"6ed54148a54c84145313c3c8fe56e903c356066d7679473d932f40bcbf6abb08"}

# Read-only Common bucket: the two required headers plus the exact optional
# siblings produced by the top-level NW06 shader loop. Do not admit a glob:
# with /I ahead of INCLUDE even an extensionless file could replace <array>.
NW06_HEADER_SIBLINGS = frozenset(name + "_dxil.h" for name in (
    "nw06_generate_cs", "nw06_instances_cs", "nw06_material_cs", "nw06_camera_cs",
    "nw06_light_cs", "nw06_scene_vs", "nw06_scene_ps", "nw06_bloom_cs", "nw06_tonemap_cs"))


def verify_shader_directory(runtime):
    directory = runtime/"shaders/generated"
    inventory(directory, set(DXIL_SHA) | NW06_HEADER_SIBLINGS, complete=False)
    for name, digest in DXIL_SHA.items():
        path = directory/name
        require(path.is_file() and sha256(path.read_bytes()).hexdigest() == digest,
                "missing or changed generated stock shader header")


ENV_KEYS = ("INCLUDE", "EXTERNAL_INCLUDE", "VCToolsInstallDir", "VCToolsVersion",
            "WindowsSdkDir", "WindowsSDKVersion", "UniversalCRTSdkDir", "UCRTVersion")


def check_environment(build, env):
    require(not any(env.get(k) for k in ("CL", "_CL_")), "implicit compiler switches")
    actual = "".join(k+"="+sha256(env.get(k, "").encode("utf-8")).hexdigest()+"\n" for k in ENV_KEYS)
    require((build/"nw154-configure-environment.txt").read_bytes() == actual.encode(),
            "compile environment differs from the verified configure")


def include_origins(args, folder, runtime, env):
    dirs = [Path(arg[2:]) for arg in args if arg.startswith(("-I", "/I"))]
    dxil = runtime/"shaders/generated"
    roots = [folder, dxil, ROOT/"src", ROOT/"src/player", ROOT/"src/platform"]
    require(all(p.is_absolute() for p in dirs) and [p.resolve() for p in dirs] == [p.resolve() for p in roots],
            "actual include order differs from stock Studio")
    implicit = [Path(p.strip().strip('"')) for p in env["INCLUDE"].split(";") if p.strip()]
    sdk_version = json.loads((ROOT/"benchmarks/toolchain-manifest.v1.json").read_bytes())[
        "pinned_dependencies"]["windows_sdk_version"]
    require(env["WindowsSDKVersion"].rstrip("\\/") == sdk_version, "wrong Windows SDK version")
    sdk = Path(env["WindowsSdkDir"])/"Include"/sdk_version
    vc = Path(env["VCToolsInstallDir"])/"include"
    targets = {**{n:dxil for n in ("compute_fixture_dxil.h","display_fixture_dxil.h")},
               **{n:vc for n in ("cstdint","vcruntime.h","yvals_core.h")},
               **{n:sdk/"um" for n in ("windows.h","d3d12.h")},
               **{n:sdk/"shared" for n in ("dxgi1_6.h","sdkddkver.h")}, "corecrt.h":sdk/"ucrt"}
    for n, owner in targets.items():
        first = next((p/n for p in [folder,*roots,*implicit] if (p/n).is_file()), None)
        require(first is not None and first.resolve() == (owner/n).resolve(), "shadowed or missing compiler input: "+n)


def verify_commands(stock_build, private_build, runtime):
    # Fresh Ninja configure on the same host and checkout. Shared input paths
    # and option order are literal, not silently mapped between toolchains.
    check_environment(private_build, os.environ)
    verify_stock_build(stock_build, runtime)
    ordinary = stock_build / "generated/nw08-authoring-runtime"
    private = private_build / "generated/nw154-object"
    a = db_command(stock_build, ordinary / "package_player.cpp")
    b = db_command(private_build, private / "package_player.cpp")
    require(normalize(a, stock_build, ordinary, "nw08_player_bootstrap")
            == normalize(b, private_build, private, "nw154_native_object"), "stock/observer compiler inputs differ")
    # Applies both during generation and immediately before every compile.
    verify_shader_directory(runtime)
    for args, folder in ((a, ordinary), (b, private)):
        include_origins(args, folder, runtime, os.environ)
    return ordinary, private, b


def admit_compile(actual, described, build, env):
    # Ninja may insert its dependency reporting switch between the recorded
    # arguments. No other actual argument, including argv[0], may change.
    require(bool(actual) and bool(described), "missing object compile command")
    def without_dep(seq):
        return [s for s in seq if s not in ("/showIncludes", "-showIncludes")]
    require(without_dep(actual) == without_dep(described) and
            len(actual)-len(without_dep(actual)) <= 1, "actual object compile argv differs")
    expected = Path(env["VCToolsInstallDir"])/"bin/Hostx64/x64/cl.exe"
    require(Path(actual[0]).is_absolute() and Path(actual[0]).resolve() == expected.resolve()
            and expected.is_file() and Path.cwd().resolve() == build.resolve(),
            "foreign compiler or object working directory")
    object_mode(actual)
    object_destination(actual, build)


def object_mode(actual):
    require(any(a in ("-c", "/c") for a in actual) and
            not any(a.lower() in ("-link", "/link", "-e", "/e", "-ep", "/ep", "-p", "/p") or
                    a.lower().startswith(("-zs", "/zs")) or a.startswith("@") for a in actual),
            "object compilation only; syntax/preprocess-only flags are forbidden")


def object_destination(actual, build):
    outputs = [a[3:] for a in actual if a.startswith(("-Fo", "/Fo"))]
    require(len(outputs) == 1 and bool(outputs[0]), "one canonical object output is required")
    named = build/outputs[0].replace("\\", "/")
    destination = named.parent.resolve()/named.name
    target = (build/"CMakeFiles/nw154_native_object.dir").resolve()
    require(target.is_relative_to(build.resolve()) and destination.is_relative_to(target) and
            destination.name == "package_player.cpp.obj", "foreign object output destination")
    try:
        existing = destination.lstat()
    except FileNotFoundError:
        existing = None
    require(existing is None or (stat.S_ISREG(existing.st_mode) and existing.st_nlink == 1 and
            not getattr(existing, "st_file_attributes", 0) & 0x400),
            "preexisting object output is not an ordinary single-link file")
    return destination


def invalidate_compile_receipt(build):
    # Called before every per-compile admission gate. A rejected attempted
    # replacement must not leave the previous success in the result location.
    (build/"nw154-object-compile.json").unlink(missing_ok=True)


def read_object_identity(path, build):
    require(path.exists(), "native object output missing after successful compiler exit")
    def fingerprint(info):
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size > 0 and
                not getattr(info, "st_file_attributes", 0) & 0x400,
                "native object output is not an ordinary nonempty single-link file")
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
    first = fingerprint(path.lstat())
    digest, size = sha256(), 0
    with path.open("rb") as stream:
        require(fingerprint(os.fstat(stream.fileno())) == first, "native object identity changed")
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
        require(fingerprint(os.fstat(stream.fileno())) == first, "native object changed while hashing")
    require(fingerprint(path.lstat()) == first and size == first[2], "native object identity changed")
    return {"path": path.relative_to(build.resolve()).as_posix(), "bytes": size,
            "sha256": digest.hexdigest()}


ACTIVE_SITES = ("init_dispatch", "init_history", "init_upload", "render", "output_copy")


def preprocessor_command(actual):
    """The admitted compiler/options/inputs, with only compile outputs removed.

    MSVC /EP expands the actual Windows TU without compiling or linking it.
    This additional inspection never substitutes for the original object call.
    """
    object_mode(actual)
    require(not any(a.startswith(("/Fp", "-Fp", "/Yu", "-Yu", "/Yc", "-Yc"))
                    for a in actual[1:]), "unadmitted preprocessing/PCH option")
    return [a for a in actual if a not in ("/c", "-c", "/showIncludes", "-showIncludes")
            and not a.startswith(("/Fo", "-Fo", "/Fd", "-Fd"))] + ["/EP"]


def verify_preprocessed(data):
    """Inspect compiler output, never a hand-written reachability substitute."""
    require(type(data) is bytes and b"\x00" not in data, "invalid preprocessor output")
    # All identifiers and guard strings are ASCII, independent of the active
    # Windows compiler's encoding for unrelated comments/source literals.
    text = re.sub(rb"\s+", b"", data)
    require(text.count(b"->ExecuteCommandLists(") == 5 and
            text.count(b"->Signal(") == 5, "active submission-site inventory differs")
    for role in ACTIVE_SITES:
        require(text.count(("d4tap::lifetime::Site::"+role+",next_fence_value_").encode()) == 1,
                "active ownership site missing or duplicated: "+role)
    require(text.count(b"nw154_owner_->signal(*state,frame,fence_value,true)") == 5 and
            text.count(b"nw154_owner_->signal(*state,frame,fence_value,false)") == 5,
            "active Signal guards differ")
    require(b"optional_init_not_admitted" not in text and
            b"state->deferred_readbacks.emplace_back(" not in text,
            "excluded optional/deferred operation remains active")
    start = text.find(b"ExitCodePackagePlayer::readbackDisplayOutput(")
    end = text.find(b"boolPackagePlayer::IsAuthoringRetainedResource(", start)
    require(start >= 0 and end > start and b"display_copy_not_admitted" in text[start:end] and
            b"->ExecuteCommandLists(" not in text[start:end] and b"->Map(" not in text[start:end],
            "display exclusion is not active")
    # The helper is the sole ordinary wait caller; every member call is the
    # checked wrapper after preprocessing. Count from the actual pinned TU.
    require(text.count(b"WaitForFenceValue(") == 1 and
            text.count(b"(WaitForFenceValue)(") == 1 and
            text.count(b"Nw154CheckedWait(nw154_owner_.get(),") == 10,
            "unwrapped or missing active native wait")
    require(text.count(b"nw154_wait_owner->observe_wait_start(fence,value,completed)") == 1 and
            b"if(result==ExitCode::DeviceRemoved)owner->real_removal();" in text,
            "original wait observation or typed-removal guard missing")
    require(b"teardown_before_any_platform_owner_release" in text and
            b"player_failure_before_arguments" in text and
            b"copy_failure_before_deferred_allocation" in text,
            "ownership failure boundary missing")
    return {"active_sites": list(ACTIVE_SITES), "excluded_sites":
            ["whole_ray", "inline_ray", "instance_copy", "display_copy"],
            "execute_calls": 5, "signal_calls": 5, "checked_member_waits": 10}


def compile_object(actual, private, build):
    # A prior success cannot describe an attempted replacement compile.
    invalidate_compile_receipt(build)
    require(sys.platform == "win32", "actual native compiler launch requires Windows")
    receipt = build/"nw154-object-compile.json"
    output = object_destination(actual, build)
    pp = preprocessor_command(actual)
    start = time.monotonic()
    result = subprocess.run(pp, shell=False, capture_output=True)
    (build/"nw154-preprocessed.cpp").write_bytes(result.stdout)
    (build/"nw154-preprocess.stderr").write_bytes(result.stderr)
    require(result.returncode == 0, "native preprocessing failed; object was not compiled")
    sites = verify_preprocessed(result.stdout)
    preprocessing_seconds = time.monotonic() - start
    # Remove any previous object immediately before the admitted compiler call,
    # including a stray output from preprocessing. Exit zero alone is no proof.
    output.unlink(missing_ok=True)
    start = time.monotonic()
    compiled = subprocess.run(actual, shell=False)
    object_seconds = time.monotonic() - start
    if compiled.returncode:
        return compiled.returncode
    observed = read_object_identity(output, build)
    # This is compilation evidence only. No acquisition, GPU execution,
    # observed lifetime, safe teardown or runnable containment is attested.
    record = {"schema": "nw154.n3l1.object-compile.v1", "kind": "compile_only",
              "source_sha256": {name:sha256((private/name).read_bytes()).hexdigest()
                                for name in (*PINS, "stage_tap.h")},
              "compiler_sha256": sha256(Path(actual[0]).read_bytes()).hexdigest(),
              "preprocess_argv": pp, "object_argv": actual,
              "preprocess_sha256": sha256(result.stdout).hexdigest(),
              "preprocess_seconds": preprocessing_seconds, "sites": sites,
              "object_exit": 0, "object": observed, "object_seconds": object_seconds}
    descriptor, temporary = tempfile.mkstemp(prefix="nw154-object-compile.", suffix=".tmp", dir=build)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(record, indent=2)+"\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, receipt)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return compiled.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("stock-build","private-build","runtime"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--compile", nargs=argparse.REMAINDER)
    opt = parser.parse_args()
    if opt.compile is not None:
        invalidate_compile_receipt(opt.private_build)
    require(opt.stock_build.resolve() != opt.private_build.resolve(), "use an isolated configure directory")
    ordinary, private, described = verify_commands(opt.stock_build, opt.private_build, opt.runtime)
    if opt.compile is None:
        generate(private, ordinary)
        return 0
    # This is the target's actual per-compile launcher, not a cached source
    # generation rule. Verify both inventories/bytes without altering them.
    generate(private, ordinary, check_only=True)
    admit_compile(opt.compile, described, opt.private_build, os.environ)
    return compile_object(opt.compile, private, opt.private_build)


if __name__ == "__main__":
    raise SystemExit(main())
