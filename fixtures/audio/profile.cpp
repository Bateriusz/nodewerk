// Offline fixed-active-work benchmark, never an endpoint underrun or latency claim.
#include "audio/procedural_audio.h"
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <vector>
int main(int argc,char** argv){
    using namespace nw::audio;
    using clock=std::chrono::steady_clock;
    if(argc!=2)return 2;
    std::ifstream input(argv[1],std::ios::binary|std::ios::ate);
    const auto length=input.tellg(); if(length<=0||length>16*1024*1024)return 2;
    std::vector<std::uint8_t> bytes(static_cast<std::size_t>(length));input.seekg(0);
    if(!input.read(reinterpret_cast<char*>(bytes.data()),length))return 2;
    const auto begin=clock::now();Song song{};PcmStream stream;
    if(!DecodeSong(bytes.data(),bytes.size(),song)||!stream.Start(song,SongPcmFormat(song),0))return 3;
    const double init=std::chrono::duration<double,std::milli>(clock::now()-begin).count();
    std::array<std::int16_t,512> pcm{};std::array<double,17> elapsed{};std::uint64_t signal=0;
    for(auto& time:elapsed){
        if(!stream.Seek(0))return 3;auto t=clock::now();std::uint64_t sum=0;
        for(unsigned b=0;b<94;++b){
            if(!stream.Render(pcm.data(),256))return 3;
            for(auto sample:pcm)sum+=std::uint64_t(std::abs(int(sample)));
        }
        time=std::chrono::duration<double,std::milli>(clock::now()-t).count();
        if(signal && sum!=signal)return 4;signal=sum;
    }
    std::sort(elapsed.begin(),elapsed.end());
    std::printf("events=%u bytes=%zu load_ms=%.4f render_24064_frames_median_ms=%.4f checksum=%llu\n",
        song.count,bytes.size(),init,elapsed[elapsed.size()/2],static_cast<unsigned long long>(signal));
    return signal?0:5;
}
