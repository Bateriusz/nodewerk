#include "nwp_format.h"
#include "nwp_retained_v12_geometry_tables.h"
#include "film_transform_wire.h"
#include "mesh_half_edges.h"
#include "retained_shell_wire.h"
#include "retained_dots_wire.h"
#include "retained_spatial_wire.h"
#if NW_PACKAGE_AUDIO
#include "../audio/nwas_wire.h"
#include "../audio/trajectory_bank.h"
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
#include "film_scene_wire.h"
#include "film_glare_wire.h"
#if defined(NW_PACKAGE_FRAME_RESOLVE_TOOLS) && NW_PACKAGE_FRAME_RESOLVE_TOOLS && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
#include "nwp_frame_color_resolve.h"
#endif
#endif

#include <algorithm>
#include <bit>
#include <cctype>
#include <cmath>
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
#include <charconv>
#endif
#include <cstdio>
#include <cstring>
#include <deque>
#include <functional>
#include <limits>
#include <initializer_list>
#include <iterator>
#include <map>
#include <numeric>
#include <set>
#include <sstream>
#include <tuple>

#ifndef NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
#define NW06_COMPILE_INDEXED_INSTANCED_INDIRECT 1
#endif

#ifndef NW05_FROZEN_EMBEDDED_SPECIALIZATION
#define NW05_FROZEN_EMBEDDED_SPECIALIZATION 0
#endif
#ifndef NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
#define NW06_COMPILE_INDEXED_INSTANCED_INDIRECT 1
#endif
#ifndef NW06_COMPILE_GPU_INITIALIZATION
#define NW06_COMPILE_GPU_INITIALIZATION 1
#endif
#ifndef NW06_COMPILE_RDL12_TYPED_GEOMETRY_TABLES
#define NW06_COMPILE_RDL12_TYPED_GEOMETRY_TABLES 1
#endif
#define NW_NWP_CAN_READ_RGT1 (NW06_COMPILE_INDEXED_INSTANCED_INDIRECT && \
                             NW06_COMPILE_GPU_INITIALIZATION && NW06_COMPILE_RDL12_TYPED_GEOMETRY_TABLES)

namespace nw::package {

namespace {

// ---------------------------------------------------------------------------
// SHA-256 (portable, small, deterministic)
// ---------------------------------------------------------------------------

class Sha256 {
public:
    Sha256() { Reset(); }

    void Update(const std::uint8_t* data, std::size_t size) {
        for (std::size_t i = 0; i < size; ++i) {
            buffer_[buffer_size_++] = data[i];
            if (buffer_size_ == 64u) {
                Transform(buffer_);
                buffer_size_ = 0u;
            }
        }
        bit_length_ += static_cast<std::uint64_t>(size) * 8u;
    }

    std::array<std::uint8_t, 32> Final() {
        const std::uint64_t bit_length = bit_length_;
        buffer_[buffer_size_++] = 0x80u;
        if (buffer_size_ > 56u) {
            while (buffer_size_ < 64u) {
                buffer_[buffer_size_++] = 0u;
            }
            Transform(buffer_);
            buffer_size_ = 0u;
        }
        while (buffer_size_ < 56u) {
            buffer_[buffer_size_++] = 0u;
        }
        for (int shift = 56; shift >= 0; shift -= 8) {
            buffer_[buffer_size_++] =
                static_cast<std::uint8_t>((bit_length >> shift) & 0xffu);
        }
        Transform(buffer_);
        std::array<std::uint8_t, 32> result{};
        for (std::size_t i = 0; i < 8u; ++i) {
            result[i * 4u + 0u] =
                static_cast<std::uint8_t>((state_[i] >> 24) & 0xffu);
            result[i * 4u + 1u] =
                static_cast<std::uint8_t>((state_[i] >> 16) & 0xffu);
            result[i * 4u + 2u] =
                static_cast<std::uint8_t>((state_[i] >> 8) & 0xffu);
            result[i * 4u + 3u] =
                static_cast<std::uint8_t>(state_[i] & 0xffu);
        }
        return result;
    }

private:
    static std::uint32_t RotateRight(std::uint32_t value,
                                     std::uint32_t count) {
        return (value >> count) | (value << (32u - count));
    }

    void Reset() {
        state_[0] = 0x6a09e667u;
        state_[1] = 0xbb67ae85u;
        state_[2] = 0x3c6ef372u;
        state_[3] = 0xa54ff53au;
        state_[4] = 0x510e527fu;
        state_[5] = 0x9b05688cu;
        state_[6] = 0x1f83d9abu;
        state_[7] = 0x5be0cd19u;
        buffer_size_ = 0u;
        bit_length_ = 0u;
    }

    void Transform(const std::uint8_t* block) {
        static constexpr std::uint32_t k[64] = {
            0x428a2f98u, 0x71374491u, 0xb5c0fbcfu, 0xe9b5dba5u,
            0x3956c25bu, 0x59f111f1u, 0x923f82a4u, 0xab1c5ed5u,
            0xd807aa98u, 0x12835b01u, 0x243185beu, 0x550c7dc3u,
            0x72be5d74u, 0x80deb1feu, 0x9bdc06a7u, 0xc19bf174u,
            0xe49b69c1u, 0xefbe4786u, 0x0fc19dc6u, 0x240ca1ccu,
            0x2de92c6fu, 0x4a7484aau, 0x5cb0a9dcu, 0x76f988dau,
            0x983e5152u, 0xa831c66du, 0xb00327c8u, 0xbf597fc7u,
            0xc6e00bf3u, 0xd5a79147u, 0x06ca6351u, 0x14292967u,
            0x27b70a85u, 0x2e1b2138u, 0x4d2c6dfcu, 0x53380d13u,
            0x650a7354u, 0x766a0abbu, 0x81c2c92eu, 0x92722c85u,
            0xa2bfe8a1u, 0xa81a664bu, 0xc24b8b70u, 0xc76c51a3u,
            0xd192e819u, 0xd6990624u, 0xf40e3585u, 0x106aa070u,
            0x19a4c116u, 0x1e376c08u, 0x2748774cu, 0x34b0bcb5u,
            0x391c0cb3u, 0x4ed8aa4au, 0x5b9cca4fu, 0x682e6ff3u,
            0x748f82eeu, 0x78a5636fu, 0x84c87814u, 0x8cc70208u,
            0x90befffau, 0xa4506cebu, 0xbef9a3f7u, 0xc67178f2u};
        std::uint32_t w[64]{};
        for (std::size_t i = 0; i < 16u; ++i) {
            w[i] = (static_cast<std::uint32_t>(block[i * 4u + 0u]) << 24) |
                   (static_cast<std::uint32_t>(block[i * 4u + 1u]) << 16) |
                   (static_cast<std::uint32_t>(block[i * 4u + 2u]) << 8) |
                   static_cast<std::uint32_t>(block[i * 4u + 3u]);
        }
        for (std::size_t i = 16u; i < 64u; ++i) {
            const std::uint32_t s0 = RotateRight(w[i - 15u], 7u) ^
                                     RotateRight(w[i - 15u], 18u) ^
                                     (w[i - 15u] >> 3u);
            const std::uint32_t s1 = RotateRight(w[i - 2u], 17u) ^
                                     RotateRight(w[i - 2u], 19u) ^
                                     (w[i - 2u] >> 10u);
            w[i] = w[i - 16u] + s0 + w[i - 7u] + s1;
        }
        std::uint32_t a = state_[0];
        std::uint32_t b = state_[1];
        std::uint32_t c = state_[2];
        std::uint32_t d = state_[3];
        std::uint32_t e = state_[4];
        std::uint32_t f = state_[5];
        std::uint32_t g = state_[6];
        std::uint32_t h = state_[7];
        for (std::size_t i = 0; i < 64u; ++i) {
            const std::uint32_t s1 =
                RotateRight(e, 6u) ^ RotateRight(e, 11u) ^ RotateRight(e, 25u);
            const std::uint32_t ch = (e & f) ^ ((~e) & g);
            const std::uint32_t temp1 = h + s1 + ch + k[i] + w[i];
            const std::uint32_t s0 =
                RotateRight(a, 2u) ^ RotateRight(a, 13u) ^ RotateRight(a, 22u);
            const std::uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
            const std::uint32_t temp2 = s0 + maj;
            h = g;
            g = f;
            f = e;
            e = d + temp1;
            d = c;
            c = b;
            b = a;
            a = temp1 + temp2;
        }
        state_[0] += a;
        state_[1] += b;
        state_[2] += c;
        state_[3] += d;
        state_[4] += e;
        state_[5] += f;
        state_[6] += g;
        state_[7] += h;
    }

    std::uint32_t state_[8]{};
    std::uint8_t buffer_[64]{};
    std::size_t buffer_size_ = 0u;
    std::uint64_t bit_length_ = 0u;
};

std::string Hex(const std::uint8_t* data, std::size_t size) {
    static constexpr char kHex[] = "0123456789abcdef";
    std::string out;
    out.reserve(size * 2u);
    for (std::size_t i = 0; i < size; ++i) {
        out.push_back(kHex[(data[i] >> 4) & 0x0fu]);
        out.push_back(kHex[data[i] & 0x0fu]);
    }
    return out;
}

std::string JsonEscape(std::string_view text) {
    std::string out = "\"";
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
    out.push_back('"');
    return out;
}

void AddDiagnostic(std::vector<Diagnostic>& diagnostics, std::string code,
                   std::string message, std::string section = {},
                   std::uint64_t offset = 0, bool has_offset = false) {
    Diagnostic diagnostic;
    diagnostic.code = std::move(code);
    diagnostic.message = std::move(message);
    diagnostic.section = std::move(section);
    diagnostic.offset = offset;
    diagnostic.has_offset = has_offset;
    diagnostics.push_back(std::move(diagnostic));
}

bool HasErrors(const std::vector<Diagnostic>& diagnostics) {
    return !diagnostics.empty();
}

std::uint16_t ReadU16(const std::uint8_t* data) {
    return static_cast<std::uint16_t>(data[0]) |
           static_cast<std::uint16_t>(data[1] << 8);
}

std::uint32_t ReadU32(const std::uint8_t* data) {
    return static_cast<std::uint32_t>(data[0]) |
           (static_cast<std::uint32_t>(data[1]) << 8) |
           (static_cast<std::uint32_t>(data[2]) << 16) |
           (static_cast<std::uint32_t>(data[3]) << 24);
}

std::uint64_t ReadU64(const std::uint8_t* data) {
    std::uint64_t value = 0;
    for (int i = 7; i >= 0; --i) {
        value = (value << 8) | data[i];
    }
    return value;
}

class Writer {
public:
    std::vector<std::uint8_t> bytes;
    bool ok = true;
    std::string failure;

    void U8(std::uint8_t value) { bytes.push_back(value); }

    void U16(std::uint16_t value) {
        bytes.push_back(static_cast<std::uint8_t>(value & 0xffu));
        bytes.push_back(static_cast<std::uint8_t>((value >> 8) & 0xffu));
    }

    void U32(std::uint32_t value) {
        bytes.push_back(static_cast<std::uint8_t>(value & 0xffu));
        bytes.push_back(static_cast<std::uint8_t>((value >> 8) & 0xffu));
        bytes.push_back(static_cast<std::uint8_t>((value >> 16) & 0xffu));
        bytes.push_back(static_cast<std::uint8_t>((value >> 24) & 0xffu));
    }

    void U64(std::uint64_t value) {
        for (int i = 0; i < 8; ++i) {
            bytes.push_back(static_cast<std::uint8_t>((value >> (i * 8)) & 0xffu));
        }
    }

    void I64(std::int64_t value) { U64(static_cast<std::uint64_t>(value)); }

    void Bool(bool value) { U8(value ? 1u : 0u); }

    void String(std::string_view value) {
        if (value.size() > kMaxStringBytes) {
            ok = false;
            failure = "string field exceeds the v1 string limit";
            return;
        }
        U16(static_cast<std::uint16_t>(value.size()));
        bytes.insert(bytes.end(), value.begin(), value.end());
    }

    void Blob(const std::vector<std::uint8_t>& value) {
        if (value.size() > kMaxBlobBytes) {
            ok = false;
            failure = "blob field exceeds the v1 blob limit";
            return;
        }
        U32(static_cast<std::uint32_t>(value.size()));
        bytes.insert(bytes.end(), value.begin(), value.end());
    }

    void StringList(const std::vector<std::string>& values) {
        if (values.size() > kMaxRecordCount) {
            ok = false;
            failure = "string list exceeds the v1 record limit";
            return;
        }
        U16(static_cast<std::uint16_t>(values.size()));
        for (const auto& value : values) {
            String(value);
        }
    }
};

struct Reader {
    const std::uint8_t* data = nullptr;
    std::size_t size = 0;
    std::size_t position = 0;
    std::vector<Diagnostic>* diagnostics = nullptr;
    std::string section;
    std::uint64_t base_offset = 0;
    bool failed = false;

    std::size_t Remaining() const { return position <= size ? size - position : 0; }

    bool Take(std::size_t count, const std::uint8_t*& out) {
        if (count > Remaining()) {
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
            AddDiagnostic(*diagnostics, "package_truncated",
                          "section " + section + " needs " +
                              std::to_string(count) + " bytes but only " +
                              std::to_string(Remaining()) + " remain",
                          section, base_offset + position, true);
#endif
            failed = true;
            return false;
        }
        out = data + position;
        position += count;
        return true;
    }

    bool U8(std::uint8_t& value) {
        const std::uint8_t* raw = nullptr;
        if (!Take(1, raw)) return false;
        value = raw[0];
        return true;
    }

    bool U16(std::uint16_t& value) {
        const std::uint8_t* raw = nullptr;
        if (!Take(2, raw)) return false;
        value = ReadU16(raw);
        return true;
    }

    bool U32(std::uint32_t& value) {
        const std::uint8_t* raw = nullptr;
        if (!Take(4, raw)) return false;
        value = ReadU32(raw);
        return true;
    }

    bool U64(std::uint64_t& value) {
        const std::uint8_t* raw = nullptr;
        if (!Take(8, raw)) return false;
        value = ReadU64(raw);
        return true;
    }

    bool I64(std::int64_t& value) {
        std::uint64_t raw = 0;
        if (!U64(raw)) return false;
        value = static_cast<std::int64_t>(raw);
        return true;
    }

    bool Bool(bool& value) {
        std::uint8_t raw = 0;
        if (!U8(raw)) return false;
        if (raw > 1u) {
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
            AddDiagnostic(*diagnostics, "package_malformed_value",
                          "non-boolean byte in section " + section, section,
                          base_offset + position - 1u, true);
#endif
            failed = true;
            return false;
        }
        value = raw != 0u;
        return true;
    }

    bool String(std::string& value) {
        std::uint16_t length = 0;
        if (!U16(length)) return false;
        if (length > kMaxStringBytes) {
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
            AddDiagnostic(*diagnostics, "package_decode_limit",
                          "string length exceeds limit in section " + section,
                          section, base_offset + position, true);
#endif
            failed = true;
            return false;
        }
        const std::uint8_t* raw = nullptr;
        if (!Take(length, raw)) return false;
        value.assign(reinterpret_cast<const char*>(raw), length);
        return true;
    }

    bool Blob(std::vector<std::uint8_t>& value,
              std::uint32_t limit = kMaxBlobBytes) {
        std::uint32_t length = 0;
        if (!U32(length)) return false;
        if (length > limit) {
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
            AddDiagnostic(*diagnostics, "package_decode_limit",
                          "blob length " + std::to_string(length) +
                              " exceeds limit in section " + section,
                          section, base_offset + position, true);
#endif
            failed = true;
            return false;
        }
        const std::uint8_t* raw = nullptr;
        if (!Take(length, raw)) return false;
        value.assign(raw, raw + length);
        return true;
    }

    bool StringList(std::vector<std::string>& values) {
        std::uint16_t count = 0;
        if (!U16(count)) return false;
        if (count > kMaxRecordCount) {
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
            AddDiagnostic(*diagnostics, "package_decode_limit",
                          "string list count exceeds limit in section " + section,
                          section, base_offset + position, true);
#endif
            failed = true;
            return false;
        }
        values.clear();
        for (std::uint16_t i = 0; i < count; ++i) {
            std::string value;
            if (!String(value)) return false;
            values.push_back(std::move(value));
        }
        return true;
    }

    bool AtEnd() const { return Remaining() == 0u; }
};

enum class FieldType : std::uint8_t {
    U32 = 1,
    U64 = 2,
    I64 = 3,
    Bool = 4,
    String = 5,
    StringList = 6,
    Bytes = 7,
};

std::map<std::string, FieldType> CapabilityFields() {
    return {
        {"agility_sdk_required", FieldType::Bool},
        {"compiler_fingerprint", FieldType::String},
        {"direct_queue_count", FieldType::U32},
        {"emitted_shader_targets", FieldType::StringList},
        {"feature_level", FieldType::U32},
        {"limit_max_buffer_bytes", FieldType::U64},
        {"limit_max_compute_threads_per_group", FieldType::U32},
        {"limit_max_texture_2d_dimension", FieldType::U32},
        {"limit_swap_chain_buffer_count", FieldType::U32},
        {"max_cbv_srv_uav_descriptors_per_frame", FieldType::U32},
        {"max_root_signature_dword_cost", FieldType::U32},
        {"max_sampler_descriptors_per_frame", FieldType::U32},
        {"min_windows_build", FieldType::U32},
        {"optional_profile_id", FieldType::String},
        {"optional_profile_separate_artifact", FieldType::Bool},
        {"optional_requirements_digest", FieldType::String},
        {"profile_fingerprint", FieldType::String},
        {"profile_id", FieldType::String},
        {"required_dxgi_formats", FieldType::StringList},
        {"required_frame_instructions", FieldType::StringList},
        {"required_init_instructions", FieldType::StringList},
        {"requirements_digest", FieldType::String},
        {"resource_binding_tier", FieldType::U32},
        {"resource_heap_tier", FieldType::U32},
        {"runtime_dxc_dependency", FieldType::Bool},
        {"runtime_slang_dependency", FieldType::Bool},
        {"shader_model", FieldType::U32},
        {"shader_model_text", FieldType::String},
        {"toolchain_dxc_version", FieldType::String},
        {"toolchain_identity", FieldType::String},
    };
}

std::string CanonicalCapabilityJson(const CapabilityRecord& capability) {
    const auto fields = CapabilityFields();
    std::ostringstream out;
    out << "{";
    bool first = true;
    for (const auto& entry : fields) {
        const std::string& name = entry.first;
        if (name == "profile_fingerprint") {
            continue;
        }
        if (!first) out << ",";
        first = false;
        out << JsonEscape(name) << ":";
        if (name == "agility_sdk_required") {
            out << (capability.agility_sdk_required ? "true" : "false");
        } else if (name == "compiler_fingerprint") {
            out << JsonEscape(capability.compiler_fingerprint);
        } else if (name == "direct_queue_count") {
            out << capability.direct_queue_count;
        } else if (name == "emitted_shader_targets") {
            out << "[";
            for (std::size_t i = 0; i < capability.emitted_shader_targets.size(); ++i) {
                if (i != 0) out << ",";
                out << JsonEscape(capability.emitted_shader_targets[i]);
            }
            out << "]";
        } else if (name == "feature_level") {
            out << capability.feature_level;
        } else if (name == "limit_max_buffer_bytes") {
            out << capability.limit_max_buffer_bytes;
        } else if (name == "limit_max_compute_threads_per_group") {
            out << capability.limit_max_compute_threads_per_group;
        } else if (name == "limit_max_texture_2d_dimension") {
            out << capability.limit_max_texture_2d_dimension;
        } else if (name == "limit_swap_chain_buffer_count") {
            out << capability.limit_swap_chain_buffer_count;
        } else if (name == "max_cbv_srv_uav_descriptors_per_frame") {
            out << capability.max_cbv_srv_uav_descriptors_per_frame;
        } else if (name == "max_root_signature_dword_cost") {
            out << capability.max_root_signature_dword_cost;
        } else if (name == "max_sampler_descriptors_per_frame") {
            out << capability.max_sampler_descriptors_per_frame;
        } else if (name == "min_windows_build") {
            out << capability.min_windows_build;
        } else if (name == "optional_profile_id") {
            out << JsonEscape(capability.optional_profile_id);
        } else if (name == "optional_profile_separate_artifact") {
            out << (capability.optional_profile_separate_artifact ? "true" : "false");
        } else if (name == "optional_requirements_digest") {
            out << JsonEscape(capability.optional_requirements_digest);
        } else if (name == "profile_id") {
            out << JsonEscape(capability.profile_id);
        } else if (name == "required_dxgi_formats") {
            out << "[";
            for (std::size_t i = 0; i < capability.required_dxgi_formats.size(); ++i) {
                if (i != 0) out << ",";
                out << JsonEscape(capability.required_dxgi_formats[i]);
            }
            out << "]";
        } else if (name == "required_frame_instructions") {
            out << "[";
            for (std::size_t i = 0; i < capability.required_frame_instructions.size(); ++i) {
                if (i != 0) out << ",";
                out << JsonEscape(capability.required_frame_instructions[i]);
            }
            out << "]";
        } else if (name == "required_init_instructions") {
            out << "[";
            for (std::size_t i = 0; i < capability.required_init_instructions.size(); ++i) {
                if (i != 0) out << ",";
                out << JsonEscape(capability.required_init_instructions[i]);
            }
            out << "]";
        } else if (name == "requirements_digest") {
            out << JsonEscape(capability.requirements_digest);
        } else if (name == "resource_binding_tier") {
            out << capability.resource_binding_tier;
        } else if (name == "resource_heap_tier") {
            out << capability.resource_heap_tier;
        } else if (name == "runtime_dxc_dependency") {
            out << (capability.runtime_dxc_dependency ? "true" : "false");
        } else if (name == "runtime_slang_dependency") {
            out << (capability.runtime_slang_dependency ? "true" : "false");
        } else if (name == "shader_model") {
            out << capability.shader_model;
        } else if (name == "shader_model_text") {
            out << JsonEscape(capability.shader_model_text);
        } else if (name == "toolchain_dxc_version") {
            out << JsonEscape(capability.toolchain_dxc_version);
        } else if (name == "toolchain_identity") {
            out << JsonEscape(capability.toolchain_identity);
        }
    }
    out << "}";
    return out.str();
}

std::vector<std::uint8_t> EncodeCapability(const CapabilityRecord& capability) {
    Writer writer;
    writer.U16(1);
    writer.U16(0); // flags, must be zero in v1
    const auto fields = CapabilityFields();
    writer.U32(static_cast<std::uint32_t>(fields.size()));
    for (const auto& [name, type] : fields) {
        writer.String(name);
        writer.U8(static_cast<std::uint8_t>(type));
        if (name == "agility_sdk_required") {
            writer.Bool(capability.agility_sdk_required);
        } else if (name == "compiler_fingerprint") {
            writer.String(capability.compiler_fingerprint);
        } else if (name == "direct_queue_count") {
            writer.U32(capability.direct_queue_count);
        } else if (name == "emitted_shader_targets") {
            writer.StringList(capability.emitted_shader_targets);
        } else if (name == "feature_level") {
            writer.U32(capability.feature_level);
        } else if (name == "limit_max_buffer_bytes") {
            writer.U64(capability.limit_max_buffer_bytes);
        } else if (name == "limit_max_compute_threads_per_group") {
            writer.U32(capability.limit_max_compute_threads_per_group);
        } else if (name == "limit_max_texture_2d_dimension") {
            writer.U32(capability.limit_max_texture_2d_dimension);
        } else if (name == "limit_swap_chain_buffer_count") {
            writer.U32(capability.limit_swap_chain_buffer_count);
        } else if (name == "max_cbv_srv_uav_descriptors_per_frame") {
            writer.U32(capability.max_cbv_srv_uav_descriptors_per_frame);
        } else if (name == "max_root_signature_dword_cost") {
            writer.U32(capability.max_root_signature_dword_cost);
        } else if (name == "max_sampler_descriptors_per_frame") {
            writer.U32(capability.max_sampler_descriptors_per_frame);
        } else if (name == "min_windows_build") {
            writer.U32(capability.min_windows_build);
        } else if (name == "optional_profile_id") {
            writer.String(capability.optional_profile_id);
        } else if (name == "optional_profile_separate_artifact") {
            writer.Bool(capability.optional_profile_separate_artifact);
        } else if (name == "optional_requirements_digest") {
            writer.String(capability.optional_requirements_digest);
        } else if (name == "profile_fingerprint") {
            writer.String(capability.profile_fingerprint);
        } else if (name == "profile_id") {
            writer.String(capability.profile_id);
        } else if (name == "required_dxgi_formats") {
            writer.StringList(capability.required_dxgi_formats);
        } else if (name == "required_frame_instructions") {
            writer.StringList(capability.required_frame_instructions);
        } else if (name == "required_init_instructions") {
            writer.StringList(capability.required_init_instructions);
        } else if (name == "requirements_digest") {
            writer.String(capability.requirements_digest);
        } else if (name == "resource_binding_tier") {
            writer.U32(capability.resource_binding_tier);
        } else if (name == "resource_heap_tier") {
            writer.U32(capability.resource_heap_tier);
        } else if (name == "runtime_dxc_dependency") {
            writer.Bool(capability.runtime_dxc_dependency);
        } else if (name == "runtime_slang_dependency") {
            writer.Bool(capability.runtime_slang_dependency);
        } else if (name == "shader_model") {
            writer.U32(capability.shader_model);
        } else if (name == "shader_model_text") {
            writer.String(capability.shader_model_text);
        } else if (name == "toolchain_dxc_version") {
            writer.String(capability.toolchain_dxc_version);
        } else if (name == "toolchain_identity") {
            writer.String(capability.toolchain_identity);
        }
    }
    return writer.ok ? writer.bytes : std::vector<std::uint8_t>{};
}

std::vector<std::uint8_t> EncodeResources(
    const std::vector<ResourceDescriptor>& resources) {
    Writer writer;
    writer.U16(1);
    writer.U32(static_cast<std::uint32_t>(resources.size()));
    for (const auto& resource : resources) {
        writer.U32(resource.resource_id);
        writer.String(resource.name);
        writer.String(resource.kind);
        writer.String(resource.format);
        writer.String(resource.usage);
        writer.String(resource.pass_family);
        writer.U32(resource.binding_slot);
        writer.U32(resource.binding_space);
        writer.U32(resource.width);
        writer.U32(resource.height);
        writer.U32(resource.depth);
        writer.U32(resource.array_size);
        writer.U32(resource.mip_levels);
        writer.U64(resource.size_bytes);
        writer.U32(resource.flags);
    }
    return writer.ok ? writer.bytes : std::vector<std::uint8_t>{};
}

std::vector<std::uint8_t> EncodeInstructions(
    const std::vector<Instruction>& instructions) {
    Writer writer;
    writer.U16(1);
    writer.U32(static_cast<std::uint32_t>(instructions.size()));
    for (const auto& instruction : instructions) {
        writer.String(instruction.opcode);
        writer.U32(static_cast<std::uint32_t>(instruction.operands.size()));
        for (const auto& operand : instruction.operands) {
            writer.U8(static_cast<std::uint8_t>(operand.type));
            switch (operand.type) {
            case OperandType::U32:
            case OperandType::ResourceRef:
            case OperandType::ShaderRef:
            case OperandType::RootSignatureRef:
                writer.U32(operand.u32);
                break;
            case OperandType::U64:
                writer.U64(operand.u64);
                break;
            case OperandType::I64:
                writer.I64(operand.i64);
                break;
            case OperandType::Bool:
                writer.Bool(operand.boolean);
                break;
            case OperandType::String:
                writer.String(operand.string_value);
                break;
            case OperandType::F32: {
                float value = static_cast<float>(operand.f32);
                std::uint32_t bits = 0;
                static_assert(sizeof(value) == sizeof(bits));
                std::memcpy(&bits, &value, sizeof(bits));
                writer.U32(bits);
                break;
            }
            }
        }
    }
    return writer.ok ? writer.bytes : std::vector<std::uint8_t>{};
}

std::vector<std::uint8_t> EncodeParameters(
    const std::vector<ParameterRecord>& parameters) {
    Writer writer;
    writer.U16(1);
    writer.U32(static_cast<std::uint32_t>(parameters.size()));
    for (const auto& parameter : parameters) {
        writer.U32(parameter.parameter_id);
        writer.String(parameter.name);
        writer.String(parameter.type);
        writer.String(parameter.phase);
        writer.U32(parameter.component_count);
        writer.Blob(parameter.value);
        writer.U64(parameter.timeline_start_frame);
        writer.U64(parameter.timeline_end_frame);
        writer.U32(parameter.timeline_step);
        writer.String(parameter.timeline_interpolation);
    }
    return writer.ok ? writer.bytes : std::vector<std::uint8_t>{};
}

template <typename Record, typename GetBlob>
std::vector<std::uint8_t> EncodeBlobTableRecords(
    const std::vector<Record>& records, GetBlob get_blob,
    const std::function<void(Writer&, const Record&, std::uint32_t)>& write_record) {
    Writer writer;
    std::map<std::string, std::uint32_t> indices;
    std::vector<std::vector<std::uint8_t>> blobs;
    std::vector<std::uint32_t> record_indices;
    for (const auto& record : records) {
        const auto& blob = get_blob(record);
        const std::string digest = Sha256Hex(blob);
        auto found = indices.find(digest);
        if (found == indices.end()) {
            const std::uint32_t index = static_cast<std::uint32_t>(blobs.size());
            indices.emplace(digest, index);
            blobs.push_back(blob);
            record_indices.push_back(index);
        } else {
            record_indices.push_back(found->second);
        }
    }
    writer.U16(1);
    writer.U32(static_cast<std::uint32_t>(blobs.size()));
    for (const auto& blob : blobs) {
        writer.Blob(blob);
    }
    writer.U32(static_cast<std::uint32_t>(records.size()));
    for (std::size_t i = 0; i < records.size(); ++i) {
        write_record(writer, records[i], record_indices[i]);
    }
    return writer.ok ? writer.bytes : std::vector<std::uint8_t>{};
}

std::vector<std::uint8_t> EncodeRootSignatures(
    const std::vector<RootSignatureRecord>& records) {
    return EncodeBlobTableRecords<RootSignatureRecord>(
        records, [](const RootSignatureRecord& record) -> const std::vector<std::uint8_t>& {
            return record.blob;
        },
        [](Writer& writer, const RootSignatureRecord& record,
           std::uint32_t blob_index) {
            writer.U32(record.root_signature_id);
            writer.String(record.family);
            writer.String(record.convention);
            writer.U32(record.dword_cost);
            writer.U32(blob_index);
            writer.U32(static_cast<std::uint32_t>(record.bindings.size()));
            for (const auto& binding : record.bindings) {
                writer.String(binding.name);
                writer.String(binding.usage);
                writer.U32(binding.slot);
                writer.U32(binding.space);
                writer.U32(binding.root_parameter);
            }
        });
}

std::vector<std::uint8_t> EncodeShaders(
    const std::vector<ShaderRecord>& records) {
    return EncodeBlobTableRecords<ShaderRecord>(
        records, [](const ShaderRecord& record) -> const std::vector<std::uint8_t>& {
            return record.blob;
        },
        [](Writer& writer, const ShaderRecord& record, std::uint32_t blob_index) {
            writer.U32(record.shader_id);
            writer.String(record.entry_point);
            writer.String(record.target);
            writer.U32(blob_index);
            writer.U32(record.root_signature_id);
            writer.U32(record.flags);
            writer.String(record.family);
            writer.U32(record.thread_group_x);
            writer.U32(record.thread_group_y);
            writer.U32(record.thread_group_z);
        });
}

// ---------------------------------------------------------------------------
// Structural DXIL checks used by the package validator
// ---------------------------------------------------------------------------

bool ValidateDxilContainer(const std::vector<std::uint8_t>& blob,
                           std::string& reason,
                           std::string* measured_model = nullptr) {
    if (blob.size() < 44u) {
        reason = "DXIL container too small";
        return false;
    }
    if (std::memcmp(blob.data(), "DXBC", 4) != 0) {
        reason = "invalid DXIL container magic";
        return false;
    }
    bool nonzero = false;
    for (std::size_t i = 4; i < 20u; ++i) {
        if (blob[i] != 0u) nonzero = true;
    }
    if (!nonzero) {
        reason = "DXIL container has an all-zero unsigned digest";
        return false;
    }
    const std::uint16_t major = ReadU16(blob.data() + 20);
    const std::uint16_t minor = ReadU16(blob.data() + 22);
    const std::uint32_t total_size = ReadU32(blob.data() + 24);
    const std::uint32_t chunk_count = ReadU32(blob.data() + 28);
    if (major != 1u || minor != 0u) {
        reason = "unsupported DXBC container version";
        return false;
    }
    if (total_size != blob.size()) {
        reason = "DXIL container size mismatch";
        return false;
    }
    if (chunk_count < 2u || chunk_count > 64u ||
        32u + chunk_count * 4u > blob.size()) {
        reason = "invalid DXBC chunk count";
        return false;
    }
    bool found_dxil = false;
    bool found_psv0 = false;
    std::string shader_model;
    for (std::uint32_t index = 0; index < chunk_count; ++index) {
        const std::uint32_t offset = ReadU32(blob.data() + 32u + index * 4u);
        // Widen before adding.  `offset + 8u` in 32-bit arithmetic wraps for
        // offset == 0xfffffff8, which would bypass the bounds check and then
        // dereference outside the allocation.
        const std::uint64_t offset64 = offset;
        if (offset < 32u + chunk_count * 4u ||
            offset64 + 8u > blob.size()) {
            reason = "DXBC chunk offset out of bounds";
            return false;
        }
        const std::uint32_t chunk_size = ReadU32(blob.data() + offset + 4u);
        if (static_cast<std::uint64_t>(offset) + 8u + chunk_size >
            blob.size()) {
            reason = "DXBC chunk size exceeds container";
            return false;
        }
        const std::uint8_t* fourcc = blob.data() + offset;
        const std::uint8_t* payload = blob.data() + offset + 8u;
        if (std::memcmp(fourcc, "SFI0", 4) == 0) {
            if (chunk_size != 8u) {
                reason = "invalid SFI0 chunk size";
                return false;
            }
            const std::uint64_t flags = ReadU64(payload);
            const std::uint64_t forbidden = (1ull << 32u) | (1ull << 33u);
            if ((flags & forbidden) != 0u) {
                reason = "SFI0 sets forbidden SM 6.6 heap indexing flags";
                return false;
            }
        } else if (std::memcmp(fourcc, "PSV0", 4) == 0) {
            if (chunk_size < 24u) {
                reason = "PSV0 chunk too small";
                return false;
            }
            found_psv0 = true;
        } else if (std::memcmp(fourcc, "DXIL", 4) == 0) {
            if (chunk_size < 28u) {
                reason = "DXIL chunk too small";
                return false;
            }
            const std::uint32_t program_version = ReadU32(payload);
            const std::uint32_t size_in_u32 = ReadU32(payload + 4);
            const std::uint32_t dxil_version = ReadU32(payload + 12);
            const std::uint32_t bitcode_offset = ReadU32(payload + 16);
            const std::uint32_t bitcode_size = ReadU32(payload + 20);
            const std::uint32_t shader_type = (program_version >> 16u) & 0xffffu;
            const std::uint32_t shader_major = (program_version >> 4u) & 0x0fu;
            const std::uint32_t shader_minor = program_version & 0x0fu;
            std::string shader_type_name;
            if (shader_type == 5u) {
                shader_type_name = "cs";
            } else if (shader_type == 1u) {
                shader_type_name = "vs";
            } else if (shader_type == 0u) {
                shader_type_name = "ps";
            } else {
                shader_type_name = "type" + std::to_string(shader_type);
            }
            shader_model = shader_type_name + "_" +
                           std::to_string(shader_major) + "_" +
                           std::to_string(shader_minor);
            if ((shader_type != 5u && shader_type != 1u && shader_type != 0u) ||
                shader_major != 6u || shader_minor != 0u) {
                reason = "unexpected shader model '" + shader_model + "'";
                return false;
            }
            if (size_in_u32 < 6u ||
                static_cast<std::uint64_t>(size_in_u32) * 4u > chunk_size) {
                reason = "DXIL SizeInUint32 out of bounds";
                return false;
            }
            if (std::memcmp(payload + 8u, "DXIL", 4) != 0) {
                reason = "invalid inner DXIL magic";
                return false;
            }
            const std::uint32_t dxil_major = (dxil_version >> 8u) & 0xffu;
            const std::uint32_t dxil_minor = dxil_version & 0xffu;
            if (dxil_major != 1u || dxil_minor > 8u) {
                reason = "unexpected DXIL version";
                return false;
            }
            if (bitcode_offset < 16u || bitcode_size < 16u) {
                reason = "invalid DXIL bitcode bounds";
                return false;
            }
            const std::uint8_t* bitcode = nullptr;
            const std::uint64_t nested_end =
                8ull + static_cast<std::uint64_t>(bitcode_offset) +
                static_cast<std::uint64_t>(bitcode_size);
            const std::uint64_t direct_end =
                static_cast<std::uint64_t>(bitcode_offset) +
                static_cast<std::uint64_t>(bitcode_size);
            if (nested_end <= chunk_size &&
                std::memcmp(payload + static_cast<std::size_t>(nested_end - bitcode_size),
                            "BC\xc0\xde", 4) == 0) {
                bitcode = payload + static_cast<std::size_t>(
                                       8ull + bitcode_offset);
            } else if (direct_end <= chunk_size &&
                       std::memcmp(payload + static_cast<std::size_t>(bitcode_offset),
                                   "BC\xc0\xde", 4) == 0) {
                bitcode = payload + static_cast<std::size_t>(bitcode_offset);
            } else {
                reason = "DXIL payload does not start with LLVM bitcode magic";
                return false;
            }
            const std::uint32_t first_word = ReadU32(bitcode + 4u);
            const std::uint32_t abbrev_id = first_word & 0x3u;
            const std::uint32_t block_id = (first_word >> 2u) & 0xffu;
            if (abbrev_id != 1u ||
                (block_id != 0u && block_id != 8u && block_id != 13u)) {
                reason = "DXIL payload lacks an LLVM 3.7 MODULE_BLOCK header";
                return false;
            }
            found_dxil = true;
        }
    }
    if (!found_dxil) {
        reason = "DXBC container is missing required DXIL chunk";
        return false;
    }
    if (!found_psv0) {
        reason = "DXBC container is missing required PSV0 chunk";
        return false;
    }
    if (measured_model != nullptr) *measured_model = shader_model;
    return true;
}

// Release packages must not carry shader debug/reflection chunks even when
// their payload does not contain any of the ASCII strings the leak scan looks
// for.  ILDB/ILDN carry debug metadata, STAT carries shader statistics, and
// RDEF/RDAT/SPDB/SPDN carry reflection or symbol data.  The execution-required
// chunks (DXIL, PSV0, SFI0, HASH, input/output signatures) remain untouched.
bool HasForbiddenDxilMetadataChunks(const std::vector<std::uint8_t>& blob,
                                    std::string& reason) {
    if (blob.size() < 44u || std::memcmp(blob.data(), "DXBC", 4) != 0) {
        return false;
    }
    const std::uint32_t chunk_count = ReadU32(blob.data() + 28);
    if (chunk_count == 0u || chunk_count > 64u ||
        32u + static_cast<std::uint64_t>(chunk_count) * 4u > blob.size()) {
        return false;
    }
    static constexpr std::string_view kForbidden[] = {
        "ILDB", "ILDN", "STAT", "RDEF", "RDAT", "SPDB", "SPDN"};
    for (std::uint32_t index = 0; index < chunk_count; ++index) {
        const std::uint32_t offset =
            ReadU32(blob.data() + 32u + index * 4u);
        const std::uint64_t offset64 = offset;
        if (offset < 32u + static_cast<std::uint64_t>(chunk_count) * 4u ||
            offset64 + 8u > blob.size()) {
            continue;
        }
        const std::uint8_t* fourcc = blob.data() + offset;
        for (const auto candidate : kForbidden) {
            if (std::memcmp(fourcc, candidate.data(), 4u) == 0) {
                reason = "shader payload contains forbidden " +
                         std::string(candidate) +
                         " debug/reflection chunk";
                return true;
            }
        }
    }
    return false;
}

// ---------------------------------------------------------------------------
// Validation
// ---------------------------------------------------------------------------

bool ValidateCapabilityIdentity(const CapabilityRecord& capability,
                                std::vector<Diagnostic>& diagnostics) {
    const std::size_t before = diagnostics.size();
    auto error = [&](std::string code, std::string message) {
        AddDiagnostic(diagnostics, std::move(code), std::move(message),
                      std::string(kSectionCapability));
    };
    const bool common_primary =
        capability.profile_id == kCommonProfileId &&
        capability.requirements_digest == kCommonRequirementsDigest;
    const bool optional_primary =
        capability.profile_id == kOptionalWaveOpsProfileId &&
        capability.requirements_digest ==
            kOptionalWaveOpsRequirementsDigest;
    if (!common_primary && !optional_primary) {
        if (capability.profile_id != kCommonProfileId &&
            capability.profile_id != kOptionalWaveOpsProfileId) {
            error("package_profile_unknown",
                  "unknown capability-profile identity '" +
                      capability.profile_id + "'");
        } else if (capability.profile_id == kCommonProfileId) {
            error("package_profile_digest_mismatch",
                  "capability profile requires requirements digest '" +
                      std::string(kCommonRequirementsDigest) + "', got '" +
                      capability.requirements_digest + "'");
        } else {
            error("package_profile_digest_mismatch",
                  "optional capability profile requires requirements digest '" +
                      std::string(kOptionalWaveOpsRequirementsDigest) +
                      "', got '" + capability.requirements_digest + "'");
        }
    }
    if (!capability.optional_profile_id.empty()) {
        if (capability.optional_profile_id != kOptionalWaveOpsProfileId) {
            error("package_optional_profile_unknown",
                  "unknown optional capability-profile identity '" +
                      capability.optional_profile_id + "'");
        } else if (capability.optional_requirements_digest !=
                   kOptionalWaveOpsRequirementsDigest) {
            error("package_optional_profile_digest_mismatch",
                  "optional profile requirements digest mismatch");
        }
        if (!capability.optional_profile_separate_artifact) {
            error("package_optional_profile_contradiction",
                  "unsupported optional profiles must remain separate artifacts");
        }
    } else if (!capability.optional_requirements_digest.empty()) {
        error("package_optional_profile_contradiction",
              "optional requirements digest is present without an optional profile id");
    }
    return diagnostics.size() == before;
}

#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
// Absolute preparse bounds for the only two large, descriptor-only UAVs.
// Final admission below additionally proves the exact size of each from the
// checked CFA1 extent, every NFS layout, post sequence and dispatch.
constexpr auto kMaxCueOutput = 16ull * 3840 * 2160;
constexpr auto kMaxCuePrepared = kMaxBufferBytes + kMaxCueOutput +
    40ull * 1920 * 1080 + 40ull * 960 * 540;

bool AdvertisesCueBuffers(const CapabilityRecord& cap) {
    return cap.profile_id == kCommonProfileId && cap.requirements_digest == kCommonRequirementsDigest &&
        cap.optional_profile_id.empty() && std::find(cap.required_frame_instructions.begin(),
        cap.required_frame_instructions.end(), "frame.select_cue") != cap.required_frame_instructions.end();
}

#if !NW10_COMPACT_PACKAGE && NW13_NATIVE_UHD_READER
constexpr auto kNativeUhdSurface = 16ull * 3840 * 2160;

bool AdvertisesNativeUhdBuffers(const CapabilityRecord& cap) {
    return cap.profile_id == kCommonProfileId && cap.requirements_digest == kCommonRequirementsDigest &&
        cap.optional_profile_id.empty() && cap.optional_requirements_digest.empty() &&
        cap.limit_max_buffer_bytes == kNativeUhdSurface &&
        std::find(cap.required_frame_instructions.begin(), cap.required_frame_instructions.end(),
                  "frame.present") != cap.required_frame_instructions.end() &&
        std::find(cap.required_frame_instructions.begin(), cap.required_frame_instructions.end(),
                  "frame.dispatch") != cap.required_frame_instructions.end() &&
        std::find(cap.required_frame_instructions.begin(), cap.required_frame_instructions.end(),
                  "frame.select_cue") == cap.required_frame_instructions.end() &&
        std::find(cap.required_frame_instructions.begin(), cap.required_frame_instructions.end(),
                  "frame.global_clock") == cap.required_frame_instructions.end();
}

bool NativeUhdSurfaceDescriptor(const ResourceDescriptor& r) {
    if (r.kind != "buffer" || r.pass_family != "compute.math_noise" || r.binding_space || r.flags ||
        r.width || r.height || r.depth || r.array_size != 1u || r.mip_levels != 1u ||
        r.size_bytes != kNativeUhdSurface) return false;
    if (r.resource_id == 2u)
        return r.name == "output" && r.usage == "uav" && !r.binding_slot && r.format == "DXGI_FORMAT_R32_UINT";
    if (r.resource_id == 3u)
        return r.name == "film_previous" && r.usage == "srv" && r.binding_slot == 2u && r.format == "DXGI_FORMAT_R32_UINT";
    if (r.resource_id == 4u)
        return r.name == "film_current" && r.usage == "srv" && r.binding_slot == 1u && r.format == "DXGI_FORMAT_R32_UINT";
    return r.resource_id == 5u && r.name == "output" && r.usage == "uav" && !r.binding_slot &&
        r.format == "DXGI_FORMAT_R32G32B32A32_FLOAT";
}
#else
constexpr bool AdvertisesNativeUhdBuffers(const CapabilityRecord&) { return false; }
#endif

std::uint64_t BufferLimit(const ResourceDescriptor& r, bool extended, bool native_uhd) {
#if !NW10_COMPACT_PACKAGE && NW13_NATIVE_UHD_READER
    if (native_uhd && !extended && NativeUhdSurfaceDescriptor(r)) return kNativeUhdSurface;
#else
    (void)native_uhd;
#endif
    if (extended && r.kind == "buffer" && r.usage == "uav" && r.format == "DXGI_FORMAT_R32_UINT" &&
        r.binding_space == 0u && r.pass_family == "compute.math_noise" && !r.flags) {
        if (r.resource_id == 2u && r.name == "output" && !r.binding_slot) return kMaxCueOutput;
        if (r.resource_id == 7u && r.name == "film_prepared" && r.binding_slot == 1u) return kMaxCuePrepared;
    }
    return kMaxBufferBytes;
}

std::uint64_t CapabilityBufferLimit(bool extended, bool native_uhd) {
#if !NW10_COMPACT_PACKAGE && NW13_NATIVE_UHD_READER
    if (native_uhd && !extended) return kNativeUhdSurface;
#else
    (void)native_uhd;
#endif
    return extended ? kMaxCuePrepared : kMaxBufferBytes;
}
#else
// The historical compact player cannot consume CFA1 and retains the old
// constant comparisons. No large-film code or diagnostics are linked in.
constexpr std::uint64_t BufferLimit(const ResourceDescriptor&, bool, bool) { return kMaxBufferBytes; }
constexpr std::uint64_t CapabilityBufferLimit(bool, bool) { return kMaxBufferBytes; }
#endif

bool ValidateCapabilityStatic(const CapabilityRecord& capability,
                              std::vector<Diagnostic>& diagnostics,
                              bool release, bool extended_cue_buffers, bool native_uhd = false) {
    const std::size_t before = diagnostics.size();
    auto error = [&](std::string code, std::string message) {
        AddDiagnostic(diagnostics, std::move(code), std::move(message),
                      std::string(kSectionCapability));
    };
    ValidateCapabilityIdentity(capability, diagnostics);
    const auto expect = [&](std::string_view name, auto actual, auto expected) {
        if (actual != expected) {
            error("package_capability_contradictory",
                  "CAP field '" + std::string(name) + "' does not match the baseline");
        }
    };
    expect("feature_level", capability.feature_level, kFeatureLevel12_0);
    expect("shader_model", capability.shader_model, kShaderModel6_0);
    expect("resource_binding_tier", capability.resource_binding_tier,
           kResourceBindingTier2);
    expect("resource_heap_tier", capability.resource_heap_tier,
           kResourceHeapTier2);
    expect("direct_queue_count", capability.direct_queue_count, 1u);
    expect("min_windows_build", capability.min_windows_build, kMinWindowsBuild);
    if (capability.shader_model_text != kShaderModelText6_0) {
        error("package_capability_contradictory",
              "shader_model_text does not match shader model 6.0");
    }
    std::set<std::string> unique_formats(capability.required_dxgi_formats.begin(),
                                         capability.required_dxgi_formats.end());
    if (unique_formats.size() != capability.required_dxgi_formats.size()) {
        error("package_capability_contradictory",
              "required DXGI formats contain duplicates");
    }
    for (const auto& format : capability.required_dxgi_formats) {
        if (format != "DXGI_FORMAT_R8G8B8A8_UNORM" &&
            format != "DXGI_FORMAT_R32G32B32A32_FLOAT" &&
            format != "DXGI_FORMAT_R32_UINT" &&
            format != "DXGI_FORMAT_D32_FLOAT") {
            error("package_capability_format_set",
                  "required DXGI format '" + format + "' is unknown");
        }
    }
    if (capability.max_cbv_srv_uav_descriptors_per_frame >
            kMaxCbvSrvUavDescriptorsPerFrame ||
        capability.max_sampler_descriptors_per_frame >
            kMaxSamplerDescriptorsPerFrame ||
        capability.max_root_signature_dword_cost > kMaxRootSignatureDwordCost ||
        capability.limit_max_texture_2d_dimension > kMaxTexture2dDimension ||
        capability.limit_max_compute_threads_per_group >
            kMaxComputeThreadsPerGroup ||
        capability.limit_max_buffer_bytes > CapabilityBufferLimit(extended_cue_buffers, native_uhd) ||
        capability.limit_swap_chain_buffer_count > kSwapChainBufferCount) {
        error("package_capability_contradictory",
              "emitted requirement exceeds the baseline profile limit");
    }
    if (capability.emitted_shader_targets.empty()) {
        error("package_capability_contradictory",
              "emitted_shader_targets is empty");
    }
    for (const auto& target : capability.emitted_shader_targets) {
        if (target != "cs_6_0" && target != "vs_6_0" && target != "ps_6_0") {
            error("package_shader_target_unknown",
                  "unknown emitted shader target '" + target + "'");
        }
    }
    if (capability.runtime_dxc_dependency) {
        error("package_runtime_dependency_forbidden",
              "runtime DXC dependency is forbidden");
    }
    if (capability.runtime_slang_dependency) {
        error("package_runtime_dependency_forbidden",
              "runtime Slang dependency is forbidden");
    }
    if (capability.agility_sdk_required) {
        error("package_capability_contradictory",
              "Agility SDK redistribution is not permitted");
    }
    if (capability.toolchain_dxc_version.empty()) {
        error("package_capability_contradictory", "toolchain_dxc_version is empty");
    }
    if (capability.toolchain_identity.empty()) {
        error("package_capability_contradictory", "toolchain_identity is empty");
    }
    if (release) {
        if (capability.toolchain_dxc_version.find(
                std::string(kPinnedDxcVersion)) ==
            std::string::npos) {
            error("package_toolchain_identity",
                  "release packages require pinned DXC version '" +
                      std::string(kPinnedDxcVersion) + "'");
        }
        const std::string expected_identity =
            "dxc:" + capability.toolchain_dxc_version;
        if (capability.toolchain_identity != expected_identity) {
            error("package_toolchain_identity",
                  "toolchain_identity must match the declared DXC version");
        }
    }
    if (capability.compiler_fingerprint.empty()) {
        error("package_capability_contradictory", "compiler_fingerprint is empty");
    }
    if (capability.profile_fingerprint.empty()) {
        error("package_capability_contradictory",
              "profile_fingerprint is empty");
    } else if (capability.profile_fingerprint !=
               ComputeProfileFingerprint(capability)) {
        error("package_profile_fingerprint_mismatch",
              "profile_fingerprint does not match the capability record");
    }
    for (const auto& values :
         {capability.required_init_instructions,
          capability.required_frame_instructions}) {
        std::set<std::string> unique(values.begin(), values.end());
        if (unique.size() != values.size()) {
            error("package_capability_contradictory",
                  "required instruction list contains duplicates");
        }
    }
    return diagnostics.size() == before;
}

bool ValidateCapability(const CapabilityRecord& capability,
                        const std::vector<ResourceDescriptor>& resources,
                        const std::vector<Instruction>& initialization,
                        const std::vector<Instruction>& frame,
                        const std::vector<ShaderRecord>& shaders,
                        const std::vector<RootSignatureRecord>& root_signatures,
                        std::vector<Diagnostic>& diagnostics,
                        bool release, bool extended_cue_buffers, bool native_uhd = false) {
    const std::size_t before = diagnostics.size();
    auto error = [&](std::string code, std::string message) {
        AddDiagnostic(diagnostics, std::move(code), std::move(message),
                      std::string(kSectionCapability));
    };
    ValidateCapabilityStatic(capability, diagnostics, release, extended_cue_buffers, native_uhd);
    const auto expect = [&](std::string_view name, auto actual, auto expected) {
        if (actual != expected) {
            error("package_capability_contradictory",
                  "CAP field '" + std::string(name) +
                      "' does not match emitted requirements");
        }
    };
    std::set<std::string> emitted_formats;
    for (const auto& resource : resources) {
        emitted_formats.insert(resource.format);
    }
    const std::vector<std::string> expected_formats(emitted_formats.begin(),
                                                    emitted_formats.end());
    if (capability.required_dxgi_formats != expected_formats) {
        error("package_capability_format_set",
              "required DXGI formats must exactly match emitted resources");
    }
    std::set<std::uint32_t> root_constant_resources;
    bool has_present = false;
    for (const auto& instruction : frame) {
        if ((instruction.opcode == "frame.set_root_constants" ||
             instruction.opcode == "frame.set_graphics_root_constants") &&
            instruction.operands.size() == 3u &&
            instruction.operands[1].type == OperandType::ResourceRef) {
            root_constant_resources.insert(instruction.operands[1].u32);
        }
        if (instruction.opcode == "frame.present") has_present = true;
    }
    for (const auto& instruction : initialization) {
        if (instruction.opcode == "init.set_root_constants" &&
            instruction.operands.size() == 3u &&
            instruction.operands[1].type == OperandType::ResourceRef) {
            root_constant_resources.insert(instruction.operands[1].u32);
        }
    }
    std::uint32_t descriptor_count = 0u;
    std::uint32_t sampler_count = 0u;
    std::uint64_t max_buffer_bytes = 0u;
    std::uint32_t max_texture2d_dimension = 0u;
    for (const auto& resource : resources) {
        if (resource.usage == "sampler") {
            ++sampler_count;
        } else if (resource.usage == "uav_srv") {
            descriptor_count += 2u;
        } else if (resource.usage == "rtv_srv" || resource.usage == "dsv_srv") {
            ++descriptor_count;
        } else if (resource.usage == "srv" || resource.usage == "uav" ||
                   (resource.usage == "cbv" &&
                    root_constant_resources.count(resource.resource_id) == 0u)) {
            ++descriptor_count;
        }
        if (resource.kind == "buffer" &&
            resource.size_bytes > max_buffer_bytes) {
            max_buffer_bytes = resource.size_bytes;
        }
        if (resource.kind == "texture2d") {
            max_texture2d_dimension =
                std::max(max_texture2d_dimension,
                         std::max(resource.width, resource.height));
        }
    }
    std::uint32_t max_root_dwords = 0u;
    for (const auto& root : root_signatures) {
        max_root_dwords = std::max(max_root_dwords, root.dword_cost);
    }
    std::uint32_t max_threads = 0u;
    for (const auto& shader : shaders) {
        const std::uint64_t total =
            static_cast<std::uint64_t>(shader.thread_group_x) *
            shader.thread_group_y * shader.thread_group_z;
        if (total > max_threads &&
            total <= std::numeric_limits<std::uint32_t>::max()) {
            max_threads = static_cast<std::uint32_t>(total);
        }
    }
    expect("max_cbv_srv_uav_descriptors_per_frame",
           capability.max_cbv_srv_uav_descriptors_per_frame, descriptor_count);
    expect("max_sampler_descriptors_per_frame",
           capability.max_sampler_descriptors_per_frame, sampler_count);
    expect("max_root_signature_dword_cost",
           capability.max_root_signature_dword_cost, max_root_dwords);
    expect("limit_max_texture_2d_dimension",
           capability.limit_max_texture_2d_dimension, max_texture2d_dimension);
    expect("limit_max_compute_threads_per_group",
           capability.limit_max_compute_threads_per_group, max_threads);
    expect("limit_max_buffer_bytes", capability.limit_max_buffer_bytes,
           max_buffer_bytes);
    expect("limit_swap_chain_buffer_count",
           capability.limit_swap_chain_buffer_count,
           has_present ? kSwapChainBufferCount : 0u);
    (void)initialization;
    return diagnostics.size() == before;
}

// A successful closed parse is the only authority for contextual raster
// binding reuse. No record carries a trusted exemption bit.
constexpr std::string_view kRasterInit = "compute.nw06.raster_init";
constexpr std::string_view kRasterSurface = "graphics.nw06.raster_surface";
constexpr std::string_view kRasterOutput = "compute.nw06.raster_output";
constexpr std::string_view kRasterSpatial = "compute.nw06.raster_spatial";
constexpr std::string_view kRasterPipeline = "init.create_graphics_pipeline_state";
constexpr std::string_view kRasterNames[]{"position0", "position1", "position2",
    "vertices", "indices", "instance", "args", "image0", "image1"};

struct RasterOwnership {
    std::set<std::uint32_t> resources, roots, shaders;
    std::set<std::uint32_t> fixed_source_attachments;
    std::set<std::size_t> initialization;
    std::map<std::size_t, std::size_t> bodies;
    std::set<std::tuple<std::uint32_t, std::uint32_t, std::uint32_t>> bindings;
    bool Binds(std::uint32_t root, std::uint32_t parameter, std::uint32_t resource) const {
        return bindings.count({root, parameter, resource}) != 0u;
    }
};

bool IsRasterFamily(std::string_view family) {
    return family == kRasterInit || family == kRasterSurface || family == kRasterOutput ||
           family == kRasterSpatial || family == kRasterSkinFamily;
}

bool AdvertisesRaster(const CapabilityRecord& cap) {
    return std::find(cap.required_init_instructions.begin(), cap.required_init_instructions.end(),
                     kRasterPipeline) != cap.required_init_instructions.end();
}

bool HasRasterRecords(const Package& package) {
    return AdvertisesRaster(package.capability) ||
        std::any_of(package.parameters.begin(), package.parameters.end(), [](const auto& p) { return IsRasterInitializationType(p.type); }) ||
        std::any_of(package.resources.begin(), package.resources.end(), [](const auto& r) { return IsRasterFamily(r.pass_family); }) ||
        std::any_of(package.root_signatures.begin(), package.root_signatures.end(), [](const auto& r) { return IsRasterFamily(r.family); }) ||
        std::any_of(package.shaders.begin(), package.shaders.end(), [](const auto& r) { return IsRasterFamily(r.family); }) ||
        std::any_of(package.initialization.begin(), package.initialization.end(), [](const auto& op) { return op.opcode == kRasterPipeline; }) ||
        std::any_of(package.frame.begin(), package.frame.end(), [](const auto& op) {
            return op.opcode == "frame.set_indexed_mesh" || op.opcode == "frame.set_viewport_scissor"; });
}

bool RasterV1DescriptorShape(const ResourceDescriptor& r) {
    if (r.binding_space || r.flags || r.array_size != 1u || r.mip_levels != 1u) return false;
    if (r.pass_family == kRasterInit) {
        if (r.kind != "buffer" || r.width || r.height || r.depth || r.binding_slot > 8u ||
            r.name != kRasterNames[r.binding_slot]) return false;
        const auto slot = r.binding_slot;
        const auto usage = slot == 3u || slot == 4u || slot == 6u ? "uav" : "uav_srv";
        const auto format = slot == 3u ? "DXGI_FORMAT_R32G32B32A32_FLOAT" : "DXGI_FORMAT_R32_UINT";
        if (r.usage != usage || r.format != format) return false;
        if (slot < 3u) return r.size_bytes >= 8u*12u && r.size_bytes <= 4098u*12u && r.size_bytes%12u == 0u;
        if (slot == 3u) return r.size_bytes >= 8u*32u && r.size_bytes <= 4098u*32u && r.size_bytes%32u == 0u;
        if (slot == 4u) return r.size_bytes >= 6u*24u && r.size_bytes <= 4096u*24u && r.size_bytes%24u == 0u;
        if (slot == 5u) return r.size_bytes == 80u;
        if (slot == 6u) return r.size_bytes == 20u;
        return r.size_bytes >= 20u && r.size_bytes <= 87381u*4u && r.size_bytes%4u == 0u;
    }
    return r.pass_family == kRasterSurface && r.kind == "texture2d" && !r.binding_slot && !r.depth &&
        r.width >= 2u && r.width <= 8192u && r.height >= 2u && r.height <= 8192u &&
        r.size_bytes == 4ull*r.width*r.height &&
        ((r.name == "color" && r.usage == "rtv_srv" && r.format == "DXGI_FORMAT_R8G8B8A8_UNORM") ||
         (r.name == "depth" && r.usage == "dsv" && r.format == "DXGI_FORMAT_D32_FLOAT"));
}

bool RasterMultipartDescriptorShape(const ResourceDescriptor& r) {
    if (r.pass_family != kRasterInit || r.kind != "buffer" || r.width || r.height || r.depth ||
        r.binding_space || r.flags || r.array_size != 1u || r.mip_levels != 1u || r.binding_slot > 32u ||
        r.format != (r.binding_slot == 3u ? "DXGI_FORMAT_R32G32B32A32_FLOAT" : "DXGI_FORMAT_R32_UINT")) return false;
    constexpr std::string_view names[]{"pair_positions", "partial_bounds", "pair_bounds", "vertices", "indices",
                                       "height", "work_a", "work_b", "parts"};
    const auto slot = r.binding_slot;
    const auto size = r.size_bytes;
    auto array = [size](std::uint64_t element, std::uint64_t max_count) {
        return size >= element && size <= element * max_count && size % element == 0u;
    };
    if (slot < 9u) {
        if (r.name != names[slot] || r.usage != (slot == 8u ? "srv" : "uav")) return false;
        constexpr std::uint64_t units[]{12u, 24u, 24u, 32u, 4u, 4u, 8u, 8u};
        constexpr std::uint64_t counts[]{8192u, 128u, 1u, 8192u, 65536u, 1048576u, 1048576u, 1048576u};
        return slot == 8u ? size >= 80u && size <= 528u && (size - 16u) % 64u == 0u
                          : array(units[slot], counts[slot]);
    }
    if (slot < 17u) return r.name == "instances" + std::to_string(slot - 9u) && r.usage == "uav_srv" && array(80u, 32u);
    if (slot < 25u) return r.name == "arguments" + std::to_string(slot - 17u) && r.usage == "uav" && size == 20u;
    return r.name == "display" + std::to_string(slot - 25u) && r.usage == "uav_srv" && array(4u, 1398101u);
}

bool RasterSpatialDescriptorShape(const ResourceDescriptor& r) {
    return r.pass_family == kRasterSpatial && r.kind == "texture2d" &&
        r.format == "DXGI_FORMAT_R8G8B8A8_UNORM" && r.usage == "uav_srv" &&
        ((r.binding_slot == 0u && r.name == "spatial_a") || (r.binding_slot == 1u && r.name == "spatial_b")) &&
        !r.binding_space && !r.depth && !r.flags && r.array_size == 1u && r.mip_levels == 1u &&
        r.width >= 1u && r.width <= kMaxTexture2dDimension &&
        r.height >= 1u && r.height <= kMaxTexture2dDimension && r.size_bytes == 4ull*r.width*r.height;
}

bool RasterGroupedDescriptorShape(const ResourceDescriptor& r) {
    if (r.pass_family != kRasterInit || r.kind != "buffer" || r.width || r.height || r.depth ||
        r.binding_space || r.flags || r.array_size != 1u || r.mip_levels != 1u) return false;
    const auto slot = r.binding_slot;
    const auto size = r.size_bytes;
    if (slot <= 3u) return RasterV1DescriptorShape(r);
    if (r.format != "DXGI_FORMAT_R32_UINT") return false;
    if (slot == 4u) return r.name == "indices" && r.usage == "uav" && size >= 144u && size <= 24576u*4u && size%12u == 0u;
    if (slot == 8u) return r.name == "parts" && r.usage == "srv" && (size == 144u || size == 208u || size == 272u);
    if (slot == 9u || slot == 10u) return r.name == "instance" + std::to_string(slot-9u) && r.usage == "uav_srv" && size == 80u;
    if (slot == 17u || slot == 18u) return r.name == "args" + std::to_string(slot-17u) && r.usage == "uav" && size == 20u;
    return slot >= 25u && slot <= 28u && r.name == "image" + std::to_string(slot-25u) && r.usage == "uav_srv" &&
        size >= 20u && size <= 87381u*4u && size%4u == 0u;
}

bool RasterGeneratedDescriptorShape(const ResourceDescriptor& r) {
    if (r.pass_family != kRasterInit || r.kind != "buffer" || r.width || r.height || r.depth ||
        r.binding_space || r.flags || r.array_size != 1u || r.mip_levels != 1u) return false;
    const auto slot = r.binding_slot;
    const auto size = r.size_bytes;
    if (slot == 3u) return r.name == "vertices" && r.usage == "uav" && r.format == "DXGI_FORMAT_R32G32B32A32_FLOAT" &&
        size >= 8u*32u && size <= 16384u*32u && size%32u == 0u;
    if (slot != 7u && slot != 8u && slot != 9u && slot != 10u &&
        !(slot >= 17u && slot <= 19u)) return RasterGroupedDescriptorShape(r);
    if (r.format != "DXGI_FORMAT_R32_UINT") return false;
    if (slot == 7u) return r.name == "position3" && r.usage == "uav_srv" &&
        size >= 8u*12u && size <= 4098u*12u && size%12u == 0u;
    if (slot == 8u) return r.name == "parts" && r.usage == "srv" &&
        size >= 208u && size <= 400u && (size-16u)%64u == 0u;
    if (slot == 9u || slot == 10u) return r.name == "instance_bank" + std::to_string(slot-9u) &&
        r.usage == "uav_srv" && size >= 80u && size <= 64u*1024u*1024u && size%80u == 0u;
    return r.name == "draw_args" + std::to_string(slot-17u) && r.usage == "uav" && size == 20u;
}

constexpr std::array<std::uint32_t, 3u> kRasterSourceBankCounts{3u, 72u, 1u};
constexpr std::uint32_t kRasterSourceRows = 16u;
constexpr std::uint32_t kRasterSourceTableBytes = 16u + 64u*kRasterSourceRows;
constexpr std::uint32_t kRasterSourceExtent = 1024u, kRasterSourcePool = 256u;
constexpr std::uint32_t kRasterHierarchyTableBytes = 6672u;

constexpr std::uint32_t kRasterSkinTableBytes = 6736u;
constexpr std::uint32_t kRasterSkinRecipeBytes = 87000u*4u;
constexpr std::uint32_t kRasterSkinIndexBytes = 98304u;

bool RasterSkinTableShape(const ResourceDescriptor& r) {
    return r.pass_family == kRasterInit && r.kind == "buffer" && !r.width && !r.height && !r.depth &&
        !r.binding_space && !r.flags && r.array_size == 1u && r.mip_levels == 1u &&
        r.binding_slot == 8u && r.name == "parts" && r.usage == "srv" && r.format == "DXGI_FORMAT_R32_UINT" &&
        r.size_bytes >= 480u && r.size_bytes <= kRasterSkinTableBytes && r.size_bytes%16u == 0u;
}

bool RasterSkinDescriptorShape(const ResourceDescriptor& r) {
    if (r.kind != "buffer" || r.width || r.height || r.depth || r.binding_space || r.flags ||
        r.array_size != 1u || r.mip_levels != 1u) return false;
    const auto type = RasterSkinPayloadType(r);
    const auto size = r.size_bytes;
    if (!type.empty()) {
        if (r.format != "DXGI_FORMAT_R32_UINT") return false;
        if (type == kRasterSkinRecipeType) return size >= 128u && size <= kRasterSkinRecipeBytes && size%4u == 0u;
        return size >= 24u && size <= kRasterSkinIndexBytes && size%24u == 0u;
    }
    if (r.pass_family != kRasterSkinFamily || r.usage != "uav") return false;
    if (r.binding_slot == 1u) return r.name == "skin_scratch" && r.format == "DXGI_FORMAT_R32_UINT" &&
        size && size <= 4u*(24u*128u+4u*2048u+4u*4096u) && size%16u == 0u;
    return r.binding_slot == 2u && r.name == "skin_vertices" && r.format == "DXGI_FORMAT_R32G32B32A32_FLOAT" &&
        size >= 32u*3u && size <= 32u*4096u && size%32u == 0u;
}

bool RasterHierarchyDescriptorShape(const ResourceDescriptor& r) {
    if (r.pass_family != kRasterInit || r.kind != "buffer" || r.width || r.height || r.depth ||
        r.binding_space || r.flags || r.array_size != 1u || r.mip_levels != 1u || r.format != "DXGI_FORMAT_R32_UINT") return false;
    const auto slot = r.binding_slot;
    if (slot == 8u) return r.name == "parts" && r.usage == "srv" && r.size_bytes >= 416u &&
        r.size_bytes <= kRasterHierarchyTableBytes && r.size_bytes%16u == 0u;
    if (slot >= 9u && slot <= 16u) return r.name == "instance_bank" + std::to_string(slot-9u) &&
        r.usage == "uav_srv" && r.size_bytes >= 80u && r.size_bytes <= 2560u && r.size_bytes%80u == 0u;
    if (slot == 17u && r.usage == "uav" && r.size_bytes == 20u) {
        for (std::uint32_t i = 0u; i < 32u; ++i) if (r.name == "draw_args" + std::to_string(i)) return true;
        return false;
    }
    return slot >= 32u && slot <= 39u && r.name == "image" + std::to_string(slot-32u) &&
        r.usage == "uav_srv" && r.size_bytes >= 20u && r.size_bytes <= 87381u*4u && r.size_bytes%4u == 0u;
}

bool RasterHierarchyTableShape(const ResourceDescriptor& r, std::string_view type) {
    return r.binding_slot == 8u &&
        (type == kRasterSkinPartsType ? RasterSkinTableShape(r) : RasterHierarchyDescriptorShape(r));
}

bool RasterSourceDescriptorShape(const ResourceDescriptor& r) {
    if (r.pass_family != kRasterInit || r.kind != "buffer" || r.width || r.height || r.depth ||
        r.binding_space || r.flags || r.array_size != 1u || r.mip_levels != 1u || r.format != "DXGI_FORMAT_R32_UINT") return false;
    const auto slot = r.binding_slot;
    if (slot == 8u) return r.name == "parts" && r.usage == "srv" && r.size_bytes == kRasterSourceTableBytes;
    if (slot >= 9u && slot <= 11u) return r.name == "instance_bank" + std::to_string(slot-9u) &&
        r.usage == "uav_srv" && r.size_bytes == 80u*kRasterSourceBankCounts[slot-9u];
    if (slot >= 17u && slot <= 25u) return r.name == "draw_args" + std::to_string(slot-17u) &&
        r.usage == "uav" && r.size_bytes == 20u;
    return slot >= 32u && slot <= 38u && r.name == "image" + std::to_string(slot-32u) &&
        r.usage == "uav_srv" && r.size_bytes >= 20u && r.size_bytes <= 87381u*4u && r.size_bytes%4u == 0u;
}

constexpr std::uint32_t kMaxCageVertexBytes = 65536u * 32u;
constexpr std::uint32_t kMaxCageIndexBytes = 98304u * 4u;
constexpr std::uint32_t kMaxRasterGeometryBytes = 8u * 1024u * 1024u;

bool RasterCageDescriptorShape(const ResourceDescriptor& r) {
    if (r.kind != "buffer" || r.width || r.height || r.depth || r.binding_space ||
        r.flags || r.array_size != 1u || r.mip_levels != 1u) return false;
    const auto type = RasterCagePayloadType(r);
    if (type == kRasterCageVerticesType)
        return r.format == "DXGI_FORMAT_R32G32B32A32_FLOAT" &&
            r.size_bytes >= 96u && r.size_bytes <= kMaxCageVertexBytes && r.size_bytes % 32u == 0u;
    return type == kRasterCageIndicesType && r.format == "DXGI_FORMAT_R32_UINT" &&
        r.size_bytes >= 12u && r.size_bytes <= kMaxCageIndexBytes && r.size_bytes % 12u == 0u;
}

bool RasterDescriptorShape(const ResourceDescriptor& r) {
    return IsRasterSubdivisionStencilResource(r) || IsRasterMeshTopologyResource(r) || RasterV1DescriptorShape(r) ||
        RasterMultipartDescriptorShape(r) || RasterSpatialDescriptorShape(r) ||
        RasterGroupedDescriptorShape(r) || RasterCageDescriptorShape(r) || RasterGeneratedDescriptorShape(r) ||
        RasterSourceDescriptorShape(r) || RasterHierarchyDescriptorShape(r) ||
        RasterSkinTableShape(r) || RasterSkinDescriptorShape(r);
}

bool HasRetainedRecords(const Package& package) {
    return std::any_of(package.parameters.begin(), package.parameters.end(), [](const auto& p) {
        return IsRetainedDrawsType(p.type) || IsRetainedGeometryRecipeType(p.type) || p.type == kRetainedPrototypeRecipeType || IsRetainedShellImageType(p.type) || p.type == kRetainedSpatialType || RetainedV12PayloadLimit(p.type);
    }) ||
        std::any_of(package.resources.begin(), package.resources.end(), [](const auto& r) { return IsRetainedFamily(r.pass_family); }) ||
        std::any_of(package.root_signatures.begin(), package.root_signatures.end(), [](const auto& r) { return IsRetainedFamily(r.family); }) ||
        std::any_of(package.shaders.begin(), package.shaders.end(), [](const auto& s) { return IsRetainedFamily(s.family); }) ||
        std::any_of(package.initialization.begin(), package.initialization.end(), [](const auto& op) { return IsRetainedInitGraphics(op.opcode); });
}

bool RetainedDescriptorShape(const ResourceDescriptor& r) {
    if (r.pass_family == kRetainedInitV12) {
        if (r.kind != "buffer" || r.flags || r.binding_space || r.width || r.height || r.depth ||
            r.array_size != 1u || r.mip_levels != 1u || !r.size_bytes || r.size_bytes % 4u ||
            r.size_bytes > 8u * 1024u * 1024u) return false;
        if (IsRetainedSpatialResource(r) || !RetainedV12PayloadType(r).empty()) return true;
        const auto uint32 = r.format == "DXGI_FORMAT_R32_UINT";
        const auto float4 = r.format == "DXGI_FORMAT_R32G32B32A32_FLOAT";
        if (r.binding_slot == 8u) return uint32 && r.usage == "srv" && r.name == "draw_table" &&
            r.size_bytes >= 128u && r.size_bytes <= kMaxRetainedDrawBytesV12;
        if (IsRetainedRawFrameBank(r)) {
            const auto stride = r.binding_slot == 21u ? 80u : 64u;
            return uint32 && r.size_bytes % stride == 0u && r.size_bytes <= stride * 32u;
        }
        if (r.binding_slot == 16u || r.binding_slot == 17u)
            return float4 && r.usage == "uav" && r.name == (r.binding_slot == 16u ? "shell_work_a" : "shell_work_b") &&
                (r.size_bytes == 1728u || r.size_bytes == 4800u || r.size_bytes == 15552u);
    }
    const bool composition_init = r.pass_family == kRetainedInitV8 || r.pass_family == kRetainedInitV9 || r.pass_family == kRetainedInitV10;
    if (r.pass_family == kRetainedInitV10 && r.binding_slot == kRetainedSpatialSlot) return IsRetainedSpatialResource(r);
    if(r.pass_family==kRetainedInitV10 && (r.binding_slot==15u || r.binding_slot==18u))
        return !RetainedShellImagePayloadType(r).empty();
    if(r.pass_family==kRetainedInitV10 && (r.binding_slot==16u || r.binding_slot==17u))
        return r.name==(r.binding_slot==16u?"shell_work_a":"shell_work_b") && r.kind=="buffer" && r.usage=="uav" &&
            r.format=="DXGI_FORMAT_R32G32B32A32_FLOAT" && !r.binding_space && !r.flags && !r.width && !r.height && !r.depth &&
            r.array_size==1u && r.mip_levels==1u && (r.size_bytes==1728u || r.size_bytes==4800u || r.size_bytes==15552u);
    if ((r.pass_family == kRetainedInitV2 || r.pass_family == kRetainedInitV4 || r.pass_family == kRetainedInitV6 || r.pass_family == kRetainedInitV7 || composition_init) &&
        r.binding_slot == kRetainedGeometryRecipeSlot)
        return IsRetainedGeometryRecipeResource(r);
    if (r.pass_family == kRetainedInitV7 && r.binding_slot == kRetainedPrototypeRecipeSlot)
        return IsRetainedPrototypeRecipeResource(r);
    if (r.binding_space || r.flags || r.array_size != 1u || r.mip_levels != 1u || r.depth) return false;
    struct Role { std::string_view name, usage, format; };
    constexpr std::string_view uint_format = "DXGI_FORMAT_R32_UINT", float_format = "DXGI_FORMAT_R32G32B32A32_FLOAT";
    constexpr std::string_view rgba = "DXGI_FORMAT_R8G8B8A8_UNORM", d32 = "DXGI_FORMAT_D32_FLOAT";
    constexpr Role buffers[]{
        {"draw_table", "srv", uint_format}, {"attenuation", "uav_srv", uint_format},
        {"receiver_vertices", "uav", float_format}, {"receiver_indices", "uav", uint_format},
        {"attributes", "uav_srv", uint_format}, {"poses", "uav_srv", uint_format},
        {"producer_vertices", "uav", float_format}, {"producer_indices", "uav", uint_format},
        {"image", "uav_srv", uint_format}, {"image_work", "uav", uint_format}, {"arguments", "uav", uint_format},
    };
    constexpr Role targets[]{
        {"producer_color", "rtv_srv", rgba}, {"producer_depth", "dsv", d32},
        {"color", "rtv_srv", rgba}, {"depth", "dsv", d32},
        {"shadow_color", "rtv", rgba}, {"shadow_depth", "dsv_srv", d32},
    };
    const auto slot = r.binding_slot;
    auto matches = [&](const Role& role) { return std::tie(r.name, r.usage, r.format) == std::tie(role.name, role.usage, role.format); };
    if (r.pass_family == kRetainedInitV3 || r.pass_family == kRetainedInitV5 || r.pass_family == kRetainedInitV6 || r.pass_family == kRetainedInitV7 || composition_init || r.pass_family == kRetainedInitV12) {
        constexpr Role static_buffers[]{
            {"draw_table", "srv", uint_format}, {"attenuation", "uav_srv", uint_format},
            {"receiver_vertices", "uav", float_format}, {"receiver_indices", "uav", uint_format},
            {"image", "uav_srv", uint_format}, {"image_work_a", "uav", uint_format},
            {"image_work_b", "uav", uint_format}, {"arguments", "uav", uint_format},
        };
        if (composition_init && slot == 8u)
            return r.kind == "buffer" && !r.width && !r.height && matches(static_buffers[0]) &&
                r.size_bytes >= 128u && r.size_bytes <= kMaxRetainedDrawBytesV8 && r.size_bytes % 4u == 0u;
        if (r.kind != "buffer" || r.width || r.height || slot >= std::size(static_buffers) || !matches(static_buffers[slot]) ||
            (composition_init && !slot)) return false;
        const auto size = r.size_bytes;
        if (slot == 0u && r.pass_family == kRetainedInitV7)
            return size >= 256u && size <= kMaxRetainedDrawBytesV7 && (size - 128u) % 128u == 0u;
        if (slot == 0u && r.pass_family == kRetainedInitV6)
            return size == 1088u || size == 2624u || size == 4160u;
        if (slot == 0u) return r.pass_family != kRetainedInitV12 && size == 2080u;
        if (slot == 1u) return size == 32u * 32u * 32u * 4u;
        if (slot == 2u || slot == 3u) {
            const auto stride = slot == 2u ? 96u : 12u;
            return size >= stride && size <= 16384u * stride && size % stride == 0u;
        }
        if (slot == 4u) return size >= 20u && size <= 4u * 1398101u && size % 4u == 0u;
        if (slot == 5u || slot == 6u) return size >= 32u && size <= 8u * 1048576u && size % 8u == 0u;
        return size == 20u;
    }
    if ((r.pass_family == kRetainedSurfaceV10 || r.pass_family == kRetainedSurfaceV12) && (r.name == "retained_spatial_a" || r.name == "retained_spatial_b")) {
        return r.kind == "texture2d" && slot == 1u && r.usage == "uav_srv" && r.format == rgba &&
            r.width >= 2u && r.width <= 1024u && r.height >= 2u && r.height <= 1024u &&
            std::has_single_bit(r.width) && std::has_single_bit(r.height) && r.width * r.height <= 524288u &&
            r.size_bytes == 4ull * r.width * r.height;
    }
    if (r.pass_family == kRetainedSurfaceV3 || r.pass_family == kRetainedSurfaceV5 || r.pass_family == kRetainedSurfaceV6 || r.pass_family == kRetainedSurfaceV7 || r.pass_family == kRetainedSurfaceV8 || r.pass_family == kRetainedSurfaceV9 || r.pass_family == kRetainedSurfaceV10 || r.pass_family == kRetainedSurfaceV12) {
        constexpr Role static_targets[]{
            {"color", "rtv_srv", rgba}, {"depth", "dsv", d32},
            {"shadow_color", "rtv", rgba}, {"shadow_depth", "dsv_srv", d32},
        };
        if (r.kind != "texture2d" || slot >= std::size(static_targets) || !matches(static_targets[slot]) ||
            r.size_bytes != 4ull * r.width * r.height) return false;
        if ((r.pass_family == kRetainedSurfaceV9 || r.pass_family == kRetainedSurfaceV10 || r.pass_family == kRetainedSurfaceV12) && slot < 2u)
            return r.width >= 2u && r.width <= 1024u && r.height >= 2u && r.height <= 1024u &&
                std::has_single_bit(r.width) && std::has_single_bit(r.height) && r.width * r.height <= 524288u;
        return slot < 2u ? r.width >= 2u && r.width <= 8192u && r.height >= 2u && r.height <= 8192u
                         : r.width == 512u && r.height == 512u;
    }
    if (r.pass_family == kRetainedInitV4 && slot >= 11u) {
        constexpr Role sampled_buffers[]{
            {"sampled_image", "uav_srv", uint_format},
            {"sampled_work_a", "uav", uint_format}, {"sampled_work_b", "uav", uint_format},
        };
        if (r.kind != "buffer" || r.width || r.height || slot > 13u || !matches(sampled_buffers[slot - 11u])) return false;
        return slot == 11u ? r.size_bytes >= 20u && r.size_bytes <= 5592404u && r.size_bytes % 4u == 0u
                           : r.size_bytes >= 32u && r.size_bytes <= 8388608u && r.size_bytes % 8u == 0u;
    }
    if (IsRetainedInitFamily(r.pass_family)) {
        if (r.kind != "buffer" || r.width || r.height || slot >= std::size(buffers) || !matches(buffers[slot])) return false;
        constexpr std::uint64_t stride[]{0u, 32u*32u*32u*4u, 24u*32u, 36u*4u, 32u, 64u, 3u*32u, 3u*4u, 4u*349525u, 8u*349525u, 20u};
        const bool multiple_receivers = r.pass_family == kRetainedInitV2 || r.pass_family == kRetainedInitV4;
        const auto fragments = multiple_receivers ? 1536u : 1024u;
        const auto triangles = multiple_receivers ? 16384u : 4096u;
        const std::uint32_t counts[]{0u, 1u, fragments, fragments, fragments, fragments, triangles, triangles, 1u, 1u, 1u};
        const auto size = r.size_bytes;
        if (slot == 0u) {
            const auto header = r.pass_family == kRetainedInitV4 ? 64u : 16u;
            return size >= header + 17u * 128u && size <= header + 128u * kMaxRetainedDraws && (size - header) % 128u == 0u;
        }
        return size >= stride[slot] && size <= stride[slot] * counts[slot] && size % stride[slot] == 0u;
    }
    if (!IsRetainedSurfaceFamily(r.pass_family) || r.kind != "texture2d" || slot >= std::size(targets) ||
        !matches(targets[slot]) || r.size_bytes != 4ull * r.width * r.height) return false;
    if (slot == 2u || slot == 3u) return r.width >= 2u && r.width <= 8192u && r.height >= 2u && r.height <= 8192u;
    return r.width == 512u && r.height == 512u;
}

bool IsKnownPassFamily(std::string_view family);

bool ValidateResources(const std::vector<ResourceDescriptor>& resources,
                       std::vector<Diagnostic>& diagnostics, bool extended_cue_buffers,
                       bool native_uhd, const RasterOwnership* raster, bool defer_raster
#if defined(NW_PACKAGE_FRAME_RESOLVE_TOOLS) && NW_PACKAGE_FRAME_RESOLVE_TOOLS && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
                       , bool neutral_ingress = false
#endif
                       ) {
    const std::size_t before = diagnostics.size();
    std::set<std::uint32_t> ids;
    std::set<std::string> bindings;
    std::map<std::string, std::set<std::uint32_t>> binding_ids;
    bool has_params = false;
    bool has_output = false;
    for (const auto& resource : resources) {
        auto error = [&](std::string code, std::string message) {
            AddDiagnostic(diagnostics, std::move(code), std::move(message),
                          std::string(kSectionResources));
        };
        if (resource.resource_id == 0u) {
            error("package_resource_id", "resource id must be positive");
        }
        if (!ids.insert(resource.resource_id).second) {
            error("package_resource_id", "duplicate resource id");
        }
        if (resource.name.empty() || resource.pass_family.empty()) {
            error("package_resource_malformed",
                  "resource name and pass_family must be non-empty");
        }
        if (resource.kind != "buffer" && resource.kind != "texture2d" &&
            resource.kind != "texture3d") {
            error("package_resource_kind", "unknown resource kind");
        }
        if (resource.format != "DXGI_FORMAT_R8G8B8A8_UNORM" &&
            resource.format != "DXGI_FORMAT_R32G32B32A32_FLOAT" &&
            resource.format != "DXGI_FORMAT_R32_UINT" &&
            resource.format != "DXGI_FORMAT_D32_FLOAT") {
            error("package_resource_format", "unknown DXGI format");
        }
        if (resource.usage != "uav" && resource.usage != "srv" &&
            resource.usage != "cbv" && resource.usage != "sampler" &&
            resource.usage != "rtv" && resource.usage != "dsv" &&
            resource.usage != "readback" && resource.usage != "uav_srv" &&
            resource.usage != "rtv_srv" && resource.usage != "dsv_srv") {
            error("package_resource_usage", "unknown resource usage");
        }
        const bool has_format =
            resource.format == "DXGI_FORMAT_R8G8B8A8_UNORM" ||
            resource.format == "DXGI_FORMAT_R32G32B32A32_FLOAT" ||
            resource.format == "DXGI_FORMAT_R32_UINT" ||
            resource.format == "DXGI_FORMAT_D32_FLOAT";
        if (resource.kind == "buffer" && !has_format) {
            error("package_resource_format", "buffer resource has no valid format");
        }
        if (resource.kind == "buffer") {
            if (resource.usage != "cbv" && resource.usage != "srv" &&
                resource.usage != "uav" && resource.usage != "uav_srv" &&
                resource.usage != "readback" &&
                resource.usage != "sampler") {
                error("package_resource_usage",
                      "buffer resource has an incompatible usage");
            }
            if (resource.width != 0u || resource.height != 0u ||
                resource.depth != 0u) {
                error("package_resource_dimensions",
                      "buffer resource must not declare texture dimensions");
            }
            if (resource.size_bytes == 0u ||
                resource.size_bytes > BufferLimit(resource, extended_cue_buffers, native_uhd)) {
                error("package_resource_dimensions",
                      "buffer size is outside the baseline limits");
            }
            if (resource.array_size != 1u || resource.mip_levels != 1u) {
                error("package_resource_dimensions",
                      "buffer must be a single array slice/mip");
            }
        } else if (resource.kind == "texture2d") {
            if (resource.usage != "srv" && resource.usage != "uav" &&
                resource.usage != "uav_srv" && resource.usage != "rtv" &&
                resource.usage != "rtv_srv" && resource.usage != "dsv" && resource.usage != "dsv_srv") {
                error("package_resource_usage",
                      "texture2d resource has an incompatible usage");
            }
            const bool dimensions_valid =
                resource.width >= 1u &&
                resource.width <= kMaxTexture2dDimension &&
                resource.height >= 1u &&
                resource.height <= kMaxTexture2dDimension &&
                resource.depth <= 1u;
            if (resource.width == 0u ||
                resource.width > kMaxTexture2dDimension ||
                resource.height == 0u ||
                resource.height > kMaxTexture2dDimension) {
                error("package_resource_dimensions",
                      "texture2d dimensions exceed the baseline limit");
            }
            if (resource.depth > 1u) {
                error("package_resource_dimensions",
                      "texture2d depth must be 0 or 1");
            }
            const bool array_valid =
                resource.array_size >= 1u &&
                resource.array_size <= kMaxTextureArraySize;
            if (!array_valid) {
                error("package_resource_dimensions",
                      "texture2d array_size exceeds the baseline limit");
            }
            std::uint32_t max_mip_levels = 0u;
            const std::uint32_t max_dimension =
                std::max(resource.width, resource.height);
            for (std::uint32_t value = max_dimension; value > 0u;
                 value >>= 1u) {
                ++max_mip_levels;
            }
            const bool mip_valid =
                resource.mip_levels >= 1u &&
                resource.mip_levels <= kMaxMipLevels &&
                resource.mip_levels <= max_mip_levels;
            if (!mip_valid) {
                error("package_resource_dimensions",
                      "texture2d mip_levels is invalid for its dimensions");
            }
            const std::uint64_t bytes_per_element =
                resource.format == "DXGI_FORMAT_R32G32B32A32_FLOAT" ? 16u :
                resource.format == "DXGI_FORMAT_R8G8B8A8_UNORM" ? 4u :
                resource.format == "DXGI_FORMAT_D32_FLOAT" ? 4u : 4u;
            std::uint64_t computed = 0u;
            bool overflow = false;
            if (dimensions_valid && array_valid && mip_valid) {
                for (std::uint32_t mip = 0u; mip < resource.mip_levels;
                     ++mip) {
                    const std::uint64_t level_width =
                        std::max(1u, resource.width >> mip);
                    const std::uint64_t level_height =
                        std::max(1u, resource.height >> mip);
                    const std::uint64_t level = level_width * level_height;
                    if (level > UINT64_MAX / bytes_per_element ||
                        level * bytes_per_element >
                            UINT64_MAX / resource.array_size) {
                        overflow = true;
                        break;
                    }
                    computed += level * bytes_per_element *
                                resource.array_size;
                }
            }
            if (dimensions_valid && array_valid && mip_valid &&
                (overflow || computed == 0u ||
                 computed > kMaxBufferBytes ||
                 resource.size_bytes != computed)) {
                error("package_resource_dimensions",
                      "texture2d size does not match its checked allocation");
            }
        } else {
            if (resource.usage != "srv" && resource.usage != "uav") {
                error("package_resource_usage",
                      "texture3d resource has an incompatible usage");
            }
            const bool dimensions_valid =
                resource.width >= 1u && resource.width <= 2048u &&
                resource.height >= 1u && resource.height <= 2048u &&
                resource.depth >= 1u && resource.depth <= 2048u;
            if (!dimensions_valid) {
                error("package_resource_dimensions",
                      "texture3d dimensions exceed 2048");
            }
            const bool array_valid = resource.array_size == 1u;
            if (!array_valid) {
                error("package_resource_dimensions",
                      "texture3d must be a single array slice");
            }
            std::uint32_t max_mip_levels = 0u;
            const std::uint32_t max_dimension =
                std::max(std::max(resource.width, resource.height),
                         resource.depth);
            for (std::uint32_t value = max_dimension; value > 0u;
                 value >>= 1u) {
                ++max_mip_levels;
            }
            const bool mip_valid =
                resource.mip_levels >= 1u &&
                resource.mip_levels <= kMaxMipLevels &&
                resource.mip_levels <= max_mip_levels;
            if (!mip_valid) {
                error("package_resource_dimensions",
                      "texture3d mip_levels is invalid for its dimensions");
            }
            const std::uint64_t bytes_per_element =
                resource.format == "DXGI_FORMAT_R32G32B32A32_FLOAT" ? 16u :
                resource.format == "DXGI_FORMAT_R8G8B8A8_UNORM" ? 4u :
                resource.format == "DXGI_FORMAT_D32_FLOAT" ? 4u : 4u;
            std::uint64_t computed = 0u;
            bool overflow = false;
            if (dimensions_valid && array_valid && mip_valid) {
                for (std::uint32_t mip = 0u; mip < resource.mip_levels;
                     ++mip) {
                    const std::uint64_t level_width =
                        std::max(1u, resource.width >> mip);
                    const std::uint64_t level_height =
                        std::max(1u, resource.height >> mip);
                    const std::uint64_t level_depth =
                        std::max(1u, resource.depth >> mip);
                    const std::uint64_t level =
                        level_width * level_height;
                    if (level_depth != 0u &&
                        level > UINT64_MAX / level_depth) {
                        overflow = true;
                        break;
                    }
                    const std::uint64_t volume = level * level_depth;
                    if (volume > UINT64_MAX / bytes_per_element) {
                        overflow = true;
                        break;
                    }
                    computed += volume * bytes_per_element;
                }
            }
            if (dimensions_valid && array_valid && mip_valid &&
                (overflow || computed == 0u ||
                 computed > kMaxBufferBytes ||
                 resource.size_bytes != computed)) {
                error("package_resource_dimensions",
                      "texture3d size does not match its checked allocation");
            }
        }
        const std::string binding_key = resource.pass_family + "/" +
                                        resource.usage + "/" +
                                        std::to_string(resource.binding_space) +
                                        ":" +
                                        std::to_string(resource.binding_slot);
        if (resource.binding_slot > 4095u || resource.binding_space > 15u) {
            error("package_resource_binding",
                  "resource binding slot/space is out of range");
        }
#if defined(NW_PACKAGE_FRAME_RESOLVE_TOOLS) && NW_PACKAGE_FRAME_RESOLVE_TOOLS && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        const bool neutral_attachment = neutral_ingress &&
            resource.pass_family == frame_color_resolve::kFamily;
        if (neutral_attachment && !frame_color_resolve::IsIngressAttachment(resource)) {
            error("package_frame_color_resolve", "wrong declared neutral resolve attachment shape");
        }
#endif
        bool transient_shared_range = resource.usage == "uav" || resource.usage == "srv";
        const bool retained = IsRetainedFamily(resource.pass_family);
        if (retained || IsRasterFamily(resource.pass_family)) {
            const bool exact_shape = retained ? RetainedDescriptorShape(resource) : RasterDescriptorShape(resource);
            transient_shared_range = exact_shape && (defer_raster ||
                (raster && raster->resources.count(resource.resource_id) &&
                 std::all_of(binding_ids[binding_key].begin(), binding_ids[binding_key].end(),
                    [&](auto id) { return raster->resources.count(id) != 0u; })));
            if (!exact_shape) error("package_resource_binding_contract",
                "new raster descriptor does not have an exact declared role shape");
        } else if (resource.usage == "dsv_srv") {
            error("package_resource_binding_contract", "depth SRV view requires a closed retained shadow role");
        }
        binding_ids[binding_key].insert(resource.resource_id);
        if (!bindings.insert(binding_key).second &&
            !transient_shared_range) {
            error("package_resource_binding_collision",
                  "duplicate resource binding");
        }
        if (resource.pass_family == "compute.math_noise") {
            const bool params = resource.usage == "cbv" &&
                                resource.binding_slot == 0u &&
                                resource.binding_space == 0u;
            const bool output = resource.usage == "uav" &&
                                resource.binding_slot == 0u &&
                                resource.binding_space == 0u;
            const bool prepared = resource.name == "film_prepared" && resource.usage == "uav" &&
                                  resource.binding_slot == 1u && resource.binding_space == 0u;
            const bool input = resource.usage == "srv" &&
                resource.binding_slot == (resource.name == "film_current" ? 1u : resource.name == "film_previous" ? 2u : 0u) &&
                resource.binding_space == 0u;
            const bool sampler = resource.usage == "sampler" &&
                                 resource.binding_slot == 0u &&
                                 resource.binding_space == 0u;
            if (!params && !output && !input && !sampler && !prepared) {
                error("package_resource_binding_contract",
                      "resource does not obey the fixed compute.math_noise convention");
            }
            has_params = has_params || params;
            has_output = has_output || output;
#if defined(NW_PACKAGE_FRAME_RESOLVE_TOOLS) && NW_PACKAGE_FRAME_RESOLVE_TOOLS && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        } else if (!neutral_attachment && !IsKnownPassFamily(resource.pass_family)) {
#else
        } else if (!IsKnownPassFamily(resource.pass_family)) {
#endif
            error("package_pass_family_unknown",
                  "resource uses an unknown pass family");
        }
    }
    // Family contract applies when a compute.math_noise resource is present.
    const bool family_present = std::any_of(
        resources.begin(), resources.end(), [](const ResourceDescriptor& item) {
            return item.pass_family == "compute.math_noise";
        });
    if (family_present && (!has_params || !has_output)) {
        AddDiagnostic(diagnostics, "package_resource_binding_contract",
                      "compute.math_noise is missing its fixed cbv/uav bindings",
                      std::string(kSectionResources));
    }
    return diagnostics.size() == before;
}

void ValidateTransientBindingReuse(
    const std::vector<ResourceDescriptor>& resources,
    const std::vector<Instruction>& frame,
    std::vector<Diagnostic>& diagnostics, const RasterOwnership* raster = nullptr) {
    std::map<std::string, std::set<std::uint32_t>> ids_by_binding;
    std::map<std::string, std::string> usage_by_binding;
    std::map<std::uint32_t, std::string> names_by_id;
    for (const auto& resource : resources) {
        if (raster && raster->resources.count(resource.resource_id)) continue;
        const std::string key =
            resource.pass_family + "/" + resource.usage + "/" +
            std::to_string(resource.binding_space) + ":" +
            std::to_string(resource.binding_slot);
        ids_by_binding[key].insert(resource.resource_id);
        usage_by_binding[key] = resource.usage;
        names_by_id[resource.resource_id] = resource.name;
    }
    std::map<std::string, std::set<std::uint32_t>> duplicates;
    for (const auto& entry : ids_by_binding) {
        if (entry.second.size() > 1u) duplicates.insert(entry);
    }
    if (duplicates.empty()) return;
    std::set<std::uint32_t> explicitly_bound;
    for (const auto& instruction : frame) {
        if (instruction.opcode != "frame.set_descriptor_table") continue;
        std::vector<std::uint32_t> bound;
        for (const auto& operand : instruction.operands) {
            if (operand.type == OperandType::ResourceRef) {
                bound.push_back(operand.u32);
            }
        }
        for (const auto& entry : duplicates) {
            std::uint32_t simultaneous = 0u;
            for (const auto resource_id : bound) {
                if (entry.second.count(resource_id) != 0u) {
                    ++simultaneous;
                }
            }
            if (simultaneous > 1u) {
                AddDiagnostic(
                    diagnostics, "package_resource_binding_collision",
                    "descriptor table binds multiple resources competing for " +
                        entry.first,
                    std::string(kSectionFrame));
            }
        }
        explicitly_bound.insert(bound.begin(), bound.end());
    }
    for (const auto& entry : duplicates) {
        const auto usage_it = usage_by_binding.find(entry.first);
        if (usage_it == usage_by_binding.end() ||
            usage_it->second != "uav") {
            continue;
        }
        for (const auto resource_id : entry.second) {
            if (explicitly_bound.count(resource_id) != 0u) continue;
            const auto name_it = names_by_id.find(resource_id);
            AddDiagnostic(
                diagnostics, "package_resource_binding_collision",
                "resource '" +
                    (name_it == names_by_id.end() ? std::to_string(resource_id)
                                                  : name_it->second) +
                    "' shares a transient binding but is never explicitly bound",
                std::string(kSectionResources));
        }
    }
}

struct OperandContract {
    const char* opcode;
    const char* phase;
    std::vector<OperandType> operands;
};

std::vector<OperandContract> InstructionContracts() {
    return {
        {"init.create_resource", "initialization", {OperandType::ResourceRef}},
        {"init.create_root_signature", "initialization",
         {OperandType::RootSignatureRef}},
        {"init.create_pipeline", "initialization",
         {OperandType::ShaderRef, OperandType::RootSignatureRef}},
        {"init.create_graphics_pipeline", "initialization",
         {OperandType::ShaderRef, OperandType::ShaderRef,
          OperandType::RootSignatureRef}},
        {"init.create_graphics_pipeline_state", "initialization",
         {OperandType::ShaderRef, OperandType::ShaderRef,
          OperandType::RootSignatureRef, OperandType::ResourceRef,
          OperandType::ResourceRef, OperandType::U32}},
        {"init.upload_resource", "initialization", {OperandType::ResourceRef}},
        {"init.set_render_targets", "initialization", {OperandType::ResourceRef, OperandType::ResourceRef}},
        {"init.set_viewport_scissor", "initialization", {OperandType::U32, OperandType::U32, OperandType::U32, OperandType::U32}},
        {"init.set_indexed_mesh", "initialization", {OperandType::ResourceRef, OperandType::ResourceRef}},
        {"init.set_graphics_root_signature", "initialization", {OperandType::RootSignatureRef}},
        {"init.set_graphics_descriptor_table", "initialization", {OperandType::U32, OperandType::String, OperandType::ResourceRef}},
        {"init.set_graphics_pipeline", "initialization", {OperandType::ShaderRef}},
        {"init.execute_indirect", "initialization", {OperandType::ResourceRef, OperandType::U32}},
        {"init.upload_history_state", "initialization",
         {OperandType::ResourceRef, OperandType::U32}},
        {"init.set_root_signature", "initialization",
         {OperandType::RootSignatureRef}},
        {"init.set_root_constants", "initialization",
         {OperandType::U32, OperandType::ResourceRef, OperandType::U32}},
        {"init.set_descriptor_table", "initialization",
         {OperandType::U32, OperandType::String, OperandType::ResourceRef}},
        {"init.dispatch", "initialization",
         {OperandType::U32, OperandType::U32, OperandType::U32,
          OperandType::ShaderRef}},
        {"frame.set_root_signature", "frame", {OperandType::RootSignatureRef}},
        {"frame.set_graphics_root_signature", "frame",
         {OperandType::RootSignatureRef}},
        {"frame.set_root_constants", "frame",
         {OperandType::U32, OperandType::ResourceRef, OperandType::U32}},
        {"frame.set_descriptor_table", "frame",
         {OperandType::U32, OperandType::String, OperandType::ResourceRef}},
        {"frame.set_graphics_root_constants", "frame",
         {OperandType::U32, OperandType::ResourceRef, OperandType::U32}},
        {"frame.set_graphics_descriptor_table", "frame",
         {OperandType::U32, OperandType::String, OperandType::ResourceRef}},
        {"frame.set_graphics_pipeline", "frame",
         {OperandType::ShaderRef}},
        {"frame.set_render_targets", "frame",
         {OperandType::ResourceRef, OperandType::ResourceRef}},
        {"frame.execute_indirect", "frame",
         {OperandType::ResourceRef, OperandType::U32}},
        {"frame.set_indexed_mesh", "frame",
         {OperandType::ResourceRef, OperandType::ResourceRef}},
        {"frame.set_viewport_scissor", "frame",
         {OperandType::U32, OperandType::U32, OperandType::U32, OperandType::U32}},
        {"frame.barrier", "frame",
         {OperandType::U32, OperandType::ResourceRef}},
        {"frame.dispatch", "frame",
         {OperandType::U32, OperandType::U32, OperandType::U32,
          OperandType::ShaderRef}},
        {"frame.simulation_step", "frame",
         {OperandType::U32, OperandType::U32, OperandType::U32,
          OperandType::ShaderRef, OperandType::U32}},
        {"frame.draw", "frame", {OperandType::U32, OperandType::U32}},
        {"frame.copy_buffer", "frame",
         {OperandType::ResourceRef, OperandType::ResourceRef, OperandType::U64}},
        {"frame.set_timeline", "frame",
         {OperandType::U32, OperandType::U64}},
        {"frame.present", "frame", {OperandType::ResourceRef}},
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        {"frame.select_cue", "frame", {OperandType::U32, OperandType::U32, OperandType::U32}},
        {"frame.global_clock", "frame", {}},
#endif
    };
}

bool ValidateInstructions(
    const std::vector<Instruction>& instructions,
    std::string_view phase,
    const std::vector<ResourceDescriptor>& resources,
    const std::vector<RootSignatureRecord>& root_signatures,
    const std::vector<ShaderRecord>& shaders,
    const std::map<std::uint32_t, std::uint32_t>& pipeline_roots,
    const std::set<std::uint32_t>& resource_ids,
    const std::set<std::uint32_t>& shader_ids,
    const std::set<std::uint32_t>& root_ids,
    const std::set<std::uint32_t>& parameter_ids,
    std::set<std::string>& actual_opcodes,
    std::vector<Diagnostic>& diagnostics, const RasterOwnership* raster = nullptr,
    const RasterOwnership* retained = nullptr) {
    const std::size_t before = diagnostics.size();
    const std::string section =
        phase == "initialization" ? std::string(kSectionInitialization)
                                  : std::string(kSectionFrame);
    const auto contracts = InstructionContracts();
    std::map<std::uint32_t, const RootSignatureRecord*> root_by_id;
    for (const auto& root : root_signatures) {
        root_by_id[root.root_signature_id] = &root;
    }
    std::map<std::uint32_t, std::uint32_t> shader_root_ids;
    std::map<std::uint32_t, std::string> shader_targets;
    for (const auto& shader : shaders) {
        shader_root_ids[shader.shader_id] = shader.root_signature_id;
        shader_targets[shader.shader_id] = shader.target;
    }
    bool has_active_root_signature = false;
    std::uint32_t active_root_signature_id = 0u;
    const ResourceDescriptor* active_color = nullptr;
    for (std::size_t index = 0; index < instructions.size(); ++index) {
        const auto& instruction = instructions[index];
        const OperandContract* contract = nullptr;
        for (const auto& candidate : contracts) {
            if (instruction.opcode == candidate.opcode) {
                contract = &candidate;
                break;
            }
        }
        auto error = [&](std::string code, std::string message) {
            AddDiagnostic(diagnostics, std::move(code), std::move(message),
                          section, index, true);
        };
        if (contract == nullptr) {
            error("package_instruction_unknown",
                  "instruction '" + instruction.opcode + "' is not supported");
            continue;
        }
        actual_opcodes.insert(instruction.opcode);
        const bool proved_retained = phase == "initialization" && retained && retained->initialization.count(index);
        if (IsRetainedInitGraphics(instruction.opcode) && !proved_retained)
            error("package_retained_schedule", "initialization graphics requires a proved retained bank");
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        if (instruction.opcode == "frame.select_cue") {
            has_active_root_signature = false;
            active_root_signature_id = 0u;
            active_color = nullptr;
        }
#endif
        if (phase != contract->phase) {
            error("package_instruction_phase",
                  "instruction '" + instruction.opcode + "' belongs in " +
                      contract->phase);
        }
        if (instruction.operands.size() != contract->operands.size()) {
            error("package_instruction_operand_count",
                  "instruction '" + instruction.opcode + "' has the wrong operand count");
            continue;
        }
        if (instruction.opcode == "frame.set_render_targets") {
            active_color = nullptr;
            for (const auto& resource : resources)
                if (resource.resource_id == instruction.operands[0].u32) active_color = &resource;
        }
        if (instruction.opcode == "frame.set_viewport_scissor") {
            const auto x = instruction.operands[0].u32, y = instruction.operands[1].u32;
            const auto width = instruction.operands[2].u32, height = instruction.operands[3].u32;
            if (active_color == nullptr || width == 0u || height == 0u ||
                x > active_color->width || y > active_color->height ||
                width > active_color->width - x || height > active_color->height - y) {
                error("package_viewport_scissor", "viewport/scissor must be positive and inside this block's bound color target");
            }
        }
        if (!proved_retained && instruction.opcode == "init.create_graphics_pipeline_state" &&
            instruction.operands[3].type == OperandType::ResourceRef &&
            instruction.operands[4].type == OperandType::ResourceRef &&
            instruction.operands[5].type == OperandType::U32) {
            const ResourceDescriptor* color = nullptr;
            const ResourceDescriptor* depth = nullptr;
            for (const auto& resource : resources) {
                if (resource.resource_id == instruction.operands[3].u32) color = &resource;
                if (resource.resource_id == instruction.operands[4].u32) depth = &resource;
            }
            if (!ValidRasterPipelineState(instruction.operands[5].u32, raster && raster->initialization.count(index)) ||
                color == nullptr || depth == nullptr || color->kind != "texture2d" ||
                color->usage != "rtv_srv" || color->format != "DXGI_FORMAT_R8G8B8A8_UNORM" ||
                depth->kind != "texture2d" || depth->usage != "dsv" ||
                depth->format != "DXGI_FORMAT_D32_FLOAT" || color->width != depth->width ||
                color->height != depth->height || color->array_size != 1u || depth->array_size != 1u ||
                color->mip_levels != 1u || depth->mip_levels != 1u) {
                error("package_raster_pipeline_state", "new raster state requires a legal state and matching RGBA8/D32 attachments");
            }
        }
        if (instruction.opcode == "frame.set_indexed_mesh" &&
            instruction.operands[0].type == OperandType::ResourceRef &&
            instruction.operands[1].type == OperandType::ResourceRef) {
            const ResourceDescriptor* vertices = nullptr;
            const ResourceDescriptor* indices = nullptr;
            for (const auto& resource : resources) {
                if (resource.resource_id == instruction.operands[0].u32) vertices = &resource;
                if (resource.resource_id == instruction.operands[1].u32) indices = &resource;
            }
            if (vertices == nullptr || indices == nullptr || vertices == indices ||
                vertices->kind != "buffer" || indices->kind != "buffer" ||
                vertices->format != "DXGI_FORMAT_R32G32B32A32_FLOAT" ||
                indices->format != "DXGI_FORMAT_R32_UINT" ||
                vertices->size_bytes < 96u || vertices->size_bytes % 32u != 0u ||
                indices->size_bytes < 12u || indices->size_bytes % 12u != 0u) {
                error("package_indexed_mesh", "indexed mesh requires distinct 32-byte vertices and complete uint32 triangle indices");
            }
        }
        if (instruction.opcode == "init.create_pipeline" &&
            instruction.operands[0].type == OperandType::ShaderRef &&
            instruction.operands[1].type == OperandType::RootSignatureRef) {
            const std::uint32_t shader_id = instruction.operands[0].u32;
            const std::uint32_t root_id = instruction.operands[1].u32;
            auto shader_root = shader_root_ids.find(shader_id);
            if (shader_root != shader_root_ids.end() &&
                root_ids.count(root_id) != 0u &&
                shader_root->second != root_id) {
                error("package_shader_root_signature",
                      "pipeline root signature does not match the shader record");
            }
        }
        if ((instruction.opcode == "init.create_graphics_pipeline" ||
             instruction.opcode == "init.create_graphics_pipeline_state") &&
            instruction.operands[0].type == OperandType::ShaderRef &&
            instruction.operands[1].type == OperandType::ShaderRef &&
            instruction.operands[2].type == OperandType::RootSignatureRef) {
            for (std::size_t shader_index = 0u; shader_index < 2u;
                 ++shader_index) {
                const std::uint32_t shader_id =
                    instruction.operands[shader_index].u32;
                auto shader_root = shader_root_ids.find(shader_id);
                if (shader_root != shader_root_ids.end() &&
                    shader_root->second != instruction.operands[2].u32) {
                    error("package_shader_root_signature",
                          "graphics pipeline root signature does not match "
                          "its shader records");
                }
                auto target = shader_targets.find(shader_id);
                if (target != shader_targets.end()) {
                    const char* expected =
                        shader_index == 0u ? "vs_6_0" : "ps_6_0";
                    if (target->second != expected) {
                        error("package_graphics_pipeline_target",
                              "graphics pipeline shader targets must be "
                              "vs_6_0 then ps_6_0");
                    }
                }
            }
        }
        if ((instruction.opcode == "frame.set_root_signature" ||
             instruction.opcode == "frame.set_graphics_root_signature" ||
             instruction.opcode == "init.set_root_signature") &&
            instruction.operands[0].type == OperandType::RootSignatureRef &&
            root_ids.count(instruction.operands[0].u32) != 0u) {
            active_root_signature_id = instruction.operands[0].u32;
            has_active_root_signature = true;
        }
        for (std::size_t operand_index = 0;
             operand_index < instruction.operands.size(); ++operand_index) {
            const auto& operand = instruction.operands[operand_index];
            if (operand.type != contract->operands[operand_index]) {
                error("package_instruction_operand",
                      "instruction '" + instruction.opcode +
                          "' has an operand of the wrong type");
                continue;
            }
            if (operand.type == OperandType::ResourceRef &&
                resource_ids.count(operand.u32) == 0u) {
                error("package_instruction_reference",
                      "instruction references a missing resource");
            } else if (operand.type == OperandType::ShaderRef &&
                       shader_ids.count(operand.u32) == 0u) {
                error("package_instruction_reference",
                      "instruction references a missing shader");
            } else if (operand.type == OperandType::RootSignatureRef &&
                       root_ids.count(operand.u32) == 0u) {
                error("package_instruction_reference",
                      "instruction references a missing root signature");
            } else if (operand.type == OperandType::U32 &&
                       operand_index < 3u &&
                       (instruction.opcode == "frame.dispatch" ||
                        instruction.opcode == "frame.simulation_step" ||
                        instruction.opcode == "init.dispatch") &&
                       (operand.u32 == 0u || operand.u32 > 65535u)) {
                error("package_instruction_operand",
                      "dispatch group dimension is out of range");
            } else if (operand.type == OperandType::U32 &&
                       operand_index == 0u &&
                       instruction.opcode == "frame.set_timeline" &&
                       parameter_ids.count(operand.u32) == 0u) {
                error("package_instruction_reference",
                      "timeline instruction references a missing parameter");
            } else if (operand.type == OperandType::U32 &&
                       (instruction.opcode == "frame.set_root_constants" ||
                        instruction.opcode ==
                            "frame.set_graphics_root_constants" ||
                        instruction.opcode == "init.set_root_constants") &&
                       operand_index == 2u &&
                       operand.u32 > kMaxRootSignatureDwordCost) {
                error("package_instruction_operand",
                      "root constants dword count exceeds the baseline limit");
            }
        }
        if ((instruction.opcode == "frame.dispatch" ||
             instruction.opcode == "frame.simulation_step" ||
             instruction.opcode == "init.dispatch") &&
            instruction.operands.size() == contract->operands.size() &&
            instruction.operands[3].type == OperandType::ShaderRef) {
            auto found = shader_targets.find(instruction.operands[3].u32);
            if (found != shader_targets.end() && found->second != "cs_6_0") {
                error("package_dispatch_shader_target",
                      "frame.dispatch requires a compute shader target");
            }
        }
        if ((instruction.opcode == "frame.set_root_constants" ||
             instruction.opcode == "frame.set_descriptor_table" ||
             instruction.opcode == "frame.set_graphics_root_constants" ||
             instruction.opcode == "frame.set_graphics_descriptor_table" ||
             instruction.opcode == "init.set_root_constants" ||
             instruction.opcode == "init.set_descriptor_table") &&
            instruction.operands.size() == contract->operands.size() &&
            instruction.operands[0].type == OperandType::U32) {
            const auto& root_operand = instruction.operands[0];
            const auto& resource_operand =
                (instruction.opcode == "frame.set_root_constants" ||
                 instruction.opcode ==
                     "frame.set_graphics_root_constants" ||
                 instruction.opcode == "init.set_root_constants")
                    ? instruction.operands[1]
                    : instruction.operands[2];
            if (resource_operand.type == OperandType::ResourceRef) {
                const ResourceDescriptor* matching = nullptr;
                for (const auto& resource : resources) {
                    if (resource.resource_id == resource_operand.u32) {
                        matching = &resource;
                        break;
                    }
                }
                if (matching != nullptr) {
                    const RootSignatureRecord* active_root = nullptr;
                    if (has_active_root_signature) {
                        auto found = root_by_id.find(active_root_signature_id);
                        if (found != root_by_id.end()) {
                            active_root = found->second;
                        }
                    }
                    if (active_root == nullptr) {
                        error("package_instruction_root_signature",
                              "instruction has no active frame.set_root_signature");
                    } else {
                        bool bound = false;
                        const bool nw06_family = !IsRasterFamily(active_root->family) && !IsRetainedFamily(active_root->family) &&
                            (active_root->family.rfind("compute.nw06.", 0u) == 0u ||
                             active_root->family.rfind("graphics.nw06.", 0u) == 0u);
                        for (const auto& binding : active_root->bindings) {
                            const bool usage_matches =
                                binding.usage == matching->usage ||
                                (matching->usage == "uav_srv" &&
                                 (binding.usage == "uav" ||
                                  binding.usage == "srv")) ||
                                (matching->usage == "rtv_srv" &&
                                 (binding.usage == "rtv" ||
                                  binding.usage == "srv"));
                            if (binding.root_parameter == root_operand.u32 &&
                                binding.name == matching->name &&
                                usage_matches &&
                                binding.slot == matching->binding_slot &&
                                binding.space == matching->binding_space) {
                                bound = true;
                                break;
                            }
                            if (nw06_family &&
                                binding.root_parameter == root_operand.u32 &&
                                usage_matches) {
                                bound = true;
                                break;
                            }
                        }
                        if (IsRasterFamily(active_root->family) || IsRetainedFamily(active_root->family)) bound = raster && raster->Binds(
                            active_root->root_signature_id, root_operand.u32, matching->resource_id);
                        if (!bound) {
                            error("package_root_signature_binding",
                                  "instruction root parameter does not bind the "
                                  "referenced resource in the active root signature");
                        }
                    }
                }
            }
        }
        if (phase == "frame" && instruction.opcode == "frame.dispatch" &&
            !instruction.operands.empty() &&
            instruction.operands.back().type == OperandType::ShaderRef) {
            const std::uint32_t shader_id = instruction.operands.back().u32;
            auto pipeline_root = pipeline_roots.find(shader_id);
            auto shader_root = shader_root_ids.find(shader_id);
            if (pipeline_root != pipeline_roots.end() &&
                shader_root != shader_root_ids.end()) {
                if (!has_active_root_signature ||
                    active_root_signature_id != pipeline_root->second ||
                    pipeline_root->second != shader_root->second) {
                    error("package_shader_root_signature",
                          "frame root signature does not match the pipeline and "
                          "shader record root signature");
                }
            }
        }
        if (instruction.opcode == "frame.set_graphics_pipeline" &&
            !instruction.operands.empty() &&
            instruction.operands[0].type == OperandType::ShaderRef) {
            auto found = shader_targets.find(instruction.operands[0].u32);
            if (found != shader_targets.end() &&
                found->second != "vs_6_0") {
                error("package_graphics_pipeline_target",
                      "frame.set_graphics_pipeline requires a vertex shader");
            }
        }
        if (instruction.opcode == "frame.execute_indirect" &&
            instruction.operands.size() == 2u &&
            instruction.operands[0].type == OperandType::ResourceRef) {
            const ResourceDescriptor* args = nullptr;
            for (const auto& resource : resources) {
                if (resource.resource_id == instruction.operands[0].u32) {
                    args = &resource;
                    break;
                }
            }
            if (args == nullptr || args->kind != "buffer" ||
                args->size_bytes < 20u || instruction.operands[1].u32 == 0u) {
                error("package_indirect_draw",
                      "frame.execute_indirect requires a DRAW_INDEXED_INSTANCED "
                      "argument buffer");
            }
        }
        if (instruction.opcode == "frame.set_render_targets" &&
            instruction.operands.size() == 2u) {
            const ResourceDescriptor* color = nullptr;
            const ResourceDescriptor* depth = nullptr;
            for (const auto& resource : resources) {
                if (resource.resource_id == instruction.operands[0].u32)
                    color = &resource;
                if (resource.resource_id == instruction.operands[1].u32)
                    depth = &resource;
            }
            if (color == nullptr || depth == nullptr ||
                color->kind != "texture2d" ||
                (color->usage != "rtv" && color->usage != "rtv_srv") ||
                (depth->usage != "dsv" && depth->usage != "dsv_srv")) {
                error("package_render_targets",
                      "frame.set_render_targets requires RTV and DSV textures");
            }
        }
    }
    if (instructions.empty()) {
        AddDiagnostic(diagnostics, "package_instruction_missing",
                      "package has no " + std::string(phase) + " instructions",
                      section);
    }
    return diagnostics.size() == before;
}

#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
struct FilmClock {
    std::uint32_t score_end = 0u, end = 0u, width = 0u, height = 0u;
    bool HasCoda() const { return end > score_end; }
    bool IsObserver() const { return width == 160u && height == 90u; }
};

// CFA1 is a fixed header followed by checked rows and contiguous mask slices.
// Oversized expanded atlases may share an earlier same-shape physical slice.
// The legacy coda row exists only when presentation outlasts the score.
// Offsets are 32-bit words relative to the beginning of the uploaded SRV.
std::optional<FilmClock> FilmOverlayClock(const std::vector<std::uint8_t>& blob) {
    constexpr std::size_t header = 28u, stride = 40u;
    if (blob.size() < header || blob.size() > kMaxBlobBytes || blob.size() % 4u) return {};
    auto u = [&](std::size_t at) { return ReadU32(blob.data() + at); };
    const auto count = u(4), score = u(8), end = u(12), width = u(20), height = u(24);
    const FilmClock clock{score, end, width, height};
    const bool observer = clock.IsObserver() && count == 0u && score == end && blob.size() == header;
    const bool known_extent = (width == 1920u && height == 1080u) ||
        (width == 2560u && height == 1440u) || (width == 3840u && height == 2160u);
    if (u(0) != 0x31414643u || u(16) != count ||
        !score || score > end || end > 0xfffffffeu || !(known_extent || observer)) return {};
    const std::size_t rows = static_cast<std::size_t>(count) + (clock.HasCoda() ? 1u : 0u);
    if (rows > (blob.size() - header) / stride) return {};
    std::size_t cursor = header + rows * stride;
    if (cursor > blob.size()) return {};
    std::uint64_t unshared = cursor;
    const bool allow_alias = width > 1920u && !clock.HasCoda();
    bool aliased = false;
    std::map<std::uint64_t, std::pair<std::uint32_t, std::uint32_t>> allocated;
    for (std::size_t i = 0; i < rows; ++i) {
        const auto row = header + i * stride;
        const auto begin = u(row), stop = u(row + 4), x = u(row + 8), y = u(row + 12);
        const auto w = u(row + 16), h = u(row + 20);
        const auto fade_in = std::bit_cast<float>(u(row + 28)), fade_out = std::bit_cast<float>(u(row + 32));
        if (!w || w > width || !h || h > height || x > width - w || y > height - h ||
            u(row + 36) ||
            !(0.0f <= fade_in && fade_in <= fade_out && fade_out <= 1.0f)) return {};
        if (i == count) {
            if (begin != score || stop != end || fade_in != 0.0f || fade_out != 1.0f) return {};
        } else if (begin >= stop || stop > score) return {};
        unshared += (std::uint64_t(w) * h + 3u) & ~std::uint64_t(3);
        const auto offset = std::uint64_t(u(row + 24)) * 4u;
        if (offset != cursor) {
            const auto prior = allocated.find(offset);
            if (!allow_alias || prior == allocated.end() || prior->second != std::make_pair(w, h)) return {};
            aliased = true;
            continue;
        }
        const auto stop_mask = cursor + std::size_t(w) * h;
        cursor = (stop_mask + 3u) & ~std::size_t(3);
        if (cursor > blob.size() ||
            std::any_of(blob.begin() + stop_mask, blob.begin() + cursor, [](std::uint8_t b) { return b != 0; })) return {};
        if (allow_alias) allocated.emplace(offset, std::make_pair(w, h));
    }
    if (cursor != blob.size() || (aliased && unshared <= kMaxBlobBytes)) return {};
    return clock;
}
#endif

bool ValidateParameters(const std::vector<ParameterRecord>& parameters,
                        std::vector<Diagnostic>& diagnostics,
                        [[maybe_unused]] bool cue_film, const RasterOwnership* raster, const RasterOwnership* retained) {
    const std::size_t before = diagnostics.size();
    std::set<std::uint32_t> ids;
    for (const auto& parameter : parameters) {
        auto error = [&](std::string code, std::string message) {
            AddDiagnostic(diagnostics, std::move(code), std::move(message),
                          std::string(kSectionParameters));
        };
        if (parameter.parameter_id == 0u) {
            error("package_parameter_id", "parameter id must be positive");
        }
        if (!ids.insert(parameter.parameter_id).second) {
            error("package_parameter_id", "duplicate parameter id");
        }
        if (parameter.name.empty()) {
            error("package_parameter_malformed", "parameter name is empty");
        }
        std::uint32_t expected = 0u;
        if (parameter.type == "float" || parameter.type == "uint" ||
            parameter.type == "int") {
            expected = 1u;
        } else if (parameter.type == "float2") {
            expected = 2u;
        } else if (parameter.type == "float3") {
            expected = 3u;
        } else if (parameter.type == "float4") {
            expected = 4u;
        } else if (IsRasterInitializationType(parameter.type)) {
            expected = static_cast<std::uint32_t>(parameter.value.size() / 4u);
            if (!raster) error("package_raster_parts", "raster part payload requires a closed multipart bank");
        } else if (IsRetainedDrawsType(parameter.type) || IsRetainedGeometryRecipeType(parameter.type) || parameter.type == kRetainedPrototypeRecipeType || IsRetainedShellImageType(parameter.type) || parameter.type == kRetainedSpatialType || RetainedV12PayloadLimit(parameter.type)) {
            expected = static_cast<std::uint32_t>(parameter.value.size() / 4u);
            if (!retained) error("package_retained_schedule", "retained data requires a proved retained initialization and frame schedule");
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        } else if (parameter.type == "film_scene_v1") {
            expected=static_cast<std::uint32_t>(parameter.value.size()/4u);
            if((!cue_film && parameter.name!="nw.buffer.init.6") || parameter.phase!="initialization" ||
               !filmwire::Valid(parameter.value)) error("package_film_scene_table","invalid immutable scene table");
        } else if (parameter.type == "film_overlay_v1") {
            expected=static_cast<std::uint32_t>(parameter.value.size()/4u);
            if(!cue_film || parameter.name!="nw.buffer.init.8" || parameter.phase!="initialization" ||
               !FilmOverlayClock(parameter.value)) error("package_film_overlay","invalid initialization overlay atlas");
        } else if (parameter.type == glarewire::kType) {
            expected=static_cast<std::uint32_t>(parameter.value.size()/4u);
            if(!cue_film || parameter.parameter_id!=glarewire::kResource || parameter.name!=glarewire::kParameter ||
               parameter.phase!="initialization" || !glarewire::Read(parameter.value))
                error("package_film_glare","invalid initialization Glare controls");
#endif
        } else {
            error("package_parameter_type",
                  "unknown parameter type '" + parameter.type + "'");
        }
        if (parameter.component_count != expected) {
            error("package_parameter_dimensions",
                  "parameter component count does not match its type");
        }
        if (parameter.value.size() !=
            static_cast<std::size_t>(parameter.component_count) * 4u) {
            error("package_parameter_dimensions",
                  "parameter value byte length does not match its components");
        }
        if (parameter.phase != "initialization" && parameter.phase != "frame" &&
            parameter.phase != "timeline") {
            error("package_parameter_phase", "unknown parameter phase");
        }
        if (parameter.timeline_interpolation != "none" &&
            parameter.timeline_interpolation != "linear" &&
            parameter.timeline_interpolation != "step") {
            error("package_parameter_timeline",
                  "unknown timeline interpolation");
        }
        if (parameter.timeline_start_frame > parameter.timeline_end_frame) {
            error("package_parameter_timeline",
                  "timeline start exceeds end");
        }
        if (parameter.timeline_start_frame != parameter.timeline_end_frame &&
            parameter.timeline_step == 0u) {
            error("package_parameter_timeline",
                  "timeline step must be positive");
        }
    }
    return diagnostics.size() == before;
}

bool IsKnownPassFamily(std::string_view family) {
    return family == "compute.math_noise" ||
           family == "compute.nw06.generate" ||
           family == "compute.nw06.material" ||
           family == "compute.nw06.instances" ||
           family == "compute.nw06.camera" ||
           family == "compute.nw06.light" ||
           family == "graphics.nw06.instanced" ||
           family == "compute.nw06.post" || IsRasterFamily(family) || IsRetainedFamily(family);
}

bool MatchesFixedFamilyBinding(std::string_view family,
                               const RootBinding& binding) {
    if (family == kRasterInit) {
        return binding.space == 0u && binding.usage == "uav" && binding.slot < 9u && binding.name == kRasterNames[binding.slot];
    }
    if (family == kRasterSurface) {
        if (binding.space) return false;
        if (binding.name == "time") return binding.usage == "cbv" && binding.slot == 0u;
        if (binding.name == "image0") return binding.usage == "srv" && binding.slot == 0u;
        if (binding.name == "image1") return binding.usage == "srv" && binding.slot == 1u;
        if (binding.name == "instance") return binding.usage == "srv" && binding.slot == 2u;
        return false;
    }
    if (family == kRasterOutput) {
        if (binding.space || binding.slot) return false;
        return (binding.name == "time" && binding.usage == "cbv") ||
            (binding.name == "color" && binding.usage == "srv") || (binding.name == "output" && binding.usage == "uav");
    }
    if (family == kRasterSpatial) {
        if (binding.space || binding.slot) return false;
        return (binding.name == "source" && binding.usage == "srv") ||
               (binding.name == "destination" && binding.usage == "uav");
    }
    if (family == "compute.nw06.generate") {
        if (binding.name == "params")
            return binding.usage == "cbv" && binding.slot == 0u;
        if (binding.name == "output")
            return binding.usage == "uav" && binding.slot == 0u;
        if (binding.name == "vertices")
            return binding.usage == "uav" && binding.slot == 1u;
        if (binding.name == "indices")
            return binding.usage == "uav" && binding.slot == 2u;
        if (binding.name == "instances")
            return binding.usage == "uav" && binding.slot == 3u;
        if (binding.name == "args")
            return binding.usage == "uav" && binding.slot == 4u;
        return false;
    }
    if (family == "compute.nw06.material") {
        if (binding.name == "params")
            return binding.usage == "cbv" && binding.slot == 0u;
        if (binding.name == "output")
            return binding.usage == "uav" && binding.slot == 0u;
        return false;
    }
    if (family == "compute.nw06.instances") {
        if (binding.name == "params")
            return binding.usage == "cbv" && binding.slot == 0u;
        if (binding.name == "output")
            return binding.usage == "uav" && binding.slot == 0u;
        if (binding.name == "args")
            return binding.usage == "uav" && binding.slot == 1u;
        return false;
    }
    if (family == "compute.nw06.camera" ||
        family == "compute.nw06.light") {
        if (binding.name == "params")
            return binding.usage == "cbv" && binding.slot == 0u;
        if (binding.name == "output")
            return binding.usage == "uav" && binding.slot == 0u;
        return false;
    }
    if (family == "graphics.nw06.instanced") {
        if (binding.name == "params")
            return binding.usage == "cbv" && binding.slot == 0u;
        if (binding.name == "texture")
            return binding.usage == "srv" && binding.slot == 0u;
        if (binding.name == "instances")
            return binding.usage == "srv" && binding.slot == 1u;
        if (binding.name == "materials")
            return binding.usage == "srv" && binding.slot == 2u;
        if (binding.name == "camera")
            return binding.usage == "srv" && binding.slot == 3u;
        if (binding.name == "light")
            return binding.usage == "srv" && binding.slot == 4u;
        if (binding.name == "depth")
            return binding.usage == "dsv" && binding.slot == 0u;
        return false;
    }
    if (family == "compute.nw06.post") {
        if (binding.name == "params")
            return binding.usage == "cbv" && binding.slot == 0u;
        if (binding.name == "input")
            return binding.usage == "srv" && binding.slot == 0u;
        if (binding.name == "bloom")
            return binding.usage == "srv" && binding.slot == 1u;
        if (binding.name == "output")
            return binding.usage == "uav" && binding.slot == 0u;
        return false;
    }
    if (family != "compute.math_noise") return false;
    if (binding.name == "params") {
        return binding.usage == "cbv" && binding.slot == 0u &&
               binding.space == 0u;
    }
    if (binding.name == "output") {
        return binding.usage == "uav" && binding.slot == 0u &&
               binding.space == 0u;
    }
    if (binding.name == "input") {
        return binding.usage == "srv" && binding.slot == 0u &&
               binding.space == 0u;
    }
    if (binding.name == "film_prepared")
        return binding.usage=="uav" && binding.slot==1u && binding.space==0u;
    if (binding.name == "film_current" || binding.name == "film_previous") {
        return binding.usage == "srv" && binding.slot == (binding.name=="film_current"?1u:2u) &&
               binding.space == 0u;
    }
    if (binding.name == "sampler") {
        return binding.usage == "sampler" && binding.slot == 0u &&
               binding.space == 0u;
    }
    return false;
}

struct SerializedRootParameter {
    std::uint32_t type = 0;
    std::uint32_t visibility = 0;
    std::uint32_t value0 = 0;
    std::uint32_t value1 = 0;
    std::uint32_t value2 = 0;
};

struct SerializedDescriptorRange {
    std::uint32_t type = 0;
    std::uint32_t count = 0;
    std::uint32_t base_register = 0;
    std::uint32_t space = 0;
    std::uint32_t offset = 0;
};

bool ParseRootSignatureBlob(
    const std::vector<std::uint8_t>& blob,
    std::vector<SerializedRootParameter>& parameters,
    std::vector<SerializedDescriptorRange>& ranges,
    std::vector<Diagnostic>& diagnostics,
    std::uint32_t* flags_out = nullptr,
    std::uint32_t* version_out = nullptr) {
    auto malformed = [&](std::string message) {
        AddDiagnostic(diagnostics, "package_root_signature_malformed",
                      std::move(message),
                      std::string(kSectionRootSignatures));
        return false;
    };
    if (blob.size() < 44u || std::memcmp(blob.data(), "DXBC", 4u) != 0) {
        return malformed(
            "root signature blob is not a serialized DXBC signature");
    }
    const std::uint16_t major = ReadU16(blob.data() + 20);
    const std::uint16_t minor = ReadU16(blob.data() + 22);
    const std::uint32_t total_size = ReadU32(blob.data() + 24);
    const std::uint32_t chunk_count = ReadU32(blob.data() + 28);
    if (major != 1u || minor != 0u || total_size != blob.size()) {
        return malformed("serialized root signature container is malformed");
    }
    const std::uint64_t header_end =
        32u + static_cast<std::uint64_t>(chunk_count) * 4u;
    if (chunk_count == 0u || chunk_count > 64u ||
        header_end > blob.size()) {
        return malformed("serialized root signature chunk directory is invalid");
    }
    bool found = false;
    for (std::uint32_t index = 0u; index < chunk_count; ++index) {
        const std::uint32_t offset =
            ReadU32(blob.data() + 32u + index * 4u);
        const std::uint64_t offset64 = offset;
        if (offset < header_end || offset64 + 8u > blob.size()) {
            return malformed(
                "serialized root signature chunk offset is out of bounds");
        }
        const std::uint32_t chunk_size =
            ReadU32(blob.data() + offset + 4u);
        if (offset64 + 8u + chunk_size > blob.size()) {
            return malformed(
                "serialized root signature chunk size is out of bounds");
        }
        if (std::memcmp(blob.data() + offset, "RTS0", 4u) != 0) {
            continue;
        }
        if (found) {
            return malformed(
                "serialized root signature contains duplicate RTS0 chunks");
        }
        found = true;
        const std::uint8_t* payload =
            blob.data() + static_cast<std::size_t>(offset) + 8u;
        Reader reader{payload,
                      static_cast<std::size_t>(chunk_size), 0, &diagnostics,
                      std::string(kSectionRootSignatures)};
        std::uint32_t version = 0u;
        std::uint32_t parameter_count = 0u;
        std::uint32_t parameter_offset = 0u;
        std::uint32_t static_sampler_count = 0u;
        std::uint32_t static_sampler_offset = 0u;
        std::uint32_t flags = 0u;
        if (!reader.U32(version) || !reader.U32(parameter_count) ||
            !reader.U32(parameter_offset) ||
            !reader.U32(static_sampler_count) ||
            !reader.U32(static_sampler_offset) || !reader.U32(flags)) {
            return false;
        }
        if ((version != 1u && version != 2u) || (flags & ~1u) != 0u ||
            static_sampler_count != 0u) {
            return malformed(
                "serialized root signature version/flags are unsupported");
        }
        if (flags_out != nullptr) *flags_out = flags;
        if (version_out != nullptr) *version_out = version;
        (void)static_sampler_offset;
        if (parameter_count > kMaxRecordCount) {
            return malformed(
                "serialized root signature count exceeds the v1 limit");
        }
        const std::uint64_t parameter_bytes =
            static_cast<std::uint64_t>(parameter_count) * 12u;
        if (parameter_offset < 24u ||
            static_cast<std::uint64_t>(parameter_offset) +
                    parameter_bytes >
                chunk_size) {
            return malformed(
                "serialized root signature parameter range is invalid");
        }
        for (std::uint32_t i = 0u; i < parameter_count; ++i) {
            const std::size_t row_offset =
                static_cast<std::size_t>(parameter_offset) +
                static_cast<std::size_t>(i) * 12u;
            const std::uint32_t parameter_type =
                ReadU32(payload + row_offset);
            const std::uint32_t visibility =
                ReadU32(payload + row_offset + 4u);
            const std::uint32_t data_offset =
                ReadU32(payload + row_offset + 8u);
            SerializedRootParameter parameter;
            parameter.type = parameter_type;
            parameter.visibility = visibility;
            if (parameter_type == 1u) {
                const std::uint64_t end =
                    static_cast<std::uint64_t>(data_offset) + 12u;
                if (end > chunk_size) {
                    return malformed(
                        "serialized root constants data is out of bounds");
                }
                parameter.value0 =
                    ReadU32(payload + static_cast<std::size_t>(data_offset));
                parameter.value1 =
                    ReadU32(payload + static_cast<std::size_t>(data_offset) +
                            4u);
                parameter.value2 =
                    ReadU32(payload + static_cast<std::size_t>(data_offset) +
                            8u);
                parameters.push_back(parameter);
            } else if (parameter_type == 0u) {
                const std::uint64_t end =
                    static_cast<std::uint64_t>(data_offset) + 8u;
                if (end > chunk_size) {
                    return malformed(
                        "serialized descriptor table data is out of bounds");
                }
                const std::uint32_t range_count =
                    ReadU32(payload + static_cast<std::size_t>(data_offset));
                const std::uint32_t ranges_offset =
                    ReadU32(payload + static_cast<std::size_t>(data_offset) +
                            4u);
                if (range_count > kMaxRecordCount || ranges_offset < 24u) {
                    return malformed(
                        "serialized descriptor table range header is invalid");
                }
                parameter.value0 = static_cast<std::uint32_t>(ranges.size());
                parameter.value1 = range_count;
                parameter.value2 = 0u;
                const std::uint64_t range_base = ranges_offset;
                const std::uint64_t range_bytes =
                    static_cast<std::uint64_t>(range_count) * 20u;
                if (range_base + range_bytes > chunk_size) {
                    return malformed(
                        "serialized descriptor ranges are out of bounds");
                }
                for (std::uint32_t range_index = 0u;
                     range_index < range_count; ++range_index) {
                    const std::size_t range_offset =
                        static_cast<std::size_t>(range_base) +
                        static_cast<std::size_t>(range_index) * 20u;
                    SerializedDescriptorRange range;
                    range.type = ReadU32(payload + range_offset);
                    range.count = ReadU32(payload + range_offset + 4u);
                    range.base_register =
                        ReadU32(payload + range_offset + 8u);
                    range.space = ReadU32(payload + range_offset + 12u);
                    range.offset = ReadU32(payload + range_offset + 16u);
                    if (range.type > 3u || range.count == 0u) {
                        return malformed(
                            "serialized root signature descriptor range is invalid");
                    }
                    ranges.push_back(range);
                }
                parameters.push_back(parameter);
            } else {
                return malformed(
                    "serialized root signature uses an unsupported parameter type");
            }
        }
        // The RTS0 payload contains variable data referenced by offsets; the
        // structural checks above bound every referenced byte range.
    }
    if (!found) {
        return malformed(
            "serialized root signature is missing the RTS0 chunk");
    }
    return true;
}

#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
using RasterType = OperandType;
struct RasterArg { RasterType type; std::uint64_t number; std::string_view text = {}; };

bool RasterSignature(const Instruction& op, std::string_view code,
                     std::initializer_list<RasterType> types) {
    if (op.opcode != code || op.operands.size() != types.size()) return false;
    std::size_t i = 0u;
    for (const auto type : types) if (op.operands[i++].type != type) return false;
    return true;
}

bool RasterExact(const Instruction& op, std::string_view code,
                 std::initializer_list<RasterArg> args) {
    if (op.opcode != code || op.operands.size() != args.size()) return false;
    std::size_t i = 0u;
    for (const auto& wanted : args) {
        const auto& got = op.operands[i++];
        if (got.type != wanted.type || (wanted.type == RasterType::String ?
            got.string_value != wanted.text : (wanted.type == RasterType::U64 ? got.u64 : got.u32) != wanted.number)) return false;
    }
    return true;
}

bool RasterSame(const Instruction& a, const Instruction& b) {
    if (a.opcode != b.opcode || a.operands.size() != b.operands.size()) return false;
    for (std::size_t i = 0u; i < a.operands.size(); ++i) {
        const auto& x = a.operands[i]; const auto& y = b.operands[i];
        if (x.type != y.type || (x.type == RasterType::String ? x.string_value != y.string_value :
            x.type == RasterType::U64 ? x.u64 != y.u64 : x.u32 != y.u32)) return false;
    }
    return true;
}

bool RasterRoot(const RootSignatureRecord& root, std::string_view family,
                const std::vector<std::tuple<std::string_view, std::string_view, std::uint32_t>>& expected,
                std::uint32_t version = 1u) {
    if (root.family != family || root.convention != std::string(family) + ".v" + std::to_string(version) ||
        root.dword_cost != expected.size() || root.bindings.size() != expected.size()) return false;
    for (std::size_t i = 0u; i < expected.size(); ++i) {
        const auto& b = root.bindings[i]; const auto& [name, usage, slot] = expected[i];
        if (b.name != name || b.usage != usage || b.slot != slot || b.space || b.root_parameter != i) return false;
    }
    std::vector<SerializedRootParameter> parameters;
    std::vector<SerializedDescriptorRange> ranges;
    std::vector<Diagnostic> diagnostics;
    if (!ParseRootSignatureBlob(root.blob, parameters, ranges, diagnostics) || !diagnostics.empty()) return false;
    if (!expected.empty() && std::get<1>(expected.front()) == "cbv") {
        if (parameters.empty()) return false;
        const auto& p = parameters.front();
        if (p.type != 1u || p.visibility || p.value0 || p.value1 || p.value2 != 1u) return false;
    }
    return true;
}

constexpr std::string_view kRasterStencilEntry = "RasterSubdivideStencilsCS";
constexpr std::string_view kRasterMeshTopologyEntry = "RasterMeshTopologyCS";

bool RasterMeshTopologyRoot(const RootSignatureRecord& root, std::uint32_t position_slot) {
    std::vector<SerializedRootParameter> params;
    std::vector<SerializedDescriptorRange> ranges;
    std::vector<Diagnostic> diagnostics;
    std::uint32_t flags = 0u, version = 0u;
    if (!ParseRootSignatureBlob(root.blob, params, ranges, diagnostics, &flags, &version) ||
        !diagnostics.empty() || flags || version != 1u || params.size() != 4u || ranges.size() != 4u) return false;
    const std::array<std::uint32_t, 4u> base{position_slot, 3u, 4u, 0u};
    for (std::size_t i = 0u; i < base.size(); ++i) {
        const auto& p = params[i]; const auto& r = ranges[i];
        if (p.type || p.visibility || p.value0 != i || p.value1 != 1u || p.value2 ||
            r.type != (i == 3u ? 0u : 1u) || r.count != 1u || r.base_register != base[i] ||
            r.space || r.offset) return false;
    }
    return true;
}

bool RasterMeshTopologyParameter(const ParameterRecord& p, const ResourceDescriptor& r) {
    return IsRasterMeshTopologyResource(r) &&
        p.parameter_id == r.resource_id && p.name == "nw.buffer.init." + std::to_string(r.resource_id) &&
        p.phase == "initialization" && 4ull * p.component_count == r.size_bytes && p.value.size() == r.size_bytes &&
        !p.timeline_start_frame && !p.timeline_end_frame && !p.timeline_step && p.timeline_interpolation == "none";
}

bool RasterMeshTopologyBytes(const ParameterRecord& p, const ResourceDescriptor& storage,
                            const ResourceDescriptor& position, const ResourceDescriptor& vertex,
                            const ResourceDescriptor& index) {
    if (!RasterMeshTopologyParameter(p, storage) ||
        position.size_bytes % 12u || vertex.size_bytes % 32u || index.size_bytes % 24u ||
        storage.resource_id == position.resource_id || storage.resource_id == vertex.resource_id ||
        storage.resource_id == index.resource_id || position.resource_id == vertex.resource_id ||
        position.resource_id == index.resource_id || vertex.resource_id == index.resource_id) return false;
    const auto faces = index.size_bytes / 24u;
    const auto positions = position.size_bytes / 12u;
    const auto vertices = vertex.size_bytes / 32u;
    if (!faces || faces > 4096u || positions != faces + 2u || positions > vertices || vertices > 4u * faces) return false;
    const auto* raw = p.value.data();
    const auto* trailer = raw + p.value.size() - 24u;
    const auto mode = ReadU32(trailer + 20u);
    if (ReadU32(trailer) != 0x31544d4eu || ReadU32(trailer + 4u) != storage.resource_id ||
        ReadU32(trailer + 8u) != position.resource_id || ReadU32(trailer + 12u) != vertex.resource_id ||
        ReadU32(trailer + 16u) != index.resource_id || mode > 1u) return false;
    const auto fan = mode ? 0u : (positions + 1u) * 4u;
    const auto pairs = fan + index.size_bytes;
    const auto corner = pairs + (mode ? 0u : 32u * faces);
    const auto end = corner + 12u * vertices;
    if (end <= 65536u || end + 24u != p.value.size()) return false;
    if (!mode) {
        const auto terms = 4u * faces;
        if (ReadU32(raw) || ReadU32(raw + fan - 4u) != terms) return false;
        std::uint32_t lo = 0u;
        for (std::size_t at = 4u; at < fan; at += 4u) {
            const auto hi = ReadU32(raw + at);
            if (hi < lo || hi > terms) return false;
            lo = hi;
        }
        for (auto at = pairs; at < corner; at += 8u)
            if (ReadU32(raw + at) >= positions || ReadU32(raw + at + 4u) >= positions) return false;
    }
    for (auto at = fan; at < pairs; at += 4u)
        if (ReadU32(raw + at) >= vertices) return false;
    for (auto at = corner; at < end; at += 12u)
        if (ReadU32(raw + at) >= positions ||
            (ReadU32(raw + at + 4u) & 0x7f800000u) == 0x7f800000u ||
            (ReadU32(raw + at + 8u) & 0x7f800000u) == 0x7f800000u) return false;
    return true;
}

bool RasterStencilRoot(const RootSignatureRecord& root) {
    std::vector<SerializedRootParameter> params;
    std::vector<SerializedDescriptorRange> ranges;
    std::vector<Diagnostic> diagnostics;
    std::uint32_t flags = 0u, version = 0u;
    if (!ParseRootSignatureBlob(root.blob, params, ranges, diagnostics, &flags, &version) ||
        !diagnostics.empty() || flags || version != 1u || params.size() != 3u || ranges.size() != 3u) return false;
    constexpr std::array<std::uint32_t, 3u> base{2u, 7u, 0u};
    for (std::size_t i = 0u; i < base.size(); ++i) {
        const auto& p = params[i]; const auto& r = ranges[i];
        if (p.type || p.visibility || p.value0 != i || p.value1 != 1u || p.value2 ||
            r.type != (i == 2u ? 0u : 1u) || r.count != 1u || r.base_register != base[i] ||
            r.space || r.offset) return false;
    }
    return true;
}

bool RasterStencilParameter(const ParameterRecord& p, const ResourceDescriptor& r) {
    return IsRasterSubdivisionStencilResource(r) &&
        p.parameter_id == r.resource_id && p.name == "nw.buffer.init." + std::to_string(r.resource_id) &&
        p.phase == "initialization" && 4ull * p.component_count == r.size_bytes && p.value.size() == r.size_bytes &&
        !p.timeline_start_frame && !p.timeline_end_frame && !p.timeline_step && p.timeline_interpolation == "none";
}

bool RasterStencilBytes(const ParameterRecord& p, const ResourceDescriptor& prior,
                        const ResourceDescriptor& current) {
    const auto old_count = prior.size_bytes / 12u;
    if (old_count <= 2u || old_count > 1026u) return false;
    const auto faces = old_count - 2u;
    const auto count = current.size_bytes / 12u;
    if (count != 4u * faces + 2u || p.value.size() != 376u * faces + 44u) return false;
    const auto raw = p.value.data();
    const auto owner = raw + p.value.size() - 16u;
    if (ReadU32(owner) != 0x3154534eu || ReadU32(owner + 4u) != p.parameter_id ||
        ReadU32(owner + 8u) != prior.resource_id || ReadU32(owner + 12u) != current.resource_id) return false;
    const auto terms = 45u * faces + 2u;
    if (ReadU32(raw) || ReadU32(raw + 4u * count) != terms) return false;
    std::uint32_t lo = 0u;
    for (std::size_t row = 0u; row < count; ++row) {
        const auto hi = ReadU32(raw + 4u * (row + 1u));
        if (hi < lo || hi > terms) return false;
        const auto words = hi - lo;
        if (row < old_count ? words != 16u && words != 21u :
            row < old_count + faces ? words != 4u : words != 10u) return false;
        lo = hi;
    }
    for (const auto* pair = raw + 4u * (count + 1u); pair < owner; pair += 8u) {
        const auto index = ReadU32(pair), weight = ReadU32(pair + 4u);
        if (index >= old_count || (weight > 0x3f800000u && weight != 0x80000000u)) return false;
    }
    return true;
}

bool RasterShader(const ShaderRecord& s, std::string_view family, std::uint32_t root,
                  std::string_view entry, std::string_view target,
                  std::uint32_t x, std::uint32_t y, std::uint32_t z) {
    return s.family == family && s.root_signature_id == root && s.entry_point == entry &&
        s.target == target && s.thread_group_x == x && s.thread_group_y == y && s.thread_group_z == z && !s.flags;
}

#include "nwp_raster_multipart.inl"

static_assert(rgt1::kMaxBytes==kMaxRetainedProceduralTableBytesV12);
#include "nwp_retained.inl"

bool ParseRasterOwnership(const Package& package, RasterOwnership& proof, const RasterOwnership* other = nullptr,
                          bool frozen_stencils = false) {
    using T = RasterType;
    // The frozen CAP string lists are deliberately omitted. The same complete
    // typed INIT/FRAME proof still establishes ownership of stencil inputs.
    std::map<std::uint32_t,RasterSkinClock> clocks;
    if (!HasRasterRecords(package) || (!frozen_stencils && !AdvertisesRaster(package.capability)) ||
        !ValidateRasterGeometryBanks(package,&clocks)) return false;
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION || NW09_FORCE_STATEFUL_PACKAGE_MODEL
    if (!package.history.empty() || !package.release_checkpoints.empty()) return false;
#endif
    RasterResources resources;
    RasterRoots roots;
    RasterShaders shaders;
    std::set<std::uint32_t> new_resources, new_roots, new_shaders;
    for (const auto& r : package.resources) {
        if (!r.resource_id || !resources.emplace(r.resource_id, &r).second) return false;
        if (IsRasterFamily(r.pass_family)) {
            if (!RasterDescriptorShape(r)) return false;
            new_resources.insert(r.resource_id);
        }
    }
    for (const auto& r : package.root_signatures) {
        if (!r.root_signature_id || !roots.emplace(r.root_signature_id, &r).second) return false;
        if (IsRasterFamily(r.family)) new_roots.insert(r.root_signature_id);
    }
    for (const auto& s : package.shaders) {
        if (!s.shader_id || !shaders.emplace(s.shader_id, &s).second) return false;
        if (IsRasterFamily(s.family)) new_shaders.insert(s.shader_id);
    }
    if (new_resources.empty() || new_roots.empty() || new_shaders.empty() || package.parameters.empty()) return false;
    const auto& time = package.parameters.front();
    if (time.parameter_id != 1u || time.name != "time" || time.type != "uint" || time.phase != "frame" ||
        time.component_count != 1u || time.value.size() != 4u || ReadU32(time.value.data()) ||
        time.timeline_start_frame || time.timeline_end_frame || time.timeline_step || time.timeline_interpolation != "none") return false;
    for (const auto& p : package.parameters) if (p.name.rfind("nw06.params.", 0u) == 0u) return false;
    auto alias = [&](std::uint32_t id, std::string_view name, std::string_view usage, std::string_view format) {
        const auto it = resources.find(id);
        if (it == resources.end()) return false;
        const auto& r = *it->second;
        return r.name == name && r.kind == "buffer" && r.usage == usage && r.format == format &&
            r.pass_family == "compute.math_noise" && !r.binding_slot && !r.binding_space && !r.flags &&
            !r.width && !r.height && !r.depth && r.array_size == 1u && r.mip_levels == 1u;
    };
    if (!alias(1u, "params", "cbv", "DXGI_FORMAT_R32G32B32A32_FLOAT") || resources.at(1u)->size_bytes != 64u ||
        !alias(2u, "output", "uav", "DXGI_FORMAT_R32_UINT")) return false;
    std::map<std::uint32_t, std::vector<RasterPart>> part_tables;
    std::map<std::uint32_t, RasterHierarchyTable> hierarchy_tables;
    std::set<std::uint32_t> group_tables, cage_tables, geometry_payloads, generated_tables, source_tables;
    std::map<std::uint32_t, std::uint32_t> table_by_root;
    std::map<std::uint32_t, std::size_t> uploads;
    std::map<std::uint32_t, const ParameterRecord*> stencil_payloads, topology_payloads;
    for (const auto& parameter : package.parameters) {
        if (parameter.type == kRasterMeshTopologyType) {
            const auto r = resources.find(parameter.parameter_id);
            if (r == resources.end() || !RasterMeshTopologyParameter(parameter, *r->second) ||
                !topology_payloads.emplace(parameter.parameter_id, &parameter).second ||
                std::count_if(package.parameters.begin(), package.parameters.end(),
                              [&](const auto& p) { return p.name == parameter.name; }) != 1) return false;
        }
        if (parameter.type == kRasterSubdivisionStencilType) {
            const auto r = resources.find(parameter.parameter_id);
            if (r == resources.end() || !RasterStencilParameter(parameter, *r->second) ||
                !stencil_payloads.emplace(parameter.parameter_id, &parameter).second) return false;
        }
        if (IsRasterCagePayload(parameter.type) || IsRasterSkinPayload(parameter.type)) geometry_payloads.insert(parameter.parameter_id);
        if (!IsRasterPartsType(parameter.type)) continue;
        std::uint32_t table = 0u;
        std::vector<RasterPart> parts;
        const bool hierarchical = IsRasterHierarchyPartsType(parameter.type);
        if (hierarchical) {
            RasterHierarchyTable value;
            if (!ReadRasterHierarchyTable(parameter,value)) return false;
            table = value.header[3]; parts = value.parts;
            if (!hierarchy_tables.emplace(table,std::move(value)).second) return false;
        } else if (!ReadRasterPartTable(parameter, table, parts)) return false;
        if (std::count_if(package.parameters.begin(), package.parameters.end(),
            [&](const auto& p) { return p.name == parameter.name; }) != 1) return false;
        if (parameter.type == kRasterCagePartsType) cage_tables.insert(table);
        const bool generated = parameter.type == kRasterGeneratedPartsType;
        const bool ordered = parameter.type == kRasterSourcePartsType;
        if (generated) generated_tables.insert(table);
        if (ordered) source_tables.insert(table);
        const bool grouped = hierarchical || ordered || generated || parameter.type == kRasterGroupedPartsType || parameter.type == kRasterCagePartsType;
        const auto resource = grouped && resources.count(table) ? resources.at(table) : MultipartStorage(resources, table, 8u);
        if (!resource || resource->size_bytes != parameter.value.size()) return false;
        if (grouped && (resource->binding_slot != 8u ||
            !(hierarchical ? RasterHierarchyTableShape(*resource,parameter.type) :
              ordered ? RasterSourceDescriptorShape(*resource) : generated ? RasterGeneratedDescriptorShape(*resource) :
              RasterGroupedDescriptorShape(*resource)))) return false;
        if (grouped) group_tables.insert(table);
        for (const auto& part : parts) if (!table_by_root.emplace(part.root, table).second) return false;
        if (!part_tables.emplace(table, std::move(parts)).second) return false;
    }
    for (const auto& [id, resource] : resources)
        if (IsRasterSubdivisionStencilResource(*resource) != (stencil_payloads.count(id) != 0u) ||
            IsRasterMeshTopologyResource(*resource) != (topology_payloads.count(id) != 0u)) return false;
    std::map<std::uint32_t, RasterPipeline> pipelines;
    std::vector<RasterInitBlock> blocks;
    std::set<std::uint32_t> created_resources, created_roots, created_shaders;
    const auto& init = package.initialization;
    for (std::size_t i = 0u; i < init.size(); ++i) {
        if (other && other->initialization.count(i)) continue;
        const auto& op = init[i]; const auto& a = op.operands;
        if (op.opcode == "init.create_resource") {
            if (!RasterSignature(op, op.opcode, {T::ResourceRef}) || !resources.count(a[0].u32) ||
                !created_resources.insert(a[0].u32).second) return false;
            if (new_resources.count(a[0].u32)) proof.initialization.insert(i);
        } else if (op.opcode == "init.upload_resource" && a.size() == 1u &&
                   (part_tables.count(a[0].u32) || geometry_payloads.count(a[0].u32) || stencil_payloads.count(a[0].u32) ||
                    topology_payloads.count(a[0].u32))) {
            if (!RasterSignature(op, op.opcode, {T::ResourceRef}) || !created_resources.count(a[0].u32) ||
                !uploads.emplace(a[0].u32, i).second) return false;
            proof.initialization.insert(i);
        } else if (op.opcode == "init.create_root_signature") {
            if (!RasterSignature(op, op.opcode, {T::RootSignatureRef}) || !roots.count(a[0].u32) ||
                !created_roots.insert(a[0].u32).second) return false;
            if (new_roots.count(a[0].u32)) proof.initialization.insert(i);
        } else if (op.opcode == "init.create_pipeline") {
            if (!RasterSignature(op, op.opcode, {T::ShaderRef, T::RootSignatureRef}) || !shaders.count(a[0].u32) ||
                !created_roots.count(a[1].u32) || !created_shaders.insert(a[0].u32).second) return false;
            if (new_shaders.count(a[0].u32) || new_roots.count(a[1].u32)) {
                const auto& s = *shaders.at(a[0].u32);
                if (!new_shaders.count(a[0].u32) || !new_roots.count(a[1].u32) ||
                    (s.family != kRasterInit && s.family != kRasterOutput && s.family != kRasterSpatial && s.family != kRasterSkinFamily) ||
                    s.root_signature_id != a[1].u32 || s.target != "cs_6_0") return false;
                proof.initialization.insert(i);
            }
        } else if (op.opcode == kRasterPipeline) {
            if (!RasterSignature(op, kRasterPipeline, {T::ShaderRef, T::ShaderRef, T::RootSignatureRef, T::ResourceRef, T::ResourceRef, T::U32})) return false;
            const auto vs = a[0].u32, ps = a[1].u32, root = a[2].u32, color = a[3].u32, depth = a[4].u32;
            if (!new_shaders.count(vs) || !new_shaders.count(ps) || vs == ps || created_shaders.count(vs) || created_shaders.count(ps) ||
                !created_roots.count(root) || !new_roots.count(root) || !created_resources.count(color) || !created_resources.count(depth) ||
                !ValidRasterPipelineState(a[5].u32, roots.at(root)->convention == std::string(kRasterSurface) + ".v3" ||
                    roots.at(root)->convention == kRasterSourceSurface || roots.at(root)->convention == kRasterHierarchySurface) ||
                !RasterShader(*shaders.at(vs), kRasterSurface, root, "RasterVS", "vs_6_0", 1u, 1u, 1u) ||
                !RasterShader(*shaders.at(ps), kRasterSurface, root, "RasterPS", "ps_6_0", 1u, 1u, 1u)) return false;
            pipelines.emplace(vs, RasterPipeline{ps, root, color, depth, a[5].u32});
            created_shaders.insert(vs); created_shaders.insert(ps); proof.initialization.insert(i);
        } else if (op.opcode == "init.set_root_signature" && a.size() == 1u && new_roots.count(a[0].u32)) {
            if (!RasterSignature(op, op.opcode, {T::RootSignatureRef})) return false;
            const auto root = a[0].u32;
            if (!created_roots.count(root) || roots.at(root)->family != kRasterInit) return false;
            RasterInitBlock block{i, root, {}, 0u, 0u};
            for (std::size_t parameter = 0u; parameter < roots.at(root)->bindings.size(); ++parameter) {
                if (++i >= init.size() || !RasterSignature(init[i], "init.set_descriptor_table", {T::U32, T::String, T::ResourceRef})) return false;
                const auto& table = init[i].operands;
                if (table[0].u32 != parameter || table[1].string_value != "cbv_srv_uav" ||
                    !created_resources.count(table[2].u32) || !new_resources.count(table[2].u32)) return false;
                block.bound.push_back(table[2].u32);
            }
            if (++i >= init.size() || !RasterSignature(init[i], "init.dispatch", {T::U32, T::U32, T::U32, T::ShaderRef})) return false;
            const auto& dispatch = init[i].operands;
            block.shader = dispatch[3].u32; block.groups = dispatch[0].u32;
            if (!created_shaders.count(block.shader) || !new_shaders.count(block.shader) ||
                shaders.at(block.shader)->root_signature_id != root || shaders.at(block.shader)->family != kRasterInit ||
                dispatch[1].u32 != 1u || dispatch[2].u32 != 1u || !block.groups || block.groups > 65535u) return false;
            for (auto k = block.start; k <= i; ++k) proof.initialization.insert(k);
            blocks.push_back(std::move(block));
        }
    }
    if (!created_resources.count(1u) || !created_resources.count(2u)) return false;
    for (const auto id : new_resources) if (!created_resources.count(id)) return false;
    for (const auto id : new_roots) if (!created_roots.count(id)) return false;
    for (const auto id : new_shaders) if (!created_shaders.count(id)) return false;

    const auto& frame = package.frame;
    std::vector<std::size_t> cue_starts;
    for (std::size_t i = 0u; i < frame.size(); ++i) if (frame[i].opcode == "frame.select_cue") cue_starts.push_back(i);
    std::vector<std::pair<std::size_t, std::size_t>> candidates;
    if (!cue_starts.empty()) {
        if (cue_starts.front()) return false;
        for (std::size_t i = 0u; i < cue_starts.size(); ++i) {
            const auto stop = i + 1u < cue_starts.size() ? cue_starts[i+1u] : frame.size();
            if (stop < cue_starts[i] + 9u) return false;
            candidates.emplace_back(cue_starts[i]+1u, stop-8u);
        }
    } else {
        if (frame.empty() || !RasterExact(frame.back(), "frame.present", {{T::ResourceRef, 2u}})) return false;
        candidates.emplace_back(0u, frame.size()-1u);
    }
    auto touches = [&](const Instruction& op) {
        if (op.opcode == "frame.set_indexed_mesh" || op.opcode == "frame.set_viewport_scissor" || op.opcode == kRasterPipeline) return true;
        for (const auto& a : op.operands) {
            if ((a.type == T::ResourceRef && new_resources.count(a.u32)) ||
                (a.type == T::RootSignatureRef && new_roots.count(a.u32)) ||
                (a.type == T::ShaderRef && new_shaders.count(a.u32))) return true;
        }
        return false;
    };
    auto resource = [&](std::uint32_t id, std::uint32_t slot, std::string_view family = kRasterInit) -> const ResourceDescriptor* {
        if (!new_resources.count(id)) return nullptr;
        const auto r = resources.at(id);
        return r->pass_family == family && r->binding_slot == slot ? r : nullptr;
    };
    struct Bank {
        std::uint32_t graphics, output, vertex, index, arguments, color, depth, instance;
        std::uint32_t group_table = 0u;
        std::uint32_t cage_vertex = 0u, cage_index = 0u;
        std::uint32_t auxiliary_arguments = 0u, auxiliary_instance = 0u;
        std::vector<std::uint32_t> images;
        std::set<std::uint32_t> resources, roots, shaders;
        std::size_t begin, end;
    };
    std::map<std::uint32_t, Bank> banks;
    std::map<std::uint32_t, MultipartBank> multipart_banks;
    for (const auto& [begin, end] : candidates) {
        if (other && other->bodies.count(begin) && other->bodies.at(begin) == end) continue;
        const bool reached = std::any_of(frame.begin()+begin, frame.begin()+end, touches);
        if (!reached) { if (cue_starts.empty()) return false; else continue; }
        if (end-begin < 16u) return false;
        auto at = [&](std::size_t relative) -> const Instruction& { return frame[begin+relative]; };
        if (!RasterExact(at(0), "frame.set_timeline", {{T::U32, 1u}, {T::U64, 0u}}) ||
            !RasterSignature(at(1), "frame.set_render_targets", {T::ResourceRef, T::ResourceRef}) ||
            !RasterSignature(at(2), "frame.set_viewport_scissor", {T::U32, T::U32, T::U32, T::U32})) return false;
        const bool skinned = RasterSignature(at(3),"frame.set_root_signature",{T::RootSignatureRef});
        const auto mesh_at = 3u + (skinned ? kRasterSkinFrameOps : 0u);
        if (mesh_at+3u > end-begin ||
            !RasterSignature(at(mesh_at), "frame.set_indexed_mesh", {T::ResourceRef, T::ResourceRef}) ||
            !RasterSignature(at(mesh_at+1u), "frame.set_graphics_root_signature", {T::RootSignatureRef}) ||
            !RasterExact(at(mesh_at+2u), "frame.set_graphics_root_constants", {{T::U32, 0u}, {T::ResourceRef, 1u}, {T::U32, 1u}})) return false;
        Bank bank{}; bank.begin = begin; bank.end = end;
        bank.color = at(1).operands[0].u32; bank.depth = at(1).operands[1].u32;
        const auto color = resource(bank.color, 0u, kRasterSurface), depth = resource(bank.depth, 0u, kRasterSurface);
        bank.vertex = at(mesh_at).operands[0].u32; bank.index = at(mesh_at).operands[1].u32;
        bank.graphics = at(mesh_at+1u).operands[0].u32;
        if (!new_roots.count(bank.graphics) || roots.at(bank.graphics)->family != kRasterSurface) return false;
        const auto& graphics = *roots.at(bank.graphics);
        const auto table_id = table_by_root.find(bank.graphics);
        const RasterHierarchyTable* hierarchy = table_id != table_by_root.end() && hierarchy_tables.count(table_id->second)
            ? &hierarchy_tables.at(table_id->second) : nullptr;
        if (skinned != (hierarchy && hierarchy->skin.has_value()) ||
            (skinned && (!clocks.count(table_id->second) || !RasterSkinPlacement(package,clocks.at(table_id->second),begin)))) return false;
        const bool ordered = hierarchy || (table_id != table_by_root.end() && source_tables.count(table_id->second));
        if (!color || !depth || color->name != "color" || depth->name != "depth" ||
            color->width != depth->width || color->height != depth->height) return false;
        std::uint32_t ow = color->width, oh = color->height;
        const auto& view = at(2).operands;
        if (ordered) {
            auto dimension = [&](std::string_view name, std::uint32_t& result) {
                const ParameterRecord* record = nullptr;
                for (const auto& p : package.parameters) if (p.name == name) {
                    if (record) return false;
                    record = &p;
                }
                if (!record || record->type != "uint" || record->phase != "initialization" || record->component_count != 1u ||
                    record->value.size() != 4u || record->timeline_start_frame || record->timeline_end_frame ||
                    record->timeline_step || record->timeline_interpolation != "none") return false;
                result = ReadU32(record->value.data());
                return result >= 2u && result <= 8192u;
            };
            if (!dimension("nw05.present.width", ow) || !dimension("nw05.present.height", oh) ||
                view[0].u32 || view[1].u32 || view[2].u32 != kRasterSourceExtent || view[3].u32 != kRasterSourceExtent ||
                color->width != kRasterSourceExtent || color->height != kRasterSourceExtent ||
                (hierarchy && (hierarchy->header[13] != ow || hierarchy->header[14] != oh))) return false;
        } else if (!view[2].u32 || !view[3].u32 || view[0].u32 > color->width || view[1].u32 > color->height ||
                   view[2].u32 > color->width-view[0].u32 || view[3].u32 > color->height-view[1].u32) return false;
        if (resources.at(2u)->size_bytes != 16ull*ow*oh) return false;
        if (!cue_starts.empty() && !((ow == 1920u && oh == 1080u) || (ow == 2560u && oh == 1440u) ||
            (ow == 3840u && oh == 2160u))) return false;
        const bool cage = table_id != table_by_root.end() && cage_tables.count(table_id->second);
        if (cage) {
            if (graphics.convention != std::string(kRasterSurface) + ".v3") return false;
            const auto& parts = part_tables.at(table_id->second);
            const auto& room = parts.back();
            if (parts.front().vertex != bank.vertex || parts.front().index != bank.index) return false;
            bank.cage_vertex = bank.vertex;
            bank.cage_index = bank.index;
            bank.vertex = room.vertex;
            bank.index = room.index;
        }
        if (!ordered && (!resource(bank.vertex, 3u) || !resource(bank.index, 4u))) return false;
        if (graphics.bindings.size() != 3u && graphics.bindings.size() != 4u) return false;
        if (graphics.convention == std::string(kRasterSurface) + ".v2") {
            const auto found = table_by_root.find(bank.graphics);
            if (found == table_by_root.end() || group_tables.count(found->second)) return false;
            const auto& parts = part_tables.at(found->second);
            if (parts.front().root != bank.graphics) return false;
            MultipartBank multipart{};
            multipart.vertex = bank.vertex; multipart.index = bank.index;
            multipart.color = bank.color; multipart.depth = bank.depth;
            multipart.table = found->second; multipart.parts = parts;
            multipart.begin = begin; multipart.end = end;
            if (!MultipartFrame(frame, multipart, *color, resources, roots, shaders, pipelines, proof)) return false;
            const auto prior = multipart_banks.find(multipart.table);
            if (prior != multipart_banks.end()) {
                if (end - begin != prior->second.end - prior->second.begin) return false;
                for (std::size_t j = 0u; j < end - begin; ++j)
                    if (!RasterSame(frame[begin + j], frame[prior->second.begin + j])) return false;
            } else multipart_banks.emplace(multipart.table, std::move(multipart));
            proof.bodies.emplace(begin, end);
            continue;
        }
        std::size_t count = 0u, pos = 0u;
        std::set<std::uint32_t> independent;
        if (ordered) {
            bank.group_table = table_id->second;
            const auto& parts = part_tables.at(bank.group_table);
            if (parts.front().root != bank.graphics || graphics.convention != (hierarchy ? kRasterHierarchySurface : kRasterSourceSurface)) return false;
            if (hierarchy ? !RasterHierarchyFrame(frame,begin,end,bank.color,bank.depth,*hierarchy,resources,roots,shaders,pipelines,
                                    proof,bank.roots,bank.shaders,independent,bank.images,pos) :
                !RasterSourceFrame(frame, begin, end, bank.color, bank.depth, parts, resources, roots, pipelines,
                                   proof, bank.roots, bank.shaders, independent, bank.images, pos)) return false;
            bank.instance = parts.front().instance;
            bank.arguments = parts.front().arguments;
        } else if (graphics.convention == std::string(kRasterSurface) + ".v3") {
            const auto found = table_by_root.find(bank.graphics);
            if (found == table_by_root.end() || !group_tables.count(found->second)) return false;
            const bool generated = generated_tables.count(found->second) != 0u;
            const auto& parts = part_tables.at(found->second);
            if (parts.front().root != bank.graphics || end-begin < 4u+6u*parts.size()+6u+((cage || generated) ? 1u : 0u)) return false;
            const auto& primary = parts.front();
            const auto& auxiliary = *std::find_if(parts.begin(), parts.end(), [](const auto& row) { return row.reserved == 1u; });
            auto grouped_storage = [&](std::uint32_t id, std::uint32_t slot) {
                const auto descriptor = resource(id, slot);
                return descriptor && (generated ? RasterGeneratedDescriptorShape(*descriptor) : RasterGroupedDescriptorShape(*descriptor));
            };
            if (!grouped_storage(bank.vertex, 3u) || !grouped_storage(bank.index, 4u) ||
                auxiliary.first_vertex || auxiliary.first_index) return false;
            // RPT4 capacities are checked against each independent pair by ValidateRasterGeometryBanks.
            if (!cage && !generated && (primary.first_vertex != auxiliary.vertex_count || primary.first_index != auxiliary.index_count ||
                std::uint64_t(primary.first_vertex)+primary.vertex_count != resources.at(bank.vertex)->size_bytes/32u ||
                std::uint64_t(primary.first_index)+primary.index_count != resources.at(bank.index)->size_bytes/4u)) return false;
            const RasterPart* room = nullptr;
            if (generated) {
                room = &*std::find_if(parts.begin(), parts.end(), [](const auto& row) { return row.reserved == 2u; });
                if (primary.vertex != bank.vertex || primary.index != bank.index ||
                    primary.vertex != auxiliary.vertex || primary.index != auxiliary.index ||
                    primary.instance != auxiliary.instance || primary.instance == room->instance ||
                    std::set<std::uint32_t>{primary.vertex, primary.index, room->vertex, room->index}.size() != 4u ||
                    std::set<std::uint32_t>{primary.arguments, auxiliary.arguments, room->arguments}.size() != 3u ||
                    primary.instance_count <= 1u || auxiliary.instance_count != primary.instance_count || room->instance_count != 1u) return false;
                std::vector<std::uint32_t> carrier_images, repeated_images;
                for (const auto& row : parts) {
                    if (row.reserved == 0u) carrier_images.push_back(row.material);
                    if (row.reserved == 1u) repeated_images.push_back(row.material);
                }
                if (carrier_images != repeated_images) return false;
            }
            auto geometry = [](const RasterPart& row) {
                return std::tie(row.arguments, row.vertex, row.index, row.first_index, row.index_count,
                                row.first_vertex, row.vertex_count, row.instance, row.first_instance, row.instance_count);
            };
            std::size_t generated_draw = 4u;
            auto current_mesh = std::pair{bank.vertex, bank.index};
            for (std::uint32_t i = 0u; i < parts.size(); ++i) {
                const auto& row = parts[i];
                const auto& owner = row.reserved == 2u ? *room : row.reserved ? auxiliary : primary;
                const auto pipeline = pipelines.find(row.vs);
                if (generated) {
                    const auto mesh = std::pair{row.vertex, row.index};
                    if (!grouped_storage(row.vertex, 3u) || !grouped_storage(row.index, 4u) ||
                        row.first_vertex || row.first_index ||
                        resources.at(row.vertex)->size_bytes != 32ull*row.vertex_count ||
                        resources.at(row.index)->size_bytes != 4ull*row.index_count ||
                        !grouped_storage(row.instance, row.reserved == 2u ? 10u : 9u) ||
                        resources.at(row.instance)->size_bytes != 80ull*row.instance_count ||
                        !resources.count(row.material) || !grouped_storage(row.material, resources.at(row.material)->binding_slot) ||
                        resources.at(row.material)->binding_slot < 25u || resources.at(row.material)->binding_slot > 28u) return false;
                    if (mesh != current_mesh) {
                        if (!RasterExact(at(generated_draw++), "frame.set_indexed_mesh",
                            {{T::ResourceRef, row.vertex}, {T::ResourceRef, row.index}})) return false;
                        current_mesh = mesh;
                    }
                }
                if (row.part != i || geometry(row) != geometry(owner) ||
                    (!cage && !generated && (row.vertex != bank.vertex || row.index != bank.index)) ||
                    row.first_instance || (!generated && row.instance_count != 1u) || !row.vertex_count || !row.index_count ||
                    row.first_index%3u || row.index_count%3u || !grouped_storage(row.arguments, 17u+row.reserved) ||
                    (!generated && (!grouped_storage(row.instance, 9u+row.reserved) || !grouped_storage(row.material, 25u+i))) ||
                    pipeline == pipelines.end() || pipeline->second.pixel != row.ps || pipeline->second.root != row.root ||
                    pipeline->second.color != bank.color || pipeline->second.depth != bank.depth ||
                    (!generated && row.reserved && (pipeline->second.state & 3u) == 2u) ||
                    !bank.shaders.insert(row.vs).second || !bank.shaders.insert(row.ps).second ||
                    !RasterRoot(*roots.at(row.root), kRasterSurface,
                        {{"time", "cbv", 0u}, {"material", "srv", 0u}, {"instance", "srv", 2u}}, 3u)) return false;
                const auto draw = generated ? generated_draw : 4u + 6u*i + (cage && row.reserved ? 1u : 0u);
                if (cage && &row == &auxiliary && !RasterExact(at(draw-1u), "frame.set_indexed_mesh",
                    {{T::ResourceRef, bank.vertex}, {T::ResourceRef, bank.index}})) return false;
                if (!RasterExact(at(draw), "frame.set_graphics_root_signature", {{T::RootSignatureRef, row.root}}) ||
                    !RasterExact(at(draw+1u), "frame.set_graphics_root_constants", {{T::U32, 0u}, {T::ResourceRef, 1u}, {T::U32, 1u}}) ||
                    !RasterExact(at(draw+2u), "frame.set_graphics_descriptor_table", {{T::U32, 1u}, {T::String, 0u, "cbv_srv_uav"}, {T::ResourceRef, row.material}}) ||
                    !RasterExact(at(draw+3u), "frame.set_graphics_descriptor_table", {{T::U32, 2u}, {T::String, 0u, "cbv_srv_uav"}, {T::ResourceRef, row.instance}}) ||
                    !RasterExact(at(draw+4u), "frame.set_graphics_pipeline", {{T::ShaderRef, row.vs}}) ||
                    !RasterExact(at(draw+5u), "frame.execute_indirect", {{T::ResourceRef, row.arguments}, {T::U32, 1u}})) return false;
                bank.roots.insert(row.root);
                if (!generated || std::find(bank.images.begin(), bank.images.end(), row.material) == bank.images.end())
                    bank.images.push_back(row.material);
                if (generated) generated_draw += 6u;
                proof.bindings.insert({row.root, 0u, 1u});
                proof.bindings.insert({row.root, 1u, row.material});
                proof.bindings.insert({row.root, 2u, row.instance});
            }
            count = parts.size(); pos = generated ? generated_draw : 4u+6u*count+(cage ? 1u : 0u);
            bank.group_table = found->second;
            bank.instance = primary.instance; bank.arguments = primary.arguments;
            bank.auxiliary_instance = auxiliary.instance; bank.auxiliary_arguments = auxiliary.arguments;
        } else {
            count = graphics.bindings.size()-2u;
            if (end-begin < 13u + count*3u) return false;
            std::vector<std::tuple<std::string_view, std::string_view, std::uint32_t>> expected{{"time", "cbv", 0u}, {"image0", "srv", 0u}};
            if (count == 2u) expected.emplace_back("image1", "srv", 1u);
            expected.emplace_back("instance", "srv", 2u);
            if (!RasterRoot(graphics, kRasterSurface, expected)) return false;
            proof.bindings.insert({bank.graphics, 0u, 1u});
            for (std::size_t j = 0u; j <= count; ++j) {
                if (!RasterSignature(at(6u+j), "frame.set_graphics_descriptor_table", {T::U32, T::String, T::ResourceRef})) return false;
                const auto& table = at(6u+j).operands; const auto id = table[2].u32;
                if (table[0].u32 != j+1u || table[1].string_value != "cbv_srv_uav" ||
                    !resource(id, j < count ? 7u+static_cast<std::uint32_t>(j) : 5u)) return false;
                proof.bindings.insert({bank.graphics, static_cast<std::uint32_t>(j+1u), id});
                if (j < count) bank.images.push_back(id); else bank.instance = id;
            }
            pos = 7u + count;
            for (std::size_t j = 0u; j < count; ++j, pos += 2u) {
                if (!RasterSignature(at(pos), "frame.set_graphics_pipeline", {T::ShaderRef}) ||
                    !RasterSignature(at(pos+1u), "frame.execute_indirect", {T::ResourceRef, T::U32})) return false;
                const auto vs = at(pos).operands[0].u32;
                if (!pipelines.count(vs) || bank.shaders.count(vs)) return false;
                const auto& pipeline = pipelines.at(vs);
                if (pipeline.root != bank.graphics || pipeline.color != bank.color || pipeline.depth != bank.depth) return false;
                bank.shaders.insert(vs); bank.shaders.insert(pipeline.pixel);
                const auto args = at(pos+1u).operands[0].u32;
                if (!resource(args, 6u) || at(pos+1u).operands[1].u32 != 1u || (j && bank.arguments != args)) return false;
                bank.arguments = args;
            }
        }
        if (!RasterSignature(at(pos), "frame.set_root_signature", {T::RootSignatureRef})) return false;
        const auto suffix_root = at(pos).operands[0].u32;
        if (!new_roots.count(suffix_root)) return false;
        std::uint32_t spatial_root = 0u;
        std::array<std::uint32_t, 2u> spatial_resources{};
        auto previous = bank.color;
        if (roots.at(suffix_root)->family == kRasterSpatial) {
            // Derive the finite stage count from the remaining records before
            // consuming any stage-owned collection. Output v2 is seven ops.
            const auto remaining = end-begin-pos;
            if (remaining < 17u || (remaining-7u)%5u) return false;
            const auto stage_count = (remaining-7u)/5u;
            if (hierarchy ? stage_count != hierarchy->header[11]+2u : ordered ? stage_count != 5u : stage_count > 4097u) return false;
            spatial_root = suffix_root;
            if (!RasterRoot(*roots.at(spatial_root), kRasterSpatial,
                {{"source", "srv", 0u}, {"destination", "uav", 0u}})) return false;
            for (std::size_t stage = 0u; stage < stage_count; ++stage, pos += 5u) {
                if (!RasterExact(at(pos), "frame.set_root_signature", {{T::RootSignatureRef, spatial_root}}) ||
                    !RasterExact(at(pos+1u), "frame.set_descriptor_table",
                        {{T::U32, 0u}, {T::String, 0u, "cbv_srv_uav"}, {T::ResourceRef, previous}}) ||
                    !RasterSignature(at(pos+2u), "frame.set_descriptor_table", {T::U32, T::String, T::ResourceRef})) return false;
                const auto& table = at(pos+2u).operands;
                const auto destination = table[2].u32;
                const auto slot = static_cast<std::uint32_t>(stage%2u);
                const auto scratch = resource(destination, slot, kRasterSpatial);
                if (table[0].u32 != 1u || table[1].string_value != "cbv_srv_uav" ||
                    destination == previous || !scratch ||
                    (ordered && (scratch->width != (hierarchy ? hierarchy->header[17] : kRasterSourcePool) ||
                                 scratch->height != (hierarchy ? hierarchy->header[18] : kRasterSourcePool))) ||
                    (hierarchy && destination != hierarchy->header[23u+slot])) return false;
                if (stage < 2u) {
                    spatial_resources[slot] = destination;
                    if (stage == 1u && (spatial_resources[0] == destination ||
                        scratch->width != resources.at(spatial_resources[0])->width ||
                        scratch->height != resources.at(spatial_resources[0])->height)) return false;
                } else if (destination != spatial_resources[slot]) return false;
                if (!RasterExact(at(pos+3u), "frame.barrier", {{T::U32, 4u}, {T::ResourceRef, destination}}) ||
                    !RasterSignature(at(pos+4u), "frame.dispatch", {T::U32, T::U32, T::U32, T::ShaderRef})) return false;
                const auto& stage_dispatch = at(pos+4u).operands;
                const auto shader = stage_dispatch[3].u32;
                if (stage_dispatch[0].u32 != (scratch->width+7u)/8u ||
                    stage_dispatch[1].u32 != (scratch->height+7u)/8u || stage_dispatch[2].u32 != 1u ||
                    !new_shaders.count(shader) || !RasterShader(*shaders.at(shader), kRasterSpatial, spatial_root,
                        ordered && stage+1u == stage_count ? "RasterSpatialTintCS" : stage ? "RasterSpatialTapCS" : "RasterSpatialSeedCS",
                        "cs_6_0", 8u, 8u, 1u) ||
                    !bank.shaders.insert(shader).second) return false;
                proof.bindings.insert({spatial_root, 0u, previous});
                proof.bindings.insert({spatial_root, 1u, destination});
                previous = destination;
            }
        }
        if (ordered && !spatial_root) return false;
        const std::uint32_t output_parameter = spatial_root ? 3u : 2u;
        if (end-begin != pos+output_parameter+4u ||
            !RasterSignature(at(pos), "frame.set_root_signature", {T::RootSignatureRef})) return false;
        bank.output = at(pos).operands[0].u32;
        std::vector<std::tuple<std::string_view, std::string_view, std::uint32_t>> output_bindings{
            {"time", "cbv", 0u}, {"color", "srv", 0u}};
        if (spatial_root) output_bindings.emplace_back("filtered", "srv", 1u);
        output_bindings.emplace_back("output", "uav", 0u);
        if (!new_roots.count(bank.output) || !RasterRoot(*roots.at(bank.output), kRasterOutput,
            output_bindings, hierarchy ? 4u : ordered ? 3u : spatial_root ? 2u : 1u) ||
            !RasterExact(at(pos+1u), "frame.set_root_constants", {{T::U32, 0u}, {T::ResourceRef, 1u}, {T::U32, 1u}}) ||
            !RasterExact(at(pos+2u), "frame.set_descriptor_table", {{T::U32, 1u}, {T::String, 0u, "cbv_srv_uav"}, {T::ResourceRef, bank.color}}) ||
            !RasterExact(at(pos+output_parameter+1u), "frame.set_descriptor_table", {{T::U32, output_parameter}, {T::String, 0u, "cbv_srv_uav"}, {T::ResourceRef, 2u}}) ||
            !RasterExact(at(pos+output_parameter+2u), "frame.barrier", {{T::U32, 4u}, {T::ResourceRef, 2u}}) ||
            !RasterSignature(at(pos+output_parameter+3u), "frame.dispatch", {T::U32, T::U32, T::U32, T::ShaderRef})) return false;
        if (spatial_root && !RasterExact(at(pos+3u), "frame.set_descriptor_table",
            {{T::U32, 2u}, {T::String, 0u, "cbv_srv_uav"}, {T::ResourceRef, previous}})) return false;
        const auto& dispatch = at(pos+output_parameter+3u).operands; const auto output_shader = dispatch[3].u32;
        if (dispatch[0].u32 != (ow+7u)/8u || dispatch[1].u32 != (oh+7u)/8u || dispatch[2].u32 != 1u ||
            !new_shaders.count(output_shader) || !RasterShader(*shaders.at(output_shader), kRasterOutput, bank.output,
                "RasterOutputCS", "cs_6_0", 8u, 8u, 1u)) return false;
        bank.shaders.insert(output_shader); bank.roots.insert({bank.graphics, bank.output});
        if (spatial_root) bank.roots.insert(spatial_root);
        bank.resources = {bank.vertex, bank.index, bank.arguments, bank.color, bank.depth, bank.instance};
        bank.resources.insert(bank.images.begin(), bank.images.end());
        if (spatial_root) bank.resources.insert(spatial_resources.begin(), spatial_resources.end());
        auto expected_resources = 6u + bank.images.size() + (spatial_root ? 2u : 0u);
        if (ordered) {
            bank.resources.insert(independent.begin(), independent.end());
            bank.resources.insert(bank.group_table);
            expected_resources = independent.size()+5u;
            proof.fixed_source_attachments.insert({bank.color, bank.depth});
        } else if (generated_tables.count(bank.group_table)) {
            const auto& rows = part_tables.at(bank.group_table);
            const auto& room = *std::find_if(rows.begin(), rows.end(), [](const auto& row) { return row.reserved == 2u; });
            bank.resources.insert({bank.group_table, bank.auxiliary_arguments, room.arguments, room.instance, room.vertex, room.index});
            expected_resources += 6u;
        } else if (bank.group_table) {
            bank.resources.insert({bank.group_table, bank.auxiliary_arguments, bank.auxiliary_instance});
            expected_resources += 3u;
        }
        if (cage) {
            bank.resources.insert({bank.cage_vertex, bank.cage_index});
            expected_resources += 2u;
        }
        if (bank.resources.size() != expected_resources) return false;
        proof.bindings.insert({bank.output, 0u, 1u}); proof.bindings.insert({bank.output, 1u, bank.color});
        if (spatial_root) proof.bindings.insert({bank.output, 2u, previous});
        proof.bindings.insert({bank.output, output_parameter, 2u});
        const auto found = banks.find(bank.graphics);
        if (found != banks.end()) {
            const auto& prior = found->second;
            if (end-begin != prior.end-prior.begin) return false;
            for (std::size_t j = 0u; j < end-begin; ++j) if (!RasterSame(frame[begin+j], frame[prior.begin+j])) return false;
        } else banks.emplace(bank.graphics, std::move(bank));
        proof.bodies.emplace(begin, end);
    }
    if (banks.empty() && multipart_banks.empty()) return false;
    std::set<std::size_t> used_blocks;
    std::set<std::uint32_t> consumed_group_tables;
    for (auto& [graphics_id, bank] : banks) {
        (void)graphics_id;
        const RasterHierarchyTable* hierarchy = hierarchy_tables.count(bank.group_table) ? &hierarchy_tables.at(bank.group_table) : nullptr;
        const bool ordered = hierarchy || source_tables.count(bank.group_table) != 0u;
        const bool generated = ordered || generated_tables.count(bank.group_table) != 0u;
        std::vector<std::size_t> order;
        std::vector<std::size_t> stencil_uploads, topology_uploads;
        bool legacy_l3 = false, immutable_l3 = false;
        auto consume = [&](const RasterInitBlock& block, const std::vector<std::uint32_t>& ids,
                           std::string_view entry, std::uint64_t count) {
            if (used_blocks.count(block.start) || block.bound != ids || block.groups != (count+63u)/64u) return false;
            std::vector<std::tuple<std::string_view, std::string_view, std::uint32_t>> expected;
            for (std::size_t i = 0u; i < ids.size(); ++i) {
                const auto r = resources.at(ids[i]);
                if (bank.group_table) {
                    const bool raw = (entry == kRasterStencilEntry && i == 2u && IsRasterSubdivisionStencilResource(*r)) ||
                        (entry == kRasterMeshTopologyEntry && i == 3u && IsRasterMeshTopologyResource(*r));
                    if (!raw && !(generated ? RasterGeneratedDescriptorShape(*r) : RasterGroupedDescriptorShape(*r)) &&
                        !(ordered && RasterSourceDescriptorShape(*r)) && !(hierarchy && RasterHierarchyDescriptorShape(*r)) &&
                        !(hierarchy && hierarchy->skin && RasterSkinTableShape(*r))) return false;
                    expected.emplace_back(r->name, raw || r->binding_slot == 8u ? "srv" : "uav", r->binding_slot);
                } else {
                    if (r->binding_slot > 8u) return false;
                    expected.emplace_back(kRasterNames[r->binding_slot], "uav", r->binding_slot);
                }
                proof.bindings.insert({block.root, static_cast<std::uint32_t>(i), ids[i]});
            }
            if ((entry == kRasterStencilEntry && (bank.roots.count(block.root) || !RasterStencilRoot(*roots.at(block.root)))) ||
                (entry == kRasterMeshTopologyEntry && (bank.roots.count(block.root) ||
                    !RasterMeshTopologyRoot(*roots.at(block.root), resources.at(ids.front())->binding_slot))) ||
                !RasterRoot(*roots.at(block.root), kRasterInit, expected, hierarchy ? 5u : ordered ? 4u : bank.group_table ? 3u : 1u) ||
                !RasterShader(*shaders.at(block.shader), kRasterInit, block.root, entry, "cs_6_0", 64u, 1u, 1u) ||
                !bank.shaders.insert(block.shader).second) return false;
            used_blocks.insert(block.start); order.push_back(block.start);
            bank.roots.insert(block.root); bank.resources.insert(ids.begin(), ids.end());
            return true;
        };
        if (hierarchy) {
            auto unique = [&](const std::vector<std::uint32_t>& ids, const std::string_view role) -> const RasterInitBlock* {
                const RasterInitBlock* selected = nullptr;
                for (const auto& block : blocks) {
                    if (block.bound != ids || shaders.at(block.shader)->entry_point != role) continue;
                    if (selected) return nullptr;
                    selected = &block;
                }
                return selected;
            };
            for (const auto& group : hierarchy->directory[2]) {
                const auto block = unique({group[7]},"RasterInstanceBankCS");
                if (!block || bank.roots.count(block->root) || !consume(*block,block->bound,"RasterInstanceBankCS",hierarchy->directory[1][group[2]][5])) return false;
            }
            std::set<std::uint32_t> arguments;
            for (const auto& row : hierarchy->parts) if (arguments.insert(row.arguments).second) {
                const auto block = unique({bank.group_table,row.arguments},"RasterArgumentsCS");
                if (!block || bank.roots.count(block->root) || !consume(*block,block->bound,"RasterArgumentsCS",5u)) return false;
            }
            if (!uploads.count(bank.group_table)) return false;
            auto previous_upload = uploads.at(bank.group_table);
            for (const auto& proto : hierarchy->directory[0]) {
                const auto first = proto[5] == 1u ? hierarchy->skin->recipe : proto[1];
                for (const auto id : {first,proto[2]}) {
                    if (!uploads.count(id) || uploads.at(id) <= previous_upload || uploads.at(id) >= order.front()) return false;
                    previous_upload = uploads.at(id);
                }
            }
        } else if (generated) {
            const auto& rows = part_tables.at(bank.group_table);
            const auto& carrier = ordered ? rows[12] : rows.front();
            const auto& repeat = ordered ? rows[13] : *std::find_if(rows.begin(), rows.end(), [](const auto& row) { return row.reserved == 1u; });
            const auto& room = ordered ? rows[14] : *std::find_if(rows.begin(), rows.end(), [](const auto& row) { return row.reserved == 2u; });
            auto unique = [&](const std::vector<std::uint32_t>& ids, const std::string_view role) -> const RasterInitBlock* {
                const RasterInitBlock* selected = nullptr;
                for (const auto& block : blocks) {
                    if (block.bound != ids || shaders.at(block.shader)->entry_point != role) continue;
                    if (selected) return nullptr;
                    selected = &block;
                }
                return selected;
            };
            const std::array<std::uint32_t, 4u> slots{0u, 1u, 2u, 7u};
            for (const auto* row : {&carrier, &room}) {
                const RasterInitBlock* final = nullptr;
                for (const auto& block : blocks) {
                    const auto& entry = shaders.at(block.shader)->entry_point;
                    if (!((block.bound.size() == 3u && entry == "RasterMeshCS") ||
                          (block.bound.size() == 4u && entry == kRasterMeshTopologyEntry)) ||
                        block.bound[1] != row->vertex || block.bound[2] != row->index) continue;
                    if (final) return false;
                    final = &block;
                }
                if (!final || row->index_count % 6u) return false;
                auto position = resources.at(final->bound[0]);
                const auto& final_role = shaders.at(final->shader)->entry_point;
                if (final_role == kRasterMeshTopologyEntry) {
                    const auto id = final->bound[3];
                    const auto payload = topology_payloads.find(id);
                    if (ordered || payload == topology_payloads.end() || !uploads.count(id) ||
                        !RasterMeshTopologyBytes(*payload->second, *resources.at(id), *position,
                                                 *resources.at(row->vertex), *resources.at(row->index))) return false;
                    topology_uploads.push_back(uploads.at(id));
                }
                const auto level_it = std::find(slots.begin(), slots.end(), position->binding_slot);
                const auto faces = row->index_count / 6u;
                if (level_it == slots.end() || position->size_bytes != 12ull*(faces+2u) ||
                    row->vertex_count < faces+2u || row->vertex_count > 4u*faces) return false;
                std::vector<const RasterInitBlock*> subdivision;
                for (auto it = level_it; it != slots.begin(); --it) {
                    const RasterInitBlock* sub = nullptr;
                    for (const auto& block : blocks) {
                        const auto& entry = shaders.at(block.shader)->entry_point;
                        if ((block.bound.size() != 2u && block.bound.size() != 3u) ||
                            block.bound[1] != position->resource_id ||
                            (entry != "RasterSubdivideCS" && entry != kRasterStencilEntry)) continue;
                        if (sub) return false;
                        sub = &block;
                    }
                    if (!sub) return false;
                    const auto previous = resources.at(sub->bound[0]);
                    if (previous->binding_slot != *(it-1) || !RasterGeneratedDescriptorShape(*previous) ||
                        position->size_bytes/12u != 4u*(previous->size_bytes/12u-2u)+2u) return false;
                    const bool stencil = shaders.at(sub->shader)->entry_point == kRasterStencilEntry;
                    const bool level3 = *it == slots.back();
                    if (sub->bound.size() != (stencil ? 3u : 2u) || (stencil && (ordered || !level3))) return false;
                    if (level3) {
                        legacy_l3 = legacy_l3 || !stencil;
                        immutable_l3 = immutable_l3 || stencil;
                    }
                    if (stencil) {
                        const auto id = sub->bound[2];
                        const auto payload = stencil_payloads.find(id);
                        if (payload == stencil_payloads.end() || !uploads.count(id) ||
                            !RasterStencilBytes(*payload->second, *previous, *position)) return false;
                        stencil_uploads.push_back(uploads.at(id));
                    }
                    subdivision.push_back(sub);
                    position = previous;
                }
                const auto seed = unique({position->resource_id}, "RasterSeedCS");
                const auto seed_count = position->size_bytes/12u;
                bool box = false;
                for (std::uint32_t a = 1u; a <= 16u; ++a) for (std::uint32_t b = 1u; b <= 16u; ++b)
                    for (std::uint32_t c = 1u; c <= 16u; ++c) if (2u*(a*b+a*c+b*c)+2u == seed_count) box = true;
                if (!box || !seed || !consume(*seed, seed->bound, "RasterSeedCS", seed_count)) return false;
                for (auto it = subdivision.rbegin(); it != subdivision.rend(); ++it) {
                    const auto* sub = *it;
                    if (!consume(*sub, sub->bound, shaders.at(sub->shader)->entry_point,
                                 resources.at(sub->bound[1])->size_bytes/12u)) return false;
                }
                if (!consume(*final, final->bound, final_role, (std::max)(row->vertex_count, row->index_count))) return false;
            }
            const std::array<const RasterPart*, 3u> instance_owners{&rows.front(), &carrier, &room};
            for (std::size_t i = ordered ? 0u : 1u; i < instance_owners.size(); ++i) {
                const auto* row = instance_owners[i];
                const auto bank_writer = unique({row->instance}, "RasterInstanceBankCS");
                const auto count = ordered ? kRasterSourceBankCounts[i] : row->instance_count;
                if (!bank_writer || !consume(*bank_writer, bank_writer->bound, "RasterInstanceBankCS", count)) return false;
            }
            std::vector<std::uint32_t> arguments;
            if (ordered) {
                for (const auto first : kRasterSourceFirstRows) arguments.push_back(rows[first].arguments);
                std::size_t previous_upload = uploads.count(bank.group_table) ? uploads.at(bank.group_table) : init.size();
                for (const auto id : {rows[0].vertex, rows[0].index, rows[2].vertex, rows[2].index}) {
                    if (!uploads.count(id) || uploads.at(id) <= previous_upload || uploads.at(id) >= order.front()) return false;
                    previous_upload = uploads.at(id);
                }
            } else arguments = {carrier.arguments, repeat.arguments, room.arguments};
            for (const auto id : arguments) {
                const auto args_writer = unique({bank.group_table, id}, "RasterArgumentsCS");
                if (!args_writer || !consume(*args_writer, args_writer->bound, "RasterArgumentsCS", 5u)) return false;
            }
        } else {
        const RasterInitBlock* final = nullptr;
        for (const auto& block : blocks) if (block.bound.size() >= 2u &&
            (!bank.group_table || shaders.at(block.shader)->entry_point == "RasterMeshCS") &&
            block.bound[block.bound.size()-2u] == bank.vertex && block.bound.back() == bank.index) {
            if (final) return false;
            final = &block;
        }
        if (!final || final->bound.size() != 3u) return false;
        const auto final_position = resources.at(final->bound.front());
        const auto n = final_position->binding_slot;
        if (final_position->pass_family != kRasterInit || n > 2u) return false;
        auto final_count = resources.at(bank.vertex)->size_bytes/32u, faces = resources.at(bank.index)->size_bytes/24u;
        const RasterPart* primary = nullptr;
        if (bank.group_table) {
            const auto& rows = part_tables.at(bank.group_table);
            primary = &rows.front();
            const auto& auxiliary = *std::find_if(rows.begin(), rows.end(), [](const auto& row) { return row.reserved == 1u; });
            if (auxiliary.index_count % 6u) return false;
            final_count = auxiliary.vertex_count; faces = auxiliary.index_count/6u;
        }
        if (final_count != faces+2u || final_position->size_bytes != final_count*12u) return false;
        std::vector<std::uint32_t> positions(n+1u);
        positions[n] = final_position->resource_id;
        std::vector<const RasterInitBlock*> subs(n);
        for (std::uint32_t level = n; level > 0u; --level) {
            const RasterInitBlock* sub = nullptr;
            for (const auto& block : blocks) if (block.bound.size() == 2u && block.bound[1] == positions[level] &&
                shaders.at(block.shader)->entry_point == "RasterSubdivideCS") {
                if (sub) return false;
                sub = &block;
            }
            if (!sub) return false;
            const auto previous = resource(sub->bound[0], level-1u);
            if (!previous || resources.at(positions[level])->size_bytes/12u != 4u*(previous->size_bytes/12u-2u)+2u) return false;
            positions[level-1u] = previous->resource_id; subs[level-1u] = sub;
        }
        const RasterInitBlock* seed = nullptr;
        for (const auto& block : blocks) if (block.bound == std::vector<std::uint32_t>{positions[0]} &&
            shaders.at(block.shader)->entry_point == "RasterSeedCS") {
            if (seed) return false;
            seed = &block;
        }
        if (!seed) return false;
        const auto seed_count = resources.at(positions[0])->size_bytes/12u;
        bool box = false;
        for (std::uint32_t a = 1u; a <= 16u; ++a) for (std::uint32_t b = 1u; b <= 16u; ++b)
            for (std::uint32_t c = 1u; c <= 16u; ++c) if (2u*(a*b+a*c+b*c)+2u == seed_count) box = true;
        if (!box || !consume(*seed, {positions[0]}, "RasterSeedCS", seed_count)) return false;
        for (std::uint32_t level = 1u; level <= n; ++level)
            if (!consume(*subs[level-1u], {positions[level-1u], positions[level]}, "RasterSubdivideCS", resources.at(positions[level])->size_bytes/12u)) return false;
        if (!consume(*final, {positions[n], bank.vertex, bank.index}, "RasterMeshCS", (std::max)(final_count, faces*6u))) return false;
        auto instance = [&](const std::vector<std::uint32_t>& ids, const std::uint32_t instance_slot,
                            const std::uint32_t argument_slot) {
            if (resources.at(ids[ids.size()-2u])->binding_slot != instance_slot ||
                resources.at(ids.back())->binding_slot != argument_slot) return false;
            const RasterInitBlock* selected = nullptr;
            for (const auto& block : blocks) if (block.bound == ids) {
                if (selected) return false;
                selected = &block;
            }
            return selected && consume(*selected, ids, "RasterInstanceCS", 20u);
        };
        if (primary) {
            if (!instance({bank.group_table, bank.auxiliary_instance, bank.auxiliary_arguments}, 10u, 18u)) return false;
            if (bank.cage_vertex) {
                if (!uploads.count(bank.cage_index) || uploads.at(bank.cage_index) >= order.front()) return false;
            } else {
                const RasterInitBlock* section = nullptr;
                const std::vector<std::uint32_t> shared{bank.vertex, bank.index};
                for (const auto& block : blocks) if (block.bound == shared && shaders.at(block.shader)->entry_point == "RasterSectionCS") {
                    if (section) return false;
                    section = &block;
                }
                if (!section || !consume(*section, shared, "RasterSectionCS",
                                         (std::max)(primary->vertex_count, primary->index_count))) return false;
            }
            if (!instance({bank.group_table, bank.instance, bank.arguments}, 9u, 17u)) return false;
        } else if (!instance({bank.instance, bank.arguments}, 5u, 6u)) return false;
        }
        for (const auto image : bank.images) {
            std::vector<const RasterInitBlock*> image_blocks;
            for (const auto& block : blocks) if (block.bound == std::vector<std::uint32_t>{image}) image_blocks.push_back(&block);
            if (image_blocks.size() < 2u || image_blocks.size() > 9u) return false;
            for (const auto block : image_blocks) if (block->root != image_blocks.front()->root) return false;
            if (hierarchy && bank.roots.count(image_blocks.front()->root)) return false;
            std::vector<std::uint64_t> counts;
            if (hierarchy) {
                const auto row = std::find_if(hierarchy->directory[4].begin(),hierarchy->directory[4].end(),
                    [&](const auto& r) { return r[1] == image; });
                if (row == hierarchy->directory[4].end() || row->at(4) != image_blocks.size()) return false;
                auto w = row->at(2), h = row->at(3);
                for (std::size_t level = 0u; level < image_blocks.size(); ++level) {
                    counts.push_back(w*h);
                    w = (std::max)(1u,w/2u); h = (std::max)(1u,h/2u);
                }
            }
            for (std::uint32_t ew = 1u; ew <= 8u && counts.empty(); ++ew) for (std::uint32_t eh = 1u; eh <= 8u && counts.empty(); ++eh) {
                auto w = 1u << ew, h = 1u << eh;
                std::vector<std::uint64_t> candidate;
                std::uint64_t total = 0u;
                while (true) {
                    candidate.push_back(w*h); total += w*h;
                    if (w == 1u && h == 1u) break;
                    w = (std::max)(1u, w/2u); h = (std::max)(1u, h/2u);
                }
                bool fits = total*4u == resources.at(image)->size_bytes && candidate.size() == image_blocks.size();
                if (fits) for (std::size_t j = 0u; j < candidate.size(); ++j)
                    if ((candidate[j]+63u)/64u != image_blocks[j]->groups) fits = false;
                if (fits) counts = std::move(candidate);
            }
            if (counts.empty()) return false;
            for (std::size_t j = 0u; j < counts.size(); ++j)
                if (!consume(*image_blocks[j], {image}, j ? "RasterMipCS" : "RasterImageCS", counts[j])) return false;
        }
        if (!std::is_sorted(order.begin(), order.end()) || (legacy_l3 && immutable_l3)) return false;
        if (!stencil_uploads.empty() || !topology_uploads.empty()) {
            if (!uploads.count(bank.group_table)) return false;
            auto last = uploads.at(bank.group_table);
            for (const auto* raw_uploads : {&stencil_uploads, &topology_uploads}) {
                for (const auto upload : *raw_uploads) {
                    if (upload <= last || upload >= order.front()) return false;
                    last = upload;
                }
            }
        }
        if (bank.group_table && (!uploads.count(bank.group_table) || uploads.at(bank.group_table) >= order.front() ||
            !consumed_group_tables.insert(bank.group_table).second)) return false;
        for (const auto id : bank.resources)
            if (!(RasterSpatialDescriptorShape(*resources.at(id)) || (RasterV1DescriptorShape(*resources.at(id)) &&
                (!bank.group_table || resources.at(id)->pass_family == kRasterSurface)) ||
                (bank.group_table && (generated ? RasterGeneratedDescriptorShape(*resources.at(id)) :
                                                  RasterGroupedDescriptorShape(*resources.at(id)))) ||
                ((bank.cage_vertex || ordered) && RasterCageDescriptorShape(*resources.at(id))) ||
                (ordered && RasterSourceDescriptorShape(*resources.at(id))) ||
                (hierarchy && RasterHierarchyDescriptorShape(*resources.at(id))) ||
                (hierarchy && hierarchy->skin &&
                    (RasterSkinTableShape(*resources.at(id)) || RasterSkinDescriptorShape(*resources.at(id)))) ||
                (immutable_l3 && IsRasterSubdivisionStencilResource(*resources.at(id))) ||
                (generated && !ordered && IsRasterMeshTopologyResource(*resources.at(id)))) ||
                !proof.resources.insert(id).second) return false;
        for (const auto id : bank.roots) if (!proof.roots.insert(id).second) return false;
        for (const auto id : bank.shaders) if (!proof.shaders.insert(id).second) return false;
    }
    if (multipart_banks.size()+group_tables.size() != part_tables.size() || uploads.size() != part_tables.size()+geometry_payloads.size()+stencil_payloads.size()+topology_payloads.size() ||
        consumed_group_tables != group_tables) return false;
    for (auto& [table, bank] : multipart_banks) {
        if (!uploads.count(table) || !MultipartInitialization(bank, uploads.at(table), blocks, resources,
                                                               roots, shaders, proof, used_blocks)) return false;
        for (const auto id : bank.resources) if (!proof.resources.insert(id).second) return false;
        for (const auto id : bank.roots) if (!proof.roots.insert(id).second) return false;
        for (const auto id : bank.shaders) if (!proof.shaders.insert(id).second) return false;
    }
    if (proof.resources != new_resources || proof.roots != new_roots || proof.shaders != new_shaders || used_blocks.size() != blocks.size()) return false;
    for (std::size_t i = 0u; i < init.size(); ++i) if (!proof.initialization.count(i) && (!other || !other->initialization.count(i)) && touches(init[i])) return false;
    std::set<std::size_t> owned_frame;
    for (const auto& [begin, end] : proof.bodies) for (auto i = begin; i < end; ++i) owned_frame.insert(i);
    if (other) for (const auto& [begin, end] : other->bodies) for (auto i = begin; i < end; ++i) owned_frame.insert(i);
    for (std::size_t i = 0u; i < frame.size(); ++i) if (!owned_frame.count(i) && touches(frame[i])) return false;
    if (cue_starts.empty()) {
        if (resources.size() != new_resources.size()+2u || roots.size() != new_roots.size() || shaders.size() != new_shaders.size()) return false;
        for (std::size_t i = 0u; i < init.size(); ++i) if (!proof.initialization.count(i)) {
            if (!RasterSignature(init[i], "init.create_resource", {T::ResourceRef}) ||
                (init[i].operands[0].u32 != 1u && init[i].operands[0].u32 != 2u)) return false;
        }
    }
    return true;
}

#endif  // indexed raster compile feature

bool ValidateRootSignatures(
    const std::vector<RootSignatureRecord>& records,
    const std::vector<ResourceDescriptor>& resources,
    std::vector<Diagnostic>& diagnostics, const RasterOwnership* raster = nullptr,
    bool dormant_film_prepared = false) {
    const std::size_t before = diagnostics.size();
    std::set<std::uint32_t> ids;
    for (const auto& record : records) {
        const bool proved_raster = raster && raster->roots.count(record.root_signature_id);
        const bool proved_multipart = proved_raster &&
            (record.convention == record.family + ".v2" || record.convention == record.family + ".v3" ||
             record.convention == record.family + ".v4" || record.convention == record.family + ".v5");
        const bool proved_retained = proved_raster && IsRetainedFamily(record.family);
        auto error = [&](std::string code, std::string message) {
            AddDiagnostic(diagnostics, std::move(code), std::move(message),
                          std::string(kSectionRootSignatures));
        };
        if (record.root_signature_id == 0u) {
            error("package_root_signature_id",
                  "root signature id must be positive");
        }
        if (!ids.insert(record.root_signature_id).second) {
            error("package_root_signature_id", "duplicate root signature id");
        }
        if (!IsKnownPassFamily(record.family)) {
            error("package_pass_family_unknown",
                  "root signature uses an unknown pass family");
        } else if (!proved_multipart && record.convention != record.family + ".v1") {
            error("package_root_signature_convention",
                  "root signature convention does not match its pass family");
        }
        if (record.blob.empty()) {
            error("package_root_signature_malformed",
                  "root signature blob is empty");
        } else if (record.blob.size() > kMaxBlobBytes) {
            error("package_decode_limit",
                  "root signature blob exceeds the v1 blob size limit");
        } else {
            std::vector<SerializedRootParameter> parameters;
            std::vector<SerializedDescriptorRange> ranges;
            std::uint32_t serialized_flags = 0u;
            if (ParseRootSignatureBlob(record.blob, parameters, ranges,
                                       diagnostics,
                                       &serialized_flags)) {
                const std::uint32_t expected_flags =
                    record.family.rfind("graphics.", 0u) == 0u ? 1u : 0u;
                if (serialized_flags != expected_flags) {
                    error("package_root_signature_flags",
                          "serialized root signature flags do not match the "
                          "pass-family input-assembler contract");
                }
                bool same_bindings =
                    parameters.size() == record.bindings.size();
                std::set<std::uint32_t> used_parameters;
                std::set<std::uint32_t> referenced_ranges;
                for (const auto& binding : record.bindings) {
                    if (!same_bindings ||
                        binding.root_parameter >= parameters.size()) {
                        same_bindings = false;
                        break;
                    }
                    used_parameters.insert(binding.root_parameter);
                    const auto& parameter =
                        parameters[binding.root_parameter];
                    if (parameter.visibility != 0u) {
                        same_bindings = false;
                        break;
                    }
                    if (binding.usage == "cbv") {
                        if (parameter.type != 1u ||
                            parameter.value0 != binding.slot ||
                            parameter.value1 != binding.space ||
                            parameter.value2 == 0u ||
                            parameter.value2 > kMaxRootSignatureDwordCost) {
                            same_bindings = false;
                            break;
                        }
                    } else {
                        std::uint32_t expected_range_type = 0u;
                        if (binding.usage == "uav") {
                            expected_range_type = 1u;
                        } else if (binding.usage == "sampler") {
                            expected_range_type = 3u;
                        } else if (binding.usage != "srv") {
                            same_bindings = false;
                            break;
                        }
                        const std::uint64_t range_offset = parameter.value0;
                        const std::uint64_t range_count = parameter.value1;
                        if (parameter.type != 0u || range_count != 1u ||
                            range_offset + range_count > ranges.size()) {
                            same_bindings = false;
                            break;
                        }
                        for (std::uint64_t range_index = range_offset;
                             range_index < range_offset + range_count;
                             ++range_index) {
                            referenced_ranges.insert(
                                static_cast<std::uint32_t>(range_index));
                            const auto& range = ranges[static_cast<
                                std::size_t>(range_index)];
                            if (range.type != expected_range_type ||
                                range.count != 1u ||
                                range.base_register != binding.slot ||
                                range.space != binding.space ||
                                range.offset != 0u) {
                                same_bindings = false;
                                break;
                            }
                        }
                        if (!same_bindings) {
                            break;
                        }
                    }
                }
                if (used_parameters.size() != parameters.size()) {
                    same_bindings = false;
                }
                if (referenced_ranges.size() != ranges.size()) {
                    same_bindings = false;
                }
                if (!same_bindings) {
                    error("package_root_signature_blob_mismatch",
                          "serialized root signature does not match the record bindings");
                }
                std::uint32_t expected_cost = 0u;
                bool cost_overflow = false;
                for (const auto& parameter : parameters) {
                    const std::uint32_t cost =
                        parameter.type == 1u ? parameter.value2 :
                        parameter.type == 0u ? 1u : 2u;
                    if (expected_cost > UINT32_MAX - cost) {
                        cost_overflow = true;
                        break;
                    }
                    expected_cost += cost;
                }
                if (cost_overflow || expected_cost != record.dword_cost) {
                    error("package_root_signature_cost",
                          "serialized root signature dword cost does not match "
                          "the record");
                }
                if (cost_overflow ||
                    expected_cost > kMaxRootSignatureDwordCost) {
                    error("package_root_signature_cost",
                          "serialized root signature dword cost exceeds the "
                          "baseline limit");
                }
            }
        }
        if (record.dword_cost > kMaxRootSignatureDwordCost) {
            error("package_root_signature_cost",
                  "root signature dword cost exceeds the baseline limit");
        }
        std::set<std::uint32_t> root_parameters;
        std::set<std::string> binding_names;
        for (const auto& binding : record.bindings) {
            if (!binding_names.insert(binding.name).second) {
                error("package_root_signature_duplicate_binding",
                      "root signature contains a duplicate binding name");
            }
            if (!root_parameters.insert(binding.root_parameter).second) {
                error("package_root_signature_root_parameter",
                      "root signature reuses a root parameter index");
            }
            if (!proved_multipart && !proved_retained && !(proved_raster && record.family == kRasterSkinFamily) &&
                !MatchesFixedFamilyBinding(record.family, binding)) {
                error("package_resource_binding_contract",
                      "root signature binding does not obey the fixed pass-family convention");
            }
            if (proved_raster) continue; // exact views were proved by the closed parser
            if (dormant_film_prepared && record.root_signature_id == 1u && record.family == "compute.math_noise" &&
                binding.name == "film_prepared" && binding.usage == "uav" && binding.slot == 1u &&
                binding.space == 0u && binding.root_parameter == 3u) continue;
            const ResourceDescriptor* matching = nullptr;
            for (const auto& resource : resources) {
                if ((resource.pass_family == record.family &&
                     resource.name == binding.name) ||
                    (!IsRasterFamily(record.family) && (record.family.rfind("compute.nw06.", 0u) == 0u ||
                     record.family.rfind("graphics.nw06.", 0u) == 0u))) {
                    matching = &resource;
                    if (resource.name == binding.name ||
                        resource.usage == "uav_srv" ||
                        resource.usage == "rtv_srv") {
                        break;
                    }
                }
            }
            if (matching == nullptr) {
                error("package_root_signature_binding",
                      "root signature binding has no matching resource");
            } else if (
                (record.family.rfind("compute.nw06.", 0u) != 0u &&
                 record.family.rfind("graphics.nw06.", 0u) != 0u) &&
                (matching->usage != binding.usage ||
                 matching->binding_slot != binding.slot ||
                 matching->binding_space != binding.space)) {
                error("package_root_signature_binding",
                      "root signature binding does not match its resource descriptor");
            }
        }
        if (IsKnownPassFamily(record.family) &&
            record.family.rfind("compute.nw06.", 0u) != 0u &&
            record.family.rfind("graphics.nw06.", 0u) != 0u) {
            const RootBinding* params = nullptr;
            const RootBinding* output = nullptr;
            for (const auto& binding : record.bindings) {
                if (binding.name == "params") params = &binding;
                if (binding.name == "output") output = &binding;
            }
            if (params == nullptr) {
                error("package_root_signature_binding",
                      "root signature is missing the required 'params' binding");
            } else if (params->root_parameter != 0u) {
                error("package_root_signature_root_parameter",
                      "root signature binding 'params' must use root parameter 0");
            }
            if (output == nullptr) {
                error("package_root_signature_binding",
                      "root signature is missing the required 'output' binding");
            } else if (output->root_parameter != 1u) {
                error("package_root_signature_root_parameter",
                      "root signature binding 'output' must use root parameter 1");
            }
        } else if (IsKnownPassFamily(record.family) && !proved_raster) {
            const RootBinding* params = nullptr;
            for (const auto& binding : record.bindings) {
                if (binding.name == "params") {
                    params = &binding;
                    break;
                }
            }
            if (params == nullptr || params->root_parameter != 0u) {
                error("package_root_signature_binding",
                      "NW-06 root signatures require a 'params' root constant "
                      "binding at root parameter 0");
            }
        }
    }
    return diagnostics.size() == before;
}

bool ValidateShaders(const std::vector<ShaderRecord>& shaders,
                     const std::vector<RootSignatureRecord>& roots,
                     std::vector<Diagnostic>& diagnostics) {
    const std::size_t before = diagnostics.size();
    std::set<std::uint32_t> ids;
    std::set<std::uint32_t> root_ids;
    std::map<std::uint32_t, std::string> root_families;
    for (const auto& root : roots) root_ids.insert(root.root_signature_id);
    for (const auto& root : roots)
        root_families[root.root_signature_id] = root.family;
    for (const auto& shader : shaders) {
        auto error = [&](std::string code, std::string message) {
            AddDiagnostic(diagnostics, std::move(code), std::move(message),
                          std::string(kSectionShaders));
        };
        if (shader.shader_id == 0u) {
            error("package_shader_id", "shader id must be positive");
        }
        if (!ids.insert(shader.shader_id).second) {
            error("package_shader_id", "duplicate shader id");
        }
        if (shader.entry_point.empty()) {
            error("package_shader_malformed", "shader entry point is empty");
        } else if (!(std::isalpha(static_cast<unsigned char>(shader.entry_point[0])) ||
                     shader.entry_point[0] == '_')) {
            error("package_shader_malformed",
                  "shader entry point is not an identifier");
        }
        if (shader.target != "cs_6_0" && shader.target != "vs_6_0" &&
            shader.target != "ps_6_0") {
            error("package_shader_target_unknown",
                  "unknown shader target '" + shader.target + "'");
        }
        if (root_ids.count(shader.root_signature_id) == 0u) {
            error("package_shader_root_signature",
                  "shader references a missing root signature");
        }
        if (shader.family.empty()) {
            error("package_shader_malformed", "shader pass family is empty");
        } else if (!IsKnownPassFamily(shader.family)) {
            error("package_pass_family_unknown",
                  "shader uses an unknown pass family");
        }
        auto root_family = root_families.find(shader.root_signature_id);
        if (root_family != root_families.end() &&
            shader.family != root_family->second) {
            error("package_shader_root_signature",
                  "shader pass family does not match its root signature");
        }
        if (shader.thread_group_x == 0u || shader.thread_group_y == 0u ||
            shader.thread_group_z == 0u ||
            static_cast<std::uint64_t>(shader.thread_group_x) *
                    shader.thread_group_y * shader.thread_group_z >
                kMaxComputeThreadsPerGroup) {
            error("package_shader_dimensions",
                  "shader thread group exceeds the baseline limit");
        }
        if (shader.blob.empty()) {
            error("package_shader_malformed", "shader blob is empty");
            continue;
        }
        if (shader.blob.size() > kMaxBlobBytes) {
            error("package_decode_limit",
                  "shader blob exceeds the v1 blob size limit");
        }
        if (shader.target == "cs_6_0" || shader.target == "vs_6_0" ||
            shader.target == "ps_6_0") {
            std::string reason;
            std::string measured_model;
            if (!ValidateDxilContainer(shader.blob, reason, &measured_model)) {
                error("package_shader_payload_invalid", reason);
            } else if (measured_model != shader.target) {
                error("package_shader_target_mismatch",
                      "shader declares target '" + shader.target +
                          "' but DXIL contains '" + measured_model + "'");
            }
        }
    }
    return diagnostics.size() == before;
}

bool ChargeDecodedBlobBudget(
    const std::vector<std::uint8_t>& blob,
    std::set<std::string>& unique_blobs,
    std::uint64_t& total,
    std::string_view section,
    std::vector<Diagnostic>& diagnostics) {
    const std::string digest = Sha256Hex(blob);
    const std::uint64_t limit = static_cast<std::uint64_t>(kMaxDecodedBytes);
    if (unique_blobs.insert(digest).second) {
        if (blob.size() > limit - std::min(total, limit)) {
            AddDiagnostic(diagnostics, "package_decode_limit",
                          "aggregate decoded payload exceeds the v1 memory budget",
                          std::string(section));
            return false;
        }
        total += blob.size();
    }
    if (blob.size() > limit - std::min(total, limit)) {
        AddDiagnostic(diagnostics, "package_decode_limit",
                      "aggregate decoded payload exceeds the v1 memory budget",
                      std::string(section));
        return false;
    }
    total += blob.size();
    return true;
}

bool ValidateCrossReferences(const CapabilityRecord& capability,
                             const std::vector<Instruction>& initialization,
                             const std::vector<Instruction>& frame,
                             const std::vector<ShaderRecord>& shaders,
                             const std::vector<ParameterRecord>& parameters,
                             std::vector<Diagnostic>& diagnostics) {
    const std::size_t before = diagnostics.size();
    std::set<std::string> init_set;
    std::set<std::string> frame_set;
    std::set<std::string> targets;
    for (const auto& instruction : initialization) init_set.insert(instruction.opcode);
    for (const auto& instruction : frame) frame_set.insert(instruction.opcode);
    for (const auto& shader : shaders) targets.insert(shader.target);
    if (std::vector<std::string>(init_set.begin(), init_set.end()) !=
        capability.required_init_instructions) {
        AddDiagnostic(diagnostics, "package_capability_instruction_mismatch",
                      "CAP required_init_instructions do not match emitted instructions",
                      std::string(kSectionCapability));
    }
    if (std::vector<std::string>(frame_set.begin(), frame_set.end()) !=
        capability.required_frame_instructions) {
        AddDiagnostic(diagnostics, "package_capability_instruction_mismatch",
                      "CAP required_frame_instructions do not match emitted instructions",
                      std::string(kSectionCapability));
    }
    if (std::vector<std::string>(targets.begin(), targets.end()) !=
        capability.emitted_shader_targets) {
        AddDiagnostic(diagnostics,
                      "package_capability_shader_target_mismatch",
                      "CAP emitted_shader_targets do not match emitted shaders",
                      std::string(kSectionCapability));
    }
    std::set<std::uint32_t> pipeline_shaders;
    std::set<std::uint32_t> dispatched_shaders;
    std::set<std::uint32_t> init_dispatched_shaders;
    for (const auto& instruction : initialization) {
        if (instruction.opcode == "init.create_pipeline" &&
            !instruction.operands.empty() &&
            instruction.operands[0].type == OperandType::ShaderRef) {
            pipeline_shaders.insert(instruction.operands[0].u32);
        }
        if (instruction.opcode == "init.create_graphics_pipeline" ||
            instruction.opcode == "init.create_graphics_pipeline_state") {
            for (std::size_t index = 0u;
                 index < 2u && index < instruction.operands.size(); ++index) {
                if (instruction.operands[index].type ==
                    OperandType::ShaderRef) {
                    pipeline_shaders.insert(instruction.operands[index].u32);
                }
            }
        }
        if (instruction.opcode == "init.dispatch" &&
            !instruction.operands.empty() &&
            instruction.operands.back().type == OperandType::ShaderRef) {
            init_dispatched_shaders.insert(instruction.operands.back().u32);
        }
    }
    for (const auto& instruction : frame) {
        if ((instruction.opcode == "frame.dispatch" ||
             instruction.opcode == "frame.simulation_step") &&
            !instruction.operands.empty() &&
            instruction.operands.back().type == OperandType::ShaderRef) {
            dispatched_shaders.insert(instruction.operands.back().u32);
        }
        if (instruction.opcode == "frame.simulation_step" &&
            instruction.operands.size() == 5u &&
            instruction.operands[3].type == OperandType::ShaderRef) {
            dispatched_shaders.insert(instruction.operands[3].u32);
        }
    }
    // See _validate_cross_references in nwp_package.py. This guide has one
    // consumer (PackagePlayer), not an implicit authored frame dispatch.
    constexpr std::string_view reconstruction_prefix = "nw17.reconstruction.";
    constexpr std::string_view expected_fields[]{
        "version", "mode", "width", "height", "tone_enabled", "exposure", "gamma"};
    constexpr auto field_total = sizeof(expected_fields) / sizeof(expected_fields[0]);
    constexpr auto all_fields = (1u << field_total) - 1u;
    unsigned fields = 0u;
    std::size_t field_count = 0;
    bool valid_fields = true;
    bool film_scene = false;
    for (const auto& parameter : parameters) {
        film_scene |= parameter.type == "film_scene_v1";
        const std::string_view name = parameter.name;
        if (!name.starts_with(reconstruction_prefix)) continue;
        ++field_count;
        const auto key = name.substr(reconstruction_prefix.size());
        for (std::size_t i = 0; i < field_total; ++i) {
            if (key == expected_fields[i]) fields |= (1u << i);
        }
        valid_fields &= parameter.type == "uint" && parameter.phase == "initialization" &&
                        parameter.component_count == 1u && parameter.value.size() == 4u;
    }
    const ShaderRecord* guide = nullptr;
    std::size_t guide_count = 0;
    bool film_prepare = false;
    for (const auto& shader : shaders) {
        if (shader.entry_point == "FilmPrepare" && shader.root_signature_id == 1u &&
            pipeline_shaders.count(shader.shader_id) && dispatched_shaders.count(shader.shader_id)) {
            film_prepare = true;
        }
        if (shader.entry_point == "FilmGuides") {
            ++guide_count;
            guide = &shader;
        }
    }
    if (field_count != 0u || guide_count != 0u) {
        if (!valid_fields || field_count != field_total || fields != all_fields ||
            guide_count != 1u || !film_scene || !film_prepare ||
            guide->target != "cs_6_0" || guide->family != "compute.math_noise" ||
            guide->root_signature_id != 1u || guide->thread_group_x != 8u ||
            guide->thread_group_y != 8u || guide->thread_group_z != 1u || guide->flags != 0u ||
            pipeline_shaders.count(guide->shader_id) || dispatched_shaders.count(guide->shader_id) ||
            init_dispatched_shaders.count(guide->shader_id)) {
            guide = nullptr;
            AddDiagnostic(diagnostics, "package_reconstruction_guide",
                          "invalid player-owned film reconstruction guide",
                          std::string(kSectionFrame));
        }
    }
    for (const auto& shader : shaders) {
        if (&shader == guide) continue;
        if (pipeline_shaders.count(shader.shader_id) == 0u) {
            AddDiagnostic(diagnostics, "package_shader_unreferenced",
                          "shader has no init.create_pipeline instruction",
                          std::string(kSectionInitialization));
        }
        if (shader.target == "cs_6_0" &&
            dispatched_shaders.count(shader.shader_id) == 0u &&
            init_dispatched_shaders.count(shader.shader_id) == 0u) {
            AddDiagnostic(diagnostics, "package_shader_unreferenced",
                          "shader has no frame.dispatch instruction",
                          std::string(kSectionFrame));
        }
    }
    return diagnostics.size() == before;
}

} // namespace

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
std::optional<std::vector<RasterDrawArguments>> RasterArgumentBindings(const Package& package) {
    std::vector<RasterDrawArguments> result;
    for (const auto& parameter : package.parameters) {
        if (!IsRasterPartsType(parameter.type)) continue;
        std::uint32_t table = 0u;
        std::vector<RasterPart> parts;
        if (!ReadRasterPartTable(parameter, table, parts)) return std::nullopt;
        for (const auto& part : parts) result.push_back({part.vs, part.arguments, part.vertex, part.index});
    }
    return result;
}

std::optional<std::vector<RetainedDrawBinding>> ReadRetainedDrawBindings(const Package& package) {
    std::vector<RetainedDrawBinding> result;
    for (const auto& parameter : package.parameters) {
        if (!IsRetainedDrawsType(parameter.type)) continue;
        std::uint32_t table = 0u;
        std::vector<RetainedRow> rows;
        if (!ReadRetainedRows(parameter, table, rows)) return std::nullopt;
        for (const auto& r : rows) result.push_back({r.phase, r.vs, r.arguments, r.vertex, r.index, r.root, r.color, r.depth});
    }
    return result;
}
#endif

std::string Sha256Hex(const std::uint8_t* data, std::size_t size) {
    Sha256 sha;
    sha.Update(data, size);
    const auto digest = sha.Final();
    return Hex(digest.data(), digest.size());
}

std::string Sha256Hex(std::string_view text) {
    return Sha256Hex(reinterpret_cast<const std::uint8_t*>(text.data()),
                     text.size());
}

std::string Sha256Hex(const std::vector<std::uint8_t>& bytes) {
    return Sha256Hex(bytes.data(), bytes.size());
}

std::string BytesToHex(const std::uint8_t* data, std::size_t size) {
    return Hex(data, size);
}

std::string DiagnosticToJson(const Diagnostic& diagnostic) {
    std::ostringstream out;
    out << "{\"category\":\"package_validation\",\"severity\":\"error\","
           "\"code\":"
        << JsonEscape(diagnostic.code) << ",\"message\":"
        << JsonEscape(diagnostic.message);
    if (!diagnostic.section.empty()) {
        out << ",\"section\":" << JsonEscape(diagnostic.section);
    }
    if (diagnostic.has_offset) {
        out << ",\"offset\":" << diagnostic.offset;
    }
    out << "}";
    return out.str();
}

std::string_view ToString(OperandType type) noexcept {
    switch (type) {
    case OperandType::U32: return "u32";
    case OperandType::U64: return "u64";
    case OperandType::I64: return "i64";
    case OperandType::Bool: return "bool";
    case OperandType::String: return "string";
    case OperandType::F32: return "f32";
    case OperandType::ResourceRef: return "resource_ref";
    case OperandType::ShaderRef: return "shader_ref";
    case OperandType::RootSignatureRef: return "root_signature_ref";
    }
    return "unknown";
}

std::optional<OperandType> ParseOperandType(std::string_view text) noexcept {
    for (OperandType type :
         {OperandType::U32, OperandType::U64, OperandType::I64,
          OperandType::Bool, OperandType::String, OperandType::F32,
          OperandType::ResourceRef, OperandType::ShaderRef,
          OperandType::RootSignatureRef}) {
        if (ToString(type) == text) return type;
    }
    return std::nullopt;
}

std::string ComputeProfileFingerprint(const CapabilityRecord& capability) {
    return "sha256:v1:" + Sha256Hex(CanonicalCapabilityJson(capability));
}

std::vector<std::uint8_t> MakeRootSignatureBlob(
    std::string_view family, const std::vector<RootBinding>& bindings,
    std::uint32_t flags) {
    (void)family;
    // Only D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT is
    // part of the v1 serialized-signature contract.
    if ((flags & ~1u) != 0u) return {};
    std::vector<RootBinding> ordered = bindings;
    std::stable_sort(ordered.begin(), ordered.end(),
                     [](const RootBinding& a, const RootBinding& b) {
                         return a.root_parameter < b.root_parameter;
                     });
    const std::uint32_t header_size = 24u;
    const std::uint32_t parameter_size = 12u;
    const std::uint32_t data_start =
        header_size +
        parameter_size * static_cast<std::uint32_t>(ordered.size());
    Writer data;
    struct ParameterRow {
        std::uint32_t type = 0;
        std::uint32_t visibility = 0;
        std::uint32_t data_offset = 0;
    };
    std::vector<ParameterRow> parameters;
    for (const auto& binding : ordered) {
        const std::uint32_t data_offset =
            data_start + static_cast<std::uint32_t>(data.bytes.size());
        if (binding.usage == "cbv") {
            parameters.push_back(ParameterRow{1u, 0u, data_offset});
            data.U32(binding.slot);
            data.U32(binding.space);
            data.U32(4u);
            continue;
        }
        std::uint32_t range_type = 0u;
        if (binding.usage == "uav") {
            range_type = 1u;
        } else if (binding.usage == "sampler") {
            range_type = 3u;
        } else if (binding.usage != "srv") {
            return {};
        }
        parameters.push_back(ParameterRow{0u, 0u, data_offset});
        data.U32(1u); // descriptor range count
        data.U32(data_offset + 8u); // absolute RTS0-payload range offset
        data.U32(range_type);
        data.U32(1u);
        data.U32(binding.slot);
        data.U32(binding.space);
        data.U32(0u);
    }
    Writer payload;
    payload.U32(1u); // serialized signature version
    payload.U32(static_cast<std::uint32_t>(parameters.size()));
    payload.U32(header_size);
    payload.U32(0u); // static sampler count
    payload.U32(data_start + static_cast<std::uint32_t>(data.bytes.size()));
    payload.U32(flags & 1u); // D3D12_ROOT_SIGNATURE_FLAGS
    for (const auto& parameter : parameters) {
        payload.U32(parameter.type);
        payload.U32(parameter.visibility);
        payload.U32(parameter.data_offset);
    }
    payload.bytes.insert(payload.bytes.end(), data.bytes.begin(),
                         data.bytes.end());
    Sha256 sha;
    sha.Update(payload.bytes.data(), payload.bytes.size());
    const auto digest = sha.Final();
    Writer writer;
    writer.U8('D');
    writer.U8('X');
    writer.U8('B');
    writer.U8('C');
    writer.bytes.insert(writer.bytes.end(), digest.begin(),
                        digest.begin() + 16);
    writer.U16(1u);
    writer.U16(0u);
    const std::uint32_t total_size =
        static_cast<std::uint32_t>(32u + 4u + 8u + payload.bytes.size());
    writer.U32(total_size);
    writer.U32(1u);
    writer.U32(36u);
    writer.U8('R');
    writer.U8('T');
    writer.U8('S');
    writer.U8('0');
    writer.U32(static_cast<std::uint32_t>(payload.bytes.size()));
    writer.bytes.insert(writer.bytes.end(), payload.bytes.begin(),
                        payload.bytes.end());
    return writer.ok ? writer.bytes : std::vector<std::uint8_t>{};
}

#if NW_PACKAGE_AUDIO
// Validate NWAS v1 or v2 before storing or submitting any package resources.
// Keep this CPU capability independent of GPU predicates and synthesis linkage.
static bool ValidAudioPayloadV1(const std::uint8_t* bytes, std::size_t size) {
    if (size < 20u || ReadU32(bytes) != 0x5341574eu ||
        ReadU32(bytes + 4) != 1u) return false;
    const auto duration = ReadU64(bytes + 8);
    const auto count = ReadU32(bytes + 16);
    if (!duration || duration > 48000ull * 3600u || !count || count > 64u ||
        size != 20u + 20u * count) return false;
    std::uint64_t previous = 0;
    for (std::uint32_t i = 0; i < count; ++i) {
        const auto* event = bytes + 20u + 20u * i;
        const auto tick = ReadU64(event);
        const auto length = ReadU32(event + 8);
        const auto frequency = ReadU32(event + 12);
        const auto gain = ReadU32(event + 16);
        if (tick < previous || tick >= duration || !length ||
            length > duration - tick || !frequency || frequency > 20000000u ||
            !gain || gain > 32767u) return false;
        previous = tick;
    }
    return true;
}

static bool ValidAudioPayloadV2(const std::uint8_t* bytes, std::size_t size) {
    constexpr std::uint32_t kMaxInstruments = 64u;
    constexpr std::uint32_t kMaxAutomationBuses = 8u;
    constexpr std::uint32_t kMaxAutomationKeys = 64u;
    constexpr std::uint64_t kMaxSongTicks = 48000ull * 3600u;
    if (size < 28u || ReadU32(bytes) != 0x5341574eu ||
        ReadU32(bytes + 4) != 2u) return false;
    const auto duration = ReadU64(bytes + 8);
    const auto count = ReadU32(bytes + 16);
    const auto instruments = ReadU32(bytes + 20);
    const auto automation = ReadU32(bytes + 24);
    if (!duration || duration > kMaxSongTicks || !count || count > 64u ||
        !instruments || instruments > kMaxInstruments ||
        automation > kMaxAutomationBuses) return false;
    std::size_t offset = 28u;
    if (size < offset + 40u * instruments) return false;
    for (std::uint32_t i = 0; i < instruments; ++i) {
        const auto* instrument = bytes + offset + 40u * i;
        const auto waveform = ReadU32(instrument);
        const auto gain = ReadU32(instrument + 8);
        const auto pan = static_cast<std::int32_t>(ReadU32(instrument + 12));
        const auto attack = ReadU32(instrument + 16);
        const auto decay = ReadU32(instrument + 20);
        const auto sustain = ReadU32(instrument + 24);
        const auto release = ReadU32(instrument + 28);
        const auto cutoff = ReadU32(instrument + 32);
        const auto filter = ReadU32(instrument + 36);
        if (waveform > 4u || filter != 0u || gain > 1000u ||
            pan < -1000 || pan > 1000 || sustain > 1000u ||
            attack > kMaxSongTicks || decay > kMaxSongTicks ||
            release > kMaxSongTicks || cutoff < 20u || cutoff > 96000u)
            return false;
    }
    offset += 40u * instruments;
    if (size < offset + 24u * count) return false;
    std::uint64_t previous = 0;
    for (std::uint32_t i = 0; i < count; ++i) {
        const auto* note = bytes + offset + 24u * i;
        const auto tick = ReadU64(note);
        const auto length = ReadU32(note + 8);
        const auto frequency = ReadU32(note + 12);
        const auto velocity = ReadU32(note + 16);
        const auto instrument = ReadU16(note + 20);
        const auto bus = note[22];
        if (tick < previous || tick >= duration || !length ||
            length > duration - tick || !frequency || frequency > 20000000u ||
            velocity > 8000u ||
            static_cast<std::uint32_t>(instrument) >= instruments || bus > 1 ||
            note[23] != 0) return false;
        previous = tick;
    }
    offset += 24u * count;
    bool seen_music = false;
    bool seen_effect = false;
    for (std::uint32_t i = 0; i < automation; ++i) {
        if (size < offset + 8u) return false;
        const auto bus = bytes[offset];
        const auto keys = ReadU32(bytes + offset + 4u);
        if (bus > 1 || keys > kMaxAutomationKeys ||
            bytes[offset + 1u] != 0 || bytes[offset + 2u] != 0 ||
            bytes[offset + 3u] != 0) return false;
        if ((bus == 0 && seen_music) || (bus == 1 && seen_effect)) return false;
        seen_music = seen_music || bus == 0;
        seen_effect = seen_effect || bus == 1;
        offset += 8u;
        if (size < offset + 16u * keys) return false;
        std::uint64_t previous_key = 0;
        for (std::uint32_t k = 0; k < keys; ++k) {
            const auto* key = bytes + offset + 16u * k;
            const auto tick = ReadU64(key);
            const auto value = ReadU32(key + 8);
            if (tick < previous_key || tick > duration || value > 8000u ||
                ReadU32(key + 12u) != 0u) return false;
            previous_key = tick;
        }
        offset += 16u * keys;
    }
    return offset == size;
}

static bool ValidAudioPayload(const std::uint8_t* bytes, std::size_t size) {
    if (!bytes || size < 8u || ReadU32(bytes) != 0x5341574eu) return false;
    const auto version = ReadU32(bytes + 4);
    if (version == 1u) return ValidAudioPayloadV1(bytes, size);
    if (version == 2u) return ValidAudioPayloadV2(bytes, size);
    if (version == 3u) return nw::audio::wire::ValidV3(bytes, size);
    if (version == 4u) return nw::audio::trajectory::ReadNwasV4(bytes, size, SIZE_MAX);
    return false;
}
#endif

namespace {
constexpr std::uint32_t kSupportedPackageFlags = 1u
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    | kStatefulExtensionFlag
#endif
#if NW_PACKAGE_AUDIO
    | kAudioExtensionFlag
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    | kLinkedFilmExtensionFlag
#endif
#endif
    ;

// Exact PARM v1 cost. This includes all record envelopes and retained inputs,
// without allocating another encoded copy merely to decide a format bound.
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
std::uint64_t ParameterSectionBytes(const std::vector<ParameterRecord>& parameters) {
    std::uint64_t bytes = 6u;
    for (const auto& p : parameters)
        bytes += 40u + std::uint64_t(p.value.size()) + p.name.size() + p.type.size() +
                 p.phase.size() + p.timeline_interpolation.size();
    return bytes;
}
#endif
}

#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
// Same bounded stateless cue schedule as the Python package reader. This
// admits one native resource/PSO bank; the mutually exclusive frame ranges
// never create or validate separately serialized scene packages.
bool ValidateCueFilm(const Package& package, bool& extended, const RasterOwnership* raster = nullptr) {
    extended = false;
#if !NW_PACKAGE_AUDIO
    (void)package;
    (void)raster;
    return false;
#else
    constexpr std::uint32_t max_tick = 0xfffffffeu;
    constexpr std::string_view family = "compute.math_noise";
    using Type = OperandType;
    struct Arg { Type type; std::uint64_t number; std::string_view text = {}; };
    auto match = [](const Instruction& op, std::string_view code, std::initializer_list<Arg> args) {
        if (op.opcode != code || op.operands.size() != args.size()) return false;
        std::size_t n = 0;
        for (const auto& wanted : args) {
            const auto& got = op.operands[n++];
            if (got.type != wanted.type ||
                (wanted.type == Type::String ? got.string_value != wanted.text :
                 (wanted.type == Type::U64 ? got.u64 : got.u32) != wanted.number)) return false;
        }
        return true;
    };
    const auto& frame = package.frame;
    std::vector<std::size_t> starts;
    for (std::size_t i = 0; i < frame.size(); ++i)
        if (frame[i].opcode == "frame.select_cue") starts.push_back(i);
    std::vector<const RootSignatureRecord*> cue_roots;
    for (const auto& r : package.root_signatures) if (!raster || !raster->roots.count(r.root_signature_id)) cue_roots.push_back(&r);
    if (starts.empty() || starts.front() != 0 ||
        package.capability.profile_id != kCommonProfileId || !package.history.empty() ||
        !package.release_checkpoints.empty() || cue_roots.size() != 1u ||
        cue_roots.front()->root_signature_id != 1u) return false;

    std::map<std::uint32_t,const ResourceDescriptor*> resources;
    std::map<std::uint32_t,const ShaderRecord*> shaders;
    std::map<std::string_view,const ParameterRecord*> params;
    for (const auto& r : package.resources) if ((!raster || !raster->resources.count(r.resource_id)) && !resources.try_emplace(r.resource_id, &r).second) return false;
    for (const auto& s : package.shaders) if ((!raster || !raster->shaders.count(s.shader_id)) && !shaders.try_emplace(s.shader_id, &s).second) return false;
    std::set<std::string_view> parameter_names;
    for (const auto& p : package.parameters) {
        if (!parameter_names.insert(p.name).second) return false;
        if (!raster || (!IsRasterInitializationType(p.type) && !IsRetainedDrawsType(p.type) &&
                       !IsRetainedGeometryRecipeType(p.type) && p.type != kRetainedPrototypeRecipeType && !IsRetainedShellImageType(p.type) && p.type != kRetainedSpatialType && !RetainedV12PayloadLimit(p.type))) params.emplace(p.name, &p);
    }
    auto param = [&](std::string_view name) -> const ParameterRecord* {
        const auto it = params.find(name);
        return it == params.end() ? nullptr : it->second;
    };
    auto dimension = [&](std::string_view name, std::uint32_t value) {
        const auto p = param(name);
        return p && p->type == "uint" && p->phase == "initialization" &&
            p->component_count == 1u && p->value.size() == 4u && ReadU32(p->value.data()) == value;
    };
    auto resource = [&](std::uint32_t id, std::string_view name, std::string_view usage,
                        std::uint32_t slot, std::string_view format, std::optional<std::uint64_t> size = {}) {
        const auto it = resources.find(id);
        if (it == resources.end()) return false;
        const auto& r = *it->second;
        return r.name == name && r.kind == "buffer" && r.usage == usage && r.binding_slot == slot &&
            r.binding_space == 0u && r.format == format && r.pass_family == family && r.flags == 0u &&
            (!size || r.size_bytes == *size);
    };
    const auto time = param("time"), atlas = param("nw.buffer.init.8");
    const auto clock = atlas && atlas->type == "film_overlay_v1" ? FilmOverlayClock(atlas->value) : std::nullopt;
    if (!clock) return false;
    const auto width = clock->width, height = clock->height;
    const auto glare_data=param(glarewire::kParameter);
    const auto glare=glare_data?glarewire::Read(glare_data->value):std::nullopt;
    std::map<std::string_view,std::uint32_t> glare_roles;
    for (const auto& [id,record] : shaders) if (record->entry_point.starts_with("FilmGlare")) {
        if (!glare_roles.try_emplace(record->entry_point,id).second) return false;
    }
    if (glare_data) {
        if (!glare || clock->IsObserver() || !glare->Intersects(0u,clock->score_end) ||
            glare_data->parameter_id!=glarewire::kResource || glare_data->type!=glarewire::kType ||
            glare_data->phase!="initialization" || glare_data->component_count!=15u ||
            !resource(glarewire::kResource,"input","srv",0u,"DXGI_FORMAT_R32_UINT",60u) ||
            glare_roles.size()!=glarewire::kStages.size()) return false;
        for (const auto name : glarewire::kStages) if (!glare_roles.count(name)) return false;
    } else if (!glare_roles.empty()) return false;
    const bool has_scenes = std::any_of(package.parameters.begin(), package.parameters.end(),
        [](const auto& p) { return p.type == "film_scene_v1"; });
    // The V9, V10 and V12 surface families and ordered source raster prove
    // their fixed attachments separately from the common CFA1 canvas.
    if (raster) for (const auto& r : package.resources)
        if (raster->resources.count(r.resource_id) && !raster->fixed_source_attachments.count(r.resource_id) &&
            r.pass_family != kRetainedSurfaceV9 && r.pass_family != kRetainedSurfaceV10 &&
            r.pass_family != kRetainedSurfaceV12 &&
            (r.pass_family == kRasterSurface ||
             ((r.pass_family == kRetainedSurfaceV3 || r.pass_family == kRetainedSurfaceV5 || r.pass_family == kRetainedSurfaceV6 || r.pass_family == kRetainedSurfaceV7 || r.pass_family == kRetainedSurfaceV8) ? r.binding_slot < 2u :
              (IsRetainedSurfaceFamily(r.pass_family) && (r.binding_slot == 2u || r.binding_slot == 3u)))) &&
            (r.width != width || r.height != height)) return false;
    if ((width > 1920u && (clock->HasCoda() || !AdvertisesCueBuffers(package.capability))) || (clock->HasCoda() && starts.size() < 2u) ||
        (clock->IsObserver() && (starts.size() != 1u || raster)) ||
        !time || time->parameter_id != 1u || time->type != "uint" || time->phase != "frame" ||
        time->component_count != 1u || time->value.size() != 4u || ReadU32(time->value.data()) != 0u ||
        !dimension("nw05.present.width", width) || !dimension("nw05.present.height", height) ||
        !dimension("nw13.film.duration_ticks", clock->end) ||
        !package.audio_song || package.audio_song->size() < 16u ||
        ReadU64(package.audio_song->data() + 8u) != clock->score_end ||
        !resource(1u, "params", "cbv", 0u, "DXGI_FORMAT_R32G32B32A32_FLOAT", 64u) ||
        !resource(2u, "output", "uav", 0u, "DXGI_FORMAT_R32_UINT", 16ull * width * height) ||
        (has_scenes && !resource(7u, "film_prepared", "uav", 1u, "DXGI_FORMAT_R32_UINT")) ||
        !resource(8u, "input", "srv", 0u, "DXGI_FORMAT_R32_UINT", atlas->value.size())) return false;

    constexpr std::string_view prefix = "nw.buffer.init.";
    std::map<std::uint32_t,const std::vector<std::uint8_t>*> scene;
    std::set<std::uint32_t> upload_ids{1u, 8u};
    if (glare) upload_ids.insert(glarewire::kResource);
    for (const auto& p : package.parameters) if (p.type == "film_scene_v1") {
        const std::string_view name = p.name;
        if (!name.starts_with(prefix)) return false;
        const auto suffix = name.substr(prefix.size());
        if (suffix.empty() || suffix.front() == '0') return false;
        std::uint32_t id = 0u;
        // from_chars accepts pointers, not the implementation-defined
        // string_view iterator (which is a wrapper under MSVC).
        const char* const first = suffix.data();
        const char* const last = first + suffix.size();
        const auto parsed = std::from_chars(first, last, id);
        if (parsed.ec != std::errc{} || parsed.ptr != last || id < 16u ||
            !resource(id, "input", "srv", 0u, "DXGI_FORMAT_R32_UINT", p.value.size()) ||
            !scene.try_emplace(id, &p.value).second) return false;
        upload_ids.insert(id);
    }
    const auto glare_count=glare?1u:0u;
    if ((!raster && scene.empty()) || params.size() != 5u + scene.size() + glare_count ||
        resources.size() != (has_scenes ? 4u : 3u) + scene.size() + glare_count) return false;

    // All immutable GPU inputs come from distinct subspans of one bounded
    // PARM section. Apart from them there is one 64-byte CB, one full output,
    // and one shared maximum workspace (never one allocation per cue).
    const auto parameter_bound = package.flags & kLinkedFilmExtensionFlag
        ? kMaxLinkedFilmParameterBytes : kMaxSectionBytes;
    if (ParameterSectionBytes(package.parameters) > parameter_bound) return false;

    bool root_ready = false;
    std::set<std::uint32_t> created, uploaded, pipelines;
    for (std::size_t init_index = 0u; init_index < package.initialization.size(); ++init_index) {
        if (raster && raster->initialization.count(init_index)) continue;
        const auto& op = package.initialization[init_index];
        const auto& a = op.operands;
        if (match(op, "init.create_root_signature", {{Type::RootSignatureRef, 1u}}) && !root_ready) {
            root_ready = true;
        } else if (op.opcode == "init.create_resource" && a.size() == 1 && a[0].type == Type::ResourceRef &&
                   resources.count(a[0].u32) && created.insert(a[0].u32).second) {
            continue;
        } else if (op.opcode == "init.upload_resource" && a.size() == 1 && a[0].type == Type::ResourceRef &&
                   created.count(a[0].u32) && upload_ids.count(a[0].u32) && uploaded.insert(a[0].u32).second) {
            continue;
        } else if (op.opcode == "init.create_pipeline" && root_ready && a.size() == 2 &&
                   a[0].type == Type::ShaderRef && shaders.count(a[0].u32) && a[1].type == Type::RootSignatureRef &&
                   a[1].u32 == 1u && pipelines.insert(a[0].u32).second) {
            continue;
        } else return false;
    }
    if (!root_ready || created.size() != resources.size() || uploaded != upload_ids || pipelines.size() != shaders.size()) return false;

    auto at = [&](std::size_t i, std::string_view code, std::initializer_list<Arg> args) {
        return i < frame.size() && match(frame[i], code, args);
    };
    auto timeline = [&](std::size_t i) { return at(i, "frame.set_timeline", {{Type::U32, 1u}, {Type::U64, 0u}}); };
    auto root = [&](std::size_t i) { return at(i, "frame.set_root_signature", {{Type::RootSignatureRef, 1u}}); };
    auto constants = [&](std::size_t i) { return at(i, "frame.set_root_constants", {{Type::U32, 0u}, {Type::ResourceRef, 1u}, {Type::U32, 4u}}); };
    auto table = [&](std::size_t i, std::uint32_t slot, std::uint32_t id) {
        return at(i, "frame.set_descriptor_table", {{Type::U32, slot}, {Type::String, 0u, "cbv_srv_uav"}, {Type::ResourceRef, id}});
    };
    auto barrier = [&](std::size_t i, std::uint32_t id) { return at(i, "frame.barrier", {{Type::U32, 4u}, {Type::ResourceRef, id}}); };
    auto shader = [&](std::size_t i, std::uint32_t gx = 0u, std::uint32_t gy = 0u, std::uint32_t gz = 0u) -> const ShaderRecord* {
        if (i >= frame.size() || frame[i].opcode != "frame.dispatch") return nullptr;
        const auto& a = frame[i].operands;
        if (a.size() != 4 || a[0].type != Type::U32 || a[1].type != Type::U32 || a[2].type != Type::U32 ||
            a[3].type != Type::ShaderRef || (gx && (a[0].u32 != gx || a[1].u32 != gy || a[2].u32 != gz))) return nullptr;
        const auto it = shaders.find(a[3].u32);
        if (it == shaders.end()) return nullptr;
        const auto s = it->second;
        return s->target == "cs_6_0" && s->family == family && s->root_signature_id == 1u &&
            s->thread_group_x == 8u && s->thread_group_y == 8u && s->thread_group_z == 1u && !s->flags ? s : nullptr;
    };
    auto entry_is = [](const ShaderRecord* s, std::string_view name) { return s && s->entry_point == name; };
    constexpr std::string_view ao[]{"FilmSurfaceAO","FilmSurfaceAOFilter"};
    constexpr std::string_view bloom[]{"FilmSurfaceMask","FilmSurfaceBlurFirst","FilmSurfaceBlurX1","FilmSurfaceBlurY1","FilmSurfaceBlurX2",
        "FilmSurfaceBlurY2","FilmSurfaceBlurX3","FilmSurfaceBlurY3","FilmSurfaceComposite"};
    constexpr std::string_view dof[]{"FilmSurfaceDofDepth","FilmSurfaceDofSeed","FilmSurfaceDofMedium",
        "FilmSurfaceDofQuarter","FilmSurfaceDofBlur","FilmSurfaceDofComposite"};

    std::uint32_t cursor = 0u, compose_id = 0u;
    std::uint64_t scratch = glare?glarewire::ScratchBytes(width,height):0u;
    if (scratch>kMaxBufferBytes) return false;
    std::set<std::uint32_t> used_scenes;
    for (std::size_t j = 0; j < starts.size(); ++j) {
        const bool last = j + 1 == starts.size();
        const auto begin_op = starts[j], stop_op = last ? frame.size() : starts[j + 1];
        const auto& a = frame[begin_op].operands;
        if (a.size() != 3 || a[0].type != Type::U32 || a[1].type != Type::U32 || a[2].type != Type::U32 ||
            stop_op - begin_op < 9u) return false;
        const auto begin = a[0].u32, end = a[1].u32, local = a[2].u32;
        if (begin != cursor || (clock->IsObserver() && local != 0u) ||
            end <= begin || end > max_tick || local > max_tick - (end - begin)) return false;
        cursor = end;
        const bool glare_active=glare && begin<clock->score_end && glare->Intersects(begin,end);
        if (glare_active && raster && raster->bodies.count(begin_op+1u)) return false;
        auto o = stop_op - (glare_active?4u:8u);
        const auto compose = shader(stop_op-2u, (width+7)/8, (height+7)/8, 1u);
        if ((!glare_active && (!at(o,"frame.global_clock",{}) || !root(o+1u) || !constants(o+2u) || !table(o+3u,1u,2u))) ||
            !table(stop_op-4u,2u,8u) || !barrier(stop_op-3u,2u) || !entry_is(compose, "FilmCompose") ||
            (compose_id && compose_id != compose->shader_id) ||
            !at(stop_op-1u, "frame.present", {{Type::ResourceRef, 2u}})) return false;
        compose_id = compose->shader_id;
        const auto b = begin_op + 1u;
        if (last && clock->HasCoda()) {
            if (o != b + 1 || !timeline(b) || begin != clock->score_end || end != clock->end || local) return false;
            continue;
        }
        if (glare_active) {
            if (o-b<glarewire::kFrameCommands) return false;
            o-=glarewire::kFrameCommands;
            if (!at(o,"frame.global_clock",{}) || !root(o+1) || !constants(o+2) ||
                !table(o+3,1u,2u) || !table(o+4,2u,glarewire::kResource) || !table(o+5,3u,7u) ||
                !barrier(o+6,2u) || !barrier(o+7,7u)) return false;
            for (std::size_t index=0u;index<glarewire::kStages.size();++index) {
                const auto op=o+glarewire::kPrefixCommands+2u*index;
                const bool full=index==0u || index+1u==glarewire::kStages.size();
                const auto s=shader(op,full?(width+7u)/8u:glarewire::kWide/8u,
                                       full?(height+7u)/8u:glarewire::kHigh/8u,1u);
                if (!s || s->shader_id!=glare_roles.at(glarewire::kStages[index]) || (index && !barrier(op-1u,7u))) return false;
            }
        }
        if (raster && raster->bodies.count(b)) {
            if (end > clock->score_end || raster->bodies.at(b) != o) return false;
            continue;
        }
        if (end > clock->score_end || o - b < 12u || !timeline(b) || !root(b+1) ||
            !constants(b+2) || !table(b+3,1u,2u) || !table(b+5,3u,7u) ||
            !barrier(b+6,7u) || !barrier(b+8,7u) || !barrier(b+10,7u)) return false;
        const auto& bound = frame[b+4].operands;
        if (bound.size() != 3 || bound[2].type != Type::ResourceRef) return false;
        const auto id = bound[2].u32;
        const auto it = scene.find(id);
        if (it == scene.end() || !table(b+4,2u,id)) return false;
        const auto& blob = *it->second;
        // The NFS reader validates the complete table; still bound this raw
        // access in case parameter validation reports a separate error.
        if (blob.size() < 120u) return false;
        const auto shot_base = ReadU32(blob.data()+80);
        const auto shot_count = ReadU32(blob.data()+84);
        if (!shot_count || shot_base + std::uint64_t(shot_count)*84u > blob.size() ||
            local + (end - begin) > ReadU32(blob.data()+shot_base+std::size_t(shot_count-1u)*84u+4u)) return false;
        used_scenes.insert(id);
        const bool particles = entry_is(shader(b+11), "FilmParticles");
        const auto layout = filmwire::Prepared(blob, false, true, particles);
        if (!layout.bytes || layout.bytes > kMaxBufferBytes || !layout.groups_x || layout.groups_x > 65535u || !layout.refit_x || !layout.refit_y ||
            layout.refit_x > 65535u || layout.refit_y > 65535u ||
            !entry_is(shader(b+7, layout.groups_x, 1u, 1u), "FilmPrepare") ||
            !entry_is(shader(b+9, layout.refit_x, layout.refit_y, 1u), "FilmRefit")) return false;
        if (particles && (!layout.particle_x || layout.particle_x > 65535u || o - b < 14u ||
            !entry_is(shader(b+11, layout.particle_x, 1u, 1u), "FilmParticles") || !barrier(b+12,7u))) return false;
        const auto primary = b + (particles ? 13u : 11u);
        if (!entry_is(shader(primary, (width+7)/8, (height+7)/8, 1u), "CSMain") ||
            (o - primary - 1u)%3u || ((particles || filmwire::IsOrderedScene(ReadU32(blob.data()+4u)))
                                      && o != primary + 1u)) return false;
        std::uint64_t needed = layout.bytes;
        std::vector<std::string_view> entries;
        for (auto k = primary + 1; k < o; k += 3) {
            const auto post = shader(k+2);
            if (!post || !((barrier(k,2u) && barrier(k+1,7u)) || (barrier(k,7u) && barrier(k+1,2u)))) return false;
            const std::string_view name = post->entry_point;
            const auto area = name == "FilmSurfaceDofDepth" || name == "FilmSurfaceDofQuarter" ||
                name == "FilmSurfaceDofBlur" ? 32u : name == "FilmSurfaceDofMedium" ? 16u : 8u;
            if (!shader(k+2, (width+area-1u)/area, (height+area-1u)/area, 1u)) return false;
            entries.push_back(name);
        }
        if (!entries.empty()) {
            auto sequence = [&](std::initializer_list<unsigned> groups, bool depth) {
                std::vector<std::string_view> expect;
                auto append = [&](const auto& stages) { expect.insert(expect.end(), std::begin(stages), std::end(stages)); };
                for (const auto group : groups) {
                    if (!group) append(ao);
                    else if (group == 1) append(bloom);
                    else append(dof);
                }
                if (depth) expect.push_back("FilmSurfaceFinalize");
                return entries == expect;
            };
            const bool depth = sequence({1,0,2},true) || sequence({0,1,2},true) || sequence({0,2,1},true);
            if (!depth && !sequence({0,1},false)) return false;
            const auto half = std::uint64_t((width+1)/2) * ((height+1)/2);
            const auto quarter = std::uint64_t((width+3)/4) * ((height+3)/4);
            needed += 16ull*width*height + 8u*half + (depth ? 32u*half + 40u*quarter : 0u);
        }
        scratch = (std::max)(scratch, needed);
    }
    if (cursor != clock->end || used_scenes.size() != scene.size() || (has_scenes && resources.at(7u)->size_bytes != scratch))
        return false;
    extended = width > 1920u;
    return true;
#endif
}
#endif


#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION && !NW10_COMPACT_PACKAGE && NW13_NATIVE_UHD_READER
// A completed native NFS1 program, never a shader-only compiler intermediate.
// Preparse candidates only bound descriptors; this authorizes larger surfaces.
bool ValidateRetainedV12Uhd(const Package& package,const RasterOwnership* retained) {
    if(!retained||!AdvertisesNativeUhdBuffers(package.capability)||retained->bodies.size()!=1u||
        package.frame.size()<2u||package.frame[package.frame.size()-2u].opcode!="frame.dispatch")return false;
    const auto table=std::find_if(package.parameters.begin(),package.parameters.end(),[](const auto& p){
        return p.type==kRetainedDrawsTypeV12;});
    if(table==package.parameters.end()||table->value.size()<128u||
        ReadU32(table->value.data()+104u)!=3840u||ReadU32(table->value.data()+108u)!=2160u||
        std::count_if(package.parameters.begin(),package.parameters.end(),[](const auto& p){
            return IsRetainedDrawsType(p.type);})!=1)return false;
    return std::all_of(package.resources.begin(),package.resources.end(),[](const auto& r){
        return r.size_bytes<=kMaxBufferBytes||(r.resource_id==2u&&NativeUhdSurfaceDescriptor(r));});
}
bool ValidateNativeUhd(const Package& package) {
    constexpr std::string_view family = "compute.math_noise";
    constexpr std::uint32_t width = 3840u, height = 2160u;
    if (!(package.flags & 1u) || !AdvertisesNativeUhdBuffers(package.capability) ||
        !package.release_checkpoints.empty()) return false;
    const bool sampled = !package.history.empty();
    if (sampled && package.history.size() != 1u) return false;
    std::map<std::uint32_t, const ResourceDescriptor*> resources;
    std::map<std::string_view, const ParameterRecord*> params;
    for (const auto& r : package.resources)
        if (!resources.try_emplace(r.resource_id, &r).second) return false;
    const ParameterRecord* scene = nullptr;
    for (const auto& p : package.parameters) {
        if (!params.try_emplace(p.name, &p).second) return false;
        if (p.type == "film_scene_v1") {
            if (scene) return false;
            scene = &p;
        }
    }
    const auto parameter = [&](std::string_view name) -> const ParameterRecord* {
        const auto it = params.find(name);
        return it == params.end() ? nullptr : it->second;
    };
    const auto dimension = [&](std::string_view name, std::uint32_t value) {
        const auto p = parameter(name);
        return p && p->type == "uint" && p->phase == "initialization" && p->component_count == 1u &&
            p->value.size() == 4u && ReadU32(p->value.data()) == value &&
            !p->timeline_start_frame && !p->timeline_end_frame && !p->timeline_step &&
            p->timeline_interpolation == "none";
    };
    const auto time = parameter("time");
    if (!time || time->parameter_id != 1u || time->type != "uint" || time->phase != "frame" ||
        time->component_count != 1u || time->value.size() != 4u || ReadU32(time->value.data()) ||
        time->timeline_start_frame || time->timeline_end_frame || time->timeline_step ||
        time->timeline_interpolation != "none" ||
        !dimension("nw05.present.width", width) || !dimension("nw05.present.height", height) ||
        !scene || scene->name != "nw.buffer.init.6" || scene->phase != "initialization" ||
        scene->component_count != scene->value.size() / 4u || !filmwire::Valid(scene->value)) return false;
    const auto& blob = scene->value;
    if (blob.size() < 120u) return false;
    const auto shot_base = ReadU32(blob.data() + 80u), shot_count = ReadU32(blob.data() + 84u);
    if (!shot_count || shot_base + std::uint64_t(shot_count) * 84u > blob.size()) return false;
    const auto duration = ReadU32(blob.data() + shot_base + std::size_t(shot_count - 1u) * 84u + 4u);
    if (!duration || duration > 0xfffffffeu || (sampled && !dimension("nw13.film.duration_ticks", duration)))
        return false;
    const bool particles = ReadU32(blob.data() + 68u) != 0u;
    const auto layout = filmwire::Prepared(blob, sampled, true, particles);
    if (!layout.bytes || layout.bytes > kMaxBufferBytes || !layout.groups_x || layout.groups_x > 65535u ||
        !layout.refit_x || layout.refit_x > 65535u || !layout.refit_y || layout.refit_y > 65535u ||
        layout.states != (sampled ? 2u : 1u) || (particles && (!layout.particle_x || layout.particle_x > 65535u)))
        return false;
    const std::vector<std::uint32_t> ids = sampled ? std::vector<std::uint32_t>{1u,2u,3u,4u,5u,6u,7u}
                                                 : std::vector<std::uint32_t>{1u,2u,6u,7u};
    if (resources.size() != ids.size()) return false;
    for (std::size_t i = 0; i < ids.size(); ++i)
        if (package.resources[i].resource_id != ids[i]) return false;
    const auto resource = [&](std::uint32_t id, std::string_view name, std::string_view format,
                              std::string_view usage, std::uint32_t slot, std::uint64_t size) {
        const auto it = resources.find(id);
        if (it == resources.end()) return false;
        const auto& r = *it->second;
        return r.name == name && r.kind == "buffer" && r.format == format && r.usage == usage &&
            r.binding_slot == slot && !r.binding_space && r.pass_family == family && !r.flags &&
            !r.width && !r.height && !r.depth && r.array_size == 1u && r.mip_levels == 1u && r.size_bytes == size;
    };
    if (!resource(1u,"params","DXGI_FORMAT_R32G32B32A32_FLOAT","cbv",0u,sampled ? 64u : 256u) ||
        !resource(2u,"output","DXGI_FORMAT_R32_UINT","uav",0u,kNativeUhdSurface) ||
        !resource(6u,"input","DXGI_FORMAT_R32_UINT","srv",0u,blob.size()) ||
        !resource(7u,"film_prepared","DXGI_FORMAT_R32_UINT","uav",1u,layout.bytes)) return false;
    if (sampled && (!resource(3u,"film_previous","DXGI_FORMAT_R32_UINT","srv",2u,kNativeUhdSurface) ||
        !resource(4u,"film_current","DXGI_FORMAT_R32_UINT","srv",1u,kNativeUhdSurface) ||
        !resource(5u,"output","DXGI_FORMAT_R32G32B32A32_FLOAT","uav",0u,kNativeUhdSurface))) return false;
    const std::vector<RootBinding> primary{{"params","cbv",0u,0u,0u}, {"output","uav",0u,0u,1u},
        {"input","srv",0u,0u,2u}, {"film_prepared","uav",1u,0u,3u}};
    const std::vector<RootBinding> feedback{{"params","cbv",0u,0u,0u}, {"output","uav",0u,0u,1u},
        {"input","srv",0u,0u,2u}, {"film_current","srv",1u,0u,3u},
        {"film_previous","srv",2u,0u,4u}, {"film_prepared","uav",1u,0u,5u}};
    if (package.root_signatures.size() != (sampled ? 2u : 1u)) return false;
    for (std::size_t i = 0; i < package.root_signatures.size(); ++i) {
        const auto& root = package.root_signatures[i];
        const auto& wanted = i ? feedback : primary;
        if (root.root_signature_id != i + 1u || root.family != family ||
            root.convention != "compute.math_noise.v1" || root.dword_cost != (i ? 9u : 7u) ||
            root.bindings.size() != wanted.size() || root.blob != MakeRootSignatureBlob(std::string(family), wanted)) return false;
        for (std::size_t j = 0; j < wanted.size(); ++j) {
            const auto& a = root.bindings[j]; const auto& b = wanted[j];
            if (std::tie(a.name,a.usage,a.slot,a.space,a.root_parameter) !=
                std::tie(b.name,b.usage,b.slot,b.space,b.root_parameter)) return false;
        }
    }
    std::vector<std::string_view> entries = sampled ? std::vector<std::string_view>{"FilmSample","FilmFeedback","FilmPrepare","FilmRefit"}
                                                  : std::vector<std::string_view>{"CSMain","FilmPrepare","FilmRefit"};
    if (particles) entries.push_back("FilmParticles");
    if (package.shaders.size() != entries.size()) return false;
    for (std::size_t i = 0; i < entries.size(); ++i) {
        const auto& shader = package.shaders[i];
        if (shader.shader_id != i + 1u || shader.entry_point != entries[i] || shader.target != "cs_6_0" ||
            shader.family != family || shader.root_signature_id != (sampled && i == 1u ? 2u : 1u) ||
            shader.thread_group_x != 8u || shader.thread_group_y != 8u || shader.thread_group_z != 1u || shader.flags)
            return false;
    }
    if (sampled) {
        const auto& h = package.history.front();
        if (h.state_id != 1u || h.node_id.empty() || h.operator_id != "nw.feedback.scene_image" || h.state_type != kSampledSceneHistoryType ||
            h.initial_value != "rebuild-previous-sample" || h.reset_policy != "on-seek" || h.step_rate_hz != 120u ||
            h.values_per_element != 4u || h.element_count != std::uint64_t(width) * height ||
            h.current_resource_id != 2u || h.previous_resource_id != 3u || h.frames_in_flight != 2u ||
            !h.initial_state.empty() || h.flags) return false;
    }
    using Type = OperandType;
    struct Arg { Type type; std::uint64_t number; std::string_view text = {}; };
    auto match = [](const Instruction& op, std::string_view code, std::initializer_list<Arg> args) {
        if (op.opcode != code || op.operands.size() != args.size()) return false;
        std::size_t i = 0;
        for (const auto& want : args) {
            const auto& got = op.operands[i++];
            if (got.type != want.type || (want.type == Type::String ? got.string_value != want.text :
                (want.type == Type::U64 ? got.u64 : got.u32) != want.number)) return false;
        }
        return true;
    };
    std::size_t init_at = 0;
    auto init = [&](std::string_view code, std::initializer_list<Arg> args) {
        return init_at < package.initialization.size() && match(package.initialization[init_at++], code, args);
    };
    for (const auto id : ids) if (!init("init.create_resource", {{Type::ResourceRef,id}})) return false;
    for (std::uint32_t id = 1u; id <= (sampled ? 2u : 1u); ++id)
        if (!init("init.create_root_signature", {{Type::RootSignatureRef,id}})) return false;
    if (!init("init.upload_resource", {{Type::ResourceRef,1u}}) ||
        (!sampled && !init("init.upload_resource", {{Type::ResourceRef,6u}}))) return false;
    for (const auto& shader : package.shaders)
        if (!init("init.create_pipeline", {{Type::ShaderRef,shader.shader_id},{Type::RootSignatureRef,shader.root_signature_id}})) return false;
    if ((sampled && !init("init.upload_resource", {{Type::ResourceRef,6u}})) || init_at != package.initialization.size()) return false;
    std::size_t at = 0;
    auto frame = [&](std::string_view code, std::initializer_list<Arg> args) {
        return at < package.frame.size() && match(package.frame[at++], code, args);
    };
    auto constants = [&]() { return frame("frame.set_root_constants", {{Type::U32,0u},{Type::ResourceRef,1u},{Type::U32,4u}}); };
    auto table = [&](std::uint32_t slot, std::uint32_t id) {
        return frame("frame.set_descriptor_table", {{Type::U32,slot},{Type::String,0u,"cbv_srv_uav"},{Type::ResourceRef,id}});
    };
    auto barrier = [&](std::uint32_t id) { return frame("frame.barrier", {{Type::U32,4u},{Type::ResourceRef,id}}); };
    auto dispatch = [&](std::uint32_t x, std::uint32_t y, std::uint32_t z, std::uint32_t shader) {
        return frame("frame.dispatch", {{Type::U32,x},{Type::U32,y},{Type::U32,z},{Type::ShaderRef,shader}});
    };
    const auto prepare = sampled ? 3u : 2u, states = sampled ? 2u : 1u;
    if (!frame("frame.set_timeline", {{Type::U32,1u},{Type::U64,0u}}) ||
        !frame("frame.set_root_signature", {{Type::RootSignatureRef,1u}}) || !constants() || !table(1u,2u) ||
        !table(2u,6u) || !table(3u,7u) || !barrier(7u) ||
        !dispatch(layout.groups_x,1u,states,prepare) || !barrier(7u) ||
        !dispatch(layout.refit_x,layout.refit_y,states,prepare+1u) || !barrier(7u) ||
        (particles && (!dispatch(layout.particle_x,1u,states,prepare+2u) || !barrier(7u)))) return false;
    if (!sampled) return barrier(2u) && dispatch(480u,270u,1u,1u) && barrier(2u) &&
        frame("frame.present", {{Type::ResourceRef,2u}}) && at == package.frame.size();
    return frame("frame.simulation_step", {{Type::U32,480u},{Type::U32,270u},{Type::U32,1u},{Type::ShaderRef,1u},{Type::U32,1u}}) &&
        constants() && dispatch(480u,270u,1u,1u) && barrier(2u) &&
        frame("frame.copy_buffer", {{Type::ResourceRef,2u},{Type::ResourceRef,4u},{Type::U64,kNativeUhdSurface}}) &&
        frame("frame.set_root_signature", {{Type::RootSignatureRef,2u}}) && constants() &&
        table(1u,5u) && table(2u,6u) && table(3u,4u) && table(4u,3u) && table(5u,7u) &&
        dispatch(480u,270u,1u,2u) && barrier(5u) && frame("frame.present", {{Type::ResourceRef,5u}}) && at == package.frame.size();
}
#endif

// Frozen admission must see an attempted typed role even when its supplied
// parameter, resource or entry metadata is missing or contradicts another.
[[maybe_unused]] static bool DeclaresRetainedProceduralTables(const Package& package) {
    for(const auto& p:package.parameters) {
        if(p.type==kRetainedProceduralTablesTypeV12)return true;
        if(p.type!=kRetainedDrawsTypeV12||p.value.size()<128u)continue;
        const auto count=ReadU32(p.value.data()+5u*4u);
        if(count>8u||count>(p.value.size()-128u)/(12u*4u))continue;
        for(std::size_t i=0u;i<count;++i) {
            const auto* row=p.value.data()+128u+i*12u*4u;
            if(ReadU32(row+2u*4u)==6u||ReadU32(row+11u*4u))return true;
        }
    }
    for(const auto& r:package.resources)
        if(r.pass_family==kRetainedInitV12&&(r.binding_slot==23u||r.name=="procedural_geometry_tables"))
            return true;
    for(const auto& shader:package.shaders)
        if(shader.entry_point=="RetainedV12ProceduralGeometryTableCS")return true;
    for(const auto& root:package.root_signatures)
        for(const auto& binding:root.bindings)
            if(binding.name=="procedural_geometry_tables")return true;
    return false;
}

static bool DeclaresOtherRawGeometry(const Package& package) {
    const auto name = [](std::string_view value) {
        return value == "subdivision_stencils3" || value == kRasterMeshTopologyName;
    };
    return std::any_of(package.parameters.begin(), package.parameters.end(), [](const auto& p) {
               return p.type == kRasterSubdivisionStencilType || p.type == kRasterMeshTopologyType;
           }) ||
           std::any_of(package.resources.begin(), package.resources.end(), [&](const auto& r) {
               return r.pass_family == kRasterInit && name(r.name);
           }) ||
           std::any_of(package.shaders.begin(), package.shaders.end(), [](const auto& shader) {
               return shader.entry_point == "RasterSubdivideStencilsCS" || shader.entry_point == "RasterMeshTopologyCS";
           }) ||
           std::any_of(package.root_signatures.begin(), package.root_signatures.end(), [&](const auto& root) {
               return std::any_of(root.bindings.begin(), root.bindings.end(),
                                  [&](const auto& binding) { return name(binding.name); });
           });
}

bool ValidatePackage(const Package& package,
                     std::vector<Diagnostic>& diagnostics,
                     bool allow_dev) {
    if (DeclaresRetainedProceduralTables(package)) {
#if !NW_NWP_CAN_READ_RGT1
        AddDiagnostic(diagnostics,"package_retained_table_unsupported","RDL12 typed geometry requires indexed raster and GPU INIT");
        return false;
#else
        if (DeclaresOtherRawGeometry(package)) {
            AddDiagnostic(diagnostics,"package_retained_table_ownership","RDL12 typed geometry cannot share stencil or topology custody");
            return false;
        }
#endif
    }
    if ((package.flags & ~kSupportedPackageFlags) != 0u) {
        AddDiagnostic(diagnostics, "package_header_flags", "unsupported package header flags");
    }
#if NW_PACKAGE_AUDIO
    if ((package.audio_song.has_value() &&
         !ValidAudioPayload(package.audio_song->data(), package.audio_song->size())) ||
        (!package.audio_song.has_value() && (package.flags & kAudioExtensionFlag))) {
        AddDiagnostic(diagnostics, "package_audio_invalid", "invalid NWAS payload or flag",
                      std::string(kSectionAudio));
    }
#endif
    const RasterOwnership* raster = nullptr;
    const RasterOwnership* retained = nullptr;
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
    RasterOwnership raster_proof, retained_proof;
    if (HasRetainedRecords(package)) {
        if (ParseRetainedOwnership(package, retained_proof)) retained = &retained_proof;
        else AddDiagnostic(diagnostics, "package_retained_schedule",
            "no closed retained draw-table, initialization and frame ownership proof", std::string(kSectionFrame));
    }
    bool has_bunt = HasRasterRecords(package);
    if (retained) {
        has_bunt = std::any_of(package.parameters.begin(), package.parameters.end(), [](const auto& p) { return IsRasterInitializationType(p.type); }) ||
            std::any_of(package.resources.begin(), package.resources.end(), [](const auto& r) { return IsRasterFamily(r.pass_family); }) ||
            std::any_of(package.root_signatures.begin(), package.root_signatures.end(), [](const auto& r) { return IsRasterFamily(r.family); }) ||
            std::any_of(package.shaders.begin(), package.shaders.end(), [](const auto& r) { return IsRasterFamily(r.family); });
        for (std::size_t i = 0u; i < package.initialization.size(); ++i)
            if (package.initialization[i].opcode == kRasterPipeline && !retained->initialization.count(i)) has_bunt = true;
        for (std::size_t i = 0u; i < package.frame.size(); ++i) {
            const auto& op = package.frame[i].opcode;
            if (op != "frame.set_indexed_mesh" && op != "frame.set_viewport_scissor") continue;
            const auto body = retained->bodies.upper_bound(i);
            if (body == retained->bodies.begin() || std::prev(body)->second <= i) has_bunt = true;
        }
    }
    if (has_bunt) {
        if (!ParseRasterOwnership(package, raster_proof, retained)) AddDiagnostic(diagnostics, "package_raster_schedule",
            "raster package has no closed initialization, binding and ownership proof", std::string(kSectionFrame));
        else {
            if (retained) {
                raster_proof.resources.insert(retained->resources.begin(), retained->resources.end());
                raster_proof.roots.insert(retained->roots.begin(), retained->roots.end());
                raster_proof.shaders.insert(retained->shaders.begin(), retained->shaders.end());
                raster_proof.initialization.insert(retained->initialization.begin(), retained->initialization.end());
                raster_proof.bodies.insert(retained->bodies.begin(), retained->bodies.end());
                raster_proof.bindings.insert(retained->bindings.begin(), retained->bindings.end());
            }
            raster = &raster_proof;
        }
    } else raster = retained;
#else
    if (HasRasterRecords(package)) AddDiagnostic(diagnostics, "package_raster_schedule",
        "indexed raster is absent from this generated player", std::string(kSectionFrame));
    if (HasRetainedRecords(package)) AddDiagnostic(diagnostics, "package_retained_schedule",
        "retained raster is absent from this generated player", std::string(kSectionFrame));
#endif
    bool cue_film = false, extended_cue_buffers = false, native_uhd = false, dormant_film_prepared = false;
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    const auto has_opcode = [&](std::string_view code) {
        return std::any_of(package.frame.begin(), package.frame.end(),
            [&](const Instruction& op) { return op.opcode == code; });
    };
    cue_film = has_opcode("frame.select_cue");
    const bool cue_valid = cue_film && ValidateCueFilm(package, extended_cue_buffers, raster);
    const bool linked_film = (package.flags & kLinkedFilmExtensionFlag) != 0u;
    const bool needs_linked_film = ParameterSectionBytes(package.parameters) > kMaxSectionBytes ||
        (raster && std::any_of(package.parameters.begin(), package.parameters.end(),
            [](const auto& p) { return p.type == glarewire::kType; }));
    if ((linked_film && ((package.flags != 12u && package.flags != 13u) || !cue_valid ||
                         !package.history.empty() || !package.release_checkpoints.empty() || !needs_linked_film)) ||
        (cue_film && needs_linked_film && !linked_film))
        AddDiagnostic(diagnostics, "package_linked_film_extension_mismatch",
            "linked-film extension requires a complete stateless audio Common cue film and a qualifying PARM or mixed Glare feature");
    dormant_film_prepared = cue_valid && raster &&
        std::none_of(package.parameters.begin(), package.parameters.end(), [](const auto& p) { return p.type == "film_scene_v1"; }) &&
        std::none_of(package.resources.begin(), package.resources.end(), [](const auto& r) { return r.resource_id == 7u; });
    if (cue_film ? !cue_valid : has_opcode("frame.global_clock"))
        AddDiagnostic(diagnostics, "package_film_cue_schedule",
            "cue film is not an exact bounded Common scene, overlay and audio schedule",
            std::string(kSectionFrame));
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION && !NW10_COMPACT_PACKAGE && NW13_NATIVE_UHD_READER
    if (!cue_film && package.capability.limit_max_buffer_bytes > kMaxBufferBytes) {
        native_uhd = ValidateNativeUhd(package) || ValidateRetainedV12Uhd(package,retained);
        if (!native_uhd) AddDiagnostic(diagnostics, "package_native_uhd_program",
            "native UHD is not a complete bounded Common NFS1 or retained v12 program", std::string(kSectionFrame));
    }
#endif
    ValidateCapability(package.capability, package.resources,
                       package.initialization, package.frame, package.shaders,
                       package.root_signatures, diagnostics,
                       (package.flags & 1u) != 0u, extended_cue_buffers, native_uhd);
    ValidateResources(package.resources, diagnostics, extended_cue_buffers, native_uhd, raster, false);
    ValidateTransientBindingReuse(package.resources, package.frame,
                                  diagnostics, raster);
    ValidateParameters(package.parameters, diagnostics, cue_film, raster, retained);
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    bool has_scene_table=false;
    const ParameterRecord* scene_table=nullptr;
    for(const auto& p:package.parameters) if(p.type=="film_scene_v1"){
        if(!cue_film && (has_scene_table || !std::any_of(package.resources.begin(),package.resources.end(),[&](const ResourceDescriptor& r){
            return r.resource_id==6u && r.kind=="buffer" && r.usage=="srv" &&
                   r.format=="DXGI_FORMAT_R32_UINT" && r.size_bytes==p.value.size();
        }))) AddDiagnostic(diagnostics,"package_film_scene_table","film_scene_v1 requires resource 6 as a DXGI_FORMAT_R32_UINT SRV buffer matching its immutable payload",std::string(kSectionParameters));
        has_scene_table=true;
        scene_table=&p;
    }
    const auto prepared_count=std::count_if(package.resources.begin(),package.resources.end(),
        [](const ResourceDescriptor& r){return r.name=="film_prepared";});
    const auto prepared_shader_count=std::count_if(package.shaders.begin(),package.shaders.end(),
        [](const ShaderRecord& s){return s.entry_point=="FilmPrepare";});
    const bool prepared=prepared_count!=0;
    const auto refit_shader_count=std::count_if(package.shaders.begin(),package.shaders.end(),
        [](const ShaderRecord& s){return s.entry_point=="FilmRefit";});
    const bool refit=refit_shader_count!=0;
    const auto particle_shader_count=std::count_if(package.shaders.begin(),package.shaders.end(),
        [](const ShaderRecord& s){return s.entry_point=="FilmParticles";});
    const bool particles=particle_shader_count!=0;
    const bool prepared_history=!package.history.empty();
    auto prepared_layout=!cue_film && scene_table?filmwire::Prepared(scene_table->value,prepared_history,refit,particles):filmwire::PreparedLayout{};
    constexpr std::string_view ao_entries[]={"FilmSurfaceAO","FilmSurfaceAOFilter"};
    constexpr std::string_view bloom_entries[]={"FilmSurfaceMask",
        "FilmSurfaceBlurFirst","FilmSurfaceBlurX1","FilmSurfaceBlurY1","FilmSurfaceBlurX2","FilmSurfaceBlurY2",
        "FilmSurfaceBlurX3","FilmSurfaceBlurY3","FilmSurfaceComposite"};
    constexpr std::string_view dof_entries[]={"FilmSurfaceDofDepth","FilmSurfaceDofSeed","FilmSurfaceDofMedium",
        "FilmSurfaceDofQuarter","FilmSurfaceDofBlur","FilmSurfaceDofComposite"};
    const auto post_count=std::count_if(package.shaders.begin(),package.shaders.end(),
        [](const ShaderRecord& v){return v.entry_point.starts_with("FilmSurface");});
    const auto screen_count=static_cast<std::size_t>(post_count);
    std::vector<std::string_view> screen_order;
    std::uint32_t screen_w=0,screen_h=0;
    bool screen_valid=true;
    if(!cue_film && post_count){
        auto dimension=[&](std::string_view name){
            std::uint32_t value=0;unsigned count=0;
            for(const auto& p:package.parameters)if(p.name==name && p.type=="uint" && p.component_count==1 && p.value.size()==4){
                ++count;value=std::uint32_t(p.value[0])|(std::uint32_t(p.value[1])<<8)|
                    (std::uint32_t(p.value[2])<<16)|(std::uint32_t(p.value[3])<<24);
            }
            return count==1?value:0u;
        };
        screen_w=dimension("nw05.present.width");screen_h=dimension("nw05.present.height");
        bool depth_aware=false;
        auto check_order=[&](std::initializer_list<unsigned> groups,bool depth){
            std::vector<std::string_view> trial;
            auto append=[&](const auto& range){ trial.insert(trial.end(),std::begin(range),std::end(range)); };
            for(const auto item:groups){
                if(item==0u)append(ao_entries);
                else if(item==1u)append(bloom_entries);
                else append(dof_entries);
            }
            if(depth)trial.emplace_back("FilmSurfaceFinalize");
            if(trial.size()!=screen_count)return false;
            for(std::size_t j=0;j<trial.size();++j){
                if(std::count_if(package.shaders.begin(),package.shaders.end(),[&](const ShaderRecord& v){
                    return v.entry_point==trial[j] && v.shader_id==4u+j && v.root_signature_id==1u &&
                        v.thread_group_x==8u && v.thread_group_y==8u && v.thread_group_z==1u;
                })!=1)return false;
            }
            screen_order=std::move(trial);depth_aware=depth;
            return true;
        };
        screen_valid=prepared && !prepared_history && refit && !particles && scene_table &&
            screen_w>0 && screen_h>0 && screen_w<=8192 && screen_h<=8192 &&
            (check_order({0u,1u},false) || check_order({1u,0u,2u},true) ||
             check_order({0u,1u,2u},true) || check_order({0u,2u,1u},true));
        if(screen_valid){
            const auto pixels=std::uint64_t(screen_w)*screen_h;
            const auto half=std::uint64_t((screen_w+1)/2)*((screen_h+1)/2);
            const auto quarter=std::uint64_t((screen_w+3)/4)*((screen_h+3)/4);
            prepared_layout.bytes+=16*pixels+8*half+(depth_aware?32*half+40*quarter:0u);
            screen_valid=std::any_of(package.resources.begin(),package.resources.end(),[&](const ResourceDescriptor& v){
                return v.resource_id==2u && v.size_bytes==16*pixels;
            });
        }
    }
    const bool ordered_scene=scene_table && scene_table->value.size()>=8u &&
        filmwire::IsOrderedScene(ReadU32(scene_table->value.data()+4u));
    if(!cue_film && (ordered_scene || prepared || post_count ||
                    (has_scene_table && (prepared_shader_count || refit_shader_count || particle_shader_count)))){
        const auto r=std::find_if(package.resources.begin(),package.resources.end(),
            [](const ResourceDescriptor& v){return v.name=="film_prepared";});
        const auto s=std::find_if(package.shaders.begin(),package.shaders.end(),
            [](const ShaderRecord& v){return v.entry_point=="FilmPrepare";});
        const std::uint32_t shader_id=prepared_history?3u:2u;
        bool valid=screen_valid && (!ordered_scene || (refit && !post_count && !particles && !prepared_history)) &&
            prepared_count==1 && prepared_shader_count==1 && scene_table &&
            prepared_layout.bytes && prepared_layout.bytes<=kMaxBufferBytes &&
            prepared_layout.groups_x && prepared_layout.groups_x<=65535u &&
            r->resource_id==7u && r->kind=="buffer" && r->format=="DXGI_FORMAT_R32_UINT" &&
            r->pass_family=="compute.math_noise" && r->usage=="uav" && r->binding_slot==1u &&
            r->binding_space==0u && r->size_bytes==prepared_layout.bytes &&
            s->shader_id==shader_id && s->root_signature_id==1u &&
            s->thread_group_x==8u && s->thread_group_y==8u && s->thread_group_z==1u;
        if(refit){
            const auto rs=std::find_if(package.shaders.begin(),package.shaders.end(),
                [](const ShaderRecord& v){return v.entry_point=="FilmRefit";});
            valid=valid && refit_shader_count==1 && rs->shader_id==shader_id+1u &&
                rs->root_signature_id==1u && rs->thread_group_x==8u &&
                rs->thread_group_y==8u && rs->thread_group_z==1u &&
                prepared_layout.refit_x && prepared_layout.refit_x<=65535u &&
                prepared_layout.refit_y && prepared_layout.refit_y<=65535u;
        }
        if(particles){
            const auto ps=std::find_if(package.shaders.begin(),package.shaders.end(),
                [](const ShaderRecord& v){return v.entry_point=="FilmParticles";});
            valid=valid && refit && particle_shader_count==1 && ps->shader_id==shader_id+2u &&
                ps->root_signature_id==1u && ps->thread_group_x==8u &&
                ps->thread_group_y==8u && ps->thread_group_z==1u &&
                prepared_layout.particle_x && prepared_layout.particle_x<=65535u;
        }
        using Type=OperandType;
        struct Arg {Type type;std::uint64_t number;std::string_view text={};};
        auto matches=[&](std::size_t i,std::string_view code,std::initializer_list<Arg> args){
            if(i>=package.frame.size())return false;
            const auto& op=package.frame[i];
            if(op.opcode!=code || op.operands.size()!=args.size())return false;
            std::size_t j=0;
            for(const auto& want:args){
                const auto& got=op.operands[j++];
                if(got.type!=want.type ||
                   (want.type==Type::String?got.string_value!=want.text:
                    (want.type==Type::U64?got.u64:got.u32)!=want.number))return false;
            }
            return true;
        };
        std::size_t dispatches=0,preparations=0,refits=0,particle_calls=0;
        std::uint32_t root_id=0;
        bool bound=false,scene_bound=false,constants_bound=false,output_bound=false;
        for(std::size_t i=0;i<package.frame.size();++i){
            const auto& op=package.frame[i];
            if(op.opcode=="frame.set_root_signature" && op.operands.size()==1u){
                const auto next=op.operands[0].u32;
                if(next!=root_id){bound=false;scene_bound=false;constants_bound=false;output_bound=false;}
                if(!prepared_history && preparations && next!=root_id)valid=false;
                root_id=next;
            }
            if(op.opcode=="frame.set_descriptor_table" && op.operands.size()==3u){
                if(op.operands[0].u32==1u)output_bound=matches(i,"frame.set_descriptor_table",{{Type::U32,1u},{Type::String,0u,"cbv_srv_uav"},{Type::ResourceRef,2u}});
                if(op.operands[0].u32==(root_id==2u?5u:3u))
                    bound=matches(i,"frame.set_descriptor_table",{{Type::U32,root_id==2u?5u:3u},{Type::String,0u,"cbv_srv_uav"},{Type::ResourceRef,7u}});
                if(op.operands[0].u32==2u)
                    scene_bound=matches(i,"frame.set_descriptor_table",{{Type::U32,2u},{Type::String,0u,"cbv_srv_uav"},{Type::ResourceRef,6u}});
            }
            if(op.opcode=="frame.set_root_constants"){
                constants_bound=matches(i,"frame.set_root_constants",{{Type::U32,0u},{Type::ResourceRef,1u},{Type::U32,4u}});
                if(!prepared_history && preparations)valid=false;
            }
            if(op.opcode=="frame.set_timeline" && !prepared_history && preparations)valid=false;
            if(op.opcode!="frame.dispatch" && op.opcode!="frame.simulation_step")continue;
            valid=valid && bound && scene_bound && constants_bound &&
                (root_id==1u || (prepared_history && root_id==2u));
            if(post_count){
                valid=valid && output_bound;
                if(dispatches>=2){
                    const auto id=dispatches==2?1u:static_cast<unsigned>(dispatches+1);
                    unsigned span=8u;
                    if(id>=4u && id-4u<screen_order.size()){
                        const auto entry=screen_order[id-4u];
                        if(entry=="FilmSurfaceDofDepth" || entry=="FilmSurfaceDofQuarter" || entry=="FilmSurfaceDofBlur")span=32u;
                        if(entry=="FilmSurfaceDofMedium")span=16u;
                    }
                    valid=valid && matches(i,"frame.dispatch",{{Type::U32,(screen_w+span-1)/span},
                        {Type::U32,(screen_h+span-1)/span},{Type::U32,1u},{Type::ShaderRef,id}});
                    if(dispatches>2){
                        auto barrier=[&](std::size_t at,unsigned resource){return matches(at,"frame.barrier",{{Type::U32,4u},{Type::ResourceRef,resource}});};
                        valid=valid && i>=2 && ((barrier(i-2,2)&&barrier(i-1,7))||(barrier(i-2,7)&&barrier(i-1,2)));
                    }
                }
            }
            if(op.operands.size()>3 && op.operands[3].type==Type::ShaderRef && op.operands[3].u32==shader_id){
                ++preparations;
                valid=valid && dispatches==0 && i>=2 &&
                    matches(i-2,"frame.set_descriptor_table",{{Type::U32,3u},{Type::String,0u,"cbv_srv_uav"},{Type::ResourceRef,7u}}) &&
                    matches(i-1,"frame.barrier",{{Type::U32,4u},{Type::ResourceRef,7u}}) &&
                    matches(i,"frame.dispatch",{{Type::U32,prepared_layout.groups_x},{Type::U32,1u},
                                               {Type::U32,prepared_layout.states},{Type::ShaderRef,shader_id}}) &&
                    matches(i+1,"frame.barrier",{{Type::U32,4u},{Type::ResourceRef,7u}});
                if(refit)
                    valid=valid &&
                        matches(i+2,"frame.dispatch",{{Type::U32,prepared_layout.refit_x},{Type::U32,prepared_layout.refit_y},
                            {Type::U32,prepared_layout.states},{Type::ShaderRef,shader_id+1u}}) &&
                        matches(i+3,"frame.barrier",{{Type::U32,4u},{Type::ResourceRef,7u}});
                if(particles)
                    valid=valid &&
                        matches(i+4,"frame.dispatch",{{Type::U32,prepared_layout.particle_x},{Type::U32,1u},
                            {Type::U32,prepared_layout.states},{Type::ShaderRef,shader_id+2u}}) &&
                        matches(i+5,"frame.barrier",{{Type::U32,4u},{Type::ResourceRef,7u}});
            }else if(refit && op.operands.size()>3 && op.operands[3].type==Type::ShaderRef &&
                     op.operands[3].u32==shader_id+1u){
                ++refits;
                valid=valid && dispatches==1u && preparations==1u && root_id==1u;
            }else if(particles && op.operands.size()>3 && op.operands[3].type==Type::ShaderRef &&
                     op.operands[3].u32==shader_id+2u){
                ++particle_calls;
                valid=valid && dispatches==2u && preparations==1u && refits==1u && root_id==1u;
            }
            ++dispatches;
        }
        if(!valid || preparations!=1u || refits!=(refit?1u:0u) || particle_calls!=(particles?1u:0u) ||
           dispatches<2u+static_cast<unsigned>(refit)+static_cast<unsigned>(particles) ||
           (post_count && dispatches!=3u+screen_count))
            AddDiagnostic(diagnostics,"package_film_prepared_scene",
                "prepared GPU scene requires exact storage, dispatch shape and ordered UAV dependency",std::string(kSectionFrame));
    }
#endif
    ValidateRootSignatures(package.root_signatures, package.resources,
                           diagnostics, raster, dormant_film_prepared);
    ValidateShaders(package.shaders, package.root_signatures, diagnostics);
    {
        std::uint64_t decoded_total = 0u;
        bool budget_ok = true;
        std::set<std::string> unique_root_blobs;
        for (const auto& root : package.root_signatures) {
            if (!ChargeDecodedBlobBudget(root.blob, unique_root_blobs,
                                         decoded_total,
                                         kSectionRootSignatures, diagnostics)) {
                budget_ok = false;
                break;
            }
        }
        if (budget_ok) {
            std::set<std::string> unique_shader_blobs;
            for (const auto& shader : package.shaders) {
                if (!ChargeDecodedBlobBudget(
                        shader.blob, unique_shader_blobs, decoded_total,
                        kSectionShaders, diagnostics)) {
                    break;
                }
            }
        }
    }
    if ((package.flags & 1u) != 0u) {
        for (const auto& shader : package.shaders) {
            std::string reason;
            if (HasForbiddenDxilMetadataChunks(shader.blob, reason)) {
                AddDiagnostic(diagnostics, "package_shader_payload_invalid",
                              "shader " + std::to_string(shader.shader_id) +
                                  " " + reason,
                              std::string(kSectionShaders));
            }
        }
    }
    std::set<std::uint32_t> resource_ids;
    std::set<std::uint32_t> shader_ids;
    std::set<std::uint32_t> root_ids;
    std::set<std::uint32_t> parameter_ids;
    for (const auto& resource : package.resources)
        resource_ids.insert(resource.resource_id);
    for (const auto& shader : package.shaders)
        shader_ids.insert(shader.shader_id);
    for (const auto& root : package.root_signatures)
        root_ids.insert(root.root_signature_id);
    for (const auto& parameter : package.parameters)
        parameter_ids.insert(parameter.parameter_id);
    std::map<std::uint32_t, std::uint32_t> pipeline_roots;
    for (const auto& instruction : package.initialization) {
        if (instruction.opcode == "init.create_pipeline" &&
            instruction.operands.size() == 2u &&
            instruction.operands[0].type == OperandType::ShaderRef &&
            instruction.operands[1].type == OperandType::RootSignatureRef) {
            pipeline_roots[instruction.operands[0].u32] =
                instruction.operands[1].u32;
        }
        if ((instruction.opcode == "init.create_graphics_pipeline" ||
             instruction.opcode == "init.create_graphics_pipeline_state") &&
            (instruction.operands.size() == 3u || instruction.operands.size() == 6u) &&
            instruction.operands[2].type == OperandType::RootSignatureRef) {
            pipeline_roots[instruction.operands[0].u32] =
                instruction.operands[2].u32;
            pipeline_roots[instruction.operands[1].u32] =
                instruction.operands[2].u32;
        }
    }
    std::set<std::string> init_opcodes;
    std::set<std::string> frame_opcodes;
    ValidateInstructions(package.initialization, "initialization",
                         package.resources, package.root_signatures,
                         package.shaders, pipeline_roots,
                         resource_ids, shader_ids, root_ids, parameter_ids,
                         init_opcodes, diagnostics, raster, retained);
    ValidateInstructions(package.frame, "frame", package.resources,
                         package.root_signatures, package.shaders,
                         pipeline_roots,
                         resource_ids, shader_ids, root_ids, parameter_ids,
                         frame_opcodes, diagnostics, raster);
    ValidateCrossReferences(package.capability, package.initialization,
                            package.frame, package.shaders, package.parameters, diagnostics);
    if (package.dev_metadata.has_value() && (package.flags & 1u) != 0u) {
        AddDiagnostic(diagnostics, "package_release_authoring_metadata",
                      "release packages must not contain development metadata",
                      std::string(kSectionDev));
    }
    if (package.dev_metadata.has_value() && !allow_dev) {
        // DecodePackage owns the release-mode rejection; ValidatePackage
        // accepts the model only when the caller explicitly allows dev data.
        AddDiagnostic(diagnostics, "package_section_forbidden",
                      "development metadata is not allowed in a release package",
                      std::string(kSectionDev));
    }
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (!package.history.empty()) {
        std::set<std::uint32_t> state_ids;
        std::map<std::uint32_t, const HistoryRecord*> history_by_id;
        for (const auto& history : package.history) {
            if (!state_ids.insert(history.state_id).second) {
                AddDiagnostic(diagnostics, "package_history_duplicate_state_id",
                              "duplicate History state id",
                              std::string(kSectionHistory));
            }
            history_by_id[history.state_id] = &history;
            if (history.step_rate_hz != 120u) {
                AddDiagnostic(diagnostics, "package_history_step_rate",
                              "History step rate must be exactly 120 Hz",
                              std::string(kSectionHistory));
            }
            const std::string expected_state_type =
                history.operator_id == "nw.particles.system"
                    ? "nw.particles.v1"
                    : history.operator_id == "nw.feedback.image"
                          ? "nw.feedback.image.v1"
                          : history.operator_id == "nw.feedback.scene_image"
                                ? std::string(kSampledSceneHistoryType) : std::string();
            if (expected_state_type.empty()) {
                AddDiagnostic(diagnostics, "package_history_operator",
                              "History record uses an operator with no History "
                              "schema",
                              std::string(kSectionHistory));
            } else if (history.state_type != expected_state_type) {
                AddDiagnostic(diagnostics, "package_history_state_type",
                              "History state type is not bound to its operator",
                              std::string(kSectionHistory));
            }
            if (history.reset_policy != "on-loop" &&
                history.reset_policy != "on-seek" &&
                history.reset_policy != "never" &&
                history.reset_policy != "manual") {
                AddDiagnostic(diagnostics, "package_history_reset_policy",
                              "unknown History reset policy",
                              std::string(kSectionHistory));
            }
            const bool sampled = history.state_type == kSampledSceneHistoryType;
            std::uint32_t sampled_width = 0u, sampled_height = 0u, sampled_duration = 0u;
            if (sampled) {
                auto read_uint = [&](const char* name) -> std::uint32_t {
                    std::uint32_t value = 0u;
                    const auto param = std::find_if(package.parameters.begin(), package.parameters.end(),
                        [name](const ParameterRecord& entry) { return entry.name == name; });
                    if (param != package.parameters.end() && param->type == "uint" && param->value.size() == 4u)
                        value = static_cast<std::uint32_t>(param->value[0]) |
                            (static_cast<std::uint32_t>(param->value[1]) << 8u) |
                            (static_cast<std::uint32_t>(param->value[2]) << 16u) |
                            (static_cast<std::uint32_t>(param->value[3]) << 24u);
                    return value;
                };
                sampled_width = read_uint("nw05.present.width");
                sampled_height = read_uint("nw05.present.height");
                sampled_duration = read_uint("nw13.film.duration_ticks");
            }
            const bool table_scene=std::any_of(package.parameters.begin(),package.parameters.end(),[](const ParameterRecord& p){return p.type=="film_scene_v1";});
            const auto has_sampled_schedule = [&] {
                if (package.frame.size() != (table_scene?19u:17u)+(prepared?5u:0u)+(refit?2u:0u)+(particles?2u:0u) ||
                    package.parameters.empty() || (prepared && !table_scene)) return false;
                // Keep in sync with nwp_package.sampled_scene_frame, including
                // the one preparation pass before either sample consumes it.
                using Type = OperandType;
                struct Arg { Type type; std::uint64_t number; std::string_view text = {}; };
                std::size_t index=0;
                auto op = [&](std::string_view opcode,std::initializer_list<Arg> expected) {
                    if(index>=package.frame.size())return false;
                    const auto& instruction = package.frame[index++];
                    if (instruction.opcode != opcode || instruction.operands.size() != expected.size()) return false;
                    std::size_t i = 0;
                    for (const auto& want : expected) {
                        const auto& actual = instruction.operands[i++];
                        if (actual.type != want.type) return false;
                        if (want.type == Type::String ? actual.string_value != want.text :
                            (want.type == Type::U64 ? actual.u64 : actual.u32) != want.number) return false;
                    }
                    return true;
                };
                auto table = [&](std::uint32_t root, std::uint32_t resource) {
                    return op("frame.set_descriptor_table",
                              {{Type::U32, root}, {Type::String, 0u, "cbv_srv_uav"}, {Type::ResourceRef, resource}});
                };
                auto constants = [&]() {
                    return op("frame.set_root_constants", {{Type::U32, 0u}, {Type::ResourceRef, 1u}, {Type::U32, 4u}});
                };
                auto barrier = [&](std::uint32_t resource) {
                    return op("frame.barrier", {{Type::U32, 4u}, {Type::ResourceRef, resource}});
                };
                const Arg x{Type::U32, (sampled_width + 7u)/8u}, y{Type::U32, (sampled_height + 7u)/8u};
                const Arg z{Type::U32, 1u}, sample{Type::ShaderRef, 1u}, feedback{Type::ShaderRef, 2u};
                return op("frame.set_timeline", {{Type::U32, package.parameters.front().parameter_id}, {Type::U64, 0u}}) &&
                       op("frame.set_root_signature", {{Type::RootSignatureRef, 1u}}) && constants() && table(1u, 2u) &&
                       (!table_scene || table(2u,6u)) &&
                       (!prepared || (table(3u,7u) && barrier(7u) &&
                           op("frame.dispatch",{{Type::U32,prepared_layout.groups_x}, {Type::U32,1u},
                                                {Type::U32,2u},{Type::ShaderRef,3u}}) && barrier(7u) &&
                           (!refit || (op("frame.dispatch",{{Type::U32,prepared_layout.refit_x},
                               {Type::U32,prepared_layout.refit_y},{Type::U32,2u},{Type::ShaderRef,4u}}) && barrier(7u))) &&
                           (!particles || (op("frame.dispatch",{{Type::U32,prepared_layout.particle_x},
                               {Type::U32,1u},{Type::U32,2u},{Type::ShaderRef,5u}}) && barrier(7u))))) &&
                       op("frame.simulation_step", {x, y, z, sample, {Type::U32, history.state_id}}) && constants() &&
                       op("frame.dispatch", {x, y, z, sample}) && barrier(2u) &&
                       op("frame.copy_buffer", {{Type::ResourceRef, 2u}, {Type::ResourceRef, 4u},
                            {Type::U64, static_cast<std::uint64_t>(sampled_width) * sampled_height * 16u}}) &&
                       op("frame.set_root_signature", {{Type::RootSignatureRef, 2u}}) && constants() &&
                       table(1u, 5u) && table(2u, table_scene?6u:3u) && table(3u, 4u) &&
                       (!table_scene || table(4u,3u)) && (!prepared || table(5u,7u)) &&
                       op("frame.dispatch", {x, y, z, feedback}) && barrier(5u) &&
                       op("frame.present", {{Type::ResourceRef, 5u}}) && index==package.frame.size();
            };
            auto sampled_element_limit = table_scene ? kMaxBufferBytes / 16u : 1920ull * 1080u;
#if !NW10_COMPACT_PACKAGE && NW13_NATIVE_UHD_READER
            if (native_uhd) sampled_element_limit = kNativeUhdSurface / 16u;
#endif
            if (sampled && (package.history.size() != 1u ||
                !sampled_width || sampled_width > (table_scene?kMaxTexture2dDimension:1920u) || !sampled_height || sampled_height > (table_scene?kMaxTexture2dDimension:1080u) ||
                !sampled_duration || sampled_duration > (table_scene?0xfffffffeu:48'000u * 3'600u) ||
                package.parameters.empty() || package.parameters.front().name != "time" ||
                package.parameters.front().type != "uint" ||
                !package.release_checkpoints.empty() || !history.initial_state.empty() ||
                history.initial_value != "rebuild-previous-sample" ||
                history.reset_policy != "on-seek" || history.flags != 0u ||
                history.values_per_element != 4u || history.element_count > sampled_element_limit ||
                history.element_count != static_cast<std::uint64_t>(sampled_width) * sampled_height ||
                history.current_resource_id != 2u || history.previous_resource_id != 3u || !has_sampled_schedule())) {
                AddDiagnostic(diagnostics, "package_history_sampled_schedule",
                              "sampled scene History has an invalid bounded predecessor contract",
                              std::string(kSectionHistory));
            }
            if (history.values_per_element == 0u ||
                history.element_count == 0u ||
                (!sampled && history.initial_state.size() !=
                    static_cast<std::size_t>(history.values_per_element) *
                        static_cast<std::size_t>(history.element_count) *
                        sizeof(float))) {
                AddDiagnostic(diagnostics, "package_history_initial_state",
                              "History initial-state bytes do not match the "
                              "declared layout",
                              std::string(kSectionHistory));
            }
            if (history.current_resource_id == history.previous_resource_id) {
                AddDiagnostic(diagnostics, "package_history_ping_pong_alias",
                              "History current/previous resources must differ",
                              std::string(kSectionHistory));
            }
            if (resource_ids.count(history.current_resource_id) == 0u ||
                resource_ids.count(history.previous_resource_id) == 0u) {
                AddDiagnostic(diagnostics, "package_history_resource",
                              "History state references an unknown resource",
                              std::string(kSectionHistory));
            }
            for (const std::uint32_t resource_id :
                 {history.current_resource_id, history.previous_resource_id}) {
                const auto resource =
                    std::find_if(package.resources.begin(),
                                 package.resources.end(),
                                 [resource_id](const ResourceDescriptor& item) {
                                     return item.resource_id == resource_id;
                                 });
                if (resource != package.resources.end() &&
                    (resource->kind != "buffer" ||
                     resource->format != "DXGI_FORMAT_R32_UINT" ||
                     (sampled && resource->usage != (resource_id == history.current_resource_id ? "uav" : "srv")) ||
                     resource->size_bytes !=
                         static_cast<std::uint64_t>(history.values_per_element) *
                             history.element_count * sizeof(float))) {
                    AddDiagnostic(diagnostics,
                                  "package_history_state_layout",
                                  "History state resource must be an exact raw "
                                  "R32_UINT buffer",
                                  std::string(kSectionHistory));
                }
            }
        }
        for (const auto& instruction : package.initialization) {
            if (instruction.opcode != "init.upload_history_state" ||
                instruction.operands.size() != 2u ||
                instruction.operands[0].type != OperandType::ResourceRef ||
                instruction.operands[1].type != OperandType::U32) {
                continue;
            }
            const auto target = history_by_id.find(instruction.operands[1].u32);
            if (target == history_by_id.end() || target->second->state_type == kSampledSceneHistoryType) {
                AddDiagnostic(diagnostics,
                              "package_history_initial_upload",
                              "init.upload_history_state references an unknown "
                              "History state id",
                              std::string(kSectionInitialization));
            }
        }
        for (const auto& instruction : package.frame) {
            if (instruction.opcode != "frame.simulation_step" ||
                instruction.operands.size() != 5u ||
                instruction.operands[4].type != OperandType::U32) {
                continue;
            }
            if (history_by_id.count(instruction.operands[4].u32) == 0u) {
                AddDiagnostic(diagnostics,
                              "package_history_dispatch",
                              "frame.simulation_step references an unknown "
                              "History state id",
                              std::string(kSectionFrame));
            }
        }
    }
    for (const auto& checkpoint : package.release_checkpoints) {
        if (checkpoint.capability_profile_id != package.capability.profile_id ||
            checkpoint.capability_requirements_digest !=
                package.capability.requirements_digest) {
            AddDiagnostic(diagnostics, "package_checkpoint_capability",
                          "packaged checkpoint capability identity does not match",
                          std::string(kSectionCheckpoints));
        }
    }
#endif  // !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    return diagnostics.empty();
}

namespace {

#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
std::vector<std::uint8_t> EncodeHistory(
    const std::vector<HistoryRecord>& records) {
    Writer writer;
    writer.U16(kHistoryRecordVersion);
    writer.U16(0);
    writer.U32(static_cast<std::uint32_t>(records.size()));
    for (const auto& record : records) {
        writer.U32(record.state_id);
        writer.String(record.node_id);
        writer.String(record.operator_id);
        writer.String(record.state_type);
        writer.String(record.initial_value);
        writer.String(record.reset_policy);
        writer.U32(record.step_rate_hz);
        writer.String(record.state_layout_hash);
        writer.U32(record.values_per_element);
        writer.U64(record.element_count);
        writer.U32(record.current_resource_id);
        writer.U32(record.previous_resource_id);
        writer.U32(record.frames_in_flight);
        writer.Blob(record.initial_state);
        writer.U32(record.flags);
    }
    return writer.bytes;
}

std::vector<std::uint8_t> EncodeCheckpoints(
    const std::vector<ReleaseCheckpointRecord>& records) {
    Writer writer;
    writer.U16(kVersionMinorStateful);
    writer.U16(0);
    writer.U32(static_cast<std::uint32_t>(records.size()));
    for (const auto& record : records) {
        writer.U32(record.checkpoint_id);
        writer.String(record.label);
        writer.U64(record.tick);
        writer.U64(record.simulation_tick);
        writer.String(record.semantic_digest);
        writer.String(record.state_layout_hash);
        writer.String(record.capability_profile_id);
        writer.String(record.capability_requirements_digest);
        writer.U32(record.state_count);
        writer.U32(record.flags);
        writer.Blob(record.payload);
    }
    return writer.bytes;
}

bool DecodeHistory(const std::uint8_t* data, std::size_t size,
                   std::vector<HistoryRecord>& records,
                   std::vector<Diagnostic>& diagnostics) {
    Reader reader{data, size, 0, &diagnostics, std::string(kSectionHistory),
                  0, false};
    std::uint16_t version = 0;
    std::uint16_t flags = 0;
    std::uint32_t count = 0;
    if (!reader.U16(version) || !reader.U16(flags) || !reader.U32(count)) {
        return false;
    }
    if ((version != 1u && version != kHistoryRecordVersion) || flags != 0u ||
        count > kMaxRecordCount) {
        AddDiagnostic(diagnostics, "package_unknown_section_version",
                      "HIST section header is invalid",
                      std::string(kSectionHistory), 0, true);
        return false;
    }
    records.clear();
    records.reserve(count);
    for (std::uint32_t i = 0; i < count; ++i) {
        HistoryRecord record;
        if (!reader.U32(record.state_id) ||
            !reader.String(record.node_id) ||
            !reader.String(record.operator_id) ||
            !reader.String(record.state_type) ||
            !reader.String(record.initial_value) ||
            !reader.String(record.reset_policy) ||
            !reader.U32(record.step_rate_hz) ||
            !reader.String(record.state_layout_hash) ||
            !reader.U32(record.values_per_element) ||
            !reader.U64(record.element_count) ||
            !reader.U32(record.current_resource_id) ||
            !reader.U32(record.previous_resource_id) ||
            !reader.U32(record.frames_in_flight) ||
            (version >= kHistoryRecordVersion &&
             !reader.Blob(record.initial_state, kMaxBlobBytes)) ||
            !reader.U32(record.flags)) {
            return false;
        }
        records.push_back(std::move(record));
    }
    return reader.Remaining() == 0u;
}

bool DecodeCheckpoints(const std::uint8_t* data, std::size_t size,
                       std::vector<ReleaseCheckpointRecord>& records,
                       std::vector<Diagnostic>& diagnostics) {
    Reader reader{data, size, 0, &diagnostics,
                  std::string(kSectionCheckpoints), 0, false};
    std::uint16_t version = 0;
    std::uint16_t flags = 0;
    std::uint32_t count = 0;
    if (!reader.U16(version) || !reader.U16(flags) || !reader.U32(count)) {
        return false;
    }
    if (version != kVersionMinorStateful || flags != 0u ||
        count > kMaxRecordCount) {
        AddDiagnostic(diagnostics, "package_unknown_section_version",
                      "CKPT section header is invalid",
                      std::string(kSectionCheckpoints), 0, true);
        return false;
    }
    records.clear();
    records.reserve(count);
    for (std::uint32_t i = 0; i < count; ++i) {
        ReleaseCheckpointRecord record;
        if (!reader.U32(record.checkpoint_id) ||
            !reader.String(record.label) ||
            !reader.U64(record.tick) ||
            !reader.U64(record.simulation_tick) ||
            !reader.String(record.semantic_digest) ||
            !reader.String(record.state_layout_hash) ||
            !reader.String(record.capability_profile_id) ||
            !reader.String(record.capability_requirements_digest) ||
            !reader.U32(record.state_count) ||
            !reader.U32(record.flags) ||
            !reader.Blob(record.payload, kMaxBlobBytes)) {
            return false;
        }
        records.push_back(std::move(record));
    }
    return reader.Remaining() == 0u;
}
#endif  // !NW05_FROZEN_EMBEDDED_SPECIALIZATION

} // namespace

std::vector<std::uint8_t> EncodePackage(
    const Package& package, std::vector<Diagnostic>& diagnostics) {
    if (package.capability.profile_fingerprint.empty()) {
        Package copy = package;
        copy.capability.profile_fingerprint =
            ComputeProfileFingerprint(copy.capability);
        return EncodePackage(copy, diagnostics);
    }
    if (!ValidatePackage(package, diagnostics, true)) {
        return {};
    }
    std::map<std::string, std::vector<std::uint8_t>> sections;
    sections[std::string(kSectionCapability)] = EncodeCapability(package.capability);
    sections[std::string(kSectionResources)] = EncodeResources(package.resources);
    sections[std::string(kSectionInitialization)] =
        EncodeInstructions(package.initialization);
    sections[std::string(kSectionFrame)] = EncodeInstructions(package.frame);
    sections[std::string(kSectionParameters)] = EncodeParameters(package.parameters);
    sections[std::string(kSectionRootSignatures)] =
        EncodeRootSignatures(package.root_signatures);
    sections[std::string(kSectionShaders)] = EncodeShaders(package.shaders);
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    const bool stateful =
        !package.history.empty() || !package.release_checkpoints.empty();
    if (!package.history.empty()) {
        sections[std::string(kSectionHistory)] =
            EncodeHistory(package.history);
    }
    if (!package.release_checkpoints.empty()) {
        sections[std::string(kSectionCheckpoints)] =
            EncodeCheckpoints(package.release_checkpoints);
    }
#endif
#if NW_PACKAGE_AUDIO
    if (package.audio_song.has_value())
        sections[std::string(kSectionAudio)] = *package.audio_song;
#endif
    if (package.dev_metadata.has_value()) {
        sections[std::string(kSectionDev)] = *package.dev_metadata;
    }
    std::map<std::string, std::uint32_t> record_counts;
    record_counts[std::string(kSectionCapability)] = 1u;
    record_counts[std::string(kSectionResources)] =
        static_cast<std::uint32_t>(package.resources.size());
    record_counts[std::string(kSectionInitialization)] =
        static_cast<std::uint32_t>(package.initialization.size());
    record_counts[std::string(kSectionFrame)] =
        static_cast<std::uint32_t>(package.frame.size());
    record_counts[std::string(kSectionParameters)] =
        static_cast<std::uint32_t>(package.parameters.size());
    record_counts[std::string(kSectionRootSignatures)] =
        static_cast<std::uint32_t>(package.root_signatures.size());
    record_counts[std::string(kSectionShaders)] =
        static_cast<std::uint32_t>(package.shaders.size());
    if (package.dev_metadata.has_value()) {
        record_counts[std::string(kSectionDev)] = 0u;
    }
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (!package.history.empty()) {
        record_counts[std::string(kSectionHistory)] =
            static_cast<std::uint32_t>(package.history.size());
    }
    if (!package.release_checkpoints.empty()) {
        record_counts[std::string(kSectionCheckpoints)] =
            static_cast<std::uint32_t>(package.release_checkpoints.size());
    }
#endif
#if NW_PACKAGE_AUDIO
    if (package.audio_song.has_value()) record_counts[std::string(kSectionAudio)] = 1u;
#endif
    for (const auto& [name, payload] : sections) {
        if (name != std::string(kSectionDev) && payload.empty()) {
            AddDiagnostic(diagnostics, "package_decode_limit",
                          "section '" + name +
                              "' exceeds the v1 writer limits");
            return {};
        }
        if (payload.size() > SectionByteLimit(name, (package.flags & kLinkedFilmExtensionFlag)
                                                   ? kVersionMinorLinkedFilm : kVersionMinor)) {
            AddDiagnostic(diagnostics, "package_decode_limit",
                          "section '" + name +
                              "' exceeds the v1 section size limit");
            return {};
        }
    }
    for (const auto& [name, count] : record_counts) {
        if (count > kMaxRecordCount) {
            AddDiagnostic(diagnostics, "package_decode_limit",
                          "section '" + name +
                              "' exceeds the v1 record count limit");
            return {};
        }
    }
    const std::uint64_t directory_end =
        kHeaderSize + static_cast<std::uint64_t>(kSectionEntrySize) *
                          sections.size();
    std::uint64_t cursor = directory_end;
    std::vector<std::tuple<std::string, std::uint64_t, std::uint64_t>> entries;
    for (const auto& [name, payload] : sections) {
        entries.emplace_back(name, cursor, payload.size());
        cursor += payload.size();
    }
    const std::uint64_t checksum_offset = cursor;
    const std::uint64_t total_size = cursor + kChecksumSize;
    if (total_size > kMaxPackageBytes) {
        AddDiagnostic(diagnostics, "package_decode_limit",
                      "package size exceeds the configured limit");
        return {};
    }
    Writer writer;
    writer.bytes.insert(writer.bytes.end(), kMagic.begin(), kMagic.end());
    writer.U16(kVersionMajor);
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
#if NW_PACKAGE_AUDIO
    const bool audio = package.audio_song.has_value();
#else
    constexpr bool audio = false;
#endif
    writer.U16((package.flags & kLinkedFilmExtensionFlag) ? kVersionMinorLinkedFilm :
               (audio ? kVersionMinorAudio : (stateful ? kVersionMinorStateful : kVersionMinor)));
    writer.U32(kHeaderSize);
    writer.U32(package.flags | (stateful ? kStatefulExtensionFlag : 0u) |
               (audio ? kAudioExtensionFlag : 0u));
#else
    writer.U16(kVersionMinor);
    writer.U32(kHeaderSize);
    writer.U32(package.flags);
#endif
    writer.U32(0);
    writer.U64(kHeaderSize);
    writer.U64(total_size);
    writer.U32(static_cast<std::uint32_t>(sections.size()));
    writer.U32(kSectionEntrySize);
    writer.U64(checksum_offset);
    writer.U64(0);
    for (const auto& [name, offset, size] : entries) {
        writer.bytes.insert(writer.bytes.end(), name.begin(), name.end());
        writer.U32(0);
        writer.U32(record_counts.at(name));
        writer.U64(offset);
        writer.U64(size);
        writer.U32(0);
    }
    for (const auto& entry : entries) {
        const auto& payload = sections.at(std::get<0>(entry));
        writer.bytes.insert(writer.bytes.end(), payload.begin(), payload.end());
    }
    const std::string checksum = Sha256Hex(writer.bytes);
    for (std::size_t i = 0; i < checksum.size(); i += 2u) {
        const std::string byte = checksum.substr(i, 2);
        writer.U8(static_cast<std::uint8_t>(std::stoul(byte, nullptr, 16)));
    }
    return writer.bytes;
}

#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
#define NW_NWP_DECODE_DIAGNOSTIC(...) ((void)0)
#else
#define NW_NWP_DECODE_DIAGNOSTIC(...) AddDiagnostic(__VA_ARGS__)
#endif

#if defined(NW_PACKAGE_FRAME_RESOLVE_TOOLS) && NW_PACKAGE_FRAME_RESOLVE_TOOLS && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
enum class NativeReadPurpose { Ordinary, ValidateNeutralResolveDevelopment };

static bool DecodePackageImpl(const std::uint8_t* data, std::size_t size_bytes,
                              Package& package, std::vector<Diagnostic>& diagnostics,
                              bool allow_dev, std::size_t max_total_bytes,
                              std::size_t max_section_bytes, bool verify_integrity,
                              NativeReadPurpose purpose) {
    const bool neutral = purpose == NativeReadPurpose::ValidateNeutralResolveDevelopment;
#else
bool DecodePackage(const std::uint8_t* data, std::size_t size_bytes,
                   Package& package, std::vector<Diagnostic>& diagnostics,
                   bool allow_dev, std::size_t max_total_bytes,
                   std::size_t max_section_bytes, bool verify_integrity) {
#endif
    package = Package{};
    if (size_bytes < kHeaderSize + kChecksumSize) {
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_truncated",
                      "package is smaller than header and checksum");
        return false;
    }
    if (size_bytes > max_total_bytes) {
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_decode_limit",
                      "package exceeds configured size limit");
        return false;
    }
    if (std::memcmp(data, kMagic.data(), kMagic.size()) != 0) {
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_header_magic", "bad package magic", {},
                      0, true);
        return false;
    }
    const std::uint16_t major = ReadU16(data + 8);
    const std::uint16_t minor = ReadU16(data + 10);
    const std::uint32_t header_size = ReadU32(data + 12);
    const std::uint32_t flags = ReadU32(data + 16);
    const std::uint32_t reserved = ReadU32(data + 20);
    const std::uint64_t directory_offset = ReadU64(data + 24);
    const std::uint64_t total_size = ReadU64(data + 32);
    const std::uint32_t section_count = ReadU32(data + 40);
    const std::uint32_t entry_size = ReadU32(data + 44);
    const std::uint64_t checksum_offset = ReadU64(data + 48);
    const std::uint64_t reserved2 = ReadU64(data + 56);
#if defined(NW_PACKAGE_FRAME_RESOLVE_TOOLS) && NW_PACKAGE_FRAME_RESOLVE_TOOLS && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (neutral && (major != kVersionMajor || minor != kVersionMinor || flags != 0u)) {
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_frame_color_resolve",
            "neutral verification requires unextended NWP 1.0 development bytes", {}, 10, true);
        return false;
    }
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (major != kVersionMajor ||
        (minor != kVersionMinor && minor != kVersionMinorStateful
#if NW_PACKAGE_AUDIO
         && minor != kVersionMinorAudio && minor != kVersionMinorLinkedFilm
#endif
        )) {
#else
    if (major != kVersionMajor || minor != kVersionMinor) {
#endif
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_version_unknown",
                      "unknown .nwp version", {}, 8, true);
        return false;
    }
    if ((flags & ~kSupportedPackageFlags) != 0u) {
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_header_flags",
                                "unsupported package header flags", {}, 16, true);
        return false;
    }
    const bool linked_film = (flags & kLinkedFilmExtensionFlag) != 0u;
    if (linked_film != (minor == kVersionMinorLinkedFilm) ||
        (linked_film && flags != 12u && flags != 13u)) {
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_linked_film_extension_mismatch",
            "linked-film version/flags mismatch", {}, 10, true);
        return false;
    }
    if (header_size != kHeaderSize) {
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_header_size",
                      "header_size is not 64", {}, 12, true);
        return false;
    }
    if (reserved != 0u || reserved2 != 0u) {
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_header_reserved",
                      "reserved header fields must be zero", {}, 16, true);
        return false;
    }
    if (directory_offset != kHeaderSize) {
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_directory_offset",
                      "section directory offset is not 64", {}, 24, true);
        return false;
    }
    if (total_size != size_bytes) {
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_size_mismatch",
                      "header total_size does not match actual size", {}, 32,
                      true);
        return false;
    }
    if (entry_size != kSectionEntrySize) {
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_directory_entry_size",
                      "section directory entry size is not 32", {}, 44, true);
        return false;
    }
    if (section_count == 0u || section_count > kMaxSectionCount) {
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_section_count",
                      "section count is out of range", {}, 40, true);
        return false;
    }
    const std::uint64_t directory_end =
        kHeaderSize + static_cast<std::uint64_t>(section_count) * kSectionEntrySize;
    if (directory_end > size_bytes - kChecksumSize) {
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_truncated",
                      "section directory exceeds package bounds");
        return false;
    }
    if (checksum_offset != size_bytes - kChecksumSize) {
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_checksum_offset",
                      "checksum offset is not total_size - 32", {}, 48, true);
        return false;
    }
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (verify_integrity) {
        const std::string expected = Sha256Hex(data, checksum_offset);
        const std::string actual = Hex(data + checksum_offset, kChecksumSize);
        if (expected != actual) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_checksum_mismatch",
                          "package integrity checksum does not match",
                          {}, checksum_offset, true);
            return false;
        }
    }
#else
    (void)verify_integrity;
#endif
    struct Entry {
        std::string name;
        std::uint64_t offset;
        std::uint64_t size;
        std::uint64_t entry_offset;
        std::uint32_t record_count;
    };
    std::vector<Entry> entries;
    std::set<std::string> names;
    std::string previous_section_name;
    for (std::uint32_t index = 0; index < section_count; ++index) {
        const std::uint64_t entry_offset =
            kHeaderSize + static_cast<std::uint64_t>(index) * kSectionEntrySize;
        const std::uint8_t* raw = data + entry_offset;
        const std::string name(reinterpret_cast<const char*>(raw), 4);
        const std::uint32_t entry_flags = ReadU32(raw + 4);
        const std::uint32_t record_count = ReadU32(raw + 8);
        const std::uint64_t offset = ReadU64(raw + 12);
        const std::uint64_t section_size = ReadU64(raw + 20);
        const std::uint32_t entry_reserved = ReadU32(raw + 28);
        if (name != std::string(kSectionCapability) &&
            name != std::string(kSectionResources) &&
            name != std::string(kSectionInitialization) &&
            name != std::string(kSectionFrame) &&
            name != std::string(kSectionParameters) &&
            name != std::string(kSectionShaders) &&
            name != std::string(kSectionRootSignatures) &&
            name != std::string(kSectionDev)
#if NW_PACKAGE_AUDIO
            && name != std::string(kSectionAudio)
#endif
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
            && name != std::string(kSectionHistory) &&
            name != std::string(kSectionCheckpoints)
#endif
        ) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_section_unknown",
                          "unknown section '" + name + "'", name, entry_offset,
                          true);
            return false;
        }
        if (name == std::string(kSectionDev) && !allow_dev) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_section_forbidden",
                          "development metadata section is not allowed in release",
                          name, entry_offset, true);
            return false;
        }
        if (!names.insert(name).second) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_section_duplicate",
                          "duplicate section '" + name + "'", name,
                          entry_offset, true);
            return false;
        }
        if (!previous_section_name.empty() &&
            name <= previous_section_name) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_section_order",
                          "section directory is not in canonical ascending order",
                          name, entry_offset, true);
            return false;
        }
        previous_section_name = name;
        if (entry_flags != 0u || entry_reserved != 0u) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_section_flags",
                          "section flags/reserved bits are unsupported", name,
                          entry_offset, true);
            return false;
        }
        if (section_size > (std::min)(max_section_bytes, SectionByteLimit(name, minor))) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_decode_limit",
                          "section size exceeds configured limit", name,
                          entry_offset, true);
            return false;
        }
        if (offset < directory_end || offset > checksum_offset ||
            section_size > checksum_offset - offset) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_section_range",
                          "section range is outside the payload region", name,
                          entry_offset, true);
            return false;
        }
        entries.push_back(Entry{name, offset, section_size, entry_offset,
                                record_count});
    }
    const std::vector<std::string> required = {
        std::string(kSectionCapability), std::string(kSectionResources),
        std::string(kSectionInitialization), std::string(kSectionFrame),
        std::string(kSectionParameters),
        std::string(kSectionRootSignatures), std::string(kSectionShaders)};
    for (const auto& name : required) {
        if (names.count(name) == 0u) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_section_missing",
                          "missing required section '" + name + "'");
            return false;
        }
    }
#if defined(NW_PACKAGE_FRAME_RESOLVE_TOOLS) && NW_PACKAGE_FRAME_RESOLVE_TOOLS && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (neutral) {
        constexpr std::pair<std::string_view, std::uint32_t> inventory[]{
            {kSectionCapability, 1u}, {kSectionResources, frame_color_resolve::kResourceRecords},
            {kSectionInitialization, frame_color_resolve::kInitRecords},
            {kSectionFrame, frame_color_resolve::kFrameRecords},
            {kSectionParameters, frame_color_resolve::kParameterRecords},
            {kSectionRootSignatures, frame_color_resolve::kRootRecords},
            {kSectionShaders, frame_color_resolve::kShaderRecords},
        };
        if (entries.size() != std::size(inventory) ||
            !std::all_of(entries.begin(), entries.end(), [&](const Entry& entry) {
                return std::any_of(std::begin(inventory), std::end(inventory), [&](const auto& wanted) {
                    return wanted.first == entry.name && wanted.second == entry.record_count;
                });
            })) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_frame_color_resolve",
                "neutral directory must declare the exact direct development record inventory");
            return false;
        }
    }
#endif
    // Canonical v1 payloads are packed contiguously in directory order.  A
    // checksum-correct package with inserted padding before a section must not
    // be accepted and then re-written differently on round-trip.
    std::uint64_t previous_end = directory_end;
    for (const auto& entry : entries) {
        if (entry.offset < previous_end) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_section_overlap",
                          "section '" + entry.name + "' overlaps another", entry.name,
                          entry.entry_offset, true);
            return false;
        }
        if (entry.offset > previous_end) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_section_gap",
                          "section '" + entry.name +
                              "' is not contiguous with the previous payload",
                          entry.name, entry.entry_offset, true);
            return false;
        }
        previous_end = entry.offset + entry.size;
    }
    if (previous_end != checksum_offset) {
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_section_gap",
                      "section payloads do not end at the checksum");
        return false;
    }
    std::map<std::string, const std::uint8_t*> payloads;
    std::map<std::string, std::size_t> payload_sizes;
    for (const auto& entry : entries) {
        payloads[entry.name] = data + entry.offset;
        payload_sizes[entry.name] = static_cast<std::size_t>(entry.size);
    }
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    // Decode CAP.
    {
        Reader reader{payloads[std::string(kSectionCapability)],
                      payload_sizes[std::string(kSectionCapability)], 0, &diagnostics,
                      std::string(kSectionCapability)};
        std::uint16_t version = 0;
        std::uint32_t count = 0;
        if (!reader.U16(version)) return false;
        if (version != 1u) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_unknown_section_version",
                          "CAP section version is not supported",
                          std::string(kSectionCapability));
            return false;
        }
        std::uint16_t section_flags = 0;
        if (!reader.U16(section_flags)) return false;
        if (section_flags != 0u) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_capability_flags",
                          "CAP section flags must be zero in v1",
                          std::string(kSectionCapability));
            return false;
        }
        if (!reader.U32(count)) return false;
        if (count > kMaxFieldCount) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_decode_limit",
                          "CAP field count exceeds limit",
                          std::string(kSectionCapability));
            return false;
        }
        const auto fields = CapabilityFields();
        std::set<std::string> seen_fields;
        for (std::uint32_t i = 0; i < count; ++i) {
            std::string name;
            std::uint8_t type_code = 0;
            if (!reader.String(name) || !reader.U8(type_code)) return false;
            auto found = fields.find(name);
            if (found == fields.end()) {
                NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_capability_unknown_field",
                              "unknown CAP field '" + name + "'",
                              std::string(kSectionCapability));
                return false;
            }
            if (static_cast<FieldType>(type_code) != found->second) {
                NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_capability_field_type",
                              "CAP field type mismatch for '" + name + "'",
                              std::string(kSectionCapability));
                return false;
            }
            if (!seen_fields.insert(name).second) {
                NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_capability_duplicate_field",
                              "duplicate CAP field '" + name + "'",
                              std::string(kSectionCapability));
                return false;
            }
            auto& cap = package.capability;
            if (name == "profile_id") {
                if (!reader.String(cap.profile_id)) return false;
            } else if (name == "requirements_digest") {
                if (!reader.String(cap.requirements_digest)) return false;
            } else if (name == "optional_profile_id") {
                if (!reader.String(cap.optional_profile_id)) return false;
            } else if (name == "optional_requirements_digest") {
                if (!reader.String(cap.optional_requirements_digest)) return false;
            } else if (name == "optional_profile_separate_artifact") {
                if (!reader.Bool(cap.optional_profile_separate_artifact)) return false;
            } else if (name == "feature_level") {
                if (!reader.U32(cap.feature_level)) return false;
            } else if (name == "shader_model") {
                if (!reader.U32(cap.shader_model)) return false;
            } else if (name == "shader_model_text") {
                if (!reader.String(cap.shader_model_text)) return false;
            } else if (name == "resource_binding_tier") {
                if (!reader.U32(cap.resource_binding_tier)) return false;
            } else if (name == "resource_heap_tier") {
                if (!reader.U32(cap.resource_heap_tier)) return false;
            } else if (name == "direct_queue_count") {
                if (!reader.U32(cap.direct_queue_count)) return false;
            } else if (name == "max_cbv_srv_uav_descriptors_per_frame") {
                if (!reader.U32(cap.max_cbv_srv_uav_descriptors_per_frame)) return false;
            } else if (name == "max_sampler_descriptors_per_frame") {
                if (!reader.U32(cap.max_sampler_descriptors_per_frame)) return false;
            } else if (name == "max_root_signature_dword_cost") {
                if (!reader.U32(cap.max_root_signature_dword_cost)) return false;
            } else if (name == "min_windows_build") {
                if (!reader.U32(cap.min_windows_build)) return false;
            } else if (name == "required_dxgi_formats") {
                if (!reader.StringList(cap.required_dxgi_formats)) return false;
            } else if (name == "limit_max_texture_2d_dimension") {
                if (!reader.U32(cap.limit_max_texture_2d_dimension)) return false;
            } else if (name == "limit_max_compute_threads_per_group") {
                if (!reader.U32(cap.limit_max_compute_threads_per_group)) return false;
            } else if (name == "limit_max_buffer_bytes") {
                if (!reader.U64(cap.limit_max_buffer_bytes)) return false;
            } else if (name == "limit_swap_chain_buffer_count") {
                if (!reader.U32(cap.limit_swap_chain_buffer_count)) return false;
            } else if (name == "emitted_shader_targets") {
                if (!reader.StringList(cap.emitted_shader_targets)) return false;
            } else if (name == "runtime_dxc_dependency") {
                if (!reader.Bool(cap.runtime_dxc_dependency)) return false;
            } else if (name == "runtime_slang_dependency") {
                if (!reader.Bool(cap.runtime_slang_dependency)) return false;
            } else if (name == "agility_sdk_required") {
                if (!reader.Bool(cap.agility_sdk_required)) return false;
            } else if (name == "toolchain_dxc_version") {
                if (!reader.String(cap.toolchain_dxc_version)) return false;
            } else if (name == "toolchain_identity") {
                if (!reader.String(cap.toolchain_identity)) return false;
            } else if (name == "compiler_fingerprint") {
                if (!reader.String(cap.compiler_fingerprint)) return false;
            } else if (name == "profile_fingerprint") {
                if (!reader.String(cap.profile_fingerprint)) return false;
            } else if (name == "required_init_instructions") {
                if (!reader.StringList(cap.required_init_instructions)) return false;
            } else if (name == "required_frame_instructions") {
                if (!reader.StringList(cap.required_frame_instructions)) return false;
            }
        }
        if (!reader.AtEnd()) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_trailing_data",
                          "CAP section has trailing bytes",
                          std::string(kSectionCapability));
            return false;
        }
        for (const auto& field_entry : fields) {
            const std::string& name = field_entry.first;
            if (seen_fields.count(name) == 0u) {
                NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_capability_missing_field",
                              "CAP section is missing required field '" + name + "'",
                              std::string(kSectionCapability));
                return false;
            }
        }
    }
#if defined(NW_PACKAGE_FRAME_RESOLVE_TOOLS) && NW_PACKAGE_FRAME_RESOLVE_TOOLS && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (neutral && (package.capability.profile_id != kCommonProfileId ||
                    package.capability.requirements_digest != kCommonRequirementsDigest ||
                    !package.capability.optional_profile_id.empty() ||
                    !package.capability.optional_requirements_digest.empty())) {
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_frame_color_resolve",
            "neutral verification requires exact Common capability without a secondary profile",
            std::string(kSectionCapability));
        return false;
    }
    if (!ValidateCapabilityStatic(
            package.capability, diagnostics, (flags & 1u) != 0u,
            !neutral && AdvertisesCueBuffers(package.capability),
            !neutral && AdvertisesNativeUhdBuffers(package.capability))) {
        return false;
    }
#else
    // Reject unknown profiles/digests before decoding bulk payloads.  The full
    // capability contract is checked again after the package is decoded.
    if (!ValidateCapabilityStatic(
            package.capability, diagnostics, (flags & 1u) != 0u, AdvertisesCueBuffers(package.capability),
            AdvertisesNativeUhdBuffers(package.capability))) {
        return false;
    }
#endif
#endif
    // Decode RES.
    {
        Reader reader{payloads[std::string(kSectionResources)],
                      payload_sizes[std::string(kSectionResources)], 0, &diagnostics,
                      std::string(kSectionResources)};
        std::uint16_t version = 0;
        std::uint32_t count = 0;
        if (!reader.U16(version)) return false;
        if (version != 1u) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_unknown_section_version",
                          "RES section version is not supported",
                          std::string(kSectionResources));
            return false;
        }
        if (!reader.U32(count)) return false;
        if (count > kMaxRecordCount) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_decode_limit",
                          "RES record count exceeds limit",
                          std::string(kSectionResources));
            return false;
        }
#if defined(NW_PACKAGE_FRAME_RESOLVE_TOOLS) && NW_PACKAGE_FRAME_RESOLVE_TOOLS && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        if (neutral && count != frame_color_resolve::kResourceRecords) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_frame_color_resolve",
                "neutral RES count does not match the direct bank inventory", std::string(kSectionResources));
            return false;
        }
#endif
        for (std::uint32_t i = 0; i < count; ++i) {
            ResourceDescriptor resource;
            if (!reader.U32(resource.resource_id) ||
                !reader.String(resource.name) || !reader.String(resource.kind) ||
                !reader.String(resource.format) ||
                !reader.String(resource.usage) ||
                !reader.String(resource.pass_family) ||
                !reader.U32(resource.binding_slot) ||
                !reader.U32(resource.binding_space) ||
                !reader.U32(resource.width) || !reader.U32(resource.height) ||
                !reader.U32(resource.depth) || !reader.U32(resource.array_size) ||
                !reader.U32(resource.mip_levels) ||
                !reader.U64(resource.size_bytes) || !reader.U32(resource.flags)) {
                return false;
            }
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
            if (resource.pass_family == kRasterSkinFamily || !RasterSkinPayloadType(resource).empty()) return false;
#endif
            package.resources.push_back(std::move(resource));
        }
        if (!reader.AtEnd()) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_trailing_data",
                          "RES section has trailing bytes",
                          std::string(kSectionResources));
            return false;
        }
    }
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
#if defined(NW_PACKAGE_FRAME_RESOLVE_TOOLS) && NW_PACKAGE_FRAME_RESOLVE_TOOLS && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (neutral && std::count_if(package.resources.begin(), package.resources.end(),
        [](const ResourceDescriptor& r) { return r.pass_family == frame_color_resolve::kFamily; }) != 4) {
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_frame_color_resolve",
            "neutral verification requires two tagged color/depth attachment pairs", std::string(kSectionResources));
        return false;
    }
    if (!ValidateResources(package.resources, diagnostics,
                           !neutral && AdvertisesCueBuffers(package.capability),
                           !neutral && AdvertisesNativeUhdBuffers(package.capability), nullptr,
                           AdvertisesRaster(package.capability), neutral)) {
        return false;
    }
#else
    if (!ValidateResources(package.resources, diagnostics, AdvertisesCueBuffers(package.capability),
                           AdvertisesNativeUhdBuffers(package.capability), nullptr,
                           AdvertisesRaster(package.capability))) {
        return false;
    }
#endif
#else
    // Frozen linkage omits the full semantic validator. It still cannot
    // consume the new native large-buffer role, including an AUDIO-free NWP.
    for (const auto& resource : package.resources) {
        if (resource.kind == "buffer" && resource.size_bytes > kMaxBufferBytes) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_resource_dimensions",
                "frozen buffer exceeds the baseline limit", std::string(kSectionResources));
            return false;
        }
    }
#endif
    const auto decode_instructions = [&](std::string_view section,
                                         std::vector<Instruction>& output) {
        Reader reader{payloads[std::string(section)],
                      payload_sizes[std::string(section)], 0, &diagnostics,
                      std::string(section)};
        std::uint16_t version = 0;
        std::uint32_t count = 0;
        if (!reader.U16(version) || !reader.U32(count)) return false;
        if (version != 1u) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_unknown_section_version",
                          "instruction section version is not supported",
                          std::string(section));
            return false;
        }
        if (count > kMaxRecordCount) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_decode_limit",
                          "instruction record count exceeds limit",
                          std::string(section));
            return false;
        }
#if defined(NW_PACKAGE_FRAME_RESOLVE_TOOLS) && NW_PACKAGE_FRAME_RESOLVE_TOOLS && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        if (neutral && count != (section == kSectionInitialization
                ? frame_color_resolve::kInitRecords : frame_color_resolve::kFrameRecords)) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_frame_color_resolve_wire",
                "wrong neutral embedded instruction count before record decode", std::string(section));
            return false;
        }
#endif
        for (std::uint32_t i = 0; i < count; ++i) {
            Instruction instruction;
            std::uint32_t operand_count = 0;
            if (!reader.String(instruction.opcode) ||
                !reader.U32(operand_count)) {
                return false;
            }
            if (operand_count > kMaxInstructionOperands) {
                NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_decode_limit",
                              "instruction operand count exceeds limit",
                              std::string(section));
                return false;
            }
            for (std::uint32_t operand_index = 0;
                 operand_index < operand_count; ++operand_index) {
                std::uint8_t type_code = 0;
                if (!reader.U8(type_code)) return false;
                const auto type = static_cast<OperandType>(type_code);
                InstructionOperand operand;
                operand.type = type;
                bool ok = false;
                switch (type) {
                case OperandType::U32:
                case OperandType::ResourceRef:
                case OperandType::ShaderRef:
                case OperandType::RootSignatureRef:
                    ok = reader.U32(operand.u32);
                    break;
                case OperandType::U64:
                    ok = reader.U64(operand.u64);
                    break;
                case OperandType::I64:
                    ok = reader.I64(operand.i64);
                    break;
                case OperandType::Bool:
                    ok = reader.Bool(operand.boolean);
                    break;
                case OperandType::String:
                    ok = reader.String(operand.string_value);
                    break;
                case OperandType::F32: {
                    std::uint32_t bits = 0;
                    ok = reader.U32(bits);
                    float value = 0.0f;
                    std::memcpy(&value, &bits, sizeof(value));
                    operand.f32 = value;
                    break;
                }
                default:
                    NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_instruction_operand",
                                  "unknown instruction operand type",
                                  std::string(section));
                    return false;
                }
                if (!ok) return false;
                instruction.operands.push_back(std::move(operand));
            }
            output.push_back(std::move(instruction));
        }
        if (!reader.AtEnd()) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_trailing_data",
                          "instruction section has trailing bytes",
                          std::string(section));
            return false;
        }
        return true;
    };
    if (!decode_instructions(kSectionInitialization, package.initialization)) {
        return false;
    }
    if (!decode_instructions(kSectionFrame, package.frame)) return false;
    // Decode PARM.
    {
        Reader reader{payloads[std::string(kSectionParameters)],
                      payload_sizes[std::string(kSectionParameters)], 0, &diagnostics,
                      std::string(kSectionParameters)};
        std::uint16_t version = 0;
        std::uint32_t count = 0;
        if (!reader.U16(version) || !reader.U32(count)) return false;
        if (version != 1u) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_unknown_section_version",
                          "PARM section version is not supported",
                          std::string(kSectionParameters));
            return false;
        }
        if (count > kMaxRecordCount) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_decode_limit",
                          "PARM record count exceeds limit",
                          std::string(kSectionParameters));
            return false;
        }
#if defined(NW_PACKAGE_FRAME_RESOLVE_TOOLS) && NW_PACKAGE_FRAME_RESOLVE_TOOLS && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        if (neutral && count != frame_color_resolve::kParameterRecords) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_frame_color_resolve",
                "neutral PARM must contain only the clock and selector", std::string(kSectionParameters));
            return false;
        }
#endif
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
        std::uint32_t remaining_geometry_bytes = kMaxRasterGeometryBytes;
#endif
        for (std::uint32_t i = 0; i < count; ++i) {
            ParameterRecord parameter;
            if (!reader.U32(parameter.parameter_id) ||
                !reader.String(parameter.name) ||
                !reader.String(parameter.type) ||
                !reader.String(parameter.phase) ||
                !reader.U32(parameter.component_count)) return false;
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION || !NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            // The actor requires the full indexed direct/linked reader.
            if (parameter.type == kRasterSkinPartsType || IsRasterSkinPayload(parameter.type)) return false;
#endif
#if !NW_NWP_CAN_READ_RGT1
            // Reject the explicit typed role before Reader allocates its payload.
            if(parameter.type==kRetainedProceduralTablesTypeV12) {
                NW_NWP_DECODE_DIAGNOSTIC(diagnostics,"package_retained_table_unsupported",
                    "RDL12 typed geometry requires indexed raster and GPU INIT",std::string(kSectionParameters));
                return false;
            }
#endif
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
            // Frozen scalar/vector parameters are at most four words.
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            std::uint32_t value_limit = parameter.type == kRasterHierarchyPartsType ? kRasterHierarchyTableBytes :
                parameter.type == kRasterSourcePartsType ? kRasterSourceTableBytes :
                IsRasterPartsType(parameter.type) ? 16u + 64u * 8u :
                (IsRetainedGeometryRecipeType(parameter.type) || parameter.type == kRetainedPrototypeRecipeType || IsRetainedShellImageType(parameter.type)) ? kMaxBlobBytes :
                (parameter.type == kRetainedDrawsTypeV8 || parameter.type == kRetainedDrawsTypeV9 || parameter.type == kRetainedDrawsTypeV10 || parameter.type == kRetainedDrawsTypeV11) ? kMaxRetainedDrawBytesV8 :
                parameter.type == kRetainedDrawsTypeV7 ? kMaxRetainedDrawBytesV7 :
                (parameter.type == kRetainedDrawsTypeV4 || parameter.type == kRetainedDrawsTypeV6) ? kMaxRetainedDrawBytesV4 :
                IsRetainedDrawsType(parameter.type) ? kMaxRetainedDrawBytes : 16u;
#else
            constexpr std::uint32_t value_limit = 16u;
            if (IsRetainedGeometryRecipeType(parameter.type) || parameter.type == kRetainedPrototypeRecipeType || IsRetainedShellImageType(parameter.type) || parameter.type == kRetainedSpatialType || IsRasterCagePayload(parameter.type) ||
                parameter.type == kRasterCagePartsType) return false;
#endif
#else
            std::uint32_t value_limit = kMaxBlobBytes;
#endif
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            if(parameter.type==kRetainedShellRecipeType)value_limit=160u*1024u;
            if(parameter.type==kRetainedDotsRecipeType)value_limit=64u;
            if(parameter.type==kRetainedSpatialType)value_limit=kMaxRetainedSpatialBytes;
            if(parameter.type==kRetainedDrawsTypeV12)value_limit=kMaxRetainedDrawBytesV12;
            if(const auto limit=RetainedV12PayloadLimit(parameter.type))value_limit=limit;
            if (IsRasterCagePayload(parameter.type)) {
                const auto maximum = parameter.type == kRasterCageVerticesType ? kMaxCageVertexBytes : kMaxCageIndexBytes;
                value_limit = (std::min)(remaining_geometry_bytes, maximum);
            }
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
            if (parameter.type == kRasterSkinPartsType) value_limit = kRasterSkinTableBytes;
            if (IsRasterSkinPayload(parameter.type)) {
                const auto maximum = parameter.type == kRasterSkinRecipeType ? kRasterSkinRecipeBytes : kRasterSkinIndexBytes;
                value_limit = (std::min)(remaining_geometry_bytes, maximum);
            }
#endif
#endif
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            if (parameter.type == kRasterSubdivisionStencilType) value_limit = kMaxRasterSubdivisionStencilBytes;
            if (parameter.type == kRasterMeshTopologyType) value_limit = kMaxRasterMeshTopologyBytes;
#else
            if (parameter.type == kRasterSubdivisionStencilType || parameter.type == kRasterMeshTopologyType) return false;
#endif
#if defined(NW_PACKAGE_FRAME_RESOLVE_TOOLS) && NW_PACKAGE_FRAME_RESOLVE_TOOLS && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
            if (neutral) {
                value_limit = frame_color_resolve::IsMetadataOnly(parameter)
                    ? frame_color_resolve::kSelectorBytes : 4u;
            }
#endif
            if (!reader.Blob(parameter.value, value_limit)) return false;
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            if (IsRasterCagePayload(parameter.type) || IsRasterSkinPayload(parameter.type))
                remaining_geometry_bytes -= static_cast<std::uint32_t>(parameter.value.size());
#endif
            if (!reader.U64(parameter.timeline_start_frame) ||
                !reader.U64(parameter.timeline_end_frame) ||
                !reader.U32(parameter.timeline_step) ||
                !reader.String(parameter.timeline_interpolation)) {
                return false;
            }
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION && NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
            if (parameter.type == kRetainedPrototypeRecipeType) {
                RetainedPrototypeRecipeBinding packet;
                const auto resource = std::find_if(package.resources.begin(), package.resources.end(),
                    [&](const auto& descriptor) { return descriptor.resource_id == parameter.parameter_id; });
                if (resource == package.resources.end() || !IsRetainedPrototypeRecipeResource(*resource) ||
                    resource->size_bytes != parameter.value.size() ||
                    parameter.name != "nw.buffer.init." + std::to_string(parameter.parameter_id) ||
                    parameter.phase != "initialization" || parameter.timeline_start_frame || parameter.timeline_end_frame ||
                    parameter.timeline_step || parameter.timeline_interpolation != "none" ||
                    parameter.component_count * 4ull != parameter.value.size() ||
                    !ReadRetainedPrototypeRecipe(parameter.value.data(), parameter.value.size(), &packet, nullptr)) return false;
            }
            if (IsRetainedGeometryRecipeType(parameter.type)) {
                RetainedRecipe recipe;
                const auto resource = std::find_if(package.resources.begin(), package.resources.end(),
                    [&](const auto& descriptor) { return descriptor.resource_id == parameter.parameter_id; });
                if (resource == package.resources.end() || !IsRetainedGeometryRecipeResource(*resource) ||
                    resource->size_bytes != parameter.value.size()) return false;
                // The composition ordinal domain is supplied by the owner
                // directory after all typed parameters have been decoded.
                if (resource->pass_family == kRetainedInitV8 || resource->pass_family == kRetainedInitV9 || resource->pass_family == kRetainedInitV10) {
                    if (parameter.value.size() < 32u) return false;
                } else if ((parameter.type == kRetainedDeformedRecipeType && resource->pass_family != kRetainedInitV6) ||
                    !ReadRetainedRecipe(parameter, recipe, resource->pass_family == kRetainedInitV6 || resource->pass_family == kRetainedInitV7)) return false;
            }
#endif
            package.parameters.push_back(std::move(parameter));
        }
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION && NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
        if (!ValidateRasterGeometryBanks(package)) return false;
        std::map<std::uint32_t,RetainedCompositionShape> shell_owners;
        if(!ReadRetainedShellImageBindings(package,shell_owners))return false;
        // The frozen player has already authenticated the entire package.
        // Still require its compact raw SRVs to agree with the owning draw
        // table, independent of the serialization order of those parameters.
        for (const auto& raw : package.parameters) {
            const bool prototype = raw.type == kRetainedPrototypeRecipeType;
            if (!IsRetainedGeometryRecipeType(raw.type) && !prototype) continue;
            const auto owner = ReadU32(raw.value.data() + (prototype ? 8u : 16u));
            const auto table = std::find_if(package.parameters.begin(), package.parameters.end(),
                [&](const auto& t) { return IsRetainedDrawsType(t.type) && t.value.size() >= 16u &&
                                            ReadU32(t.value.data() + 12u) == owner; });
            const auto resource = std::find_if(package.resources.begin(), package.resources.end(),
                [&](const auto& r) { return r.resource_id == raw.parameter_id; });
            if (table == package.parameters.end() || resource == package.resources.end()) return false;
            if (table->type == kRetainedDrawsTypeV8 || table->type == kRetainedDrawsTypeV9 || table->type == kRetainedDrawsTypeV10 || table->type == kRetainedDrawsTypeV11) {
                RetainedCompositionShape shape;
                RetainedRecipe recipe;
                const auto family = (table->type == kRetainedDrawsTypeV10 || table->type == kRetainedDrawsTypeV11) ? kRetainedInitV10 : table->type == kRetainedDrawsTypeV9 ? kRetainedInitV9 : kRetainedInitV8;
                if (prototype || resource->pass_family != family || !ReadRetainedCompositionHeader(*table, shape)) return false;
                const RetainedRecipeOwnerContext context{owner, shape.geometry_count};
                if (!ReadRetainedRecipe(raw, recipe, true, &context)) return false;
                const auto& geometry = shape.geometries[recipe.ordinal];
                if (geometry.recipe != recipe.resource || geometry.version != (recipe.deformed ? 2u : 1u) ||
                    geometry.vertices != 3ull * recipe.Count(RecipeWork) || geometry.primitives != recipe.Count(RecipePrimitive) ||
                    geometry.placements != recipe.Count(RecipePlacement)) return false;
            } else if (table->type == kRetainedDrawsTypeV7) {
                if (resource->pass_family != kRetainedInitV7 || table->parameter_id != owner ||
                    table->value.size() < 128u || ReadU32(table->value.data() + 16u) != 2u) return false;
            } else if (prototype) return false;
            else if (table->type == kRetainedDrawsTypeV6) {
                if (resource->pass_family != kRetainedInitV6 || table->parameter_id != owner ||
                    table->value.size() < 64u || ReadU32(table->value.data() + 16u) != 2u) return false;
            } else if (table->type == kRetainedDrawsTypeV4) {
                if (resource->pass_family != kRetainedInitV4 || table->value.size() < 64u) return false;
                const auto mask = ReadU32(table->value.data() + 20u);
                if (mask != 1u && mask != 2u) return false;
            } else if (table->type != kRetainedDrawsTypeV2 || resource->pass_family != kRetainedInitV2) return false;
        }
#endif
        if (!reader.AtEnd()) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_trailing_data",
                          "PARM section has trailing bytes",
                          std::string(kSectionParameters));
            return false;
        }
    }
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
    const auto charge_decoded = [](std::uint64_t, std::string_view) {
        return true;
    };
#else
    std::uint64_t decoded_bytes = 0u;
    const std::uint64_t decoded_limit =
        max_total_bytes > UINT64_MAX / 4u
            ? static_cast<std::uint64_t>(kMaxDecodedBytes)
            : std::min<std::uint64_t>(
                  kMaxDecodedBytes,
                  static_cast<std::uint64_t>(max_total_bytes) * 4u);
    auto charge_decoded = [&](std::uint64_t bytes,
                              std::string_view section) -> bool {
        if (decoded_bytes > decoded_limit ||
            bytes > decoded_limit - decoded_bytes) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_decode_limit",
                          "aggregate decoded payload exceeds the v1 memory budget",
                          std::string(section));
            return false;
        }
        decoded_bytes += bytes;
        return true;
    };
#endif
#if defined(NW_PACKAGE_FRAME_RESOLVE_TOOLS) && NW_PACKAGE_FRAME_RESOLVE_TOOLS && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (neutral) {
        // Both tables must pass before either stock decoder allocates or
        // hashes a payload. Walk only bounded scalar fields and skip ranges.
        std::uint64_t projected_bytes = 0;
        const auto preflight_owners = [&](std::string_view section, std::uint32_t owners) {
            Reader wire{payloads[std::string(section)], payload_sizes[std::string(section)],
                        0, &diagnostics, std::string(section)};
            const bool roots = section == kSectionRootSignatures;
            auto fail = [&](std::string_view reason) {
                AddDiagnostic(diagnostics, "package_frame_color_resolve_wire", std::string(reason),
                              std::string(section));
                return false;
            };
            auto skip = [&](std::size_t length) {
                const std::uint8_t* ignored = nullptr;
                return wire.Take(length, ignored);
            };
            auto skip_label = [&]() {
                std::uint16_t size = 0;
                return wire.U16(size) && size <= kMaxStringBytes && skip(size);
            };
            auto charge = [&](std::uint32_t length) {
                if (length > decoded_limit - projected_bytes)
                    return fail("neutral blob owner budget exceeded before payload decode");
                projected_bytes += length;
                return true;
            };
            std::uint16_t version = 0;
            std::uint32_t slots = 0;
            if (!wire.U16(version) || !wire.U32(slots)) return false;
            if (version != 1u || !slots || slots > owners)
                return fail("neutral blob table count exceeds its owning record inventory");
            std::array<std::uint32_t, frame_color_resolve::kShaderRecords> bytes{};
            std::array<std::uint32_t, frame_color_resolve::kShaderRecords> ids{};
            std::array<bool, frame_color_resolve::kShaderRecords> owned{};
            static_assert(frame_color_resolve::kShaderRecords >= frame_color_resolve::kRootRecords);
            for (std::uint32_t slot = 0; slot < slots; ++slot) {
                auto& length = bytes[slot];
                if (!wire.U32(length)) return false;
                if (!length || length > kMaxBlobBytes)
                    return fail("neutral blob length outside bounds before payload decode");
                if (!skip(length) || !charge(length)) return false;
            }
            std::uint32_t count = 0;
            if (!wire.U32(count)) return false;
            if (count != owners) return fail("wrong neutral embedded blob-owner record count");
            for (std::uint32_t i = 0; i < count; ++i) {
                std::uint32_t id = 0, slot = 0;
                if (!wire.U32(id) || !skip_label() || !skip_label() ||
                    (roots && !skip(4u)) || !wire.U32(slot))
                    return fail("malformed neutral blob owner before payload decode");
                if (!id || std::find(ids.begin(), ids.begin() + i, id) != ids.begin() + i)
                    return fail("neutral blob owner ID is zero or repeated");
                ids[i] = id;
                if (slot >= slots) return fail("neutral blob owner references a missing slot");
                owned[slot] = true;
                if (!charge(bytes[slot])) return false;
                if (roots) {
                    std::uint32_t bindings = 0;
                    if (!wire.U32(bindings)) return false;
                    if (!bindings || bindings > 3u)
                        return fail("neutral root binding count outside its closed contract");
                    for (std::uint32_t j = 0; j < bindings; ++j) {
                        if (!skip_label() || !skip_label() || !skip(12u))
                            return fail("malformed neutral root binding before payload decode");
                    }
                } else if (!skip(8u) || !skip_label() || !skip(12u)) {
                    return fail("malformed neutral shader record before payload decode");
                }
            }
            if (!wire.AtEnd()) return fail("trailing bytes in neutral blob table");
            if (std::find(owned.begin(), owned.begin() + slots, false) != owned.begin() + slots)
                return fail("unreferenced neutral blob slot before payload decode");
            return true;
        };
        if (!preflight_owners(kSectionRootSignatures, frame_color_resolve::kRootRecords) ||
            !preflight_owners(kSectionShaders, frame_color_resolve::kShaderRecords)) return false;
    }
#endif
    const auto decode_root_signatures = [&]() {
        Reader reader{payloads[std::string(kSectionRootSignatures)],
                      payload_sizes[std::string(kSectionRootSignatures)], 0, &diagnostics,
                      std::string(kSectionRootSignatures)};
        std::uint16_t version = 0;
        std::uint32_t blob_count = 0;
        if (!reader.U16(version) || !reader.U32(blob_count)) return false;
        if (version != 1u) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_unknown_section_version",
                          "RSIG section version is not supported",
                          std::string(kSectionRootSignatures));
            return false;
        }
        if (blob_count > kMaxRecordCount) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_decode_limit",
                          "RSIG blob count exceeds limit",
                          std::string(kSectionRootSignatures));
            return false;
        }
        std::vector<std::vector<std::uint8_t>> blobs;
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        std::set<std::string> blob_digests;
#endif
        for (std::uint32_t i = 0; i < blob_count; ++i) {
            std::vector<std::uint8_t> blob;
            if (!reader.Blob(blob)) return false;
            if (!charge_decoded(blob.size(), kSectionRootSignatures)) {
                return false;
            }
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
            if (!blob_digests.insert(Sha256Hex(blob)).second) {
                NW_NWP_DECODE_DIAGNOSTIC(diagnostics,
                              "package_root_signature_not_deduplicated",
                              "RSIG blob table contains duplicates",
                              std::string(kSectionRootSignatures));
                return false;
            }
#endif
            blobs.push_back(std::move(blob));
        }
        std::uint32_t count = 0;
        if (!reader.U32(count)) return false;
        if (count > kMaxRecordCount) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_decode_limit",
                          "RSIG record count exceeds limit",
                          std::string(kSectionRootSignatures));
            return false;
        }
        for (std::uint32_t i = 0; i < count; ++i) {
            RootSignatureRecord record;
            std::uint32_t blob_index = 0;
            std::uint32_t binding_count = 0;
            if (!reader.U32(record.root_signature_id) ||
                !reader.String(record.family) ||
                !reader.String(record.convention) ||
                !reader.U32(record.dword_cost) ||
                !reader.U32(blob_index) || !reader.U32(binding_count)) {
                return false;
            }
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
            if (record.family == kRasterSkinFamily) return false;
#endif
            if (blob_index >= blobs.size()) {
                NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_reference_out_of_range",
                              "RSIG record references a missing blob",
                              std::string(kSectionRootSignatures));
                return false;
            }
            if (!charge_decoded(blobs[blob_index].size(),
                                kSectionRootSignatures)) {
                return false;
            }
            if (binding_count > kMaxRecordCount) {
                NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_decode_limit",
                              "RSIG binding count exceeds limit",
                              std::string(kSectionRootSignatures));
                return false;
            }
            record.blob = blobs[blob_index];
            for (std::uint32_t binding_index = 0;
                 binding_index < binding_count; ++binding_index) {
                RootBinding binding;
                if (!reader.String(binding.name) ||
                    !reader.String(binding.usage) ||
                    !reader.U32(binding.slot) || !reader.U32(binding.space) ||
                    !reader.U32(binding.root_parameter)) {
                    return false;
                }
                record.bindings.push_back(std::move(binding));
            }
            package.root_signatures.push_back(std::move(record));
        }
        if (!reader.AtEnd()) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_trailing_data",
                          "RSIG section has trailing bytes",
                          std::string(kSectionRootSignatures));
            return false;
        }
        return true;
    };
    if (!decode_root_signatures()) return false;
    const auto decode_shaders = [&]() {
        Reader reader{payloads[std::string(kSectionShaders)], payload_sizes[std::string(kSectionShaders)],
                      0, &diagnostics, std::string(kSectionShaders)};
        std::uint16_t version = 0;
        std::uint32_t blob_count = 0;
        if (!reader.U16(version) || !reader.U32(blob_count)) return false;
        if (version != 1u) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_unknown_section_version",
                          "SHDR section version is not supported",
                          std::string(kSectionShaders));
            return false;
        }
        if (blob_count > kMaxRecordCount) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_decode_limit",
                          "SHDR blob count exceeds limit",
                          std::string(kSectionShaders));
            return false;
        }
        std::vector<std::vector<std::uint8_t>> blobs;
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        std::set<std::string> blob_digests;
#endif
        for (std::uint32_t i = 0; i < blob_count; ++i) {
            std::vector<std::uint8_t> blob;
            if (!reader.Blob(blob)) return false;
            if (!charge_decoded(blob.size(), kSectionShaders)) {
                return false;
            }
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
            if (!blob_digests.insert(Sha256Hex(blob)).second) {
                NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_shader_blob_not_deduplicated",
                              "SHDR blob table contains duplicates",
                              std::string(kSectionShaders));
                return false;
            }
#endif
            blobs.push_back(std::move(blob));
        }
        std::uint32_t count = 0;
        if (!reader.U32(count)) return false;
        if (count > kMaxRecordCount) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_decode_limit",
                          "SHDR record count exceeds limit",
                          std::string(kSectionShaders));
            return false;
        }
        for (std::uint32_t i = 0; i < count; ++i) {
            ShaderRecord shader;
            std::uint32_t blob_index = 0;
            if (!reader.U32(shader.shader_id) ||
                !reader.String(shader.entry_point) ||
                !reader.String(shader.target) || !reader.U32(blob_index) ||
                !reader.U32(shader.root_signature_id) ||
                !reader.U32(shader.flags) || !reader.String(shader.family) ||
                !reader.U32(shader.thread_group_x) ||
                !reader.U32(shader.thread_group_y) ||
                !reader.U32(shader.thread_group_z)) {
                return false;
            }
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
            if (shader.family == kRasterSkinFamily) return false;
#endif
            if (blob_index >= blobs.size()) {
                NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_reference_out_of_range",
                              "SHDR record references a missing blob",
                              std::string(kSectionShaders));
                return false;
            }
            if (!charge_decoded(blobs[blob_index].size(), kSectionShaders)) {
                return false;
            }
            shader.blob = blobs[blob_index];
            package.shaders.push_back(std::move(shader));
        }
        if (!reader.AtEnd()) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_trailing_data",
                          "SHDR section has trailing bytes",
                          std::string(kSectionShaders));
            return false;
        }
        return true;
    };
    if (!decode_shaders()) return false;
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (names.count(std::string(kSectionHistory)) != 0u) {
        if (!DecodeHistory(payloads[std::string(kSectionHistory)],
                           payload_sizes[std::string(kSectionHistory)],
                           package.history, diagnostics)) {
            return false;
        }
    }
    if (names.count(std::string(kSectionCheckpoints)) != 0u) {
        if (!DecodeCheckpoints(
                payloads[std::string(kSectionCheckpoints)],
                payload_sizes[std::string(kSectionCheckpoints)],
                package.release_checkpoints, diagnostics)) {
            return false;
        }
    }
#if NW_PACKAGE_AUDIO
    const auto audio_name = std::string(kSectionAudio);
    const bool audio_present = names.count(audio_name) != 0u;
    if (audio_present != ((flags & kAudioExtensionFlag) != 0u) ||
        audio_present != (minor == kVersionMinorAudio || minor == kVersionMinorLinkedFilm)) {
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_audio_extension_mismatch",
            "audio flag/version/section mismatch", audio_name);
        return false;
    }
    if (audio_present) {
        const auto* payload = payloads[audio_name];
        const auto length = payload_sizes[audio_name];
        if (!ValidAudioPayload(payload, length)) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_audio_invalid", "invalid NWAS payload", audio_name);
            return false;
        }
        package.audio_song = std::vector<std::uint8_t>(payload, payload + length);
    }
#else
    constexpr bool audio_present = false;
#endif
    const bool stateful_present =
        !package.history.empty() || !package.release_checkpoints.empty();
    if (stateful_present != ((flags & kStatefulExtensionFlag) != 0u) ||
        (!audio_present && stateful_present != (minor == kVersionMinorStateful))) {
        NW_NWP_DECODE_DIAGNOSTIC(diagnostics,
                      "package_stateful_extension_mismatch",
                      "stateful extension flag/version do not match sections");
        return false;
    }
#endif  // !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (names.count(std::string(kSectionDev)) != 0u) {
        package.dev_metadata = std::vector<std::uint8_t>(
            payloads[std::string(kSectionDev)],
            payloads[std::string(kSectionDev)] + payload_sizes[std::string(kSectionDev)]);
    }
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    std::map<std::string, std::uint32_t> actual_counts;
    actual_counts[std::string(kSectionCapability)] = 1u;
    actual_counts[std::string(kSectionResources)] =
        static_cast<std::uint32_t>(package.resources.size());
    actual_counts[std::string(kSectionInitialization)] =
        static_cast<std::uint32_t>(package.initialization.size());
    actual_counts[std::string(kSectionFrame)] =
        static_cast<std::uint32_t>(package.frame.size());
    actual_counts[std::string(kSectionParameters)] =
        static_cast<std::uint32_t>(package.parameters.size());
    actual_counts[std::string(kSectionRootSignatures)] =
        static_cast<std::uint32_t>(package.root_signatures.size());
    actual_counts[std::string(kSectionShaders)] =
        static_cast<std::uint32_t>(package.shaders.size());
    if (package.dev_metadata.has_value()) {
        actual_counts[std::string(kSectionDev)] = 0u;
    }
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION
    if (!package.history.empty()) {
        actual_counts[std::string(kSectionHistory)] =
            static_cast<std::uint32_t>(package.history.size());
    }
    if (!package.release_checkpoints.empty()) {
        actual_counts[std::string(kSectionCheckpoints)] =
            static_cast<std::uint32_t>(package.release_checkpoints.size());
    }
#endif
#if NW_PACKAGE_AUDIO
    if (package.audio_song.has_value()) actual_counts[std::string(kSectionAudio)] = 1u;
#endif
    for (const auto& entry : entries) {
        if (entry.record_count != actual_counts[entry.name]) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_section_record_count",
                          "section '" + entry.name +
                              "' directory count does not match decoded count",
                          entry.name, entry.entry_offset, true);
            return false;
        }
    }
#endif
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
    // CapabilityRecord defaults already carry the immutable common profile,
    // requirements digest, runtime floors, dependency flags, and the exact
    // canonical DXGI format set. The exporter validates the complete CAP
    // record before freezing these exact package bytes. Preserve only the
    // package-derived numeric limits that differ from the common maxima here;
    // runtime shader-stage checks use the dedicated frozen CS/VS/PS path in
    // capability_requirements.cpp. Avoid rebuilding dynamic CAP string lists
    // in the 256 KiB release: doing so links sorting/fingerprint machinery into
    // the player without strengthening the exact-SHA runtime contract.
    package.capability.max_cbv_srv_uav_descriptors_per_frame = 17u;
    package.capability.max_sampler_descriptors_per_frame = 0u;
    package.capability.max_root_signature_dword_cost = 14u;
    package.capability.limit_max_texture_2d_dimension = 1920u;
    package.capability.limit_max_compute_threads_per_group = 64u;
    package.capability.limit_max_buffer_bytes = 33177600ull;
    package.capability.limit_swap_chain_buffer_count = 2u;
#endif
    package.flags = flags;
#if NW05_FROZEN_EMBEDDED_SPECIALIZATION
    // The NW-07 generated release main compares the embedded package against
    // the build-time SHA-256 before calling PackagePlayer. DecodePackage still
    // performs all bounded header/section/record parsing above. The exporter
    // already ran the full semantic validator over these exact immutable bytes,
    // so linking that entire validator into the 256 KiB release would only
    // repeat an offline proof without changing runtime acceptance. Stencil
    // offsets index a newly introduced raw SRV: close this typed INIT/FRAME
    // path at decode before the player can use those bytes, also in a mixed film.
    const bool raw_raster_program =
        std::any_of(package.parameters.begin(), package.parameters.end(),
                    [](const auto& p) { return p.type == kRasterSubdivisionStencilType || p.type == kRasterMeshTopologyType; }) ||
        std::any_of(package.resources.begin(), package.resources.end(),
                    [](const auto& r) {
                        return (r.name == "subdivision_stencils3" || r.name == kRasterMeshTopologyName) && r.pass_family == kRasterInit;
                    }) ||
        std::any_of(package.shaders.begin(), package.shaders.end(),
                    [](const auto& s) { return s.entry_point == "RasterSubdivideStencilsCS" || s.entry_point == "RasterMeshTopologyCS"; });
    const bool tables_program = DeclaresRetainedProceduralTables(package);
    // Never use a partial stencil/topology marker to justify a mixed owner.
    if (tables_program && DeclaresOtherRawGeometry(package)) return false;
    if (tables_program || raw_raster_program) {
#if NW06_COMPILE_INDEXED_INSTANCED_INDIRECT
#if !NW_NWP_CAN_READ_RGT1
        if (tables_program) return false;
#endif
        RasterOwnership raster_proof, retained_proof;
        const RasterOwnership* retained = nullptr;
        if (tables_program || HasRetainedRecords(package)) {
            if (!ParseRetainedOwnership(package, retained_proof, true)) return false;
            retained = &retained_proof;
        }
#if NW_NWP_CAN_READ_RGT1
        if (tables_program) {
            std::set<std::uint32_t> parameter_ids;
            std::set<std::string_view> parameter_names;
            for (const auto& p : package.parameters) {
                if (!p.parameter_id || !parameter_ids.insert(p.parameter_id).second ||
                    !parameter_names.insert(p.name).second) return false;
            }
            for (const auto& r : package.resources) {
                if (r.pass_family == kRetainedInitV12 &&
                    (r.binding_slot == 23u || r.name == "procedural_geometry_tables") &&
                    (RetainedV12PayloadType(r) != kRetainedProceduralTablesTypeV12 ||
                     !retained_proof.resources.count(r.resource_id))) return false;
            }
            for (const auto& shader : package.shaders) {
                if (shader.entry_point == "RetainedV12ProceduralGeometryTableCS" &&
                    !retained_proof.shaders.count(shader.shader_id)) return false;
            }
            for (const auto& root : package.root_signatures) {
                if (std::any_of(root.bindings.begin(), root.bindings.end(), [](const auto& binding) {
                        return binding.name == "procedural_geometry_tables";
                    }) && !retained_proof.roots.count(root.root_signature_id)) return false;
            }
        }
#endif
        if (raw_raster_program && !ParseRasterOwnership(package, raster_proof, retained, true)) return false;
#else
        return false;
#endif
    }
    (void)allow_dev;
    return diagnostics.empty();
#else
#if defined(NW_PACKAGE_FRAME_RESOLVE_TOOLS) && NW_PACKAGE_FRAME_RESOLVE_TOOLS
    if (neutral) {
        frame_color_resolve::NeutralOwnership proof{};
        std::string reason;
        if (frame_color_resolve::ValidateNeutral(package, proof, reason) !=
            frame_color_resolve::Admission::Neutral) {
            NW_NWP_DECODE_DIAGNOSTIC(diagnostics, "package_frame_color_resolve",
                reason.empty() ? "not a closed neutral development package" : reason, std::string(kSectionFrame));
            return false;
        }
        // The companion proves every record, exact role/root/stage, immutable
        // INIT owner and the full FRAME schedule. Legacy raster-family hooks
        // do not understand that bank. Still derive and compare the ordinary
        // CAP requirements and native cross references from those records.
        ValidateCapability(package.capability, package.resources, package.initialization,
                           package.frame, package.shaders, package.root_signatures, diagnostics,
                           false, false, false);
        ValidateCrossReferences(package.capability, package.initialization, package.frame,
                                package.shaders, package.parameters, diagnostics);
        return diagnostics.empty();
    }
#endif
    return ValidatePackage(package, diagnostics, allow_dev);
#endif
}

#undef NW_NWP_DECODE_DIAGNOSTIC

#if defined(NW_PACKAGE_FRAME_RESOLVE_TOOLS) && NW_PACKAGE_FRAME_RESOLVE_TOOLS && !NW05_FROZEN_EMBEDDED_SPECIALIZATION
bool DecodePackage(const std::uint8_t* data, std::size_t size_bytes,
                   Package& package, std::vector<Diagnostic>& diagnostics,
                   bool allow_dev, std::size_t max_total_bytes,
                   std::size_t max_section_bytes, bool verify_integrity) {
    return DecodePackageImpl(data, size_bytes, package, diagnostics, allow_dev,
                             max_total_bytes, max_section_bytes, verify_integrity, NativeReadPurpose::Ordinary);
}

bool frame_color_resolve::ValidateDevelopmentBytes(const std::uint8_t* data, std::size_t size_bytes,
                                                   std::vector<Diagnostic>& diagnostics) {
    if (!data) {
        AddDiagnostic(diagnostics, "package_truncated", "neutral package bytes are missing");
        return false;
    }
    Package scratch;
    return DecodePackageImpl(data, size_bytes, scratch, diagnostics, /*allow_dev=*/false,
                             kMaxPackageBytes, kMaxSectionBytes, /*verify_integrity=*/true,
                             NativeReadPurpose::ValidateNeutralResolveDevelopment);
}
#endif

std::vector<std::string> CheckReleaseLeakage(
    const std::vector<std::uint8_t>& package_bytes) {
    static const std::vector<std::string> kForbidden = {
        "nodewerk-studio", "fixtures/", "fixtures\\", "src/graph",
        "src\\graph", "nwgraph", "editor_layout", "source_map", "reflection",
        "DXIL debug", "#line", "expression:", "authoring"};
    std::vector<std::string> findings;
    std::string text(package_bytes.size(), '\0');
    if (!package_bytes.empty()) {
        std::memcpy(&text[0], package_bytes.data(), package_bytes.size());
    }
    for (const auto& needle : kForbidden) {
        if (text.find(needle) != std::string::npos) {
            findings.push_back("forbidden release string present: " + needle);
        }
    }
    Package package;
    std::vector<Diagnostic> diagnostics;
    if (!DecodePackage(package_bytes.data(), package_bytes.size(), package,
                       diagnostics, false)) {
        findings.push_back("package is not valid");
    } else if (package.dev_metadata.has_value()) {
        findings.push_back("release package contains DEVC metadata");
    } else if ((package.flags & 1u) == 0u) {
        findings.push_back("package is not marked as a release package");
    } else {
        for (const auto& shader : package.shaders) {
            std::string reason;
            if (HasForbiddenDxilMetadataChunks(shader.blob, reason)) {
                findings.push_back(
                    "shader " + std::to_string(shader.shader_id) + ": " +
                    reason);
            }
        }
    }
    return findings;
}

bool ValidateDxilPayload(const std::vector<std::uint8_t>& blob,
                         std::string& reason) {
    return ValidateDxilContainer(blob, reason);
}

std::string InspectJson(const Package& package, bool valid,
                        const std::vector<Diagnostic>& diagnostics,
                        std::size_t package_size_bytes,
                        std::string_view checksum_hex,
                        const std::vector<std::string>& leakage) {
    std::ostringstream out;
    out << "{\"valid\":" << (valid ? "true" : "false")
        << ",\"format\":\"nwp\",\"version\":{\"major\":1,\"minor\":"
#if NW_PACKAGE_AUDIO
        << ((package.flags & kLinkedFilmExtensionFlag) ? 3 :
            (package.audio_song.has_value() ? 2 : (!package.history.empty() || !package.release_checkpoints.empty() ? 1 : 0)))
#elif !NW05_FROZEN_EMBEDDED_SPECIALIZATION
        << (!package.history.empty() || !package.release_checkpoints.empty() ? 1 : 0)
#else
        << 0
#endif
        << "}"
        << ",\"size_bytes\":" << package_size_bytes
        << ",\"checksum\":{\"algorithm\":\"sha256\",\"digest\":"
        << JsonEscape(checksum_hex)
        << ",\"purpose\":\"corruption_detection_not_authenticity\"}"
        << ",\"diagnostics\":[";
    for (std::size_t i = 0; i < diagnostics.size(); ++i) {
        if (i != 0) out << ",";
        out << DiagnosticToJson(diagnostics[i]);
    }
    out << "]";
    if (valid) {
#if NW_PACKAGE_AUDIO
        if (package.audio_song.has_value()) {
            out << ",\"audio_extension\":{\"format\":\"NWAS\",\"version\":" << ReadU32(package.audio_song->data() + 4) << ",\"clock\":\"wasapi_endpoint\",\"duration_ticks\":"
                << ReadU64(package.audio_song->data() + 8)
                << ",\"song_bytes\":" << package.audio_song->size()
                << ",\"song_sha256\":" << JsonEscape(Sha256Hex(*package.audio_song)) << "}";
        }
#endif
        out << ",\"capability\":{"
            << "\"profile_id\":" << JsonEscape(package.capability.profile_id)
            << ",\"requirements_digest\":"
            << JsonEscape(package.capability.requirements_digest)
            << ",\"profile_fingerprint\":"
            << JsonEscape(package.capability.profile_fingerprint)
            << ",\"compiler_fingerprint\":"
            << JsonEscape(package.capability.compiler_fingerprint)
            << ",\"feature_level\":" << package.capability.feature_level
            << ",\"feature_level_text\":\"12_0\""
            << ",\"feature_level_hex\":\"0xC000\""
            << ",\"shader_model\":" << package.capability.shader_model
            << ",\"shader_model_text\":"
            << JsonEscape(package.capability.shader_model_text)
            << ",\"shader_model_hex\":\"0x0060\""
            << ",\"resource_binding_tier\":"
            << package.capability.resource_binding_tier
            << ",\"resource_heap_tier\":"
            << package.capability.resource_heap_tier
            << ",\"binding_tier\":"
            << package.capability.resource_binding_tier
            << ",\"heap_tier\":"
            << package.capability.resource_heap_tier
            << ",\"runtime_dxc_dependency\":"
            << (package.capability.runtime_dxc_dependency ? "true" : "false")
            << ",\"runtime_slang_dependency\":"
            << (package.capability.runtime_slang_dependency ? "true" : "false")
            << ",\"required_dxgi_formats\":[";
        for (std::size_t i = 0; i < package.capability.required_dxgi_formats.size();
             ++i) {
            if (i != 0) out << ",";
            out << JsonEscape(package.capability.required_dxgi_formats[i]);
        }
        out << "],\"emitted_shader_targets\":[";
        for (std::size_t i = 0; i < package.capability.emitted_shader_targets.size();
             ++i) {
            if (i != 0) out << ",";
            out << JsonEscape(package.capability.emitted_shader_targets[i]);
        }
        out << "],\"dxgi_formats\":[";
        for (std::size_t i = 0; i < package.capability.required_dxgi_formats.size();
             ++i) {
            if (i != 0) out << ",";
            out << JsonEscape(package.capability.required_dxgi_formats[i]);
        }
        out << "],\"limits\":{"
            << "\"max_cbv_srv_uav_descriptors_per_frame\":"
            << package.capability.max_cbv_srv_uav_descriptors_per_frame
            << ",\"max_sampler_descriptors_per_frame\":"
            << package.capability.max_sampler_descriptors_per_frame
            << ",\"max_root_signature_dword_cost\":"
            << package.capability.max_root_signature_dword_cost
            << ",\"max_texture_2d_dimension\":"
            << package.capability.limit_max_texture_2d_dimension
            << ",\"max_compute_threads_per_group\":"
            << package.capability.limit_max_compute_threads_per_group
            << ",\"max_buffer_bytes\":"
            << package.capability.limit_max_buffer_bytes
            << ",\"swap_chain_buffer_count\":"
            << package.capability.limit_swap_chain_buffer_count
            << ",\"min_windows_build\":"
            << package.capability.min_windows_build << "}"
            << ",\"runtime_requirements\":{"
            << "\"direct_queue_count\":"
            << package.capability.direct_queue_count
            << ",\"runtime_dxc_dependency\":"
            << (package.capability.runtime_dxc_dependency ? "true" : "false")
            << ",\"runtime_slang_dependency\":"
            << (package.capability.runtime_slang_dependency ? "true" : "false")
            << ",\"agility_sdk_required\":"
            << (package.capability.agility_sdk_required ? "true" : "false")
            << ",\"toolchain_dxc_version\":"
            << JsonEscape(package.capability.toolchain_dxc_version)
            << ",\"toolchain_identity\":"
            << JsonEscape(package.capability.toolchain_identity) << "}"
            << ",\"optional_profile\":{"
            << "\"profile_id\":"
            << JsonEscape(package.capability.optional_profile_id)
            << ",\"requirements_digest\":"
            << JsonEscape(package.capability.optional_requirements_digest)
            << ",\"separate_artifact\":"
            << (package.capability.optional_profile_separate_artifact ? "true"
                                                                      : "false")
            << "}"
            << ",\"required_init_instructions\":[";
        for (std::size_t i = 0;
             i < package.capability.required_init_instructions.size(); ++i) {
            if (i != 0) out << ",";
            out << JsonEscape(package.capability.required_init_instructions[i]);
        }
        out << "],\"required_frame_instructions\":[";
        for (std::size_t i = 0;
             i < package.capability.required_frame_instructions.size(); ++i) {
            if (i != 0) out << ",";
            out << JsonEscape(package.capability.required_frame_instructions[i]);
        }
        out << "]}";
        out << ",\"resources\":[";
        for (std::size_t i = 0; i < package.resources.size(); ++i) {
            if (i != 0) out << ",";
            const auto& resource = package.resources[i];
            out << "{\"resource_id\":" << resource.resource_id
                << ",\"name\":" << JsonEscape(resource.name)
                << ",\"kind\":" << JsonEscape(resource.kind)
                << ",\"format\":" << JsonEscape(resource.format)
                << ",\"usage\":" << JsonEscape(resource.usage)
                << ",\"pass_family\":" << JsonEscape(resource.pass_family)
                << ",\"binding_slot\":" << resource.binding_slot
                << ",\"binding_space\":" << resource.binding_space
                << ",\"width\":" << resource.width
                << ",\"height\":" << resource.height
                << ",\"depth\":" << resource.depth
                << ",\"size_bytes\":" << resource.size_bytes << "}";
        }
        out << "]";
        out << ",\"initialization\":[";
        for (std::size_t i = 0; i < package.initialization.size(); ++i) {
            if (i != 0) out << ",";
            out << "{\"opcode\":"
                << JsonEscape(package.initialization[i].opcode) << "}";
        }
        out << "],\"frame\":[";
        for (std::size_t i = 0; i < package.frame.size(); ++i) {
            if (i != 0) out << ",";
            out << "{\"opcode\":" << JsonEscape(package.frame[i].opcode)
                << "}";
        }
        out << "],\"parameters\":[";
        for (std::size_t i = 0; i < package.parameters.size(); ++i) {
            if (i != 0) out << ",";
            const auto& parameter = package.parameters[i];
            out << "{\"parameter_id\":" << parameter.parameter_id
                << ",\"name\":" << JsonEscape(parameter.name)
                << ",\"type\":" << JsonEscape(parameter.type)
                << ",\"phase\":" << JsonEscape(parameter.phase)
                << ",\"component_count\":" << parameter.component_count
                << ",\"timeline_start_frame\":"
                << parameter.timeline_start_frame
                << ",\"timeline_end_frame\":"
                << parameter.timeline_end_frame
                << ",\"timeline_step\":" << parameter.timeline_step
                << ",\"timeline_interpolation\":"
                << JsonEscape(parameter.timeline_interpolation) << "}";
        }
        out << "]";
        out << ",\"shaders\":[";
        for (std::size_t i = 0; i < package.shaders.size(); ++i) {
            if (i != 0) out << ",";
            const auto& shader = package.shaders[i];
            out << "{\"shader_id\":" << shader.shader_id
                << ",\"entry_point\":" << JsonEscape(shader.entry_point)
                << ",\"target\":" << JsonEscape(shader.target)
                << ",\"blob_size\":" << shader.blob.size()
                << ",\"blob_sha256\":" << JsonEscape(Sha256Hex(shader.blob))
                << ",\"root_signature_id\":" << shader.root_signature_id
                << ",\"family\":" << JsonEscape(shader.family) << "}";
        }
        out << "]";
        out << ",\"root_signatures\":[";
        for (std::size_t i = 0; i < package.root_signatures.size(); ++i) {
            if (i != 0) out << ",";
            const auto& root = package.root_signatures[i];
            out << "{\"root_signature_id\":" << root.root_signature_id
                << ",\"family\":" << JsonEscape(root.family)
                << ",\"convention\":" << JsonEscape(root.convention)
                << ",\"dword_cost\":" << root.dword_cost
                << ",\"blob_size\":" << root.blob.size()
                << ",\"blob_sha256\":" << JsonEscape(Sha256Hex(root.blob))
                << "}";
        }
        out << "]";
        out << ",\"release\":{\"contains_authoring_metadata\":"
            << (package.dev_metadata.has_value() ? "true" : "false")
            << ",\"contains_source_paths\":false"
            << ",\"contains_source_text\":false"
            << ",\"contains_reflection_tables\":false}";
    }
    out << ",\"leak_scan\":{\"valid\":"
        << (leakage.empty() ? "true" : "false") << ",\"findings\":[";
    for (std::size_t i = 0; i < leakage.size(); ++i) {
        if (i != 0) out << ",";
        out << JsonEscape(leakage[i]);
    }
    out << "]}";
    out << "}";
    return out.str();
}

} // namespace nw::package
