"""Disposable allocation observer controls; mocked D3D12 is not native evidence."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci/pr_focused")]
import nw08_authoring_runtime_overlay as ordinary
import ordered_surfaces_links_overlay as observer


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    folder = tmp_path_factory.mktemp("allocation-overlay")
    observer.generate(ROOT, folder / "observer")
    ordinary.generate(ROOT, folder / "ordinary")
    return folder


def method(text, begin, end):
    start = text.index(begin)
    return text[start:text.index(end, start)]


def test_real_generated_player_compiles_on_portable_path(generated):
    cxx = shutil.which("g++")
    if not cxx:
        pytest.skip("portable generated-player compile requires g++")
    subprocess.run([cxx, "-std=c++20", "-DNW_PROFILE_DEV=1", "-DNW08_AUTHORING_RUNTIME=0",
        "-fsyntax-only", "-I", str(generated / "observer"), "-I", str(ROOT / "src"),
        "-I", str(ROOT / "src/player"), "-I", str(ROOT / "src/package"), "-I", str(ROOT / "src/platform"),
        str(generated / "observer/package_player.cpp")], check=True, timeout=60)


MOCKS = r'''
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <string>
#include <utility>
#include <vector>
#define _WIN32 1
#define NW08_AUTHORING_RUNTIME 1
#define NW06_COMPILE_INDEXED_INSTANCED_INDIRECT 1
#define NW_PLAYER_DLSS 0
#define FAILED(value) ((value)!=0)
#define SUCCEEDED(value) ((value)==0)
#define IID_PPV_ARGS(value) value
using SIZE_T=std::size_t;
using UINT64=std::uint64_t;
using D3D12_RESOURCE_STATES=int;
constexpr int D3D12_RESOURCE_DIMENSION_BUFFER=1, D3D12_HEAP_TYPE_READBACK=3;
constexpr int D3D12_HEAP_FLAG_NONE=0, DXGI_FORMAT_UNKNOWN=0, D3D12_TEXTURE_LAYOUT_ROW_MAJOR=1;
constexpr int D3D12_RESOURCE_STATE_COMMON=0, D3D12_RESOURCE_STATE_COPY_DEST=1024;
constexpr int D3D12_RESOURCE_STATE_COPY_SOURCE=2048, D3D12_RESOURCE_BARRIER_TYPE_TRANSITION=0;
constexpr unsigned D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES=UINT32_MAX, kFenceTimeoutMs=5000;
enum class ExitCode {Success,InvalidArguments,ResourceAllocationFailed,CommandListRecordingFailed,GpuSubmissionFailed};
struct D3D12_RANGE {std::size_t Begin=0,End=0;};
struct D3D12_RESOURCE_DESC {
    int Dimension=1; std::uint64_t Width=128;
    unsigned Height=1,DepthOrArraySize=1,MipLevels=1;int Format=0;
    struct {unsigned Count=1;} SampleDesc;int Layout=1;
};
struct D3D12_RESOURCE_ALLOCATION_INFO {std::uint64_t SizeInBytes=0,Alignment=65536;};
struct D3D12_HEAP_PROPERTIES {int Type=0;};
struct ID3D12Resource {
    D3D12_RESOURCE_DESC desc;bool fail_map=false;std::vector<std::uint8_t> bytes;
    D3D12_RESOURCE_DESC GetDesc() const {return desc;}
    int Map(unsigned,D3D12_RANGE*,void** output) {
        if(fail_map)return 1;
        bytes.assign(static_cast<std::size_t>(desc.Width),0x6a);*output=bytes.data();return 0;
    }
    void Unmap(unsigned,D3D12_RANGE*) {}
    void Release() {delete this;}
};
struct D3D12_RESOURCE_BARRIER {
    int Type=0;struct {ID3D12Resource* pResource=nullptr;int StateBefore=0,StateAfter=0;unsigned Subresource=0;} Transition;
};
struct D3D12_DESCRIPTOR_HEAP_DESC {unsigned Type=0,NumDescriptors=0,Flags=0;};
struct ID3D12DescriptorHeap {D3D12_DESCRIPTOR_HEAP_DESC desc;auto GetDesc() const {return desc;}};
struct ID3D12Heap {struct Desc {std::uint64_t SizeInBytes=0,Alignment=65536;} desc;auto GetDesc() const {return desc;}};
constexpr unsigned D3D12_QUERY_HEAP_TYPE_TIMESTAMP=1;
struct D3D12_QUERY_HEAP_DESC {unsigned Type=0,Count=0,NodeMask=0;};
// Match the real API boundary: ID3D12QueryHeap has no GetDesc method.
struct ID3D12QueryHeap {};
struct ID3D12Fence {std::uint64_t completed=0,pending=0;auto GetCompletedValue() const {return completed;}};
struct Allocator {int Reset(){return 0;}};
struct ID3D12CommandList {};
struct ID3D12GraphicsCommandList:ID3D12CommandList {
    int barriers=0,copies=0;
    int Reset(Allocator*,void*) {return 0;}
    void ResourceBarrier(unsigned n,D3D12_RESOURCE_BARRIER*) {barriers+=static_cast<int>(n);}
    void CopyBufferRegion(ID3D12Resource*,std::uint64_t,ID3D12Resource*,std::uint64_t,std::uint64_t) {++copies;}
    int Close(){return 0;}
};
struct Queue {
    int submissions=0;
    int GetTimestampFrequency(std::uint64_t* value) {*value=1000;return 0;}
    void ExecuteCommandLists(unsigned,ID3D12CommandList**) {++submissions;}
    int Signal(ID3D12Fence* fence,std::uint64_t value) {fence->pending=value;return 0;}
};
struct ID3D12Device {
    unsigned queries=0,allocations=0;bool bad_query=false,fail_map=false;
    bool fail_query_heap=false,null_query_heap=false;
    D3D12_QUERY_HEAP_DESC created_query_desc{};
    ID3D12QueryHeap query_heap;
    int CreateQueryHeap(const D3D12_QUERY_HEAP_DESC* desc,ID3D12QueryHeap** out) {
        if(fail_query_heap){*out=nullptr;return 1;}
        created_query_desc=*desc;*out=null_query_heap?nullptr:&query_heap;return 0;
    }
    D3D12_RESOURCE_ALLOCATION_INFO GetResourceAllocationInfo(unsigned,unsigned,const D3D12_RESOURCE_DESC* desc) {
        ++queries;return {bad_query?UINT64_MAX:((desc->Width+65535u)&~65535ull),65536u};
    }
    unsigned GetDescriptorHandleIncrementSize(unsigned type) {return 16u+16u*type;}
    int CreateCommittedResource(D3D12_HEAP_PROPERTIES*,int,const D3D12_RESOURCE_DESC* desc,int,void*,ID3D12Resource** out) {
        ++allocations;*out=new ID3D12Resource;(*out)->desc=*desc;(*out)->fail_map=fail_map;return 0;
    }
};
struct Descriptor {unsigned resource_id=7;std::string kind="buffer";std::uint64_t size_bytes=128;};
struct ResourcePlacement {
    Descriptor descriptor;unsigned frame_slot_instance=0;bool aliased=false;
    std::uint64_t allocation_size_bytes=65536,allocation_alignment=65536,heap_offset_bytes=0;
};
struct Plan {
    std::vector<ResourcePlacement> placements;std::uint64_t total_engine_bytes=65536;
    const ResourcePlacement* Find(unsigned id) const {
        for(const auto& row:placements)if(row.descriptor.resource_id==id)return &row;return nullptr;
    }
};
struct PlatformState {
    struct Resource {unsigned resource_id=0;ID3D12Resource* resource=nullptr;ID3D12Resource* upload=nullptr;int state=8;};
    using ResourceSlot=Resource;
    struct Frame {Allocator* allocator=nullptr;ID3D12GraphicsCommandList* command_list=nullptr;
        ID3D12Resource* upload=nullptr;std::uint64_t upload_size=0,fence_value=0;};
    struct Pipeline {unsigned shader_id=0;void* pipeline_state=nullptr;};
    struct Root {void* root_signature=nullptr;};
    ID3D12Device* device=nullptr;ID3D12Fence* fence=nullptr;Queue* queue=nullptr;int fence_event=0;
    std::vector<Resource> resources;std::vector<Frame> frames;
    std::vector<Pipeline> pipelines;std::vector<Root> root_signatures;
    std::vector<std::pair<ID3D12Resource*,std::uint64_t>> deferred_readbacks;
    void* package_heap=nullptr;ID3D12DescriptorHeap* cbv_srv_uav_heap=nullptr;
    ID3D12DescriptorHeap* sampler_heap=nullptr;ID3D12DescriptorHeap* rtv_heap=nullptr;
    ID3D12DescriptorHeap* package_rtv_heap=nullptr;ID3D12DescriptorHeap* package_dsv_heap=nullptr;
    std::uint64_t display_texture_allocation_bytes=0;std::vector<ID3D12Resource*> backbuffers;
    void* display_pipeline=nullptr;void* display_root_signature=nullptr;
    ID3D12Resource* timestamp_readback=nullptr;ID3D12QueryHeap* timestamp_heap=nullptr;
    D3D12_QUERY_HEAP_DESC surface_timestamp_heap_desc{};
    ID3D12QueryHeap* surface_timestamp_heap_identity=nullptr;
    std::uint64_t timestamp_frequency=0;
};
struct Package {
    struct Shader {std::vector<std::uint8_t> blob;};struct Parameter {std::vector<std::uint8_t> value;};
    std::vector<Shader> shaders;std::vector<Parameter> parameters;
};
unsigned CountCbvSrvUavDescriptors(const Package&){return 0;}
unsigned CountSamplerDescriptors(const Package&){return 0;}
std::uint64_t QuerySwapChainAllocationBytes(PlatformState*,unsigned,unsigned){return 0;}
bool fail_wait=false;
ExitCode WaitForFenceValue(ID3D12Fence* fence,std::uint64_t value,int,unsigned) {
    if(fail_wait)return ExitCode::GpuSubmissionFailed;
    fence->completed=value;return ExitCode::Success;
}
struct Identity {
    unsigned vendor_id=0x1414,device_id=0x8c,subsystem_id=0,luid_low=89;
    int luid_high=-2;bool available=true,software=true;
};
struct PackagePlayer {
    struct Config {bool observe_retained_surfaces=true,profile_gpu_stages=false;std::uint64_t memory_budget_bytes=0;} config_;
    struct Stats {std::uint64_t engine_resource_bytes=65536,engine_upload_bytes=200,engine_descriptor_count=0,
        frames_rendered=0;} stats_;
    struct Capabilities {std::string driver_version="test-driver";unsigned windows_build_number=1;} capabilities_;
    std::unique_ptr<PlatformState> platform_=std::make_unique<PlatformState>();
    Package package_;Plan plan_;bool initialized_=true,using_aliased_plan_=false;
    std::uint64_t next_fence_value_=1,last_tick_=0;
    unsigned present_source_width_=0,present_source_height_=0,width_=1,height_=1;
    std::string package_sha256_=std::string(64,'a'),surface_allocation_readbacks_;
    Identity identity;unsigned drains=0;
    Identity authoringAdapterIdentity() const {return identity;}
    ExitCode WaitForAllFrames(const char*) {++drains;return ExitCode::Success;}
    template<class... T> ExitCode Fail(ExitCode code,T&&...) {return code;}
    void NoteEngineAllocation(std::uint64_t bytes,std::uint64_t,bool,bool,bool) {stats_.engine_resource_bytes+=bytes;}
    void RemoveEngineResourceAllocation(std::uint64_t bytes) {stats_.engine_resource_bytes-=bytes;}
    bool surfaceAllocationObservation(std::string*);
    ExitCode ReadbackOutputBuffer(std::uint32_t,std::uint64_t,std::uint64_t,std::vector<std::uint8_t>*);
};
namespace nw::player {using PackagePlayer=::PackagePlayer;}
std::string host_receipt;
bool WriteReadback(const std::string& path,const std::vector<std::uint8_t>& bytes) {
    assert(path=="private/allocation.json");host_receipt.assign(bytes.begin(),bytes.end());return true;
}
'''


CONTROL = r'''
int main() {
    PackagePlayer player;ID3D12Device device;ID3D12Fence fence;Queue queue;
    Allocator allocator;ID3D12GraphicsCommandList commands;ID3D12Resource resource,upload;
    upload.desc.Width=200;ID3D12DescriptorHeap descriptors{{0,23,1}};
    auto& state=*player.platform_;state.device=&device;state.fence=&fence;state.queue=&queue;
    state.resources={{7,&resource,nullptr,8}};state.frames={{&allocator,&commands,&upload,200,0}};
    state.cbv_srv_uav_heap=&descriptors;
    // Execute the actual generated creation block, including both success
    // predicates. A failed call or absent returned object cannot gain custody.
    CreateTimestampHeap(&state);
    assert(state.timestamp_heap==&device.query_heap && state.surface_timestamp_heap_identity==state.timestamp_heap);
    assert(state.surface_timestamp_heap_desc.Type==device.created_query_desc.Type &&
        state.surface_timestamp_heap_desc.Count==device.created_query_desc.Count &&
        state.surface_timestamp_heap_desc.NodeMask==device.created_query_desc.NodeMask);
    for(unsigned failure=0;failure<2;++failure) {
        PlatformState failed;failed.device=&device;failed.queue=&queue;
        device.fail_query_heap=failure==0;device.null_query_heap=failure==1;
        CreateTimestampHeap(&failed);
        assert(failed.timestamp_heap==nullptr && failed.surface_timestamp_heap_identity==nullptr &&
               failed.timestamp_readback==nullptr);
    }
    device.fail_query_heap=false;device.null_query_heap=false;
    state.pipelines={{605,&device},{606,&device}};state.root_signatures={{&device}};
    player.plan_.placements={{},{}};player.plan_.placements.back().frame_slot_instance=1;
    player.plan_.total_engine_bytes=131072;
    player.package_.shaders={{{1,2}},{{3}}};player.package_.parameters={{{1,2,3,4}}};
    std::vector<std::uint8_t> bytes;
    assert(player.ReadbackOutputBuffer(7,4,12,&bytes)==ExitCode::Success && bytes.size()==12);
    assert(commands.copies==1 && commands.barriers==2 && queue.submissions==1);
    const auto first=player.surface_allocation_readbacks_;
    auto allocations=device.allocations;auto submissions=queue.submissions;
    assert(CaptureSurfaceAllocation(&player,"private"));std::fputs(host_receipt.c_str(),stdout);
    assert(device.allocations==allocations && queue.submissions==submissions);
    assert(player.stats_.engine_resource_bytes==65536);
    std::string report="unchanged";
    ID3D12QueryHeap foreign;
    state.timestamp_heap=&foreign;assert(!player.surfaceAllocationObservation(&report) && report=="unchanged");
    state.timestamp_heap=state.surface_timestamp_heap_identity;
    state.surface_timestamp_heap_identity=nullptr;assert(!player.surfaceAllocationObservation(&report));
    state.surface_timestamp_heap_identity=state.timestamp_heap;
    device.bad_query=true;assert(!player.surfaceAllocationObservation(&report) && report=="unchanged");
    device.bad_query=false;
    fence.completed=0;assert(!player.surfaceAllocationObservation(&report));fence.completed=fence.pending;
    player.identity.available=false;assert(!player.surfaceAllocationObservation(&report));player.identity.available=true;
    // A real failed Map is retired/released but cannot appear in the trace.
    device.fail_map=true;
    assert(player.ReadbackOutputBuffer(7,0,12,&bytes)==ExitCode::ResourceAllocationFailed);
    assert(player.surface_allocation_readbacks_==first && player.stats_.engine_resource_bytes==65536);
    device.fail_map=false;player.stats_.frames_rendered=1;player.last_tick_=250434;
    assert(player.ReadbackOutputBuffer(7,0,0,&bytes)==ExitCode::Success && bytes.size()==128);
    assert(CaptureSurfaceAllocation(&player,"private"));std::fputs(host_receipt.c_str(),stdout);
    const auto successful=player.surface_allocation_readbacks_;
    // An unretired copy remains owned and cannot certify a partial allocation.
    fail_wait=true;
    assert(player.ReadbackOutputBuffer(7,0,12,&bytes)==ExitCode::GpuSubmissionFailed);
    assert(player.surface_allocation_readbacks_==successful && state.deferred_readbacks.size()==1);
    assert(!player.surfaceAllocationObservation(&report));
    state.deferred_readbacks[0].first->Release();state.deferred_readbacks.clear();
    state.timestamp_readback->Release();state.timestamp_readback=nullptr;
    player.initialized_=false;assert(!player.surfaceAllocationObservation(&report));
}
'''


def test_actual_query_and_readback_bodies_reject_unretired_or_failed_observations(generated):
    cxx = shutil.which("g++")
    if not cxx:
        pytest.skip("executable observer control requires g++")
    cpp = (generated / "observer/package_player.cpp").read_text(encoding="utf-8")
    stock = (generated / "ordinary/package_player.cpp").read_text(encoding="utf-8")
    begin = "ExitCode PackagePlayer::ReadbackOutputBuffer("
    end = "\nExitCode PackagePlayer::readbackDisplayOutput("
    readback = method(cpp, begin, end)
    # The executable mock runs the entire actual method. Its real recording,
    # copy, restore, retirement, map and release sequence remains untouched.
    assert readback.replace(observer.READBACK, "") == method(stock, begin, end)
    allocation = method(cpp, "bool PackagePlayer::surfaceAllocationObservation(",
                        "\nbool PackagePlayer::PrepareSurfaceObservation(")
    escape = method(cpp, "std::string JsonEscape(", "\n}")+"\n}\n"
    creation = method(cpp, "    D3D12_QUERY_HEAP_DESC query_heap_desc{};", "\n#endif")
    stock_creation = method(stock, "    D3D12_QUERY_HEAP_DESC query_heap_desc{};", "\n#endif")
    custody = ("        state->surface_timestamp_heap_desc = query_heap_desc;\n"
               "        state->surface_timestamp_heap_identity = state->timestamp_heap;\n")
    assert creation.replace(custody, "") == stock_creation
    creation = "\nvoid CreateTimestampHeap(PlatformState* state) {\n"+creation+"\n}\n"
    source = generated / "allocation-control.cpp"
    source.write_text(MOCKS+escape+creation+allocation+readback+observer.HOST_METHOD+CONTROL, encoding="utf-8")
    binary = generated / "allocation-control"
    subprocess.run([cxx, "-std=c++20", "-O1", str(source), "-o", str(binary)], check=True, timeout=30)
    result = subprocess.run([str(binary)], capture_output=True, text=True, check=True, timeout=10)
    initial, frame = [json.loads(line) for line in result.stdout.splitlines()]
    assert initial["phase"] == "initialization" and initial["tick"] is None and initial["frames_rendered"] == 0
    assert frame["phase"] == "frame" and frame["tick"] == 250434 and frame["frames_rendered"] == 1
    assert initial["pipelines"] == [605,606] and initial["root_count"] == 1
    assert initial["shader_blob_bytes"] == 3 and initial["parameter_bytes"] == 4
    assert initial["adapter_vendor_id"] == 0x1414 and initial["adapter_luid_high"] == -2
    assert initial["native_resources"][0]["width"] == 128 and initial["native_resources"][0]["bytes"] == 65536
    assert [row["frame_slot"] for row in initial["plan"]] == [0,1]
    assert len(initial["native_resources"]) == 1 and initial["native_resources"][0]["frame_slot"] == 0
    assert initial["uploads"][0]["buffer_width"] == 200 and initial["uploads"][0]["bytes"] == 65536
    assert initial["descriptors"] == [dict(type=0,count=23,flags=1,address_increment=16)]
    assert initial["timestamp_readback"] == dict(buffer_width=16,bytes=65536,alignment=65536)
    assert initial["timestamp_query_heap"] == dict(descriptor_source="successful_create_query_heap",
                                                type=1,count=2,node_mask=0,driver_storage_bytes=None)
    assert initial["descriptor_storage_bytes"] is None and initial["driver_pso_storage_bytes"] is None
    assert initial["readbacks"] == [dict(resource=7,offset=4,requested=12,bytes=65536,alignment=65536,
        fence_value=1,fence_completed=1,restored_state=8,frames_rendered=0)]
    assert frame["readbacks"][-1] == dict(resource=7,offset=0,requested=128,bytes=65536,alignment=65536,
        fence_value=3,fence_completed=3,restored_state=8,frames_rendered=1)
    assert frame["readbacks"][0] == initial["readbacks"][0] and len(frame["readbacks"]) == 2
    assert frame["fence_retired"] and frame["fence_completed"] == frame["fence_value"] == 3
