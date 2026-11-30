#pragma once

#include <cstdint>

namespace nw::film {

inline constexpr std::uint32_t kSampleRootId = 1u;
inline constexpr std::uint32_t kSampleShaderId = 1u;
#if defined(NW_FILM_PREPARED_TABLE) && NW_FILM_PREPARED_TABLE
inline constexpr std::uint32_t kSampleTlasRootParameter = 4u;
#elif defined(NW_FILM_SCENE_TABLE) && NW_FILM_SCENE_TABLE
inline constexpr std::uint32_t kSampleTlasRootParameter = 3u;
#else
inline constexpr std::uint32_t kSampleTlasRootParameter = 2u;
#endif

// A typed SRV descriptor table in another root can use this parameter
// index too; never overwrite it with the sample root's acceleration structure.
template <class CommandList>
void BindSampleRootTlas(CommandList* list, std::uint32_t root_id, std::uint64_t address) {
    if (root_id == kSampleRootId)
        list->SetComputeRootShaderResourceView(kSampleTlasRootParameter, address);
}

} // namespace nw::film
