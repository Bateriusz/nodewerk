#pragma once

// CPU-only companion for the versioned direct development frame resolve.
// Not registered in the native package reader/player or shipping pipeline.
#include "nwp_format.h"

namespace nw::package::frame_color_resolve {

inline constexpr std::string_view kFamily = "graphics.nw06.frame_color_resolve";
inline constexpr std::string_view kConvention = "graphics.nw06.frame_color_resolve.v1";
inline constexpr std::string_view kSelector = "frame_color_resolve_v1";
inline constexpr std::uint32_t kResourceRecords = 17u;
inline constexpr std::uint32_t kParameterRecords = 2u;
inline constexpr std::uint32_t kRootRecords = 6u;
inline constexpr std::uint32_t kShaderRecords = 13u;
inline constexpr std::uint32_t kInitRecords = 50u;
inline constexpr std::uint32_t kFrameRecords = 43u;
inline constexpr std::uint32_t kSelectorBytes = 128u;

struct Row {
    std::uint32_t ordinal, producer, src_w, src_h, color, depth, dst_w, dst_h;
    std::uint32_t vs, ps, root, args, vertices, indices;
};

struct NeutralOwnership {
    std::uint32_t selector, producer_color, producer_depth, consumer_color, consumer_depth;
    std::array<Row, 2> views;
    std::size_t resolve_start;
    std::array<std::size_t, 2> material_reads;
};

enum class Admission { Legacy, Invalid, Neutral };

// Reserved metadata type, never a scalar, native CBV word, timeline value or
// resource upload. Must be used before any name-based packing fallback.
inline bool IsMetadataOnly(const ParameterRecord& parameter) noexcept {
    return parameter.type == kSelector;
}

bool HasMarkers(const Package& package) noexcept;
bool IsIngressAttachment(const ResourceDescriptor& descriptor) noexcept;

// Authoring nw_package only. Validates exact NWP 1.0 neutral development
// bytes without returning a playable Package or enabling ordinary admission.
bool ValidateDevelopmentBytes(const std::uint8_t* data, std::size_t size_bytes,
                              std::vector<Diagnostic>& diagnostics);
std::optional<std::array<Row, 2>> DecodeSelector(const ParameterRecord& parameter) noexcept;

// Derives a closed direct neutral bank from decoded stock package records, not
// a caller-provided resource/order claim. Stock package limits, integrity and
// generic validation are still required at eventual integration.
Admission ValidateNeutral(const Package& package, NeutralOwnership& result, std::string& reason);

} // namespace nw::package::frame_color_resolve
