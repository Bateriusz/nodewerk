#include "package/nwp_format.h"
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
#include "package/film_transform_wire.h"
#endif

#include <cmath>
#include <cstdint>
#include <fstream>
#include <iterator>
#include <limits>
#include <vector>

int main(int argc, char** argv) {
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (argc == 1) {
        using nw::package::filmwire::VectorNorm3;
        const double tiny = (std::numeric_limits<double>::denorm_min)() * 32.;
        const double big = 1.e308;
        return VectorNorm3(0., -0., 0.) == 0. &&
            VectorNorm3(3., -4., 12.) == 13. &&
            VectorNorm3(tiny, -tiny, 0.) > tiny &&
            std::abs(VectorNorm3(big, big, 0.) / big - std::sqrt(2.)) < 1.e-15 &&
            std::isinf(VectorNorm3(big, big, big)) == false &&
            std::isinf(VectorNorm3((std::numeric_limits<double>::max)(), big, 0.))
            ? 0 : 1;
    }
#endif
    if (argc != 2) return 2;
    std::ifstream input(argv[1], std::ios::binary);
    if (!input) return 2;
    const std::vector<std::uint8_t> data(std::istreambuf_iterator<char>(input), {});
    nw::package::Package package;
    std::vector<nw::package::Diagnostic> diagnostics;
    return nw::package::DecodePackage(data.data(), data.size(), package, diagnostics) ? 0 : 1;
}
