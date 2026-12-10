#pragma once

// Optional, bound at build time to one immutable ordinary whole-film package.
// No native API type crosses this boundary. Views remain valid through initialize().
#include <algorithm>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <span>

namespace nw::player {
struct WholeFilmDxrBox {
    float min_x, min_y, min_z, max_x, max_y, max_z;
};
static_assert(sizeof(WholeFilmDxrBox)==6*sizeof(float));

struct WholeFilmDxrShader {
    std::uint32_t shader_id, cue_index;
    std::span<const std::uint8_t> dxil;
};
struct WholeFilmDxrCue {
    std::span<const WholeFilmDxrBox> boxes;
    std::span<const std::uint32_t> parents{};
};
struct WholeFilmDxrPlan {
    std::span<const WholeFilmDxrCue> cues;
    std::span<const WholeFilmDxrShader> shaders;
};

namespace whole_dxr {
inline bool ValidBox(const WholeFilmDxrBox& b) noexcept {
    const auto finite=[](float v) { return (std::bit_cast<std::uint32_t>(v)&0x7f800000u)!=0x7f800000u; };
    return finite(b.min_x) && finite(b.min_y) && finite(b.min_z) &&
           finite(b.max_x) && finite(b.max_y) && finite(b.max_z) &&
           b.min_x<b.max_x && b.min_y<b.max_y && b.min_z<b.max_z;
}
inline bool SameBoxes(std::span<const WholeFilmDxrBox> a,std::span<const WholeFilmDxrBox> b) noexcept {
    return a.size()==b.size() && (a.empty() || !std::memcmp(a.data(),b.data(),a.size_bytes()));
}
inline bool SameInputs(const WholeFilmDxrCue& a, const WholeFilmDxrCue& b) noexcept {
    return SameBoxes(a.boxes,b.boxes) && std::equal(a.parents.begin(),a.parents.end(),b.parents.begin(),b.parents.end());
}
// Leaf indices, parent references, and the inclusive subtree limit must
// address this table. The authenticated Cube decoder additionally recomputes
// the exact words from original PRT1 children and verifies complete coverage.
inline bool ValidParents(std::span<const std::uint32_t> words) noexcept {
    if(words.empty()) return true; // no authored partition
    if(words.size()>32768 || words.front()!=(static_cast<std::uint32_t>(words.size()-1)<<16|0xffffu)) return false;
    for(std::size_t node=1;node<words.size();++node){
        const auto ord=words[node]&0xffffu,hi=words[node]>>16,parent=ord>>1;
        if(ord==0xffffu || parent>=node || hi<node || hi>=words.size() || hi>(words[parent]>>16)) return false;
    }
    return true;
}
// Verify the actual compute program version (not a filename or sidecar label).
// Outer sidecar authentication and full container validation are separate.
inline bool Compute65(std::span<const std::uint8_t> data) noexcept {
    auto u32=[data](std::size_t offset){
        return std::uint32_t(data[offset]) | (std::uint32_t(data[offset+1])<<8) |
               (std::uint32_t(data[offset+2])<<16) | (std::uint32_t(data[offset+3])<<24);
    };
    if(data.size()<36 || std::memcmp(data.data(),"DXBC",4) || u32(24)!=data.size()) return false;
    const auto parts=u32(28);
    if(!parts || parts>(data.size()-32)/4) return false;
    bool found=false,ray_feature=false;
    for(std::uint32_t i=0;i<parts;++i) {
        const std::size_t off=u32(32+std::size_t(i)*4);
        if(off<32+std::size_t(parts)*4 || off>data.size()-8) return false;
        const auto size=u32(off+4);
        if(size>data.size()-off-8) return false;
        if(!std::memcmp(data.data()+off,"SFI0",4)) {
            // D3D_SHADER_REQUIRES_RAYTRACING_TIER_1_1, as emitted by DXC.
            if(ray_feature || size!=8 || !(u32(off+8)&0x00100000u)) return false;
            ray_feature=true;
        }
        if(!std::memcmp(data.data()+off,"DXIL",4)){
            if(found || size<24 || u32(off+8)!=0x00050065u || std::memcmp(data.data()+off+16,"DXIL",4)) return false;
            found=true;
        }
    }
    return found && ray_feature;
}
inline bool ValidPlan(const WholeFilmDxrPlan& plan) noexcept {
    if(plan.cues.empty() || plan.cues.size()>UINT32_MAX/4u || plan.shaders.empty()) return false;
    for(const auto& cue:plan.cues) {
        if(!ValidParents(cue.parents) || (!cue.parents.empty() && cue.boxes.size()<=cue.parents.size()) ||
           cue.boxes.size()>UINT32_MAX || !std::all_of(cue.boxes.begin(),cue.boxes.end(),ValidBox)) return false;
    }
    std::uint32_t prior=0;
    for(const auto& s:plan.shaders) {
        if(s.shader_id<=prior || s.cue_index>=plan.cues.size() ||
           plan.cues[s.cue_index].boxes.empty() || !Compute65(s.dxil)) return false;
        prior=s.shader_id;
    }
    return true;
}
inline const WholeFilmDxrShader* Find(const WholeFilmDxrPlan& plan,std::uint32_t id) noexcept {
    const auto it=std::lower_bound(plan.shaders.begin(),plan.shaders.end(),id,
        [](const auto& s,std::uint32_t key){return s.shader_id<key;});
    return it!=plan.shaders.end() && it->shader_id==id ? &*it : nullptr;
}
} // namespace whole_dxr
} // namespace nw::player
