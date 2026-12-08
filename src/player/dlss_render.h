#pragma once
// Compiled only in the optional Streamline production player.
#include "dlss_vendor.h"
#include "dlss_frame_clock.h"
#include "package/nwp_format.h"
#include <vector>

namespace nw::player {
class GpuStageProfile;

// Fixed during package lifetime. Window resizes change the final display
// target and reset history, not the package's compiled film grid.
class DlssRender {
public:
    bool inspect(const package::Package& package);
    bool active() const { return settings_ != nullptr; }
    bool open(ID3D12Device* device, DlssExtent authoredInput);
    bool allocate(ID3D12Device* device, ID3D12RootSignature* guideRoot,
                  const package::ShaderRecord* guideShader,
                  ID3D12Resource* source, ID3D12Resource* table,
                  ID3D12Resource* prepared, std::uint64_t remainingBytes);
    void updateDisplay(ID3D12Device* device, ID3D12Resource* display);
    bool record(ID3D12GraphicsCommandList* list, std::uint64_t presentationTick,
                GpuStageProfile& profile, UINT instruction, UINT frameSlot);
    void commit();
    void abandon() {
        invalidate();
        terminal_ = true;
    }
    bool terminal() const { return terminal_; }
    void invalidate() {
        clock_.invalidate();
        ready_ = false;
    }
    bool ready() const { return ready_; }
    // Called only after the direct-queue fence owning this slot has retired.
    bool checkRetired(UINT frameSlot);
    void close();
    D3D12_GPU_DESCRIPTOR_HANDLE packedHandle() const { return gpu(1 + PackedOutput); }
    D3D12_GPU_DESCRIPTOR_HANDLE displayHandle() const { return gpu(kDisplayUav); }
    ID3D12Resource* packedImage() const { return planes_[PackedOutput]; }
    DlssExtent target() const { return output_; }
    std::uint64_t allocationBytes() const { return allocation_; }
    static constexpr UINT descriptors = 11;
    DlssVendor vendor;
    const char* stage = "not-initialized";
private:
    const package::ParameterRecord* settings_{};
    const std::vector<std::uint8_t>* scene_{};
    std::vector<std::uint32_t> resetTicks_;
    DlssExtent input_{}, output_{}, groups_{};
    DlssMode mode_{DlssMode::Quality};
    UINT tone_{}, exposure_{}, gamma_{}, increment_{};
    std::uint64_t allocation_{};
    DlssFrameClock clock_;
    std::uint32_t pending_{}, duration_{};
    bool ready_{}, terminal_{}, lastReset_{};
    // Private shader-visible heap: composited source at 0, surface UAVs at
    // 1+Surface (same order as reconstruction_io.hlsl), then external views.
    enum Surface : UINT { Guides, HdrInput, Depth, Motion, HdrOutput, PackedOutput, Bias, SurfaceCount };
    static constexpr UINT kSceneSrv = 8, kPreparedUav = 9, kDisplayUav = 10;
    static constexpr UINT receiptSlots = 3;
    UINT pendingSlot_{};
    bool receiptLive_[receiptSlots]{};
    ID3D12Resource* receipt_{};
    ID3D12DescriptorHeap* heap_{};
    ID3D12Resource* planes_[SurfaceCount]{};
    ID3D12RootSignature* ioRoot_{};
    ID3D12PipelineState* ioPso_[2]{};
    // Root is borrowed from PackagePlayer. The guide PSO is ours.
    ID3D12RootSignature* guideRoot_{};
    ID3D12PipelineState* guidePso_{};
    D3D12_GPU_DESCRIPTOR_HANDLE gpu(UINT index) const;
    D3D12_CPU_DESCRIPTOR_HANDLE cpu(UINT index) const;
};
} // namespace nw::player
