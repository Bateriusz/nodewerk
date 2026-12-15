#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>

namespace nw::package::filmwire {
struct QuadSweep {
    std::array<double,3> low{},high{};
};

inline QuadSweep EncloseQuadAffine(const std::array<double,12>& matrix,const QuadSweep& input,double pad) {
    QuadSweep result;
    for (unsigned j=0;j<3;++j) {
        const double offset=matrix[4u*j+3u];
        double low=0,high=0,magnitude=0;
        for (unsigned k=0;k<3;++k) {
            const double a=matrix[4u*j+k]*input.low[k], b=matrix[4u*j+k]*input.high[k];
            low+=(std::min)(a,b);
            high+=(std::max)(a,b);
            magnitude+=(std::max)(std::abs(a),std::abs(b));
        }
        const double error=pad+0x1p-20*(std::abs(offset)+magnitude);
        result.low[j]=offset+low-error;
        result.high[j]=offset+high+error;
    }
    return result;
}

// Same field offsets as the validated placement row. Evaluate the packed
// coefficients and conservative clock, rather than trusting its swept leaf.
inline bool ProveQuadSweep(const std::array<double,126>& p,const std::array<double,19>& motion,
                           std::array<std::uint32_t,3> tess,bool box,
                           std::uint32_t action_end,std::uint32_t ticks,QuadSweep& result,
                           double release_advance=0.,bool source_clock=false) {
    auto matrix=[&](unsigned at) {
        std::array<double,12> m{};
        std::copy_n(p.begin()+at,m.size(),m.begin());
        return m;
    };
    const auto before=matrix(0), after=matrix(12), outer=matrix(108);
    auto input=EncloseQuadAffine(before,{{-.5,box?-.5:0.,-.5},{.5,box?.5:0.,.5}},0x1p-10);
    std::array<double,3> span{};
    for (unsigned axis=0;axis<3;++axis) {
        const double amplitude=std::abs(p[33u+axis]);
        const double extreme=(std::max)(std::abs(input.low[axis]),std::abs(input.high[axis]));
        if (extreme*std::abs(p[30u+axis])>0x1p20) return false;
        input.low[axis]=input.low[axis]-1.01*amplitude-0x1p-10;
        input.high[axis]=input.high[axis]+1.01*amplitude+0x1p-10;
        for (unsigned j=0;j<3;++j) {
            if (box || j!=1u) span[axis]+=std::abs(before[4u*axis+j])/tess[j];
        }
        span[axis]=span[axis]+2.02*amplitude+0x1p-9;
    }
    auto local=EncloseQuadAffine(after,input,0x1p-10);
    double total_span=0;
    for (unsigned axis=0;axis<3;++axis) {
        double extent=0;
        for (unsigned j=0;j<3;++j) extent+=std::abs(after[4u*axis+j])*span[j];
        total_span+=extent+0x1p-9;
        if (std::abs(local.low[axis])>64 || std::abs(local.high[axis])>64) return false;
    }
    double end=motion[0]+motion[1]*(double(action_end)/ticks);
    if (source_clock) end=(end*motion[7]+motion[8])*motion[9]+motion[10];
    const double duration=1.001*(end+release_advance)+0x1p-10;
    const double rate=(std::max)({std::abs(motion[11]),std::abs(motion[12]),std::abs(motion[13])});
    if (duration>8 || rate*duration*1.001>50 || total_span>32) return false;
    const double radius=1.01*(.75*total_span+1.75*motion[2])+0x1p-8;
    for (unsigned axis=0;axis<3;++axis) {
        const double travel=(motion[14u+axis]+1.01*std::abs(motion[17]))*duration+radius+0x1p-8;
        const double gravity=axis==1u?motion[18]*(duration*duration):0.;
        local.low[axis]=local.low[axis]-travel+(std::min)(0.,gravity);
        local.high[axis]=local.high[axis]+travel+(std::max)(0.,gravity);
    }
    result=EncloseQuadAffine(outer,local,0x1p-6);
    for (unsigned axis=0;axis<3;++axis)
        if (!(std::abs(result.low[axis])<=512 && std::abs(result.high[axis])<=512)) return false;
    return true;
}
} // namespace nw::package::filmwire
