// An unregistered CPU-only cross-reader harness. Do not execute package code.
#include "nwp_frame_color_resolve.h"

#include <algorithm>
#include <fstream>
#include <iostream>

namespace nwpk = nw::package;
namespace resolve = nwpk::frame_color_resolve;

// Built only in the temporary fixture translation unit.
namespace nw::package {
bool DecodeResolveFixtureRecords(const std::uint8_t*, std::size_t, Package&,
    std::vector<Diagnostic>&, bool, std::size_t, std::size_t, bool);
}

int main(int argc, char** argv) {
    if (argc < 3 || argc % 2 == 0) return 2;
    for (int i = 1; i < argc; i += 2) {
        const std::string_view expected = argv[i];
        if (expected != "neutral" && expected != "legacy" && expected != "invalid" && expected != "checksum" &&
            expected != "early-cap") return 2;
        std::ifstream input(argv[i + 1], std::ios::binary | std::ios::ate);
        const auto size = input.tellg();
        if (size <= 0 || size > static_cast<std::streamoff>(nwpk::kMaxPackageBytes)) return 2;
        std::vector<std::uint8_t> bytes(static_cast<std::size_t>(size));
        input.seekg(0);
        if (!input.read(reinterpret_cast<char*>(bytes.data()), size)) return 2;
        nwpk::Package package;
        std::vector<nwpk::Diagnostic> diagnostics;
        const bool stock = nwpk::DecodePackage(bytes.data(), bytes.size(), package, diagnostics, true);
        auto stock_unknown = [&] {
            return std::any_of(diagnostics.begin(), diagnostics.end(),
                               [](const auto& d) { return d.code == "package_pass_family_unknown"; });
        };
        bool fixture_stock = stock;
        if (expected == "neutral" || expected == "invalid") {
            if (stock || !stock_unknown() || package.flags == 0 || !package.parameters.empty()) {
                std::cerr << argv[i + 1] << ": stock did not stop at the unregistered RES family\n";
                for (const auto& diagnostic : diagnostics) std::cerr << diagnostic.code << ' ';
                std::cerr << '\n';
                return 1;
            }
            diagnostics.clear();
            fixture_stock = nwpk::DecodeResolveFixtureRecords(bytes.data(), bytes.size(), package,
                diagnostics, true, nwpk::kMaxPackageBytes, nwpk::kMaxSupportedSectionBytes, true);
        }
        resolve::NeutralOwnership proof{};
        std::string reason;
        const auto status = resolve::ValidateNeutral(package, proof, reason);
        const auto count = std::count_if(package.parameters.begin(), package.parameters.end(), resolve::IsMetadataOnly);
        // Until wiring, the stock reader's generic semantic admission must
        // reject neutral inputs. flags==0 witnesses reaching the full decoded
        // record model, after successful envelope/checksum checks.
        bool valid;
        if (expected == "neutral") {
            valid = status == resolve::Admission::Neutral && !stock && !fixture_stock && package.flags == 0 && count == 1 &&
                proof.selector > 1 && proof.producer_color == proof.views[0].producer &&
                proof.views[0].color != proof.views[1].color &&
                proof.resolve_start < proof.material_reads[0] && proof.material_reads[0] < proof.material_reads[1];
            // CAP's stock fingerprint guard runs before the RES reader. Check
            // the companion's independent model guard without bypassing it.
            auto wrong_cap = package;
            auto& hex = wrong_cap.capability.profile_fingerprint.back();
            hex = hex == '0' ? '1' : '0';
            resolve::NeutralOwnership bad_proof{};
            std::string bad_reason;
            valid = valid && resolve::ValidateNeutral(wrong_cap, bad_proof, bad_reason) ==
                resolve::Admission::Invalid && bad_proof.selector == 0 && !bad_reason.empty();
        } else if (expected == "legacy") {
            valid = status == resolve::Admission::Legacy && stock && count == 0 && reason.empty();
        } else if (expected == "checksum" || expected == "early-cap") {
            const auto code = expected == "checksum" ? "package_checksum_mismatch" : "package_profile_fingerprint_mismatch";
            valid = !stock && status == resolve::Admission::Legacy && package.parameters.empty() &&
                std::any_of(diagnostics.begin(), diagnostics.end(), [&](const auto& d) { return d.code == code; });
        } else {
            // Each semantic mutation must reach the new owner with real stock
            // decoded records; an old envelope error is not proof of rejection.
            valid = !stock && !fixture_stock && status == resolve::Admission::Invalid && package.flags == 0 &&
                package.parameters.size() == 2 && !reason.empty() && proof.selector == 0;
        }
        if (!valid) {
            std::cerr << argv[i + 1] << ": expected=" << expected << " stock=" << stock <<
                " classification=" << static_cast<int>(status) << " flags=" << package.flags <<
                " metadata=" << count << " reason=" << reason << '\n';
            for (const auto& diagnostic : diagnostics) std::cerr << diagnostic.code << ' ';
            std::cerr << '\n';
            return 1;
        }
        std::cout << expected << " | " << argv[i + 1] << " | " <<
            (reason.empty() ? (stock ? "stock-accepted" : expected == "neutral" ?
                "not registered in stock admission" : "rejected before record admission") : reason) << '\n';
    }
}
