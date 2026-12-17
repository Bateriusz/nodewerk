// NW-08 optional native authoring preview host.
//
// This executable is part of the ``nodewerk-studio`` authoring product only.
// It drives the NW-04 ``PackagePlayer`` runtime core plus the NW-08
// build-tree-only authoring hot-reload overlay at an absolute tick, with
// optional diagnostic readback through the existing
// capture-control seam.  It is never linked into ``nodewerk-player`` and never
// part of the release dependency closure.
//
// Two execution modes are supported:
//
//   * one-shot (default): initialize, render one tick, read back, shut down.
//   * ``--session``: initialize once and keep the same D3D12 device alive while
//     a line protocol on stdin drives additional ticks.  This is the authoring
//     runtime session the Python preview pipeline keeps alive so repeated
//     timeline scrubs reuse the device and its submitted-work retirement
//     fences instead of recreating the whole device for every frame.
//
// The host reports the *actual* selected adapter identity (vendor/device and
// driver) queried from the D3D12 device, measured instrumentation timings when
// the diagnostic profile provides them, and whether shutdown observed the
// complete retirement of all submitted GPU work.  It never reports marketing
// names as identity and never fabricates timing values.

#include "package_player.h"
#include "audio/wasapi_output.h"

#include <cerrno>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iterator>
#include <string>
#include <utility>
#include <vector>

#if defined(_WIN32)
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <sys/stat.h>
#include <sys/types.h>
#endif

namespace {

struct Options {
    std::string package_path;
    std::uint64_t tick = 0u;
    std::uint32_t width = 1920u;
    std::uint32_t height = 1080u;
    bool headless = true;
    bool session = false;
    bool allow_software_adapter = false;
    bool software_adapter_only = false;
    bool validation = false;
    bool profile_gpu_stages = false;
    bool observe_native_failure = false;
    bool observe_retained_geometry = false;
    std::string typed_retained_init_sha256;
    bool typed_retained_byte_control = false;
    std::uint32_t offline_frame_wait_ms = 0u; // Omitted: original policy and statistics.
    std::string capture_dir;
    std::string stats_path;
    std::uint64_t memory_budget_bytes = 0u;
};

void Usage() {
    std::fprintf(
        stderr,
        "usage: nodewerk-studio-preview --package <nwp> [--tick N] "
        "[--width N] [--height N] [--capture-dir DIR] "
        "[--memory-budget N] [--stats-json PATH] [--session] "
        "[--allow-software-adapter] [--validation] [--visible] [--profile-gpu-stages] [--observe-native-failure] "
        "[--offline-frame-wait-ms 1..360000] [--observe-retained-geometry] [--software-adapter-only] "
        "[--observe-typed-retained-init SHA256] [--typed-retained-byte-control]\n");
}

bool ParseU64(const char* text, std::uint64_t* value) {
    if (text == nullptr || *text == '\0') {
        return false;
    }
    std::uint64_t result = 0u;
    for (const char* cursor = text; *cursor != '\0'; ++cursor) {
        if (*cursor < '0' || *cursor > '9') {
            return false;
        }
        const auto digit = static_cast<std::uint64_t>(*cursor - '0');
        if (result > (UINT64_MAX - digit) / 10u) return false;
        result = result * 10u + digit;
    }
    *value = result;
    return true;
}

bool ParseArgs(int argc, char** argv, Options* options) {
    for (int i = 1; i < argc; ++i) {
        const std::string arg = argv[i];
        auto next = [&](const char** value) -> bool {
            if (i + 1 >= argc) {
                return false;
            }
            *value = argv[++i];
            return true;
        };
        const char* value = nullptr;
        if (arg == "--package" && next(&value)) {
            options->package_path = value;
        } else if (arg == "--capture-dir" && next(&value)) {
            options->capture_dir = value;
        } else if (arg == "--stats-json" && next(&value)) {
            options->stats_path = value;
        } else if (arg == "--memory-budget" && next(&value)) {
            if (!ParseU64(value, &options->memory_budget_bytes)) {
                return false;
            }
        } else if (arg == "--tick" && next(&value)) {
            if (!ParseU64(value, &options->tick)) {
                return false;
            }
        } else if (arg == "--width" && next(&value)) {
            options->width = static_cast<std::uint32_t>(std::strtoul(value, nullptr, 10));
        } else if (arg == "--height" && next(&value)) {
            options->height = static_cast<std::uint32_t>(std::strtoul(value, nullptr, 10));
        } else if (arg == "--visible") {
            options->headless = false;
        } else if (arg == "--session") {
            options->session = true;
        } else if (arg == "--allow-software-adapter") {
            options->allow_software_adapter = true;
        } else if (arg == "--software-adapter-only") {
            options->software_adapter_only = true;
        } else if (arg == "--validation") {
            options->validation = true;
        } else if (arg == "--profile-gpu-stages") {
            options->profile_gpu_stages = true;
        } else if (arg == "--observe-native-failure") {
            options->observe_native_failure = true;
        } else if (arg == "--typed-retained-byte-control") {
            if (options->typed_retained_byte_control) return false;
            options->typed_retained_byte_control = true;
        } else if (arg == "--observe-typed-retained-init" && next(&value)) {
            if (!options->typed_retained_init_sha256.empty()) return false;
            options->typed_retained_init_sha256 = value;
            if (options->typed_retained_init_sha256.size() != 64u ||
                options->typed_retained_init_sha256.find_first_not_of("0123456789abcdef") !=
                    std::string::npos) return false;
        } else if (arg == "--observe-retained-geometry") {
            options->observe_retained_geometry = true;
        } else if (arg == "--offline-frame-wait-ms" && next(&value)) {
            std::uint64_t parsed = 0u;
            if (options->offline_frame_wait_ms != 0u || !ParseU64(value, &parsed) ||
                parsed == 0u || parsed > 360000u) return false;
            options->offline_frame_wait_ms = static_cast<std::uint32_t>(parsed);
        } else {
            return false;
        }
    }
    if (!options->typed_retained_init_sha256.empty()) {
        return !options->package_path.empty() && options->headless && !options->session &&
            options->validation && options->allow_software_adapter && !options->software_adapter_only &&
            options->width == 64u && options->height == 64u && options->tick == 0u &&
            !options->capture_dir.empty() && options->stats_path.empty() &&
            !options->observe_retained_geometry && !options->profile_gpu_stages &&
            !options->observe_native_failure && options->offline_frame_wait_ms == 0u &&
            options->memory_budget_bytes == 128u * 1024u * 1024u;
    }
    return !options->typed_retained_byte_control && !options->package_path.empty() &&
           (options->headless || (!options->profile_gpu_stages && !options->observe_native_failure)) &&
           (options->offline_frame_wait_ms == 0u ||
            (options->headless && options->session && !options->capture_dir.empty())) &&
           (!options->software_adapter_only ||
            (options->headless && options->session && options->validation && options->allow_software_adapter &&
             !options->capture_dir.empty() && !options->stats_path.empty())) &&
           (!options->observe_retained_geometry ||
            (options->headless && options->session && options->validation &&
             options->allow_software_adapter && options->width == 48u && options->height == 27u &&
             options->tick == 0u && !options->capture_dir.empty() && !options->stats_path.empty() &&
             !options->profile_gpu_stages && !options->observe_native_failure &&
             options->offline_frame_wait_ms == 0u));
}

void AppendJsonEscaped(std::string* out, const std::string& value) {
    out->push_back('"');
    for (char character : value) {
        switch (character) {
            case '"': out->append("\\\""); break;
            case '\\': out->append("\\\\"); break;
            case '\n': out->append("\\n"); break;
            case '\r': out->append("\\r"); break;
            case '\t': out->append("\\t"); break;
            default:
                if (static_cast<unsigned char>(character) < 0x20u) {
                    char buffer[8]{};
                    std::snprintf(buffer, sizeof(buffer), "\\u%04x",
                                  static_cast<unsigned>(character));
                    out->append(buffer);
                } else {
                    out->push_back(character);
                }
                break;
        }
    }
    out->push_back('"');
}

bool WriteReadback(const std::string& path, const std::vector<std::uint8_t>& bytes) {
    std::FILE* file = std::fopen(path.c_str(), "wb");
    if (file == nullptr) {
        return false;
    }
    const std::size_t written =
        std::fwrite(bytes.data(), 1u, bytes.size(), file);
    const int closed = std::fclose(file);
    return written == bytes.size() && closed == 0;
}

struct TimingSnapshot {
    bool cpu_available = false;
    bool gpu_available = false;
    double cpu_submit_ms = 0.0;
    double gpu_ms = 0.0;
    std::string instructions_json;
    std::string pass_timings_json;
};

TimingSnapshot CaptureTimings(const nw::player::PackagePlayer& player) {
    TimingSnapshot timing{};
#if NW_PLAYER_DIAGNOSTICS
    const nw::player::PlayerTiming& measured = player.instrumentation().timing();
    timing.cpu_available = measured.cpu_available;
    timing.gpu_available = measured.gpu_available;
    timing.cpu_submit_ms = measured.cpu_submit_ms;
    timing.gpu_ms = measured.gpu_ms;
#else
    (void)player;
#endif
    timing.instructions_json = "[";
    const std::vector<std::string>& order = player.last_frame_instruction_order();
    for (std::size_t index = 0u; index < order.size(); ++index) {
        if (index != 0u) {
            timing.instructions_json.append(",");
        }
        AppendJsonEscaped(&timing.instructions_json, order[index]);
    }
    timing.instructions_json.append("]");
    timing.pass_timings_json = "[";
    const auto& pass_timings = player.authoring_pass_timings();
    for (std::size_t index = 0u; index < pass_timings.size(); ++index) {
        if (index != 0u) {
            timing.pass_timings_json.append(",");
        }
        timing.pass_timings_json.append("{\"name\":");
        AppendJsonEscaped(&timing.pass_timings_json, pass_timings[index].name);
        char milliseconds[64]{};
        std::snprintf(milliseconds, sizeof(milliseconds), "%.6f",
                      pass_timings[index].milliseconds);
        timing.pass_timings_json.append(",\"milliseconds\":");
        timing.pass_timings_json.append(milliseconds);
        timing.pass_timings_json.append("}");
    }
    timing.pass_timings_json.append("]");
    return timing;
}

bool WriteStats(const Options& options, const nw::player::PackagePlayer& player,
                const nw::player::PlayerAllocationStats& peak_stats,
                bool using_aliased_plan, std::uint32_t width,
                std::uint32_t height, bool fence_retired,
                std::uint64_t session_renders,
                const TimingSnapshot& timing,
                const nw::player::QueriedAdapterCapabilities* adapter_override =
                    nullptr,
                const nw::player::AuthoringAdapterIdentity* identity_override =
                    nullptr,
                const nw::player::AuthoringReloadResult* reload_override =
                    nullptr) {
    if (options.stats_path.empty()) {
        return true;
    }
    const nw::player::PlayerAllocationStats& stats = player.allocation_stats();
    const nw::player::QueriedAdapterCapabilities adapter =
        adapter_override != nullptr ? *adapter_override
                                    : player.queried_capabilities();
    const nw::player::AuthoringAdapterIdentity identity =
        identity_override != nullptr ? *identity_override
                                     : player.authoringAdapterIdentity();
    const nw::player::AuthoringReloadResult reload =
        reload_override != nullptr ? *reload_override
                                   : player.authoring_reload_stats();
    std::string driver_version;
    AppendJsonEscaped(&driver_version, adapter.driver_version);
    std::FILE* file = std::fopen(options.stats_path.c_str(), "wb");
    if (file == nullptr) {
        return false;
    }
    char offline_wait[80]{};
    if (options.offline_frame_wait_ms != 0u) {
        std::snprintf(offline_wait, sizeof(offline_wait), ",\"offline_frame_wait_ms\":%u",
                      player.offlineFrameWaitMs());
    }
    const int written = std::fprintf(
        file,
        "{\"engine_resource_bytes\":%llu,\"peak_engine_resource_bytes\":%llu,"
        "\"engine_cumulative_resource_bytes\":%llu,"
        "\"engine_upload_bytes\":%llu,\"engine_descriptor_count\":%llu,"
        "\"engine_heap_count\":%llu,\"package_plan_bytes\":%llu,"
        "\"allocation_calls\":%llu,\"frames_rendered\":%llu,"
        "\"frames_presented\":%llu,\"using_aliased_plan\":%s,"
        "\"width\":%u,\"height\":%u,\"post_initialization_allocation_violation\":%s,"
        "\"fence_retired\":%s,\"session_renders\":%llu,"
        "\"adapter_vendor_id\":%u,\"adapter_device_id\":%u,"
        "\"adapter_subsystem_id\":%u,\"adapter_luid_low\":%u,"
        "\"adapter_luid_high\":%d,\"adapter_is_software\":%s,"
        "\"adapter_identity_queried\":%s,\"driver_version\":%s,"
        "\"windows_build_number\":%u,"
        "\"runtime_cpu_submit_ms\":%.6f,\"runtime_cpu_available\":%s,"
        "\"runtime_gpu_ms\":%.6f,\"runtime_gpu_available\":%s,"
        "\"frame_instructions\":%s,\"runtime_pass_timings\":%s,"
        "\"authoring_reused_resources\":%u,"
        "\"authoring_recreated_resources\":%u,"
        "\"authoring_reused_root_signatures\":%u,"
        "\"authoring_recreated_root_signatures\":%u,"
        "\"authoring_reused_pipelines\":%u,"
        "\"authoring_recreated_pipelines\":%u,"
        "\"authoring_executed_init_dispatches\":%u,"
        "\"authoring_skipped_init_dispatches\":%u,"
        "\"package_sha256\":\"%s\"%s}\n",
        static_cast<unsigned long long>(stats.engine_resource_bytes),
        static_cast<unsigned long long>(peak_stats.engine_resource_bytes),
        static_cast<unsigned long long>(stats.engine_cumulative_resource_bytes),
        static_cast<unsigned long long>(stats.engine_upload_bytes),
        static_cast<unsigned long long>(stats.engine_descriptor_count),
        static_cast<unsigned long long>(stats.engine_heap_count),
        static_cast<unsigned long long>(stats.package_plan_bytes),
        static_cast<unsigned long long>(stats.allocation_calls),
        static_cast<unsigned long long>(stats.frames_rendered),
        static_cast<unsigned long long>(stats.frames_presented),
        using_aliased_plan ? "true" : "false",
        width,
        height,
        stats.post_initialization_allocation_violation ? "true" : "false",
        fence_retired ? "true" : "false",
        static_cast<unsigned long long>(session_renders),
        identity.vendor_id,
        identity.device_id,
        identity.subsystem_id,
        identity.luid_low,
        identity.luid_high,
        identity.software ? "true" : "false",
        identity.available ? "true" : "false",
        driver_version.c_str(),
        adapter.windows_build_number,
        timing.cpu_submit_ms,
        timing.cpu_available ? "true" : "false",
        timing.gpu_ms,
        timing.gpu_available ? "true" : "false",
        timing.instructions_json.c_str(),
        timing.pass_timings_json.c_str(),
        reload.reused_resources,
        reload.recreated_resources,
        reload.reused_root_signatures,
        reload.recreated_root_signatures,
        reload.reused_pipelines,
        reload.recreated_pipelines,
        reload.executed_init_dispatches,
        reload.skipped_init_dispatches,
        player.package_sha256().c_str(), offline_wait);
    std::fclose(file);
    return written > 0;
}

bool EnsureDirectory(const std::string& path) {
    if (path.empty()) {
        return true;
    }
#if defined(_WIN32)
    std::string current;
    current.reserve(path.size());
    for (std::size_t index = 0u; index < path.size(); ++index) {
        const char character = path[index];
        current.push_back(character);
        const bool separator = character == '/' || character == '\\';
        const bool last = index + 1u == path.size();
        if ((separator || last) && current.size() > 1u) {
            if (current.back() != ':' ) {
                CreateDirectoryA(current.c_str(), nullptr);
            }
        }
    }
    const DWORD attributes = GetFileAttributesA(path.c_str());
    return attributes != INVALID_FILE_ATTRIBUTES &&
           (attributes & FILE_ATTRIBUTE_DIRECTORY) != 0u;
#else
    return ::mkdir(path.c_str(), 0777) == 0 || errno == EEXIST;
#endif
}

std::string ParentDirectory(const std::string& path) {
    const std::size_t separator = path.find_last_of("/\\");
    if (separator == std::string::npos) {
        return std::string();
    }
    return path.substr(0u, separator);
}

bool CaptureFrame(nw::player::PackagePlayer* player,
                  const std::string& capture_dir, std::uint64_t tick) {
    if (capture_dir.empty()) {
        return true;
    }
    if (!EnsureDirectory(capture_dir)) {
        return false;
    }
    std::vector<std::uint8_t> bytes;
    if (player->readbackPresentedOutput(&bytes) != nw::player::ExitCode::Success) {
        (void)player->Report(true);
        return false;
    }
    const std::string path = capture_dir + "/tick_" +
                             std::to_string(tick) + ".rgba32f";
    return WriteReadback(path, bytes);
}

int DeviceRemovedExitCode() {
    return static_cast<int>(nw::player::ExitCode::DeviceRemoved);
}

bool IsDeviceRemoved(int exit_code) {
    return exit_code == DeviceRemovedExitCode();
}

void EmitReady(const nw::player::PackagePlayer& player) {
    const nw::player::QueriedAdapterCapabilities& adapter =
        player.queried_capabilities();
    const nw::player::AuthoringAdapterIdentity identity =
        player.authoringAdapterIdentity();
    std::string driver_version;
    AppendJsonEscaped(&driver_version, adapter.driver_version);
    std::printf(
        "{\"event\":\"ready\",\"adapter_vendor_id\":%u,"
        "\"adapter_device_id\":%u,\"adapter_subsystem_id\":%u,"
        "\"adapter_luid_low\":%u,\"adapter_luid_high\":%d,"
        "\"adapter_is_software\":%s,\"adapter_identity_queried\":%s,"
        "\"driver_version\":%s,\"windows_build_number\":%u,"
        "\"package_sha256\":\"%s\"}\n",
        identity.vendor_id, identity.device_id, identity.subsystem_id,
        identity.luid_low, identity.luid_high,
        identity.software ? "true" : "false",
        identity.available ? "true" : "false", driver_version.c_str(),
        adapter.windows_build_number, player.package_sha256().c_str());
    std::fflush(stdout);
}

using RetainedRole = nw::player::PackagePlayer::RetainedObservationRole;

bool CaptureRetainedRole(nw::player::PackagePlayer* player, RetainedRole role,
                         const std::string& path) {
    std::vector<std::uint8_t> bytes;
    return player->readbackRetainedObservation(role, &bytes) == nw::player::ExitCode::Success &&
        WriteReadback(path, bytes);
}

bool CaptureRetainedInit(nw::player::PackagePlayer* player, const std::string& directory) {
    constexpr const char* names[] = {
        "producer_0_vertices.bin", "producer_0_indices.bin",
        "producer_1_vertices.bin", "producer_1_indices.bin",
        "receiver_vertices.bin", "receiver_indices.bin", "attributes.bin",
    };
    for (std::size_t i = 0u; i < std::size(names); ++i) {
        if (!CaptureRetainedRole(player, static_cast<RetainedRole>(i), directory + "/" + names[i])) {
            std::fprintf(stderr, "retained INIT readback failed for %s\n", names[i]);
            return false;
        }
    }
    return true;
}

#if defined(_WIN32)
// These files live under an exact selector-owned private directory. Do not
// follow reparse objects, reopen the NWP, write through an existing output,
// or admit bytes above the small witness bound.
bool ReadTypedInitPackage(const std::string& path, const std::string& expected,
                          std::vector<std::uint8_t>* bytes) {
    HANDLE file = CreateFileA(path.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING,
                              FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
    if (file == INVALID_HANDLE_VALUE) return false;
    BY_HANDLE_FILE_INFORMATION info{};
    LARGE_INTEGER length{};
    bool ok = GetFileType(file) == FILE_TYPE_DISK && GetFileInformationByHandle(file, &info) &&
        !(info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) &&
        GetFileSizeEx(file, &length) && length.QuadPart > 0 && length.QuadPart <= 2 * 1024 * 1024;
    if (ok) {
        const auto size = static_cast<DWORD>(length.QuadPart);
        bytes->resize(size);
        DWORD read = 0u, trailing = 0u;
        std::uint8_t extra = 0u;
        ok = ReadFile(file, bytes->data(), size, &read, nullptr) && read == size &&
            ReadFile(file, &extra, 1u, &trailing, nullptr) && trailing == 0u &&
            nw::package::Sha256Hex(bytes->data(), bytes->size()) == expected;
    }
    return CloseHandle(file) && ok;
}

// Wire names are closed and covered by the source-bound Focused parser test.
enum class TypedInitStage {
    ByteAdmission, ByteControl, Initialize, Adapter, VertexRead, IndexRead,
    FrameCount, Shutdown, VertexWrite, IndexWrite,
};
constexpr const char* kTypedInitStages[] = {
    "byte-admission", "byte-control", "initialize", "adapter", "vertices-readback",
    "indices-readback", "frame-count", "shutdown", "vertices-write", "indices-write",
};
constexpr const char* kTypedInitDiagnosticCodes[] = {
    "typed_retained_init_contract", "package_load", "package_decode_limit", "package_header_magic",
    "package_release_flag_required", "memory_budget_exceeded", "compute_pso_failed", "device_unavailable",
    "d3d12_validation_error", "device_removed", "queue_signal_failed", "fence_wait_failed",
    "upload_resource_missing", "invalid_immutable_payload", "init_dispatch_unavailable",
    "readback_buffer_missing", "readback_before_initialize", "readback_platform_unavailable",
    "readback_source_missing", "readback_allocation_query_failed", "memory_budget_allocation_query_failed",
    "readback_allocation_failed", "readback_command_list_unavailable", "readback_reset_failed",
    "readback_close_failed", "readback_signal_failed", "readback_map_failed",
    "capture-file-create", "capture-file-write", "capture-file-close", "none",
};

struct TypedInitFailure {
    TypedInitStage stage = TypedInitStage::ByteAdmission;
    bool emitted = false;

    void Emit(const char* diagnostic = nullptr) noexcept {
        if (emitted) return;
        emitted = true;
        const char* safe = "none";
        if (diagnostic != nullptr) {
            for (const char* code : kTypedInitDiagnosticCodes) {
                if (std::strcmp(diagnostic, code) == 0) {
                    safe = code;
                    break;
                }
            }
        }
        std::fprintf(stderr, "NW299_TYPED_INIT_FAILURE=%s:%s\n",
                     kTypedInitStages[static_cast<std::size_t>(stage)], safe);
        std::fflush(stderr);
    }

    static void PlayerFailure(void* context, const char* code) noexcept {
        static_cast<TypedInitFailure*>(context)->Emit(code);
    }
};

bool WriteTypedInitBuffer(const std::string& path, const std::vector<std::uint8_t>& bytes,
                          TypedInitFailure* failure = nullptr) {
    HANDLE file = CreateFileA(path.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_NEW,
                              FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
    if (file == INVALID_HANDLE_VALUE) {
        if (failure != nullptr) failure->Emit("capture-file-create");
        return false;
    }
    DWORD written = 0u;
    const auto count = static_cast<DWORD>(bytes.size());
    const bool ok = WriteFile(file, bytes.data(), count, &written, nullptr) && written == count;
    if (!ok && failure != nullptr) failure->Emit("capture-file-write");
    const bool closed = CloseHandle(file) != 0;
    if (!closed && failure != nullptr) failure->Emit("capture-file-close");
    return ok && closed;
}

template <typename Initialize>
bool WithTypedInitPackage(const std::string& path, const std::string& expected,
                          Initialize&& initialize) {
    std::vector<std::uint8_t> raw;
    return ReadTypedInitPackage(path, expected, &raw) && initialize(std::as_const(raw));
}

int RunTypedRetainedByteControl(const Options& options) {
    // Exercise the actual shared C++ handoff with an in-process callback.
    // The callback stands in for initialize and has no device provider.
    std::vector<std::uint8_t> original;
    const auto& expected = options.typed_retained_init_sha256;
    if (!ReadTypedInitPackage(options.package_path, expected, &original)) return 3;
    auto wrong = original;
    wrong[0] ^= 1u;
    const auto path = options.capture_dir + "/handoff.nwp";
    const auto pending = options.capture_dir + "/handoff-replacement.nwp";
    const auto wrong_sha = nw::package::Sha256Hex(wrong.data(), wrong.size());
    auto replace_path = [&]() {
        return MoveFileExA(pending.c_str(), path.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH) != 0;
    };

    unsigned wrong_before_calls = 0u, replaced_after_calls = 0u;
    if (!WriteTypedInitBuffer(path, wrong) ||
        WithTypedInitPackage(path, expected, [&](const auto&) { ++wrong_before_calls; return true; }) ||
        wrong_before_calls != 0u ||
        !WriteTypedInitBuffer(pending, original) || !replace_path() ||
        !WriteTypedInitBuffer(pending, wrong)) return 3;

    std::string consumed;
    std::size_t consumed_bytes = 0u;
    if (!WithTypedInitPackage(path, expected, [&](const auto& admitted) {
            ++replaced_after_calls;
            std::vector<std::uint8_t> replaced_file;
            if (!replace_path() || !ReadTypedInitPackage(path, wrong_sha, &replaced_file) ||
                replaced_file != wrong || admitted != original) return false;
            consumed_bytes = admitted.size();
            consumed = nw::package::Sha256Hex(admitted.data(), admitted.size());
            return consumed == expected;
        }) || replaced_after_calls != 1u) return 3;

    std::printf(
        "{\"event\":\"typed-retained-byte-control\",\"wrong_before_initialize_calls\":%u,"
        "\"replaced_after_read_initialize_calls\":%u,\"device_opens\":0,"
        "\"consumed_bytes\":%zu,\"consumed_sha256\":\"%s\"}\n",
        wrong_before_calls, replaced_after_calls, consumed_bytes, consumed.c_str());
    return 0;
}

using TypedCopyAllocation = nw::player::PackagePlayer::TypedInitCopyAllocation;

void PrintTypedCopy(const char* name, const TypedCopyAllocation& allocation) {
    std::printf(
        ",\"%s\":{\"resources\":%llu,\"upload\":%llu,\"descriptor_bytes\":%llu,"
        "\"swapchain\":%llu,\"readback\":%llu,\"projected\":%llu}",
        name, static_cast<unsigned long long>(allocation.resources),
        static_cast<unsigned long long>(allocation.upload),
        static_cast<unsigned long long>(allocation.descriptor_bytes),
        static_cast<unsigned long long>(allocation.swapchain),
        static_cast<unsigned long long>(allocation.readback),
        static_cast<unsigned long long>(allocation.projected));
}

int RunVerifiedTypedRetainedInit(const Options& options, const nw::player::PlayerConfig& config,
                                const std::vector<std::uint8_t>& raw, TypedInitFailure& first) {
    using Exit = nw::player::ExitCode;
    auto observed = config;
    observed.typed_init_failure = &TypedInitFailure::PlayerFailure;
    observed.typed_init_failure_context = &first;
    first.stage = TypedInitStage::Initialize;
    nw::player::PackagePlayer player(observed);
    const auto initialized = player.initialize(raw.data(), raw.size());
    if (initialized != Exit::Success) {
        // Some package admission failures record diagnostics without Fail().
        const auto& diagnostics = player.diagnostics();
        first.Emit(diagnostics.empty() ? nullptr : diagnostics.front().code.c_str());
        return static_cast<int>(initialized);
    }
    auto stop = [&](Exit code) {
        first.Emit();
        (void)player.shutdown();
        return static_cast<int>(code);
    };
    EmitReady(player);
    first.stage = TypedInitStage::Adapter;
    const auto identity = player.authoringAdapterIdentity();
    if (!identity.available || !identity.software || identity.vendor_id != 0x1414u ||
        identity.device_id != 0x008cu || player.package_sha256() != options.typed_retained_init_sha256)
        return stop(Exit::InvalidArguments);

    std::vector<std::uint8_t> vertices, indices;
    TypedCopyAllocation vertices_copy{}, indices_copy{};
    first.stage = TypedInitStage::VertexRead;
    const auto vertex_status = player.readbackTypedRetainedInit(false, &vertices, &vertices_copy);
    if (vertex_status != Exit::Success) return stop(vertex_status);
    if (vertices.size() != 60u * 32u) return stop(Exit::InvalidArguments);
    first.stage = TypedInitStage::IndexRead;
    const auto index_status = player.readbackTypedRetainedInit(true, &indices, &indices_copy);
    if (index_status != Exit::Success) return stop(index_status);
    if (indices.size() != 60u * 4u) return stop(Exit::InvalidArguments);

    first.stage = TypedInitStage::FrameCount;
    const auto stats = player.allocation_stats();
    if (stats.frames_rendered != 0u || stats.frames_presented != 0u) return stop(Exit::InvalidArguments);
    first.stage = TypedInitStage::Shutdown;
    const auto retired = player.shutdown();
    if (retired != Exit::Success) {
        first.Emit();
        return static_cast<int>(retired);
    }
    first.stage = TypedInitStage::VertexWrite;
    if (!WriteTypedInitBuffer(options.capture_dir + "/vertices.bin", vertices, &first)) return 1;
    first.stage = TypedInitStage::IndexWrite;
    if (!WriteTypedInitBuffer(options.capture_dir + "/indices.bin", indices, &first)) return 1;
    std::printf(
        "{\"event\":\"typed-retained-init\",\"vertices\":1920,\"indices\":240,"
        "\"frames_rendered\":0,\"frames_presented\":0,\"fence_retired\":true");
    PrintTypedCopy("vertices_copy", vertices_copy);
    PrintTypedCopy("indices_copy", indices_copy);
    std::puts("}");
    return 0;
}

int RunTypedRetainedInit(const Options& options, const nw::player::PlayerConfig& config) {
    TypedInitFailure first;
    const DWORD directory = GetFileAttributesA(options.capture_dir.c_str());
    if (directory == INVALID_FILE_ATTRIBUTES || !(directory & FILE_ATTRIBUTE_DIRECTORY) ||
        (directory & FILE_ATTRIBUTE_REPARSE_POINT)) {
        first.Emit();
        return 3;
    }
    if (options.typed_retained_byte_control) {
        first.stage = TypedInitStage::ByteControl;
        const int result = RunTypedRetainedByteControl(options);
        if (result != 0) first.Emit();
        return result;
    }
    int result = 3;
    if (!WithTypedInitPackage(options.package_path, options.typed_retained_init_sha256,
                              [&](const auto& raw) {
            result = RunVerifiedTypedRetainedInit(options, config, raw, first);
            return true;
        })) first.Emit();
    return result;
}
#endif

int RunSession(const Options& options, nw::player::PackagePlayer* player) {
    std::uint64_t session_renders = 0u;
    bool retained_init_captured = false;
    if (!EnsureDirectory(options.capture_dir)) {
        return 1;
    }
    if (!EnsureDirectory(ParentDirectory(options.stats_path))) {
        return 1;
    }
    EmitReady(*player);
    nw::audio::WasapiOutput audio;
    bool audio_playing = false;
    std::uint64_t audio_duration = 0;
    char line[512]{};
    while (std::fgets(line, static_cast<int>(sizeof(line)), stdin) != nullptr) {
        std::string command(line);
        while (!command.empty() &&
               (command.back() == '\n' || command.back() == '\r')) {
            command.pop_back();
        }
        if (options.observe_retained_geometry) {
            if (command == "retained-init" && !retained_init_captured && session_renders == 0u) {
                retained_init_captured = CaptureRetainedInit(player, options.capture_dir);
                std::printf("{\"event\":\"retained-init\",\"ok\":%s}\n",
                            retained_init_captured ? "true" : "false");
                std::fflush(stdout);
                if (!retained_init_captured) break;
                continue;
            }
            if (command != "quit" && (!retained_init_captured || command.rfind("render ", 0u) != 0u)) {
                std::printf("{\"event\":\"error\",\"message\":\"invalid retained observation command\"}\n");
                std::fflush(stdout);
                continue;
            }
        }
        if (command == "audio-stop") {
            audio.stop();
            audio_playing = false;
            player->resetReconstructionHistory();
            std::printf("{\"event\":\"audio-stop\",\"ok\":true}\n");
            std::fflush(stdout);
            continue;
        }
        if (command == "audio-clock") {
            const auto tick = audio.now_ticks();
            const bool failed = audio.failed();
            if (audio_playing && (failed || tick >= audio_duration)) {
                audio.stop();
                audio_playing = false;
            }
            std::printf("{\"event\":\"audio-clock\",\"ok\":%s,\"playing\":%s,\"tick\":%llu}\n",
                        failed ? "false" : "true", audio_playing ? "true" : "false",
                        static_cast<unsigned long long>(tick));
            std::fflush(stdout);
            continue;
        }
        if (command.rfind("audio-start ", 0u) == 0u) {
            // The same authoring PackagePlayer owns the visual timeline.
            // Stop first, reconstruct silently, then start the new clock epoch.
            audio.stop();
            audio_playing = false;
            player->resetReconstructionHistory();
            std::uint64_t target = 0u;
            nw::audio::Song song{};
            const auto& payload = player->package().audio_song;
            const auto args = command.substr(12u);
            const auto separator = args.find(' ');
            const bool authorized = separator != std::string::npos;
            nw::audio::AudioResources resources{};
            std::size_t required = 0;
            const char* error = "invalid audio tick or missing score";
            bool ok = ParseU64(args.substr(0, separator).c_str(), &target) && payload.has_value();
            if (ok && authorized) {
                // Studio supplies the verified peak for the exact exported
                // package, not an unrestricted budget or a stale hot-reload value.
                const auto auth = args.substr(separator + 1u);
                const auto split = auth.find(' ');
                std::uint64_t budget = 0;
                error = "invalid or stale package-bound audio voice authorization";
                ok = split != std::string::npos &&
                     auth.substr(0, split) == player->package_sha256() &&
                     ParseU64(auth.substr(split + 1u).c_str(), &budget) &&
                     budget > 0u && budget <= payload->size() / 28u;
                if (ok) resources.max_active_voices = static_cast<std::size_t>(budget);
            }
            if (ok) {
                error = "invalid NWAS payload or target tick";
                ok = nw::audio::DecodeSong(payload->data(), payload->size(), song, resources) &&
                     target < song.duration_ticks && (!authorized || song.version == 3u);
            }
            if (ok) {
                error = "could not determine required active voices";
                ok = nw::audio::RequiredActiveVoices(song, required);
            }
            if (ok && required > resources.max_active_voices) {
                error = "audio voice budget exhausted";
                ok = false;
            }
            if (ok && authorized && required != resources.max_active_voices) {
                error = "authorized peak differs from the decoded score";
                ok = false;
            }
            if (ok && player->requiresHistoryReplayForAuthoring() &&
                target / nw::package::kTimelineTicksPerSimulationTick < player->history_simulation_tick()) {
                error = "audio preview history rewind failed";
                ok = player->rewindHistoryForAuthoring() == nw::player::ExitCode::Success;
            }
            if (ok) {
                error = "audio preview render failed";
                ok = player->renderAtTick(target) == nw::player::ExitCode::Success;
            }
            if (ok) {
                error = "WASAPI endpoint start failed";
                ok = audio.start(song, target);
            }
            audio_playing = ok;
            audio_duration = ok ? song.duration_ticks : 0u;
            if (ok) {
                std::printf("{\"event\":\"audio-start\",\"ok\":true,\"tick\":%llu}\n",
                            static_cast<unsigned long long>(target));
            } else {
                std::printf("{\"event\":\"audio-start\",\"ok\":false,\"tick\":%llu,"
                            "\"message\":\"%s\",\"required_voices\":%llu,\"available_voices\":%llu}\n",
                            static_cast<unsigned long long>(target), error,
                            static_cast<unsigned long long>(required),
                            static_cast<unsigned long long>(resources.max_active_voices));
            }
            std::fflush(stdout);
            continue;
        }
        if (command == "quit") {
            audio.stop();
            const nw::player::ExitCode shutdown = player->shutdown();
            const bool retired = shutdown == nw::player::ExitCode::Success;
            std::printf("{\"event\":\"shutdown\",\"ok\":%s,\"fence_retired\":%s,"
                        "\"session_renders\":%llu}\n",
                        retired ? "true" : "false",
                        retired ? "true" : "false",
                        static_cast<unsigned long long>(session_renders));
            std::fflush(stdout);
            return retired ? 0 : static_cast<int>(shutdown);
        }
        if (command.rfind("load ", 0u) == 0u) {
            audio.stop();
            audio_playing = false;
            const std::string package_path = command.substr(5u);
            if (package_path.empty()) {
                std::printf(
                    "{\"event\":\"reload\",\"ok\":false,"
                    "\"requires_device_recreation\":false,"
                    "\"exit_code\":2,\"message\":\"empty package path\"}\n");
                std::fflush(stdout);
                continue;
            }
            const nw::player::AuthoringReloadResult reload =
                player->reloadForAuthoringFromFile(package_path.c_str());
            const int exit_code = static_cast<int>(reload.exit_code);
            const bool ok = reload.exit_code == nw::player::ExitCode::Success;
            std::printf(
                "{\"event\":\"reload\",\"ok\":%s,"
                "\"requires_device_recreation\":%s,\"exit_code\":%d,"
                "\"reused_resources\":%u,\"recreated_resources\":%u,"
                "\"reused_root_signatures\":%u,"
                "\"recreated_root_signatures\":%u,"
                "\"reused_pipelines\":%u,\"recreated_pipelines\":%u,"
                "\"executed_init_dispatches\":%u,"
                "\"skipped_init_dispatches\":%u,"
                "\"package_sha256\":\"%s\"}\n",
                ok ? "true" : "false",
                reload.requires_device_recreation ? "true" : "false",
                exit_code, reload.reused_resources, reload.recreated_resources,
                reload.reused_root_signatures,
                reload.recreated_root_signatures,
                reload.reused_pipelines, reload.recreated_pipelines,
                reload.executed_init_dispatches, reload.skipped_init_dispatches,
                player->package_sha256().c_str());
            std::fflush(stdout);
            continue;
        }
        if (command == "lose-device") {
            audio.stop();
            audio_playing = false;
            player->SetForceDeviceRemovedForTesting(true);
            std::printf("{\"event\":\"device-lost\",\"ok\":true}\n");
            std::fflush(stdout);
            continue;
        }
        if (command == "rewind") {
            audio.stop();
            audio_playing = false;
            player->resetReconstructionHistory();
            // Explicit replay request from the authoring session: reset the
            // History ping-pong resources and the simulation counter together
            // before the following render replays from tick zero.
            const nw::player::ExitCode rewound =
                player->rewindHistoryForAuthoring();
            const int exit_code = static_cast<int>(rewound);
            std::printf(
                "{\"event\":\"rewind\",\"ok\":%s,\"exit_code\":%d,"
                "\"device_removed\":%s}\n",
                rewound == nw::player::ExitCode::Success ? "true" : "false",
                exit_code,
                IsDeviceRemoved(exit_code) ? "true" : "false");
            std::fflush(stdout);
            if (IsDeviceRemoved(exit_code)) {
                return exit_code;
            }
            continue;
        }
        std::uint64_t tick = 0u;
        const bool manual_seek = command.rfind("seek ", 0u) == 0u;
        if (manual_seek || command.rfind("render ", 0u) == 0u) {
            const char* tick_text = command.c_str() + (manual_seek ? 5 : 7);
            if (!ParseU64(tick_text, &tick)) {
                std::printf("{\"event\":\"error\",\"message\":\"bad tick\"}\n");
                std::fflush(stdout);
                continue;
            }
        } else if (!ParseU64(command.c_str(), &tick)) {
            std::printf("{\"event\":\"error\",\"message\":\"unknown command\"}\n");
            std::fflush(stdout);
            continue;
        }
        constexpr std::uint64_t retained_ticks[] = {0u, 634587u, 705096u, 0u};
        if (options.observe_retained_geometry &&
            (session_renders >= std::size(retained_ticks) || tick != retained_ticks[session_renders])) {
            std::printf("{\"event\":\"error\",\"message\":\"invalid retained observation tick\"}\n");
            std::fflush(stdout);
            continue;
        }
        if (manual_seek) player->resetReconstructionHistory();
        // Recursive History replays on backwards scrub. The sampled film
        // reconstructs its single absolute predecessor without a replay.
        if (player->requiresHistoryReplayForAuthoring()) {
            const std::uint64_t target_sim =
                tick / nw::package::kTimelineTicksPerSimulationTick;
            if (target_sim < player->history_simulation_tick()) {
                audio.stop();
                audio_playing = false;
                const nw::player::ExitCode rewound =
                    player->rewindHistoryForAuthoring();
                if (rewound != nw::player::ExitCode::Success) {
                    (void)player->Report(true);
                    const int exit_code = static_cast<int>(rewound);
                    const TimingSnapshot timing = CaptureTimings(*player);
                    (void)WriteStats(options, *player,
                                     player->allocation_stats(),
                                     player->using_aliased_plan(),
                                     player->width(), player->height(), false,
                                     session_renders, timing);
                    std::printf(
                        "{\"event\":\"render-failed\",\"ok\":false,\"tick\":%llu,"
                        "\"exit_code\":%d,\"device_removed\":%s}\n",
                        static_cast<unsigned long long>(tick), exit_code,
                        IsDeviceRemoved(exit_code) ? "true" : "false");
                    std::fflush(stdout);
                    if (IsDeviceRemoved(exit_code)) {
                        return exit_code;
                    }
                    continue;
                }
            }
        }
        const nw::player::ExitCode rendered = player->renderAtTick(tick);
        ++session_renders;
        if (rendered != nw::player::ExitCode::Success) {
            (void)player->Report(true);
            const int exit_code = static_cast<int>(rendered);
            const TimingSnapshot timing = CaptureTimings(*player);
            (void)WriteStats(options, *player,
                             player->allocation_stats(),
                             player->using_aliased_plan(), player->width(),
                             player->height(), false, session_renders, timing);
            std::printf(
                "{\"event\":\"render-failed\",\"ok\":false,\"tick\":%llu,"
                "\"exit_code\":%d,\"device_removed\":%s}\n",
                static_cast<unsigned long long>(tick), exit_code,
                IsDeviceRemoved(exit_code) ? "true" : "false");
            std::fflush(stdout);
            if (IsDeviceRemoved(exit_code)) {
                return exit_code;
            }
            continue;
        }
        const bool captured = CaptureFrame(player, options.capture_dir, tick);
        const bool pose_captured = !options.observe_retained_geometry ||
            CaptureRetainedRole(player, RetainedRole::Poses, options.capture_dir + "/pose_" +
                                std::to_string(session_renders - 1u) + ".bin");
        if (!pose_captured) std::fputs("retained frame pose readback failed\n", stderr);
        const TimingSnapshot timing = CaptureTimings(*player);
        const bool stats_ok =
            WriteStats(options, *player, player->allocation_stats(),
                       player->using_aliased_plan(), player->width(),
                       player->height(), true, session_renders, timing);
        std::printf(
            "{\"event\":\"rendered\",\"ok\":%s,\"tick\":%llu,"
            "\"capture\":%s,\"stats\":%s,\"exit_code\":0}\n",
            (captured && pose_captured && stats_ok) ? "true" : "false",
            static_cast<unsigned long long>(tick),
            captured ? "true" : "false", stats_ok ? "true" : "false");
        std::fflush(stdout);
    }
    audio.stop();
    const nw::player::ExitCode shutdown = player->shutdown();
    return shutdown == nw::player::ExitCode::Success
               ? 0
               : static_cast<int>(shutdown);
}

}  // namespace

int main(int argc, char** argv) {
    Options options;
    if (!ParseArgs(argc, argv, &options)) {
        Usage();
        return 2;
    }
    const bool report_capture_fence_timeout =
        options.headless && !options.session && !options.capture_dir.empty();
    nw::player::PlayerConfig config;
    const bool typed_init = !options.typed_retained_init_sha256.empty();
    config.allow_audio_package = !typed_init; // ordinary authoring/capture consumer
    config.width = options.width;
    config.height = options.height;
    config.headless = options.headless;
    config.visible_window = !options.headless;
    config.create_window = !options.headless;
    config.enable_validation = options.validation;
    config.allow_software_adapter = options.allow_software_adapter;
    config.profile_gpu_stages = options.profile_gpu_stages;
    config.observe_native_failure = options.observe_native_failure;
    config.observe_retained_geometry = options.observe_retained_geometry;
    config.observe_typed_retained_init = typed_init;
    config.diagnostic_software_adapter_only =
        typed_init || options.observe_retained_geometry || options.software_adapter_only;
    if (options.offline_frame_wait_ms != 0u)
        config.offline_frame_wait_ms = options.offline_frame_wait_ms;
    config.profile_history_reuse = options.profile_gpu_stages;
    config.memory_budget_bytes = options.memory_budget_bytes;
    config.force_non_aliased_plan = true;
    // The authoring host waits for submitted GPU work before it reports a
    // result.  This is the fence boundary the Python session uses to retire
    // realizations and to guarantee that readback never races presentation.
    config.wait_for_gpu_each_frame = true;
    if (typed_init) {
#if defined(_WIN32)
        return RunTypedRetainedInit(options, config);
#else
        return 2;
#endif
    }
    nw::player::PackagePlayer player(config);
    const nw::player::ExitCode initialized =
        player.initializeFromFile(options.package_path.c_str());
    if (initialized != nw::player::ExitCode::Success) {
        if (report_capture_fence_timeout && initialized == nw::player::ExitCode::ExecutionFenceTimeout) {
            std::fputs("NW_STUDIO_CAPTURE_FENCE_TIMEOUT=initialize\n", stderr);
        }
        for (const auto& diagnostic : player.diagnostics()) {
            std::fprintf(stderr, "%s: %s (%s)\n", diagnostic.code.c_str(),
                         diagnostic.required_value.c_str(), diagnostic.message.c_str());
        }
        if (options.session) {
            std::printf("{\"event\":\"init-failed\",\"exit_code\":%d}\n",
                        static_cast<int>(initialized));
            std::fflush(stdout);
        }
        return static_cast<int>(initialized);
    }
    if (options.session) {
        return RunSession(options, &player);
    }
    const nw::player::ExitCode rendered = player.renderAtTick(options.tick);
    if (rendered != nw::player::ExitCode::Success) {
        if (report_capture_fence_timeout && rendered == nw::player::ExitCode::ExecutionFenceTimeout) {
            std::fputs("NW_STUDIO_CAPTURE_FENCE_TIMEOUT=render\n", stderr);
        }
        const TimingSnapshot timing = CaptureTimings(player);
        (void)WriteStats(options, player, player.allocation_stats(),
                         player.using_aliased_plan(), player.width(),
                         player.height(), false, 1u, timing);
        player.shutdown();
        return static_cast<int>(rendered);
    }
    if (!CaptureFrame(&player, options.capture_dir, options.tick)) {
        player.shutdown();
        return 1;
    }
    const nw::player::PlayerAllocationStats peak_stats =
        player.allocation_stats();
    const bool using_aliased_plan = player.using_aliased_plan();
    const std::uint32_t width = player.width();
    const std::uint32_t height = player.height();
    const TimingSnapshot timing = CaptureTimings(player);
    const nw::player::QueriedAdapterCapabilities adapter =
        player.queried_capabilities();
    const nw::player::AuthoringAdapterIdentity identity =
        player.authoringAdapterIdentity();
    const nw::player::AuthoringReloadResult reload =
        player.authoring_reload_stats();
    const nw::player::ExitCode shutdown = player.shutdown();
    const bool fence_retired = shutdown == nw::player::ExitCode::Success;
    if (!WriteStats(options, player, peak_stats, using_aliased_plan,
                    width, height, fence_retired, 1u, timing, &adapter,
                    &identity, &reload)) {
        return 1;
    }
    return fence_retired ? 0 : static_cast<int>(shutdown);
}
