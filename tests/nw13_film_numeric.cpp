#include "package/film_scene_wire.h"
#include "package/nwp_format.h"

#include <cstdint>
#include <fstream>
#include <iterator>
#include <vector>

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    std::ifstream input(argv[1], std::ios::binary);
    if (!input) return 2;
    const std::vector<std::uint8_t> data(std::istreambuf_iterator<char>(input), {});
    if (data.size() >= 4 && data[0] == 'N' && data[1] == 'F' && data[2] == 'S' && data[3] == '1')
        return nw::package::filmwire::Valid(data) ? 0 : 1;
    nw::package::Package package;
    std::vector<nw::package::Diagnostic> diagnostics;
    return nw::package::DecodePackage(data.data(), data.size(), package, diagnostics) ? 0 : 1;
}
