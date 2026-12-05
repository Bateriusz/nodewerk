"""Portable exact binding and real offline DXIL checks for the NW-23 arm."""
from dataclasses import replace
from pathlib import Path
import math
import shutil
import struct
import subprocess
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import nw03_compiler as compiler
import nw13_film
import nw23_dxr as dxr
import nw23_ray_sources as rays
from test_nw13_film_partition import pack, shot


def test_spatial_cut_boxes_bind_the_exact_authored_subtree_ranges():
    import film_partition
    p=film_partition.parse(pack([(1.,0.,0.,0.,1,2),(0.,1.,0.,0.,-1,-1),(0.,0.,1.,0.,-1,-1)]),4096)
    boxes,words=rays.fine_cut_boxes(p)
    assert words==(0x2ffff,0x10000,0x20001)
    assert boxes[0][3]<.01 and boxes[0][0]>-.01
    assert boxes[1][3]<.01<=boxes[2][3] and boxes[2][0]>-.01
    assert rays.fine_cut_boxes(replace(p,replicas=(32,1,1)))==(boxes,words)


def test_hint_source_preserves_complete_partition_and_deterministic_hit_work():
    d,r=shot(masked=True)
    (admission,_,_)=nw13_film.admit_film(d,r)
    p=admission[3].film_surfaces["partition"]
    native=nw13_film.emit(d,r,entry_point="CSMain")
    optional=rays.specialize_fine_trace(native,p,rays.fine_cut_boxes(p)[1])
    assert "query.TraceRayInline(objectBounds" in optional
    assert "CommitProceduralPrimitiveHit" not in optional
    assert "const bool qualified=nw23ProofDomain(o,d,low,candidateEnd);" in optional
    assert "if(qualified && !nw23AnyCut(uint(node),cutBins))continue;" in optional
    assert "if(a>b || a>hit.distance)continue;" in optional
    assert "replica,1u+uint(node),t" in optional
    assert "if(masked && !surfaceCoverage(worldHit,tick,tinted))return;" in optional
    assert "if(links.y>=0)" in optional and "if(links.x>=0)" in optional


def test_sidecar_rejects_mismatched_sha_unordered_ranges_box_and_shader_bytes(monkeypatch):
    common=b"exact authoritative common program"
    cases=[dict(index=0,begin=0,end=100,boxes=[(-1.,-1.,-1.,1.,1.,1.)],ray_slots=[1]),
           dict(index=1,begin=100,end=200,boxes=[(-.5,-.5,-.5,.5,.5,.5)],ray_slots=[8,13])]
    # Unit-test the framing independently; the next test runs real offline DXC.
    monkeypatch.setattr(compiler,"validate_dxil_container",
        lambda b,**_k: dict(shader_model="cs_6_5",is_test_container=False,feature_flags=dxr.RAY_TIER_1_1 if b[:4]==b"DXBC" else 0))
    shaders=[(1,0,b"DXBC0001"),(8,1,b"DXBC0008"),(13,1,b"DXBC0013")]
    raw=dxr.pack_sidecar(common,cases,shaders)
    assert dxr.inspect_sidecar(raw,common)[0]==[(0,100,0,1,0,0),(100,200,1,1,0,0)]
    with pytest.raises(ValueError,match="Common SHA"):
        dxr.inspect_sidecar(raw,common+b"x")
    with pytest.raises(ValueError,match="inventory"):
        dxr.inspect_sidecar(raw+b"x",common)
    for offset,value in ((dxr.HEADER.size+dxr.CUE.size,101), # hole between cues
                         (dxr.HEADER.size+2*dxr.CUE.size+8,1), # unbound first DXIL offset
                         (dxr.HEADER.size+2*dxr.CUE.size+3*dxr.ROW.size,0x7fc00000)): # NaN AABB
        bad=bytearray(raw)
        struct.pack_into("<I",bad,offset,value)
        with pytest.raises(ValueError):
            dxr.inspect_sidecar(bytes(bad),common)
    with pytest.raises(ValueError,match="unbound"):
        dxr.pack_sidecar(common,cases,shaders+[(14,1,b"DXBC0014")])
    cases[0]["boxes"]=[(-1.,-1.,-1.,1.,1.,math.inf)]
    with pytest.raises(ValueError,match="finite"):
        dxr.pack_sidecar(common,cases,shaders)


def test_real_inline_shader_requires_ray_query_and_cs65_when_dxc_available(tmp_path):
    exe=shutil.which("dxc")
    if not exe:
        return # The linked Windows candidate always executes real pinned DXC.
    d,r=shot()
    (admission,_,_)=nw13_film.admit_film(d,r)
    p=admission[3].film_surfaces["partition"]
    generated,issues=compiler.lower_to_fused_hlsl(d)
    assert len(generated)==1 and not issues
    shader=replace(generated[0],target="cs_6_5",hlsl=rays.specialize_fine_trace(generated[0].hlsl,p,rays.fine_cut_boxes(p)[1]))
    compiled=compiler.compile_generated_shader(shader,tmp_path/"ray.dxil",dxc_executable=exe,
                allow_unpinned_dxc=True,qualified_shader_model="cs_6_5")
    assert compiled["validation"]["feature_flags"] & dxr.RAY_TIER_1_1
    cases=[dict(index=0,begin=0,end=100,boxes=[(-1.,-1.,-1.,1.,1.,1.)],ray_slots=[1])]
    raw=dxr.pack_sidecar(b"common",cases,[(1,0,compiled["blob"])])
    assert dxr.inspect_sidecar(raw,b"common")[1][0]["dxil_sha256"]==dxr.digest(compiled["blob"])


def test_comparison_resource_script_preserves_utf8_paths_without_dxc(tmp_path):
    output=tmp_path/"Déma"/"Résultat"
    rc=tmp_path/"cube_assets.rc"
    dxr.write_resource_script(rc,output)
    expected=(f'#pragma code_page(65001)\n100 RCDATA "{(output/"the_cube.nwp").as_posix()}"\n'
              f'{dxr.PE_ID} {dxr.PE_TYPE} "{(output/dxr.SIDE).as_posix()}"\n'
              f'{dxr.warp.RESOURCE_ID} {dxr.warp.RESOURCE_TYPE} "{(output/dxr.warp.NAME).as_posix()}"\n')
    assert rc.read_bytes()==expected.encode("utf-8")


def test_admitted_editable_routes_and_utf8_paths(tmp_path):
    """Use the ordinary editable exporter and independent native reader."""
    import base64
    import json
    import re
    import subprocess
    import film_partition
    dxc=shutil.which("dxc")
    cxx=shutil.which("c++") or shutil.which("clang++")
    if not dxc or not cxx:
        return # Native Windows CI independently compiles and seals the canonical player.
    local=tmp_path/"Déma"
    author=local/"Autor"
    shutil.copytree(ROOT/"productions/nw20",author)

    def partition(stem,n,repeats=(1,1,1),tiny=False,source="c_post_ab"):
        original=json.loads((author/f"{source}.production.json").read_text(encoding="utf-8"))
        original["id"]="nw20."+stem
        for key in ("graph","scene","geometry","song"):
            original[key]=original[key].replace(source,stem)
        for key in ("scene","geometry"):
            shutil.copyfile(author/f"{source}.{key}.json",author/f"{stem}.{key}.json")
        part=original["analytic_surfaces"]["partition"]
        part.update(half=[.03125,.5,.5],replicas=list(repeats),plane_count=n)
        stream=b"".join(film_partition.RECORD.pack(1.,2**-45 if tiny else 0.,0.,0.,
                     2*i+1 if 2*i+1<n else -1,2*i+2 if 2*i+2<n else -1) for i in range(n))
        part["planes_le"]=base64.b64encode(stream).decode("ascii")
        (author/f"{stem}.production.json").write_text(json.dumps(original),encoding="utf-8")

    partition("route_budget",4096)
    partition("route_replica_17",1,(17,1,1))
    partition("route_replica_32",1,(32,1,1))
    # Keep one broad cue with an actual separate ray-dependent DoF pass.
    partition("route_deep",4097,source="c_pre_d")
    partition("route_tiny",1,tiny=True)
    graph=author/"the_cube.nwgraph"
    original=graph.read_text(encoding="utf-8")
    inputs=iter(("route_budget",)*8+(None,"route_budget","route_replica_17","route_replica_32",
                                  "route_deep","route_tiny",None))
    def select(m):
        chosen=next(inputs)
        return m[0] if chosen is None else f'param production "{chosen}.production.json"'
    edited,num=re.subn(r'param production "[^"]+\.production\.json"',select,original)
    assert num==15
    graph.write_text(edited,encoding="utf-8")

    common,optional=local/"Ordinaire",local/"Résultat"
    subprocess.run([sys.executable,str(ROOT/"tools/nodewerkc.py"),"export",str(graph),str(common),
                    "--render-profile","1080p","--dxc",dxc,"--allow-unpinned-dxc"],
                   cwd=ROOT,check=True,capture_output=True,text=True,timeout=240)
    assert json.loads((common/"composition.json").read_bytes())["native_packages"]==1
    dxr.prepare(graph,common,optional,Path(dxc),dev=True)
    manifest=json.loads((optional/dxr.MANIFEST).read_bytes())
    cases=manifest["cases"]
    actual=[c["ray_route"] for c in cases]
    assert actual==(["partition-fine"]*7+["partition-broad","world","partition-broad","partition-fine",
                                        "partition-fine","partition-broad","partition-broad","world"])
    assert [cases[i]["as_partition_cut_bounds"] for i in (0,7,9,10,11,12,13)]==[4096,0,0,1,1,0,0]
    assert len(cases[12]["ray_slots"])==2 and (common/"the_cube.nwp").read_bytes()==(optional/"the_cube.nwp").read_bytes()
    rc=(optional/"cube_assets.rc").read_bytes()
    assert rc==(f'#pragma code_page(65001)\n100 RCDATA "{(optional/"the_cube.nwp").as_posix()}"\n'
                f'{dxr.PE_ID} {dxr.PE_TYPE} "{(optional/dxr.SIDE).as_posix()}"\n'
                f'{dxr.warp.RESOURCE_ID} {dxr.warp.RESOURCE_TYPE} "{(optional/dxr.warp.NAME).as_posix()}"\n').encode("utf-8")

    reader=tmp_path/"native-route-reader"
    subprocess.run([cxx,"-std=c++20","-O1","-DNW23_VERIFY_EXPORTED=1","-I","src","-I","src/package",
                    "tests/nw23_cube_cli.cpp","src/package/nwp_format.cpp","-o",str(reader)],
                   cwd=ROOT,check=True,capture_output=True,text=True,timeout=120)
    native=subprocess.run([str(reader),str(optional/"the_cube.nwp"),str(optional/dxr.SIDE)],
                          cwd=ROOT,check=True,capture_output=True,text=True,timeout=60)
    assert "NWD2_WITH_REAL_COMMON=verified cues:15" in native.stdout
    raw=(optional/dxr.warp.NAME).read_bytes()
    fixture=dxr.warp.inspect(raw,manifest["dxc"],dev=True)
    assert fixture==manifest["warp_fixture"] and fixture["extent"]==[64,64]
    assert fixture["readback_bytes"]==65536 and fixture["readback_sha256"]==dxr.warp.ORACLE_SHA256
    assert b"RWStructuredBuffer" not in dxr.warp.shipping_binding_source().encode()
    assert "RWByteAddressBuffer OutBuffer" in dxr.warp.shipping_binding_source()
    assert fixture["lowered_source_sha256"]==dxr.digest(dxr.warp.shipping_binding_source().encode())
    wrong=dxr.nwp.decode_package(raw)
    from dataclasses import replace
    edits=list(wrong.parameters)
    edits[-1]=replace(edits[-1],value=struct.pack("<I",63))
    for other in (raw[:-1],dxr.nwp.encode_package(replace(wrong,parameters=edits))):
        with pytest.raises(ValueError):
            dxr.warp.inspect(other,manifest["dxc"],dev=True)
    result=subprocess.run([str(reader),"--warp-smoke",str(optional/dxr.warp.NAME)],
                          cwd=ROOT,check=True,capture_output=True,text=True,timeout=60)
    assert "WARP_SMOKE_NATIVE_DECODE=verified extent:64x64 dispatches:1 bytes:65536" in result.stdout




FENCE_ROW=("NW23_WARP_FENCE=phase:frame outcome:timeout requested:8 before:7 after:7 deadline_ms:5000 "
           "wait:0x00000102 elapsed_us:5000019 event_hr:0x00000000 win32:na removed:0x00000000 "
           "vendor:00001414 device:0000008C build:26100 driver:31.0.15.8")


OBSERVATION_ROW=("NW23_WARP_OBSERVATION=outcome:completed requested:8 before:7 after:8 deadline_ms:30000 "
                 "wait:0x00000000 elapsed_us:8111771 win32:na removed:0x00000000")
LATE_READBACK_ROW="NW23_WARP_LATE_IO=stage:readback exit:0 bytes:132710400 rgba32f_sha256:"+"a"*64
LATE_RETIRE_ROW="NW23_WARP_LATE_IO=stage:retire exit:0"


def check_native_warp_fence_trace(tmp_path):
    """Compile the real Win32 wait/receipt bodies against deterministic API stand-ins."""
    cxx=shutil.which("c++") or shutil.which("clang++")
    if not cxx or sys.platform=="win32":
        return # Actual MSVC and native fence in hosted Windows rather than stand-ins.
    text=(ROOT/"src/player/package_player.cpp").read_text(encoding="utf-8")
    a=text.rindex("#if defined(NW23_WHOLE_FILM_DXR)",0,text.index("struct Nw23WarpFenceTrace"))
    b=text.index("\n#if NW_PACKAGE_PLAYER_D3D12_VALIDATION",a)
    block=text[a:b]
    cli=(ROOT/"src/cube/nw23_dxr_cli.inl").read_text(encoding="utf-8")
    a=cli.index("enum class Nw23WarpTerminalReason")
    b=cli.index("int verifyDxrFallback(",a)
    failure_cli=cli[a:b]
    receipt_start=cli.index("void reportNw23WarpFixture(")
    receipt_end=cli.index("// Auto retries",receipt_start)
    fixture_receipt=cli[receipt_start:receipt_end]
    qualifying_cli=cli[b:]
    a=text.index("PackagePlayer::~PackagePlayer()")
    destructor=text[a:text.index("\n",a)]
    a=text.index("ExitCode PackagePlayer::shutdown()")
    shutdown=text[a:text.index("\nvoid PackagePlayer::ReleasePlatform",a)]
    a=text.index("ExitCode PackagePlayer::WaitForAllFrames(")
    drain=text[a:text.index("\nbool PackagePlayer::CheckDeviceRemoved",a)]
    a=text.index("    if (state->fence != nullptr && state->fence_event != nullptr)",text.index(
        "void PackagePlayer::ReleasePlatform()"))
    release_drain=text[a:text.index("\n#if defined(NW23_WHOLE_FILM_DXR)",a)]
    program=tmp_path/"fence_trace.cpp"
    binary=tmp_path/"fence_trace"
    program.write_text(r"""#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <memory>
#include <string>
#include <string_view>
#include <vector>
using HANDLE=void*;
using UINT=unsigned;
using DWORD=std::uint32_t;
using HRESULT=std::int32_t;
constexpr HRESULT S_OK=0;
constexpr bool FAILED(HRESULT hr){return hr<0;}
constexpr DWORD WAIT_FAILED=0xffffffffu,WAIT_TIMEOUT=0x102u,WAIT_OBJECT_0=0;
enum class ExitCode { Success=0, InvalidArguments=10, ResourceAllocationFailed=33,
                      GpuSubmissionFailed=52, DeviceRemoved=51, ExecutionFenceTimeout=50,
                      ComputeVerificationFailed=60, PackageValidationFailed=70 };
struct LARGE_INTEGER { long long QuadPart=0; };
static DWORD observed=WAIT_TIMEOUT, expected_wait_ms=5000;
static unsigned waits=0,counters=0;
static bool have_clock=true, report_lifetime=false, deny_self_terminate=false;
static int self;
static HANDLE GetCurrentProcess(){return &self;}
static int TerminateProcess(HANDLE handle,UINT code){
    assert(handle==&self && code>=50 && code<=52);
    if(deny_self_terminate){std::fputs("TEST_SELF_TERMINATE_FAILED\n",stderr);std::fflush(stderr);return 0;}
    std::_Exit(static_cast<int>(code));
}
[[noreturn]] static void ExitProcess(UINT code){
    assert(code>=50 && code<=52);std::fputs("TEST_FALLBACK_EXIT\n",stderr);std::fflush(stderr);
    std::_Exit(static_cast<int>(code));
}
static int QueryPerformanceFrequency(LARGE_INTEGER* v){v->QuadPart=1000000;return have_clock;}
static int QueryPerformanceCounter(LARGE_INTEGER* v){
    v->QuadPart=(++counters&1u)?100:5000119;return 1;
}
static DWORD WaitForSingleObject(HANDLE h,DWORD ms){assert(h && ms==expected_wait_ms);++waits;return observed;}
static DWORD GetLastError(){assert(counters&1u);return 6;}
struct ID3D12Fence {
    std::uint64_t before=7,after=7,target=8;
    HRESULT armed=S_OK;
    unsigned reads=0,events=0;
    std::uint64_t GetCompletedValue(){return reads++?after:before;}
    HRESULT SetEventOnCompletion(std::uint64_t requested,HANDLE h){
        assert(requested==target && h);
        if(report_lifetime){
            std::fprintf(stderr,"TEST_ARM_FENCE:%llu\n",static_cast<unsigned long long>(requested));
            std::fflush(stderr);
        }
        ++events;return armed;
    }
};
struct ID3D12Device {
    HRESULT removed=S_OK;
    HRESULT GetDeviceRemovedReason(){return removed;}
};
struct QueriedAdapterCapabilities {
    unsigned vendor_id=0x1414,device_id=0x008c,windows_build_number=26100;
    std::string driver_version="31.0.15.8";
};
""" + block + r"""
using Status=ExitCode;
struct DxrMedia {};
struct Media {};
namespace cube { struct Extent { std::uint64_t w,h; }; }
constexpr cube::Extent kProfile{3840,2160};
constexpr std::uint32_t kWidth=3840,kHeight=2160,kFilmOutput=2;
namespace dxr {
enum class Arm {Auto};
constexpr std::uint32_t kWarpSmokeWidth=64u,kWarpSmokeHeight=64u;
constexpr std::string_view kWarpSmokeOracle="37b76d0f9da2eba4e7d18fe0e28e32f5644834f472d991bf4b211d7437cef2c9";
}
struct Nw23WarpFallbackFixture {
    struct Loaded { std::string package_sha256=std::string(64,'b'); } loaded;
};
static bool loadNw23WarpFallbackFixture(Nw23WarpFallbackFixture&){return true;}
constexpr std::size_t kNw23WarpSmokePackageBytes=4903u;
""" + fixture_receipt + r"""
namespace nw::player {
struct PlayerConfig { unsigned width{},height{};
    bool create_window{},visible_window{},headless{},allow_audio_package{},allow_software_adapter{},
         diagnostic_software_adapter_only{},wait_for_gpu_each_frame{},disable_whole_film_dxr_for_testing{};
};
}
static bool qualifying=false;
static Status qualifying_copy=Status::Success;
static bool qualifying_frame_timeout=false;
constexpr DWORD kFenceTimeoutMs=5000;
struct PlatformState {
    struct Frame { std::uint64_t fence_value=8; };
    std::vector<Frame> frames{{}};
    ID3D12Fence storage{};
    ID3D12Fence* fence=&storage;
    HANDLE fence_event=&self;
};
struct PackagePlayer {
    bool completed=false, correct_size=true, copy_failed=false, copy_signal_failed=false;
    int reports=0,observations=0,readbacks=0;
    bool rendered_=false;
    bool shutting_down_=false,initialized_=true,minimized_=false,suspended_=false;
    std::uint64_t shutdown_count_=0;
    Status last_exit_=Status::ExecutionFenceTimeout;
    std::unique_ptr<PlatformState> platform_=std::make_unique<PlatformState>();
    bool ObserveNw23TimedOutWarpFrame(){
        ++observations;
        if(completed)platform_->frames.front().fence_value=0;
        return completed;
    }
    bool whole_film_dxr_active()const{return false;}
    bool present_source_geometry_explicit()const{return true;}
    unsigned present_resource_id()const{return kFilmOutput;}
    unsigned present_source_width()const{return 64;}
    unsigned present_source_height()const{return 64;}
    unsigned width()const{return present_source_width();}
    unsigned height()const{return present_source_height();}
    unsigned frames_rendered()const{return rendered_?1u:0u;}
    unsigned last_tick()const{return 0;}
    Status renderAtTick(unsigned tick){
        assert(qualifying && tick==0 && platform_->frames.front().fence_value==18);
        if(qualifying_frame_timeout){
            platform_->fence->target=18;
            platform_->fence->before=platform_->fence->after=17;
            return WaitForFenceValue(platform_->fence,18,platform_->fence_event,kFenceTimeoutMs);
        }
        platform_->fence->before=platform_->fence->after=18;
        assert(WaitForFenceValue(platform_->fence,18,platform_->fence_event,kFenceTimeoutMs)==Status::Success);
        platform_->frames.front().fence_value=0;
        rendered_=true;
        std::fputs("TEST_TIMELY_FRAME\n",stderr);
        return Status::Success;
    }
    Status readbackPresentedOutput(std::vector<std::uint8_t>* data){
        ++readbacks;
        if(qualifying){
            assert(platform_->frames.front().fence_value==0);
            if(qualifying_copy==Status::GpuSubmissionFailed)return qualifying_copy; // copy submitted, signal failed
            auto* const fence=platform_->fence;
            fence->target=platform_->frames.front().fence_value=19;
            if(qualifying_copy==Status::DeviceRemoved)
                fence->before=fence->after=UINT64_MAX;
            else{
                fence->reads=0;
                fence->before=18;
                fence->after=qualifying_copy==Status::Success?19u:18u;
                observed=qualifying_copy==Status::Success?WAIT_OBJECT_0:WAIT_TIMEOUT;
            }
            const auto code=WaitForFenceValue(fence,19,platform_->fence_event,kFenceTimeoutMs);
            if(code==Status::Success)data->resize(65536u);
            return code;
        }
        if(copy_signal_failed)return Status::GpuSubmissionFailed; // deferred copy; no signaled copy token
        platform_->frames.front().fence_value=8;
        if(copy_failed)return Status::ExecutionFenceTimeout;
        platform_->fence->before=platform_->fence->after=8;
        data->resize(correct_size?192u:7u);return Status::Success;
    }
    Status Fail(Status code,const char*,const char*,const char*,const char*,const char*,const char*,const char*){
        return last_exit_=code;
    }
    bool CheckD3D12Validation(const char*){return false;}
    Status WaitForAllFrames(const char*);
    Status shutdown();
    void ReleasePlatform() noexcept;
    ~PackagePlayer();
};
using Player=PackagePlayer;
#define _WIN32 1
""" + destructor + "\n" + shutdown + drain + r"""
void PackagePlayer::ReleasePlatform() noexcept{
    if(!platform_)return;
    if(report_lifetime){std::fputs("TEST_RELEASE_PLATFORM\n",stderr);std::fflush(stderr);}
    auto* const state=platform_.get();
""" + release_drain + r"""
    platform_.reset();
}
static int graphicsFailure(Player& p,const char* phase,Status code,int,int){
    assert(p.observations==0);++p.reports;
    if(qualifying){
        const char* name=code==Status::ExecutionFenceTimeout?"ExecutionFenceTimeout":
                         code==Status::DeviceRemoved?"DeviceRemoved":"GpuSubmissionFailed";
        std::fprintf(stderr,"NW20_GRAPHICS_FAILURE=cue:0 name:\"c_intro\" resource:100 phase:%s "
                            "tick:0 cue_start:0 exit:%d(%s)\n",phase,static_cast<int>(code),name);
    }
    return static_cast<int>(code);
}
static Status startDxr(std::unique_ptr<Player>& selected,const nw::player::PlayerConfig& config,
                       const Media&,const DxrMedia&,dxr::Arm arm,bool& fell_back,const Nw23WarpFallbackFixture* fixture) {
    assert(qualifying && arm==dxr::Arm::Auto && config.disable_whole_film_dxr_for_testing && fixture);
    selected=std::make_unique<Player>();
    selected->platform_->frames.front().fence_value=18;
    fell_back=true;
    return Status::Success;
}
static bool reportDxrFrame(const Player&,const DxrMedia&,unsigned,unsigned,bool ray,bool report){
    return !ray && !report;
}
namespace nw::package {
std::string Sha256Hex(const std::vector<std::uint8_t>& data){
    assert(data.size()==(qualifying?65536u:192u));return qualifying?std::string(dxr::kWarpSmokeOracle):std::string(64,'a');
}
}
""" + failure_cli + qualifying_cli + r"""
int main(int argc,char** argv) {
    if(argc==2){
        report_lifetime=true;
        const std::string_view mode=argv[1];
        if(mode.starts_with("qualifying-")){
            qualifying=true;
            qualifying_frame_timeout=mode=="qualifying-frame-timeout";
            qualifying_copy=mode=="qualifying-timeout"?Status::ExecutionFenceTimeout:
                            mode=="qualifying-removed"?Status::DeviceRemoved:
                            mode=="qualifying-signal-failed"?Status::GpuSubmissionFailed:Status::Success;
            return verifyDxrFallback(Media{},DxrMedia{},true);
        }
        Player active;
        if(mode=="unsafe-control")return 0; // real destructor must expose R8's repeat registration
        deny_self_terminate=mode=="termination-fallback";
        active.copy_signal_failed=mode=="copy-signal-failed";
        active.completed=mode=="copy-pending" || mode=="late-completed" || active.copy_signal_failed;
        active.copy_failed=mode=="copy-pending";
        const auto frame_error=mode=="frame-removed"?Status::DeviceRemoved:
                               mode=="frame-signal-failed"?Status::GpuSubmissionFailed:
                               Status::ExecutionFenceTimeout;
        return reportFailedNw23WarpFrame(active,DxrMedia{},frame_error,192u);
    }
    int event=1;
    ID3D12Fence fence;
    ID3D12Device device;
    QueriedAdapterCapabilities caps;
    auto run=[&](ExitCode expected) {
        Nw23WarpFenceTrace trace;
        assert(WaitForFenceValue(&fence,8,&event,5000,&trace)==expected);
        assert(fence.reads==1); // No second observation before the existing decision.
        if(expected!=ExitCode::Success)
            ReportNw23WarpFence(&fence,&device,8,5000,trace,caps);
    };
    run(ExitCode::ExecutionFenceTimeout);
    assert(waits==1 && counters==2 && fence.events==1 && fence.reads==2);
    fence={};fence.after=8;run(ExitCode::ExecutionFenceTimeout); // elapsed deadline cannot be turned into PASS
    fence={};fence.after=UINT64_MAX;device.removed=static_cast<HRESULT>(0x887A0005u);
    run(ExitCode::ExecutionFenceTimeout);
    fence={};fence.before=UINT64_MAX;run(ExitCode::DeviceRemoved);
    fence={};fence.armed=static_cast<HRESULT>(0x80070057u);
    run(ExitCode::GpuSubmissionFailed);assert(fence.events==1);
    observed=WAIT_FAILED;fence={};caps.driver_version="C:/Users/private/driver";
    run(ExitCode::GpuSubmissionFailed);
    observed=WAIT_TIMEOUT;fence={};have_clock=false;caps.driver_version="65536.0.0.0";
    run(ExitCode::ExecutionFenceTimeout);
    observed=WAIT_OBJECT_0;fence={};run(ExitCode::Success);
    // Non-probe calls in the optional binary do not sample QPC or read back.
    observed=WAIT_TIMEOUT;fence={};
    const auto counter_count=counters;
    assert(WaitForFenceValue(&fence,8,&event,5000)==ExitCode::ExecutionFenceTimeout);
    assert(counters==counter_count && fence.reads==1 && fence.events==1);

    // Independent second read of the same original registration: no new
    // notification registration, no signal/queue API, and a 30 s bound.
    expected_wait_ms=30000;have_clock=true;device.removed=S_OK;
    auto observe=[&](DWORD reason,std::uint64_t before,std::uint64_t after,bool expected) {
        observed=reason;fence={};fence.before=before;fence.after=after;
        const auto count=waits;
        const auto seen=ObserveNw23RegisteredFence(fence,device,&event,8);
        assert(waits==count+(before==UINT64_MAX?0u:1u) && fence.events==0);
        assert(seen.completed==expected);
        ReportNw23WarpObservation(8,seen);
    };
    observe(WAIT_OBJECT_0,7,8,true);
    observe(WAIT_OBJECT_0,8,8,true); // Completed in the gap; consume the actual event anyway.
    observe(WAIT_OBJECT_0,7,7,false);
    observe(WAIT_TIMEOUT,7,8,false);
    observe(WAIT_TIMEOUT,7,7,false);
    observe(WAIT_OBJECT_0,7,UINT64_MAX,false);
    observe(WAIT_OBJECT_0,UINT64_MAX,UINT64_MAX,false);
    observe(WAIT_FAILED,7,7,false);

    expected_wait_ms=5000;observed=WAIT_TIMEOUT;
    const DxrMedia media{};
    Player late;late.completed=true;
    assert(reportFailedNw23WarpFrame(late,media,Status::ExecutionFenceTimeout,192u)==50);
    assert(late.reports==1 && late.observations==1 && late.readbacks==1 && late.shutdown_count_==1);
    Player unrelated;unrelated.completed=true;
    assert(reportFailedNw23WarpFrame(unrelated,media,Status::PackageValidationFailed,192u)==70);
    assert(unrelated.reports==1 && !unrelated.observations && !unrelated.readbacks && !unrelated.shutdown_count_);
    Player bad_readback;bad_readback.completed=true;bad_readback.correct_size=false;
    assert(reportFailedNw23WarpFrame(bad_readback,media,Status::ExecutionFenceTimeout,192u)==50);
    assert(bad_readback.readbacks==1 && bad_readback.shutdown_count_==1);
}
""",encoding="utf-8",newline="\n")
    subprocess.run([cxx,"-std=c++20","-Wall","-Wextra","-Werror","-Wshadow","-Wconversion","-Wformat=2","-DNW23_WHOLE_FILM_DXR=1",
                    str(program),"-o",str(binary)],check=True,capture_output=True,text=True)
    result=subprocess.run([binary],check=True,capture_output=True,text=True)
    rows=result.stderr.splitlines()
    assert len(rows)==19 and rows[0]==FENCE_ROW and all(dxr.warp_fence_record(row) for row in rows[:7])
    assert [dxr.warp_observation(row,8) for row in rows[7:15]]==[
        "completed","completed","early_event","complete_without_event","not_completed",
        "device_removed","device_removed","wait_failed"]
    assert rows[15:]==[
        "NW23_WARP_LATE_IO=stage:readback exit:0 bytes:192 rgba32f_sha256:"+"a"*64,
        LATE_RETIRE_ROW,
        "NW23_WARP_LATE_IO=stage:readback exit:60 bytes:7 rgba32f_sha256:na",
        LATE_RETIRE_ROW]
    assert "after:8" in rows[1] and "outcome:timeout" in rows[1]
    assert "after:18446744073709551615" in rows[2] and "removed:0x887A0005" in rows[2]
    assert "outcome:removed_before" in rows[3] and "elapsed_us:na" in rows[3]
    assert "outcome:event_failed" in rows[4] and "event_hr:0x80070057" in rows[4]
    assert "outcome:wait_failed" in rows[5] and "win32:0x00000006" in rows[5] and rows[5].endswith("driver:na")
    assert "elapsed_us:na" in rows[6] and rows[6].endswith("driver:na")


    def child(mode):
        outcome=subprocess.run([binary,mode],capture_output=True,text=True,timeout=10)
        return outcome.returncode,outcome.stderr.splitlines()

    # With a truly pending faked target, the real C++ destructor, shutdown,
    # WaitForAllFrames and ReleasePlatform wait loop reproduce the old bug.
    code,events=child("unsafe-control")
    assert code==0 and events==["TEST_ARM_FENCE:8","TEST_RELEASE_PLATFORM","TEST_ARM_FENCE:8"]

    code,events=child("original-pending")
    assert code==50 and events==[dxr.WARP_TERMINAL_UNRESOLVED]
    code,events=child("termination-fallback")
    assert code==50 and events==[dxr.WARP_TERMINAL_UNRESOLVED,"TEST_SELF_TERMINATE_FAILED","TEST_FALLBACK_EXIT"]
    code,events=child("copy-pending")
    assert code==50 and events==["NW23_WARP_LATE_IO=stage:readback exit:50 bytes:0 rgba32f_sha256:na",
                                dxr.WARP_TERMINAL_READBACK]
    code,events=child("copy-signal-failed")
    assert code==50 and events==["NW23_WARP_LATE_IO=stage:readback exit:52 bytes:0 rgba32f_sha256:na",
                                dxr.WARP_TERMINAL_READBACK]
    code,events=child("late-completed")
    assert code==50 and events==["NW23_WARP_LATE_IO=stage:readback exit:0 bytes:192 rgba32f_sha256:"+"a"*64,
                                "TEST_RELEASE_PLATFORM",LATE_RETIRE_ROW]

    for mode,num in (("frame-removed",51),("frame-signal-failed",52)):
        code,events=child(mode)
        assert code==num and events==[dxr.WARP_TERMINAL_PROBE_FRAME+str(num)]

    # Exercise the actual seal-bearing native smoke path. The earlier frame has
    # already retired, then one real wait is modeled on the copy's distinct
    # fence 19. No C++ cleanup or retry is permitted if that copy fails.
    for mode,cause,code,arms in (
        ("qualifying-timeout","ExecutionFenceTimeout",50,["TEST_ARM_FENCE:19"]),
        ("qualifying-removed","DeviceRemoved",51,[]),
        ("qualifying-signal-failed","GpuSubmissionFailed",52,[]),
    ):
        result=subprocess.run([binary,mode],capture_output=True,text=True,timeout=10)
        assert result.returncode==code
        assert dxr.WARP_SMOKE_FRAME in result.stdout and "NW23_WARP_PHASE=readback" in result.stdout
        assert "NW23_WARP_PHASE=retire" not in result.stdout and "NW23_DXR_FALLBACK=verified" not in result.stdout
        assert result.stderr.splitlines()==["TEST_TIMELY_FRAME",*arms,
            'NW20_GRAPHICS_FAILURE=cue:0 name:"c_intro" resource:100 phase:nw23_warp_common_readback '
            f"tick:0 cue_start:0 exit:{code}({cause})",dxr.WARP_TERMINAL_PROBE_READBACK+str(code)]
    timed_frame=subprocess.run([binary,"qualifying-frame-timeout"],capture_output=True,text=True,timeout=10)
    assert timed_frame.returncode==50 and "NW23_WARP_PHASE=readback" not in timed_frame.stdout
    assert timed_frame.stderr.splitlines()==["TEST_ARM_FENCE:18",
        'NW20_GRAPHICS_FAILURE=cue:0 name:"c_intro" resource:100 phase:nw23_warp_common_frame '
        'tick:0 cue_start:0 exit:50(ExecutionFenceTimeout)',dxr.WARP_TERMINAL_PROBE_FRAME+"50"]
    success=subprocess.run([binary,"qualifying-success"],capture_output=True,text=True,timeout=10)
    assert success.returncode==0 and dxr.WARP_SMOKE_RETIRED in success.stdout
    assert dxr.native_asset_record({"package_sha256":"b"*64,"package_bytes":4903}) in success.stdout
    assert "NW23_DXR_FALLBACK=verified hardware:not_run" in success.stdout
    assert success.stderr.splitlines()==["TEST_TIMELY_FRAME","TEST_ARM_FENCE:19","TEST_RELEASE_PLATFORM"]



def test_warp_seal_probe_surfaces_fence_timeout_without_losing_or_leaking_evidence(tmp_path,monkeypatch):
    """The actual wait evidence survives exactly, while malformed data never escapes."""
    check_native_warp_fence_trace(tmp_path)
    for malformed in (FENCE_ROW.replace("driver:31.0.15.8","driver:C:/Users/private-driver"),
                      FENCE_ROW.replace("driver:31.0.15.8","driver:65536.0.15.8"),
                      FENCE_ROW.replace("after:7","after:18446744073709551616"),
                      FENCE_ROW.replace("wait:0x00000102","wait:0x00000000"),
                      FENCE_ROW.replace("deadline_ms:5000","deadline_ms:90000"),
                      FENCE_ROW.replace("outcome:timeout","outcome:wait_failed"),
                      FENCE_ROW+" ::error::private-injection"):
        assert not dxr.warp_fence_record(malformed)
        assert dxr.probe_excerpt(malformed)=="[no recognized records]"
    assert dxr.probe_excerpt(FENCE_ROW+"\n"+FENCE_ROW)==FENCE_ROW
    records=[FENCE_ROW,OBSERVATION_ROW,LATE_READBACK_ROW,LATE_RETIRE_ROW]
    assert dxr.probe_excerpt("\n".join(records))=="\n".join(records)
    for malformed in (OBSERVATION_ROW.replace("requested:8","requested:9"),
                      OBSERVATION_ROW.replace("after:8","after:7"),
                      OBSERVATION_ROW.replace("deadline_ms:30000","deadline_ms:30001"),
                      OBSERVATION_ROW+" ::error::private-injection",
                      OBSERVATION_ROW.replace("removed:0x00000000","removed:0x887A0005")):
        assert dxr.probe_excerpt("\n".join([FENCE_ROW,malformed,*records[2:]]))==FENCE_ROW
    assert dxr.probe_excerpt("\n".join(records[1:]))=="[no recognized records]"
    assert dxr.probe_excerpt("\n".join([*records[:2],LATE_RETIRE_ROW]))=="\n".join(records[:2])
    bad_size=LATE_READBACK_ROW.replace("bytes:132710400","bytes:132710401")
    assert dxr.probe_excerpt("\n".join([*records[:2],bad_size,LATE_RETIRE_ROW]))=="\n".join(records[:2])
    incomplete=OBSERVATION_ROW.replace("outcome:completed","outcome:not_completed").replace(
        "after:8","after:7").replace("wait:0x00000000","wait:0x00000102")
    incomplete_records=[FENCE_ROW,incomplete,dxr.WARP_TERMINAL_UNRESOLVED]
    assert dxr.probe_excerpt("\n".join(incomplete_records+incomplete_records[-1:]))=="\n".join(incomplete_records)
    copy_error="NW23_WARP_LATE_IO=stage:readback exit:50 bytes:0 rgba32f_sha256:na"
    copy_records=[*records[:2],copy_error,dxr.WARP_TERMINAL_READBACK]
    assert dxr.probe_excerpt("\n".join(copy_records+[LATE_RETIRE_ROW]))=="\n".join(copy_records)
    assert dxr.probe_excerpt("\n".join(records[:2]+[dxr.WARP_TERMINAL_UNRESOLVED]))=="\n".join(records[:2])
    assert dxr.probe_excerpt("\n".join(incomplete_records[:2]+[dxr.WARP_TERMINAL_UNRESOLVED+" private"]))==\
        "\n".join(incomplete_records[:2])
    for failure,code in dxr.WARP_COPY_FAILURES.items():
        ordinary=('NW20_GRAPHICS_FAILURE=cue:0 name:"c_intro" resource:100 phase:nw23_warp_common_readback '
                  f"tick:0 cue_start:0 exit:{failure}")
        terminal=dxr.WARP_TERMINAL_PROBE_READBACK+code
        safe="NW20_GRAPHICS_FAILURE=phase:nw23_warp_common_readback exit:"+failure
        assert dxr.probe_excerpt(ordinary+"\n"+terminal)==safe+"\n"+terminal
        assert dxr.probe_excerpt(terminal+"\n"+ordinary)==safe
        assert dxr.probe_excerpt(ordinary+"\n"+terminal+" private")==safe
        assert dxr.probe_excerpt(ordinary+"\n"+dxr.WARP_TERMINAL_PROBE_READBACK+"12")==safe
    fixture={"package_sha256":"b"*64,"package_bytes":4903}
    smoke_records=[FENCE_ROW,dxr.WARP_TERMINAL_PROBE_FRAME+"50"]
    exe=tmp_path/"comparison.exe"
    output=(dxr.native_asset_record(fixture)+"\nNW23_CUE_ROUTE=cue:0 route:world\n"
            "NW23_WARP_PHASE=initialize\nNW23_BACKEND=requested:auto actual:common\n"
            "NW23_WARP_PHASE=frame\nprivate-stdout-check C:\\Users\\TestName\\secret\n")
    errors=(r'NW20_GRAPHICS_FAILURE=cue:0 name:"private-label" resource:100 phase:nw23_warp_common_frame '
            "tick:0 cue_start:0 exit:50(ExecutionFenceTimeout)\n"
            r'NW_PLAYER_DIAGNOSTICS=[{"category":"gpu_execution","code":"fence_wait_failed",'
            r'"stage":"renderAtTick","message":"private-message","observed_value":"C:\\Users\\TestName"}]' "\n"
            "NW23_STARTUP_FAILURE=phase:root op:create id:1 exit:41 hr:0x80070057 removed:0x00000000\n"
            "NW23_STARTUP_FAILURE=phase:root op:private id:1 exit:41 hr:0x80070057 removed:0x00000000\n"
            "NW20_GRAPHICS_ADAPTER=vendor:1414 device:008C driver:private-driver build:26100\n"
            "::error::private-injection\n"+"\n".join(smoke_records)+"\n")
    calls=[]
    def failed(cmd,**kwargs):
        calls.append((cmd,kwargs))
        return subprocess.CompletedProcess(cmd,50,output,errors)
    monkeypatch.setattr(dxr.subprocess,"run",failed)
    with pytest.raises(ValueError) as failure:
        dxr.verify_warp_fallback(exe,fixture)
    text=str(failure.value)
    assert len(calls)==1 and calls[0][0]==[str(exe.resolve()),"--nw23-verify-fallback-smoke"]
    assert calls[0][1]["timeout"]==30 and calls[0][1]["capture_output"] and calls[0][1]["cwd"] is None
    assert "child returned exit 50" in text and "child stdout:" in text and "child stderr:" in text
    assert "NW23_WARP_PHASE=frame" in text and "phase:nw23_warp_common_frame exit:50(ExecutionFenceTimeout)" in text
    assert "category:gpu_execution code:fence_wait_failed stage:renderAtTick" in text
    assert all(text.count(row)==1 for row in smoke_records)
    assert LATE_READBACK_ROW not in text
    assert "phase:root op:create id:1 exit:41 hr:0x80070057 removed:0x00000000" in text
    assert all(x not in text for x in ("private-","TestName",str(exe)))

    def timed_out(cmd,**kwargs):
        raise subprocess.TimeoutExpired(cmd,kwargs["timeout"],output.encode(),errors.encode())
    monkeypatch.setattr(dxr.subprocess,"run",timed_out)
    with pytest.raises(ValueError) as deadline:
        dxr.verify_warp_fallback(exe,fixture)
    assert "process deadline exceeded (30s)" in str(deadline.value)
    assert "NW23_WARP_PHASE=frame" in str(deadline.value) and "private-" not in str(deadline.value)


def check_actual_auto_selector(tmp_path):
    """Compile the actual initialization callback with the real Auto policy."""
    cxx=shutil.which("c++") or shutil.which("clang++")
    if not cxx or sys.platform=="win32":
        return # Native Windows executes the compiled comparison executable in CI.
    cli=(ROOT/"src/cube/nw23_dxr_cli.inl").read_text(encoding="utf-8")
    a=cli.index("Status startDxr(")
    b=cli.index("enum class Nw23WarpTerminalReason",a)
    source=tmp_path/"warp-auto.cpp"
    binary=tmp_path/"warp-auto"
    source.write_text(r"""#include "cube/nw23_dxr_assets.h"
#include <cassert>
#include <cstdio>
#include <memory>
#include <tuple>
namespace dxr=cube::dxr;
using Status=nw::player::ExitCode;
namespace nw::player {
struct PlayerConfig { unsigned width,height; bool mask; };
}
struct Media {struct Mesh {nw::package::Package package;} loaded;};
struct DxrMedia {struct Side {int plan()const{return 19;}} assets;};
struct Nw23WarpFallbackFixture {struct Smoke {nw::package::Package package;} loaded;};
using Visit=std::tuple<bool,unsigned,unsigned,const nw::package::Package*>;
static std::vector<Visit> visits;
static Status ray_status=Status::OptionalFeatureUnsupported;
static Status common_status=Status::Success;
static unsigned active=0,retired=0;
struct Player {
    nw::player::PlayerConfig cfg;
    bool ray=false;
    explicit Player(const nw::player::PlayerConfig& c):cfg(c){assert(active++==0);}
    ~Player(){assert(active--==1);++retired;}
    bool SetWholeFilmDxr(int plan){assert(cfg.mask && plan==19);ray=true;return true;}
    Status initialize(const nw::package::Package& package){
        assert(cfg.mask);visits.emplace_back(ray,cfg.width,cfg.height,&package);
        return ray?ray_status:common_status;
    }
    bool whole_film_dxr_active()const{return ray;}
};
""" + cli[a:b] + r"""
int main() {
    const nw::player::PlayerConfig cfg{3840,2160,true};
    const Media media{};
    const DxrMedia optional{};
    const Nw23WarpFallbackFixture fhd{};
    std::unique_ptr<Player> selected;
    bool fell_back=false;
    auto run=[&](Status expected,bool fallback,std::vector<Visit> expected_visits,
                 const Nw23WarpFallbackFixture* fixture) {
        visits.clear();
        assert(startDxr(selected,cfg,media,optional,dxr::Arm::Auto,fell_back,fixture)==expected);
        assert(fell_back==fallback && visits==expected_visits);
        selected.reset();
    };
    const Visit full_ray{true,3840,2160,&media.loaded.package};
    const Visit full_common{false,3840,2160,&media.loaded.package};
    const Visit fhd_common{false,64,64,&fhd.loaded.package};
    run(Status::Success,true,{full_ray,fhd_common},&fhd);
    assert(retired==2);
    common_status=Status::ExecutionFenceTimeout;
    run(Status::ExecutionFenceTimeout,true,{full_ray,fhd_common},&fhd);
    ray_status=Status::RootSignatureCreationFailed;
    run(Status::RootSignatureCreationFailed,false,{full_ray},&fhd);
    ray_status=Status::Success;
    run(Status::Success,false,{full_ray},&fhd);
    ray_status=Status::OptionalFeatureUnsupported;common_status=Status::Success;
    run(Status::Success,true,{full_ray,full_common},nullptr);
}
""",encoding="utf-8",newline="\n")
    subprocess.run([cxx,"-std=c++20","-Wall","-Wextra","-Werror","-Wshadow","-Wconversion","-Wformat=2","-I",str(ROOT/"src"),
                    str(source),"-o",str(binary)],check=True,capture_output=True,text=True)
    subprocess.run([binary],check=True,capture_output=True,text=True)


def check_producer_provenance(root,monkeypatch):
    header=(ROOT/"src/cube/nw23_dxr_assets.h").read_text(encoding="utf-8")
    assert f'kWarpSmokeOracle="{dxr.warp.ORACLE_SHA256}"' in header
    assert f'kWarpSmokeWidth={dxr.warp.WIDTH}u,kWarpSmokeHeight={dxr.warp.HEIGHT}u' in header
    plan={"nw23_comparison":{"role":dxr.product_plan.NW23_PLAN_ROLE,"head":"2"*40},
          "jobs":{"windows-nw23-proof":True},"revision":"1"*40,"tree":"3"*40}
    raw=b"ordinary UHD immutable comparison input"
    monkeypatch.setattr(dxr.prior,"PROMOTED_NWP",dxr.digest(raw))
    controls={**dxr.production_identity.CAPTIONED_CONTROLS,"2160p":dxr.digest(raw)}
    profiles={p:{"render_extent":list(dxr.cube_delivery.CUBE_EXTENTS[p]),
                 "package_sha256":sha,"executable_sha256":"a"*64,
                 "file":dxr.cube_delivery.PLAYER if p=="1080p" else f"the-cube-{p}.exe"} for p,sha in controls.items()}
    ordinary={"revision":plan["revision"],"score_sha256":dxr.evidence.SCORE,"profiles":profiles}
    proof={"head":"2"*40,"revision":"1"*40,"tree":"3"*40,"ordinary":ordinary}
    with pytest.raises(ValueError,match="unbounded file"):
        dxr.verify_producer_proof(root,plan)
    dxr.emit_json(root/dxr.PRODUCTION_PROOF,proof)
    path=root/dxr.cube_delivery.PACKAGE
    path.write_bytes(raw[:-1]+b"?")
    with pytest.raises(ValueError,match="differs from qualified production bytes"):
        dxr.verify_producer_proof(root,plan)
    path.write_bytes(raw)
    for malformed in ({"head":"4"*40},{"revision":"5"*40},{"tree":"6"*40}):
        dxr.emit_json(root/dxr.PRODUCTION_PROOF,{**proof,**malformed})
        with pytest.raises(ValueError,match="foreign production proof"):
            dxr.verify_producer_proof(root,plan)
    for malformed in ({"render_extent":[1920,1080]},{"package_sha256":"9"*64},{"executable_sha256":"not a sha"}):
        dxr.emit_json(root/dxr.PRODUCTION_PROOF,{**proof,"ordinary":{**ordinary,"profiles":{
            **profiles,"2160p":{**profiles["2160p"],**malformed}}}})
        with pytest.raises(ValueError,match="foreign ordinary Windows production proof"):
            dxr.verify_producer_proof(root,plan)
    dxr.emit_json(root/dxr.PRODUCTION_PROOF,proof)
    assert dxr.verify_producer_proof(root,plan)==ordinary


def test_warp_seal_probe_requires_ordered_real_common_render_evidence(tmp_path,monkeypatch):
    exe=tmp_path/"comparison.exe"
    fixture={"package_sha256":"b"*64,"package_bytes":4903}
    readback=dxr.WARP_SMOKE_READBACK
    expected=[dxr.native_asset_record(fixture),"NW23_WARP_PHASE=initialize",
              "NW23_DXR_CAPABILITY=sm65:1 tier11:0 device5:1 actual:0 forced_mask:1",
              "NW23_FALLBACK=requested:auto reason:optional_capability_unsupported exit:24",
              "NW23_BACKEND=requested:auto actual:common","NW23_WARP_PHASE=frame",dxr.WARP_SMOKE_FRAME,
              "NW23_WARP_PHASE=readback",readback,"NW23_WARP_PHASE=retire",dxr.WARP_SMOKE_RETIRED,
              "NW23_FALLBACK_CONTROL=software gate:forced_unsupported actual:common frames:1",
              "NW23_DXR_FALLBACK=verified hardware:not_run"]
    def set_result(lines,exit_code=0):
        monkeypatch.setattr(dxr.subprocess,"run",lambda cmd,**_k:
                            subprocess.CompletedProcess(cmd,exit_code,"\n".join(lines),""))
    set_result(expected)
    assert dxr.verify_warp_fallback(exe,fixture)==dxr.smoke_receipt(fixture)
    for failure in (FENCE_ROW,OBSERVATION_ROW,LATE_READBACK_ROW,LATE_RETIRE_ROW,dxr.WARP_TERMINAL_UNRESOLVED,
                    dxr.WARP_TERMINAL_READBACK,dxr.WARP_TERMINAL_PROBE_READBACK+"50"):
        monkeypatch.setattr(dxr.subprocess,"run",lambda cmd,**_k:
                            subprocess.CompletedProcess(cmd,0,"\n".join(expected),failure))
        with pytest.raises(ValueError,match="inconsistent headless WARP"):
            dxr.verify_warp_fallback(exe,fixture)
    set_result(expected,50)
    with pytest.raises(ValueError,match="child returned exit 50"):
        dxr.verify_warp_fallback(exe,fixture)
    malformed=[expected[-1:],expected[:5]+expected[4:5]+expected[5:],
               expected[:8]+[expected[9],expected[8]]+expected[10:],
               expected[:2]+[expected[2].replace("forced_mask:1","forced_mask:0")]+expected[3:],
               expected[:2]+[expected[2].replace("actual:0","actual:1")]+expected[3:],
               expected[:3]+[expected[3].replace("exit:24","exit:41")]+expected[4:],
               expected[:4]+[expected[4].replace("actual:common","actual:dxr")]+expected[5:],
               expected[:6]+[expected[6].replace("width:64","width:3840")]+expected[7:],
               expected[:8]+[expected[8].replace("bytes:65536","bytes:132710400")]+expected[9:],
               expected[:8]+[readback.replace(dxr.warp.ORACLE_SHA256,"f"*64)]+expected[9:]]
    for missing in range(len(expected)):
        malformed.append(expected[:missing]+expected[missing+1:])
    for wrong in malformed:
        set_result(wrong)
        with pytest.raises(ValueError,match="missing or inconsistent"):
            dxr.verify_warp_fallback(exe,fixture)
    check_actual_auto_selector(tmp_path)
    check_producer_provenance(tmp_path,monkeypatch)
