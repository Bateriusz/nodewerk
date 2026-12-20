#ifndef NODEWERK_NWP_RETAINED_V12_GEOMETRY_TABLES_H
#define NODEWERK_NWP_RETAINED_V12_GEOMETRY_TABLES_H

#include <array>
#include <bit>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <span>
#include <vector>

namespace nw::package::rgt1 {

// Freestanding structural validation. The caller must pass these fields
// from a separately admitted draw owner, typed RPG1 parameter and evaluator.
// This validator neither admits an NWP package nor authenticates its DXIL.
struct PartAuthority {
    std::uint32_t primitive, control_a, control_b;
    std::span<const std::uint8_t> face_arities;
    std::span<const std::uint8_t> welded_valences;
};

struct Authority {
    std::uint32_t draw_owner, geometry_ordinal, recipe_resource;
    std::array<std::uint8_t, 32> recipe_sha256; // SHA256 of RPG1 with owner word zeroed
    std::span<const PartAuthority> parts;
};

enum class Error {
    None, ByteLimit, Header, Owner, Primitive, Directory, Domain, Fan
};

inline constexpr std::size_t kMaxParts = 64;
inline constexpr std::size_t kMaxTriangles = 16384;
inline constexpr std::size_t kHeaderWords = 16;
inline constexpr std::size_t kPartWords = 32;
inline constexpr std::size_t kMaxBytes = 4 * (112 * kMaxTriangles + kHeaderWords + kPartWords * kMaxParts);

namespace detail {
enum Section : std::size_t {
    Ring, Latitude, Longitude, Upper, Lower, Box, Uv0, Span, Vertex, Mask, Edge, Corner, Face, Sections
};
inline constexpr std::array<std::size_t, Sections> widths{2, 2, 2, 1, 1, 3, 3, 2, 1, 1, 2, 4, 1};

struct ReadWords {
    std::span<const std::uint8_t> bytes;

    std::uint32_t operator()(std::size_t at) const noexcept {
        const auto* p = bytes.data() + at * 4;
        return std::uint32_t(p[0]) | (std::uint32_t(p[1]) << 8) |
               (std::uint32_t(p[2]) << 16) | (std::uint32_t(p[3]) << 24);
    }
};

struct SectionRange {
    std::size_t start, count;
};
using Directory = std::array<SectionRange, Sections>;

struct Shape {
    std::uint32_t points = 0, triangles = 0, cap = 0;
    std::array<std::size_t, Uv0> primitive_counts{};
};

inline bool ShapeFor(const PartAuthority& p, Shape& s) noexcept {
    const auto a = p.control_a, b = p.control_b;
    switch (p.primitive) {
    case 0: // capped cylinder
        if (a < 3 || a > 32 || b > 1) return false;
        s.cap = a;
        s.points = 2 * a + (a == 3 ? 0u : 2u);
        s.triangles = a == 3 ? 8u : 4 * a;
        s.primitive_counts[Ring] = a;
        return p.face_arities.size() == a + 2;
    case 1: // closed torus; scalar radius/phase controls are not table fields
        if (a < 3 || a > 64 || b < 3 || b > 1024u / a) return false;
        s.points = a * b;
        s.triangles = 2 * s.points;
        return p.face_arities.size() == s.points;
    case 2: // unit box
        if (a > 15 || b) return false;
        s.points = 8; s.triangles = 12;
        s.primitive_counts[Box] = 8;
        return p.face_arities.size() == 6;
    case 4: // capped sphere
        if (a < 8 || a > 32 || b < 4 || b > 24) return false;
        s.cap = a;
        s.points = a * (b + 1) + 2;
        s.triangles = 2 * (s.points - 2);
        s.primitive_counts[Latitude] = b + 1;
        s.primitive_counts[Longitude] = a;
        s.primitive_counts[Upper] = a;
        s.primitive_counts[Lower] = a;
        return p.face_arities.size() == a * (b + 2);
    default: // shell / stencil and unknown kinds never choose RGT1
        return false;
    }
}

inline bool BoundedFloat(std::uint32_t word, float limit) noexcept {
    static_assert(sizeof(float) == 4 && std::numeric_limits<float>::is_iec559);
    const auto value = std::bit_cast<float>(word);
    return std::isfinite(value) && std::abs(value) <= limit;
}

inline Error CheckPart(const ReadWords& w, const PartAuthority& part,
                       const Shape& s, const Directory& d) {
    const auto get = [&](Section k, std::size_t row, std::size_t column = 0) {
        return w(d[k].start + widths[k] * row + column);
    };
    if (part.welded_valences.size() != s.points) return Error::Primitive;
    for (std::size_t vertex = 0; vertex < s.points; ++vertex) {
        const auto limit = (s.cap && (part.primitive == 4 || s.cap > 3) &&
                            vertex >= s.points - 2) ? s.cap : 8u;
        if (!part.welded_valences[vertex] || part.welded_valences[vertex] > limit)
            return Error::Primitive;
    }
    for (std::size_t section = 0; section < Uv0; ++section) {
        if (d[section].count != s.primitive_counts[section]) return Error::Domain;
        if (section == Upper || section == Lower) {
            for (std::size_t i = 0; i < d[section].count; ++i)
                if (w(d[section].start + i) >= s.points - 2) return Error::Domain;
        } else {
            for (std::size_t i = 0; i < d[section].count * widths[section]; ++i)
                if (!BoundedFloat(w(d[section].start + i), 1.0f)) return Error::Domain;
        }
    }

    const std::size_t lanes = 3u * s.triangles;
    const auto aliases = d[Vertex].count;
    const auto faces = d[Span].count;
    const auto edges = d[Edge].count;
    if (!aliases || aliases > lanes || faces != part.face_arities.size() ||
        !faces || faces > s.triangles || d[Mask].count != faces ||
        d[Uv0].count != aliases || d[Corner].count != lanes || d[Face].count != lanes ||
        !edges || edges > 40u * s.triangles) return Error::Domain;

    for (std::size_t i = 0; i < aliases; ++i) {
        if (get(Vertex, i) >= s.points) return Error::Domain;
        for (std::size_t column = 0; column < 3; ++column)
            if (!BoundedFloat(get(Uv0, i, column), 4096.0f)) return Error::Domain;
    }
    for (std::size_t i = 0; i < edges; ++i) {
        const auto a = get(Edge, i), b = get(Edge, i, 1);
        if (a >= s.points || b >= s.points || a == b) return Error::Domain;
    }

    // One byte per available bounded Edge row; nonzero only at the first
    // occurrence of an interned complete span. Counts cannot exceed 32.
    std::vector<std::uint8_t> span_starts(edges, 0);
    std::size_t alias = 0, lane = 0, next_edge = 0;
    std::size_t sphere_tri_faces = 0;
    for (std::size_t face = 0; face < faces; ++face) {
        const auto arity = part.face_arities[face];
        const bool cylinder_cap = part.primitive == 0 && face >= s.cap;
        const bool synthesized = cylinder_cap && s.cap > 3;
        const bool allowed_arity = part.primitive == 4 ? (arity == 3 || arity == 4) :
            arity == (cylinder_cap ? s.cap : 4u);
        if (!allowed_arity || get(Span, face) != alias || get(Span, face, 1) != arity ||
            get(Mask, face) > 1 || arity > aliases - alias) return Error::Domain;
        if (part.primitive == 4 && arity == 3) ++sphere_tri_faces;
        const std::size_t count = 3u * (synthesized ? arity : arity - 2u);
        if (count > lanes - lane) return Error::Domain;
        for (std::size_t i = 0; i < count; ++i) {
            const auto corner = lane + i;
            const auto base = get(Corner, corner);
            const auto uv = get(Corner, corner, 1);
            const auto start = get(Corner, corner, 2);
            const auto length = get(Corner, corner, 3);
            if (get(Face, corner) != face || base >= s.points) return Error::Domain;
            if (synthesized && i % 3 == 0) {
                if (uv != 0xffffffffu || base != s.points - 2 + (face - s.cap)) return Error::Domain;
            } else if (uv < alias || uv - alias >= arity || get(Vertex, uv) != base) {
                return Error::Domain;
            }
            const auto max_degree = part.welded_valences[base];
            if (!length || length > max_degree || start >= edges ||
                length > edges - start || start > next_edge) return Error::Fan;
            if (start == next_edge) {
                span_starts[start] = static_cast<std::uint8_t>(length);
                next_edge += length;
            } else if (span_starts[start] != length) {
                return Error::Fan;
            }
            for (std::size_t j = 0; j < length; ++j)
                if (get(Edge, start + j) == base || get(Edge, start + j, 1) == base) return Error::Fan;
        }
        lane += count;
        alias += arity;
    }
    if (part.primitive == 4 && sphere_tri_faces != 2u * s.cap) return Error::Domain;
    return lane == lanes && alias == aliases && next_edge == edges ? Error::None : Error::Domain;
}
} // namespace detail

inline Error Validate(std::span<const std::uint8_t> bytes, const Authority& a) {
    using namespace detail;
    if (bytes.size() > kMaxBytes || bytes.size() < 4 * kHeaderWords || bytes.size() % 4)
        return Error::ByteLimit;
    const auto words = bytes.size() / 4;
    const ReadWords w{bytes};
    const std::size_t count = w(6);
    if (w(0) != 0x31544752u || w(1) != 1 || w(5) != words || w(7) != kPartWords ||
        !count || count > kMaxParts || count != a.parts.size() ||
        count > (words - kHeaderWords) / kPartWords) return Error::Header;
    if (!a.draw_owner || !a.recipe_resource || a.draw_owner == a.recipe_resource ||
        a.geometry_ordinal > 7 || w(2) != a.draw_owner || w(3) != a.geometry_ordinal ||
        w(4) != a.recipe_resource) return Error::Owner;
    for (std::size_t i = 0; i < a.recipe_sha256.size(); ++i)
        if (bytes[32 + i] != a.recipe_sha256[i]) return Error::Owner;

    std::array<Shape, kMaxParts> shapes{};
    std::array<Directory, kMaxParts> directories{};
    std::size_t next = kHeaderWords + count * kPartWords;
    std::size_t triangles = 0;
    for (std::size_t i = 0; i < count; ++i) {
        const auto part = kHeaderWords + i * kPartWords;
        auto& shape = shapes[i];
        if (!ShapeFor(a.parts[i], shape) || shape.triangles > kMaxTriangles - triangles)
            return Error::Primitive;
        triangles += shape.triangles;
        if (w(part) != a.parts[i].primitive || w(part+1) != shape.points ||
            w(part+2) != 3u * shape.triangles || w(part+3) || w(part+4) || w(part+5))
            return Error::Primitive;
        auto& d = directories[i];
        for (std::size_t j = 0; j < Sections; ++j) {
            const std::size_t offset = w(part + 6 + 2 * j);
            const std::size_t rows = w(part + 7 + 2 * j);
            if (!rows ? offset != 0 : (offset != next || rows > (words - next) / widths[j]))
                return Error::Directory;
            d[j] = {offset, rows};
            next += rows * widths[j];
        }
    }
    if (next != words) return Error::Directory;
    for (std::size_t i = 0; i < count; ++i) {
        const auto result = CheckPart(w, a.parts[i], shapes[i], directories[i]);
        if (result != Error::None) return result;
    }
    return Error::None;
}

} // namespace nw::package::rgt1

#endif // NODEWERK_NWP_RETAINED_V12_GEOMETRY_TABLES_H
