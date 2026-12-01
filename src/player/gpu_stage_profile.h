#pragma once

// Explicit fixed-tick or supplied tick-sequence diagnostic. One query/readback allocation at init;
// the caller waits for the existing retirement fence before reading or
// reusing the slots. Never used by normal playback or ETW qualification.
#include <d3d12.h>
#include <cstdint>
#include <cstdio>
#include <vector>

namespace nw::player {
class GpuStageProfile {
public:
    static constexpr UINT kInvalid = 0xffffffffu;
    GpuStageProfile() = default;
    GpuStageProfile(const GpuStageProfile&) = delete;
    GpuStageProfile& operator=(const GpuStageProfile&) = delete;
    ~GpuStageProfile() { Reset(); }

    // Explicitly release before the parent device; destructor is a fallback.
    void Reset() noexcept {
        if (readback_) readback_->Release();
        if (heap_) heap_->Release();
        readback_ = nullptr;
        heap_ = nullptr;
        allocation_bytes_ = 0u;
        frequency_ = 0u;
        count_ = 0u;
        records_.clear();
    }

    bool Initialize(ID3D12Device* device, ID3D12CommandQueue* queue,
                    std::uint64_t spans) {
        if (!device || !queue || spans == 0 || spans > kInvalid / 2u ||
            FAILED(queue->GetTimestampFrequency(&frequency_)) || !frequency_)
            return false;
        D3D12_QUERY_HEAP_DESC query{};
        query.Type = D3D12_QUERY_HEAP_TYPE_TIMESTAMP;
        query.Count = static_cast<UINT>(spans * 2u);
        if (FAILED(device->CreateQueryHeap(&query, IID_PPV_ARGS(&heap_))) || !heap_)
            return false;
        D3D12_HEAP_PROPERTIES props{};
        props.Type = D3D12_HEAP_TYPE_READBACK;
        D3D12_RESOURCE_DESC desc{};
        desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
        desc.Width = std::uint64_t(query.Count) * sizeof(UINT64);
        desc.Height = 1u;
        desc.DepthOrArraySize = 1u;
        desc.MipLevels = 1u;
        desc.Format = DXGI_FORMAT_UNKNOWN;
        desc.SampleDesc.Count = 1u;
        desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        const auto info = device->GetResourceAllocationInfo(0u, 1u, &desc);
        if (!info.SizeInBytes || info.SizeInBytes == UINT64_MAX ||
            FAILED(device->CreateCommittedResource(
                &props, D3D12_HEAP_FLAG_NONE, &desc,
                D3D12_RESOURCE_STATE_COPY_DEST, nullptr, IID_PPV_ARGS(&readback_))) ||
            !readback_) return false;
        allocation_bytes_ = info.SizeInBytes;
        records_.resize(static_cast<std::size_t>(spans));
        return true;
    }

    std::uint64_t allocation_bytes() const noexcept { return allocation_bytes_; }
    bool enabled() const noexcept { return readback_ != nullptr; }

    void Start(ID3D12GraphicsCommandList* list, std::uint64_t frame,
               std::uint64_t tick) noexcept {
        if (!enabled()) return;
        count_ = 0u;
        invalid_ = false;
        frame_ = frame;
        tick_ = tick;
        Begin(list, "frame", kInvalid, 0u, tick);
    }

    UINT Begin(ID3D12GraphicsCommandList* list, const char* kind,
               UINT instruction, UINT shader, std::uint64_t stage_tick) noexcept {
        if (!enabled()) return kInvalid;
        if (count_ >= records_.size()) {
            invalid_ = true;
            return kInvalid;
        }
        const UINT slot = count_++;
        records_[slot] = {kind, instruction, shader, stage_tick, false};
        list->EndQuery(heap_, D3D12_QUERY_TYPE_TIMESTAMP, slot * 2u);
        return slot;
    }

    void End(ID3D12GraphicsCommandList* list, UINT slot) noexcept {
        if (!enabled()) return;
        if (slot >= count_ || records_[slot].closed) {
            invalid_ = true;
            return;
        }
        list->EndQuery(heap_, D3D12_QUERY_TYPE_TIMESTAMP, slot * 2u + 1u);
        records_[slot].closed = true;
    }

    bool Resolve(ID3D12GraphicsCommandList* list) noexcept {
        if (!enabled()) return true;
        End(list, 0u);
        if (invalid_ || count_ == 0u) return false;
        for (UINT i = 0; i < count_; ++i)
            if (!records_[i].closed) return false;
        list->ResolveQueryData(heap_, D3D12_QUERY_TYPE_TIMESTAMP, 0u,
                               count_ * 2u, readback_, 0u);
        return true;
    }

    // Only call after successful retirement of the exact submitted list.
    bool Report() noexcept {
        if (!enabled()) return true;
        void* mapped = nullptr;
        const D3D12_RANGE read{0u, static_cast<SIZE_T>(count_) * 2u * sizeof(UINT64)};
        if (FAILED(readback_->Map(0u, &read, &mapped)) || !mapped)
            return false;
        const auto* values = static_cast<const UINT64*>(mapped);
        bool valid = count_ > 0u && values[1] > values[0];
        UINT64 previous = values[0];
        for (UINT i = 1; valid && i < count_; ++i) {
            const UINT64 begin = values[i*2u], end = values[i*2u+1u];
            valid = begin >= previous && end >= begin && end <= values[1];
            previous = end;
        }
        if (valid) {
            for (UINT i = 0; i < count_; ++i) {
                const auto& r = records_[i];
                std::printf("NW_GPU_STAGE_V1=%llu,%llu,%s,%u,%u,%llu,%llu,%llu,%llu\n",
                    static_cast<unsigned long long>(frame_),
                    static_cast<unsigned long long>(tick_), r.kind, r.instruction, r.shader,
                    static_cast<unsigned long long>(r.tick),
                    static_cast<unsigned long long>(values[i*2u]),
                    static_cast<unsigned long long>(values[i*2u+1u]),
                    static_cast<unsigned long long>(frequency_));
            }
        }
        const D3D12_RANGE empty{0u, 0u};
        readback_->Unmap(0u, &empty);
        return valid;
    }

private:
    struct Record {
        const char* kind = nullptr;
        UINT instruction = 0, shader = 0;
        std::uint64_t tick = 0;
        bool closed = false;
    };
    ID3D12QueryHeap* heap_ = nullptr;
    ID3D12Resource* readback_ = nullptr;
    UINT64 frequency_ = 0;
    std::uint64_t allocation_bytes_ = 0;
    std::vector<Record> records_;
    UINT count_ = 0;
    bool invalid_ = false;
    std::uint64_t frame_ = 0, tick_ = 0;
};
} // namespace nw::player
