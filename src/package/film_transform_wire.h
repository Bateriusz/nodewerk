#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <limits>
#include <vector>

namespace nw::package::filmwire {
using TransformRange=std::array<double,2>;
using TransformAxes=std::array<TransformRange,3>;
using LinearMatrix=std::array<std::array<double,3>,3>;

// Keep the runtime dependency inventory unchanged: MSVC's three-argument
// std::hypot calls __std_smf_hypot3 from its separate C++ runtime DLL.
// Rescale first so squaring a finite norm cannot overflow or underflow.
inline double VectorNorm3(double x,double y,double z) noexcept {
    x=std::abs(x); y=std::abs(y); z=std::abs(z);
    if(!std::isfinite(x) || !std::isfinite(y) || !std::isfinite(z))
        return (std::numeric_limits<double>::infinity)();
    const auto scale=(std::max)({x,y,z});
    if(scale==0.)return 0.;
    x/=scale; y/=scale; z/=scale;
    return scale*std::sqrt(x*x+y*y+z*z);
}

inline double LinearNorm(const LinearMatrix& m) {
    double rmax=0.,cmax=0.;
    for(unsigned i=0;i<3;++i){
        double r=0.,c=0.;
        for(unsigned j=0;j<3;++j){r+=std::abs(m[i][j]);c+=std::abs(m[j][i]);}
        rmax=(std::max)(rmax,r);cmax=(std::max)(cmax,c);
    }
    return std::sqrt(rmax*cmax);
}

inline double MinSingularBound(const LinearMatrix& m) {
    const auto& [a,b,c]=m[0]; const auto& [d,e,f]=m[1]; const auto& [g,h,i]=m[2];
    constexpr double eps=0x1p-53;
    auto cofactor=[](double x,double y,double z,double w){
        const auto lhs=x*y,rhs=z*w;
        return std::abs(lhs-rhs)+8.*eps*(std::abs(lhs)+std::abs(rhs));
    };
    const LinearMatrix adj{{{cofactor(e,i,f,h),cofactor(c,h,b,i),cofactor(b,f,c,e)},
                             {cofactor(f,g,d,i),cofactor(a,i,c,g),cofactor(c,d,a,f)},
                             {cofactor(d,h,e,g),cofactor(b,g,a,h),cofactor(a,e,b,d)}}};
    const double terms[]={a*e*i,b*f*g,c*d*h,-c*e*g,-b*d*i,-a*f*h};
    double det=0.,scale=0.;
    for(double x:terms){det+=x;scale+=std::abs(x);}
    const auto adjNorm=LinearNorm(adj)*(1.+8.*eps);
    // Expand six products rather than trusting a tiny cancellation residual.
    return adjNorm>0.?(std::max)(0.,std::abs(det)-16.*eps*scale)/adjNorm:0.;
}

inline bool IsDiagonal(const LinearMatrix& m) {
    for(unsigned i=0;i<3;++i)for(unsigned j=0;j<3;++j)if(i!=j && m[i][j]!=0.)return false;
    return true;
}

inline double MaxMagnitude(TransformRange x) {return (std::max)(std::abs(x[0]),std::abs(x[1]));}

inline double MinMagnitude(TransformRange x) {
    return x[0]<=0. && x[1]>=0. ? 0. : (std::min)(std::abs(x[0]),std::abs(x[1]));
}

template<typename Read,typename Float,typename Alpha,typename Round,typename Lerp>
// Keep the hierarchy proof separate from the already large package decoder.
#if defined(_MSC_VER)
__declspec(noinline)
#elif defined(__GNUC__)
[[gnu::noinline]]
#endif
bool ValidTransformHierarchy(unsigned objectCount,unsigned keyCount, unsigned end,
                             const Read& u,const Float& f,const Alpha& alpha,const Round& round32,
                             const Lerp& shaderLerpRange,double lowerLimit,double upperLimit) {
    constexpr unsigned none=0xffffffffu;
    constexpr double eps=0x1p-24, normalMin=(std::numeric_limits<float>::min)();
    constexpr double floatMax=(std::numeric_limits<float>::max)();
    constexpr double prefixMax=floatMax/16.;
    constexpr double radians=3.14159265358979323846/180.;
    // dot(localRay,localRay) may round/flush each product. A normal
    // sum is insufficient unless at least one squared component is normal.
    const double componentLimit=lowerLimit*(1.+8.*eps);
    const double generalLimit=std::sqrt(3.)*componentLimit;
    auto diagonalComponent=[](const TransformAxes& d){
        return 1./VectorNorm3(1./d[0][0],1./d[1][0],1./d[2][0]);
    };
    constexpr unsigned blockSize=32;
    const auto objectStart=u(28),keyStart=u(44);
    const TransformRange empty{(std::numeric_limits<double>::infinity)(),
                               -(std::numeric_limits<double>::infinity)()};
    auto merge=[](TransformRange& a,TransformRange b){
        a[0]=(std::min)(a[0],b[0]);a[1]=(std::max)(a[1],b[1]);
    };
    // One FP32 interpolation enclosure for all transform channels, shared
    // with camera tracks. Even an inner-key alpha of one can round beyond
    // the stored right control after binary32 subtraction and addition.
    // Index whole shared spans in blocks; query edges cost at most two.
    using Aggregate=TransformAxes;
    const Aggregate blank{empty,empty,empty};
    auto combine=[&](Aggregate& a,const Aggregate& b){
        for(unsigned j=0;j<3;++j)merge(a[j],b[j]);
    };
    auto keyData=[&](unsigned index,unsigned previousMode){ // 0=key only; 1=inner; 2=terminal
        Aggregate out{};
        const auto at=keyStart+20u*index;
        const auto t=u(at),mode=u(at+16);
        const auto prior=index?u(at-20u):0u;
        const bool interpolate=previousMode && index && mode!=1u && t>prior;
        TransformRange weights{};
        if(interpolate){
            const auto finish=t-unsigned(previousMode==2);
            weights=alpha(prior,t,finish,finish,mode==2u);
            weights[0]=0.;
        }
        for(unsigned j=0;j<3;++j){
            const double v=f(at+4u+4u*j);
            out[j]={v,v};
            if(interpolate){
                const double x=f(at-16u+4u*j);
                if(x!=v)merge(out[j],shaderLerpRange(x,v,weights));
            }
        }
        return out;
    };
    const auto blocks=(keyCount+blockSize-1)/blockSize;
    std::vector<Aggregate> index;
    auto buildIndex=[&]{
        if(!index.empty())return;
        index.assign(2u*blocks,blank);
        for(unsigned k=0;k<keyCount;++k)combine(index[blocks+k/blockSize],keyData(k,1u));
        for(auto k=blocks-1;k>0;--k){
            combine(index[k],index[2u*k]);combine(index[k],index[2u*k+1u]);
        }
    };
    auto lookup=[&](unsigned first,unsigned count){
        auto out=keyData(first,0u);
        if(count==1u)return out;
        // The first adjacent pair is within the validated span. Its final
        // key is special: the shader clamps to the actual packed last value.
        auto l=first+1u,r=first+count-1u;
        combine(out,keyData(r,2u));
        while(l<r && l%blockSize)combine(out,keyData(l++,1u));
        while(l<r && r%blockSize)combine(out,keyData(--r,1u));
        if(l<r){
            buildIndex();
            for(l=l/blockSize+blocks,r=r/blockSize+blocks;l<r;l/=2,r/=2){
                if(l&1u)combine(out,index[l++]);
                if(r&1u)combine(out,index[--r]);
            }
        }
        return out;
    };
    auto channels=[&](unsigned at,unsigned valuesAt){
        const auto first=u(at),count=u(at+4u);
        if(count)return lookup(first,count);
        TransformAxes result{};
        for(unsigned j=0;j<3;++j)result[j]={f(valuesAt+4u*j),f(valuesAt+4u*j)};
        return result;
    };
    auto active=[&](unsigned p){return u(p+52u)||u(p+60u)||u(p+68u);};
    auto next=[&](unsigned id){
        const auto p=objectStart+140u*id;
        return u(p+(active(p)?0u:72u));
    };
    auto cached=[&](unsigned p){
        LinearMatrix m{};
        for(unsigned i=0;i<3;++i)for(unsigned j=0;j<3;++j)m[i][j]=f(p+76u+16u*i+4u*j);
        return m;
    };
    auto rotMatrix=[&](const TransformAxes& angle,const TransformAxes& scale){
        const double x=-angle[0][0]*radians,y=-angle[1][0]*radians,z=-angle[2][0]*radians;
        const double cx=std::cos(x),cy=std::cos(y),cz=std::cos(z);
        const double sx=std::sin(x),sy=std::sin(y),sz=std::sin(z);
        LinearMatrix m{{{cy*cz,-cy*sz,sy},
                        {sx*sy*cz+cx*sz,cx*cz-sx*sy*sz,-sx*cy},
                        {sx*sz-cx*sy*cz,cx*sy*sz+sx*cz,cx*cy}}};
        for(unsigned i=0;i<3;++i)for(auto& v:m[i])v/=scale[i][0];
        return m;
    };
    auto absolute=[](LinearMatrix m){
        for(auto& r:m)for(auto& x:r)x=std::abs(x);
        return m;
    };
    auto multiply=[](const LinearMatrix& a,const LinearMatrix& b){
        LinearMatrix m{};
        for(unsigned i=0;i<3;++i)for(unsigned j=0;j<3;++j)
            for(unsigned k=0;k<3;++k)m[i][j]+=a[i][k]*b[k][j];
        return m;
    };
    struct Kernel {
        TransformAxes diagonal{};
        TransformRange norm{};
        std::array<double,3> offset{};
        bool finiteOffset=false;
        LinearMatrix constant{},error{};
        bool aligned=false,fixed=false;
    };
    auto diagonalNorm=[](const TransformAxes& d){
        return TransformRange{(std::min)({d[0][0],d[1][0],d[2][0]}),
                              (std::max)({d[0][1],d[1][1],d[2][1]})};
    };
    auto makeKernel=[&](const TransformAxes& angles,const TransformAxes& scales,const TransformAxes& positions){
        Kernel k{};
        double inflation=1.;
        k.aligned=k.fixed=true;
        for(unsigned axis=0;axis<3;++axis){
            const auto angle=angles[axis],scale=scales[axis];
            k.aligned &= !MaxMagnitude(angle);
            k.fixed &= angle[0]==angle[1] && scale[0]==scale[1];
            const double degrees=MaxMagnitude(angle);
            if(degrees!=0.){
                // Archived shaders use radians(packed degrees) then DXIL
                // Sin/Cos. Each intrinsic may differ by 0.0008 within
                // [-100π,100π]; no non-singular rotation is guaranteed
                // beyond it. Zeros have exact sine/cosine.
                const double phase=round32(degrees*round32(radians));
                if(!(phase<=100.*3.14159265358979323846)){
                    Kernel unknown{};unknown.norm={0.,floatMax};return unknown;
                }
                const auto delta=0.0008+4.*eps*phase;
                inflation*=1.+std::sqrt(2.)*delta+16.*eps;
            }
            const auto lo=MinMagnitude(scale),hi=MaxMagnitude(scale);
            k.diagonal[axis]= lo>0. ? TransformRange{(1.-4.*eps)/hi,(1.+4.*eps)/lo}
                                    : TransformRange{0.,floatMax};
        }
        k.norm=diagonalNorm(k.diagonal);
        // R is orthogonal before rounding. Perturb the rotation first,
        // before row scaling; avoid magnifying the condition by every axis.
        const double pad=inflation-1.;
        k.norm[0]*=(std::max)(0.,1.-pad);k.norm[1]*=1.+pad;
        // A Z turn never mixes Z into X/Y. Keep that structural zero
        // even at the worst permitted Sin/Cos implementation error.
        bool support[3][3]{},perturbed[3][3]{};
        for(unsigned i=0;i<3;++i)support[i][i]=true;
        for(unsigned n=3;n>0;--n){
            const auto axis=n-1u;
            if(MaxMagnitude(angles[axis])==0.)continue;
            const auto j=(axis+1u)%3u,q=(axis+2u)%3u;
            for(unsigned c=0;c<3;++c){
                const bool present=support[j][c] || support[q][c];
                support[j][c]=support[q][c]=perturbed[j][c]=perturbed[q][c]=present;
            }
        }
        if(k.fixed){
            k.constant=rotMatrix(angles,scales);
            for(unsigned i=0;i<3;++i)for(unsigned j=0;j<3;++j){
                const double relative=4.*eps*std::abs(k.constant[i][j]);
                k.error[i][j]=relative+(perturbed[i][j]?pad/MinMagnitude(scales[i]):0.);
            }
        }
        std::array<double,3> position{};
        for(unsigned j=0;j<3;++j)position[j]=MaxMagnitude(positions[j]);
        for(unsigned i=0;i<3;++i){
            if(k.aligned)k.offset[i]=position[i]*k.diagonal[i][1];
            else if(k.fixed){
                for(unsigned j=0;j<3;++j)k.offset[i]+=position[j]*(std::abs(k.constant[i][j])+k.error[i][j]);
            }else{
                k.offset[i]=VectorNorm3(support[i][0]?position[0]:0.,support[i][1]?position[1]:0.,
                                       support[i][2]?position[2]:0.)*k.diagonal[i][1]*(1.+pad);
            }
            k.offset[i]*=1.+8.*eps;
        }
        k.finiteOffset=(std::max)({k.offset[0],k.offset[1],k.offset[2]})<=floatMax;
        return k;
    };
    auto local=[&](unsigned p){
        if(active(p)){
            return makeKernel(channels(p+56u,p+24u),channels(p+64u,p+36u),channels(p+48u,p+12u));
        }
        Kernel k{};
        const auto m=cached(p);
        auto h=m;
        for(unsigned i=0;i<3;++i)for(unsigned j=0;j<3;++j)if(std::abs(m[i][j])<normalMin){
            k.error[i][j]=std::abs(m[i][j]);h[i][j]=0.;
        }
        const double lower=MinSingularBound(h),error=LinearNorm(k.error);
        if(!(lower>0.))return k;
        k.norm={(std::max)(0.,lower-error),LinearNorm(h)+error};
        k.fixed=k.finiteOffset=true;k.constant=h;k.aligned=IsDiagonal(m);
        for(unsigned j=0;j<3;++j)k.offset[j]=std::abs(f(p+88u+16u*j));
        if(k.aligned)for(unsigned i=0;i<3;++i)k.diagonal[i]={std::abs(m[i][i]),std::abs(m[i][i])};
        return k;
    };
    struct Envelope {
        TransformAxes fullDiagonal{},prefixDiagonal{};
        TransformRange full{1.,1.};
        std::array<double,3> offset{};
        double offsetNorm=0.,prefix=1.,maxSegment=1.;
        bool finiteOffset=true;
        unsigned depth=0;
        bool aligned=true;
    };
    const TransformAxes identity{{{1.,1.},{1.,1.},{1.,1.}}};
    auto extend=[&](const Kernel& k,const Envelope& parent){
        Envelope v{};
        v.depth=parent.depth+1u;v.aligned=k.aligned&&parent.aligned;
        const auto pad=parent.depth?8.*eps:0.;
        v.finiteOffset=k.finiteOffset;
        if(v.aligned){
            for(unsigned j=0;j<3;++j){
                const auto edge=k.diagonal[j],whole=parent.fullDiagonal[j],prefix=parent.prefixDiagonal[j];
                v.fullDiagonal[j]={edge[0]*whole[0]*(1.-pad),edge[1]*whole[1]*(1.+pad)};
                v.prefixDiagonal[j]={(std::min)(edge[0],edge[0]*prefix[0]*(1.-pad)),
                                     (std::max)(edge[1],edge[1]*prefix[1]*(1.+pad))};
                v.offset[j]=(k.offset[j]+edge[1]*parent.offset[j])*(1.+pad);
            }
            v.finiteOffset &= (std::max)({v.offset[0],v.offset[1],v.offset[2]})<=floatMax;
            v.offsetNorm=VectorNorm3(v.offset[0],v.offset[1],v.offset[2]);
            v.full=diagonalNorm(v.fullDiagonal);
            v.prefix=diagonalNorm(v.prefixDiagonal)[0]>2.*normalMin
                ? diagonalNorm(v.prefixDiagonal)[1] : floatMax;
        }else{
            // The product of spectral norms bounds every left-associated
            // prefix. The additive multiply bound is consumed at final check.
            v.full={k.norm[0]*parent.full[0],k.norm[1]*parent.full[1]};
            v.prefix=(std::max)(k.norm[1],k.norm[1]*parent.prefix);
            v.offsetNorm=(VectorNorm3(k.offset[0],k.offset[1],k.offset[2])+k.norm[1]*parent.offsetNorm)*(1.+pad);
            // Bound every partial offset as well; the positive absolute
            // envelope dominates all prefixes of this same leaf product.
            v.finiteOffset &= v.offsetNorm<=floatMax;
        }
        v.maxSegment=(std::max)(v.prefix,parent.maxSegment);
        return v;
    };
    auto valid=[&](const Envelope& e){
        if(!e.finiteOffset || !(e.prefix<prefixMax))return false;
        if(e.aligned)return diagonalComponent(e.fullDiagonal)>=componentLimit && e.full[1]<=upperLimit;
        const auto relative=8.*eps*(e.depth-1u);
        if(relative>=.5)return false;
        const auto error=e.full[1]*relative/(1.-relative)+e.depth*16.*normalMin*e.maxSegment;
        return e.full[0]-error>=generalLimit && e.full[1]+error<=upperLimit;
    };
    Envelope root{};root.fullDiagonal=root.prefixDiagonal=identity;
    std::vector<Envelope> envelopes(objectCount);
    std::vector<std::uint8_t> done(objectCount);
    std::vector<unsigned> pending,chain;
    // The fallback is charged per chain link per visited segment. Long
    // compensated trees cannot force quadratic work or expand the clock.
    std::uint64_t budget=64ull*(objectCount+std::uint64_t(keyCount));
    auto fixedSafe=[&](const std::vector<Kernel>& kernels){
        LinearMatrix product{},error{};
        std::array<double,3> offset{};
        bool first=true;
        for(const auto& k:kernels){
            if(!k.fixed || !k.finiteOffset)return false;
            if(first){
                first=false;
                product=k.constant; error=k.error;offset=k.offset;
                continue;
            }
            const auto a=absolute(product),b=absolute(k.constant);
            auto awide=a,bwide=b;
            for(unsigned i=0;i<3;++i)for(unsigned j=0;j<3;++j){
                awide[i][j]+=error[i][j];bwide[i][j]+=k.error[i][j];
            }
            for(unsigned i=0;i<3;++i){
                double bound=0.;
                for(unsigned j=0;j<3;++j)bound+=awide[i][j]*k.offset[j];
                offset[i]=(offset[i]+bound)*(1.+8.*eps);
                if(offset[i]>floatMax)return false;
            }
            const auto wide=multiply(awide,bwide);
            if(!(LinearNorm(wide)<prefixMax))return false;
            const auto firstOrder=multiply(a,k.error),secondOrder=multiply(error,bwide);
            product=multiply(product,k.constant);
            for(unsigned i=0;i<3;++i)for(unsigned j=0;j<3;++j){
                error[i][j]=firstOrder[i][j]+secondOrder[i][j]+8.*eps*wide[i][j]+
                    8.*(std::min)(normalMin,wide[i][j]);
            }
        }
        const double uncertainty=LinearNorm(error);
        double lower=MinSingularBound(product),threshold=generalLimit;
        if(IsDiagonal(product)){
            TransformAxes diagonal{};
            for(unsigned j=0;j<3;++j)diagonal[j][0]=diagonal[j][1]=std::abs(product[j][j]);
            lower=diagonalComponent(diagonal);
            threshold=componentLimit;
        }
        return lower-uncertainty>=threshold && LinearNorm(product)+uncertainty<=upperLimit;
    };
    auto channelAt=[&](unsigned p,unsigned localOffset,unsigned trackOffset,
                       unsigned tick,unsigned through,unsigned& stop){
        const auto first=u(p+trackOffset),count=u(p+trackOffset+4u);
        TransformAxes range{};
        auto control=[&](unsigned at){
            for(unsigned j=0;j<3;++j)range[j]={f(at+4u*j),f(at+4u*j)};
        };
        if(!count){control(p+localOffset);return range;}
        const auto a=keyStart+20u*first,b=a+20u*(count-1u);
        if(tick<=u(a)){control(a+4u);stop=(std::min)(stop,u(a));return range;}
        if(tick>=u(b)){control(b+4u);return range;}
        unsigned l=1u,h=count-1u;
        while(l<h){
            const auto mid=l+(h-l)/2u;
            if(u(a+20u*mid)<tick)l=mid+1u;else h=mid;
        }
        const auto right=a+20u*l,left=right-20u;
        stop=(std::min)({stop,u(right),u(b)-1u});
        const auto mode=u(right+16u);
        if(mode==1u){control(left+4u);return range;}
        const auto w=alpha(u(left),u(right),tick,(std::min)(through,stop),mode==2u);
        for(unsigned j=0;j<3;++j){
            const auto x=f(left+4u+4u*j),y=f(right+4u+4u*j);
            range[j]=shaderLerpRange(x,y,w);
            // Coordinates can approach subnormal. Include FTZ for both
            // endpoints/intermediates (scale controls can't reach this range).
            if(localOffset!=36u && MinMagnitude(range[j])<normalMin)merge(range[j],{0.,0.});
        }
        return range;
    };
    auto refine=[&](unsigned id){
        chain.clear();
        std::vector<Kernel> kernels;
        for(auto curr=id;curr!=none;curr=next(curr)){
            if(!budget)return false;
            --budget;chain.push_back(objectStart+140u*curr);
            kernels.push_back(local(chain.back()));
        }
        if(fixedSafe(kernels))return true;
        std::vector<Kernel> atTime(kernels.size());
        for(unsigned begin=0u;;){
            unsigned last=end;
            for(unsigned p:chain)if(active(p)){
                if(!budget)return false;
                --budget;
                (void)channelAt(p,36u,64u,begin,begin,last);
                (void)channelAt(p,12u,48u,begin,begin,last);
                (void)channelAt(p,24u,56u,begin,begin,last);
            }
            std::array<std::array<unsigned,2>,33> todo{};
            unsigned count=1;todo[0]={begin,last};
            while(count){
                const auto [a,b]=todo[--count];
                auto env=root;
                for(auto i=chain.size();i>0;--i){
                    if(!budget)return false;
                    --budget;
                    const auto p=chain[i-1u];
                    unsigned stop=b;
                    if(active(p)){
                        const auto angles=channelAt(p,24u,56u,a,b,stop);
                        const auto scale=channelAt(p,36u,64u,a,b,stop);
                        const auto position=channelAt(p,12u,48u,a,b,stop);
                        atTime[i-1u]=makeKernel(angles,scale,position);
                    }else{
                        atTime[i-1u]=kernels[i-1u];
                    }
                    env=extend(atTime[i-1u],env);
                }
                if(valid(env) || fixedSafe(atTime))continue;
                if(a==b || count+2u>todo.size())return false;
                const auto m=a+(b-a)/2u;
                todo[count++]={m+1u,b};todo[count++]={a,m};
            }
            if(last==end)return true;
            begin=last+1u;
        }
    };
    for(unsigned id=0;id<objectCount;++id){
        pending.clear();
        for(auto at=id;at!=none && !done[at];at=next(at))pending.push_back(at);
        for(auto i=pending.rbegin();i!=pending.rend();++i){
            const auto at=*i,p=objectStart+140u*at,par=next(at);
            // The effective composition is affine, so the bottom row must
            // not feed translation back into this independent linear proof.
            if(!active(p) && (f(p+124u)!=0.||f(p+128u)!=0.||f(p+132u)!=0.||f(p+136u)!=1.))return false;
            const auto k=local(p);
            if(!active(p) && (!(k.norm[0]>0.) || k.norm[1]>=prefixMax))return false;
            auto& out=envelopes[at];
            out=extend(k,par==none?root:envelopes[par]);
            if(!valid(out) && !refine(at))return false;
            done[at]=1;
        }
    }
    return true;
}
}
