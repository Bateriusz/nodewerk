#include "audio/procedural_audio.h"
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <vector>

// Cross-check irregular endpoint blocks, exact normal seek, optional short
// forward recovery and one terminal buffer that straddles the end.
int main(int argc, char** argv) {
    using namespace nw::audio;
    if (argc != 3) return 10;
    std::ifstream in(argv[1], std::ios::binary | std::ios::ate);
    if (!in) return 11;
    const auto length = in.tellg();
    if (length <= 0 || static_cast<std::uint64_t>(length) > AudioResources{}.payload_bytes) return 12;
    std::vector<std::uint8_t> bytes(static_cast<std::size_t>(length));
    in.seekg(0);
    if (!in.read(reinterpret_cast<char*>(bytes.data()), length)) return 13;
    Song song{};
    constexpr std::uint64_t total = 11717632u;
    if (!DecodeSong(bytes.data(), bytes.size(), song) || song.version != 4u ||
        song.duration_ticks != total) return 14;
    const auto format = SongPcmFormat(song);
    if (format.sample_rate != 48000 || format.channels != 2u) return 15;
    std::ifstream raw(argv[2], std::ios::binary | std::ios::ate);
    if (!raw || raw.tellg() != static_cast<std::streamoff>(4*total)) return 16;
    raw.seekg(0);
    std::vector<std::int16_t> reference(2*total);
    for (auto& sample : reference) {
        const auto lo=raw.get(), hi=raw.get();
        if (lo < 0 || hi < 0) return 17;
        sample = static_cast<std::int16_t>(static_cast<std::uint16_t>(lo|(hi<<8)));
    }
    const auto equals = [&](std::uint64_t first, std::size_t n, const auto& pcm) {
        return first+n <= total &&
            std::equal(pcm.begin(), pcm.begin()+2*n, reference.begin()+2*first);
    };
    PcmStream mix;
    if (!mix.Start(song, format, 0)) return 18;
    std::array<std::int16_t, 2*4093> buffer{};
    constexpr std::array<unsigned,9> sizes{1,17,257,479,511,1021,4093,1421,53};
    for (std::uint64_t at=0, i=0; at<total-11; ++i) {
        const auto count=std::min<std::uint64_t>(sizes[i%sizes.size()],total-11-at);
        if (!mix.Render(buffer.data(),count)||!equals(at,count,buffer)) return 19;
        at+=count;
    }
    std::fill(buffer.begin(), buffer.end(), 1127);
    if (!mix.Render(buffer.data(),53) || !equals(total-11,11,buffer) ||
        !std::all_of(buffer.begin()+22,buffer.begin()+106,[](auto x){return x==0;}) ||
        !std::all_of(buffer.begin()+106,buffer.end(),[](auto x){return x==1127;})) return 20;
    const auto clips = mix.trajectory_clips();
    if (!mix.Seek(0) || !mix.Render(buffer.data(),479) || !equals(0,479,buffer)) return 21;
    constexpr std::uint64_t first_block_boundary=1152000u;
    PcmStream direct_start;
    if (!direct_start.Start(song,format,first_block_boundary-37) ||
        !direct_start.Render(buffer.data(),511) || !equals(first_block_boundary-37,511,buffer))
        return 22;
    constexpr std::uint64_t next_at=first_block_boundary-37+511+4800;
    if (!direct_start.RecoverAt(next_at) || !direct_start.Render(buffer.data(),257) ||
        !equals(next_at,257,buffer) || direct_start.RecoverAt(next_at+257+4801) ||
        direct_start.RecoverAt(next_at+256)) return 23;
    if (!direct_start.Render(buffer.data(),17) || !equals(next_at+257,17,buffer)) return 24;
    std::printf("NWAS4 native PCM: %llu frames; irregular block/full equality, zero-padding after exact exclusive endpoint, reset, nonzero start across chunk boundary, bounded recover; clipped_samples=%llu\n",
        static_cast<unsigned long long>(total), static_cast<unsigned long long>(clips));
    return 0;
}
