#pragma once

// Optional NW-23 asset reader; never linked by an ordinary Common player.
// The signed/sealed executable contains immutable resource views. The digest
// binds the sidecar to the actual Common bytes, not a path or a profile label.
#include "player/whole_film_dxr.h"
#include "player/whole_film_dxr_root.h"
#include "player/exit_codes.h"
#include "package/nwp_format.h"

#include <array>
#include <charconv>
#include <string_view>
#include <vector>

namespace cube::dxr {
using Bytes=std::span<const std::uint8_t>;
inline std::uint32_t le32(Bytes in,std::size_t off) {
    return std::uint32_t(in[off]) | (std::uint32_t(in[off+1])<<8) |
           (std::uint32_t(in[off+2])<<16) | (std::uint32_t(in[off+3])<<24);
}

inline bool exactCommon(Bytes hash,std::string_view hex) {
    constexpr std::string_view digits="0123456789abcdef";
    if(hash.size()!=32 || hex.size()!=64) return false;
    for(std::size_t i=0;i<hash.size();++i)
        if(hex[2*i]!=digits[hash[i]>>4] || hex[2*i+1]!=digits[hash[i]&15u]) return false;
    return true;
}

// DXC PSVResourceBindInfo0/1 describes actual compiled bindings. Require the
// TLAS in space 0/t1 and require the raw parent SRV in space 0/t2 exactly
// when this cue is admitted to the fine route; never bind fine code to dummy
// broad metadata. No shader source labels or manifest fields authorize it.
inline bool routeBindings(Bytes data,bool fine){
    if(data.size()<8u) return false;
    const auto runtime=le32(data,0);
    if(runtime>data.size()-8u) return false;
    const auto at=4u+std::size_t(runtime);
    const auto count=le32(data,at);
    if(!count || count>16u || data.size()-at<8u) return false;
    const auto stride=le32(data,at+4u);
    if((stride!=16u && stride!=24u) || count>(data.size()-at-8u)/stride) return false;
    constexpr auto tlasSlot=nw::player::whole_dxr::kWholeDxrBindings[nw::player::whole_dxr::kTlasRootParameter];
    constexpr auto parentsSlot=nw::player::whole_dxr::kWholeDxrBindings[nw::player::whole_dxr::kParentsRootParameter];
    bool tlas=false,parents=false;
    for(std::size_t i=0;i<count;++i){
        const auto row=at+8u+i*stride;
        const auto type=le32(data,row),space=le32(data,row+4u);
        if(type<3u || type>5u || (space!=tlasSlot.space && space!=parentsSlot.space)) continue; // SRV descriptor namespace
        const auto lo=le32(data,row+8u),hi=le32(data,row+12u);
        if(lo>hi) return false;
        if(space==tlasSlot.space && lo<=tlasSlot.slot && tlasSlot.slot<=hi){
            if(tlas || type!=4u || lo!=tlasSlot.slot || hi!=tlasSlot.slot || (stride==24u && le32(data,row+16u)!=16u)) return false;
            tlas=true;
        }
        if(space==parentsSlot.space && lo<=parentsSlot.slot && parentsSlot.slot<=hi){
            if(parents || type!=4u || lo!=parentsSlot.slot || hi!=parentsSlot.slot || (stride==24u && le32(data,row+16u)!=11u)) return false;
            parents=true;
        }
    }
    return tlas && parents==fine;
}

inline bool releaseRayContainer(Bytes blob,bool fine) {
    using namespace nw::player::whole_dxr;
    if(!Compute65(blob) || le32(blob,20)!=1u || le32(blob,28)>64u ||
       std::none_of(blob.begin()+4,blob.begin()+20,[](auto b){return b!=0;})) return false;
    const auto parts=le32(blob,28);
    // Canonical DXC container. No debug/reflection, duplicate chunks, hidden
    // ranges, manufactured program extents or trailing unattested bytecode.
    std::size_t next=32u+4u*parts; bool psv=false, feature=false;
    for(std::uint32_t i=0;i<parts;++i){
        const std::size_t off=le32(blob,32u+4u*i);
        if(off!=next || (off%4u)!=0u) return false;
        const std::size_t size=le32(blob,off+4); // Compute65 checked this range.
        const auto data=blob.subspan(off+8,size);
        std::string_view tag(reinterpret_cast<const char*>(blob.data()+off),4);
        for(std::uint32_t j=0;j<i;++j)
            if(!std::memcmp(blob.data()+le32(blob,32u+4u*j),blob.data()+off,4)) return false;
        if(tag=="ILDB" || tag=="ILDN" || tag=="SDBG" || tag=="SPDB" || tag=="STAT") return false;
        if(tag=="SFI0"){
            if(size!=8u || (le32(data,0)&0x100000u)==0u) return false; // RaytracingTier1_1
            feature=true;
        }else if(tag=="PSV0"){
            if(!routeBindings(data,fine)) return false;
            psv=true;
        }else if(tag=="DXIL"){
            if(size<28u || std::uint64_t(le32(data,4))*4u!=size || le32(data,12)!=0x105u) return false;
            const auto inner=std::uint64_t{8}+le32(data,16);
            const auto n=le32(data,20);
            if(inner<24u || n<16u || inner+n>size ||
               std::memcmp(data.data()+static_cast<std::size_t>(inner),"BC\xc0\xde",4)) return false;
        }
        next=off+8+size;
    }
    return feature && psv && next==blob.size();
}

enum class RayRoute { World, PartitionBroad, PartitionFine };
inline const char* routeName(RayRoute route) noexcept {
    switch(route){
    case RayRoute::World: return "world";
    case RayRoute::PartitionBroad: return "partition-broad";
    case RayRoute::PartitionFine: return "partition-fine";
    }
    return "invalid";
}
inline constexpr std::uint32_t kFinePlanes=4096u,kMaxDxrBoxes=32768u,kMaxDxrWords=32768u;

struct ExpectedCue {
    std::uint32_t begin{}, end{};
    std::vector<std::uint32_t> slots; // actual ordinary scheduled ray entries, in dispatch order
    std::uint32_t worldBoxes{}, sceneResource{};
    std::vector<std::uint32_t> parents;
    RayRoute route=RayRoute::World;
};
// The NWP reader already authenticated and validated this NFS1/SFM1/PRT1
// scene. Read its ACTUAL partition child links to bind each supplied parent
// index/side (including seams/ties) rather than trusting a second topology.
inline bool topology(Bytes scene,ExpectedCue& cue){
    cue.parents.clear();cue.route=RayRoute::World;
    if(scene.size()<120u || le32(scene,0)!=0x3153464eu || !(cue.worldBoxes=le32(scene,8))) return false;
    const auto version=le32(scene,4);
    if(version==1u || version==2u) return true;
    if(version!=3u) return false;
    const std::uint64_t core=le32(scene,112)+4ull*le32(scene,116);
    if(core+28u>scene.size()) return false;
    const auto base=static_cast<std::size_t>(core);
    if(le32(scene,base)!=0x314d4653u) return false;
    std::uint64_t tail=core+28u;
    for(auto at:{4u,16u}){
        const auto w=le32(scene,base+at), h=le32(scene,base+at+4u), stride=le32(scene,base+at+8u);
        if(w==0u && h==0u && stride==0u) continue;
        if(!w || w>16384u || !h || h>16384u || (stride!=1u && stride!=2u)) return false;
        tail+=(std::uint64_t(w)*h*stride+3ull)&~std::uint64_t(3);
    }
    if(tail+36u>scene.size()) return false;
    const auto start=static_cast<std::size_t>(tail);
    const auto n=le32(scene,start+4u);
    if(le32(scene,start)!=0x31545250u || !n || scene.size()-start!=36ull+24ull*n) return false;
    // The full NWP reader already proved the PRT1 tree even for broad-only
    // inputs. Here only the range/slope analysis needed by fine DXR applies.
    cue.route=RayRoute::PartitionBroad;
    if(n>kFinePlanes) return true;
    constexpr auto minNormal=0x2b800000u; // bit pattern of 2^-40 in binary32
    for(std::uint32_t node=0;node<n;++node){
        for(std::uint32_t axis=0;axis<3u;++axis){
            const auto absNormal=le32(scene,start+36u+24u*node+4u*axis)&0x7fffffffu;
            if(absNormal && absNormal<minNormal) return true;
        }
    }
    cue.route=RayRoute::PartitionFine;
    cue.parents.assign(n,UINT32_MAX);
    for(std::uint32_t node=0; node<n; ++node){
        if(node && cue.parents[node]==UINT32_MAX) return false;
        for(std::uint32_t side=0;side<2u;++side){
            const auto child=le32(scene,start+36u+24u*node+16u+4u*side);
            if(child==UINT32_MAX) continue;
            if(child<=node || child>=n || cue.parents[child]!=UINT32_MAX) return false;
            cue.parents[child]=2u*node+side;
        }
    }
    // Forward single-parent topology lets us compute every subtree maximum
    // bottom-up. A structurally plausible but too-small maximum could drop a
    // branch in the optional shader, so compare every exact packed word.
    for(std::uint32_t i=0;i<n;++i) cue.parents[i]=(i<<16u)|(cue.parents[i]&0xffffu);
    for(std::uint32_t node=n-1u;node>0;--node){
        const auto word=cue.parents[node], parent=(word&0xffffu)>>1u;
        auto& dst=cue.parents[parent];
        if((word>>16u)>(dst>>16u)) dst=(word&0xffff0000u)|(dst&0xffffu);
    }
    return true;
}
inline bool fitRoutes(std::span<ExpectedCue> routeCandidates){
    std::uint64_t totalWorld=0;
    for(const auto& cue:routeCandidates) totalWorld+=cue.worldBoxes;
    if(totalWorld>kMaxDxrBoxes) return false;
    auto boxes=kMaxDxrBoxes-static_cast<std::uint32_t>(totalWorld),words=kMaxDxrWords;
    for(auto& cue:routeCandidates){
        if(cue.route!=RayRoute::PartitionFine) continue;
        const auto n=cue.parents.size();
        if(n>boxes || n>words){
            cue.parents.clear();
            cue.route=RayRoute::PartitionBroad;
        }else{
            boxes-=static_cast<std::uint32_t>(n);
            words-=static_cast<std::uint32_t>(n);
        }
    }
    return true;
}

// The authoritative identities come from the already fully decoded NWP. No
// editor names, CLI lists or separately supplied manifest can select a shader.
inline bool schedule(const nw::package::Package& package,std::vector<ExpectedCue>& sequence) {
    using Type=nw::package::OperandType;
    sequence.clear();
    std::uint32_t bound=0u;
    for(const auto& op:package.frame){
        const auto& args=op.operands;
        if(op.opcode=="frame.select_cue"){
            if(args.size()!=3u || args[0].type!=Type::U32 || args[1].type!=Type::U32 ||
               args[2].type!=Type::U32 || args[0].u32!=(sequence.empty()?0u:sequence.back().end) ||
               args[1].u32<=args[0].u32 || sequence.size()>=64u) return false;
            sequence.push_back({args[0].u32,args[1].u32,{},0u,0u,{}});
            bound=0u;
        }else if(op.opcode=="frame.set_descriptor_table" && args.size()==3u &&
                 args[0].type==Type::U32 && args[0].u32==2u){
            if(args[2].type!=Type::ResourceRef) return false;
            bound=args[2].u32;
        }else if(op.opcode=="frame.dispatch"){
            if(sequence.empty() || args.size()!=4u || args.back().type!=Type::ShaderRef) return false;
            const auto slot=args.back().u32;
            const auto shader=std::find_if(package.shaders.begin(),package.shaders.end(),
                            [slot](const auto& item){return slot==item.shader_id;});
            if(shader==package.shaders.end()) return false;
            const bool primary=shader->entry_point=="CSMain", depth=shader->entry_point=="FilmSurfaceDofDepth";
            if(primary || depth){
                auto& cue=sequence.back();
                if(primary){
                    const auto name="nw.buffer.init."+std::to_string(bound);
                    const auto scene=std::find_if(package.parameters.begin(),package.parameters.end(),[&](const auto& p){
                        return p.name==name && p.type=="film_scene_v1" && p.phase=="initialization";});
                    if(!bound || scene==package.parameters.end() || !topology(scene->value,cue)) return false;
                    cue.sceneResource=bound;
                }else if(bound!=cue.sceneResource) return false;
                auto& slots=cue.slots;
                if(shader->target!="cs_6_0" || (primary?!slots.empty():slots.size()!=1u)) return false;
                slots.push_back(slot);
            }
        }
    }
    return !sequence.empty() && std::all_of(sequence.begin(),sequence.end(),
                      [](const auto& s){return !s.slots.empty();}) && fitRoutes(sequence);
}
struct Assets {
    std::vector<nw::player::WholeFilmDxrBox> boxes;
    std::vector<std::uint32_t> parents;
    std::vector<nw::player::WholeFilmDxrCue> arms;
    std::vector<nw::player::WholeFilmDxrShader> shaders;
    Assets()=default;
    Assets(const Assets&)=delete;
    Assets& operator=(const Assets&)=delete;
    nw::player::WholeFilmDxrPlan plan() const noexcept {return {arms,shaders};}
};

// Caller discards output on failure. Only error-checked resource bytes are
// borrowed; AS views are constructed after the backing vector is complete.
inline bool decode(Bytes raw,std::string_view common,std::span<const ExpectedCue> expected,Assets& out) {
    if(raw.size()<64u || raw.size()>16u*1024u*1024u || std::memcmp(raw.data(),"NWD2",4) ||
       le32(raw,4)!=2u || le32(raw,28)!=0u || !exactCommon(raw.subspan(32,32),common)) return false;
    const auto nc=le32(raw,8), ns=le32(raw,12), nb=le32(raw,16), np=le32(raw,20), bytes=le32(raw,24);
    if(nc!=expected.size() || nc==0u || nc>64u || ns<nc || ns>2u*nc || nb<nc || nb>kMaxDxrBoxes || np>kMaxDxrWords) return false;
    const std::size_t shaderStart=64u+nc*24u, boxStart=shaderStart+ns*16u;
    const std::size_t parentStart=boxStart+nb*24u, payload=parentStart+np*4u;
    if(payload>raw.size() || raw.size()-payload!=bytes || bytes%4u) return false;
    out.arms.clear(); out.shaders.clear(); out.boxes.clear(); out.parents.clear();
    out.boxes.reserve(nb); out.arms.reserve(nc); out.shaders.reserve(ns); out.parents.reserve(np);
    for(std::size_t i=0;i<np;++i) out.parents.push_back(le32(raw,parentStart+i*4u));
    for(std::size_t i=0;i<nb;++i){
        const auto field=[&](std::size_t n){ return std::bit_cast<float>(le32(raw,boxStart+i*24u+4u*n)); };
        const nw::player::WholeFilmDxrBox b{field(0),field(1),field(2),field(3),field(4),field(5)};
        if(!nw::player::whole_dxr::ValidBox(b)) return false;
        out.boxes.push_back(b);
    }
    std::uint32_t first=0, firstParent=0, stop=0, row=0, cursor=0;
    for(std::uint32_t i=0;i<nc;++i){
        const auto c=64u+i*24u;
        const auto begin=le32(raw,c),end=le32(raw,c+4),start=le32(raw,c+8),count=le32(raw,c+12);
        const auto parentOffset=le32(raw,c+16),parentCount=le32(raw,c+20);
        const auto& want=expected[i];
        if(begin!=stop || begin!=want.begin || end<=begin || end!=want.end || first!=start ||
           parentOffset!=firstParent || parentCount>np-firstParent || count>nb-first || !want.worldBoxes || count<parentCount || count-parentCount!=want.worldBoxes || want.slots.empty() || want.slots.size()>2u) return false;
        const auto tree=std::span(out.parents).subspan(parentOffset,parentCount);
        if(!std::equal(tree.begin(),tree.end(),want.parents.begin(),want.parents.end())) return false;
        stop=end; first+=count; firstParent+=parentCount;
        out.arms.push_back({std::span(out.boxes).subspan(start,count),tree});
        for(const auto id:want.slots){
            if(row>=ns) return false;
            const auto s=shaderStart+16u*row++;
            const auto length=le32(raw,s+12u);
            if(le32(raw,s)!=id || le32(raw,s+4u)!=i || le32(raw,s+8u)!=cursor ||
               length%4u || !length || length>bytes-cursor) return false;
            const auto blob=raw.subspan(payload+cursor,length);
            if(!releaseRayContainer(blob,want.route==RayRoute::PartitionFine)) return false;
            out.shaders.push_back({id,i,blob}); cursor+=length;
        }
    }
    return first==nb && firstParent==np && row==ns && cursor==bytes && nw::player::whole_dxr::ValidPlan(out.plan());
}
// Role-specific native WARP fixture; ordinary profiles never embed it.
inline constexpr std::uint32_t kWarpSmokeResourceType=258u,kWarpSmokeResourceId=102u;
inline constexpr std::uint32_t kWarpSmokeWidth=64u,kWarpSmokeHeight=64u;
inline constexpr std::size_t kWarpSmokeBytes=kWarpSmokeWidth*kWarpSmokeHeight*16u;
inline constexpr std::size_t kWarpSmokePackageLimit=64u*1024u;
inline constexpr std::string_view kWarpSmokeOracle="37b76d0f9da2eba4e7d18fe0e28e32f5644834f472d991bf4b211d7437cef2c9";

enum class Action {None,Invalid,Assets,Fallback,FallbackSmoke,Hash,Profile,Play};
enum class Arm {Common,Dxr,Auto};
struct Request {Action action=Action::None; Arm arm=Arm::Common; std::vector<std::uint32_t> ticks;};
inline Request parse(int argc,char** argv,std::uint32_t end){
    Request req;
    if(argc<2) return req;
    std::string_view op=argv[1];
    // Ordinary film exports use neutral names. Keep the legacy NW-23 protocol.
    if(op=="--film-play") op="--nw23-play";
    else if(op=="--film-hash") op="--nw23-hash";
    else if(op=="--film-profile") op="--nw23-profile";
    if(op!="--verify-dxr-assets" && !op.starts_with("--nw23-")) return req;
    req.action=Action::Invalid;
    if(argc==2 && (op=="--verify-dxr-assets" || op=="--nw23-verify-fallback" || op=="--nw23-verify-fallback-smoke")){
        req.action=op=="--verify-dxr-assets"?Action::Assets:
                   op=="--nw23-verify-fallback"?Action::Fallback:Action::FallbackSmoke;
        return req;
    }
    if(argc<3 || (op!="--nw23-play" && op!="--nw23-hash" && op!="--nw23-profile")) return req;
    const std::string_view arm=argv[2];
    if(arm=="dxr") req.arm=Arm::Dxr;
    else if(arm=="auto" && op=="--nw23-play") req.arm=Arm::Auto;
    else if(arm!="common") return req;
    if(op=="--nw23-play"){if(argc==3) req.action=Action::Play; return req;}
    if(argc!=4) return req;
    std::string_view list=argv[3];
    for(;;){
        const auto comma=list.find(',');
        const auto token=list.substr(0,comma);
        std::uint32_t tick=0;
        if(token.empty()) return req;
        const auto [last,error]=std::from_chars(token.data(),token.data()+token.size(),tick);
        if(last!=token.data()+token.size() || error!=std::errc{} || tick>=end) return req;
        req.ticks.push_back(tick);
        if(comma==list.npos) break;
        list.remove_prefix(comma+1u);
    }
    req.action=op=="--nw23-profile"?Action::Profile:Action::Hash;
    return req;
}
// A fresh Common device is allowed only for a confirmed capability absence,
// and only if the caller explicitly chose automatic selection.
template<class Attempt>
inline nw::player::ExitCode initialize(Arm arm,Attempt&& attempt,bool& fellBack){
    using Status=nw::player::ExitCode;
    fellBack=false;
    const auto code=attempt(arm!=Arm::Common);
    if(arm!=Arm::Auto || code!=Status::OptionalFeatureUnsupported) return code;
    fellBack=true;
    return attempt(false);
}
inline bool submitted(bool actualDxr,bool requestedDxr,std::span<const std::uint32_t> actual,
                      std::span<const std::uint32_t> expected) noexcept {
    return actualDxr==requestedDxr && (actualDxr?
        !expected.empty() && std::equal(actual.begin(),actual.end(),expected.begin(),expected.end()):
        actual.empty());
}
} // namespace cube::dxr
