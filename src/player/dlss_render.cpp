#include "dlss_render.h"
#include "gpu_stage_profile.h"
#include "nw17_dlss_inputs_dxil.h"
#include "nw17_dlss_output_dxil.h"
#include <algorithm>
#include <bit>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <string_view>

namespace nw::player {
namespace {
constexpr auto uav = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
constexpr auto srv = D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
template<class T> void release(T*& object) {
    if (object) {
        object->Release();
        object = nullptr;
    }
}
void transition(ID3D12GraphicsCommandList* commands, ID3D12Resource* resource,
                D3D12_RESOURCE_STATES before, D3D12_RESOURCE_STATES after) {
    D3D12_RESOURCE_BARRIER b{};
    b.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    b.Transition = {resource, D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES, before, after};
    commands->ResourceBarrier(1, &b);
}
void orderWrites(ID3D12GraphicsCommandList* commands) {
    D3D12_RESOURCE_BARRIER b{};
    b.Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
    commands->ResourceBarrier(1, &b);
}
bool validExtent(DlssExtent e) {
    return e.width && e.height && e.width <= D3D12_REQ_TEXTURE2D_U_OR_V_DIMENSION &&
        e.height <= D3D12_REQ_TEXTURE2D_U_OR_V_DIMENSION &&
        static_cast<std::uint64_t>(e.width)*e.height <= (UINT32_MAX-8u)/16u;
}
UINT bits(float value) { return std::bit_cast<UINT>(value); }
float asFloat(UINT word) { return std::bit_cast<float>(word); }
} // namespace

bool DlssRender::inspect(const package::Package& pkg) {
    stage = "reconstruction-settings";
    unsigned seen = 0;
    for (const auto& par : pkg.parameters) {
        constexpr char prefix[] = "nw17.reconstruction.";
        if (par.type == "film_scene_v1") scene_ = &par.value;
        const bool extra = par.name.rfind("nw17.transport_reset.", 0) == 0;
        if (!extra && par.name.rfind(prefix, 0) != 0) continue;
        if (par.type != "uint" || par.phase != "initialization" || par.component_count != 1 || par.value.size() != 4) return false;
        UINT v;
        std::memcpy(&v, par.value.data(), 4);
        if (extra) {
            resetTicks_.push_back(v);
            continue;
        }
        const std::string_view key = std::string_view(par.name).substr(sizeof(prefix) - 1);
        unsigned field = 0;
        if (key == "version") {
            if (v != 1) return false;
            settings_ = &par;
            field = 1;
        } else if (key == "mode") {
            if (v != 1 && v != 2) return false;
            mode_ = v == 1 ? DlssMode::Quality : DlssMode::Dlaa;
            field = 2;
        } else if (key == "width") {
            output_.width = v;
            field = 4;
        } else if (key == "height") {
            output_.height = v;
            field = 8;
        } else if (key == "tone_enabled") {
            if (v>1) return false;
            tone_ = v;
            field = 16;
        } else if (key == "exposure") {
            if (!std::isfinite(asFloat(v))||asFloat(v)<0) return false;
            exposure_ = v;
            field = 32;
        } else if (key == "gamma") {
            if (!std::isfinite(asFloat(v))||asFloat(v) <= 0) return false;
            gamma_ = v;
            field = 64;
        } else return false;
        if (seen&field) return false;
        seen |= field;
    }
    std::sort(resetTicks_.begin(), resetTicks_.end());
    if (!seen) return resetTicks_.empty();
    if (scene_) duration_ = DlssCameraDuration(*scene_);
    if (seen != 127 || !duration_ || !validExtent(output_)) return false;
    // The exported NFS1 production arm uses compute, copy and History only.
    // Rebinding its compute state is sufficient; do not silently admit a
    // mixed raster command stream whose graphics state an SDK can invalidate.
    unsigned presents = 0;
    for (const auto& instruction : pkg.frame) {
        const auto& op = instruction.opcode;
        if (op == "frame.present") ++presents;
        if (op.find("graphics") != std::string::npos || op == "frame.draw" ||
            op == "frame.execute_indirect" || op == "frame.set_render_targets")
            return false;
    }
    return presents == 1; // one SDK frame token and one proxy Present per submission
}

bool DlssRender::open(ID3D12Device* device, DlssExtent authoredInput) {
    stage = "streamline-init-or-feature";
    if (!vendor.initialize(device) || !vendor.configure(mode_, output_, input_)) return false;
    stage = "sdk-optimal-input-extent-does-not-match-compiled-film";
    return validExtent(input_) && input_.width == authoredInput.width && input_.height == authoredInput.height;
}

D3D12_GPU_DESCRIPTOR_HANDLE DlssRender::gpu(UINT i) const {
    auto h = heap_->GetGPUDescriptorHandleForHeapStart();
    h.ptr += static_cast<UINT64>(increment_)*i;
    return h;
}

D3D12_CPU_DESCRIPTOR_HANDLE DlssRender::cpu(UINT i) const {
    auto h = heap_->GetCPUDescriptorHandleForHeapStart();
    h.ptr += static_cast<SIZE_T>(increment_)*i;
    return h;
}

bool DlssRender::allocate(ID3D12Device* device, ID3D12RootSignature* guideRoot,
                          const package::ShaderRecord* shader,
                          ID3D12Resource* source, ID3D12Resource* table,
                          ID3D12Resource* prepared, std::uint64_t remainingBytes) {
    stage = "reconstruction-guide-bindings";
    if (!guideRoot || !shader || shader->target != "cs_6_0" || shader->root_signature_id != 1 ||
       shader->thread_group_x != 8 || shader->thread_group_y != 8 || shader->thread_group_z != 1 ||
       !source || !table || !prepared) return false;
    guideRoot_ = guideRoot;
    groups_ = {shader->thread_group_x, shader->thread_group_y};
    D3D12_COMPUTE_PIPELINE_STATE_DESC guide{};
    guide.pRootSignature = guideRoot;
    guide.CS = {shader->blob.data(), shader->blob.size()};
    if (FAILED(device->CreateComputePipelineState(&guide, IID_PPV_ARGS(&guidePso_)))) return false;
    stage = "reconstruction-resources";
    D3D12_DESCRIPTOR_HEAP_DESC hd{};
    hd.Type = D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;
    hd.NumDescriptors = descriptors;
    hd.Flags = D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
    if (FAILED(device->CreateDescriptorHeap(&hd, IID_PPV_ARGS(&heap_)))) return false;
    increment_ = device->GetDescriptorHandleIncrementSize(hd.Type);
    // Never use a shader-visible heap as a CopyDescriptors source.
    for (UINT slot: {0u, kPreparedUav}) {
        auto* resource = slot == 0 ? source : prepared;
        D3D12_UNORDERED_ACCESS_VIEW_DESC view{};
        view.Format = DXGI_FORMAT_R32_TYPELESS;
        view.ViewDimension = D3D12_UAV_DIMENSION_BUFFER;
        view.Buffer.Flags = D3D12_BUFFER_UAV_FLAG_RAW;
        view.Buffer.NumElements = static_cast<UINT>(resource->GetDesc().Width/4);
        device->CreateUnorderedAccessView(resource, nullptr, &view, cpu(slot));
    }
    D3D12_SHADER_RESOURCE_VIEW_DESC scene{};
    scene.Format = DXGI_FORMAT_R32_UINT;
    scene.ViewDimension = D3D12_SRV_DIMENSION_BUFFER;
    scene.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
    scene.Buffer.NumElements = static_cast<UINT>(table->GetDesc().Width/4);
    device->CreateShaderResourceView(table, &scene, cpu(kSceneSrv));
    constexpr DXGI_FORMAT formats[] = {DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_R16G16B16A16_FLOAT,
        DXGI_FORMAT_R32_FLOAT, DXGI_FORMAT_R32G32_FLOAT, DXGI_FORMAT_R16G16B16A16_FLOAT, DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_R32_FLOAT};
    D3D12_RESOURCE_DESC desc[SurfaceCount]{};
    for (UINT i = 0;i<SurfaceCount;++i) {
        auto& d = desc[i];
        const auto e = (i == HdrOutput || i == PackedOutput) ? output_ : input_;
        const bool buffer = i == Guides || i == PackedOutput;
        d.Dimension = buffer ? D3D12_RESOURCE_DIMENSION_BUFFER:D3D12_RESOURCE_DIMENSION_TEXTURE2D;
        d.Width = buffer ? static_cast<UINT64>(e.width)*e.height*16u+(i == PackedOutput ? 8u : 0u):e.width;
        d.Height = buffer ? 1u : e.height;
        d.DepthOrArraySize = d.MipLevels = 1;
        d.Format = formats[i];
        d.SampleDesc.Count = 1;
        d.Flags = D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
        d.Layout = buffer ? D3D12_TEXTURE_LAYOUT_ROW_MAJOR:D3D12_TEXTURE_LAYOUT_UNKNOWN;
        const auto info = device->GetResourceAllocationInfo(0, 1, &d);
        if (!info.SizeInBytes || info.SizeInBytes == UINT64_MAX) return false;
        allocation_ += info.SizeInBytes;
        if (!buffer) {
            D3D12_FEATURE_DATA_FORMAT_SUPPORT support{};
            support.Format = formats[i];
            if (FAILED(device->CheckFeatureSupport(D3D12_FEATURE_FORMAT_SUPPORT, &support, sizeof(support))) ||
               !(support.Support2&D3D12_FORMAT_SUPPORT2_UAV_TYPED_STORE) ||
               (i == HdrOutput && !(support.Support2&D3D12_FORMAT_SUPPORT2_UAV_TYPED_LOAD))) return false;
        }
    }
    D3D12_RESOURCE_DESC receiptDesc{};
    receiptDesc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    receiptDesc.Width = 2u*sizeof(UINT)*receiptSlots;
    receiptDesc.Height = 1;
    receiptDesc.DepthOrArraySize = receiptDesc.MipLevels = 1;
    receiptDesc.SampleDesc.Count = 1;
    receiptDesc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    const auto receiptCost = device->GetResourceAllocationInfo(0, 1, &receiptDesc);
    if (!receiptCost.SizeInBytes || receiptCost.SizeInBytes == UINT64_MAX) return false;
    allocation_ += receiptCost.SizeInBytes;
    if (allocation_>remainingBytes) {
        stage = "reconstruction-memory-budget";
        return false;
    }
    D3D12_HEAP_PROPERTIES readback{};
    readback.Type = D3D12_HEAP_TYPE_READBACK;
    readback.CreationNodeMask = readback.VisibleNodeMask = 1;
    if (FAILED(device->CreateCommittedResource(&readback, D3D12_HEAP_FLAG_NONE, &receiptDesc,
        D3D12_RESOURCE_STATE_COPY_DEST, nullptr, IID_PPV_ARGS(&receipt_)))) return false;
    for (UINT i = 0;i<SurfaceCount;++i) {
        const auto& d = desc[i];
        const bool buffer = i == Guides || i == PackedOutput;
        D3D12_HEAP_PROPERTIES hp{};
        hp.Type = D3D12_HEAP_TYPE_DEFAULT;
        hp.CreationNodeMask = hp.VisibleNodeMask = 1;
        if (FAILED(device->CreateCommittedResource(&hp, D3D12_HEAP_FLAG_NONE, &d, uav, nullptr, IID_PPV_ARGS(&planes_[i])))) return false;
        D3D12_UNORDERED_ACCESS_VIEW_DESC view{};
        view.Format = buffer ? DXGI_FORMAT_R32_TYPELESS:d.Format;
        view.ViewDimension = buffer ? D3D12_UAV_DIMENSION_BUFFER:D3D12_UAV_DIMENSION_TEXTURE2D;
        if (buffer) {
            view.Buffer.NumElements = static_cast<UINT>(d.Width/4);
            view.Buffer.Flags = D3D12_BUFFER_UAV_FLAG_RAW;
        }
        device->CreateUnorderedAccessView(planes_[i], nullptr, &view, cpu(i+1));
    }
    stage = "reconstruction-transfer-pipelines";
    if (FAILED(device->CreateRootSignature(0, nw17_dlss_inputs_dxil, sizeof(nw17_dlss_inputs_dxil), IID_PPV_ARGS(&ioRoot_)))) return false;
    const D3D12_SHADER_BYTECODE code[] = {{nw17_dlss_inputs_dxil, sizeof(nw17_dlss_inputs_dxil)},
        {nw17_dlss_output_dxil, sizeof(nw17_dlss_output_dxil)}};
    for (UINT i = 0;i<2;++i) {
        D3D12_COMPUTE_PIPELINE_STATE_DESC p{};
        p.pRootSignature = ioRoot_;
        p.CS = code[i];
        if (FAILED(device->CreateComputePipelineState(&p, IID_PPV_ARGS(&ioPso_[i])))) return false;
    }
    return true;
}

void DlssRender::updateDisplay(ID3D12Device* d, ID3D12Resource* display) {
    if (heap_ && display) d->CreateUnorderedAccessView(display, nullptr, nullptr, cpu(kDisplayUav));
}

bool DlssRender::record(ID3D12GraphicsCommandList* list, std::uint64_t presentationTick, GpuStageProfile& profile, UINT instruction, UINT frameSlot) {
    if (frameSlot >= receiptSlots) return false;
    pendingSlot_ = frameSlot;
    // All film color/guide shaders clamp at the authored NFS1 end. Stateless
    // films have no fixed-tick authored History metadata to consult.
    const auto tick = static_cast<std::uint32_t>((std::min<std::uint64_t>)(presentationTick, duration_));
    ready_ = false;
    pending_ = tick;
    stage = "guide-camera";
    const bool reset = clock_.resetAt(tick, clock_.last != DlssFrameClock::invalid &&
        DlssCameraRequiresReset(*scene_, clock_.last, tick, resetTicks_));
    DlssFrame frame{};
    if (!BuildDlssCamera(*scene_, tick, reset ? tick : clock_.last, frame.camera)) return false;
    lastReset_ = reset;
    frame.reset = reset;
    frame.jitterX = DlssJitter(tick, 7);
    frame.jitterY = DlssJitter(tick, 11);
    const UINT g[] = {tick, reset ? UINT32_MAX : clock_.last, bits(frame.jitterX), bits(frame.jitterY)};
    const auto guideSpan = profile.Begin(list, "reconstruction_guides", instruction, 0, tick);
    orderWrites(list); // includes final package composite and prepared BVH/scene
    list->SetDescriptorHeaps(1, &heap_);
    list->SetComputeRootSignature(guideRoot_);
    list->SetComputeRoot32BitConstants(0, 4, g, 0);
    list->SetComputeRootDescriptorTable(1, gpu(1 + Guides));
    list->SetComputeRootDescriptorTable(2, gpu(kSceneSrv));
    list->SetComputeRootDescriptorTable(3, gpu(kPreparedUav));
    list->SetPipelineState(guidePso_);
    list->Dispatch((input_.width+groups_.width-1)/groups_.width, (input_.height+groups_.height-1)/groups_.height, 1);
    orderWrites(list);
    profile.End(list, guideSpan);
    const auto inputSpan = profile.Begin(list, "reconstruction_inputs", instruction, 0, tick);
    auto transfer = [&](UINT pass, DlssExtent e, UINT operation) {
        const UINT constants[] = {e.width, e.height, operation, exposure_, gamma_};
        list->SetDescriptorHeaps(1, &heap_);
        list->SetComputeRootSignature(ioRoot_);
        list->SetComputeRoot32BitConstants(0, 5, constants, 0);
        list->SetComputeRootDescriptorTable(1, gpu(0));
        list->SetPipelineState(ioPso_[pass]);
        list->Dispatch((e.width+7)/8, (e.height+7)/8, 1);
    };
    // Some upstream failures are initially reported through the asynchronous
    // vendor log. Never consume a retained previous-frame surface as success.
    transfer(1, output_, 2u);
    orderWrites(list);
    transfer(0, input_, output_.width*output_.height*16u);
    orderWrites(list);
    for (UINT i = HdrInput;i <= Motion;++i) transition(list, planes_[i], uav, srv);
    transition(list, planes_[Bias], uav, srv);
    profile.End(list, inputSpan);
    const auto evalSpan = profile.Begin(list, "reconstruction_sdk", instruction, 0, tick);
    frame.color = planes_[HdrInput];
    frame.depth = planes_[Depth];
    frame.motion = planes_[Motion];
    frame.output = planes_[HdrOutput];
    frame.bias = planes_[Bias];
    frame.biasState = srv;
    frame.colorState = frame.depthState = frame.motionState = srv;
    frame.outputState = uav;
    stage = "slEvaluateFeature";
    if (!vendor.evaluate(list, frame)) return false; // caller discards the non-submitted list
    profile.End(list, evalSpan);
    const auto outputSpan = profile.Begin(list, "reconstruction_output", instruction, 0, tick);
    orderWrites(list); // SDK's output UAV must precede the transfer read
    for (UINT i = HdrInput;i <= Motion;++i) transition(list, planes_[i], srv, uav);
    transition(list, planes_[Bias], srv, uav);
    transfer(1, output_, tone_);
    orderWrites(list);
    // A preallocated pair of words catches input-range and partial vendor
    // output failure on normal playback too. No extra per-frame GPU wait:
    // reuse the package frame slot's existing retirement fence.
    transition(list, planes_[PackedOutput], uav, D3D12_RESOURCE_STATE_COPY_SOURCE);
    list->CopyBufferRegion(receipt_, 2u*sizeof(UINT)*frameSlot, planes_[PackedOutput],
        static_cast<UINT64>(output_.width)*output_.height*16u, 2u*sizeof(UINT));
    transition(list, planes_[PackedOutput], D3D12_RESOURCE_STATE_COPY_SOURCE, uav);
    profile.End(list, outputSpan);
    return true;
}

void DlssRender::commit() {
    if (lastReset_) {
        std::fprintf(stderr,
            "NW17_SDK_FRAME mode=%s input=%ux%u output=%ux%u tick=%u previous_sdk_tick=%u reset=1 stage=%s result=%d\n",
            mode_ == DlssMode::Dlaa ? "DLAA" : "DLSS_QUALITY", input_.width, input_.height, output_.width, output_.height,
            pending_, clock_.last, vendor.stage(), static_cast<int>(vendor.result()));
    }
    clock_.commit(pending_);
    ready_ = true;
    receiptLive_[pendingSlot_] = true;
}

bool DlssRender::checkRetired(UINT slot) {
    if (slot >= receiptSlots) {
        stage = "reconstruction_receipt_slot_invalid";
        return false;
    }
    if (!receiptLive_[slot]) return true;
    receiptLive_[slot] = false;
    void* mapped = nullptr;
    const SIZE_T offset = 2u*sizeof(UINT)*slot;
    D3D12_RANGE read{offset, offset+2u*sizeof(UINT)};
    if (FAILED(receipt_->Map(0, &read, &mapped)) || !mapped) {
        stage = "reconstruction_receipt_read_failed";
        abandon();
        return false;
    }
    UINT failure[2]{};
    std::memcpy(failure, static_cast<const std::uint8_t*>(mapped)+offset, sizeof(failure));
    D3D12_RANGE noWrites{0, 0};
    receipt_->Unmap(0, &noWrites);
    if (failure[0] || failure[1]) {
        stage = failure[0] ? "reconstruction_input_hdr_out_of_range" : "vendor_output_incomplete";
        abandon();
        return false;
    }
    return true;
}

void DlssRender::close() {
    vendor.shutdown();
    for (auto& p:ioPso_) release(p);
    release(receipt_);
    release(guidePso_);
    release(ioRoot_);
    for (auto& r:planes_) release(r);
    release(heap_);
}
} // namespace nw::player
