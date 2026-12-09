// Read-only WARP device/capability scout. No renderer, command queue or child launch.
#if !defined(_M_X64) || defined(_M_ARM64EC)
#error NW160 requires native Windows x64
#endif
#include "contract.hpp"
#include <iostream>
#include <utility>
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_4.h>
#include <wrl/client.h>

namespace {
using namespace nw160;
using Microsoft::WRL::ComPtr;
void ok(HRESULT hr, const char* stage) {
    if (hr != S_OK) {
        std::cerr << stage << " HRESULT=" << static_cast<U32>(hr) << '\n';
        throw Error(stage);
    }
}
Adapter descriptor(IDXGIAdapter1* a) {
    need(a != nullptr, "enumeration.null_adapter");
    DXGI_ADAPTER_DESC1 d{};
    ok(a->GetDesc1(&d),"enumeration.GetDesc1");
    return {static_cast<U32>(d.AdapterLuid.HighPart), d.AdapterLuid.LowPart, d.VendorId, d.DeviceId,
            (d.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) != 0};
}
class WindowsSource {
    ComPtr<IDXGIFactory4> factory_;
    ComPtr<IDXGIAdapter1> warp_;
    ComPtr<ID3D12Device> device_;
public:
    Adapter warp() {
        ok(CreateDXGIFactory1(IID_PPV_ARGS(factory_.GetAddressOf())), "factory.CreateDXGIFactory1");
        need(factory_.Get()!=nullptr,"factory.null");
        ok(factory_->EnumWarpAdapter(IID_PPV_ARGS(warp_.GetAddressOf())), "warp.EnumWarpAdapter");
        return descriptor(warp_.Get());
    }
    std::optional<Adapter> next(U32 index) {
        ComPtr<IDXGIAdapter1> candidate;
        const HRESULT hr = factory_->EnumAdapters1(index,candidate.GetAddressOf());
        if (hr == DXGI_ERROR_NOT_FOUND) return std::nullopt;
        ok(hr,"enumeration.EnumAdapters1");
        return descriptor(candidate.Get());
    }
    U32 create_fl12() {
        return static_cast<U32>(D3D12CreateDevice(warp_.Get(),D3D_FEATURE_LEVEL_12_0,
                                                   IID_PPV_ARGS(device_.GetAddressOf())));
    }
    std::pair<U32,U32> device_luid() {
        need(device_.Get()!=nullptr,"device.null");
        const LUID id=device_->GetAdapterLuid();
        return {static_cast<U32>(id.HighPart),id.LowPart};
    }
    Query feature(Feature f) {
        if (f == Feature::sm) {
            D3D12_FEATURE_DATA_SHADER_MODEL v{D3D_SHADER_MODEL_6_5};
            const auto hr=device_->CheckFeatureSupport(D3D12_FEATURE_SHADER_MODEL,&v,sizeof(v));
            return {static_cast<U32>(hr),static_cast<U32>(v.HighestShaderModel)};
        }
        if (f == Feature::mesh) {
            D3D12_FEATURE_DATA_D3D12_OPTIONS7 v{};
            const auto hr=device_->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS7,&v,sizeof(v));
            return {static_cast<U32>(hr),static_cast<U32>(v.MeshShaderTier)};
        }
        D3D12_FEATURE_DATA_D3D12_OPTIONS5 v{};
        const auto hr=device_->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS5,&v,sizeof(v));
        return {static_cast<U32>(hr),static_cast<U32>(v.RaytracingTier)};
    }
};
}
int main(int argc, char** argv) {
    try {
        const auto expected = nw160::origin(argc,argv);
        WindowsSource source;
        const auto bytes=nw160::collect(source,expected);
        std::cout << bytes << std::flush;
        return std::cout ? 0 : 1;
    } catch (const std::exception& e) {
        std::cerr << "NW160_SCOUT_FAILED " << e.what() << '\n';
        return 1;
    }
}
