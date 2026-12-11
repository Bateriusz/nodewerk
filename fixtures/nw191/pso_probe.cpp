// Diagnostic-only D3D12 offline PSO / checked dispatch harness for NW-191.
#include "trace.h"
#include <algorithm>
#include <array>
#include <fstream>
#include <map>
#include <sstream>
#include <vector>
#include <cstring>

using nw191::ComPtr;
using Bytes=std::vector<std::uint8_t>;
namespace {
Bytes read(const std::string& path) {
    std::ifstream f(path,std::ios::binary|std::ios::ate);
    if (!f) return {};
    const auto n=f.tellg();
    if (n<=0 || n>64*1024*1024) return {};
    Bytes b(static_cast<std::size_t>(n)); f.seekg(0);
    if (!f.read(reinterpret_cast<char*>(b.data()),static_cast<std::streamsize>(b.size()))) return {};
    return b;
}
struct Device {
    ComPtr<IDXGIAdapter1> adapter;
    ComPtr<ID3D12Device> device;
    bool open(const std::string& backend) {
        if (backend=="HW+debug") {
            ComPtr<ID3D12Debug> debug;
            if (FAILED(D3D12GetDebugInterface(IID_PPV_ARGS(debug.GetAddressOf())))) {
                std::puts("NW191 {\"event\":\"unsupported\",\"reason\":\"debug_layer_unavailable\"}"); return false;
            }
            debug->EnableDebugLayer();
        } else if (backend!="HW" && backend!="WARP") return false;
        ComPtr<IDXGIFactory4> factory;
        if (FAILED(CreateDXGIFactory2(0,IID_PPV_ARGS(factory.GetAddressOf())))) return false;
        if(backend=="WARP") {
            if(FAILED(factory->EnumWarpAdapter(IID_PPV_ARGS(adapter.GetAddressOf())))) return false;
            if(FAILED(D3D12CreateDevice(adapter.Get(),D3D_FEATURE_LEVEL_12_0,IID_PPV_ARGS(device.GetAddressOf())))) return false;
        } else {
            for(UINT i=0;;++i) {
                ComPtr<IDXGIAdapter1> a;
                const HRESULT r=factory->EnumAdapters1(i,a.GetAddressOf());
                if (FAILED(r)) break;
                DXGI_ADAPTER_DESC1 desc{};
                if(FAILED(a->GetDesc1(&desc)) || (desc.Flags&DXGI_ADAPTER_FLAG_SOFTWARE)) continue;
                if(SUCCEEDED(D3D12CreateDevice(a.Get(),D3D_FEATURE_LEVEL_12_0,IID_PPV_ARGS(device.GetAddressOf())))) {
                    adapter=a; break;
                }
            }
        }
        if(!device || !adapter) return false;
        nw191::adapter(adapter.Get(),device.Get());
        return true;
    }
    ~Device(){ nw191::debug_info(device.Get()); }
    template<class F> HRESULT call(const char* name,F&& f) {
        return nw191::call(name,adapter.Get(),device.Get(),std::forward<F>(f));
    }
    HRESULT buffer(UINT64 size,D3D12_HEAP_TYPE type,D3D12_RESOURCE_STATES state,
        D3D12_RESOURCE_FLAGS flags,ComPtr<ID3D12Resource>& out) {
        D3D12_HEAP_PROPERTIES heap{}; heap.Type=type; heap.CreationNodeMask=1; heap.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC desc{}; desc.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;
        desc.Width=size; desc.Height=1; desc.DepthOrArraySize=1; desc.MipLevels=1;
        desc.SampleDesc.Count=1; desc.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR; desc.Flags=flags;
        return call("CreateCommittedResource",[&]{return device->CreateCommittedResource(&heap,D3D12_HEAP_FLAG_NONE,
            &desc,state,nullptr,IID_PPV_ARGS(out.GetAddressOf()));});
    }
};
bool dispatch(Device& d,ID3D12RootSignature* root,ID3D12PipelineState* pso,
              const std::string& kind,UINT count,const std::string& recipe,const std::string& output) {
    const bool geom=kind=="geometry";
    if ((!geom && kind!="words" && kind!="trivial") || count==0 || count>4194240u ||
        (geom && count>49152u)) return false;
    const Bytes data=recipe=="-"?Bytes{}:read(recipe);
    if(recipe!="-" && (data.empty() || data.size()%4)) return false;
    if(kind=="words" && data.size()!=static_cast<std::size_t>(count)*4) return false;
    const auto recipe_hash=data.empty()?std::string("e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"):nw191::hash(data.data(),data.size());
    std::printf("NW191 {\"event\":\"dispatch_input\",\"ordinal\":%u,\"operation\":\"%s\",\"count\":%u,\"bytes\":%llu,\"sha256\":\"%s\"}\n",
                nw191::ordinal,kind.c_str(),count,static_cast<unsigned long long>(data.size()),recipe_hash.c_str());
    std::fflush(stdout);
    const UINT outputs=geom?2u:1u;
    const std::array<UINT64,2> sizes{static_cast<UINT64>(count)*(geom?32u:4u),static_cast<UINT64>(count)*4u};
    std::array<ComPtr<ID3D12Resource>,2> buffers,readbacks;
    for(UINT i=0;i<outputs;++i) {
        if(FAILED(d.buffer(sizes[i],D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
            D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS,buffers[i])) ||
           FAILED(d.buffer(sizes[i],D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST,
            D3D12_RESOURCE_FLAG_NONE,readbacks[i]))) return false;
    }
    ComPtr<ID3D12Resource> input;
    if(!data.empty()) {
        if(FAILED(d.buffer(data.size(),D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ,
                          D3D12_RESOURCE_FLAG_NONE,input))) return false;
        void* p=nullptr; D3D12_RANGE no_read{0,0};
        if(FAILED(input->Map(0,&no_read,&p))) return false;
        std::memcpy(p,data.data(),data.size()); D3D12_RANGE written{0,data.size()}; input->Unmap(0,&written);
    }
    const UINT n=outputs+(input?1u:0u);
    D3D12_DESCRIPTOR_HEAP_DESC hd{}; hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;
    hd.NumDescriptors=n; hd.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
    ComPtr<ID3D12DescriptorHeap> heap,cpu;
    if(FAILED(d.call("CreateDescriptorHeap",[&]{return d.device->CreateDescriptorHeap(&hd,IID_PPV_ARGS(heap.GetAddressOf()));})))return false;
    hd.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_NONE;
    if(FAILED(d.call("CreateDescriptorHeap",[&]{return d.device->CreateDescriptorHeap(&hd,IID_PPV_ARGS(cpu.GetAddressOf()));})))return false;
    const UINT inc=d.device->GetDescriptorHandleIncrementSize(hd.Type);
    auto c=[&](UINT i){auto h=heap->GetCPUDescriptorHandleForHeapStart();h.ptr+=static_cast<SIZE_T>(i)*inc;return h;};
    auto h=[&](UINT i){auto v=heap->GetGPUDescriptorHandleForHeapStart();v.ptr+=static_cast<UINT64>(i)*inc;return v;};
    auto ch=[&](UINT i){auto v=cpu->GetCPUDescriptorHandleForHeapStart();v.ptr+=static_cast<SIZE_T>(i)*inc;return v;};
    for(UINT i=0;i<outputs;++i) {
        D3D12_UNORDERED_ACCESS_VIEW_DESC view{};view.ViewDimension=D3D12_UAV_DIMENSION_BUFFER;
        view.Format=(geom&&i==0)?DXGI_FORMAT_R32_TYPELESS:DXGI_FORMAT_R32_UINT;
        view.Buffer.NumElements=static_cast<UINT>(sizes[i]/4);
        view.Buffer.Flags=(geom&&i==0)?D3D12_BUFFER_UAV_FLAG_RAW:D3D12_BUFFER_UAV_FLAG_NONE;
        d.device->CreateUnorderedAccessView(buffers[i].Get(),nullptr,&view,c(i));
        d.device->CreateUnorderedAccessView(buffers[i].Get(),nullptr,&view,ch(i));
    }
    if(input) {
        D3D12_SHADER_RESOURCE_VIEW_DESC view{};view.ViewDimension=D3D12_SRV_DIMENSION_BUFFER;
        view.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
        view.Format=DXGI_FORMAT_R32_TYPELESS;view.Buffer.NumElements=static_cast<UINT>(data.size()/4);
        view.Buffer.Flags=D3D12_BUFFER_SRV_FLAG_RAW;
        d.device->CreateShaderResourceView(input.Get(),&view,c(outputs));
    }
    D3D12_COMMAND_QUEUE_DESC qd{};qd.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;
    ComPtr<ID3D12CommandQueue> queue; ComPtr<ID3D12CommandAllocator> alloc;
    ComPtr<ID3D12GraphicsCommandList> list; ComPtr<ID3D12Fence> fence;
    if(FAILED(d.call("CreateCommandQueue",[&]{return d.device->CreateCommandQueue(&qd,IID_PPV_ARGS(queue.GetAddressOf()));})) ||
       FAILED(d.call("CreateCommandAllocator",[&]{return d.device->CreateCommandAllocator(qd.Type,IID_PPV_ARGS(alloc.GetAddressOf()));})) ||
       FAILED(d.call("CreateCommandList",[&]{return d.device->CreateCommandList(0,qd.Type,alloc.Get(),pso,IID_PPV_ARGS(list.GetAddressOf()));})) ||
       FAILED(d.call("CreateFence",[&]{return d.device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(fence.GetAddressOf()));}))) return false;
    ID3D12DescriptorHeap* heaps[]{heap.Get()};
    list->SetDescriptorHeaps(1,heaps);list->SetComputeRootSignature(root);
    for(UINT i=0;i<n;++i) list->SetComputeRootDescriptorTable(i,h(i));
    const UINT clear[]{0xffffffffu,0xffffffffu,0xffffffffu,0xffffffffu};
    for(UINT i=0;i<outputs;++i) {
        list->ClearUnorderedAccessViewUint(h(i),ch(i),buffers[i].Get(),clear,0,nullptr);
        D3D12_RESOURCE_BARRIER b{};b.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV;b.UAV.pResource=buffers[i].Get();
        list->ResourceBarrier(1,&b);
    }
    list->Dispatch((count+63)/64,1,1);
    for(UINT i=0;i<outputs;++i) {
        D3D12_RESOURCE_BARRIER b{};b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        b.Transition.pResource=buffers[i].Get();b.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
        b.Transition.StateBefore=D3D12_RESOURCE_STATE_UNORDERED_ACCESS;b.Transition.StateAfter=D3D12_RESOURCE_STATE_COPY_SOURCE;
        list->ResourceBarrier(1,&b);list->CopyBufferRegion(readbacks[i].Get(),0,buffers[i].Get(),0,sizes[i]);
    }
    if(FAILED(d.call("CloseCommandList",[&]{return list->Close();})))return false;
    ID3D12CommandList* lists[]{list.Get()};
    nw191::call("ExecuteCommandLists",d.adapter.Get(),d.device.Get(),[&]{queue->ExecuteCommandLists(1,lists);});
    if(FAILED(d.call("Signal",[&]{return queue->Signal(fence.Get(),1);})))return false;
    HANDLE event=CreateEventW(nullptr,FALSE,FALSE,nullptr);
    if(!event)return false;
    const auto close=nw191::OnExit{[&]{CloseHandle(event);}};
    if(FAILED(d.call("SetEventOnCompletion",[&]{return fence->SetEventOnCompletion(1,event);})))return false;
    nw191::mark("FenceRetirement","begin",d.adapter.Get(),d.device.Get());
    const DWORD wait=WaitForSingleObject(event,30000);
    nw191::mark("FenceRetirement","end",d.adapter.Get(),d.device.Get(),wait==WAIT_OBJECT_0?S_OK:E_FAIL);
    if(wait!=WAIT_OBJECT_0 || fence->GetCompletedValue()!=1 || FAILED(d.device->GetDeviceRemovedReason()))return false;
    std::ofstream out(output,std::ios::binary|std::ios::trunc);
    if(!out)return false;
    for(UINT i=0;i<outputs;++i) {
        D3D12_RANGE range{0,static_cast<SIZE_T>(sizes[i])};void* p=nullptr;
        if(FAILED(readbacks[i]->Map(0,&range,&p)))return false;
        out.write(static_cast<const char*>(p),static_cast<std::streamsize>(sizes[i]));
        const D3D12_RANGE no_write{0,0};readbacks[i]->Unmap(0,&no_write);
    }
    out.close();
    return static_cast<bool>(out);
}
}
int main(int argc,char** argv) {
    if(argc!=4)return 2;
    const std::string backend=argv[1], policy=argv[3];
    if(policy!="hold" && policy!="release" && policy!="reuse")return 2;
    Device d;
    if(!d.open(backend))return 3;
    if(std::string(argv[2])=="--identity")return 0;
    std::ifstream plan(argv[2]);
    if(!plan)return 2;
    std::map<UINT,ComPtr<ID3D12RootSignature>> roots;
    struct Slot {UINT root;std::string code;ComPtr<ID3D12PipelineState> pso;};
    std::vector<Slot> slots;
    UINT last_root=0;ComPtr<ID3D12PipelineState> last;
    std::string line;
    unsigned int operations=0;
    while(std::getline(plan,line)) {
        if(++operations>4096 || line.size()>1024)return 2;
        std::istringstream row(line);
        std::string op,extra;
        if(!(row>>op))return 2;
        if(op=="R") {
            UINT ordinal=0,id=0;std::string path;
            if(!(row>>ordinal>>id>>path) || (row>>extra) || roots.count(id))return 2;
            nw191::ordinal=ordinal;
            const auto bytes=read(path);
            if(bytes.empty())return 2;
            nw191::payload("root",id,id,bytes.data(),bytes.size());
            ComPtr<ID3D12RootSignature> root;
            nw191::mark("CreateRootSignature","begin",d.adapter.Get(),d.device.Get(),S_OK,id,id);
            const auto begin=nw191::qpc();
            const HRESULT r=d.device->CreateRootSignature(0,bytes.data(),bytes.size(),IID_PPV_ARGS(root.GetAddressOf()));
            nw191::mark("CreateRootSignature","end",d.adapter.Get(),d.device.Get(),r,id,id,nw191::qpc()-begin);
            if(FAILED(r)||!root)return 41;
            roots.emplace(id,std::move(root));
        } else if(op=="P") {
            UINT ordinal=0,id=0,root=0;std::string path;
            if(!(row>>ordinal>>id>>root>>path) || (row>>extra) || !roots.count(root))return 2;
            nw191::ordinal=ordinal;
            const auto bytes=read(path);
            if(bytes.empty())return 2;
            nw191::payload("compute",id,root,bytes.data(),bytes.size());
            last.Reset();last_root=root;
            if(policy=="reuse")for(const auto& item:slots)if(item.root==root && item.code==path){last=item.pso;break;}
            const bool reused=static_cast<bool>(last);
            D3D12_COMPUTE_PIPELINE_STATE_DESC desc{};desc.pRootSignature=roots.at(root).Get();
            desc.CS={bytes.data(),bytes.size()};
            nw191::mark("CreateComputePipelineState","begin",d.adapter.Get(),d.device.Get(),S_OK,id,root);
            const auto begin=nw191::qpc();
            const HRESULT r=reused?S_OK:d.device->CreateComputePipelineState(&desc,IID_PPV_ARGS(last.GetAddressOf()));
            nw191::mark("CreateComputePipelineState","end",d.adapter.Get(),d.device.Get(),r,id,root,nw191::qpc()-begin);
            std::printf("NW191 {\"event\":\"pso\",\"ordinal\":%u,\"id\":%u,\"root\":%u,\"hr\":%lu,\"reused\":%u,"
                "\"retained_before\":%llu}\n",ordinal,id,root,static_cast<unsigned long>(r),reused?1u:0u,
                static_cast<unsigned long long>(slots.size()));std::fflush(stdout);
            if(FAILED(r)||!last)return 42;
            if(policy!="release")slots.push_back({root,path,last});
            else last.Reset();
        } else if(op=="D") {
            UINT count=0;std::string kind,recipe,out;
            if(!(row>>kind>>count>>recipe>>out)||(row>>extra)||!last||!roots.count(last_root))return 2;
            if(!dispatch(d,roots.at(last_root).Get(),last.Get(),kind,count,recipe,out))return 43;
            std::puts("NW191 {\"event\":\"dispatch_retired\"}");std::fflush(stdout);
        } else return 2;
    }
    if(!plan.eof()||!operations)return 2;
    std::puts("NW191 {\"event\":\"completed\"}");return 0;
}
