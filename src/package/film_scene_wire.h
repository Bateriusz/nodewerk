#pragma once
#include <cstdint>
#include <bit>
#include <algorithm>
#include <cmath>
#include <vector>
namespace nw::package::filmwire {
struct PreparedLayout {
    std::uint64_t bytes = 0;
    std::uint32_t groups_x = 0, states = 0, refit_x = 0, refit_y = 0, particle_x = 0;
};
inline PreparedLayout Prepared(const std::vector<std::uint8_t>& d,bool history,bool refit=false,
                               bool particles=false) noexcept {
    if(d.size()<120u)return {};
    auto u=[&](std::size_t p){return std::uint32_t(d[p])|(std::uint32_t(d[p+1])<<8)|
        (std::uint32_t(d[p+2])<<16)|(std::uint32_t(d[p+3])<<24);};
    const std::uint64_t objects=u(8),lights=u(52);
    const std::uint32_t states=history?2u:1u;
    std::uint64_t stride=64u+96u*objects+32u*lights, lanes=objects;
    std::uint32_t refit_x=0,refit_y=0;
    if(refit){
        const std::uint64_t total=u(20), start=u(40);
        if(!objects || total!=2u*objects-1u || start+32u*total>d.size())return {};
        // Check the balanced preorder invariant used to bound the independent
        // subtree scans. No fixed authored-count or hierarchy-depth quota.
        for(std::uint64_t i=0;i<total;++i){
            const auto p=static_cast<std::size_t>(start+32u*i);
            const std::uint64_t end=u(p+12);
            if(u(p+28)==0xffffffffu){
                if(end<=i+2 || end>total)return {};
                const std::uint64_t split=u(p+32+12);
                if(split<=i+1 || split>=end)return {};
                const auto left=split-i-1,right=end-split;
                if(left>right+2 || right>left+2)return {};
            }
        }
        lanes=total;
        stride+=32u*total+((4u*objects+15u)&~std::uint64_t(15u));
        refit_x=static_cast<std::uint32_t>(std::min<std::uint64_t>(total,65535u));
        refit_y=static_cast<std::uint32_t>((total+refit_x-1u)/refit_x);
    }
    std::uint32_t particle_x=0;
    if(particles){
        const std::uint64_t start=u(56),emitters=u(60),velocities=u(64),count=u(68);
        if(!refit || !count || start+100u*emitters>d.size() || velocities+12u*count>d.size())return {};
        // The global projection binary-searches the owning emitter for a
        // velocity ID. Validate the complete contiguous partition before GPU use.
        std::uint64_t at=0;
        for(std::uint64_t i=0;i<emitters;++i){
            const auto p=static_cast<std::size_t>(start+100u*i);
            const std::uint64_t first=u(p),n=u(p+4);
            if(first!=at || !n || at+n>count)return {};
            at+=n;
        }
        if(at!=count)return {};
        particle_x=static_cast<std::uint32_t>((count+63u)/64u);
        stride+=16u*count+512ull*particle_x;
    }
    return {stride*states,
            static_cast<std::uint32_t>((std::max<std::uint64_t>({1u,lanes,lights})+63u)/64u),
            states,refit_x,refit_y,particle_x};
}
// Never allocate from untrusted counts until the exact physical span is known.
inline bool Valid(const std::vector<std::uint8_t>& d) {
    if(d.size()<120u)return false;
    auto u=[&](std::size_t at)->std::uint32_t{
        return d[at]|(std::uint32_t(d[at+1])<<8)|(std::uint32_t(d[at+2])<<16)|(std::uint32_t(d[at+3])<<24);
    };
    constexpr std::uint32_t none=0xffffffffu, stride[]={140,28,36,32,20};
    if(u(0)!=0x3153464eu || u(4)!=1 || !u(8) || !u(12) || !u(16) || u(20)!=2ull*u(8)-1)return false;
    std::uint64_t end=120;
    for(unsigned i=0;i<5;++i){
        if(u(28+i*4)!=end)return false;
        end+=std::uint64_t(u(8+4*i))*stride[i];
    }
    constexpr unsigned extra[]={48,100,12,8,84,32,4,12,4};
    for(unsigned i=0;i<9;++i){
        if(u(48+8*i)!=end)return false;
        end+=std::uint64_t(u(52+8*i))*extra[i];
    }
    if(end!=d.size())return false;
    const auto n=u(8),keys=u(24),windows=u(76);
    auto f=[&](unsigned at){return std::bit_cast<float>(u(at));};
    auto finite=[&](unsigned a,unsigned b){for(;a<b;a+=4)if(!std::isfinite(f(a)))return false;return true;};
    std::vector<unsigned> badKey(keys+1),badWindow(windows+1);
    unsigned prev=0;
    for(unsigned i=0;i<keys;++i){auto a=u(44)+20*i,t=u(a);
        if(!finite(a+4,a+16) || u(a+16)>2)return false;
        badKey[i+1]=badKey[i]+(t<prev);prev=t;
    }
    prev=0;
    for(unsigned i=0;i<windows;++i){auto a=u(72)+8*i,t=u(a),stop=u(a+4);
        if(t>=stop)return false;
        badWindow[i+1]=badWindow[i]+(t<prev);prev=stop;
    }
    auto span=[&](unsigned at,const std::vector<unsigned>& inversions){
        auto first=u(at),count=u(at+4);const auto last=std::uint64_t(first)+count;
        return last<inversions.size() && (count<2 || inversions[last]==inversions[first+1]);
    };
    auto gated=[&](unsigned at){return (u(at+4)==none && u(at)==0) || span(at,badWindow);};
    for(unsigned i=0;i<u(12);++i){auto a=u(32)+28*i;
        if(!finite(a,a+28) || f(a+24)<=0)return false;
        for(unsigned j=0;j<12;j+=4)if(f(a+j)>f(a+12+j))return false;
    }
    if(!finite(u(36),u(40)) || !finite(u(64),u(72)))return false;
    for(unsigned i=0;i<n;++i){
        auto a=u(28)+i*140u;
        if((u(a)!=none && u(a)>=n) || u(a+4)>=u(12) || u(a+8)>=u(16) || (u(a+72)!=none && u(a+72)>=n))return false;
        if(!finite(a+12,a+48) || !finite(a+76,a+140))return false;
        for(unsigned j=48;j<72;j+=8)if(!span(a+j,badKey))return false;
    }
    // Both logical hierarchy and compressed GPU traversal must terminate.
    for(unsigned chain=0;chain<2;++chain){
        std::vector<std::uint8_t> color(n);
        auto next=[&](unsigned i){auto a=u(28)+140u*i;return u(a+(chain && !u(a+52) && !u(a+60) && !u(a+68)?72u:0u));};
        for(unsigned i=0;i<n;++i){
            auto p=i;while(p!=none && !color[p]){color[p]=1;p=next(p);}
            if(p!=none && color[p]==1)return false;
            p=i;while(p!=none && color[p]==1){color[p]=2;p=next(p);}
        }
    }
    auto tree=[&](unsigned base,unsigned count,unsigned total){
        if(total!=(count?2ull*count-1:0))return false;
        std::vector<std::uint8_t> leaves(count);
        for(unsigned i=0;i<total;++i){
            auto a=base+32*i,next=u(a+12),leaf=u(a+28);
            if(!finite(a,a+12)||!finite(a+16,a+28)||next<=i||next>total||(!i && next!=total))return false;
            for(unsigned j=0;j<12;j+=4)if(f(a+j)>f(a+16+j))return false;
            if(leaf!=none){
                if(leaf>=count || next!=i+1 || leaves[leaf])return false;
                leaves[leaf]=1;
            }else{
                if(i+1>=next)return false;
                auto split=u(base+32*(i+1)+12);
                if(split<=i+1 || split>=next || u(base+32*split+12)!=next)return false;
            }
        }
        return std::all_of(leaves.begin(),leaves.end(),[](auto l){return l!=0;});
    };
    if(!tree(u(40),n,u(20)) || !tree(u(88),u(52),u(92)))return false;
    for(unsigned i=0;i<u(52);++i){
        auto a=u(48)+i*48u;if(!finite(a,a+32)||!span(a+32,badKey)||!gated(a+40))return false;
    }
    for(unsigned i=0;i<u(60);++i){
        auto a=u(56)+i*100u;
        if(!u(a+4)||!u(a+8)||u(a+12)||std::uint64_t(u(a))+u(a+4)>u(68)||!span(a+28,badKey)||!gated(a+76))return false;
        if(!finite(a+16,a+28)||!finite(a+36,a+76)||!finite(a+84,a+100)||f(a+96)<0)return false;
    }
    if(!u(84))return false;
    prev=0;
    for(unsigned i=0;i<u(84);++i){
        auto a=u(80)+i*84u,start=u(a),endTick=u(a+4);
        if(start!=prev||endTick<=start||u(a+8)>endTick-start||u(a+12)>2||!span(a+68,badKey)||!span(a+76,badKey)||!finite(a+16,a+68))return false;
        prev=endTick;
    }
    for(unsigned i=0;i<u(100);++i){auto a=u(96)+4*i;if(u(a)>prev || (i && u(a)<=u(a-4)))return false;}
    if(!u(108))return !u(116); // Direct shader still uses the authoritative windows.
    struct Event { unsigned tick,id; bool enter; };
    std::uint64_t budget=0;
    for(unsigned i=0;i<u(60);++i){const auto c=u(u(56)+100*i+80);budget+=c==none?1:c;}
    if(budget>u(116))return false; // bound expansion even for aliased spans
    std::vector<Event> events;
    for(unsigned i=0;i<u(60);++i){
        const auto a=u(56)+100*i, first=u(a+76), count=u(a+80);
        if(count==none){events.push_back({0,i,true});continue;}
        for(unsigned j=0;j<count;++j){
            const auto off=u(72)+8*(first+j),begin=u(off),stop=u(off+4);
            if(stop>std::uint64_t(prev)+1)return false;
            events.push_back({begin,i,true});events.push_back({stop,i,false});
        }
    }
    std::sort(events.begin(),events.end(),[](const auto& a,const auto& b){
        return a.tick!=b.tick?a.tick<b.tick:a.enter<b.enter;
    });
    std::vector<std::uint8_t> live(u(60));unsigned active=0;std::size_t event=0;
    std::uint64_t refs=0;
    for(unsigned i=0;i<u(108);++i){
        const auto a=u(104)+12*i,t=u(a),first=u(a+4),count=u(a+8);
        if((i?event==events.size() || t!=events[event].tick:t!=0) || first!=refs || refs+count>u(116))return false;
        while(event<events.size() && events[event].tick==t){
            const auto e=events[event++];
            if(e.enter){if(live[e.id])return false;live[e.id]=1;++active;}
            else {if(!live[e.id])return false;live[e.id]=0;--active;}
        }
        if(count!=active)return false;
        for(unsigned j=0;j<count;++j){
            const auto r=u(112)+4*(first+j),v=u(r);
            if(v>=u(60) || !live[v] || (j && v<=u(r-4)))return false;
        }
        refs+=count;
    }
    if(refs!=u(116) || event!=events.size())return false;
    return true;
}
}
