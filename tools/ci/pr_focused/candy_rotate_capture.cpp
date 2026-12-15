// Disposable focused probe. PackagePlayer still owns selection, rendering,
// allocation accounting, Present readback, validation and retirement.
#include "package_player.h"  // The generated stock Studio authoring header.
#include "candy_rotate_resources.h"  // Exact reviewed descriptor admission.
#include <windows.h>
#include <dxgi1_4.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <sstream>
#include <string>
#include <vector>

#if !NW08_AUTHORING_RUNTIME || !NW_PACKAGE_AUDIO || !NW_ENABLE_D3D12_VALIDATION
#error The focused capture requires the existing diagnostic Studio Common profile.
#endif

namespace {
using nw::player::ExitCode;
using nw::player::PackagePlayer;
using nw::player::PlayerAllocationStats;
using nw::player::AuthoringAdapterIdentity;
using Path = std::filesystem::path;

constexpr std::uint32_t width = 1920, height = 1080;
constexpr std::uint64_t tick = 3533986;
constexpr std::uint64_t raw_bytes = 33177600, upload_bytes = 1048576;
constexpr std::uint64_t readback_bytes = 33226752, descriptors = 245;
constexpr std::uint64_t init_reserve = 25473024, package_limit = 172228608;
constexpr std::uint64_t diagnostic_peak = 206519616, budget = 206569472;

std::string quoted(const std::string& value) {
    std::ostringstream result;
    result << '"';
    for (unsigned char c : value) {
        if (c == '"' || c == '\\') result << '\\' << static_cast<char>(c);
        else if (c < 32) result << "\\u" << std::hex << std::setw(4) << std::setfill('0') << unsigned(c) << std::dec;
        else result << static_cast<char>(c);
    }
    result << '"';
    return result.str();
}

double now() {
    LARGE_INTEGER value{}, frequency{};
    QueryPerformanceCounter(&value);
    QueryPerformanceFrequency(&frequency);
    return static_cast<double>(value.QuadPart) / static_cast<double>(frequency.QuadPart);
}

void boundary(const char* stage) {
    std::printf("BOUNDARY candy-rotate %.9f %s\n", now(), stage);
    std::fflush(stdout);
}

bool write(const Path& path, const char* data, std::size_t size) {
    std::ofstream stream(path, std::ios::binary);
    stream.write(data, static_cast<std::streamsize>(size));
    stream.flush();
    return stream.good();
}

bool write(const Path& path, const std::string& text) {
    return write(path, text.data(), text.size());
}

std::string stats(const PlayerAllocationStats& a) {
    std::ostringstream out;
    out << std::boolalpha
        << "{\"resource_bytes\":" << a.engine_resource_bytes
        << ",\"cumulative_resource_bytes\":" << a.engine_cumulative_resource_bytes
        << ",\"upload_bytes\":" << a.engine_upload_bytes
        << ",\"descriptors\":" << a.engine_descriptor_count
        << ",\"heaps\":" << a.engine_heap_count
        << ",\"plan_bytes\":" << a.package_plan_bytes
        << ",\"allocations\":" << a.allocation_calls
        << ",\"descriptor_allocations\":" << a.descriptor_allocation_calls
        << ",\"resize_calls\":" << a.resize_count
        << ",\"rendered\":" << a.frames_rendered
        << ",\"presented\":" << a.frames_presented
        << ",\"post_initialization_violation\":" << a.post_initialization_allocation_violation << '}';
    return out.str();
}

AuthoringAdapterIdentity enumerate_warp() {
    AuthoringAdapterIdentity result{};
    IDXGIFactory4* factory = nullptr;
    IDXGIAdapter1* adapter = nullptr;
    if (SUCCEEDED(CreateDXGIFactory2(0u, IID_PPV_ARGS(&factory)))) {
        DXGI_ADAPTER_DESC1 desc{};
        if (SUCCEEDED(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter))) && SUCCEEDED(adapter->GetDesc1(&desc))) {
            result.available = true;
            result.software = (desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) != 0u;
            result.vendor_id = desc.VendorId;
            result.device_id = desc.DeviceId;
            result.subsystem_id = desc.SubSysId;
            result.luid_high = desc.AdapterLuid.HighPart;
            result.luid_low = desc.AdapterLuid.LowPart;
        }
        if (adapter) adapter->Release();
        factory->Release();
    }
    return result;
}

std::string adapter_json(const AuthoringAdapterIdentity& a) {
    std::ostringstream out;
    out << std::boolalpha << "{\"available\":" << a.available << ",\"software\":" << a.software
        << ",\"vendor\":" << a.vendor_id << ",\"device\":" << a.device_id << ",\"subsystem\":" << a.subsystem_id
        << ",\"luid_high\":" << a.luid_high << ",\"luid_low\":" << a.luid_low << '}';
    return out.str();
}

bool same_allocation_lane(const PlayerAllocationStats& a, const PlayerAllocationStats& b) {
    return a.engine_resource_bytes == b.engine_resource_bytes && a.engine_upload_bytes == b.engine_upload_bytes &&
        a.engine_descriptor_count == b.engine_descriptor_count && a.engine_heap_count == b.engine_heap_count &&
        a.package_plan_bytes == b.package_plan_bytes && a.descriptor_allocation_calls == b.descriptor_allocation_calls &&
        a.resize_count == b.resize_count && !b.post_initialization_allocation_violation;
}

bool describe_plan(const PackagePlayer& player, const Path& output) {
    using nw::player::ResourcePlacementKind;
    const auto& plan = player.resource_plan();
    const auto& a = player.allocation_stats();
    if (!plan.UsesOnlyNonAliasedPlacements() || plan.placements.size() != expected_resources.size() ||
        plan.total_engine_bytes > package_limit || plan.total_engine_bytes != a.engine_resource_bytes ||
        a.package_plan_bytes != a.engine_resource_bytes || a.engine_upload_bytes != upload_bytes ||
        a.engine_descriptor_count != descriptors || a.engine_resource_bytes + a.engine_upload_bytes + init_reserve > budget ||
        a.post_initialization_allocation_violation) return false;
    std::ostringstream out;
    std::uint64_t sum = 0;
    out << '[';
    for (std::size_t i = 0; i < plan.placements.size(); ++i) {
        const auto& p = plan.placements[i];
        const auto& e = expected_resources[i];
        const auto& d = p.descriptor;
        if (d.resource_id != e.id || d.size_bytes != e.logical_bytes || d.width != e.width || d.height != e.height ||
            d.kind != e.kind || d.format != e.format || d.usage != e.usage || d.name != e.name || p.aliased ||
            p.kind != ResourcePlacementKind::NonAliasedCommitted || p.heap_offset_bytes || p.frame_slot_instance ||
            !p.allocation_alignment || (p.allocation_alignment & (p.allocation_alignment - 1u)) ||
            p.allocation_size_bytes % p.allocation_alignment || p.allocation_size_bytes < d.size_bytes ||
            p.allocation_size_bytes > e.max_bytes) return false;
        sum += p.allocation_size_bytes;
        if (i) out << ',';
        out << "{\"resource_id\":" << d.resource_id << ",\"logical_bytes\":" << d.size_bytes
            << ",\"width\":" << d.width << ",\"height\":" << d.height << ",\"kind\":" << quoted(d.kind)
            << ",\"format\":" << quoted(d.format) << ",\"usage\":" << quoted(d.usage) << ",\"name\":" << quoted(d.name)
            << ",\"allocation_bytes\":" << p.allocation_size_bytes << ",\"alignment\":" << p.allocation_alignment
            << ",\"heap_offset\":" << p.heap_offset_bytes << ",\"frame_slot\":" << p.frame_slot_instance << '}';
    }
    out << ']';
    return sum == plan.total_engine_bytes && write(output, out.str());
}
}  // namespace

int main(int argc, char** argv) {
    if (argc != 7) return 2;
    const Path output = argv[2];
    const std::string package_sha = argv[3];
    const double start = std::strtod(argv[4], nullptr), work = std::strtod(argv[5], nullptr);
    const double cleanup = std::strtod(argv[6], nullptr);
    if (!std::isfinite(start) || !std::isfinite(work) || !std::isfinite(cleanup) || !(start <= now() && now() < work) ||
        work - start > 120.0 || cleanup != work + 20.0 || package_sha.size() != 64) return 2;
    nw::player::PlayerConfig config;
    config.width = width;
    config.height = height;
    config.frames_in_flight = 2;
    config.create_window = false;
    config.headless = true;
    config.allow_audio_package = true;
    config.allow_software_adapter = true;
    config.diagnostic_software_adapter_only = true;
    config.enable_validation = true;
    config.force_non_aliased_plan = true;
    config.wait_for_gpu_each_frame = true;
    config.offline_frame_wait_ms = 5000u;
    config.memory_budget_bytes = budget;
    PackagePlayer player(config);
    auto fail = [&](const char* stage, int exit_code) {
        const double observed = now();
        std::ostringstream out;
        out << std::setprecision(17) << "{\"stage\":" << quoted(stage) << ",\"exit\":" << exit_code
            << ",\"observed\":" << observed << ",\"package_sha256\":" << quoted(package_sha)
            << ",\"diagnostics\":" << player.diagnostics_json() << ",\"stats\":" << stats(player.allocation_stats()) << '}';
        const auto temporary = output / "first-cause.pending";
        if (write(temporary, out.str())) MoveFileW(temporary.c_str(), (output / "first-cause.json").c_str());
        std::fprintf(stderr, "CANDY_ROTATE_FAILURE %d %s\n", exit_code, stage);
        std::fflush(stderr);
        if (player.initialized() && now() < cleanup) (void)player.shutdown();
        return exit_code;
    };
    const auto enumerated = enumerate_warp();
    if (!enumerated.available || !enumerated.software || now() >= work || now() >= start + 90.0)
        return fail("warp-enumeration", 3);
    boundary("initialize-start");
    auto code = player.initializeFromFile(argv[1]);
    if (code != ExitCode::Success) return fail("initialize", static_cast<int>(code));
    const double init_end = now();
    const auto selected = player.authoringAdapterIdentity();
    const auto capability = player.queried_capabilities();
    if (init_end >= work || init_end >= start + 90.0 || player.package_sha256() != package_sha ||
        !player.validation_enabled() || !player.diagnostics().empty() || !selected.available || !selected.software ||
        adapter_json(selected) != adapter_json(enumerated) || capability.vendor_id != selected.vendor_id ||
        capability.device_id != selected.device_id || !capability.queried || capability.adapter_description.empty() ||
        capability.driver_version.empty() || !capability.windows_build_queried || !capability.windows_build_number ||
        !capability.feature_level_queried || capability.max_feature_level < 0xc000u ||
        !capability.shader_model_queried || capability.max_shader_model < 0x60u ||
        !player.present_source_geometry_explicit() || player.present_resource_id() != 2u ||
        player.present_source_width() != width || player.present_source_height() != height || player.using_aliased_plan() ||
        player.initialization_count() != 1u || !describe_plan(player, output / "resource-plan.json"))
        return fail("admit-initialized-player", 4);
    const auto initialized = player.allocation_stats();
    const auto selected_record = adapter_json(selected);
    std::printf("CANDY_ROTATE_ACTUAL_ADAPTER=%s\n", selected_record.c_str());
    std::fflush(stdout);
    boundary("initialize-end");
    const double render_start = now();
    const double render_end_limit = (std::min)(work, render_start + 45.0);
    if (render_start >= render_end_limit) return fail("render-admission", 5);
    boundary("render-start");
    code = player.renderAtTick(tick);
    if (code != ExitCode::Success) return fail("render", static_cast<int>(code));
    const auto rendered = player.allocation_stats();
    const auto frame_order = player.last_frame_instruction_order();
    if (now() >= render_end_limit || player.last_tick() != tick || player.frames_rendered() != 1u ||
        player.frames_presented() != 0u || !player.diagnostics().empty() || !same_allocation_lane(initialized, rendered) ||
        rendered.allocation_calls != initialized.allocation_calls ||
        rendered.engine_cumulative_resource_bytes != initialized.engine_cumulative_resource_bytes ||
        rendered.engine_resource_bytes + rendered.engine_upload_bytes + 64u * descriptors + readback_bytes > diagnostic_peak)
        return fail("render-allocation", 6);
    boundary("render-end");
    std::vector<std::uint8_t> raw;
    boundary("readback-start");
    code = player.readbackPresentedOutput(&raw);
    if (code != ExitCode::Success) return fail("readback", static_cast<int>(code));
    const auto observed = player.allocation_stats();
    if (raw.size() != raw_bytes || !player.diagnostics().empty() || !same_allocation_lane(rendered, observed) ||
        observed.allocation_calls != rendered.allocation_calls + 1u ||
        observed.engine_cumulative_resource_bytes != rendered.engine_cumulative_resource_bytes + readback_bytes ||
        !write(output / "frame.rgba32f", reinterpret_cast<const char*>(raw.data()), raw.size()) || now() >= render_end_limit)
        return fail("readback-accounting", 7);
    boundary("readback-end");
    const double shutdown_start = now();
    if (shutdown_start >= work) return fail("shutdown-admission", 8);
    boundary("shutdown-start");
    code = player.shutdown();
    const double finish = now();
    if (code != ExitCode::Success) return fail("shutdown", static_cast<int>(code));
    if (finish >= work || finish >= shutdown_start + 15.0 || player.initialized() || player.shutdown_count() != 1u ||
        !player.diagnostics().empty()) return fail("shutdown-result", 8);
    boundary("shutdown-end");
    std::ostringstream out;
    out << std::boolalpha << std::setprecision(17)
        << "{\"package_sha256\":" << quoted(package_sha) << ",\"master_tick\":" << tick
        << ",\"width\":" << width << ",\"height\":" << height << ",\"raw_bytes\":" << raw.size()
        << ",\"raw_sha256\":" << quoted(nw::package::Sha256Hex(raw))
        << ",\"initializations\":" << player.initialization_count() << ",\"shutdowns\":" << player.shutdown_count()
        << ",\"renders\":1,\"readbacks\":1,\"fence_retired\":true,\"validation\":true,\"diagnostics\":[]"
        << ",\"start\":" << start << ",\"init_end\":" << init_end << ",\"finished\":" << finish
        << ",\"work_end\":" << work << ",\"cleanup_end\":" << cleanup << ",\"memory_budget\":" << budget
        << ",\"enumerated_warp\":" << adapter_json(enumerated) << ",\"selected_adapter\":" << selected_record
        << ",\"adapter_description\":" << quoted(capability.adapter_description)
        << ",\"driver_version\":" << quoted(capability.driver_version) << ",\"windows_build\":" << capability.windows_build_number
        << ",\"feature_level_queried\":" << capability.feature_level_queried << ",\"feature_level\":" << capability.max_feature_level
        << ",\"shader_model_queried\":" << capability.shader_model_queried << ",\"shader_model\":" << capability.max_shader_model
        << ",\"after_init\":" << stats(initialized) << ",\"after_render\":" << stats(rendered)
        << ",\"after_readback\":" << stats(observed) << ",\"frame_order\":[";
    for (std::size_t i = 0; i < frame_order.size(); ++i) {
        if (i) out << ',';
        out << quoted(frame_order[i]);
    }
    out << "]}";
    if (!write(output / "session.json", out.str()) || now() >= work) return fail("session-receipt", 9);
    return 0;
}
