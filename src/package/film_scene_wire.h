#pragma once
#include <cstdint>
#include <bit>
#include <algorithm>
#include <array>
#include <cmath>
#include <limits>
#include <vector>
#include "film_quad_fracture_wire.h"
#include "film_ribbon_wire.h"
#include "film_scalar_map_wire.h"
#include "film_transform_wire.h"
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
    if(u(4)==kFractureSceneVersion){
        const std::uint64_t start=u(112u)+4ull*u(116u);
        if(history || !refit || particles || start<120u || start>d.size())return {};
        const auto fracture=ReadFractureLayout(std::span(d).subspan(static_cast<std::size_t>(start)),u(8u));
        if(!fracture.ranks)return {};
        stride+=fracture.prepared_bytes();
    }else if(u(4)==kRibbonSceneVersion){
        const std::uint64_t start=u(112u)+4ull*u(116u);
        if(history || !refit || particles || start<120u)return {};
        const auto ribbon=ReadRibbonLayout(d,start);
        if(!ribbon.count)return {};
        const auto first=static_cast<std::size_t>(start)+kRibbonHeaderBytes;
        if(ribbon.fracture_end!=first){
            const auto fracture=ReadFractureLayout(std::span(d).subspan(first,ribbon.fracture_end-first),u(8u));
            if(!fracture.ranks || !fracture.ordered_source)return {};
            stride+=fracture.prepared_bytes();
        }
        stride+=std::uint64_t(ribbon.count)*kRibbonPreparedLineBytes;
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
    const auto version=u(4);
    if(u(0)!=0x3153464eu || (version<1u || version>kRibbonSceneVersion) || !u(8) || !u(12) || !u(16) || u(20)!=2ull*u(8)-1)return false;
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
    if(version==kFractureSceneVersion){
        if(end>d.size())return false;
        const auto fracture=ReadFractureLayout(std::span(d).subspan(static_cast<std::size_t>(end)),u(8u));
        if(!fracture.ranks || !ValidFractureContent(d,static_cast<std::size_t>(end),fracture))return false;
    }else if(version==kRibbonSceneVersion){
        const auto ribbon=ReadRibbonLayout(d,end);
        if(!ribbon.count || !ValidRibbonContent(d,ribbon))return false;
        const auto first=static_cast<std::size_t>(end)+kRibbonHeaderBytes;
        if(ribbon.fracture_end!=first){
            const auto prefix=std::span(d).first(ribbon.fracture_end);
            const auto fracture=ReadFractureLayout(prefix.subspan(first),u(8u));
            if(!fracture.ranks || !fracture.ordered_source || !ValidFractureContent(prefix,first,fracture))return false;
        }
    }else if(!ValidSceneTail(d,version,end,SceneTailValidation::Content))return false;
    const auto n=u(8),keys=u(24),windows=u(76);
    auto f=[&](unsigned at){return std::bit_cast<float>(u(at));};
    auto finite=[&](unsigned a,unsigned b){for(;a<b;a+=4)if(!std::isfinite(f(a)))return false;return true;};
    constexpr double normalMin=(std::numeric_limits<float>::min)();
    constexpr double floatMax=(std::numeric_limits<float>::max)();
    constexpr double roundToInfinity=floatMax+0x1p103;
    auto round32=[&](double x){return double(static_cast<float>((std::clamp)(x,-floatMax,floatMax)));};
    auto lerpSafe=[&](double left,double right,double alpha=1.+16.*0x1p-24){
        if(left==right || (std::max)(std::abs(left),std::abs(right))<=floatMax/4)return true;
        const double diff=right-left;
        if(std::abs(diff)>=roundToInfinity)return false;
        // Cast only values in the finite float domain; values below the
        // tie-to-infinity threshold round to the largest finite mantissa.
        const double product=round32(diff)*alpha;
        return std::abs(product)<roundToInfinity &&
            std::abs(left+product)<roundToInfinity &&
            std::abs(left+round32(product))<roundToInfinity;
    };
    constexpr double safeDotMax=(std::numeric_limits<float>::max)()*(1.-32.*0x1p-24);
    constexpr double pivotFloor=1.e-12; // Studio CPU affine inverse pivot policy.
    const double maxScale=1./std::sqrt(normalMin); // inverse ray length must not flush to zero
    auto usableScale=[&](float v){return std::abs(v)>pivotFloor && std::abs(v)<=maxScale;};
    using Bounds=std::array<double,2>;
    auto alphaBounds=[&](unsigned first,unsigned last,unsigned lo,unsigned hi,bool eased){
        const auto denominator=round32(last-first);
        const auto start=round32(round32(lo-first)/denominator);
        const auto finish=round32(round32(hi-first)/denominator);
        constexpr double allowance=8.*0x1p-24;
        auto lower=(std::max)(0.,start-finish*allowance),upper=finish*(1+allowance);
        if(eased){
            const auto a=lower*lower*(3-2*lower),b=upper*upper*(3-2*upper);
            const auto maximum=lower<1 && upper>1 ? 1. : (std::max)(a,b);
            const auto pad=allowance*(std::max)(std::abs(a),(std::max)(std::abs(b),std::abs(maximum)));
            lower=(std::max)(0.,(std::min)(a,b)-pad);upper=maximum+pad;
        }
        return Bounds{lower,upper};
    };
    // A positive scale can still round to zero inside a decreasing FP32
    // lerp. Check the actual last interpolated tick, separately for a span's
    // final key; the shader reads that final sample without interpolation.
    auto unsafeScaleLerp=[&](double x,double y,unsigned duration,unsigned last,bool eased){
        if(!last || x==y)return false;
        const double alpha=alphaBounds(0,duration,last,last,eased)[1];
        const double delta=round32(y-x);
        const double fused=round32(x+delta*alpha),split=round32(x+round32(delta*alpha));
        return (std::min)(fused,split)<=pivotFloor || (std::max)(fused,split)>maxScale;
    };
    std::vector<unsigned> badInnerScale(keys+1);
    std::vector<std::uint8_t> badFinalScale(keys);
    std::vector<unsigned> badKey(keys+1),badScale(keys+1),badWindow(windows+1);
    unsigned prev=0;
    for(unsigned i=0;i<keys;++i){auto a=u(44)+20*i,t=u(a);
        if(!finite(a+4,a+16) || u(a+16)>2)return false;
        bool bad=t<prev;
        if(i && t>prev && u(a+16)!=1)
            for(unsigned axis=4;axis<=12;axis+=4)bad |= !lerpSafe(f(a-20+axis),f(a+axis));
        badKey[i+1]=badKey[i]+bad;
        bool validScale=true,innerBad=false,finalBad=false;
        for(unsigned j=4;j<=12;j+=4){
            const double y=f(a+j);
            validScale &= y>pivotFloor && y<=maxScale;
            if(i && t>prev && u(a+16)!=1 && y>pivotFloor && y<=maxScale){
                const double x=f(a-20+j);
                const double pad=32.*0x1p-24*(std::max)(x,y);
                if(x>pivotFloor && x<=maxScale && x!=y &&
                        ((std::min)(x,y)-pad<=pivotFloor || (std::max)(x,y)+pad>maxScale) &&
                        unsafeScaleLerp(x,y,t-prev,t-prev,u(a+16)==2)){
                    innerBad=true;
                    finalBad |= unsafeScaleLerp(x,y,t-prev,t-prev-1,u(a+16)==2);
                }
            }
        }
        badScale[i+1]=badScale[i]+!validScale;
        badInnerScale[i+1]=badInnerScale[i]+innerBad;
        badFinalScale[i]=static_cast<std::uint8_t>(finalBad);
        prev=t;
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
        const auto first=u(a+64), count=u(a+68);
        if(count){
            if(badScale[first+count]!=badScale[first])return false;
            if(count>1 && (badInnerScale[first+count-1]!=badInnerScale[first+1] ||
                           badFinalScale[first+count-1]))return false;
        }
        else for(unsigned j=36;j<48;j+=4)if(!usableScale(f(a+j)))return false;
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
    struct BlendTrack {
        unsigned mode=0,first=0,last=0,validEnd=0xffffffffu;
        std::array<double,3> left{},right{};
    };
    auto trackSegment=[&](unsigned shot,unsigned slot,unsigned tick){
        BlendTrack result{};
        auto read3=[&](unsigned at){return std::array<double,3>{f(at),f(at+4),f(at+8)};};
        const auto first=u(shot+68+slot*8),count=u(shot+72+slot*8);
        if(!count){result.left=read3(shot+16+slot*12);return result;}
        const auto starts=u(44)+20u*first,stops=starts+20u*(count-1u);
        if(tick<=u(starts)){result.left=read3(starts+4);result.validEnd=u(starts);return result;}
        if(tick>=u(stops)){result.left=read3(stops+4);return result;}
        unsigned lo=1,hi=count-1;
        while(lo<hi){
            const auto middle=lo+(hi-lo)/2u;
            if(u(starts+20u*middle)<tick)lo=middle+1;else hi=middle;
        }
        const auto right=starts+20u*lo,left=right-20u;
        result.left=read3(left+4);
        result.right=read3(right+4);
        result.validEnd=(std::min)(u(right),u(stops)-1u);
        if(u(right+16)!=1 && result.left!=result.right){
            result.first=u(left);result.last=u(right);result.mode=u(right+16)+1u;
        }
        return result;
    };
    auto sameAxis=[](const BlendTrack& x,const BlendTrack& y,unsigned axis){
        const auto cx=!x.mode || x.left[axis]==x.right[axis];
        const auto cy=!y.mode || y.left[axis]==y.right[axis];
        return x.left[axis]==y.left[axis] && (cx||cy ? cx&&cy :
            x.mode==y.mode && x.right[axis]==y.right[axis] &&
            x.first==y.first && x.last==y.last);
    };
    auto inputRange=[&](double x){
        return std::abs(x)<normalMin ? Bounds{(std::min)(x,0.),(std::max)(x,0.)} : Bounds{x,x};
    };
    auto shaderLerpRange=[&](double first,double last,Bounds weights){
        Bounds out{floatMax,-floatMax};
        auto include=[&](double x){
            const auto rounded=round32(x);
            out[0]=(std::min)(out[0],rounded);out[1]=(std::max)(out[1],rounded);
            if(std::abs(rounded)<normalMin){
                out[0]=(std::min)(out[0],0.);out[1]=(std::max)(out[1],0.);
            }
        };
        for(auto left:inputRange(first))for(auto right:inputRange(last))
            for(auto delta:inputRange(round32(right-left)))for(auto w:weights){
                include(left+delta*w); // Fused versus separate multiply/add.
                for(auto product:inputRange(round32(delta*w)))include(left+product);
            }
        return out;
    };
    auto curveRange=[&](const BlendTrack& track,unsigned axis,unsigned lo,unsigned hi){
        if(!track.mode)return inputRange(track.left[axis]);
        return shaderLerpRange(track.left[axis],track.right[axis],
                               alphaBounds(track.first,track.last,lo,hi,track.mode==3));
    };
    using Axes=std::array<Bounds,3>;
    auto addValue=[](Bounds& range,double x){
        range[0]=(std::min)(range[0],x);range[1]=(std::max)(range[1],x);
    };
    auto subtract=[](Bounds x,Bounds y){return Bounds{x[0]-y[1],x[1]-y[0]};};
    auto multiply=[](Bounds x,Bounds y){
        const double a=x[0]*y[0],b=x[0]*y[1],c=x[1]*y[0],d0=x[1]*y[1];
        return Bounds{(std::min)({a,b,c,d0}),(std::max)({a,b,c,d0})};
    };
    auto minAbs=[](Bounds x){return x[0]<=0 && x[1]>=0 ? 0. : (std::min)(std::abs(x[0]),std::abs(x[1]));};
    auto maxAbs=[](Bounds x){return (std::max)(std::abs(x[0]),std::abs(x[1]));};
    auto tiny=[&](double v){return v!=0. && std::abs(v)<normalMin;};
    auto loss=[&](Bounds x,double floor){return minAbs(x)<floor ? (std::min)(maxAbs(x),floor) : 0.;};
    auto validBasis=[&](const Axes& v,unsigned shot){
        Axes up{};
        double vMin2=0.,vMax2=0.;
        for(unsigned j=0;j<3;++j){
            up[j]=inputRange(f(shot+40+4*j));
            const auto lower=minAbs(v[j]),upper=maxAbs(v[j]);
            vMin2+=lower*lower;vMax2+=upper*upper;
        }
        if(!(vMin2>1.e-18 && vMax2<=safeDotMax))return false;
        // Bound FTZ of the forward component, normalized product and up
        // operand, in unnormalized units. This also covers a fused cross.
        constexpr double productError=8.*0x1p-24;
        const auto productFloor=normalMin*std::sqrt(vMax2)*(1+productError);
        const auto forwardFloor=(std::max)(normalMin,productFloor);
        auto productLoss=[&](Bounds x,Bounds y,Bounds xy){
            return loss(x,forwardFloor)*maxAbs(y)+loss(y,normalMin)*maxAbs(x)+loss(xy,productFloor);
        };
        double crossMin2=0.,crossMax2=0.;
        for(unsigned axis=0;axis<3;++axis){
            const auto j=(axis+1)%3,k=(axis+2)%3;
            const auto left=multiply(v[j],up[k]),right=multiply(v[k],up[j]);
            const auto margin=productError*(maxAbs(left)+maxAbs(right))+
                productLoss(v[j],up[k],left)+productLoss(v[k],up[j],right);
            const auto diff=subtract(left,right);
            const Bounds cross{diff[0]-margin,diff[1]+margin};
            const auto lower=minAbs(cross),upper=maxAbs(cross);
            crossMin2+=lower*lower;crossMax2+=upper*upper;
        }
        return crossMin2>1.e-18*vMax2 && crossMax2<=safeDotMax*vMin2;
    };
    auto forwardAxis=[&](const BlendTrack& eye,const BlendTrack& target,unsigned axis,Bounds er,Bounds tr,
                         unsigned lo,unsigned hi){
        if(sameAxis(eye,target,axis))return Bounds{0.,0.};
        auto difference=subtract(tr,er);
        if(eye.mode && eye.mode==target.mode && eye.first==target.first && eye.last==target.last){
            const auto x=eye.left[axis],y=target.left[axis],ex=eye.right[axis],ey=target.right[axis];
            const auto dx=round32(ex-x),dy=round32(ey-y);
            if(!tiny(x) && !tiny(y) && !tiny(ex) && !tiny(ey) && !tiny(dx) && !tiny(dy)){
                const auto weights=alphaBounds(eye.first,eye.last,lo,hi,eye.mode==3);
                auto error=[&](double base,double delta){
                    const auto products=multiply({delta,delta},weights);
                    const Bounds values{base+products[0],base+products[1]};
                    return 2.*0x1p-24*(maxAbs(values)+maxAbs(products))+
                        loss(products,normalMin)+loss(values,normalMin);
                };
                const auto slack=error(x,dx)+error(y,dy);
                const double a=(y-x)+(dy-dx)*weights[0],b=(y-x)+(dy-dx)*weights[1];
                difference[0]=(std::max)(difference[0],(std::min)(a,b)-slack);
                difference[1]=(std::min)(difference[1],(std::max)(a,b)+slack);
            }
        }
        return difference;
    };
    auto lerpCorners=[&](Bounds left,Bounds right,Bounds weights){
        const double first=left[0]+(right[0]-left[0])*weights[0];
        Bounds out{first,first};
        for(auto x:left)for(auto y:right)for(auto w:weights)addValue(out,x+(y-x)*w);
        return out;
    };
    auto blendError=[&](Bounds left,Bounds right,Bounds weights){
        if(left[0]==left[1] && left==right)return 0.;
        auto diff=subtract(right,left),out=lerpCorners(left,right,weights);
        constexpr double unit=0x1p-24;
        const double weight=maxAbs(weights);
        return (2*maxAbs(diff)*weight+maxAbs(out))*unit*(1+4*unit)+
            (1+weight)*loss(left,normalMin)+weight*(loss(right,normalMin)+loss(diff,normalMin))+
            loss(multiply(diff,weights),normalMin)+loss(out,normalMin);
    };
    // This is a work budget relative to input bytes, not a duration cap. Use
    // indexed segments and at most 32 bisection levels in uint32 tick space.
    std::uint64_t cameraBudget=64ull*(keys+std::uint64_t(u(84)));
    auto cameraSafe=[&](unsigned current,bool hasPrevious,unsigned finalTick){
        const auto start=u(current);
        const auto transition=(hasPrevious && u(current+12))?start+u(current+8):start;
        for(unsigned begin=start;;){
            const bool blending=begin<transition;
            const unsigned shots[2]={blending?current-84u:current,current};
            const unsigned poseCount=blending?2u:1u;
            std::array<BlendTrack,4> curves{};
            unsigned limit=blending?(std::min)(finalTick,transition-1u):finalTick;
            for(unsigned i=0;i<2*poseCount;++i){
                curves[i]=trackSegment(shots[i/2],i%2,begin);
                limit=(std::min)(limit,curves[i].validEnd);
            }
            std::array<std::array<unsigned,2>,33> todo{};
            unsigned count=1;
            todo[0]={begin,limit};
            while(count){
                const auto [lo,hi]=todo[--count];
                if(!cameraBudget)return false;
                --cameraBudget;
                Axes ranges[4]{},forward[2]{};
                bool safe=true;
                for(unsigned i=0;i<poseCount;++i){
                    for(unsigned axis=0;axis<3;++axis){
                        auto& er=ranges[2*i][axis];auto& tr=ranges[2*i+1][axis];
                        er=curveRange(curves[2*i],axis,lo,hi);tr=curveRange(curves[2*i+1],axis,lo,hi);
                        forward[i][axis]=forwardAxis(curves[2*i],curves[2*i+1],axis,er,tr,lo,hi);
                    }
                }
                if(blending){
                    // cameraAt reads both tracks but only the resulting
                    // forward/current up are used to construct the basis.
                    const auto weights=alphaBounds(start,transition,lo,hi,u(current+12)==2);
                    Axes blended{};
                    for(unsigned axis=0;axis<3 && safe;++axis){
                        double slack=0.;
                        const bool sameEye=sameAxis(curves[0],curves[2],axis);
                        const bool sameTarget=sameAxis(curves[1],curves[3],axis);
                        for(unsigned ch=0;ch<2 && safe;++ch){
                            if(ch?sameTarget:sameEye)continue;
                            const auto old=ranges[ch][axis],now=ranges[ch+2][axis];
                            for(auto x:old)for(auto y:now)safe &= lerpSafe(x,y,weights[1]);
                            slack+=blendError(old,now,weights);
                        }
                        if(weights[1]==0. || (sameEye && sameTarget)){
                            blended[axis]=forward[0][axis];
                        }else if(sameAxis(curves[0],curves[1],axis)&&sameAxis(curves[2],curves[3],axis)){
                            blended[axis]={0.,0.};
                        }else{
                            const auto x=lerpCorners(forward[0][axis],forward[1][axis],weights);
                            blended[axis]={x[0]-slack,x[1]+slack};
                        }
                    }
                    safe=safe && validBasis(blended,current);
                }else{
                    safe=validBasis(forward[0],current);
                }
                if(safe)continue;
                if(lo==hi || count+2>todo.size())return false;
                const auto middle=lo+(hi-lo)/2u;
                todo[count++]={middle+1u,hi};todo[count++]={lo,middle};
            }
            if(limit==finalTick)return true; // finalTick may be UINT32_MAX.
            begin=limit+1u;
        }
    };
    prev=0;
    for(unsigned i=0;i<u(84);++i){
        auto a=u(80)+i*84u,start=u(a),endTick=u(a+4);
        if(start!=prev||endTick<=start||u(a+8)>endTick-start||u(a+12)>2||!span(a+68,badKey)||!span(a+76,badKey)||!finite(a+16,a+68))return false;
        constexpr double pi=3.14159265358979323846;
        const auto angle=f(a+52)*pi/360;
        if(angle<normalMin || f(a+52)>=180 || f(a+56)<normalMin ||
           f(a+60)<normalMin || f(a+64)<=f(a+60))return false;
        const auto tangent=std::tan(angle),ray=1+tangent+tangent*f(a+56);
        if(3*ray*ray>safeDotMax)return false;
        if(!cameraSafe(a,i!=0,i+1==u(84)?endTick:endTick-1u))return false;
        prev=endTick;
    }
    if(!ValidTransformHierarchy(n,keys,prev,u,f,alphaBounds,round32,shaderLerpRange,1./maxScale,std::sqrt(safeDotMax)))return false;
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
