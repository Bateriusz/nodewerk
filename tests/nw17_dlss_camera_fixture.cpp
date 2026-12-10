#include "player/dlss_camera.h"

#include <charconv>
#include <cstring>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <iterator>
#include <limits>

namespace {
bool ParseTick(const char* text, std::uint32_t& result) {
    const auto end = text + std::strlen(text);
    const auto parsed = std::from_chars(text, end, result);
    return parsed.ec == std::errc{} && parsed.ptr == end;
}
template<std::size_t N> void Print(const float (&values)[N]) {
    for (const float value : values) std::cout << value << ' ';
    std::cout << '\n';
}
}

int main(int argc, char** argv) {
    if (argc < 4) return 2;
    std::uint32_t tick{}, previous{};
    if (!ParseTick(argv[2], tick) || !ParseTick(argv[3], previous)) return 2;
    std::vector<std::uint32_t> extra;
    for (int i = 4; i < argc; ++i) {
        std::uint32_t value{};
        if (!ParseTick(argv[i], value)) return 2;
        extra.push_back(value);
    }
    std::ifstream input(argv[1], std::ios::binary);
    if (!input) return 2;
    const std::vector<std::uint8_t> nfs1(std::istreambuf_iterator<char>(input), {});
    const bool reset = nw::player::DlssCameraRequiresReset(nfs1, previous, tick, extra);
    nw::player::DlssCamera result;
    if (!nw::player::BuildDlssCamera(nfs1, tick, reset ? tick : previous, result)) return 1;
    std::cout << std::setprecision(std::numeric_limits<float>::max_digits10)
              << reset << ' ' << nw::player::DlssCameraDuration(nfs1) << '\n';
    Print(result.position); Print(result.up); Print(result.right); Print(result.forward);
    const float lens[]{result.nearPlane, result.farPlane, result.fovRadians, result.aspect};
    Print(lens); Print(result.viewToClip); Print(result.clipToView);
    Print(result.clipToPrevClip); Print(result.prevClipToClip);
}
