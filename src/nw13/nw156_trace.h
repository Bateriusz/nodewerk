#pragma once
// Branch-only Hotel Corridor diagnostic, exact verification-v1 ABI.
#include <cstdio>
#include <cstring>
#include <cstdint>
#include <d3d12.h>
#include <wrl/client.h>
namespace nw::film {
struct Trace156 {
    static constexpr UINT64 kFrame=48ull*27ull*16ull;
    static constexpr UINT64 kSlot=1696ull;
    static constexpr UINT64 kTrace=2ull*24ull*100ull*kSlot+48ull*27ull*128ull;
    static constexpr UINT64 kTotal=kTrace+5ull*kFrame;
    Microsoft::WRL::ComPtr<ID3D12Resource> gpu, zero, read;
    wchar_t path[4096]{};
    unsigned mask=0;
    bool started=false, ended=false;
    static HRESULT FeedbackRoot(ID3D12Device* device, ID3D12RootSignature** root) {
        D3D12_DESCRIPTOR_RANGE ranges[3]{};
        D3D12_ROOT_PARAMETER params[5]{};
        params[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
        params[0].Constants.Num32BitValues=4;
        for (UINT i=0;i<3;++i) {
            ranges[i].RangeType=i==0?D3D12_DESCRIPTOR_RANGE_TYPE_UAV:D3D12_DESCRIPTOR_RANGE_TYPE_SRV;
            ranges[i].NumDescriptors=1;
            ranges[i].BaseShaderRegister=i==2?1u:0u;
            params[i+1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
            params[i+1].DescriptorTable={1,&ranges[i]};
        }
        params[4].ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV;
        params[4].Descriptor.ShaderRegister=1;
        D3D12_ROOT_SIGNATURE_DESC desc{};
        desc.NumParameters=5;desc.pParameters=params;
        Microsoft::WRL::ComPtr<ID3DBlob> blob;
        const HRESULT hr=D3D12SerializeRootSignature(&desc,D3D_ROOT_SIGNATURE_VERSION_1,&blob,nullptr);
        if(FAILED(hr))return hr;
        return device->CreateRootSignature(0,blob->GetBufferPointer(),blob->GetBufferSize(),IID_PPV_ARGS(root));
    }
    static bool Allocate(ID3D12Device* device, UINT64 size, D3D12_HEAP_TYPE type,
                         D3D12_RESOURCE_STATES state, Microsoft::WRL::ComPtr<ID3D12Resource>& out) {
        D3D12_HEAP_PROPERTIES heap{};heap.Type=type;
        D3D12_RESOURCE_DESC desc{};
        desc.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;desc.Width=size;
        desc.Height=1;desc.DepthOrArraySize=1;desc.MipLevels=1;desc.SampleDesc.Count=1;
        desc.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        if(type==D3D12_HEAP_TYPE_DEFAULT)desc.Flags=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
        return SUCCEEDED(device->CreateCommittedResource(&heap,D3D12_HEAP_FLAG_NONE,&desc,state,nullptr,IID_PPV_ARGS(&out)));
    }
    static void Transition(ID3D12GraphicsCommandList* list,ID3D12Resource* resource,
                           D3D12_RESOURCE_STATES from,D3D12_RESOURCE_STATES to) {
        if(from==to)return;
        D3D12_RESOURCE_BARRIER b{};b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        b.Transition={resource,D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,from,to};
        list->ResourceBarrier(1,&b);
    }
    bool Init(ID3D12Device* device) {
        const DWORD length=GetEnvironmentVariableW(L"NODEWERK_NW156_TRACE",path,static_cast<DWORD>(sizeof(path)/sizeof(path[0])));
        if(length==0 || length>=sizeof(path)/sizeof(path[0]))return false;
        if(!Allocate(device,kTrace,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_COPY_DEST,gpu) ||
           !Allocate(device,kTrace,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ,zero) ||
           !Allocate(device,kTotal,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST,read))return false;
        void* data=nullptr;const D3D12_RANGE empty{0,0};
        if(FAILED(zero->Map(0,&empty,&data))||!data)return false;
        std::memset(data,0,static_cast<size_t>(kTrace));
        const D3D12_RANGE written{0,static_cast<SIZE_T>(kTrace)};zero->Unmap(0,&written);
        return true;
    }
    bool Begin(ID3D12GraphicsCommandList* list) {
        if(started||!gpu||!zero||!read)return false;
        started=true;list->CopyBufferRegion(gpu.Get(),0,zero.Get(),0,kTrace);
        Transition(list,gpu.Get(),D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        return true;
    }
    void Bind(ID3D12GraphicsCommandList* list,UINT root) {
        if(root!=1u&&root!=2u)return;
        D3D12_RESOURCE_BARRIER b{};b.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV;b.UAV.pResource=gpu.Get();
        list->ResourceBarrier(1,&b);
        list->SetComputeRootUnorderedAccessView(root==1u?3u:4u,gpu->GetGPUVirtualAddress());
    }
    bool Snapshot(ID3D12GraphicsCommandList* list,ID3D12Resource* resource,D3D12_RESOURCE_STATES state,UINT index) {
        if(!started||ended||!resource||index>=5||(mask&(1u<<index))||
           resource->GetDesc().Dimension!=D3D12_RESOURCE_DIMENSION_BUFFER||
           resource->GetDesc().Width<kFrame)return false;
        Transition(list,resource,state,D3D12_RESOURCE_STATE_COPY_SOURCE);
        list->CopyBufferRegion(read.Get(),kTrace+index*kFrame,resource,0,kFrame);
        Transition(list,resource,D3D12_RESOURCE_STATE_COPY_SOURCE,state);
        mask|=1u<<index;return true;
    }
    bool End(ID3D12GraphicsCommandList* list) {
        if(!started||ended||mask!=31u)return false;
        Transition(list,gpu.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_COPY_SOURCE);
        list->CopyBufferRegion(read.Get(),0,gpu.Get(),0,kTrace);ended=true;return true;
    }
    bool Write() {
        if(!ended||mask!=31u)return false;
        void* data=nullptr;const D3D12_RANGE range{0,static_cast<SIZE_T>(kTotal)};
        if(FAILED(read->Map(0,&range,&data))||!data)return false;
        FILE* file=nullptr;bool ok=false;
        if(_wfopen_s(&file,path,L"wb")==0&&file){
            const auto written=std::fwrite(data,1,static_cast<size_t>(kTotal),file);
            const int closed=std::fclose(file);
            ok=written==kTotal&&closed==0;
        }
        const D3D12_RANGE empty{0,0};read->Unmap(0,&empty);
        if(ok)std::fprintf(stderr,"NW156_TRACE_RETIRED=%llu,%u\n",static_cast<unsigned long long>(kTotal),mask);
        return ok;
    }
};
}
