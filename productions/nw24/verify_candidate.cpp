#include "audio/procedural_audio.h"
#include <algorithm>
#include <array>
#include <cstdint>
#include <fstream>
#include <iterator>
#include <vector>

int main(int argc, char **argv){
    using namespace nw::audio;
    if(argc!=3)return 1;
    std::ifstream input(argv[1],std::ios::binary);
    std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(input)),{});
    Song song{};
    if(!input||!DecodeSong(bytes.data(),bytes.size(),song)||
            song.version!=3||song.duration_ticks!=11717632)return 2;
    PcmFormat format=SongPcmFormat(song);
    if(format.sample_rate!=48000||format.channels!=2)return 3;
    PcmStream mix;
    if(!mix.Start(song,format,0))return 4;
    std::array<std::int16_t,2*4093> buffer{};
    constexpr std::array<unsigned,9> sizes{1,17,257,479,511,1021,4093,1421,53};
    std::ofstream out(argv[2],std::ios::binary);
    if(!out)return 5;
    for(std::uint64_t cursor=0,i=0;cursor<song.duration_ticks;++i){
        auto count=std::min<std::uint64_t>(sizes[i%sizes.size()],song.duration_ticks-cursor);
        if(!mix.Render(buffer.data(),count))return 6;
        for(std::size_t j=0;j<count*2;++j){
            std::uint16_t val=static_cast<std::uint16_t>(buffer[j]);
            out.put(static_cast<char>(val&255));
            out.put(static_cast<char>(val>>8));
        }
        cursor+=count;
    }
    out.close();
    return out ? 0 : 7;
}
