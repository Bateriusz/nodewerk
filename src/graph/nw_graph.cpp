#include "nw_graph.h"

#include <algorithm>
#include <charconv>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <initializer_list>
#include <set>
#include <sstream>
#include <tuple>

namespace nw::graph {
namespace {

// ---------------------------------------------------------------------------
// Small utilities
// ---------------------------------------------------------------------------

std::string Join(const std::vector<std::string>& parts,
                 std::string_view separator) {
    std::string out;
    for (std::size_t i = 0; i < parts.size(); ++i) {
        if (i != 0) {
            out.append(separator.data(), separator.size());
        }
        out.append(parts[i]);
    }
    return out;
}

bool IsHexDigit(char c) {
    return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') ||
           (c >= 'A' && c <= 'F');
}

std::string Lower(std::string_view text) {
    std::string out;
    out.reserve(text.size());
    for (char c : text) {
        out.push_back(static_cast<char>(
            std::tolower(static_cast<unsigned char>(c))));
    }
    return out;
}

bool FromCharsU32(std::string_view text, std::uint32_t& value) {
    if (text.empty()) {
        return false;
    }
    std::uint64_t result = 0;
    for (char c : text) {
        if (c < '0' || c > '9') {
            return false;
        }
        result = result * 10u + static_cast<std::uint64_t>(c - '0');
        if (result > 0xffffffffull) {
            return false;
        }
    }
    value = static_cast<std::uint32_t>(result);
    return true;
}

bool FromCharsU64(std::string_view text, std::uint64_t& value) {
    if (text.empty()) {
        return false;
    }
    std::uint64_t result = 0;
    for (char c : text) {
        if (c < '0' || c > '9') {
            return false;
        }
        const std::uint64_t digit = static_cast<std::uint64_t>(c - '0');
        if (result > (std::numeric_limits<std::uint64_t>::max() - digit) / 10u) {
            return false;
        }
        result = result * 10u + digit;
    }
    value = result;
    return true;
}

bool FromCharsI64(std::string_view text, std::int64_t& value) {
    if (text.empty()) {
        return false;
    }
    bool negative = false;
    std::size_t index = 0;
    if (text[index] == '-' || text[index] == '+') {
        negative = text[index] == '-';
        ++index;
        if (index == text.size()) {
            return false;
        }
    }
    std::uint64_t magnitude = 0;
    for (; index < text.size(); ++index) {
        const char c = text[index];
        if (c < '0' || c > '9') {
            return false;
        }
        const std::uint64_t digit = static_cast<std::uint64_t>(c - '0');
        if (magnitude > (std::numeric_limits<std::uint64_t>::max() - digit) / 10u) {
            return false;
        }
        magnitude = magnitude * 10u + digit;
    }
    if (negative) {
        if (magnitude > static_cast<std::uint64_t>(
                            std::numeric_limits<std::int64_t>::max()) +
                            1ull) {
            return false;
        }
        if (magnitude == static_cast<std::uint64_t>(
                             std::numeric_limits<std::int64_t>::max()) +
                             1ull) {
            value = std::numeric_limits<std::int64_t>::min();
        } else {
            value = -static_cast<std::int64_t>(magnitude);
        }
    } else {
        if (magnitude > static_cast<std::uint64_t>(
                            std::numeric_limits<std::int64_t>::max())) {
            return false;
        }
        value = static_cast<std::int64_t>(magnitude);
    }
    return true;
}

bool ParseDouble(std::string_view text, double& value) {
    if (text.empty()) {
        return false;
    }
    std::string copy(text.data(), text.size());
    char* end = nullptr;
    const double parsed = std::strtod(copy.c_str(), &end);
    if (end == copy.c_str() || end == nullptr ||
        static_cast<std::size_t>(end - copy.c_str()) != copy.size()) {
        return false;
    }
    value = parsed;
    return true;
}

bool IsWork15Filter(std::string_view id) {
    return id == "nw.texture.glow_rect15" || id == "nw.texture.tone15";
}

bool IsJoinedWork15(std::string_view id) {
    return id == "nw.texture.perlin15" || id == "nw.texture.add15";
}

bool UsesWork15Decimals(std::string_view id) {
    return IsWork15Filter(id) || id == "nw.texture.perlin15";
}

bool ParseWork15Decimal(std::string_view token, double& value) {
    if (token.empty() || token.find_first_not_of("0123456789eE+-.") != std::string_view::npos)
        return false;
    // floating-point from_chars omits an initial +, unlike the authored grammar.
    if (token.front() == '+') {
        token.remove_prefix(1u);
        if (token.empty() || token.front() == '-' || token.front() == '+') return false;
    }
    const auto parsed = std::from_chars(token.data(), token.data() + token.size(), value,
                                        std::chars_format::general);
    if (parsed.ec != std::errc{} || parsed.ptr != token.data() + token.size() ||
        !std::isfinite(value)) return false;
    if (value == 0.0) {
        const auto mantissa = token.substr(0, token.find_first_of("eE"));
        return mantissa.find_first_of("123456789") == std::string_view::npos;
    }
    if (std::fabs(value) > std::numeric_limits<float>::max()) return false;
    return std::fabs(static_cast<float>(value)) >= std::numeric_limits<float>::min();
}

double NormalizeZero(double value) {
    return value == 0.0 ? 0.0 : value;
}

std::string HexBytes(const std::uint8_t* data, std::size_t size) {
    static constexpr char kHex[] = "0123456789abcdef";
    std::string out;
    out.reserve(size * 2u);
    for (std::size_t i = 0; i < size; ++i) {
        out.push_back(kHex[(data[i] >> 4u) & 0x0fu]);
        out.push_back(kHex[data[i] & 0x0fu]);
    }
    return out;
}

std::string Sha256HexBytes(std::string_view bytes) {
    const auto digest = Sha256Bytes(
        reinterpret_cast<const std::uint8_t*>(bytes.data()), bytes.size());
    return HexBytes(digest.data(), digest.size());
}

bool IsSemanticFloatFinite(double value) {
    return std::isfinite(value);
}

std::optional<std::uint32_t> ExpectedComponentCount(ParamType type) {
    switch (type) {
    case ParamType::Vec2:
        return 2u;
    case ParamType::Vec3:
        return 3u;
    case ParamType::Vec4:
    case ParamType::Color:
        return 4u;
    case ParamType::Mat4:
        return 16u;
    case ParamType::Float:
    case ParamType::Int:
    case ParamType::Bool:
    case ParamType::String:
    case ParamType::Enum:
    case ParamType::Version:
    case ParamType::Expression:
        return std::nullopt;
    }
    return std::nullopt;
}

bool HasMalformedComponentCount(const ParamValue& value) {
    const auto expected = ExpectedComponentCount(value.type);
    if (expected.has_value()) {
        return value.component_count != *expected;
    }
    return value.component_count != 0u;
}

bool AnyComponentNonFinite(const ParamValue& value) {
    if (value.type == ParamType::Float) {
        return !IsSemanticFloatFinite(value.number);
    }
    if (value.type == ParamType::Vec2 || value.type == ParamType::Vec3 ||
        value.type == ParamType::Vec4 || value.type == ParamType::Color ||
        value.type == ParamType::Mat4) {
        // Never trust component_count before validation. This helper is also
        // called by normalization paths, so clamp the traversal to the declared
        // physical capacity and to the type's expected width.
        const auto expected = ExpectedComponentCount(value.type);
        const std::uint32_t limit =
            expected.has_value()
                ? std::min(*expected, value.component_count)
                : 0u;
        for (std::uint32_t i = 0; i < limit; ++i) {
            if (!IsSemanticFloatFinite(value.components[i])) {
                return true;
            }
        }
    }
    return false;
}

bool IsWellFormedProfileId(std::string_view id) {
    if (id.size() < 6u || id.substr(0, 3) != "nw.") {
        return false;
    }
    if (id.find('.') == std::string_view::npos) {
        return false;
    }
    const std::size_t version_pos = id.rfind(".v");
    if (version_pos == std::string_view::npos ||
        version_pos + 2u >= id.size()) {
        return false;
    }
    for (std::size_t i = version_pos + 2u; i < id.size(); ++i) {
        if (id[i] < '0' || id[i] > '9') {
            return false;
        }
    }
    std::size_t dots = 0;
    for (char c : id) {
        if (c == '.') {
            ++dots;
        }
    }
    return dots >= 4u;
}

bool IsWellFormedDigest(std::string_view digest) {
    constexpr std::string_view prefix = "sha256:v1:";
    if (digest.substr(0, prefix.size()) != prefix) {
        return false;
    }
    if (digest.size() != prefix.size() + 64u) {
        return false;
    }
    for (std::size_t i = prefix.size(); i < digest.size(); ++i) {
        if (!IsHexDigit(digest[i])) {
            return false;
        }
    }
    return true;
}

// ---------------------------------------------------------------------------
// SHA-256
// ---------------------------------------------------------------------------

inline std::uint32_t Rotr(std::uint32_t value, std::uint32_t count) {
    return (value >> count) | (value << (32u - count));
}

} // namespace

std::array<std::uint8_t, 32> Sha256Bytes(const std::uint8_t* data,
                                         std::size_t size) {
    static constexpr std::uint32_t kConstants[64] = {
        0x428a2f98u, 0x71374491u, 0xb5c0fbcfu, 0xe9b5dba5u, 0x3956c25bu,
        0x59f111f1u, 0x923f82a4u, 0xab1c5ed5u, 0xd807aa98u, 0x12835b01u,
        0x243185beu, 0x550c7dc3u, 0x72be5d74u, 0x80deb1feu, 0x9bdc06a7u,
        0xc19bf174u, 0xe49b69c1u, 0xefbe4786u, 0x0fc19dc6u, 0x240ca1ccu,
        0x2de92c6fu, 0x4a7484aau, 0x5cb0a9dcu, 0x76f988dau, 0x983e5152u,
        0xa831c66du, 0xb00327c8u, 0xbf597fc7u, 0xc6e00bf3u, 0xd5a79147u,
        0x06ca6351u, 0x14292967u, 0x27b70a85u, 0x2e1b2138u, 0x4d2c6dfcu,
        0x53380d13u, 0x650a7354u, 0x766a0abbu, 0x81c2c92eu, 0x92722c85u,
        0xa2bfe8a1u, 0xa81a664bu, 0xc24b8b70u, 0xc76c51a3u, 0xd192e819u,
        0xd6990624u, 0xf40e3585u, 0x106aa070u, 0x19a4c116u, 0x1e376c08u,
        0x2748774cu, 0x34b0bcb5u, 0x391c0cb3u, 0x4ed8aa4au, 0x5b9cca4fu,
        0x682e6ff3u, 0x748f82eeu, 0x78a5636fu, 0x84c87814u, 0x8cc70208u,
        0x90befffau, 0xa4506cebu, 0xbef9a3f7u, 0xc67178f2u,
    };

    std::uint32_t h[8] = {0x6a09e667u, 0xbb67ae85u, 0x3c6ef372u,
                          0xa54ff53au, 0x510e527fu, 0x9b05688cu,
                          0x1f83d9abu, 0x5be0cd19u};

    std::vector<std::uint8_t> message;
    message.reserve(size + 72u);
    if (size != 0u) {
        message.insert(message.end(), data, data + size);
    }
    const std::uint64_t bit_length =
        static_cast<std::uint64_t>(size) * 8ull;
    message.push_back(0x80u);
    while ((message.size() % 64u) != 56u) {
        message.push_back(0u);
    }
    for (int i = 7; i >= 0; --i) {
        message.push_back(static_cast<std::uint8_t>(
            (bit_length >> (static_cast<unsigned>(i) * 8u)) & 0xffu));
    }

    for (std::size_t offset = 0; offset < message.size(); offset += 64u) {
        std::uint32_t w[64]{};
        for (std::size_t i = 0; i < 16u; ++i) {
            const std::size_t p = offset + i * 4u;
            w[i] = (static_cast<std::uint32_t>(message[p]) << 24u) |
                   (static_cast<std::uint32_t>(message[p + 1u]) << 16u) |
                   (static_cast<std::uint32_t>(message[p + 2u]) << 8u) |
                   static_cast<std::uint32_t>(message[p + 3u]);
        }
        for (std::size_t i = 16u; i < 64u; ++i) {
            const std::uint32_t s0 =
                Rotr(w[i - 15u], 7u) ^ Rotr(w[i - 15u], 18u) ^
                (w[i - 15u] >> 3u);
            const std::uint32_t s1 =
                Rotr(w[i - 2u], 17u) ^ Rotr(w[i - 2u], 19u) ^
                (w[i - 2u] >> 10u);
            w[i] = w[i - 16u] + s0 + w[i - 7u] + s1;
        }

        std::uint32_t a = h[0];
        std::uint32_t b = h[1];
        std::uint32_t c = h[2];
        std::uint32_t d = h[3];
        std::uint32_t e = h[4];
        std::uint32_t f = h[5];
        std::uint32_t g = h[6];
        std::uint32_t hh = h[7];
        for (std::size_t i = 0; i < 64u; ++i) {
            const std::uint32_t s1 =
                Rotr(e, 6u) ^ Rotr(e, 11u) ^ Rotr(e, 25u);
            const std::uint32_t ch = (e & f) ^ ((~e) & g);
            const std::uint32_t temp1 = hh + s1 + ch + kConstants[i] + w[i];
            const std::uint32_t s0 =
                Rotr(a, 2u) ^ Rotr(a, 13u) ^ Rotr(a, 22u);
            const std::uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
            const std::uint32_t temp2 = s0 + maj;
            hh = g;
            g = f;
            f = e;
            e = d + temp1;
            d = c;
            c = b;
            b = a;
            a = temp1 + temp2;
        }
        h[0] += a;
        h[1] += b;
        h[2] += c;
        h[3] += d;
        h[4] += e;
        h[5] += f;
        h[6] += g;
        h[7] += hh;
    }

    std::array<std::uint8_t, 32> result{};
    for (std::size_t i = 0; i < 8u; ++i) {
        result[i * 4u] = static_cast<std::uint8_t>((h[i] >> 24u) & 0xffu);
        result[i * 4u + 1u] =
            static_cast<std::uint8_t>((h[i] >> 16u) & 0xffu);
        result[i * 4u + 2u] =
            static_cast<std::uint8_t>((h[i] >> 8u) & 0xffu);
        result[i * 4u + 3u] = static_cast<std::uint8_t>(h[i] & 0xffu);
    }
    return result;
}

std::string Sha256Hex(std::string_view bytes) {
    return Sha256HexBytes(bytes);
}

std::string Sha256Digest(std::string_view bytes) {
    return "sha256:v1:" + Sha256HexBytes(bytes);
}

namespace {

// ---------------------------------------------------------------------------
// Canonical field writer
// ---------------------------------------------------------------------------

class CanonicalWriter {
public:
    void Tag(std::uint8_t tag) { bytes_.push_back(tag); }

    void String(std::string_view value) {
        Tag(0x01u);
        const std::uint32_t size = static_cast<std::uint32_t>(value.size());
        WriteU32(size);
        bytes_.insert(bytes_.end(), value.begin(), value.end());
    }

    void U64(std::uint64_t value) {
        Tag(0x02u);
        for (int i = 7; i >= 0; --i) {
            bytes_.push_back(static_cast<std::uint8_t>(
                (value >> (static_cast<unsigned>(i) * 8u)) & 0xffu));
        }
    }

    void I64(std::int64_t value) {
        U64(static_cast<std::uint64_t>(value));
    }

    void F64(double value) {
        Tag(0x03u);
        if (!std::isfinite(value)) {
            // Validation rejects non-finite semantics before encoding. This
            // fallback keeps the encoder total without hashing trap patterns.
            value = 0.0;
        }
        value = NormalizeZero(value);
        std::uint64_t bits = 0;
        std::memcpy(&bits, &value, sizeof(bits));
        for (int i = 7; i >= 0; --i) {
            bytes_.push_back(static_cast<std::uint8_t>(
                (bits >> (static_cast<unsigned>(i) * 8u)) & 0xffu));
        }
    }

    void Bool(bool value) {
        Tag(0x04u);
        bytes_.push_back(value ? 1u : 0u);
    }

    void Version(const SemanticVersion& version) {
        Tag(0x05u);
        WriteU32(version.major);
        WriteU32(version.minor);
        WriteU32(version.patch);
    }

    void ListHeader(std::uint32_t count) {
        Tag(0x08u);
        WriteU32(count);
    }

    void MapHeader(std::uint32_t count) {
        Tag(0x09u);
        WriteU32(count);
    }

    const std::vector<std::uint8_t>& bytes() const { return bytes_; }
    std::vector<std::uint8_t> Take() { return std::move(bytes_); }

private:
    void WriteU32(std::uint32_t value) {
        bytes_.push_back(static_cast<std::uint8_t>((value >> 24u) & 0xffu));
        bytes_.push_back(static_cast<std::uint8_t>((value >> 16u) & 0xffu));
        bytes_.push_back(static_cast<std::uint8_t>((value >> 8u) & 0xffu));
        bytes_.push_back(static_cast<std::uint8_t>(value & 0xffu));
    }

    std::vector<std::uint8_t> bytes_;
};

void EncodeParam(CanonicalWriter& writer, const ParamValue& value) {
    writer.ListHeader(2u);
    writer.String(ToString(value.type));
    switch (value.type) {
    case ParamType::Float:
        writer.F64(value.number);
        break;
    case ParamType::Int:
        writer.I64(value.integer);
        break;
    case ParamType::Bool:
        writer.Bool(value.boolean);
        break;
    case ParamType::String:
    case ParamType::Enum:
    case ParamType::Version:
    case ParamType::Expression:
        writer.String(value.text);
        break;
    case ParamType::Vec2:
    case ParamType::Vec3:
    case ParamType::Vec4:
    case ParamType::Color:
    case ParamType::Mat4:
        writer.U64(value.component_count);
        {
            const auto expected = ExpectedComponentCount(value.type);
            const std::uint32_t limit =
                expected.has_value()
                    ? std::min(*expected, value.component_count)
                    : 0u;
            for (std::uint32_t i = 0; i < limit; ++i) {
                writer.F64(value.components[i]);
            }
        }
        break;
    }
}

void EncodeQuantization(CanonicalWriter& writer,
                        const QuantizationPolicy& quantization) {
    writer.String(quantization.policy);
    writer.U64(quantization.bits);
    writer.F64(quantization.step);
}

void EncodeCompilerSettings(CanonicalWriter& writer,
                            const CompilerSettings& settings) {
    std::map<std::string, std::string> values;
    values["optimization"] = settings.optimization;
    values["deterministic"] = settings.deterministic ? "true" : "false";
    values["api"] = settings.api;
    values["feature_level"] = settings.feature_level;
    values["shader_model"] = settings.shader_model;
    values["frequency_policy"] = settings.frequency_policy;
    values["shader_blob_policy"] = settings.shader_blob_policy;
    if (settings.output_width) values["nw05_output_width"] = std::to_string(*settings.output_width);
    if (settings.output_height) values["nw05_output_height"] = std::to_string(*settings.output_height);
    if (settings.nw06_ticks_per_second) values["nw06_ticks_per_second"] = std::to_string(*settings.nw06_ticks_per_second);
    if (settings.nw06_output_width) values["nw06_output_width"] = std::to_string(*settings.nw06_output_width);
    if (settings.nw06_output_height) values["nw06_output_height"] = std::to_string(*settings.nw06_output_height);
    if (settings.nw06_frames_in_flight) values["nw06_frames_in_flight"] = std::to_string(*settings.nw06_frames_in_flight);
    if (settings.nw06_frame_step_numerator) values["nw06_frame_step_numerator"] = std::to_string(*settings.nw06_frame_step_numerator);
    if (settings.nw06_frame_step_denominator) values["nw06_frame_step_denominator"] = std::to_string(*settings.nw06_frame_step_denominator);
    if (settings.nw07_output_width) values["nw07_output_width"] = std::to_string(*settings.nw07_output_width);
    if (settings.nw07_output_height) values["nw07_output_height"] = std::to_string(*settings.nw07_output_height);
    writer.MapHeader(static_cast<std::uint32_t>(values.size()));
    for (const auto& [key, value] : values) {
        writer.String(key);
        writer.String(value);
    }
    // Quantization is written separately from the full-precision authoring
    // parameters, exactly as the authoring schema requires.
    EncodeQuantization(writer, settings.quantization);
}

void EmitRasterSettings(std::ostream& out, const CompilerSettings& settings) {
    if (settings.nw06_ticks_per_second) out << "setting nw06_ticks_per_second " << *settings.nw06_ticks_per_second << "\n";
    if (settings.nw06_output_width) out << "setting nw06_output_width " << *settings.nw06_output_width << "\n";
    if (settings.nw06_output_height) out << "setting nw06_output_height " << *settings.nw06_output_height << "\n";
    if (settings.nw06_frames_in_flight) out << "setting nw06_frames_in_flight " << *settings.nw06_frames_in_flight << "\n";
    if (settings.nw06_frame_step_numerator) out << "setting nw06_frame_step_numerator " << *settings.nw06_frame_step_numerator << "\n";
    if (settings.nw06_frame_step_denominator) out << "setting nw06_frame_step_denominator " << *settings.nw06_frame_step_denominator << "\n";
    if (settings.nw07_output_width) out << "setting nw07_output_width " << *settings.nw07_output_width << "\n";
    if (settings.nw07_output_height) out << "setting nw07_output_height " << *settings.nw07_output_height << "\n";
}

void EncodeResourceDescriptor(CanonicalWriter& writer,
                              const ResourceDescriptor& descriptor) {
    writer.String(descriptor.kind);
    writer.U64(descriptor.max_width);
    writer.U64(descriptor.max_height);
    writer.U64(descriptor.max_depth);
    writer.U64(descriptor.max_bytes);
    writer.U64(descriptor.max_vertices);
    writer.U64(descriptor.max_indices);
    writer.String(descriptor.format_class);
    writer.Bool(descriptor.bounded);
}

void EncodePort(CanonicalWriter& writer, const PortSpec& port) {
    writer.String(port.id);
    writer.String(ToString(port.type));
    writer.String(ToString(port.residency));
    writer.U64(port.dimension);
    writer.Bool(port.descriptor.has_value());
    if (port.descriptor) {
        EncodeResourceDescriptor(writer, *port.descriptor);
    }
}

void EncodeParamSpec(CanonicalWriter& writer, const ParamSpec& spec) {
    writer.String(spec.id);
    writer.String(ToString(spec.type));
    writer.Bool(spec.required);
    writer.Bool(spec.default_value.has_value());
    if (spec.default_value) {
        EncodeParam(writer, *spec.default_value);
    }
    writer.String(ToString(spec.normalization));
    writer.Bool(spec.has_range);
    writer.F64(spec.min_value);
    writer.F64(spec.max_value);
    writer.Bool(spec.bounded_resource_dimension);
    writer.ListHeader(static_cast<std::uint32_t>(spec.enum_values.size()));
    for (const auto& value : spec.enum_values) {
        writer.String(value);
    }
}

void EncodeFrequencyPolicy(CanonicalWriter& writer,
                           const FrequencyPolicy& policy) {
    std::vector<Frequency> allowed = policy.allowed;
    std::sort(allowed.begin(), allowed.end(),
              [](Frequency a, Frequency b) {
                  return static_cast<int>(a) < static_cast<int>(b);
              });
    writer.ListHeader(static_cast<std::uint32_t>(allowed.size()));
    for (Frequency frequency : allowed) {
        writer.U64(static_cast<std::uint64_t>(frequency));
    }
    writer.U64(static_cast<std::uint64_t>(policy.default_frequency));
}

void EncodeSeedBehaviors(CanonicalWriter& writer,
                         const std::vector<SeedBehavior>& behaviors) {
    std::vector<SeedBehavior> sorted = behaviors;
    std::sort(sorted.begin(), sorted.end(),
              [](SeedBehavior a, SeedBehavior b) {
                  return static_cast<int>(a) < static_cast<int>(b);
              });
    writer.ListHeader(static_cast<std::uint32_t>(sorted.size()));
    for (SeedBehavior behavior : sorted) {
        writer.String(ToString(behavior));
    }
}

std::string RawDigestHex(const std::vector<std::uint8_t>& bytes) {
    const auto digest =
        Sha256Bytes(bytes.empty() ? nullptr : bytes.data(), bytes.size());
    return HexBytes(digest.data(), digest.size());
}

} // namespace

std::string OperatorContractDigest(const OperatorSchema& schema) {
    CanonicalWriter writer;
    writer.String("nwgraph.operator.v1");
    writer.String(schema.id);
    writer.Version(schema.version);
    writer.String(ToString(schema.kind));
    writer.String(schema.lowering_hook);
    writer.String(schema.lowering_hook_version);
    EncodeFrequencyPolicy(writer, schema.frequency_policy);
    EncodeSeedBehaviors(writer, schema.allowed_seed_behaviors);
    writer.String(ToString(schema.default_seed_behavior));
    writer.Bool(schema.produces_resource);
    writer.Bool(schema.explicit_readback);
    writer.Bool(schema.explicit_residency_conversion);
    if (schema.produces_temporal_state) {
        writer.String("nwgraph.temporal-state.v1");
    }
    writer.Bool(schema.resource_descriptor.has_value());
    if (schema.resource_descriptor) {
        EncodeResourceDescriptor(writer, *schema.resource_descriptor);
    }

    std::vector<PortSpec> inputs = schema.inputs;
    std::sort(inputs.begin(), inputs.end(),
              [](const PortSpec& a, const PortSpec& b) { return a.id < b.id; });
    writer.ListHeader(static_cast<std::uint32_t>(inputs.size()));
    for (const auto& port : inputs) {
        EncodePort(writer, port);
    }

    std::vector<PortSpec> outputs = schema.outputs;
    std::sort(outputs.begin(), outputs.end(),
              [](const PortSpec& a, const PortSpec& b) { return a.id < b.id; });
    writer.ListHeader(static_cast<std::uint32_t>(outputs.size()));
    for (const auto& port : outputs) {
        EncodePort(writer, port);
    }

    std::vector<ParamSpec> params = schema.params;
    std::sort(params.begin(), params.end(),
              [](const ParamSpec& a, const ParamSpec& b) { return a.id < b.id; });
    writer.ListHeader(static_cast<std::uint32_t>(params.size()));
    for (const auto& param : params) {
        EncodeParamSpec(writer, param);
    }

    writer.ListHeader(static_cast<std::uint32_t>(
        schema.shader_operations.size()));
    for (const auto& operation : schema.shader_operations) {
        writer.String(operation);
    }

    return "sha256:v1:" + RawDigestHex(writer.bytes());
}

// ---------------------------------------------------------------------------
// Vocabulary conversions
// ---------------------------------------------------------------------------

std::string_view ToString(LogicalType type) noexcept {
    switch (type) {
    case LogicalType::Scalar: return "scalar";
    case LogicalType::Vector: return "vector";
    case LogicalType::Matrix: return "matrix";
    case LogicalType::Curve: return "curve";
    case LogicalType::ShaderExpr: return "shader_expr";
    case LogicalType::TextureRecipe: return "texture_recipe";
    case LogicalType::BufferRecipe: return "buffer_recipe";
    case LogicalType::MeshRecipe: return "mesh_recipe";
    case LogicalType::GeometryRecipe: return "geometry_recipe";
    case LogicalType::Material: return "material";
    case LogicalType::SceneTable: return "scene_table";
    case LogicalType::Camera: return "camera";
    case LogicalType::Light: return "light";
    case LogicalType::RenderImage: return "render_image";
    case LogicalType::ViewDepth: return "view_depth";
    case LogicalType::FilmClock: return "film_clock";
    case LogicalType::FilmClips: return "film_clips";
    case LogicalType::FilmTitles: return "film_titles";
    case LogicalType::FilmScore: return "film_score";
    case LogicalType::FilmCoda: return "film_coda";
    case LogicalType::FilmComposition: return "film_composition";
    }
    return "scalar";
}

std::optional<LogicalType> ParseLogicalType(std::string_view text) {
    static constexpr std::pair<std::string_view, LogicalType> kValues[] = {
        {"scalar", LogicalType::Scalar},
        {"vector", LogicalType::Vector},
        {"matrix", LogicalType::Matrix},
        {"curve", LogicalType::Curve},
        {"shader_expr", LogicalType::ShaderExpr},
        {"texture_recipe", LogicalType::TextureRecipe},
        {"buffer_recipe", LogicalType::BufferRecipe},
        {"mesh_recipe", LogicalType::MeshRecipe},
        {"geometry_recipe", LogicalType::GeometryRecipe},
        {"material", LogicalType::Material},
        {"scene_table", LogicalType::SceneTable},
        {"camera", LogicalType::Camera},
        {"light", LogicalType::Light},
        {"render_image", LogicalType::RenderImage},
        {"view_depth", LogicalType::ViewDepth},
        {"film_clock", LogicalType::FilmClock},
        {"film_clips", LogicalType::FilmClips},
        {"film_titles", LogicalType::FilmTitles},
        {"film_score", LogicalType::FilmScore},
        {"film_coda", LogicalType::FilmCoda},
        {"film_composition", LogicalType::FilmComposition},
    };
    for (const auto& [name, value] : kValues) {
        if (name == text) {
            return value;
        }
    }
    return std::nullopt;
}

std::string_view ToString(Residency residency) noexcept {
    switch (residency) {
    case Residency::Logical: return "logical";
    case Residency::Cpu: return "cpu";
    case Residency::Gpu: return "gpu";
    case Residency::Readback: return "readback";
    }
    return "logical";
}

std::optional<Residency> ParseResidency(std::string_view text) {
    if (text == "logical") return Residency::Logical;
    if (text == "cpu") return Residency::Cpu;
    if (text == "gpu") return Residency::Gpu;
    if (text == "readback") return Residency::Readback;
    return std::nullopt;
}

std::string_view ToString(Frequency frequency) noexcept {
    switch (frequency) {
    case Frequency::CompileTime: return "compile-time";
    case Frequency::Initialization: return "initialization";
    case Frequency::Frame: return "frame";
    case Frequency::History: return "history";
    }
    return "frame";
}

std::optional<Frequency> ParseFrequency(std::string_view text) {
    if (text == "compile-time" || text == "compile") {
        return Frequency::CompileTime;
    }
    if (text == "initialization" || text == "init") {
        return Frequency::Initialization;
    }
    if (text == "frame") {
        return Frequency::Frame;
    }
    if (text == "history") {
        return Frequency::History;
    }
    return std::nullopt;
}

std::string_view ToString(HistoryResetPolicy policy) noexcept {
    switch (policy) {
    case HistoryResetPolicy::OnLoop: return "on-loop";
    case HistoryResetPolicy::OnSeek: return "on-seek";
    case HistoryResetPolicy::Never: return "never";
    case HistoryResetPolicy::Manual: return "manual";
    }
    return "on-loop";
}

std::optional<HistoryResetPolicy> ParseHistoryResetPolicy(
    std::string_view text) {
    if (text == "on-loop") return HistoryResetPolicy::OnLoop;
    if (text == "on-seek") return HistoryResetPolicy::OnSeek;
    if (text == "never") return HistoryResetPolicy::Never;
    if (text == "manual") return HistoryResetPolicy::Manual;
    return std::nullopt;
}

std::string_view ToString(OperatorKind kind) noexcept {
    switch (kind) {
    case OperatorKind::PureShaderExpr: return "pure_shader_expr";
    case OperatorKind::GpuPass: return "gpu_pass";
    case OperatorKind::CpuControl: return "cpu_control";
    }
    return "cpu_control";
}

std::string_view ToString(SeedBehavior behavior) noexcept {
    switch (behavior) {
    case SeedBehavior::None: return "none";
    case SeedBehavior::Explicit: return "explicit";
    case SeedBehavior::DerivedFromGraph: return "derived-graph";
    case SeedBehavior::DerivedFromUpstream: return "derived-upstream";
    case SeedBehavior::ExplicitNodeId: return "node-id";
    }
    return "none";
}

std::optional<SeedBehavior> ParseSeedBehavior(std::string_view text) {
    if (text == "none") return SeedBehavior::None;
    if (text == "explicit") return SeedBehavior::Explicit;
    if (text == "derived-graph" || text == "graph") {
        return SeedBehavior::DerivedFromGraph;
    }
    if (text == "derived-upstream" || text == "upstream") {
        return SeedBehavior::DerivedFromUpstream;
    }
    if (text == "node-id") return SeedBehavior::ExplicitNodeId;
    return std::nullopt;
}

std::string_view ToString(ParamType type) noexcept {
    switch (type) {
    case ParamType::Float: return "float";
    case ParamType::Int: return "int";
    case ParamType::Bool: return "bool";
    case ParamType::String: return "string";
    case ParamType::Enum: return "enum";
    case ParamType::Vec2: return "vec2";
    case ParamType::Vec3: return "vec3";
    case ParamType::Vec4: return "vec4";
    case ParamType::Color: return "color";
    case ParamType::Version: return "version";
    case ParamType::Expression: return "expression";
    case ParamType::Mat4: return "mat4";
    }
    return "string";
}

std::string_view ToString(NormalizationRule rule) noexcept {
    switch (rule) {
    case NormalizationRule::None: return "none";
    case NormalizationRule::FiniteOnly: return "finite-only";
    case NormalizationRule::Clamp01: return "clamp01";
    case NormalizationRule::NormalizeVector: return "normalize-vector";
    }
    return "finite-only";
}

std::string SemanticVersion::ToString() const {
    return std::to_string(major) + "." + std::to_string(minor) + "." +
           std::to_string(patch);
}

std::optional<SemanticVersion> SemanticVersion::Parse(std::string_view text) {
    std::uint32_t parts[3]{};
    std::size_t part_index = 0;
    std::size_t start = 0;
    for (std::size_t i = 0; i <= text.size(); ++i) {
        if (i == text.size() || text[i] == '.') {
            if (part_index >= 3u ||
                !FromCharsU32(text.substr(start, i - start),
                              parts[part_index])) {
                return std::nullopt;
            }
            ++part_index;
            start = i + 1u;
        }
    }
    if (part_index != 3u) {
        return std::nullopt;
    }
    return SemanticVersion{parts[0], parts[1], parts[2]};
}

bool operator==(const SemanticVersion& a, const SemanticVersion& b) noexcept {
    return a.major == b.major && a.minor == b.minor && a.patch == b.patch;
}

bool operator!=(const SemanticVersion& a, const SemanticVersion& b) noexcept {
    return !(a == b);
}

bool operator<(const SemanticVersion& a, const SemanticVersion& b) noexcept {
    if (a.major != b.major) return a.major < b.major;
    if (a.minor != b.minor) return a.minor < b.minor;
    return a.patch < b.patch;
}

const PortSpec* OperatorSchema::FindInput(std::string_view id) const {
    for (const auto& port : inputs) {
        if (std::string_view(port.id.data(), port.id.size()) == id) {
            return &port;
        }
    }
    return nullptr;
}

const PortSpec* OperatorSchema::FindOutput(std::string_view id) const {
    for (const auto& port : outputs) {
        if (std::string_view(port.id.data(), port.id.size()) == id) {
            return &port;
        }
    }
    return nullptr;
}

const ParamSpec* OperatorSchema::FindParam(std::string_view id) const {
    for (const auto& param : params) {
        if (std::string_view(param.id.data(), param.id.size()) == id) {
            return &param;
        }
    }
    return nullptr;
}

Residency OperatorSchema::PrimaryResidency() const {
    return outputs.empty() ? Residency::Cpu : outputs.front().residency;
}

bool OperatorRegistry::Register(OperatorSchema schema) {
    for (const auto& existing : operators_) {
        if (existing.id == schema.id && existing.version == schema.version) {
            return false;
        }
    }
    operators_.push_back(std::move(schema));
    return true;
}

const OperatorSchema* OperatorRegistry::Find(
    std::string_view id, const SemanticVersion& version) const {
    for (const auto& schema : operators_) {
        if (std::string_view(schema.id.data(), schema.id.size()) == id &&
            schema.version == version) {
            return &schema;
        }
    }
    return nullptr;
}

const OperatorSchema* OperatorRegistry::FindAny(std::string_view id) const {
    for (const auto& schema : operators_) {
        if (std::string_view(schema.id.data(), schema.id.size()) == id) {
            return &schema;
        }
    }
    return nullptr;
}

namespace {

std::string ImplementationKey(std::string_view operator_id,
                              const SemanticVersion& version) {
    return std::string(operator_id) + "@" + version.ToString();
}

std::map<std::string, NodeEvaluationFunction>& RegisteredImplementations() {
    static std::map<std::string, NodeEvaluationFunction> implementations;
    return implementations;
}

} // namespace

bool RegisterAuthoringExtension(OperatorRegistry& registry,
                                const ExtensionRegistration& extension,
                                std::vector<std::string>& diagnostics) {
    bool ok = true;
    std::set<std::string> pending_schemas;
    for (const auto& schema : extension.operators) {
        if (schema.id.empty() || schema.version == SemanticVersion{}) {
            diagnostics.push_back("extension " + extension.extension_id +
                                  " contains an operator without a stable id/version");
            ok = false;
            continue;
        }
        const std::string key = ImplementationKey(schema.id, schema.version);
        if (!pending_schemas.insert(key).second) {
            diagnostics.push_back("extension " + extension.extension_id +
                                  " declares duplicate operator " + key);
            ok = false;
            continue;
        }
        if (registry.Find(schema.id, schema.version) != nullptr) {
            diagnostics.push_back("duplicate operator registration: " +
                                  key);
            ok = false;
        }
    }
    std::set<std::string> pending_implementations;
    for (const auto& implementation : extension.implementations) {
        const std::string key = ImplementationKey(
            implementation.operator_id, implementation.operator_version);
        if (implementation.operator_id.empty() ||
            implementation.operator_version == SemanticVersion{}) {
            diagnostics.push_back(
                "extension " + extension.extension_id +
                " contains an implementation without a stable id/version");
            ok = false;
            continue;
        }
        if (!implementation.evaluate) {
            diagnostics.push_back("extension " + extension.extension_id +
                                  " contains an empty implementation for " +
                                  key);
            ok = false;
            continue;
        }
        if (!pending_implementations.insert(key).second ||
            HasAuthoringImplementation(implementation.operator_id,
                                       implementation.operator_version)) {
            diagnostics.push_back(
                "duplicate or already-implemented operator registration: " +
                key);
            ok = false;
            continue;
        }
        const bool declared_here = pending_schemas.count(key) != 0u;
        if (!declared_here &&
            registry.Find(implementation.operator_id,
                          implementation.operator_version) == nullptr) {
            diagnostics.push_back(
                "implementation " + key +
                " does not correspond to a declared operator schema");
            ok = false;
        }
    }
    for (const auto& key : pending_schemas) {
        if (pending_implementations.count(key) == 0u &&
            RegisteredImplementations().count(key) == 0u) {
            diagnostics.push_back(
                "extension " + extension.extension_id +
                " declares operator " + key +
                " without an authoring implementation");
            ok = false;
        }
    }
    if (!ok) {
        return false;
    }

    // Commit only after the whole registration passed validation so a failed
    // extension cannot leave a partially registered authoring surface.
    for (const auto& schema : extension.operators) {
        registry.Register(schema);
    }
    for (const auto& implementation : extension.implementations) {
        RegisteredImplementations()[ImplementationKey(
            implementation.operator_id, implementation.operator_version)] =
            implementation.evaluate;
    }
    return true;
}

bool HasAuthoringImplementation(std::string_view operator_id,
                                const SemanticVersion& version) {
    if (RegisteredImplementations().count(
            ImplementationKey(operator_id, version)) != 0u) {
        return true;
    }
    static const OperatorRegistry defaults = OperatorRegistry::CreateDefault();
    return defaults.Find(operator_id, version) != nullptr;
}

namespace {

PortSpec Port(std::string id, LogicalType type, Residency residency,
              std::uint32_t dimension = 0) {
    PortSpec port;
    port.id = std::move(id);
    port.type = type;
    port.residency = residency;
    port.dimension = dimension;
    return port;
}

PortSpec ResourcePort(std::string id, LogicalType type, Residency residency,
                      ResourceDescriptor descriptor,
                      std::uint32_t dimension = 0) {
    PortSpec port = Port(std::move(id), type, residency, dimension);
    port.descriptor = std::move(descriptor);
    return port;
}

ParamValue FloatValue(double value) {
    ParamValue param;
    param.type = ParamType::Float;
    param.number = NormalizeZero(value);
    return param;
}

ParamValue IntValue(std::int64_t value) {
    ParamValue param;
    param.type = ParamType::Int;
    param.integer = value;
    return param;
}

ParamSpec FloatParam(std::string id, double default_value,
                     bool has_range = false, double min_value = 0.0,
                     double max_value = 0.0,
                     NormalizationRule rule = NormalizationRule::FiniteOnly,
                     bool bounded_resource_dimension = false) {
    ParamSpec spec;
    spec.id = std::move(id);
    spec.type = ParamType::Float;
    spec.required = false;
    spec.default_value = FloatValue(default_value);
    spec.has_range = has_range;
    spec.min_value = min_value;
    spec.max_value = max_value;
    spec.normalization = rule;
    spec.bounded_resource_dimension = bounded_resource_dimension;
    return spec;
}

ParamSpec IntParam(std::string id, std::int64_t default_value,
                   bool has_range = false, double min_value = 0.0,
                   double max_value = 0.0,
                   bool bounded_resource_dimension = false) {
    ParamSpec spec;
    spec.id = std::move(id);
    spec.type = ParamType::Int;
    spec.required = false;
    spec.default_value = IntValue(default_value);
    spec.has_range = has_range;
    spec.min_value = min_value;
    spec.max_value = max_value;
    spec.bounded_resource_dimension = bounded_resource_dimension;
    return spec;
}

// Ranged parameters that are explicitly optional.  The JSON/Python contracts
// mark the corresponding NW-06 camera controls `"required": false`; these
// helpers keep the C++ registry aligned without relying on the generic
// factory's default `required` flag.
ParamSpec OptionalRangedFloatParam(std::string id, double default_value,
                                   double min_value, double max_value) {
    ParamSpec spec = FloatParam(std::move(id), default_value, true,
                                min_value, max_value);
    spec.required = false;
    return spec;
}

ParamSpec OptionalRangedIntParam(std::string id, std::int64_t default_value,
                                 double min_value, double max_value) {
    ParamSpec spec = IntParam(std::move(id), default_value, true,
                              min_value, max_value);
    spec.required = false;
    return spec;
}

ParamSpec StringParam(std::string id, std::string default_value,
                      ParamType type = ParamType::String) {
    ParamSpec spec;
    spec.id = std::move(id);
    spec.type = type;
    spec.required = false;
    ParamValue value;
    value.type = type;
    value.text = std::move(default_value);
    spec.default_value = std::move(value);
    return spec;
}

ParamSpec EnumParam(std::string id, std::string default_value,
                    std::vector<std::string> values) {
    ParamSpec spec = StringParam(std::move(id), std::move(default_value),
                                 ParamType::Enum);
    spec.enum_values = std::move(values);
    return spec;
}

ParamSpec VectorParam(std::string id, ParamType type) {
    ParamSpec spec;
    spec.id = std::move(id);
    spec.type = type;
    spec.required = false;
    ParamValue value;
    value.type = type;
    value.component_count = type == ParamType::Vec2   ? 2u
                            : type == ParamType::Vec3 ? 3u
                            : (type == ParamType::Vec4 ||
                               type == ParamType::Color)
                                  ? 4u
                                                      : 16u;
    spec.default_value = std::move(value);
    spec.normalization = NormalizationRule::FiniteOnly;
    return spec;
}

// New closed raster contracts have authored required controls, with no silent
// fallback values. Optional controls also carry no manufactured source value.
ParamSpec RequiredParam(ParamSpec spec) {
    spec.required = true;
    spec.default_value.reset();
    return spec;
}

ParamSpec OptionalAuthoredParam(ParamSpec spec) {
    spec.required = false;
    spec.default_value.reset();
    return spec;
}

OperatorSchema BaseOperator(std::string id, OperatorKind kind,
                            std::string summary,
                            std::vector<Frequency> frequencies,
                            Frequency default_frequency,
                            std::string lowering_hook) {
    OperatorSchema schema;
    schema.id = std::move(id);
    schema.version = SemanticVersion{1, 0, 0};
    schema.kind = kind;
    schema.summary = std::move(summary);
    schema.frequency_policy.allowed = std::move(frequencies);
    schema.frequency_policy.default_frequency = default_frequency;
    schema.default_seed_behavior = SeedBehavior::None;
    schema.allowed_seed_behaviors = {SeedBehavior::None};
    schema.lowering_hook = std::move(lowering_hook);
    schema.lowering_hook_version = "1.0.0";
    return schema;
}

ResourceDescriptor TextureDescriptor() {
    ResourceDescriptor descriptor;
    descriptor.kind = "texture2d";
    descriptor.max_width = 8192u;
    descriptor.max_height = 8192u;
    descriptor.max_bytes = 8192ull * 8192ull * 4ull;
    descriptor.format_class = "r8g8b8a8_unorm";
    descriptor.bounded = true;
    return descriptor;
}

ResourceDescriptor BufferDescriptor() {
    ResourceDescriptor descriptor;
    descriptor.kind = "buffer";
    descriptor.max_bytes = 64ull * 1024ull * 1024ull;
    descriptor.format_class = "r32_uint";
    descriptor.bounded = true;
    return descriptor;
}

ResourceDescriptor MeshDescriptor() {
    ResourceDescriptor descriptor;
    descriptor.kind = "mesh";
    descriptor.max_vertices = 1048576u;
    descriptor.max_indices = 3145728u;
    descriptor.format_class = "position_normal_uv";
    descriptor.bounded = true;
    return descriptor;
}

ResourceDescriptor GeometryDescriptor() {
    ResourceDescriptor descriptor;
    descriptor.kind = "geometry_sdf";
    descriptor.max_vertices = 262144u;
    descriptor.max_indices = 0u;
    descriptor.max_bytes = 32ull * 1024ull * 1024ull;
    descriptor.format_class = "signed_distance_recipe";
    descriptor.bounded = true;
    return descriptor;
}

ResourceDescriptor RenderImageDescriptor() {
    ResourceDescriptor descriptor;
    descriptor.kind = "render_target";
    descriptor.max_width = 8192u;
    descriptor.max_height = 8192u;
    descriptor.max_bytes = 8192ull * 8192ull * 4ull;
    descriptor.format_class = "r8g8b8a8_unorm";
    descriptor.bounded = true;
    return descriptor;
}

ResourceDescriptor FilmFrameDescriptor(bool depth = false) {
    ResourceDescriptor descriptor = RenderImageDescriptor();
    descriptor.max_width = 1920u;
    descriptor.max_height = 1080u;
    descriptor.max_bytes = 1920ull * 1080ull * (depth ? 4ull : 16ull);
    descriptor.format_class = depth ? "positive_view_depth_r32_float" : "rgba32_float_opaque";
    return descriptor;
}

const std::vector<Frequency>& AllFrequencies() {
    static const std::vector<Frequency> frequencies = {
        Frequency::CompileTime, Frequency::Initialization, Frequency::Frame};
    return frequencies;
}
const std::vector<Frequency>& RuntimeFrequencies() {
    static const std::vector<Frequency> frequencies = {
        Frequency::Initialization, Frequency::Frame};
    return frequencies;
}
const std::vector<Frequency>& FrameFrequency() {
    static const std::vector<Frequency> frequencies = {Frequency::Frame};
    return frequencies;
}
const std::vector<Frequency>& InitializationFrequency() {
    static const std::vector<Frequency> frequencies = {
        Frequency::Initialization};
    return frequencies;
}
constexpr char kFilmCompositionLowering[] = "nw.lower.film.composition";
constexpr std::int64_t kMaxFilmEndpoint = 4294967294LL;

const std::vector<Frequency>& HistoryFrequency() {
    static const std::vector<Frequency> frequencies = {Frequency::History};
    return frequencies;
}

constexpr std::string_view kFrameColorSource = "nw.render.frame_color_source";
constexpr std::string_view kFrameColorResolve = "nw.render.frame_color_resolve";
constexpr std::string_view kFrameColorMaterial = "nw.material.frame_color_view";
constexpr std::string_view kFrameColorBank = "nw.render.frame_color_bank";
constexpr std::string_view kFrameColorPresent = "nw.render.present";

bool IsFrameColorSourceOperator(std::string_view id) {
    return id == kFrameColorSource || id == kFrameColorResolve ||
           id == kFrameColorMaterial || id == kFrameColorBank;
}

// The marked neutral pair is a closed CPU source witness, never a renderer.
// Compare one fixed pixel across reachable active phases without sampling D ticks.
bool FrameColorMaterialHasLiveSample(const NodeDefinition& material, std::uint64_t duration) {
    const auto value = [&material](const char* key) { return static_cast<int>(material.params.at(key).integer); };
    const int width = value("ordinal") == 0 ? 256 : 128;
    const int sx = 512 / width, sy = 256 / width;
    const int f = value("fog_sixteenths"), authored_mask = value("mask");
    const int du = value("uv_u_quarters"), dv = value("uv_v_quarters");
    const std::array<int, 3> tint = {value("tint_r"), value("tint_g"), value("tint_b")};
    constexpr std::array<int, 3> fog = {16, 32, 64}, low = {0, 32, 48}, high = {128, 158, 79};
    const auto rte = [](int v, int denominator) {
        const int q = v / denominator, twice = 2 * (v % denominator);
        return q + (twice > denominator || (twice == denominator && (q & 1) != 0));
    };
    const auto shade = [&](int code, int mask, int c) {
        return rte((16 - f) * tint[c] * std::max(0, code - mask) + 255 * f * fog[c], 4080);
    };
    std::array<std::array<bool, 3>, 2> channels{};
    bool possible = false;
    for (int branch = 0; branch < 2; ++branch) for (int c = 0; c < 3; ++c) {
        const int mask = branch ? authored_mask : 0;
        channels[branch][c] = shade(low[c], mask, c) != shade(high[c], mask, c);
        possible = possible || channels[branch][c];
    }
    if (!possible) return false;
    std::array<int, 9> shifts{};
    std::size_t count = 1;
    for (std::uint64_t k = 1; k <= 8; ++k)
        if ((k - 1) * duration / 8 + 1 <= std::min(duration - 1, k * duration / 8))
            shifts[count++] = static_cast<int>(k);
    const auto wrap = [](int n, int modulus) { return ((n % modulus) + modulus) % modulus; };
    const auto producer = [](int c, int x, int y, int shift) {
        if (c == 0) return x == shift ? 255 : 0;
        if (c == 1) return 32 + (3 * x + 5 * y + 11 * shift) % 127;
        return 48 + ((x / 8 + 2 * (y / 8) + 7 * shift) & 31);
    };
    for (int y = 0; y < 90; ++y) {
        const int v = wrap(2 * y + 1 + 45 * dv, 180), py = (v * width / 180) * sy;
        for (int x = 0; x < 80; ++x) {
            const int u = wrap(2 * x + 1 + 40 * du, 160), px = (u * width / 160) * sx + sx / 2 - 1;
            const int branch = u >= 40 && v >= 90 ? 1 : 0, mask = branch ? authored_mask : 0;
            for (int c = 0; c < 3; ++c) {
                if (!channels[branch][c]) continue;
                int initial = 0;
                for (std::size_t k = 0; k < count; ++k) {
                    int total = 0;
                    for (int dy = 0; dy < sy; ++dy) for (int dx = 0; dx < 2; ++dx)
                        total += producer(c, px + dx, py + dy, shifts[k]);
                    const int code = shade(rte(total, 2 * sy), mask, c);
                    if (k == 0) initial = code;
                    else if (code != initial) return true;
                }
            }
        }
    }
    return false;
}

} // namespace

bool HasFrameColorAuthoringSource(const GraphSnapshot& snapshot) noexcept {
    return std::any_of(snapshot.nodes().begin(), snapshot.nodes().end(),
                       [](const auto& node) { return IsFrameColorSourceOperator(node.operator_id); });
}

OperatorRegistry OperatorRegistry::CreateDefault() {
    OperatorRegistry registry;
    {
        const auto image = [](const char* port) {
            return ResourcePort(port, LogicalType::RenderImage, Residency::Gpu, RenderImageDescriptor());
        };
        const auto material = [](const char* port) {
            return Port(port, LogicalType::Material, Residency::Gpu);
        };
        const auto integer = [](const char* name, int min, std::int64_t max) {
            return RequiredParam(IntParam(name, min, true, min, static_cast<double>(max)));
        };
        const auto add = [&](std::string_view id, const char* summary, std::vector<PortSpec> inputs,
                             PortSpec output, std::vector<ParamSpec> params) {
            auto schema = BaseOperator(std::string(id), OperatorKind::GpuPass, summary,
                                       FrameFrequency(), Frequency::Frame, "nw.lower.hlsl.render");
            schema.inputs = std::move(inputs);
            schema.params = std::move(params);
            schema.produces_resource = output.type == LogicalType::RenderImage;
            if (schema.produces_resource) schema.resource_descriptor = RenderImageDescriptor();
            schema.outputs.push_back(std::move(output));
            registry.Register(std::move(schema));
        };
        add(kFrameColorSource, "Procedural clocked frame color source", {}, image("image"),
            {integer("duration_ticks", 3, 4294967295LL)});
        add(kFrameColorResolve, "Owned same-frame color resolve", {image("image")}, image("out"),
            {integer("ordinal", 0, 1)});
        add(kFrameColorMaterial, "Owned frame-color material view", {image("view")}, material("out"),
            {integer("ordinal", 0, 1), integer("uv_u_quarters", -8, 8), integer("uv_v_quarters", -8, 8),
             integer("mask", 0, 255), integer("fog_sixteenths", 0, 15), integer("tint_r", 0, 255),
             integer("tint_g", 0, 255), integer("tint_b", 0, 255)});
        add(kFrameColorBank, "Two ordered frame-color material draws",
            {material("material0"), material("material1")}, image("image"), {});
    }

    // These are logical authoring values, not frame shaders or GPU handles.
    {
        const auto add = [&](const char* id, const char* summary, LogicalType type,
                             std::vector<PortSpec> inputs,
                             std::vector<ParamSpec> params) {
            auto schema = BaseOperator(id, OperatorKind::CpuControl, summary,
                                       InitializationFrequency(),
                                       Frequency::Initialization, kFilmCompositionLowering);
            schema.inputs = std::move(inputs);
            schema.outputs = {Port("out", type, Residency::Logical)};
            schema.params = std::move(params);
            registry.Register(std::move(schema));
        };
        const auto required = [](ParamSpec spec) {
            spec.required = true;
            spec.default_value.reset();
            return spec;
        };
        const auto logical = [](const char* id, LogicalType type) {
            return Port(id, type, Residency::Logical);
        };
        add("nw.film.clock", "Fixed-rate film clock and canvas", LogicalType::FilmClock, {},
            {IntParam("rate", 48000, true, 48000, 48000),
             IntParam("width", 1920, true, 1920, 1920),
             IntParam("height", 1080, true, 1080, 1080)});
        add("nw.film.clip_begin", "Empty ordered clip list", LogicalType::FilmClips, {}, {});
        add("nw.film.clip", "Append an editable production clip", LogicalType::FilmClips,
            {logical("previous", LogicalType::FilmClips)},
            {required(StringParam("production", "")), required(StringParam("label", "")),
             required(IntParam("duration", 0, true, 1, kMaxFilmEndpoint)),
             required(IntParam("local_start", 0, true, 0, kMaxFilmEndpoint - 1))});
        add("nw.film.title_begin", "Empty ordered overlay list", LogicalType::FilmTitles, {}, {});
        add("nw.film.title", "Append a timed title overlay", LogicalType::FilmTitles,
            {logical("previous", LogicalType::FilmTitles)},
            {required(StringParam("source", "")), required(StringParam("layer", "")),
             required(IntParam("begin", 0, true, 0, kMaxFilmEndpoint)),
             required(IntParam("end", 0, true, 0, kMaxFilmEndpoint)),
             FloatParam("fade_in", .1, true, 0, 1), FloatParam("fade_out", .9, true, 0, 1)});
        add("nw.film.title_mirror", "Add text aligned opposite the preceding title", LogicalType::FilmTitles,
            {logical("previous", LogicalType::FilmTitles)},
            {required(StringParam("source", "")), required(StringParam("text", ""))});
        add("nw.film.score", "Reference an exact procedural film score", LogicalType::FilmScore,
            {}, {required(StringParam("source", "")), required(StringParam("sha256", ""))});
        add("nw.film.coda", "Author a silent end credit", LogicalType::FilmCoda, {},
            {IntParam("duration", 96000, true, 1, kMaxFilmEndpoint),
             required(StringParam("text", ""))});
        add("nw.film.compose", "Single editable film composition", LogicalType::FilmComposition,
            {logical("clock", LogicalType::FilmClock), logical("clips", LogicalType::FilmClips),
             logical("titles", LogicalType::FilmTitles), logical("score", LogicalType::FilmScore),
             logical("coda", LogicalType::FilmCoda)}, {});
        // Optional parameters still contribute to the operator contract digest.
        // Preserve the complete v1 schema for existing compositions.
        auto compose_v2 = *registry.Find("nw.film.compose", SemanticVersion{1, 0, 0});
        compose_v2.version = SemanticVersion{2, 0, 0};
        compose_v2.lowering_hook_version = "2.0.0";
        compose_v2.params = {OptionalAuthoredParam(StringParam("glare", ""))};
        registry.Register(std::move(compose_v2));
    }

    // ---- CPU control / math ------------------------------------------------
    {
        OperatorSchema schema = BaseOperator(
            "nw.math.scalar_const", OperatorKind::CpuControl,
            "Full-precision scalar authoring constant", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.math");
        schema.outputs = {Port("out", LogicalType::Scalar, Residency::Cpu)};
        schema.params = {FloatParam("value", 0.0)};
        schema.allowed_seed_behaviors = {SeedBehavior::None,
                                         SeedBehavior::Explicit};
        registry.Register(std::move(schema));
    }
    for (const auto& [id, dimension] :
         std::vector<std::pair<std::string, std::uint32_t>>{
             {"nw.math.vec2_const", 2u},
             {"nw.math.vec3_const", 3u},
             {"nw.math.vec4_const", 4u}}) {
        OperatorSchema schema = BaseOperator(
            id, OperatorKind::CpuControl,
            "Full-precision vector authoring constant", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.math");
        schema.outputs = {
            Port("out", LogicalType::Vector, Residency::Cpu, dimension)};
        schema.params = {VectorParam(
            "value", dimension == 2u   ? ParamType::Vec2
                     : dimension == 3u ? ParamType::Vec3
                                       : ParamType::Vec4)};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.math.mat4_const", OperatorKind::CpuControl,
            "Full-precision matrix authoring constant", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.math");
        schema.outputs = {
            Port("out", LogicalType::Matrix, Residency::Cpu, 4u)};
        schema.params = {VectorParam("value", ParamType::Mat4)};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.math.add", OperatorKind::CpuControl, "Scalar addition",
            AllFrequencies(), Frequency::Frame, "nw.lower.cpu.math");
        schema.inputs = {Port("a", LogicalType::Scalar, Residency::Cpu),
                         Port("b", LogicalType::Scalar, Residency::Cpu)};
        schema.outputs = {Port("out", LogicalType::Scalar, Residency::Cpu)};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.math.mul", OperatorKind::CpuControl, "Scalar multiplication",
            AllFrequencies(), Frequency::Frame, "nw.lower.cpu.math");
        schema.inputs = {Port("a", LogicalType::Scalar, Residency::Cpu),
                         Port("b", LogicalType::Scalar, Residency::Cpu)};
        schema.outputs = {Port("out", LogicalType::Scalar, Residency::Cpu)};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.math.sin", OperatorKind::CpuControl, "Scalar sine",
            AllFrequencies(), Frequency::Frame, "nw.lower.cpu.math");
        schema.inputs = {Port("x", LogicalType::Scalar, Residency::Cpu)};
        schema.outputs = {Port("out", LogicalType::Scalar, Residency::Cpu)};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.math.clamp01", OperatorKind::CpuControl,
            "Clamp scalar to the unit interval", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.math");
        schema.inputs = {Port("x", LogicalType::Scalar, Residency::Cpu)};
        schema.outputs = {Port("out", LogicalType::Scalar, Residency::Cpu)};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.math.vec4_scale", OperatorKind::CpuControl,
            "Scale a vec4 by a scalar", AllFrequencies(), Frequency::Frame,
            "nw.lower.cpu.math");
        schema.inputs = {Port("v", LogicalType::Vector, Residency::Cpu, 4u),
                         Port("s", LogicalType::Scalar, Residency::Cpu)};
        schema.outputs = {
            Port("out", LogicalType::Vector, Residency::Cpu, 4u)};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.math.vec4_split", OperatorKind::CpuControl,
            "Split a vec4 into four scalar outputs", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.math");
        schema.inputs = {Port("v", LogicalType::Vector, Residency::Cpu, 4u)};
        schema.outputs = {
            Port("x", LogicalType::Scalar, Residency::Cpu),
            Port("y", LogicalType::Scalar, Residency::Cpu),
            Port("z", LogicalType::Scalar, Residency::Cpu),
            Port("w", LogicalType::Scalar, Residency::Cpu)};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.math.dot", OperatorKind::CpuControl, "Vec3 dot product",
            AllFrequencies(), Frequency::Frame, "nw.lower.cpu.math");
        schema.inputs = {Port("a", LogicalType::Vector, Residency::Cpu, 3u),
                         Port("b", LogicalType::Vector, Residency::Cpu, 3u)};
        schema.outputs = {Port("out", LogicalType::Scalar, Residency::Cpu)};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.control.smoothstep", OperatorKind::CpuControl,
            "Deterministic scalar smoothstep", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.control");
        schema.inputs = {Port("edge0", LogicalType::Scalar, Residency::Cpu),
                         Port("edge1", LogicalType::Scalar, Residency::Cpu),
                         Port("x", LogicalType::Scalar, Residency::Cpu)};
        schema.outputs = {Port("out", LogicalType::Scalar, Residency::Cpu)};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.control.seed", OperatorKind::CpuControl,
            "Explicit or graph-derived deterministic seed", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.control");
        schema.outputs = {Port("out", LogicalType::Scalar, Residency::Cpu)};
        schema.default_seed_behavior = SeedBehavior::DerivedFromGraph;
        schema.allowed_seed_behaviors = {
            SeedBehavior::Explicit, SeedBehavior::DerivedFromGraph,
            SeedBehavior::ExplicitNodeId};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.control.image_cpu_passthrough", OperatorKind::CpuControl,
            "Explicit CPU-resident render-image passthrough", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.control");
        schema.inputs = {ResourcePort("image", LogicalType::RenderImage,
                                      Residency::Cpu,
                                      RenderImageDescriptor())};
        schema.outputs = {ResourcePort("out", LogicalType::RenderImage,
                                       Residency::Cpu,
                                       RenderImageDescriptor())};
        schema.resource_descriptor = RenderImageDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.proc.hash_noise", OperatorKind::CpuControl,
            "Deterministic hash-noise procedural oracle", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.procedural");
        schema.inputs = {Port("seed", LogicalType::Scalar, Residency::Cpu)};
        schema.outputs = {Port("out", LogicalType::Scalar, Residency::Cpu)};
        schema.default_seed_behavior = SeedBehavior::DerivedFromGraph;
        schema.allowed_seed_behaviors = {
            SeedBehavior::Explicit, SeedBehavior::DerivedFromGraph,
            SeedBehavior::DerivedFromUpstream};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.proc.value_noise", OperatorKind::CpuControl,
            "Deterministic value-noise procedural oracle", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.procedural");
        schema.inputs = {
            Port("position", LogicalType::Vector, Residency::Cpu, 3u)};
        schema.outputs = {Port("out", LogicalType::Scalar, Residency::Cpu)};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.proc.checker", OperatorKind::CpuControl,
            "Deterministic checker procedural oracle", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.procedural");
        schema.inputs = {
            Port("uv", LogicalType::Vector, Residency::Cpu, 2u),
            Port("scale", LogicalType::Scalar, Residency::Cpu)};
        schema.outputs = {Port("out", LogicalType::Scalar, Residency::Cpu)};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.proc.palette", OperatorKind::CpuControl,
            "Deterministic cosine palette procedural oracle", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.procedural");
        schema.inputs = {Port("t", LogicalType::Scalar, Residency::Cpu)};
        schema.outputs = {
            Port("out", LogicalType::Vector, Residency::Cpu, 3u)};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.curve.keyframes", OperatorKind::CpuControl,
            "Canonical keyframe curve authoring value", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.curve");
        schema.outputs = {Port("out", LogicalType::Curve, Residency::Cpu)};
        schema.params = {
            StringParam("keys", "0:0;1:1"),
            EnumParam("interpolation", "linear", {"linear", "step"})};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.curve.sample", OperatorKind::CpuControl,
            "Sample a canonical curve at a scalar time", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.curve");
        schema.inputs = {Port("curve", LogicalType::Curve, Residency::Cpu),
                         Port("t", LogicalType::Scalar, Residency::Cpu)};
        schema.outputs = {Port("out", LogicalType::Scalar, Residency::Cpu)};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.scene.flat", OperatorKind::CpuControl,
            "Flat scene table authoring value", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.scene");
        schema.outputs = {
            Port("out", LogicalType::SceneTable, Residency::Cpu)};
        schema.params = {StringParam("entries", "")};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.camera.perspective", OperatorKind::CpuControl,
            "Perspective camera authoring value", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.camera");
        schema.outputs = {Port("out", LogicalType::Camera, Residency::Cpu)};
        schema.params = {
            FloatParam("fov_degrees", 60.0, true, 1.0, 179.0,
                       NormalizationRule::FiniteOnly),
            FloatParam("aspect", 16.0 / 9.0, true, 0.0001, 1000.0),
            FloatParam("near", 0.1, true, 0.000001, 1000000.0),
            FloatParam("far", 1000.0, true, 0.000001, 1000000000.0)};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.light.directional", OperatorKind::CpuControl,
            "Directional light authoring value", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.light");
        schema.outputs = {Port("out", LogicalType::Light, Residency::Cpu)};
        ParamSpec direction = VectorParam("direction", ParamType::Vec3);
        direction.normalization = NormalizationRule::NormalizeVector;
        if (direction.default_value) {
            direction.default_value->components[1] = -1.0;
        }
        ParamSpec color = VectorParam("color", ParamType::Vec3);
        schema.params = {direction, color};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.light.directional", OperatorKind::CpuControl,
            "Static world-emission directional light for raster materials",
            RuntimeFrequencies(), Frequency::Frame, "nw.lower.cpu.light");
        schema.version = SemanticVersion{2, 0, 0};
        schema.outputs = {Port("out", LogicalType::Light, Residency::Cpu)};
        ParamSpec direction = RequiredParam(VectorParam("direction", ParamType::Vec3));
        direction.normalization = NormalizationRule::FiniteOnly;
        schema.params = {direction,
            RequiredParam(VectorParam("color", ParamType::Vec3)),
            RequiredParam(VectorParam("ambient", ParamType::Vec3)),
            // The v2 bounds apply after binary32 admission, like its colors.
            // Keep the original authored double in the canonical value.
            RequiredParam(FloatParam("amplitude", 0.0))};
        registry.Register(schema);
        schema.version = SemanticVersion{3, 0, 0};
        schema.params.push_back(RequiredParam(VectorParam("specular", ParamType::Vec3)));
        registry.Register(schema);
        schema.version = SemanticVersion{4, 0, 0};
        schema.params.push_back(RequiredParam(IntParam("mask", 0, true, 1.0, 16777215.0)));
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.material.describe", OperatorKind::CpuControl,
            "Material description authoring value", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.material");
        schema.inputs = {
            Port("base_color", LogicalType::Vector, Residency::Cpu, 4u),
            Port("roughness", LogicalType::Scalar, Residency::Cpu)};
        schema.outputs = {Port("out", LogicalType::Material, Residency::Cpu)};
        schema.params = {
            FloatParam("metallic", 0.0, true, 0.0, 1.0,
                       NormalizationRule::Clamp01),
            FloatParam("specular", 0.5, true, 0.0, 1.0,
                       NormalizationRule::Clamp01)};
        registry.Register(std::move(schema));
    }
    // ---- NW-06 procedural scene proof operators ---------------------------
    {
        OperatorSchema schema = BaseOperator(
            "nw.texture.noise2d", OperatorKind::CpuControl,
            "Seeded bounded two-dimensional value-noise texture recipe",
            AllFrequencies(), Frequency::Frame, "nw.lower.cpu.recipe");
        schema.outputs = {ResourcePort(
            "out", LogicalType::TextureRecipe, Residency::Logical,
            TextureDescriptor())};
        schema.params = {
            IntParam("width", 256, true, 1.0, 8192.0, true),
            IntParam("height", 256, true, 1.0, 8192.0, true),
            EnumParam("format", "r8g8b8a8_unorm",
                      {"r8g8b8a8_unorm", "rgba32f"}),
            IntParam("seed", 0, true, 0.0, 4294967295.0),
            IntParam("octaves", 4, true, 1.0, 8.0),
            FloatParam("scale", 8.0, true, 0.000001, 100000.0),
            FloatParam("lacunarity", 2.0, true, 1.0, 100.0),
            FloatParam("gain", 0.5, true, 0.0, 1.0)};
        schema.resource_descriptor = TextureDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.mesh.torus", OperatorKind::CpuControl,
            "Parametric torus mesh recipe", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.recipe");
        schema.outputs = {ResourcePort(
            "out", LogicalType::MeshRecipe, Residency::Logical,
            MeshDescriptor())};
        schema.params = {
            IntParam("major_segments", 64, true, 3.0, 4096.0, true),
            IntParam("minor_segments", 32, true, 3.0, 4096.0, true),
            FloatParam("major_radius", 0.7, true, 0.000001, 1000000.0),
            FloatParam("minor_radius", 0.3, true, 0.000001, 1000000.0)};
        schema.resource_descriptor = MeshDescriptor();
        registry.Register(std::move(schema));
    }

    // ---- NW-06 closed stateless raster source operators --------------------
    {
        OperatorSchema schema = BaseOperator(
            "nw.mesh.box", OperatorKind::CpuControl,
            "Welded tessellated closed quad box recipe", InitializationFrequency(),
            Frequency::Initialization, "nw.lower.cpu.recipe");
        schema.outputs = {ResourcePort("out", LogicalType::MeshRecipe,
                                       Residency::Logical, MeshDescriptor())};
        schema.params = {
            RequiredParam(VectorParam("tessellation", ParamType::Vec3)),
            RequiredParam(VectorParam("scale", ParamType::Vec3)),
            RequiredParam(VectorParam("translation", ParamType::Vec3))};
        schema.resource_descriptor = MeshDescriptor();
        registry.Register(schema);
        schema.version = SemanticVersion{2, 0, 0};
        schema.params.push_back(RequiredParam(EnumParam("uv_layout", "", {"position", "cube_faces"})));
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.mesh.subdivide", OperatorKind::CpuControl,
            "Bounded closed quad subdivision with smooth sine normals",
            InitializationFrequency(), Frequency::Initialization,
            "nw.lower.cpu.recipe");
        schema.inputs = {ResourcePort("mesh", LogicalType::MeshRecipe,
                                      Residency::Logical, MeshDescriptor())};
        schema.outputs = {ResourcePort("out", LogicalType::MeshRecipe,
                                       Residency::Logical, MeshDescriptor())};
        schema.params = {
            RequiredParam(IntParam("iterations", 0, true, 0.0, 2.0)),
            RequiredParam(FloatParam("alpha", 0.0, true, 0.0, 1.0)),
            RequiredParam(EnumParam("normals", "", {"smooth_sine"}))};
        schema.resource_descriptor = MeshDescriptor();
        registry.Register(schema);
        schema.version = SemanticVersion{2, 0, 0};
        schema.params[0] = RequiredParam(IntParam("iterations", 0, true, 0.0, 3.0));
        schema.params[2] = RequiredParam(EnumParam("normals", "", {"smooth_sine", "zero"}));
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.texture.layered", OperatorKind::CpuControl,
            "Bounded typed packed image layer recipe", InitializationFrequency(),
            Frequency::Initialization, "nw.lower.cpu.recipe");
        schema.outputs = {ResourcePort("out", LogicalType::TextureRecipe,
                                       Residency::Logical, TextureDescriptor())};
        schema.params = {RequiredParam(StringParam("recipe", ""))};
        schema.resource_descriptor = TextureDescriptor();
        registry.Register(schema);
        schema.version = SemanticVersion{2, 0, 0};
        registry.Register(schema);
        schema.version = SemanticVersion{3, 0, 0};
        schema.summary = "Bounded source sinusoidal gradient texture recipe";
        registry.Register(schema);
        schema.version = SemanticVersion{4, 0, 0};
        schema.summary = "Absolute-per-octave signed source gradient texture";
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.scene.affine", OperatorKind::CpuControl,
            "Ordered bounded affine scene recipe", InitializationFrequency(),
            Frequency::Initialization, "nw.lower.cpu.recipe");
        schema.outputs = {Port("out", LogicalType::SceneTable, Residency::Cpu)};
        schema.params = {RequiredParam(StringParam("transforms", ""))};
        registry.Register(schema);
        schema.version = SemanticVersion{2, 0, 0};
        registry.Register(schema);
        schema.version = SemanticVersion{3, 0, 0};
        registry.Register(schema);
        schema.version = SemanticVersion{4, 0, 0};
        schema.summary = "Ordered finite affine recipe with independent scalar cubic terms";
        registry.Register(schema);
        schema.version = SemanticVersion{5, 0, 0};
        schema.summary = "Ordered finite affine stages with tracked translation and an optional shared bank";
        schema.inputs = {Port("bank", LogicalType::SceneTable, Residency::Cpu)};
        registry.Register(schema);
        schema.version = SemanticVersion{6, 0, 0};
        schema.summary = "Ordered source affine stages with independent packed translation or rotation";
        registry.Register(schema);
        schema.version = SemanticVersion{7, 0, 0};
        schema.summary = "Bounded parent hierarchy with source TCB curves and optional rigid bank";
        schema.inputs.push_back(Port("parent", LogicalType::SceneTable, Residency::Cpu));
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.camera.fixed", OperatorKind::CpuControl,
            "Explicit fixed camera for the closed raster route",
            RuntimeFrequencies(), Frequency::Frame, "nw.lower.cpu.camera");
        schema.outputs = {Port("out", LogicalType::Camera, Residency::Cpu)};
        schema.params = {
            RequiredParam(VectorParam("position", ParamType::Vec3)),
            RequiredParam(VectorParam("euler_radians", ParamType::Vec3)),
            RequiredParam(VectorParam("projection_scale", ParamType::Vec2)),
            RequiredParam(FloatParam("near", 0.0, true, 0.0625, 1.0)),
            RequiredParam(FloatParam("far", 0.0, true, 2.0, 1024.0))};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.light.point", OperatorKind::CpuControl,
            "Bounded point light with constant attenuation",
            RuntimeFrequencies(), Frequency::Frame, "nw.lower.cpu.light");
        schema.outputs = {Port("out", LogicalType::Light, Residency::Cpu)};
        schema.params = {
            RequiredParam(VectorParam("position", ParamType::Vec3)),
            RequiredParam(VectorParam("diffuse", ParamType::Vec3)),
            RequiredParam(VectorParam("ambient", ParamType::Vec3)),
            RequiredParam(FloatParam("range", 0.0, true, 0.0625, 256.0)),
            RequiredParam(FloatParam("amplitude", 0.0, true, 0.0, 4.0)),
            RequiredParam(VectorParam("attenuation", ParamType::Vec3))};
        registry.Register(schema);
        schema.version = SemanticVersion{2, 0, 0};
        schema.params.push_back(RequiredParam(VectorParam("specular", ParamType::Vec3)));
        registry.Register(schema);
        schema.version = SemanticVersion{3, 0, 0};
        schema.params.push_back(RequiredParam(IntParam("mask", 0, true, 1.0, 16777215.0)));
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.material.raster_pass", OperatorKind::CpuControl,
            "One typed pass in a bounded raster material chain",
            RuntimeFrequencies(), Frequency::Frame, "nw.lower.cpu.material");
        schema.inputs = {
            ResourcePort("texture", LogicalType::TextureRecipe, Residency::Gpu,
                         TextureDescriptor()),
            Port("previous", LogicalType::Material, Residency::Cpu)};
        schema.outputs = {Port("out", LogicalType::Material, Residency::Cpu)};
        schema.params = {
            RequiredParam(EnumParam("coordinates", "", {"camera_normal", "camera_position"})),
            RequiredParam(VectorParam("uv_scale", ParamType::Vec3)),
            RequiredParam(VectorParam("uv_rotation", ParamType::Vec3)),
            RequiredParam(VectorParam("uv_translation", ParamType::Vec3)),
            RequiredParam(VectorParam("diffuse", ParamType::Vec3)),
            RequiredParam(VectorParam("ambient", ParamType::Vec3)),
            RequiredParam(VectorParam("emissive", ParamType::Vec3)),
            RequiredParam(EnumParam("blend", "", {"replace", "add"})),
            RequiredParam(EnumParam("depth", "", {"off", "read", "read_write"})),
            RequiredParam(EnumParam("cull", "", {"back", "front", "none"})),
            OptionalAuthoredParam(StringParam("projection_translation_track", ""))};
        registry.Register(schema);
        schema.version = SemanticVersion{2, 0, 0};
        schema.params[0] = RequiredParam(EnumParam("coordinates", "", {"camera_normal", "camera_position", "uv0", "camera_reflection"}));
        schema.params[7] = RequiredParam(EnumParam("blend", "", {"replace", "add", "smooth"}));
        schema.params.push_back(RequiredParam(VectorParam("specular", ParamType::Vec3)));
        schema.params.push_back(RequiredParam(FloatParam("specular_power", 0.0, true, 0.0, 128.0)));
        schema.params.push_back(RequiredParam(EnumParam("specular_mode", "", {"off", "camera_local"})));
        registry.Register(schema);
        schema.version = SemanticVersion{3, 0, 0};
        schema.params.push_back(RequiredParam(EnumParam("normal_mode", "", {"unit", "source"})));
        schema.params.push_back(RequiredParam(IntParam("light_mask", 0, true, 0.0, 16777215.0)));
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.mesh.section_surface", OperatorKind::CpuControl,
            "Bounded indexed section surface recipe", InitializationFrequency(),
            Frequency::Initialization, "nw.lower.cpu.recipe");
        schema.outputs = {ResourcePort("out", LogicalType::MeshRecipe, Residency::Logical, MeshDescriptor())};
        schema.params = {RequiredParam(StringParam("recipe", ""))};
        schema.resource_descriptor = MeshDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.mesh.indexed_cage", OperatorKind::CpuControl,
            "Editable closed indexed polygon cage", InitializationFrequency(),
            Frequency::Initialization, "nw.lower.cpu.recipe");
        schema.outputs = {ResourcePort("out", LogicalType::MeshRecipe, Residency::Logical, MeshDescriptor())};
        schema.params = {RequiredParam(StringParam("recipe", ""))};
        schema.resource_descriptor = MeshDescriptor();
        registry.Register(schema);
        schema.version = SemanticVersion{2, 0, 0};
        schema.summary = "Editable indexed cage with source-ordered subdivision fans";
        registry.Register(schema);
        schema.version = SemanticVersion{3, 0, 0};
        schema.summary = "Source-ordered cage with signed post-emission position scaling";
        registry.Register(std::move(schema));
    }
    for (const SemanticVersion version : {SemanticVersion{1, 0, 0}, SemanticVersion{2, 0, 0},
                                         SemanticVersion{3, 0, 0}, SemanticVersion{4, 0, 0},
                                         SemanticVersion{5, 0, 0}, SemanticVersion{6, 0, 0},
                                         SemanticVersion{7, 0, 0}, SemanticVersion{8, 0, 0},
                                         SemanticVersion{9, 0, 0}, SemanticVersion{10, 0, 0}, SemanticVersion{11, 0, 0}}) {
        OperatorSchema schema = BaseOperator(
            "nw.render.raster_passes", OperatorKind::GpuPass,
            "Closed indexed LDR raster passes with explicit generated inputs",
            RuntimeFrequencies(), Frequency::Frame, "nw.lower.hlsl.render");
        schema.inputs = {
            ResourcePort("mesh", LogicalType::MeshRecipe, Residency::Gpu, MeshDescriptor()),
            Port("scene", LogicalType::SceneTable, Residency::Gpu),
            Port("material", LogicalType::Material, Residency::Cpu),
            Port("camera", LogicalType::Camera, Residency::Cpu),
            Port("light", LogicalType::Light, Residency::Cpu)};
        schema.version = version;
        if (version != SemanticVersion{1, 0, 0}) {
            schema.inputs.push_back(Port("light_aux", LogicalType::Light, Residency::Cpu));
        }
        if (version == SemanticVersion{9, 0, 0}) {
            schema.inputs.push_back(Port("light_extra", LogicalType::Light, Residency::Cpu));
        }
        if (version == SemanticVersion{9, 0, 0} || version == SemanticVersion{10, 0, 0}) {
            schema.inputs.push_back(Port("scene_extra", LogicalType::SceneTable, Residency::Gpu));
        }
        const bool grouped = version == SemanticVersion{4, 0, 0} ||
            version == SemanticVersion{5, 0, 0} || version == SemanticVersion{6, 0, 0} ||
            version == SemanticVersion{7, 0, 0} || version == SemanticVersion{8, 0, 0} ||
            version == SemanticVersion{9, 0, 0} || version == SemanticVersion{10, 0, 0};
        if (grouped) {
            schema.inputs.push_back(ResourcePort("mesh_aux", LogicalType::MeshRecipe, Residency::Gpu, MeshDescriptor()));
            schema.inputs.push_back(Port("scene_aux", LogicalType::SceneTable, Residency::Gpu));
            schema.inputs.push_back(Port("material_aux", LogicalType::Material, Residency::Cpu));
        }
        if (version == SemanticVersion{10, 0, 0}) {
            for (const auto* port : {"mesh_cage", "mesh_cage_aux"})
                schema.inputs.push_back(ResourcePort(port, LogicalType::MeshRecipe, Residency::Gpu, MeshDescriptor()));
            for (const auto* port : {"scene_cage", "scene_cage_aux"})
                schema.inputs.push_back(Port(port, LogicalType::SceneTable, Residency::Gpu));
            for (const auto* port : {"material_cage", "material_cage_aux"})
                schema.inputs.push_back(Port(port, LogicalType::Material, Residency::Cpu));
            schema.inputs.push_back(Port("rotor", LogicalType::SceneTable, Residency::Cpu));
        }
        if (version == SemanticVersion{11, 0, 0}) {
            schema.inputs = {Port("camera", LogicalType::Camera, Residency::Cpu)};
            for (std::uint32_t i = 0u; i < 4u; ++i) {
                schema.inputs.push_back(ResourcePort("mesh_"+std::to_string(i),LogicalType::MeshRecipe,Residency::Gpu,MeshDescriptor()));
                schema.inputs.push_back(Port("material_"+std::to_string(i),LogicalType::Material,Residency::Cpu));
                schema.inputs.push_back(Port("light_"+std::to_string(i),LogicalType::Light,Residency::Cpu));
            }
            for (std::uint32_t i = 0u; i < 8u; ++i)
                schema.inputs.push_back(Port("scene_"+std::to_string(i),LogicalType::SceneTable,Residency::Gpu));
        }
        schema.outputs = {ResourcePort("image", LogicalType::RenderImage,
                                       Residency::Gpu, RenderImageDescriptor())};
        schema.params = {
            RequiredParam(IntParam("duration_ticks", 0, true, 1.0, 4294967295.0)),
            RequiredParam(VectorParam("content_aspect", ParamType::Vec2)),
            OptionalAuthoredParam(StringParam("screen_layers", ""))};
        if (version == SemanticVersion{11, 0, 0}) {
            schema.params.back() = RequiredParam(StringParam("screen_layers", ""));
            schema.params.push_back(RequiredParam(StringParam("draw_groups", "")));
            schema.params.push_back(RequiredParam(StringParam("rgb_filter", "")));
        }
        if (version == SemanticVersion{3, 0, 0} || version == SemanticVersion{7, 0, 0} ||
            version == SemanticVersion{10, 0, 0}) {
            schema.params.push_back(RequiredParam(StringParam("rgb_filter", "")));
        } else if (grouped) {
            schema.params.push_back(OptionalAuthoredParam(StringParam("rgb_filter", "")));
        }
        schema.produces_resource = true;
        schema.resource_descriptor = RenderImageDescriptor();
        registry.Register(std::move(schema));
    }

    {
        auto register_recipe = [&](const char* id, const char* summary, PortSpec output,
                                   std::vector<PortSpec> inputs, bool frame,
                                   SemanticVersion version = SemanticVersion{1, 0, 0}) {
            OperatorSchema schema = BaseOperator(id, OperatorKind::CpuControl, summary,
                frame ? RuntimeFrequencies() : InitializationFrequency(),
                frame ? Frequency::Frame : Frequency::Initialization, "nw.lower.cpu.recipe");
            schema.version = version;
            schema.inputs = std::move(inputs);
            schema.outputs = {std::move(output)};
            schema.params = {RequiredParam(StringParam("recipe", ""))};
            registry.Register(std::move(schema));
        };
        register_recipe("nw.texture.channels15", "Packed procedural rectangle, blur and transform image",
            ResourcePort("out", LogicalType::TextureRecipe, Residency::Logical, TextureDescriptor()), {}, false);
        register_recipe("nw.texture.channels15", "Explicit RGBA8 base and colored 15-bit rectangle image",
            ResourcePort("out", LogicalType::TextureRecipe, Residency::Logical, TextureDescriptor()), {}, false,
            SemanticVersion{2, 0, 0});
        register_recipe("nw.texture.channels15", "Bounded ordered 15-bit Dots scatter with explicit RGBA8 endpoints",
            ResourcePort("out", LogicalType::TextureRecipe, Residency::Logical, TextureDescriptor()), {}, false,
            SemanticVersion{3, 0, 0});
        register_recipe("nw.texture.channels15", "Ordered packed 15-bit glow and transform image program",
            ResourcePort("out", LogicalType::TextureRecipe, Residency::Logical, TextureDescriptor()), {}, false,
            SemanticVersion{4, 0, 0});
        {
            OperatorSchema schema = BaseOperator("nw.texture.ramp15", OperatorKind::CpuControl,
                "Packed-15 linear color ramp", InitializationFrequency(),
                Frequency::Initialization, "nw.lower.cpu.recipe");
            schema.outputs = {ResourcePort("out", LogicalType::TextureRecipe,
                                           Residency::Logical, TextureDescriptor())};
            for (const auto name : {"width", "height"})
                schema.params.push_back(RequiredParam(IntParam(name, 0, true, 2, 1024, true)));
            for (const auto name : {"low_r", "low_g", "low_b", "low_a",
                                    "high_r", "high_g", "high_b", "high_a"})
                schema.params.push_back(RequiredParam(IntParam(name, 0, true, 0, 255)));
            for (const auto name : {"origin_q15", "step_x_q15", "step_y_q15"})
                schema.params.push_back(RequiredParam(IntParam(name, 0, true, -(1 << 20), 1 << 20)));
            registry.Register(schema);
            schema.version = SemanticVersion{2, 0, 0};
            registry.Register(std::move(schema));
        }
        {
            const auto bitmap_filter = [](const char* id, const char* text) {
                auto schema = BaseOperator(id, OperatorKind::CpuControl, text, InitializationFrequency(),
                                           Frequency::Initialization, "nw.lower.cpu.recipe");
                schema.inputs = {ResourcePort("source", LogicalType::TextureRecipe,
                                              Residency::Logical, TextureDescriptor())};
                schema.outputs = {ResourcePort("out", LogicalType::TextureRecipe,
                                               Residency::Logical, TextureDescriptor())};
                return schema;
            };
            auto glow = bitmap_filter("nw.texture.glow_rect15", "Packed-15 circular glow");
            for (const auto name : {"cx", "cy"})
                glow.params.push_back(RequiredParam(FloatParam(name, 0, true, -4, 4)));
            for (const auto name : {"rx", "ry", "sx", "sy"})
                glow.params.push_back(RequiredParam(FloatParam(name, 0, true, 0, 4)));
            for (const auto name : {"r", "g", "b", "a"})
                glow.params.push_back(RequiredParam(IntParam(name, 0, true, 0, 255)));
            glow.params.push_back(RequiredParam(FloatParam("alpha", 0, true, 0, 1)));
            glow.params.push_back(RequiredParam(FloatParam("power", 0, true, 1.0 / 65536.0, 16)));
            registry.Register(std::move(glow));

            auto tone = bitmap_filter("nw.texture.tone15", "Packed-15 contrast, brightness and saturation");
            tone.params = {RequiredParam(FloatParam("saturation", 0, true, 0, 1)),
                           RequiredParam(FloatParam("contrast", 0, true, 0.125, 4)),
                           RequiredParam(FloatParam("brightness", 0, true, 0, 4))};
            registry.Register(std::move(tone));
        }
        {
            auto perlin = BaseOperator("nw.texture.perlin15", OperatorKind::CpuControl,
                "Packed-15 fixed-row Perlin", InitializationFrequency(),
                Frequency::Initialization, "nw.lower.cpu.recipe");
            perlin.outputs = {ResourcePort("out", LogicalType::TextureRecipe,
                                            Residency::Logical, TextureDescriptor())};
            for (const auto name : {"width", "height"})
                perlin.params.push_back(RequiredParam(IntParam(name, 0, true, 2, 1024, true)));
            perlin.params.push_back(RequiredParam(IntParam("frequency", 0, true, 0, 8)));
            perlin.params.push_back(RequiredParam(IntParam("octaves", 0, true, 1, 4)));
            perlin.params.push_back(RequiredParam(IntParam("seed", 0, true, 0, 255)));
            for (const auto name : {"low_r", "low_g", "low_b", "low_a",
                                    "high_r", "high_g", "high_b", "high_a"})
                perlin.params.push_back(RequiredParam(IntParam(name, 0, true, 0, 255)));
            perlin.params.push_back(RequiredParam(FloatParam("fadeoff", 0, true, 0, 1)));
            perlin.params.push_back(RequiredParam(FloatParam("amplitude", 0, true, 0, 1)));
            perlin.params.push_back(RequiredParam(FloatParam("gamma", 0, true, 0.5, 4)));
            registry.Register(std::move(perlin));
            auto add = BaseOperator("nw.texture.add15", OperatorKind::CpuControl,
                "Ordered saturated packed-15 join", InitializationFrequency(),
                Frequency::Initialization, "nw.lower.cpu.recipe");
            add.inputs = {ResourcePort("left", LogicalType::TextureRecipe, Residency::Logical, TextureDescriptor()),
                          ResourcePort("right", LogicalType::TextureRecipe, Residency::Logical, TextureDescriptor())};
            add.outputs = {ResourcePort("out", LogicalType::TextureRecipe, Residency::Logical, TextureDescriptor())};
            registry.Register(add);
            add.version = SemanticVersion{2, 0, 0};
            registry.Register(std::move(add));
        }
        register_recipe("nw.mesh.displaced_pair", "Displaced face grids, centered forward bend and flash grid",
            ResourcePort("out", LogicalType::MeshRecipe, Residency::Logical, MeshDescriptor()),
            {ResourcePort("height", LogicalType::TextureRecipe, Residency::Logical, TextureDescriptor())}, false);
        register_recipe("nw.scene.repeated_affine", "Repeated affine instances and animated root",
            Port("out", LogicalType::SceneTable, Residency::Cpu), {}, false);
        register_recipe("nw.scene.repeated_affine", "Source-ordered nested affine instance bank",
            Port("out", LogicalType::SceneTable, Residency::Cpu), {}, false, SemanticVersion{2, 0, 0});
        register_recipe("nw.camera.tracked", "Tracked position and rotation curves",
            Port("out", LogicalType::Camera, Residency::Cpu), {}, true);
        register_recipe("nw.camera.tracked", "Source-clock tracked eye and fixed look-at target",
            Port("out", LogicalType::Camera, Residency::Cpu), {}, true, SemanticVersion{2, 0, 0});
        register_recipe("nw.camera.tracked", "Independent source-clock eye and Euler curves",
            Port("out", LogicalType::Camera, Residency::Cpu), {}, true, SemanticVersion{3, 0, 0});
        register_recipe("nw.camera.tracked", "Finite signed-Q16 source TCB eye and Euler curves",
            Port("out", LogicalType::Camera, Residency::Cpu), {}, true, SemanticVersion{4, 0, 0});
        OperatorSchema schema = BaseOperator("nw.render.multipart", OperatorKind::GpuPass,
            "Unlit indexed parts and ordered masked output", RuntimeFrequencies(),
            Frequency::Frame, "nw.lower.hlsl.render");
        schema.inputs = {ResourcePort("mesh", LogicalType::MeshRecipe, Residency::Gpu, MeshDescriptor()),
            Port("scene", LogicalType::SceneTable, Residency::Gpu),
            Port("camera", LogicalType::Camera, Residency::Cpu)};
        for (const char* name : {"image0", "image1", "image2", "image3", "image4", "image5"}) {
            schema.inputs.push_back(ResourcePort(name, LogicalType::TextureRecipe, Residency::Gpu, TextureDescriptor()));
        }
        schema.outputs = {ResourcePort("image", LogicalType::RenderImage, Residency::Gpu, RenderImageDescriptor())};
        schema.params = {RequiredParam(IntParam("duration_ticks", 0, true, 1.0, 4294967295.0)),
            RequiredParam(VectorParam("content_aspect", ParamType::Vec2)), RequiredParam(StringParam("clock", "")),
            RequiredParam(StringParam("parts", "")), RequiredParam(StringParam("layers", "")),
            RequiredParam(StringParam("checker_motion", ""))};
        schema.produces_resource = true;
        schema.resource_descriptor = RenderImageDescriptor();
        registry.Register(std::move(schema));
    }

    // ---- Retained RGB scene / rigid fragment source -----------------------
    for (const char* id : {"nw.mesh.assembly", "nw.mesh.fragments", "nw.mesh.subdivided_shell"}) {
        OperatorSchema schema = BaseOperator(
            id, OperatorKind::CpuControl,
            "Bounded typed primitive/placement or source-ordered fragment recipe",
            InitializationFrequency(), Frequency::Initialization,
            "nw.lower.cpu.recipe");
        schema.outputs = {ResourcePort("out", LogicalType::MeshRecipe,
                                       Residency::Logical, MeshDescriptor())};
        schema.params = {RequiredParam(StringParam("recipe", ""))};
        schema.resource_descriptor = MeshDescriptor();
        registry.Register(schema);
        if(schema.id=="nw.mesh.subdivided_shell")continue;
        schema.version = SemanticVersion{2, 0, 0};
        registry.Register(schema);
        if (schema.id == "nw.mesh.assembly") {
            schema.version = SemanticVersion{3, 0, 0};
            registry.Register(schema);
            schema.version = SemanticVersion{4, 0, 0};
            registry.Register(schema);
            schema.version = SemanticVersion{5, 0, 0};
            registry.Register(schema);
            schema.version = SemanticVersion{6, 0, 0};
            schema.summary = "Ordered procedural primitives, corner attributes and factored placements";
            registry.Register(std::move(schema));
        }
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.texture.render_once", OperatorKind::CpuControl,
            "Fixed initialization raster scene retained as RGB with Wz3 mips",
            InitializationFrequency(), Frequency::Initialization,
            "nw.lower.cpu.recipe");
        schema.inputs = {ResourcePort("mesh", LogicalType::MeshRecipe,
                                      Residency::Logical, MeshDescriptor())};
        schema.outputs = {ResourcePort("out", LogicalType::TextureRecipe,
                                       Residency::Logical, TextureDescriptor())};
        schema.params = {RequiredParam(StringParam("materials", "")),
                         RequiredParam(StringParam("camera", "")),
                         RequiredParam(EnumParam("mips", "", {"wz3_rgba15_full"}))};
        schema.resource_descriptor = TextureDescriptor();
        registry.Register(schema);
        schema.version = SemanticVersion{2, 0, 0};
        schema.params.push_back(RequiredParam(StringParam("rgb_curve", "")));
        registry.Register(schema);
        schema.version = SemanticVersion{3, 0, 0};
        schema.inputs.push_back(ResourcePort("material_texture", LogicalType::TextureRecipe,
                                            Residency::Logical, TextureDescriptor()));
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.render.retained_passes", OperatorKind::GpuPass,
            "Owned retained RGB producer and rigid fragment light/shadow passes",
            RuntimeFrequencies(), Frequency::Frame, "nw.lower.hlsl.render");
        schema.inputs = {
            ResourcePort("texture", LogicalType::TextureRecipe, Residency::Logical, TextureDescriptor()),
            ResourcePort("texture_aux", LogicalType::TextureRecipe, Residency::Logical, TextureDescriptor()),
            ResourcePort("mesh", LogicalType::MeshRecipe, Residency::Logical, MeshDescriptor())};
        schema.outputs = {ResourcePort("image", LogicalType::RenderImage,
                                       Residency::Gpu, RenderImageDescriptor())};
        schema.params = {
            RequiredParam(IntParam("duration_ticks", 0, true, 1.0, 4294967294.0)),
            RequiredParam(VectorParam("content_aspect", ParamType::Vec2)),
            RequiredParam(StringParam("camera", "")),
            RequiredParam(StringParam("lights", "")),
            RequiredParam(StringParam("grade", "")),
            RequiredParam(EnumParam("output_view", "", {"receiver", "retained_level0"})),
            RequiredParam(IntParam("observed_image", 0, true, 0.0, 1.0))};
        schema.produces_resource = true;
        schema.resource_descriptor = RenderImageDescriptor();
        registry.Register(schema);
        schema.version = SemanticVersion{2, 0, 0};
        schema.inputs.push_back(ResourcePort("mesh_aux", LogicalType::MeshRecipe,
                                            Residency::Logical, MeshDescriptor()));
        schema.params.push_back(RequiredParam(StringParam("receiver_materials", "")));
        registry.Register(schema);
        auto recipe_schema = schema;
        recipe_schema.version = SemanticVersion{8, 0, 0};
        registry.Register(recipe_schema);
        recipe_schema.version = SemanticVersion{9, 0, 0};
        registry.Register(std::move(recipe_schema));
        auto sampled_schema = schema;
        sampled_schema.version = SemanticVersion{4, 0, 0};
        registry.Register(std::move(sampled_schema));
        schema.version = SemanticVersion{3, 0, 0};
        schema.frequency_policy.allowed = {Frequency::Frame};
        schema.inputs = {
            ResourcePort("texture", LogicalType::TextureRecipe, Residency::Logical, TextureDescriptor()),
            ResourcePort("mesh", LogicalType::MeshRecipe, Residency::Logical, MeshDescriptor())};
        schema.params = {
            RequiredParam(IntParam("duration_ticks", 0, true, 1.0, 4294967294.0)),
            RequiredParam(VectorParam("content_aspect", ParamType::Vec2)),
            RequiredParam(StringParam("camera", "")), RequiredParam(StringParam("lights", "")),
            RequiredParam(StringParam("grade", "")), RequiredParam(StringParam("receiver_materials", "")),
            RequiredParam(EnumParam("sampling", "", {"uv0_wrap_aniso4_v1"})),
            RequiredParam(EnumParam("output_view", "", {"receiver"}))};
        registry.Register(schema);
        schema.version = SemanticVersion{5, 0, 0};
        schema.inputs.push_back(Port("model_transform", LogicalType::SceneTable, Residency::Cpu));
        schema.inputs.push_back(Port("scene_translation", LogicalType::SceneTable, Residency::Cpu));
        registry.Register(schema);
        // Source v6 specializes the existing RDL5 light slots independently;
        // its closed graph shape and runtime ownership remain those of v5.
        schema.version = SemanticVersion{6, 0, 0};
        registry.Register(schema);
        schema.version = SemanticVersion{7, 0, 0};
        schema.inputs.push_back(ResourcePort("texture_aux", LogicalType::TextureRecipe,
                                            Residency::Logical, TextureDescriptor()));
        schema.inputs.push_back(ResourcePort("mesh_aux", LogicalType::MeshRecipe,
                                            Residency::Logical, MeshDescriptor()));
        schema.inputs.push_back(Port("model_transform_aux", LogicalType::SceneTable, Residency::Cpu));
        registry.Register(schema);
        schema.version = SemanticVersion{11, 0, 0};
        registry.Register(schema);
        schema.version = SemanticVersion{10, 0, 0};
        for (const auto* port : {"body", "shell"})
            schema.inputs.push_back(ResourcePort(port, LogicalType::MeshRecipe, Residency::Logical, MeshDescriptor()));
        for (const auto* port : {"texture_add", "texture_add_aux"})
            schema.inputs.push_back(ResourcePort(port, LogicalType::TextureRecipe, Residency::Logical, TextureDescriptor()));
        for (auto i = 0u; i < 8u; ++i)
            schema.inputs.push_back(Port("model_" + std::to_string(i), LogicalType::SceneTable, Residency::Cpu));
        schema.params.push_back(RequiredParam(StringParam("instances", "")));
        schema.params.push_back(StringParam("screen_layers", ""));
        registry.Register(schema);
        schema.version = SemanticVersion{12, 0, 0};
        schema.summary = "Finite live retained geometry, images, models and ordered lit instance batches";
        schema.inputs.clear();
        for (auto i = 0u; i < 4u; ++i)
            schema.inputs.push_back(ResourcePort("geometry_" + std::to_string(i), LogicalType::MeshRecipe,
                                                Residency::Logical, MeshDescriptor()));
        for (auto i = 0u; i < 4u; ++i)
            schema.inputs.push_back(ResourcePort("image_" + std::to_string(i), LogicalType::TextureRecipe,
                                                Residency::Logical, TextureDescriptor()));
        for (auto i = 0u; i < 8u; ++i)
            schema.inputs.push_back(Port("model_" + std::to_string(i), LogicalType::SceneTable, Residency::Cpu));
        schema.inputs.push_back(Port("scene_translation", LogicalType::SceneTable, Residency::Cpu));
        schema.params = {
            RequiredParam(IntParam("duration_ticks", 0, true, 1.0, 4294967294.0)),
            RequiredParam(VectorParam("content_aspect", ParamType::Vec2)),
            RequiredParam(StringParam("camera", "")), RequiredParam(StringParam("lights", "")),
            RequiredParam(StringParam("grade", "")),
            RequiredParam(EnumParam("output_view", "", {"receiver"})),
            RequiredParam(StringParam("surface_program", "")), StringParam("screen_layers", "")};
        registry.Register(schema);
        schema.version = SemanticVersion{13, 0, 0};
        schema.summary = "Retained composition with independent cubic motion and a source-sized aperture";
        registry.Register(schema);
        schema.version = SemanticVersion{14, 0, 0};
        schema.summary = "Retained composition with a canonical inward shell and ordered Dots image";
        registry.Register(schema);
        schema.version = SemanticVersion{15, 0, 0};
        schema.summary = "Retained composition with exact ordered spatial post-processing";
        schema.params.push_back(RequiredParam(StringParam("spatial_post", "")));
        registry.Register(schema);
        schema.version = SemanticVersion{16, 0, 0};
        schema.summary = "Procedural retained geometry, ordered materials and frame pose bank";
        schema.inputs.clear();
        for (auto i = 0u; i < 8u; ++i)
            schema.inputs.push_back(ResourcePort("geometry_" + std::to_string(i), LogicalType::MeshRecipe,
                                                 Residency::Logical, MeshDescriptor()));
        for (auto i = 0u; i < 8u; ++i)
            schema.inputs.push_back(ResourcePort("image_" + std::to_string(i), LogicalType::TextureRecipe,
                                                 Residency::Logical, TextureDescriptor()));
        registry.Register(std::move(schema));
    }

    // ---- NW-13 bounded procedural geometry --------------------------------
    // Geometry recipes are distinct from mesh aggregation and scene tables:
    // they describe solid signed-distance operators whose conservative bounds
    // are checked before evaluation.  CSG composition is not scene parenting.
    {
        auto geometry_leaf = [&](const char* id, const char* summary,
                                 std::vector<ParamSpec> params) {
            OperatorSchema schema = BaseOperator(
                id, OperatorKind::CpuControl, summary, AllFrequencies(),
                Frequency::Frame, "nw.lower.cpu.geometry");
            schema.outputs = {ResourcePort(
                "out", LogicalType::GeometryRecipe, Residency::Logical,
                GeometryDescriptor())};
            schema.params = std::move(params);
            schema.resource_descriptor = GeometryDescriptor();
            registry.Register(std::move(schema));
        };
        auto geometry_unary = [&](const char* id, const char* summary,
                                  std::vector<ParamSpec> params) {
            OperatorSchema schema = BaseOperator(
                id, OperatorKind::CpuControl, summary, AllFrequencies(),
                Frequency::Frame, "nw.lower.cpu.geometry");
            schema.inputs = {ResourcePort(
                "child", LogicalType::GeometryRecipe, Residency::Logical,
                GeometryDescriptor())};
            schema.outputs = {ResourcePort(
                "out", LogicalType::GeometryRecipe, Residency::Logical,
                GeometryDescriptor())};
            schema.params = std::move(params);
            schema.resource_descriptor = GeometryDescriptor();
            registry.Register(std::move(schema));
        };
        auto geometry_binary = [&](const char* id, const char* summary,
                                   std::vector<ParamSpec> params) {
            OperatorSchema schema = BaseOperator(
                id, OperatorKind::CpuControl, summary, AllFrequencies(),
                Frequency::Frame, "nw.lower.cpu.geometry");
            schema.inputs = {
                ResourcePort("a", LogicalType::GeometryRecipe,
                             Residency::Logical, GeometryDescriptor()),
                ResourcePort("b", LogicalType::GeometryRecipe,
                             Residency::Logical, GeometryDescriptor())};
            schema.outputs = {ResourcePort(
                "out", LogicalType::GeometryRecipe, Residency::Logical,
                GeometryDescriptor())};
            schema.params = std::move(params);
            schema.resource_descriptor = GeometryDescriptor();
            registry.Register(std::move(schema));
        };

        geometry_leaf(
            "nw.geom.sphere", "Bounded sphere signed-distance primitive",
            {FloatParam("radius", 1.0, true, 0.000001, 1000000.0)});
        geometry_leaf(
            "nw.geom.box", "Bounded axis-aligned box signed-distance primitive",
            {VectorParam("half_extents", ParamType::Vec3)});
        geometry_leaf(
            "nw.geom.cylinder",
            "Bounded Y-axis cylinder signed-distance primitive",
            {FloatParam("radius", 1.0, true, 0.000001, 1000000.0),
             FloatParam("half_height", 1.0, true, 0.000001, 1000000.0)});
        geometry_leaf(
            "nw.geom.capsule",
            "Bounded Y-axis capsule signed-distance primitive",
            {FloatParam("radius", 1.0, true, 0.000001, 1000000.0),
             FloatParam("half_height", 1.0, true, 0.0, 1000000.0)});
        geometry_leaf(
            "nw.geom.section_loft", "Capped smooth closed elliptical section solid",
            {StringParam("sections", "[[-1,0,0,1,1],[1,0,0,1,1]]")});
        geometry_leaf(
            "nw.geom.torus", "Bounded torus signed-distance primitive",
            {FloatParam("major_radius", 1.0, true, 0.000001, 1000000.0),
             FloatParam("minor_radius", 0.25, true, 0.000001, 1000000.0)});

        geometry_unary(
            "nw.geom.translate", "Translate a bounded geometry recipe",
            {VectorParam("offset", ParamType::Vec3)});
        geometry_unary(
            "nw.geom.rotate", "Rotate a bounded geometry recipe",
            {EnumParam("axis", "y", {"x", "y", "z"}),
             FloatParam("degrees", 0.0, true, -3600.0, 3600.0)});
        geometry_unary(
            "nw.geom.scale", "Scale a bounded geometry recipe",
            {VectorParam("scale", ParamType::Vec3)});

        geometry_binary("nw.geom.union",
                        "Solid union of two bounded geometry recipes", {});
        geometry_binary("nw.geom.intersection",
                        "Solid intersection of two bounded geometry recipes",
                        {});
        geometry_binary("nw.geom.subtract",
                        "Solid subtraction of two bounded geometry recipes",
                        {});
        geometry_binary("nw.geom.library",
                        "Collection of named film geometry recipes", {});
        geometry_binary(
            "nw.geom.smooth_union",
            "Bounded smooth union of two geometry recipes",
            {FloatParam("k", 0.1, true, 0.0, 1000000.0)});
        geometry_unary(
            "nw.geom.repeat", "Finite bounded lattice repetition",
            {VectorParam("spacing", ParamType::Vec3),
             VectorParam("counts", ParamType::Vec3)});
        geometry_unary(
            "nw.geom.twist", "Bounded twist deformation",
            {FloatParam("half_height", 1.0, true, 0.000001, 1000000.0),
             FloatParam("max_degrees", 0.0, true, -3600.0, 3600.0)});
        geometry_unary(
            "nw.geom.bend", "Bounded bend deformation",
            {FloatParam("half_width", 1.0, true, 0.000001, 1000000.0),
             FloatParam("max_degrees", 0.0, true, -180.0, 180.0)});
        geometry_unary(
            "nw.geom.displace", "Seeded bounded displacement deformation",
            {IntParam("seed", 0, true, 0.0, 4294967295.0),
             FloatParam("amplitude", 0.0, true, 0.0, 1000000.0),
             FloatParam("frequency", 1.0, true, 0.000001, 1000000.0)});
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.material.standard", OperatorKind::CpuControl,
            "Dense PBR material record with a Noise2D albedo texture",
            AllFrequencies(), Frequency::Frame, "nw.lower.cpu.material");
        schema.inputs = {ResourcePort(
            "albedo", LogicalType::TextureRecipe, Residency::Gpu,
            TextureDescriptor())};
        schema.outputs = {Port("out", LogicalType::Material, Residency::Cpu)};
        schema.params = {
            VectorParam("base_color", ParamType::Vec4),
            FloatParam("roughness", 0.5, true, 0.0, 1.0),
            FloatParam("metallic", 0.0, true, 0.0, 1.0,
                       NormalizationRule::Clamp01),
            FloatParam("specular", 0.5, true, 0.0, 1.0,
                       NormalizationRule::Clamp01),
            IntParam("texture_index", 0, true, 0.0, 4294967295.0)};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.scene.instances", OperatorKind::CpuControl,
            "Seeded procedural instance-placement recipe", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.scene");
        schema.outputs = {Port("out", LogicalType::SceneTable,
                               Residency::Cpu)};
        schema.params = {
            IntParam("count", 256, true, 1.0, 4096.0),
            IntParam("seed", 0, true, 0.0, 4294967295.0),
            FloatParam("placement_radius", 3.0, true, 0.000001, 1000000.0),
            FloatParam("scale_min", 0.1, true, 0.0, 1000000.0),
            FloatParam("scale_max", 0.2, true, 0.0, 1000000.0),
            FloatParam("twist_radians", 3.141592653589793, true,
                       -1000.0, 1000.0)};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.camera.curve", OperatorKind::CpuControl,
            "Absolute-tick camera path authoring value", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.camera");
        schema.outputs = {Port("out", LogicalType::Camera, Residency::Cpu)};
        schema.params = {
            StringParam("keys", "0:0;48000:6.283185307179586"),
            EnumParam("interpolation", "linear", {"linear", "step"}),
            FloatParam("fov_degrees", 60.0, true, 1.0, 179.0,
                       NormalizationRule::FiniteOnly),
            FloatParam("aspect", 1.0, true, 0.0001, 1000.0),
            FloatParam("near", 0.1, true, 0.000001, 1000000.0),
            FloatParam("far", 100.0, true, 0.000001, 1000000000.0),
            FloatParam("radius_min", 3.2, true, 0.0, 1000000.0),
            FloatParam("radius_max", 4.8, true, 0.0, 1000000.0),
            FloatParam("height", 1.6, true, -1000000.0, 1000000.0),
            OptionalRangedFloatParam("curve_value_min", 0.0, -1000000.0,
                                     1000000.0),
            OptionalRangedFloatParam("curve_value_max", 0.0, -1000000.0,
                                     1000000.0),
            OptionalRangedIntParam("curve_quantization_bits", 16, 0.0, 24.0),
            OptionalRangedFloatParam("curve_tolerance", 1e-4, 0.0,
                                     1000000.0)};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.animation.twist", OperatorKind::CpuControl,
            "Analytic per-frame twist deformation authoring value",
            AllFrequencies(), Frequency::Frame, "nw.lower.cpu.animation");
        schema.outputs = {Port("out", LogicalType::Curve,
                               Residency::Cpu)};
        schema.params = {
            FloatParam("max_twist_degrees", 180.0, true, -3600.0, 3600.0)};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.post.bloom", OperatorKind::GpuPass,
            "Half-resolution bloom post pass", RuntimeFrequencies(),
            Frequency::Frame, "nw.lower.hlsl.post");
        schema.inputs = {ResourcePort("image", LogicalType::RenderImage,
                                      Residency::Gpu,
                                      RenderImageDescriptor())};
        schema.outputs = {ResourcePort("out", LogicalType::RenderImage,
                                       Residency::Gpu,
                                       RenderImageDescriptor())};
        schema.params = {
            FloatParam("threshold", 0.7, true, 0.0, 1000000.0),
            FloatParam("intensity", 0.35, true, 0.0, 1000000.0),
            FloatParam("radius", 1.5, true, 0.0, 1000.0),
            FloatParam("resolution_scale", 0.5, true, 0.01, 1.0)};
        schema.produces_resource = true;
        schema.resource_descriptor = RenderImageDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.post.tonemap", OperatorKind::GpuPass,
            "Final tonemap post pass", RuntimeFrequencies(),
            Frequency::Frame, "nw.lower.hlsl.post");
        schema.inputs = {ResourcePort("image", LogicalType::RenderImage,
                                      Residency::Gpu,
                                      RenderImageDescriptor())};
        schema.outputs = {ResourcePort("out", LogicalType::RenderImage,
                                       Residency::Gpu,
                                       RenderImageDescriptor())};
        schema.params = {
            FloatParam("exposure", 1.0, true, 0.0, 1000000.0),
            FloatParam("gamma", 2.2, true, 0.000001, 1000.0),
            EnumParam("operator", "aces", {"aces", "reinhard", "linear"})};
        schema.produces_resource = true;
        schema.resource_descriptor = RenderImageDescriptor();
        registry.Register(std::move(schema));
    }

    // ---- Pure ShaderExpr composition --------------------------------------
    {
        OperatorSchema schema = BaseOperator(
            "nw.shader.vec4_const", OperatorKind::PureShaderExpr,
            "Shader expression vec4 constant", AllFrequencies(),
            Frequency::Frame, "nw.lower.shader.expr");
        schema.outputs = {
            Port("out", LogicalType::ShaderExpr, Residency::Logical)};
        schema.params = {VectorParam("value", ParamType::Vec4)};
        schema.shader_operations = {"vec4", "const"};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.shader.film", OperatorKind::PureShaderExpr,
            "Bounded procedural film renderer", {Frequency::Frame},
            Frequency::Frame, "nw.lower.shader.film");
        schema.inputs = {ResourcePort(
            "geometry", LogicalType::GeometryRecipe, Residency::Logical,
            GeometryDescriptor())};
        schema.outputs = {
            Port("out", LogicalType::ShaderExpr, Residency::Logical)};
        schema.params = {StringParam("scene", "{}"), StringParam("production", "{}")};
        schema.shader_operations = {"bounded_solid_trace", "local_lighting",
                                    "one_bounce_reflection", "depth_composite",
                                    "bloom", "tonemap"};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.shader.expr", OperatorKind::PureShaderExpr,
            "Supported-operation shader expression", AllFrequencies(),
            Frequency::Frame, "nw.lower.shader.expr");
        schema.outputs = {
            Port("out", LogicalType::ShaderExpr, Residency::Logical)};
        ParamSpec expression =
            StringParam("expression", "vec4(uv.x, uv.y, 0.0, 1.0)",
                        ParamType::Expression);
        schema.params = {expression};
        schema.shader_operations = {"vec2", "vec3", "vec4", "sin", "cos",
                                    "mix", "texture2d", "uv", "time", "const", "frac", "step"};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.shader.add", OperatorKind::PureShaderExpr,
            "Pure ShaderExpr addition", AllFrequencies(), Frequency::Frame,
            "nw.lower.shader.expr");
        schema.inputs = {
            Port("a", LogicalType::ShaderExpr, Residency::Logical),
            Port("b", LogicalType::ShaderExpr, Residency::Logical)};
        schema.outputs = {
            Port("out", LogicalType::ShaderExpr, Residency::Logical)};
        schema.shader_operations = {"add"};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.shader.mul", OperatorKind::PureShaderExpr,
            "Pure ShaderExpr multiplication", AllFrequencies(), Frequency::Frame,
            "nw.lower.shader.expr");
        schema.inputs = {
            Port("a", LogicalType::ShaderExpr, Residency::Logical),
            Port("b", LogicalType::ShaderExpr, Residency::Logical)};
        schema.outputs = {
            Port("out", LogicalType::ShaderExpr, Residency::Logical)};
        schema.shader_operations = {"mul"};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.shader.mix", OperatorKind::PureShaderExpr,
            "Pure ShaderExpr mix", AllFrequencies(), Frequency::Frame,
            "nw.lower.shader.expr");
        schema.inputs = {
            Port("a", LogicalType::ShaderExpr, Residency::Logical),
            Port("b", LogicalType::ShaderExpr, Residency::Logical)};
        schema.outputs = {
            Port("out", LogicalType::ShaderExpr, Residency::Logical)};
        schema.params = {FloatParam("factor", 0.5, true, 0.0, 1.0,
                                    NormalizationRule::Clamp01)};
        schema.shader_operations = {"mix"};
        registry.Register(std::move(schema));
    }

    // ---- Resource recipes and GpuPass operations ---------------------------
    {
        OperatorSchema schema = BaseOperator(
            "nw.texture.procedural", OperatorKind::CpuControl,
            "Bounded procedural texture recipe", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.recipe");
        schema.outputs = {ResourcePort(
            "out", LogicalType::TextureRecipe, Residency::Logical,
            TextureDescriptor())};
        schema.params = {
            IntParam("width", 256, true, 1.0, 8192.0, true),
            IntParam("height", 256, true, 1.0, 8192.0, true),
            EnumParam("format", "r8g8b8a8_unorm",
                      {"r8g8b8a8_unorm", "rgba32f"}),
            IntParam("seed", 0, true, 0.0, 4294967295.0)};
        schema.resource_descriptor = TextureDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.buffer.recipe", OperatorKind::CpuControl,
            "Bounded buffer recipe", AllFrequencies(), Frequency::Frame,
            "nw.lower.cpu.recipe");
        schema.outputs = {ResourcePort(
            "out", LogicalType::BufferRecipe, Residency::Logical,
            BufferDescriptor())};
        schema.params = {
            IntParam("bytes", 4096, true, 1.0, 67108864.0, true),
            EnumParam("format", "r32_uint", {"r32_uint", "rgba32f"})};
        schema.resource_descriptor = BufferDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.mesh.recipe", OperatorKind::CpuControl,
            "Bounded procedural mesh recipe", AllFrequencies(),
            Frequency::Frame, "nw.lower.cpu.recipe");
        schema.outputs = {ResourcePort(
            "out", LogicalType::MeshRecipe, Residency::Logical,
            MeshDescriptor())};
        schema.params = {
            IntParam("vertices", 1024, true, 1.0, 1048576.0, true),
            IntParam("indices", 3072, true, 1.0, 3145728.0, true)};
        schema.resource_descriptor = MeshDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.residency.upload_texture", OperatorKind::GpuPass,
            "Explicit texture recipe upload", RuntimeFrequencies(),
            Frequency::Frame, "nw.lower.hlsl.residency");
        schema.inputs = {ResourcePort(
            "texture", LogicalType::TextureRecipe, Residency::Logical,
            TextureDescriptor())};
        schema.outputs = {ResourcePort(
            "out", LogicalType::TextureRecipe, Residency::Gpu,
            TextureDescriptor())};
        schema.explicit_residency_conversion = true;
        schema.produces_resource = true;
        schema.resource_descriptor = TextureDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.residency.upload_buffer", OperatorKind::GpuPass,
            "Explicit buffer recipe upload", RuntimeFrequencies(),
            Frequency::Frame, "nw.lower.hlsl.residency");
        schema.inputs = {ResourcePort(
            "buffer", LogicalType::BufferRecipe, Residency::Logical,
            BufferDescriptor())};
        schema.outputs = {ResourcePort(
            "out", LogicalType::BufferRecipe, Residency::Gpu,
            BufferDescriptor())};
        schema.explicit_residency_conversion = true;
        schema.produces_resource = true;
        schema.resource_descriptor = BufferDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.residency.upload_mesh", OperatorKind::GpuPass,
            "Explicit mesh recipe upload", RuntimeFrequencies(),
            Frequency::Frame, "nw.lower.hlsl.residency");
        schema.inputs = {ResourcePort(
            "mesh", LogicalType::MeshRecipe, Residency::Logical,
            MeshDescriptor())};
        schema.outputs = {ResourcePort(
            "out", LogicalType::MeshRecipe, Residency::Gpu,
            MeshDescriptor())};
        schema.explicit_residency_conversion = true;
        schema.produces_resource = true;
        schema.resource_descriptor = MeshDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.residency.generate_texture", OperatorKind::GpuPass,
            "GPU-initialization procedural texture generation",
            InitializationFrequency(), Frequency::Initialization,
            "nw.lower.hlsl.residency");
        schema.inputs = {ResourcePort("texture",
                                      LogicalType::TextureRecipe,
                                      Residency::Logical,
                                      TextureDescriptor())};
        schema.outputs = {ResourcePort("out",
                                       LogicalType::TextureRecipe,
                                       Residency::Gpu,
                                       TextureDescriptor())};
        schema.explicit_residency_conversion = true;
        schema.produces_resource = true;
        schema.resource_descriptor = TextureDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.residency.generate_mesh", OperatorKind::GpuPass,
            "GPU-initialization procedural mesh generation",
            InitializationFrequency(), Frequency::Initialization,
            "nw.lower.hlsl.residency");
        schema.inputs = {ResourcePort("mesh", LogicalType::MeshRecipe,
                                      Residency::Logical,
                                      MeshDescriptor())};
        schema.outputs = {ResourcePort("out", LogicalType::MeshRecipe,
                                       Residency::Gpu,
                                       MeshDescriptor())};
        schema.explicit_residency_conversion = true;
        schema.produces_resource = true;
        schema.resource_descriptor = MeshDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.residency.generate_instances", OperatorKind::GpuPass,
            "GPU-initialization flat instance/material table generation",
            InitializationFrequency(), Frequency::Initialization,
            "nw.lower.hlsl.residency");
        schema.inputs = {
            Port("scene", LogicalType::SceneTable, Residency::Cpu)};
        schema.outputs = {
            Port("out", LogicalType::SceneTable, Residency::Gpu)};
        schema.explicit_residency_conversion = true;
        schema.produces_resource = true;
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.residency.gpu_to_cpu", OperatorKind::GpuPass,
            "Explicit render-image readback", {Frequency::Frame},
            Frequency::Frame, "nw.lower.hlsl.readback");
        schema.inputs = {
            ResourcePort("image", LogicalType::RenderImage, Residency::Gpu,
                         RenderImageDescriptor())};
        schema.outputs = {
            ResourcePort("out", LogicalType::RenderImage, Residency::Cpu,
                         RenderImageDescriptor())};
        schema.explicit_readback = true;
        schema.explicit_residency_conversion = true;
        schema.resource_descriptor = RenderImageDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.residency.cpu_to_gpu", OperatorKind::GpuPass,
            "Explicit render-image upload", RuntimeFrequencies(),
            Frequency::Frame, "nw.lower.hlsl.residency");
        schema.inputs = {
            ResourcePort("image", LogicalType::RenderImage, Residency::Cpu,
                         RenderImageDescriptor())};
        schema.outputs = {
            ResourcePort("out", LogicalType::RenderImage, Residency::Gpu,
                         RenderImageDescriptor())};
        schema.explicit_residency_conversion = true;
        schema.produces_resource = true;
        schema.resource_descriptor = RenderImageDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.readback.scalar", OperatorKind::GpuPass,
            "Explicit scalar readback from a render image",
            {Frequency::Frame}, Frequency::Frame, "nw.lower.hlsl.readback");
        schema.inputs = {
            ResourcePort("image", LogicalType::RenderImage, Residency::Gpu,
                         RenderImageDescriptor())};
        schema.outputs = {Port("value", LogicalType::Scalar, Residency::Cpu)};
        schema.explicit_readback = true;
        schema.produces_resource = false;
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.render.film", OperatorKind::GpuPass,
            "Procedural film pass producing a render image",
            {Frequency::Frame}, Frequency::Frame, "nw.lower.hlsl.render");
        schema.inputs = {Port("shader", LogicalType::ShaderExpr, Residency::Logical)};
        schema.outputs = {ResourcePort(
            "image", LogicalType::RenderImage, Residency::Gpu,
            RenderImageDescriptor())};
        schema.produces_resource = true;
        schema.resource_descriptor = RenderImageDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.render.film_frame", OperatorKind::GpuPass,
            "Film color, positive view-space depth and camera sample",
            FrameFrequency(), Frequency::Frame, "nw.lower.hlsl.render");
        schema.inputs = {Port("shader", LogicalType::ShaderExpr, Residency::Logical)};
        schema.outputs = {
            ResourcePort("color", LogicalType::RenderImage, Residency::Gpu, FilmFrameDescriptor()),
            ResourcePort("depth", LogicalType::ViewDepth, Residency::Gpu, FilmFrameDescriptor(true)),
            Port("camera", LogicalType::Camera, Residency::Logical)};
        schema.produces_resource = true;
        schema.resource_descriptor = FilmFrameDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.feedback.scene_image", OperatorKind::GpuPass,
            "Reproject one scheduler-owned scene sample with depth rejection",
            HistoryFrequency(), Frequency::History, "nw.lower.history.scene_feedback");
        schema.inputs = {
            ResourcePort("color", LogicalType::RenderImage, Residency::Gpu, FilmFrameDescriptor()),
            ResourcePort("depth", LogicalType::ViewDepth, Residency::Gpu, FilmFrameDescriptor(true)),
            Port("camera", LogicalType::Camera, Residency::Logical)};
        schema.outputs = {ResourcePort("out", LogicalType::RenderImage, Residency::Gpu, FilmFrameDescriptor())};
        schema.params = {FloatParam("weight", 0.25, true, 0.0, 0.5),
                         FloatParam("depth_tolerance", 0.035, true, 0.0001, 0.25)};
        schema.produces_resource = true;
        schema.resource_descriptor = FilmFrameDescriptor();
        schema.produces_temporal_state = true;
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.render.fullscreen", OperatorKind::GpuPass,
            "Fullscreen shader pass producing a render image",
            RuntimeFrequencies(), Frequency::Frame, "nw.lower.hlsl.render");
        schema.inputs = {
            Port("shader", LogicalType::ShaderExpr, Residency::Logical),
            ResourcePort("texture", LogicalType::TextureRecipe,
                         Residency::Gpu, TextureDescriptor())};
        schema.outputs = {ResourcePort(
            "image", LogicalType::RenderImage, Residency::Gpu,
            RenderImageDescriptor())};
        schema.produces_resource = true;
        schema.resource_descriptor = RenderImageDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.render.gbuffer", OperatorKind::GpuPass,
            "G-buffer pass with typed multi-output render images",
            RuntimeFrequencies(), Frequency::Frame, "nw.lower.hlsl.render");
        schema.inputs = {
            ResourcePort("mesh", LogicalType::MeshRecipe, Residency::Gpu,
                         MeshDescriptor()),
            Port("material", LogicalType::Material, Residency::Cpu),
            Port("camera", LogicalType::Camera, Residency::Cpu),
            Port("light", LogicalType::Light, Residency::Cpu),
            Port("shader", LogicalType::ShaderExpr, Residency::Logical)};
        schema.outputs = {
            ResourcePort("color", LogicalType::RenderImage, Residency::Gpu,
                         RenderImageDescriptor()),
            ResourcePort("normals", LogicalType::RenderImage, Residency::Gpu,
                         RenderImageDescriptor())};
        schema.produces_resource = true;
        schema.resource_descriptor = RenderImageDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.render.composite", OperatorKind::GpuPass,
            "Composite typed render images", RuntimeFrequencies(),
            Frequency::Frame, "nw.lower.hlsl.render");
        schema.inputs = {
            ResourcePort("color", LogicalType::RenderImage, Residency::Gpu,
                         RenderImageDescriptor()),
            ResourcePort("normal", LogicalType::RenderImage, Residency::Gpu,
                         RenderImageDescriptor())};
        schema.outputs = {ResourcePort(
            "out", LogicalType::RenderImage, Residency::Gpu,
            RenderImageDescriptor())};
        schema.produces_resource = true;
        schema.resource_descriptor = RenderImageDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.render.instanced", OperatorKind::GpuPass,
            "One indexed instanced raster pass with analytic lighting",
            RuntimeFrequencies(), Frequency::Frame, "nw.lower.hlsl.render");
        schema.inputs = {
            ResourcePort("mesh", LogicalType::MeshRecipe, Residency::Gpu,
                         MeshDescriptor()),
            ResourcePort("texture", LogicalType::TextureRecipe,
                         Residency::Gpu, TextureDescriptor()),
            Port("scene", LogicalType::SceneTable, Residency::Gpu),
            Port("material", LogicalType::Material, Residency::Cpu),
            Port("camera", LogicalType::Camera, Residency::Cpu),
            Port("light", LogicalType::Light, Residency::Cpu),
            Port("animation", LogicalType::Curve, Residency::Cpu)};
        schema.outputs = {ResourcePort(
            "image", LogicalType::RenderImage, Residency::Gpu,
            RenderImageDescriptor())};
        schema.produces_resource = true;
        schema.resource_descriptor = RenderImageDescriptor();
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.render.present", OperatorKind::GpuPass,
            "Presentable render image", FrameFrequency(), Frequency::Frame,
            "nw.lower.hlsl.render");
        schema.inputs = {
            ResourcePort("image", LogicalType::RenderImage, Residency::Gpu,
                         RenderImageDescriptor())};
        schema.outputs = {ResourcePort(
            "out", LogicalType::RenderImage, Residency::Gpu,
            RenderImageDescriptor())};
        schema.produces_resource = true;
        schema.resource_descriptor = RenderImageDescriptor();
        registry.Register(std::move(schema));
    }

    // ---- NW-09 explicit temporal state ------------------------------------
    {
        OperatorSchema schema = BaseOperator(
            "nw.particles.system", OperatorKind::GpuPass,
            "Fixed-step seeded particle system with external previous state",
            HistoryFrequency(), Frequency::History, "nw.lower.history.particles");
        schema.outputs = {ResourcePort(
            "out", LogicalType::RenderImage, Residency::Gpu,
            RenderImageDescriptor())};
        schema.params = {
            IntParam("count", 8, true, 1.0, 65536.0, true),
            IntParam("seed", 0, true, 0.0, 4294967295.0),
            FloatParam("gravity", -0.5),
            FloatParam("initial_velocity", 1.0, true, 0.0, 1.0e9),
            IntParam("lifetime_ticks", 9600, true, 1.0, 1.0e9),
            IntParam("width", 16, true, 1.0, 8192.0, true),
            IntParam("height", 8, true, 1.0, 8192.0, true)};
        schema.produces_resource = true;
        schema.resource_descriptor = RenderImageDescriptor();
        schema.produces_temporal_state = true;
        schema.allowed_seed_behaviors = {
            SeedBehavior::None, SeedBehavior::Explicit,
            SeedBehavior::DerivedFromGraph};
        registry.Register(std::move(schema));
    }
    {
        OperatorSchema schema = BaseOperator(
            "nw.feedback.image", OperatorKind::GpuPass,
            "Fixed-step feedback image with external previous state",
            HistoryFrequency(), Frequency::History, "nw.lower.history.feedback");
        schema.outputs = {ResourcePort(
            "out", LogicalType::RenderImage, Residency::Gpu,
            RenderImageDescriptor())};
        schema.params = {
            IntParam("width", 16, true, 1.0, 8192.0, true),
            IntParam("height", 8, true, 1.0, 8192.0, true),
            IntParam("seed", 0, true, 0.0, 4294967295.0),
            FloatParam("decay", 0.95, true, 0.0, 1.0),
            FloatParam("gain", 0.5, true, 0.0, 1.0e9)};
        schema.produces_resource = true;
        schema.resource_descriptor = RenderImageDescriptor();
        schema.produces_temporal_state = true;
        schema.allowed_seed_behaviors = {
            SeedBehavior::None, SeedBehavior::Explicit,
            SeedBehavior::DerivedFromGraph};
        registry.Register(std::move(schema));
    }

    return registry;
}

// ---------------------------------------------------------------------------
// Canonical text helpers
// ---------------------------------------------------------------------------

namespace {

std::string EscapeQuoted(std::string_view text) {
    std::string out;
    out.push_back('"');
    for (char c : text) {
        switch (c) {
        case '\\': out += "\\\\"; break;
        case '"': out += "\\\""; break;
        case '\n': out += "\\n"; break;
        case '\r': out += "\\r"; break;
        case '\t': out += "\\t"; break;
        default:
            if (static_cast<unsigned char>(c) < 0x20u) {
                char buffer[8]{};
                std::snprintf(buffer, sizeof(buffer), "\\x%02x",
                              static_cast<unsigned>(c));
                out += buffer;
            } else {
                out.push_back(c);
            }
            break;
        }
    }
    out.push_back('"');
    return out;
}

} // namespace

std::string CanonicalNumberText(double value) {
    if (!std::isfinite(value)) {
        return "nonfinite";
    }
    value = NormalizeZero(value);
    char buffer[64]{};
    std::snprintf(buffer, sizeof(buffer), "%a", value);
    return std::string(buffer);
}

// Decimal spelling for expression text embedded in ShaderExpr values. This is
// intentionally separate from CanonicalNumberText: canonical text uses the
// exact hexadecimal spelling for diagnostics, while shader source must use
// ordinary decimal literals accepted by the expression whitelist and HLSL.
std::string ShaderNumberText(double value) {
    if (!std::isfinite(value)) {
        value = 0.0;
    }
    value = NormalizeZero(value);
    char buffer[64]{};
    std::snprintf(buffer, sizeof(buffer), "%.17g", value);
    std::string text(buffer);
    if (text.find('.') == std::string::npos &&
        text.find('e') == std::string::npos &&
        text.find('E') == std::string::npos) {
        text += ".0";
    }
    return text;
}

std::string ParamCanonicalText(const ParamValue& value) {
    switch (value.type) {
    case ParamType::Float:
        return CanonicalNumberText(value.number);
    case ParamType::Int:
        return std::to_string(value.integer);
    case ParamType::Bool:
        return value.boolean ? "true" : "false";
    case ParamType::String:
    case ParamType::Enum:
    case ParamType::Version:
    case ParamType::Expression:
        return EscapeQuoted(value.text);
    case ParamType::Vec2:
    case ParamType::Vec3:
    case ParamType::Vec4:
    case ParamType::Color:
    case ParamType::Mat4: {
        std::string out;
        const auto expected = ExpectedComponentCount(value.type);
        const std::uint32_t limit =
            expected.has_value()
                ? std::min(*expected, value.component_count)
                : 0u;
        for (std::uint32_t i = 0; i < limit; ++i) {
            if (i != 0) {
                out.push_back(' ');
            }
            out += CanonicalNumberText(value.components[i]);
        }
        return out;
    }
    }
    return {};
}

namespace {

std::string NodeParamText(const NodeDefinition& node, const ParamValue& value) {
    if (!UsesWork15Decimals(node.operator_id) || value.type != ParamType::Float)
        return ParamCanonicalText(value);
    // New Work fields use the same ASCII decimal contract on native save and
    // parsing. Keep the legacy hexadecimal canonical forms byte-for-byte.
    char buffer[64];
    const auto result = std::to_chars(buffer, buffer + sizeof(buffer),
                                      NormalizeZero(value.number), std::chars_format::general,
                                      std::numeric_limits<double>::max_digits10);
    return result.ec == std::errc{} ? std::string(buffer, result.ptr) : "nonfinite";
}

} // namespace

std::map<std::string, std::string> GoldenFieldDigests() {
    std::map<std::string, std::string> result;

    {
        CanonicalWriter writer;
        writer.ListHeader(6u);
        writer.String("nwgraph.golden.v1");
        writer.U64(1u);
        writer.Version(SemanticVersion{1, 2, 3});
        writer.String("hello");
        writer.Bool(true);
        writer.F64(0.25);
        result["base"] = "sha256:v1:" + RawDigestHex(writer.bytes());
    }
    {
        CanonicalWriter writer;
        writer.ListHeader(3u);
        writer.F64(0.1);
        writer.F64(-0.0);
        writer.F64(1e-1);
        result["float-normalization"] = "sha256:v1:" +
                                        RawDigestHex(writer.bytes());
    }
    {
        CanonicalWriter writer;
        writer.ListHeader(2u);
        writer.String("sha256:v1:" + std::string(64u, 'a'));
        writer.String("sha256:v1:" + std::string(64u, 'b'));
        result["upstream"] = "sha256:v1:" + RawDigestHex(writer.bytes());
    }
    {
        CanonicalWriter writer;
        writer.MapHeader(3u);
        writer.String("api");
        writer.String("d3d12");
        writer.String("deterministic");
        writer.String("true");
        writer.String("optimization");
        writer.String("O2");
        result["compiler-settings"] = "sha256:v1:" +
                                      RawDigestHex(writer.bytes());
    }
    {
        CanonicalWriter writer;
        writer.ListHeader(2u);
        EncodeQuantization(writer, QuantizationPolicy{
                                       "unorm8", 8u,
                                       0.0039215686274509803});
        writer.F64(0.5);
        result["quantization"] = "sha256:v1:" + RawDigestHex(writer.bytes());
    }
    {
        CanonicalWriter writer;
        writer.ListHeader(1u);
        writer.Version(SemanticVersion{1, 2, 3});
        result["version"] = "sha256:v1:" + RawDigestHex(writer.bytes());
    }
    return result;
}

// ---------------------------------------------------------------------------
// Diagnostics and capability profiles
// ---------------------------------------------------------------------------

std::string_view ToString(DiagnosticCode code) noexcept {
    switch (code) {
    case DiagnosticCode::UnknownSchemaVersion: return "unknown_schema_version";
    case DiagnosticCode::MigrationRequired: return "migration_required";
    case DiagnosticCode::UnsupportedMigration: return "unsupported_migration";
    case DiagnosticCode::UnknownOperator: return "unknown_operator";
    case DiagnosticCode::UnknownOperatorVersion:
        return "unknown_operator_version";
    case DiagnosticCode::DuplicateNodeId: return "duplicate_node_id";
    case DiagnosticCode::UnknownInputNode: return "unknown_input_node";
    case DiagnosticCode::UnknownInputPort: return "unknown_input_port";
    case DiagnosticCode::UnknownOutputPort: return "unknown_output_port";
    case DiagnosticCode::DuplicateInputPort: return "duplicate_input_port";
    case DiagnosticCode::MissingInputPort: return "missing_input_port";
    case DiagnosticCode::InvalidResidency: return "invalid_residency";
    case DiagnosticCode::PortTypeMismatch: return "port_type_mismatch";
    case DiagnosticCode::PortDimensionMismatch:
        return "port_dimension_mismatch";
    case DiagnosticCode::ImplicitReadback: return "implicit_readback";
    case DiagnosticCode::ImplicitUpload: return "implicit_upload";
    case DiagnosticCode::FrequencyTransition: return "frequency_transition";
    case DiagnosticCode::HistoryNotSupported: return "history_not_supported";
    case DiagnosticCode::UnsupportedFrequency: return "unsupported_frequency";
    case DiagnosticCode::OrdinaryCycle: return "ordinary_cycle";
    case DiagnosticCode::MissingParameter: return "missing_parameter";
    case DiagnosticCode::UnknownParameter: return "unknown_parameter";
    case DiagnosticCode::InvalidParameterType:
        return "invalid_parameter_type";
    case DiagnosticCode::NonFiniteParameter: return "non_finite_parameter";
    case DiagnosticCode::ParameterOutOfRange: return "parameter_out_of_range";
    case DiagnosticCode::BoundedResourceExceeded:
        return "bounded_resource_exceeded";
    case DiagnosticCode::InvalidParameterValue:
        return "invalid_parameter_value";
    case DiagnosticCode::InvalidSeedSource: return "invalid_seed_source";
    case DiagnosticCode::MissingExplicitSeed: return "missing_explicit_seed";
    case DiagnosticCode::UnsupportedSeedBehavior:
        return "unsupported_seed_behavior";
    case DiagnosticCode::MalformedCapabilityProfile:
        return "malformed_capability_profile";
    case DiagnosticCode::UnknownCapabilityProfile:
        return "unknown_capability_profile";
    case DiagnosticCode::CapabilityProfileDigestMismatch:
        return "capability_profile_digest_mismatch";
    case DiagnosticCode::InvalidCompilerSetting:
        return "invalid_compiler_setting";
    case DiagnosticCode::InvalidExpression: return "invalid_expression";
    case DiagnosticCode::MissingImplementation:
        return "missing_implementation";
    case DiagnosticCode::EvaluationFailure: return "evaluation_failure";
    case DiagnosticCode::ParseError: return "parse_error";
    case DiagnosticCode::PackageValidation: return "package_validation";
    }
    return "parse_error";
}

bool HasErrors(const std::vector<Diagnostic>& diagnostics) noexcept {
    for (const auto& diagnostic : diagnostics) {
        if (diagnostic.severity == DiagnosticSeverity::Error) {
            return true;
        }
    }
    return false;
}

namespace {

std::string JsonEscape(std::string_view text) {
    std::string out;
    for (char c : text) {
        switch (c) {
        case '\\': out += "\\\\"; break;
        case '"': out += "\\\""; break;
        case '\n': out += "\\n"; break;
        case '\r': out += "\\r"; break;
        case '\t': out += "\\t"; break;
        default:
            if (static_cast<unsigned char>(c) < 0x20u) {
                char buffer[8]{};
                std::snprintf(buffer, sizeof(buffer), "\\u%04x",
                              static_cast<unsigned>(c));
                out += buffer;
            } else {
                out.push_back(c);
            }
            break;
        }
    }
    return out;
}

} // namespace

std::string DiagnosticToJson(const Diagnostic& diagnostic) {
    std::string out;
    out += "{";
    out += "\"severity\":\"" +
           std::string(diagnostic.severity == DiagnosticSeverity::Error
                           ? "error"
                           : diagnostic.severity == DiagnosticSeverity::Warning
                                 ? "warning"
                                 : "note") +
           "\"";
    out += ",\"code\":\"" + std::string(ToString(diagnostic.code)) + "\"";
    out += ",\"message\":\"" + JsonEscape(diagnostic.message) + "\"";
    out += ",\"node_id\":\"" + JsonEscape(diagnostic.source.node_id) + "\"";
    out += ",\"operator_id\":\"" +
           JsonEscape(diagnostic.source.operator_id) + "\"";
    out += ",\"port_id\":\"" + JsonEscape(diagnostic.source.port_id) + "\"";
    out += ",\"source_node_id\":\"" +
           JsonEscape(diagnostic.source.source_node_id) + "\"";
    out += ",\"source_port_id\":\"" +
           JsonEscape(diagnostic.source.source_port_id) + "\"";
    out += ",\"line\":" + std::to_string(diagnostic.source.line);
    out += ",\"column\":" + std::to_string(diagnostic.source.column);
    out += ",\"dependency_path\":[";
    for (std::size_t i = 0; i < diagnostic.dependency_path.size(); ++i) {
        if (i != 0) {
            out += ",";
        }
        out += "\"" + JsonEscape(diagnostic.dependency_path[i]) + "\"";
    }
    out += "]}";
    return out;
}

CapabilityProfileIdentity SelectTargetProfile(
    const ObservedHardwareMetadata&) noexcept {
    // Observed GPU model/generation/adapter/PCI metadata is deliberately not
    // consulted. The stable capability contract is the only authority.
    CapabilityProfileIdentity identity;
    identity.id = std::string(kCommonProfileId.data(), kCommonProfileId.size());
    identity.requirements_digest =
        std::string(kCommonRequirementsDigest.data(),
                    kCommonRequirementsDigest.size());
    return identity;
}

namespace {

Diagnostic MakeDiagnostic(DiagnosticCode code, std::string message,
                          DiagnosticSource source = {}) {
    Diagnostic diagnostic;
    diagnostic.severity = DiagnosticSeverity::Error;
    diagnostic.code = code;
    diagnostic.message = std::move(message);
    diagnostic.source = std::move(source);
    return diagnostic;
}

void ValidateCapabilityIdentity(const CapabilityProfileIdentity& identity,
                                std::vector<Diagnostic>& diagnostics) {
    DiagnosticSource source;
    if (!IsWellFormedProfileId(identity.id)) {
        diagnostics.push_back(MakeDiagnostic(
            DiagnosticCode::MalformedCapabilityProfile,
            "malformed capability-profile id '" + identity.id + "'", source));
        return;
    }
    if (!IsWellFormedDigest(identity.requirements_digest)) {
        diagnostics.push_back(MakeDiagnostic(
            DiagnosticCode::MalformedCapabilityProfile,
            "malformed capability-profile requirements digest '" +
                identity.requirements_digest + "'",
            source));
        return;
    }
    if (identity.id !=
        std::string(kCommonProfileId.data(), kCommonProfileId.size())) {
        diagnostics.push_back(MakeDiagnostic(
            DiagnosticCode::UnknownCapabilityProfile,
            "unknown capability-profile identity '" + identity.id + "'",
            source));
        return;
    }
    if (identity.requirements_digest !=
        std::string(kCommonRequirementsDigest.data(),
                    kCommonRequirementsDigest.size())) {
        diagnostics.push_back(MakeDiagnostic(
            DiagnosticCode::CapabilityProfileDigestMismatch,
            "capability-profile '" + identity.id +
                "' requires requirements digest '" +
                std::string(kCommonRequirementsDigest.data(),
                            kCommonRequirementsDigest.size()) +
                "', got '" +
                identity.requirements_digest + "'",
            source));
    }
}

bool ValidateCompilerSettings(const CompilerSettings& settings,
                              std::vector<Diagnostic>& diagnostics) {
    bool ok = true;
    auto error = [&](const std::string& message) {
        diagnostics.push_back(MakeDiagnostic(
            DiagnosticCode::InvalidCompilerSetting, message));
        ok = false;
    };
    if (settings.optimization != "O0" && settings.optimization != "O1" &&
        settings.optimization != "O2" && settings.optimization != "O3") {
        error("unsupported compiler optimization '" + settings.optimization +
              "'");
    }
    if (settings.api != "d3d12") {
        error("unsupported compiler api '" + settings.api + "'");
    }
    if (settings.feature_level != "12_0") {
        error("unsupported compiler feature_level '" + settings.feature_level +
              "'");
    }
    if (settings.shader_model != "6_0") {
        error("unsupported compiler shader_model '" + settings.shader_model +
              "'");
    }
    if (settings.frequency_policy != "strict") {
        error("unsupported frequency_policy '" + settings.frequency_policy +
              "'");
    }
    if (settings.shader_blob_policy != "stable") {
        error("unsupported shader_blob_policy '" +
              settings.shader_blob_policy + "'");
    }
    auto nw06_range = [&](const char* name, const std::optional<std::uint32_t>& value,
                          std::uint32_t minimum, std::uint32_t maximum) {
        if (value && (*value < minimum || *value > maximum)) {
            error(std::string(name) + " must be an unsigned integer in " +
                  std::to_string(minimum) + ".." + std::to_string(maximum));
        }
    };
    nw06_range("nw06_ticks_per_second", settings.nw06_ticks_per_second, 48000u, 48000u);
    nw06_range("nw06_output_width", settings.nw06_output_width, 2u, 8192u);
    nw06_range("nw06_output_height", settings.nw06_output_height, 2u, 8192u);
    nw06_range("nw06_frames_in_flight", settings.nw06_frames_in_flight, 2u, 2u);
    nw06_range("nw06_frame_step_numerator", settings.nw06_frame_step_numerator, 1u, 0xffffffffu);
    nw06_range("nw06_frame_step_denominator", settings.nw06_frame_step_denominator, 1u, 0xffffffffu);
    nw06_range("nw07_output_width", settings.nw07_output_width, 1u, 8192u);
    nw06_range("nw07_output_height", settings.nw07_output_height, 1u, 8192u);
    if (settings.nw06_output_width.has_value() != settings.nw06_output_height.has_value()) {
        error("nw06_output_width and nw06_output_height must be authored together");
    }
    static const std::set<std::string> kQuantizationPolicies = {
        "none", "unorm8", "uint8", "float16"};
    if (kQuantizationPolicies.count(settings.quantization.policy) == 0u) {
        error("unsupported quantization policy '" +
              settings.quantization.policy + "'");
    }
    if (settings.quantization.bits > 64u) {
        error("quantization bits must not exceed 64");
    }
    if (!std::isfinite(settings.quantization.step) ||
        settings.quantization.step < 0.0) {
        error("quantization step must be finite and non-negative");
    }
    if (settings.quantization.policy == "none" &&
        (settings.quantization.bits != 0u ||
         settings.quantization.step != 0.0)) {
        error("quantization policy 'none' requires bits=0 and step=0");
    }
    return ok;
}

} // namespace





namespace {

Diagnostic MakeDiagnostic(DiagnosticCode code, std::string message,
                          DiagnosticSource source);

struct TokenizeResult {
    std::vector<std::string> tokens;
    bool ok = true;
    std::string error;
};

// Narrow non-allocating lookahead using the existing native line grammar.
// A mismatching prefix cannot be repaired by concatenating more token bytes.
bool ReservedGlareWindowParam(std::string_view line) {
    constexpr std::string_view directive = "param", field = "glare_windows";
    std::string_view wanted = directive;
    std::size_t matched = 0u;
    bool started = false, in_quotes = false;
    auto append = [&](char c) {
        started = true;
        if (matched >= wanted.size() || c != wanted[matched]) return false;
        ++matched;
        return true;
    };
    auto hex_value = [](char c) -> unsigned {
        if (c >= '0' && c <= '9') return c - '0';
        if (c >= 'a' && c <= 'f') return c - 'a' + 10;
        return c - 'A' + 10;
    };
    for (std::size_t i = 0; i < line.size(); ++i) {
        char c = line[i];
        if (in_quotes) {
            if (c == '\\' && i + 1u < line.size()) {
                c = line[++i];
                if (c == 'x' && i + 2u < line.size() &&
                    IsHexDigit(line[i + 1u]) && IsHexDigit(line[i + 2u])) {
                    c = static_cast<char>((hex_value(line[i + 1u]) << 4u) | hex_value(line[i + 2u]));
                    i += 2u;
                } else {
                    if (c == 'n') c = '\n';
                    else if (c == 'r') c = '\r';
                    else if (c == 't') c = '\t';
                }
            } else if (c == '"') {
                in_quotes = false;
                started = true;
                continue;
            }
            if (!append(c)) return false;
            continue;
        }
        if (c == '#') break;
        if (c == '"') {
            in_quotes = started = true;
        } else if (std::isspace(static_cast<unsigned char>(c))) {
            if (!started) continue;
            if (matched != wanted.size()) return false;
            if (wanted == field) return true;
            wanted = field;
            matched = 0u;
            started = false;
        } else if (!append(c)) return false;
    }
    return !in_quotes && started && wanted == field && matched == field.size();
}

TokenizeResult TokenizeLine(std::string_view line) {
    TokenizeResult result;
    std::string token;
    bool in_quotes = false;
    bool token_started = false;
    for (std::size_t i = 0; i < line.size(); ++i) {
        const char c = line[i];
        if (in_quotes) {
            if (c == '\\' && i + 1u < line.size()) {
                const char escaped = line[++i];
                switch (escaped) {
                case 'n': token.push_back('\n'); break;
                case 'r': token.push_back('\r'); break;
                case 't': token.push_back('\t'); break;
                case '\\': token.push_back('\\'); break;
                case '"': token.push_back('"'); break;
                case 'x': {
                    if (i + 2u < line.size() &&
                        IsHexDigit(line[i + 1u]) &&
                        IsHexDigit(line[i + 2u])) {
                        auto hex_value = [](char c) -> int {
                            if (c >= '0' && c <= '9') return c - '0';
                            if (c >= 'a' && c <= 'f') return c - 'a' + 10;
                            return c - 'A' + 10;
                        };
                        const int high = hex_value(line[i + 1u]);
                        const int low = hex_value(line[i + 2u]);
                        token.push_back(
                            static_cast<char>((high << 4) | low));
                        i += 2u;
                    } else {
                        token.push_back('x');
                    }
                    break;
                }
                default: token.push_back(escaped); break;
                }
            } else if (c == '"') {
                in_quotes = false;
                token_started = true;
            } else {
                token.push_back(c);
            }
            continue;
        }
        if (c == '#') {
            break;
        }
        if (c == '"') {
            in_quotes = true;
            token_started = true;
            continue;
        }
        if (std::isspace(static_cast<unsigned char>(c))) {
            if (token_started || !token.empty()) {
                result.tokens.push_back(token);
                token.clear();
                token_started = false;
            }
            continue;
        }
        token.push_back(c);
        token_started = true;
    }
    if (in_quotes) {
        result.ok = false;
        result.error = "unterminated quoted string";
        return result;
    }
    if (token_started || !token.empty()) {
        result.tokens.push_back(token);
    }
    return result;
}

std::vector<std::string> SplitCommaTokens(const std::vector<std::string>& tokens) {
    std::vector<std::string> out;
    for (const auto& token : tokens) {
        std::size_t start = 0;
        for (std::size_t i = 0; i <= token.size(); ++i) {
            if (i == token.size() || token[i] == ',') {
                if (i > start) {
                    out.push_back(token.substr(start, i - start));
                }
                start = i + 1u;
            }
        }
    }
    return out;
}

bool IsShaderIdentifierChar(char c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
           (c >= '0' && c <= '9') || c == '_';
}

bool IsSwizzleSelector(std::string_view selector) {
    if (selector.empty() || selector.size() > 4u) {
        return false;
    }
    static constexpr std::string_view kSwizzleChars = "xyzwrgbastpq";
    for (char c : selector) {
        if (kSwizzleChars.find(c) == std::string_view::npos) {
            return false;
        }
    }
    return true;
}

struct ShaderArity {
    std::size_t min_args = 0;
    std::size_t max_args = 0;
};

bool IsValidExpression(std::string_view expression,
                       const std::vector<std::string>& operations,
                       std::string& reason) {
    if (expression.empty()) {
        reason = "shader expression is empty";
        return false;
    }
    static constexpr std::string_view kForbidden[] = {
        ";", "{", "}", "#", "return", "void main", "asm", "uniform",
        "register", "struct", "class", "include", "compile"};
    for (std::string_view forbidden : kForbidden) {
        if (expression.find(forbidden) != std::string_view::npos) {
            reason = "shader expression contains unsupported construct '" +
                     std::string(forbidden) + "'";
            return false;
        }
    }
    for (char c : expression) {
        if (c == '`' || c == '$' || c == '@') {
            reason = "shader expression contains unsupported character";
            return false;
        }
    }

    const auto operation_allowed = [&](std::string_view identifier) {
        for (const auto& operation : operations) {
            if (std::string_view(operation.data(), operation.size()) ==
                identifier) {
                return true;
            }
        }
        return false;
    };

    const auto operation_arity =
        [](std::string_view identifier) -> std::optional<ShaderArity> {
        if (identifier == "vec2") return ShaderArity{2u, 2u};
        if (identifier == "vec3") return ShaderArity{3u, 3u};
        if (identifier == "vec4") return ShaderArity{4u, 4u};
        if (identifier == "mat3") return ShaderArity{9u, 9u};
        if (identifier == "mat4") return ShaderArity{16u, 16u};
        if (identifier == "sin" || identifier == "cos" ||
            identifier == "tan" || identifier == "abs" ||
            identifier == "sqrt" || identifier == "floor" ||
            identifier == "ceil" || identifier == "frac" ||
            identifier == "fract" || identifier == "exp" ||
            identifier == "log" || identifier == "round" ||
            identifier == "sign" || identifier == "saturate" ||
            identifier == "normalize" || identifier == "length") {
            return ShaderArity{1u, 1u};
        }
        if (identifier == "mix" || identifier == "lerp" ||
            identifier == "clamp" || identifier == "smoothstep" ||
            identifier == "select") {
            return ShaderArity{3u, 3u};
        }
        if (identifier == "texture2d" || identifier == "sample" ||
            identifier == "pow" || identifier == "min" ||
            identifier == "max" || identifier == "step" ||
            identifier == "dot" || identifier == "cross" ||
            identifier == "add" || identifier == "mul") {
            return ShaderArity{2u, 2u};
        }
        if (identifier == "uv" || identifier == "time") {
            return ShaderArity{0u, 0u};
        }
        if (identifier == "const") return ShaderArity{1u, 1u};
        return std::nullopt;
    };

    class Parser {
    public:
        Parser(std::string_view text,
               std::function<bool(std::string_view)> allowed,
               std::function<std::optional<ShaderArity>(std::string_view)>
                   arity)
            : text_(text),
              allowed_(std::move(allowed)),
              arity_(std::move(arity)) {}

        bool Parse(std::string& error) {
            if (!ParseExpression()) {
                error = error_;
                return false;
            }
            SkipWhitespace();
            if (position_ != text_.size()) {
                error = "shader expression contains trailing input at byte " +
                        std::to_string(position_);
                return false;
            }
            return true;
        }

    private:
        void SkipWhitespace() {
            while (position_ < text_.size() &&
                   std::isspace(static_cast<unsigned char>(text_[position_]))) {
                ++position_;
            }
        }

        bool AtEnd() const { return position_ >= text_.size(); }

        bool Peek(char c) const {
            return !AtEnd() && text_[position_] == c;
        }

        bool Fail(std::string message) {
            if (error_.empty()) {
                error_ = std::move(message);
            }
            return false;
        }

        bool ParseExpression() {
            if (!ParseAdditive()) {
                return false;
            }
            return true;
        }

        bool ParseAdditive() {
            if (!ParseMultiplicative()) {
                return false;
            }
            while (true) {
                SkipWhitespace();
                if (Peek('+') || Peek('-')) {
                    ++position_;
                    if (!ParseMultiplicative()) {
                        return false;
                    }
                    continue;
                }
                break;
            }
            return true;
        }

        bool ParseMultiplicative() {
            if (!ParseUnary()) {
                return false;
            }
            while (true) {
                SkipWhitespace();
                if (Peek('*') || Peek('/')) {
                    ++position_;
                    if (!ParseUnary()) {
                        return false;
                    }
                    continue;
                }
                break;
            }
            return true;
        }

        bool ParseUnary() {
            SkipWhitespace();
            if (Peek('+') || Peek('-')) {
                ++position_;
                return ParseUnary();
            }
            return ParsePostfix();
        }

        bool ParsePostfix() {
            if (!ParsePrimary()) {
                return false;
            }
            while (true) {
                SkipWhitespace();
                if (!Peek('.')) {
                    break;
                }
                ++position_;
                const std::size_t start = position_;
                while (!AtEnd() &&
                       IsShaderIdentifierChar(text_[position_])) {
                    ++position_;
                }
                const std::string_view selector =
                    text_.substr(start, position_ - start);
                if (!IsSwizzleSelector(selector)) {
                    return Fail("shader expression contains unsupported "
                                "member selector '." +
                                std::string(selector) + "'");
                }
            }
            return true;
        }

        bool ParsePrimary() {
            SkipWhitespace();
            if (AtEnd()) {
                return Fail("shader expression ends unexpectedly");
            }
            const char c = text_[position_];
            if ((c >= '0' && c <= '9') ||
                (c == '.' && position_ + 1u < text_.size() &&
                 text_[position_ + 1u] >= '0' &&
                 text_[position_ + 1u] <= '9')) {
                return ParseNumber();
            }
            if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_') {
                return ParseIdentifierOrCall();
            }
            if (c == '(') {
                ++position_;
                if (!ParseExpression()) {
                    return false;
                }
                SkipWhitespace();
                if (!Peek(')')) {
                    return Fail("shader expression is missing ')'");
                }
                ++position_;
                return true;
            }
            return Fail(std::string("shader expression contains unsupported "
                                    "character '") +
                        c + "'");
        }

        bool ParseNumber() {
            const std::size_t start = position_;
            if (Peek('.')) {
                ++position_;
            }
            while (!AtEnd() && text_[position_] >= '0' &&
                   text_[position_] <= '9') {
                ++position_;
            }
            if (!AtEnd() && text_[position_] == '.') {
                ++position_;
                while (!AtEnd() && text_[position_] >= '0' &&
                       text_[position_] <= '9') {
                    ++position_;
                }
            }
            if (!AtEnd() &&
                (text_[position_] == 'e' || text_[position_] == 'E')) {
                ++position_;
                if (!AtEnd() &&
                    (text_[position_] == '+' || text_[position_] == '-')) {
                    ++position_;
                }
                const std::size_t exponent_start = position_;
                while (!AtEnd() && text_[position_] >= '0' &&
                       text_[position_] <= '9') {
                    ++position_;
                }
                if (position_ == exponent_start) {
                    return Fail("shader expression contains a malformed numeric "
                                "literal");
                }
            }
            const std::size_t number_end = position_;
            if (!AtEnd() &&
                (text_[position_] == 'f' || text_[position_] == 'F')) {
                ++position_;
            }
            double parsed = 0.0;
            if (!ParseDouble(text_.substr(start, number_end - start),
                             parsed)) {
                return Fail("shader expression contains a malformed numeric "
                            "literal");
            }
            if (!std::isfinite(parsed)) {
                return Fail("shader expression contains a non-finite numeric "
                            "literal");
            }
            return true;
        }

        bool ParseIdentifierOrCall() {
            const std::size_t start = position_;
            while (!AtEnd() && IsShaderIdentifierChar(text_[position_])) {
                ++position_;
            }
            const std::string_view identifier =
                text_.substr(start, position_ - start);
            if (!allowed_(identifier)) {
                return Fail(
                    "shader expression references unsupported operation or "
                    "identifier '" +
                    std::string(identifier) + "'");
            }
            const auto declared_arity = arity_(identifier);
            SkipWhitespace();
            if (!Peek('(')) {
                if (declared_arity.has_value() &&
                    declared_arity->max_args > 0u) {
                    return Fail("shader expression uses operation '" +
                                std::string(identifier) +
                                "' without a call argument list");
                }
                return true;
            }
            ++position_;
            std::size_t argument_count = 0u;
            SkipWhitespace();
            if (Peek(')')) {
                ++position_;
            } else {
                while (true) {
                    if (!ParseExpression()) {
                        return false;
                    }
                    ++argument_count;
                    SkipWhitespace();
                    if (Peek(',')) {
                        ++position_;
                        continue;
                    }
                    if (Peek(')')) {
                        ++position_;
                        break;
                    }
                    return Fail("shader expression is missing ',' or ')' in "
                                "the argument list for '" +
                                std::string(identifier) + "'");
                }
            }
            if (!declared_arity.has_value()) {
                // Extension schemas may declare additional supported
                // operations. Their arity is not part of the built-in table,
                // so accept a non-empty argument list while still requiring a
                // well-formed call.
                if (argument_count == 0u) {
                    return Fail("shader expression operation '" +
                                std::string(identifier) +
                                "' requires at least one argument");
                }
                return true;
            }
            if (argument_count < declared_arity->min_args ||
                argument_count > declared_arity->max_args) {
                return Fail("shader expression operation '" +
                            std::string(identifier) + "' expects " +
                            std::to_string(declared_arity->min_args) +
                            " argument(s) but received " +
                            std::to_string(argument_count));
            }
            return true;
        }

        std::string_view text_;
        std::function<bool(std::string_view)> allowed_;
        std::function<std::optional<ShaderArity>(std::string_view)> arity_;
        std::size_t position_ = 0u;
        std::string error_;
    };

    Parser parser(expression, operation_allowed, operation_arity);
    return parser.Parse(reason);
}

bool IsEnumValue(const ParamSpec& spec, std::string_view value) {
    for (const auto& candidate : spec.enum_values) {
        if (std::string_view(candidate) == value) {
            return true;
        }
    }
    return false;
}

void ApplyClamp01Normalization(const ParamSpec& spec, ParamValue& value) {
    if (spec.normalization != NormalizationRule::Clamp01) {
        return;
    }
    if (value.type == ParamType::Float) {
        if (std::isfinite(value.number)) {
            value.number = NormalizeZero(std::clamp(value.number, 0.0, 1.0));
        }
        return;
    }
    if (value.type == ParamType::Vec2 || value.type == ParamType::Vec3 ||
        value.type == ParamType::Vec4 || value.type == ParamType::Color) {
        const auto expected = ExpectedComponentCount(value.type);
        const std::uint32_t limit =
            expected.has_value()
                ? std::min(*expected, value.component_count)
                : 0u;
        for (std::uint32_t i = 0; i < limit; ++i) {
            if (std::isfinite(value.components[i])) {
                value.components[i] =
                    NormalizeZero(std::clamp(value.components[i], 0.0, 1.0));
            }
        }
    }
}

bool CheckFiniteAndRange(const ParamSpec& spec, const ParamValue& value,
                         const DiagnosticSource& source,
                         std::vector<Diagnostic>& diagnostics) {
    if (AnyComponentNonFinite(value)) {
        diagnostics.push_back(MakeDiagnostic(
            DiagnosticCode::NonFiniteParameter,
            "parameter '" + spec.id + "' must be finite", source));
        return false;
    }
    if (!spec.has_range ||
        spec.normalization == NormalizationRule::Clamp01) {
        return true;
    }
    auto check_one = [&](double number) {
        if (number < spec.min_value || number > spec.max_value) {
            diagnostics.push_back(MakeDiagnostic(
                spec.bounded_resource_dimension
                    ? DiagnosticCode::BoundedResourceExceeded
                    : DiagnosticCode::ParameterOutOfRange,
                "parameter '" + spec.id + "' value " +
                    CanonicalNumberText(number) + " lies outside [" +
                    CanonicalNumberText(spec.min_value) + ", " +
                    CanonicalNumberText(spec.max_value) + "]",
                source));
            return false;
        }
        return true;
    };
    if (value.type == ParamType::Float) {
        return check_one(value.number);
    }
    if (value.type == ParamType::Int) {
        return check_one(static_cast<double>(value.integer));
    }
    if (value.type == ParamType::Vec2 || value.type == ParamType::Vec3 ||
        value.type == ParamType::Vec4 || value.type == ParamType::Color ||
        value.type == ParamType::Mat4) {
        const auto expected = ExpectedComponentCount(value.type);
        const std::uint32_t limit =
            expected.has_value()
                ? std::min(*expected, value.component_count)
                : 0u;
        for (std::uint32_t i = 0; i < limit; ++i) {
            if (!check_one(value.components[i])) {
                return false;
            }
        }
    }
    return true;
}

std::optional<ParamValue> ParseParamTokens(
    const ParamSpec& spec,
    const std::vector<std::string>& shader_operations,
    const std::vector<std::string>& tokens, const DiagnosticSource& source,
    std::vector<Diagnostic>& diagnostics, bool work15_decimal) {
    ParamValue value;
    value.type = spec.type;
    value.authoring_text = Join(tokens, " ");

    auto failure = [&](DiagnosticCode code, const std::string& message) {
        diagnostics.push_back(MakeDiagnostic(code, message, source));
        return std::nullopt;
    };

    if (spec.type == ParamType::Float) {
        if (tokens.size() != 1u) {
            return failure(DiagnosticCode::InvalidParameterType,
                           "parameter '" + spec.id +
                               "' expects exactly one floating-point value");
        }
        double parsed = 0.0;
        if (!(work15_decimal ? ParseWork15Decimal(tokens[0], parsed) : ParseDouble(tokens[0], parsed))) {
            return failure(DiagnosticCode::InvalidParameterType,
                           "parameter '" + spec.id + (work15_decimal
                               ? "' requires one finite normal decimal or zero"
                               : "' is not a valid floating-point value"));
        }
        value.number = NormalizeZero(parsed);
        ApplyClamp01Normalization(spec, value);
        if (!CheckFiniteAndRange(spec, value, source, diagnostics)) {
            return std::nullopt;
        }
        return value;
    }
    if (spec.type == ParamType::Int) {
        if (tokens.size() != 1u) {
            return failure(DiagnosticCode::InvalidParameterType,
                           "parameter '" + spec.id +
                               "' expects exactly one integer value");
        }
        std::int64_t parsed = 0;
        if (!FromCharsI64(tokens[0], parsed)) {
            return failure(DiagnosticCode::InvalidParameterType,
                           "parameter '" + spec.id +
                               "' is not a valid integer value");
        }
        value.integer = parsed;
        if (!CheckFiniteAndRange(spec, value, source, diagnostics)) {
            return std::nullopt;
        }
        return value;
    }
    if (spec.type == ParamType::Bool) {
        if (tokens.size() != 1u) {
            return failure(DiagnosticCode::InvalidParameterType,
                           "parameter '" + spec.id +
                               "' expects exactly one boolean value");
        }
        const std::string lowered = Lower(tokens[0]);
        if (lowered == "true" || lowered == "1") {
            value.boolean = true;
        } else if (lowered == "false" || lowered == "0") {
            value.boolean = false;
        } else {
            return failure(DiagnosticCode::InvalidParameterType,
                           "parameter '" + spec.id +
                               "' expects true/false");
        }
        return value;
    }
    if (spec.type == ParamType::String || spec.type == ParamType::Enum ||
        spec.type == ParamType::Version ||
        spec.type == ParamType::Expression) {
        value.text = Join(tokens, " ");
        if (spec.type == ParamType::Enum &&
            !IsEnumValue(spec, value.text)) {
            return failure(DiagnosticCode::InvalidParameterValue,
                           "parameter '" + spec.id + "' value '" + value.text +
                               "' is not one of the declared enum values");
        }
        if (spec.type == ParamType::Expression) {
            std::string reason;
            if (!IsValidExpression(value.text, shader_operations, reason)) {
                return failure(DiagnosticCode::InvalidExpression, reason);
            }
        }
        return value;
    }

    // Vector / matrix component values.
    // Commas may be attached to tokens (`1, 2, 3` tokenizes as ["1,", "2,",
    // "3"]) or separated by whitespace; normalize both forms.
    std::vector<std::string> parts = SplitCommaTokens(tokens);
    if (spec.type == ParamType::Mat4) {
        if (parts.size() == 1u && Lower(parts[0]) == "identity") {
            value.component_count = 16u;
            for (std::uint32_t i = 0; i < 4u; ++i) {
                value.components[i * 5u] = 1.0;
            }
            return value;
        }
        if (parts.size() != 16u) {
            return failure(DiagnosticCode::InvalidParameterType,
                           "parameter '" + spec.id +
                               "' expects 16 matrix components or 'identity'");
        }
    } else {
        std::uint32_t expected = 0;
        if (spec.type == ParamType::Vec2) expected = 2u;
        if (spec.type == ParamType::Vec3) expected = 3u;
        if (spec.type == ParamType::Vec4 || spec.type == ParamType::Color) {
            expected = 4u;
        }
        if (spec.type == ParamType::Color && parts.size() == 3u) {
            parts.push_back("1");
        }
        if (parts.size() != expected) {
            return failure(DiagnosticCode::InvalidParameterType,
                           "parameter '" + spec.id + "' expects " +
                               std::to_string(expected) + " components");
        }
    }
    value.component_count = static_cast<std::uint32_t>(parts.size());
    for (std::size_t i = 0; i < parts.size(); ++i) {
        double parsed = 0.0;
        if (!ParseDouble(parts[i], parsed)) {
            return failure(DiagnosticCode::InvalidParameterType,
                           "parameter '" + spec.id +
                               "' contains a non-numeric component");
        }
        value.components[i] = NormalizeZero(parsed);
    }
    ApplyClamp01Normalization(spec, value);
    if (spec.normalization == NormalizationRule::NormalizeVector &&
        value.component_count != 0u) {
        double length_squared = 0.0;
        for (std::uint32_t i = 0; i < value.component_count; ++i) {
            length_squared += value.components[i] * value.components[i];
        }
        if (!(length_squared > 0.0) || !std::isfinite(length_squared)) {
            return failure(DiagnosticCode::InvalidParameterValue,
                           "parameter '" + spec.id +
                               "' cannot be normalized (zero or non-finite)");
        }
        const double inverse = 1.0 / std::sqrt(length_squared);
        for (std::uint32_t i = 0; i < value.component_count; ++i) {
            value.components[i] = NormalizeZero(value.components[i] * inverse);
        }
    }
    if (!CheckFiniteAndRange(spec, value, source, diagnostics)) {
        return std::nullopt;
    }
    return value;
}

bool ApplySetting(const std::string& key, const std::string& value,
                  CompilerSettings& settings, std::vector<Diagnostic>& diagnostics,
                  int line) {
    DiagnosticSource source;
    source.line = line;
    auto invalid = [&](const std::string& message) {
        diagnostics.push_back(MakeDiagnostic(
            DiagnosticCode::InvalidCompilerSetting, message, source));
        return false;
    };
    if (key == "optimization") {
        settings.optimization = value;
    } else if (key == "deterministic") {
        const std::string lowered = Lower(value);
        if (lowered == "true" || lowered == "1") {
            settings.deterministic = true;
        } else if (lowered == "false" || lowered == "0") {
            settings.deterministic = false;
        } else {
            return invalid("deterministic must be true or false");
        }
    } else if (key == "api") {
        settings.api = value;
    } else if (key == "feature_level") {
        settings.feature_level = value;
    } else if (key == "shader_model") {
        settings.shader_model = value;
    } else if (key == "frequency_policy") {
        settings.frequency_policy = value;
    } else if (key == "shader_blob_policy") {
        settings.shader_blob_policy = value;
    } else if (key == "nw05_output_width" || key == "nw05_output_height" ||
               key == "nw07_output_width" || key == "nw07_output_height") {
        std::uint32_t axis = 0;
        if (!FromCharsU32(value, axis) || !axis || axis > 8192u) {
            return invalid(key + " must be a raster axis in 1..8192");
        }
        if (key == "nw05_output_width") settings.output_width = axis;
        else if (key == "nw05_output_height") settings.output_height = axis;
        else if (key == "nw07_output_width") settings.nw07_output_width = axis;
        else settings.nw07_output_height = axis;
    } else if (key == "nw06_ticks_per_second" || key == "nw06_output_width" ||
               key == "nw06_output_height" || key == "nw06_frames_in_flight" ||
               key == "nw06_frame_step_numerator" || key == "nw06_frame_step_denominator") {
        std::uint32_t number = 0;
        std::uint32_t minimum = 1u;
        std::uint32_t maximum = 0xffffffffu;
        if (key == "nw06_ticks_per_second") minimum = maximum = 48000u;
        if (key == "nw06_frames_in_flight") minimum = maximum = 2u;
        if (key == "nw06_output_width" || key == "nw06_output_height") {
            minimum = 2u;
            maximum = 8192u;
        }
        if (!FromCharsU32(value, number) || number < minimum || number > maximum) {
            return invalid(key + " must be an unsigned ASCII-decimal integer in " +
                           std::to_string(minimum) + ".." + std::to_string(maximum));
        }
        if (key == "nw06_ticks_per_second") settings.nw06_ticks_per_second = number;
        else if (key == "nw06_output_width") settings.nw06_output_width = number;
        else if (key == "nw06_output_height") settings.nw06_output_height = number;
        else if (key == "nw06_frames_in_flight") settings.nw06_frames_in_flight = number;
        else if (key == "nw06_frame_step_numerator") settings.nw06_frame_step_numerator = number;
        else settings.nw06_frame_step_denominator = number;
    } else if (key == "quantization_policy") {
        settings.quantization.policy = value;
    } else if (key == "quantization_bits") {
        std::uint32_t bits = 0;
        if (!FromCharsU32(value, bits)) {
            return invalid("quantization_bits must be an unsigned integer");
        }
        settings.quantization.bits = bits;
    } else if (key == "quantization_step") {
        double step = 0.0;
        if (!ParseDouble(value, step)) {
            return invalid("quantization_step must be a number");
        }
        settings.quantization.step = NormalizeZero(step);
    } else {
        return invalid("unknown compiler setting '" + key + "'");
    }
    return true;
}

} // namespace

ParseResult ParseGraphText(std::string_view text,
                           const OperatorRegistry& registry,
                           std::string source_name) {
    ParseResult result;
    GraphDocument document;
    document.source_name = std::move(source_name);
    bool saw_header = false;
    bool saw_profile = false;
    std::size_t current_node = std::string::npos;
    std::set<std::string> node_ids;

    std::size_t line_start = 0;
    int line_number = 0;
    while (line_start <= text.size()) {
        const std::size_t line_end = text.find('\n', line_start);
        const std::size_t end =
            line_end == std::string_view::npos ? text.size() : line_end;
        const std::string_view line = text.substr(line_start, end - line_start);
        ++line_number;
        line_start = end + 1u;

        if (ReservedGlareWindowParam(line)) {
            DiagnosticSource source;
            source.line = line_number;
            source.column = 1;
            result.diagnostics.push_back(MakeDiagnostic(
                DiagnosticCode::ParseError, "glare_windows is reserved for private source-only validation", source));
            return result;
        }
        TokenizeResult tokenized = TokenizeLine(line);
        if (!tokenized.ok) {
            DiagnosticSource source;
            source.line = line_number;
            source.column = 1;
            result.diagnostics.push_back(MakeDiagnostic(
                DiagnosticCode::ParseError, tokenized.error, source));
            if (line_end == std::string_view::npos) {
                break;
            }
            continue;
        }
        if (tokenized.tokens.empty()) {
            if (line_end == std::string_view::npos) {
                break;
            }
            continue;
        }
        const std::vector<std::string>& tokens = tokenized.tokens;
        const std::string& directive = tokens[0];

        if (directive == "nwgraph") {
            current_node = std::string::npos;
            std::uint32_t version = 0;
            if (tokens.size() != 2u || !FromCharsU32(tokens[1], version)) {
                DiagnosticSource source;
                source.line = line_number;
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::ParseError,
                    "expected 'nwgraph <version>'", source));
            } else {
                document.schema_version = version;
                saw_header = true;
            }
        } else if (directive == "profile") {
            current_node = std::string::npos;
            if (tokens.size() != 3u) {
                DiagnosticSource source;
                source.line = line_number;
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::ParseError,
                    "expected 'profile <id> <requirements-digest>'", source));
            } else {
                document.profile.id = tokens[1];
                document.profile.requirements_digest = tokens[2];
                saw_profile = true;
            }
        } else if (directive == "setting") {
            current_node = std::string::npos;
            if (tokens.size() != 3u) {
                DiagnosticSource source;
                source.line = line_number;
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::ParseError,
                    "expected 'setting <key> <value>'", source));
            } else {
                ApplySetting(tokens[1], tokens[2], document.settings,
                             result.diagnostics, line_number);
            }
        } else if (directive == "node") {
            if (tokens.size() < 3u) {
                DiagnosticSource source;
                source.line = line_number;
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::ParseError,
                    "expected 'node <id> <operator>@<version>'", source));
                current_node = std::string::npos;
                if (line_end == std::string_view::npos) break;
                continue;
            }
            NodeDefinition node;
            node.id = tokens[1];
            const std::string operator_token = tokens[2];
            std::string operator_id = operator_token;
            SemanticVersion operator_version{};
            bool has_version = false;
            const std::size_t at = operator_token.rfind('@');
            if (at != std::string::npos) {
                operator_id = operator_token.substr(0, at);
                const auto parsed_version =
                    SemanticVersion::Parse(operator_token.substr(at + 1u));
                if (!parsed_version) {
                    DiagnosticSource source;
                    source.line = line_number;
                    source.node_id = node.id;
                    result.diagnostics.push_back(MakeDiagnostic(
                        DiagnosticCode::ParseError,
                        "malformed operator version in '" + operator_token + "'",
                        source));
                } else {
                    operator_version = *parsed_version;
                    has_version = true;
                }
            }
            node.operator_id = operator_id;
            node.operator_version = operator_version;

            const OperatorSchema* schema = nullptr;
            if (has_version) {
                schema = registry.Find(operator_id, operator_version);
                if (schema == nullptr) {
                    DiagnosticSource source;
                    source.line = line_number;
                    source.node_id = node.id;
                    source.operator_id = operator_id;
                    if (registry.FindAny(operator_id) != nullptr) {
                        result.diagnostics.push_back(MakeDiagnostic(
                            DiagnosticCode::UnknownOperatorVersion,
                            "unknown operator version '" + operator_id + "@" +
                                operator_version.ToString() + "'",
                            source));
                    } else {
                        result.diagnostics.push_back(MakeDiagnostic(
                            DiagnosticCode::UnknownOperator,
                            "unknown operator '" + operator_id + "'", source));
                    }
                }
            } else {
                schema = registry.FindAny(operator_id);
                if (schema == nullptr) {
                    DiagnosticSource source;
                    source.line = line_number;
                    source.node_id = node.id;
                    source.operator_id = operator_id;
                    result.diagnostics.push_back(MakeDiagnostic(
                        DiagnosticCode::UnknownOperator,
                        "unknown operator '" + operator_id + "'", source));
                } else if (document.schema_version != 0u) {
                    DiagnosticSource source;
                    source.line = line_number;
                    source.node_id = node.id;
                    source.operator_id = operator_id;
                    result.diagnostics.push_back(MakeDiagnostic(
                        DiagnosticCode::ParseError,
                        "schema v1 nodes must declare an explicit operator "
                        "version ('" +
                            operator_id + "@x.y.z')",
                        source));
                }
            }
            if (schema != nullptr) {
                node.frequency = schema->frequency_policy.default_frequency;
                node.residency = schema->PrimaryResidency();
                node.seed.behavior = schema->default_seed_behavior;
                for (const auto& param : schema->params) {
                    if (param.default_value) {
                        node.params[param.id] = *param.default_value;
                    }
                }
            } else {
                node.frequency = Frequency::Frame;
                node.residency = Residency::Cpu;
            }

            for (std::size_t i = 3u; i < tokens.size(); ++i) {
                const std::string& attribute = tokens[i];
                const std::size_t equals = attribute.find('=');
                if (equals != std::string::npos) {
                    const std::string key = attribute.substr(0, equals);
                    const std::string value = attribute.substr(equals + 1u);
                    if (key == "frequency") {
                        const auto frequency = ParseFrequency(value);
                        if (!frequency) {
                            DiagnosticSource source;
                            source.line = line_number;
                            source.node_id = node.id;
                            result.diagnostics.push_back(MakeDiagnostic(
                                DiagnosticCode::UnsupportedFrequency,
                                "unsupported frequency '" + value + "'", source));
                        } else {
                            node.frequency = *frequency;
                            node.has_declared_frequency = true;
                        }
                    } else if (key == "residency") {
                        const auto residency = ParseResidency(value);
                        if (!residency) {
                            DiagnosticSource source;
                            source.line = line_number;
                            source.node_id = node.id;
                            result.diagnostics.push_back(MakeDiagnostic(
                                DiagnosticCode::InvalidResidency,
                                "unsupported residency '" + value + "'", source));
                        } else {
                            node.residency = *residency;
                            node.has_declared_residency = true;
                        }
                    } else if (key == "seed") {
                        std::uint64_t seed = 0;
                        if (FromCharsU64(value, seed)) {
                            node.seed.behavior = SeedBehavior::Explicit;
                            node.seed.has_explicit_seed = true;
                            node.seed.explicit_seed = seed;
                            node.has_declared_seed_behavior = true;
                        } else if (const auto behavior =
                                       ParseSeedBehavior(value)) {
                            node.seed.behavior = *behavior;
                            node.has_declared_seed_behavior = true;
                        } else {
                            DiagnosticSource source;
                            source.line = line_number;
                            source.node_id = node.id;
                            result.diagnostics.push_back(MakeDiagnostic(
                                DiagnosticCode::ParseError,
                                "unsupported seed attribute '" + value + "'",
                                source));
                        }
                    } else {
                        DiagnosticSource source;
                        source.line = line_number;
                        source.node_id = node.id;
                        result.diagnostics.push_back(MakeDiagnostic(
                            DiagnosticCode::ParseError,
                            "unknown node attribute '" + key + "'", source));
                    }
                } else if (document.schema_version == 0u) {
                    const auto frequency = ParseFrequency(attribute);
                    if (frequency) {
                        node.frequency = *frequency;
                        node.has_declared_frequency = true;
                    } else {
                        DiagnosticSource source;
                        source.line = line_number;
                        source.node_id = node.id;
                        result.diagnostics.push_back(MakeDiagnostic(
                            DiagnosticCode::ParseError,
                            "unknown legacy node attribute '" + attribute + "'",
                            source));
                    }
                } else {
                    DiagnosticSource source;
                    source.line = line_number;
                    source.node_id = node.id;
                    result.diagnostics.push_back(MakeDiagnostic(
                        DiagnosticCode::ParseError,
                        "unknown node attribute '" + attribute + "'", source));
                }
            }
            if (!node_ids.insert(node.id).second) {
                DiagnosticSource source;
                source.line = line_number;
                source.node_id = node.id;
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::DuplicateNodeId,
                    "duplicate node id '" + node.id + "'", source));
            }
            document.nodes.push_back(std::move(node));
            current_node = document.nodes.size() - 1u;
        } else if (directive == "param") {
            if (current_node == std::string::npos) {
                DiagnosticSource source;
                source.line = line_number;
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::ParseError,
                    "'param' must follow a node declaration", source));
                if (line_end == std::string_view::npos) break;
                continue;
            }
            NodeDefinition& node = document.nodes[current_node];
            if (tokens.size() < 3u) {
                DiagnosticSource source;
                source.line = line_number;
                source.node_id = node.id;
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::ParseError,
                    "expected 'param <name> <value...>'", source));
                if (line_end == std::string_view::npos) break;
                continue;
            }
            const OperatorSchema* schema =
                registry.Find(node.operator_id, node.operator_version);
            if (schema == nullptr) {
                schema = registry.FindAny(node.operator_id);
            }
            if (schema == nullptr) {
                if (line_end == std::string_view::npos) break;
                continue;
            }
            const ParamSpec* spec = schema->FindParam(tokens[1]);
            DiagnosticSource source;
            source.line = line_number;
            source.node_id = node.id;
            source.operator_id = node.operator_id;
            source.port_id = tokens[1];
            if (spec == nullptr) {
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::UnknownParameter,
                    "unknown parameter '" + tokens[1] + "' for operator '" +
                        node.operator_id + "'",
                    source));
                if (line_end == std::string_view::npos) break;
                continue;
            }
            std::vector<std::string> values(tokens.begin() + 2, tokens.end());
            const bool frame_color = IsFrameColorSourceOperator(node.operator_id);
            if ((node.operator_id == "nw.texture.ramp15" || UsesWork15Decimals(node.operator_id) || frame_color) &&
                node.params.count(spec->id)) {
                result.diagnostics.push_back(MakeDiagnostic(DiagnosticCode::InvalidParameterValue,
                    std::string(frame_color ? "frame-color" :
                        node.operator_id == "nw.texture.ramp15" ? "ramp15" : "packed-15") +
                        " parameter '" + spec->id + "' is declared more than once", source));
                if (line_end == std::string_view::npos) break;
                continue;
            }
            if (node.operator_id == "nw.mesh.indexed_cage" &&
                (values.size() != 1u || values.front().empty() || values.front().size() > 512u * 1024u)) {
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::InvalidParameterValue,
                    "indexed cage requires one nonempty recipe string of at most 512 KiB", source));
                if (line_end == std::string_view::npos) break;
                continue;
            }
            if (node.operator_id == "nw.render.raster_passes" &&
                (node.operator_version == SemanticVersion{3, 0, 0} || node.operator_version == SemanticVersion{4, 0, 0} ||
                 node.operator_version == SemanticVersion{5, 0, 0} || node.operator_version == SemanticVersion{6, 0, 0} ||
                 node.operator_version == SemanticVersion{7, 0, 0} || node.operator_version == SemanticVersion{8, 0, 0} ||
                 node.operator_version == SemanticVersion{9, 0, 0} || node.operator_version == SemanticVersion{11, 0, 0}) &&
                spec->type == ParamType::String && values.size() != 1u) {
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::InvalidParameterType,
                    (node.operator_version == SemanticVersion{11, 0, 0} ? "raster v11 parameter '" :
                     node.operator_version == SemanticVersion{9, 0, 0} ? "raster v9 parameter '" :
                     node.operator_version == SemanticVersion{8, 0, 0} ? "raster v8 parameter '" :
                     node.operator_version == SemanticVersion{7, 0, 0} ? "raster v7 parameter '" :
                     node.operator_version == SemanticVersion{6, 0, 0}
                        ? "raster v6 parameter '" : "raster v3 parameter '") +
                        spec->id + "' requires exactly one string value",
                    source));
                if (line_end == std::string_view::npos) break;
                continue;
            }
            if (schema->lowering_hook == kFilmCompositionLowering &&
                ((spec->type == ParamType::String && values.size() != 1u) ||
                 (spec->type == ParamType::Float && values.size() == 1u &&
                  values[0].find_first_not_of("0123456789eE+-.") != std::string::npos))) {
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::InvalidParameterType,
                    "film parameter '" + spec->id + "' requires one quoted string or decimal value",
                    source));
                if (line_end == std::string_view::npos) break;
                continue;
            }
            auto parsed = ParseParamTokens(
                *spec, schema->shader_operations, values, source,
                result.diagnostics, UsesWork15Decimals(node.operator_id));
            if (parsed) {
                node.params[spec->id] = std::move(*parsed);
            }
        } else if (directive == "input") {
            if (current_node == std::string::npos) {
                DiagnosticSource source;
                source.line = line_number;
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::ParseError,
                    "'input' must follow a node declaration", source));
                if (line_end == std::string_view::npos) break;
                continue;
            }
            if (tokens.size() != 3u) {
                DiagnosticSource source;
                source.line = line_number;
                source.node_id = document.nodes[current_node].id;
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::ParseError,
                    "expected 'input <port> <source-node>.<source-port>'",
                    source));
                if (line_end == std::string_view::npos) break;
                continue;
            }
            const std::size_t dot = tokens[2].rfind('.');
            if (dot == std::string::npos || dot == 0u ||
                dot + 1u >= tokens[2].size()) {
                DiagnosticSource source;
                source.line = line_number;
                source.node_id = document.nodes[current_node].id;
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::ParseError,
                    "input source must be '<source-node>.<source-port>'",
                    source));
                if (line_end == std::string_view::npos) break;
                continue;
            }
            NodeInput input;
            input.port = tokens[1];
            input.source_node = tokens[2].substr(0, dot);
            input.source_port = tokens[2].substr(dot + 1u);
            document.nodes[current_node].inputs.push_back(std::move(input));
        } else if (directive == "seed") {
            if (current_node == std::string::npos) {
                DiagnosticSource source;
                source.line = line_number;
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::ParseError,
                    "'seed' must follow a node declaration", source));
                if (line_end == std::string_view::npos) break;
                continue;
            }
            NodeDefinition& node = document.nodes[current_node];
            DiagnosticSource source;
            source.line = line_number;
            source.node_id = node.id;
            bool parsed = false;
            if (tokens.size() == 2u) {
                std::uint64_t seed = 0;
                if (FromCharsU64(tokens[1], seed)) {
                    node.seed.behavior = SeedBehavior::Explicit;
                    node.seed.has_explicit_seed = true;
                    node.seed.explicit_seed = seed;
                    parsed = true;
                } else if (const auto behavior = ParseSeedBehavior(tokens[1])) {
                    node.seed.behavior = *behavior;
                    parsed = true;
                }
            } else if (tokens.size() == 3u &&
                       tokens[1] == "node-id") {
                node.seed.behavior = SeedBehavior::ExplicitNodeId;
                node.seed.node_id = tokens[2];
                parsed = true;
            } else if (tokens.size() == 3u &&
                       tokens[1] == "explicit") {
                std::uint64_t seed = 0;
                if (FromCharsU64(tokens[2], seed)) {
                    node.seed.behavior = SeedBehavior::Explicit;
                    node.seed.has_explicit_seed = true;
                    node.seed.explicit_seed = seed;
                    parsed = true;
                }
            }
            if (!parsed) {
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::ParseError,
                    "expected 'seed <value>', 'seed <behavior>', "
                    "'seed explicit <value>' or 'seed node-id <node>'",
                    source));
            } else {
                node.has_declared_seed_behavior = true;
            }
        } else if (directive == "history") {
            if (current_node == std::string::npos) {
                DiagnosticSource source;
                source.line = line_number;
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::ParseError,
                    "'history' must follow a node declaration", source));
                if (line_end == std::string_view::npos) break;
                continue;
            }
            NodeDefinition& node = document.nodes[current_node];
            DiagnosticSource source;
            source.line = line_number;
            source.node_id = node.id;
            std::map<std::string, std::string> fields;
            bool malformed = false;
            for (std::size_t i = 1u; i + 1u < tokens.size(); i += 2u) {
                std::string key = tokens[i];
                std::replace(key.begin(), key.end(), '_', '-');
                fields[key] = tokens[i + 1u];
            }
            if (tokens.size() < 3u || (tokens.size() - 1u) % 2u != 0u) {
                malformed = true;
            }
            for (const auto& field : fields) {
                if (field.first != "state-type" &&
                    field.first != "initial" &&
                    field.first != "reset" &&
                    field.first != "step-rate") {
                    result.diagnostics.push_back(MakeDiagnostic(
                        DiagnosticCode::ParseError,
                        "unknown History field '" + field.first + "'", source));
                    malformed = true;
                }
            }
            if (malformed || fields.count("state-type") == 0u ||
                fields.count("initial") == 0u ||
                fields.count("reset") == 0u ||
                fields.count("step-rate") == 0u) {
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::ParseError,
                    "expected 'history state-type <type> initial <value> "
                    "reset <policy> step-rate <hz>'",
                    source));
                if (line_end == std::string_view::npos) break;
                continue;
            }
            HistoryDeclaration declaration;
            declaration.state_type = fields["state-type"];
            declaration.initial_value = fields["initial"];
            const auto policy = ParseHistoryResetPolicy(fields["reset"]);
            std::uint32_t step_rate = 0;
            if (!policy || !FromCharsU32(fields["step-rate"], step_rate)) {
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::InvalidParameterValue,
                    "malformed History reset policy or step rate", source));
                if (line_end == std::string_view::npos) break;
                continue;
            }
            declaration.reset_policy = *policy;
            declaration.step_rate_hz = step_rate;
            node.history = std::move(declaration);
        } else if (directive == "layout") {
            current_node = std::string::npos;
            if (tokens.size() < 4u) {
                DiagnosticSource source;
                source.line = line_number;
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::ParseError,
                    "expected 'layout <node> <x> <y> [collapsed=true]'",
                    source));
            } else {
                LayoutNode layout;
                double x = 0.0;
                double y = 0.0;
                if (!ParseDouble(tokens[2], x) || !ParseDouble(tokens[3], y) ||
                    !std::isfinite(x) || !std::isfinite(y)) {
                    DiagnosticSource source;
                    source.line = line_number;
                    result.diagnostics.push_back(MakeDiagnostic(
                        DiagnosticCode::ParseError,
                        "layout coordinates must be finite numbers", source));
                } else {
                    layout.x = NormalizeZero(x);
                    layout.y = NormalizeZero(y);
                    if (tokens.size() >= 5u) {
                        const std::size_t equals = tokens[4].find('=');
                        if (equals != std::string::npos &&
                            tokens[4].substr(0, equals) == "collapsed") {
                            layout.collapsed =
                                Lower(tokens[4].substr(equals + 1u)) == "true";
                        }
                    }
                    document.layout.nodes[tokens[1]] = layout;
                }
            }
        } else {
            DiagnosticSource source;
            source.line = line_number;
            result.diagnostics.push_back(MakeDiagnostic(
                DiagnosticCode::ParseError,
                "unknown directive '" + directive + "'", source));
        }

        if (line_end == std::string_view::npos) {
            break;
        }
    }

    if (!saw_header) {
        result.diagnostics.push_back(MakeDiagnostic(
            DiagnosticCode::ParseError,
            "missing 'nwgraph <version>' header"));
    }
    if (!saw_profile) {
        result.diagnostics.push_back(MakeDiagnostic(
            DiagnosticCode::ParseError,
            "missing required 'profile <id> <requirements-digest>' "
            "directive"));
        // Do not silently attach the default capability identity to a
        // document that never declared one. Even a caller that ignores parse
        // diagnostics sees an empty identity and validation rejects it.
        document.profile.id.clear();
        document.profile.requirements_digest.clear();
    }
    result.document = std::move(document);
    return result;
}


// ---------------------------------------------------------------------------
// Validation, topology, and canonical snapshot construction
// ---------------------------------------------------------------------------

namespace {

struct TopologyResult {
    bool ok = false;
    std::vector<std::string> order;
    std::vector<Diagnostic> diagnostics;
};

TopologyResult ComputeTopology(const GraphDocument& document) {
    TopologyResult result;
    std::map<std::string, std::size_t> index;
    for (std::size_t i = 0; i < document.nodes.size(); ++i) {
        index[document.nodes[i].id] = i;
    }
    std::map<std::string, int> indegree;
    std::map<std::string, std::vector<std::string>> adjacency;
    for (const auto& node : document.nodes) {
        indegree[node.id] = 0;
    }
    for (const auto& node : document.nodes) {
        for (const auto& input : node.inputs) {
            if (index.count(input.source_node) == 0u) {
                continue;
            }
            adjacency[input.source_node].push_back(node.id);
            ++indegree[node.id];
        }
    }
    std::set<std::string> ready;
    for (const auto& [id, degree] : indegree) {
        if (degree == 0) {
            ready.insert(id);
        }
    }
    while (!ready.empty()) {
        const std::string id = *ready.begin();
        ready.erase(ready.begin());
        result.order.push_back(id);
        for (const auto& consumer : adjacency[id]) {
            --indegree[consumer];
            if (indegree[consumer] == 0) {
                ready.insert(consumer);
            }
        }
    }
    if (result.order.size() == document.nodes.size()) {
        result.ok = true;
        return result;
    }
    std::set<std::string> remaining;
    for (const auto& [id, degree] : indegree) {
        if (degree > 0) {
            remaining.insert(id);
        }
    }
    for (const auto& node : document.nodes) {
        if (remaining.count(node.id) == 0u) {
            continue;
        }
        for (const auto& input : node.inputs) {
            if (remaining.count(input.source_node) == 0u) {
                continue;
            }
            DiagnosticSource source;
            source.node_id = node.id;
            source.port_id = input.port;
            source.source_node_id = input.source_node;
            source.source_port_id = input.source_port;
            Diagnostic diagnostic = MakeDiagnostic(
                DiagnosticCode::OrdinaryCycle,
                "ordinary cycle edge " + input.source_node + "." +
                    input.source_port + " -> " + node.id + "." + input.port,
                source);
            diagnostic.dependency_path = {
                input.source_node + "." + input.source_port + " -> " +
                node.id + "." + input.port};
            result.diagnostics.push_back(std::move(diagnostic));
        }
    }
    return result;
}

std::string_view TrimAsciiWhitespace(std::string_view text) {
    std::size_t begin = 0;
    while (begin < text.size() &&
           std::isspace(static_cast<unsigned char>(text[begin]))) {
        ++begin;
    }
    std::size_t end = text.size();
    while (end > begin &&
           std::isspace(static_cast<unsigned char>(text[end - 1u]))) {
        --end;
    }
    return text.substr(begin, end - begin);
}

struct CurveKeyParseResult {
    bool ok = true;
    bool nonfinite = false;
    std::string error;
    std::vector<std::pair<double, double>> keys;
};

CurveKeyParseResult ParseCurveKeys(std::string_view text) {
    CurveKeyParseResult result;
    std::size_t start = 0;
    while (start <= text.size()) {
        const std::size_t end = text.find(';', start);
        const std::string_view raw_entry = text.substr(
            start, end == std::string_view::npos ? std::string_view::npos
                                                 : end - start);
        const std::string_view entry = TrimAsciiWhitespace(raw_entry);
        if (entry.empty()) {
            if (end != std::string_view::npos) {
                result.ok = false;
                result.error =
                    "curve parameter 'keys' contains an empty keyframe entry";
                return result;
            }
            break;
        }
        const std::size_t colon = entry.find(':');
        if (colon == std::string_view::npos ||
            entry.find(':', colon + 1u) != std::string_view::npos) {
            result.ok = false;
            result.error = "curve parameter 'keys' contains malformed keyframe "
                           "entry '" +
                           std::string(entry) +
                           "'; expected '<time>:<value>'";
            return result;
        }
        const std::string_view time_text =
            TrimAsciiWhitespace(entry.substr(0, colon));
        const std::string_view value_text =
            TrimAsciiWhitespace(entry.substr(colon + 1u));
        double time = 0.0;
        double value = 0.0;
        if (!ParseDouble(time_text, time) || !ParseDouble(value_text, value)) {
            result.ok = false;
            result.error = "curve parameter 'keys' contains malformed keyframe "
                           "entry '" +
                           std::string(entry) +
                           "'; time and value must be numeric";
            return result;
        }
        if (!std::isfinite(time) || !std::isfinite(value)) {
            result.ok = false;
            result.nonfinite = true;
            result.error = "curve parameter 'keys' contains non-finite "
                           "keyframe entry '" +
                           std::string(entry) + "'";
            return result;
        }
        result.keys.emplace_back(NormalizeZero(time), NormalizeZero(value));
        if (end == std::string_view::npos) {
            break;
        }
        start = end + 1u;
    }
    if (result.keys.empty()) {
        result.ok = false;
        result.error =
            "curve parameter 'keys' must contain at least one keyframe";
        return result;
    }
    std::sort(result.keys.begin(), result.keys.end(),
              [](const auto& a, const auto& b) { return a.first < b.first; });
    return result;
}

void ValidateParams(const NodeDefinition& node, const OperatorSchema& schema,
                    std::vector<Diagnostic>& diagnostics) {
    if (node.operator_id == kFrameColorMaterial && node.operator_version == SemanticVersion{1, 0, 0}) {
        const auto int_in = [&node](const char* field, int high) -> std::optional<int> {
            const auto param = node.params.find(field);
            if (param == node.params.end() || param->second.type != ParamType::Int ||
                param->second.integer < 0 || param->second.integer > high) return std::nullopt;
            return static_cast<int>(param->second.integer);
        };
        const auto rte = [](int v) {
            const int q = v / 16, r = v % 16;
            return q + (r > 8 || (r == 8 && (q & 1) != 0));
        };
        const auto f = int_in("fog_sixteenths", 15);
        const auto r = int_in("tint_r", 255), g = int_in("tint_g", 255), b = int_in("tint_b", 255);
        if (f && r && g && b) {
            const auto varies = [&](int t, int c) {
                const int minimum = *f * c;
                return rte(minimum + (16 - *f) * t) > rte(minimum);
            };
            if (!varies(*r, 16) && !varies(*g, 32) && !varies(*b, 64)) {
                DiagnosticSource source;
                source.node_id = node.id;
                source.operator_id = node.operator_id;
                source.port_id = "tint_r";
                diagnostics.push_back(MakeDiagnostic(DiagnosticCode::InvalidParameterValue,
                    "frame-color material cannot vary with an RGBA8 view code after output quantization", source));
            }
        }
    }
    for (const auto& spec : schema.params) {
        const auto found = node.params.find(spec.id);
        if (found == node.params.end()) {
            if (spec.required) {
                DiagnosticSource source;
                source.node_id = node.id;
                source.operator_id = node.operator_id;
                source.port_id = spec.id;
                diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::MissingParameter,
                    "node '" + node.id + "' is missing required parameter '" +
                        spec.id + "'",
                    source));
            }
            continue;
        }
        const ParamValue& value = found->second;
        DiagnosticSource source;
        source.node_id = node.id;
        source.operator_id = node.operator_id;
        source.port_id = spec.id;
        if (value.type != spec.type) {
            diagnostics.push_back(MakeDiagnostic(
                DiagnosticCode::InvalidParameterType,
                "parameter '" + spec.id + "' has type '" +
                    std::string(ToString(value.type)) + "', expected '" +
                    std::string(ToString(spec.type)) + "'",
                source));
            continue;
        }
        if (HasMalformedComponentCount(value)) {
            std::string expected;
            const auto expected_count = ExpectedComponentCount(value.type);
            if (expected_count.has_value()) {
                expected = std::to_string(*expected_count);
            } else {
                expected = "0";
            }
            diagnostics.push_back(MakeDiagnostic(
                DiagnosticCode::InvalidParameterValue,
                "parameter '" + spec.id + "' declares " +
                    std::to_string(value.component_count) +
                    " components but its type requires " + expected,
                source));
            continue;
        }
        if (AnyComponentNonFinite(value)) {
            diagnostics.push_back(MakeDiagnostic(
                DiagnosticCode::NonFiniteParameter,
                "parameter '" + spec.id +
                    "' must contain only finite semantic values",
                source));
            continue;
        }
        if (schema.id == "nw.light.directional" &&
            spec.id != "mask" && (schema.version == SemanticVersion{2, 0, 0} ||
             schema.version == SemanticVersion{3, 0, 0} || schema.version == SemanticVersion{4, 0, 0})) {
            const double finite_limit = static_cast<double>(std::numeric_limits<float>::max());
            // Values just above FLT_MAX still round to it. Reject the first
            // overflow midpoint, then bound the cast to its finite domain.
            const double overflow_midpoint = std::ldexp(1.0, 128) - std::ldexp(1.0, 103);
            const std::uint32_t count = value.type == ParamType::Float ? 1u : value.component_count;
            bool nonzero = false;
            bool valid = true;
            for (std::uint32_t i = 0; i < count; ++i) {
                const double authored = value.type == ParamType::Float ? value.number : value.components[i];
                if (std::abs(authored) >= overflow_midpoint) {
                    valid = false;
                    break;
                }
                const float packed = static_cast<float>(std::clamp(authored, -finite_limit, finite_limit));
                if (!std::isfinite(packed) ||
                    (packed != 0.0f && std::abs(packed) < std::numeric_limits<float>::min()) ||
                    (spec.id != "direction" && (packed < 0.0f || packed > (spec.id == "amplitude" ? 4.0f : 1.0f)))) {
                    valid = false;
                    break;
                }
                nonzero = nonzero || packed != 0.0f;
            }
            if (!valid || (spec.id == "direction" && !nonzero)) {
                diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::InvalidParameterValue,
                    "directional v2 parameter '" + spec.id +
                        "' requires bounded zero/normal binary32 values and a nonzero packed direction",
                    source));
                continue;
            }
        }
        if (spec.type == ParamType::Enum && !IsEnumValue(spec, value.text)) {
            diagnostics.push_back(MakeDiagnostic(
                DiagnosticCode::InvalidParameterValue,
                "parameter '" + spec.id + "' value '" + value.text +
                    "' is not one of the declared enum values",
                source));
        }
        if (spec.type == ParamType::Expression) {
            std::string reason;
            if (!IsValidExpression(value.text, schema.shader_operations,
                                   reason)) {
                diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::InvalidExpression, reason, source));
            }
        }
        if (spec.normalization == NormalizationRule::NormalizeVector &&
            value.component_count != 0u) {
            double length_squared = 0.0;
            const auto expected = ExpectedComponentCount(value.type);
            const std::uint32_t limit =
                expected.has_value()
                    ? std::min(*expected, value.component_count)
                    : 0u;
            for (std::uint32_t i = 0; i < limit; ++i) {
                length_squared += value.components[i] * value.components[i];
            }
            if (!(length_squared > 0.0) || !std::isfinite(length_squared)) {
                diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::InvalidParameterValue,
                    "parameter '" + spec.id +
                        "' cannot be normalized (zero or non-finite)",
                    source));
            }
        }
        if ((schema.id == "nw.mesh.box" && spec.id == "tessellation") ||
            ((schema.id == "nw.render.raster_passes" || schema.id == "nw.render.multipart" || schema.id == "nw.render.retained_passes") && spec.id == "content_aspect")) {
            const bool hierarchy = schema.id == "nw.render.raster_passes" && schema.version == SemanticVersion{11, 0, 0};
            const double upper = schema.id == "nw.mesh.box" ? 16.0 : hierarchy ? 65535.0 : 4294967295.0;
            for (std::uint32_t i = 0; i < value.component_count; ++i) {
                const double component = value.components[i];
                if (component < 1.0 || component > upper || std::floor(component) != component) {
                    diagnostics.push_back(MakeDiagnostic(
                        DiagnosticCode::InvalidParameterValue,
                        "parameter '" + spec.id + "' requires bounded positive integer components",
                        source));
                    break;
                }
            }
            if (hierarchy && value.component_count == 2u && value.components[0] >= 1.0 && value.components[0] <= upper &&
                value.components[1] >= 1.0 && value.components[1] <= upper) {
                auto a=static_cast<std::uint32_t>(value.components[0]);
                auto b=static_cast<std::uint32_t>(value.components[1]);
                while(b){const auto r=a%b;a=b;b=r;}
                if(a!=1u)diagnostics.push_back(MakeDiagnostic(DiagnosticCode::InvalidParameterValue,
                    "raster v11 content aspect must be a reduced rational",source));
            }
        }
        CheckFiniteAndRange(spec, value, source, diagnostics);
    }
    for (const auto& [name, value] : node.params) {
        (void)value;
        if (schema.FindParam(name) == nullptr) {
            DiagnosticSource source;
            source.node_id = node.id;
            source.operator_id = node.operator_id;
            source.port_id = name;
            diagnostics.push_back(MakeDiagnostic(
                DiagnosticCode::UnknownParameter,
                "unknown parameter '" + name + "' for operator '" +
                    schema.id + "'",
                source));
        }
    }
    if (schema.id == "nw.curve.keyframes") {
        const auto keys = node.params.find("keys");
        if (keys != node.params.end()) {
            const CurveKeyParseResult parsed = ParseCurveKeys(keys->second.text);
            if (!parsed.ok) {
                DiagnosticSource source;
                source.node_id = node.id;
                source.operator_id = node.operator_id;
                source.port_id = "keys";
                diagnostics.push_back(MakeDiagnostic(
                    parsed.nonfinite ? DiagnosticCode::NonFiniteParameter
                                     : DiagnosticCode::InvalidParameterValue,
                    parsed.error, source));
            }
        }
    }
}

const ParamValue* FindParamValue(const NodeDefinition& node,
                                 const OperatorSchema& schema,
                                 std::string_view id) {
    const auto found = node.params.find(std::string(id.data(), id.size()));
    if (found != node.params.end()) {
        return &found->second;
    }
    const ParamSpec* spec = schema.FindParam(id);
    return spec != nullptr && spec->default_value ? &*spec->default_value
                                                  : nullptr;
}

std::optional<std::uint64_t> FormatBytesPerElement(std::string_view format) {
    if (format == "rgba32f") {
        return 16u;
    }
    if (format == "r8g8b8a8_unorm" || format == "rgba8_unorm" ||
        format == "r32_uint" || format == "r32_float") {
        return 4u;
    }
    if (format == "r16g16b16a16_float") {
        return 8u;
    }
    return std::nullopt;
}

void ValidateFilmCompositionParams(const NodeDefinition& node, const OperatorSchema& schema,
                                   std::vector<Diagnostic>& diagnostics) {
    if (schema.lowering_hook != kFilmCompositionLowering) return;
    const auto invalid = [&](const char* name, const char* message) {
        DiagnosticSource source;
        source.node_id = node.id;
        source.operator_id = node.operator_id;
        source.port_id = name;
        diagnostics.push_back(MakeDiagnostic(DiagnosticCode::InvalidParameterValue, message, source));
    };
    for (const auto& spec : schema.params) {
        const auto* value = FindParamValue(node, schema, spec.id);
        if (spec.type == ParamType::String && value && value->type == ParamType::String &&
            TrimAsciiWhitespace(value->text).empty()) {
            invalid(spec.id.c_str(), "film composition text must not be empty");
        }
    }
    if (schema.id == "nw.film.score") {
        const auto* value = FindParamValue(node, schema, "sha256");
        if (value && value->type == ParamType::String &&
            (value->text.size() != 64u ||
             !std::all_of(value->text.begin(), value->text.end(), [](char c) {
                 return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
             }))) {
            invalid("sha256", "film score SHA-256 must be 64 lowercase hexadecimal digits");
        }
    } else if (schema.id == "nw.film.clip") {
        const auto* start = FindParamValue(node, schema, "local_start");
        const auto* duration = FindParamValue(node, schema, "duration");
        if (start && duration && start->type == ParamType::Int && duration->type == ParamType::Int &&
            start->integer >= 0 && start->integer <= kMaxFilmEndpoint - 1 &&
            duration->integer >= 1 && duration->integer <= kMaxFilmEndpoint &&
            start->integer > kMaxFilmEndpoint - duration->integer) {
            invalid("duration", "film clip local endpoint exceeds the tick range");
        }
    } else if (schema.id == "nw.film.title") {
        const auto* begin = FindParamValue(node, schema, "begin");
        const auto* end = FindParamValue(node, schema, "end");
        if (begin && end && begin->type == ParamType::Int && end->type == ParamType::Int &&
            begin->integer >= end->integer) {
            invalid("end", "film title end tick must follow its begin tick");
        }
        const auto* fade_in = FindParamValue(node, schema, "fade_in");
        const auto* fade_out = FindParamValue(node, schema, "fade_out");
        if (fade_in && fade_out && fade_in->type == ParamType::Float &&
            fade_out->type == ParamType::Float && fade_in->number > fade_out->number) {
            invalid("fade_out", "film title fade-out must not precede fade-in");
        }
    }
}

void ValidateResourceBounds(const NodeDefinition& node,
                            const OperatorSchema& schema,
                            std::vector<Diagnostic>& diagnostics) {
    const ResourceDescriptor* descriptor = nullptr;
    if (schema.resource_descriptor) {
        descriptor = &*schema.resource_descriptor;
    } else {
        for (const auto& port : schema.outputs) {
            if (port.descriptor) {
                descriptor = &*port.descriptor;
                break;
            }
        }
    }
    if (descriptor == nullptr || !descriptor->bounded) {
        return;
    }

    const auto emit = [&](std::string_view port_id,
                          const std::string& message) {
        DiagnosticSource source;
        source.node_id = node.id;
        source.operator_id = node.operator_id;
        source.port_id = std::string(port_id);
        diagnostics.push_back(MakeDiagnostic(
            DiagnosticCode::BoundedResourceExceeded, message, source));
    };
    const auto int_param = [&](std::string_view id)
        -> std::optional<std::int64_t> {
        const ParamValue* value = FindParamValue(node, schema, id);
        if (value == nullptr || value->type != ParamType::Int) {
            return std::nullopt;
        }
        return value->integer;
    };
    const auto string_param = [&](std::string_view id)
        -> std::optional<std::string> {
        const ParamValue* value = FindParamValue(node, schema, id);
        if (value == nullptr) {
            return std::nullopt;
        }
        return value->text;
    };
    const auto check_bound = [&](std::string_view port_id,
                                 std::string_view label,
                                 std::int64_t actual,
                                 std::uint64_t limit) {
        if (limit != 0u &&
            (actual < 0 ||
             static_cast<std::uint64_t>(actual) > limit)) {
            emit(port_id, "node '" + node.id + "' " + std::string(label) +
                              " " + std::to_string(actual) +
                              " exceeds operator '" + node.operator_id +
                              "' resource bound " + std::to_string(limit));
            return false;
        }
        return true;
    };

    if (descriptor->kind == "texture2d" ||
        descriptor->kind == "render_target") {
        const auto width = int_param("width");
        const auto height = int_param("height");
        const auto depth = int_param("depth");
        bool dimensions_ok = true;
        if (width) {
            dimensions_ok =
                check_bound("width", "width", *width,
                            descriptor->max_width) &&
                dimensions_ok;
        }
        if (height) {
            dimensions_ok =
                check_bound("height", "height", *height,
                            descriptor->max_height) &&
                dimensions_ok;
        }
        if (depth) {
            dimensions_ok =
                check_bound("depth", "depth", *depth,
                            descriptor->max_depth) &&
                dimensions_ok;
        }
        if (!dimensions_ok || !width.has_value() ||
            !height.has_value() || descriptor->max_bytes == 0u) {
            return;
        }
        const std::string format =
            string_param("format").value_or(descriptor->format_class);
        std::optional<std::uint64_t> bytes_per_element =
            FormatBytesPerElement(format);
        if (!bytes_per_element) {
            bytes_per_element =
                FormatBytesPerElement(descriptor->format_class);
        }
        if (!bytes_per_element) {
            return;
        }
        const std::uint64_t depth_count =
            depth.has_value() && *depth > 0
                ? static_cast<std::uint64_t>(*depth)
                : 1u;
        const std::uint64_t total_bytes =
            static_cast<std::uint64_t>(*width) *
            static_cast<std::uint64_t>(*height) * depth_count *
            *bytes_per_element;
        if (total_bytes > descriptor->max_bytes) {
            emit("format",
                 "node '" + node.id + "' texture format '" + format +
                     "' at " + std::to_string(*width) + "x" +
                     std::to_string(*height) + "x" +
                     std::to_string(depth_count) + " requires " +
                     std::to_string(total_bytes) +
                     " bytes, exceeding operator '" + node.operator_id +
                     "' bound " + std::to_string(descriptor->max_bytes) +
                     " bytes");
        }
        return;
    }
    if (descriptor->kind == "buffer") {
        const auto bytes = int_param("bytes");
        if (bytes) {
            check_bound("bytes", "byte size", *bytes,
                        descriptor->max_bytes);
        }
        return;
    }
    if (descriptor->kind == "mesh") {
        const auto vertices = int_param("vertices");
        const auto indices = int_param("indices");
        if (vertices) {
            check_bound("vertices", "vertex count", *vertices,
                        descriptor->max_vertices);
        }
        if (indices) {
            check_bound("indices", "index count", *indices,
                        descriptor->max_indices);
        }
    }
}

void FillDefaultParams(GraphDocument& document,
                       const OperatorRegistry& registry) {
    for (auto& node : document.nodes) {
        const OperatorSchema* schema =
            registry.Find(node.operator_id, node.operator_version);
        if (schema == nullptr) {
            schema = registry.FindAny(node.operator_id);
        }
        if (schema == nullptr) {
            continue;
        }
        if (!node.has_declared_residency) {
            node.residency = schema->PrimaryResidency();
        }
        for (const auto& param : schema->params) {
            if (param.default_value &&
                node.params.count(param.id) == 0u) {
                node.params[param.id] = *param.default_value;
            }
        }
        for (const auto& param : schema->params) {
            const auto found = node.params.find(param.id);
            if (found != node.params.end()) {
                ApplyClamp01Normalization(param, found->second);
            }
        }
    }
}

std::string NodeSeedText(const NodeDefinition& node) {
    std::string text = std::string(ToString(node.seed.behavior));
    if (node.seed.behavior == SeedBehavior::Explicit) {
        text += ":" + std::to_string(node.seed.explicit_seed);
    } else if (node.seed.behavior == SeedBehavior::ExplicitNodeId) {
        text += ":" + node.seed.node_id;
    }
    return text;
}

std::vector<std::uint8_t> BuildCanonicalSemanticBytes(
    const GraphDocument& document,
    const std::map<std::string, std::string>& structural_hashes) {
    CanonicalWriter writer;
    writer.String("nwgraph.semantic.v1");
    writer.U64(document.schema_version);
    writer.String(document.profile.id);
    writer.String(document.profile.requirements_digest);
    EncodeCompilerSettings(writer, document.settings);
    writer.String("nw.compiler.graph.v1");
    std::vector<std::string> hashes;
    hashes.reserve(structural_hashes.size());
    for (const auto& [node_id, hash] : structural_hashes) {
        (void)node_id;
        hashes.push_back(hash);
    }
    std::sort(hashes.begin(), hashes.end());
    writer.ListHeader(static_cast<std::uint32_t>(hashes.size()));
    for (const auto& hash : hashes) {
        writer.String(hash);
    }
    return writer.Take();
}

std::string BuildCanonicalText(
    const GraphDocument& document,
    const std::map<std::string, std::string>& structural_hashes) {
    std::ostringstream out;
    out << "nwgraph " << document.schema_version << "\n";
    out << "profile " << document.profile.id << " "
        << document.profile.requirements_digest << "\n";
    if (document.settings.output_width) out << "setting nw05_output_width " << *document.settings.output_width << "\n";
    if (document.settings.output_height) out << "setting nw05_output_height " << *document.settings.output_height << "\n";
    EmitRasterSettings(out, document.settings);
    out << "setting optimization " << document.settings.optimization << "\n";
    out << "setting deterministic "
        << (document.settings.deterministic ? "true" : "false") << "\n";
    out << "setting api " << document.settings.api << "\n";
    out << "setting feature_level " << document.settings.feature_level << "\n";
    out << "setting shader_model " << document.settings.shader_model << "\n";
    out << "setting frequency_policy " << document.settings.frequency_policy
        << "\n";
    out << "setting shader_blob_policy "
        << document.settings.shader_blob_policy << "\n";
    out << "setting quantization_policy "
        << document.settings.quantization.policy << "\n";
    out << "setting quantization_bits " << document.settings.quantization.bits
        << "\n";
    out << "setting quantization_step "
        << CanonicalNumberText(document.settings.quantization.step) << "\n";

    std::vector<const NodeDefinition*> sorted;
    sorted.reserve(document.nodes.size());
    for (const auto& node : document.nodes) {
        sorted.push_back(&node);
    }
    std::sort(sorted.begin(), sorted.end(),
              [&](const NodeDefinition* a, const NodeDefinition* b) {
                  const std::string& ha = structural_hashes.at(a->id);
                  const std::string& hb = structural_hashes.at(b->id);
                  if (ha != hb) return ha < hb;
                  return a->operator_id < b->operator_id;
              });
    for (const NodeDefinition* node : sorted) {
        out << "node " << structural_hashes.at(node->id) << " "
            << node->operator_id << "@" << node->operator_version.ToString()
            << " frequency=" << ToString(node->frequency)
            << " residency=" << ToString(node->residency)
            << " seed=" << NodeSeedText(*node) << "\n";
        if (node->history) {
            out << "  history state-type " << node->history->state_type
                << " initial " << EscapeQuoted(node->history->initial_value)
                << " reset "
                << ToString(node->history->reset_policy)
                << " step-rate " << node->history->step_rate_hz << "\n";
        }
        for (const auto& [name, value] : node->params) {
            out << "  param " << name << " " << NodeParamText(*node, value)
                << "\n";
        }
        std::vector<NodeInput> inputs = node->inputs;
        std::sort(inputs.begin(), inputs.end(),
                  [](const NodeInput& a, const NodeInput& b) {
                      return a.port < b.port;
                  });
        for (const auto& input : inputs) {
            out << "  input " << input.port << " "
                << structural_hashes.at(input.source_node) << "."
                << input.source_port << "\n";
        }
    }
    return out.str();
}

} // namespace

ValidationResult ValidateGraphDocument(const GraphDocument& document,
                                       const OperatorRegistry& registry) {
    ValidationResult result;
    std::vector<Diagnostic>& diagnostics = result.diagnostics;

    if (document.schema_version != kCurrentSchemaVersion) {
        if (document.schema_version < kCurrentSchemaVersion) {
            diagnostics.push_back(MakeDiagnostic(
                DiagnosticCode::MigrationRequired,
                "graph schema version " +
                    std::to_string(document.schema_version) +
                    " requires an explicit migration to version " +
                    std::to_string(kCurrentSchemaVersion)));
        } else {
            diagnostics.push_back(MakeDiagnostic(
                DiagnosticCode::UnknownSchemaVersion,
                "unknown graph schema version " +
                    std::to_string(document.schema_version)));
        }
    }
    ValidateCapabilityIdentity(document.profile, diagnostics);
    ValidateCompilerSettings(document.settings, diagnostics);

    std::map<std::string, std::size_t> node_index;
    for (std::size_t i = 0; i < document.nodes.size(); ++i) {
        const NodeDefinition& node = document.nodes[i];
        if (node.id.empty()) {
            diagnostics.push_back(MakeDiagnostic(
                DiagnosticCode::ParseError, "node id must not be empty"));
        }
        if (node_index.count(node.id) != 0u) {
            DiagnosticSource source;
            source.node_id = node.id;
            diagnostics.push_back(MakeDiagnostic(
                DiagnosticCode::DuplicateNodeId,
                "duplicate node id '" + node.id + "'", source));
        }
        node_index[node.id] = i;
    }

    for (const auto& node : document.nodes) {
        const OperatorSchema* schema =
            registry.Find(node.operator_id, node.operator_version);
        if (schema == nullptr) {
            DiagnosticSource source;
            source.node_id = node.id;
            source.operator_id = node.operator_id;
            if (registry.FindAny(node.operator_id) != nullptr) {
                diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::UnknownOperatorVersion,
                    "unknown operator version '" + node.operator_id + "@" +
                        node.operator_version.ToString() + "'",
                    source));
            } else {
                diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::UnknownOperator,
                    "unknown operator '" + node.operator_id + "'", source));
            }
            continue;
        }
        if (!HasAuthoringImplementation(node.operator_id,
                                        node.operator_version)) {
            DiagnosticSource source;
            source.node_id = node.id;
            source.operator_id = node.operator_id;
            diagnostics.push_back(MakeDiagnostic(
                DiagnosticCode::MissingImplementation,
                "operator '" + node.operator_id + "@" +
                    node.operator_version.ToString() +
                    "' has no registered authoring implementation",
                source));
        }

        if (node.frequency == Frequency::History) {
            DiagnosticSource source;
            source.node_id = node.id;
            source.operator_id = node.operator_id;
            if (!node.history) {
                diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::HistoryNotSupported,
                    "history frequency requires an explicit History "
                    "declaration (state type, initial value, reset policy, "
                    "and fixed step rate)",
                    source));
            } else if (!schema->produces_temporal_state) {
                diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::UnsupportedFrequency,
                    "operator '" + node.operator_id +
                        "' has no History schema",
                    source));
            } else {
                const HistoryDeclaration& history = *node.history;
                if (history.state_type != "nw.particles.v1" &&
                    history.state_type != "nw.feedback.image.v1" &&
                    history.state_type != "nw.feedback.scene_image.v1") {
                    diagnostics.push_back(MakeDiagnostic(
                        DiagnosticCode::InvalidParameterValue,
                        "unknown History state type '" + history.state_type + "'",
                        source));
                } else {
                    const std::string expected =
                        node.operator_id == "nw.particles.system"
                            ? "nw.particles.v1"
                            : node.operator_id == "nw.feedback.image"
                                  ? "nw.feedback.image.v1"
                                  : node.operator_id == "nw.feedback.scene_image"
                                      ? "nw.feedback.scene_image.v1" : std::string();
                    if (expected.empty()) {
                        diagnostics.push_back(MakeDiagnostic(
                            DiagnosticCode::HistoryNotSupported,
                            "operator '" + node.operator_id +
                                "' has no History state schema",
                            source));
                    } else if (history.state_type != expected) {
                        diagnostics.push_back(MakeDiagnostic(
                            DiagnosticCode::InvalidParameterValue,
                            "History state type '" + history.state_type +
                                "' does not belong to operator '" +
                                node.operator_id + "' (expected '" + expected +
                                "')",
                            source));
                    }
                }
                if (history.initial_value.empty()) {
                    diagnostics.push_back(MakeDiagnostic(
                        DiagnosticCode::InvalidParameterValue,
                        "History declaration requires a non-empty initial value",
                        source));
                }
                if (history.step_rate_hz != 120u) {
                    diagnostics.push_back(MakeDiagnostic(
                        DiagnosticCode::InvalidParameterValue,
                        "NW-09 History requires a fixed 120 Hz step rate",
                        source));
                }
            }
        } else {
            bool allowed = false;
            for (Frequency frequency : schema->frequency_policy.allowed) {
                if (frequency == node.frequency) {
                    allowed = true;
                    break;
                }
            }
            if (!allowed) {
                DiagnosticSource source;
                source.node_id = node.id;
                source.operator_id = node.operator_id;
                diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::UnsupportedFrequency,
                    "operator '" + node.operator_id + "' does not support "
                    "frequency '" +
                        std::string(ToString(node.frequency)) + "'",
                    source));
            }
            if (node.history) {
                DiagnosticSource source;
                source.node_id = node.id;
                source.operator_id = node.operator_id;
                diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::InvalidParameterValue,
                    "a History declaration requires frequency=history",
                    source));
            }
        }

        if ((node.has_declared_residency || node.residency != Residency::Cpu) &&
            node.residency != schema->PrimaryResidency()) {
            DiagnosticSource source;
            source.node_id = node.id;
            source.operator_id = node.operator_id;
            diagnostics.push_back(MakeDiagnostic(
                DiagnosticCode::InvalidResidency,
                "node '" + node.id + "' declares residency '" +
                    std::string(ToString(node.residency)) +
                    "' but operator '" + node.operator_id +
                    "' produces residency '" +
                    std::string(ToString(schema->PrimaryResidency())) + "'",
                source));
        }

        bool seed_allowed = false;
        for (SeedBehavior behavior : schema->allowed_seed_behaviors) {
            if (behavior == node.seed.behavior) {
                seed_allowed = true;
                break;
            }
        }
        if (!seed_allowed) {
            DiagnosticSource source;
            source.node_id = node.id;
            source.operator_id = node.operator_id;
            diagnostics.push_back(MakeDiagnostic(
                DiagnosticCode::UnsupportedSeedBehavior,
                "operator '" + node.operator_id +
                    "' does not support seed behavior '" +
                    std::string(ToString(node.seed.behavior)) + "'",
                source));
        }
        if (node.seed.behavior == SeedBehavior::Explicit &&
            !node.seed.has_explicit_seed) {
            DiagnosticSource source;
            source.node_id = node.id;
            source.operator_id = node.operator_id;
            diagnostics.push_back(MakeDiagnostic(
                DiagnosticCode::MissingExplicitSeed,
                "node '" + node.id +
                    "' declares an explicit seed without a value",
                source));
        }
        if (node.seed.behavior == SeedBehavior::ExplicitNodeId) {
            DiagnosticSource source;
            source.node_id = node.id;
            source.operator_id = node.operator_id;
            if (node.seed.node_id.empty() ||
                node_index.count(node.seed.node_id) == 0u) {
                diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::InvalidSeedSource,
                    "node '" + node.id +
                        "' seeds from unknown node id '" + node.seed.node_id +
                        "'",
                    source));
            }
        }
        if (node.seed.behavior == SeedBehavior::DerivedFromUpstream &&
            node.inputs.empty()) {
            DiagnosticSource source;
            source.node_id = node.id;
            source.operator_id = node.operator_id;
            diagnostics.push_back(MakeDiagnostic(
                DiagnosticCode::InvalidSeedSource,
                "node '" + node.id +
                    "' requests upstream-derived seed without inputs",
                source));
        }

        ValidateParams(node, *schema, diagnostics);
        ValidateFilmCompositionParams(node, *schema, diagnostics);
        ValidateResourceBounds(node, *schema, diagnostics);

        std::set<std::string> seen_input_ports;
        std::set<std::string> raster_light_bindings;
        const bool two_point_raster = node.operator_id == "nw.render.raster_passes" &&
            (node.operator_version == SemanticVersion{6, 0, 0} || node.operator_version == SemanticVersion{7, 0, 0});
        const bool two_directional_raster = node.operator_id == "nw.render.raster_passes" &&
            node.operator_version == SemanticVersion{8, 0, 0};
        const bool ordered_light_raster = node.operator_id == "nw.render.raster_passes" &&
            node.operator_version == SemanticVersion{9, 0, 0};
        const bool source_scene_raster = node.operator_id == "nw.render.raster_passes" &&
            node.operator_version == SemanticVersion{10, 0, 0};
        const bool hierarchy_scene_raster = node.operator_id == "nw.render.raster_passes" &&
            node.operator_version == SemanticVersion{11, 0, 0};
        const std::string two_point_raster_label = node.operator_version == SemanticVersion{7, 0, 0}
            ? "raster v7" : "raster v6";
        for (const auto& input : node.inputs) {
            DiagnosticSource source;
            source.node_id = node.id;
            source.operator_id = node.operator_id;
            source.port_id = input.port;
            source.source_node_id = input.source_node;
            source.source_port_id = input.source_port;

            const PortSpec* input_port = schema->FindInput(input.port);
            if (input_port == nullptr) {
                if (node.frequency == Frequency::History &&
                    input.port == "previous") {
                    diagnostics.push_back(MakeDiagnostic(
                        DiagnosticCode::OrdinaryCycle,
                        "History previous-tick state is an external scheduler "
                        "input and must not be authored as an ordinary graph edge",
                        source));
                    continue;
                }
                diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::UnknownInputPort,
                    "operator '" + node.operator_id + "' has no input port '" +
                        input.port + "'",
                    source));
                continue;
            }
            if (!seen_input_ports.insert(input.port).second) {
                diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::DuplicateInputPort,
                    "input port '" + input.port +
                        "' is connected more than once on node '" + node.id +
                        "'",
                    source));
            }
            const auto source_it = node_index.find(input.source_node);
            if (source_it == node_index.end()) {
                diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::UnknownInputNode,
                    "node '" + node.id + "' port '" + input.port +
                        "' references unknown source node '" +
                        input.source_node + "'",
                    source));
                continue;
            }
            const NodeDefinition& source_node =
                document.nodes[source_it->second];
            const bool source_repeat = source_node.operator_id == "nw.scene.repeated_affine" &&
                source_node.operator_version == SemanticVersion{2, 0, 0};
            const bool bank_port = node.operator_id == "nw.scene.affine" &&
                (node.operator_version == SemanticVersion{5, 0, 0} ||
                 node.operator_version == SemanticVersion{6, 0, 0} ||
                 node.operator_version == SemanticVersion{7, 0, 0}) && input.port == "bank";
            if (source_repeat != bank_port) {
                diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
                    "repeated affine v2 requires the generated draw's affine bank port", source));
                continue;
            }
            if (source_node.operator_id == "nw.camera.tracked" && input.port == "camera" &&
                ((ordered_light_raster && source_node.operator_version != SemanticVersion{2, 0, 0}) ||
                 (!ordered_light_raster && source_node.operator_version == SemanticVersion{2, 0, 0}))) {
                diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
                    "tracked look-at camera v2 requires the grouped raster v9 camera port", source));
                continue;
            }
            const bool source_camera = source_node.operator_id == "nw.camera.tracked" &&
                source_node.operator_version == SemanticVersion{3, 0, 0};
            if (source_camera != (source_scene_raster && input.port == "camera")) {
                diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
                    "source Euler camera v3 requires the raster v10 camera port", source));
                continue;
            }
            const bool hierarchy_camera = source_node.operator_id == "nw.camera.tracked" &&
                source_node.operator_version == SemanticVersion{4, 0, 0};
            if (hierarchy_camera != (hierarchy_scene_raster && input.port == "camera")) {
                diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
                    "source TCB camera v4 requires the raster v11 camera port", source));
                continue;
            }
            const bool hierarchy_parent = node.operator_id == "nw.scene.affine" &&
                node.operator_version == SemanticVersion{7, 0, 0} && input.port == "parent";
            const bool hierarchy_affine = source_node.operator_id == "nw.scene.affine" &&
                source_node.operator_version == SemanticVersion{7, 0, 0};
            if ((hierarchy_parent && !hierarchy_affine) || (hierarchy_affine && !hierarchy_parent &&
                !(node.operator_id == "nw.residency.generate_instances" && node.operator_version == SemanticVersion{1, 0, 0} && input.port == "scene"))) {
                diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
                    "affine v7 requires its typed parent or ordinary instance residency consumer", source));
                continue;
            }
            // The new sampled producer is owned only by the explicit RDL4
            // consumer. Logical texture/mesh types do not confer compatibility.
            bool sampled_pair = true;
            if (node.operator_id == "nw.texture.render_once" &&
                node.operator_version == SemanticVersion{3, 0, 0}) {
                const auto expected = input.port == "mesh" ? "nw.mesh.assembly" : "nw.texture.channels15";
                sampled_pair = source_node.operator_id == expected &&
                    source_node.operator_version == SemanticVersion{2, 0, 0} && input.source_port == "out";
            }
            if (node.operator_id == "nw.render.retained_passes" &&
                (node.operator_version == SemanticVersion{4, 0, 0} || node.operator_version == SemanticVersion{9, 0, 0})) {
                const bool texture = input.port == "texture" || input.port == "texture_aux";
                sampled_pair = source_node.operator_id == (texture ? "nw.texture.render_once" : "nw.mesh.fragments") &&
                    (source_node.operator_version == SemanticVersion{2, 0, 0} ||
                     (texture && source_node.operator_version == SemanticVersion{3, 0, 0})) && input.source_port == "out";
            }
            if (node.operator_id == "nw.render.retained_passes" &&
                node.operator_version == SemanticVersion{8, 0, 0}) {
                const bool texture = input.port == "texture" || input.port == "texture_aux";
                if (source_node.operator_id != (texture ? "nw.texture.render_once" : "nw.mesh.fragments") ||
                    source_node.operator_version != SemanticVersion{2, 0, 0} || input.source_port != "out") {
                    diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
                        "input '" + node.id + "." + input.port + "' violates the retained recipe producer/version contract", source));
                    continue;
                }
            }
            if (source_node.operator_id == "nw.texture.render_once" &&
                source_node.operator_version == SemanticVersion{3, 0, 0}) {
                sampled_pair = sampled_pair && node.operator_id == "nw.render.retained_passes" &&
                    (node.operator_version == SemanticVersion{4, 0, 0} || node.operator_version == SemanticVersion{9, 0, 0}) &&
                    (input.port == "texture" || input.port == "texture_aux");
            }
            if (!sampled_pair) {
                diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
                    "input '" + node.id + "." + input.port + "' violates the sampled retained producer/version contract", source));
                continue;
            }
            // RDL3 has a versioned producer contract in addition to the
            // logical mesh/image types shared by the older retained paths.
            if (node.operator_id == "nw.render.retained_passes" &&
                node.operator_version == SemanticVersion{3, 0, 0}) {
                const std::string expected_operator = input.port == "mesh"
                    ? "nw.mesh.assembly" : "nw.texture.channels15";
                const bool ramp = input.port == "texture" &&
                    source_node.operator_id == "nw.texture.ramp15" &&
                    source_node.operator_version == SemanticVersion{1, 0, 0} && input.source_port == "out";
                const bool filter = input.port == "texture" && input.source_port == "out" &&
                    (IsWork15Filter(source_node.operator_id) || source_node.operator_id == "nw.texture.add15") &&
                    source_node.operator_version == SemanticVersion{1, 0, 0};
                if (!ramp && !filter && (source_node.operator_id != expected_operator ||
                                         source_node.operator_version != SemanticVersion{2, 0, 0})) {
                    diagnostics.push_back(MakeDiagnostic(
                        DiagnosticCode::PortTypeMismatch,
                        "input '" + node.id + "." + input.port +
                            "' requires " + expected_operator + "@2.0.0",
                        source));
                    continue;
                }
            }
            // Neither affine@2 nor assembly@3 may widen earlier graph contracts.
            const bool surfaces = node.operator_id == "nw.render.retained_passes" &&
                node.operator_version == SemanticVersion{10, 0, 0};
            const bool deformed = node.operator_id == "nw.render.retained_passes" &&
                node.operator_version == SemanticVersion{11, 0, 0};
            const bool shell_source=node.operator_id=="nw.render.retained_passes" && (node.operator_version==SemanticVersion{14,0,0} || node.operator_version==SemanticVersion{15,0,0});
            const bool source_aperture = shell_source || (node.operator_id == "nw.render.retained_passes" &&
                node.operator_version == SemanticVersion{13, 0, 0});
            const bool composition = source_aperture || (node.operator_id == "nw.render.retained_passes" &&
                node.operator_version == SemanticVersion{12, 0, 0});
            const bool model_port = input.port.size() == 7u && input.port.starts_with("model_") &&
                input.port[6] >= '0' && input.port[6] <= '7';
            const bool paired = surfaces || deformed || (node.operator_id == "nw.render.retained_passes" &&
                node.operator_version == SemanticVersion{7, 0, 0});
            const bool affine_renderer = composition || paired || (node.operator_id == "nw.render.retained_passes" &&
                (node.operator_version == SemanticVersion{5, 0, 0} ||
                 node.operator_version == SemanticVersion{6, 0, 0}));
            bool motion_pair = true;
            const bool procedural = node.operator_id == "nw.render.retained_passes" &&
                node.operator_version == SemanticVersion{16, 0, 0};
            if (procedural) {
                const bool geometry = input.port.starts_with("geometry_");
                const bool shell = source_node.operator_id == "nw.mesh.subdivided_shell";
                motion_pair = input.source_port == "out" && (geometry
                    ? (shell ? source_node.operator_version == SemanticVersion{1, 0, 0}
                        : source_node.operator_id == "nw.mesh.assembly" &&
                          source_node.operator_version == SemanticVersion{6, 0, 0})
                    : input.port.starts_with("image_") && source_node.operator_id == "nw.texture.channels15" &&
                      (source_node.operator_version == SemanticVersion{3, 0, 0} ||
                       source_node.operator_version == SemanticVersion{4, 0, 0}));
            } else if (composition) {
                const bool geometry = input.port.starts_with("geometry_");
                const bool image = input.port.starts_with("image_");
                motion_pair = source_node.operator_id == (geometry ? "nw.mesh.assembly" :
                    image ? "nw.texture.channels15" : "nw.scene.affine") && input.source_port == "out" &&
                    (geometry ? source_node.operator_version == SemanticVersion{3, 0, 0} ||
                                source_node.operator_version == SemanticVersion{5, 0, 0} :
                                (source_node.operator_version == SemanticVersion{2, 0, 0} ||
                                 (source_aperture && model_port && source_node.operator_version == SemanticVersion{4, 0, 0})));
                if(shell_source && geometry && source_node.operator_id=="nw.mesh.subdivided_shell")
                    motion_pair=source_node.operator_version==SemanticVersion{1,0,0} && input.source_port=="out";
                if(shell_source && image && source_node.operator_id=="nw.texture.channels15" &&
                   source_node.operator_version==SemanticVersion{3,0,0})motion_pair=input.source_port=="out";
            } else if (affine_renderer) {
                const bool mesh = input.port == "mesh" || (paired && input.port == "mesh_aux");
                const bool prototype = surfaces && (input.port == "body" || input.port == "shell");
                const bool texture = input.port == "texture" || (paired && input.port == "texture_aux") ||
                    (surfaces && (input.port == "texture_add" || input.port == "texture_add_aux"));
                const auto expected = texture ? "nw.texture.channels15" : mesh || prototype ? "nw.mesh.assembly" : "nw.scene.affine";
                const auto version = prototype ? SemanticVersion{4, 0, 0} : paired && mesh ?
                    SemanticVersion{deformed ? 5u : 3u, 0, 0} : SemanticVersion{2, 0, 0};
                motion_pair = source_node.operator_id == expected &&
                    source_node.operator_version == version && input.source_port == "out";
            }
            if (source_node.operator_id == "nw.scene.affine" &&
                source_node.operator_version == SemanticVersion{2, 0, 0}) {
                motion_pair = motion_pair && affine_renderer && (input.port == "model_transform" ||
                    input.port == "scene_translation" || (paired && input.port == "model_transform_aux") ||
                    ((surfaces || composition) && model_port));
            }
            if (source_node.operator_id == "nw.scene.affine" &&
                source_node.operator_version == SemanticVersion{4, 0, 0}) {
                motion_pair = motion_pair && source_aperture && model_port;
            }
            if (source_node.operator_id == "nw.mesh.assembly" &&
                source_node.operator_version == SemanticVersion{3, 0, 0}) {
                motion_pair = motion_pair && (paired || composition);
            }
            if (source_node.operator_id == "nw.mesh.assembly" &&
                source_node.operator_version == SemanticVersion{4, 0, 0}) {
                motion_pair = motion_pair && surfaces && (input.port == "body" || input.port == "shell");
            }
            if (source_node.operator_id == "nw.mesh.assembly" &&
                source_node.operator_version == SemanticVersion{5, 0, 0}) {
                motion_pair = motion_pair && ((deformed && (input.port == "mesh" || input.port == "mesh_aux")) ||
                    (composition && input.port.starts_with("geometry_")));
            }
            if(source_node.operator_id=="nw.mesh.subdivided_shell" ||
               (source_node.operator_id=="nw.texture.channels15" && source_node.operator_version==SemanticVersion{3,0,0}))
                motion_pair=motion_pair && (shell_source || procedural) && input.port.starts_with(
                    source_node.operator_id=="nw.mesh.subdivided_shell"?"geometry_":"image_");
            if ((source_node.operator_id == "nw.mesh.assembly" && source_node.operator_version == SemanticVersion{6, 0, 0}) ||
                (source_node.operator_id == "nw.texture.channels15" && source_node.operator_version == SemanticVersion{4, 0, 0}))
                motion_pair = motion_pair && procedural;
            if (!motion_pair) {
                diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
                    "input '" + node.id + "." + input.port + "' violates the retained producer/version contract", source));
                continue;
            }
            const OperatorSchema* source_schema = registry.Find(
                source_node.operator_id, source_node.operator_version);
            if (source_schema == nullptr) {
                source_schema = registry.FindAny(source_node.operator_id);
            }
            if (source_schema == nullptr) {
                continue;
            }
            const PortSpec* output_port =
                source_schema->FindOutput(input.source_port);
            if (output_port == nullptr) {
                Diagnostic diagnostic = MakeDiagnostic(
                    DiagnosticCode::UnknownOutputPort,
                    "source node '" + input.source_node +
                        "' has no output port '" + input.source_port + "'",
                    source);
                diagnostic.dependency_path = {
                    input.source_node + "." + input.source_port + " -> " +
                    node.id + "." + input.port};
                diagnostics.push_back(std::move(diagnostic));
                continue;
            }
            if (input_port->type != output_port->type) {
                Diagnostic diagnostic = MakeDiagnostic(
                    DiagnosticCode::PortTypeMismatch,
                    "input '" + node.id + "." + input.port + "' expects " +
                        std::string(ToString(input_port->type)) +
                        " but source '" + input.source_node + "." +
                        input.source_port + "' provides " +
                        std::string(ToString(output_port->type)),
                    source);
                diagnostic.dependency_path = {
                    input.source_node + "." + input.source_port + " -> " +
                    node.id + "." + input.port};
                diagnostics.push_back(std::move(diagnostic));
                continue;
            }
            // Light is the shared value category, but the two directional
            // versions have distinct consumers. Do not silently drop v2
            // ambient/amplitude through the old instanced renderer, or treat
            // its generic v1 value as a raster directional source.
            if (input_port->type == LogicalType::Light) {
                const bool point_v1 = source_node.operator_id == "nw.light.point" &&
                    source_node.operator_version == SemanticVersion{1, 0, 0};
                const bool directional_v2 = source_node.operator_id == "nw.light.directional" &&
                    source_node.operator_version == SemanticVersion{2, 0, 0};
                const bool point_v2 = source_node.operator_id == "nw.light.point" &&
                    source_node.operator_version == SemanticVersion{2, 0, 0};
                const bool point_v3 = source_node.operator_id == "nw.light.point" &&
                    source_node.operator_version == SemanticVersion{3, 0, 0};
                const bool directional_v3 = source_node.operator_id == "nw.light.directional" &&
                    source_node.operator_version == SemanticVersion{3, 0, 0};
                const bool directional_v4 = source_node.operator_id == "nw.light.directional" &&
                    source_node.operator_version == SemanticVersion{4, 0, 0};
                const bool grouped_raster = node.operator_id == "nw.render.raster_passes" &&
                    (node.operator_version == SemanticVersion{4, 0, 0} ||
                     node.operator_version == SemanticVersion{5, 0, 0});
                const bool raster_mixed = node.operator_id == "nw.render.raster_passes" &&
                    (node.operator_version == SemanticVersion{2, 0, 0} ||
                     node.operator_version == SemanticVersion{3, 0, 0} || grouped_raster);
                const std::string raster_label = node.operator_version == SemanticVersion{5, 0, 0} ? "raster v5" :
                    grouped_raster ? "raster v4" :
                    node.operator_version == SemanticVersion{3, 0, 0} ? "raster v3" : "raster v2";
                const bool raster_port = node.operator_id == "nw.render.raster_passes" &&
                    (input.port == "light" || input.port == "light_aux" ||
                     (ordered_light_raster && input.port == "light_extra") ||
                     (hierarchy_scene_raster && input.port.starts_with("light_")));
                std::string light_error;
                if (raster_port) {
                    if (hierarchy_scene_raster) {
                        if (!(directional_v4 || point_v3) || !raster_light_bindings.insert(source_node.id).second)
                            light_error = "raster v11 requires distinct directional v4 or point v3 producers";
                    } else if (source_scene_raster) {
                        if (!directional_v4 || !raster_light_bindings.insert(source_node.id).second)
                            light_error = "raster v10 requires distinct directional v4 producers";
                    } else if (ordered_light_raster) {
                        if (!(point_v2 || directional_v3)) {
                            light_error = "raster v9 requires point@2.0.0 or directional@3.0.0";
                        } else if (!raster_light_bindings.insert(source_node.id).second) {
                            light_error = "raster v9 requires distinct light producers";
                        }
                    } else if (two_directional_raster) {
                        if (!directional_v3) {
                            light_error = "raster v8 requires a directional@3.0.0 producer";
                        } else if (!raster_light_bindings.insert(source_node.id).second) {
                            light_error = "raster v8 requires distinct directional producers";
                        }
                    } else if (two_point_raster) {
                        if (!point_v2) {
                            light_error = two_point_raster_label + " requires a point@2.0.0 producer";
                        } else if (!raster_light_bindings.insert(source_node.id).second) {
                            light_error = two_point_raster_label + " requires distinct point producers";
                        }
                    } else if (!(point_v1 || (raster_mixed && directional_v2) ||
                          (grouped_raster && (point_v2 || directional_v3)))) {
                        light_error = grouped_raster ? raster_label + " light port requires point v1/v2 or directional v2/v3" : raster_mixed
                            ? raster_label + " light ports require point@1.0.0 or directional@2.0.0"
                            : "raster v1 light port requires point@1.0.0";
                    } else if (!raster_light_bindings.insert(source_node.operator_id).second) {
                        light_error = raster_label + " light ports require complementary point and directional classes";
                    }
                } else if (directional_v4 || point_v3) {
                    light_error = "source masked light requires its versioned raster light port";
                } else if (point_v2 || directional_v3) {
                    light_error = "specular raster light requires a raster_passes@4.0.0 light port";
                } else if (directional_v2) {
                    light_error = "directional@2.0.0 requires a raster_passes@2.0.0 light port or a raster_passes@3.0.0 light port";
                }
                if (!light_error.empty()) {
                    Diagnostic diagnostic = MakeDiagnostic(
                        DiagnosticCode::PortTypeMismatch, light_error, source);
                    diagnostic.dependency_path = {
                        input.source_node + "." + input.source_port + " -> " +
                        node.id + "." + input.port};
                    diagnostics.push_back(std::move(diagnostic));
                    continue;
                }
            }
            if ((input_port->type == LogicalType::Vector ||
                 input_port->type == LogicalType::Matrix) &&
                input_port->dimension != output_port->dimension) {
                Diagnostic diagnostic = MakeDiagnostic(
                    DiagnosticCode::PortDimensionMismatch,
                    "input '" + node.id + "." + input.port + "' expects " +
                        std::to_string(input_port->dimension) +
                        " components but source '" + input.source_node + "." +
                        input.source_port + "' provides " +
                        std::to_string(output_port->dimension),
                    source);
                diagnostic.dependency_path = {
                    input.source_node + "." + input.source_port + " -> " +
                    node.id + "." + input.port};
                diagnostics.push_back(std::move(diagnostic));
                continue;
            }
            if (input_port->residency != output_port->residency) {
                Diagnostic diagnostic;
                if (output_port->residency == Residency::Gpu &&
                    input_port->residency == Residency::Cpu) {
                    diagnostic = MakeDiagnostic(
                        DiagnosticCode::ImplicitReadback,
                        "input '" + node.id + "." + input.port +
                            "' requires CPU residency but source '" +
                            input.source_node + "." + input.source_port +
                            "' is GPU-resident; insert an explicit readback",
                        source);
                } else if (output_port->residency != Residency::Gpu &&
                           input_port->residency == Residency::Gpu) {
                    diagnostic = MakeDiagnostic(
                        DiagnosticCode::ImplicitUpload,
                        "input '" + node.id + "." + input.port +
                            "' requires GPU residency but source '" +
                            input.source_node + "." + input.source_port +
                            "' is not GPU-resident; insert an explicit "
                            "conversion",
                        source);
                } else {
                    diagnostic = MakeDiagnostic(
                        DiagnosticCode::InvalidResidency,
                        "input '" + node.id + "." + input.port +
                            "' residency '" +
                            std::string(ToString(input_port->residency)) +
                            "' is incompatible with source '" +
                            input.source_node + "." + input.source_port +
                            "' residency '" +
                            std::string(ToString(output_port->residency)) +
                            "'",
                        source);
                }
                diagnostic.dependency_path = {
                    input.source_node + "." + input.source_port + " -> " +
                    node.id + "." + input.port};
                diagnostics.push_back(std::move(diagnostic));
            }
            const bool sampled_film_frame =
                node.operator_id == "nw.feedback.scene_image" &&
                source_node.operator_id == "nw.render.film_frame" &&
                node.frequency == Frequency::History &&
                source_node.frequency == Frequency::Frame;
            if (FrequencyRank(source_node.frequency) >
                    FrequencyRank(node.frequency) && !sampled_film_frame) {
                Diagnostic diagnostic = MakeDiagnostic(
                    DiagnosticCode::FrequencyTransition,
                    "node '" + node.id + "' runs at frequency '" +
                        std::string(ToString(node.frequency)) +
                        "' but consumes '" + input.source_node + "." +
                        input.source_port + "' produced at faster frequency '" +
                        std::string(ToString(source_node.frequency)) + "'",
                    source);
                diagnostic.dependency_path = {
                    input.source_node + "." + input.source_port + " -> " +
                    node.id + "." + input.port};
                diagnostics.push_back(std::move(diagnostic));
            }
        }
        if (ordered_light_raster && seen_input_ports.contains("light_extra") &&
            !seen_input_ports.contains("light_aux")) {
            DiagnosticSource source;
            source.node_id = node.id;
            source.operator_id = node.operator_id;
            source.port_id = "light_extra";
            diagnostics.push_back(MakeDiagnostic(DiagnosticCode::MissingInputPort,
                "raster v9 ordered lights require contiguous inputs", source));
        }
        if (ordered_light_raster ||
            ((two_point_raster || two_directional_raster) && raster_light_bindings.size() == 2u)) {
            for (const auto& light : document.nodes) {
                if ((light.operator_id == "nw.light.point" || light.operator_id == "nw.light.directional") &&
                    raster_light_bindings.count(light.id) == 0u) {
                    DiagnosticSource source;
                    source.node_id = light.id;
                    source.operator_id = light.operator_id;
                    diagnostics.push_back(MakeDiagnostic(
                        DiagnosticCode::PortTypeMismatch,
                        (ordered_light_raster ? "raster v9" :
                         two_directional_raster ? "raster v8" : two_point_raster_label) +
                            " contains an unowned light producer", source));
                }
            }
        }
        for (const auto& port : schema->inputs) {
            if (ordered_light_raster && (port.id == "light_extra" || port.id == "scene_extra")) continue;
            if (hierarchy_scene_raster && port.id != "camera" && !port.id.ends_with("_0")) continue;
            if (schema->id == "nw.scene.affine" && (schema->version == SemanticVersion{5, 0, 0} ||
                schema->version == SemanticVersion{6, 0, 0} || schema->version == SemanticVersion{7, 0, 0}) &&
                port.id == "bank") continue;
            if (schema->id == "nw.scene.affine" && schema->version == SemanticVersion{7, 0, 0} && port.id == "parent") continue;
            if (schema->id == "nw.render.retained_passes" &&
                (schema->version == SemanticVersion{12, 0, 0} || schema->version == SemanticVersion{13, 0, 0} || schema->version == SemanticVersion{14, 0, 0} || schema->version == SemanticVersion{15, 0, 0}) &&
                port.id != "geometry_0" && port.id != "image_0" && port.id != "model_0") continue;
            if (schema->id == "nw.render.retained_passes" && schema->version == SemanticVersion{16, 0, 0} &&
                port.id != "geometry_0" && port.id != "image_0") continue;
            // Legacy authored films can opt in to a distinct coda. The score endpoint
            // alone is sufficient for a normal full-length film.
            if (schema->id == "nw.film.compose" && port.id == "coda") continue;
            if (schema->id == "nw.material.raster_pass" && port.id == "previous") continue;
            if (schema->id == "nw.render.raster_passes" &&
                schema->version != SemanticVersion{1, 0, 0} && schema->version != SemanticVersion{6, 0, 0} &&
                schema->version != SemanticVersion{7, 0, 0} && schema->version != SemanticVersion{8, 0, 0} &&
                schema->version != SemanticVersion{10, 0, 0} &&
                port.id == "light_aux") continue;
            if (schema->id == "nw.render.retained_passes" &&
                schema->version != SemanticVersion{7, 0, 0} && schema->version != SemanticVersion{10, 0, 0} &&
                schema->version != SemanticVersion{11, 0, 0} &&
                (port.id == "texture_aux" || port.id == "mesh_aux")) continue;
            if (schema->id == "nw.render.retained_passes" &&
                (schema->version == SemanticVersion{5, 0, 0} || schema->version == SemanticVersion{6, 0, 0} ||
                 schema->version == SemanticVersion{7, 0, 0} || schema->version == SemanticVersion{10, 0, 0} ||
                 schema->version == SemanticVersion{11, 0, 0}) &&
                port.id == "scene_translation") continue;
            if (schema->id == "nw.render.retained_passes" && schema->version == SemanticVersion{10, 0, 0} &&
                port.id.size() == 7u && port.id.starts_with("model_") && port.id[6] >= '0' && port.id[6] <= '7') continue;
            if (seen_input_ports.count(port.id) != 0u) {
                continue;
            }
            DiagnosticSource source;
            source.node_id = node.id;
            source.operator_id = node.operator_id;
            source.port_id = port.id;
            diagnostics.push_back(MakeDiagnostic(
                DiagnosticCode::MissingInputPort,
                "node '" + node.id + "' is missing a connection for input "
                "port '" + port.id + "'",
                source));
        }
    }

    // The cage is an immutable IA source only for the indexed raster primary.
    // The ordinary procedural compiler validates the nested recipe.
    auto mesh_input = [&](const NodeDefinition* consumer, std::string_view port) -> const NodeDefinition* {
        if (consumer) for (const auto& edge : consumer->inputs) if (edge.port == port && edge.source_port == "out") {
            const auto found = node_index.find(edge.source_node);
            if (found != node_index.end()) return &document.nodes[found->second];
        }
        return nullptr;
    };
    for (const auto& node : document.nodes) {
        const bool generated = node.operator_id == "nw.render.raster_passes" &&
            node.operator_version == SemanticVersion{9, 0, 0} && mesh_input(&node, "scene_extra");
        const bool source_scene = node.operator_id == "nw.render.raster_passes" &&
            node.operator_version == SemanticVersion{10, 0, 0};
        const bool hierarchy_scene = node.operator_id == "nw.render.raster_passes" &&
            node.operator_version == SemanticVersion{11, 0, 0};
        const bool indexed_raster = node.operator_id == "nw.render.raster_passes" &&
            (node.operator_version == SemanticVersion{5, 0, 0} || node.operator_version == SemanticVersion{6, 0, 0} ||
             node.operator_version == SemanticVersion{7, 0, 0} || node.operator_version == SemanticVersion{8, 0, 0} ||
             (node.operator_version == SemanticVersion{9, 0, 0} && !generated));
        auto is = [](const NodeDefinition* value, std::string_view id) {
            return value && value->operator_id == id && value->operator_version == SemanticVersion{1, 0, 0};
        };
        auto is_cage_recipe = [&](const NodeDefinition* value) {
            return is(value, "nw.mesh.indexed_cage") ||
                (value && value->operator_id == "nw.mesh.indexed_cage" &&
                 (value->operator_version == SemanticVersion{2, 0, 0} || value->operator_version == SemanticVersion{3, 0, 0}));
        };
        bool valid = true;
        if (generated) {
            const auto versioned = [](const NodeDefinition* value, std::string_view id, std::uint32_t version) {
                return value && value->operator_id == id && value->operator_version == SemanticVersion{version, 0, 0};
            };
            const auto camera = mesh_input(&node, "camera");
            valid = versioned(camera, "nw.camera.tracked", 2);
            for (const auto port : {"mesh", "mesh_aux"}) {
                const auto bridge = mesh_input(&node, port);
                const auto subdivide = mesh_input(bridge, "mesh");
                valid &= is(bridge, "nw.residency.generate_mesh") &&
                    versioned(subdivide, "nw.mesh.subdivide", 2) &&
                    versioned(mesh_input(subdivide, "mesh"), "nw.mesh.box", 2);
            }
            const NodeDefinition* shared_bank = nullptr;
            for (const auto port : {"scene", "scene_extra", "scene_aux"}) {
                const auto bridge = mesh_input(&node, port);
                const auto transform = mesh_input(bridge, "scene");
                const auto bank = mesh_input(transform, "bank");
                valid &= is(bridge, "nw.residency.generate_instances") &&
                    versioned(transform, "nw.scene.affine", 5);
                if (std::string_view(port) == "scene_aux") {
                    valid &= bank == nullptr;
                } else {
                    valid &= versioned(bank, "nw.scene.repeated_affine", 2);
                    if (shared_bank) valid &= shared_bank == bank;
                    shared_bank = bank;
                }
            }
        } else if (indexed_raster) {
            const auto primary = mesh_input(&node, "mesh");
            const auto room = mesh_input(&node, "mesh_aux");
            const auto smooth = mesh_input(room, "mesh");
            valid = is(primary, "nw.residency.generate_mesh") &&
                is_cage_recipe(mesh_input(primary, "mesh")) &&
                mesh_input(primary, "mesh")->operator_version != SemanticVersion{3, 0, 0} &&
                is(room, "nw.residency.generate_mesh") && is(smooth, "nw.mesh.subdivide") &&
                is(mesh_input(smooth, "mesh"), "nw.mesh.box");
        }
        for (const auto& input : node.inputs) {
            const auto upstream = mesh_input(&node, input.port);
            if (is_cage_recipe(upstream)) {
                valid &= is(&node, "nw.residency.generate_mesh") && input.port == "mesh";
            } else if (is(upstream, "nw.residency.generate_mesh") &&
                       is_cage_recipe(mesh_input(upstream, "mesh"))) {
                valid &= (indexed_raster && input.port == "mesh") ||
                    (source_scene && (input.port == "mesh_cage" || input.port == "mesh_cage_aux") &&
                     mesh_input(upstream,"mesh")->operator_version == SemanticVersion{2, 0, 0}) ||
                    (hierarchy_scene && input.port.starts_with("mesh_"));
            }
        }
        if (hierarchy_scene) {
            std::set<std::string> owned{node.id};
            auto versioned = [](const NodeDefinition* value, std::string_view id, std::uint32_t version) {
                return value && value->operator_id == id && value->operator_version == SemanticVersion{version, 0, 0};
            };
            auto claim = [&](const NodeDefinition* value) {if(value)owned.insert(value->id);else valid=false;};
            auto dense = [&](std::string_view prefix, std::uint32_t maximum) {
                std::uint32_t count=0u;
                for(const auto& edge:node.inputs)if(edge.port.starts_with(prefix))++count;
                if(count<1u||count>maximum)valid=false;
                for(std::uint32_t i=0u;i<count;++i)if(!mesh_input(&node,std::string(prefix)+std::to_string(i)))valid=false;
                return count;
            };
            const auto meshes=dense("mesh_",4u), materials=dense("material_",4u);
            const auto groups=dense("scene_",8u), lights=dense("light_",4u);
            valid &= meshes==materials;
            const auto camera=mesh_input(&node,"camera");claim(camera);
            valid &= versioned(camera,"nw.camera.tracked",4u);
            for(std::uint32_t i=0u;i<meshes;++i){
                const auto bridge=mesh_input(&node,"mesh_"+std::to_string(i));claim(bridge);
                const auto recipe=mesh_input(bridge,"mesh");claim(recipe);
                valid &= is(bridge,"nw.residency.generate_mesh") &&
                    (versioned(recipe,"nw.mesh.indexed_cage",2u)||versioned(recipe,"nw.mesh.indexed_cage",3u));
            }
            for(std::uint32_t i=0u;i<materials;++i){
                auto material=mesh_input(&node,"material_"+std::to_string(i));
                std::set<std::string> chain;
                while(material){
                    claim(material);
                    if(!chain.insert(material->id).second||chain.size()>2u){valid=false;break;}
                    valid &= versioned(material,"nw.material.raster_pass",3u);
                    const auto bridge=mesh_input(material,"texture");claim(bridge);
                    const auto image=mesh_input(bridge,"texture");claim(image);
                    valid &= is(bridge,"nw.residency.generate_texture") && image && image->operator_id=="nw.texture.layered" &&
                        image->operator_version.minor==0u && image->operator_version.patch==0u &&
                        image->operator_version.major>=1u && image->operator_version.major<=4u;
                    material=mesh_input(material,"previous");
                }
                valid &= !chain.empty();
            }
            std::set<std::string> affine_nodes;
            for(std::uint32_t i=0u;i<groups;++i){
                const auto bridge=mesh_input(&node,"scene_"+std::to_string(i));claim(bridge);
                valid &= is(bridge,"nw.residency.generate_instances");
                auto transform=mesh_input(bridge,"scene");
                std::set<std::string> path;
                while(transform){
                    claim(transform);affine_nodes.insert(transform->id);
                    if(!path.insert(transform->id).second||path.size()>4u){valid=false;break;}
                    valid &= versioned(transform,"nw.scene.affine",7u);
                    if(const auto bank=mesh_input(transform,"bank")){
                        claim(bank);valid &= path.size()==1u && versioned(bank,"nw.scene.repeated_affine",2u);
                    }
                    transform=mesh_input(transform,"parent");
                }
                valid &= !path.empty();
            }
            valid &= affine_nodes.size()<=12u;
            std::set<std::string> light_owners;
            for(std::uint32_t i=0u;i<lights;++i){
                const auto light=mesh_input(&node,"light_"+std::to_string(i));claim(light);
                valid &= versioned(light,"nw.light.directional",4u)||versioned(light,"nw.light.point",3u);
                if(light)valid &= light_owners.insert(light->id).second;
            }
            std::uint32_t presents=0u;
            for(const auto& candidate:document.nodes)if(is(&candidate,"nw.render.present")){
                for(const auto& edge:candidate.inputs)if(edge.port=="image"&&edge.source_node==node.id&&edge.source_port=="image"){
                    owned.insert(candidate.id);++presents;
                }
            }
            valid &= presents==1u && owned.size()==document.nodes.size();
        }
        if (!valid) {
            DiagnosticSource source;
            source.node_id = node.id;
            source.operator_id = node.operator_id;
            diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
                hierarchy_scene ? "raster v11 requires a closed dense hierarchy, explicit materials and typed private source owners"
                    : generated ? "raster v9 generated groups require shared carrier instances, a room and a tracked camera"
                    : node.operator_version == SemanticVersion{9, 0, 0}
                    ? "raster v9 requires a generated indexed cage and a generated subdivided box"
                    : node.operator_version == SemanticVersion{8, 0, 0}
                    ? "raster v8 requires a generated indexed cage and a generated subdivided box"
                    : node.operator_version == SemanticVersion{7, 0, 0}
                    ? "raster v7 requires a generated indexed cage and a generated subdivided box"
                    : node.operator_version == SemanticVersion{6, 0, 0}
                    ? "raster v6 requires a generated indexed cage and a generated subdivided box"
                    : "raster v5 requires a generated indexed cage and a generated subdivided box", source));
        }
    }

    // Both versioned paths own a closed ordinary graph: each producer,
    // assembly and fragment has one identity and the optional pair is complete.
    // Recipe JSON semantics remain checked by the ordinary procedural compiler.
    for (const auto& render : document.nodes) {
        const bool recipe = render.operator_version == SemanticVersion{8, 0, 0};
        const bool mapped_recipe = render.operator_version == SemanticVersion{9, 0, 0};
        if (render.operator_id != "nw.render.retained_passes" ||
            (!recipe && !mapped_recipe && render.operator_version != SemanticVersion{4, 0, 0})) continue;
        DiagnosticSource source;
        source.node_id = render.id;
        source.operator_id = render.operator_id;
        bool valid = true;
        std::size_t sampled = 0u;
        std::set<std::string> owned{render.id};
        auto input_node = [&](const NodeDefinition& consumer, std::string_view port) -> const NodeDefinition* {
            for (const auto& edge : consumer.inputs) if (edge.port == port) {
                const auto found = node_index.find(edge.source_node);
                if (found != node_index.end()) return &document.nodes[found->second];
            }
            return nullptr;
        };
        auto claim = [&](const NodeDefinition* node) {
            if (!node || !owned.insert(node->id).second) valid = false;
        };
        const auto texture_aux = input_node(render, "texture_aux");
        const auto mesh_aux = input_node(render, "mesh_aux");
        if (bool(texture_aux) != bool(mesh_aux)) valid = false;
        for (const auto port : {"texture", "texture_aux"}) {
            const auto producer = input_node(render, port);
            if (std::string_view(port) == "texture_aux" && !producer) continue;
            claim(producer);
            if (!producer) continue;
            const auto assembly = input_node(*producer, "mesh");
            claim(assembly);
            if (!assembly || assembly->operator_id != "nw.mesh.assembly" ||
                assembly->operator_version != SemanticVersion{2, 0, 0}) valid = false;
            if (producer->operator_version == SemanticVersion{3, 0, 0}) {
                ++sampled;
                claim(input_node(*producer, "material_texture"));
            }
        }
        claim(input_node(render, "mesh"));
        if (mesh_aux) claim(mesh_aux);
        std::size_t presents = 0u;
        for (const auto& present : document.nodes) {
            if (present.operator_id != "nw.render.present" || present.operator_version != SemanticVersion{1, 0, 0}) continue;
            const auto image = input_node(present, "image");
            if (image && image->id == render.id) { claim(&present); ++presents; }
        }
        if (!valid || (recipe ? sampled != 0u : mapped_recipe ? sampled != 1u : !sampled) || presents != 1u || owned.size() != document.nodes.size()) {
            diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
                recipe ? "retained recipe renderer requires a closed graph with distinct owned v2 sources and complete receiver pairs" :
                         "sampled retained renderer requires a closed graph with distinct owned sources, a sampled map and complete receiver pairs", source));
        }
    }

    const bool has_group_renderer = std::any_of(document.nodes.begin(), document.nodes.end(), [](const auto& node) {
        return node.operator_id == "nw.render.retained_passes" &&
            (node.operator_version == SemanticVersion{7, 0, 0} || node.operator_version == SemanticVersion{10, 0, 0} ||
             node.operator_version == SemanticVersion{12, 0, 0} || node.operator_version == SemanticVersion{13, 0, 0} || (node.operator_version == SemanticVersion{14, 0, 0} || node.operator_version == SemanticVersion{15, 0, 0}));
    });
    if (!has_group_renderer) for (const auto& node : document.nodes) {
        if (node.operator_id != "nw.mesh.assembly" || node.operator_version != SemanticVersion{3, 0, 0}) continue;
        DiagnosticSource source;
        source.node_id = node.id;
        source.operator_id = node.operator_id;
        diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
            "assembly v3 requires a closed retained renderer v7 source graph", source));
    }
    const bool has_surface_renderer = std::any_of(document.nodes.begin(), document.nodes.end(), [](const auto& node) {
        return node.operator_id == "nw.render.retained_passes" && node.operator_version == SemanticVersion{10, 0, 0};
    });
    if (!has_surface_renderer) for (const auto& node : document.nodes) {
        if (node.operator_id != "nw.mesh.assembly" || node.operator_version != SemanticVersion{4, 0, 0}) continue;
        DiagnosticSource source;
        source.node_id = node.id;
        source.operator_id = node.operator_id;
        diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
            "assembly v4 requires a closed retained renderer v10 source graph", source));
    }
    const bool has_deformed_renderer = std::any_of(document.nodes.begin(), document.nodes.end(), [](const auto& node) {
        return node.operator_id == "nw.render.retained_passes" &&
            (node.operator_version == SemanticVersion{11, 0, 0} || node.operator_version == SemanticVersion{12, 0, 0} ||
             node.operator_version == SemanticVersion{13, 0, 0} || (node.operator_version == SemanticVersion{14, 0, 0} || node.operator_version == SemanticVersion{15, 0, 0}));
    });
    if (!has_deformed_renderer) for (const auto& node : document.nodes) {
        if (node.operator_id != "nw.mesh.assembly" || node.operator_version != SemanticVersion{5, 0, 0}) continue;
        DiagnosticSource source;
        source.node_id = node.id;
        source.operator_id = node.operator_id;
        diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
            "assembly v5 requires a closed retained renderer v11 source graph", source));
    }
    const bool has_motion_renderer = has_group_renderer || has_deformed_renderer || std::any_of(document.nodes.begin(), document.nodes.end(), [](const auto& node) {
        return node.operator_id == "nw.render.retained_passes" &&
            (node.operator_version == SemanticVersion{5, 0, 0} || node.operator_version == SemanticVersion{6, 0, 0});
    });
    if (!has_motion_renderer) for (const auto& node : document.nodes) {
        if (node.operator_id != "nw.scene.affine" || node.operator_version != SemanticVersion{2, 0, 0}) continue;
        DiagnosticSource source;
        source.node_id = node.id;
        source.operator_id = node.operator_id;
        diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
            "affine v2 requires the closed retained renderer v5, v6 or v7 source graph", source));
    }

    // Tighten ownership only for the new source. A matching renderer elsewhere
    // in the document is not evidence that it owns this recipe.
    const auto ramp = std::find_if(document.nodes.begin(), document.nodes.end(),
        [](const NodeDefinition& node) {
            return node.operator_id == "nw.texture.ramp15" &&
                   node.operator_version != SemanticVersion{2, 0, 0};
        });
    if (ramp != document.nodes.end()) {
        const auto is = [](const NodeDefinition* node, std::string_view id, unsigned version,
                           Frequency frequency, Residency residency) {
            return node && node->operator_id == id &&
                node->operator_version == SemanticVersion{version, 0, 0} &&
                node->frequency == frequency && node->residency == residency && !node->history;
        };
        const auto input = [](const NodeDefinition& node, std::string_view name) -> const NodeInput* {
            for (const auto& edge : node.inputs) if (edge.port == name) return &edge;
            return nullptr;
        };
        std::size_t uses = 0u;
        const NodeDefinition* render = nullptr;
        const NodeDefinition* present = nullptr;
        for (const auto& node : document.nodes) {
            if (node.operator_id == "nw.render.present") present = &node;
            for (const auto& edge : node.inputs) {
                if (edge.source_node != ramp->id) continue;
                ++uses;  // Count invalid port uses too.
                if (edge.port == "texture" && edge.source_port == "out") render = &node;
            }
        }
        const auto* mesh_edge = render ? input(*render, "mesh") : nullptr;
        const auto mesh_index = mesh_edge ? node_index.find(mesh_edge->source_node) : node_index.end();
        const auto* mesh = mesh_index != node_index.end() ? &document.nodes[mesh_index->second] : nullptr;
        const auto* image_edge = present ? input(*present, "image") : nullptr;
        if (document.nodes.size() != 4u || uses != 1u ||
            !is(&*ramp, "nw.texture.ramp15", 1u, Frequency::Initialization, Residency::Logical) ||
            !ramp->inputs.empty() ||
            !is(render, "nw.render.retained_passes", 3u, Frequency::Frame, Residency::Gpu) ||
            render->inputs.size() != 2u || !mesh_edge || mesh_edge->source_port != "out" ||
            !is(mesh, "nw.mesh.assembly", 2u, Frequency::Initialization, Residency::Logical) || !mesh->inputs.empty() ||
            !is(present, "nw.render.present", 1u, Frequency::Frame, Residency::Gpu) ||
            present->inputs.size() != 1u || !present->params.empty() ||
            !image_edge || image_edge->source_port != "image" || image_edge->source_node != render->id) {
            DiagnosticSource source;
            source.node_id = ramp->id;
            source.operator_id = ramp->operator_id;
            diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
                "ramp15 requires a sole closed retained_passes@3 texture owner, assembly@2 and Present@1", source));
        }
        for (const auto name : {"width", "height"}) {
            const auto it = ramp->params.find(name);
            if (it == ramp->params.end() || it->second.type != ParamType::Int) continue;
            const auto size = it->second.integer;
            if (size >= 2 && size <= 1024 && !(size & (size - 1))) continue;
            DiagnosticSource source;
            source.node_id = ramp->id;
            source.operator_id = ramp->operator_id;
            diagnostics.push_back(MakeDiagnostic(DiagnosticCode::InvalidParameterValue,
                std::string("ramp15 ") + name + " must be a power of two in [2,1024]", source));
        }
    }

    // A Work recipe owns exactly one complete, unshared RDL3 texture chain.
    const auto work_recipe = [](const NodeDefinition& node) {
        return IsWork15Filter(node.operator_id) || IsJoinedWork15(node.operator_id) ||
            (node.operator_id == "nw.texture.ramp15" && node.operator_version == SemanticVersion{2, 0, 0});
    };
    const auto work = std::find_if(document.nodes.begin(), document.nodes.end(), work_recipe);
    if (work != document.nodes.end()) {
        const auto find_node = [&](const std::string& id) -> const NodeDefinition* {
            const auto it = node_index.find(id);
            return it == node_index.end() ? nullptr : &document.nodes[it->second];
        };
        const auto edge = [](const NodeDefinition* node, std::string_view port) -> const NodeInput* {
            if (node) for (const auto& link : node->inputs) if (link.port == port) return &link;
            return nullptr;
        };
        const auto is = [](const NodeDefinition* node, std::string_view op, unsigned version,
                           Frequency freq, Residency residency, std::size_t inputs) {
            return node && node->operator_id == op && node->operator_version == SemanticVersion{version, 0, 0} &&
                   node->frequency == freq && node->residency == residency &&
                   !node->history && node->inputs.size() == inputs;
        };
        const auto uses = [&](const NodeDefinition& node) {
            std::size_t count = 0u;
            for (const auto& owner : document.nodes)
                for (const auto& input : owner.inputs) if (input.source_node == node.id) ++count;
            return count;
        };
        const auto integer_param = [](const NodeDefinition& node, const char* name) {
            const auto param = node.params.find(name);
            return param != node.params.end() && param->second.type == ParamType::Int
                ? param->second.integer : std::int64_t{-1};
        };
        const auto extent = [&](const NodeDefinition& node) {
            return std::array{integer_param(node, "width"), integer_param(node, "height")};
        };
        const auto admissible_extent = [](const auto& sizes) {
            return std::all_of(sizes.begin(), sizes.end(), [](const auto n) {
                return n >= 2 && n <= 1024 && !(n & (n - 1));
            });
        };
        const auto normal_controls = [](const NodeDefinition& node) {
            for (const auto& [name, value] : node.params) {
                if (value.type != ParamType::Float || value.number == 0.0) continue;
                if (!std::isfinite(value.number) ||
                    std::fabs(value.number) > std::numeric_limits<float>::max() ||
                    std::fabs(static_cast<float>(value.number)) < std::numeric_limits<float>::min()) return false;
            }
            return true;
        };
        const auto valid_chain = [&]() {
            const bool joined = std::any_of(document.nodes.begin(), document.nodes.end(),
                [](const auto& node) { return IsJoinedWork15(node.operator_id); });
            const bool with_suffix = std::any_of(document.nodes.begin(), document.nodes.end(),
                [](const auto& node) {
                    return node.operator_id == "nw.texture.add15" &&
                           node.operator_version == SemanticVersion{2, 0, 0};
                });
            const auto count = document.nodes.size();
            if (with_suffix) {
                if (count < 9u || count > 24u) return false;
            } else if (joined ? (count < 7u || count > 23u) : (count < 5u || count > 21u)) {
                return false;
            }
            const auto present = std::find_if(document.nodes.begin(), document.nodes.end(),
                [](const auto& node) { return node.operator_id == "nw.render.present"; });
            if (present == document.nodes.end() ||
                !is(&*present, "nw.render.present", 1, Frequency::Frame, Residency::Gpu, 1) ||
                !present->params.empty()) return false;
            const auto* image = edge(&*present, "image");
            const auto* render = image ? find_node(image->source_node) : nullptr;
            if (!image || image->source_port != "image" ||
                !is(render, "nw.render.retained_passes", 3, Frequency::Frame, Residency::Gpu, 2)) return false;
            const auto* mesh = edge(render, "mesh");
            if (!mesh || mesh->source_port != "out" ||
                !is(find_node(mesh->source_node), "nw.mesh.assembly", 2, Frequency::Initialization,
                    Residency::Logical, 0)) return false;
            const NodeInput* link = edge(render, "texture");
            std::set<std::string> seen;
            const NodeDefinition* perlin = nullptr;
            if (with_suffix) {
                // Close the v2 suffix before following the unchanged ordered
                // join inputs. Neither suffix node may have a second owner.
                for (const auto op : {"nw.texture.tone15", "nw.texture.glow_rect15"}) {
                    const auto* filter = link ? find_node(link->source_node) : nullptr;
                    if (!link || link->source_port != "out" ||
                        !is(filter, op, 1, Frequency::Initialization, Residency::Logical, 1) ||
                        !normal_controls(*filter) || uses(*filter) != 1u ||
                        !seen.insert(filter->id).second) return false;
                    link = edge(filter, "source");
                }
            }
            if (joined) {
                const auto* add = link ? find_node(link->source_node) : nullptr;
                if (!link || link->source_port != "out" ||
                    !is(add, "nw.texture.add15", with_suffix ? 2 : 1,
                        Frequency::Initialization, Residency::Logical, 2) ||
                    !add->params.empty() || uses(*add) != 1u) return false;
                const auto* right = edge(add, "right");
                perlin = right ? find_node(right->source_node) : nullptr;
                if (!right || right->source_port != "out" ||
                    !is(perlin, "nw.texture.perlin15", 1, Frequency::Initialization, Residency::Logical, 0) ||
                    !normal_controls(*perlin) || uses(*perlin) != 1u) return false;
                const auto sizes = extent(*perlin);
                if (!admissible_extent(sizes)) return false;
                const auto freq = integer_param(*perlin, "frequency");
                const auto octaves = integer_param(*perlin, "octaves");
                if (freq < 0 || freq > 8 || octaves < 1 || octaves > 4) return false;
                const auto high = freq + octaves - 1;
                if (high > 8 || std::min(sizes[0],sizes[1]) < (1 << high)) return false;
                seen.insert(add->id);
                seen.insert(perlin->id);
                link = edge(add, "left");
            }
            std::size_t glows = 0, tones = 0;
            while (link && link->source_port == "out") {
                const auto* node = find_node(link->source_node);
                if (!node || !work_recipe(*node) || !seen.insert(node->id).second) return false;
                if (uses(*node) != 1u) return false;
                if (is(node, "nw.texture.ramp15", 2, Frequency::Initialization, Residency::Logical, 0)) {
                    const auto sizes = extent(*node);
                    if (!admissible_extent(sizes) || (perlin && extent(*perlin) != sizes)) return false;
                    return seen.size() + 3u == document.nodes.size() && glows + tones > 0;
                }
                if (!IsWork15Filter(node->operator_id) ||
                    !is(node, node->operator_id, 1, Frequency::Initialization, Residency::Logical, 1)) return false;
                if (node->operator_id == "nw.texture.glow_rect15" && ++glows > (with_suffix ? 15u : 16u)) return false;
                if (node->operator_id == "nw.texture.tone15" && ++tones > 1u) return false;
                if (!normal_controls(*node)) return false;
                link = edge(node, "source");
            }
            return false;
        };
        if (!valid_chain()) {
            DiagnosticSource source;
            source.node_id = work->id;
            source.operator_id = work->operator_id;
            diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
                "packed-15 Work chain requires a sole closed retained_passes@3 texture owner, assembly@2 and Present@1",
                source));
        }
    }

    const bool has_aperture_renderer = std::any_of(document.nodes.begin(), document.nodes.end(), [](const auto& node) {
        return node.operator_id == "nw.render.retained_passes" && (node.operator_version == SemanticVersion{13, 0, 0} || (node.operator_version == SemanticVersion{14, 0, 0} || node.operator_version == SemanticVersion{15, 0, 0}));
    });
    if (!has_aperture_renderer) for (const auto& node : document.nodes) {
        if (node.operator_id != "nw.scene.affine" || node.operator_version != SemanticVersion{4, 0, 0}) continue;
        DiagnosticSource source;
        source.node_id = node.id;
        source.operator_id = node.operator_id;
        diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
            "affine v4 requires an owned retained renderer v13 model", source));
    }
    const bool has_procedural_renderer = std::any_of(document.nodes.begin(), document.nodes.end(), [](const auto& node) {
        return node.operator_id == "nw.render.retained_passes" && node.operator_version == SemanticVersion{16, 0, 0};
    });
    if (!has_procedural_renderer) for (const auto& node : document.nodes) {
        const bool procedural = (node.operator_id == "nw.mesh.assembly" && node.operator_version == SemanticVersion{6, 0, 0}) ||
            (node.operator_id == "nw.texture.channels15" && node.operator_version == SemanticVersion{4, 0, 0});
        if (!procedural) continue;
        DiagnosticSource source;
        source.node_id = node.id;
        source.operator_id = node.operator_id;
        diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
            "procedural geometry and ordered images require retained renderer v16 ownership", source));
    }
    const bool has_shell_renderer=std::any_of(document.nodes.begin(),document.nodes.end(),[](const auto& node){
        return node.operator_id=="nw.render.retained_passes" && (node.operator_version==SemanticVersion{14,0,0} || node.operator_version==SemanticVersion{15,0,0});
    });
    if(!has_shell_renderer && !has_procedural_renderer)for(const auto& node:document.nodes) {
        if(node.operator_id!="nw.mesh.subdivided_shell" &&
           !(node.operator_id=="nw.texture.channels15" && node.operator_version==SemanticVersion{3,0,0}))continue;
        DiagnosticSource source;source.node_id=node.id;source.operator_id=node.operator_id;
        diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
            "subdivided shell and ordered Dots require retained renderer v14 or v15 ownership",source));
    }

    // Composition owns dense, live producer directories. JSON recipe and table
    // semantics remain Python's; this native boundary checks exact graph roles.
    for (const auto& render : document.nodes) {
        const bool procedural = render.operator_version == SemanticVersion{16, 0, 0};
        const bool shell_source = procedural || render.operator_version == SemanticVersion{14, 0, 0} ||
            render.operator_version == SemanticVersion{15, 0, 0};
        const bool source_aperture = shell_source || render.operator_version == SemanticVersion{13, 0, 0};
        if (render.operator_id != "nw.render.retained_passes" ||
            (!source_aperture && render.operator_version != SemanticVersion{12, 0, 0})) continue;
        bool valid = render.frequency == Frequency::Frame && render.residency == Residency::Gpu && !render.history;
        std::set<std::string> owned{render.id};
        auto input_node = [&](const NodeDefinition& consumer, std::string_view port,
                              std::string_view output) -> const NodeDefinition* {
            for (const auto& edge : consumer.inputs) if (edge.port == port && edge.source_port == output) {
                const auto found = node_index.find(edge.source_node);
                if (found != node_index.end()) return &document.nodes[found->second];
            }
            return nullptr;
        };
        auto claim = [&](const NodeDefinition* node, std::string_view kind, Residency residency, bool geometry, bool scalar) {
            if (!node || !owned.insert(node->id).second) { valid = false; return; }
            const bool version = shell_source && kind == "nw.mesh.subdivided_shell" ? node->operator_version == SemanticVersion{1, 0, 0} :
                procedural ? (geometry ? node->operator_version == SemanticVersion{6, 0, 0} :
                    node->operator_version == SemanticVersion{3, 0, 0} || node->operator_version == SemanticVersion{4, 0, 0}) :
                geometry ? node->operator_version == SemanticVersion{3, 0, 0} ||
                node->operator_version == SemanticVersion{5, 0, 0} :
                (node->operator_version == SemanticVersion{2, 0, 0} ||
                 (shell_source && kind=="nw.texture.channels15" && node->operator_version==SemanticVersion{3,0,0}) ||
                 (scalar && node->operator_version == SemanticVersion{4, 0, 0}));
            if (node->operator_id != kind || !version || node->frequency != Frequency::Initialization ||
                node->residency != residency || node->history || !node->inputs.empty()) valid = false;
        };
        std::size_t expected_inputs = 0u;
        std::size_t shells=0u,dots=0u;
        for (const auto prefix : {"geometry_", "image_", "model_"}) {
            const bool geometry = std::string_view(prefix) == "geometry_";
            const bool model = std::string_view(prefix) == "model_";
            if (procedural && model) continue;  // v16 owns its models inside the typed frame pose recipe
            bool missing = false;
            std::size_t count = 0u;
            for (auto i = 0u; i < (model || procedural ? 8u : 4u); ++i) {
                const auto producer = input_node(render, prefix + std::to_string(i), "out");
                if (!producer) { missing = true; continue; }
                if (missing) valid = false;
                const bool shell=shell_source && geometry && producer->operator_id=="nw.mesh.subdivided_shell";
                if(shell)++shells;
                if(shell_source && !geometry && !model && producer->operator_version==SemanticVersion{3,0,0})++dots;
                claim(producer, shell ? "nw.mesh.subdivided_shell" : geometry ? "nw.mesh.assembly" : model ? "nw.scene.affine" : "nw.texture.channels15",
                      model ? Residency::Cpu : Residency::Logical, geometry, source_aperture && model);
                ++count;
            }
            if (!count) valid = false;
            expected_inputs += count;
        }
        const auto common = input_node(render, "scene_translation", "out");
        if (common) { claim(common, "nw.scene.affine", Residency::Cpu, false, false); ++expected_inputs; }
        if (render.inputs.size() != expected_inputs) valid = false;
        if(shell_source && (shells!=1u || dots!=1u))valid=false;
        std::size_t presents = 0u;
        for (const auto& present : document.nodes) {
            if (present.operator_id != "nw.render.present" || present.operator_version != SemanticVersion{1, 0, 0}) continue;
            const auto image = input_node(present, "image", "image");
            if (!image || image->id != render.id) continue;
            ++presents;
            if (!owned.insert(present.id).second || present.inputs.size() != 1u || present.history ||
                !present.params.empty() || present.frequency != Frequency::Frame || present.residency != Residency::Gpu) valid = false;
        }
        if (!valid || presents != 1u || owned.size() != document.nodes.size()) {
            DiagnosticSource source;
            source.node_id = render.id;
            source.operator_id = render.operator_id;
            diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
                shell_source ? "retained source14 requires one owned shell/Dots pair in dense live geometry, image and model prefixes" : source_aperture ?
                "retained source13 requires dense distinct owned geometry, image and model prefixes and one ordinary Present" :
                "retained source12 requires dense distinct owned geometry, image and model prefixes and one ordinary Present", source));
        }
    }

    // Source v5/v6 keep RDL5 ownership. Source v7 adds the second group and
    // selects RDL6 with assembly v3 for both meshes. The distinct affine
    // recipes are compile-time inputs, never shared scene resources or a second
    // animation runtime. JSON semantics remain Python's.
    for (const auto& render : document.nodes) {
        if (render.operator_id != "nw.render.retained_passes" ||
            (render.operator_version != SemanticVersion{5, 0, 0} &&
             render.operator_version != SemanticVersion{6, 0, 0} &&
             render.operator_version != SemanticVersion{7, 0, 0} &&
             render.operator_version != SemanticVersion{10, 0, 0} &&
             render.operator_version != SemanticVersion{11, 0, 0})) continue;
        const bool surfaces = render.operator_version == SemanticVersion{10, 0, 0};
        const bool deformed = render.operator_version == SemanticVersion{11, 0, 0};
        const bool paired = surfaces || deformed || render.operator_version == SemanticVersion{7, 0, 0};
        DiagnosticSource source;
        source.node_id = render.id;
        source.operator_id = render.operator_id;
        bool valid = render.frequency == Frequency::Frame && render.residency == Residency::Gpu && !render.history;
        std::set<std::string> owned{render.id};
        auto input_node = [&](const NodeDefinition& consumer, std::string_view port,
                              std::string_view output) -> const NodeDefinition* {
            for (const auto& edge : consumer.inputs) if (edge.port == port && edge.source_port == output) {
                const auto found = node_index.find(edge.source_node);
                if (found != node_index.end()) return &document.nodes[found->second];
            }
            return nullptr;
        };
        auto claim_recipe = [&](const NodeDefinition* node, std::string_view expected, Residency residency,
                                bool prototype = false) {
            if (!node || !owned.insert(node->id).second) { valid = false; return; }
            const auto version = prototype ? SemanticVersion{4, 0, 0} : paired && expected == "nw.mesh.assembly"
                ? SemanticVersion{deformed ? 5u : 3u, 0, 0} : SemanticVersion{2, 0, 0};
            if (node->operator_id != expected || node->operator_version != version ||
                node->frequency != Frequency::Initialization || node->residency != residency ||
                !node->inputs.empty() || node->history) valid = false;
        };
        claim_recipe(input_node(render, "texture", "out"), "nw.texture.channels15", Residency::Logical);
        claim_recipe(input_node(render, "mesh", "out"), "nw.mesh.assembly", Residency::Logical);
        claim_recipe(input_node(render, "model_transform", "out"), "nw.scene.affine", Residency::Cpu);
        if (paired) {
            claim_recipe(input_node(render, "texture_aux", "out"), "nw.texture.channels15", Residency::Logical);
            claim_recipe(input_node(render, "mesh_aux", "out"), "nw.mesh.assembly", Residency::Logical);
            claim_recipe(input_node(render, "model_transform_aux", "out"), "nw.scene.affine", Residency::Cpu);
        }
        std::size_t extra_inputs = 0u;
        if (surfaces) {
            claim_recipe(input_node(render, "body", "out"), "nw.mesh.assembly", Residency::Logical, true);
            claim_recipe(input_node(render, "shell", "out"), "nw.mesh.assembly", Residency::Logical, true);
            claim_recipe(input_node(render, "texture_add", "out"), "nw.texture.channels15", Residency::Logical);
            claim_recipe(input_node(render, "texture_add_aux", "out"), "nw.texture.channels15", Residency::Logical);
            extra_inputs = 4u;
            bool missing = false;
            for (auto i = 0u; i < 8u; ++i) {
                const auto model = input_node(render, "model_" + std::to_string(i), "out");
                if (!model) { missing = true; continue; }
                if (missing) valid = false;
                claim_recipe(model, "nw.scene.affine", Residency::Cpu);
                ++extra_inputs;
            }
            if (extra_inputs == 4u) valid = false;
        }
        const auto common = input_node(render, "scene_translation", "out");
        if (common) claim_recipe(common, "nw.scene.affine", Residency::Cpu);
        if (render.inputs.size() != (paired ? 6u : 3u) + extra_inputs + (common ? 1u : 0u)) valid = false;
        std::size_t presents = 0u;
        for (const auto& present : document.nodes) {
            if (present.operator_id != "nw.render.present" || present.operator_version != SemanticVersion{1, 0, 0}) continue;
            const auto image = input_node(present, "image", "image");
            if (!image || image->id != render.id) continue;
            ++presents;
            if (!owned.insert(present.id).second || present.inputs.size() != 1u || present.history ||
                present.frequency != Frequency::Frame || present.residency != Residency::Gpu) valid = false;
        }
        if (!valid || presents != 1u || owned.size() != document.nodes.size()) {
            diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
                "affine retained renderer requires a closed graph with distinct source15, assembly and affine recipes and one frame Present", source));
        }
    }

    if (std::any_of(document.nodes.begin(), document.nodes.end(),
                    [](const auto& node) { return IsFrameColorSourceOperator(node.operator_id); })) {
        const auto& cfg = document.settings;
        bool valid = std::string_view(document.profile.id) == kCommonProfileId &&
            std::string_view(document.profile.requirements_digest) == kCommonRequirementsDigest &&
            document.nodes.size() == 7u && cfg.nw06_output_width == 160u && cfg.nw06_output_height == 90u &&
            !cfg.output_width && !cfg.output_height && cfg.nw06_ticks_per_second.value_or(48000u) == 48000u &&
            cfg.nw06_frames_in_flight.value_or(2u) == 2u && cfg.nw06_frame_step_numerator.value_or(1u) == 1u &&
            cfg.nw06_frame_step_denominator.value_or(1u) == 1u;
        std::set<std::string> owned;
        const auto claim = [&](const NodeDefinition* n, std::string_view id, std::size_t ports) {
            if (!n || n->operator_id != id || n->operator_version != SemanticVersion{1, 0, 0} ||
                n->frequency != Frequency::Frame || n->residency != Residency::Gpu || n->history ||
                n->inputs.size() != ports || !owned.insert(n->id).second) valid = false;
        };
        const auto follow = [&](const NodeDefinition* n, std::string_view port, std::string_view source_port) {
            if (n != nullptr) {
                for (const auto& edge : n->inputs) {
                    if (edge.port != port || edge.source_port != source_port) continue;
                    const auto it = node_index.find(edge.source_node);
                    if (it != node_index.end()) return &document.nodes[it->second];
                }
            }
            return static_cast<const NodeDefinition*>(nullptr);
        };
        const auto ordinal = [](const NodeDefinition* n, int expect) {
            if (!n) return false;
            const auto param = n->params.find("ordinal");
            return param != n->params.end() && param->second.type == ParamType::Int &&
                   param->second.integer == expect;
        };
        const NodeDefinition* present = nullptr;
        for (const auto& node : document.nodes) {
            if (node.operator_id != kFrameColorPresent) continue;
            if (present) valid = false;
            present = &node;
        }
        claim(present, kFrameColorPresent, 1u);
        if (present && !present->params.empty()) valid = false;
        const auto* bank = follow(present, "image", "image");
        claim(bank, kFrameColorBank, 2u);
        const NodeDefinition* producer = nullptr;
        std::array<const NodeDefinition*, 2> materials{};
        for (int i = 0; i != 2; ++i) {
            const auto* m = follow(bank, i == 0 ? "material0" : "material1", "out");
            materials[i] = m;
            const auto* view = follow(m, "view", "out");
            const auto* p = follow(view, "image", "image");
            claim(m, kFrameColorMaterial, 1u);
            claim(view, kFrameColorResolve, 1u);
            if (i == 0) {
                producer = p;
                claim(p, kFrameColorSource, 0u);
            } else if (p != producer) {
                valid = false;
            }
            if (!ordinal(m, i) || !ordinal(view, i)) valid = false;
        }
        if (!valid || owned.size() != document.nodes.size()) {
            diagnostics.push_back(MakeDiagnostic(DiagnosticCode::PortTypeMismatch,
                "frame-color source requires the exact Common ordered sibling view/receiver closure"));
        } else if (!HasErrors(diagnostics)) {
            const auto duration = static_cast<std::uint64_t>(producer->params.at("duration_ticks").integer);
            for (const auto* material : materials) {
                if (FrameColorMaterialHasLiveSample(*material, duration)) continue;
                DiagnosticSource source;
                source.node_id = material->id;
                source.operator_id = material->operator_id;
                diagnostics.push_back(MakeDiagnostic(DiagnosticCode::InvalidParameterValue,
                    "frame-color material has no receiver pixel responding to two reachable active phases", source));
            }
        }
    }

    TopologyResult topology = ComputeTopology(document);
    diagnostics.insert(diagnostics.end(), topology.diagnostics.begin(),
                       topology.diagnostics.end());

    if (HasErrors(diagnostics) || !topology.ok) {
        return result;
    }

    GraphDocument normalized = document;
    FillDefaultParams(normalized, registry);

    std::map<std::string, std::string> structural_hashes;
    for (const std::string& node_id : topology.order) {
        const auto index_it = node_index.find(node_id);
        if (index_it == node_index.end()) {
            continue;
        }
        const NodeDefinition& node = normalized.nodes[index_it->second];
        const OperatorSchema* schema =
            registry.Find(node.operator_id, node.operator_version);
        if (schema == nullptr) {
            continue;
        }
        CanonicalWriter writer;
        writer.String("nwgraph.node.v1");
        writer.String(node.operator_id);
        writer.Version(node.operator_version);
        writer.U64(static_cast<std::uint64_t>(node.frequency));
        writer.String(OperatorContractDigest(*schema));
        writer.String(ToString(node.seed.behavior));
        writer.Bool(node.seed.has_explicit_seed);
        writer.U64(node.seed.explicit_seed);
        writer.String(node.seed.behavior == SeedBehavior::ExplicitNodeId
                          ? node.seed.node_id
                          : std::string());
        // NW-09 History declarations are semantic node content.  History-free
        // nodes emit exactly the pre-NW-09 byte sequence (no extra record).
        if (node.history) {
            writer.String("nwgraph.history.v1");
            writer.String(node.history->state_type);
            writer.String(node.history->initial_value);
            writer.String(
                std::string(ToString(node.history->reset_policy)));
            writer.U64(node.history->step_rate_hz);
        }
        writer.MapHeader(static_cast<std::uint32_t>(node.params.size()));
        for (const auto& [name, value] : node.params) {
            writer.String(name);
            EncodeParam(writer, value);
        }
        std::vector<NodeInput> inputs = node.inputs;
        std::sort(inputs.begin(), inputs.end(),
                  [](const NodeInput& a, const NodeInput& b) {
                      return a.port < b.port;
                  });
        writer.ListHeader(static_cast<std::uint32_t>(inputs.size()));
        for (const auto& input : inputs) {
            const auto upstream = structural_hashes.find(input.source_node);
            writer.String(input.port);
            writer.String(upstream == structural_hashes.end()
                              ? std::string()
                              : upstream->second);
            writer.String(input.source_port);
        }
        structural_hashes[node_id] = RawDigestHex(writer.bytes());
    }

    GraphSnapshot snapshot;
    snapshot.schema_version_ = normalized.schema_version;
    snapshot.profile_ = normalized.profile;
    snapshot.settings_ = normalized.settings;
    snapshot.nodes_ = normalized.nodes;
    snapshot.topological_order_ = topology.order;
    for (std::size_t i = 0; i < snapshot.nodes_.size(); ++i) {
        snapshot.index_by_id_[snapshot.nodes_[i].id] = i;
    }
    snapshot.structural_hashes_ = structural_hashes;
    for (const auto& node : snapshot.nodes_) {
        const OperatorSchema* schema =
            registry.Find(node.operator_id, node.operator_version);
        if (schema != nullptr) {
            snapshot.output_contracts_[node.id] = schema->outputs;
        }
    }
    snapshot.canonical_bytes_ =
        BuildCanonicalSemanticBytes(normalized, structural_hashes);
    snapshot.semantic_digest_ =
        "sha256:v1:" +
        RawDigestHex(snapshot.canonical_bytes_);
    snapshot.canonical_text_ =
        BuildCanonicalText(normalized, structural_hashes);
    result.snapshot = std::move(snapshot);
    return result;
}

const NodeDefinition* GraphSnapshot::FindNode(std::string_view id) const {
    const auto found =
        index_by_id_.find(std::string(id.data(), id.size()));
    if (found == index_by_id_.end()) {
        return nullptr;
    }
    return &nodes_[found->second];
}

std::vector<HistoryExternalInput> HistoryExternalInputs(
    const GraphDocument& document) {
    std::vector<HistoryExternalInput> inputs;
    for (const auto& node : document.nodes) {
        if (node.frequency != Frequency::History || !node.history) {
            continue;
        }
        HistoryExternalInput input;
        input.node_id = node.id;
        input.state_type = node.history->state_type;
        inputs.push_back(std::move(input));
    }
    std::sort(inputs.begin(), inputs.end(),
              [](const HistoryExternalInput& a, const HistoryExternalInput& b) {
                  return a.node_id < b.node_id;
              });
    return inputs;
}

std::string GraphSnapshot::StructuralHash(std::string_view node_id) const {
    const auto found =
        structural_hashes_.find(std::string(node_id.data(), node_id.size()));
    return found == structural_hashes_.end() ? std::string() : found->second;
}

const std::vector<PortSpec>* GraphSnapshot::OutputContract(
    std::string_view node_id) const {
    const auto found =
        output_contracts_.find(std::string(node_id.data(), node_id.size()));
    return found == output_contracts_.end() ? nullptr : &found->second;
}

MigrationResult MigrateGraphDocument(const GraphDocument& document,
                                     const OperatorRegistry& registry,
                                     std::uint32_t target_version) {
    MigrationResult result;
    if (document.schema_version == target_version) {
        result.document = document;
        return result;
    }
    if (document.schema_version > kCurrentSchemaVersion ||
        target_version != kCurrentSchemaVersion) {
        result.diagnostics.push_back(MakeDiagnostic(
            DiagnosticCode::UnsupportedMigration,
            "no explicit migration path from schema version " +
                std::to_string(document.schema_version) + " to " +
                std::to_string(target_version)));
        return result;
    }
    if (document.schema_version != 0u) {
        result.diagnostics.push_back(MakeDiagnostic(
            DiagnosticCode::UnsupportedMigration,
            "no explicit migration path from schema version " +
                std::to_string(document.schema_version) + " to " +
                std::to_string(target_version)));
        return result;
    }

    GraphDocument migrated = document;
    migrated.schema_version = kCurrentSchemaVersion;
    for (auto& node : migrated.nodes) {
        if (node.operator_version == SemanticVersion{}) {
            const OperatorSchema* schema = registry.FindAny(node.operator_id);
            if (schema == nullptr) {
                DiagnosticSource source;
                source.node_id = node.id;
                source.operator_id = node.operator_id;
                result.diagnostics.push_back(MakeDiagnostic(
                    DiagnosticCode::UnknownOperator,
                    "legacy node '" + node.id + "' references unknown operator '" +
                        node.operator_id + "'",
                    source));
                continue;
            }
            node.operator_version = schema->version;
        }
        const OperatorSchema* schema =
            registry.Find(node.operator_id, node.operator_version);
        if (schema != nullptr) {
            if (!node.has_declared_frequency &&
                node.frequency == Frequency::Frame) {
                node.frequency = schema->frequency_policy.default_frequency;
            }
            // Do not repair an explicit legacy residency declaration. If the
            // declared residency is incompatible with the operator, normal
            // validation must reject it rather than the migration silently
            // changing authoring semantics.
            if (!node.has_declared_residency) {
                if (node.residency == Residency::Cpu) {
                    node.residency = schema->PrimaryResidency();
                }
                if (node.residency != schema->PrimaryResidency()) {
                    node.has_declared_residency = true;
                }
            }
            if (!node.has_declared_seed_behavior &&
                node.seed.behavior == SeedBehavior::None &&
                schema->default_seed_behavior != SeedBehavior::None) {
                node.seed.behavior = schema->default_seed_behavior;
            }
        }
    }
    if (HasErrors(result.diagnostics)) {
        return result;
    }
    result.document = std::move(migrated);
    return result;
}

std::vector<MigrationDescriptor> AvailableMigrations() {
    return {MigrationDescriptor{
        0u, 1u, "nwgraph-v0-to-v1",
        "Add explicit operator semantic versions and current frequency "
        "defaults to legacy positional node declarations."}};
}

std::string EmitDocumentText(const GraphDocument& document) {
    std::ostringstream out;
    out << "nwgraph " << document.schema_version << "\n";
    out << "profile " << document.profile.id << " "
        << document.profile.requirements_digest << "\n";
    if (document.settings.output_width) out << "setting nw05_output_width " << *document.settings.output_width << "\n";
    if (document.settings.output_height) out << "setting nw05_output_height " << *document.settings.output_height << "\n";
    EmitRasterSettings(out, document.settings);
    out << "setting optimization " << document.settings.optimization << "\n";
    out << "setting deterministic "
        << (document.settings.deterministic ? "true" : "false") << "\n";
    out << "setting api " << document.settings.api << "\n";
    out << "setting feature_level " << document.settings.feature_level << "\n";
    out << "setting shader_model " << document.settings.shader_model << "\n";
    out << "setting frequency_policy " << document.settings.frequency_policy
        << "\n";
    out << "setting shader_blob_policy "
        << document.settings.shader_blob_policy << "\n";
    out << "setting quantization_policy "
        << document.settings.quantization.policy << "\n";
    out << "setting quantization_bits " << document.settings.quantization.bits
        << "\n";
    out << "setting quantization_step "
        << CanonicalNumberText(document.settings.quantization.step) << "\n";

    std::vector<const NodeDefinition*> sorted;
    for (const auto& node : document.nodes) {
        sorted.push_back(&node);
    }
    std::sort(sorted.begin(), sorted.end(),
              [](const NodeDefinition* a, const NodeDefinition* b) {
                  return a->id < b->id;
              });
    for (const NodeDefinition* node : sorted) {
        out << "node " << node->id << " " << node->operator_id << "@"
            << node->operator_version.ToString()
            << " frequency=" << ToString(node->frequency);
        if (node->has_declared_residency ||
            node->residency != Residency::Cpu) {
            out << " residency=" << ToString(node->residency);
        }
        out << "\n";
        if (node->history) {
            out << "  history state-type " << node->history->state_type
                << " initial " << EscapeQuoted(node->history->initial_value)
                << " reset " << ToString(node->history->reset_policy)
                << " step-rate " << node->history->step_rate_hz << "\n";
        }
        for (const auto& [name, value] : node->params) {
            out << "  param " << name << " " << NodeParamText(*node, value)
                << "\n";
        }
        if (node->seed.behavior != SeedBehavior::None ||
            node->has_declared_seed_behavior) {
            if (node->seed.behavior == SeedBehavior::Explicit) {
                out << "  seed explicit";
                if (node->seed.has_explicit_seed) {
                    out << " " << node->seed.explicit_seed;
                }
                out << "\n";
            } else if (node->seed.behavior == SeedBehavior::ExplicitNodeId) {
                out << "  seed node-id " << node->seed.node_id << "\n";
            } else {
                out << "  seed " << ToString(node->seed.behavior) << "\n";
            }
        }
        std::vector<NodeInput> inputs = node->inputs;
        std::sort(inputs.begin(), inputs.end(),
                  [](const NodeInput& a, const NodeInput& b) {
                      return a.port < b.port;
                  });
        for (const auto& input : inputs) {
            out << "  input " << input.port << " " << input.source_node << "."
                << input.source_port << "\n";
        }
    }
    for (const auto& [node_id, layout] : document.layout.nodes) {
        out << "layout " << node_id << " " << CanonicalNumberText(layout.x)
            << " " << CanonicalNumberText(layout.y);
        if (layout.collapsed) {
            out << " collapsed=true";
        }
        out << "\n";
    }
    return out.str();
}

// ---------------------------------------------------------------------------
// CPU reference evaluation and deterministic memoization
// ---------------------------------------------------------------------------

namespace {

std::string NumberBitsHex(double value) {
    // This helper is used for cache-key context and for canonical evaluation
    // text. Evaluated numeric results are checked for finiteness before they
    // reach this function, so encoding the exact bit pattern is safe and avoids
    // silently turning an infinity into a plausible-looking zero.
    value = NormalizeZero(value);
    std::uint64_t bits = 0;
    std::memcpy(&bits, &value, sizeof(bits));
    std::uint8_t bytes[8]{};
    for (int i = 7; i >= 0; --i) {
        bytes[7 - i] = static_cast<std::uint8_t>(
            (bits >> (static_cast<unsigned>(i) * 8u)) & 0xffu);
    }
    return HexBytes(bytes, 8u);
}

std::string CanonicalEvalNumber(double value) {
    return "f64:" + NumberBitsHex(value);
}

void EncodeEvaluationValue(CanonicalWriter& writer,
                           const EvaluationValue& value) {
    writer.String(ToString(value.type));
    writer.String(ToString(value.residency));
    writer.U64(value.component_count);
    const std::uint32_t safe_count = std::min<std::uint32_t>(
        value.component_count,
        static_cast<std::uint32_t>(value.numbers.size()));
    for (std::uint32_t i = 0; i < safe_count; ++i) {
        writer.F64(value.numbers[i]);
    }
    writer.String(value.text);
    writer.String(value.interpolation);
    writer.ListHeader(static_cast<std::uint32_t>(value.samples.size()));
    for (double sample : value.samples) {
        writer.F64(sample);
    }
}

EvaluationValue MakeScalar(double value) {
    EvaluationValue out;
    out.type = LogicalType::Scalar;
    out.residency = Residency::Cpu;
    out.component_count = 1u;
    out.numbers[0] = NormalizeZero(value);
    return out;
}

EvaluationValue MakeVector(std::initializer_list<double> components,
                           LogicalType type = LogicalType::Vector,
                           Residency residency = Residency::Cpu) {
    EvaluationValue out;
    out.type = type;
    out.residency = residency;
    out.component_count = static_cast<std::uint32_t>(components.size());
    std::uint32_t index = 0;
    for (double value : components) {
        if (index < out.numbers.size()) {
            out.numbers[index] = NormalizeZero(value);
        }
        ++index;
    }
    return out;
}

EvaluationValue MakeText(LogicalType type, std::string text,
                         Residency residency = Residency::Cpu) {
    EvaluationValue out;
    out.type = type;
    out.residency = residency;
    out.text = std::move(text);
    return out;
}

double UnitFromU64(std::uint64_t value) {
    return static_cast<double>(value >> 11u) *
           (1.0 / 9007199254740992.0);
}

double UnitFromBytes(const std::array<std::uint8_t, 32>& digest,
                     std::size_t offset = 0u) {
    std::uint64_t value = 0;
    for (std::size_t i = 0; i < 8u; ++i) {
        value = (value << 8u) | digest[(offset + i) % digest.size()];
    }
    return UnitFromU64(value);
}

std::uint32_t HashU32(std::uint32_t a, std::uint32_t b, std::uint32_t c) {
    std::uint32_t h = a * 0x9e3779b1u;
    h ^= b + 0x85ebca6bu + (h << 6u) + (h >> 2u);
    h ^= c + 0xc2b2ae35u + (h << 6u) + (h >> 2u);
    h ^= h >> 16u;
    h *= 0x7feb352du;
    h ^= h >> 15u;
    h *= 0x846ca68bu;
    h ^= h >> 16u;
    return h;
}

std::map<std::string, std::string> ParseHistoryFields(
    std::string_view text) {
    std::map<std::string, std::string> fields;
    auto trim = [](std::string& item) {
        const auto first = item.find_first_not_of(" \t");
        const auto last = item.find_last_not_of(" \t");
        item = first == std::string::npos
                   ? std::string()
                   : item.substr(first, last - first + 1u);
    };
    std::size_t start = 0u;
    while (start <= text.size()) {
        const std::size_t end = text.find(';', start);
        const std::string_view entry =
            text.substr(start, end == std::string_view::npos
                                   ? std::string_view::npos
                                   : end - start);
        const std::size_t equals = entry.find('=');
        if (equals != std::string_view::npos) {
            std::string key(entry.substr(0u, equals));
            std::string value(entry.substr(equals + 1u));
            trim(key);
            trim(value);
            fields[key] = value;
        }
        if (end == std::string_view::npos) break;
        start = end + 1u;
    }
    return fields;
}

struct ParsedHistoryInitial {
    std::map<std::string, std::string> fields;
    std::vector<double> values;
    bool explicit_values = false;
};

void SkipJsonSpace(std::string_view& text) {
    while (!text.empty() &&
           (text.front() == ' ' || text.front() == '\t' ||
            text.front() == '\r' || text.front() == '\n')) {
        text.remove_prefix(1u);
    }
}

bool ParseJsonStringToken(std::string_view& text, std::string& out) {
    SkipJsonSpace(text);
    if (text.empty() || text.front() != '"') return false;
    text.remove_prefix(1u);
    out.clear();
    while (!text.empty()) {
        const char c = text.front();
        text.remove_prefix(1u);
        if (c == '"') return true;
        if (c == '\\' && !text.empty()) {
            const char escaped = text.front();
            text.remove_prefix(1u);
            out.push_back(escaped == 'n'   ? '\n'
                          : escaped == 't' ? '\t'
                          : escaped == 'r' ? '\r'
                                           : escaped);
        } else {
            out.push_back(c);
        }
    }
    return false;
}

bool ParseJsonNumberToken(std::string_view& text, std::string& out) {
    SkipJsonSpace(text);
    const std::size_t start = 0u;
    std::size_t length = 0u;
    while (length < text.size()) {
        const char c = text[length];
        if ((c >= '0' && c <= '9') || c == '-' || c == '+' || c == '.' ||
            c == 'e' || c == 'E') {
            ++length;
            continue;
        }
        break;
    }
    if (length == 0u) return false;
    out.assign(text.substr(start, length));
    text.remove_prefix(length);
    return true;
}

ParsedHistoryInitial ParseHistoryInitial(std::string_view text) {
    ParsedHistoryInitial parsed;
    while (!text.empty() &&
           (text.front() == ' ' || text.front() == '\t' ||
            text.front() == '\r' || text.front() == '\n')) {
        text.remove_prefix(1u);
    }
    if (!text.empty() && text.front() == '[') {
        text.remove_prefix(1u);
        while (true) {
            SkipJsonSpace(text);
            if (text.empty()) break;
            if (text.front() == ']') {
                text.remove_prefix(1u);
                parsed.explicit_values = true;
                break;
            }
            std::string number;
            if (!ParseJsonNumberToken(text, number)) break;
            char* end = nullptr;
            const double value = std::strtod(number.c_str(), &end);
            if (end == number.c_str() || (end != nullptr && *end != '\0')) {
                break;
            }
            parsed.values.push_back(value);
            SkipJsonSpace(text);
            if (!text.empty() && text.front() == ',') {
                text.remove_prefix(1u);
                continue;
            }
            if (!text.empty() && text.front() == ']') {
                text.remove_prefix(1u);
                parsed.explicit_values = true;
                break;
            }
            break;
        }
        return parsed;
    }
    if (!text.empty() && text.front() == '{') {
        text.remove_prefix(1u);
        while (true) {
            SkipJsonSpace(text);
            if (text.empty()) break;
            if (text.front() == '}') {
                text.remove_prefix(1u);
                break;
            }
            std::string key;
            if (!ParseJsonStringToken(text, key)) break;
            SkipJsonSpace(text);
            if (text.empty() || text.front() != ':') break;
            text.remove_prefix(1u);
            SkipJsonSpace(text);
            std::string value;
            if (!text.empty() && text.front() == '"') {
                if (!ParseJsonStringToken(text, value)) break;
            } else if (!ParseJsonNumberToken(text, value)) {
                break;
            }
            parsed.fields[key] = value;
            SkipJsonSpace(text);
            if (!text.empty() && text.front() == ',') {
                text.remove_prefix(1u);
                continue;
            }
            if (!text.empty() && text.front() == '}') {
                text.remove_prefix(1u);
                break;
            }
            break;
        }
        return parsed;
    }
    parsed.fields = ParseHistoryFields(text);
    return parsed;
}

std::uint64_t HistoryFieldU64(
    const std::map<std::string, std::string>& fields,
    const std::string& name,
    std::uint64_t fallback) {
    const auto found = fields.find(name);
    if (found == fields.end()) return fallback;
    std::uint64_t parsed = 0;
    if (!FromCharsU64(found->second, parsed)) return fallback;
    return parsed;
}

double HistoryFieldDouble(
    const std::map<std::string, std::string>& fields,
    const std::string& name,
    double fallback) {
    const auto found = fields.find(name);
    if (found == fields.end()) return fallback;
    char* end = nullptr;
    const double parsed = std::strtod(found->second.c_str(), &end);
    if (end == found->second.c_str() || (end != nullptr && *end != '\0')) {
        return fallback;
    }
    return parsed;
}

double HistoryUnitHash(std::initializer_list<std::uint64_t> values) {
    std::uint32_t h = 0x9E3779B9u;
    for (const std::uint64_t value : values) {
        h ^= static_cast<std::uint32_t>(value) + 0x9E3779B9u +
             (h << 6u) + (h >> 2u);
    }
    h ^= h >> 16u;
    h *= 0x7FEB352Du;
    h ^= h >> 15u;
    h *= 0x846CA68Bu;
    h ^= h >> 16u;
    return static_cast<double>(h >> 8u) / 16777216.0;
}

const EvaluationValue* FindInputValue(
    const std::map<std::string, OutputValues>& evaluated,
    const NodeInput& input, const std::string& port) {
    const auto node_it = evaluated.find(input.source_node);
    if (node_it == evaluated.end()) {
        return nullptr;
    }
    const auto value_it = node_it->second.find(input.source_port);
    if (value_it == node_it->second.end()) {
        return nullptr;
    }
    (void)port;
    return &value_it->second;
}

EvaluationValue ImageOracle(const GraphSnapshot& snapshot,
                            const NodeDefinition& node,
                            const std::string& output_port,
                            const std::map<std::string, OutputValues>& evaluated) {
    CanonicalWriter writer;
    writer.String("nwgraph.image-oracle.v1");
    writer.String(snapshot.StructuralHash(node.id));
    writer.String(output_port);
    std::vector<NodeInput> inputs = node.inputs;
    std::sort(inputs.begin(), inputs.end(),
              [](const NodeInput& a, const NodeInput& b) {
                  return a.port < b.port;
              });
    writer.MapHeader(static_cast<std::uint32_t>(inputs.size()));
    for (const auto& input : inputs) {
        writer.String(input.port);
        const auto node_it = evaluated.find(input.source_node);
        if (node_it != evaluated.end()) {
            const auto value_it = node_it->second.find(input.source_port);
            if (value_it != node_it->second.end()) {
                EncodeEvaluationValue(writer, value_it->second);
                continue;
            }
        }
        writer.String("<missing>");
    }
    const auto digest = Sha256Bytes(writer.bytes().data(),
                                    writer.bytes().size());
    EvaluationValue image = MakeVector(
        {UnitFromBytes(digest, 0u), UnitFromBytes(digest, 8u),
         UnitFromBytes(digest, 16u), UnitFromBytes(digest, 24u)},
        LogicalType::RenderImage, Residency::Gpu);
    image.text = "image-oracle:sha256:v1:" +
                 HexBytes(digest.data(), digest.size());
    return image;
}

EvaluationValue GeometryRecipe(
    const NodeDefinition& node,
    const std::vector<const EvaluationValue*>& inputs) {
    CanonicalWriter writer;
    writer.String("nwgraph.geometry-recipe.v1");
    writer.String(node.operator_id);
    writer.String(node.operator_version.ToString());
    for (const auto& [name, value] : node.params) {
        writer.String(name);
        writer.String(ParamCanonicalText(value));
    }
    for (const EvaluationValue* input : inputs) {
        writer.String(input == nullptr ? std::string()
                                       : input->CanonicalText());
    }
    const auto digest = Sha256Bytes(writer.bytes().data(),
                                    writer.bytes().size());
    EvaluationValue out = MakeText(
        LogicalType::GeometryRecipe,
        "geometry-recipe:" + node.operator_id + ":sha256:v1:" +
            HexBytes(digest.data(), digest.size()),
        Residency::Logical);
    out.component_count = 1u;
    out.numbers[0] = UnitFromBytes(digest, 0u);
    return out;
}

double SampleCurve(const std::vector<double>& samples, double t, bool step) {
    if (samples.size() < 2u) {
        return 0.0;
    }
    const std::size_t count = samples.size() / 2u;
    if (t <= samples[0]) {
        return samples[1];
    }
    for (std::size_t i = 1; i < count; ++i) {
        const double t0 = samples[(i - 1u) * 2u];
        const double v0 = samples[(i - 1u) * 2u + 1u];
        const double t1 = samples[i * 2u];
        const double v1 = samples[i * 2u + 1u];
        if (t <= t1) {
            if (step || t1 == t0) {
                return v0;
            }
            const double alpha = (t - t0) / (t1 - t0);
            return v0 + (v1 - v0) * alpha;
        }
    }
    return samples[count * 2u - 1u];
}

Diagnostic EvalDiagnostic(const NodeDefinition& node,
                          const std::string& message,
                          const std::string& port = std::string()) {
    DiagnosticSource source;
    source.node_id = node.id;
    source.operator_id = node.operator_id;
    source.port_id = port;
    return MakeDiagnostic(DiagnosticCode::EvaluationFailure, message, source);
}

bool EvaluationValueIsFinite(const EvaluationValue& value,
                             std::string& offending_field) {
    if (value.component_count > value.numbers.size()) {
        offending_field = "components";
        return false;
    }
    for (std::uint32_t i = 0; i < value.component_count; ++i) {
        if (!std::isfinite(value.numbers[i])) {
            offending_field = "components";
            return false;
        }
    }
    if (!value.samples.empty()) {
        for (double sample : value.samples) {
            if (!std::isfinite(sample)) {
                offending_field = "samples";
                return false;
            }
        }
    }
    return true;
}

bool OutputValuesAreFinite(const OutputValues& outputs,
                           std::string& offending_port,
                           std::string& offending_field) {
    for (const auto& [port, value] : outputs) {
        if (!EvaluationValueIsFinite(value, offending_field)) {
            offending_port = port;
            return false;
        }
    }
    return true;
}

bool ValidateEvaluatedOutputContract(const GraphSnapshot& snapshot,
                                     const NodeDefinition& node,
                                     const OutputValues& outputs,
                                     Diagnostic& failure) {
    const std::vector<PortSpec>* contract = snapshot.OutputContract(node.id);
    if (contract == nullptr) {
        failure = EvalDiagnostic(
            node, "node '" + node.id +
                      "' has no declared output contract in the snapshot");
        return false;
    }
    std::set<std::string> declared_ports;
    for (const PortSpec& port : *contract) {
        declared_ports.insert(port.id);
        const auto found = outputs.find(port.id);
        if (found == outputs.end()) {
            failure = EvalDiagnostic(
                node, "node '" + node.id +
                          "' did not produce required output port '" +
                          port.id + "'",
                port.id);
            return false;
        }
        const LogicalValue& value = found->second;
        if (value.type != port.type) {
            failure = EvalDiagnostic(
                node, "node '" + node.id + "' output port '" + port.id +
                          "' has type '" + std::string(ToString(value.type)) +
                          "' but the schema requires '" +
                          std::string(ToString(port.type)) + "'",
                port.id);
            return false;
        }
        if (value.residency != port.residency) {
            failure = EvalDiagnostic(
                node, "node '" + node.id + "' output port '" + port.id +
                          "' has residency '" +
                          std::string(ToString(value.residency)) +
                          "' but the schema requires '" +
                          std::string(ToString(port.residency)) + "'",
                port.id);
            return false;
        }
        if (port.type == LogicalType::Scalar &&
            value.component_count != 1u) {
            failure = EvalDiagnostic(
                node, "node '" + node.id + "' scalar output port '" +
                          port.id + "' has " +
                          std::to_string(value.component_count) +
                          " components but a scalar requires 1",
                port.id);
            return false;
        }
        if (port.type == LogicalType::Vector && port.dimension != 0u &&
            value.component_count != port.dimension) {
            failure = EvalDiagnostic(
                node, "node '" + node.id + "' output port '" + port.id +
                          "' has " + std::to_string(value.component_count) +
                          " components but the schema requires " +
                          std::to_string(port.dimension),
                port.id);
            return false;
        }
        if (port.type == LogicalType::Matrix && port.dimension != 0u) {
            const std::uint64_t expected =
                static_cast<std::uint64_t>(port.dimension) *
                static_cast<std::uint64_t>(port.dimension);
            if (value.component_count != expected) {
                failure = EvalDiagnostic(
                    node, "node '" + node.id + "' matrix output port '" +
                              port.id + "' has " +
                              std::to_string(value.component_count) +
                              " components but the schema requires " +
                              std::to_string(expected),
                    port.id);
                return false;
            }
        }
        if (value.component_count > value.numbers.size()) {
            failure = EvalDiagnostic(
                node, "node '" + node.id + "' output port '" + port.id +
                          "' declares more components than the value holds",
                port.id);
            return false;
        }
    }
    for (const auto& [port, value] : outputs) {
        (void)value;
        if (declared_ports.count(port) == 0u) {
            failure = EvalDiagnostic(
                node, "node '" + node.id +
                          "' produced undeclared output port '" + port + "'",
                port);
            return false;
        }
    }
    return true;
}

bool EvaluateNode(const GraphSnapshot& snapshot, const NodeDefinition& node,
                  const std::map<std::string, OutputValues>& evaluated,
                  const EvaluationContext& context, OutputValues& outputs,
                  Diagnostic& failure) {
    const auto param = [&](std::string_view name) -> const ParamValue* {
        const auto found =
            node.params.find(std::string(name.data(), name.size()));
        return found == node.params.end() ? nullptr : &found->second;
    };
    const auto input = [&](std::string_view port) -> const EvaluationValue* {
        for (const auto& connection : node.inputs) {
            if (std::string_view(connection.port.data(),
                                 connection.port.size()) == port) {
                return FindInputValue(
                    evaluated, connection,
                    std::string(port.data(), port.size()));
            }
        }
        return nullptr;
    };

    // Dispatch registered authoring/compiler implementations by the complete
    // operator id/version pair before consulting the built-in reference
    // implementations. This lets an extension supply a new semantic version of
    // a familiar operator id without accidentally running the built-in
    // behavior for that id.
    const auto registered = RegisteredImplementations().find(
        ImplementationKey(node.operator_id, node.operator_version));
    if (registered != RegisteredImplementations().end()) {
        Diagnostic implementation_failure;
        if (!registered->second(snapshot, node, evaluated, context, outputs,
                                implementation_failure)) {
            failure = implementation_failure;
            if (failure.message.empty()) {
                failure = EvalDiagnostic(
                    node, "registered implementation failed for operator '" +
                              node.operator_id + "@" +
                              node.operator_version.ToString() + "'");
            } else {
                if (failure.code == DiagnosticCode::ParseError) {
                    failure.code = DiagnosticCode::EvaluationFailure;
                }
                failure.severity = DiagnosticSeverity::Error;
                if (failure.source.node_id.empty()) {
                    failure.source.node_id = node.id;
                }
                if (failure.source.operator_id.empty()) {
                    failure.source.operator_id = node.operator_id;
                }
            }
            return false;
        }
        return true;
    }

    const std::string& op = node.operator_id;
    if (op == "nw.math.scalar_const") {
        outputs["out"] = MakeScalar(param("value")->number);
        return true;
    }
    if (op == "nw.math.vec2_const" || op == "nw.math.vec3_const" ||
        op == "nw.math.vec4_const") {
        const ParamValue* value = param("value");
        EvaluationValue out;
        out.type = LogicalType::Vector;
        out.residency = Residency::Cpu;
        out.component_count = value->component_count;
        const auto expected = ExpectedComponentCount(value->type);
        const std::uint32_t limit =
            expected.has_value()
                ? std::min(*expected, value->component_count)
                : 0u;
        for (std::uint32_t i = 0; i < limit; ++i) {
            out.numbers[i] = value->components[i];
        }
        outputs["out"] = out;
        return true;
    }
    if (op == "nw.math.mat4_const") {
        const ParamValue* value = param("value");
        EvaluationValue out;
        out.type = LogicalType::Matrix;
        out.residency = Residency::Cpu;
        out.component_count = value->component_count;
        const auto expected = ExpectedComponentCount(value->type);
        const std::uint32_t limit =
            expected.has_value()
                ? std::min(*expected, value->component_count)
                : 0u;
        for (std::uint32_t i = 0; i < limit; ++i) {
            out.numbers[i] = value->components[i];
        }
        outputs["out"] = out;
        return true;
    }
    if (op == "nw.math.add") {
        outputs["out"] = MakeScalar(input("a")->numbers[0] +
                                    input("b")->numbers[0]);
        return true;
    }
    if (op == "nw.math.mul") {
        outputs["out"] = MakeScalar(input("a")->numbers[0] *
                                    input("b")->numbers[0]);
        return true;
    }
    if (op == "nw.math.sin") {
        outputs["out"] = MakeScalar(std::sin(input("x")->numbers[0]));
        return true;
    }
    if (op == "nw.math.clamp01") {
        outputs["out"] = MakeScalar(
            std::clamp(input("x")->numbers[0], 0.0, 1.0));
        return true;
    }
    if (op == "nw.math.vec4_scale") {
        const EvaluationValue* value = input("v");
        const double scale = input("s")->numbers[0];
        outputs["out"] = MakeVector({value->numbers[0] * scale,
                                     value->numbers[1] * scale,
                                     value->numbers[2] * scale,
                                     value->numbers[3] * scale});
        return true;
    }
    if (op == "nw.math.vec4_split") {
        const EvaluationValue* value = input("v");
        outputs["x"] = MakeScalar(value->numbers[0]);
        outputs["y"] = MakeScalar(value->numbers[1]);
        outputs["z"] = MakeScalar(value->numbers[2]);
        outputs["w"] = MakeScalar(value->numbers[3]);
        return true;
    }
    if (op == "nw.math.dot") {
        const EvaluationValue* a = input("a");
        const EvaluationValue* b = input("b");
        outputs["out"] = MakeScalar(a->numbers[0] * b->numbers[0] +
                                    a->numbers[1] * b->numbers[1] +
                                    a->numbers[2] * b->numbers[2]);
        return true;
    }
    if (op == "nw.control.smoothstep") {
        const double e0 = input("edge0")->numbers[0];
        const double e1 = input("edge1")->numbers[0];
        const double x = input("x")->numbers[0];
        double t = (e1 == e0) ? (x < e0 ? 0.0 : 1.0) : (x - e0) / (e1 - e0);
        t = std::clamp(t, 0.0, 1.0);
        outputs["out"] = MakeScalar(t * t * (3.0 - 2.0 * t));
        return true;
    }
    if (op == "nw.control.seed") {
        if (node.seed.behavior == SeedBehavior::Explicit &&
            node.seed.has_explicit_seed) {
            // Explicit seeds are semantic authoring values. Preserve them
            // exactly instead of normalizing through the derived-seed range.
            outputs["out"] =
                MakeScalar(static_cast<double>(node.seed.explicit_seed));
        } else {
            outputs["out"] = MakeScalar(
                UnitFromU64(DeriveSeed(snapshot, node, context)));
        }
        return true;
    }
    if (op == "nw.control.image_cpu_passthrough") {
        outputs["out"] = *input("image");
        outputs["out"].residency = Residency::Cpu;
        return true;
    }
    if (op == "nw.proc.hash_noise") {
        CanonicalWriter writer;
        writer.String("nwgraph.hash-noise.v1");
        writer.String(snapshot.StructuralHash(node.id));
        writer.U64(DeriveSeed(snapshot, node, context));
        writer.F64(input("seed")->numbers[0]);
        const auto digest = Sha256Bytes(writer.bytes().data(),
                                        writer.bytes().size());
        outputs["out"] = MakeScalar(UnitFromBytes(digest, 0u));
        return true;
    }
    if (op == "nw.proc.value_noise") {
        const EvaluationValue* position = input("position");
        const std::uint32_t x = static_cast<std::uint32_t>(
            static_cast<std::int64_t>(std::floor(position->numbers[0] * 16.0)));
        const std::uint32_t y = static_cast<std::uint32_t>(
            static_cast<std::int64_t>(std::floor(position->numbers[1] * 16.0)));
        const std::uint32_t z = static_cast<std::uint32_t>(
            static_cast<std::int64_t>(std::floor(position->numbers[2] * 16.0)));
        const std::uint32_t hash = HashU32(
            x ^ static_cast<std::uint32_t>(DeriveSeed(snapshot, node, context)),
            y, z);
        outputs["out"] = MakeScalar(static_cast<double>(hash) /
                                    4294967296.0);
        return true;
    }
    if (op == "nw.proc.checker") {
        const EvaluationValue* uv = input("uv");
        const double scale = input("scale")->numbers[0];
        const auto cx = static_cast<std::int64_t>(
            std::floor(uv->numbers[0] * scale));
        const auto cy = static_cast<std::int64_t>(
            std::floor(uv->numbers[1] * scale));
        outputs["out"] = MakeScalar(((cx + cy) & 1ll) == 0ll ? 0.0 : 1.0);
        return true;
    }
    if (op == "nw.proc.palette") {
        const double t = input("t")->numbers[0];
        outputs["out"] = MakeVector(
            {0.5 + 0.5 * std::cos(6.283185307179586 * (t + 0.00)),
             0.5 + 0.5 * std::cos(6.283185307179586 * (t + 0.33)),
             0.5 + 0.5 * std::cos(6.283185307179586 * (t + 0.67))});
        return true;
    }
    if (op == "nw.curve.keyframes") {
        EvaluationValue curve;
        curve.type = LogicalType::Curve;
        curve.residency = Residency::Cpu;
        const CurveKeyParseResult parsed = ParseCurveKeys(param("keys")->text);
        if (!parsed.ok) {
            failure = EvalDiagnostic(node, parsed.error);
            return false;
        }
        curve.numbers[0] = static_cast<double>(parsed.keys.size());
        curve.component_count = 1u;
        for (const auto& [time, value] : parsed.keys) {
            curve.samples.push_back(time);
            curve.samples.push_back(value);
        }
        curve.text = param("keys")->text;
        curve.interpolation = param("interpolation")->text;
        outputs["out"] = std::move(curve);
        return true;
    }
    if (op == "nw.curve.sample") {
        const EvaluationValue* curve = input("curve");
        const bool step = curve->interpolation == "step";
        outputs["out"] = MakeScalar(
            SampleCurve(curve->samples, input("t")->numbers[0], step));
        return true;
    }
    if (op == "nw.scene.flat") {
        const std::string& entries = param("entries")->text;
        std::size_t count = 0;
        if (!entries.empty()) {
            count = 1u;
            for (char c : entries) {
                if (c == ';') {
                    ++count;
                }
            }
        }
        EvaluationValue scene = MakeText(LogicalType::SceneTable, entries);
        scene.component_count = 1u;
        scene.numbers[0] = static_cast<double>(count);
        outputs["out"] = std::move(scene);
        return true;
    }
    if (op == "nw.camera.perspective") {
        EvaluationValue camera = MakeText(LogicalType::Camera,
                                          "camera:perspective");
        camera.component_count = 4u;
        camera.numbers[0] = param("fov_degrees")->number;
        camera.numbers[1] = param("aspect")->number;
        camera.numbers[2] = param("near")->number;
        camera.numbers[3] = param("far")->number;
        outputs["out"] = std::move(camera);
        return true;
    }
    if (op == "nw.light.directional") {
        const ParamValue* direction = param("direction");
        const ParamValue* color = param("color");
        EvaluationValue light = MakeText(LogicalType::Light,
                                         "light:directional");
        light.component_count = 6u;
        for (std::uint32_t i = 0; i < 3u; ++i) {
            light.numbers[i] = direction->components[i];
            light.numbers[3u + i] = color->components[i];
        }
        if (node.operator_version == SemanticVersion{3, 0, 0} || node.operator_version == SemanticVersion{4, 0, 0}) {
            outputs["out"] = MakeText(LogicalType::Light, op + ":" + snapshot.StructuralHash(node.id));
            return true;
        }
        if (node.operator_version == SemanticVersion{2, 0, 0}) {
            light.text = "light:directional.raster.v2";
            light.component_count = 10u;
            const ParamValue* ambient = param("ambient");
            for (std::uint32_t i = 0; i < 3u; ++i) {
                light.numbers[6u + i] = ambient->components[i];
            }
            light.numbers[9u] = param("amplitude")->number;
        }
        outputs["out"] = std::move(light);
        return true;
    }
    if (op == "nw.material.describe") {
        const EvaluationValue* color = input("base_color");
        EvaluationValue material = MakeText(LogicalType::Material,
                                            "material:pbr");
        material.component_count = 7u;
        for (std::uint32_t i = 0; i < 4u; ++i) {
            material.numbers[i] = color->numbers[i];
        }
        material.numbers[4] = input("roughness")->numbers[0];
        material.numbers[5] = param("metallic")->number;
        material.numbers[6] = param("specular")->number;
        outputs["out"] = std::move(material);
        return true;
    }
    if (op == "nw.material.standard") {
        EvaluationValue material = MakeText(LogicalType::Material,
                                            "material:standard");
        material.component_count = 7u;
        const ParamValue* color = param("base_color");
        for (std::uint32_t i = 0; i < 4u; ++i) {
            material.numbers[i] = color->components[i];
        }
        material.numbers[4] = param("roughness")->number;
        material.numbers[5] = param("metallic")->number;
        material.numbers[6] = param("specular")->number;
        outputs["out"] = std::move(material);
        return true;
    }
    if (op == "nw.texture.noise2d") {
        CanonicalWriter writer;
        writer.String("nwgraph.noise2d-recipe.v1");
        writer.String(snapshot.StructuralHash(node.id));
        writer.U64(static_cast<std::uint64_t>(param("seed")->integer));
        writer.U64(static_cast<std::uint64_t>(param("width")->integer));
        writer.U64(static_cast<std::uint64_t>(param("height")->integer));
        writer.U64(static_cast<std::uint64_t>(param("octaves")->integer));
        writer.F64(param("scale")->number);
        writer.F64(param("lacunarity")->number);
        writer.F64(param("gain")->number);
        writer.String(param("format")->text);
        const auto digest = Sha256Bytes(writer.bytes().data(),
                                        writer.bytes().size());
        EvaluationValue texture = MakeText(
            LogicalType::TextureRecipe,
            "noise2d-recipe:sha256:v1:" +
                HexBytes(digest.data(), digest.size()),
            Residency::Logical);
        texture.component_count = 3u;
        texture.numbers[0] = static_cast<double>(param("width")->integer);
        texture.numbers[1] = static_cast<double>(param("height")->integer);
        texture.numbers[2] = static_cast<double>(param("seed")->integer);
        outputs["out"] = std::move(texture);
        return true;
    }
    if (op == "nw.mesh.torus") {
        EvaluationValue mesh = MakeText(LogicalType::MeshRecipe,
                                        "mesh-recipe:torus",
                                        Residency::Logical);
        mesh.component_count = 2u;
        mesh.numbers[0] = static_cast<double>(
            param("major_segments")->integer *
            param("minor_segments")->integer);
        mesh.numbers[1] = static_cast<double>(
            param("major_segments")->integer *
            param("minor_segments")->integer * 6);
        outputs["out"] = std::move(mesh);
        return true;
    }
    if (op == "nw.mesh.assembly" || op == "nw.mesh.fragments" || op == "nw.mesh.subdivided_shell" || op == "nw.texture.render_once") {
        const LogicalType type = op == "nw.texture.render_once"
            ? LogicalType::TextureRecipe : LogicalType::MeshRecipe;
        outputs["out"] = MakeText(type, op + ":" + snapshot.StructuralHash(node.id), Residency::Logical);
        return true;
    }
    if (op == "nw.mesh.box" || op == "nw.mesh.subdivide") {
        EvaluationValue mesh = MakeText(LogicalType::MeshRecipe,
            "mesh-recipe:" + snapshot.StructuralHash(node.id), Residency::Logical);
        double faces = 0.0;
        if (op == "nw.mesh.box") {
            const auto& t = param("tessellation")->components;
            faces = 2.0 * (t[0] * t[1] + t[0] * t[2] + t[1] * t[2]);
        } else {
            faces = input("mesh")->numbers[1] / 6.0;
            for (std::int64_t i = 0; i < param("iterations")->integer; ++i) faces *= 4.0;
        }
        mesh.component_count = 2u;
        mesh.numbers[0] = faces + 2.0;
        mesh.numbers[1] = faces * 6.0;
        outputs["out"] = std::move(mesh);
        return true;
    }
    if (op == "nw.texture.channels15" || op == "nw.texture.ramp15" || IsWork15Filter(op) || IsJoinedWork15(op) ||
        op == "nw.mesh.displaced_pair" || op == "nw.mesh.section_surface" ||
        op == "nw.mesh.indexed_cage" ||
        op == "nw.scene.repeated_affine" || op == "nw.camera.tracked") {
        const auto& port = snapshot.OutputContract(node.id)->front();
        outputs["out"] = MakeText(port.type, op + ":" + snapshot.StructuralHash(node.id), port.residency);
        return true;
    }
    if (op == "nw.texture.layered" || op == "nw.scene.affine" ||
        op == "nw.camera.fixed" || op == "nw.light.point" ||
        op == "nw.material.raster_pass") {
        const LogicalType type = op == "nw.texture.layered" ? LogicalType::TextureRecipe
            : op == "nw.scene.affine" ? LogicalType::SceneTable
            : op == "nw.camera.fixed" ? LogicalType::Camera
            : op == "nw.light.point" ? LogicalType::Light : LogicalType::Material;
        outputs["out"] = MakeText(type, op + ":" + snapshot.StructuralHash(node.id),
            op == "nw.texture.layered" ? Residency::Logical : Residency::Cpu);
        return true;
    }
    if (op == "nw.scene.instances") {
        EvaluationValue scene = MakeText(LogicalType::SceneTable,
                                         "scene:instances");
        scene.component_count = 2u;
        scene.numbers[0] = static_cast<double>(param("count")->integer);
        scene.numbers[1] = static_cast<double>(param("seed")->integer);
        outputs["out"] = std::move(scene);
        return true;
    }
    if (op == "nw.camera.curve") {
        const CurveKeyParseResult parsed = ParseCurveKeys(param("keys")->text);
        if (!parsed.ok) {
            failure = EvalDiagnostic(node, parsed.error);
            return false;
        }
        EvaluationValue camera = MakeText(LogicalType::Camera,
                                          "camera:curve");
        camera.component_count = 4u;
        camera.numbers[0] = param("fov_degrees")->number;
        camera.numbers[1] = param("aspect")->number;
        camera.numbers[2] = param("near")->number;
        camera.numbers[3] = param("far")->number;
        camera.text += ":" + param("keys")->text;
        outputs["out"] = std::move(camera);
        return true;
    }
    if (op == "nw.animation.twist") {
        EvaluationValue animation = MakeText(LogicalType::Curve,
                                             "animation:twist");
        animation.component_count = 1u;
        animation.numbers[0] = param("max_twist_degrees")->number;
        outputs["out"] = std::move(animation);
        return true;
    }
    if (op == "nw.shader.vec4_const") {
        const ParamValue* value = param("value");
        std::ostringstream text;
        text << "vec4(";
        const std::uint32_t limit =
            std::min<std::uint32_t>(4u, value->component_count);
        for (std::uint32_t i = 0; i < limit; ++i) {
            if (i != 0) text << ", ";
            text << ShaderNumberText(value->components[i]);
        }
        text << ")";
        outputs["out"] =
            MakeText(LogicalType::ShaderExpr, text.str(), Residency::Logical);
        return true;
    }
    if (op == "nw.shader.expr") {
        outputs["out"] = MakeText(LogicalType::ShaderExpr,
                                  param("expression")->text,
                                  Residency::Logical);
        return true;
    }
    if (op == "nw.shader.film") {
        outputs["out"] = MakeText(LogicalType::ShaderExpr,
                                  snapshot.StructuralHash(node.id),
                                  Residency::Logical);
        return true;
    }
    if (op == "nw.shader.add" || op == "nw.shader.mul") {
        const std::string symbol = op == "nw.shader.add" ? " + " : " * ";
        outputs["out"] = MakeText(
            LogicalType::ShaderExpr,
            "(" + input("a")->text + symbol + input("b")->text + ")",
            Residency::Logical);
        return true;
    }
    if (op == "nw.shader.mix") {
        outputs["out"] = MakeText(
            LogicalType::ShaderExpr,
            "mix(" + input("a")->text + ", " + input("b")->text + ", " +
                ShaderNumberText(param("factor")->number) + ")",
            Residency::Logical);
        return true;
    }
    if (op == "nw.texture.procedural") {
        CanonicalWriter writer;
        writer.String("nwgraph.texture-recipe.v1");
        writer.String(snapshot.StructuralHash(node.id));
        writer.U64(static_cast<std::uint64_t>(param("seed")->integer));
        writer.U64(static_cast<std::uint64_t>(param("width")->integer));
        writer.U64(static_cast<std::uint64_t>(param("height")->integer));
        writer.String(param("format")->text);
        const auto digest = Sha256Bytes(writer.bytes().data(),
                                        writer.bytes().size());
        EvaluationValue texture = MakeText(
            LogicalType::TextureRecipe,
            "texture-recipe:sha256:v1:" + HexBytes(digest.data(),
                                                    digest.size()),
            Residency::Logical);
        texture.component_count = 3u;
        texture.numbers[0] = static_cast<double>(param("width")->integer);
        texture.numbers[1] = static_cast<double>(param("height")->integer);
        texture.numbers[2] = static_cast<double>(param("seed")->integer);
        outputs["out"] = std::move(texture);
        return true;
    }
    if (op == "nw.buffer.recipe") {
        EvaluationValue buffer = MakeText(
            LogicalType::BufferRecipe,
            "buffer-recipe:" + param("format")->text, Residency::Logical);
        buffer.component_count = 1u;
        buffer.numbers[0] = static_cast<double>(param("bytes")->integer);
        outputs["out"] = std::move(buffer);
        return true;
    }
    if (op == "nw.mesh.recipe") {
        EvaluationValue mesh = MakeText(LogicalType::MeshRecipe,
                                        "mesh-recipe:procedural",
                                        Residency::Logical);
        mesh.component_count = 2u;
        mesh.numbers[0] = static_cast<double>(param("vertices")->integer);
        mesh.numbers[1] = static_cast<double>(param("indices")->integer);
        outputs["out"] = std::move(mesh);
        return true;
    }
    if (op == "nw.residency.upload_texture" ||
        op == "nw.residency.upload_buffer" ||
        op == "nw.residency.upload_mesh" ||
        op == "nw.residency.generate_texture" ||
        op == "nw.residency.generate_mesh") {
        const char* port = (op == "nw.residency.upload_texture" ||
                            op == "nw.residency.generate_texture")
                               ? "texture"
                               : op == "nw.residency.upload_buffer" ? "buffer"
                                                                    : "mesh";
        outputs["out"] = *input(port);
        outputs["out"].residency = Residency::Gpu;
        return true;
    }
    if (op == "nw.residency.generate_instances") {
        outputs["out"] = *input("scene");
        outputs["out"].residency = Residency::Gpu;
        return true;
    }
    if (op == "nw.residency.gpu_to_cpu" ||
        op == "nw.residency.cpu_to_gpu") {
        outputs["out"] = *input("image");
        outputs["out"].residency =
            op == "nw.residency.gpu_to_cpu" ? Residency::Cpu : Residency::Gpu;
        return true;
    }
    if (op == "nw.readback.scalar") {
        const EvaluationValue* image = input("image");
        outputs["value"] = MakeScalar(image->numbers[0]);
        return true;
    }
    if (op == "nw.render.fullscreen" || op == "nw.render.film") {
        outputs["image"] = ImageOracle(snapshot, node, "image", evaluated);
        return true;
    }
    if (op == "nw.render.gbuffer") {
        outputs["color"] = ImageOracle(snapshot, node, "color", evaluated);
        outputs["normals"] = ImageOracle(snapshot, node, "normals", evaluated);
        return true;
    }
    if (op == "nw.render.composite") {
        outputs["out"] = ImageOracle(snapshot, node, "out", evaluated);
        return true;
    }
    if (op == "nw.render.instanced" || op == "nw.render.raster_passes" || op == "nw.render.multipart" || op == "nw.render.retained_passes") {
        outputs["image"] = ImageOracle(snapshot, node, "image", evaluated);
        return true;
    }
    if (op == "nw.post.bloom" || op == "nw.post.tonemap") {
        outputs["out"] = ImageOracle(snapshot, node, "out", evaluated);
        return true;
    }
    if (op == "nw.render.present") {
        outputs["out"] = ImageOracle(snapshot, node, "out", evaluated);
        return true;
    }
    if (op == "nw.particles.system" || op == "nw.feedback.image") {
        // External previous-tick state is read here; the current-tick state is
        // written into the caller-provided next-state map and becomes visible
        // only after the whole simulation tick commits.
        const std::string state_type =
            node.history ? node.history->state_type : std::string();
        const ParsedHistoryInitial initial = ParseHistoryInitial(
            node.history ? node.history->initial_value : std::string());
        const std::map<std::string, std::string>& fields = initial.fields;
        std::uint64_t count = 0u;
        std::uint64_t width = 0u;
        std::uint64_t height = 0u;
        std::uint32_t values_per_element = 0u;
        if (state_type == "nw.particles.v1") {
            values_per_element = 5u;
            count = HistoryFieldU64(
                fields, "count",
                param("count") ? static_cast<std::uint64_t>(
                                     param("count")->integer)
                               : 8u);
            if (count == 0u) count = 1u;
            width = HistoryFieldU64(
                fields, "width",
                param("width") ? static_cast<std::uint64_t>(
                                     param("width")->integer)
                               : 16u);
            height = HistoryFieldU64(
                fields, "height",
                param("height") ? static_cast<std::uint64_t>(
                                      param("height")->integer)
                                : 8u);
            if (width == 0u) width = 1u;
            if (height == 0u) height = 1u;
        } else {
            values_per_element = 4u;
            width = HistoryFieldU64(
                fields, "width",
                param("width") ? static_cast<std::uint64_t>(
                                     param("width")->integer)
                               : 16u);
            height = HistoryFieldU64(
                fields, "height",
                param("height") ? static_cast<std::uint64_t>(
                                      param("height")->integer)
                                : 8u);
            if (width == 0u) width = 1u;
            if (height == 0u) height = 1u;
            count = width * height;
        }
        std::vector<double> values;
        if (initial.explicit_values &&
            initial.values.size() !=
                static_cast<std::size_t>(count) * values_per_element) {
            failure = EvalDiagnostic(
                node, "History initial value array length " +
                          std::to_string(initial.values.size()) +
                          " does not match the declared state layout " +
                          std::to_string(
                              static_cast<std::size_t>(count) *
                              values_per_element));
            return false;
        }
        if (context.previous_history_state.count(node.id) != 0u) {
            values =
                context.previous_history_state.at(node.id).samples;
        }
        if (values.size() !=
            static_cast<std::size_t>(count) * values_per_element) {
            const std::size_t expected_values =
                static_cast<std::size_t>(count) * values_per_element;
            if (initial.explicit_values) {
                values = initial.values;
            } else {
                values.assign(expected_values, 0.0);
            }
            const std::string mode = [&]() {
                const auto found = fields.find("mode");
                return found == fields.end() ? std::string("seeded")
                                             : found->second;
            }();
            if (!initial.explicit_values && mode != "zero") {
                const std::uint64_t seed = HistoryFieldU64(
                    fields, "seed",
                    param("seed") ? static_cast<std::uint64_t>(
                                        param("seed")->integer)
                                  : 0u);
                if (state_type == "nw.particles.v1") {
                    const double velocity = HistoryFieldDouble(
                        fields, "initial_velocity",
                        param("initial_velocity")
                            ? param("initial_velocity")->number
                            : 1.0);
                    for (std::uint64_t index = 0u; index < count; ++index) {
                        const std::size_t base =
                            static_cast<std::size_t>(index) * 5u;
                        const double speed =
                            velocity *
                            (0.5 + 0.5 * HistoryUnitHash({seed, index, 4u}));
                        const double direction_x =
                            2.0 * HistoryUnitHash({seed, index, 3u}) - 1.0;
                        const double direction_y =
                            2.0 * HistoryUnitHash({seed, index, 5u}) - 1.0;
                        values[base] = HistoryUnitHash({seed, index, 1u});
                        values[base + 1u] =
                            HistoryUnitHash({seed, index, 2u});
                        values[base + 2u] = speed * direction_x;
                        values[base + 3u] = speed * direction_y;
                        values[base + 4u] = 0.0;
                    }
                } else {
                    for (std::size_t index = 0u; index < values.size();
                         ++index) {
                        values[index] =
                            HistoryUnitHash({seed, index, 7u}) * 0.01;
                    }
                }
            }
        }
        const std::uint64_t tick = context.simulation_tick;
        if (state_type == "nw.particles.v1") {
            const double gravity = HistoryFieldDouble(
                fields, "gravity",
                param("gravity") ? param("gravity")->number : -0.5);
            const double dt = 1.0 / 120.0;
            for (std::uint64_t index = 0u; index < count; ++index) {
                const std::size_t base =
                    static_cast<std::size_t>(index) * 5u;
                double x = values[base];
                double y = values[base + 1u];
                double vx = values[base + 2u];
                double vy = values[base + 3u];
                double age = values[base + 4u];
                vy += gravity * dt;
                x += vx * dt;
                y += vy * dt;
                age += 1.0;
                if (x < 0.0 || x >= static_cast<double>(width)) {
                    vx = -vx;
                    x = std::min(std::max(x, 0.0),
                                 static_cast<double>(width - 1u));
                }
                if (y < 0.0 || y >= static_cast<double>(height)) {
                    vy = -vy;
                    y = std::min(std::max(y, 0.0),
                                 static_cast<double>(height - 1u));
                }
                values[base] = x;
                values[base + 1u] = y;
                values[base + 2u] = vx;
                values[base + 3u] = vy;
                values[base + 4u] = age;
            }
        } else {
            const double decay = HistoryFieldDouble(
                fields, "decay",
                param("decay") ? param("decay")->number : 0.95);
            const double gain = HistoryFieldDouble(
                fields, "gain",
                param("gain") ? param("gain")->number : 0.5);
            const std::uint64_t seed = HistoryFieldU64(
                fields, "seed",
                param("seed") ? static_cast<std::uint64_t>(
                                    param("seed")->integer)
                              : 0u);
            for (std::uint64_t y = 0u; y < height; ++y) {
                for (std::uint64_t x = 0u; x < width; ++x) {
                    const std::size_t base =
                        static_cast<std::size_t>(y * width + x) * 4u;
                    const double injection =
                        HistoryUnitHash({seed, tick, x, y, 11u});
                    values[base] =
                        decay * values[base] + gain * injection;
                    values[base + 1u] =
                        decay * values[base + 1u] +
                        gain * (1.0 - injection);
                    values[base + 2u] =
                        decay * values[base + 2u] +
                        gain * (0.5 + 0.5 * injection);
                    values[base + 3u] = 1.0;
                }
            }
        }
        EvaluationValue current;
        current.type = LogicalType::RenderImage;
        current.residency = Residency::Gpu;
        current.component_count = static_cast<std::uint32_t>(
            std::min<std::size_t>(4u, values.size()));
        for (std::uint32_t i = 0; i < current.component_count; ++i) {
            current.numbers[i] = NormalizeZero(values[i]);
        }
        current.samples = values;
        current.text = "history:" + node.operator_id + ":tick=" +
                       std::to_string(tick);
        outputs["out"] = current;
        if (context.next_history_state != nullptr) {
            (*context.next_history_state)[node.id] = current;
        }
        return true;
    }
    if (op.rfind("nw.film.", 0) == 0) {
        const auto* contract = snapshot.OutputContract(node.id);
        if (contract && contract->size() == 1 && contract->front().id == "out") {
            const auto type = contract->front().type;
            if (type >= LogicalType::FilmClock && type <= LogicalType::FilmComposition) {
                // Canonical structural identity only. Resolving external sources
                // and rendering are the composition exporter's responsibility.
                EvaluationValue value;
                value.type = type;
                value.residency = Residency::Logical;
                value.text = snapshot.StructuralHash(node.id);
                outputs["out"] = std::move(value);
                return true;
            }
        }
    }
    if (op.rfind("nw.geom.", 0) == 0) {
        // Geometry evaluation is an authoring/compiler oracle.  The concrete
        // signed-distance surface is produced by the backend-neutral recipe;
        // this reference path records a deterministic structural fingerprint
        // so seed and CSG identity tests can compare complete recipes.
        std::vector<const EvaluationValue*> inputs;
        if (op == "nw.geom.library" || op == "nw.geom.union" || op == "nw.geom.intersection" ||
            op == "nw.geom.subtract" || op == "nw.geom.smooth_union") {
            if (const EvaluationValue* a = input("a")) inputs.push_back(a);
            if (const EvaluationValue* b = input("b")) inputs.push_back(b);
        } else if (const EvaluationValue* child = input("child")) {
            inputs.push_back(child);
        }
        outputs["out"] = GeometryRecipe(node, inputs);
        return true;
    }

    failure = EvalDiagnostic(node,
                             "no CPU reference implementation for operator '" +
                                 op + "'");
    return false;
}

} // namespace

std::string EvaluationValue::CanonicalText() const {
    std::ostringstream out;
    out << "type=" << ToString(type) << ";residency=" << ToString(residency)
        << ";";
    if (component_count == 0u) {
        out << "components=0";
    } else {
        const std::uint32_t safe_count = std::min<std::uint32_t>(
            component_count, static_cast<std::uint32_t>(numbers.size()));
        out << "components=" << component_count << ";values=";
        for (std::uint32_t i = 0; i < safe_count; ++i) {
            if (i != 0) {
                out << ",";
            }
            out << CanonicalEvalNumber(numbers[i]);
        }
    }
    if (!text.empty()) {
        out << ";text=" << text;
    }
    if (!interpolation.empty()) {
        out << ";interpolation=" << interpolation;
    }
    if (!samples.empty()) {
        out << ";samples=";
        for (std::size_t i = 0; i < samples.size(); ++i) {
            if (i != 0) {
                out << ",";
            }
            out << CanonicalEvalNumber(samples[i]);
        }
    }
    return out.str();
}

std::uint64_t DeriveSeed(const GraphSnapshot& snapshot,
                         const NodeDefinition& node,
                         const EvaluationContext& context) {
    if (node.seed.behavior == SeedBehavior::None) {
        return 0u;
    }
    if (node.seed.behavior == SeedBehavior::Explicit) {
        return node.seed.explicit_seed;
    }
    CanonicalWriter writer;
    writer.String("nwgraph.seed.v1");
    if (node.seed.behavior == SeedBehavior::DerivedFromUpstream) {
        // Upstream-derived seeds must depend only on the declared upstream
        // closure and context. In particular they must not inherit the whole
        // graph's semantic digest: editing a disconnected node must not perturb
        // an unrelated procedural result or invalidate its cache entry.
        writer.String("derived-upstream");
        std::vector<NodeInput> inputs = node.inputs;
        std::sort(inputs.begin(), inputs.end(),
                  [](const NodeInput& a, const NodeInput& b) {
                      return a.port < b.port;
                  });
        writer.ListHeader(static_cast<std::uint32_t>(inputs.size()));
        for (const NodeInput& input : inputs) {
            writer.String(input.port);
            writer.String(snapshot.StructuralHash(input.source_node));
            writer.String(input.source_port);
        }
    } else if (node.seed.behavior == SeedBehavior::ExplicitNodeId) {
        // An explicitly supplied node id is semantic, but unrelated graph edits
        // must not perturb it. Bind the seed to that id and the referenced
        // node's own semantic identity only.
        writer.String("explicit-node-id");
        writer.String(node.seed.node_id);
        writer.String(snapshot.StructuralHash(node.seed.node_id));
    } else {
        writer.String(snapshot.semantic_digest());
        writer.String(snapshot.StructuralHash(node.id));
    }
    writer.String(ToString(node.seed.behavior));
    writer.U64(node.seed.explicit_seed);
    writer.String(node.seed.behavior == SeedBehavior::ExplicitNodeId
                      ? node.seed.node_id
                      : std::string());
    writer.U64(context.seed_base);
    const auto digest = Sha256Bytes(writer.bytes().data(),
                                    writer.bytes().size());
    std::uint64_t result = 0;
    for (std::size_t i = 0; i < 8u; ++i) {
        result = (result << 8u) | digest[i];
    }
    return result;
}

namespace {

std::string ComputeEvaluationIdentityImpl(
    const GraphSnapshot& snapshot, std::string_view node_id,
    std::map<std::string, std::string>& memo,
    std::set<std::string>& visiting) {
    const std::string id(node_id);
    const auto memo_it = memo.find(id);
    if (memo_it != memo.end()) {
        return memo_it->second;
    }
    const NodeDefinition* node = snapshot.FindNode(id);
    if (node == nullptr) {
        return std::string();
    }
    CanonicalWriter writer;
    writer.String("nwgraph.evaluation-identity.v1");
    writer.String(snapshot.StructuralHash(id));
    if (!visiting.insert(id).second) {
        // Seed references are not ordinary DAG edges. If an explicit node-id
        // seed chain loops, still produce a deterministic identity without
        // recursing forever.
        writer.String("seed-reference-cycle");
        writer.String(snapshot.semantic_digest());
        const auto digest =
            Sha256Bytes(writer.bytes().data(), writer.bytes().size());
        return HexBytes(digest.data(), digest.size());
    }
    if (node->seed.behavior == SeedBehavior::DerivedFromGraph) {
        writer.String(snapshot.semantic_digest());
    }
    if (node->seed.behavior == SeedBehavior::ExplicitNodeId) {
        writer.String(node->seed.node_id);
        writer.String(ComputeEvaluationIdentityImpl(
            snapshot, node->seed.node_id, memo, visiting));
    }
    std::vector<NodeInput> inputs = node->inputs;
    std::sort(inputs.begin(), inputs.end(),
              [](const NodeInput& a, const NodeInput& b) {
                  return a.port < b.port;
              });
    writer.ListHeader(static_cast<std::uint32_t>(inputs.size()));
    for (const NodeInput& input : inputs) {
        writer.String(input.port);
        writer.String(ComputeEvaluationIdentityImpl(
            snapshot, input.source_node, memo, visiting));
        writer.String(input.source_port);
    }
    visiting.erase(id);
    const auto digest =
        Sha256Bytes(writer.bytes().data(), writer.bytes().size());
    const std::string identity = HexBytes(digest.data(), digest.size());
    memo[id] = identity;
    return identity;
}

std::map<std::string, std::string> ComputeEvaluationIdentities(
    const GraphSnapshot& snapshot) {
    std::map<std::string, std::string> memo;
    std::set<std::string> visiting;
    for (const NodeDefinition& node : snapshot.nodes()) {
        ComputeEvaluationIdentityImpl(snapshot, node.id, memo, visiting);
    }
    return memo;
}

} // namespace

GraphEvaluator::GraphEvaluator(const GraphSnapshot& snapshot)
    : snapshot_(std::make_shared<GraphSnapshot>(snapshot)) {
    RebuildDependents();
}

GraphEvaluator::GraphEvaluator(std::shared_ptr<const GraphSnapshot> snapshot)
    : snapshot_(std::move(snapshot)) {
    if (!snapshot_) {
        snapshot_ = std::make_shared<GraphSnapshot>();
    }
    RebuildDependents();
}

void GraphEvaluator::RebuildDependents() {
    dependents_.clear();
    for (const auto& node : snapshot_->nodes()) {
        for (const auto& input : node.inputs) {
            auto& dependents = dependents_[input.source_node];
            if (std::find(dependents.begin(), dependents.end(), node.id) ==
                dependents.end()) {
                dependents.push_back(node.id);
            }
        }
    }
}

void GraphEvaluator::InvalidateClosure(
    const std::set<std::string>& node_ids) {
    std::set<std::string> closure;
    std::vector<std::string> stack(node_ids.begin(), node_ids.end());
    while (!stack.empty()) {
        const std::string current = stack.back();
        stack.pop_back();
        if (!closure.insert(current).second) {
            continue;
        }
        const auto found = dependents_.find(current);
        if (found != dependents_.end()) {
            for (const auto& dependent : found->second) {
                stack.push_back(dependent);
            }
        }
    }
    for (const auto& id : closure) {
        const auto found = entries_.find(id);
        if (found == entries_.end()) {
            continue;
        }
        for (auto& entry : found->second) {
            entry.invalid = true;
        }
    }
}

void GraphEvaluator::UpdateSnapshot(std::shared_ptr<const GraphSnapshot> snapshot) {
    if (!snapshot) {
        return;
    }
    const std::map<std::string, std::string> old_identities =
        snapshot_ ? ComputeEvaluationIdentities(*snapshot_)
                  : std::map<std::string, std::string>{};
    const std::map<std::string, std::string> new_identities =
        ComputeEvaluationIdentities(*snapshot);
    std::set<std::string> changed;
    for (const auto& node : snapshot->nodes()) {
        const auto old_it = old_identities.find(node.id);
        const auto new_it = new_identities.find(node.id);
        const std::string old_identity =
            old_it == old_identities.end() ? std::string() : old_it->second;
        const std::string new_identity =
            new_it == new_identities.end() ? std::string() : new_it->second;
        if (old_identity != new_identity) {
            changed.insert(node.id);
        }
    }
    if (snapshot_) {
        for (const auto& node : snapshot_->nodes()) {
            if (snapshot->FindNode(node.id) == nullptr) {
                entries_.erase(node.id);
            }
        }
    }
    snapshot_ = std::move(snapshot);
    RebuildDependents();
    InvalidateClosure(changed);
}

void GraphEvaluator::UpdateSnapshot(const GraphSnapshot& snapshot) {
    UpdateSnapshot(std::make_shared<GraphSnapshot>(snapshot));
}

void GraphEvaluator::ApplyInputChange(const std::string& node_id) {
    InvalidateClosure(std::set<std::string>{node_id});
}

void GraphEvaluator::CorruptCacheEntry(const std::string& node_id) {
    const auto found = entries_.find(node_id);
    if (found == entries_.end()) {
        return;
    }
    for (auto& entry : found->second) {
        entry.corrupt = true;
    }
}

bool GraphEvaluator::HasValidCacheEntry(const std::string& node_id) const {
    const auto found = entries_.find(node_id);
    if (found == entries_.end()) {
        return false;
    }
    for (const auto& entry : found->second) {
        if (!entry.invalid && !entry.corrupt) {
            return true;
        }
    }
    return false;
}

EvaluationResult GraphEvaluator::Evaluate(const EvaluationContext& context) {
    EvaluationResult result;
    if (HasFrameColorAuthoringSource(*snapshot_)) {
        result.diagnostics.push_back(MakeDiagnostic(DiagnosticCode::MissingImplementation,
                                                     kFrameColorAuthoringOnlyDiagnostic));
        return result;
    }
    const std::map<std::string, std::string> identities =
        ComputeEvaluationIdentities(*snapshot_);
    for (const std::string& node_id : snapshot_->topological_order()) {
        const NodeDefinition* node = snapshot_->FindNode(node_id);
        if (node == nullptr) {
            continue;
        }
        if (FrequencyRank(node->frequency) >
            FrequencyRank(context.frequency)) {
            continue;
        }
        bool missing_input = false;
        std::string missing_node;
        std::string missing_port;
        for (const auto& connection : node->inputs) {
            const auto source_it = result.values_by_node.find(
                connection.source_node);
            if (source_it == result.values_by_node.end() ||
                source_it->second.count(connection.source_port) == 0u) {
                missing_input = true;
                missing_node = connection.source_node;
                missing_port = connection.source_port;
                break;
            }
        }
        if (missing_input) {
            result.ok = false;
            result.diagnostics.push_back(EvalDiagnostic(
                *node, "evaluation is missing input value '" + missing_node +
                           "." + missing_port + "' for node '" + node->id +
                           "'"));
            return result;
        }
        const auto identity_it = identities.find(node_id);
        const std::string identity =
            identity_it == identities.end() ? snapshot_->StructuralHash(node_id)
                                            : identity_it->second;
        std::string key = identity + "|" + node_id + "|" +
                          std::string(ToString(node->frequency));
        if (node->frequency == Frequency::Frame) {
            key += "|frame=" + std::to_string(context.frame_index);
            key += "|time=" + NumberBitsHex(context.time_seconds);
        }
        key += "|seed=" + std::to_string(context.seed_base);

        CacheEntry* entry = nullptr;
        std::size_t entry_index = 0;
        const bool temporal = node->frequency == Frequency::History;
        auto& entries = entries_[node_id];
        if (!temporal) {
            for (std::size_t i = 0; i < entries.size(); ++i) {
                if (entries[i].key == key) {
                    entry = &entries[i];
                    entry_index = i;
                    break;
                }
            }
        }
        if (entry != nullptr && !entry->invalid && !entry->corrupt) {
            ++result.stats.hits;
            result.values_by_node[node_id] = entry->outputs;
            result.cache_hit_by_node[node_id] = true;
            continue;
        }
        if (entry != nullptr) {
            ++result.stats.misses;
            ++result.stats.regenerated;
        } else {
            ++result.stats.misses;
        }

        OutputValues outputs;
        Diagnostic failure;
        if (!EvaluateNode(*snapshot_, *node, result.values_by_node, context,
                          outputs, failure)) {
            result.ok = false;
            result.diagnostics.push_back(std::move(failure));
            return result;
        }
        if (!ValidateEvaluatedOutputContract(*snapshot_, *node, outputs,
                                             failure)) {
            result.ok = false;
            result.diagnostics.push_back(std::move(failure));
            return result;
        }
        std::string offending_port;
        std::string offending_field;
        if (!OutputValuesAreFinite(outputs, offending_port, offending_field)) {
            result.ok = false;
            result.diagnostics.push_back(EvalDiagnostic(
                *node,
                "evaluation of node '" + node->id +
                    "' produced a non-finite numeric result on output port '" +
                    offending_port + "' (" + offending_field + ")",
                offending_port));
            return result;
        }

        if (entry != nullptr && !temporal) {
            entries[entry_index].outputs = outputs;
            entries[entry_index].invalid = false;
            entries[entry_index].corrupt = false;
        } else if (!temporal) {
            CacheEntry created;
            created.key = key;
            created.outputs = outputs;
            entries.push_back(std::move(created));
        }
        result.values_by_node[node_id] = std::move(outputs);
        result.cache_hit_by_node[node_id] = false;
    }
    result.ok = true;
    return result;
}

CompilerAcceptance AcceptGraphForCompilation(
    const GraphDocument& document,
    const ObservedHardwareMetadata& observed,
    bool gpu_available,
    const OperatorRegistry& registry) {
    (void)gpu_available;
    CompilerAcceptance result;
    ValidationResult validation = ValidateGraphDocument(document, registry);
    result.diagnostics = validation.diagnostics;
    if (!validation.ok()) {
        return result;
    }
    const CapabilityProfileIdentity target = SelectTargetProfile(observed);
    if (validation.snapshot->profile().id != target.id ||
        validation.snapshot->profile().requirements_digest !=
            target.requirements_digest) {
        Diagnostic diagnostic = MakeDiagnostic(
            DiagnosticCode::CapabilityProfileDigestMismatch,
            "graph profile does not match the selected target capability "
            "profile");
        result.diagnostics.push_back(std::move(diagnostic));
        return result;
    }
    result.accepted = true;
    result.profile_id = target.id;
    result.requirements_digest = target.requirements_digest;
    result.semantic_digest = validation.snapshot->semantic_digest();
    return result;
}

AuthoringSession::AuthoringSession(OperatorRegistry registry)
    : registry_(std::move(registry)) {}

ValidationResult AuthoringSession::ApplyEdit(std::string_view text,
                                             std::string source_name) {
    ParseResult parsed = ParseGraphText(text, registry_, std::move(source_name));
    if (!parsed.document || HasErrors(parsed.diagnostics)) {
        last_diagnostics_ = parsed.diagnostics;
        ValidationResult result;
        result.diagnostics = std::move(parsed.diagnostics);
        return result;
    }
    ValidationResult validation =
        ValidateGraphDocument(*parsed.document, registry_);
    if (!validation.ok()) {
        last_diagnostics_ = validation.diagnostics;
        return validation;
    }
    // Marked source is structurally complete but deliberately non-executable.
    // The closed typed source validator owns this authoring snapshot.
    if (!HasFrameColorAuthoringSource(*validation.snapshot)) {
        // Publish only after the CPU reference evaluator accepts the complete
        // candidate graph. A graph that validates structurally but cannot evaluate
        // (for example a missing extension implementation or non-finite arithmetic)
        // must not replace the last valid immutable snapshot.
        GraphEvaluator evaluator(*validation.snapshot);
        EvaluationResult evaluation = evaluator.Evaluate(EvaluationContext{});
        if (!evaluation.ok) {
            std::vector<Diagnostic> diagnostics = validation.diagnostics;
            diagnostics.insert(diagnostics.end(), evaluation.diagnostics.begin(),
                               evaluation.diagnostics.end());
            validation.diagnostics = std::move(diagnostics);
            validation.snapshot.reset();
            last_diagnostics_ = validation.diagnostics;
            return validation;
        }
    }
    last_valid_ = std::make_shared<GraphSnapshot>(*validation.snapshot);
    last_layout_ = parsed.document->layout;
    last_diagnostics_ = validation.diagnostics;
    return validation;
}

std::vector<Diagnostic> ValidateCapabilityProfile(
    const CapabilityProfileIdentity& identity) {
    std::vector<Diagnostic> diagnostics;
    ValidateCapabilityIdentity(identity, diagnostics);
    return diagnostics;
}

} // namespace nw::graph
