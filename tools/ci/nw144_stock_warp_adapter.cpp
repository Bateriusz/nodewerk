// Read-only DXGI enumeration for the private stock v1 feasibility probe.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <dxgi1_4.h>
#include <wrl/client.h>
#include <cstdio>

using Microsoft::WRL::ComPtr;

static bool Software(const DXGI_ADAPTER_DESC1& d) {
    return (d.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) != 0;
}
static bool SameLuid(const DXGI_ADAPTER_DESC1& a, const DXGI_ADAPTER_DESC1& b) {
    return a.AdapterLuid.HighPart == b.AdapterLuid.HighPart &&
           a.AdapterLuid.LowPart == b.AdapterLuid.LowPart;
}
static bool SameIdentity(const DXGI_ADAPTER_DESC1& a, const DXGI_ADAPTER_DESC1& b) {
    return SameLuid(a,b) && a.VendorId == b.VendorId && a.DeviceId == b.DeviceId &&
           a.SubSysId == b.SubSysId && a.Revision == b.Revision && Software(a) == Software(b);
}
static void Emit(const DXGI_ADAPTER_DESC1& d) {
    std::printf("{\"high\":%lu,\"low\":%lu,\"vendor\":%u,\"device\":%u,"
                "\"subsystem\":%u,\"revision\":%u,\"software\":%s}",
                static_cast<unsigned long>(d.AdapterLuid.HighPart),
                static_cast<unsigned long>(d.AdapterLuid.LowPart),
                static_cast<unsigned>(d.VendorId), static_cast<unsigned>(d.DeviceId),
                static_cast<unsigned>(d.SubSysId), static_cast<unsigned>(d.Revision),
                Software(d) ? "true" : "false");
}
int main() {
    ComPtr<IDXGIFactory4> factory;
    if (FAILED(CreateDXGIFactory2(0, IID_PPV_ARGS(factory.GetAddressOf()))) || !factory)
        return 2;
    ComPtr<IDXGIAdapter1> warp;
    if (FAILED(factory->EnumWarpAdapter(IID_PPV_ARGS(warp.GetAddressOf()))) || !warp)
        return 3;
    DXGI_ADAPTER_DESC1 desc{};
    if (FAILED(warp->GetDesc1(&desc)) || !Software(desc))
        return 4;
    DXGI_ADAPTER_DESC1 match{};
    unsigned enumerated = 0, matches = 0;
    for (unsigned index = 0; index <= 256; ++index) {
        ComPtr<IDXGIAdapter1> adapter;
        const HRESULT hr = factory->EnumAdapters1(index, adapter.GetAddressOf());
        if (hr == DXGI_ERROR_NOT_FOUND)
            break;
        if (index == 256 || FAILED(hr) || !adapter)
            return 5;
        ++enumerated;
        DXGI_ADAPTER_DESC1 candidate{};
        if (FAILED(adapter->GetDesc1(&candidate)))
            return 5;
        if (SameLuid(desc, candidate)) {
            if (!SameIdentity(desc, candidate) || ++matches != 1)
                return 6;
            match = candidate;
        }
    }
    if (matches != 1)
        return 6;
    std::fputs("{\"schema\":1,\"warp\":", stdout);
    Emit(desc);
    std::fputs(",\"matches\":[", stdout);
    Emit(match);
    std::printf("],\"enumerated\":%u}\n", enumerated);
    return std::ferror(stdout) ? 5 : 0;
}
