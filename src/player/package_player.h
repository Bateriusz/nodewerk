#pragma once

#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
#include "../../tools/ci/pr_focused/theta_stagec/capture_contract.h"
#endif

// Minimal package-driven Windows 11 x64 D3D12 player.
//
// Public lifetime:
//   initialize(package) -> renderAtTick(tick)* -> resize(...)? -> shutdown()
//
// Initialization instructions execute exactly once.  Frame instructions execute
// in their emitted order on every renderAtTick call.  The player owns a small
// bounded set of frames in flight; after initialization, rendering performs no
// engine-owned heap or descriptor allocation except explicit resize/recreation
// paths.

#include "capability_requirements.h"
#include "exit_codes.h"
#include "package/nwp_format.h"
#include "player_instrumentation.h"
#include "resource_plan.h"

#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF && \
    (!NW_PLAYER_DIAGNOSTICS || !defined(NW07_CAPTURE_CONTROLS) || !NW07_CAPTURE_CONTROLS || !NW_PACKAGE_AUDIO)
#error "Theta Stage C proof requires the ordinary development player with readback controls"
#endif

#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
#include "whole_film_dxr.h"
#endif
#include <array>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

namespace nw::player {

enum class PostSplitWitness {
    None, WarpPrimaryStrip, HardwareStagePrefix,
    WarpTapPrimary, HardwareTapPrimary, WarpTapProducer, HardwareTapProducer,
};

struct PlayerConfig {
    const char* window_title = "Nodewerk NW-04 Player";
    std::uint32_t width = 1280u;
    std::uint32_t height = 720u;
    // DXGI present sync interval.  Zero is uncapped and is the frozen NW-07
    // performance setting; one synchronizes presentation to the display.
    // Generated players set this from the frozen production/quality config.
    std::uint32_t present_sync_interval = 1u;
    // Small bounded ring.  The implementation clamps this to 1..3.
    std::uint32_t frames_in_flight = 2u;
    bool create_window = true;
    bool visible_window = true;
    void* presentation_window = nullptr; // Optional borrowed HWND owned by a sequence host.
    bool borderless_window = false;
    bool maximized_window = false;
    bool enable_validation = false;
    bool headless = false;
#if NW_PACKAGE_AUDIO
    // Explicit capability admission by an audio transport or offline reader.
    bool allow_audio_package = false;
#endif
    // Diagnostic/CI only: allow the Microsoft Basic Render Driver (WARP)
    // adapter for native lifecycle and D3D12-validation execution.  Hardware
    // qualification never sets this flag.
    bool allow_software_adapter = false;
#if NW_PACKAGE_AUDIO
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    // Headless WARP-only capability-fallback test, never a hardware sample.
    bool disable_whole_film_dxr_for_testing = false;
#endif
    // Opt-in headless diagnostic prefix. Leave all barriers and present-resource
    // bookkeeping in place while omitting later shader dispatches.
    std::uint32_t diagnostic_dispatch_cutoff = UINT32_MAX;
    bool diagnostic_software_adapter_only = false;
    // Opt-in native UHD Cube probe: the named primary records real
    // intersections into its existing UAVs; the spare shader shades those
    // records in a second dispatch. UINT32_MAX leaves the schedule untouched.
    std::uint32_t diagnostic_post_split_instruction = UINT32_MAX;
    // WARP executes only a primary strip with original 3840x2160 coordinates;
    // the hardware prefix always executes all native groups through its cutoff.
    static constexpr std::uint32_t post_primary_witness_group_rows = 16u;
    static constexpr std::uint32_t post_primary_tap_group_rows = 17u;
    PostSplitWitness diagnostic_post_split_witness = PostSplitWitness::None;
#endif
    // Diagnostic seam: force IDXGISwapChain3::Present to fail after the frame
    // command list has been submitted, exercising retirement-fence handling.
    bool simulate_presentation_failure = false;
    bool emit_benchmark_metrics = false;
    bool record_present_qpc = false; // Opt-in bracket of the real DXGI call, for process-bound ETW joins.
    // Separate synchronous GPU diagnostic; never used for normal playback.
    bool profile_gpu_stages = false;
    // Fixed-tick profiling keeps the full-render baseline. Explicit tick
    // sequences can opt into the ordinary playback reuse policy.
    bool profile_history_reuse = false;
    bool emit_readback_values = false;
    // Diagnostic/qualification seam: force the established non-aliased
    // committed realization even when the package has a proven alias plan.
    bool force_non_aliased_plan = false;
    bool wait_for_gpu_each_frame = false;
    // Generated manifests enable only the optional feature queries the linked
    // artifact actually requires.  The common artifact leaves these false so
    // unused OPTIONS1/OPTIONS4 queries are not part of its linked closure.
    bool query_optional_wave_ops = false;
    bool query_optional_int64_shader_ops = false;
    bool query_optional_fp16_shader_ops = false;
    // Zero means no explicit preflight memory budget.  A non-zero value is
    // checked after native allocation requirements are queried and before any
    // bulk resource creation.
    std::uint64_t memory_budget_bytes = 0u;
    // Zero means process every required 120 Hz History tick in the current
    // presentation frame.  A non-zero cap leaves outstanding ticks scheduled
    // and presents the last completed tick instead of dropping work.
    std::uint32_t history_work_cap = 0u;
};

// Tags for the two persistent, uncomposited RGB+depth sample buffers.
// Invalid is outside the validated uint32 film clock. No allocation, and
// no assumption that the last presented tick is the required predecessor.
struct SampledHistoryCache {
    enum class Reuse { Rebuild, Previous, Current };
    static constexpr std::uint64_t invalid = UINT64_MAX;
    std::uint64_t previous = invalid;
    std::uint64_t current = invalid;

    constexpr Reuse Select(std::uint64_t required) const noexcept {
        if (required == invalid) return Reuse::Rebuild;
        if (previous == required) return Reuse::Previous;
        if (current == required) return Reuse::Current;
        return Reuse::Rebuild;
    }
    constexpr void Commit(std::uint64_t predecessor, std::uint64_t rendered) noexcept {
        previous = predecessor;
        current = rendered;
    }
};

struct PlayerDiagnostic {
    std::string category;
    std::string code;
    std::string requirement;
    std::string required_value;
    std::string observed_value;
    std::string profile_id;
    std::string requirements_digest;
    std::string stage;
    std::string message;
};

struct PlayerAllocationStats {
    std::uint64_t engine_resource_bytes = 0u;
    // Cumulative bytes ever allocated for engine resources.  This intentionally
    // differs from engine_resource_bytes, which tracks live allocations and is
    // reduced when a resize/recreation path releases the old display texture.
    std::uint64_t engine_cumulative_resource_bytes = 0u;
    std::uint64_t engine_upload_bytes = 0u;
    std::uint64_t engine_descriptor_count = 0u;
    std::uint64_t engine_heap_count = 0u;
    std::uint64_t package_plan_bytes = 0u;
    std::uint64_t allocation_calls = 0u;
    std::uint64_t descriptor_allocation_calls = 0u;
    std::uint64_t resize_count = 0u;
    std::uint64_t upload_reuse_waits = 0u;
    std::uint64_t frames_rendered = 0u;
    std::uint64_t frames_presented = 0u;
    std::uint64_t present_qpc_before = 0, present_qpc_after = 0;
    std::uint64_t uav_barrier_count = 0u;
    std::uint64_t alias_barrier_count = 0u;
    std::uint64_t present_failure_retirements = 0u;
    bool post_initialization_allocation_violation = false;
};

#if NW_PACKAGE_AUDIO
// Measured native resources, never a copy of the requested PlayerConfig.
// A DXGI process budget/usage sample may be unavailable even on a real device.
struct NativePresentationSnapshot {
    std::uint64_t output_buffer_bytes = 0, display_width = 0, backbuffer_width = 0;
    std::uint32_t display_height = 0, backbuffer_height = 0, buffer_count = 0;
    std::uint32_t source_width = 0, source_height = 0;
    std::uint64_t local_usage = 0, local_budget = 0;
    bool local_memory_queried = false, software_adapter = false;
};
#endif

struct PlatformState;

class PackagePlayer {
public:
    PackagePlayer();
    explicit PackagePlayer(const PlayerConfig& config);
    ~PackagePlayer();

    PackagePlayer(const PackagePlayer&) = delete;
    PackagePlayer& operator=(const PackagePlayer&) = delete;

#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    // Borrowed authenticated plan. A rejected request is not silently downgraded.
    bool SetWholeFilmDxr(const WholeFilmDxrPlan& plan) noexcept;
    // Windows offline asset verifier: serialize the exact root without
    // opening a graphics device, window, GPU queue or acceleration build.
    static ExitCode VerifyWholeFilmDxrRoot(const package::Package& package);
    // Hosted WARP only: consume the exact first-frame timeout's existing
    // fence registration once. This never repairs that frame's exit status.
    bool ObserveNw23TimedOutWarpFrame();
    bool whole_film_dxr_active() const noexcept { return initialized_ && whole_dxr_ready_; }
    std::uint32_t whole_film_dxr_last_dispatch_count() const noexcept { return whole_dxr_count_; }
    std::span<const std::uint32_t> whole_film_dxr_last_shader_ids() const noexcept {
        return std::span<const std::uint32_t>(whole_dxr_dispatched_).first(whole_dxr_count_);
    }
#endif
    // Primary NW-04 interfaces.
    ExitCode initialize(const package::Package& package);
    ExitCode initialize(const std::uint8_t* package_bytes,
                        std::size_t size_bytes);
    ExitCode initializeFromFile(const char* package_path);
    ExitCode renderAtTick(std::uint64_t tick);
#if NW_PACKAGE_AUDIO
    void* playback_window_handle() const noexcept;
    bool queryNativePresentation(NativePresentationSnapshot& out) const noexcept;
#endif
    // Reads back the exact resource target of frame.present.  Diagnostic/
    // qualification only; returns the bytes written by the package shader.
    ExitCode readbackPresentedOutput(std::vector<std::uint8_t>* bytes);
#if NW_PACKAGE_AUDIO
    ExitCode readbackDiagnosticBuffer(std::uint32_t id, std::uint64_t offset,
                                      std::uint64_t length, std::vector<std::uint8_t>* bytes);
#endif
    // Reads back the player-owned R8G8B8A8 display texture after the offline
    // display pass has converted the package RGBA32F buffer.  This qualifies
    // the actual buffer -> texture presentation stage without changing the
    // established frame.present resource contract.
    ExitCode readbackDisplayOutput(std::vector<std::uint8_t>* bytes);
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
    ExitCode initializeThetaStageCWitness(int version, const std::uint8_t* bytes, std::size_t size);
    enum class RetainedAttachmentRole { Scene, Merged };
    ExitCode readbackRetainedAttachment(RetainedAttachmentRole role, std::vector<std::uint8_t>* bytes);
    ExitCode retireThetaStageCWitness();
#endif
    // Explicit transport seeks must not inherit the previous vendor frame.
    void resetReconstructionHistory() noexcept;
    ExitCode resize(std::uint32_t width, std::uint32_t height);
    ExitCode shutdown();

    // Uppercase aliases keep the C++ surface easy to discover next to the
    // lower-case contract names above.
    ExitCode Initialize(const package::Package& pkg) {
        return initialize(pkg);
    }
    ExitCode RenderAtTick(std::uint64_t tick) { return renderAtTick(tick); }
    ExitCode Resize(std::uint32_t width, std::uint32_t height) {
        return resize(width, height);
    }
    ExitCode Shutdown() { return shutdown(); }

    bool initialized() const noexcept { return initialized_; }
    std::uint32_t initialization_count() const noexcept {
        return initialization_count_;
    }
    std::uint64_t shutdown_count() const noexcept { return shutdown_count_; }
    std::uint64_t frames_rendered() const noexcept { return frames_rendered_; }
    std::uint64_t last_tick() const noexcept { return last_tick_; }
    std::uint64_t history_simulation_tick() const noexcept {
        return history_simulation_tick_;
    }
    std::uint64_t history_pending_ticks() const noexcept {
        return history_pending_ticks_;
    }
    std::uint64_t history_steps_executed() const noexcept {
        return history_steps_executed_;
    }
    std::uint64_t history_loop_resets() const noexcept {
        return history_loop_resets_;
    }
    std::uint32_t last_timeline_parameter_id() const noexcept {
        return timeline_parameter_id_;
    }
    std::uint64_t last_timeline_value() const noexcept {
        return timeline_tick_;
    }
    std::uint32_t present_resource_id() const noexcept {
        return present_resource_id_;
    }
    // Presentation source geometry resolved from the validated package.  The
    // optional vendor path reports the actual reconstructed image, not its
    // lower-resolution authored input. The explicit flag distinguishes
    // package-provided dimensions from the legacy
    // pixel-count inference used by older packages without geometry
    // parameters.
    std::uint32_t present_source_width() const noexcept {
        return present_source_width_;
    }
    std::uint32_t present_source_height() const noexcept {
        return present_source_height_;
    }
    bool present_source_geometry_explicit() const noexcept {
        return present_source_geometry_explicit_;
    }
    std::uint64_t frames_presented() const noexcept {
        return frames_presented_;
    }
    const std::array<std::uint32_t,
                     package::kMaxRootSignatureDwordCost>&
    last_root_constants() const noexcept {
        return last_root_constants_;
    }
    std::uint32_t last_root_constant_count() const noexcept {
        return last_root_constant_count_;
    }
    std::uint32_t width() const noexcept { return width_; }
    std::uint32_t height() const noexcept { return height_; }
    bool minimized() const noexcept { return minimized_; }
    bool window_closed() const noexcept { return window_closed_; }
    bool using_aliased_plan() const noexcept { return using_aliased_plan_; }
    bool validation_enabled() const noexcept {
        return config_.enable_validation;
    }

    const package::Package& package() const noexcept { return package_; }
    const ResourcePlan& resource_plan() const noexcept { return plan_; }
    const QueriedAdapterCapabilities& queried_capabilities() const noexcept {
        return capabilities_;
    }
    const PlayerAllocationStats& allocation_stats() const noexcept {
        return stats_;
    }
    const std::vector<PlayerDiagnostic>& diagnostics() const noexcept {
        return diagnostics_;
    }
    ExitCode last_exit_code() const noexcept { return last_exit_; }
    const std::vector<std::string>& last_frame_instruction_order() const noexcept {
        return last_frame_order_;
    }
    const std::string& package_sha256() const noexcept {
        return package_sha256_;
    }

    std::string diagnostics_json() const;
    int Report(bool force_diagnostic_output = false) const noexcept;
    // Compile-time specialization fingerprint used by generated NW-05 mains
    // to verify that the linked runtime implementations match the manifest.
    static std::uint32_t specialized_implementation_mask() noexcept;
    // True only when this player implementation was compiled for the frozen
    // embedded-package release branch.  Validation fixtures use it to prove
    // which frame-plan implementation they actually linked and executed.
    static bool compiled_with_frozen_specialization() noexcept;

    // Explicit test seams.  They never change runtime eligibility branches;
    // they replace the queried snapshot or allocator with a deterministic
    // host-side implementation.
    void SetQueriedCapabilitiesForTesting(
        const QueriedAdapterCapabilities& capabilities);
    void SetResourceAllocationQueryForTesting(
        ResourceAllocationQueryFn query, void* user_data);
    void SetForceDeviceRemovedForTesting(bool removed) noexcept;
    void SetForceRootSignatureCreationFailureForTesting(bool fail) noexcept;
    void SetForcePipelineCreationFailureForTesting(bool fail) noexcept;
    // Diagnostic-only seam that injects one tracked engine allocation into the
    // render path so the post-initialization allocation guard is exercised.
    void SetSimulatePostInitializationAllocationForTesting(bool allocate) noexcept;
    // Test seam that drives the real Win32 WM_SIZE/SW_MINIMIZE/SW_RESTORE
    // transitions on Windows; host simulation simply flips the tracked state.
    bool SetWindowMinimizedForTesting(bool minimized) noexcept;
    // Host-simulation planner checks.  They exercise the exact frame-plan
    // validation and timeline constant application without a GPU.
    bool BuildFramePlanForTesting(const package::Package& pkg);
    bool ApplyFramePlanForTesting(std::uint64_t tick);

    std::uint64_t upload_reuse_waits() const noexcept {
        return stats_.upload_reuse_waits;
    }

#if NW_PLAYER_DIAGNOSTICS
    void SetCaptureHook(CaptureHook hook, void* user_data) noexcept;
    const PlayerInstrumentation& instrumentation() const noexcept {
        return instrumentation_;
    }
#endif

private:
    ExitCode Fail(ExitCode code,
                  const char* category,
                  const char* diagnostic_code,
                  const char* requirement,
                  const std::string& required_value,
                  const std::string& observed_value,
                  const char* stage,
                  const std::string& message);
    ExitCode FailEvaluation(const PackageCapabilityEvaluation& evaluation,
                            const char* stage);
    ExitCode FailPlan(const ResourcePlanResult& plan_result);
    void AddFailureDiagnostics(
        const std::vector<CapabilityRequirementFailure>& failures,
        const char* category,
        const char* stage);
    void NoteEngineAllocation(std::uint64_t bytes,
                              std::uint64_t bytes_upload,
                              bool descriptor,
                              bool heap,
                              bool explicit_path);
    void RemoveEngineResourceAllocation(std::uint64_t bytes) noexcept;
    bool BuildFrameInstructionPlan();
    ExitCode RunInitializationInstructions();
    ExitCode ExecuteFrameInstructions(std::uint64_t tick);
    ExitCode ReadbackOutputBuffer(std::uint32_t resource_id, std::uint64_t offset,
                                  std::uint64_t length, std::vector<std::uint8_t>* bytes);
    std::uint64_t EffectiveTimelineTick(std::uint64_t tick) const noexcept;
    struct FrameSelection {
        std::size_t first = 0u, count = 0u;
        std::uint64_t tick = 0u;
        std::uint32_t global_clock_op = UINT32_MAX;
        bool composed = false;
    };
    bool SelectFrameRange(std::uint64_t tick, FrameSelection& selection);
    ExitCode OpenDeviceAndWindow();
    ExitCode CreateSwapChainAndFrames();
    ExitCode RecreateRenderTargets();
    void ReleasePlatform() noexcept;
    ExitCode WaitForAllFrames(const char* stage);
    bool CheckDeviceRemoved(const char* stage);
    bool CheckD3D12Validation(const char* stage);
    ExitCode CheckMemoryBudget(const char* stage);

#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
    bool BindWholeFilmDxrOps();
    WholeFilmDxrPlan whole_dxr_plan_{};
    bool whole_dxr_requested_=false, whole_dxr_valid_=false, whole_dxr_ready_=false;
    std::array<std::uint32_t,2> whole_dxr_dispatched_{};
    std::uint32_t whole_dxr_count_=0;
#endif
    PlayerConfig config_{};
    ExitCode last_exit_ = ExitCode::Success;
    std::vector<PlayerDiagnostic> diagnostics_;
    package::Package package_{};
    std::string package_sha256_;
    QueriedAdapterCapabilities capabilities_{};
    bool capabilities_overridden_ = false;
    ResourcePlan plan_{};
    PlayerAllocationStats stats_{};
    std::uint32_t frames_in_flight_ = 2u;
    std::uint32_t initialization_count_ = 0u;
    std::uint64_t shutdown_count_ = 0u;
    std::uint64_t frames_rendered_ = 0u;
    std::uint64_t frames_presented_ = 0u;
    std::uint64_t last_tick_ = 0u;
    std::uint64_t timeline_duration_ticks_ = 0u;
    std::uint64_t next_fence_value_ = 1u;
    std::uint32_t width_ = 1280u;
    std::uint32_t height_ = 720u;
    bool initialized_ = false;
    bool minimized_ = false;
    bool suspended_ = false;
    bool window_closed_ = false;
    bool resize_in_progress_ = false;
    bool shutting_down_ = false;
#if defined(NW_THETA_STAGEC_PROOF) && NW_THETA_STAGEC_PROOF
    theta_stagec_proof::CleanupGate theta_stagec_cleanup_;
    ExitCode InitializePackage(const package::Package& package, const theta_stagec_proof::OperandIdentity* bound_operand);
    ExitCode ReadbackRgba8ForThetaProof(const RetainedAttachmentRole* role, std::vector<std::uint8_t>* bytes);
    [[noreturn]] void ThetaStageCQuarantine(const char* operation, ExitCode code,
                                            const PlayerDiagnostic* diagnostic = nullptr) const noexcept;
#endif
    bool force_device_removed_ = false;
    bool force_root_signature_creation_failure_ = false;
    bool force_pipeline_creation_failure_ = false;
    bool simulate_post_initialization_allocation_ = false;
    bool using_aliased_plan_ = false;
    std::uint32_t timeline_parameter_id_ = 0u;
    std::uint64_t timeline_tick_ = 0u;
    bool timeline_override_active_ = false;
    // Resolved from the validated frame.present operand during planning.
    std::uint32_t present_resource_id_ = 0u;
    std::uint32_t present_source_width_ = 0u;
    std::uint32_t present_source_height_ = 0u;
    bool present_source_geometry_explicit_ = false;
    std::array<std::uint32_t, package::kMaxRootSignatureDwordCost>
        last_root_constants_{};
    std::uint32_t last_root_constant_count_ = 0u;

    ResourceAllocationQueryFn allocation_query_ = nullptr;
    void* allocation_user_data_ = nullptr;

    struct FrameOp {
        enum class Type : std::uint8_t {
            SetRootSignature,
            SetRootConstants,
            SetDescriptorTable,
            SetGraphicsRootSignature,
            SetGraphicsRootConstants,
            SetGraphicsDescriptorTable,
            SetGraphicsPipeline,
            SetRenderTargets,
            Barrier,
            Dispatch,
            SimulationStep,
            ExecuteIndirect,
            Draw,
            CopyBuffer,
            SetTimeline,
            Present,
            SetIndexedMesh,
            SetViewportScissor,
        };

        Type type = Type::Present;
        std::string opcode;
        std::uint32_t root_parameter = 0u;
        std::uint32_t resource_a = 0u;
        std::uint32_t resource_b = 0u;
        std::uint32_t color_resource = 0u;
        std::uint32_t depth_resource = 0u;
        std::uint32_t viewport_x = 0u;
        std::uint32_t viewport_y = 0u;
        std::uint32_t viewport_width = 0u;
        std::uint32_t viewport_height = 0u;
        // Resources bound through all active descriptor-table root parameters
        // at this instruction. The bounded snapshot is built once during
        // planning so dispatch transitions never touch inactive aliases.
        std::uint32_t descriptor_resource = 0u;
        std::array<std::uint32_t, package::kMaxRootSignatureDwordCost>
            descriptor_resources{};
        std::uint32_t descriptor_resource_count = 0u;
        std::array<bool, package::kMaxRootSignatureDwordCost>
            descriptor_resource_is_srv{};
#if defined(NW23_WHOLE_FILM_DXR) && NW23_WHOLE_FILM_DXR
        std::uint32_t dxr_cue = UINT32_MAX;
#endif
        std::uint32_t shader_id = 0u;
        std::uint32_t history_state_id = 0u;
        std::uint32_t group_x = 1u;
        std::uint32_t group_y = 1u;
        std::uint32_t group_z = 1u;
        std::uint32_t parameter_id = 0u;
        std::uint32_t barrier_state = 0u;
        std::uint32_t constant_count = 0u;
        std::int32_t time_byte_offset = -1;
        std::int32_t simulation_tick_byte_offset = -1;
        std::uint8_t time_tick_kind = 0u;
        std::uint64_t byte_count = 0u;
        std::uint64_t tick_value = 0u;
        std::uint32_t max_draw_count = 1u;
        // IA resources proved by the typed raster row for this indirect draw.
        std::uint32_t draw_vertices = 0u;
        std::uint32_t draw_indices = 0u;
        bool descriptor_is_srv = false;
        std::string heap_name;
        std::array<std::uint32_t, package::kMaxRootSignatureDwordCost>
            constants{};
        // Per-parameter placement inside this root-constant block.  Populated
        // once while the frame plan is built so frame.set_timeline can update
        // the selected parameter without allocating or re-planning.
        std::array<std::uint32_t, package::kMaxRootSignatureDwordCost>
            parameter_ids{};
        std::array<std::int32_t, package::kMaxRootSignatureDwordCost>
            parameter_offsets{};
        std::array<std::uint8_t, package::kMaxRootSignatureDwordCost>
            parameter_tick_kinds{};
        std::array<std::uint32_t, package::kMaxRootSignatureDwordCost>
            parameter_sizes{};
        std::uint32_t parameter_count = 0u;
        std::uint32_t instruction_index = 0u;
    };
    std::vector<FrameOp> frame_ops_;
    std::vector<std::string> last_frame_order_;
    std::uint32_t history_work_cap_ = 0u;
    std::uint64_t history_loop_ticks_ = 0u;
    std::uint64_t history_simulation_tick_ = 0u;
    std::uint64_t history_pending_ticks_ = 0u;
    std::uint64_t history_steps_executed_ = 0u;
    std::uint64_t history_loop_resets_ = 0u;
    bool sampled_history_reuse_enabled_ = false;
    SampledHistoryCache sampled_history_cache_{};
    std::unique_ptr<PlatformState> platform_;

#if NW_PLAYER_DIAGNOSTICS
    PlayerInstrumentation instrumentation_{};
#endif
};

} // namespace nw::player
