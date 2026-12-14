// RGP1 canonical procedural topology and numeric admission for RDL7.
// Include after nwp_retained_recipe.inl, which owns the shared frozen
// kRetainedCylinderRingWords, and after the little-endian ReadU32 helper.
// The caller still owns parameter/descriptor/family and draw-bank relations.
//
// Half-edge operations adapt GenMesh at fr_public
// 8c8f82c2ae01133370e649bbc05916e7aceecadd.
// Copyright (c) 2002-2012, Dierk Ohlerich, Fabian Giesen, Christoph Muetze,
// Tammo Hinrichs. All rights reserved.
// Redistribution and use in source and binary forms, with or without
// modification, are permitted provided that the following conditions are met:
// 1. Redistributions of source code must retain the above copyright notice,
//    this list of conditions and the following disclaimer.
// 2. Redistributions in binary form must reproduce the above copyright notice,
//    this list of conditions and the following disclaimer in the documentation
//    and/or other materials provided with the distribution.
// THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
// AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
// IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
// ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE
// LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
// CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
// SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
// INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
// CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
// ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
// POSSIBILITY OF SUCH DAMAGE.

struct RetainedPrototypeRecipeBinding {
    std::uint32_t owner = 0u;
    std::uint32_t ordinal = 0u;
    std::uint32_t kind = 0u;
    std::uint32_t triangles = 0u;
    std::uint32_t welded_positions = 0u;
    std::uint32_t aliases = 0u;
    std::uint32_t byte_size = 0u;
};

namespace retained_prototype_detail {

enum Section : std::size_t {
    Control, SeedKey, Level, StencilOffset, Term, Face, Corner, Alias,
    NormalStart, NormalPair, Triangle, Longitude, Latitude, SectionCount
};

constexpr std::array<std::uint32_t, SectionCount> kWidths{
    4u, 3u, 4u, 1u, 2u, 2u, 1u, 1u, 1u, 2u, 3u, 2u, 2u};
constexpr std::uint32_t kDataOffset = 168u;
constexpr std::uint32_t kMaximumWelded = 802u;
// Nearest-even binary32 reciprocals for N=8..32, shared with the fixed INIT kernel.
constexpr std::array<std::uint32_t, 25u> kCapInverseWords{
    0x3e000000u, 0x3de38e39u, 0x3dcccccdu, 0x3dba2e8cu, 0x3daaaaabu, 0x3d9d89d9u, 0x3d924925u, 0x3d888889u,
    0x3d800000u, 0x3d70f0f1u, 0x3d638e39u, 0x3d579436u, 0x3d4ccccdu, 0x3d430c31u, 0x3d3a2e8cu, 0x3d321643u,
    0x3d2aaaabu, 0x3d23d70au, 0x3d1d89d9u, 0x3d17b426u, 0x3d124925u, 0x3d0d3dcbu, 0x3d088889u, 0x3d042108u, 0x3d000000u};
using Tables = std::array<std::vector<std::uint32_t>, SectionCount>;
using Vec3 = std::array<float, 3u>;

// Frozen nearest-even sin(pi*(j+.5)/(M+1)), -.5*cos(...) words for M=4..24.
// Exact equators use (1,+0). These are canonical Common controls, not a
// claim about a particular source player's libm or native shader result.
constexpr std::array<std::array<std::uint32_t, 2u>, 315u> kLatitudeWords{{
    {0x3e9e377au, 0xbef37871u}, {0x3f4f1bbdu, 0xbe967918u}, {0x3f800000u, 0x00000000u},
    {0x3f4f1bbdu, 0x3e967918u}, {0x3e9e377au, 0x3ef37871u}, {0x3e8483eeu, 0xbef746eau},
    {0x3f3504f3u, 0xbeb504f3u}, {0x3f7746eau, 0xbe0483eeu}, {0x3f7746eau, 0x3e0483eeu},
    {0x3f3504f3u, 0x3eb504f3u}, {0x3e8483eeu, 0x3ef746eau}, {0x3e63dc87u, 0xbef994e0u},
    {0x3f1f9d07u, 0xbec8261cu}, {0x3f66a5e5u, 0xbe5e2602u}, {0x3f800000u, 0x00000000u},
    {0x3f66a5e5u, 0x3e5e2602u}, {0x3f1f9d07u, 0x3ec8261cu}, {0x3e63dc87u, 0x3ef994e0u},
    {0x3e47c5c2u, 0xbefb14beu}, {0x3f0e39dau, 0xbed4db31u}, {0x3f54db31u, 0xbe8e39dau},
    {0x3f7b14beu, 0xbdc7c5c2u}, {0x3f7b14beu, 0x3dc7c5c2u}, {0x3f54db31u, 0x3e8e39dau},
    {0x3f0e39dau, 0x3ed4db31u}, {0x3e47c5c2u, 0x3efb14beu}, {0x3e31d0d4u, 0xbefc1c5cu},
    {0x3f000000u, 0xbeddb3d7u}, {0x3f441b7du, 0xbea48dbbu}, {0x3f708fb2u, 0xbe2f1d44u},
    {0x3f800000u, 0x00000000u}, {0x3f708fb2u, 0x3e2f1d44u}, {0x3f441b7du, 0x3ea48dbbu},
    {0x3f000000u, 0x3eddb3d7u}, {0x3e31d0d4u, 0x3efc1c5cu}, {0x3e20305bu, 0xbefcd925u},
    {0x3ee87171u, 0xbee41901u}, {0x3f3504f3u, 0xbeb504f3u}, {0x3f641901u, 0xbe687171u},
    {0x3f7cd925u, 0xbda0305bu}, {0x3f7cd925u, 0x3da0305bu}, {0x3f641901u, 0x3e687171u},
    {0x3f3504f3u, 0x3eb504f3u}, {0x3ee87171u, 0x3ee41901u}, {0x3e20305bu, 0x3efcd925u},
    {0x3e11bafbu, 0xbefd64f0u}, {0x3ed4b147u, 0xbee8dda4u}, {0x3f27a4f4u, 0xbec178ceu},
    {0x3f575c64u, 0xbe8a6770u}, {0x3f75a155u, 0xbe103f40u}, {0x3f800000u, 0x00000000u},
    {0x3f75a155u, 0x3e103f40u}, {0x3f575c64u, 0x3e8a6770u}, {0x3f27a4f4u, 0x3ec178ceu},
    {0x3ed4b147u, 0x3ee8dda4u}, {0x3e11bafbu, 0x3efd64f0u}, {0x3e05a8a8u, 0xbefdcf55u},
    {0x3ec3ef15u, 0xbeec835eu}, {0x3f1bd7cau, 0xbecb1934u}, {0x3f4b1934u, 0xbe9bd7cau},
    {0x3f6c835eu, 0xbe43ef15u}, {0x3f7dcf55u, 0xbd85a8a8u}, {0x3f7dcf55u, 0x3d85a8a8u},
    {0x3f6c835eu, 0x3e43ef15u}, {0x3f4b1934u, 0x3e9bd7cau}, {0x3f1bd7cau, 0x3ecb1934u},
    {0x3ec3ef15u, 0x3eec835eu}, {0x3e05a8a8u, 0x3efdcf55u}, {0x3df6dbefu, 0xbefe222bu},
    {0x3eb58ec6u, 0xbeef5d39u}, {0x3f116cb1u, 0xbed2af12u}, {0x3f3f9e67u, 0xbea9c268u},
    {0x3f62ad3fu, 0xbe6df032u}, {0x3f788fa5u, 0xbdf50f2au}, {0x3f800000u, 0x00000000u},
    {0x3f788fa5u, 0x3df50f2au}, {0x3f62ad3fu, 0x3e6df032u}, {0x3f3f9e67u, 0x3ea9c268u},
    {0x3f116cb1u, 0x3ed2af12u}, {0x3eb58ec6u, 0x3eef5d39u}, {0x3df6dbefu, 0x3efe222bu},
    {0x3de54da2u, 0xbefe63ecu}, {0x3ea91a56u, 0xbef1a257u}, {0x3f083341u, 0xbed8c2ebu},
    {0x3f3504f3u, 0xbeb504f3u}, {0x3f58c2ebu, 0xbe883341u}, {0x3f71a257u, 0xbe291a56u},
    {0x3f7e63ecu, 0xbd654da2u}, {0x3f7e63ecu, 0x3d654da2u}, {0x3f71a257u, 0x3e291a56u},
    {0x3f58c2ebu, 0x3e883341u}, {0x3f3504f3u, 0x3eb504f3u}, {0x3f083341u, 0x3ed8c2ebu},
    {0x3ea91a56u, 0x3ef1a257u}, {0x3de54da2u, 0x3efe63ecu}, {0x3dd61305u, 0xbefe98fdu},
    {0x3e9e377au, 0xbef37871u}, {0x3f000000u, 0xbeddb3d7u}, {0x3f2b4c25u, 0xbebe3ebdu},
    {0x3f4f1bbdu, 0xbe967918u}, {0x3f69de1du, 0xbe503fc9u}, {0x3f7a67e2u, 0xbdd4e6cdu},
    {0x3f800000u, 0x00000000u}, {0x3f7a67e2u, 0x3dd4e6cdu}, {0x3f69de1du, 0x3e503fc9u},
    {0x3f4f1bbdu, 0x3e967918u}, {0x3f2b4c25u, 0x3ebe3ebdu}, {0x3f000000u, 0x3eddb3d7u},
    {0x3e9e377au, 0x3ef37871u}, {0x3dd61305u, 0x3efe98fdu}, {0x3dc8bd36u, 0xbefec46du},
    {0x3e94a031u, 0xbef4fa0bu}, {0x3ef15aeau, 0xbee1c598u}, {0x3f226799u, 0xbec5e403u},
    {0x3f45e403u, 0xbea26799u}, {0x3f61c598u, 0xbe715aeau}, {0x3f74fa0bu, 0xbe14a031u},
    {0x3f7ec46du, 0xbd48bd36u}, {0x3f7ec46du, 0x3d48bd36u}, {0x3f74fa0bu, 0x3e14a031u},
    {0x3f61c598u, 0x3e715aeau}, {0x3f45e403u, 0x3ea26799u}, {0x3f226799u, 0x3ec5e403u},
    {0x3ef15aeau, 0x3ee1c598u}, {0x3e94a031u, 0x3ef4fa0bu}, {0x3dc8bd36u, 0x3efec46du},
    {0x3dbcf732u, 0xbefee86fu}, {0x3e8c1d8eu, 0xbef63a35u}, {0x3ee437d1u, 0xbee5296cu},
    {0x3f1a4643u, 0xbecc4adbu}, {0x3f3d2fb0u, 0xbeac7751u}, {0x3f59a7d5u, 0xbe86c442u},
    {0x3f6eb680u, 0xbe38f4abu}, {0x3f7ba420u, 0xbdbc28d5u}, {0x3f800000u, 0x00000000u},
    {0x3f7ba420u, 0x3dbc28d5u}, {0x3f6eb680u, 0x3e38f4abu}, {0x3f59a7d5u, 0x3e86c442u},
    {0x3f3d2fb0u, 0x3eac7751u}, {0x3f1a4643u, 0x3ecc4adbu}, {0x3ee437d1u, 0x3ee5296cu},
    {0x3e8c1d8eu, 0x3ef63a35u}, {0x3dbcf732u, 0x3efee86fu}, {0x3db27eb6u, 0xbeff069eu},
    {0x3e8483eeu, 0xbef746eau}, {0x3ed8616cu, 0xbee803cau}, {0x3f12d5e8u, 0xbed1b3f3u},
    {0x3f3504f3u, 0xbeb504f3u}, {0x3f51b3f3u, 0xbe92d5e8u}, {0x3f6803cau, 0xbe58616cu},
    {0x3f7746eau, 0xbe0483eeu}, {0x3f7f069eu, 0xbd327eb6u}, {0x3f7f069eu, 0x3d327eb6u},
    {0x3f7746eau, 0x3e0483eeu}, {0x3f6803cau, 0x3e58616cu}, {0x3f51b3f3u, 0x3e92d5e8u},
    {0x3f3504f3u, 0x3eb504f3u}, {0x3f12d5e8u, 0x3ed1b3f3u}, {0x3ed8616cu, 0x3ee803cau},
    {0x3e8483eeu, 0x3ef746eau}, {0x3db27eb6u, 0x3eff069eu}, {0x3da91f5cu, 0xbeff2029u},
    {0x3e7b608cu, 0xbef82a9eu}, {0x3ecdab06u, 0xbeea701fu}, {0x3f0c04cbu, 0xbed6508bu},
    {0x3f2d6253u, 0xbebc5867u}, {0x3f4a051du, 0xbe9d3d0bu}, {0x3f612531u, 0xbe73af60u},
    {0x3f722114u, 0xbe263f02u}, {0x3f7c822du, 0xbda88b7cu}, {0x3f800000u, 0x00000000u},
    {0x3f7c822du, 0x3da88b7cu}, {0x3f722114u, 0x3e263f02u}, {0x3f612531u, 0x3e73af60u},
    {0x3f4a051du, 0x3e9d3d0bu}, {0x3f2d6253u, 0x3ebc5867u}, {0x3f0c04cbu, 0x3ed6508bu},
    {0x3ecdab06u, 0x3eea701fu}, {0x3e7b608cu, 0x3ef82a9eu}, {0x3da91f5cu, 0x3eff2029u},
    {0x3da0af2au, 0xbeff35f9u}, {0x3e6f0c4du, 0xbef8ed3cu}, {0x3ec3ef15u, 0xbeec835eu},
    {0x3f05c277u, 0xbeda46a0u}, {0x3f26423au, 0xbec2a9f7u}, {0x3f42a9f7u, 0xbea6423au},
    {0x3f5a46a0u, 0xbe85c277u}, {0x3f6c835eu, 0xbe43ef15u}, {0x3f78ed3cu, 0xbdef0c4du},
    {0x3f7f35f9u, 0xbd20af2au}, {0x3f7f35f9u, 0x3d20af2au}, {0x3f78ed3cu, 0x3def0c4du},
    {0x3f6c835eu, 0x3e43ef15u}, {0x3f5a46a0u, 0x3e85c277u}, {0x3f42a9f7u, 0x3ea6423au},
    {0x3f26423au, 0x3ec2a9f7u}, {0x3f05c277u, 0x3eda46a0u}, {0x3ec3ef15u, 0x3eec835eu},
    {0x3e6f0c4du, 0x3ef8ed3cu}, {0x3da0af2au, 0x3eff35f9u}, {0x3d990c17u, 0xbeff48c0u},
    {0x3e63dc87u, 0xbef994e0u}, {0x3ebb0dfbu, 0xbeee4dbeu}, {0x3f000000u, 0xbeddb3d7u},
    {0x3f1f9d07u, 0xbec8261cu}, {0x3f3ba94au, 0xbeae1fcdu}, {0x3f538462u, 0xbe9035beu},
    {0x3f66a5e5u, 0xbe5e2602u}, {0x3f74a06bu, 0xbe16ea26u}, {0x3f7d2404u, 0xbd989e89u},
    {0x3f800000u, 0x00000000u}, {0x3f7d2404u, 0x3d989e89u}, {0x3f74a06bu, 0x3e16ea26u},
    {0x3f66a5e5u, 0x3e5e2602u}, {0x3f538462u, 0x3e9035beu}, {0x3f3ba94au, 0x3eae1fcdu},
    {0x3f1f9d07u, 0x3ec8261cu}, {0x3f000000u, 0x3eddb3d7u}, {0x3ebb0dfbu, 0x3eee4dbeu},
    {0x3e63dc87u, 0x3ef994e0u}, {0x3d990c17u, 0x3eff48c0u}, {0x3d921a47u, 0xbeff5906u},
    {0x3e59aab7u, 0xbefa264cu}, {0x3eb2ecf8u, 0xbeefdbf0u}, {0x3ef56020u, 0xbee0af92u},
    {0x3f196a43u, 0xbeccf045u}, {0x3f3504f3u, 0xbeb504f3u}, {0x3f4cf045u, 0xbe996a43u},
    {0x3f60af92u, 0xbe756020u}, {0x3f6fdbf0u, 0xbe32ecf8u}, {0x3f7a264cu, 0xbdd9aab7u},
    {0x3f7f5906u, 0xbd121a47u}, {0x3f7f5906u, 0x3d121a47u}, {0x3f7a264cu, 0x3dd9aab7u},
    {0x3f6fdbf0u, 0x3e32ecf8u}, {0x3f60af92u, 0x3e756020u}, {0x3f4cf045u, 0x3e996a43u},
    {0x3f3504f3u, 0x3eb504f3u}, {0x3f196a43u, 0x3eccf045u}, {0x3ef56020u, 0x3ee0af92u},
    {0x3eb2ecf8u, 0x3eefdbf0u}, {0x3e59aab7u, 0x3efa264cu}, {0x3d921a47u, 0x3eff5906u},
    {0x3d8bc2aeu, 0xbeff6738u}, {0x3e5056c6u, 0xbefaa541u}, {0x3eab7557u, 0xbef13803u},
    {0x3eeb8da5u, 0xbee34c72u}, {0x3f13a152u, 0xbed124f0u}, {0x3f2ebbceu, 0xbebb1811u},
    {0x3f469504u, 0xbea18efbu}, {0x3f5abb3bu, 0xbe850374u}, {0x3f6ace5cu, 0xbe4bfb3au},
    {0x3f7681bfu, 0xbe0a22cdu}, {0x3f7d9d98u, 0xbd8b6f45u}, {0x3f800000u, 0x00000000u},
    {0x3f7d9d98u, 0x3d8b6f45u}, {0x3f7681bfu, 0x3e0a22cdu}, {0x3f6ace5cu, 0x3e4bfb3au},
    {0x3f5abb3bu, 0x3e850374u}, {0x3f469504u, 0x3ea18efbu}, {0x3f2ebbceu, 0x3ebb1811u},
    {0x3f13a152u, 0x3ed124f0u}, {0x3eeb8da5u, 0x3ee34c72u}, {0x3eab7557u, 0x3ef13803u},
    {0x3e5056c6u, 0x3efaa541u}, {0x3d8bc2aeu, 0x3eff6738u}, {0x3d85f213u, 0xbeff73afu},
    {0x3e47c5c2u, 0xbefb14beu}, {0x3ea493b7u, 0xbef26a03u}, {0x3ee273aau, 0xbee59974u},
    {0x3f0e39dau, 0xbed4db31u}, {0x3f28cae3u, 0xbec07893u}, {0x3f407893u, 0xbea8cae3u},
    {0x3f54db31u, 0xbe8e39dau}, {0x3f659974u, 0xbe6273aau}, {0x3f726a03u, 0xbe2493b7u},
    {0x3f7b14beu, 0xbdc7c5c2u}, {0x3f7f73afu, 0xbd05f213u}, {0x3f7f73afu, 0x3d05f213u},
    {0x3f7b14beu, 0x3dc7c5c2u}, {0x3f726a03u, 0x3e2493b7u}, {0x3f659974u, 0x3e6273aau},
    {0x3f54db31u, 0x3e8e39dau}, {0x3f407893u, 0x3ea8cae3u}, {0x3f28cae3u, 0x3ec07893u},
    {0x3f0e39dau, 0x3ed4db31u}, {0x3ee273aau, 0x3ee59974u}, {0x3ea493b7u, 0x3ef26a03u},
    {0x3e47c5c2u, 0x3efb14beu}, {0x3d85f213u, 0x3eff73afu}, {0x3d809851u, 0xbeff7eaeu},
    {0x3e3fe0e3u, 0xbefb772du}, {0x3e9e377au, 0xbef37871u}, {0x3ed9ffbeu, 0xbee7a2bfu},
    {0x3f092bf2u, 0xbed825e0u}, {0x3f232e38u, 0xbec5405bu}, {0x3f3a9db0u, 0xbeaf3e7bu},
    {0x3f4f1bbdu, 0xbe967918u}, {0x3f6055a2u, 0xbe76a86bu}, {0x3f6e05d5u, 0xbe3c7ad2u},
    {0x3f77f511u, 0xbdfea890u}, {0x3f7dfb3bu, 0xbd80575bu}, {0x3f800000u, 0x00000000u},
    {0x3f7dfb3bu, 0x3d80575bu}, {0x3f77f511u, 0x3dfea890u}, {0x3f6e05d5u, 0x3e3c7ad2u},
    {0x3f6055a2u, 0x3e76a86bu}, {0x3f4f1bbdu, 0x3e967918u}, {0x3f3a9db0u, 0x3eaf3e7bu},
    {0x3f232e38u, 0x3ec5405bu}, {0x3f092bf2u, 0x3ed825e0u}, {0x3ed9ffbeu, 0x3ee7a2bfu},
    {0x3e9e377au, 0x3ef37871u}, {0x3e3fe0e3u, 0x3efb772du}, {0x3d809851u, 0x3eff7eaeu},
}};

std::uint32_t FloatWord(float value) {
    return std::bit_cast<std::uint32_t>(value);
}

float WordFloat(std::uint32_t word) {
    return std::bit_cast<float>(word);
}

void Append(Tables& tables, Section section, std::initializer_list<std::uint32_t> row) {
    tables[section].insert(tables[section].end(), row.begin(), row.end());
}

std::uint32_t Count(const Tables& tables, Section section) {
    return static_cast<std::uint32_t>(tables[section].size() / kWidths[section]);
}

struct HalfEdges {
    std::vector<std::uint32_t> vertex, next, previous, face, parent, anchor;
    bool valid = true;

    explicit HalfEdges(std::uint32_t sectors) : anchor{0u, 1u} {
        for (std::uint32_t i = 0u; i < sectors; ++i) parent.push_back(i);
        for (std::uint32_t i = 0u; i < sectors; ++i) {
            const auto before = (i + sectors - 1u) % sectors;
            const auto after = (i + 1u) % sectors;
            Push({i, after}, {2u * after, 2u * before + 1u},
                 {2u * before, 2u * after + 1u}, {0u, 1u});
        }
    }

    void Push(std::array<std::uint32_t, 2u> vertices, std::array<std::uint32_t, 2u> successors,
              std::array<std::uint32_t, 2u> predecessors, std::array<std::uint32_t, 2u> faces) {
        vertex.insert(vertex.end(), vertices.begin(), vertices.end());
        next.insert(next.end(), successors.begin(), successors.end());
        previous.insert(previous.end(), predecessors.begin(), predecessors.end());
        face.insert(face.end(), faces.begin(), faces.end());
    }

    std::uint32_t NewVertex() {
        const auto id = static_cast<std::uint32_t>(parent.size());
        parent.push_back(id);
        return id;
    }

    std::uint32_t NewAlias(std::uint32_t source) {
        const auto id = static_cast<std::uint32_t>(parent.size());
        parent.push_back(parent[source]);
        return id;
    }

    std::uint32_t NextVertex(std::uint32_t h) const { return previous[h] ^ 1u; }

    std::vector<std::uint32_t> Loop(std::uint32_t first, bool around_vertex = false) {
        std::vector<std::uint32_t> result;
        auto h = first;
        for (std::size_t step = 0u; step <= vertex.size(); ++step) {
            if (h >= vertex.size() || std::find(result.begin(), result.end(), h) != result.end()) break;
            result.push_back(h);
            h = around_vertex ? NextVertex(h) : next[h];
            if (h == first) return result;
        }
        valid = false;
        return {};
    }

    std::vector<std::uint32_t> Corners(std::uint32_t f) {
        std::vector<std::uint32_t> result;
        for (const auto h : Loop(anchor[f])) result.push_back(vertex[h]);
        return result;
    }

    void Bridge(std::uint32_t a, std::uint32_t d, std::uint32_t new_vertex) {
        a ^= 1u;
        const auto e = static_cast<std::uint32_t>(vertex.size());
        auto p0 = previous[d], n1 = next[a];
        const auto old_vertex = vertex[n1];
        if (old_vertex != vertex[d]) { valid = false; return; }
        if (n1 == d) { p0 = e + 1u; n1 = e; }
        Push({new_vertex, old_vertex}, {d, n1}, {p0, a}, {face[d], face[a]});
        previous[d] = next[p0] = e;
        previous[n1] = next[a] = e + 1u;
        for (const auto tail : {e, e + 1u}) {
            const auto target = vertex[tail];
            for (const auto h : Loop(tail, true)) vertex[h] = target;
        }
    }

    void Split(std::uint32_t i0, std::uint32_t i1) {
        const auto p0 = previous[i0], p1 = previous[i1];
        const auto f0 = face[i0], f1 = static_cast<std::uint32_t>(anchor.size());
        if (f0 != face[i1] || i0 == i1) { valid = false; return; }
        const auto e = static_cast<std::uint32_t>(vertex.size());
        Push({vertex[i1], vertex[i0]}, {i0, i1}, {p1, p0}, {f0, f0});
        previous[i0] = next[p1] = e;
        previous[i1] = next[p0] = e + 1u;
        anchor[f0] = i0;
        anchor.push_back(i1);
        for (const auto h : Loop(i1)) face[h] = f1;
    }

    void Extrude(std::uint32_t cap) {
        const auto is_border = [&](std::uint32_t h) { return face[h] == cap && face[h ^ 1u] != cap; };
        std::vector<std::uint32_t> borders;
        const auto old_count = static_cast<std::uint32_t>(vertex.size());
        for (std::uint32_t h = 0u; h < old_count && valid; ++h) {
            if (!is_border(h)) continue;
            borders.push_back(h);
            auto q = NextVertex(h);
            std::size_t steps = 0u;
            while (!is_border(q ^ 1u) && steps++ < vertex.size()) q = NextVertex(q);
            if (steps > vertex.size()) { valid = false; return; }
            const auto created = NewVertex();
            Bridge(q, h, created);
        }
        for (const auto h : borders) Split(next[next[h]], previous[h]);
    }

    void FanCap(std::uint32_t f) {
        const auto edges = Loop(anchor[f]);
        if (edges.empty()) { valid = false; return; }
        const auto center = NewVertex();
        Bridge(NextVertex(edges[0]), edges[0], center);
        for (std::size_t i = 1u; i < edges.size(); ++i) Split(previous[previous[edges[i]]], edges[i]);
    }

    void CreaseUv(std::vector<bool> seam) {
        std::vector<bool> cut(vertex.size() / 2u, false);
        for (std::uint32_t h = 0u; h < vertex.size() && valid; h += 2u) {
            if (!seam[vertex[h]] || !seam[vertex[h ^ 1u]]) continue;
            for (auto k : {h, h ^ 1u}) {
                const auto ring = Loop(k, true);
                if (!std::any_of(ring.begin(), ring.end(), [&](auto e) { return cut[e / 2u]; })) continue;
                const auto old = vertex[k], alias = NewAlias(old);
                seam.push_back(seam[old]);
                std::size_t steps = 0u;
                do {
                    if (vertex[k] != old || steps++ > vertex.size()) { valid = false; return; }
                    vertex[k] = alias;
                    k = NextVertex(k);
                } while (!cut[k / 2u]);
            }
            cut[h / 2u] = true;
        }
    }
};

void AddFaces(Tables& tables, const std::vector<std::vector<std::uint32_t>>& faces) {
    for (const auto& polygon : faces) {
        Append(tables, Face, {Count(tables, Corner), static_cast<std::uint32_t>(polygon.size())});
        tables[Corner].insert(tables[Corner].end(), polygon.begin(), polygon.end());
        for (std::size_t i = 1u; i + 1u < polygon.size(); ++i)
            Append(tables, Triangle, {polygon[0], polygon[i], polygon[i + 1u]});
    }
}

bool BuildBox(std::uint32_t levels, Tables& tables, std::uint32_t& welded) {
    HalfEdges topology(4u);
    topology.Extrude(0u);
    if (!topology.valid || topology.parent.size() != 8u) return false;
    constexpr std::array<std::array<std::uint32_t, 3u>, 8u> seeds{{
        {1u, 0u, 0u}, {1u, 1u, 0u}, {0u, 1u, 0u}, {0u, 0u, 0u},
        {1u, 0u, 1u}, {1u, 1u, 1u}, {0u, 1u, 1u}, {0u, 0u, 1u}}};
    for (const auto& seed : seeds) tables[SeedKey].insert(tables[SeedKey].end(), seed.begin(), seed.end());
    tables[StencilOffset].push_back(0u);
    std::uint32_t first_row = 0u;
    for (std::uint32_t level = 0u; level < levels && topology.valid; ++level) {
        const auto old_vertices = static_cast<std::uint32_t>(topology.parent.size());
        const auto old_edges = static_cast<std::uint32_t>(topology.vertex.size());
        const auto old_faces = static_cast<std::uint32_t>(topology.anchor.size());
        std::vector<std::vector<std::uint32_t>> faces;
        for (std::uint32_t f = 0u; f < old_faces; ++f) {
            faces.push_back(topology.Corners(f));
            if (faces.back().size() != 4u) return false;
        }
        const auto term = [&](std::uint32_t index, double weight) {
            Append(tables, Term, {index, FloatWord(static_cast<float>(weight))});
        };
        const auto end_row = [&]() { tables[StencilOffset].push_back(Count(tables, Term)); };
        for (std::uint32_t v = 0u; v < old_vertices; ++v) {
            std::vector<std::uint32_t> ring;
            for (std::uint32_t h = 0u; h < old_edges; ++h) if (topology.vertex[h] == v) ring.push_back(h);
            if (ring.empty()) return false;
            const double n = static_cast<double>(ring.size());
            term(v, 1.0 - 2.0 / n);
            for (const auto h : ring) {
                term(topology.vertex[h ^ 1u], 1.0 / (n * n));
                for (const auto q : faces[topology.face[h]]) term(q, 1.0 / (4.0 * n * n));
            }
            end_row();
        }
        std::vector<std::uint32_t> centers, temp(old_faces, 0u);
        for (std::uint32_t f = 0u; f < old_faces; ++f) {
            centers.push_back(topology.NewVertex());
            for (const auto v : faces[f]) term(v, .25);
            end_row();
        }
        for (std::uint32_t h = 0u; h < old_edges; h += 2u) {
            const auto a = topology.vertex[h], b = topology.vertex[h ^ 1u];
            const auto f0 = topology.face[h], f1 = topology.face[h ^ 1u];
            const auto created = topology.NewVertex();
            term(a, .25); term(b, .25);
            for (const auto f : {f0, f1}) for (const auto v : faces[f]) term(v, .0625);
            end_row();
            topology.Bridge(topology.NextVertex(h ^ 1u), topology.next[h], created);
            temp[topology.face[h]] = h;
            temp[topology.face[h ^ 1u]] = topology.previous[h ^ 1u];
        }
        for (std::uint32_t f = 0u; f < old_faces; ++f) {
            const auto start = temp[f];
            auto edge = start;
            std::vector<std::uint32_t> cuts;
            do {
                edge = topology.next[edge];
                cuts.push_back(edge);
                edge = topology.next[edge];
                if (cuts.size() > topology.vertex.size()) return false;
            } while (edge != start);
            topology.Bridge(topology.NextVertex(cuts[0]), cuts[0], centers[f]);
            for (std::size_t i = 1u; i < cuts.size(); ++i) {
                const auto h = cuts[i];
                topology.Split(topology.previous[topology.previous[topology.previous[h]]], h);
            }
        }
        welded = static_cast<std::uint32_t>(topology.parent.size());
        Append(tables, Level, {old_vertices, welded, first_row, 0u});
        first_row += welded;
    }
    if (!topology.valid || welded > kMaximumWelded) return false;
    std::vector<std::vector<std::uint32_t>> faces;
    std::vector<std::vector<std::array<std::uint32_t, 2u>>> normals(welded);
    for (std::uint32_t f = 0u; f < topology.anchor.size(); ++f) {
        const auto polygon = topology.Corners(f);
        if (polygon.size() != 4u) return false;
        faces.push_back(polygon);
        for (std::size_t i = 0u; i < polygon.size(); ++i)
            normals[polygon[i]].push_back({polygon[(i + 1u) % 4u], polygon[(i + 3u) % 4u]});
    }
    tables[NormalStart].push_back(0u);
    for (std::uint32_t v = 0u; v < welded; ++v) {
        tables[Alias].push_back(v);
        for (const auto& pair : normals[v]) Append(tables, NormalPair, {pair[0], pair[1]});
        tables[NormalStart].push_back(Count(tables, NormalPair));
    }
    AddFaces(tables, faces);
    return topology.valid;
}

bool BuildSphere(std::uint32_t sectors, std::uint32_t stacks, Tables& tables, std::uint32_t& welded) {
    HalfEdges topology(sectors);
    for (std::uint32_t j = 0u; j < stacks; ++j) topology.Extrude(1u);
    const auto ring_count = sectors * (stacks + 1u);
    if (!topology.valid || topology.parent.size() != ring_count) return false;
    topology.FanCap(0u);
    topology.FanCap(1u);
    welded = ring_count + 2u;
    if (topology.parent.size() != welded || welded > kMaximumWelded) return false;
    std::vector<bool> seam(welded, false);
    seam[0] = seam[ring_count] = seam[ring_count + 1u] = true;
    for (std::uint32_t j = 1u; j <= stacks; ++j) seam[sectors * j + sectors - 1u] = true;
    topology.CreaseUv(seam);
    if (!topology.valid) return false;
    tables[Alias] = topology.parent;
    std::vector<std::uint32_t> last(topology.parent.size(), 0xffffffffu);
    for (std::uint32_t h = 0u; h < topology.vertex.size(); ++h) last[topology.vertex[h]] = h;
    tables[NormalStart].push_back(0u);
    for (std::uint32_t alias = 0u; alias < last.size(); ++alias) {
        if (last[alias] == 0xffffffffu) return false;
        std::vector<std::uint32_t> neighbors;
        for (const auto h : topology.Loop(last[alias], true))
            neighbors.push_back(topology.parent[topology.vertex[topology.next[h]]]);
        if (neighbors.empty()) return false;
        for (std::size_t i = 0u; i < neighbors.size(); ++i)
            Append(tables, NormalPair, {neighbors[i], neighbors[(i + 1u) % neighbors.size()]});
        tables[NormalStart].push_back(Count(tables, NormalPair));
    }
    std::vector<std::vector<std::uint32_t>> faces;
    for (std::uint32_t f = 0u; f < topology.anchor.size(); ++f) faces.push_back(topology.Corners(f));
    AddFaces(tables, faces);
    const auto ring_first = sectors * (sectors - 1u) / 2u - 3u;
    for (std::uint32_t i = 0u; i < sectors; ++i) {
        const auto& row = kRetainedCylinderRingWords[ring_first + i];
        Append(tables, Longitude, {row[0], row[1]});
    }
    const auto latitude_first = stacks * (stacks + 1u) / 2u - 10u;
    for (std::uint32_t i = 0u; i <= stacks; ++i) {
        const auto& row = kLatitudeWords[latitude_first + i];
        Append(tables, Latitude, {row[0], row[1]});
    }
    return topology.valid;
}

struct Geometry {
    const Tables& tables;
    std::vector<Vec3> positions;
    bool finite = true;

    float Stage(double value) {
        // A volatile binary32 store prevents reassociation/fused intermediates.
        volatile float rounded = static_cast<float>(value);
        const auto bits = FloatWord(static_cast<float>(rounded));
        const auto exponent = bits & 0x7f800000u;
        if (exponent == 0x7f800000u) { finite = false; return 0.0f; }
        return WordFloat(exponent ? bits : bits & 0x80000000u);
    }

    float Offset(float scaled, std::uint32_t raw) {
        // Never feed an admitted subnormal control into native FP arithmetic.
        const auto magnitude = raw & 0x7fffffffu;
        if (magnitude != 0u && magnitude < 0x00800000u)
            return (FloatWord(scaled) & 0x7fffffffu) == 0u ? WordFloat(raw & 0x80000000u) : scaled;
        return Stage(double(scaled) + WordFloat(raw));
    }

    Vec3 Subtract(const Vec3& a, const Vec3& b) {
        Vec3 result{};
        for (std::size_t i = 0u; i < result.size(); ++i) result[i] = Stage(double(a[i]) - b[i]);
        return result;
    }

    Vec3 Cross(const Vec3& a, const Vec3& b) {
        Vec3 result{};
        for (std::size_t i = 0u; i < result.size(); ++i) {
            const auto j = (i + 1u) % 3u, k = (i + 2u) % 3u;
            const auto positive = Stage(double(a[j]) * b[k]);
            const auto negative = Stage(double(a[k]) * b[j]);
            result[i] = Stage(double(positive) - negative);
        }
        return result;
    }

    float Squared(const Vec3& v) {
        const auto x = Stage(double(v[0]) * v[0]);
        const auto y = Stage(double(v[1]) * v[1]);
        const auto z = Stage(double(v[2]) * v[2]);
        return Stage(double(Stage(double(x) + y)) + z);
    }

    bool BoxPositions() {
        for (std::uint32_t i = 0u; i < Count(tables, SeedKey); ++i) {
            Vec3 p{};
            for (std::size_t k = 0u; k < p.size(); ++k) p[k] = Stage(double(tables[SeedKey][3u * i + k]) - .5);
            positions.push_back(p);
        }
        for (std::uint32_t level = 0u; level < Count(tables, Level); ++level) {
            const auto first = tables[Level][4u * level + 2u], count = tables[Level][4u * level + 1u];
            if (positions.size() != tables[Level][4u * level]) return false;
            std::vector<Vec3> output;
            for (auto row = first; row < first + count; ++row) {
                Vec3 value{};
                for (auto term = tables[StencilOffset][row]; term < tables[StencilOffset][row + 1u]; ++term) {
                    const auto source = tables[Term][2u * term];
                    const auto weight = WordFloat(tables[Term][2u * term + 1u]);
                    for (std::size_t k = 0u; k < value.size(); ++k) {
                        const auto product = Stage(double(positions[source][k]) * weight);
                        value[k] = Stage(double(value[k]) + product);
                    }
                }
                output.push_back(value);
            }
            positions = std::move(output);
        }
        return finite;
    }

    bool SpherePositions(std::uint32_t sectors, std::uint32_t stacks) {
        for (std::uint32_t j = 0u; j <= stacks; ++j) {
            const auto sine = WordFloat(tables[Latitude][2u * j]);
            const auto y = WordFloat(tables[Latitude][2u * j + 1u]);
            for (std::uint32_t k = 0u; k < sectors; ++k) {
                const auto angle = (k + (j ? 1u : 0u)) % sectors;
                positions.push_back({Stage(double(WordFloat(tables[Longitude][2u * angle])) * sine), y,
                                     Stage(double(WordFloat(tables[Longitude][2u * angle + 1u])) * sine)});
            }
        }
        const auto inverse = WordFloat(kCapInverseWords[sectors - 8u]);
        for (std::uint32_t cap = 0u; cap < 2u; ++cap) {
            Vec3 center{};
            for (std::uint32_t i = 0u; i < sectors; ++i) {
                const auto vertex = cap ? sectors * stacks + (2u * sectors - 2u - i) % sectors : i;
                for (std::size_t k = 0u; k < center.size(); ++k) {
                    const auto product = Stage(double(positions[vertex][k]) * inverse);
                    center[k] = Stage(double(center[k]) + product);
                }
            }
            positions.push_back(center);
        }
        return finite;
    }

    bool Validate(bool sphere, std::uint32_t sectors, std::uint32_t stacks) {
        if (!(sphere ? SpherePositions(sectors, stacks) : BoxPositions())) return false;
        for (const auto& p : positions) for (const auto value : p)
            if (!std::isfinite(value) || std::abs(value) > 128.0f) return false;
        const auto threshold = Stage(1e-20);
        for (std::uint32_t alias = 0u; alias < Count(tables, Alias); ++alias) {
            const auto& center = positions[tables[Alias][alias]];
            Vec3 accumulator{};
            for (auto row = tables[NormalStart][alias]; row < tables[NormalStart][alias + 1u]; ++row) {
                const auto a = Subtract(positions[tables[NormalPair][2u * row]], center);
                const auto b = Subtract(positions[tables[NormalPair][2u * row + 1u]], center);
                const auto aa = Squared(a), bb = Squared(b);
                const auto denominator = Stage(double(aa) * bb);
                if (!finite) return false;
                if (sphere && denominator <= threshold) continue;
                if (!sphere && std::min(aa, bb) < 0x1p-24f) return false;
                // Use a binary64 sqrt before the explicit binary32 reciprocal,
                // matching the admission model. It is not a GPU rsqrt claim.
                const auto inverse = Stage(sphere ? 1.0 / denominator : 1.0 / std::sqrt(double(denominator)));
                const auto cross = Cross(a, b);
                for (std::size_t k = 0u; k < accumulator.size(); ++k) {
                    const auto product = Stage(double(cross[k]) * inverse);
                    accumulator[k] = Stage(double(accumulator[k]) + product);
                }
            }
            const auto squared = Squared(accumulator);
            if (!finite || squared <= threshold || (!sphere && squared < 0x1p-12f)) return false;
            const auto inverse = Stage(1.0 / std::sqrt(double(squared)));
            for (const auto component : accumulator) {
                const auto normal = Stage(double(component) * inverse);
                if (!finite || std::abs(normal) > 4096.0f) return false;
            }
            if (sphere) {
                Vec3 p{};
                const auto scale = WordFloat(tables[Control][0]);
                for (std::size_t k = 0u; k < p.size(); ++k) {
                    const auto product = Stage(double(center[k]) * scale);
                    p[k] = Offset(product, tables[Control][1u + k]);
                }
                const auto x2 = Stage(double(p[0]) * p[0]), z2 = Stage(double(p[2]) * p[2]);
                if (!finite || Stage(double(x2) + z2) <= 0x1p-36f) return false;
                const auto angle = Stage(std::atan2(double(p[0]), double(p[2])));
                const auto quotient = Stage(double(angle) / Stage(6.283185307179586476925286766559));
                const auto u = Stage(.5 - double(quotient)), v = Stage(-double(p[1]));
                if (!finite || std::abs(u) > 4096.0f || std::abs(v) > 4096.0f) return false;
            }
        }
        for (std::uint32_t row = 0u; row < Count(tables, Triangle); ++row) {
            const auto& a = positions[tables[Alias][tables[Triangle][3u * row]]];
            const auto& b = positions[tables[Alias][tables[Triangle][3u * row + 1u]]];
            const auto& c = positions[tables[Alias][tables[Triangle][3u * row + 2u]]];
            if (Squared(Cross(Subtract(b, a), Subtract(c, a))) <= threshold || !finite) return false;
        }
        return finite;
    }
};

bool Failure(std::string* error, const char* message) {
    if (error) *error = std::string("retained prototype: ") + message;
    return false;
}

}  // namespace retained_prototype_detail

bool ReadRetainedPrototypeRecipe(const std::uint8_t* data, std::size_t size,
                                 RetainedPrototypeRecipeBinding* out, std::string* error) {
    using namespace retained_prototype_detail;
    if (out) *out = {};
    if (error) error->clear();
    if (!data || !out || size < kDataOffset + 16u || size > 8u * 1024u * 1024u || size % 4u)
        return Failure(error, "packet byte length or output pointer");
    std::array<std::uint32_t, 16u> header{};
    for (std::size_t i = 0u; i < header.size(); ++i) header[i] = ReadU32(data + 4u * i);
    const auto owner = header[2], ordinal = header[3], kind = header[4];
    const auto levels = header[5], sectors = header[6], stacks = header[7];
    if (header[0] != 0x31504752u || header[1] != 1u || !owner || header[12] != SectionCount ||
        header[13] || header[14] || header[15] || (kind != 1u && kind != 2u) || ordinal != kind + 1u)
        return Failure(error, "header magic/version/kind/ordinal/reserved words");
    if (ReadU32(data + 64u) != kDataOffset || ReadU32(data + 68u) != 1u)
        return Failure(error, "control section bounds");
    Tables tables;
    for (std::size_t i = 0u; i < 4u; ++i) tables[Control].push_back(ReadU32(data + kDataOffset + 4u * i));
    if (kind == 1u) {
        if (levels < 1u || levels > 3u || sectors || stacks ||
            std::any_of(tables[Control].begin(), tables[Control].end(), [](auto word) { return word != 0u; }))
            return Failure(error, "box subdivision or positive-zero control domain");
    } else {
        if (levels || sectors < 8u || sectors > 32u || stacks < 4u || stacks > 24u)
            return Failure(error, "sphere sector/stack domain");
        for (std::size_t i = 0u; i < tables[Control].size(); ++i) {
            const auto value = WordFloat(tables[Control][i]);
            if (!std::isfinite(value) || (i ? value < -1.0f || value > 1.0f : value < .25f || value > 8.0f))
                return Failure(error, "finite UV control domain");
        }
    }
    std::uint32_t welded = 0u;
    if (!(kind == 1u ? BuildBox(levels, tables, welded) : BuildSphere(sectors, stacks, tables, welded)))
        return Failure(error, "canonical topology reconstruction");
    const auto triangles = Count(tables, Triangle), aliases = Count(tables, Alias);
    std::size_t cursor = kDataOffset;
    for (std::size_t section = 0u; section < SectionCount; ++section) {
        const auto count = tables[section].size() / kWidths[section];
        if (tables[section].size() % kWidths[section] || cursor > size ||
            ReadU32(data + 64u + 8u * section) != cursor ||
            ReadU32(data + 68u + 8u * section) != count ||
            tables[section].size() > (size - cursor) / 4u)
            return Failure(error, "noncanonical directory or section size");
        for (const auto word : tables[section]) {
            if (ReadU32(data + cursor) != word) return Failure(error, "noncanonical procedural section word");
            cursor += 4u;
        }
    }
    if (cursor != size || header[8] != triangles || header[9] != welded || header[10] != aliases || header[11] != size)
        return Failure(error, "noncanonical header counts or trailing bytes");
    Geometry geometry{tables, {}, true};
    if (!geometry.Validate(kind == 2u, sectors, stacks))
        return Failure(error, "finite geometry, normal or UV admission");
    *out = {owner, ordinal, kind, triangles, welded, aliases, static_cast<std::uint32_t>(size)};
    return true;
}
