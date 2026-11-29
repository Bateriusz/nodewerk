#pragma once
// Allocation-free NWAS v3 inspection, usable by the package validator without
// linking synthesis, WASAPI or a platform SDK. Every iteration consumes an
// integral, bounds-checked wire record.
#include <cstddef>
#include <cstdint>

namespace nw::audio::wire {
inline std::uint32_t U32(const std::uint8_t* p) noexcept {
    return std::uint32_t(p[0]) | (std::uint32_t(p[1])<<8) |
           (std::uint32_t(p[2])<<16) | (std::uint32_t(p[3])<<24);
}
inline std::uint64_t U64(const std::uint8_t* p) noexcept {
    return U32(p) | (std::uint64_t(U32(p+4))<<32);
}
inline constexpr std::uint64_t kExactTimeline = (std::uint64_t{1} << 53) - 1;
// Binary64 interpolation elsewhere in the production path must distinguish
// adjacent authored ticks. Duration is independent of file/container size.
inline bool ValidV3(const std::uint8_t* p, std::size_t n) noexcept {
    if (!p || n < 32 || U32(p)!=0x5341574e || U32(p+4)!=3) return false;
    const auto duration = U64(p+8);
    const auto notes=U32(p+16), instruments=U32(p+20), curves=U32(p+24), buses=U32(p+28);
    if (!duration || duration>kExactTimeline || !notes || !instruments || !buses || curves>buses) return false;
    p+=32; n-=32;
    if (instruments>n/40) return false;
    for (std::uint32_t i=0;i<instruments;++i,p+=40,n-=40) {
        const auto pan=static_cast<std::int32_t>(U32(p+12));
        if (U32(p)>4 || U32(p+8)>1000 || pan < -1000 || pan>1000 ||
            U32(p+24)>1000 || U32(p+32)<20 || U32(p+32)>96000 || U32(p+36)) return false;
    }
    if (notes>n/28) return false;
    std::uint64_t previous=0;
    for (std::uint32_t i=0;i<notes;++i,p+=28,n-=28) {
        const auto t=U64(p);
        if (t<previous || t>=duration || !U32(p+8) || U32(p+8)>duration-t ||
            !U32(p+12) || U32(p+12)>20000000 || U32(p+16)>8000 ||
            U32(p+20)>=instruments || U32(p+24)>=buses) return false;
        previous=t;
    }
    std::uint32_t last_bus=0;
    for (std::uint32_t i=0;i<curves;++i) {
        if (n<8) return false;
        const auto bus=U32(p), keys=U32(p+4);
        if (bus>=buses || (i && bus<=last_bus)) return false;
        last_bus=bus; p+=8; n-=8;
        if (keys>n/12) return false;
        previous=0;
        for (std::uint32_t k=0;k<keys;++k,p+=12,n-=12) {
            const auto tick=U64(p);
            if (tick<previous || tick>duration || U32(p+8)>8000) return false;
            previous=tick;
        }
    }
    return n==0;
}
}
