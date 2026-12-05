#pragma once

// The optional root extends the authenticated whole-film Common root without
// moving any existing parameter, changing its flags or reinterpreting a table.
#include "package/nwp_format.h"
#include <array>
#include <cstdint>
#include <string_view>

namespace nw::player::whole_dxr {
enum class RootKind { Constants, UavTable, SrvTable, RootSrv };
struct RootBindingSpec {
    RootKind kind;
    std::uint32_t slot, space, count;
};
inline constexpr std::uint32_t kWholeCommonRootId=1u;
inline constexpr std::uint32_t kCommonRootParameterCount=4u;
inline constexpr std::uint32_t kTlasRootParameter=4u, kParentsRootParameter=5u;
inline constexpr std::array<RootBindingSpec,6> kWholeDxrBindings{{
    {RootKind::Constants,0u,0u,4u},
    {RootKind::UavTable,0u,0u,1u},
    {RootKind::SrvTable,0u,0u,1u},
    {RootKind::UavTable,1u,0u,1u},
    {RootKind::RootSrv,1u,0u,1u},
    {RootKind::RootSrv,2u,0u,1u},
}};
constexpr std::uint32_t WholeDxrRootCost(std::size_t count) {
    std::uint32_t cost=0;
    for(std::size_t i=0;i<count;++i) {
        const auto& binding=kWholeDxrBindings[i];
        cost+=binding.kind==RootKind::Constants?binding.count:binding.kind==RootKind::RootSrv?2u:1u;
    }
    return cost;
}
static_assert(WholeDxrRootCost(kCommonRootParameterCount)==7u);
static_assert(WholeDxrRootCost(kWholeDxrBindings.size())==11u);
static_assert(kWholeDxrBindings[kTlasRootParameter].kind==RootKind::RootSrv &&
              kWholeDxrBindings[kParentsRootParameter].kind==RootKind::RootSrv);

inline bool ExactWholeCommonRoot(const package::RootSignatureRecord& record) {
    constexpr std::array<std::string_view,4> names{"params","output","input","film_prepared"};
    constexpr std::array<std::string_view,4> usages{"cbv","uav","srv","uav"};
    if(record.root_signature_id!=kWholeCommonRootId || record.family!="compute.math_noise" ||
       record.convention!="compute.math_noise.v1" ||
       record.dword_cost!=WholeDxrRootCost(kCommonRootParameterCount) ||
       record.bindings.size()!=kCommonRootParameterCount) return false;
    std::array<bool,4> seen{};
    for(const auto& item:record.bindings) {
        const auto i=item.root_parameter;
        if(i>=seen.size() || seen[i] || item.name!=names[i] || item.usage!=usages[i] ||
           item.slot!=kWholeDxrBindings[i].slot || item.space!=kWholeDxrBindings[i].space) return false;
        seen[i]=true;
    }
    // Bind the recipe to the actual archived Common bytes, not just to the
    // names in a redundant manifest. The ordinary emitter's V1 root has no
    // flags/static samplers; it preserves the authored table/constant order.
    return record.blob==package::MakeRootSignatureBlob(record.family,record.bindings,0u);
}
} // namespace nw::player::whole_dxr
