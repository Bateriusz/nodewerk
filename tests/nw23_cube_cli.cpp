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
Vec shaderShape(bool fine){ // Structure-only test double; never executed as a shader.
    Vec s(44); std::memcpy(s.data(),"DXBC",4); s[4]=1; put(s,20,1); put(s,28,3);
    const auto part=[&](unsigned i,const char* tag,unsigned size){
        const auto pos=static_cast<std::uint32_t>(s.size()); put(s,32u+4u*i,pos);
        s.resize(pos+8u+size); std::memcpy(&s[pos],tag,4);put(s,pos+4,size);return pos+8;
    };
    put(s,part(0,"SFI0",8),0x100000u);
    const auto psv=part(1,"PSV0",36u+(fine?48u:24u));
    put(s,psv,24);put(s,psv+28,1u+static_cast<unsigned>(fine));put(s,psv+32,24);
    put(s,psv+36,4);put(s,psv+44,1);put(s,psv+48,1);put(s,psv+52,16);
    if(fine){put(s,psv+60,4);put(s,psv+68,2);put(s,psv+72,2);put(s,psv+76,11);}
    auto at=part(2,"DXIL",40);put(s,at,0x50065u);put(s,at+4,10);
    std::memcpy(&s[at+8],"DXIL",4);put(s,at+12,0x105u);put(s,at+16,16);put(s,at+20,16);
    std::memcpy(&s[at+24],"BC\xc0\xde",4);
    put(s,24,static_cast<std::uint32_t>(s.size())); return s;
}
Vec side(const Vec& rayCode,const Vec& worldCode,bool fine=true){
    constexpr auto count=2u, slots=3u;
    const auto words=fine?2u:0u,boxes=2u+words;
    const auto data=64u+24u*count+16u*slots+24u*boxes+4u*words;
    Vec s(data);std::memcpy(s.data(),"NWD2",4);
    put(s,4,2);put(s,8,count);put(s,12,slots);put(s,16,boxes);put(s,20,words);
    const auto n=static_cast<std::uint32_t>(rayCode.size()),world=static_cast<std::uint32_t>(worldCode.size());put(s,24,2u*n+world);
    const std::array<std::uint32_t,24> info{0,7,0,1u+words,0,words,7,22,1u+words,1,words,0,3,0,0,n,5,0,n,n,17,1,2u*n,world};
    for(std::size_t i=0;i<info.size();++i) put(s,64+4*i,info[i]);
    for(auto i=0u;i<boxes;++i) for(auto j=3u;j<6u;++j)
        put(s,64u+24u*count+16u*slots+24u*i+4u*j,std::bit_cast<std::uint32_t>(1.0f));
    if(fine){put(s,data-8u,0x1ffffu);put(s,data-4u,0x10001u);}
    s.insert(s.end(),rayCode.begin(),rayCode.end());s.insert(s.end(),rayCode.begin(),rayCode.end());
    s.insert(s.end(),worldCode.begin(),worldCode.end());
    return s;
}
void contract(){
    const auto fixture=shaderShape(true), world=shaderShape(false); const auto valid=side(fixture,world); std::string hex(64,'0');
    std::vector<ExpectedCue> sequence{{0,7,{3,5},1,16,{0x1ffffu,0x10001u},RayRoute::PartitionFine},
                                      {7,22,{17},1,17,{},RayRoute::World}};
    const auto accept=[&](const auto& data){ Assets out;return decode(data,hex,sequence,out);};
    // A real NFS v3 tail with two nodes. A forged sibling side is still
    // topologically legal but must not be accepted against the Common edge.
    Vec scene(120+28+36+48); put(scene,0,0x3153464e); put(scene,4,3);
    put(scene,8,1); put(scene,112,120); put(scene,120,0x314d4653);
    put(scene,148,0x31545250);put(scene,152,2);
    for(auto i:{200u,204u,224u,228u})put(scene,i,UINT32_MAX);
    put(scene,204,1);
    ExpectedCue actual;
    assert(topology(scene,actual) && actual.worldBoxes==1u && actual.route==RayRoute::PartitionFine &&
           actual.parents==sequence[0].parents);
    put(scene,188,0x29000000u); // tiny finite nonzero component
    assert(topology(scene,actual) && actual.route==RayRoute::PartitionBroad && actual.parents.empty());
    put(scene,188,0);
    for(const auto planes:{4097u,32769u}){
        auto longer=scene;longer.resize(148u+36u+24u*planes);put(longer,152,planes);
        assert(topology(longer,actual) && actual.route==RayRoute::PartitionBroad && actual.parents.empty());
    }
    std::vector<ExpectedCue> over(9,sequence[0]);
    for(auto& c:over)c.parents.resize(kFinePlanes);
    over.back().parents.resize(1u);
    assert(fitRoutes(over));
    assert(over[6].route==RayRoute::PartitionFine && over[7].route==RayRoute::PartitionBroad && over[7].parents.empty() &&
           over[8].route==RayRoute::PartitionFine);
    put(scene,200,1);assert(!topology(scene,actual)); // two different parents/sides
    put(scene,204,UINT32_MAX);assert(topology(scene,actual) && actual.parents[1]==0x10000u);
    put(scene,200,UINT32_MAX);assert(!topology(scene,actual)); // unreachable
    assert(accept(valid));
    assert(!accept(side(world,world))); // No t2 in a required fine program
    assert(!accept(side(fixture,fixture))); // t2 present on supposedly broad/world program
    const auto psvPayload=le32(fixture,36u)+8u;
    auto wrongSpace=fixture;put(wrongSpace,psvPayload+40u,1u);
    assert(!accept(side(wrongSpace,world))); // TLAS in space 1 is not bound by the exact root.
    wrongSpace=fixture;put(wrongSpace,psvPayload+64u,1u);
    assert(!accept(side(wrongSpace,world))); // Hidden/mis-spaced parent SRV.

    assert(!accept(side(world,world,false))); // unauthorized blanket broad downgrade
    auto broad=sequence;broad[0].route=RayRoute::PartitionBroad;broad[0].parents.clear();
    Assets broadOut;
    assert(decode(side(world,world,false),hex,broad,broadOut));
    assert(broadOut.arms[0].parents.empty() && broadOut.arms[0].boxes.size()==1u);
    Assets wrongBroad;
    assert(!decode(side(fixture,world,false),hex,broad,wrongBroad));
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
    const auto psv=le32(fixture,36)+8u,dxil=le32(fixture,40)+8u;
    for(auto change:std::array<std::pair<std::size_t,std::uint32_t>,10>{{{4,0},{28,65535},{32,0xfffffff8u},
              {36,44},{52,0},{dxil,0x50060},{psv,UINT32_MAX},{psv+28,3},{psv+32,23},{psv+72,3}}}){
        auto v=fixture;put(v,change.first,change.second);assert(!releaseRayContainer(v,true));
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
    assert(command({"cube","--nw23-verify-fallback-smoke"}).action==Action::FallbackSmoke);
    assert(command({"cube","--nw23-verify-fallback-smoke","arbitrary.nwp"}).action==Action::Invalid);
    static_assert(kWarpSmokeWidth==64u && kWarpSmokeHeight==64u && kWarpSmokeBytes==65536u);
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
    if(argc==3 && std::string_view(argv[1])=="--warp-smoke"){
        const auto bytes=read(argv[2]);
        if(bytes.empty() || bytes.size()>kWarpSmokePackageLimit) return 5;
        nw::package::Package package;
        std::vector<nw::package::Diagnostic> diagnostics;
        if(!nw::package::DecodePackage(bytes.data(),bytes.size(),package,diagnostics,true)) return 5;
        if(package.shaders.size()!=1u || package.shaders[0].target!="cs_6_0" ||
           package.resources.size()!=2u || package.resources[1].size_bytes!=kWarpSmokeBytes ||
           package.root_signatures.size()!=1u || package.root_signatures[0].dword_cost!=5u ||
           package.frame.size()!=5u || package.frame[3].opcode!="frame.dispatch" ||
           package.frame[3].operands[0].u32!=256u || package.frame[4].opcode!="frame.present" ||
           package.frame[4].operands[0].u32!=2u) return 5;
        bool width=false,height=false;
        for(const auto& parameter:package.parameters){
            if(parameter.name=="nw05.present.width")
                width=parameter.value.size()==4u && le32(parameter.value,0)==kWarpSmokeWidth;
            if(parameter.name=="nw05.present.height")
                height=parameter.value.size()==4u && le32(parameter.value,0)==kWarpSmokeHeight;
        }
        if(!width || !height) return 5;
        std::cout<<"WARP_SMOKE_NATIVE_DECODE=verified extent:64x64 dispatches:1 bytes:65536\n";
        return 0;
    }
    if(argc==3){
        const auto common=read(argv[1]), raw=read(argv[2]);
        nw::package::Package package;std::vector<nw::package::Diagnostic> diagnostics;
        if(!nw::package::DecodePackage(common.data(),common.size(),package,diagnostics,true)) return 2;
        if(package.root_signatures.size()!=1 ||
           !nw::player::whole_dxr::ExactWholeCommonRoot(package.root_signatures.front())) return 4;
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
