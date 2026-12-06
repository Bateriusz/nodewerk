#pragma once
#include <algorithm>
#include <bit>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <span>

namespace nw::package::filmwire {

// Media attaches only to the ordinary scene path and occupies the exact
// final byte span. Read nothing until each field and the extent are checked.
inline bool ValidMediaTail(std::span<const std::uint8_t> tail, bool content) noexcept {
    constexpr std::size_t header=24u, stride=80u;
    if(tail.size()<header) return false;
    const auto word=[&](std::size_t p){
        return std::uint32_t(tail[p]) | (std::uint32_t(tail[p+1])<<8) |
               (std::uint32_t(tail[p+2])<<16) | (std::uint32_t(tail[p+3])<<24);
    };
    const auto f=[&](std::size_t p){return double(std::bit_cast<float>(word(p)));};
    const std::uint32_t count=word(4), duration=word(16), cells=word(20);
    if(word(0)!=0x314d464eu || !count || tail.size()!=header+std::uint64_t(count)*stride) return false;
    if(!content) return true;
    constexpr double normal=(std::numeric_limits<float>::min)(), limit=0x1p56;
    const double step=f(8), distance=f(12);
    if(!(step>=normal && std::isfinite(step) && distance>=normal && distance<=limit &&
          step>=distance*0x1p-21 && duration && cells<=0xfffffffeu &&
          cells==std::ceil(distance/step*(1.+0x1p-20))+4.0*count)) return false;
    double integrated=0.;
    for(std::size_t at=header;at<tail.size();at+=stride){
        double v[19]{};
        for(std::size_t i=0;i<19;++i){
            v[i]=f(at+i*4u);
            if(!std::isfinite(v[i]) || (v[i]!=0. && std::abs(v[i])<normal)) return false;
        }
        const double axis=std::sqrt(v[3]*v[3]+v[4]*v[4]+v[5]*v[5]);
        const double inner=v[6], outer=v[7], h=v[8], sigma=v[10], freq=v[14], strength=v[15];
        const double coefficient=(std::max)({sigma,v[11],v[12],v[13]});
        const double velocity=(std::max)({std::abs(v[16]),std::abs(v[17]),std::abs(v[18])});
        const double drift=double(duration)/48000.*velocity;
        const double world=(std::max)({std::abs(v[0]),std::abs(v[1]),std::abs(v[2])});
        const double resolution=(world+(outer+h)+distance)*0x1p-19;
        if((std::max)({world,outer,h})>limit ||
           (std::min)(outer-inner,h)<resolution || (inner!=0. && inner<resolution) ||
           std::abs(axis-1.)>0x1p-20 || inner<0. || inner>=outer || outer-inner<outer*0x1p-21 ||
           (std::min)(outer,h)<0x1p-60 || v[9]<=0. || sigma<0. || v[11]<0. || v[12]<0. || v[13]<0. ||
           freq<0. || strength<0. || strength>1. || coefficient==0. || (freq==0. && (strength!=0. || velocity!=0.)) ||
           drift>limit || 3.*freq*(std::sqrt(outer*outer+h*h)+drift)>0x1p23-2.) return false;
        integrated+=v[9]*coefficient;
    }
    return (std::max)(1.,distance)*integrated<=double((std::numeric_limits<float>::max)())/8.;
}
}  // namespace nw::package::filmwire
