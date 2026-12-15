// One closed, non-rendering D3D12 PSO observation. The parent owns containment.
#if !defined(_MSC_VER) || defined(__clang__) || !defined(_M_X64) || defined(_M_ARM64EC)
#error The Stage A probe requires the Microsoft compiler targeting native x64.
#endif
#include <windows.h>
#include <bcrypt.h>
#include <d3d12.h>
#include <dxgi1_6.h>
#include <psapi.h>
#include <wrl/client.h>
#include <array>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <limits>
#include <string>
#include <string_view>
#include <vector>

namespace {
using Microsoft::WRL::ComPtr;
using Bytes = std::vector<unsigned char>;
struct Pair {
    unsigned shader, root, size;
    const char* shader_hash;
    const char* root_hash;
};
constexpr Pair pairs[] = {
    {2, 3, 6004, "e6e844e5ae5df7eef3dd2ada8aa84c7589d3dc4e50ce8c3492f68f69d89b8fdc",
     "f3993ffce3bc5c4c56b2a2e60ee0fa0e2f2eaccc8dc123789e49f563671f5d28"},
    {3, 4, 18936, "489a068906b170365a657ed9034aa91f263951981eb8c5b88e12faa502a44b49",
     "59ca933c01bf5a0192579c1d15af4029e154d9cd5e476a5437f37db70292b31d"},
    {262, 80, 72516, "d8d35b885ca45d4b44f435edcf03973e23b9d832bb10457b939544d1e744199a",
     "620442b07025e636ff6adbadcce750a833649738c0539d38161e186a82da78e2"},
};
static_assert(sizeof(void*) == 8);
struct HashProvider {
    BCRYPT_ALG_HANDLE handle = nullptr;
    ~HashProvider() { if (handle) BCryptCloseAlgorithmProvider(handle, 0); }
};
struct HashHandle {
    BCRYPT_HASH_HANDLE handle = nullptr;
    ~HashHandle() { if (handle) BCryptDestroyHash(handle); }
};
std::string sha256(Bytes& input) {
    HashProvider p;
    if (BCryptOpenAlgorithmProvider(&p.handle, BCRYPT_SHA256_ALGORITHM, nullptr, 0) < 0) return {};
    ULONG bytes = 0, actual = 0;
    if (BCryptGetProperty(p.handle, BCRYPT_OBJECT_LENGTH, reinterpret_cast<PUCHAR>(&bytes),
                          sizeof(bytes), &actual, 0) < 0 || actual != sizeof(bytes)
        || bytes == 0 || bytes > 64 * 1024) return {};
    Bytes scratch(bytes);
    HashHandle h;
    std::array<unsigned char, 32> result{};
    if (BCryptCreateHash(p.handle, &h.handle, scratch.data(), bytes, nullptr, 0, 0) < 0
        || BCryptHashData(h.handle, input.data(), static_cast<ULONG>(input.size()), 0) < 0
        || BCryptFinishHash(h.handle, result.data(), static_cast<ULONG>(result.size()), 0) < 0) return {};
    constexpr char alphabet[] = "0123456789abcdef";
    std::string hex;
    for (auto v : result) { hex += alphabet[v >> 4]; hex += alphabet[v & 15]; }
    return hex;
}
Bytes read_exact(const wchar_t* path, unsigned n) {
    std::ifstream in(std::filesystem::path(path), std::ios::binary);
    Bytes value(n);
    if (!in.read(reinterpret_cast<char*>(value.data()), static_cast<std::streamsize>(n))) return {};
    if (in.peek() != std::char_traits<char>::eof() || in.bad()) return {};
    return value;
}
int digit(wchar_t c) {
    if (c >= L'0' && c <= L'9') return c - L'0';
    if (c >= L'a' && c <= L'f') return c - L'a' + 10;
    return -1;
}
bool fixed_hex(std::wstring_view value, std::size_t n, std::string& ascii) {
    if (value.size() != n) return false;
    for (auto c : value) {
        if (digit(c) < 0) return false;
        ascii += static_cast<char>(c);
    }
    return true;
}
bool number(std::wstring_view value, unsigned base, std::uint64_t& out) {
    if (value.empty() || value.size() > 20) return false;
    out = 0;
    for (auto c : value) {
        const auto d = digit(c);
        if (d < 0 || static_cast<unsigned>(d) >= base
            || out > ((std::numeric_limits<std::uint64_t>::max)() - static_cast<unsigned>(d)) / base)
            return false;
        out = out * base + static_cast<unsigned>(d);
    }
    return true;
}
bool same(LUID a, LUID b) { return a.HighPart == b.HighPart && a.LowPart == b.LowPart; }
struct Trace {
    std::string process, session, token, identity;
    ULONGLONG epoch;
    bool event(const char* type, const std::string& body) const {
        const auto now = GetTickCount64();
        return now >= epoch
            && std::printf("{\"event\":\"%s\",\"ms\":%llu,\"process\":\"%s\","
                           "\"session\":\"%s\",\"token\":\"%s\",%s}\n",
                           type, static_cast<unsigned long long>(now - epoch), process.c_str(),
                           session.c_str(), token.c_str(), body.c_str()) > 0
            && std::fflush(stdout) == 0;
    }
};
std::string sample(bool valid, std::uint64_t usage, std::uint64_t limit) {
    if (!valid) return "{\"valid\":false,\"usage\":null,\"limit\":null}";
    return "{\"valid\":true,\"usage\":" + std::to_string(usage)
           + ",\"limit\":" + std::to_string(limit) + "}";
}
std::string telemetry(IDXGIAdapter3* a) {
    DXGI_QUERY_VIDEO_MEMORY_INFO local{}, other{};
    const auto l = a->QueryVideoMemoryInfo(0, DXGI_MEMORY_SEGMENT_GROUP_LOCAL, &local);
    const auto r = a->QueryVideoMemoryInfo(0, DXGI_MEMORY_SEGMENT_GROUP_NON_LOCAL, &other);
    PERFORMANCE_INFORMATION pi{};
    pi.cb = sizeof(pi);
    const bool host = GetPerformanceInfo(&pi, sizeof(pi)) && pi.PageSize != 0
        && pi.CommitTotal <= (std::numeric_limits<std::uint64_t>::max)() / pi.PageSize
        && pi.CommitLimit <= (std::numeric_limits<std::uint64_t>::max)() / pi.PageSize;
    return "\"telemetry\":{\"dxgi_local\":" + sample(l == S_OK, local.CurrentUsage, local.Budget)
        + ",\"dxgi_nonlocal\":" + sample(r == S_OK, other.CurrentUsage, other.Budget)
        + ",\"host_commit\":" + sample(host, host ? pi.CommitTotal * pi.PageSize : 0,
                                         host ? pi.CommitLimit * pi.PageSize : 0) + "}";
}
std::string result(HRESULT hr, bool object) {
    return "\"hr\":" + std::to_string(static_cast<std::uint32_t>(hr))
        + ",\"object\":" + (object ? "true" : "false");
}
bool health(const Trace& t, ID3D12Device* d) {
    const auto hr = static_cast<std::uint32_t>(d->GetDeviceRemovedReason());
    return t.event("health", "\"removed\":" + std::to_string(hr)
                             + ",\"identity_sha256\":\"" + t.identity + "\"");
}
}  // namespace

int wmain(int argc, wchar_t** argv) {
    // All pins come from the checked parent. Adapter and active runtime are checked here,
    // but host/driver reconciliation across sources is a separate parent prerequisite.
    if (argc != 15) return 2;
    const std::wstring_view role = argv[1];
    if (role != L"A1" && role != L"A2" && role != L"A3") return 2;
    const auto& pair = pairs[static_cast<std::size_t>(role[1] - L'1')];
    Trace trace{};
    if (!fixed_hex(argv[2], 32, trace.process) || !fixed_hex(argv[3], 32, trace.session)
        || !fixed_hex(argv[4], 32, trace.token) || !fixed_hex(argv[5], 64, trace.identity)) return 2;
    std::uint64_t epoch{}, hi{}, lo{}, expected_vendor{}, expected_device{}, expected_subsys{}, expected_driver{};
    if (!number(argv[6], 10, epoch) || epoch > GetTickCount64()
        || !number(argv[7], 16, hi) || !number(argv[8], 16, lo)
        || !number(argv[9], 16, expected_vendor) || (expected_vendor == 0 || expected_vendor > 0xffffu)
        || !number(argv[10], 16, expected_device) || (expected_device == 0 || expected_device > 0xffffu)
        || !number(argv[11], 16, expected_subsys) || !number(argv[12], 16, expected_driver)
        || hi > 0xffffffffu || lo > 0xffffffffu || expected_subsys > 0xffffffffu
        || expected_driver == 0) return 2;
    trace.epoch = epoch;
    auto root_bytes = read_exact(argv[13], 148);
    auto shader_bytes = read_exact(argv[14], pair.size);
    if (root_bytes.empty() || shader_bytes.empty()) return 3;
    const auto root_digest = sha256(root_bytes);
    const auto shader_digest = sha256(shader_bytes);
    if (root_digest != pair.root_hash || shader_digest != pair.shader_hash) return 3;
    const LUID wanted{static_cast<DWORD>(lo), static_cast<LONG>(static_cast<std::uint32_t>(hi))};
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter3> adapter;
    if (FAILED(CreateDXGIFactory2(0, IID_PPV_ARGS(factory.GetAddressOf())))
        || FAILED(factory->EnumAdapterByLuid(wanted, IID_PPV_ARGS(adapter.GetAddressOf())))) return 4;
    DXGI_ADAPTER_DESC1 desc{};
    LARGE_INTEGER driver{};
    if (FAILED(adapter->GetDesc1(&desc)) || !same(wanted, desc.AdapterLuid)
        || (desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) != 0
        || desc.VendorId != expected_vendor || desc.DeviceId != expected_device
        || desc.SubSysId != expected_subsys
        || FAILED(adapter->CheckInterfaceSupport(__uuidof(IDXGIDevice), &driver))
        || static_cast<std::uint64_t>(driver.QuadPart) != expected_driver) return 4;
    ComPtr<ID3D12Device> device;
    if (FAILED(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_12_0,
                                 IID_PPV_ARGS(device.GetAddressOf())))
        || !same(device->GetAdapterLuid(), wanted)) return 4;

    if (!trace.event("root_begin", "\"id\":" + std::to_string(pair.root)
        + ",\"bytes\":148,\"sha256\":\"" + root_digest + "\",\"node\":0" + "," + telemetry(adapter.Get()))) return 5;
    ComPtr<ID3D12RootSignature> root;
    const auto root_hr = device->CreateRootSignature(0, root_bytes.data(), root_bytes.size(),
                                                     IID_PPV_ARGS(root.GetAddressOf()));
    if (!trace.event("root_end", result(root_hr, root.Get() != nullptr))) return 5;
    if (!trace.event("root_post", telemetry(adapter.Get()))) return 5;
    if (root_hr != S_OK || !root) return health(trace, device.Get()) ? 41 : 5;

    if (!trace.event("pso_begin", "\"id\":" + std::to_string(pair.shader)
        + ",\"root\":" + std::to_string(pair.root)
        + ",\"bytes\":" + std::to_string(pair.size) + ",\"sha256\":\"" + shader_digest
        + "\",\"node\":0,\"flags\":0,\"cached\":false" + "," + telemetry(adapter.Get()))) return 5;
    D3D12_COMPUTE_PIPELINE_STATE_DESC pso_desc{};
    pso_desc.pRootSignature = root.Get();
    pso_desc.CS = {shader_bytes.data(), shader_bytes.size()};
    ComPtr<ID3D12PipelineState> pso;
    const auto pso_hr = device->CreateComputePipelineState(&pso_desc, IID_PPV_ARGS(pso.GetAddressOf()));
    if (!trace.event("pso_end", result(pso_hr, pso.Get() != nullptr))
        || !trace.event("pso_post", telemetry(adapter.Get()))
        || !health(trace, device.Get())) return 5;
    return pso_hr == S_OK && pso ? 0 : 42;
}
