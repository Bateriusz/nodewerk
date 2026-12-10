#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <optional>
#include <span>

namespace cube::post_witness {

inline constexpr auto no_pixel = (std::numeric_limits<std::size_t>::max)();
inline constexpr std::array names{"r","g","b","depth","nx","ny","nz"};

struct Channel {
    std::size_t differences = 0, nonfinite = 0, first = no_pixel;
    std::uint32_t original = 0, split = 0, max_finite_ulp = 0;
};
struct Comparison {
    std::array<Channel,names.size()> channels{};
    std::size_t ordinary_hits = 0, split_hits = 0;
    bool exact() const noexcept {
        for (const auto& c:channels) if (c.differences != 0u) return false;
        return true;
    }
};
struct View {
    std::span<const std::uint8_t> rgba_depth, normal;
};

struct Range {
    const char* key = "";
    std::uint32_t id = 0;
    std::uint64_t offset = 0;
    std::uint32_t width = 0, height = 0;
    std::array<const char*,4> names{};
    std::uint32_t channels = 0;
    std::uint32_t component_bytes = 4;
    constexpr std::size_t size() const noexcept {
        return std::size_t{width}*height*channels*component_bytes;
    }
};
struct Stage {
    const char* key;
    std::uint32_t instruction;
    std::array<Range,2> ranges;
};
inline constexpr std::uint32_t width=3840u,height=2160u,pixels=width*height;
inline constexpr std::uint32_t half_pixels=pixels/4u, quarter_pixels=pixels/16u;
inline constexpr std::uint64_t prepared=368u, mask0=prepared+16u*pixels;
inline constexpr auto dof_half0=mask0+8u*half_pixels;
inline constexpr auto dof_quarter0=dof_half0+32u*half_pixels;
inline constexpr auto dof_depth0=dof_quarter0+32u*quarter_pixels;
inline constexpr Range image{"image",2,0,width,height,{"r","g","b","w"},4};
inline constexpr Range normal{"normal",7,prepared,width,height,{"x","y","z"},3};
inline constexpr Range ao{"ao",7,prepared+12u*pixels,width,height,{"ao"},1};
inline constexpr Range m0{"mask_0",7,mask0,width/2,height/2,{"mask"},1};
inline constexpr Range m1{"mask_1",7,mask0+4u*half_pixels,width/2,height/2,{"mask"},1};
inline constexpr Range seed{"seed_rgb",7,prepared,width,height,{"r","g","b"},3};
inline constexpr Range h0{"half_0",7,dof_half0,width/2,height/2,{"r","g","b","coc"},4};
inline constexpr Range h1{"half_1",7,dof_half0+16u*half_pixels,width/2,height/2,{"r","g","b","coc"},4};
inline constexpr Range q0{"quarter_0",7,dof_quarter0,width/4,height/4,{"r","g","b","coc"},4};
inline constexpr Range q1{"quarter_1",7,dof_quarter0+16u*quarter_pixels,width/4,height/4,{"r","g","b","coc"},4};
inline constexpr Range z0{"depth_0",7,dof_depth0,width/4,height/4,{"depth"},1};
inline constexpr Range z1{"depth_1",7,dof_depth0+4u*quarter_pixels,width/4,height/4,{"depth"},1};
inline constexpr Range display{"display",0,0,width,height,{"r","g","b","a"},4,1};
// The installed package reserves another 320 bytes for a different cue.
static_assert(z1.offset+z1.size()==236390768u);
inline constexpr auto capture(const char* name,std::uint32_t instruction,Range first,
                              Range other={}) {
    return Stage{name,instruction,{first,other}};
}
inline constexpr std::array aa{
    capture("primary",561,image,normal),capture("ao",564,ao),capture("ao_filter",567,image),
    capture("dof_depth",570,z0),capture("dof_seed",573,seed,h0),capture("dof_medium",576,h1),
    capture("dof_quarter",579,q0),capture("dof_blur",582,q1,z1),capture("dof_composite",585,image),
    capture("mask",588,m0),capture("blur_first",591,m1),capture("blur_x1",594,m0),
    capture("blur_y1",597,m1),capture("blur_x2",600,m0),capture("blur_y2",603,m1),
    capture("blur_x3",606,m0),capture("blur_y3",609,m1),capture("composite",612,image),
    capture("finalize",615,image),capture("compose",622,image),
};
inline constexpr std::array ab{
    capture("primary",636,image,normal),capture("ao",639,ao),capture("ao_filter",642,image),
    capture("mask",645,m0),capture("blur_first",648,m1),capture("blur_x1",651,m0),
    capture("blur_y1",654,m1),capture("blur_x2",657,m0),capture("blur_y2",660,m1),
    capture("blur_x3",663,m0),capture("blur_y3",666,m1),capture("composite",669,image),
    capture("compose",676,image),
};

inline std::uint32_t word(std::span<const std::uint8_t> data,std::size_t at) noexcept {
    return std::uint32_t{data[at]} | (std::uint32_t{data[at+1]}<<8u) |
        (std::uint32_t{data[at+2]}<<16u) | (std::uint32_t{data[at+3]}<<24u);
}
inline bool finite(std::uint32_t n) noexcept { return (n&0x7f800000u)!=0x7f800000u; }
inline std::uint32_t ordered(std::uint32_t n) noexcept {
    return n&0x80000000u ? 0x80000000u-(n&0x7fffffffu) : 0x80000000u+n;
}
inline void CompareWord(Channel& delta,std::size_t pixel,std::uint32_t a,
                        std::uint32_t b,bool fp32) noexcept {
    if (fp32&&(!finite(a)||!finite(b))) ++delta.nonfinite;
    if (a==b) return;
    if (delta.differences++==0u) { delta.first=pixel; delta.original=a; delta.split=b; }
    if (!fp32||(finite(a)&&finite(b))) {
        const auto x=fp32 ? ordered(a) : a,y=fp32 ? ordered(b) : b,ulps=x<y ? y-x : x-y;
        if (delta.max_finite_ulp<ulps) delta.max_finite_ulp=ulps;
    }
}
inline std::optional<std::array<Channel,4>> CompareRange(
    const Range& range,std::span<const std::uint8_t> a,std::span<const std::uint8_t> b) noexcept {
    if (range.channels==0u || range.channels>4u ||
        (range.component_bytes!=1u && range.component_bytes!=4u) ||
        a.empty() || a.size()!=range.size() || a.size()!=b.size()) return {};
    std::array<Channel,4> result{};
    const auto fp32=range.component_bytes==4u;
    const auto stride=range.channels*range.component_bytes;
    for (std::size_t i=0;i<a.size()/stride;++i)
        for (std::uint32_t c=0;c<range.channels;++c) {
            const auto at=i*stride+c*range.component_bytes;
            CompareWord(result[c],i,fp32 ? word(a,at) : a[at],fp32 ? word(b,at) : b[at],fp32);
        }
    return result;
}
inline std::optional<Comparison> Compare(View ordinary,View split) noexcept {
    if (ordinary.rgba_depth.empty() || ordinary.rgba_depth.size()%16u != 0u ||
        ordinary.rgba_depth.size()!=split.rgba_depth.size() ||
        ordinary.normal.size()!=split.normal.size() ||
        ordinary.normal.size()!=ordinary.rgba_depth.size()/16u*12u) return {};
    const auto pixel_count=ordinary.rgba_depth.size()/16u;
    Comparison result;
    for (std::size_t i=0;i<pixel_count;++i) {
        std::uint32_t no=0,ns=0;
        bool fo=true,fs=true;
        for (std::size_t c=0;c<names.size();++c) {
            const auto at=c<4u ? i*16u+c*4u : i*12u+(c-4u)*4u;
            const auto a=word(c<4u ? ordinary.rgba_depth : ordinary.normal,at);
            const auto b=word(c<4u ? split.rgba_depth : split.normal,at);
            if (c>=4u) { no|=a; ns|=b; fo=fo&&finite(a); fs=fs&&finite(b); }
            CompareWord(result.channels[c],i,a,b,true);
        }
        result.ordinary_hits+=fo&&(no&0x7fffffffu)!=0u;
        result.split_hits+=fs&&(ns&0x7fffffffu)!=0u;
    }
    return result;
}
} // namespace cube::post_witness
