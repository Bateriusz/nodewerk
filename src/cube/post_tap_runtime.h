#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

namespace cube::post_tap {

inline constexpr std::uint32_t kWidth=3840u,kHeight=2160u;
inline constexpr std::uint64_t kPixels=std::uint64_t{kWidth}*kHeight,kPrepared=368u;
inline constexpr std::uint64_t kNormalBase=kPrepared,kTagBase=kPrepared+12u*kPixels;
inline constexpr std::uint64_t kTapBase=kTagBase+4u*kPixels;
inline constexpr std::size_t kRecordWords=96u;
inline constexpr std::size_t kArithmeticBranch=35u,kArithmeticFinalRed=66u;
inline constexpr std::uint64_t kRecordBytes=4u*kRecordWords;
inline constexpr std::uint32_t kMagic=0x4e573231u,kVersion=1u;
static_assert(kTapBase==132710768u);

enum class Role : std::uint32_t { Fused, Producer, Consumer };
enum class Tier : std::uint32_t { Inputs, Arithmetic };
struct Site {
    std::uint32_t x,y,channel,fused,split;
    constexpr std::uint64_t pixel() const noexcept { return std::uint64_t{y}*kWidth+x; }
};
inline constexpr std::array kAA{Site{14u,0u,0u,0x3ea10769u,0x3ea1076au}};
inline constexpr std::array kAB{Site{1251u,133u,4u,0xbeb51c2au,0x3f6c2739u},
                                Site{8u,2u,3u,0x409484c8u,0x409484c7u}};
inline constexpr std::uint32_t kRequiredWarpRows=136u;
static_assert(kAA[0].y<kRequiredWarpRows && kAB[0].y<kRequiredWarpRows && kAB[1].y<kRequiredWarpRows);

using FinalWords=std::array<std::uint32_t,7>;
using Packet=std::array<std::uint32_t,8>;
using Record=std::array<std::uint32_t,kRecordWords>;
inline constexpr std::array kRoles{Role::Fused,Role::Producer,Role::Consumer};
inline constexpr std::array kDirectFields{8u,9u,14u,15u,16u,17u,18u,19u,23u,24u,25u};
inline constexpr std::size_t RecordIndex(Role role) noexcept {
    return static_cast<std::size_t>(role);
}
inline constexpr std::uint64_t RecordOffset(std::size_t site,Role role) noexcept {
    return kTapBase+(site*kRoles.size()+RecordIndex(role))*kRecordBytes;
}
inline constexpr bool ValidRecord(const Record& record,std::size_t index,const Site& site,
                                  Role role,Tier tier) noexcept {
    return record[0]==kMagic && record[1]==kVersion && record[2]==RecordIndex(role) &&
        record[3]==index && record[4]==site.x && record[5]==site.y && record[6]==1u &&
        record[7]==static_cast<std::uint32_t>(tier) &&
        record[8]<=1u && record[9]<=1u &&
        (role!=Role::Fused || record[10]==0xffffffffu) &&
        (role!=Role::Consumer || record[12]==0u);
}
inline constexpr bool SameDirectInputs(const Record& a,const Record& b) noexcept {
    if (a[6]!=1u || b[6]!=1u) return false;
    for (const auto i:kDirectFields) if (a[i]!=b[i]) return false;
    return true;
}
inline constexpr bool ValidArithmetic(const Record& record,const FinalWords& observed) noexcept {
    return (record[kArithmeticBranch]==1u || record[kArithmeticBranch]==2u) &&
        record[kArithmeticFinalRed]==observed[0];
}
inline constexpr bool Reproduced(const Site& site,const FinalWords& fused,
                                 const FinalWords& split) noexcept {
    return fused[site.channel]==site.fused && split[site.channel]==site.split;
}
} // namespace cube::post_tap
