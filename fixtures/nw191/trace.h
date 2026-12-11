#pragma once
// NW-191 opt-in diagnostics only. No raw pointer, path or free-text telemetry.
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_6.h>
#include <d3d12sdklayers.h>
#include <psapi.h>
#include <bcrypt.h>
#include <winver.h>
#include <wrl/client.h>
#include <cstdint>
#include <cstdio>
#include <string>
#include <type_traits>
#include <vector>
#include <utility>
namespace nw191 {
using Microsoft::WRL::ComPtr;
inline unsigned long long seq=0;
inline unsigned int ordinal=0xffffffffu;
// Borrowed only for the lifetime of the single diagnostic device/context.
inline IDXGIAdapter1* active_adapter=nullptr;
inline unsigned long long next_object=0;
inline unsigned long long qpc() {
    LARGE_INTEGER n{}; QueryPerformanceCounter(&n);
    return static_cast<unsigned long long>(n.QuadPart);
}
inline unsigned long long frequency() {
    LARGE_INTEGER n{}; QueryPerformanceFrequency(&n);
    return static_cast<unsigned long long>(n.QuadPart);
}
inline std::string hash(const void* data, std::size_t size) {
    if (!data || size>0xffffffffu) return {};
    BCRYPT_ALG_HANDLE alg=nullptr;
    unsigned char digest[32]{};
    if (BCryptOpenAlgorithmProvider(&alg,BCRYPT_SHA256_ALGORITHM,nullptr,0)<0) return {};
    const auto hr=BCryptHash(alg,nullptr,0,
        reinterpret_cast<PUCHAR>(const_cast<void*>(data)),static_cast<ULONG>(size),digest,32);
    BCryptCloseAlgorithmProvider(alg,0);
    if (hr<0) return {};
    static constexpr char hex[]="0123456789abcdef";
    std::string out;
    for (auto v:digest) { out.push_back(hex[v>>4]); out.push_back(hex[v&15]); }
    return out;
}
inline void runtime_version() {
    wchar_t path[32768]{};
    const HMODULE module=GetModuleHandleW(L"d3d12.dll");
    const DWORD n=module?GetModuleFileNameW(module,path,32768):0;
    DWORD unused=0;
    const DWORD size=n && n<32768?GetFileVersionInfoSizeW(path,&unused):0;
    VS_FIXEDFILEINFO* info=nullptr; UINT length=0;
    std::vector<std::uint8_t> bytes(size && size<=1048576u?size:0);
    const bool ok=!bytes.empty() && GetFileVersionInfoW(path,0,size,bytes.data()) &&
        VerQueryValueW(bytes.data(),L"\\",reinterpret_cast<void**>(&info),&length) &&
        info && length>=sizeof(*info) && info->dwSignature==0xfeef04bdu;
    std::printf("NW191 {\"event\":\"runtime\",\"major\":%u,\"minor\":%u,\"build\":%u,\"revision\":%u,\"hr\":%lu}\n",
        ok?static_cast<unsigned int>(HIWORD(info->dwFileVersionMS)):0u,
        ok?static_cast<unsigned int>(LOWORD(info->dwFileVersionMS)):0u,
        ok?static_cast<unsigned int>(HIWORD(info->dwFileVersionLS)):0u,
        ok?static_cast<unsigned int>(LOWORD(info->dwFileVersionLS)):0u,
        static_cast<unsigned long>(ok?S_OK:E_FAIL));
    std::fflush(stdout);
}
inline void adapter(IDXGIAdapter1* a, ID3D12Device* d) {
    active_adapter=a;
    runtime_version();
    DXGI_ADAPTER_DESC1 desc{};
    const HRESULT ar=a?a->GetDesc1(&desc):E_POINTER;
    D3D_FEATURE_LEVEL levels[]{D3D_FEATURE_LEVEL_12_2,D3D_FEATURE_LEVEL_12_1,D3D_FEATURE_LEVEL_12_0};
    D3D12_FEATURE_DATA_FEATURE_LEVELS fl{3,levels,D3D_FEATURE_LEVEL_12_0};
    const HRESULT fr=d?d->CheckFeatureSupport(D3D12_FEATURE_FEATURE_LEVELS,&fl,sizeof(fl)):E_POINTER;
    UINT sm=0;
    for (UINT v=0x68;d && v>=0x60;--v) {
        D3D12_FEATURE_DATA_SHADER_MODEL x{static_cast<D3D_SHADER_MODEL>(v)};
        if (SUCCEEDED(d->CheckFeatureSupport(D3D12_FEATURE_SHADER_MODEL,&x,sizeof(x)))) {
            sm=static_cast<UINT>(x.HighestShaderModel); break;
        }
    }
    LARGE_INTEGER driver{};
    const HRESULT dr=a?a->CheckInterfaceSupport(__uuidof(IDXGIDevice),&driver):E_POINTER;
    std::printf("NW191 {\"event\":\"adapter\",\"hr\":%lu,\"vendor\":%u,\"device\":%u,\"subsystem\":%u,"
        "\"luid_high\":%lu,\"luid_low\":%lu,\"software\":%u,\"feature_hr\":%lu,\"feature_level\":%u,"
        "\"shader_model\":%u,\"nodes\":%u,\"driver_query_hr\":%lu,\"driver_high\":%lu,\"driver_low\":%lu,"
        "\"qpc_frequency\":%llu}\n",
        static_cast<unsigned long>(ar),desc.VendorId,desc.DeviceId,desc.SubSysId,
        static_cast<unsigned long>(desc.AdapterLuid.HighPart),static_cast<unsigned long>(desc.AdapterLuid.LowPart),
        (desc.Flags&DXGI_ADAPTER_FLAG_SOFTWARE)?1u:0u,static_cast<unsigned long>(fr),
        static_cast<unsigned int>(fl.MaxSupportedFeatureLevel),sm,d?d->GetNodeCount():0u,
        static_cast<unsigned long>(dr),static_cast<unsigned long>(driver.HighPart),
        static_cast<unsigned long>(driver.LowPart),frequency());
    std::fflush(stdout);
}
inline void mark(const char* operation,const char* phase,IDXGIAdapter1* a,ID3D12Device* d,
                 HRESULT hr=S_OK,unsigned int id=0,unsigned int root=0,unsigned long long elapsed=0) {
    PROCESS_MEMORY_COUNTERS_EX pm{}; pm.cb=sizeof(pm);
    PERFORMANCE_INFORMATION pi{}; pi.cb=sizeof(pi);
    const bool pm_ok=GetProcessMemoryInfo(GetCurrentProcess(),reinterpret_cast<PROCESS_MEMORY_COUNTERS*>(&pm),sizeof(pm))!=FALSE;
    const bool pi_ok=GetPerformanceInfo(&pi,sizeof(pi))!=FALSE;
    const auto index=++seq;
    std::printf("NW191 {\"event\":\"call\",\"seq\":%llu,\"ordinal\":%u,\"operation\":\"%s\",\"phase\":\"%s\","
        "\"id\":%u,\"root\":%u,\"hr\":%lu,\"removed\":%lu,\"qpc\":%llu,\"elapsed_qpc\":%llu,"
        "\"process_memory_valid\":%u,\"private_bytes\":%llu,\"working_set\":%llu,\"commit_valid\":%u,"
        "\"commit_bytes\":%llu,\"commit_limit\":%llu}\n",index,ordinal,operation,phase,id,root,
        static_cast<unsigned long>(hr),static_cast<unsigned long>(d?d->GetDeviceRemovedReason():E_POINTER),
        qpc(),elapsed,pm_ok?1u:0u,static_cast<unsigned long long>(pm.PrivateUsage),
        static_cast<unsigned long long>(pm.WorkingSetSize),pi_ok?1u:0u,
        static_cast<unsigned long long>(pi.CommitTotal)*pi.PageSize,
        static_cast<unsigned long long>(pi.CommitLimit)*pi.PageSize);
    ComPtr<IDXGIAdapter3> a3;
    if (a && SUCCEEDED(a->QueryInterface(IID_PPV_ARGS(a3.GetAddressOf())))) {
        const UINT nodes=d?d->GetNodeCount():1u;
        for (UINT node=0;node<nodes;++node) for (UINT segment=0;segment<2;++segment) {
            DXGI_QUERY_VIDEO_MEMORY_INFO info{};
            const HRESULT r=a3->QueryVideoMemoryInfo(node,static_cast<DXGI_MEMORY_SEGMENT_GROUP>(segment),&info);
            std::printf("NW191 {\"event\":\"budget\",\"seq\":%llu,\"node\":%u,\"segment\":%u,\"hr\":%lu,"
                "\"usage\":%llu,\"budget\":%llu,\"reservation\":%llu,\"available_reservation\":%llu}\n",
                index,node,segment,static_cast<unsigned long>(r),static_cast<unsigned long long>(info.CurrentUsage),
                static_cast<unsigned long long>(info.Budget),static_cast<unsigned long long>(info.CurrentReservation),
                static_cast<unsigned long long>(info.AvailableForReservation));
        }
    } else std::printf("NW191 {\"event\":\"budget_unavailable\",\"seq\":%llu}\n",index);
    std::fflush(stdout);
}
template<class F> inline auto call(const char* name, IDXGIAdapter1* a, ID3D12Device* d, F&& f) {
    mark(name,"begin",a,d); const auto t=qpc();
    if constexpr (std::is_void_v<decltype(f())>) {
        f(); mark(name,"end",a,d,S_OK,0,0,qpc()-t);
    } else {
        const auto hr=f();
        mark(name,"end",a,d,hr,0,0,qpc()-t); return hr;
    }
}
template<class F> inline auto retirement(IDXGIAdapter1* a,ID3D12Device* d,F&& f) {
    mark("FenceRetirement","begin",a,d);const auto t=qpc();
    const auto status=f();
    mark("FenceRetirement","end",a,d,static_cast<int>(status)==0?S_OK:E_FAIL,0,0,qpc()-t);
    std::printf("NW191 {\"event\":\"fence\",\"ordinal\":%u,\"exit\":%u}\n",ordinal,static_cast<unsigned int>(status));
    std::fflush(stdout);return status;
}
// The admitted historical INIT contract uses u32/ref and string operands.
// Hash all typed operands, including the fourth/sixth operands and string
// table kind, without exporting any strings from the package.
template<class Instruction> inline std::string instruction_hash(const Instruction& instruction) {
    std::string bytes="NW191-INIT-v1;";
    for(const auto& operand:instruction.operands) {
        const auto type=static_cast<unsigned int>(operand.type);
        bytes+=std::to_string(type)+":";
        if(type==5u) bytes+=std::to_string(operand.string_value.size())+":"+operand.string_value;
        else if(type==1u || type==7u || type==8u || type==9u) bytes+=std::to_string(operand.u32);
        else return {};
        bytes+=";";
    }
    return hash(bytes.data(),bytes.size());
}
inline void boundary(const char* operation,const char* phase) {
    std::printf("NW191 {\"event\":\"context_boundary\",\"ordinal\":%u,\"operation\":\"%s\",\"phase\":\"%s\"}\n",ordinal,operation,phase);
    std::fflush(stdout);
}
// Record the actual descriptor passed to the selected native allocation
// API, not the other route's projected descriptor. Allocation extent is
// separately bound to the existing adapter allocation query.
inline void resource_creation(UINT id,const D3D12_RESOURCE_DESC& desc,
                              std::uint64_t bytes,std::uint64_t alignment) {
    std::printf("NW191 {\"event\":\"resource\",\"ordinal\":%u,\"id\":%u,\"dimension\":%u,\"width\":%llu,"
        "\"height\":%u,\"depth_or_array\":%u,\"mips\":%u,\"format\":%u,\"flags\":%u,\"layout\":%u,"
        "\"allocation_bytes\":%llu,\"alignment\":%llu}\n",
        ordinal,id,static_cast<UINT>(desc.Dimension),static_cast<unsigned long long>(desc.Width),desc.Height,
        static_cast<UINT>(desc.DepthOrArraySize),static_cast<UINT>(desc.MipLevels),
        static_cast<UINT>(desc.Format),static_cast<UINT>(desc.Flags),static_cast<UINT>(desc.Layout),
        static_cast<unsigned long long>(bytes),static_cast<unsigned long long>(alignment));
    std::fflush(stdout);
}
inline void object(const char* operation,UINT shader,unsigned long long object_id,unsigned int reused) {
    std::printf("NW191 {\"event\":\"object\",\"ordinal\":%u,\"operation\":\"%s\",\"id\":%u,\"object_id\":%llu,\"reused\":%u}\n",
                ordinal,operation,shader,object_id,reused);std::fflush(stdout);
}
template<class F> struct OnExit { F f; ~OnExit(){ f(); } };
template<class F> OnExit(F)->OnExit<F>;
inline void payload(const char* name,UINT id,UINT root,const void* bytes,std::size_t length) {
    const auto digest=hash(bytes,length);
    std::printf("NW191 {\"event\":\"payload\",\"ordinal\":%u,\"operation\":\"%s\",\"id\":%u,"
        "\"root\":%u,\"bytes\":%llu,\"sha256\":\"%s\"}\n",ordinal,name,id,root,
        static_cast<unsigned long long>(length),digest.c_str()); std::fflush(stdout);
}
inline void debug_info(ID3D12Device* device) {
    if (!device) return;
    ComPtr<ID3D12InfoQueue> q;
    if (SUCCEEDED(device->QueryInterface(IID_PPV_ARGS(q.GetAddressOf())))) {
        const auto count=q->GetNumStoredMessages();
        const auto start=count>128?count-128:0;
        for(auto i=start;i<count;++i) {
            SIZE_T size=0;
            if(FAILED(q->GetMessage(i,nullptr,&size)) || size>65536 || size<sizeof(D3D12_MESSAGE)) continue;
            std::vector<std::uint8_t> buffer(size);
            auto* msg=reinterpret_cast<D3D12_MESSAGE*>(buffer.data());
            if(SUCCEEDED(q->GetMessage(i,msg,&size))) {
                std::printf("NW191 {\"event\":\"info_queue\",\"category\":%u,\"severity\":%u,\"id\":%u}\n",
                    static_cast<UINT>(msg->Category),static_cast<UINT>(msg->Severity),static_cast<UINT>(msg->ID));
            }
        }
    }
    if (FAILED(device->GetDeviceRemovedReason())) {
        ComPtr<ID3D12DeviceRemovedExtendedData> dred;
        const HRESULT r=device->QueryInterface(IID_PPV_ARGS(dred.GetAddressOf()));
        D3D12_DRED_AUTO_BREADCRUMBS_OUTPUT breadcrumbs{};
        D3D12_DRED_PAGE_FAULT_OUTPUT fault{};
        const HRESULT br=SUCCEEDED(r)?dred->GetAutoBreadcrumbsOutput(&breadcrumbs):r;
        const HRESULT fr=SUCCEEDED(r)?dred->GetPageFaultAllocationOutput(&fault):r;
        std::printf("NW191 {\"event\":\"dred\",\"hr\":%lu,\"breadcrumbs_hr\":%lu,\"fault_hr\":%lu,"
            "\"has_breadcrumbs\":%u,\"has_fault\":%u}\n",static_cast<unsigned long>(r),
            static_cast<unsigned long>(br),static_cast<unsigned long>(fr),breadcrumbs.pHeadAutoBreadcrumbNode?1u:0u,
            fault.PageFaultVA?1u:0u);
    }
    std::fflush(stdout);
}
} // namespace nw191
