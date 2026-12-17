// An unregistered CPU-only cross-reader harness. Do not execute package code.
#include "nwp_frame_color_resolve.h"
#include "nwp_frame_color_digest.h"

#include <algorithm>
#include <fstream>
#include <iostream>

namespace nwpk = nw::package;
namespace resolve = nwpk::frame_color_resolve;

namespace {

bool PublishedDigestVectors() {
    namespace digest = nwpk::frame_color_resolve::detail;
    auto bytes = [](std::string_view value) {
        return digest::Bytes(reinterpret_cast<const std::uint8_t*>(value.data()), value.size());
    };
    auto hex = [](const digest::Digest& value) {
        return nwpk::BytesToHex(value.data(), value.size());
    };
    // RFC 1321 A.5; SHA-256 standard empty/abc/56-byte message examples.
    const std::array empty{bytes("")};
    const std::array abc{bytes("a"), bytes(""), bytes("bc")};
    const std::array md5_80{bytes("1234567890123456789012345678901234567890"),
                           bytes("1234567890123456789012345678901234567890")};
    const std::array sha_56{bytes("abcdbcdecdefdefgefghfghighij"),
                            bytes("hijkijkljklmklmnlmnomnopnopq")};
    return hex(digest::PlainDigest<digest::Md5>(empty)) == "d41d8cd98f00b204e9800998ecf8427e" &&
        hex(digest::PlainDigest<digest::Md5>(abc)) == "900150983cd24fb0d6963f7d28e17f72" &&
        hex(digest::PlainDigest<digest::Md5>(md5_80)) == "57edf4a22be3c955ac49da2e2107b67a" &&
        hex(digest::PlainDigest<digest::Sha256>(empty)) == "e3b0c44298fc1c149afbf4c8996fb924" &&
        hex(digest::PlainDigest<digest::Sha256>(abc)) == "ba7816bf8f01cfea414140de5dae2223" &&
        hex(digest::PlainDigest<digest::Sha256>(sha_56)) == "248d6a61d20638b8e5c026930c3e6039";
}

} // namespace

int main(int argc, char** argv) {
    if (argc < 3 || argc % 2 == 0) return 2;
    if (!PublishedDigestVectors()) {
        std::cerr << "Published MD5/SHA-256 check vectors failed\n";
        return 1;
    }
    std::cout << "Published MD5/SHA-256 check vectors: 6 passed\n";
    for (int i = 1; i < argc; i += 2) {
        const std::string_view expected = argv[i];
        if (expected != "neutral" && expected != "legacy" && expected != "legacy-orphan" &&
            expected != "invalid" && expected != "checksum" && expected != "early-cap" && expected != "overlap" &&
            expected != "cap-closure" && expected != "envelope" && !expected.starts_with("wire-")) return 2;
        std::ifstream input(argv[i + 1], std::ios::binary | std::ios::ate);
        const auto size = input.tellg();
        if (size <= 0 || size > static_cast<std::streamoff>(nwpk::kMaxPackageBytes)) return 2;
        std::vector<std::uint8_t> bytes(static_cast<std::size_t>(size));
        input.seekg(0);
        if (!input.read(reinterpret_cast<char*>(bytes.data()), size)) return 2;
        nwpk::Package release_model, development_model;
        std::vector<nwpk::Diagnostic> release_diagnostics, development_diagnostics, tools_diagnostics;
        const bool stock_release = nwpk::DecodePackage(bytes.data(), bytes.size(), release_model,
                                                       release_diagnostics, false);
        const bool stock_development = nwpk::DecodePackage(bytes.data(), bytes.size(), development_model,
                                                           development_diagnostics, true);
        const bool tools = resolve::ValidateDevelopmentBytes(bytes.data(), bytes.size(), tools_diagnostics);
        auto contains = [](const auto& items, std::string_view code, std::string_view message = {}) {
            return std::any_of(items.begin(), items.end(), [&](const auto& d) {
                return d.code == code && d.message.find(message) != std::string::npos;
            });
        };
        bool valid;
        if (expected == "neutral") {
            std::vector<nwpk::Diagnostic> ordinary_write_diagnostics;
            // Do not republish even the closed family-bearing record prefix
            // that ordinary decode retained while rejecting the input.
            const auto blocked_write = nwpk::EncodePackage(development_model, ordinary_write_diagnostics);
            valid = tools && tools_diagnostics.empty() && !stock_release && !stock_development &&
                contains(release_diagnostics, "package_pass_family_unknown") &&
                contains(development_diagnostics, "package_pass_family_unknown") &&
                development_model.parameters.empty() && blocked_write.empty() &&
                contains(ordinary_write_diagnostics, "package_pass_family_unknown");
        } else if (expected == "legacy" || expected == "legacy-orphan") {
            valid = !tools && !tools_diagnostics.empty() && stock_release && stock_development &&
                !resolve::HasMarkers(release_model);
            if (expected == "legacy-orphan") {
                std::vector<nwpk::Diagnostic> write_diagnostics;
                const auto canonical = nwpk::EncodePackage(release_model, write_diagnostics);
                valid = valid && !canonical.empty() && canonical.size() < bytes.size() && write_diagnostics.empty();
            }
        } else {
            valid = !tools && !tools_diagnostics.empty() && !stock_release && !stock_development;
            if (expected.starts_with("wire-")) {
                const auto reason = expected == "wire-inst" ? "embedded instruction count" :
                    expected == "wire-slots" ? "blob table count" :
                    expected == "wire-records" ? "embedded blob-owner record count" :
                    expected == "wire-index" ? "blob owner references a missing slot" :
                    expected == "wire-id" ? "blob owner ID is zero or repeated" :
                    expected == "wire-bindings" ? "root binding count outside its closed contract" :
                    "unreferenced neutral blob slot";
                valid = valid && tools_diagnostics.size() == 1 &&
                    contains(tools_diagnostics, "package_frame_color_resolve_wire", reason);
            } else if (expected == "cap-closure") {
                valid = valid && (contains(tools_diagnostics, "package_capability_contradictory") ||
                                  contains(tools_diagnostics, "package_capability_instruction_mismatch"));
            } else if (expected == "overlap") {
                valid = valid && contains(tools_diagnostics, "package_frame_color_resolve",
                                          "repeated or overlapping neutral DXIL chunk ranges");
            } else if (expected == "checksum") {
                valid = valid && contains(tools_diagnostics, "package_checksum_mismatch");
            } else if (expected == "early-cap") {
                valid = valid && contains(tools_diagnostics, "package_profile_fingerprint_mismatch");
            } else if (expected == "envelope") {
                valid = valid && contains(tools_diagnostics, "package_frame_color_resolve",
                                          "unextended NWP 1.0 development bytes");
            }
        }
        if (!valid) {
            std::cerr << argv[i + 1] << ": expected=" << expected << " tools=" << tools
                      << " ordinary=" << stock_release << '/' << stock_development << '\n';
            for (const auto& d : tools_diagnostics) std::cerr << "tools: " << d.code << " " << d.message << '\n';
            for (const auto& d : development_diagnostics) std::cerr << "ordinary: " << d.code << " " << d.message << '\n';
            return 1;
        }
        std::cout << expected << " | " << argv[i + 1] << " | tools=" << tools
                  << " ordinary=" << stock_release << '/' << stock_development << '\n';
    }
}
