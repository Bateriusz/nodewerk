// Offline audition path; .nwas contains B-derived procedural controls, never PCM.
// Output is raw interleaved stereo PCM16LE. The sample clock never resets at a cut.
#include "audio/articulated_voice.h"
#include <chrono>
#include <cstdio>
#include <fstream>
#include <iostream>
#include <charconv>
static bool load(const char* path,std::size_t limit,std::vector<std::uint8_t>& dst) {
    std::ifstream in(path,std::ios::binary|std::ios::ate);if(!in)return false;
    const auto n=in.tellg();if(n<=0||std::uint64_t(n)>limit)return false;
    dst.resize(static_cast<std::size_t>(n));in.seekg(0);
    return bool(in.read(reinterpret_cast<char*>(dst.data()),n));
}
int main(int argc,char** argv){
    using namespace nw::audio;
    if(argc!=5){std::cerr<<"usage: nw22_offline score.nwas patch.nx22 output.s16le block_frames\n";return 2;}
    unsigned block=0;std::string arg=argv[4];auto parse=std::from_chars(arg.data(),arg.data()+arg.size(),block);
    if(parse.ec!=std::errc{}||parse.ptr!=arg.data()+arg.size()||block<1||block>8192)return 2;
    std::vector<std::uint8_t> bank,patch;trajectory::Score s;articulation::Score e;
    if(!load(argv[1],trajectory::kNwasLimit,bank)||!load(argv[2],2000000u,patch)||
       !trajectory::ReadNwasV4(bank.data(),bank.size(),128,&s)||!articulation::decode(patch,s.frames,e))return 3;
    trajectory::Stream synth(s);articulation::Voices voices(e);std::vector<std::int16_t> pcm(2*block);
    std::vector<char> le(4*block);std::ofstream out(argv[3],std::ios::binary);if(!out)return 4;
    const auto start=std::chrono::steady_clock::now();
    for(unsigned t=0;t<s.frames;){
        unsigned n=(std::min)(block,s.frames-t);if(!synth.render_mixed(pcm.data(),n,voices))return 3;
        for(std::size_t i=0;i<2*n;i++){auto u=static_cast<std::uint16_t>(pcm[i]);le[2*i]=char(u&255);le[2*i+1]=char(u>>8);}
        out.write(le.data(),4*n);if(!out)return 4;t+=n;
    }
    out.close();if(!out)return 4;
    const auto seconds=std::chrono::duration<double>(std::chrono::steady_clock::now()-start).count();
    std::printf("frames=%u clipped=%llu seconds=%.6f\n",s.frames,static_cast<unsigned long long>(synth.clipped),seconds);
}
