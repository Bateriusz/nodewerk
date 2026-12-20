// Standalone source-stage RGT1 control, intentionally not a CMake or CI target.
// stdin: five exact, concatenated neutral Python-emitted RGT1 packets.
// Generate by passing the following assembly6 parts (one per packet, no steps,
// material=1, source_pass=0) to nw06_retained_procedural_tables.payload(a,10,2,152).
// Independently compare emitted byte SHA-256 before sending them here.
// sphere(8,4): 94f5cfb45ba2c2f3ab586191e991a4ffa7f93755bd583c85837361435298b6e9
// cylinder(4,true): 3d19657440388204e0efc88769a093f86516bb990505813ee6201bc5ba80d306
// cylinder(3,false): 9244608b2bfec839bee0fe31c2b2de3cdd4186f8d2c415748a6c6927a5b19239
// torus(3,3,outer=.5,inner=.125,phase=.5): be8ecdd474a7b1dc139e1d34acaaf16833de9c6e88ae5dcce0991859f691e5ff
// box(flags=0): 68262ab387d90284e46352118c17640a7a3a4c64274e7a83d1fe5b1ccf4ee24f
#include "nwp_retained_v12_geometry_tables.h"

#include <array>
#include <cstddef>
#include <cstdint>
#include <iostream>
#include <span>
#include <string_view>
#include <vector>

namespace {
using namespace nw::package::rgt1;

constexpr std::array<std::uint8_t, 48> faces0{3,3,4,4,4,4,4,4,4,4,4,4,4,4,4,4,4,4,4,4,4,4,4,4,4,4,4,4,4,4,4,4,4,4,3,3,3,3,3,3,3,3,3,3,3,3,3,3};
constexpr std::array<std::uint8_t, 32> recipe0{
    0xb0, 0xd1, 0x99, 0xca, 0x84, 0x82, 0x75, 0x2e, 0x9c, 0x98, 0x78, 0xec, 0xd9, 0x5b, 0xd6, 0x68,
    0x5f, 0x59, 0x34, 0xaa, 0x4e, 0xc4, 0x54, 0x29, 0xe1, 0xc1, 0x90, 0x28, 0x99, 0xcb, 0x1c, 0x34};

constexpr std::array<std::uint8_t, 6> faces1{4,4,4,4,4,4};
constexpr std::array<std::uint8_t, 32> recipe1{
    0x18, 0xa5, 0x5a, 0xe5, 0xeb, 0xa2, 0x14, 0x6e, 0xc0, 0x6f, 0x58, 0xab, 0x48, 0x62, 0xcc, 0xc1,
    0x60, 0xf4, 0xf5, 0xf5, 0x81, 0xc2, 0x65, 0x19, 0xed, 0x87, 0xbf, 0xfa, 0xe9, 0x5a, 0x97, 0x61};

constexpr std::array<std::uint8_t, 5> faces2{4,4,4,3,3};
constexpr std::array<std::uint8_t, 32> recipe2{
    0x64, 0xa3, 0x3f, 0x8a, 0xee, 0x43, 0x72, 0x45, 0x38, 0x54, 0x35, 0x96, 0xb1, 0x03, 0x88, 0x4b,
    0xe9, 0x20, 0xf2, 0xd1, 0x7a, 0x94, 0x9d, 0x1d, 0xa5, 0x59, 0xfb, 0x4e, 0x37, 0x0c, 0xc6, 0x17};

constexpr std::array<std::uint8_t, 9> faces3{4,4,4,4,4,4,4,4,4};
constexpr std::array<std::uint8_t, 32> recipe3{
    0x3c, 0x40, 0x1b, 0x28, 0x49, 0xbb, 0x0a, 0x49, 0xd8, 0xb8, 0x74, 0x89, 0xa5, 0xe5, 0xa0, 0x94,
    0xd3, 0xaf, 0x43, 0xde, 0x20, 0x63, 0xb7, 0xb6, 0xc0, 0x94, 0xed, 0xd3, 0x76, 0x46, 0xe3, 0xc2};

constexpr std::array<std::uint8_t, 6> faces4{4,4,4,4,4,4};
constexpr std::array<std::uint8_t, 32> recipe4{
    0x01, 0xd6, 0x3e, 0x24, 0xed, 0x7b, 0x8a, 0x4b, 0xd6, 0xc6, 0x63, 0xef, 0xce, 0xb1, 0x23, 0x64,
    0x27, 0xee, 0x8b, 0xe6, 0x09, 0x61, 0x3d, 0x1d, 0x37, 0x8f, 0x21, 0x3f, 0xe2, 0x29, 0x88, 0xf4};

template<std::size_t N>
constexpr std::array<std::uint8_t, N> Valences(std::uint8_t regular, std::uint8_t cap = 0) {
    std::array<std::uint8_t, N> result{};
    result.fill(regular);
    if (cap) result[N-2] = result[N-1] = cap;
    return result;
}
constexpr auto valence0 = Valences<42>(4, 8);
constexpr auto valence1 = Valences<10>(4, 4);
constexpr auto valence2 = Valences<6>(3);
constexpr auto valence3 = Valences<9>(4);
constexpr auto valence4 = Valences<8>(3);

struct Fixture {
    std::size_t bytes;
    PartAuthority part;
    std::array<std::uint8_t, 32> digest;
};

constexpr std::array<Fixture, 5> fixtures{{
    {10120, {4, 8, 4, faces0, valence0}, recipe0},
    {1960, {0, 4, 1, faces1, valence1}, recipe1},
    {1188, {0, 3, 0, faces2, valence2}, recipe2},
    {2244, {1, 3, 3, faces3, valence3}, recipe3},
    {1656, {2, 0, 0, faces4, valence4}, recipe4},
}};

std::uint32_t Read(const std::vector<std::uint8_t>& raw, std::size_t at) {
    return std::uint32_t(raw.at(at*4)) | (std::uint32_t(raw.at(at*4+1)) << 8) |
           (std::uint32_t(raw.at(at*4+2)) << 16) | (std::uint32_t(raw.at(at*4+3)) << 24);
}

void Set(std::vector<std::uint8_t>& raw, std::size_t at, std::uint32_t v) {
    for (std::size_t i = 0; i < 4; ++i)
        raw.at(at*4+i) = static_cast<std::uint8_t>(v >> (8*i));
}

bool Require(Error actual, Error expected, std::string_view name) {
    if (actual == expected) return true;
    std::cerr << name << ": expected " << static_cast<int>(expected) << ", got "
              << static_cast<int>(actual) << '\n';
    return false;
}

bool Tests(const Fixture& f, std::size_t k, const std::vector<std::uint8_t>& raw,
           unsigned int& negatives) {
    const Authority auth{10, 2, 152, f.digest, std::span(&f.part, 1)};
    if (!Require(Validate(raw, auth), Error::None, "original")) return false;
    const auto mutant = [&](std::size_t at, std::uint32_t v, Error error, std::string_view name) {
        if (Read(raw, at) == v) return false;
        auto altered = raw;
        Set(altered, at, v);
        ++negatives;
        return Require(Validate(altered, auth), error, name);
    };
    constexpr std::size_t root = 16 + 6;
    const auto uv = Read(raw, root + 12);
    const auto span = Read(raw, root + 14);
    const auto vertex = Read(raw, root + 16);
    const auto edge = Read(raw, root + 20);
    const auto corner = Read(raw, root + 22);
    const auto face = Read(raw, root + 24);
    const auto points = Read(raw, 17);
    const auto mask = Read(raw, root + 18);
    ++negatives;
    if (!Require(Validate(std::span(raw).first(raw.size()-1), auth), Error::ByteLimit, "unaligned")) return false;
    if (!mutant(1, 0, Error::Header, "version") ||
        !mutant(2, 11, Error::Owner, "other draw owner") ||
        !mutant(3, 8, Error::Owner, "other geometry ordinal") ||
        !mutant(4, 10, Error::Owner, "recipe aliases draw") ||
        !mutant(8, Read(raw, 8) ^ 1u, Error::Owner, "other recipe digest") ||
        !mutant(6, 65, Error::Header, "part count past limit") ||
        !mutant(16, 3, Error::Primitive, "wrong primitive") ||
        !mutant(21, 1, Error::Primitive, "nonzero reserved word") ||
        !mutant(root+13, 0xffffffffu, Error::Directory, "overflowing section length") ||
        !mutant(root+12, uv+1, Error::Directory, "shifted section") ||
        !mutant(uv, 0x7fc00000u, Error::Domain, "nonfinite uv") ||
        !mutant(span+1, 2, Error::Domain, "cubic arity underflow") ||
        !mutant(span, 0xffffffffu, Error::Domain, "alias span overflow") ||
        !mutant(mask, 2, Error::Domain, "bad face mask") ||
        !mutant(vertex, points, Error::Domain, "foreign base vertex") ||
        !mutant(edge+1, Read(raw, edge), Error::Domain, "degenerate edge") ||
        !mutant(corner+1, Read(raw, span+1), Error::Domain, "neighbor face UV alias") ||
        !mutant(corner+1, 0xffffffffu, Error::Domain, "illegal sentinel") ||
        !mutant(corner+3, 0, Error::Fan, "empty fan") ||
        !mutant(corner+2, 0xffffffffu, Error::Fan, "fan bounds") ||
        !mutant(face, Read(raw, root+15), Error::Domain, "foreign face")) return false;
    if (k == 0) {
        const auto upper = Read(raw, root + 6);
        const auto lower = Read(raw, root + 8);
        if (!mutant(upper, points-2, Error::Domain, "Upper cap includes center") ||
            !mutant(lower, points-1, Error::Domain, "Lower cap includes center") ||
            !mutant(root+3, 4, Error::Directory, "Latitude one row short") ||
            !mutant(root+5, 9, Error::Directory, "Longitude one row long")) return false;
    }
    if (k == 0) {
        // Preserve the complete section layout and adjust every consumer of
        // the expanded interned span. All inserted endpoints are already
        // lawful base indices and distinct from every owner of that span.
        auto extended = raw;
        std::uint32_t fan = 0, old_length = 0, endpoint_a = 0, endpoint_b = 0;
        for (std::size_t i = 0; i < Read(raw, root+23); ++i) {
            const auto row = corner + 4*i;
            const auto base = Read(raw, row);
            const auto start = Read(raw, row+2), length = Read(raw, row+3);
            if (base < 40 && length == f.part.welded_valences[base]) {
                fan = start;
                old_length = length;
                endpoint_a = Read(raw, edge+2*start);
                endpoint_b = Read(raw, edge+2*start+1);
                break;
            }
        }
        if (!old_length || endpoint_a == endpoint_b) return false;
        const auto insert = edge + 2*(fan+old_length);
        extended.insert(extended.begin() + 4*insert, 8, 0);
        Set(extended, insert, endpoint_a);
        Set(extended, insert+1, endpoint_b);
        Set(extended, 5, Read(raw, 5)+2);
        Set(extended, root+21, Read(raw, root+21)+1);
        Set(extended, root+22, corner+2);
        Set(extended, root+24, face+2);
        for (std::size_t i = 0; i < Read(raw, root+23); ++i) {
            const auto row = corner + 4*i;
            const auto start = Read(raw, row+2);
            if (start == fan) Set(extended, row+5, old_length+1);
            if (start > fan) Set(extended, row+4, start+1);
        }
        ++negatives;
        if (!Require(Validate(extended, auth), Error::Fan, "valid-index over-owning-weld fan")) return false;
    }
    if (k == 1) {
        const auto first_cap = corner + 4 * (4 * 6);
        if (!mutant(first_cap+1, Read(raw, span+8), Error::Domain, "cap center missing sentinel") ||
            !mutant(first_cap, points-1, Error::Domain, "wrong cap center")) return false;
    }
    return true;
}

bool TorusDomain() {
    std::array<std::uint8_t, 65 * 342> faces{};
    faces.fill(4);
    unsigned count = 0;
    for (unsigned a = 0; a <= 65; ++a) {
        for (unsigned b = 0; b <= 342; ++b) {
            const auto cells = a * b;
            const auto rows = std::span(faces).first(cells);
            detail::Shape shape{};
            const bool ok = detail::ShapeFor({1, a, b, rows, rows}, shape);
            if (ok != (a >= 3 && a <= 64 && b >= 3 && cells <= 1024)) return false;
            if (!ok) continue;
            if (shape.points != cells || shape.triangles != 2 * cells) return false;
            ++count;
        }
    }
    return count == 3169;
}
} // namespace

int main() {
    if (!TorusDomain()) {
        std::cerr << "closed torus domain mismatch\n";
        return 1;
    }
    unsigned int negatives = 0;
    for (std::size_t i = 0; i < fixtures.size(); ++i) {
        const auto& f = fixtures[i];
        std::vector<std::uint8_t> raw(f.bytes);
        if (!std::cin.read(reinterpret_cast<char*>(raw.data()), static_cast<std::streamsize>(raw.size()))) {
            std::cerr << "truncated neutral input\n";
            return 1;
        }
        if (!Tests(f, i, raw, negatives)) {
            std::cerr << "neutral RGT1 fixture " << i << " failed\n";
            return 1;
        }
    }
    if (std::cin.get() != std::char_traits<char>::eof()) return 1;
    std::cout << fixtures.size() << " native RGT1 neutral packets; " << negatives
              << " nested or ownership rejects\n";
}
