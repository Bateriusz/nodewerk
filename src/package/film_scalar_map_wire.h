#pragma once

#include <cstddef>
#include <cstdint>
#include <limits>
#include <span>

#include "film_media_wire.h"
#include "film_partition_wire.h"

namespace nw::package::filmwire {

enum class SceneTailValidation { Layout, Content };

// NFS version 2 appends SFM1 after all existing sections. The two directory
// entries have no offsets: their checked dimensions and strides define the
// exact consecutive field and height payloads, including zero alignment pads.
// NFS v3 always contains this same SFM1 directory (which may be empty),
// followed by the independently validated final PRT1 partition table.
inline bool ValidSceneTail(std::span<const std::uint8_t> scene, std::uint32_t version,
                           std::uint64_t coreEnd, SceneTailValidation validation) noexcept {
    if (version == 1u) return coreEnd == scene.size();
    constexpr std::size_t directoryBytes = 7u * sizeof(std::uint32_t);
    if ((version != 2u && version != 3u && version != 4u) || coreEnd < 120u || coreEnd % 4u != 0u || coreEnd > scene.size() ||
        scene.size() > (std::numeric_limits<std::uint32_t>::max)()) return false;
    const auto tail = scene.subspan(static_cast<std::size_t>(coreEnd));
    if (version == 4u) return ValidMediaTail(tail, validation == SceneTailValidation::Content);
    if (tail.size() < directoryBytes) return false;
    const auto word = [&](std::size_t at) {
        return std::uint32_t(tail[at]) | (std::uint32_t(tail[at + 1u]) << 8u) |
               (std::uint32_t(tail[at + 2u]) << 16u) | (std::uint32_t(tail[at + 3u]) << 24u);
    };
    if (word(0) != 0x314d4653u) return false;

    std::size_t offset = directoryBytes;
    bool anyMap = false;
    for (std::size_t entry = 4u; entry < directoryBytes; entry += 12u) {
        const auto width = word(entry), height = word(entry + 4u), stride = word(entry + 8u);
        if (!width && !height && !stride) continue;
        if (!width || width > 16384u || !height || height > 16384u ||
            (stride != 1u && stride != 2u)) return false;
        // The checked dimensions cap the multiplication at 512 MiB even on 32-bit hosts.
        const std::size_t bytes = std::size_t(width) * height * stride;
        const std::size_t padded = (bytes + 3u) & ~std::size_t(3u);
        if (padded > tail.size() - offset) return false;
        if (stride == 2u && validation == SceneTailValidation::Content) {
            for (std::size_t i = 1u; i < bytes; i += 2u)
                if ((tail[offset + i] & 0x80u) != 0u) return false;
        }
        for (std::size_t i = bytes; i < padded; ++i)
            if (tail[offset + i] != 0u) return false;
        offset += padded;
        anyMap = true;
    }
    if (version == 2u) return anyMap && offset == tail.size();
    return ValidPartitionTail(tail.subspan(offset), validation == SceneTailValidation::Content);
}

} // namespace nw::package::filmwire
