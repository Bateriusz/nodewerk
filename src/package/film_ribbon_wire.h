#pragma once

#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <span>

#include "film_quad_fracture_wire.h"

namespace nw::package::filmwire {

inline constexpr std::uint32_t kRibbonSceneVersion = 6u;
inline constexpr std::uint32_t kRibbonHeaderBytes = 32u;
inline constexpr std::uint32_t kRibbonMarkerBytes = 48u;
inline constexpr std::uint32_t kRibbonLineBytes = 72u;
inline constexpr std::uint32_t kRibbonTextureBytes = 21844u;
inline constexpr std::uint32_t kRibbonPreparedLineBytes = 1024u;

inline bool IsOrderedScene(std::uint32_t version) noexcept {
    return version == kFractureSceneVersion || version == kRibbonSceneVersion;
}

struct RibbonLayout {
    std::size_t fracture_end = 0, lines_start = 0, texture_start = 0;
    std::uint32_t count = 0;
};

inline RibbonLayout ReadRibbonLayout(std::span<const std::uint8_t> scene,std::uint64_t start) noexcept {
    if (start>scene.size() || scene.size()-start<kRibbonHeaderBytes) return {};
    const auto tail=scene.subspan(static_cast<std::size_t>(start));
    const auto count=FractureWord(tail,16u), material=FractureWord(tail,24u);
    if (FractureWord(tail,0u)!=0x3142524eu || FractureWord(tail,4u)!=1u || FractureWord(tail,8u)!=1u ||
        !count || count>25u || FractureWord(tail,20u)!=2u || !material || material==0xffffffffu ||
        FractureWord(tail,28u)) return {};
    const std::uint64_t fracture_end=start+kRibbonHeaderBytes+FractureWord(tail,12u);
    const std::uint64_t lines=fracture_end+2u*kRibbonMarkerBytes;
    const std::uint64_t texture=lines+kRibbonLineBytes*count;
    if (texture+kRibbonTextureBytes!=scene.size()) return {};
    return {static_cast<std::size_t>(fracture_end),static_cast<std::size_t>(lines),
            static_cast<std::size_t>(texture),count};
}

inline bool ValidRibbonContent(std::span<const std::uint8_t> scene,RibbonLayout layout) noexcept {
    const auto u=[&](std::size_t offset){return FractureWord(scene,offset);};
    const auto f=[&](std::size_t offset){return std::bit_cast<float>(u(offset));};
    if (u(60u) || u(68u) || u(84u)!=1u || u(108u) || u(116u)) return false;
    for (auto marker=layout.fracture_end;marker<layout.lines_start;marker+=kRibbonMarkerBytes) {
        for (unsigned lane=0;lane<12u;++lane) {
            const double bound=lane%4u==3u ? 512. : 64.;
            if (!(std::abs(f(marker+4u*lane))<=bound)) return false;
        }
    }
    std::uint32_t prior=32u;
    std::array<std::uint32_t,25u> owners{};
    for (unsigned i=0;i<layout.count;++i) {
        const auto line=layout.lines_start+kRibbonLineBytes*i;
        const auto owner=u(line), ordinal=u(line+4u);
        if (!owner || owner==0xffffffffu || ordinal>=prior || u(line+8u) || u(line+12u)!=1u) return false;
        if (std::find(owners.begin(),owners.begin()+i,owner)!=owners.begin()+i) return false;
        owners[i]=owner;
        prior=ordinal;
        const double length=f(line+40u), width=f(line+44u);
        if (!(0x1p-16<=length && length<=64. && 0x1p-16<=width && width<=1.)) return false;
        std::array<std::array<double,3>,2> lows{}, highs{};
        for (unsigned anchor=0;anchor<2u;++anchor) {
            const auto marker=layout.fracture_end+kRibbonMarkerBytes*anchor;
            for (unsigned axis=0;axis<3u;++axis) {
                const auto row=marker+16u*axis;
                double sum=0., magnitudes=0.;
                for (unsigned j=0;j<3u;++j) {
                    const double point=f(line+16u+12u*anchor+4u*j);
                    if (!(std::abs(point)<=512.)) return false;
                    const double term=f(row+4u*j)*point;
                    sum+=term;
                    magnitudes+=std::abs(term);
                }
                const double offset=f(row+12u);
                const double error=0x1p-10+0x1p-20*(std::abs(offset)+magnitudes);
                lows[anchor][axis]=offset+sum-error;
                highs[anchor][axis]=offset+sum+error;
            }
        }
        for (unsigned axis=0;axis<3u;++axis) {
            double low=(std::min)(lows[0][axis],lows[1][axis]);
            double high=(std::max)(highs[0][axis],highs[1][axis]);
            if (axis==1u) {
                low=(std::max)(0.,low-.40001*length);
                high=(std::max)(0.,high);
            }
            const double margin=.50001*width+0x1p-9;
            if (!(-512.<=f(line+48u+4u*axis) && f(line+48u+4u*axis)<=low-margin &&
                  high+margin<=f(line+60u+4u*axis) && f(line+60u+4u*axis)<=512.)) return false;
        }
    }
    auto level=layout.texture_start;
    for (unsigned i=0;i<64u*64u;++i)
        if (scene[level+4u*i+3u]!=255u) return false;
    for (unsigned side=64u;side>1u;side/=2u) {
        const auto next=level+4u*side*side;
        for (unsigned y=0;y<side/2u;++y) for (unsigned x=0;x<side/2u;++x) {
            const auto p=level+8u*(x+y*side), q=next+4u*(x+y*(side/2u));
            for (unsigned c=0;c<4u;++c) {
                const auto average=(2u+scene[p+c]+scene[p+4u+c]+scene[p+4u*side+c]+scene[p+4u*side+4u+c])/4u;
                if (scene[q+c]!=average) return false;
            }
        }
        level=next;
    }
    return true;
}

}
