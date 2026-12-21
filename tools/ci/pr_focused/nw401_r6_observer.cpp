// Private authoring-only executable. No FRAME, Present, hardware or preview mode.
// The approved owner supplies an immutable admitted packet and a one-use
// authorization callback. The callback runs immediately before OpenDeviceAndWindow.
#include "package_player.h"
#if !defined(_WIN32) || !NW08_AUTHORING_RUNTIME || !NW_PACKAGE_AUDIO
#error "Neutral R6 requires the private Windows authoring runtime"
#endif
#include <utility>
#include <cstdio>
#include <cstring>
#include <windows.h>

namespace {
struct Options {
    std::string capture_dir;
    std::string typed_retained_init_sha256;
};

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
        std::fprintf(stderr, "NW401_TYPED_INIT_FAILURE=%s:%s\n",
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


} // namespace

int ObserveAdmittedTypedInit(std::vector<std::uint8_t> raw, const std::string& expected,
                             const std::string& directory,
                             bool (*before_open)(void*, const char*) noexcept, void* context) {
    TypedInitFailure first;
    const DWORD attributes = GetFileAttributesA(directory.c_str());
    if (before_open == nullptr || context == nullptr || attributes == INVALID_FILE_ATTRIBUTES ||
        !(attributes & FILE_ATTRIBUTE_DIRECTORY) || (attributes & FILE_ATTRIBUTE_REPARSE_POINT) ||
        raw.empty() || raw.size() > 2u * 1024u * 1024u ||
        nw::package::Sha256Hex(raw.data(), raw.size()) != expected) {
        first.Emit();
        return 3;
    }
    nw::player::PlayerConfig config;
    config.allow_audio_package = false;
    config.width = config.height = 64u;
    config.headless = true;
    config.visible_window = config.create_window = false;
    config.enable_validation = config.allow_software_adapter = true;
    config.observe_typed_retained_init = config.diagnostic_software_adapter_only = true;
    config.memory_budget_bytes = 128u * 1024u * 1024u;
    config.force_non_aliased_plan = config.wait_for_gpu_each_frame = true;
    // PackagePlayer sets its public hash only after initialize() returns.
    // Carry the digest just verified over these same in-memory bytes to the gate.
    config.typed_init_packet_sha256 = expected;
    config.typed_init_gate = before_open;
    config.typed_init_gate_context = context;
    return RunVerifiedTypedRetainedInit({directory, expected}, config, raw, first);
}

namespace {
// The Windows controller checks the authenticated Linux permit and passes its
// exact digest. Hold the permit open without write or deletion sharing through
// retirement. This child only reads fixed relative members in a fresh directory.
struct LocalGate {
    HANDLE permit;
    std::string digest;
    std::string expected;
    bool used = false;
};

bool ReadBounded(HANDLE file, DWORD limit, std::vector<std::uint8_t>& bytes) noexcept {
    BY_HANDLE_FILE_INFORMATION info{};
    LARGE_INTEGER size{};
    if (file == INVALID_HANDLE_VALUE || GetFileType(file) != FILE_TYPE_DISK ||
        !GetFileInformationByHandle(file, &info) || info.nNumberOfLinks != 1u ||
        (info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) ||
        !GetFileSizeEx(file, &size) || size.QuadPart <= 0 ||
        size.QuadPart > static_cast<LONGLONG>(limit)) return false;
    const auto count = static_cast<DWORD>(size.QuadPart);
    bytes.resize(count);
    DWORD actual = 0u;
    return ReadFile(file, bytes.data(), count, &actual, nullptr) && actual == count;
}

bool BeforeOpen(void* opaque, const char* sha) noexcept {
    auto& gate = *static_cast<LocalGate*>(opaque);
    if (gate.used || sha == nullptr || gate.expected != sha) return false;
    gate.used = true;
    std::vector<std::uint8_t> permit;
    return ReadBounded(gate.permit, 131072u, permit) &&
           nw::package::Sha256Hex(permit.data(), permit.size()) == gate.digest;
}

HANDLE OpenMember(const char* name) {
    return CreateFileA(name, GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING,
                       FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
}
} // namespace

int main(int argc, char** argv) {
    if (argc != 4 || (std::strcmp(argv[1], "9") && std::strcmp(argv[1], "11")) ||
        std::strlen(argv[2]) != 64u || std::strlen(argv[3]) != 64u) return 2;
    HANDLE packet = OpenMember(std::strcmp(argv[1], "9") == 0 ? "arm9.nwp" : "arm11.nwp");
    if (packet == INVALID_HANDLE_VALUE) return 3;
    std::vector<std::uint8_t> bytes;
    const bool read = ReadBounded(packet, 2u * 1024u * 1024u, bytes);
    if (!CloseHandle(packet) || !read) return 3;
    LocalGate gate{OpenMember("permit.json"), argv[3], argv[2], false};
    if (gate.permit == INVALID_HANDLE_VALUE) return 3;
    const int status = ObserveAdmittedTypedInit(std::move(bytes), gate.expected, "capture",
                                                 BeforeOpen, &gate);
    if (!CloseHandle(gate.permit) || !gate.used) return 3;
    return status;
}
