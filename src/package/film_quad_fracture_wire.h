#pragma once

#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <span>
#include <vector>

#include "film_quad_radial.h"
#include "film_quad_topology.h"
#include "film_quad_sweep.h"

namespace nw::package::filmwire {
inline constexpr std::uint32_t kFractureSceneVersion = 5u;
inline constexpr std::uint64_t kFractureGroupBytes = 96u;
inline constexpr std::uint64_t kFracturePlacementBytes = 552u;
inline constexpr std::uint64_t kFractureRankBytes = 96u;
inline constexpr std::uint64_t kFractureReleaseBytes = 8u;
inline constexpr std::uint64_t kFractureTableBytes = 2304u;
inline constexpr std::uint64_t kRadialBindBytes = 32u;

inline std::uint32_t FractureWord(std::span<const std::uint8_t> data, std::size_t p) noexcept {
    return std::uint32_t(data[p]) | (std::uint32_t(data[p+1u]) << 8u) |
           (std::uint32_t(data[p+2u]) << 16u) | (std::uint32_t(data[p+3u]) << 24u);
}

struct FractureLayout {
    std::uint32_t groups = 0, placements = 0, ranks = 0;
    bool ordered_source = false;
    std::uint32_t radial_binds = 0;
    std::uint64_t prepared_bytes() const noexcept { return 768ull * ranks + 16u; }
};

inline FractureLayout ReadRadialLayout(std::span<const std::uint8_t> tail, std::uint32_t objects) noexcept {
    const auto first = FractureWord(tail, 12u), groups = FractureWord(tail, 16u);
    const auto ranks = FractureWord(tail, 24u), binds = FractureWord(tail, 28u);
    const auto placement_start = 32u + kFractureGroupBytes * groups;
    const auto extent = placement_start + kFracturePlacementBytes * groups +
        (kFractureRankBytes + kFractureReleaseBytes) * ranks + kRadialBindBytes * binds;
    if (!first || first >= objects || !groups || groups > 8u || FractureWord(tail, 20u) != groups ||
        ranks != objects - first || ranks > 768u || !binds || binds > 1056u || binds > 4ull * ranks ||
        1024ull * (groups + std::uint64_t(ranks)) > 4u * 1024u * 1024u || tail.size() != extent) return {};

    // Validate the entire physical roster before any topology or bind allocation.
    std::uint64_t next_rank = 0, next_bind = 0;
    for (unsigned g = 0u; g < groups; ++g) {
        const auto place = static_cast<std::size_t>(placement_start + kFracturePlacementBytes * g);
        const auto x = FractureWord(tail, place + 16u), z = FractureWord(tail, place + 24u);
        const auto count = std::uint64_t(x) * z;
        if (x < 2u || x > 32u || z < 2u || z > 32u || count > 512u ||
            FractureWord(tail, place) != g || FractureWord(tail, place + 4u) != next_rank ||
            FractureWord(tail, place + 8u) != count || FractureWord(tail, place + 20u) != 1u ||
            FractureWord(tail, place + 44u) != next_bind) return {};
        next_rank += count;
        next_bind += std::uint64_t(x + 1u) * (z + 1u);
        if (next_rank > ranks || next_bind > binds) return {};
    }
    if (next_rank != ranks || next_bind != binds) return {};
    return {groups, groups, ranks, false, binds};
}

inline FractureLayout ReadFractureLayout(std::span<const std::uint8_t> tail, std::uint32_t objects) noexcept {
    if (tail.size() < 32u || FractureWord(tail,8u) != 1u) return {};
    const auto version=FractureWord(tail,4u);
    if (version == 3u && FractureWord(tail, 0u) == 0x3346514eu) return ReadRadialLayout(tail, objects);
    if (FractureWord(tail,28u)) return {};
    const auto ordered=version==2u && FractureWord(tail,0u)==0x3246514eu;
    if (!ordered && (version!=1u || FractureWord(tail,0u)!=0x3146514eu)) return {};
    const auto first=FractureWord(tail,12u), groups=FractureWord(tail,16u);
    const auto placements=FractureWord(tail,20u), ranks=FractureWord(tail,24u);
    if (!first || first>=objects || !groups || groups>placements || placements>ranks ||
        ranks != objects-first || ranks>0xfffffffeu/14u ||
        tail.size()!=32u+kFractureGroupBytes*groups+kFracturePlacementBytes*placements+
                     (kFractureRankBytes+(ordered?kFractureReleaseBytes:0u))*ranks+kFractureTableBytes) return {};
    return {groups,placements,ranks,ordered};
}

inline std::array<std::uint32_t,256> FracturePermutation() {
    constexpr std::uint32_t initial=146u;
    std::uint32_t state=initial;
    auto random=[&] {
        const auto a=state*0x343fdu+0x269ec3u;
        state=a*0x343fdu+0x269ec3u;
        return (state>>10u)&0xffffu;
    };
    for (unsigned i=0;i<3u;++i) {
        random();
        state^=initial;
    }
    random();
    std::array<std::uint32_t,256> order{}, values{};
    for (unsigned i=0;i<256u;++i) {
        order[i]=i;
        values[i]=random();
    }
    for (unsigned a=0;a<255u;++a) for (unsigned b=a+1u;b<256u;++b) {
        if (values[a]>values[b]) {
            std::swap(values[a],values[b]);
            std::swap(order[a],order[b]);
        }
    }
    return order;
}

inline bool ValidFractureTables(std::span<const std::uint8_t> data) noexcept {
    static const auto permutation=FracturePermutation();
    constexpr std::int32_t gradients[][4] = {
        {1,1,0,0},{-1,1,0,0},{1,-1,0,0},{-1,-1,0,0},{1,0,1,0},{-1,0,1,0},{1,0,-1,0},{-1,0,-1,0},
        {0,1,1,0},{0,-1,1,0},{0,1,-1,0},{0,-1,-1,0},{1,1,0,0},{-1,1,0,0},{0,-1,1,0},{0,-1,-1,0}
    };
    for (unsigned i=0;i<512u;++i)
        if (FractureWord(data,i*4u)!=permutation[i&255u]) return false;
    for (unsigned i=0;i<64u;++i)
        if (FractureWord(data,2048u+i*4u)!=static_cast<std::uint32_t>(gradients[i/4u][i%4u])) return false;
    return true;
}

inline void OrderedMinMeshGrid(const QuadLatticePoint& dimensions,std::vector<QuadLatticeRow>& rows) {
    const auto width=dimensions[0],length=dimensions[2];
    const auto word=[](std::uint32_t x,std::uint32_t z){return x|(z<<20u);};
    rows.clear();
    rows.reserve(std::size_t(width)*length);
    for (std::uint32_t z=0;z<length;++z)
        for (std::uint32_t x=width;x>0;--x)
            rows.push_back({0u,word(x,z),word(x,z+1u),word(x-1u,z+1u),word(x-1u,z)});
}

inline bool RadialScalar(std::uint32_t word, float low, float high, float& output) {
    output = std::bit_cast<float>(word);
    return (word == 0u || (word & 0x7f800000u) != 0u) && low <= output && output <= high;
}

inline bool ReadRadialMotion(std::span<const std::uint8_t> data, std::uint32_t duration,
                             std::uint32_t group, radial::Motion& motion) {
    auto u = [&](unsigned p) { return FractureWord(data, p); };
    auto scalar = [&](unsigned p, float low, float high, float& output) {
        return RadialScalar(u(p), low, high, output);
    };
    if (u(0u) != group || u(4u) != 1u || u(12u) != duration || u(16u) || u(20u) != 0x3f800000u ||
        u(72u) != u(76u) || u(72u) != u(80u) || u(84u) || u(92u) != 3u ||
        !scalar(24u, 0x1p-4f, 1.f, motion.extrusion) || !scalar(28u, 0.f, .5f, motion.shrink) ||
        !scalar(44u, 0x1p-4f, 2.f, motion.scale) || !scalar(48u, -1.f, .25f, motion.bias) ||
        !scalar(52u, 0x1p-10f, 1.f, motion.distance) || !scalar(56u, .125f, 1.f, motion.power) ||
        !scalar(72u, 0.f, 8.f, motion.speed) || !scalar(88u, -96.f, 96.f, motion.gravity)) return false;
    for (unsigned i = 0u; i < 3u; ++i) {
        if (!scalar(32u + 4u * i, -64.f, 64.f, motion.center[i]) ||
            !scalar(60u + 4u * i, -2.f, 2.f, motion.rates[i])) return false;
    }
    return true;
}

inline bool ReadRadialControls(std::span<const std::uint8_t> data, radial::Matrix& position,
                               radial::Matrix& uv, std::array<double, 12>& chart) {
    auto u = [&](unsigned word) { return FractureWord(data, 4u * word); };
    std::array<float, 9> pre{}, texture{};
    constexpr float pre_low[]{1.f, 1.f, 1.f, .5f, 0.f, 0.f, -32.f, -32.f, -32.f};
    constexpr float pre_high[]{64.f, 1.f, 64.f, .5f, 0.f, 0.f, 32.f, 32.f, 32.f};
    for (unsigned i = 0u; i < pre.size(); ++i) {
        if (!RadialScalar(u(12u + i), pre_low[i], pre_high[i], pre[i]) ||
            !RadialScalar(u(21u + i), i < 3u ? 1.f : 0.f, i < 3u ? 16.f : 0.f, texture[i])) return false;
    }
    for (unsigned i = 30u; i < 120u; ++i) if (u(i)) return false;
    if (u(132u) != 0x3f800000u) return false;
    for (unsigned i = 133u; i < 138u; ++i) if (u(i)) return false;

    for (unsigned i = 0u; i < chart.size(); ++i) {
        float value = 0.f;
        const auto bound = i % 4u == 3u ? 512.f : 65536.f;
        if (!RadialScalar(u(120u + i), -bound, bound, value)) return false;
        chart[i] = value;
    }
    for (unsigned row = 0u; row < 3u; ++row) for (unsigned peer = 0u; peer <= row; ++peer) {
        double dot = 0.;
        for (unsigned i = 0u; i < 3u; ++i) dot += chart[4u * row + i] * chart[4u * peer + i];
        if (!(std::abs(dot - double(row == peer)) <= 0x1p-10)) return false;
    }
    double determinant = 0.;
    for (unsigned i = 0; i < 3u; ++i) {
        const auto j = (i + 1u) % 3u, k = (i + 2u) % 3u;
        determinant += chart[i] * (chart[4u + j] * chart[8u + k] - chart[4u + k] * chart[8u + j]);
    }
    if (!(determinant > 0.)) return false;
    position = radial::Srt(pre);
    uv = radial::Srt(texture);
    return true;
}

inline bool ValidRadialTree(std::span<const std::uint8_t> scene, std::uint32_t first,
                            const std::vector<QuadSweep>& bounds) {
    auto u = [&](std::size_t p) { return FractureWord(scene, p); };
    auto f = [&](std::size_t p) { return std::bit_cast<float>(u(p)); };
    const auto nodes = u(20u);
    const auto base = std::size_t(u(40u));
    for (std::uint32_t i = 0u; i < nodes; ++i) {
        const auto at = base + 32ull * i;
        const auto end = u(at + 12u), leaf = u(at + 28u);
        if (leaf != radial::kNone) {
            if (leaf < first) continue;
            if (leaf - first >= bounds.size()) return false;
            const auto& sweep = bounds[leaf - first];
            for (unsigned j = 0u; j < 3u; ++j) {
                const auto lo = f(at + 4u * j), hi = f(at + 16u + 4u * j);
                if (!(lo >= -512.f && hi <= 512.f && lo <= sweep.low[j] && hi >= sweep.high[j])) return false;
            }
            continue;
        }
        if (i + 1u >= end || end > nodes) return false;
        const auto split = u(at + 44u);
        if (split <= i + 1u || split >= end) return false;
        const auto left = split - i - 1u, right = end - split;
        if (left > right + 2u || right > left + 2u) return false;
        for (auto child : {i + 1u, split}) for (unsigned j = 0u; j < 12u; j += 4u) {
            const auto row = base + 32ull * child + j;
            if (!(f(row) >= f(at + j) && f(row + 16u) <= f(at + j + 16u))) return false;
        }
    }
    return true;
}

inline bool ValidRadialContent(std::span<const std::uint8_t> scene, std::size_t start, FractureLayout layout) {
    const auto tail = scene.subspan(start);
    auto u = [&](std::size_t at) { return FractureWord(tail, at); };
    auto s = [&](std::size_t at) { return FractureWord(scene, at); };
    const auto shot_count = s(84u);
    if (!shot_count || s(60u) || s(68u) || s(108u) || s(116u)) return false;
    const auto duration = s(s(80u) + 84ull * (shot_count - 1u) + 4u);
    if (!duration || duration > 0x1000000u) return false;
    const auto first = u(12u);
    const auto object_start = s(28u), stock_field = s(object_start + 4u);
    const auto placements = 32u + kFractureGroupBytes * layout.groups;
    const auto ranks = placements + kFracturePlacementBytes * layout.groups;
    const auto releases = ranks + kFractureRankBytes * layout.ranks;
    const auto binds = releases + kFractureReleaseBytes * layout.ranks;
    std::vector<QuadSweep> bounds(layout.ranks);
    for (unsigned g = 0u; g < layout.groups; ++g) {
        radial::Motion motion;
        if (!ReadRadialMotion(tail.subspan(32u + kFractureGroupBytes * g, kFractureGroupBytes), duration, g, motion)) {
            return false;
        }
        const auto place = placements + kFracturePlacementBytes * g;
        const auto material = u(place + 36u), rank = u(place + 4u), bind = u(place + 44u);
        if (u(place + 12u) || u(place + 28u) != 1u || u(place + 32u) ||
            material >= s(16u) || u(place + 40u) != 3u) return false;
        radial::Matrix position{}, uv{};
        std::array<double, 12> chart{};
        if (!ReadRadialControls(tail.subspan(place, kFracturePlacementBytes), position, uv, chart)) return false;
        radial::BindGrid grid;
        if (!radial::SourceGrid(u(place + 16u), u(place + 24u)).Build(position, uv, grid)) return false;

        for (unsigned i = 0; i < grid.binds.size(); ++i) {
            const auto& vertex = grid.binds[i];
            const auto row = binds + kRadialBindBytes * (bind + i);
            if (u(row) != vertex.raw || u(row + 4u) != vertex.first ||
                u(row + 20u) != radial::Word(vertex.uv[0]) || u(row + 24u) != radial::Word(vertex.uv[1]) ||
                u(row + 28u) != radial::Word(vertex.fan[1])) return false;
            for (unsigned axis = 0; axis < 3u; ++axis) {
                if (u(row + 8u + 4u * axis) != radial::Word(vertex.point[axis])) return false;
            }
        }
        for (unsigned i = 0; i < grid.ranks.size(); ++i) {
            const auto& expected = grid.ranks[i];
            const auto row = ranks + kFractureRankBytes * (rank + i);
            if (u(row) != g || u(row + 4u) != i || u(row + 8u) || u(row + 12u) != expected.source) return false;
            const auto release = releases + kFractureReleaseBytes * (rank + i);
            float offset = 0.f;
            if (u(release) != 1u || !RadialScalar(u(release + 4u), -8.f, 0.f, offset)) return false;
            const auto object = object_start + 140ull * (first + rank + i);
            if (s(object) != radial::kNone || s(object + 4u) != stock_field || s(object + 8u) != material ||
                s(object + 72u) != radial::kNone) return false;
            for (unsigned q = 48u; q < 72u; q += 4u) if (s(object + q)) return false;
            std::array<const radial::Bind*, 4> corners{};
            for (unsigned j = 0; j < 4u; ++j) {
                const auto corner = expected.corners[j];
                if (u(row + 16u + 4u * j) != bind + corner) return false;
                corners[j] = &grid.binds[corner];
                for (unsigned k = 0; k < 4u; ++k) {
                    const auto adjacent = corners[j]->adjacent[k];
                    const auto expected_rank = adjacent == radial::kNone ? adjacent : rank + adjacent;
                    if (u(row + 32u + 16u * j + 4u * k) != expected_rank) return false;
                }
            }
            if (!radial::ProveSweep(corners, motion, offset, chart, bounds[rank + i])) return false;
        }
    }
    return ValidRadialTree(scene, first, bounds);
}

inline bool ValidFractureContent(std::span<const std::uint8_t> scene, std::size_t start, FractureLayout layout) {
    if (layout.radial_binds) return ValidRadialContent(scene, start, layout);
    constexpr std::uint32_t none=0xffffffffu;
    const auto tail=scene.subspan(start);
    auto u=[&](std::uint64_t p){return FractureWord(tail,static_cast<std::size_t>(p));};
    auto s=[&](std::uint64_t p){return FractureWord(scene,static_cast<std::size_t>(p));};
    auto finite=[&](std::uint64_t p,std::uint64_t end,float bound) {
        for (;p<end;p+=4u) if (!(std::abs(std::bit_cast<float>(u(p)))<=bound)) return false;
        return true;
    };
    auto motion=[&](std::uint64_t group,std::array<double,19>& values) {
        constexpr float limits[][2]={{0,8},{0,8},{0,4},{0,1},{-512,512},{-512,512},{-512,512},
            {0,64},{0,2},{0,64},{0,64},{-8,8},{-8,8},{-8,8},{0,16},{0,16},{0,16},{-16,16},{-32,32}};
        for (unsigned i=0;i<19u;++i) {
            const auto v=std::bit_cast<float>(u(group+16u+4u*i));
            const bool stage=layout.ordered_source && i>=7u && i<=10u;
            const float low=stage ? (i%2u ? 0x1p-4f : 0.f) : limits[i][0];
            const float high=stage ? 4.f : limits[i][1];
            if (!(low<=v && v<=high)) return false;
            values[i]=v;
        }
        return true;
    };
    auto chart=[&](std::uint64_t place,bool reflected) {
        const double scale=std::bit_cast<float>(u(place+528u));
        if (!(0x1p-20<=scale && scale<=512.0)) return false;
        double axes[3][3]{};
        for (unsigned i=0;i<3u;++i)
            for (unsigned j=0;j<3u;++j)
                axes[i][j]=double(std::bit_cast<float>(u(place+480u+16u*i+4u*j)))/scale;
        for (unsigned i=0;i<3u;++i) for (unsigned j=0;j<=i;++j) {
            double dot=0;
            for (unsigned axis=0;axis<3u;++axis) dot+=axes[i][axis]*axes[j][axis];
            if (std::abs(dot-double(i==j))>0x1p-10) return false;
        }
        double determinant=0;
        for (unsigned i=0;i<3u;++i) {
            const auto j=(i+1u)%3u,k=(i+2u)%3u;
            determinant+=axes[0][i]*(axes[1][j]*axes[2][k]-axes[1][k]*axes[2][j]);
        }
        return (determinant<0)==reflected;
    };
    if (s(60u) || s(68u) || s(108u) || s(116u) || !ValidFractureTables(tail.last(kFractureTableBytes)))
        return false;
    const auto shot_count=s(84u);
    if (!shot_count) return false;
    const auto duration=s(s(80u)+84ull*(shot_count-1u)+4u);
    if (!duration || duration==none) return false;
    const auto first=s(8u)-layout.ranks;
    const std::uint64_t groups=32u, placements=groups+kFractureGroupBytes*layout.groups;
    const auto ranks=placements+kFracturePlacementBytes*layout.placements;
    const auto releases=ranks+kFractureRankBytes*layout.ranks;
    const unsigned rank_work=layout.ordered_source?128u:96u;
    std::uint32_t nextPlacement=0, nextRank=0;
    std::uint64_t work=0;
    constexpr std::uint64_t work_limit=4u*1024u*1024u;
    if (512ull*layout.placements+std::uint64_t(rank_work)*layout.ranks>work_limit) return false;
    std::vector<QuadSweep> placement_bounds;
    std::vector<QuadLatticeRow> canonical;
    std::array<std::uint32_t,6> prior_shape{};

    for (std::uint32_t g=0;g<layout.groups;++g) {
        const auto group=groups+g*kFractureGroupBytes;
        const auto gp=u(group), count=u(group+4u), groupRank=nextRank;
        const auto ticks=u(group+12u),mode=u(group+92u);
        std::array<double,19> group_motion{};
        if (gp!=nextPlacement || !count || count>layout.placements-gp || !ticks ||
            ticks==none || !motion(group,group_motion) ||
            (layout.ordered_source ? (mode<1u || mode>2u || ticks!=duration || ticks>0x1000000u ||
                                       group_motion[1]<=0. || group_motion[0]+group_motion[1]>1.) : mode!=0u))
            return false;
        for (std::uint32_t p=gp;p<gp+count;++p) {
            const auto place=placements+p*kFracturePlacementBytes;
            const auto rank=u(place+4u), size=u(place+8u), bits=u(place+12u);
            const auto x=u(place+16u),y=u(place+20u),z=u(place+24u), sides=u(place+28u);
            const auto flags=u(place+32u), material=u(place+36u);
            if (u(place)!=g || rank!=nextRank || !size || size>layout.ranks-rank || bits>15u ||
                !(std::min)({x,y,z}) || (std::max)({x,y,z})>1023u || !sides ||
                ((bits&1u)? sides>63u : (sides>3u || y!=1u || flags)) ||
                (flags&~14u) || material>=s(16u) || u(place+40u)!=mode || u(place+44u) ||
                (layout.ordered_source && ((bits&3u) || sides!=mode || (mode==1u && !(bits&4u)) ||
                                           u(place+180u) || u(place+184u) || u(place+188u))) ||
                !finite(place+48u,place+552u,65536.0f) ||
                !chart(place,(bits&8u)!=0) || u(place+544u) || u(place+548u)) return false;
            const QuadLatticePoint dims{x,y,z};
            const unsigned kind=bits&1u;
            if (size!=QuadLatticeCount(kind,dims,sides)) return false;
            const std::array<std::uint32_t,6> shape{x,y,z,sides,bits&3u,mode};
            work+=512u+std::uint64_t(rank_work)*size;
            if (shape!=prior_shape) {
                work+=128ull*QuadLatticeCount(kind,dims,kind?63u:3u);
                if (work>work_limit) return false;
                if (mode==1u) OrderedMinMeshGrid(dims,canonical);
                else if (!QuadLattice().Ordered(kind,dims,sides,(bits&2u)!=0,canonical)) return false;
                prior_shape=shape;
            }
            if (work>work_limit) return false;
            std::array<double,126> controls{};
            for (unsigned i=0;i<controls.size();++i)
                controls[i]=std::bit_cast<float>(u(place+48u+4u*i));
            for (unsigned i=0;i<3u;++i)
                if (std::abs(controls[24u+i])>512 || controls[27u+i]<0 || controls[27u+i]>512 ||
                    std::abs(controls[30u+i])>64 || std::abs(controls[33u+i])>4 ||
                    std::abs(controls[121u+i])>512) return false;
            double release_advance=0.;
            if (layout.ordered_source) {
                for (std::uint32_t r=rank;r<rank+size;++r) {
                    const auto release=releases+kFractureReleaseBytes*r;
                    const auto enabled=u(release),offset_word=u(release+4u);
                    const auto offset=std::bit_cast<float>(offset_word);
                    if (enabled>1u || offset_word==0x80000000u || !(-8.f<=offset && offset<=(mode==1u?0.f:8.f)) ||
                        (!enabled && (mode!=1u || offset_word))) return false;
                    if (enabled) release_advance=(std::max)(release_advance,double(offset));
                }
            }
            QuadSweep sweep;
            if (!ProveQuadSweep(controls,group_motion,dims,kind!=0,duration,ticks,sweep,release_advance,layout.ordered_source)) return false;
            placement_bounds.push_back(sweep);
            struct Corner { std::uint32_t coordinate,rank,side,slot; };
            std::vector<Corner> corners;
            corners.reserve(std::size_t(size)*4u);
            for (std::uint32_t r=rank;r<rank+size;++r) {
                const auto row=ranks+r*kFractureRankBytes;
                const auto side=u(row+8u);
                const auto& expected=canonical[r-rank];
                if (u(row)!=p || u(row+4u)!=r-groupRank || side!=expected[0] || u(row+12u)) return false;
                for (unsigned i=0;i<4u;++i) {
                    const auto c=u(row+16u+4u*i);
                    if (c!=expected[i+1u]) return false;
                    corners.push_back({c,r,side,i});
                }
                const std::uint64_t object=s(28u)+140ull*(first+r);
                if (s(object)!=none || s(object+8u)!=material || s(object+72u)!=none) return false;
                for (unsigned q=48u;q<72u;q+=4u) if (s(object+q)) return false;
            }
            std::stable_sort(corners.begin(),corners.end(),[](const Corner& a,const Corner& b) {
                return a.side<b.side || (a.side==b.side && a.coordinate<b.coordinate);
            });
            for (std::size_t a=0,b=0;a<corners.size();a=b) {
                for (b=a+1u;b<corners.size() && corners[b].side==corners[a].side &&
                     corners[b].coordinate==corners[a].coordinate;++b) {}
                if (b-a>4u) return false;
                for (std::size_t i=a;i<b;++i) {
                    const auto row=ranks+kFractureRankBytes*corners[i].rank+32u+16u*corners[i].slot;
                    for (std::size_t j=0;j<4u;++j)
                        if (u(row+4u*j)!=(a+j<b ? corners[a+j].rank : none)) return false;
                }
            }
            nextRank+=size;
            ++nextPlacement;
        }
    }
    if (nextRank!=layout.ranks || nextPlacement!=layout.placements) return false;
    const auto nodes=s(20u),tree=s(40u);
    auto f=[&](std::uint64_t p){return std::bit_cast<float>(s(p));};
    for (std::uint32_t i=0;i<nodes;++i) {
        const auto at=tree+32ull*i;
        const auto end=s(at+12u),leaf=s(at+28u);
        if (leaf!=none) {
            if (leaf>=first) {
                if (leaf-first>=layout.ranks) return false;
                const auto& sweep=placement_bounds[u(ranks+kFractureRankBytes*(leaf-first))];
                for (unsigned axis=0;axis<3u;++axis) {
                    const auto low=f(at+4u*axis),high=f(at+16u+4u*axis);
                    if (!(low>=-512.0f && low<=sweep.low[axis] &&
                          high<=512.0f && high>=sweep.high[axis])) return false;
                }
            }
            continue;
        }
        if (i+1u>=end || end>nodes) return false;
        const auto split=s(at+44u);
        if (split<=i+1u || split>=end) return false;
        for (auto child:{i+1u,split}) for (unsigned axis=0;axis<12u;axis+=4u) {
            const auto row=tree+32ull*child+axis;
            if (!(f(row)>=f(at+axis) && f(row+16u)<=f(at+16u+axis))) return false;
        }
    }
    return true;
}
} // namespace nw::package::filmwire
