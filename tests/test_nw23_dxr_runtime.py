"""Portable player/sidecar binding, including a real two-cue frame program. No DXR device."""
import os
import shutil
import subprocess

import pytest

from test_nw20_whole_player import ROOT, SOURCES


DRIVER = r'''
#include "player/package_player.h"
#include "player/package_loader.h"
#include "player/whole_film_dxr_root.h"
#include <cassert>
#include <fstream>
#include <limits>
#include <iterator>

using namespace nw::player;
using namespace nw::package;
static std::vector<std::uint8_t> program(){
    std::vector<std::uint8_t> b(88);
    auto w=[&](size_t o,uint32_t v){ std::memcpy(&b[o],&v,4); };
    std::memcpy(b.data(),"DXBC",4);w(24,88);w(28,2);w(32,40);w(36,56);
    std::memcpy(&b[40],"SFI0",4);w(44,8);w(48,0x100000);
    std::memcpy(&b[56],"DXIL",4);w(60,24);w(64,0x50065);std::memcpy(&b[72],"DXIL",4);
    return b;
}
static void checkRoot(){
    using namespace whole_dxr;
    constexpr auto& layout=kWholeDxrBindings;
    assert(layout.size()==6 && WholeDxrRootCost(4)==7 && WholeDxrRootCost(6)==11);
    assert(layout[0].kind==RootKind::Constants && layout[0].slot==0 && layout[0].count==4);
    assert(layout[1].kind==RootKind::UavTable && layout[1].slot==0 && layout[1].count==1);
    assert(layout[2].kind==RootKind::SrvTable && layout[2].slot==0 && layout[2].count==1);
    assert(layout[3].kind==RootKind::UavTable && layout[3].slot==1 && layout[3].count==1);
    assert(kTlasRootParameter==4 && kParentsRootParameter==5);
    assert(layout[4].kind==RootKind::RootSrv && layout[4].slot==1);
    assert(layout[5].kind==RootKind::RootSrv && layout[5].slot==2);
    for(const auto& row:layout) assert(row.space==0);
    RootSignatureRecord root{};
    root.root_signature_id=1; root.family="compute.math_noise"; root.convention="compute.math_noise.v1";
    root.dword_cost=7;
    root.bindings={{"params","cbv",0,0,0},{"output","uav",0,0,1},
                   {"input","srv",0,0,2},{"film_prepared","uav",1,0,3}};
    root.blob=MakeRootSignatureBlob(root.family,root.bindings,0u);
    assert(ExactWholeCommonRoot(root));
    auto bad=root; bad.root_signature_id=2; assert(!ExactWholeCommonRoot(bad));
    bad=root; bad.convention="different"; assert(!ExactWholeCommonRoot(bad));
    bad=root; bad.dword_cost=8; assert(!ExactWholeCommonRoot(bad));
    bad=root; bad.bindings[2].space=1; bad.blob=MakeRootSignatureBlob(bad.family,bad.bindings,0u);
    assert(!ExactWholeCommonRoot(bad)); // Authenticated but incompatible SRV space.
    bad=root; std::swap(bad.bindings[1].root_parameter,bad.bindings[2].root_parameter);
    bad.blob=MakeRootSignatureBlob(bad.family,bad.bindings,0u); assert(!ExactWholeCommonRoot(bad));
    bad=root; bad.blob=MakeRootSignatureBlob(bad.family,bad.bindings,1u); assert(!ExactWholeCommonRoot(bad));
    bad=root; bad.blob[10]^=1u; assert(!ExactWholeCommonRoot(bad));
    bad=root; bad.bindings[3]=bad.bindings[2]; assert(!ExactWholeCommonRoot(bad));
}
static void checkView(){
    const auto b=program(); assert(whole_dxr::Compute65(b));
    for(auto offset:{0,24,28,32,36,40,44,50,56,60,64,66,72}){
        auto bad=b;bad[offset]^=0xff;assert(!whole_dxr::Compute65(bad));
    }
    WholeFilmDxrBox box{-1,-1,-1,1,1,1};
    assert(whole_dxr::ValidBox(box));
    auto other=box;other.max_x=2;
    const auto boxes=std::span(&box,1),different=std::span(&other,1);
    assert(whole_dxr::SameBoxes(boxes,boxes) && !whole_dxr::SameBoxes(boxes,different));
    other.min_z=std::numeric_limits<float>::quiet_NaN();assert(!whole_dxr::ValidBox(other));
    other=box;other.min_y=other.max_y;assert(!whole_dxr::ValidBox(other));
    other=box;other.max_x=std::numeric_limits<float>::infinity();assert(!whole_dxr::ValidBox(other));

    std::uint32_t topology[]={0x0002ffffu,0x00010000u,0x00020001u};
    assert(whole_dxr::ValidParents(topology));
    topology[2]=0x00020004u;assert(!whole_dxr::ValidParents(topology)); // self-parent
    topology[2]=0x00010001u;assert(!whole_dxr::ValidParents(topology)); // backward subtree end
    topology[2]=0x00030001u;assert(!whole_dxr::ValidParents(topology)); // beyond buffer
    const std::uint32_t r0[]={0,1},r1[]={0,2};
    assert(whole_dxr::SameInputs({boxes,r0},{boxes,r0}));
    assert(!whole_dxr::SameInputs({boxes,r0},{boxes,r1}));
    assert(!whole_dxr::SameInputs({boxes,r0},{boxes,{}}));
    const WholeFilmDxrCue cues[]={{boxes},{boxes}};
    WholeFilmDxrShader rays[]={{1,0,b},{2,1,b}};
    const WholeFilmDxrPlan plan{cues,rays};
    assert(whole_dxr::ValidPlan(plan) && whole_dxr::Find(plan,2)==&rays[1] && !whole_dxr::Find(plan,3));
    rays[1].shader_id=1;assert(!whole_dxr::ValidPlan(plan));rays[1].shader_id=2;
    rays[0].cue_index=2;assert(!whole_dxr::ValidPlan(plan));
    PackagePlayer invalid;
    assert(!invalid.SetWholeFilmDxr(plan));rays[0].cue_index=0;
    assert(!invalid.SetWholeFilmDxr(plan)); // cannot silently downgrade an invalid request
}
static std::vector<std::uint8_t> file(const char* path){
    std::ifstream in(path,std::ios::binary);
    return {std::istreambuf_iterator<char>(in),{}};
}
int main(int argc,char** argv){
    assert(argc==2 || argc==3);checkRoot();checkView();
    auto data=file(argv[1]);Package pkg;std::vector<Diagnostic> diag;
    assert(DecodePackage(data.data(),data.size(),pkg,diag,true));
    const auto b=program();
    WholeFilmDxrBox box{-1,-1,-1,1,1,1};const auto boxes=std::span(&box,1);
    std::vector<WholeFilmDxrCue> cues;std::vector<WholeFilmDxrShader> rays;
    std::vector<WholeFilmDxrBox> storage;std::vector<std::uint32_t> parents;
    if(argc==2){
        // Turn the real fixture's operations into two blocks, giving each
        // primary its own slot as the ordinary whole-film exporter does.
        const auto src=pkg.frame;
        auto& sh=pkg.shaders.front();sh.shader_id=1;sh.entry_point="CSMain";sh.root_signature_id=1;
        sh.thread_group_x=sh.thread_group_y=8;sh.thread_group_z=1;
        auto s2=sh;s2.shader_id=2;pkg.shaders.push_back(s2);
        auto& clock=pkg.parameters.front();clock.name="time";clock.type="uint";clock.value.assign(4,0);
        auto duration=clock;duration.name="nw13.film.duration_ticks";duration.parameter_id=99;duration.value[0]=24;
        pkg.parameters.push_back(duration);pkg.frame.clear();
        for(unsigned c=0;c!=2;++c){
            pkg.frame.push_back({"frame.select_cue",{{OperandType::U32,12*c},{OperandType::U32,12*(c+1)},{OperandType::U32,0}}});
            bool emitted=false;
            for(auto op:src){
                if(op.opcode=="frame.dispatch"){
                    if(emitted) continue; // fixture deliberately repeats; whole film admits one primary.
                    emitted=true;op.operands.back().u32=c+1;
                }
                pkg.frame.push_back(op);
            }
            cues.push_back({boxes});rays.push_back({c+1,c,b});
        }
    }else{
        // Optional invocation against the real dev-DXC NWP/sidecar. This
        // checks the complete native stage plan independently of rendering.
        data=file(argv[2]);auto u=[&](size_t off){uint32_t v;std::memcpy(&v,data.data()+off,4);return v;};
        assert(data.size()>64 && !std::memcmp(data.data(),"NWD2",4));
        const auto nc=u(8),ns=u(12),nb=u(16),np=u(20);
        const size_t flags=64+24*nc,bo=flags+16*ns,po=bo+24*nb,begin=po+4*np;
        const auto stages=std::count_if(pkg.shaders.begin(),pkg.shaders.end(),[](const auto& shader){
            return shader.entry_point=="CSMain" || shader.entry_point=="FilmSurfaceDofDepth";});
        assert(nc==15 && ns==static_cast<uint32_t>(stages) && begin<=data.size() && u(24)==data.size()-begin);
        storage.resize(nb);parents.resize(np);std::memcpy(storage.data(),data.data()+bo,24*nb);
        if(np) std::memcpy(parents.data(),data.data()+po,4*np);
        for(uint32_t c=0;c<nc;++c){
            const auto o=64+24*c;const auto first=u(o+8),count=u(o+12),pf=u(o+16),pc=u(o+20);
            assert(first<=nb && count<=nb-first && pf<=np && pc<=np-pf);
            cues.push_back({std::span(storage).subspan(first,count),std::span(parents).subspan(pf,pc)});
        }
        for(uint32_t j=0;j<ns;++j){
            const auto o=flags+16*j;
            rays.push_back({u(o),u(o+4),std::span<const uint8_t>(data).subspan(begin+u(o+8),u(o+12))});
        }
    }
    const WholeFilmDxrPlan plan{cues,rays};
    PackagePlayer engine;assert(engine.SetWholeFilmDxr(plan));assert(!engine.SetWholeFilmDxr(plan));
    assert(!engine.whole_film_dxr_active() && !engine.whole_film_dxr_last_dispatch_count());
    assert(engine.BuildFramePlanForTesting(pkg));
    std::swap(rays[0].cue_index,rays.back().cue_index);
    assert(!engine.BuildFramePlanForTesting(pkg)); // cannot borrow another cue's TLAS
    std::swap(rays[0].cue_index,rays.back().cue_index);
    const auto saved=rays[0].shader_id;rays[0].shader_id=UINT32_MAX;
    assert(!engine.BuildFramePlanForTesting(pkg));rays[0].shader_id=saved;
    assert(engine.BuildFramePlanForTesting(pkg));
    if(argc==2){
        auto bad=pkg;
        const auto pos=std::find_if(bad.frame.begin(),bad.frame.end(),[](const auto& op){return op.opcode=="frame.dispatch";});
        assert(pos!=bad.frame.end());
        const auto duplicate=*pos;bad.frame.insert(pos,duplicate);
        assert(!engine.BuildFramePlanForTesting(bad)); // repeated primary must not be presented as one real ray dispatch
        // Hardware capability absence must not become a successful backend
        // switch inside PackagePlayer. The explicit auto selector owns fallback.
        Package original;auto source=file(argv[1]);assert(DecodePackage(source.data(),source.size(),original,diag,true));
        PlayerConfig cfg;cfg.headless=true;cfg.create_window=false;
        PackagePlayer strict(cfg);assert(strict.SetWholeFilmDxr(plan));
        assert(strict.initialize(original)==ExitCode::OptionalFeatureUnsupported);
        assert(!strict.whole_film_dxr_active() && strict.whole_film_dxr_last_shader_ids().empty());
        cfg.disable_whole_film_dxr_for_testing=true;PackagePlayer unsafe(cfg);assert(unsafe.SetWholeFilmDxr(plan));
        assert(unsafe.initialize(original)==ExitCode::InvalidArguments);
    }
}
'''


def test_native_dxr_runtime_bindings(tmp_path):
    cxx = shutil.which("c++") or shutil.which("clang++")
    if os.name == "nt" or not cxx:
        pytest.skip("portable host check; Windows CI compiles and exercises its own target")
    source = tmp_path / "driver.cpp"
    source.write_text(DRIVER, encoding="utf-8")
    exe = tmp_path / "runtime"
    subprocess.run([cxx, "-std=c++20", "-O1", "-fno-exceptions", "-fno-rtti",
                    "-DNW_PROFILE_DEV=1", "-DNW23_WHOLE_FILM_DXR=1",
                    "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                    "-I", "src", "-I", "src/player", "-I", "src/package", "-I", "src/platform",
                    str(source), *SOURCES[1:], "-o", str(exe)], cwd=ROOT, check=True)
    subprocess.run([exe, "fixtures/nw04/compute_display.nwp"], cwd=ROOT, check=True)
