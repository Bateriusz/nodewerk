#include "cube/nw23_dxr_assets.h"

#include <cassert>
#include <fstream>
#include <iostream>
#include <iterator>
#include <string>

namespace {
using namespace cube::dxr;
using Vec=std::vector<std::uint8_t>;
void put(Vec& v,std::size_t off,std::uint32_t x){
    for(auto i=0u;i<4u;++i) v.at(off+i)=static_cast<std::uint8_t>(x>>(8u*i));
}
Vec shaderShape(){ // Structure-only test double; never executed as a shader.
    Vec s(44); std::memcpy(s.data(),"DXBC",4); s[4]=1; put(s,20,1); put(s,28,3);
    const auto part=[&](unsigned i,const char* tag,unsigned size){
        const auto pos=static_cast<std::uint32_t>(s.size()); put(s,32u+4u*i,pos);
        s.resize(pos+8u+size); std::memcpy(&s[pos],tag,4);put(s,pos+4,size);return pos+8;
    };
    put(s,part(0,"SFI0",8),0x100000u);
    part(1,"PSV0",24);
    auto at=part(2,"DXIL",40);put(s,at,0x50065u);put(s,at+4,10);
    std::memcpy(&s[at+8],"DXIL",4);put(s,at+12,0x105u);put(s,at+16,16);put(s,at+20,16);
    std::memcpy(&s[at+24],"BC\xc0\xde",4);
    put(s,24,static_cast<std::uint32_t>(s.size())); return s;
}
Vec side(const Vec& code){
    constexpr auto count=2u, slots=3u, boxes=4u, words=2u;
    constexpr auto data=64u+24u*count+16u*slots+24u*boxes+4u*words;
    Vec s(data);std::memcpy(s.data(),"NWD2",4);
    put(s,4,2);put(s,8,count);put(s,12,slots);put(s,16,boxes);put(s,20,words);
    const auto n=static_cast<std::uint32_t>(code.size());put(s,24,3u*n);
    const std::array<std::uint32_t,24> info{0,7,0,3,0,2,7,22,3,1,2,0,3,0,0,n,5,0,n,n,17,1,2u*n,n};
    for(std::size_t i=0;i<info.size();++i) put(s,64+4*i,info[i]);
    for(auto i=0u;i<boxes;++i) for(auto j=3u;j<6u;++j)
        put(s,64u+24u*count+16u*slots+24u*i+4u*j,std::bit_cast<std::uint32_t>(1.0f));
    put(s,data-8u,0x1ffffu);put(s,data-4u,0x10001u);
    for(auto i=0u;i<slots;++i) s.insert(s.end(),code.begin(),code.end());
    return s;
}
void contract(){
    const auto fixture=shaderShape(); const auto valid=side(fixture); std::string hex(64,'0');
    std::vector<ExpectedCue> sequence{{0,7,{3,5},1,16,{0x1ffffu,0x10001u}},{7,22,{17},1,17,{}}};
    const auto accept=[&](const auto& data){ Assets out;return decode(data,hex,sequence,out);};
    // A real NFS v3 tail with two nodes. A forged sibling side is still
    // topologically legal but must not be accepted against the Common edge.
    Vec scene(120+28+36+48); put(scene,0,0x3153464e); put(scene,4,3);
    put(scene,8,1); put(scene,112,120); put(scene,120,0x314d4653);
    put(scene,148,0x31545250);put(scene,152,2);
    for(auto i:{200u,204u,224u,228u})put(scene,i,UINT32_MAX);
    put(scene,204,1);
    ExpectedCue actual;
    assert(topology(scene,actual) && actual.worldBoxes==1u && actual.parents==sequence[0].parents);
    put(scene,200,1);assert(!topology(scene,actual)); // two different parents/sides
    put(scene,204,UINT32_MAX);assert(topology(scene,actual) && actual.parents[1]==0x10000u);
    put(scene,200,UINT32_MAX);assert(!topology(scene,actual)); // unreachable
    assert(accept(valid));
    Assets out; assert(decode(valid,hex,sequence,out));
    assert(out.plan().cues[1].boxes[0].max_z==1 && out.plan().shaders[2].shader_id==17);
    const auto badWord=[&](std::size_t o,std::uint32_t x){auto v=valid; put(v,o,x);assert(!accept(v)); };
    badWord(0,0); badWord(4,1); badWord(8,65535);badWord(12,0xffffffff);badWord(16,32769);
    badWord(20,32769);badWord(24,0xffffffff);badWord(28,1);badWord(32,1);
    badWord(64+24,8);badWord(64+24+8,0);badWord(64+40,0);badWord(64+44,2);
    constexpr auto ss=64u+2u*24u,bs=ss+3u*16u,ps=bs+4u*24u;
    badWord(ss+4,1);badWord(ss+16,3);badWord(ss+24,0);badWord(ss+28,3);
    badWord(bs,0x7f800000u);badWord(bs+12,0);badWord(ps,0xffffu);badWord(ps,0x2ffffu);badWord(ps+4,0x10000u);badWord(ps+4,0);badWord(ps+4,2);badWord(ps+4,UINT32_MAX);
    assert(out.arms[0].parents.size()==2u && out.arms[0].parents[1]==0x10001u && out.arms[1].parents.empty());
    for(const auto size:{0u,63u,64u,159u}) assert(!accept(Vec(valid.begin(),valid.begin()+size)));
    auto extra=valid;extra.push_back(0);assert(!accept(extra));
    std::swap(sequence[0].slots[0],sequence[0].slots[1]);assert(!accept(valid));
    for(auto change:std::array<std::pair<std::size_t,std::uint32_t>,6>{{{4,0},{28,65535},{32,0xfffffff8u},
              {36,44},{52,0},{104,0x50060}}}){
        auto v=fixture;put(v,change.first,change.second);assert(!releaseRayContainer(v));
    }
    const std::array<std::uint32_t,2> expected{1,5}, reversed{5,1};
    assert(submitted(true,true,expected,expected));assert(submitted(false,false,{},expected));
    assert(!submitted(false,true,{},expected));assert(!submitted(true,true,reversed,expected));
    assert(!submitted(true,true,{},expected));assert(!submitted(false,false,expected,expected));
    using Code=nw::player::ExitCode;
    for(const auto real:{Code::Success,Code::OptionalFeatureUnsupported,Code::PipelineStateCreationFailed,
                         Code::DeviceRemoved,Code::ResourceAllocationFailed,Code::GpuSubmissionFailed}){
        for(const auto arm:{Arm::Common,Arm::Dxr,Arm::Auto}){
            std::vector<bool> attempts; bool fallback=true;
            const auto code=initialize(arm,[&](bool ray){attempts.push_back(ray);return ray?real:Code::Success;},fallback);
            const bool shouldFallback=arm==Arm::Auto && real==Code::OptionalFeatureUnsupported;
            assert(fallback==shouldFallback);
            assert(attempts== (shouldFallback?std::vector<bool>{true,false}:std::vector<bool>{arm!=Arm::Common}));
            assert(code==(arm==Arm::Common || shouldFallback?Code::Success:real));
        }
    }
    bool failedCommon=false;
    assert(initialize(Arm::Auto,[](bool ray){return ray?Code::OptionalFeatureUnsupported:Code::ExecutionFenceTimeout;},
                      failedCommon)==Code::ExecutionFenceTimeout && failedCommon);
    const auto command=[](std::vector<std::string> a){std::vector<char*> args;
        for(auto& text:a) args.push_back(text.data());
        return parse(static_cast<int>(args.size()),args.data(),22);
    };
    const auto list=command({"cube","--nw23-hash","dxr","0,7,21,0"});
    assert(list.action==Action::Hash && list.arm==Arm::Dxr && list.ticks==std::vector<std::uint32_t>({0,7,21,0}));
    assert(command({"cube","--nw23-profile","common","7"}).action==Action::Profile);
    assert(command({"cube","--nw23-play","auto"}).action==Action::Play);
    assert(command({"cube","--nw23-verify-fallback"}).action==Action::Fallback);
    assert(command({"cube","--verify-dxr-assets"}).action==Action::Assets);
    for(const auto* bad:{"","-1","22","42949672960","4,","1,,2"," 2","2x"})
        assert(command({"cube","--nw23-hash","dxr",bad}).action==Action::Invalid);
    assert(command({"cube","--nw23-profile","auto","4"}).action==Action::Invalid);
    assert(command({"cube","--nw23-play","bad"}).action==Action::Invalid);
    assert(command({"cube","--nw23-play","common","extra"}).action==Action::Invalid);
    assert(command({"cube","--nw23-typo"}).action==Action::Invalid);
    assert(command({"cube","--verify-assets"}).action==Action::None);
}
#ifdef NW23_VERIFY_EXPORTED
Vec read(const char* path){std::ifstream f(path,std::ios::binary);return {std::istreambuf_iterator<char>(f),{}};}
#endif
}

int main(int argc,char** argv){
    contract();
#ifdef NW23_VERIFY_EXPORTED
    if(argc==3){
        const auto common=read(argv[1]), raw=read(argv[2]);
        nw::package::Package package;std::vector<nw::package::Diagnostic> diagnostics;
        if(!nw::package::DecodePackage(common.data(),common.size(),package,diagnostics,true)) return 2;
        std::vector<cube::dxr::ExpectedCue> sequence;
        cube::dxr::Assets out;
        if(!cube::dxr::schedule(package,sequence) ||
           !cube::dxr::decode(raw,nw::package::Sha256Hex(common),sequence,out)) return 3;
        std::cout<<"NWD2_WITH_REAL_COMMON=verified cues:"<<out.arms.size()
                 <<" shaders:"<<out.shaders.size()<<" boxes:"<<out.boxes.size()<<" parent_words:"<<out.parents.size()<<"\n";
        return 0;
    }
#else
    (void)argv;
#endif
    return argc!=1;
}
