// Exercise the real frozen player planner without creating a graphics device.
// Package metadata is unordered: typed INIT data may precede scalar constants.
#include "player/package_player.h"
// Compile the actual reader in this translation unit so its internal raw-word
// arithmetic can also be exercised under native denormal modes. The build
// omits the separate nwp_format.cpp input; no implementation is copied.
#include "package/nwp_format.cpp"

#include <algorithm>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <vector>
#if defined(__SSE__)
#include <xmmintrin.h>
#endif

bool RawOffsetModes() {
    namespace detail = nw::package::retained_prototype_detail;
    detail::Tables tables;
    detail::Geometry geometry{tables};
#if defined(__SSE__)
    const unsigned saved = _mm_getcsr();
    const std::array<unsigned, 2> modes{saved & ~0x8040u, saved | 0x8040u};
#else
    const std::array<unsigned, 1> modes{0u};
#endif
    bool passed = true;
    for (auto mode : modes) {
#if defined(__SSE__)
        _mm_setcsr(mode);
#endif
        for (auto raw : {1u, 0x80000001u, 0x007fffffu, 0x807fffffu}) {
            for (float zero : {0.0f, -0.0f})
                passed &= std::bit_cast<std::uint32_t>(geometry.Offset(zero, raw)) == (raw & 0x80000000u);
            for (float normal : {0.5f, -0.5f, 0x1.1bb47ep-61f, -0x1.1bb47ep-61f})
                passed &= std::bit_cast<std::uint32_t>(geometry.Offset(normal, raw)) == std::bit_cast<std::uint32_t>(normal);
        }
        passed &= std::bit_cast<std::uint32_t>(geometry.Offset(0.0f, 0x80000000u)) == 0u;
        passed &= std::bit_cast<std::uint32_t>(geometry.Offset(-0.0f, 0x80000000u)) == 0x80000000u;
    }
#if defined(__SSE__)
    _mm_setcsr(saved);
#endif
    return passed;
}

int main(int argc, char** argv) {
    if (argc != 2) return 1;
    if (!RawOffsetModes()) return 6;
    std::ifstream input(argv[1], std::ios::binary);
    std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(input)), {});
    nw::package::Package package;
    std::vector<nw::package::Diagnostic> diagnostics;
    if (!nw::package::DecodePackage(bytes.data(), bytes.size(), package,
                                    diagnostics, true)) return 2;
    if (std::count_if(package.parameters.begin(), package.parameters.end(),
            [](const auto& p) { return p.type == nw::package::kRetainedPrototypeRecipeType; }) != 2)
        return 3;
    for (unsigned order = 0; order != 3; ++order) {
        if (order != 0) {
            std::stable_sort(package.parameters.begin(), package.parameters.end(),
                [order](const auto& a, const auto& b) {
                    auto rank = [order](const auto& p) {
                        const bool typed = p.type == nw::package::kRetainedPrototypeRecipeType;
                        if (typed) return order == 1 ? 1 : 0;
                        if (p.name == "time") return order == 1 ? 0 : 1;
                        return 2;
                    };
                    return rank(a) < rank(b);
                });
        }
        nw::player::PackagePlayer player;
        if (!player.BuildFramePlanForTesting(package)) {
            std::fprintf(stderr, "order %u: %s\n", order,
                         player.diagnostics_json().c_str());
            return 4;
        }
        for (std::uint64_t tick : {0u, 137u, 29u}) {
            if (!player.ApplyFramePlanForTesting(tick) ||
                player.last_root_constant_count() != 1u ||
                player.last_root_constants()[0] != tick) return 5;
        }
    }
    std::puts("frozen RDL7 planner: three typed/scalar orders preserve one-word clock");
}
