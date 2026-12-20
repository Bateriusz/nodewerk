#include "package/nwp_format.h"

#include <cstdint>
#include <fstream>
#include <iostream>
#include <iterator>
#include <vector>

// Stand-alone structural decoder, built in full, frozen indexed and frozen
// feature-disabled configurations. Uses no device/player/window.
int main(int argc, char** argv) {
    if (argc != 2) return 2;
    std::ifstream input(argv[1], std::ios::binary);
    if (!input) return 3;
    const std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(input)),
                                           std::istreambuf_iterator<char>());
    nw::package::Package package;
    std::vector<nw::package::Diagnostic> diagnostics;
    if (!nw::package::DecodePackage(bytes.data(), bytes.size(), package, diagnostics,
                                    /*allow_dev=*/true, nw::package::kMaxPackageBytes,
                                    nw::package::kMaxSupportedSectionBytes, /*verify_integrity=*/true)) {
        for (const auto& diagnostic : diagnostics) std::cerr << diagnostic.code << '\n';
        return 42;
    }
    std::cout << "accepted structural package\n";
    return 0;
}
