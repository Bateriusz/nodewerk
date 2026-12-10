#pragma once

#include <bit>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <initializer_list>
#include <memory>
#include <new>
#include <span>

namespace nw::package::filmwire {

// PRT1 is the last NFS v3 section. Its binary64 half extents are used
// only by the reader to validate the original binary32 planes exactly.
inline constexpr std::size_t kPartitionHeaderBytes = 36u;
inline constexpr std::size_t kPartitionRecordBytes = 24u;
inline constexpr std::uint32_t kPartitionTag = 0x31545250u;
inline constexpr std::uint32_t kPartitionMaxDepth = 128u;

inline std::uint32_t TailWord(std::span<const std::uint8_t> bytes, std::size_t at) noexcept {
    return std::uint32_t(bytes[at]) | (std::uint32_t(bytes[at + 1u]) << 8u) |
           (std::uint32_t(bytes[at + 2u]) << 16u) | (std::uint32_t(bytes[at + 3u]) << 24u);
}

inline bool ValidPartitionTail(std::span<const std::uint8_t> part, bool content) noexcept {
    if (part.size() < kPartitionHeaderBytes || part.size() > 8u * 1024u * 1024u ||
        TailWord(part, 0) != kPartitionTag) return false;
    const auto count = TailWord(part, 4), declaredDepth = TailWord(part, 8);
    if (!count || !declaredDepth || declaredDepth > kPartitionMaxDepth ||
        declaredDepth > count || part.size() - kPartitionHeaderBytes !=
        std::uint64_t(count) * kPartitionRecordBytes) return false;
    double half[3];
    for (std::size_t i = 0; i < 3; ++i) {
        const auto at = 12u + 8u * i;
        half[i] = std::bit_cast<double>(std::uint64_t(TailWord(part, at)) |
                                       (std::uint64_t(TailWord(part, at + 4u)) << 32u));
        if (!(1e-6 <= half[i] && half[i] <= 1e6)) return false;
    }
    if (!content) return true;

    // A validated forward tree can be checked in one pass. Each index gets
    // its depth from exactly one parent, so no recursion or quadratic walk.
    auto depth = std::unique_ptr<std::uint8_t[]>(new (std::nothrow) std::uint8_t[count]{});
    if (!depth) return false;
    depth[0] = 1u;
    std::uint32_t maximumDepth = 0;
    for (std::uint32_t i = 0; i < count; ++i) {
        const auto here = depth[i];
        if (!here || here > declaredDepth) return false;
        if (maximumDepth < here) maximumDepth = here;
        const auto at = kPartitionHeaderBytes + std::size_t(i) * kPartitionRecordBytes;
        double square = 0, extent = 0;
        for (std::size_t axis = 0; axis < 3u; ++axis) {
            const double normal = std::bit_cast<float>(TailWord(part, at + 4u * axis));
            square += normal * normal;
            extent += std::abs(normal) * half[axis];
        }
        const double offset = std::bit_cast<float>(TailWord(part, at + 12u));
        if (!std::isfinite(square) || std::abs(square - 1.) > 4e-6 ||
            !std::isfinite(offset) || std::abs(offset) > extent + 1e-5) return false;
        for (const auto link : {16u, 20u}) {
            const auto child = TailWord(part, at + link);
            if (child == 0xffffffffu) continue;
            if (child <= i || child >= count || depth[child] || here >= declaredDepth) return false;
            depth[child] = static_cast<std::uint8_t>(here + 1u);
        }
    }
    return maximumDepth == declaredDepth;
}
} // namespace nw::package::filmwire
