#pragma once

// Windows-only optional plug-in boundary. No Streamline/NGX types or imports
// leak through this header. Common does not compile or link the implementation.
#include "dlss_camera.h"
#include <cstdint>
#include <d3d12.h>
#include <dxgi1_4.h>

namespace nw::player {
enum class DlssMode { Quality, Dlaa };
struct DlssExtent { std::uint32_t width{}, height{}; };

struct DlssFrame {
    ID3D12Resource* color{};    // pre-tonemap linear HDR at input extent
    ID3D12Resource* depth{};    // [0,1] non-reversed projective depth, R32F
    ID3D12Resource* motion{};   // unjittered current -> previous UV, RG16F/RG32F
    ID3D12Resource* bias{};     // R32F current-color confidence hint: 1 for reactive/disoccluded pixels
    ID3D12Resource* output{};   // linear HDR at output extent; separate UAV
    DlssCamera camera{};
    float jitterX{}, jitterY{}; // actual input-pixel sampling offset
    bool reset{};
    // Exact state of each whole resource BEFORE evaluation. These do not
    // replace caller-owned ordering/UAV barriers or post-eval pipeline rebind.
    D3D12_RESOURCE_STATES colorState{}, depthState{}, motionState{}, biasState{}, outputState{};
};

class DlssVendor {
public:
    DlssVendor() = default;
    DlssVendor(const DlssVendor&) = delete;
    DlssVendor& operator=(const DlssVendor&) = delete;
    // Call before creating the first vendor swapchain, after making the native
    // device. Looks only in the versioned 'streamline' directory beside the EXE.
    bool initialize(ID3D12Device* device);
    bool configure(DlssMode mode, DlssExtent output, DlssExtent& input);
    bool createSwapchain(IDXGIFactory4* factory, ID3D12CommandQueue* queue, HWND hwnd,
                         const DXGI_SWAP_CHAIN_DESC1& desc, IDXGISwapChain3** swap);
    bool prepareHeadless(IDXGIFactory4* factory, ID3D12CommandQueue* queue);
    bool presentHeadless(); // after each submitted SDK frame, never a readback source
    bool evaluate(ID3D12GraphicsCommandList* commands, const DlssFrame& frame);
    // Host releases all visible proxy swapchains + waits for GPU completion
    // before shutdown, resize/configuration change or resource destruction.
    void shutdown();
    const char* stage() const { return stage_; }
    std::int32_t result() const { return result_; } // sl::Result or HRESULT for stage
private:
    struct Impl;
    Impl* impl_{};
    const char* stage_{"not-initialized"};
    std::int32_t result_{};
    bool fail(const char* stage, std::int32_t result);
};
} // namespace nw::player
