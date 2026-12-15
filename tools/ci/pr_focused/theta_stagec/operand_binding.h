#pragma once

// The disposable witness uses two immutable ordinary Grid packages.
#include "package/nwp_format.h"

#include <array>
#include <cstddef>
#include <cstdint>
#include <string_view>
#include <vector>

namespace nw::player::theta_stagec_proof {

struct OperandIdentity {
    std::size_t bytes;
    std::string_view sha256;
    std::string_view compiler_fingerprint;
    std::string_view profile_fingerprint;
};

inline constexpr std::string_view kOperandDxcVersion =
    "libdxcompiler.so: 1.8(dev;4662-416fab6b); libdxil.so: 1.8";
inline constexpr std::string_view kOperandDxcIdentity =
    "dxc:libdxcompiler.so: 1.8(dev;4662-416fab6b); libdxil.so: 1.8";
inline constexpr std::array kOperands{
    OperandIdentity{1322288u, "2816911161c2a1d81bf829bb1915c127720982f7eb6575e0a38affd86322bc32",
                    "sha256:v1:dea68b6b909e992f8650669f3db41edccd0d99a92fd8aee52ced2d4c5a8ba799",
                    "sha256:v1:805422a2b14148e245da3defe34fe3f4249e834b5a483b2c4d4dca46be63199d"},
    OperandIdentity{1563318u, "7ac025c08f21dc37a32098e82759d42ebc7d886621e67d36ce256d8290ba3ff4",
                    "sha256:v1:3f9590408dd7a32b0512ba84c8b2bdf30bbeafb06c7550aad01d1daaa80f3a55",
                    "sha256:v1:d1c42d4961a0fb5f0bda3bbb49b604cec84e60a4fe2ccb7137b2385664cd81e7"},
};

constexpr const OperandIdentity* FindOperand(int version) noexcept {
    return version == 14 || version == 15 ? &kOperands[static_cast<std::size_t>(version - 14)] : nullptr;
}

inline bool HasOperandProvenance(const package::Package& model, const OperandIdentity& expected) noexcept {
    const auto& cap = model.capability;
    return model.flags == 0u && !model.dev_metadata &&
           cap.toolchain_dxc_version == kOperandDxcVersion && cap.toolchain_identity == kOperandDxcIdentity &&
           cap.compiler_fingerprint == expected.compiler_fingerprint && cap.profile_fingerprint == expected.profile_fingerprint;
}

inline bool DecodeOperand(int version, const std::uint8_t* bytes, std::size_t size,
                          package::Package& model, std::vector<package::Diagnostic>& diagnostics) {
    const auto* expected = FindOperand(version);
    if (!expected || !bytes || size != expected->bytes || package::Sha256Hex(bytes, size) != expected->sha256) {
        diagnostics.push_back({"theta_operand_identity", "expected the exact ordinary Theta Grid operand", "", 0u, false});
        return false;
    }
    // Keep the stock bounded decoder and reject authoring metadata here too.
    if (!package::DecodePackage(bytes, size, model, diagnostics, /*allow_dev=*/false,
                                package::kMaxPackageBytes, package::kMaxSectionBytes, /*verify_integrity=*/true))
        return false;
    if (!HasOperandProvenance(model, *expected)) {
        diagnostics.push_back({"theta_operand_provenance", "expected the preserved flags-zero operand and CAP provenance", "", 0u, false});
        return false;
    }
    return true;
}

} // namespace nw::player::theta_stagec_proof
