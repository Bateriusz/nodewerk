// Evidence-only CLI: uses the actual nodewerk player PCM implementation.
#include "audio/procedural_audio.h"

#include <algorithm>
#include <array>
#include <fstream>
#include <iterator>
#include <string_view>
#include <vector>

int main(int argc, char** argv) {
    if (argc != 4) return 2;
    const std::string_view mode(argv[3]);
    if (mode != "mix" && mode != "music" && mode != "effect") return 2;
    std::ifstream file(argv[1], std::ios::binary);
    if (!file) return 3;
    std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(file)), {});
    nw::audio::Song song{};
    if (!nw::audio::DecodeSong(bytes.data(), bytes.size(), song) || song.version != 2) return 4;
    const auto format = nw::audio::SongPcmFormat(song);
    if (mode != "mix") {
        // Diagnostic isolation only. Shared playback voices, windows and automation
        // remain identical; no runtime uses the isolated output.
        const auto muted = mode == "music" ? 1u : 0u;
        for (unsigned i = 0; i < song.count; ++i)
            if (song.events[i].bus == muted) song.events[i].gain = 0;
    }
    nw::audio::PcmStream stream;
    if (!stream.Start(song, format, 0)) return 5;
    std::ofstream out(argv[2], std::ios::binary | std::ios::trunc);
    if (!out) return 6;
    constexpr std::size_t block = 1801;
    std::array<std::int16_t, block * 2> pcm{};
    std::array<char, block * 4> wire{};
    for (std::uint64_t frame = 0; frame < song.duration_ticks; frame += block) {
        const auto size = static_cast<std::size_t>(std::min<std::uint64_t>(block, song.duration_ticks - frame));
        if (!stream.Render(pcm.data(), size)) return 7;
        for (std::size_t i = 0; i < size * 2; ++i) {
            const auto sample = static_cast<std::uint16_t>(pcm[i]);
            wire[2 * i] = static_cast<char>(sample & 0xffu);
            wire[2 * i + 1] = static_cast<char>(sample >> 8u);
        }
        out.write(wire.data(), static_cast<std::streamsize>(size * 4));
        if (!out) return 8;
    }
    out.close();
    return out ? 0 : 8;
}
