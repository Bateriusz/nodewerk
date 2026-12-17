#include "nwp_frame_color_resolve.h"
#include "nwp_frame_color_digest.h"

#include <algorithm>
#include <initializer_list>
#include <map>
#include <set>
#include <span>
#include <utility>

namespace nw::package::frame_color_resolve {
namespace {

using Type = OperandType;
using Ref = std::uint32_t;
constexpr std::string_view kSurface = "graphics.nw06.raster_surface";
constexpr std::string_view kOutput = "compute.nw06.raster_output";
constexpr std::string_view kGenerate = "compute.nw06.generate";
constexpr std::string_view kRgba8 = "DXGI_FORMAT_R8G8B8A8_UNORM";
constexpr std::string_view kD32 = "DXGI_FORMAT_D32_FLOAT";
constexpr std::string_view kFloat4 = "DXGI_FORMAT_R32G32B32A32_FLOAT";
constexpr std::string_view kUint = "DXGI_FORMAT_R32_UINT";

Ref ReadU32(const std::uint8_t* bytes) noexcept {
    return Ref(bytes[0]) | (Ref(bytes[1]) << 8) | (Ref(bytes[2]) << 16) | (Ref(bytes[3]) << 24);
}

bool Extent(Ref w, Ref h) noexcept {
    auto power = [](Ref n) { return n >= 2 && n <= 1024 && (n & (n - 1)) == 0; };
    return power(w) && power(h) && w * h <= 524288;
}

template <std::size_t N>
bool DistinctNonzero(std::array<Ref, N> ids) noexcept {
    std::sort(ids.begin(), ids.end());
    return ids.front() != 0 && std::adjacent_find(ids.begin(), ids.end()) == ids.end();
}

bool OrdinaryParameter(const ParameterRecord& record) noexcept {
    return record.parameter_id && !record.timeline_start_frame && !record.timeline_end_frame &&
        !record.timeline_step && record.timeline_interpolation == "none";
}

InstructionOperand Number(Type type, Ref value) {
    InstructionOperand field{};
    field.type = type;
    field.u32 = value;
    return field;
}

InstructionOperand TickZero() {
    InstructionOperand field{};
    field.type = Type::U64;
    return field;
}

InstructionOperand Heap() {
    InstructionOperand field{};
    field.type = Type::String;
    field.string_value = "cbv_srv_uav";
    return field;
}

InstructionOperand U(Ref x) { return Number(Type::U32, x); }
InstructionOperand R(Ref x) { return Number(Type::ResourceRef, x); }
InstructionOperand G(Ref x) { return Number(Type::RootSignatureRef, x); }
InstructionOperand S(Ref x) { return Number(Type::ShaderRef, x); }

Instruction Op(std::string_view opcode, std::initializer_list<InstructionOperand> fields) {
    return {std::string(opcode), fields};
}

bool Equal(const Instruction& actual, const Instruction& expected) noexcept {
    if (actual.opcode != expected.opcode || actual.operands.size() != expected.operands.size()) return false;
    for (std::size_t i = 0; i < expected.operands.size(); ++i) {
        const auto& a = actual.operands[i];
        const auto& b = expected.operands[i];
        if (a.type != b.type) return false;
        if (b.type == Type::String ? a.string_value != b.string_value
            : b.type == Type::U64 ? a.u64 != b.u64 : a.u32 != b.u32) return false;
    }
    return true;
}

class Cursor {
public:
    explicit Cursor(std::span<const Instruction> ops) : ops_(ops) {}
    bool Expects(const Instruction& expected) {
        return index_ < ops_.size() && Equal(ops_[index_++], expected);
    }
    const Instruction* Take(std::string_view opcode, std::initializer_list<Type> kinds) {
        if (index_ == ops_.size()) return nullptr;
        const auto& op = ops_[index_++];
        if (op.opcode != opcode || op.operands.size() != kinds.size()) return nullptr;
        if (!std::equal(kinds.begin(), kinds.end(), op.operands.begin(),
                        [](auto type, const auto& field) { return type == field.type; })) return nullptr;
        return &op;
    }
    std::size_t Position() const { return index_; }
    bool Done() const { return index_ == ops_.size(); }
private:
    std::span<const Instruction> ops_;
    std::size_t index_ = 0;
};

template <typename Item>
using Index = std::map<Ref, const Item*>;

template <typename Item>
bool IndexRecords(const std::vector<Item>& records, Ref Item::*key, Index<Item>& index) {
    for (const auto& record : records) {
        if (!(record.*key) || !index.emplace(record.*key, &record).second) return false;
    }
    return true;
}

template <typename Item>
const Item* Find(const Index<Item>& index, Ref key) {
    const auto found = index.find(key);
    return found == index.end() ? nullptr : found->second;
}

bool Texture(const ResourceDescriptor* r, Ref width, Ref height, bool color,
             std::string_view family, Ref slot) {
    return r && r->kind == "texture2d" && r->usage == (color ? "rtv_srv" : "dsv") &&
        r->format == (color ? kRgba8 : kD32) && r->pass_family == family &&
        r->binding_slot == slot && !r->binding_space && r->width == width && r->height == height &&
        !r->depth && r->array_size == 1 && r->mip_levels == 1 && !r->flags &&
        r->size_bytes == 4ull * width * height && !r->name.empty();
}

bool Buffer(const ResourceDescriptor* r, std::string_view name, std::string_view format,
            std::string_view usage, std::string_view family, Ref slot, Ref size) {
    return r && r->name == name && r->kind == "buffer" && r->format == format && r->usage == usage &&
        r->pass_family == family && r->binding_slot == slot && !r->binding_space && !r->width &&
        !r->height && !r->depth && r->array_size == 1 && r->mip_levels == 1 && !r->flags &&
        r->size_bytes == size;
}

// The existing root factory uses four dwords for all CBV bindings. The
// direct neutral route has a single time dword. Adjust only that field in
// the canonical expected blob and reproduce the stock RTS0 payload digest.
std::vector<std::uint8_t> ExpectedRoot(std::string_view family, const std::vector<RootBinding>& bindings) {
    const bool graphics = family.starts_with("graphics.");
    auto blob = MakeRootSignatureBlob(family, bindings, graphics ? 1u : 0u);
    constexpr std::size_t kPayload = 44;
    for (const auto& binding : bindings) {
        if (binding.usage != "cbv") continue;
        const auto at = kPayload + 24u + 12u * binding.root_parameter + 8u;
        if (at + 4u > blob.size()) return {};
        const auto data = kPayload + ReadU32(blob.data() + at);
        if (data + 12u > blob.size() || ReadU32(blob.data() + data + 8u) != 4u) return {};
        blob[data + 8u] = 1u;
        const auto hex = Sha256Hex(blob.data() + kPayload, blob.size() - kPayload);
        auto digit = [](char c) -> unsigned { return c <= '9' ? c - '0' : c - 'a' + 10; };
        for (std::size_t j = 0; j < 16; ++j) {
            blob[4u + j] = static_cast<std::uint8_t>(16u * digit(hex[2u*j]) + digit(hex[2u*j + 1u]));
        }
    }
    return blob;
}

bool ShaderStage(const ShaderRecord& s, std::string_view& failure) {
    if (s.blob.size() > kMaxBlobBytes) return false;
    std::string reason;
    if (!ValidateDxilPayload(s.blob, reason)) return false;
    // The stock public helper proves every chunk's outer bounds and basic
    // structure. The neutral family also requires a contained PSV0 runtime
    // record and exactly one DXIL chunk with the declared stage.
    auto data = s.blob.data();
    const auto count = ReadU32(data + 28);
    std::array<detail::Bytes, 64> chunks{}; // actual stock-validated part-table limit
    std::array<std::pair<std::size_t, std::size_t>, 64> ranges{};
    if (count > chunks.size()) return false;
    unsigned found = 0;
    bool psv = false;
    const Ref expected = s.target == "vs_6_0" ? 0x10060u : s.target == "ps_6_0" ? 0x60u : 0x50060u;
    for (Ref i = 0; i < count; ++i) {
        const std::size_t start = ReadU32(data + 32u + 4u * i);
        const auto* chunk = data + start;
        const std::string_view kind(reinterpret_cast<const char*>(chunk), 4);
        const Ref size = ReadU32(chunk + 4u);
        ranges[i] = {start, start + 8u + size};
        // Python joins each complete chunk in directory order, not file
        // order. Do not hash the container header, inter-part gaps or trailer.
        chunks[i] = detail::Bytes(chunk, static_cast<std::size_t>(size) + 8u);
        if (kind == "DXIL") {
            if (++found != 1 || (ReadU32(chunk + 8u) & 0xffff00ffu) != expected) return false;
        } else if (kind == "PSV0") {
            if (size < 28u) return false;
            const Ref declared = ReadU32(chunk + 8u);
            if (declared < 24u || declared > size - 4u) return false;
            psv = true;
        }
    }
    // Sort only the interval copy; digest spans retain the original table
    // order. Half-open accepted ranges never add more bytes than the blob.
    std::sort(ranges.begin(), ranges.begin() + count);
    auto end = std::size_t{32} + 4u * count;
    for (const auto& [start, next_end] : std::span(ranges).first(count)) {
        if (start < end) {
            failure = "repeated or overlapping neutral DXIL chunk ranges";
            return false;
        }
        end = next_end;
    }
    return found == 1 && psv &&
        !detail::IsPlainPlaceholder(std::span<const std::uint8_t, 16>(data + 4, 16),
                                    std::span(chunks).first(count));
}

struct DrawData {
    Ref vs, ps, root, color, depth, args;
};

Instruction Pipeline(const DrawData& draw, Ref state) {
    return Op("init.create_graphics_pipeline_state",
              {S(draw.vs), S(draw.ps), G(draw.root), R(draw.color), R(draw.depth), U(state)});
}

Instruction Table(std::string_view op, Ref slot, Ref resource) {
    return Op(op, {U(slot), Heap(), R(resource)});
}

class Proof {
public:
    explicit Proof(const Package& package) : package_(package), frame_(package.frame), init_(package.initialization) {}

    bool Run(NeutralOwnership& result, std::string& why) {
        auto error = [&](std::string_view reason) {
            why = shader_failure_.empty() ? reason : shader_failure_;
            return false;
        };
        const auto& p = package_;
        if (p.flags || p.dev_metadata
#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION || NW09_FORCE_STATEFUL_PACKAGE_MODEL
            || !p.history.empty() || !p.release_checkpoints.empty()
#endif
#if NW_PACKAGE_AUDIO
            || p.audio_song
#endif
        ) return error("neutral resolve must be direct, stateless and development-only");
        const auto& c = p.capability;
        if (c.profile_id != kCommonProfileId || c.requirements_digest != kCommonRequirementsDigest ||
            !c.optional_profile_id.empty() || !c.optional_requirements_digest.empty() ||
            c.profile_fingerprint != ComputeProfileFingerprint(c)) return error("wrong Common capability identity or fingerprint");
        if (p.parameters.size() != kParameterRecords || p.resources.size() != kResourceRecords ||
            p.root_signatures.size() != kRootRecords || p.shaders.size() != kShaderRecords ||
            p.initialization.size() != kInitRecords || p.frame.size() != kFrameRecords ||
            !IndexRecords(p.parameters, &ParameterRecord::parameter_id, params_) ||
            !IndexRecords(p.resources, &ResourceDescriptor::resource_id, resources_) ||
            !IndexRecords(p.root_signatures, &RootSignatureRecord::root_signature_id, roots_) ||
            !IndexRecords(p.shaders, &ShaderRecord::shader_id, shaders_)) {
            return error("wrong closed neutral record inventory");
        }
        const auto* time = Find(params_, 1);
        if (!time || !OrdinaryParameter(*time) || time->name != "time" || time->type != "uint" ||
            time->phase != "frame" || time->component_count != 1 || time->value.size() != 4 ||
            ReadU32(time->value.data())) return error("wrong neutral clock parameter");
        const auto* selector = params_.begin()->first == 1 ? params_.rbegin()->second : params_.begin()->second;
        const auto decoded = DecodeSelector(*selector);
        if (!decoded) return error("wrong canonical neutral selector");
        const auto& [a, b] = *decoded;
        if (a.src_w != 512 || a.src_h != 256 || a.dst_w != 256 || a.dst_h != 256 ||
            b.dst_w != 128 || b.dst_h != 128) return error("wrong neutral trial extents");

        DrawData producer{}, first{}, second{};
        Ref cc = 0, cd = 0;
        if (!frame_.Expects(Op("frame.set_timeline", {U(1), TickZero()})) ||
            !Targets(512, 256, a, producer.color, producer.depth) || producer.color != a.producer ||
            !RootRef("frame.set_graphics_root_signature", producer.root) ||
            !Root(producer.root, kSurface, {{"time", "cbv", 0, 0, 0}}) ||
            !Clock("frame.set_graphics_root_constants") ||
            !Draw(producer, "FrameColorProducerVS", "FrameColorProducerPS")) {
            return error("wrong producer or timeline route");
        }
        const auto begin = frame_.Position();
        if (!frame_.Expects(Op("frame.barrier", {U(8), R(a.producer)})) ||
            !Root(a.root, kFamily, {{"source_color", "srv", 0, 0, 0}}) ||
            !Resolve(a) || !Resolve(b)) return error("wrong independent resolve attachments, shaders or route");

        if (!Targets(160, 90, a, cc, cd) ||
            !RootRef("frame.set_graphics_root_signature", first.root) ||
            !Root(first.root, kSurface, {{"image0", "srv", 0, 0, 0}})) return error("wrong receiver owner");
        first.color = second.color = cc; first.depth = second.depth = cd; second.root = first.root;
        const auto first_read = frame_.Position();
        if (!Material(a, first)) return error("wrong first ordered material read");
        const auto second_read = frame_.Position();
        if (!Material(b, second)) return error("wrong second ordered material read");

        Ref output_root = 0;
        if (!frame_.Expects(Op("frame.barrier", {U(7), R(cc)})) ||
            !RootRef("frame.set_root_signature", output_root) ||
            !Root(output_root, kOutput, {{"time", "cbv", 0, 0, 0}, {"color", "srv", 0, 0, 1},
                                        {"output", "uav", 0, 0, 2}}) ||
            !Clock("frame.set_root_constants") ||
            !frame_.Expects(Table("frame.set_descriptor_table", 1, cc)) ||
            !frame_.Expects(Table("frame.set_descriptor_table", 2, 2)) ||
            !frame_.Expects(Op("frame.barrier", {U(4), R(2)}))) return error("wrong neutral output owner");
        const auto* output_op = frame_.Take("frame.dispatch", {Type::U32, Type::U32, Type::U32, Type::ShaderRef});
        if (!output_op) return error("missing terminal dispatch");
        const auto& row = output_op->operands;
        const Ref output = row[3].u32;
        if (row[0].u32 != 20 || row[1].u32 != 12 || row[2].u32 != 1 ||
            !Shader(output, output_root, kOutput, "RasterOutputCS", "cs_6_0", 8, 8) ||
            !frame_.Expects(Op("frame.present", {R(2)})) || !frame_.Done()) return error("wrong terminal Present path");

        const std::array<Ref, 5> args{producer.args, a.args, b.args, first.args, second.args};
        if (!DistinctNonzero(std::array{1u, 2u, a.vertices, a.indices, producer.color, producer.depth,
            cc, cd, a.color, a.depth, b.color, b.depth, args[0], args[1], args[2], args[3], args[4]}) ||
            !Buffer(Find(resources_, 1), "params", kFloat4, "cbv", "compute.math_noise", 0, 64) ||
            !Buffer(Find(resources_, 2), "output", kUint, "uav", "compute.math_noise", 0, 160*90*16) ||
            !Buffer(Find(resources_, a.vertices), "vertices", kFloat4, "uav", kGenerate, 1, 96) ||
            !Buffer(Find(resources_, a.indices), "indices", kUint, "uav", kGenerate, 2, 12) ||
            !std::all_of(args.begin(), args.end(), [&](Ref id) {
                return Buffer(Find(resources_, id), "args", kUint, "uav", kGenerate, 4, 20);
            })) return error("aliased or invalid neutral resource owner");

        Ref geo = 0, geo_root = 0, arg = 0, arg_root = 0;
        if (!InitStage("FrameColorMeshCS", {{"vertices", "uav", 1, 0, 0}, {"indices", "uav", 2, 0, 1}}, geo, geo_root) ||
            !InitStage("FrameColorArgsCS", {{"args", "uav", 4, 0, 0}}, arg, arg_root) ||
            used_roots_.size() != roots_.size() || used_shaders_.size() != shaders_.size()) {
            return error("aliased or unclaimed neutral shader/root");
        }
        for (const auto& [id, _] : resources_)
            if (!init_.Expects(Op("init.create_resource", {R(id)}))) return error("wrong INIT resource owner");
        for (const auto& [id, _] : roots_)
            if (!init_.Expects(Op("init.create_root_signature", {G(id)}))) return error("wrong INIT root owner");
        for (const auto& [id, root] : {std::pair{geo, geo_root}, std::pair{arg, arg_root}, std::pair{output, output_root}})
            if (!init_.Expects(Op("init.create_pipeline", {S(id), G(root)}))) return error("wrong INIT compute PSO");
        if (!init_.Expects(Pipeline(producer, 0x2c)) ||
            !init_.Expects(Pipeline({a.vs, a.ps, a.root, a.color, a.depth, a.args}, 0x20)) ||
            !init_.Expects(Pipeline({b.vs, b.ps, b.root, b.color, b.depth, b.args}, 0x20)) ||
            !init_.Expects(Pipeline(first, 0x2c)) || !init_.Expects(Pipeline(second, 0x2c))) {
            return error("wrong ordered INIT graphics PSO or attachment state");
        }
        if (!init_.Expects(Op("init.set_root_signature", {G(geo_root)})) ||
            !init_.Expects(Table("init.set_descriptor_table", 0, a.vertices)) ||
            !init_.Expects(Table("init.set_descriptor_table", 1, a.indices)) ||
            !init_.Expects(Op("init.dispatch", {U(1), U(1), U(1), S(geo)}))) {
            return error("wrong sole INIT mesh writer");
        }
        for (Ref id : args) {
            if (!init_.Expects(Op("init.set_root_signature", {G(arg_root)})) ||
                !init_.Expects(Table("init.set_descriptor_table", 0, id)) ||
                !init_.Expects(Op("init.dispatch", {U(1), U(1), U(1), S(arg)}))) {
                return error("wrong sole INIT argument writer");
            }
        }
        if (!init_.Done()) return error("unclaimed INIT operation");
        result = {selector->parameter_id, producer.color, producer.depth, cc, cd, *decoded,
                  begin, {first_read, second_read}};
        return true;
    }

private:
    bool Root(Ref id, std::string_view family, const std::vector<RootBinding>& expected) {
        const auto* r = Find(roots_, id);
        if (!r || r->family != family || r->convention != std::string(family) + ".v1" ||
            r->dword_cost != expected.size() || r->bindings.size() != expected.size()) return false;
        for (std::size_t i = 0; i < expected.size(); ++i) {
            const auto& a = r->bindings[i]; const auto& b = expected[i];
            if (a.name != b.name || a.usage != b.usage || a.slot != b.slot ||
                a.space != b.space || a.root_parameter != b.root_parameter) return false;
        }
        const auto blob = ExpectedRoot(family, expected);
        if (blob.empty() || r->blob != blob) return false;
        used_roots_.insert(id);
        return true;
    }
    bool Shader(Ref id, Ref root, std::string_view family, std::string_view entry,
                std::string_view target, Ref x = 1, Ref y = 1) {
        const auto* s = Find(shaders_, id);
        return s && s->root_signature_id == root && s->family == family && s->entry_point == entry &&
            s->target == target && !s->flags && s->thread_group_x == x && s->thread_group_y == y &&
            s->thread_group_z == 1 && used_shaders_.insert(id).second && ShaderStage(*s, shader_failure_);
    }
    bool InitStage(std::string_view entry, const std::vector<RootBinding>& names, Ref& shader, Ref& root) {
        shader = 0;
        for (const auto& [id, record] : shaders_) {
            if (record->entry_point != entry) continue;
            if (shader) return false;
            shader = id; root = record->root_signature_id;
        }
        return Root(root, kGenerate, names) && Shader(shader, root, kGenerate, entry, "cs_6_0");
    }
    bool RootRef(std::string_view opcode, Ref& id) {
        const auto* op = frame_.Take(opcode, {Type::RootSignatureRef});
        if (!op) return false;
        id = op->operands[0].u32;
        return true;
    }
    bool Clock(std::string_view opcode) { return frame_.Expects(Op(opcode, {U(0), R(1), U(1)})); }
    bool Targets(Ref w, Ref h, const Row& mesh, Ref& c, Ref& d) {
        const auto* op = frame_.Take("frame.set_render_targets", {Type::ResourceRef, Type::ResourceRef});
        if (!op) return false;
        c = op->operands[0].u32; d = op->operands[1].u32;
        const auto* col = Find(resources_, c); const auto* dep = Find(resources_, d);
        return Texture(col, w, h, true, kSurface, 0) && col->name == "color" &&
            Texture(dep, w, h, false, kSurface, 0) && dep->name == "depth" &&
            frame_.Expects(Op("frame.set_viewport_scissor", {U(0), U(0), U(w), U(h)})) &&
            frame_.Expects(Op("frame.set_indexed_mesh", {R(mesh.vertices), R(mesh.indices)}));
    }
    bool Draw(DrawData& draw, std::string_view vs, std::string_view ps) {
        const auto* pipe = frame_.Take("frame.set_graphics_pipeline", {Type::ShaderRef});
        const auto* args = frame_.Take("frame.execute_indirect", {Type::ResourceRef, Type::U32});
        if (!pipe || !args || args->operands[1].u32 != 1) return false;
        draw.vs = pipe->operands[0].u32; draw.args = args->operands[0].u32;
        unsigned found = 0;
        for (const auto& op : package_.initialization) {
            if (op.opcode != "init.create_graphics_pipeline_state" || op.operands.empty() ||
                op.operands[0].u32 != draw.vs) continue;
            if (++found != 1 || op.operands.size() != 6 || op.operands[1].type != Type::ShaderRef) return false;
            draw.ps = op.operands[1].u32;
        }
        return found == 1 && Shader(draw.vs, draw.root, kSurface, vs, "vs_6_0") &&
            Shader(draw.ps, draw.root, kSurface, ps, "ps_6_0");
    }
    bool Resolve(const Row& r) {
        return Texture(Find(resources_, r.color), r.dst_w, r.dst_h, true, kFamily, r.ordinal) &&
            Texture(Find(resources_, r.depth), r.dst_w, r.dst_h, false, kFamily, r.ordinal) &&
            Shader(r.vs, r.root, kFamily, "ResolveVS", "vs_6_0") &&
            Shader(r.ps, r.root, kFamily, "ResolvePS", "ps_6_0") &&
            frame_.Expects(Op("frame.set_render_targets", {R(r.color), R(r.depth)})) &&
            frame_.Expects(Op("frame.set_viewport_scissor", {U(0), U(0), U(r.dst_w), U(r.dst_h)})) &&
            frame_.Expects(Op("frame.set_indexed_mesh", {R(r.vertices), R(r.indices)})) &&
            frame_.Expects(Op("frame.set_graphics_root_signature", {G(r.root)})) &&
            frame_.Expects(Table("frame.set_graphics_descriptor_table", 0, r.producer)) &&
            frame_.Expects(Op("frame.set_graphics_pipeline", {S(r.vs)})) &&
            frame_.Expects(Op("frame.execute_indirect", {R(r.args), U(1)})) &&
            frame_.Expects(Op("frame.barrier", {U(8), R(r.color)}));
    }
    bool Material(const Row& view, DrawData& draw) {
        return frame_.Expects(Table("frame.set_graphics_descriptor_table", 0, view.color)) &&
            Draw(draw, "FrameColorMaterialVS", "FrameColorMaterialPS");
    }

    const Package& package_;
    Cursor frame_, init_;
    Index<ParameterRecord> params_;
    Index<ResourceDescriptor> resources_;
    Index<RootSignatureRecord> roots_;
    Index<ShaderRecord> shaders_;
    std::set<Ref> used_roots_, used_shaders_;
    std::string_view shader_failure_;
};

} // namespace

bool HasMarkers(const Package& p) noexcept {
    return std::any_of(p.parameters.begin(), p.parameters.end(), IsMetadataOnly) ||
        std::any_of(p.resources.begin(), p.resources.end(), [](const auto& r) { return r.pass_family == kFamily; }) ||
        std::any_of(p.root_signatures.begin(), p.root_signatures.end(),
            [](const auto& r) { return r.family == kFamily || r.convention == kConvention; }) ||
        std::any_of(p.shaders.begin(), p.shaders.end(), [](const auto& s) { return s.family == kFamily; });
}

bool IsIngressAttachment(const ResourceDescriptor& descriptor) noexcept {
    if (descriptor.pass_family != kFamily || descriptor.binding_slot > 1u) return false;
    const Ref extent = descriptor.binding_slot == 0u ? 256u : 128u;
    return Texture(&descriptor, extent, extent, descriptor.usage == "rtv_srv",
                   kFamily, descriptor.binding_slot);
}

std::optional<std::array<Row, 2>> DecodeSelector(const ParameterRecord& p) noexcept {
    constexpr std::uint32_t magic = 0x31524346u; // FCR1
    constexpr std::size_t header = 16, stride = 56;
    static_assert(kSelectorBytes == header + 2 * stride);
    if (!IsMetadataOnly(p) || !OrdinaryParameter(p) || p.name != kSelector ||
        p.phase != "initialization" || p.component_count != kSelectorBytes / 4u || p.value.size() != kSelectorBytes) return {};
    const auto* data = p.value.data();
    if (ReadU32(data) != magic || ReadU32(data + 4) != 1 ||
        ReadU32(data + 8) != 2 || ReadU32(data + 12) != stride) return {};
    auto row = [&](std::size_t ordinal) {
        const auto* d = data + header + ordinal * stride;
        auto get = [d](std::size_t i) { return ReadU32(d + 4*i); };
        return Row{get(0), get(1), get(2), get(3), get(4), get(5), get(6), get(7),
                   get(8), get(9), get(10), get(11), get(12), get(13)};
    };
    const auto a = row(0), b = row(1);
    if (a.ordinal != 0 || b.ordinal != 1 || !a.root || a.root != b.root ||
        a.producer != b.producer || a.src_w != b.src_w || a.src_h != b.src_h ||
        a.vertices != b.vertices || a.indices != b.indices ||
        !Extent(a.src_w, a.src_h) || !Extent(a.dst_w, a.dst_h) || !Extent(b.dst_w, b.dst_h) ||
        a.dst_w > a.src_w || a.dst_h > a.src_h || b.dst_w > b.src_w || b.dst_h > b.src_h ||
        !DistinctNonzero(std::array{a.vs, a.ps, b.vs, b.ps}) ||
        !DistinctNonzero(std::array{a.producer, a.color, a.depth, b.color, b.depth,
                                    a.vertices, a.indices, a.args, b.args})) return {};
    return std::array{a, b};
}

Admission ValidateNeutral(const Package& p, NeutralOwnership& result, std::string& reason) {
    result = {};
    reason.clear();
    if (!HasMarkers(p)) return Admission::Legacy;
    return Proof(p).Run(result, reason) ? Admission::Neutral : Admission::Invalid;
}

} // namespace nw::package::frame_color_resolve
