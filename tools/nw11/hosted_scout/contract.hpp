// Diagnostic-only E0 producer. The verifier obtains its expected origin independently.
#pragma once
#include <charconv>
#include <cstddef>
#include <cstdint>
#include <iomanip>
#include <optional>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace nw160 {
using U32 = std::uint32_t;
struct Error : std::runtime_error { using std::runtime_error::runtime_error; };
inline void need(bool ok, const char* stage) { if (!ok) throw Error(stage); }
inline bool failed(U32 hr) { return (hr & 0x80000000u) != 0; }

struct Origin {
    std::string source, tree, plan, pe;
    std::uint64_t job, run, attempt;
};
inline std::string digest(const std::string& s, std::size_t n) {
    need(s.size() == n && s.find_first_not_of("0123456789abcdef") == std::string::npos, "origin.digest");
    return s;
}
inline std::uint64_t number(const std::string& s) {
    std::uint64_t n{};
    const auto parsed = std::from_chars(s.data(), s.data() + s.size(), n);
    need(parsed.ec == std::errc{} && parsed.ptr == s.data() + s.size() && n && s.front() != '0', "origin.number");
    return n;
}
inline Origin origin(int argc, char** argv) {
    need(argc == 8, "origin.arity");
    return {digest(argv[1],40),digest(argv[2],40),digest(argv[3],64),digest(argv[7],64),
            number(argv[4]),number(argv[5]),number(argv[6])};
}

struct Adapter { U32 hi{}, lo{}, vendor{}, device{}; bool software{}; };
inline std::string luid(U32 hi, U32 lo) {
    std::ostringstream s;
    s << std::hex << std::setfill('0') << std::setw(8) << hi << ':' << std::setw(8) << lo;
    return s.str();
}
inline void adapter(std::ostream& s, const Adapter& a) {
    s << "{\"luid\":\"" << luid(a.hi,a.lo) << "\",\"software\":" << (a.software?"true":"false")
      << ",\"vendor_id\":" << a.vendor << ",\"device_id\":" << a.device << '}';
}
struct Query { U32 hr{}, value{}; };
enum class Feature { sm, mesh, ray };
inline bool known(Feature f, U32 v) {
    if (f == Feature::sm) return v == 0x51 || (v >= 0x60 && v <= 0x65);
    if (f == Feature::mesh) return v == 0 || v == 10;
    return v == 0 || v == 10 || v == 11 || v == 12;
}
inline void check_query(Feature f, Query q) {
    // Genuine API failures remain typed E0 observations with a null value.
    if (failed(q.hr) || (q.hr == 0 && known(f,q.value))) return;
    const char* name = f == Feature::sm ? "shader_model" :
                       f == Feature::mesh ? "options7.mesh_tier" : "options5.ray_tier";
    std::ostringstream s;
    s << "query." << name << " HRESULT=0x" << std::hex << std::setfill('0') << std::setw(8) << q.hr;
    if (q.hr == 0) s << " unknown_enum=0x" << std::setw(8) << q.value;
    else s << " unexpected_status"; // Non-S_OK output is not valid evidence.
    throw Error(s.str());
}
inline void query(std::ostream& s, const std::optional<Query>& q) {
    if (!q) { s << "null"; return; }
    s << "{\"hr\":" << q->hr << ",\"value\":";
    if (failed(q->hr)) s << "null"; else s << q->value;
    s << '}';
}
inline const char* outcome(const std::optional<Query>& sm, const std::optional<Query>& tier, U32 minimum) {
    if (!sm || !tier || failed(sm->hr) || failed(tier->hr)) return "SCOUT_INDETERMINATE";
    return sm->value == 0x65 && tier->value >= minimum ? "SCOUT_CAPABLE" : "SCOUT_QUERIED_ABSENT";
}

template<class Source>
std::string collect(Source& api, const Origin& o) {
    const Adapter warp = api.warp();
    need(warp.software && (warp.hi || warp.lo), "warp.descriptor");
    std::vector<Adapter> rows;
    bool matched = false;
    for (U32 i=0;; ++i) {
        const auto candidate = api.next(i);  // nullopt ONLY for DXGI_ERROR_NOT_FOUND
        if (!candidate) break;
        const Adapter a = *candidate;
        need(rows.size() < 16 && (a.hi || a.lo), "enumeration.limit_or_luid");
        for (const auto& seen : rows)
            need(seen.hi != a.hi || seen.lo != a.lo, "enumeration.duplicate_luid");
        if (a.hi == warp.hi && a.lo == warp.lo) {
            need(a.software && a.vendor == warp.vendor && a.device == warp.device, "enumeration.warp_mismatch");
            matched = true;
        }
        rows.push_back(a);
    }
    need(matched, "enumeration.warp_missing");
    const auto hr = api.create_fl12();
    need(hr == 0 || failed(hr), "device.unexpected_success_code");
    std::optional<Query> sm, mesh, ray;
    if (hr == 0) {
        const auto id = api.device_luid();
        need(id.first == warp.hi && id.second == warp.lo, "device.luid_mismatch");
        const auto get = [&](Feature f) {
            const Query q = api.feature(f);
            check_query(f,q);
            return q;
        };
        sm=get(Feature::sm); mesh=get(Feature::mesh); ray=get(Feature::ray);
    }

    std::ostringstream s;
    s << "{\"format\":\"nw11-warp-scout.v1\",\"origin\":{\"repository\":\"Bateriusz/nodewerk\","
      << "\"source\":\"" << o.source << "\",\"tree\":\"" << o.tree << "\",\"plan_sha256\":\"" << o.plan
      << "\",\"job\":" << o.job << ",\"run\":" << o.run << ",\"attempt\":" << o.attempt
      << ",\"scout_pe_sha256\":\"" << o.pe << "\"},\"warp\":";
    adapter(s,warp); s << ",\"adapters\":[";
    for (std::size_t i=0;i<rows.size();++i) { if (i) s << ','; adapter(s,rows[i]); }
    s << "],\"device\":{\"fl12_create_hr\":" << hr << ",\"luid\":";
    if (hr == 0) s << '"' << luid(warp.hi,warp.lo) << '"'; else s << "null";
    s << "},\"queries\":{\"shader_model\":"; query(s,sm); s << ",\"mesh_tier\":"; query(s,mesh);
    s << ",\"ray_tier\":"; query(s,ray);
    s << "},\"outcomes\":{\"mesh\":\"" << outcome(sm,mesh,10) << "\",\"ray\":\"" << outcome(sm,ray,11) << "\"}}\n";
    auto result=s.str();
    need(result.size() <= 4096, "output.size");
    return result;
}
} // namespace nw160
