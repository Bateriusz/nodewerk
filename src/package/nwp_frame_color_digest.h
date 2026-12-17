#pragma once

// Private to the direct development resolve verifier. These plain digests
// identify two known non-retail placeholders; they do not authenticate DXBC.
#include <algorithm>
#include <array>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <span>

namespace nw::package::frame_color_resolve::detail {

using Bytes = std::span<const std::uint8_t>;
using Word = std::uint32_t;
using Block = std::array<std::uint8_t, 64>;
using Digest = std::array<std::uint8_t, 16>;

template <bool Little>
constexpr std::size_t ByteIndex(std::size_t i, std::size_t width) noexcept {
    return Little ? i : width - 1 - i;
}

template <bool Little>
Word LoadWord(const std::uint8_t* input) noexcept {
    Word v = 0;
    for (std::size_t i = 0; i < 4; ++i) v |= Word(input[i]) << (8 * ByteIndex<Little>(i, 4));
    return v;
}

// RFC 1321 compression; independently exercised against hashlib fixture bytes.
struct Md5 {
    static constexpr bool little = true;
    std::array<Word, 4> words{0x67452301u, 0xefcdab89u, 0x98badcfeu, 0x10325476u};

    void Compress(const Block& block) noexcept {
        static constexpr std::array<Word, 64> k{
            0xd76aa478u,0xe8c7b756u,0x242070dbu,0xc1bdceeeu,0xf57c0fafu,0x4787c62au,0xa8304613u,0xfd469501u,
            0x698098d8u,0x8b44f7afu,0xffff5bb1u,0x895cd7beu,0x6b901122u,0xfd987193u,0xa679438eu,0x49b40821u,
            0xf61e2562u,0xc040b340u,0x265e5a51u,0xe9b6c7aau,0xd62f105du,0x02441453u,0xd8a1e681u,0xe7d3fbc8u,
            0x21e1cde6u,0xc33707d6u,0xf4d50d87u,0x455a14edu,0xa9e3e905u,0xfcefa3f8u,0x676f02d9u,0x8d2a4c8au,
            0xfffa3942u,0x8771f681u,0x6d9d6122u,0xfde5380cu,0xa4beea44u,0x4bdecfa9u,0xf6bb4b60u,0xbebfbc70u,
            0x289b7ec6u,0xeaa127fau,0xd4ef3085u,0x04881d05u,0xd9d4d039u,0xe6db99e5u,0x1fa27cf8u,0xc4ac5665u,
            0xf4292244u,0x432aff97u,0xab9423a7u,0xfc93a039u,0x655b59c3u,0x8f0ccc92u,0xffeff47du,0x85845dd1u,
            0x6fa87e4fu,0xfe2ce6e0u,0xa3014314u,0x4e0811a1u,0xf7537e82u,0xbd3af235u,0x2ad7d2bbu,0xeb86d391u,
        };
        static constexpr int shifts[4][4]{{7,12,17,22},{5,9,14,20},{4,11,16,23},{6,10,15,21}};
        std::array<Word, 16> w{};
        for (std::size_t i = 0; i < w.size(); ++i) w[i] = LoadWord<little>(block.data() + 4*i);
        auto [a, b, c, d] = words;
        for (unsigned i = 0; i < 64; ++i) {
            Word f;
            unsigned g;
            if (i < 16)      { f = (b & c) | (~b & d); g = i; }
            else if (i < 32) { f = (b & d) | (c & ~d); g = (5*i + 1) & 15u; }
            else if (i < 48) { f = b ^ c ^ d;           g = (3*i + 5) & 15u; }
            else             { f = c ^ (b | ~d);       g = (7*i) & 15u; }
            const Word next = b + std::rotl(a + f + k[i] + w[g], shifts[i / 16][i % 4]);
            a = d; d = c; c = b; b = next;
        }
        words[0] += a; words[1] += b; words[2] += c; words[3] += d;
    }
};

// FIPS 180-4 SHA-256 compression. Stock exposes only a contiguous one-shot
// package checksum; the neutral chunk-table stream need not be contiguous.
struct Sha256 {
    static constexpr bool little = false;
    std::array<Word, 8> words{
        0x6a09e667u,0xbb67ae85u,0x3c6ef372u,0xa54ff53au,0x510e527fu,0x9b05688cu,0x1f83d9abu,0x5be0cd19u,
    };

    void Compress(const Block& block) noexcept {
        static constexpr std::array<Word, 64> k{
            0x428a2f98u,0x71374491u,0xb5c0fbcfu,0xe9b5dba5u,0x3956c25bu,0x59f111f1u,0x923f82a4u,0xab1c5ed5u,
            0xd807aa98u,0x12835b01u,0x243185beu,0x550c7dc3u,0x72be5d74u,0x80deb1feu,0x9bdc06a7u,0xc19bf174u,
            0xe49b69c1u,0xefbe4786u,0x0fc19dc6u,0x240ca1ccu,0x2de92c6fu,0x4a7484aau,0x5cb0a9dcu,0x76f988dau,
            0x983e5152u,0xa831c66du,0xb00327c8u,0xbf597fc7u,0xc6e00bf3u,0xd5a79147u,0x06ca6351u,0x14292967u,
            0x27b70a85u,0x2e1b2138u,0x4d2c6dfcu,0x53380d13u,0x650a7354u,0x766a0abbu,0x81c2c92eu,0x92722c85u,
            0xa2bfe8a1u,0xa81a664bu,0xc24b8b70u,0xc76c51a3u,0xd192e819u,0xd6990624u,0xf40e3585u,0x106aa070u,
            0x19a4c116u,0x1e376c08u,0x2748774cu,0x34b0bcb5u,0x391c0cb3u,0x4ed8aa4au,0x5b9cca4fu,0x682e6ff3u,
            0x748f82eeu,0x78a5636fu,0x84c87814u,0x8cc70208u,0x90befffau,0xa4506cebu,0xbef9a3f7u,0xc67178f2u,
        };
        std::array<Word, 64> w{};
        for (std::size_t i = 0; i < 16; ++i) w[i] = LoadWord<little>(block.data() + 4*i);
        for (std::size_t i = 16; i < w.size(); ++i) {
            const Word x = w[i - 15], y = w[i - 2];
            const Word s0 = std::rotr(x, 7) ^ std::rotr(x, 18) ^ (x >> 3u);
            const Word s1 = std::rotr(y, 17) ^ std::rotr(y, 19) ^ (y >> 10u);
            w[i] = w[i - 16] + s0 + w[i - 7] + s1;
        }
        auto [a, b, c, d, e, f, g, h] = words;
        for (std::size_t i = 0; i < w.size(); ++i) {
            const Word s1 = std::rotr(e, 6) ^ std::rotr(e, 11) ^ std::rotr(e, 25);
            const Word temp1 = h + s1 + ((e & f) ^ (~e & g)) + k[i] + w[i];
            const Word s0 = std::rotr(a, 2) ^ std::rotr(a, 13) ^ std::rotr(a, 22);
            const Word temp2 = s0 + ((a & b) ^ (a & c) ^ (b & c));
            h = g; g = f; f = e; e = d + temp1; d = c; c = b; b = a; a = temp1 + temp2;
        }
        words[0] += a; words[1] += b; words[2] += c; words[3] += d;
        words[4] += e; words[5] += f; words[6] += g; words[7] += h;
    }
};

template <typename Algorithm>
Digest PlainDigest(std::span<const Bytes> parts) noexcept {
    Algorithm hash;
    Block block{};
    std::size_t filled = 0;
    std::uint64_t total = 0;
    for (auto part : parts) {
        total += part.size();
        while (!part.empty()) {
            const auto used = std::min(part.size(), block.size() - filled);
            std::copy_n(part.data(), used, block.data() + filled);
            part = part.subspan(used);
            filled += used;
            if (filled == block.size()) { hash.Compress(block); filled = 0; }
        }
    }

    block[filled++] = 0x80;
    std::fill(block.begin() + filled, block.end(), 0);
    if (filled > 56) { hash.Compress(block); block.fill(0); }
    for (std::size_t i = 0; i < 8; ++i)
        block[56 + i] = static_cast<std::uint8_t>((total * 8u) >> (8 * ByteIndex<Algorithm::little>(i, 8)));
    hash.Compress(block);
    Digest result{};
    for (std::size_t i = 0; i < result.size(); ++i)
        result[i] = static_cast<std::uint8_t>(hash.words[i / 4] >> (8 * ByteIndex<Algorithm::little>(i % 4, 4)));
    return result;
}

inline bool IsPlainPlaceholder(std::span<const std::uint8_t, 16> digest, std::span<const Bytes> parts) noexcept {
    const auto md5 = PlainDigest<Md5>(parts);
    if (std::equal(digest.begin(), digest.end(), md5.begin(), md5.end())) return true;
    const auto sha256_prefix = PlainDigest<Sha256>(parts);
    return std::equal(digest.begin(), digest.end(), sha256_prefix.begin(), sha256_prefix.end());
}

} // namespace nw::package::frame_color_resolve::detail
