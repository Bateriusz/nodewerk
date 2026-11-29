#pragma once
#include <cstdint>
#include <vector>
namespace nw::package::filmwire {
// Never allocate from untrusted counts until the exact physical span is known.
inline bool Valid(const std::vector<std::uint8_t>& d) {
    if(d.size()<48u)return false;
    auto u=[&](std::size_t at)->std::uint32_t{
        return d[at]|(std::uint32_t(d[at+1])<<8)|(std::uint32_t(d[at+2])<<16)|(std::uint32_t(d[at+3])<<24);
    };
    constexpr std::uint32_t none=0xffffffffu, stride[]={140,28,36,32,20};
    if(u(0)!=0x3153464eu || u(4)!=1 || !u(8) || !u(12) || !u(16) || u(20)!=2ull*u(8)-1)return false;
    std::uint64_t end=48;
    for(unsigned i=0;i<5;++i){
        if(u(28+i*4)!=end)return false;
        end+=std::uint64_t(u(8+4*i))*stride[i];
    }
    if(end!=d.size())return false;
    const auto n=u(8), keys=u(24);
    std::vector<std::uint8_t> color(n);
    for(unsigned i=0;i<n;++i){
        auto at=48u+i*140u;
        if((u(at)!=none && u(at)>=n) || u(at+4)>=u(12) || u(at+8)>=u(16))return false;
        if(u(at+72)!=none && u(at+72)>=n)return false;
        for(unsigned j=76;j<140;j+=4)if((u(at+j)&0x7f800000u)==0x7f800000u)return false;
        for(unsigned j=12;j<48;j+=4)if((u(at+j)&0x7f800000u)==0x7f800000u)return false;
        for(unsigned j=48;j<72;j+=8)if(std::uint64_t(u(at+j))+u(at+j+4)>keys)return false;
    }
    auto parent=[&](unsigned i){return u(48u+140u*i);};
    for(unsigned i=0;i<n;++i){
        auto p=i;
        while(p!=none && !color[p]){color[p]=1;p=parent(p);}
        if(p!=none && color[p]==1)return false;
        p=i;while(p!=none && color[p]==1){color[p]=2;p=parent(p);}
    }
    for(unsigned i=0;i<u(20);++i){
        auto at=u(40)+32*i,next=u(at+12),leaf=u(at+28);
        if(next<=i || next>u(20) || (leaf!=none && (leaf>=n || next!=i+1)))return false;
    }
    return true;
}
}
