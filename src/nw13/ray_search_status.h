#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>

namespace nw::film {

// Production film uses opaque RGBA32F. Exactly -1 in alpha is reserved for
// an unresolved ray dependency; sampled film depth transports it internally.
inline std::uint64_t CountUnresolvedPixels(const std::uint8_t* bytes,
                                           std::size_t size) noexcept {
    std::uint64_t count=0u;
    for (std::size_t i=0u;i<size/16u;++i) {
        std::uint32_t alpha=0u;
        std::memcpy(&alpha,bytes+i*16u+12u,sizeof(alpha));
        if(alpha==0xbf800000u)++count;
    }
    return count;
}

} // namespace nw::film
