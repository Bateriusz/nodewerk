// Disposable two-package witness. The gated Windows Job runs only one arm here.
#include "player/package_player.h"
#include "package/nwp_format.h"
#include "capture_contract.h"
#include <array>
#include <cstdlib>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <memory>
#include <string_view>
#include <vector>

#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <dxgi1_4.h>
#endif

namespace {
using nw::player::ExitCode;
using nw::player::PackagePlayer;
using namespace std::string_view_literals;
constexpr auto kTick = 166956ull;
constexpr std::array kPrograms{
    std::pair{1322288u, "2816911161c2a1d81bf829bb1915c127720982f7eb6575e0a38affd86322bc32"sv},
    std::pair{1563318u, "7ac025c08f21dc37a32098e82759d42ebc7d886621e67d36ce256d8290ba3ff4"sv},
};

void phase(const char* record, const char* operation) {
    if (record == "begin"sv) {
        const auto name = std::string_view(operation);
        nw::player::theta_stagec_proof::BeginPhase(name == "startup" ? 30u : name == "final_marker" ? 5u : 10u);
    }
    std::printf("THETA_PHASE %s %s\n", record, operation);
    std::fflush(stdout);
}

[[noreturn]] void park(const char* operation, ExitCode code) {
    // Do not unwind a live PackagePlayer on a failed arm. The Job owner
    // receives this record and force-retires the entire contained process.
    std::fprintf(stderr, "THETA_QUARANTINE %s %d capture_child\n", operation, static_cast<int>(code));
    std::fflush(stderr);
#ifdef _WIN32
    for (;;) Sleep(INFINITE);
#else
    std::abort();
#endif
}

void require(bool accepted, const char* operation, ExitCode code = ExitCode::ComputeVerificationFailed) {
    if (!accepted) park(operation, code);
}

void success(const PackagePlayer& player, ExitCode result, const char* operation) {
    if (result == ExitCode::Success) return;
    if (!player.diagnostics().empty()) {
        const auto& first = player.diagnostics().front();
        std::fprintf(stderr, "THETA_STOCK_DIAGNOSTIC %.64s %.64s %.192s\n",
                     first.stage.c_str(), first.code.c_str(), first.message.c_str());
    }
    park(operation, result);
}

#ifdef _WIN32
struct WarpIdentity {
    DXGI_ADAPTER_DESC1 desc{};
};

bool identify_warp(WarpIdentity& identity) {
    IDXGIFactory4* factory = nullptr;
    if (FAILED(CreateDXGIFactory2(0, IID_PPV_ARGS(&factory)))) return false;
    IDXGIAdapter1* adapter = nullptr;
    const auto selected = factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter));
    const bool found = SUCCEEDED(selected) && SUCCEEDED(adapter->GetDesc1(&identity.desc));
    if (adapter) adapter->Release();
    factory->Release();
    if (!found || !(identity.desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE)) return false;
    char luid[32]{};
    std::snprintf(luid, sizeof(luid), "%08lX:%08lX",
                  static_cast<unsigned long>(static_cast<std::uint32_t>(identity.desc.AdapterLuid.HighPart)),
                  static_cast<unsigned long>(identity.desc.AdapterLuid.LowPart));
    return SetEnvironmentVariableA("NODEWERK_ADAPTER_LUID", luid) != 0;
}
#endif

void record_allocations(const PackagePlayer& player, const char* label) {
    const auto& a = player.allocation_stats();
    std::printf("THETA_ALLOC %s %llu %llu %llu %llu %llu %llu %llu %llu %d\n", label,
                static_cast<unsigned long long>(a.engine_resource_bytes),
                static_cast<unsigned long long>(a.engine_upload_bytes),
                static_cast<unsigned long long>(a.engine_descriptor_count),
                static_cast<unsigned long long>(a.engine_heap_count),
                static_cast<unsigned long long>(a.engine_cumulative_resource_bytes),
                static_cast<unsigned long long>(a.allocation_calls),
                static_cast<unsigned long long>(a.descriptor_allocation_calls),
                static_cast<unsigned long long>(a.frames_rendered), static_cast<int>(a.post_initialization_allocation_violation));
    std::fflush(stdout);
}

void freeze_file(const std::filesystem::path& out, const char* label, std::size_t count,
                 const std::vector<std::uint8_t>& raw) {
    require(raw.size() == count, "raw_byte_count");
    auto part = out / (std::string(label) + ".part");
    auto path = out / label;
    require(!std::filesystem::exists(path) && !std::filesystem::exists(part), "raw_already_exists");
    std::ofstream file(part, std::ios::binary);
    if (file) file.write(reinterpret_cast<const char*>(raw.data()), static_cast<std::streamsize>(raw.size()));
    file.close();
    require(file.good(), "raw_write");
    std::filesystem::rename(part, path);
    const auto digest = nw::package::Sha256Hex(raw);
    std::printf("THETA_RAW %s %zu %s\n", label, raw.size(), digest.c_str());
    std::fflush(stdout);
}

void capture(int version, const std::filesystem::path& input, const std::filesystem::path& out) {
#ifdef _WIN32
    const auto& [size, hash] = kPrograms[version - 14];
    phase("begin", "startup");
    std::ifstream file(input, std::ios::binary | std::ios::ate);
    require(file.good() && file.tellg() == static_cast<std::streamoff>(size), "package_size", ExitCode::PackageValidationFailed);
    file.seekg(0);
    std::vector<std::uint8_t> package(size);
    file.read(reinterpret_cast<char*>(package.data()), static_cast<std::streamsize>(size));
    require(file.good() && nw::package::Sha256Hex(package) == hash, "package_hash", ExitCode::PackageValidationFailed);
    WarpIdentity warp;
    require(identify_warp(warp), "enumerate_warp", ExitCode::AdapterEnumerationFailed);
    nw::player::PlayerConfig config;
    config.width = 1920u;
    config.height = 1080u;
    config.create_window = false;
    config.visible_window = false;
    config.headless = true;
    config.enable_validation = true;
    config.wait_for_gpu_each_frame = true;
    config.allow_software_adapter = true;
    config.diagnostic_software_adapter_only = true;
    config.diagnostic_dispatch_cutoff = UINT32_MAX;
    config.memory_budget_bytes = nw::player::theta_stagec_proof::kMemoryBudget;
    // Intentionally operator-new without an automatic owner. Only fully proved
    // retirement and a successful stock shutdown authorize deletion.
    auto* player = new PackagePlayer(config);
    success(*player, player->initialize(package.data(), package.size()), "initialize");
    const auto& live = player->queried_capabilities();
    require(live.queried && live.vendor_id == warp.desc.VendorId && live.device_id == warp.desc.DeviceId &&
            live.feature_level_queried && live.shader_model_queried, "actual_warp_adapter");
    std::printf("THETA_ADAPTER %u %u %u %ld %u %u %u\n",
                live.vendor_id, live.device_id, static_cast<unsigned>(warp.desc.AdapterLuid.LowPart),
                static_cast<long>(warp.desc.AdapterLuid.HighPart), live.windows_build_number,
                live.max_feature_level, live.max_shader_model);
    std::printf("THETA_DRIVER %s\n", live.driver_version.c_str());
    std::printf("THETA_PACKAGE %d %u %s %llu\n", version, size, hash.data(), kTick);
    std::fflush(stdout);
    phase("end", "startup");
    phase("begin", "render");
    record_allocations(*player, "before_render");
    success(*player, player->renderAtTick(kTick), "ordinary_render");
    require(player->frames_rendered() == 1u, "render_count");
    record_allocations(*player, "after_render");
    phase("end", "render");

    auto read = [&](const char* alias, std::size_t bytes, auto operation) {
        phase("begin", alias);
        const auto before = player->allocation_stats();
        std::vector<std::uint8_t> raw;
        success(*player, operation(&raw), alias);
        const auto& after = player->allocation_stats();
        require(after.engine_resource_bytes == before.engine_resource_bytes &&
                after.engine_upload_bytes == before.engine_upload_bytes &&
                after.engine_descriptor_count == before.engine_descriptor_count &&
                after.engine_heap_count == before.engine_heap_count &&
                after.allocation_calls == before.allocation_calls + 1u &&
                !after.post_initialization_allocation_violation, "copy_allocation_retirement");
        record_allocations(*player, alias);
        freeze_file(out, alias, bytes, raw);
        phase("end", alias);
    };
    read("scene.rgba8", 2097152u, [&](auto* raw) {
        return player->readbackRetainedAttachment(PackagePlayer::RetainedAttachmentRole::Scene, raw);
    });
    if (version == 15)
        read("merged.rgba8", 2097152u, [&](auto* raw) {
            return player->readbackRetainedAttachment(PackagePlayer::RetainedAttachmentRole::Merged, raw);
        });
    read("output.rgba32f", 33177600u, [&](auto* raw) { return player->readbackPresentedOutput(raw); });
    phase("begin", "final_marker");
    success(*player, player->retireThetaStageCWitness(), "final_marker");
    phase("end", "final_marker");
    phase("begin", "shutdown");
    success(*player, player->shutdown(), "ordinary_shutdown");
    require(player->initialization_count() == 1u && player->shutdown_count() == 1u &&
            player->frames_rendered() == 1u, "lifecycle_counts");
    delete player;
    std::puts("THETA_SHUTDOWN 1 1 1");
    std::fflush(stdout);
    phase("end", "shutdown");
#else
    (void)version; (void)input; (void)out;
    park("windows_required", ExitCode::InvalidArguments);
#endif
}
} // namespace

int main(int argc, char** argv) {
    if (argc != 4) return static_cast<int>(ExitCode::InvalidArguments);
    const auto role = std::string_view(argv[1]);
    if (role != "v14" && role != "v15") return static_cast<int>(ExitCode::InvalidArguments);
    try {
        capture(role == "v14" ? 14 : 15, argv[2], argv[3]);
    } catch (...) {
        park("native_exception", ExitCode::ComputeVerificationFailed);
    }
    return 0;
}
