#pragma once

// The crease-aware grid adapts GenMesh and Mesh_ToMin at fr_public
// 8c8f82c2ae01133370e649bbc05916e7aceecadd under the license in mesh_half_edges.h.
#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <cstdint>
#include <limits>
#include <vector>

#include "mesh_half_edges.h"
#include "film_quad_sweep.h"

namespace nw::package::filmwire::radial {

inline constexpr std::uint32_t kNone = 0xffffffffu;
inline constexpr float kPi = std::bit_cast<float>(0x40490fdbu);
inline constexpr float kTau = std::bit_cast<float>(0x40c90fdbu);
inline constexpr float kHalfPi = kPi * .5f;
inline constexpr float kRingPhase = kTau * .125f;
inline constexpr float kRingRadius = std::bit_cast<float>(0x3f3504f3u);
// Angle, X, Y words. X and Y are rounded from binary64 sin(angle)*radius
// and -cos(angle)*radius. Admission consumes these fixed source words.
inline constexpr std::uint32_t kRingWords[4][3] = {
    {0x3f490fdbu, 0x3f000000u, 0xbeffffffu}, {0x4016cbe4u, 0x3f000000u, 0x3f000000u},
    {0x407b53d2u, 0xbf000001u, 0x3efffffdu}, {0x40afeddfu, 0xbf000001u, 0xbefffffdu},
};
static_assert([] {
    // The F32 radius is the unique nearest cell for sqrt(.5). Test its
    // exact binary64 midpoint squares without a library sqrt in this proof.
    constexpr double low = (kRingRadius + double(std::bit_cast<float>(0x3f3504f2u))) * .5;
    constexpr double high = (kRingRadius + double(std::bit_cast<float>(0x3f3504f4u))) * .5;
    if (!(low * low < .5 && high * high > .5)) return false;
    for (unsigned i = 0u; i < 4u; ++i) {
        const auto turn = static_cast<float>(double(i) * kTau);
        const auto angle = static_cast<float>(kRingPhase + double(turn) * .25);
        if (std::bit_cast<std::uint32_t>(angle) != kRingWords[i][0]) return false;
    }
    return true;
}());

// Every source arithmetic node has its own binary32 store.
inline float F(double value) {
    volatile float rounded = static_cast<float>(value);
    return rounded;
}

inline float Add(float a, float b) { return F(double(a) + b); }
inline float Sub(float a, float b) { return F(double(a) - b); }
inline float Mul(float a, float b) { return F(double(a) * b); }

inline std::uint32_t Word(float value) {
    return value == 0.f ? 0u : std::bit_cast<std::uint32_t>(value);
}

template<class T> using Triple = std::array<T, 3>;
using Point = Triple<float>;
using Matrix = std::array<float, 12>;

template<class T>
Triple<T> Sum(const Triple<T>& a, const Triple<T>& b) {
    return {Add(a[0], b[0]), Add(a[1], b[1]), Add(a[2], b[2])};
}

template<class T>
Triple<T> Difference(const Triple<T>& a, const Triple<T>& b) {
    return {Sub(a[0], b[0]), Sub(a[1], b[1]), Sub(a[2], b[2])};
}

template<class T>
Triple<T> Scale(const Triple<T>& value, T factor) {
    return {Mul(value[0], factor), Mul(value[1], factor), Mul(value[2], factor)};
}

template<class T>
T Dot(const Triple<T>& a, const Triple<T>& b) {
    return Add(Add(Mul(a[0], b[0]), Mul(a[1], b[1])), Mul(a[2], b[2]));
}

template<class T>
Triple<T> Cross(const Triple<T>& a, const Triple<T>& b) {
    return {Sub(Mul(a[1], b[2]), Mul(a[2], b[1])),
            Sub(Mul(a[2], b[0]), Mul(a[0], b[2])),
            Sub(Mul(a[0], b[1]), Mul(a[1], b[0]))};
}

inline bool Unit(Point& point, bool genmesh = false) {
    const auto squared = Dot(point, point);
    if (!(squared >= 0x1p-32f && std::isfinite(squared))) return false;
    double inverse = 1. / std::sqrt(double(squared));
    if (genmesh) inverse = F(inverse);
    for (auto& lane : point) lane = F(lane * inverse);
    return true;
}

template<class T>
T Polynomial(T value, T one, T cubic, T fifth, T seventh) {
    const auto square = Mul(value, value);
    const auto inner = Add(Mul(seventh, square), fifth);
    return Mul(Add(Mul(Add(Mul(inner, square), cubic), square), one), value);
}

inline constexpr float kCubic = -1.666585317e-1f;
inline constexpr float kFifth = 8.314273770e-3f;
inline constexpr float kSeventh = -1.854219680e-4f;
inline constexpr float kInverseTau = 1.f / kTau;

inline std::array<float, 2> SinCos(float angle) {
    const auto whole = int(Mul(angle, kInverseTau)) - int(angle < 0.f);
    const auto pivot = Sub(kPi, Sub(angle, Mul(float(whole), kTau)));
    const auto magnitude = std::abs(pivot);
    const auto reduced = (std::min)(magnitude, Sub(kPi, magnitude));
    const auto complement = Sub(kHalfPi, reduced);
    const auto sine = std::signbit(pivot) ? -reduced : reduced;
    const auto cosine = magnitude < kHalfPi ? -complement : complement;
    return {Polynomial(sine, 1.f, kCubic, kFifth, kSeventh),
            Polynomial(cosine, 1.f, kCubic, kFifth, kSeventh)};
}

inline Matrix Srt(const std::array<float, 9>& srts) {
    auto axes = std::array<Point, 3>{{{1.f, 0.f, 0.f}, {0.f, 1.f, 0.f}, {0.f, 0.f, 1.f}}};
    if ((std::max)({std::abs(srts[3]), std::abs(srts[4]), std::abs(srts[5])}) >= 1.e-6f) {
        const auto [sa, ca] = SinCos(Mul(srts[3], kTau));
        const auto [sb, cb] = SinCos(Mul(srts[4], kTau));
        const auto [sc, cc] = SinCos(Mul(srts[5], kTau));
        axes = {{{Mul(cb, cc), Mul(cb, sc), -sb},
                 {Add(-Mul(ca, sc), Mul(Mul(sa, sb), cc)),
                  Add(Mul(ca, cc), Mul(Mul(sa, sb), sc)), Mul(sa, cb)},
                 {Add(Mul(sa, sc), Mul(Mul(ca, sb), cc)),
                  Add(-Mul(sa, cc), Mul(Mul(ca, sb), sc)), Mul(ca, cb)}}};
    }
    Matrix result{};
    for (unsigned row = 0; row < 3u; ++row) {
        for (unsigned col = 0; col < 3u; ++col) {
            result[4u * row + col] = Mul(axes[col][row], srts[col]);
        }
        result[4u * row + 3u] = srts[6u + row];
    }
    return result;
}

inline Point Transform(const Matrix& matrix, const Point& point) {
    Point result{};
    for (unsigned row = 0; row < 3u; ++row) {
        const auto offset = 4u * row;
        result[row] = Add(Dot(Point{matrix[offset], matrix[offset + 1u], matrix[offset + 2u]}, point),
                          matrix[offset + 3u]);
    }
    return result;
}

struct Rank {
    std::uint32_t source;
    std::array<std::uint32_t, 4> corners;
};

struct Bind {
    std::uint32_t raw, first;
    Point point;
    std::array<float, 2> uv;
    Point fan{};
    std::array<std::uint32_t, 4> adjacent{kNone, kNone, kNone, kNone};
    unsigned degree = 0;
};

struct BindGrid {
    std::vector<Rank> ranks;
    std::vector<Bind> binds;
};

struct GridVertex {
    Point point{};
    std::array<float, 2> uv{}, lattice{};
    float normal_y = 0.f;
};

inline GridVertex Lerp(const GridVertex& a, const GridVertex& b, float t) {
    auto lane = [t](float x, float y) { return Add(x, Mul(Sub(y, x), t)); };
    return {{lane(a.point[0], b.point[0]), lane(a.point[1], b.point[1]), lane(a.point[2], b.point[2])},
            {lane(a.uv[0], b.uv[0]), lane(a.uv[1], b.uv[1])},
            {lane(a.lattice[0], b.lattice[0]), lane(a.lattice[1], b.lattice[1])},
            lane(a.normal_y, b.normal_y)};
}

class SourceGrid : mesh::HalfEdges {
public:
    SourceGrid(unsigned x, unsigned z) : HalfEdges(4), x_(x), z_(z),
        vertex_limit_(2u * (x + 1u) * (z + 1u)), edge_limit_(8u * x * z) {
        for (auto* values : {&vertex, &next, &previous, &face}) values->reserve(edge_limit_);
        anchor.reserve(2u * x * z);
        parent.reserve(vertex_limit_);
        attributes_.reserve(vertex_limit_);
        creases_.reserve(edge_limit_ / 2u);
        selected_.reserve(edge_limit_ / 2u);
        creases_.resize(4u);
        selected_.resize(4u);
    }

    bool Build(const Matrix& position, const Matrix& texture, BindGrid& output) {
        if (!Start() || !SplitGrid()) return false;
        output.ranks.reserve(x_ * z_);
        output.binds.reserve(vertex_limit_ / 2u);
        std::vector<bool> used(attributes_.size());
        for (std::uint32_t f = 0; f < anchor.size(); ++f) {
            std::array<std::uint32_t, 4> corners{};
            if (!ReadFace(f, corners)) return false;
            const auto sign = attributes_[corners[0]].normal_y < 0.f;
            for (const auto raw : corners) {
                const auto y = attributes_[raw].normal_y;
                if (!(std::abs(y) > 0x1p-23f) || (y < 0.f) != sign) return false;
            }
            if (!sign) continue;
            const auto a = attributes_[parent[corners[0]]].point;
            const auto b = attributes_[parent[corners[1]]].point;
            const auto c = attributes_[parent[corners[2]]].point;
            if (!(Cross(Difference(b, a), Difference(c, a))[1] < 0.f)) return false;
            output.ranks.push_back({f, corners});
            for (auto v : corners) used[v] = true;
        }
        if (output.ranks.size() != x_ * z_) return false;
        return Compact(used, position, texture, output);
    }

private:
    struct Cycle {
        std::array<std::uint32_t, 8> edges{};
        unsigned size = 0u;
    };

    bool ReadCycle(std::uint32_t start, Cycle& result) const {
        auto edge = start;
        for (; result.size < result.edges.size();) {
            const auto end = result.edges.begin() + result.size;
            if (edge >= vertex.size() || std::find(result.edges.begin(), end, edge) != end) return false;
            result.edges[result.size++] = edge;
            edge = NextVertex(edge);
            if (edge == start) return true;
        }
        return false;
    }

    bool ReadFace(std::uint32_t f, std::array<std::uint32_t, 4>& corners) const {
        auto edge = anchor[f];
        for (unsigned i = 0; i < corners.size(); ++i) {
            if (edge >= vertex.size() || face[edge] != f || vertex[edge] >= attributes_.size()) return false;
            if (edge == anchor[f] && i) return false;
            corners[i] = vertex[edge];
            edge = next[edge];
        }
        return edge == anchor[f];
    }

    std::uint32_t Alias(std::uint32_t raw) {
        if (attributes_.size() == vertex_limit_) return kNone;
        const auto copy = attributes_[raw];
        attributes_.push_back(copy);
        return NewAlias(raw);
    }

    bool CreaseRing() {
        for (std::uint32_t edge = 0; edge < 8u; ++edge) {
            if (face[edge] != 0u || face[edge ^ 1u] == 0u) continue;
            for (auto side : {edge, edge ^ 1u}) {
                Cycle cycle;
                if (!ReadCycle(side, cycle)) return false;
                const auto end = cycle.edges.begin() + cycle.size;
                if (std::none_of(cycle.edges.begin(), end, [&](auto h) { return creases_[h / 2u]; })) continue;
                const auto raw = Alias(vertex[side]);
                if (raw == kNone) return false;
                for (auto step = cycle.edges.begin(); step != end; ++step) {
                    vertex[*step] = raw;
                    if (creases_[NextVertex(*step) / 2u]) break;
                }
            }
            creases_[edge / 2u] = true;
        }
        return true;
    }

    bool Start() {
        const auto matrix = Srt({1.f, 1.f, 1.f, .25f, 0.f, 0.f, 0.f, 0.f, 0.f});
        const float x = float(x_), z = float(z_);
        const std::array<float, 2> sites[] = {{x, 0.f}, {x, z}, {0.f, z}, {0.f, 0.f}};
        for (unsigned i = 0; i < 4u; ++i) {
            const auto a = std::bit_cast<float>(kRingWords[i][1]);
            const auto b = std::bit_cast<float>(kRingWords[i][2]);
            attributes_.push_back({Transform(matrix, {a, b, 0.f}), {Add(a, .5f), Add(-b, .5f)}, sites[i]});
        }
        if (!CreaseRing()) return false;
        for (unsigned f = 0; f < 2u; ++f) {
            std::array<std::uint32_t, 4> corners{};
            if (!ReadFace(f, corners)) return false;
            for (unsigned i = 0; i < 4u; ++i) {
                auto& v = attributes_[corners[i]];
                const auto following = Difference(attributes_[corners[(i + 1u) % 4u]].point, v.point);
                const auto previous_point = Difference(attributes_[corners[(i + 3u) % 4u]].point, v.point);
                const auto denominator = Mul(Dot(following, following), Dot(previous_point, previous_point));
                if (!(denominator > 0.f)) return false;
                auto normal = Scale(Cross(following, previous_point), F(1. / denominator));
                if (!Unit(normal, true) || !(std::abs(normal[1]) > 0x1p-23f)) return false;
                v.normal_y = normal[1];
                if (normal[1] < 0.f) v.uv[0] = Sub(1.f, v.uv[0]);
            }
        }
        return true;
    }

    bool FixCycle(std::uint32_t start) {
        Cycle cycle;
        if (!ReadCycle(start, cycle)) return false;
        const auto first = vertex[start];
        auto raw = first;
        parent[raw] = first;
        for (unsigned i = 0; i < cycle.size; ++i) {
            const auto h = cycle.edges[i];
            vertex[h] = raw;
            const auto following = NextVertex(h);
            if (creases_[following / 2u]) {
                const auto alias = vertex[following];
                if (alias != raw && alias != first) parent[alias] = first;
                raw = alias;
            }
        }
        return true;
    }

    bool BridgeCrease(std::uint32_t a, std::uint32_t d, std::uint32_t raw,
                      std::array<std::uint32_t, 2>& destination) {
        a ^= 1u;
        auto p0 = previous[d], n1 = next[a];
        const auto old = vertex[n1];
        if (parent[old] != parent[vertex[d]] || vertex.size() + 2u > edge_limit_) return false;
        const auto h = static_cast<std::uint32_t>(vertex.size());
        auto crease = kNone;
        if (n1 == d) {
            p0 = h + 1u;
            n1 = h;
        } else {
            auto step = n1;
            for (unsigned visits = 0; step != d; ++visits) {
                if (visits == 8u || (visits && step == n1)) return false;
                if (creases_[step / 2u]) crease = step;
                step = next[step ^ 1u];
            }
        }
        Push({raw, old}, {d, n1}, {p0, a}, {face[d], face[a]});
        creases_.push_back(crease != kNone);
        const bool selected = selected_[a / 2u];
        selected_.push_back(selected);
        previous[d] = next[p0] = h;
        previous[n1] = next[a] = h + 1u;
        if (crease != kNone) {
            const auto copy = Alias(vertex[next[crease ^ 1u] ^ 1u]);
            if (copy == kNone) return false;
            vertex[crease] = copy;
        }
        if (!FixCycle(h) || !FixCycle(h + 1u)) return false;
        destination = {vertex[h], vertex[n1]};
        return true;
    }

    bool MultiSplit(std::uint32_t edge, unsigned segments) {
        const std::array<GridVertex, 4> endpoints{
            attributes_[vertex[edge]], attributes_[vertex[next[edge]]],
            attributes_[vertex[next[edge ^ 1u]]], attributes_[vertex[edge ^ 1u]]
        };
        selected_[edge / 2u] = true;
        for (unsigned i = 1u; i < segments; ++i) {
            if (attributes_.size() == vertex_limit_) return false;
            const auto t = F(double(i) / segments);
            attributes_.emplace_back();
            const auto raw = NewVertex();
            std::array<std::uint32_t, 2> destinations{};
            if (!BridgeCrease(NextVertex(edge ^ 1u), next[edge], raw, destinations)) return false;
            for (unsigned side = 0; side < 2u; ++side) {
                attributes_[destinations[side]] = Lerp(endpoints[2u * side], endpoints[2u * side + 1u], t);
            }
            edge = next[edge];
            selected_[edge / 2u] = true;
        }
        return true;
    }

    std::uint32_t Skip(std::uint32_t edge, int offset) const {
        for (; offset > 0; --offset) edge = next[edge];
        for (; offset < 0; ++offset) edge = previous[edge];
        return edge;
    }

    bool SplitQuad(std::uint32_t edge, unsigned segments, int first, int along) {
        const auto opposite = Skip(edge, first);
        for (const auto part : {opposite, Skip(opposite, 2)}) {
            if (!selected_[part / 2u] && !MultiSplit(part, segments)) return false;
        }
        for (unsigned i = 1u; i < segments; ++i) {
            const auto corner = Skip(edge, along + 1);
            const auto other = Skip(corner, -3);
            // HalfEdges::Split walks the new face only. Bound it to the
            // selected four-edge cut even while the remaining face is long.
            if (vertex.size() + 2u > edge_limit_ || anchor.size() == 2u * x_ * z_ ||
                other == corner || Skip(other, 3) != corner || Skip(other, 1) == other ||
                Skip(other, 2) == other) return false;
            const bool selected = selected_[corner / 2u];
            Split(corner, other);
            if (!valid) return false;
            creases_.push_back(false);
            selected_.push_back(selected);
            edge = Skip(corner, -along);
        }
        return true;
    }

    bool SplitGrid() {
        if (!SplitQuad(anchor[0], z_, 0, 0) || !SplitQuad(anchor[1], z_, 0, 2)) return false;
        std::fill(selected_.begin(), selected_.end(), false);
        if (anchor.size() != 2u * z_) return false;
        for (unsigned i = 0; i < 2u * z_; ++i) {
            if (!SplitQuad(anchor[i], x_, -1, 1)) return false;
        }
        return anchor.size() == 2u * x_ * z_;
    }

    bool Compact(const std::vector<bool>& used, const Matrix& position, const Matrix& texture,
                 BindGrid& output) const {
        std::vector<std::uint32_t> compact(attributes_.size(), kNone);
        std::vector<bool> sites(vertex_limit_ / 2u), cells(x_ * z_);
        std::vector<std::array<unsigned, 2>> lattice;
        lattice.reserve(vertex_limit_ / 2u);
        for (std::uint32_t i = 0; i < used.size(); ++i) {
            if (!used[i]) continue;
            const auto& vertex_data = attributes_[i];
            const auto [x, z] = vertex_data.lattice;
            const auto sx = std::round(x), sz = std::round(z);
            if (!(sx >= 0.f && sx <= float(x_) && sz >= 0.f && sz <= float(z_) &&
                  std::abs(x - sx) <= 0x1p-16f && std::abs(z - sz) <= 0x1p-16f)) return false;
            const auto ix = unsigned(sx), iz = unsigned(sz);
            const auto site = iz * (x_ + 1u) + ix;
            if (sites[site]) return false;
            sites[site] = true;
            lattice.push_back({ix, iz});
            const auto alias = parent[i];
            const auto point = Transform(position, attributes_[alias].point);
            const auto uv = Transform(texture, {vertex_data.uv[0], vertex_data.uv[1], 0.f});
            compact[i] = static_cast<std::uint32_t>(output.binds.size());
            output.binds.push_back({i, alias, point, {uv[0], uv[1]}});
        }
        if (output.binds.size() != sites.size()) return false;
        const auto y = output.binds.front().point[1];
        for (std::uint32_t i = 0; i < output.ranks.size(); ++i) {
            auto& corners = output.ranks[i].corners;
            unsigned xmin = x_, xmax = 0u, zmin = z_, zmax = 0u;
            for (auto& corner : corners) {
                corner = compact[corner];
                const auto [x, z] = lattice[corner];
                xmin = (std::min)(xmin, x);
                xmax = (std::max)(xmax, x);
                zmin = (std::min)(zmin, z);
                zmax = (std::max)(zmax, z);
            }
            auto check = corners;
            std::sort(check.begin(), check.end());
            if (std::adjacent_find(check.begin(), check.end()) != check.end() ||
                xmax != xmin + 1u || zmax != zmin + 1u || cells[zmin * x_ + xmin]) return false;
            cells[zmin * x_ + xmin] = true;
            const auto a = output.binds[corners[0]].point;
            auto normal = Cross(Difference(output.binds[corners[1]].point, a),
                                Difference(output.binds[corners[2]].point, a));
            if (!(normal[1] > 0.f && Unit(normal))) return false;
            for (auto corner : corners) {
                auto& bind = output.binds[corner];
                if (bind.degree == 4u || bind.point[1] != y) return false;
                bind.adjacent[bind.degree++] = i;
                bind.fan = Sum(bind.fan, normal);
            }
        }
        for (auto& bind : output.binds) {
            if (!bind.degree || !Unit(bind.fan) || bind.fan[0] != 0.f || bind.fan[2] != 0.f ||
                !(std::abs(bind.fan[1] - 1.f) <= 0x1p-18f)) return false;
        }
        return true;
    }

    unsigned x_, z_, vertex_limit_, edge_limit_;
    std::vector<GridVertex> attributes_;
    std::vector<bool> creases_, selected_;
};

struct Interval {
    double low = 0., high = 0.;
};

inline Interval Exact(double value) { return {value, value}; }
inline double Down(double value) { return std::nextafter(value, -std::numeric_limits<double>::infinity()); }
inline double Up(double value) { return std::nextafter(value, std::numeric_limits<double>::infinity()); }
inline Interval Add64(Interval a, Interval b) { return {Down(a.low + b.low), Up(a.high + b.high)}; }
inline Interval Sub64(Interval a, Interval b) { return {Down(a.low - b.high), Up(a.high - b.low)}; }

inline Interval Mul64(Interval a, Interval b) {
    const auto [low, high] = std::minmax({a.low * b.low, a.low * b.high, a.high * b.low, a.high * b.high});
    return {Down(low), Up(high)};
}

// The caller has proved a strictly positive denominator.
inline Interval Divide64(Interval a, Interval b) {
    return Mul64(a, {Down(1. / b.high), Up(1. / b.low)});
}

inline Interval Abs(Interval input) {
    return {input.low <= 0. && input.high >= 0. ? 0. : (std::min)(std::abs(input.low), std::abs(input.high)),
            (std::max)(std::abs(input.low), std::abs(input.high))};
}

inline Interval Square64(Interval input) {
    const auto magnitude = Abs(input);
    return {Down(magnitude.low * magnitude.low), Up(magnitude.high * magnitude.high)};
}

inline Interval RoundGpu(Interval interval) {
    auto low = double(F(interval.low)), high = double(F(interval.high));
    constexpr auto normal = double((std::numeric_limits<float>::min)());
    if (high > -normal && high < 0.) high = 0.;
    if (low < normal && low > 0.) low = 0.;
    return {low, high};
}

inline Interval Add(Interval a, Interval b) { return RoundGpu(Add64(a, b)); }
inline Interval Sub(Interval a, Interval b) { return RoundGpu(Sub64(a, b)); }
inline Interval Mul(Interval a, Interval b) { return RoundGpu(Mul64(a, b)); }

using GpuPoint = Triple<Interval>;

inline GpuPoint Gpu(const Point& point) {
    return {RoundGpu(Exact(point[0])), RoundGpu(Exact(point[1])), RoundGpu(Exact(point[2]))};
}

inline bool Unit(GpuPoint& point) {
    const auto squared = Add(Add(RoundGpu(Square64(point[0])), RoundGpu(Square64(point[1]))),
                             RoundGpu(Square64(point[2])));
    if (!(squared.low >= 0x1p-32 && std::isfinite(squared.high))) return false;
    const auto inverse = RoundGpu({
        Down((1. - 0x1p-21) / Up(std::sqrt(squared.high))),
        Up((1. + 0x1p-21) / Down(std::sqrt(squared.low))),
    });
    for (auto& lane : point) lane = Mul(lane, inverse);
    return true;
}

inline Interval LogFromAtanh(Interval ratio) {
    const auto square = Square64(ratio);
    auto term = ratio;
    Interval sum{};
    for (unsigned i = 0u; i < 16u; ++i) {
        sum = Add64(sum, Divide64(term, Exact(double(2u * i + 1u))));
        term = Mul64(term, square);
    }
    const auto body = Mul64(Exact(2.), sum);
    // 2*(1/3)^33 / (33*(1-1/9)) < 2^-56 for either logarithm.
    return {Down(body.low - 0x1p-56), Up(body.high + 0x1p-56)};
}

inline bool ValidOffset(const Point& pivot, const Point& center, float power, float distance, float offset) {
    const auto difference = Difference(pivot, center);
    const auto q = Dot(difference, difference);
    if (!(q >= 0x1p-12f && q <= 0x1p16f && offset >= -8.f && offset < 0.f)) return false;
    int exponent = 0;
    const auto mantissa = 2. * std::frexp(double(q), &exponent);
    static const auto log_two = LogFromAtanh(Divide64(Exact(1.), Exact(3.)));
    const auto ratio = Divide64(Sub64(Exact(mantissa), Exact(1.)), Add64(Exact(mantissa), Exact(1.)));
    const auto logarithm = Add64(LogFromAtanh(ratio), Mul64(Exact(exponent - 1), log_two));
    const auto argument = Mul64(Mul64(Exact(power), logarithm), Exact(1. / 16.));
    if (!(Abs(argument).high < .7)) return false;

    auto term = Exact(1.);
    auto exponential = term;
    for (unsigned degree = 1u; degree <= 18u; ++degree) {
        term = Divide64(Mul64(term, argument), Exact(double(degree)));
        exponential = Add64(exponential, term);
    }
    // The exponential remainder 3*.7^19/19! is below 2^-64.
    exponential = Add64(exponential, {-0x1p-64, 0x1p-64});
    for (unsigned i = 0; i < 4u; ++i) exponential = Square64(exponential);
    const auto release = Mul64(Exact(-double(distance)), exponential);
    constexpr auto infinity = std::numeric_limits<float>::infinity();
    const auto previous = double(std::nextafter(offset, -infinity));
    const auto next = double(std::nextafter(offset, infinity));
    // Adjacent binary32 midpoint sums are exact in binary64 here.
    return release.low > .5 * (previous + offset) && release.high < .5 * (next + offset);
}

inline bool ProveAngleReduction() {
    constexpr double limit = 1.571;
    // Max configured rate and admitted elapsed leave room for both F32
    // products before the angle reduction. The bound also covers FTZ.
    static_assert(2. * kTau * 2.252 * (1. + 0x1p-22) < 29.);
    static_assert((1.01 * 1.01 * 1.01 + 1.01 * 1.01) * (1. + 0x1p-20) < 2.0625);
    const auto in_polynomial_domain = [](Interval input) { return Abs(input).high <= limit; };
    for (bool negative : {false, true}) {
        for (int truncation = 0; truncation <= 4; ++truncation) {
            // Angle*inverseTau has magnitude <5. Widen each closed truncation
            // bin before inversion to include the first F32 rounding and FTZ.
            auto scaled = Interval{double(truncation) - 0x1p-19, double(truncation + 1) + 0x1p-19};
            if (negative) scaled = {-scaled.high, -scaled.low};
            auto angle = Divide64(scaled, Exact(kInverseTau));
            angle.low = (std::max)(angle.low, negative ? -29. : 0.);
            angle.high = (std::min)(angle.high, negative ? 0. : 29.);
            if (angle.low > angle.high) continue;
            const auto whole = negative ? -truncation - 1 : truncation;
            const auto pivot = Sub(Exact(kPi), Sub(angle, Mul(Exact(whole), Exact(kTau))));
            const auto magnitude = Abs(pivot);
            // PI/2 is exact. On either side, round-to-nearest preserves
            // which input is smaller in min(magnitude, PI-magnitude).
            if (magnitude.low <= kHalfPi) {
                const auto reduced = Interval{magnitude.low, (std::min)(magnitude.high, double(kHalfPi))};
                if (!in_polynomial_domain(reduced) || !in_polynomial_domain(Sub(Exact(kHalfPi), reduced))) return false;
            }
            if (magnitude.high >= kHalfPi) {
                const auto side = Interval{(std::max)(magnitude.low, double(kHalfPi)), magnitude.high};
                const auto reduced = Sub(Exact(kPi), side);
                if (!in_polynomial_domain(reduced) || !in_polynomial_domain(Sub(Exact(kHalfPi), reduced))) return false;
            }
        }
    }
    // Oddness and the lane sign XOR preserve the absolute bound.
    constexpr unsigned pieces = 2048u;
    for (unsigned i = 0; i < pieces; ++i) {
        const auto lane = Interval{Down(limit * i / pieces), Up(limit * (i + 1u) / pieces)};
        const auto value = Polynomial(lane, Exact(1.), Exact(kCubic), Exact(kFifth), Exact(kSeventh));
        if (!(Abs(value).high <= 1.01)) return false;
    }
    return true;
}

template<class T>
Triple<T> Pivot(const std::array<Triple<T>, 4>& points, T quarter) {
    Triple<T> pivot{};
    for (const auto& point : points) pivot = Sum(pivot, point);
    return Scale(pivot, quarter);
}

template<class T>
Triple<T> Back(const Triple<T>& point, const Triple<T>& pivot, const Triple<T>& fan,
               T size, T negative_extrusion) {
    return Sum(Sum(Scale(Difference(point, pivot), size), pivot), Scale(fan, negative_extrusion));
}

template<class T>
Triple<T> FaceCross(const std::array<Triple<T>, 8>& points, const std::array<unsigned, 4>& face) {
    return Cross(Difference(points[face[1]], points[face[0]]),
                 Difference(points[face[2]], points[face[0]]));
}

inline bool ProveNormals(const std::array<Point, 8>& points, const std::array<GpuPoint, 8>& gpu) {
    std::array<Point, 24> fan{};
    std::array<GpuPoint, 24> gpu_fan{};
    auto accumulate = [&](const std::array<unsigned, 4>& polygon,
                          const std::array<unsigned, 4>& destinations, unsigned count, int winding) {
        auto scalar = FaceCross(points, polygon);
        auto interval = FaceCross(gpu, polygon);
        if ((winding > 0 && !(interval[1].low > 0.)) ||
            (winding < 0 && !(interval[1].high < 0.)) ||
            !Unit(scalar) || !Unit(interval)) return false;
        for (unsigned i = 0; i < count; ++i) {
            const auto index = destinations[i];
            fan[index] = Sum(fan[index], scalar);
            gpu_fan[index] = Sum(gpu_fan[index], interval);
        }
        return true;
    };
    constexpr std::array<unsigned, 4> cap[] = {
        {0u, 1u, 2u, 0u}, {6u, 5u, 4u, 0u}, {0u, 2u, 3u, 0u}, {7u, 6u, 4u, 0u},
    };
    for (unsigned i = 0; i < 4u; ++i) {
        if (!accumulate(cap[i], cap[i], 3u, i % 2u ? -1 : 1)) return false;
    }
    for (unsigned i = 0; i < 4u; ++i) {
        const auto j = (i + 1u) % 4u, out = 8u + 4u * i;
        if (!accumulate({4u + i, 4u + j, j, i}, {out, out + 1u, out + 2u, out + 3u}, 4u, 0)) return false;
        const std::array<unsigned, 4> second_triangle{4u + i, j, i, 0u};
        auto second = FaceCross(gpu, second_triangle);
        if (!Unit(second)) return false;
    }
    for (unsigned i = 0; i < fan.size(); ++i) {
        if (!Unit(fan[i]) || !Unit(gpu_fan[i])) return false;
        for (unsigned axis = 0u; axis < 3u; ++axis) {
            const auto error = Sub64(gpu_fan[i][axis], Exact(fan[i][axis]));
            if (!(Abs(error).high <= 0x1p-10)) return false;
        }
    }
    return true;
}

struct Motion {
    Point center{}, rates{};
    float scale = 0.f, bias = 0.f, distance = 0.f, power = 0.f;
    float speed = 0.f, gravity = 0.f, extrusion = 0.f, shrink = 0.f;
};

inline double L1(const Point& a, const Point& b) {
    auto sum = 0.;
    for (unsigned axis = 0; axis < 3u; ++axis) {
        sum = Up(sum + Abs(Sub64(Exact(a[axis]), Exact(b[axis]))).high);
    }
    return sum;
}

inline bool ProveSweep(const std::array<const Bind*, 4>& corners, const Motion& motion,
                       float offset, const std::array<double, 12>& chart, QuadSweep& sweep) {
    static const bool angle_proved = ProveAngleReduction();
    if (!angle_proved) return false;

    std::array<Point, 4> fronts{};
    std::array<GpuPoint, 4> gpu_fronts{};
    for (unsigned i = 0u; i < 4u; ++i) {
        fronts[i] = corners[i]->point;
        gpu_fronts[i] = Gpu(fronts[i]);
        for (unsigned j = 0u; j < i; ++j) {
            if (L1(fronts[i], fronts[j]) > 32.) return false;
        }
    }
    const auto pivot = Pivot(fronts, .25f);
    if (!ValidOffset(pivot, motion.center, motion.power, motion.distance, offset)) return false;
    const auto gpu_pivot = Pivot(gpu_fronts, Exact(.25));
    std::array<Point, 8> points{};
    std::array<GpuPoint, 8> gpu{};
    for (unsigned i = 0u; i < 4u; ++i) {
        points[i] = fronts[i];
        gpu[i] = gpu_fronts[i];
        points[i + 4u] = Back(fronts[i], pivot, corners[i]->fan, Sub(1.f, motion.shrink), -motion.extrusion);
        gpu[i + 4u] = Back(gpu_fronts[i], gpu_pivot, Gpu(corners[i]->fan),
                           Sub(Exact(1.), Exact(motion.shrink)), Exact(-double(motion.extrusion)));
    }
    for (const auto& point : gpu) {
        for (auto component : point) if (!(Abs(component).high <= 64.)) return false;
    }
    if (!ProveNormals(points, gpu)) return false;

    const auto endpoint = (std::max)(0., double(Add(motion.scale, motion.bias)));
    const auto time = Up((std::max)(0., Up(endpoint + offset)) + 0x1p-10);
    const auto rate = (std::max)({std::abs(motion.rates[0]), std::abs(motion.rates[1]), std::abs(motion.rates[2])});
    const auto gravity = Mul64(Exact(motion.gravity), Square64({0., time}));
    if (!(time <= 2.252 && Up(Up(rate * time) * 1.001) <= 50. && Abs(gravity).high <= 488.)) return false;
    auto span = 0.;
    for (const auto& point : points) span = (std::max)(span, L1(point, pivot));
    const auto radius = Up(Up(Up(motion.speed * time) + Up(2.0625 * span)) + 0x1p-6);
    QuadSweep local;
    for (unsigned axis = 0; axis < 3u; ++axis) {
        local.low[axis] = Down(pivot[axis] - radius);
        local.high[axis] = Up(pivot[axis] + radius);
        if (!(radius >= 0. && local.low[axis] <= local.high[axis])) return false;
    }
    local.low[1] = Down(local.low[1] + (std::min)(0., gravity.low));
    local.high[1] = Up(local.high[1] + (std::max)(0., gravity.high));
    sweep = EncloseQuadAffine(chart, local, 0x1p-6);
    for (unsigned axis = 0; axis < 3u; ++axis) {
        if (!(sweep.low[axis] >= -512. && sweep.high[axis] <= 512.)) return false;
    }
    return true;
}

} // namespace nw::package::filmwire::radial
