// Narrow hosted NW12A adapter identity. This program never launches a player,
// submits render work, or reads artifacts; it observes the same VM's real WARP.
#include <cstdint>
#include <cstdio>
#include <d3d12.h>
#include <dxgi1_6.h>
#include <wrl/client.h>

using Microsoft::WRL::ComPtr;

int main() {
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter1> adapter;
    ComPtr<ID3D12Device> device;
    DXGI_ADAPTER_DESC1 desc{};
    if (FAILED(CreateDXGIFactory2(0, IID_PPV_ARGS(&factory)))) {
        std::fputs("NW12A_WARP_FACTORY_UNAVAILABLE\n", stderr);
        return 2;
    }
    if (FAILED(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter))) ||
        FAILED(adapter->GetDesc1(&desc)) ||
        (desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) == 0) {
        std::fputs("NW12A_WARP_ENUMERATION_UNAVAILABLE\n", stderr);
        return 3;
    }
    if (FAILED(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_12_0, IID_PPV_ARGS(&device)))) {
        std::fputs("NW12A_WARP_REQUIRED_FEATURE_LEVEL_UNAVAILABLE\n", stderr);
        return 4;
    }
    const auto actual = device->GetAdapterLuid();
    if (actual.HighPart != desc.AdapterLuid.HighPart || actual.LowPart != desc.AdapterLuid.LowPart ||
        (actual.HighPart == 0 && actual.LowPart == 0)) {
        std::fputs("NW12A_WARP_ADAPTER_IDENTITY_MISMATCH\n", stderr);
        return 5;
    }
    std::printf(
        "{\"v\":1,\"method\":\"EnumWarpAdapter\",\"software\":true,\"feature_level\":\"12_0\","
        "\"adapter_luid\":\"%08X:%08X\"}\n",
        static_cast<unsigned int>(static_cast<std::uint32_t>(actual.HighPart)),
        static_cast<unsigned int>(actual.LowPart));
    return 0;
}
