#pragma once

// Compiled only by the optional whole-film comparison player. The NWP's
// original shader, root and dispatch records remain the Common contract.
#include "whole_film_dxr.h"
#include "whole_film_dxr_root.h"
#include "nw13/inline_ray_prebuild.h"
#include <d3d12.h>
#include <wrl/client.h>
#include <array>
#include <cstdio>
#include <limits>
#include <vector>

namespace nw::player::whole_dxr {
using Microsoft::WRL::ComPtr;

struct Capability {
    bool sm65=false,tier11=false,device5=false;
    HRESULT error=S_OK;
    const char* operation=nullptr;
    bool supported() const { return sm65 && tier11 && device5; }
};
inline Capability QueryCapability(ID3D12Device* device) {
    if(!device) return {};
    ComPtr<ID3D12Device5> device5;
    D3D12_FEATURE_DATA_SHADER_MODEL sm{D3D_SHADER_MODEL_6_5};
    D3D12_FEATURE_DATA_D3D12_OPTIONS5 options{};
    Capability cap;
    const auto hr_sm=device->CheckFeatureSupport(D3D12_FEATURE_SHADER_MODEL,&sm,sizeof(sm));
    const auto hr_tier=device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS5,&options,sizeof(options));
    const auto hr_interface=device->QueryInterface(IID_PPV_ARGS(&device5));
    cap.sm65=SUCCEEDED(hr_sm) && sm.HighestShaderModel>=D3D_SHADER_MODEL_6_5;
    cap.tier11=SUCCEEDED(hr_tier) && options.RaytracingTier>=D3D12_RAYTRACING_TIER_1_1;
    cap.device5=SUCCEEDED(hr_interface);
    // A runtime error (including device loss) is not evidence that the
    // feature is merely absent; never fall back as if that were a success.
    if(FAILED(hr_sm) && hr_sm!=E_INVALIDARG) {cap.error=hr_sm;cap.operation="check_shader_model";}
    else if(FAILED(hr_tier) && hr_tier!=E_INVALIDARG) {cap.error=hr_tier;cap.operation="check_options5";}
    else if(FAILED(hr_interface) && hr_interface!=E_NOINTERFACE) {cap.error=hr_interface;cap.operation="query_device5";}
    return cap;
}

// A recorded HRESULT is an actual result from the named API. Logical
// rejection and void prebuild/validation outcomes have no HRESULT.
struct StartupCall {
    const char* phase=nullptr;
    const char* operation=nullptr;
    HRESULT hr=S_OK;
    bool api=false;
    UINT subject=0u;
    explicit operator bool() const noexcept { return operation==nullptr; }
};
inline StartupCall StartupApi(const char* phase,const char* operation,HRESULT hr,UINT subject=0u) {
    return {phase,operation,hr,true,subject};
}
inline StartupCall StartupCheck(const char* phase,const char* operation,UINT subject=0u) {
    return {phase,operation,S_OK,false,subject};
}
inline void ReportStartupCall(const StartupCall& fault,int status,ID3D12Device* device) {
    if(fault) return;
    std::fprintf(stderr,"NW23_STARTUP_FAILURE=phase:%s op:%s id:%u exit:%d hr:",
                 fault.phase,fault.operation,fault.subject,status);
    if(fault.api) std::fprintf(stderr,"0x%08lX",static_cast<unsigned long>(fault.hr));
    else std::fputs("na",stderr);
    if(device)
        std::fprintf(stderr," removed:0x%08lX\n",static_cast<unsigned long>(device->GetDeviceRemovedReason()));
    else std::fputs(" removed:na\n",stderr);
    std::fflush(stderr);
}

inline StartupCall SerializeRoot(const package::RootSignatureRecord& record,ComPtr<ID3DBlob>& blob) {
    if(!ExactWholeCommonRoot(record)) return StartupCheck("root","layout",record.root_signature_id);
    std::array<D3D12_ROOT_PARAMETER,kWholeDxrBindings.size()> slots{};
    std::array<D3D12_DESCRIPTOR_RANGE,3> ranges{};
    std::size_t nextRange=0;
    for(std::size_t i=0;i<kWholeDxrBindings.size();++i) {
        const auto& binding=kWholeDxrBindings[i];
        auto& param=slots[i];
        param.ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        switch(binding.kind) {
        case RootKind::Constants:
            param.ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
            param.Constants={binding.slot,binding.space,binding.count};
            break;
        case RootKind::UavTable:
        case RootKind::SrvTable: {
            auto& range=ranges[nextRange++];
            range={binding.kind==RootKind::UavTable?D3D12_DESCRIPTOR_RANGE_TYPE_UAV:D3D12_DESCRIPTOR_RANGE_TYPE_SRV,
                   binding.count,binding.slot,binding.space,0u};
            param.ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
            param.DescriptorTable={1u,&range};
            break;
        }
        case RootKind::RootSrv:
            param.ParameterType=D3D12_ROOT_PARAMETER_TYPE_SRV;
            param.Descriptor={binding.slot,binding.space};
            break;
        }
    }
    D3D12_ROOT_SIGNATURE_DESC desc{};
    desc.NumParameters=static_cast<UINT>(slots.size());
    desc.pParameters=slots.data();
    desc.Flags=D3D12_ROOT_SIGNATURE_FLAG_NONE;
    // Use the Windows serializer directly. No native deserializer is needed
    // to reinterpret the already authenticated canonical Common container.
    const HRESULT hr=D3D12SerializeRootSignature(&desc,D3D_ROOT_SIGNATURE_VERSION_1,&blob,nullptr);
    if(FAILED(hr)) return StartupApi("root","serialize",hr,record.root_signature_id);
    if(!blob || !blob->GetBufferPointer() || !blob->GetBufferSize())
        return StartupCheck("root","serialized_blob",record.root_signature_id);
    return {};
}
inline StartupCall ExtendRoot(ID3D12Device* device,const package::RootSignatureRecord& record,
                              ID3D12RootSignature** out) {
    ComPtr<ID3DBlob> blob;
    const auto built=SerializeRoot(record,blob);
    if(!built) return built;
    const HRESULT hr=device->CreateRootSignature(0u,blob->GetBufferPointer(),blob->GetBufferSize(),IID_PPV_ARGS(out));
    if(FAILED(hr)) return StartupApi("root","create",hr,record.root_signature_id);
    if(!out || !*out) return StartupCheck("root","object",record.root_signature_id);
    return {};
}

struct Native {
    struct Pair {
        UINT owner=0, primitives=0;
        ComPtr<ID3D12Resource> bottom,top,parents,parents_upload,boxes,instance,scratch;
    };
    std::vector<Pair> sets;
    std::vector<UINT> cue_set;
    ComPtr<ID3D12QueryHeap> queries;
    ComPtr<ID3D12Resource> readback;
    UINT64 frequency=0,retained=0,peak=0;
    StartupCall failure{};
    bool Reject(StartupCall value) { failure=value;return false; }

    static constexpr UINT64 invalid=std::numeric_limits<UINT64>::max();
    bool Buffer(ID3D12Device* device,UINT64 size,D3D12_HEAP_TYPE heap,D3D12_RESOURCE_STATES state,
                ComPtr<ID3D12Resource>& resource,const char* phase,UINT subject,bool keep=false) {
        if(!size || size==invalid) return Reject(StartupCheck(phase,"extent",subject));
        D3D12_HEAP_PROPERTIES props{}; props.Type=heap; props.CreationNodeMask=props.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC desc{};
        desc.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;desc.Width=size;desc.Height=1;
        desc.DepthOrArraySize=desc.MipLevels=1;desc.SampleDesc.Count=1;
        desc.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        if(state==D3D12_RESOURCE_STATE_UNORDERED_ACCESS || state==D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE)
            desc.Flags=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
        const auto bytes=device->GetResourceAllocationInfo(0,1,&desc).SizeInBytes;
        if(!bytes || bytes==invalid || peak>invalid-bytes)
            return Reject(StartupCheck(phase,"allocation_info",subject));
        const HRESULT hr=device->CreateCommittedResource(&props,D3D12_HEAP_FLAG_NONE,&desc,state,nullptr,IID_PPV_ARGS(&resource));
        if(FAILED(hr)) return Reject(StartupApi(phase,"create_resource",hr,subject));
        if(!resource) return Reject(StartupCheck(phase,"object",subject));
        peak+=bytes;
        if(keep) retained+=bytes;
        return true;
    }
    bool Upload(ID3D12Device* device,const void* source,SIZE_T length,ComPtr<ID3D12Resource>& dest,
                const char* phase,UINT subject) {
        if(!Buffer(device,length,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ,dest,phase,subject)) return false;
        void* mapped=nullptr; D3D12_RANGE empty{0,0};
        const HRESULT hr=dest->Map(0,&empty,&mapped);
        if(FAILED(hr)) return Reject(StartupApi(phase,"map_upload",hr,subject));
        if(!mapped) return Reject(StartupCheck(phase,"mapped_pointer",subject));
        std::memcpy(mapped,source,length); const D3D12_RANGE written{0,length};dest->Unmap(0,&written);
        return true;
    }
    bool Record(ID3D12Device* device, ID3D12GraphicsCommandList4* cmd,
                ID3D12CommandQueue* queue, const WholeFilmDxrPlan& plan) {
        failure={};
        ComPtr<ID3D12Device5> device5;
        const HRESULT deviceHr=device->QueryInterface(IID_PPV_ARGS(&device5));
        if(FAILED(deviceHr)) return Reject(StartupApi("as_setup","query_device5",deviceHr));
        if(!device5) return Reject(StartupCheck("as_setup","object"));
        const HRESULT clockHr=queue->GetTimestampFrequency(&frequency);
        if(FAILED(clockHr)) return Reject(StartupApi("as_setup","timestamp_frequency",clockHr));
        if(!frequency) return Reject(StartupCheck("as_setup","timestamp_frequency"));
        cue_set.assign(plan.cues.size(),UINT32_MAX);
        for(UINT c=0;c<plan.cues.size();++c) {
            const auto boxes=plan.cues[c].boxes;
            if(boxes.empty()) continue;
            const auto it=std::find_if(sets.begin(),sets.end(),[&](const auto& pair){
                return SameInputs(plan.cues[c],plan.cues[pair.owner]);
            });
            if(it!=sets.end()){cue_set[c]=static_cast<UINT>(it-sets.begin());continue;}
            cue_set[c]=static_cast<UINT>(sets.size());
            auto& pair=sets.emplace_back();
            pair.owner=c;pair.primitives=static_cast<UINT>(boxes.size());
        }
        if(sets.empty() || sets.size()>UINT32_MAX/4u) return Reject(StartupCheck("as_setup","extent"));
        const UINT query_count=4u*static_cast<UINT>(sets.size());
        D3D12_QUERY_HEAP_DESC q{};q.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP;q.Count=query_count;
        const HRESULT queryHr=device->CreateQueryHeap(&q,IID_PPV_ARGS(&queries));
        if(FAILED(queryHr)) return Reject(StartupApi("as_query","create_query_heap",queryHr));
        if(!queries) return Reject(StartupCheck("as_query","object"));
        if(!Buffer(device,UINT64(query_count)*sizeof(UINT64),D3D12_HEAP_TYPE_READBACK,
                   D3D12_RESOURCE_STATE_COPY_DEST,readback,"as_query_readback",0u)) return false;
        for(UINT i=0;i<sets.size();++i) {
            auto& pair=sets[i];const auto b=plan.cues[pair.owner].boxes;
            static_assert(sizeof(WholeFilmDxrBox)==sizeof(D3D12_RAYTRACING_AABB));
            if(!Upload(device,b.data(),b.size_bytes(),pair.boxes,"as_aabb_upload",pair.owner)) return false;
            // The integer subtree/parent table is read by cut pruning. Keep that
            // hot SRV device-local after one upload; never traverse PCIe when
            // a dispatch reads t2. Non-partition cues bind a valid zero word.
            const auto parents=plan.cues[pair.owner].parents;
            constexpr std::uint32_t zero=0;
            const auto* words=parents.empty()?&zero:parents.data();
            const auto bytes=parents.empty()?sizeof(zero):parents.size_bytes();
            if(!Upload(device,words,bytes,pair.parents_upload,"as_parent_upload",pair.owner) ||
               !Buffer(device,bytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_COPY_DEST,
                       pair.parents,"as_parent_table",pair.owner,true))
                return false;
            cmd->CopyBufferRegion(pair.parents.Get(),0,pair.parents_upload.Get(),0,bytes);
            D3D12_RESOURCE_BARRIER uploaded{};uploaded.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
            uploaded.Transition.pResource=pair.parents.Get();uploaded.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
            uploaded.Transition.StateBefore=D3D12_RESOURCE_STATE_COPY_DEST;
            uploaded.Transition.StateAfter=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
            cmd->ResourceBarrier(1,&uploaded);

            D3D12_RAYTRACING_GEOMETRY_DESC geo{};
            geo.Type=D3D12_RAYTRACING_GEOMETRY_TYPE_PROCEDURAL_PRIMITIVE_AABBS;
            geo.AABBs.AABBCount=b.size();geo.AABBs.AABBs={pair.boxes->GetGPUVirtualAddress(),sizeof(D3D12_RAYTRACING_AABB)};
            D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_DESC bottom{},top{};
            bottom.Inputs.Type=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL;
            bottom.Inputs.Flags=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_PREFER_FAST_TRACE;
            bottom.Inputs.NumDescs=1;bottom.Inputs.DescsLayout=D3D12_ELEMENTS_LAYOUT_ARRAY;bottom.Inputs.pGeometryDescs=&geo;
            D3D12_RAYTRACING_ACCELERATION_STRUCTURE_PREBUILD_INFO bs{},ts{};
            device5->GetRaytracingAccelerationStructurePrebuildInfo(&bottom.Inputs,&bs);
            constexpr auto local=D3D12_HEAP_TYPE_DEFAULT;
            constexpr auto as=D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE;
            if(!bs.ResultDataMaxSizeInBytes || bs.ResultDataMaxSizeInBytes==invalid)
                return Reject(StartupCheck("as_blas","prebuild",pair.owner));
            if(!Buffer(device,bs.ResultDataMaxSizeInBytes,local,as,pair.bottom,"as_blas",pair.owner,true)) return false;
            D3D12_RAYTRACING_INSTANCE_DESC id{};
            id.Transform[0][0]=id.Transform[1][1]=id.Transform[2][2]=1.0f;
            id.InstanceMask=0xff;id.AccelerationStructure=pair.bottom->GetGPUVirtualAddress();
            if(!id.AccelerationStructure) return Reject(StartupCheck("as_blas","gpu_address",pair.owner));
            if(!Upload(device,&id,sizeof(id),pair.instance,"as_instance_upload",pair.owner)) return false;
            top.Inputs.Type=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_TOP_LEVEL;
            top.Inputs.Flags=bottom.Inputs.Flags;top.Inputs.NumDescs=1;top.Inputs.DescsLayout=D3D12_ELEMENTS_LAYOUT_ARRAY;
            if(!nw::film::QueryTopLevelPrebuildInfo(device5.Get(),top.Inputs,pair.instance->GetGPUVirtualAddress(),&ts))
                return Reject(StartupCheck("as_instance_upload","gpu_address",pair.owner));
            if(!ts.ResultDataMaxSizeInBytes || ts.ResultDataMaxSizeInBytes==invalid)
                return Reject(StartupCheck("as_tlas","prebuild",pair.owner));
            if(!Buffer(device,ts.ResultDataMaxSizeInBytes,local,as,pair.top,"as_tlas",pair.owner,true) ||
               !Buffer(device,std::max(bs.ScratchDataSizeInBytes,ts.ScratchDataSizeInBytes),local,
                       D3D12_RESOURCE_STATE_UNORDERED_ACCESS,pair.scratch,"as_scratch",pair.owner)) return false;
            top.ScratchAccelerationStructureData=bottom.ScratchAccelerationStructureData=pair.scratch->GetGPUVirtualAddress();
            bottom.DestAccelerationStructureData=id.AccelerationStructure;
            top.DestAccelerationStructureData=pair.top->GetGPUVirtualAddress();
            if(!top.ScratchAccelerationStructureData) return Reject(StartupCheck("as_scratch","gpu_address",pair.owner));
            if(!top.DestAccelerationStructureData) return Reject(StartupCheck("as_tlas","gpu_address",pair.owner));
            // Null UAV barrier orders both the previous AS result and scratch
            // writes. Never reuse scratch or query TLAS before completion.
            D3D12_RESOURCE_BARRIER barrier{};barrier.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV;
            cmd->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,4*i);
            cmd->BuildRaytracingAccelerationStructure(&bottom,0,nullptr);cmd->ResourceBarrier(1,&barrier);
            cmd->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,4*i+1);
            cmd->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,4*i+2);
            cmd->BuildRaytracingAccelerationStructure(&top,0,nullptr);cmd->ResourceBarrier(1,&barrier);
            cmd->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,4*i+3);
        }
        cmd->ResolveQueryData(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,query_count,readback.Get(),0);
        return true;
    }
    D3D12_GPU_VIRTUAL_ADDRESS Address(UINT cue,bool parent_table) const {
        if(cue>=cue_set.size() || cue_set[cue]>=sets.size()) return 0;
        const auto& p=sets[cue_set[cue]];
        return (parent_table?p.parents:p.top)->GetGPUVirtualAddress();
    }
    bool Finish() {
        const D3D12_RANGE range{0,4*sets.size()*sizeof(UINT64)},none{0,0};
        void* mapped=nullptr;
        const HRESULT hr=readback->Map(0,&range,&mapped);
        if(FAILED(hr)) return Reject(StartupApi("as_query_readback","map_readback",hr));
        if(!mapped) return Reject(StartupCheck("as_query_readback","mapped_pointer"));
        auto* v=static_cast<const UINT64*>(mapped);bool valid=true;
        for(UINT i=0;i<sets.size();++i,v+=4) {
            const auto& p=sets[i];
            if(!(v[0]<=v[1] && v[1]<=v[2] && v[2]<=v[3])) {valid=false;break;}
            std::printf("NW23_AS_GPU=build:%u owner_cue:%u primitives:%u blas_begin:%llu blas_end:%llu tlas_begin:%llu tlas_end:%llu frequency:%llu\n",
                        i,p.owner,p.primitives,v[0],v[1],v[2],v[3],frequency);
        }
        readback->Unmap(0,&none);
        if(!valid) return Reject(StartupCheck("as_query_readback","timestamp_order"));
        UINT active=0;
        for(UINT i=0;i<cue_set.size();++i) {
            const auto j=cue_set[i];
            if(j==UINT32_MAX) std::printf("NW23_AS_CUE=cue:%u build:none primitives:0\n",i);
            else {++active;std::printf("NW23_AS_CUE=cue:%u build:%u primitives:%u\n",i,j,sets[j].primitives);}
        }
        std::printf("NW23_AS_SUMMARY=builds:%u bound_cues:%u per_frame:0 per_cut:0 retained_bytes:%llu peak_bytes:%llu\n",
                    static_cast<UINT>(sets.size()),active,retained,peak);
        for(auto& p:sets){p.scratch.Reset();p.instance.Reset();p.boxes.Reset();p.parents_upload.Reset();}
        queries.Reset();readback.Reset();
        return true;
    }
};
} // namespace nw::player::whole_dxr
