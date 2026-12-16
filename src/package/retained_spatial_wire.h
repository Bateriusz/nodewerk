#pragma once

#include <algorithm>
#include <array>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <vector>

namespace nw::package::spatialwire {

inline constexpr std::size_t kMaxBytes = 393408u;
inline constexpr unsigned kMaximumExponent = 46u;

struct Shape {
    std::uint32_t resource = 0u, owner = 0u, width = 0u, height = 0u;
    std::uint32_t active_width = 0u, active_height = 0u, stages = 0u;
};

inline std::uint32_t Word(const std::vector<std::uint8_t>& bytes, std::size_t index) {
    const auto at = bytes.data() + index * 4u;
    return std::uint32_t(at[0]) | std::uint32_t(at[1]) << 8u |
           std::uint32_t(at[2]) << 16u | std::uint32_t(at[3]) << 24u;
}

inline bool Scale(std::uint32_t input, int power, std::uint32_t& result) {
    if (!input) {
        result = 0u;
        return true;
    }
    const auto exponent = int((input >> 23u) & 255u) + power;
    if (exponent < 1 || exponent > 254) return false;
    result = (input & 0x807fffffu) | (std::uint32_t(exponent) << 23u);
    return true;
}

struct Dyadic {
    std::int64_t numerator;
    unsigned exponent;
};

inline unsigned ReducedExponent(std::int64_t numerator, unsigned exponent) {
    // Conversion to unsigned preserves trailing zero bits for negative values.
    return exponent - (std::min)(exponent, unsigned(std::countr_zero(std::uint64_t(numerator))));
}

inline Dyadic Exact(std::uint32_t word) {
    if (!word) return {0, 0u};
    const auto exponent = 150 - int((word >> 23u) & 255u);
    const auto mantissa = std::int64_t((word & 0x7fffffu) | 0x800000u);
    const auto numerator = word & 0x80000000u ? -mantissa : mantissa;
    if (exponent <= 0) return {numerator * (std::int64_t{1} << -exponent), 0u};
    const auto reduced = ReducedExponent(numerator, unsigned(exponent));
    return {numerator >> (unsigned(exponent) - reduced), reduced};
}

inline bool RoundedWord(std::int64_t numerator, unsigned exponent, std::uint32_t& word) {
    if (!numerator) {
        word = 0u;
        return true;
    }
    const auto sign = numerator < 0 ? 0x80000000u : 0u;
    auto significand = std::uint64_t(numerator < 0 ? -numerator : numerator);
    const auto shift = int(std::bit_width(significand)) - 24;
    auto biased = 150 + shift - int(exponent);
    if (shift > 0) {
        const auto half = std::uint64_t{1} << (shift - 1);
        const auto tail = significand & ((half << 1u) - 1u);
        significand >>= shift;
        if (tail > half || (tail == half && (significand & 1u))) ++significand;
        if (significand == (1u << 24u)) {
            significand >>= 1u;
            ++biased;
        }
    } else {
        significand <<= -shift;
    }
    if (biased < 1 || biased > 254) return false;
    word = sign | (std::uint32_t(biased) << 23u) | (std::uint32_t(significand) & 0x7fffffu);
    return true;
}

struct Axis {
    std::uint32_t extent;
    std::int64_t first, step;
    unsigned exponent, reduced_exponent;
};

inline bool PlanAxis(std::uint32_t extent, std::uint32_t displacement, Axis& axis) {
    std::uint32_t start_word = 0u, end_word = 0u;
    if (!Scale(displacement, -int(std::countr_zero(extent)), start_word)) return false;
    const auto start = Exact(start_word);
    if (start.exponent > kMaximumExponent ||
        !RoundedWord((std::int64_t{1} << start.exponent) + start.numerator, start.exponent, end_word)) return false;
    const auto end = Exact(end_word);
    if (end.exponent > kMaximumExponent) return false;
    const auto bits = (std::max)(start.exponent, end.exponent);
    const auto left = start.numerator * (std::int64_t{1} << (bits - start.exponent));
    const auto right = end.numerator * (std::int64_t{1} << (bits - end.exponent));
    const auto first = 2 * extent * left + right - left - (std::int64_t{1} << bits);
    const auto step = 2 * (right - left);
    const auto exponent = bits + 1u;
    // The affine sequence's first two reduced exponents determine every row.
    const auto reduced = (std::max)(ReducedExponent(first, exponent), ReducedExponent(first + step, exponent));
    axis = {extent, first, step, exponent, reduced};
    return reduced <= kMaximumExponent;
}

struct Stage {
    std::uint32_t radius, weight;
    unsigned exponent;
    std::array<Axis, 4> axes;
};

inline bool PlanStages(std::uint32_t radius, std::uint32_t amplification, std::uint32_t limit,
                       const Shape& shape, std::array<Stage, 8>& stages, unsigned& count) {
    if ((radius && (radius < 0x00800000u || radius > 0x42c80000u)) ||
        (amplification && (amplification < 0x00800000u || amplification > 0x40800000u)) ||
        !limit || limit > 16u) return false;
    std::array<std::uint32_t, 8> radii{};
    count = 0u;
    do {
        if (count == radii.size() || !Scale(radius, -1, radius)) return false;
        radii[count++] = radius;
    } while (count < limit && radius > 0x3f000000u);
    std::uint32_t scaled = 0u;
    if (!Scale(amplification, 6, scaled)) return false;
    const auto weight = Exact(scaled);
    const auto final_weight = (std::min)(255u, weight.exponent >= 63u ? 0u : std::uint32_t(weight.numerator >> weight.exponent));
    for (unsigned i = 0u; i < count; ++i) {
        auto& stage = stages[i];
        stage.radius = radii[count - 1u - i];
        stage.weight = i + 1u == count ? final_weight : 64u;
        std::uint32_t vertical = 0u;
        if (!Scale(stage.radius, -1, vertical)) return false;
        const auto negative = [](std::uint32_t word) { return word ? word | 0x80000000u : 0u; };
        if (!PlanAxis(shape.height, negative(vertical), stage.axes[0]) ||
            !PlanAxis(shape.width, negative(stage.radius), stage.axes[1]) ||
            !PlanAxis(shape.width, stage.radius, stage.axes[2]) ||
            !PlanAxis(shape.height, vertical, stage.axes[3])) return false;
        stage.exponent = 0u;
        for (const auto& axis : stage.axes) stage.exponent = (std::max)(stage.exponent, axis.reduced_exponent);
    }
    return true;
}

inline bool MatchAxis(const std::vector<std::uint8_t>& data, std::size_t& at, const Axis& axis, unsigned exponent) {
    const auto scale = std::int64_t{1} << axis.exponent;
    auto numerator = axis.first;
    const auto clamp = [&](std::int64_t tap) {
        return std::uint32_t((std::clamp)(tap, std::int64_t{0}, std::int64_t{axis.extent - 1u}));
    };
    for (std::uint32_t i = 0u; i < axis.extent; ++i, at += 4u, numerator += axis.step) {
        auto lo = numerator / scale;
        auto rem = numerator % scale;
        if (rem < 0) {
            --lo;
            rem += scale;
        }
        const auto remainder = exponent >= axis.exponent ? std::uint64_t(rem) << (exponent - axis.exponent)
            : std::uint64_t(rem) >> (axis.exponent - exponent);
        if (Word(data, at) != clamp(lo) || Word(data, at + 1u) != clamp(lo + 1) ||
            Word(data, at + 2u) != std::uint32_t(remainder) || Word(data, at + 3u) != std::uint32_t(remainder >> 32u)) return false;
    }
    return true;
}

inline bool Decode(const std::vector<std::uint8_t>& data, Shape& shape) {
    if (data.size() < 64u || data.size() > kMaxBytes || Word(data, 0u) != 0x31505352u ||
        Word(data, 1u) != 1u || Word(data, 2u) != data.size()) return false;
    shape = {Word(data, 3u),Word(data, 4u),Word(data, 5u),Word(data, 6u),Word(data, 7u),Word(data, 8u),Word(data, 12u)};
    const auto w = shape.width, h = shape.height;
    if (!shape.resource || !shape.owner || shape.resource == shape.owner ||
        w < 2u || w > 1024u || h < 2u || h > 1024u || !std::has_single_bit(w) || !std::has_single_bit(h) ||
        w * h > 524288u || !shape.active_width || shape.active_width > w || !shape.active_height || shape.active_height > h ||
        (Word(data, 13u) | Word(data, 14u) | Word(data, 15u)) > 0xffffffu) return false;
    std::array<Stage, 8> stages{};
    unsigned count = 0u;
    if (!PlanStages(Word(data, 9u), Word(data, 10u), Word(data, 11u), shape, stages, count) ||
        shape.stages != count || data.size() != 64u + count * (16u + 32u * (w + h))) return false;
    std::size_t at = 16u + 4u * count;
    for (unsigned i = 0u; i < count; ++i) {
        const auto& stage = stages[i];
        const auto metadata = 16u + 4u * i;
        if (Word(data, metadata) != stage.radius || Word(data, metadata + 1u) != stage.weight ||
            Word(data, metadata + 2u) != stage.exponent || Word(data, metadata + 3u) != at) return false;
        for (const auto& axis : stage.axes) if (!MatchAxis(data, at, axis, stage.exponent)) return false;
    }
    return true;
}

} // namespace nw::package::spatialwire
